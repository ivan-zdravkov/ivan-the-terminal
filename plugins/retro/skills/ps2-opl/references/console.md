# On the console: RiptOPL + FreeMcBoot

Menu names are from RiptOPL 1.0.8 and FreeMcBoot 1.966. Other versions word them slightly differently.

Controls: D-pad moves, Circle selects, Triangle goes up a folder, R1 opens uLaunchELF's action menu. The hint line at the bottom of each screen wins if it says otherwise.

## 1. Put RiptOPL on the memory card

Autoboot needs it on the card, not only on the USB.
1. On the PC, copy these from the release zip (`RIPTOPL-<version>.zip`) to the USB root:
   - `APP_RIPTOPL.psu`
   - `EMBER/`, for PS1
   - `CHT/`, optional cheats
2. On the PS2: FMCB menu → **uLaunchELF** → **FileBrowser**. You get the device list (`mc0:/`, `mc1:/`, `mass:/`, `MISC/`, ...).
3. Open `mc0:/`. If `APP_RIPTOPL` with `RIPTOPL.ELF` inside is already there, skip to part 2.
4. Back on the device list, open `mass:/`. Highlight `APP_RIPTOPL.psu`, then **R1 → Copy**.
5. Back on the device list, open `mc0:/` (the top line shows `mc0:/`), then **R1 → psuPaste**. Wait for it to finish. `mc0:/APP_RIPTOPL/RIPTOPL.ELF` now exists.

## 2. FreeMcBoot: boot straight into RiptOPL

1. FMCB menu → **Free MCBoot Configurator** → **Load CNF from MC0**. Never skip the load: saving without it writes the defaults over the current setup.
2. **Configure launcher items...** shows `Button:`, `Path1:` to `Path3:` and `Return`. FMCB tries Path1, then falls back to Path2 and Path3 when a file is missing.
   - Set **Button** to **Auto** (Left/Right): it runs when nothing is held.
   - **Path1** → browser → `mc0:/` → `APP_RIPTOPL` → `RIPTOPL.ELF`.
   - **Path2** → `MISC/` → `OSDSYS`. If the ELF ever goes missing, it falls back to the FMCB menu instead of a black screen.
   - Set **Button** to **R1** and check that its **Path1** is `OSDSYS` (same way), so holding R1 at power-on opens the FMCB menu.
   - Leave other buttons alone. **Return**.
3. Main menu: **Pad Delay** about **1.0** (Left/Right), which gives a second to hold R1. Set **FastBoot: ON**. Leave Debug Screen and ESR path alone.
4. Optional, only tidies the R1 menu: **Configure OSDSYS options...** → **Configure item N** (Left/Right picks the item) → open RetroArch / Launch Disk and erase the Name and Paths. Set **Skip Disc Boot: ON**. **Return**.
5. **Save CNF to MC0** and wait for the confirmation (exiting without it changes nothing), then **Exit**.
6. Test: with the PC server running, power off at the switch, then on with nothing held. The RiptOPL list should appear. Then power on holding **R1**, which should show the FMCB menu.

If the FMCB menu shows instead of RiptOPL, the save didn't happen or Auto's Path1 is wrong: Load CNF from MC0 and check it. Black screen: hold R1 at power-on and fix the paths.

## 3. RiptOPL first start (Start → Settings, then Save Changes)

- **Devices → Start modes**:
  - USB = **Auto**
  - Network Connectivity = **Auto**
  - everything else **Off**
- **Network → Connection**: Protocol **UDPFS**, Access **Files**.
- **Network → This console**: a static address outside the router's busy range, with the router as gateway and a /24 mask.
- **Network → Server**: the PC's address. Use **Select** on the page to retry the connection.
- **Default Menu**: **ETH Games** (the whole PS2 and PS1 library). The USB page holds the PS2 favourites; switch pages with D-pad Left/Right. Star games with **R3** to collect them in **Favorites**.
- **Display → Screen → Video Mode**:
  - first choice on a 15 kHz CRT over RGB: `NTSC 704x480i (HIRES, FLICKER FILTER)`. Lines are blended with the next one, so it stays calm with full detail and 704-wide sharpness. Upstream calls it untested, but it works on a real slim PS2 with a 15 kHz CRT TV over RGB SCART. If the top or bottom is cut off, use the `448 lines` variant.
  - no flicker at all: `NTSC 640x224p` (240p, visible scanlines) or `NTSC 640x448i (FLICKER-FREE)` (no scanlines). Both have only half the vertical detail, so text and covers look coarse.
  - recovery: hold Triangle + Circle while RiptOPL starts. Keys held at power-on go to FreeMcBoot first (they can open uLaunchELF), so start `RIPTOPL.ELF` from uLaunchELF and hold them straight after.
  - avoid Auto/PAL modes on a PAL console: 50 Hz interlace flickers most.
  - after the change, **hold** Cross to keep it (about 2 s, until the bar fills); 10 seconds without input goes back to the old mode. Then Save Changes.
- Leave a game: hold **L1+L2+R1+R2**, then press **Start+Select**.
- **System → General → IGR Path** = `mc0:/APP_RIPTOPL/RIPTOPL.ELF` makes a reset come back to the list.

## 4. A game still flickers

Highlight it, press **Triangle → Configure GSM**:
1. Set **GSM Selector** ON and **Settings Mode** Per Game.
2. Set **Forced custom display mode** to `NTSC Non Interlaced`, or `PAL Non Interlaced` for a 50 Hz game.
3. If it shakes, turn on **Emulate FIELD Flipping**. If the picture breaks (often in FMVs), turn GSM off again for that game.

Non-interlaced output stops line twitter but shows half the vertical detail. It differs per game, so note the ones that work.

## 5. PS1

Ember games come from the `EMBER/` folder beside `CD`/`DVD`, on the network share or the USB, and use the BIOS at `EMBER/bios.bin`.
- By default each page has a PS2 view and a PS1 view: **L3** (press the left stick) switches between them.
- One list with both: **Start → Settings → Library → Lists → PS2/PS1 Game Display = Mixed**, then Save Changes. L3 then cycles Mixed → PS2 → PS1.
- New games on the PC show after **Select** (refresh) on that page.
- A multi-disc game asks which disc to start (from `discs.txt`). For a disc swap in game, see Ember's own menu.
POPStarter (`.VCD`) also needs the console maker's own `POPS_IOX.PAK` + `POPS.ELF` + `IOPRP252.IMG` in `USB/POPS/`.
