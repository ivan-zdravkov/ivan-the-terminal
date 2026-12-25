#!/usr/bin/env python3
"""ps2opl: play the PS2/PS1 CHD library on a real PS2 running RiptOPL (an Open PS2 Loader fork).

  ps2opl.py status                     one line per area: network links, USB games, covers
  ps2opl.py list [--json]              PS2 library: ISO size, whether it's on the USB, the name OPL shows
  ps2opl.py net [--apply]              NET_ROOT/DVD|CD = hard links to every PS2 CHD, named <ID>.<Title>.chd,
                                       NET_ROOT/EMBER/games/<Title>/ = hard links to every PS1 disc + BIOS
  ps2opl.py usb [--apply] [--limit N] [--delete]
                                       USB: picked PS2 games as ZSO, every PS1 game as an Ember folder + BIOS
  ps2opl.py art [--apply]              front covers into NET_ROOT/ART and USB/ART

PS2-Servers' UDPFS server shows each CHD as an ISO (PS1: a .cue + .bin pair), so the network library costs no disk space.
Dry run unless --apply. --delete also removes USB games (*.zso, Ember folders) that are no longer picked.
Config: ~/.config/ivan-the-terminal/ps2-opl.conf (template: config.example), USB picks: ps2-opl.usb.txt.
Stdlib only, except ZSO compression, which needs `pip install lz4`.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from struct import pack, unpack

CONF_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "ivan-the-terminal"
CONF = CONF_DIR / "ps2-opl.conf"
PICKS = CONF_DIR / "ps2-opl.usb.txt"
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "ivan-the-terminal" / "ps2-opl"
DAT_DIR = "https://api.github.com/repos/libretro/libretro-database/contents/metadat/redump"
DAT_SUFFIX = {"ps2": " - PlayStation 2.dat", "psx": " - PlayStation.dat"}  # Redump names them "<maker> - <system>"
COVER_URL = {"ps2": "https://raw.githubusercontent.com/xlenore/ps2-covers/main/covers/default/{}.jpg",
             "psx": "https://raw.githubusercontent.com/xlenore/psx-covers/main/covers/default/{}.jpg"}
COVER_SIZE = (256, 368)  # RiptOPL showed no art for xlenore's 512x736 JPEGs; small PNGs load
DAT_MAX_AGE = 30 * 86400
FAT32_MAX = 4 * 1024**3 - 1
TITLE_MAX = 48  # OPL skips game names over 64 characters, and "SLUS_123.45." takes 12 of them
BLOCK = 2048
ZSO_MAGIC = 0x4F53495A
REGIONS = r"USA|Canada|Europe|Japan|World|Korea|Asia|Australia|UK|France|Germany|Spain|Italy|Netherlands|Brazil"
REGION = re.compile(rf"\((?:{REGIONS})(?:, (?:{REGIONS}))*\)")
NOISE = re.compile(rf"\s*(?:{REGION.pattern}|\((?:[A-Z][a-z](?:,[A-Z][a-z])*|(?:[A-Z][a-z]){{2,}}|Rev \w+|v\d[\w.]*)\))")
DISC = re.compile(r"\s*\(Disc (\d+)\)", re.I)
ARTICLE = re.compile(r"^(.*), (The|A|An)$")
SERIAL = re.compile(r"([A-Z]{4})[-_ ]?(\d{3})\.?(\d{2})")


@dataclass
class Game:
    src: Path
    stem: str
    serial: str  # Redump serial, e.g. SCUS-97399 or SLUS-20504GH ("" when the DAT doesn't know the image)
    title: str
    folder: str  # CD or DVD
    iso_size: int
    opl_id: str  # boot file from the disc's SYSTEM.CNF, e.g. SCUS_973.99 ("" when it couldn't be read)

    @property
    def name(self):
        """File name stem OPL lists: <ID>.<Title>. OPL boots the ID in the name, so it must be the disc's own."""
        return f"{self.opl_id}.{self.title}" if self.opl_id else self.title

    @property
    def cover_serials(self):
        return [s for s in (self.opl_id.replace("_", "-").replace(".", ""), self.serial) if s]


def die(msg):
    sys.exit(f"ps2opl: {msg}")


