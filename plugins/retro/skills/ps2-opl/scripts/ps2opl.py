#!/usr/bin/env python3
"""ps2opl: play the PS2/PS1 CHD library on a real PS2 running RiptOPL (an Open PS2 Loader fork).

  ps2opl.py status                     one line per area: network links, USB games, covers
  ps2opl.py list [--json]              PS2 library: ISO size, whether it's on the USB, the name OPL shows
  ps2opl.py net [--apply]              NET_ROOT/DVD|CD = hard links to every PS2 CHD, named <ID>.<Title>.chd,
                                       NET_ROOT/EMBER/games/<Title>/ = hard links to every PS1 disc + BIOS
  ps2opl.py usb [--apply] [--limit N] [--delete]
                                       USB: picked PS2 games as ZSO, every PS1 game as an Ember folder + BIOS
  ps2opl.py art [--apply]              covers and the info page (Square) on NET_ROOT and USB: back cover, spine, icon,
                                       logo, background and 2 screenshots (ART/), title, description, developer,
                                       genre, release, players and rating (CFG/)
  ps2opl.py cheats [--apply]           PS2: CHT/<ID>.cht with the master code, the disc's own 60 fps patch (ticked)
                                       and gameplay cheats, no widescreen; PS1: Ember Cheats.txt with GameShark cheats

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
import tarfile
import tempfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from struct import error as StructError, iter_unpack, pack, unpack, unpack_from

CONF_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "ivan-the-terminal"
CONF = CONF_DIR / "ps2-opl.conf"
PICKS = CONF_DIR / "ps2-opl.usb.txt"
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "ivan-the-terminal" / "ps2-opl"
DAT_DIR = "https://api.github.com/repos/libretro/libretro-database/contents/metadat/redump"
DAT_SUFFIX = {"ps2": " - PlayStation 2.dat", "psx": " - PlayStation.dat"}  # Redump names them "<maker> - <system>"
COVER_URL = {"ps2": "https://raw.githubusercontent.com/xlenore/ps2-covers/main/covers/default/{}.jpg",
             "psx": "https://raw.githubusercontent.com/xlenore/psx-covers/main/covers/default/{}.jpg"}
COVER_SIZE = (256, 368)  # RiptOPL showed no art for xlenore's 512x736 JPEGs; small PNGs load
# The rest of the art, by RiptOPL suffix: (OPL Manager's file, libretro-thumbnails folders to fall back on, their resize)
ART = {"COV2": ("COV2", (), None), "LAB": ("LAB", (), None), "ICO": ("ICO", (), None), "LGO": ("LGO", (), None),
       "BG": ("BG_00", ("Named_Titles", "Named_Snaps"), (640, 480)), "SCR": ("SCR_00", ("Named_Snaps",), (250, 188)),
       "SCR2": ("SCR_01", ("Named_Titles",), (250, 188))}
OPLM_URL = "https://raw.githubusercontent.com/Luden02/psx-ps2-opl-art-database/main/{system}/{id}/{id}_{kind}.png"
THUMB_URL = "https://raw.githubusercontent.com/libretro-thumbnails/{system}/master/{kind}/{name}.png"
SYSTEMS = {"ps2": ("PS2", "Sony_-_PlayStation_2"), "psx": ("PS1", "Sony_-_PlayStation")}  # OPL Manager, libretro
INFO_URL = {"ps2": ("https://raw.githubusercontent.com/CosmicScale/OPL-CFG-Database/main/PS2_eng/{}.cfg",
                    "https://raw.githubusercontent.com/VTSTech/PS2-OPL-CFG/master/CFG/{}.cfg"),
            "psx": ("https://raw.githubusercontent.com/CosmicScale/OPL-CFG-Database/main/PS1_eng/{}.cfg",)}
INFO_KEYS = ("Title", "Description", "Developer", "Genre", "Release", "Players", "Rating", "Scan", "Aspect")
ICON_VALUE = re.compile(r"(?:players|rating|scan|aspect)/\w+")  # attribute images: "players/2" shows Players_2
PAL = re.compile(r"Europe|Australia|UK|France|Germany|Spain|Italy|Netherlands")
PNG = b"\x89PNG\r\n\x1a\n"
PS2_CHEAT_DB = "https://raw.githubusercontent.com/root670/CheatDevicePS2/master/CheatDatabase.txt"
PNACH_URL = "https://raw.githubusercontent.com/PCSX2/pcsx2_patches/main/patches/{}_{}.pnach"
PS1_CHEAT_URL = "https://raw.githubusercontent.com/duckstation/chtdb/master/cheats/{}.cht"
CODE = re.compile(r"([0-9A-Fa-f]{8}) ([0-9A-Fa-f]{8})")
PS1_CODE = re.compile(r"((?:80|30|D[0-3]|E[0-3]|50|1[01F]|2[01]|C[0-2])[0-9A-Fa-f]{6}) ([0-9A-Fa-f]{4})")  # GameShark
MASTER = re.compile(r"master ?code|must be on|^enable code", re.I)
FPS = re.compile(r"\b60 ?fps\b", re.I)
UNWANTED = re.compile(r"wide ?screen|16:9|interlac|progressive|480p", re.I)  # a 4:3 CRT over RGB SCART
CHEATS_MAX, HOOKS_MAX, NAME_MAX = 250, 5, 128  # RiptOPL's limits per game: cheats, master code hooks, name length
EMBER_CHEATS_MAX = 100
ROMAN = {"ii": "2", "iii": "3", "iv": "4", "vi": "6", "vii": "7", "viii": "8", "ix": "9"}
FILLER = {"the", "a", "an", "of", "and", "s", "disney", "disneys", "pixar", "dreamworks"}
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
                for made in ("discs.txt", "Cheats.txt"):
                    (folder / made).unlink(missing_ok=True)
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


# --- art and the info page -------------------------------------------------------------------------------------

@dataclass
class Title:
    """A game on one device. RiptOPL names its art and CFG after `name`: the boot ID (PS2) or the Ember folder (PS1)."""
    root: Path
    name: str
    system: str  # ps2 or psx
    gid: str  # the ID the art and info databases use, e.g. SLUS_006.64 ("" when the DAT has no serial)
    serials: list
    stem: str  # Redump name of the (first) disc
    src: Path


def disc_id(serial):
    """SLUS-00664 -> SLUS_006.64, the form OPL file names use."""
    m = SERIAL.match(serial or "")
    return f"{m.group(1)}_{m.group(2)}.{m.group(3)}" if m else ""


def titles(conf):
    """Every game on the network share and on the USB stick."""
    games, sets = ps2_games(conf), ps1_sets(conf)
    roots = []
    if conf["NET_ROOT"] and Path(conf["NET_ROOT"]).is_dir():
        roots.append((Path(conf["NET_ROOT"]), None))
    usb = Path(conf["USB"]) if conf["USB"] else None
    if usb and usb.is_dir():
        roots.append((usb, {p.stem for d in ("CD", "DVD") if (usb / d).is_dir() for p in (usb / d).iterdir()}))
    out = []
    for root, on in roots:
        out += [Title(root, g.opl_id, "ps2", g.opl_id, g.cover_serials, g.stem, g.src)
                for g in games if g.opl_id and (on is None or g.name in on)]
        ember = root / "EMBER" / "games"
        here = {p.name for p in ember.iterdir() if p.is_dir()} if ember.is_dir() else set()
        out += [Title(root, t, "psx", disc_id(s), [s] if s else [], ds[0].stem, ds[0])
                for t, (s, ds) in sets.items() if t in here]
    return out


def cached(url, path):
    """path, downloaded from url the first time; None when the server has no such file."""
    if not path.is_file():
        try:
            fetch(url, path)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise
    return path


def cover(system, serial):
    m = SERIAL.match(serial)  # "SLUS-20504GH" (Greatest Hits) -> "SLUS-20504"; anything else isn't a serial
    if not m:
        return None
    serial = f"{m.group(1)}-{m.group(2)}{m.group(3)}"
    return cached(COVER_URL[system].format(serial), CACHE / f"covers-{system}" / f"{serial}.jpg")


def art_sources(t):
    """{suffix: [(download, size)]}, best source first. download() gives a cached file or None; size None = use as is
    (OPL Manager's art is already in OPL's sizes), else resize to it."""
    system, thumbs = SYSTEMS[t.system]
    cache = CACHE / f"art-{t.system}"
    name = re.sub(r'[&*/:`<>?\\|"]', "_", t.stem)  # how libretro-thumbnails names files

    def oplm(kind):
        return lambda: cached(OPLM_URL.format(system=system, id=t.gid, kind=kind), cache / f"{t.gid}_{kind}.png")

    def thumb(folder):
        return lambda: cached(THUMB_URL.format(system=thumbs, kind=folder, name=urllib.parse.quote(name)),
                              cache / folder / f"{name}.png")

    out = {"COV": [(lambda s=s: cover(t.system, s), COVER_SIZE) for s in t.serials] + ([(oplm("COV"), None)] if t.gid else [])}
    for suffix, (kind, folders, size) in ART.items():
        out[suffix] = ([(oplm(kind), None)] if t.gid else []) + [(thumb(f), size) for f in folders]
    return out


def to_png(pairs, size=COVER_SIZE):
    """Resize (source, dest) pairs to size PNGs: Pillow, else ImageMagick, else Windows' System.Drawing."""
    w, h = size
    try:
        from PIL import Image
    except ImportError:
        Image = None
    if Image:
        for src, dest in pairs:
            with Image.open(src) as im:
                im.convert("RGB").resize(size, Image.LANCZOS).save(dest)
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
        die("art needs resizing: pip install pillow, or install ImageMagick")


