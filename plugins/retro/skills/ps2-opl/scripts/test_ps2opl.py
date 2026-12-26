"""Tests for ps2opl: names, DAT lookups, ISO 9660 parsing, ZSO layout, the network link plan, art, info and cheats."""
import importlib.util
import os
import shutil
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path
from struct import iter_unpack, pack, unpack

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ps2opl  # noqa: E402

DAT = '''clrmamepro (
\tname "PS2"
)

game (
\tname "God of War (USA)"
\tregion "USA"
\tserial "SCUS-97399"
\trom ( name "God of War (USA).iso" size 8522792960 crc 00000000 )
)

game (
\tname "Grand Theft Auto III (USA, Canada)"
\tregion "USA"
\tserial "SLUS-20062"
\trom ( name "Grand Theft Auto III (USA, Canada).iso" size 1000 crc 00000000 )
)

game (
\tname "Gradius V (USA)"
\tregion "USA"
\tserial "SLUS-20712GH, SLUS-20712"
\trom ( name "Gradius V (USA).cue" size 100 crc 00000000 )
\trom ( name "Gradius V (USA).bin" size 4704 crc 00000000 )
)
'''


class Names(unittest.TestCase):
    def test_clean_title(self):
        cases = {
            "Simpsons, The - Hit & Run (USA)": "The Simpsons - Hit & Run",
            "Jak 3 (USA) (En,Fr,De,Es,It,Pt,Ru)": "Jak 3",
            "Grand Theft Auto - San Andreas (USA) (v3.00)": "Grand Theft Auto - San Andreas",
            "Grand Theft Auto III (USA, Canada)": "Grand Theft Auto III",
            "Devil May Cry 2 (USA) (Disc 2)": "Devil May Cry 2 (Disc 2)",
            "Colin McRae Rally (Europe) (EnFrDeEs)": "Colin McRae Rally",
            "Ultimate Spider-Man (USA) (Limited Edition)": "Ultimate Spider-Man (Limited Edition)",
            "Crash Twinsanity (USA) (Rev 1)": "Crash Twinsanity",
        }
        for stem, title in cases.items():
            self.assertEqual(ps2opl.clean_title(stem), title)
        self.assertEqual(ps2opl.clean_title("Devil May Cry 2 (USA) (Disc 2)", keep_disc=False), "Devil May Cry 2")

    def test_long_title_keeps_disc(self):
        title = ps2opl.clean_title("A Very Long Game Name That Goes On And On Forever More (USA) (Disc 3)")
        self.assertLessEqual(len(title), ps2opl.TITLE_MAX)
        self.assertTrue(title.endswith("(Disc 3)"))

    def test_game_name_and_cover_serials(self):
        g = ps2opl.Game(Path("x.chd"), "Gradius V (USA)", "SLUS-20712GH", "Gradius V", "CD", 0, "SLUS_207.12")
        self.assertEqual(g.name, "SLUS_207.12.Gradius V")
        self.assertEqual(g.cover_serials, ["SLUS-20712", "SLUS-20712GH"])
        self.assertEqual(ps2opl.Game(Path("x"), "X", "", "X", "DVD", 0, "").name, "X")


class Dat(unittest.TestCase):
    def setUp(self):
        self.dat = ps2opl.parse_dat(DAT)

    def test_parse(self):
        self.assertEqual(self.dat["God of War (USA)"], {"serial": "SCUS-97399", "cd": False, "iso_size": 8522792960})
        self.assertEqual(self.dat["Gradius V (USA)"], {"serial": "SLUS-20712GH", "cd": True, "iso_size": 4096})

    def test_lookup_survives_redump_renames(self):
        self.assertEqual(ps2opl.dat_lookup(self.dat, "Grand Theft Auto III (USA)")["serial"], "SLUS-20062")
        self.assertIsNone(ps2opl.dat_lookup(self.dat, "Grand Theft Auto III (Europe)"))