def load_conf():
    conf = {"ROMS": "", "NET_ROOT": "", "USB": "", "PS1_BIOS": "", "CHDMAN": "", "TMP": ""}
    if not CONF.is_file():
        die(f"missing {CONF} (template: config.example next to this skill's SKILL.md)")
    for line in CONF.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            value = re.sub(r"\s+#.*$", "", value).strip().strip("\"'")
            conf[key.strip()] = value
    if not conf["ROMS"] or not Path(conf["ROMS"]).is_dir():
        die(f"ROMS not set or not mounted ({conf['ROMS'] or CONF}). If the drive is missing, run homelab-check.")
    return conf


def clean_title(stem, keep_disc=True, limit=TITLE_MAX):
    """Redump name -> readable title: no region/language/revision tags, "Simpsons, The" -> "The Simpsons"."""
    disc = DISC.search(stem)
    s = NOISE.sub("", DISC.sub("", stem)).strip()
    head, sep, tail = s.partition(" - ")
    m = ARTICLE.match(head)
    if m:
        head = f"{m.group(2)} {m.group(1)}"
    s = re.sub(r'[\\/:*?"<>|]', "", head + sep + tail)
    suffix = f" (Disc {disc.group(1)})" if keep_disc and disc else ""
    if len(s) + len(suffix) > limit:
        s = s[:limit - len(suffix)].rstrip(" -,.&")
    return s + suffix


def parse_dat(text):
    """libretro Redump DAT -> {game name: {"serial", "cd", "iso_size"}}."""
    games = {}
    for block in re.finditer(r"^game \(\n(.*?)^\)", text, re.M | re.S):
        body = block.group(1)
        name = re.search(r'^\s*name "(.*)"$', body, re.M)
        if not name:
            continue
        serial = re.search(r'^\s*serial "([^"]+)"', body, re.M)
        roms = re.findall(r'rom \( name "[^"]+\.(iso|bin)" size (\d+)', body)
        cd = any(ext == "bin" for ext, _ in roms)
        size = sum(int(n) for _, n in roms)
        games[name.group(1)] = {"serial": serial.group(1).split(",")[0].strip() if serial else "",
                                "cd": cd, "iso_size": size * BLOCK // 2352 if cd else size}
    return games


def fetch(url, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "ivan-the-terminal ps2-opl"})
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
        shutil.copyfileobj(r, f)
    tmp.replace(dest)


def load_dat(system):
    path = CACHE / f"{system}.dat"
    if not path.is_file() or time.time() - path.stat().st_mtime > DAT_MAX_AGE:
        try:
            listing = CACHE / "redump.json"
            fetch(DAT_DIR, listing)
            entry = next(e for e in json.loads(listing.read_text(encoding="utf-8"))
                         if e["name"].endswith(DAT_SUFFIX[system]))
            fetch(entry["download_url"], path)
        except (urllib.error.URLError, OSError, StopIteration, KeyError, ValueError) as e:
            if not path.is_file():
                die(f"can't download the {system} Redump DAT from libretro-database: {e!r}")
    return parse_dat(path.read_text(encoding="utf-8", errors="replace"))


def dat_lookup(dat, stem):
    """Exact Redump name, else the same title in the same region (Redump renames: "(USA)" -> "(USA, Canada)", v-tags)."""
    if stem in dat:
        return dat[stem]
    if "_fuzzy" not in dat:
        fuzzy = {}
        for name, info in dat.items():
            for region in re.findall(rf"\b({REGIONS})\b", " ".join(REGION.findall(name))):
                fuzzy.setdefault((clean_title(name, limit=999).casefold(), region), info)
        dat["_fuzzy"] = fuzzy
    regions = re.findall(rf"\b({REGIONS})\b", " ".join(REGION.findall(stem)))
    return dat["_fuzzy"].get((clean_title(stem, limit=999).casefold(), regions[0] if regions else ""))


def tool(conf, name):
    found = conf.get(name.upper()) or shutil.which(name)
    if not found and os.name == "nt":
        guess = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "MAME" / f"{name}.exe"
        found = str(guess) if guess.is_file() else ""
    if not found:
        die(f"{name} not found: install MAME's {name} or set {name.upper()}= in {CONF}")
    return found


def chd_track(conf, src):
    out = subprocess.run([tool(conf, "chdman"), "info", "-i", str(src)], capture_output=True, text=True).stdout
    m = re.search(r"TYPE:(\S+)", out)
    return m.group(1) if m else ""


FRAME = 2448  # a CD-type CHD stores 2352-byte sectors + 96 bytes of subcode per frame