def cfg_keys(path):
    if not path.is_file():
        return set()
    return {line.partition("=")[0].strip() for line in path.read_text(encoding="utf-8", errors="replace").splitlines()}


def cfg_update(path, values):
    """Add the keys a per-game CFG lacks. What RiptOPL or the player already set stays. True when it wrote."""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines() if path.is_file() else []
    have = cfg_keys(path)
    new = [f"{k}={v}" for k, v in values.items() if k not in have]
    if not new:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_text("\n".join(lines + new) + "\n", encoding="utf-8", newline="\n")
    tmp.replace(path)
    return True


def parse_info(text):
    """Info page keys from an OPL CFG: one line each, attribute images only in their "players/2" form."""
    info = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        key, value = key.strip(), " ".join(value.split())
        if sep and key in INFO_KEYS and value and key not in info and (
                key in ("Title", "Description", "Developer", "Genre", "Release") or ICON_VALUE.fullmatch(value)):
            info[key] = value
    return info


def game_info(t):
    """Info page text: CosmicScale's OPL-CFG-Database first, gaps from VTSTech's (PS2), Vmode from the region tag."""
    info = {}
    for n, url in enumerate(INFO_URL[t.system] if t.gid else ()):
        path = cached(url.format(t.gid), CACHE / f"info{n}-{t.system}" / f"{t.gid}.cfg")
        if path:
            info = {**parse_info(path.read_text(encoding="utf-8", errors="replace")), **info}
    if t.system == "psx" and "Title" in info:  # one Ember folder holds every disc
        info["Title"] = DISC.sub("", info["Title"]).strip()
    region = REGION.search(t.stem)
    if region:
        info["Vmode"] = "vmode/pal" if PAL.search(region.group(0)) else "vmode/ntsc"
    return info