def iso_image(files):
    """A tiny ISO 9660 image: PVD at sector 16, root directory at 20, file data from 21."""
    sectors = {}
    pvd = bytearray(2048)
    pvd[0:6] = b"\x01CD001"
    pvd[158:162] = (20).to_bytes(4, "little")
    pvd[166:170] = (2048).to_bytes(4, "little")
    sectors[16] = bytes(pvd)
    root, lba = bytearray(), 21
    for name, data in files.items():
        ident = name.encode() + b";1"
        rec = bytearray(33 + len(ident) + (len(ident) + 1) % 2)
        rec[0], rec[32] = len(rec), len(ident)
        rec[2:6], rec[10:14] = lba.to_bytes(4, "little"), len(data).to_bytes(4, "little")
        rec[33:33 + len(ident)] = ident
        root += rec
        sectors[lba] = data.ljust(2048, b"\0")
        lba += 1
    sectors[20] = bytes(root.ljust(2048, b"\0"))
    return lambda start, count: b"".join(sectors.get(i, b"\0" * 2048) for i in range(start, start + count))


class Iso(unittest.TestCase):
    def test_finds_system_cnf(self):
        read = iso_image({"SLUS_209.46": b"elf", "SYSTEM.CNF": b"BOOT2 = cdrom0:\\SLUS_209.46;1\r\nVER = 1.00\r\n"})
        lba, size = ps2opl.iso_file(read, b"SYSTEM.CNF")
        self.assertIn(b"SLUS_209.46", read(lba, 1)[:size])
        with self.assertRaises(RuntimeError):
            ps2opl.iso_file(read, b"NOPE.TXT")

    def test_iso_blocks_strips_mode2_headers(self):
        with tempfile.TemporaryDirectory() as tmp:
            binf = Path(tmp) / "g.bin"
            binf.write_bytes(b"".join(b"H" * 24 + bytes([i]) * 2048 + b"E" * 280 for i in range(3)))
            blocks = list(ps2opl.iso_blocks(binf, "FILE \"g.bin\" BINARY\n  TRACK 01 MODE2/2352\n"))
            self.assertEqual(blocks, [bytes([i]) * 2048 for i in range(3)])


@unittest.skipUnless(importlib.util.find_spec("lz4"), "lz4 not installed")
class Zso(unittest.TestCase):
    def test_roundtrip(self):
        blocks = [os.urandom(2048) if i % 3 == 0 else bytes([i % 256]) * 2048 for i in range(50)]
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "g.zso"
            size = ps2opl.zso_write(iter(blocks), len(blocks) * 2048, dest, threads=2, chunk=8)  # more chunks than slots
            self.assertEqual(size, dest.stat().st_size)
            magic, header, total, bsize, ver, align = unpack("<IIQIbbxx", dest.read_bytes()[:0x18])
            self.assertEqual((magic, header, total, bsize, ver, align), (ps2opl.ZSO_MAGIC, 0x18, 50 * 2048, 2048, 1, 0))
            index = unpack("<51I", dest.read_bytes()[0x18:0x18 + 51 * 4])
            self.assertTrue(index[0] & 0x80000000)  # random data stays plain
            self.assertFalse(index[1] & 0x80000000)
            self.assertEqual(index[50], size)
            ps2opl.zso_check(dest, iter(blocks))


