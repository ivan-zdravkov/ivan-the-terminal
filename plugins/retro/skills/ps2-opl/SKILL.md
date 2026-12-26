---
name: ps2-opl
description: Play the PS2/PS1 CHD library on a real PS2 with RiptOPL (an OPL fork) - every game served from the PC with no extra space, USB favourites, art and the info page, cheats with 60 fps patches, FreeMcBoot autoboot, CRT flicker fixes. Use when Ivan mentions his PS2, OPL, RiptOPL, FreeMcBoot, PS2 games over the network or USB, game art or info, PS2/PS1 cheats or PS2 flicker.
---

# PS2 loader (RiptOPL)

Config: `~/.config/ivan-the-terminal/ps2-opl.conf` (template: `config.example`). USB picks: `ps2-opl.usb.txt`, one library title per line.
Console model, IPs and what's installed where are in the overlay (`profile/consoles.md`); read them before guiding him.

## PC side

1. `itt run ps2-opl status` prints one line each for network links, covers, the info page, cheats and the USB.
2. After the library changes, run `net --apply`, then `art --apply`, then `cheats --apply`. `NET_ROOT/DVD|CD` holds hard links to every PS2 CHD, named `<ID>.<Title>.chd`. `NET_ROOT/EMBER/games/<Title>/` holds hard links to every PS1 disc CHD (PS2-Servers shows each as a virtual `.cue` + `.bin`), `discs.txt` for multi-disc games, and `bios.bin` copied from `PS1_BIOS`. Copy `ember.elf` from the RiptOPL kit's `EMBER/` into `NET_ROOT/EMBER` once (`net` says when it's missing). Ember saves its memory cards into the game folder, so the UDPFS server must not be read-only. The ID comes from each disc's `SYSTEM.CNF`. OPL boots the ID in the file name, so never take it from a DAT: 7 of 154 Redump serials were wrong.
   - Art is named `<ID>_<kind>.png` for PS2 and `<Ember folder>_<kind>.png` for PS1. RiptOPL loads PNG only.
     - Covers (`COV`) are xlenore's, resized to 256x368 PNGs: RiptOPL showed no art for its 512x736 JPEGs. The resize uses Pillow, else ImageMagick's `magick`, else Windows' built-in System.Drawing.
     - The info page (Square) and themes use `BG` (640x480), `SCR` + `SCR2` (250x188 screenshots), `COV2` (back), `LAB` (spine), `ICO` and `LGO`. They come from the OPL Manager art dump by disc ID (Luden02/psx-ps2-opl-art-database, already in OPL's sizes). Missing backgrounds and screenshots fall back to libretro-thumbnails' title screens and snaps by Redump name, resized.
     - The info page text goes into `CFG/<ID>.cfg` (PS1: `CFG/<Ember folder>.cfg`): Title, Description, Developer, Genre, Release, and `players/N`, `rating/N`, `scan/…`, `aspect/…` for the icons. It comes from CosmicScale's OPL-CFG-Database, with gaps filled from VTSTech's PS2-OPL-CFG (only well-formed icon values; its Vmode is junk). `Vmode` comes from the region tag. Keys already in a CFG are never changed, so settings made on the console stay.
   - Cheats (`cheats --apply`). Every source is checked against the disc first, because a cheat for another version can crash the game:
     - PS2: `CHT/<ID>.cht`, which wins over the kit's `cht.tar`. The pack's master code hangs its widescreen codes under a comment, so RiptOPL would always run them; the generated file keeps only the hooks. A hook (a `9…` line) must name an instruction the boot ELF really has there.
     - The 60 fps patch is the pack's "PCSX2: 60 fps", taken only when its addresses are all in PCSX2's own patch file for the ELF's CRC (CRC = all ELF words XORed). Gameplay cheats come from CheatDevicePS2's database: the version whose own master code hooks the ELF. Widescreen, no-interlacing and 480p codes stay out.
     - The CFG gets per-game cheats in Select mode with the 60 fps patch ticked (`$CheatsSource=1`, `$EnableCheat=1`, `$CheatMode=1`, `$CheatSel000=…`). At launch the picker shows every cheat with that one ticked. Not written when the CFG already has cheat settings.
     - PS1: `EMBER/games/<folder>/Cheats.txt` from DuckStation's chtdb by serial, classic GameShark codes only, all off. DuckStation's PS1 60 fps patches need its CPU overclock, so none are taken.
     - Existing cheat files are skipped. To rebuild one, delete it and its cheat keys in the CFG.
3. Server: [PS2-Servers](https://github.com/NathanNeurotic/PS2-Servers) Desktop/Core (Edge has no CHD decoder). Download the portable build and check its `.sha256.txt`.
   - It serves each `.chd` as a virtual `.iso`. Don't put an ISO of the same game next to it.
   - On Windows the exe is a GUI program, so `PS2Servers.exe serve udpfs …` exits 1 with no output. Use the app instead: on the UDPFS card set the folder to `NET_ROOT`, Bind address = LAN IP, then Start.
   - Hands-free: quit it from the tray, set `"autostart_last_config": true` in `data/launcher.json` (1.0.4 has no switch for it in the UI), and open the exe at logon (a Task Scheduler logon task with the exe's folder as working directory). It then sits in the tray and restarts the last servers.
   - Firewall: allow the exe inbound only from the PS2's address (UDP 62966 plus a data port), on any network profile. Ask Ivan to run the elevated command himself.
   - The PS2 finds a UDPFS server by broadcast: RiptOPL has no server address field for it.
4. USB:
   - `list` shows the PS2 titles with ISO sizes. Ivan picks, then you run `usb` (dry run) and `usb --apply`.
   - It takes long, so run it in the background. `--limit N` runs a test batch.
   - Picked PS2 games become ZSO (OPL's LZ4 ISO, checked against the source). That needs `lz4`. If pip can't build it for the newest Python, use an older one (`py install 3.13`, then `py -V:3.13 -m pip install lz4`, then run the script with `py -V:3.13`).
   - FAT32 can't hold a ZSO over 4 GB. The script drops it and says so: suggest exFAT, or keep that game on the network.
   - PS1 games become Ember folders (`EMBER/games/<Title>/*.cue+bin`, `discs.txt` for multi-disc) plus `EMBER/bios.bin` from `PS1_BIOS`. Run `art --apply` afterwards.
   - `--delete` removes USB games that are no longer picked. Only use it when Ivan asks.
5. Deleting on a removable drive may be blocked for you. Hand Ivan the exact `Remove-Item` / `rm` command.

## Console side (Ivan does it; guide him one step at a time)

Read `references/console.md` for these steps:
- install RiptOPL to the memory card
- make FreeMcBoot boot straight into it (hold R1 for the FMCB menu) and remove menu items
- RiptOPL's device, network (UDPFS, static IP), default page and video settings
- the info page and cheats at launch and in game
- the per-game flicker fixes

## Flicker on a 15 kHz CRT (no 480p over RGB SCART)

- Play 60 Hz releases (NTSC-U). PAL games at 50 Hz flicker most. rom-library flags 50 Hz titles.
- Menu flicker: set the menu's video mode to `NTSC 704x480i (HIRES, FLICKER FILTER)`: sharp and calm on a 15 kHz CRT. 240p / FLICKER-FREE never flicker but halve the detail. See the reference. It only affects the menu.
- Games have no universal deflicker like the Wii's. Per game, use GSM "NTSC Non Interlaced" (240p): it stops interlace twitter but halves vertical detail. If the game shakes, add "Emulate FIELD Flipping"; if it breaks in FMVs, turn GSM off. Record what works per game in the overlay.
- Lowering the TV's contrast and sharpness helps with bright 480i flicker.

## Not done yet

- PS1 through POPStarter. It needs the console maker's PS1 emulator files (`POPS_IOX.PAK` + `POPS.ELF` + `IOPRP252.IMG`), dumped from Ivan's own software into `USB/POPS/`, and a CHD → VCD converter, which this skill doesn't have. Ember works without them.
- POPStarter over UDPFS has a black-screen bug (RiptOPL #815) until RiptOPL 1.0.9. Ember over UDPFS has no such bug, so PS1 is served through Ember.

Replaces: buying and swapping discs, and storing a second, uncompressed ISO copy of the library.