def safe_info(t):
    try:
        return game_info(t)
    except (urllib.error.URLError, OSError) as e:
        print(f"failed: info for {t.name}: {e}")
        return {}


def cmd_art(conf, args):
    ts = titles(conf)
    jobs = [(t.root / "ART" / f"{t.name}_{suffix}.png", srcs) for t in ts for suffix, srcs in art_sources(t).items()]
    jobs = [j for j in jobs if not j[0].is_file()]
    cfgs = [(t.root / "CFG" / f"{t.name}.cfg", t) for t in ts]
    no_info = sum("Title" not in cfg_keys(p) for p, _ in cfgs)
    kinds = {}
    for dest, _ in jobs:
        kind = dest.stem.rsplit("_", 1)[1]
        kinds[kind] = kinds.get(kind, 0) + 1
    if not args.apply:
        print(f"art: {len(ts)} games, {len(jobs)} files to add ({', '.join(f'{k} {n}' for k, n in kinds.items()) or 'none'}), "
              f"{no_info} CFGs without info (dry run)")
        return

    def get(job):
        dest, srcs = job
        for download, size in srcs:
            try:
                path = download()
            except (urllib.error.URLError, OSError) as e:
                return dest, None, None, str(e)
            if path:
                return dest, path, size, ""
        return dest, None, None, ""

    with ThreadPoolExecutor(8) as pool:
        got = list(pool.map(get, jobs))
        infos = list(pool.map(lambda c: (c[0], safe_info(c[1])), cfgs))
    resize, missing, failed = {}, 0, 0
    for dest, path, size, err in got:
        if err or not path:
            missing += not err
            failed += bool(err)
            print(f"{'failed' if err else 'no-art'}: {dest.parent.parent.name}/ART/{dest.name}{f' ({err})' if err else ''}")
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        if size:
            resize.setdefault(size, []).append((path, dest))
        elif path.read_bytes()[:8] == PNG:
            shutil.copyfile(path, dest)
        else:
            print(f"not-png: {path}")
    for size, pairs in resize.items():
        to_png(pairs, size)
    for dest, _ in jobs:  # covers from older runs were the JPEGs RiptOPL ignores
        if dest.stem.endswith("_COV") and dest.is_file():
            dest.with_suffix(".jpg").unlink(missing_ok=True)
    wrote = sum(cfg_update(path, info) for path, info in infos if info)
    print(f"art: {len(jobs) - missing - failed} of {len(jobs)} files added, {missing} not found, {failed} failed; "
          f"info added to {wrote} CFGs, {sum(not i for _, i in infos)} games without info")


