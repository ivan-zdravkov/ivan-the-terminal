# On the console: RiptOPL + FreeMcBoot

Menu names are from RiptOPL 1.0.8 and FreeMcBoot 1.966. Other versions word them slightly differently.

## 1. Put RiptOPL on the memory card

1. On the PC, copy these from the release zip (`RIPTOPL-<version>.zip`) to the USB root:
   - `APP_RIPTOPL.psu`
   - `EMBER/`, for PS1
   - `CHT/`, optional cheats
2. On the PS2, open the FMCB menu → **uLaunchELF** → `mass:/`. Highlight `APP_RIPTOPL.psu`, then **R1 → Copy**.
3. Go to `mc0:/`, then **R1 → psuPaste**. You now have `mc0:/APP_RIPTOPL/RIPTOPL.ELF`.

## 2. FreeMcBoot: boot straight into RiptOPL

Open **Free MCBoot Configurator** → **Load CNF from MC0**.
- **Configure launcher items**:
  - **Auto** E1 = `mc?:/APP_RIPTOPL/RIPTOPL.ELF`, which runs when no button is held.
  - **R1** E1 = `OSDSYS`, so holding R1 at power-on still opens the FMCB menu.
- **Configure OSDSYS options**:
  - **Configure item** → delete the entries you don't use (e.g. RetroArch, Launch Disk).
  - **Skip Disc Boot: ON**.
  - Turn on the boot-logo skip.
- Keep **Pad Delay** around 1 second, so there's time to hold R1.
- **FastBoot: ON**.
- **Save CNF to MC0**, exit, then power-cycle to test.

## 3. RiptOPL first start (Start → Settings, then Save Changes)

- **Devices → Start modes**:
  - USB = **Auto**
  - Network Connectivity = **Auto**
  - everything else **Off**
- **Network → Connection**: Protocol **UDPFS**, Access **Files**.
- **Network → This console**: a static address outside the router's busy range, with the router as gateway and a /24 mask.
- **Network → Server**: the PC's address. Use **Select** on the page to retry the connection.
- **Default Menu**: **ETH Games** (the whole PS2 library). The USB page holds the PS2 favourites and the PS1 games; switch pages with D-pad Left/Right. Star games with **R3** to collect them in **Favorites**.
- **Display → Screen → Video Mode**:
  - first choice: `NTSC 704x480i (HIRES, FLICKER FILTER)` (60 Hz, lines blended).
  - if the edges are cut off or it looks wrong: `NTSC 640x448i (FLICKER-FREE)`.
  - after the change, **hold** Cross to keep it; 10 seconds without input goes back to the old mode.
- Recovery at boot: hold **Triangle + Circle** to force Auto (interlaced).
- Leave a game: hold **L1+L2+R1+R2**, then press **Start+Select**.
- **System → General → IGR Path** = `mc0:/APP_RIPTOPL/RIPTOPL.ELF` makes a reset come back to the list.

## 4. A game still flickers

Highlight it, press **Triangle → Configure GSM**:
1. Set **GSM Selector** ON and **Settings Mode** Per Game.
2. Set **Forced custom display mode** to `NTSC Non Interlaced`, or `PAL Non Interlaced` for a 50 Hz game.
3. If it shakes, turn on **Emulate FIELD Flipping**. If the picture breaks (often in FMVs), turn GSM off again for that game.

Non-interlaced output stops line twitter but shows half the vertical detail. It differs per game, so note the ones that work.

## 5. PS1

Ember games show up beside PS2 games on the USB page. Ember uses the BIOS at `EMBER/bios.bin`.
POPStarter (`.VCD`) also needs the console maker's own `POPS_IOX.PAK` + `POPS.ELF` + `IOPRP252.IMG` in `USB/POPS/`.