def chd_sectors(conf, src, lba, count, offset):
    """2048-byte user data of sectors lba..lba+count of a CD-type CHD (offset 0 = MODE1, 24 = MODE2 form 1)."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "raw"
        r = subprocess.run([tool(conf, "chdman"), "extractraw", "-i", str(src), "-o", str(out), "-f",
                            "-isb", str(lba * FRAME), "-ib", str(count * FRAME)], capture_output=True, text=True)
        if r.returncode or not out.is_file():
            raise RuntimeError(f"chdman extractraw {src.name}: {(r.stderr or r.stdout).strip()[-200:]}")
        raw = out.read_bytes()
    return b"".join(raw[i * FRAME + offset:i * FRAME + offset + BLOCK] for i in range(count))


def iso_file(read, name):
    """(lba, size) of a file in the ISO 9660 root directory; read(lba, count) returns sectors."""
    pvd = read(16, 1)
    if pvd[1:6] != b"CD001":
        raise RuntimeError("no ISO 9660 volume")
    lba, size = int.from_bytes(pvd[158:162], "little"), int.from_bytes(pvd[166:170], "little")
    data, i = read(lba, -(-size // BLOCK)), 0
    while i < len(data):
        length = data[i]
        if not length:
            i = (i // BLOCK + 1) * BLOCK
            continue
        rec = data[i:i + length]
        if rec[33:33 + rec[32]].split(b";")[0].upper() == name:
            return int.from_bytes(rec[2:6], "little"), int.from_bytes(rec[10:14], "little")
        i += length
    raise RuntimeError(f"no {name.decode()} on the disc")


def boot_id(conf, src, cache):
    """The PS2 disc's boot file (SLUS_209.46) from SYSTEM.CNF, cached by path, size and mtime."""
    st = src.stat()
    key = f"{src}|{st.st_size}|{int(st.st_mtime)}"
    if key not in cache:
        offset = 24 if chd_track(conf, src).startswith("MODE2") else 0
        def read(lba, count):
            return chd_sectors(conf, src, lba, count, offset)
        try:
            lba, size = iso_file(read, b"SYSTEM.CNF")
            m = re.search(rb"BOOT2\s*=\s*cdrom0:\\?([A-Z]{4}_\d{3}\.\d{2})", read(lba, -(-size // BLOCK))[:size])
            cache[key] = m.group(1).decode() if m else ""
        except RuntimeError as e:
            print(f"no-boot-id: {src.name}: {e}", file=sys.stderr)
            cache[key] = ""
    return cache[key]


def chds(conf, system):
    root = Path(conf["ROMS"]) / system
    if not root.is_dir():
        return []
    return sorted(p for p in root.rglob("*.chd") if not any(x.startswith(".") for x in p.relative_to(root).parts))


def ps2_games(conf):
    dat = load_dat("ps2")
    ids_path = CACHE / "boot-ids.json"
    ids = json.loads(ids_path.read_text(encoding="utf-8")) if ids_path.is_file() else {}
    known = len(ids)
    games = []
    for src in chds(conf, "ps2"):
        info = dat_lookup(dat, src.stem)
        if info:
            cd, serial, size = info["cd"], info["serial"], info["iso_size"]
        else:  # not a Redump name: CD games are MODE2 tracks
            cd, serial, size = chd_track(conf, src).startswith("MODE2"), "", 0
        games.append(Game(src, src.stem, serial, clean_title(src.stem), "CD" if cd else "DVD", size,
                          boot_id(conf, src, ids)))
    if len(ids) != known:
        ids_path.parent.mkdir(parents=True, exist_ok=True)
        ids_path.write_text(json.dumps(ids, indent=1), encoding="utf-8")
    return games


def ps1_sets(conf):
    """PS1 games grouped by title: {Ember folder name: (cover serial, [disc CHDs in order])}."""
    dat = load_dat("psx")
    sets = {}
    for src in chds(conf, "psx"):
        sets.setdefault(clean_title(src.stem, keep_disc=False, limit=64), []).append(src)
    out = {}
    for title, discs in sets.items():
        discs.sort(key=lambda p: int(DISC.search(p.stem).group(1)) if DISC.search(p.stem) else 0)
        out[title] = ((dat_lookup(dat, discs[0].stem) or {}).get("serial", ""), discs)
    return out


def read_picks():
    if not PICKS.is_file():
        return []
    lines = (re.sub(r"\s+#.*$", "", line).strip() for line in PICKS.read_text(encoding="utf-8").splitlines()
             if not line.lstrip().startswith("#"))  # "Title    # 2.1 GB": the size note is a comment
    return [line for line in lines if line]


def match_picks(games, picks):
    chosen, problems = [], []
    for pick in picks:
        key = pick.casefold()
        hits = ([g for g in games if g.stem.casefold() == key] or [g for g in games if g.stem.casefold().startswith(key)]
                or [g for g in games if key in g.stem.casefold()])
        if len(hits) == 1:
            chosen.append(hits[0])
        else:
            problems.append(f"pick {pick!r}: {'no match' if not hits else f'{len(hits)} matches'}")
    return chosen, problems


def fs_type(path):
    path = Path(path).resolve()
    if os.name == "nt":
        import ctypes
        buf = ctypes.create_unicode_buffer(32)
        ok = ctypes.windll.kernel32.GetVolumeInformationW(path.anchor, None, 0, None, None, None, buf, len(buf))
        return buf.value.lower() if ok else ""
    best, kind = "", ""
    try:
        for line in Path("/proc/mounts").read_text(encoding="utf-8").splitlines():
            _, mnt, fstype = line.split()[:3]
            if str(path).startswith(mnt) and len(mnt) > len(best):
                best, kind = mnt, fstype
    except OSError:
        pass
    return {"vfat": "fat32"}.get(kind, kind)


def same_file(a, b):
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


# --- network library -------------------------------------------------------------------------------------------

def net_plan(root, games):
    want = {root / g.folder / f"{g.name}.chd": g.src for g in games}
    have = [p for d in ("CD", "DVD") if (root / d).is_dir() for p in (root / d).glob("*.chd")]
    add = [(dst, src) for dst, src in want.items() if not same_file(dst, src)]
    stale = [p for p in have if p not in want]
    return want, add, stale


def ember_plan(root, sets):
    """PS1 discs as NET_ROOT/EMBER/games/<Title>/<disc>.chd; PS2-Servers shows each CD CHD as a virtual .cue + .bin."""
    games = root / "EMBER" / "games"
    want = {games / title / src.name: src for title, (_, discs) in sets.items() for src in discs}
    have = list(games.glob("*/*.chd")) if games.is_dir() else []
    add = [(dst, src) for dst, src in want.items() if not same_file(dst, src)]
    stale = [p for p in have if p not in want]
    discs = {games / title / "discs.txt": "".join(f"{d.stem}.cue\n" for d in ds)
             for title, (_, ds) in sets.items() if len(ds) > 1}
    return want, add, stale, discs


def bios_ok(conf):
    bios = Path(conf["PS1_BIOS"]) if conf["PS1_BIOS"] else None
    return bios if bios and bios.is_file() and bios.stat().st_size == 512 * 1024 else None


def link(src, dst):
    if dst.exists():
        dst.unlink()
    try:
        os.link(src, dst)
    except OSError as e:
        die(f"can't hard-link {src} -> {dst} ({e}); NET_ROOT must be on the same drive as ROMS")


def cmd_net(conf, args):
    if not conf["NET_ROOT"]:
        die(f"set NET_ROOT= in {CONF}")
    root = Path(conf["NET_ROOT"])
    games = ps2_games(conf)
    want, add, stale = net_plan(root, games)
    for g in games:
        if not g.opl_id:
            print(f"no-redump-id: {g.stem} (OPL reads the ID from the image; covers need a Redump name)")
    sets = ps1_sets(conf)
    ps1_want, ps1_add, ps1_stale, discs = ember_plan(root, sets)
    ember = root / "EMBER"
    bios = bios_ok(conf)
    if not bios:
        print("no-bios: PS1_BIOS must name your own 512 KB PS1 BIOS (copied to EMBER/bios.bin)")
    if sets and not (ember / "ember.elf").is_file():
        print(f"no-ember: copy ember.elf from the RiptOPL kit's EMBER/ folder to {ember}")
    add, stale = add + ps1_add, stale + ps1_stale
    for dst, _ in add:
        print(f"link: {dst.relative_to(root)}")
    for p in stale:
        print(f"stale: {p.relative_to(root)}")
    if args.apply:
        for d in ("CD", "DVD", "ART", "CFG", "VMC", "EMBER/games"):
            (root / d).mkdir(parents=True, exist_ok=True)
        for p in stale:
            if p.stat().st_nlink > 1:
                p.unlink()
            else:  # its ROM is gone, or it was copied in by hand: the only copy left
                print(f"kept: {p.relative_to(root)} is the only copy; move it into ROMS or delete it yourself")
        for dst, src in add:
            dst.parent.mkdir(exist_ok=True)
            link(src, dst)
        for path, text in discs.items():
            if not path.is_file() or path.read_text(encoding="utf-8") != text:
                path.write_text(text, encoding="utf-8")
        for folder in (ember / "games").iterdir():  # titles that left the library
            if folder.is_dir() and not any(folder.glob("*.chd")):
                (folder / "discs.txt").unlink(missing_ok=True)
                if not any(folder.iterdir()):
                    folder.rmdir()
        if bios and not same_file(ember / "bios.bin", bios):
            shutil.copyfile(bios, ember / "bios.bin")
    print(f"net: {len(want)} PS2 + {len(sets)} PS1 games, {len(add)} to link, {len(stale)} stale"
          f"{'' if args.apply else ' (dry run)'}")


# --- USB -------------------------------------------------------------------------------------------------------

def extract_cd(conf, src, cue, binf, cwd):
    """chdman extractcd with relative names, so the .cue's FILE line has no directory in it."""
    r = subprocess.run([tool(conf, "chdman"), "extractcd", "-i", str(src), "-o", cue, "-ob", binf, "-f"],
                       cwd=cwd, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"chdman extractcd {src.name}: {(r.stderr or r.stdout).strip()[-300:]}")


def iso_blocks(binf, cue_text):
    """Yield the 2048-byte user data of every sector of a single-track bin (MODE1/2048, MODE1/2352 or MODE2/2352)."""
    m = re.search(r"TRACK\s+\d+\s+(MODE[12])/(\d+)", cue_text)
    if not m:
        raise RuntimeError("no data track in the cue")
    mode, size = m.group(1), int(m.group(2))
    skip = 0 if size == BLOCK else (16 if mode == "MODE1" else 24)
    with open(binf, "rb") as f:
        while True:
            sector = f.read(size)
            if len(sector) < size:
                return
            yield sector[skip:skip + BLOCK]


def _chunks(blocks, size=4096):
    chunk = []
    for b in blocks:
        chunk.append(b)
        if len(chunk) == size:
            yield chunk
            chunk = []
    if chunk:
        yield chunk


def _pad(out, pos, align):
    gap = -pos % (1 << align)
    out.write(b"X" * gap)
    return pos + gap


def zso_write(blocks, total, dest, threads=os.cpu_count() or 4, chunk=4096):
    """Write a ZSO (OPL's LZ4-compressed ISO), the same layout as OPL's tools/pc/ziso.py with -c 2."""
    try:
        import lz4.block
    except ImportError:
        die("ZSO needs the lz4 package: python -m pip install lz4")

    def squeeze(chunk):
        return [lz4.block.compress(b, mode="high_compression", compression=2, store_size=False) for b in chunk]

    align = total // 2**31  # indexes are 31 bits, so images over 2 GiB store offsets >> align
    count = total // BLOCK
    index = [0] * (count + 1)
    with open(dest, "wb") as out, ThreadPoolExecutor(threads) as pool:
        out.write(pack("<IIQIbbxx", ZSO_MAGIC, 0x18, total, BLOCK, 1, align))
        out.write(b"\0" * 4 * len(index))
        pos, n = out.tell(), 0
        source = _chunks(blocks, chunk)
        pending = [(c, pool.submit(squeeze, c)) for _, c in zip(range(threads * 2), source)]  # range first: zip
        # would otherwise pull (and drop) one more chunk from the generator before noticing the range is done
        while pending:
            plain, fut = pending.pop(0)
            nxt = next(source, None)
            if nxt is not None:
                pending.append((nxt, pool.submit(squeeze, nxt)))
            for raw, packed in zip(plain, fut.result()):
                pos = _pad(out, pos, align)
                index[n] = pos >> align
                if len(packed) * 100 >= len(raw) * 95:  # not worth it: store the sector as is
                    packed = raw
                    index[n] |= 0x80000000
                out.write(packed)
                pos += len(packed)
                n += 1
        pos = _pad(out, pos, align)
        if n != count:
            raise RuntimeError(f"read {n} sectors, expected {count}")
        index[n] = pos >> align
        out.seek(0x18)
        out.write(pack(f"<{len(index)}I", *index))
    return pos


def zso_check(dest, blocks):
    """Decompress every 997th block and compare it with the source."""
    import lz4.block
    with open(dest, "rb") as f:
        _, _, total, bsize, _, align = unpack("<IIQIbbxx", f.read(0x18))
        index = unpack(f"<{total // bsize + 1}I", f.read(4 * (total // bsize + 1)))
        for i, raw in enumerate(blocks):
            if i % 997:
                continue
            start, end = index[i] & 0x7FFFFFFF, index[i + 1] & 0x7FFFFFFF
            f.seek(start << align)
            data = f.read(bsize if index[i] & 0x80000000 else (end - start) << align)
            if not index[i] & 0x80000000:
                data = lz4.block.decompress(data, uncompressed_size=bsize)
            if data != raw:
                raise RuntimeError(f"ZSO check failed at block {i}")


def make_zso(conf, g, dest, tmp_root):
    with tempfile.TemporaryDirectory(dir=tmp_root) as tmp:
        extract_cd(conf, g.src, "game.cue", "game.bin", tmp)
        cue = (Path(tmp) / "game.cue").read_text(encoding="utf-8", errors="replace")
        binf = Path(tmp) / "game.bin"
        sector = int(re.search(r"/(\d+)", cue).group(1))
        total = binf.stat().st_size // sector * BLOCK
        part = dest.with_name(dest.name + ".part")
        size = zso_write(iso_blocks(binf, cue), total, part)
        zso_check(part, iso_blocks(binf, cue))
        part.replace(dest)
        return size


def make_ember(conf, discs, folder):
    folder.mkdir(parents=True, exist_ok=True)
    for src in discs:
        extract_cd(conf, src, f"{src.stem}.cue", f"{src.stem}.bin", folder)
    if len(discs) > 1:
        (folder / "discs.txt").write_text("".join(f"{s.stem}.cue\n" for s in discs), encoding="utf-8")


def cmd_usb(conf, args):
    if not conf["USB"] or not Path(conf["USB"]).is_dir():
        die(f"USB not set or not plugged in ({conf['USB'] or CONF})")
    usb = Path(conf["USB"])
    fat32 = fs_type(usb) == "fat32"
    games = ps2_games(conf)
    chosen, problems = match_picks(games, read_picks())
    if not PICKS.is_file():
        problems.append(f"no picks file {PICKS}: one PS2 title per line ('list' shows them)")
    todo = [("zso", g, usb / g.folder / f"{g.name}.zso") for g in chosen
            if not (usb / g.folder / f"{g.name}.zso").is_file()]
    ember = usb / "EMBER"
    sets = ps1_sets(conf)
    for title, (_, discs) in sets.items():
        folder = ember / "games" / title
        if not all((folder / f"{s.stem}.cue").is_file() for s in discs):
            todo.append(("ember", (title, discs), folder))
    if not (ember / "ember.elf").is_file():
        problems.append(f"no {ember / 'ember.elf'}: copy the EMBER/ folder from the RiptOPL kit to the USB root")
    bios = bios_ok(conf)
    if not (ember / "bios.bin").is_file():
        if not bios:
            problems.append("PS1_BIOS must name your own 512 KB PS1 BIOS (copied to EMBER/bios.bin)")
        else:
            todo.append(("bios", bios, ember / "bios.bin"))
    names = {f"{g.name}.zso" for g in chosen}
    extra = [p for d in ("CD", "DVD") if (usb / d).is_dir() for p in (usb / d).glob("*.zso") if p.name not in names]
    if (ember / "games").is_dir():
        extra += [p for p in (ember / "games").iterdir() if p.is_dir() and p.name not in sets]
    for p in problems:
        print(p)
    for kind, _, dest in todo:
        print(f"{kind}: {dest.relative_to(usb)}")
    for p in extra:
        print(f"{'delete' if args.delete else 'extra'}: {p.relative_to(usb)}")
    need = sum(g.iso_size for k, g, _ in todo if k == "zso")
    print(f"usb: {len(chosen)} PS2 picks, {len(sets)} PS1 games, {len(todo)} to write (PS2 ISO data {need / 1024**3:.1f} GiB "
          f"before compression), {shutil.disk_usage(usb).free / 1024**3:.1f} GiB free{'' if args.apply else ' (dry run)'}")
    if not args.apply:
        return
    if args.delete:
        for p in extra:
            shutil.rmtree(p) if p.is_dir() else p.unlink()
    tmp_root = Path(conf["TMP"] or Path(conf["NET_ROOT"] or usb) / ".tmp")
    tmp_root.mkdir(parents=True, exist_ok=True)
    for kind, item, dest in todo[:args.limit or None]:
        started = time.time()
        try:
            if kind == "bios":
                shutil.copyfile(item, dest)
            elif kind == "zso":
                dest.parent.mkdir(parents=True, exist_ok=True)
                size = make_zso(conf, item, dest, tmp_root)
                if fat32 and size > FAT32_MAX:
                    dest.unlink()
                    print(f"too-big-for-fat32: {item.stem} ({size / 1024**3:.1f} GiB ZSO); format the USB as exFAT "
                          "or play it from the network", flush=True)
                    continue
                print(f"done: {dest.name} {size / 1024**3:.2f} GiB ({size * 100 // max(item.iso_size, 1)}% of the ISO), "
                      f"{time.time() - started:.0f}s", flush=True)
            else:
                make_ember(conf, item[1], dest)
                print(f"done: EMBER/games/{item[0]} ({len(item[1])} disc), {time.time() - started:.0f}s", flush=True)
        except (RuntimeError, OSError) as e:
            print(f"failed: {dest.name}: {e}", flush=True)
            dest.with_name(dest.name + ".part").unlink(missing_ok=True)


# --- covers ----------------------------------------------------------------------------------------------------

def cover(system, serial):
    m = SERIAL.match(serial)  # "SLUS-20504GH" (Greatest Hits) -> "SLUS-20504"; anything else isn't a serial
    if not m:
        return None
    serial = f"{m.group(1)}-{m.group(2)}{m.group(3)}"
    path = CACHE / f"covers-{system}" / f"{serial}.jpg"
    if not path.is_file():
        try:
            fetch(COVER_URL[system].format(serial), path)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise
    return path


def to_png(pairs):
    """Resize (source, dest) cover pairs to COVER_SIZE PNGs: Pillow, else ImageMagick, else Windows' System.Drawing."""
    w, h = COVER_SIZE
    try:
        from PIL import Image
    except ImportError:
        Image = None
    if Image:
        for src, dest in pairs:
            with Image.open(src) as im:
                im.convert("RGB").resize(COVER_SIZE, Image.LANCZOS).save(dest)
    elif shutil.which("magick"):  # never bare "convert": on Windows that's the FAT-to-NTFS tool
        for src, dest in pairs:
            subprocess.run(["magick", str(src), "-resize", f"{w}x{h}!", str(dest)], check=True)
    elif os.name == "nt":
        ps = ("Add-Type -AssemblyName System.Drawing; "
              "foreach ($p in (Get-Content -Raw -LiteralPath $env:COVERS | ConvertFrom-Json)) { "
              "$s = [Drawing.Image]::FromFile($p[0]); "
              f"$b = New-Object Drawing.Bitmap {w}, {h}; $g = [Drawing.Graphics]::FromImage($b); "
              "$g.InterpolationMode = 'HighQualityBicubic'; "
              f"$g.DrawImage($s, 0, 0, {w}, {h}); "
              "$b.Save($p[1], [Drawing.Imaging.ImageFormat]::Png); $g.Dispose(); $b.Dispose(); $s.Dispose() }")
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp) / "covers.json"
            job.write_text(json.dumps([[str(a), str(b)] for a, b in pairs]), encoding="utf-8")
            subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps], check=True,
                           env={**os.environ, "COVERS": str(job)})
    else:
        die("covers need resizing: pip install pillow, or install ImageMagick")


def cmd_art(conf, args):
    wanted = []  # (ART dir, file name, system, serials to try)
    games = ps2_games(conf)
    if conf["NET_ROOT"] and Path(conf["NET_ROOT"]).is_dir():
        root = Path(conf["NET_ROOT"])
        wanted += [(root / "ART", f"{g.opl_id}_COV.png", "ps2", g.cover_serials) for g in games if g.opl_id]
        if (root / "EMBER" / "games").is_dir():  # RiptOPL matches PS1 art to the Ember folder name
            on_net = {p.name for p in (root / "EMBER" / "games").iterdir() if p.is_dir()}
            wanted += [(root / "ART", f"{t}_COV.png", "psx", [s]) for t, (s, _) in ps1_sets(conf).items()
                       if t in on_net and s]
    usb = Path(conf["USB"]) if conf["USB"] else None
    if usb and usb.is_dir():
        on_usb = {p.stem for d in ("CD", "DVD") if (usb / d).is_dir() for p in (usb / d).iterdir()}
        wanted += [(usb / "ART", f"{g.opl_id}_COV.png", "ps2", g.cover_serials)
                   for g in games if g.opl_id and g.name in on_usb]
        if (usb / "EMBER" / "games").is_dir():
            on_usb = {p.name for p in (usb / "EMBER" / "games").iterdir() if p.is_dir()}
            wanted += [(usb / "ART", f"{t}_COV.png", "psx", [s]) for t, (s, _) in ps1_sets(conf).items()
                       if t in on_usb and s]
    todo = [w for w in wanted if not (w[0] / w[1]).is_file()]
    missing, pairs = 0, []
    for art, name, system, serials in todo:
        if not args.apply:
            print(f"cover: {art.parent.name}/ART/{name}")
            continue
        try:
            src = next(filter(None, (cover(system, s) for s in serials)), None)
        except (urllib.error.URLError, OSError) as e:
            print(f"failed: {name}: {e}")
            continue
        if not src:
            missing += 1
            print(f"no-cover: {name} ({', '.join(serials)} not in xlenore/{system}-covers)")
            continue
        art.mkdir(parents=True, exist_ok=True)
        pairs.append((src, art / name))
    if pairs:
        to_png(pairs)
        for _, dest in pairs:  # covers from older runs were the JPEGs RiptOPL ignores
            dest.with_suffix(".jpg").unlink(missing_ok=True)
    print(f"art: {len(wanted)} covers wanted, {len(todo)} to add, {missing} not found{'' if args.apply else ' (dry run)'}")


# --- overview --------------------------------------------------------------------------------------------------

def cmd_list(conf, args):
    games = ps2_games(conf)
    usb = Path(conf["USB"]) if conf["USB"] else None
    on_usb = {p.stem for d in ("CD", "DVD") if usb and (usb / d).is_dir() for p in (usb / d).iterdir()}
    rows = [{"stem": g.stem, "iso_gib": round(g.iso_size / 1024**3, 2), "usb": g.name in on_usb, "opl_name": g.name}
            for g in games]
    if args.json:
        print(json.dumps(rows, indent=1))
        return
    for r in rows:
        print(f"{r['iso_gib']:6.2f}  {'usb' if r['usb'] else '   '}  {r['stem']}")
    print(f"list: {len(rows)} PS2 games, {sum(r['iso_gib'] for r in rows):.0f} GiB as ISO")


def cmd_status(conf, args):
    games = ps2_games(conf)
    if conf["NET_ROOT"]:
        root = Path(conf["NET_ROOT"])
        want, add, stale = net_plan(root, games)
        print(f"net: {len(want) - len(add)}/{len(want)} linked, {len(stale)} stale")
        sets = ps1_sets(conf)
        ps1_want, ps1_add, ps1_stale, _ = ember_plan(root, sets)
        ember = root / "EMBER"
        print(f"net-ps1: {len(ps1_want) - len(ps1_add)}/{len(ps1_want)} discs linked, {len(ps1_stale)} stale, "
              f"ember.elf {'ok' if (ember / 'ember.elf').is_file() else 'missing'}, "
              f"bios {'ok' if (ember / 'bios.bin').is_file() else 'missing'}, "
              f"{sum((root / 'ART' / f'{t}_COV.png').is_file() for t in sets)}/{len(sets)} covers")
        print(f"net-art: {sum((root / 'ART' / f'{g.opl_id}_COV.png').is_file() for g in games if g.opl_id)}"
              f"/{len(games)} covers")
    usb = Path(conf["USB"]) if conf["USB"] else None
    if usb and usb.is_dir():
        chosen, problems = match_picks(games, read_picks())
        on = sum((usb / g.folder / f"{g.name}.zso").is_file() for g in chosen)
        sets = ps1_sets(conf)
        ps1 = sum((usb / "EMBER" / "games" / t).is_dir() for t in sets)
        print(f"usb: {on}/{len(chosen)} PS2 picks, {ps1}/{len(sets)} PS1 games, {fs_type(usb) or '?'}, "
              f"{shutil.disk_usage(usb).free / 1024**3:.1f} GiB free")
        for p in problems:
            print(p)
    else:
        print("usb: not plugged in")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    sub.add_parser("list").add_argument("--json", action="store_true")
    for name in ("net", "art"):
        sub.add_parser(name).add_argument("--apply", action="store_true")
    u = sub.add_parser("usb")
    u.add_argument("--apply", action="store_true")
    u.add_argument("--delete", action="store_true")
    u.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    conf = load_conf()
    {"status": cmd_status, "list": cmd_list, "net": cmd_net, "usb": cmd_usb, "art": cmd_art}[args.cmd](conf, args)


if __name__ == "__main__":
    main()