# --- cheats ----------------------------------------------------------------------------------------------------

def boot_elf(conf, t):
    """The PS2 disc's boot ELF, read from the CHD."""
    offset = 24 if chd_track(conf, t.src).startswith("MODE2") else 0

    def read(lba, count):
        return chd_sectors(conf, t.src, lba, count, offset)

    lba, size = iso_file(read, t.name.encode())
    return read(lba, -(-size // BLOCK))[:size]


def elf_crc(elf):
    """PCSX2's game CRC: every 32-bit word of the ELF XORed together."""
    crc = 0
    for (word,) in iter_unpack("<I", elf[:len(elf) // 4 * 4]):
        crc ^= word
    return f"{crc:08X}"


def elf_word(elf, addr):
    """The word the ELF loads at addr, or None when no segment of it covers addr."""
    if elf[:4] != b"\x7fELF":
        return None
    try:
        (phoff,), (size, count) = unpack_from("<I", elf, 28), unpack_from("<HH", elf, 42)
        for i in range(count):
            kind, off, vaddr, _, filesz = unpack_from("<5I", elf, phoff + i * size)
            if kind == 1 and vaddr <= addr <= vaddr + filesz - 4:
                return unpack_from("<I", elf, off + addr - vaddr)[0]
    except StructError:  # a header that points past the file
        return None
    return None


def good_hooks(elf, codes):
    """(hook lines, verdict) of a master code. A 9-type hook names an instruction (a jal) the cheat engine patches:
    True keeps the hooks this ELF really has, None keeps them all when none falls inside it (a packed or overlay
    executable: can't tell), False when they are for another version of the game."""
    hooks = [c for c in codes if c[0] == "9"]
    words = [elf_word(elf, int(c[:8], 16) & 0x0FFFFFFF) for c in hooks]
    ok = [c for c, w in zip(hooks, words) if w == int(c[9:], 16)]
    if ok:
        return ok, True
    return (hooks, None) if hooks and all(w is None for w in words) else ([], False)


def parse_cht(text):
    """PS2RD cheat text -> [(name, [codes])]. As in RiptOPL, codes under a // comment belong to the cheat above,
    and a name without codes (a section heading) gives way to the next one."""
    cheats = []
    for raw in text.replace("\r", "").split("\n"):
        line = raw.strip().lstrip("﻿")
        if not line or line.startswith(("//", "#", '"')):
            continue
        m = CODE.fullmatch(line)
        if m:
            if cheats:
                cheats[-1][1].append(f"{m.group(1).upper()} {m.group(2).upper()}")
        else:
            if cheats and not cheats[-1][1]:
                cheats.pop()
            cheats.append((line, []))
    return [(n, c) for n, c in cheats if c]


def master_codes(cheats):
    return [c for n, cs in cheats if MASTER.search(n) for c in cs]


def load_cheat_db():
    """CheatDevicePS2's database -> {title: [cheats of each version]}."""
    path = CACHE / "CheatDatabase.txt"
    if not path.is_file() or time.time() - path.stat().st_mtime > DAT_MAX_AGE:
        try:
            fetch(PS2_CHEAT_DB, path)
        except (urllib.error.URLError, OSError) as e:
            if not path.is_file():
                die(f"can't download CheatDevicePS2's cheat database: {e!r}")
    blocks, cur = {}, None
    for line in path.read_text(encoding="utf-8", errors="replace").replace("\r", "").split("\n"):
        if len(line.strip()) > 2 and line.startswith('"') and line.rstrip().endswith('"'):
            cur = []
            blocks.setdefault(line.strip().strip('"'), []).append(cur)
        elif cur is not None:
            cur.append(line)
    return {title: [parse_cht("\n".join(b)) for b in versions] for title, versions in blocks.items()}


def title_words(s):
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c)).lower().replace("&", " and ")
    return [w for w in (ROMAN.get(w, w) for w in re.findall(r"[a-z0-9]+", re.sub(r"\([^)]*\)", " ", s))) if w not in FILLER]


def title_score(a, b):
    if "".join(a) == "".join(b):  # "Soul Calibur II" is "Soulcalibur II"
        return 1.0
    return len(set(a) & set(b)) / max(len(set(a)), len(set(b)), 1)


def db_cheats(db, index, title, elf):
    """(database title, cheats, hooks) of the version whose own master code hooks this ELF, or None. The title only
    narrows the search; the hook decides. An unverifiable hook is accepted only for an exact title."""
    want = title_words(title)
    for score, name in sorted(((title_score(want, words), name) for words, name in index), reverse=True):
        if score < 0.5:
            return None
        for cheats in db[name]:
            hooks, ok = good_hooks(elf, master_codes(cheats))
            if ok or (ok is None and score == 1.0):
                return name, cheats, hooks
    return None


def pnach_addresses(boot, crc):
    """Every EE address PCSX2's patch file for this disc's CRC touches. A conditional (E-type) line names its address
    in the value, which the pack's PS2RD form moves into the code (E0010001 005FBFB4 -> D05FBFB4 01000001)."""
    serial = boot.replace("_", "-").replace(".", "")
    path = cached(PNACH_URL.format(serial, crc), CACHE / "pnach" / f"{serial}_{crc}.pnach")
    return pnach_parse(path.read_text(encoding="utf-8", errors="replace")) if path else set()


def pnach_parse(text):
    out = set()
    for a, v in re.findall(r"^\s*patch\s*=\s*\d\s*,\s*EE\s*,\s*([0-9A-Fa-f]{8})\s*,\s*\w+\s*,\s*([0-9A-Fa-f]{1,16})\b",
                           text, re.M | re.I):
        out.add(int(a, 16) & 0x01FFFFFF)
        if a[0] in "Ee":
            out.add(int(v[-8:], 16) & 0x01FFFFFF)
    return out


def ps2_cheats(conf, t, pack, db, index):
    """(.cht text, cheats to tick, note) for a PS2 game. Nothing goes in unchecked: the master code must hook this
    disc's ELF, the 60 fps patch must be in PCSX2's patch file for this ELF's CRC, and gameplay cheats come from the
    database version whose own master code hooks this ELF. Widescreen and no-interlacing codes stay out."""
    try:
        elf = boot_elf(conf, t)
    except RuntimeError as e:
        return None, [], f"no boot ELF ({e})"
    crc = elf_crc(elf)
    try:
        packed = parse_cht(pack.extractfile(f"{t.name}.cht").read().decode("utf-8", "replace")) if pack else []
    except KeyError:
        packed = []
    pack_hooks, pack_ok = good_hooks(elf, master_codes(packed))
    hit = db_cheats(db, index, clean_title(t.stem, keep_disc=False, limit=999), elf)
    hooks = pack_hooks if pack_ok else []
    hooks += [h for h in (hit[2] if hit else []) if h not in hooks]
    if not hooks and pack_ok is None:
        hooks = pack_hooks  # the pack's own hook for an ELF that can't be checked
    if not hooks:
        return None, [], "no master code hooks this disc"
    fps = [(n, cs) for n, cs in packed if n.startswith("PCSX2: ") and FPS.search(n)]
    pnach = pnach_addresses(t.name, crc) if fps else set()
    fps = [(n, cs) for n, cs in fps if pnach and all(int(c[:8], 16) & 0x01FFFFFF in pnach for c in cs)]
    play = [(n, cs) for n, cs in (hit[1] if hit else []) if not MASTER.search(n) and not UNWANTED.search(n)
            and not any(c[0] == "9" for c in cs)][:CHEATS_MAX - 2]
    if not fps and not play:
        return None, [], "no 60 fps patch or cheats for this disc"
    lines = [f'"{clean_title(t.stem, limit=999)} /ID {t.name}"',
             f"// ps2-opl cheats: hooks checked against the disc (CRC {crc}). 60 fps: the RiptOPL pack's PCSX2 patch, "
             f"its addresses all in PCSX2's patch for this CRC. Cheats: CheatDevicePS2{f' ({hit[0]})' if hit else ''}.",
             "", "Mastercode", *hooks[:HOOKS_MAX], ""]
    for name, codes in fps[:1] + play:
        lines += [name[:NAME_MAX], *codes, ""]
    return "\n".join(lines), [fps[0][0]] if fps else [], f"{'60 fps + ' if fps else ''}{len(play)} cheats"


def ps1_cheats(t):
    """(Ember Cheats.txt text, note) from DuckStation's cheat database: classic GameShark codes, every cheat off.
    Its 60 fps patches need DuckStation's CPU overclock and own code types, so none are taken."""
    if not t.gid:
        return None, "no disc serial"
    serial = t.gid.replace("_", "-").replace(".", "")
    path = cached(PS1_CHEAT_URL.format(serial), CACHE / "cheats-psx" / f"{serial}.cht")
    if not path:
        return None, "not in DuckStation's cheat database"
    out = ember_cheats(path.read_text(encoding="utf-8", errors="replace"))
    if not out:
        return None, "no GameShark cheats Ember can run"
    return "".join(f"[{n}]\n" + "\n".join(cs) + "\n\n" for n, cs in out), f"{len(out)} cheats"


def ember_cheats(text):
    """DuckStation cheat file -> [(name, codes)] Ember can take: plain GameShark codes applied every frame, no
    choices to fill in, no widescreen."""
    out = []
    for block in re.split(r"^\[", text, flags=re.M)[1:]:
        head, _, body = block.partition("\n")
        head = head.rstrip().rsplit("]", 1)[0]
        meta, codes, ok = {}, [], True
        for line in body.splitlines():
            line = re.sub(r"(?<!\\)[;#].*", "", line).strip()
            if not line:
                continue
            if "=" in line:
                key, _, value = line.partition("=")
                meta[key.strip()] = value.strip()
            elif m := PS1_CODE.fullmatch(line):
                codes.append(f"{m.group(1).upper()} {m.group(2).upper()}")
            else:
                ok = False  # a code type Ember may not have, or a placeholder for a choice
        name = re.sub(r"[\[\]]", "", " - ".join(p.strip() for p in head.split("\\"))).lstrip("*").strip()
        if (ok and codes and name and meta.get("Type", "Gameshark") == "Gameshark" and meta.get("Activation") != "Manual"
                and meta.get("Ignore") != "true" and not any(k.startswith("Option") for k in meta)
                and not UNWANTED.search(name)):
            out.append((name[:48], codes))
    return out[:EMBER_CHEATS_MAX]


def cheat_file(t):
    return t.root / "CHT" / f"{t.name}.cht" if t.system == "ps2" else t.root / "EMBER" / "games" / t.name / "Cheats.txt"


def cmd_cheats(conf, args):
    ts = titles(conf)
    todo = [t for t in ts if not cheat_file(t).is_file()]
    if not args.apply:
        print(f"cheats: {len(ts)} games, {sum(t.system == 'ps2' for t in todo)} PS2 .cht and "
              f"{sum(t.system == 'psx' for t in todo)} PS1 Cheats.txt to write (dry run)")
        return
    tars = [p for p in (Path(conf["NET_ROOT"] or "."), Path(conf["USB"] or ".")) if (p / "CHT" / "cht.tar").is_file()]
    pack = tarfile.open(tars[0] / "CHT" / "cht.tar") if tars else None
    if not pack:
        print("no-pack: copy CHT/cht.tar from the RiptOPL kit to NET_ROOT for the 60 fps patches")
    db = load_cheat_db() if any(t.system == "ps2" for t in todo) else {}
    index = [(title_words(name), name) for name in db]
    made, wrote, ticked = {}, 0, 0
    for t in todo:
        key = (t.system, t.name)
        if key not in made and t.system == "ps2":
            made[key] = ps2_cheats(conf, t, pack, db, index)
        elif key not in made:
            text, note = ps1_cheats(t)
            made[key] = text, [], note
        text, picks, note = made[key]
        if not text:
            print(f"no-cheats: {t.name} ({note})", flush=True)
            continue
        dest = cheat_file(t)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8", newline="\n")
        wrote += 1
        cfg = t.root / "CFG" / f"{t.name}.cfg"
        if t.system == "ps2" and not cfg_keys(cfg) & {"$CheatsSource", "$EnableCheat"}:
            # Cheats on for this game, Select mode: the picker opens at launch with these ticked
            ticked += bool(picks)
            cfg_update(cfg, {"$CheatsSource": "1", "$EnableCheat": "1", "$CheatMode": "1",
                             **{f"$CheatSel{i:03d}": n for i, n in enumerate(picks)}})
        print(f"cheats: {t.name}: {note}", flush=True)
    if pack:
        pack.close()
    print(f"cheats: {wrote} files written, 60 fps ticked in {ticked}, {len(ts) - len(todo)} already there")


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
        ts = [t for t in titles(conf) if t.root == root]
        print(f"net-info: {sum(all((root / 'ART' / f'{t.name}_{s}.png').is_file() for s in ('BG', 'SCR', 'SCR2')) for t in ts)}"
              f"/{len(ts)} with background + screenshots, {sum('Title' in cfg_keys(root / 'CFG' / f'{t.name}.cfg') for t in ts)}"
              f"/{len(ts)} with info text, {sum(cheat_file(t).is_file() for t in ts)} with cheats")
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
    for name in ("net", "art", "cheats"):
        sub.add_parser(name).add_argument("--apply", action="store_true")
    u = sub.add_parser("usb")
    u.add_argument("--apply", action="store_true")
    u.add_argument("--delete", action="store_true")
    u.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    conf = load_conf()
    {"status": cmd_status, "list": cmd_list, "net": cmd_net, "usb": cmd_usb, "art": cmd_art,
     "cheats": cmd_cheats}[args.cmd](conf, args)


if __name__ == "__main__":
    main()