class Net(unittest.TestCase):
    def test_plan_links_and_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            src = base / "roms" / "God of War (USA).chd"
            src.parent.mkdir()
            src.write_bytes(b"x")
            root = base / "net"
            (root / "DVD").mkdir(parents=True)
            (root / "DVD" / "OLD_000.00.Gone.chd").write_bytes(b"y")
            g = ps2opl.Game(src, src.stem, "SCUS-97399", "God of War", "DVD", 1, "SCUS_973.99")
            want, add, stale = ps2opl.net_plan(root, [g])
            self.assertEqual(add, [(root / "DVD" / "SCUS_973.99.God of War.chd", src)])
            self.assertEqual(stale, [root / "DVD" / "OLD_000.00.Gone.chd"])
            os.link(src, root / "DVD" / "SCUS_973.99.God of War.chd")
            self.assertEqual(ps2opl.net_plan(root, [g])[1], [])

    def test_ember_plan_links_discs(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            discs = [base / f"Xenogears (USA) (Disc {i}).chd" for i in (1, 2)]
            for d in discs:
                d.write_bytes(b"x")
            games = base / "net" / "EMBER" / "games"
            (games / "Gone").mkdir(parents=True)
            (games / "Gone" / "Gone (USA).chd").write_bytes(b"y")
            want, add, stale, lists = ps2opl.ember_plan(base / "net", {"Xenogears": ("SLUS-00664", discs)})
            self.assertEqual([d for d, _ in add], [games / "Xenogears" / d.name for d in discs])
            self.assertEqual(stale, [games / "Gone" / "Gone (USA).chd"])
            self.assertEqual(lists, {games / "Xenogears" / "discs.txt":
                                     "Xenogears (USA) (Disc 1).cue\nXenogears (USA) (Disc 2).cue\n"})

    def test_read_picks_drops_comments(self):
        with tempfile.TemporaryDirectory() as tmp:
            picks = Path(tmp) / "picks.txt"
            picks.write_text("# header\nJak 3 (USA)    # 2.1 GB\n# God of War (USA)    # 7.9 GB\n\n", encoding="utf-8")
            with unittest.mock.patch.object(ps2opl, "PICKS", picks):
                self.assertEqual(ps2opl.read_picks(), ["Jak 3 (USA)"])

    def test_match_picks(self):
        games = [ps2opl.Game(Path(f"{s}.chd"), s, "", s, "DVD", 0, "") for s in
                 ("God of War (USA)", "God of War II (USA)", "Jak 3 (USA)")]
        chosen, problems = ps2opl.match_picks(games, ["god of war (usa)", "Jak", "Halo", "God of"])
        self.assertEqual([g.stem for g in chosen], ["God of War (USA)", "Jak 3 (USA)"])
        self.assertEqual(problems, ["pick 'Halo': no match", "pick 'God of': 2 matches"])


def bmp(w, h):
    """A w x h 24-bit BMP, enough for any cover resizer to read."""
    row = (b"\x20\x40\x80" * w).ljust((w * 3 + 3) // 4 * 4, b"\0")
    data = row * h
    head = b"BM" + pack("<IHHI", 54 + len(data), 0, 0, 54)
    return head + pack("<IiiHHIIiiII", 40, w, h, 1, 24, 0, len(data), 2835, 2835, 0, 0) + data


@unittest.skipUnless(importlib.util.find_spec("PIL") or shutil.which("magick") or os.name == "nt",
                     "no image resizer")
class Covers(unittest.TestCase):
    def test_to_png_resizes(self):
        with tempfile.TemporaryDirectory() as tmp:
            pairs = []
            for i in range(2):
                src = Path(tmp) / f"it's {i}.bmp"
                src.write_bytes(bmp(5, 7))
                pairs.append((src, Path(tmp) / f"SLUS_200.6{i}_COV.png"))
            ps2opl.to_png(pairs)
            for _, dest in pairs:
                head = dest.read_bytes()[:24]
                self.assertEqual(head[:8], b"\x89PNG\r\n\x1a\n")
                self.assertEqual(unpack(">II", head[16:24]), ps2opl.COVER_SIZE)
            ps2opl.to_png(pairs[:1], (250, 188))
            self.assertEqual(unpack(">II", pairs[0][1].read_bytes()[16:24]), (250, 188))


class Info(unittest.TestCase):
    def test_parse_info_drops_junk(self):
        text = ("CfgVersion=7\nTitle=Grand Theft Auto: San Andreas\nVmode= San Fierro is San Francisco\n"
                "Players=players/2\nScan=480i\nDescription=Line one   two\n")
        self.assertEqual(ps2opl.parse_info(text), {"Title": "Grand Theft Auto: San Andreas", "Players": "players/2",
                                                   "Description": "Line one two"})

    def test_cfg_update_keeps_console_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "CFG" / "SLUS_123.45.cfg"
            cfg.parent.mkdir()
            cfg.write_text("$EnableCheat=0\nTitle=Mine\n", encoding="utf-8")
            self.assertTrue(ps2opl.cfg_update(cfg, {"Title": "Theirs", "Genre": "RPG", "$EnableCheat": "1"}))
            self.assertEqual(cfg.read_text(encoding="utf-8"), "$EnableCheat=0\nTitle=Mine\nGenre=RPG\n")
            self.assertFalse(ps2opl.cfg_update(cfg, {"Genre": "Action"}))

    def test_art_sources_fall_back_to_libretro(self):
        t = ps2opl.Title(Path("net"), "Ratchet & Clank", "psx", "", [], "Ratchet & Clank (USA)", Path("x.chd"))
        srcs = ps2opl.art_sources(t)
        self.assertEqual(srcs["COV"], [])  # no serial, no OPL Manager ID
        self.assertEqual([size for _, size in srcs["BG"]], [(640, 480), (640, 480)])
        self.assertEqual(srcs["LAB"], [])


def elf_image(vaddr, words):
    """A minimal ELF: one loadable segment holding words at vaddr."""
    body = pack(f"<{len(words)}I", *words)
    head = bytearray(52)
    head[:4] = b"\x7fELF"
    head[28:32] = (52).to_bytes(4, "little")
    head[42:46] = pack("<HH", 32, 1)
    return bytes(head) + pack("<8I", 1, 84, vaddr, vaddr, len(body), len(body), 5, 4) + body


class Cheats(unittest.TestCase):
    def test_parse_cht_codes_under_a_comment_stay_with_the_cheat_above(self):
        text = ('﻿"Game /ID SLUS_123.45"\r\nMastercode\r\n90100144 0c046562\r\n//901259d8 0c04961e\r\n\r\n'
                "// 16:9\r\n202af750 3f1f3b64\r\nStory Codes\r\nInfinite Health\r\n20123456 00000064\r\n")
        self.assertEqual(ps2opl.parse_cht(text), [("Mastercode", ["90100144 0C046562", "202AF750 3F1F3B64"]),
                                                  ("Infinite Health", ["20123456 00000064"])])

    def test_hooks_are_checked_against_the_elf(self):
        elf = elf_image(0x100000, [0, 0x0C046562, 7])
        self.assertEqual(ps2opl.good_hooks(elf, ["90100004 0C046562", "20100000 00000001"]), (["90100004 0C046562"], True))
        self.assertEqual(ps2opl.good_hooks(elf, ["90100004 0C099999"]), ([], False))
        self.assertEqual(ps2opl.good_hooks(elf, ["90900000 0C046562"]), (["90900000 0C046562"], None))
        crc = 0
        for (w,) in iter_unpack("<I", elf):
            crc ^= w
        self.assertEqual(ps2opl.elf_crc(elf), f"{crc:08X}")

    def test_db_cheats_takes_the_version_that_hooks_this_disc(self):
        elf = elf_image(0x100000, [0x0C000001])
        right, wrong = ("Enable Code (Must Be On)", ["90100000 0C000001"]), ("Mastercode", ["90100000 0C000002"])
        db = {"Soul Calibur II": [[right, ("Infinite Health", ["20000010 00000001"])]],
              "Soul Calibur II (Version 1.1)": [[wrong, ("Infinite Time", ["20000020 00000001"])]],
              "Tekken 4": [[right, ("Other Game", ["20000030 00000001"])]]}
        index = [(ps2opl.title_words(n), n) for n in db]
        name, cheats, hooks = ps2opl.db_cheats(db, index, "Soulcalibur II", elf)
        self.assertEqual((name, hooks), ("Soul Calibur II", ["90100000 0C000001"]))
        self.assertIsNone(ps2opl.db_cheats(db, index, "Ridge Racer V", elf))

    def test_title_score(self):
        w = ps2opl.title_words
        self.assertEqual(ps2opl.title_score(w("Grand Theft Auto III"), w("Grand Theft Auto 3")), 1.0)
        self.assertEqual(ps2opl.title_score(w("Disney's Tarzan - Untamed"), w("Tarzan-Untamed")), 1.0)
        self.assertLess(ps2opl.title_score(w("Jak 3"), w("Jak X-Combat Racing")), 0.5)

    def test_pnach_addresses_include_conditionals(self):
        text = ("[60 FPS]\npatch=1,EE,2023749C,extended,2C420000\npatch=1,EE,E0010001,extended,005FBFB4\n"
                "patch=0,EE,0032C9D0,word,00000001\n//patch=1,EE,20999999,extended,0\n")
        self.assertEqual(ps2opl.pnach_parse(text), {0x23749C, 0x0010001, 0x5FBFB4, 0x32C9D0})

    def test_ember_cheats_keeps_plain_gameshark(self):
        text = ("; CHTDB: [ Game ]\n[Infinite Health]\nType = Gameshark\nActivation = EndFrame\n800EC2C8 0005 ; hp\n\n"
                "[Pick a Level]\nOption = One:0001\n800F0000 ????\n\n[Lives\\P1 Infinite]\n800F448C 0064\n\n"
                "[Widescreen 16:9]\n800F0010 0001\n\n[Moon Jump]\nActivation = Manual\nD00F0000 0001\n\n"
                "[*Always On]\n90000000 00000000\n")
        self.assertEqual(ps2opl.ember_cheats(text), [("Infinite Health", ["800EC2C8 0005"]),
                                                     ("Lives - P1 Infinite", ["800F448C 0064"])])


if __name__ == "__main__":
    unittest.main()
