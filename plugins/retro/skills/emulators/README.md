# emulators

One emulation folder holds your ROMs, BIOS files, mods, patches and saves. This skill installs the best current emulator for Xbox 360, PS3 and Switch, points each one at that folder, sets them to upscale to 1440p and use 60 fps patches, and adds your chosen games to Steam and Apollo (Moonlight) with art.

```text
itt run emulators install        # Xenia Canary, RPCS3, Eden: latest official Windows builds
itt run emulators setup          # saves, keys + firmware, resolution, patches, mods
itt run emulators games          # GAME= lines -> Steam + Apollo shortcuts (via add-game)
```

Replaces: EmuDeck/RetroBat-style installers, Steam ROM Manager, and configuring three emulators by hand on every new PC.

## The emulation folder

Set `EMULATION_ROOT` in `~/.config/ivan-the-terminal/emulators.conf`. Everything below lives there, so reinstalling Windows or an emulator never touches it.

| Path | Holds | Used by |
|---|---|---|
| `roms/xbox360/` | disc images (`.iso`, `.xex` folders) | Xenia |
| `roms/ps3/<Game>/` | disc folders (`PS3_GAME/PARAM.SFO`, `USRDIR/EBOOT.BIN`) | RPCS3 (also listed in its game list) |
| `roms/switch/` | base games plus their update and DLC `.nsp` files side by side | Eden (game directory; DLC loads from here, updates must be installed to NAND once) |
| `bios/**/PS3UPDAT.PUP` | PS3 system software | RPCS3 `--installfw` |
| `bios/**/prod.keys`, `title.keys`, `Firmware*.zip` | Switch keys and firmware (newest zip wins) | Eden `keys/`, `nand/system/Contents/registered/` |
| `mods/switch/<Game> [<TitleID>][mods]/<Mod>/` | Switch exefs/romfs mods, e.g. from the [Switch-Emulator-Ultrawide-FPS-Mods](https://github.com/Fl4sh9174/Switch-Emulator-Ultrawide-FPS-Mods) (unzip a game's zip there) | copied to Eden `load/<TitleID>/` |
| `saves/xbox360/` | Xenia content: `<XUID>/<TitleID>/...` + profiles | Xenia `content_root` |
| `saves/ps3/` | RPCS3 `savedata` folders (`<serial>...`) | junction from `rpcs3/dev_hdd0/home/00000001/savedata` |
| `saves/switch/` | Switch NAND `user/save`: `0000000000000000/<profile UUID>/<TitleID>/` | junction from `%APPDATA%\eden\nand\user\save` |
| `saves/switch2/` | the same layout, for Switch 2 games that come as portable Eden-based bundles | junction from each bundle's `user\nand\user\save` (`saves --system switch2`) |

Emulators install to `EMU_DIR` (default `C:\Emulators`): `xenia-canary\` (portable: config and shader cache next to the exe), `rpcs3\` (always portable) and `eden\` (its data is in `%APPDATA%\eden`).

## What setup does

| Emulator | Settings |
|---|---|
| **Xenia Canary** (Xbox 360) | `draw_resolution_scale` = `RES_SCALE` (2 → 720p becomes 1440p), fullscreen, vsync, 60 fps cap, `apply_patches`, signs in the profile found in `saves/xbox360`, enables `XENIA_PATCH_<titleid>` patches from the bundled [game-patches](https://github.com/xenia-canary/game-patches) |
| **RPCS3** (PS3) | Vulkan, resolution scale `RES_SCALE`×100 %, 16× anisotropic, frame limit Auto, fullscreen, auto-exit when the game closes (Steam/Apollo see the end), disc folders in the game list, official patch database with `RPCS3_PATCH_<serial>` patches turned on |
| **Eden** (Switch) | docked mode, resolution `SWITCH_RES_SCALE` (1.5 → 1080p becomes 1620p, downsampled to 1440p), ROM folder as game directory, keys + firmware, the profile UUID that owns `saves/switch` (so old saves appear), chosen mods; flags updates of your `GAME=` Switch games that aren't installed yet |

### Switch updates

Eden reads DLC straight from the ROM folder, but from an update it only takes the data (RomFS), not the code (ExeFS). The game then runs its original code on the update's data and crashes or hangs on a black or blue screen. So install each update once: in Eden, **File → Install Files to NAND** and pick the update `.nsp` files (several at once is fine). That copies them to `%APPDATA%\eden\nand\user\Contents`; saves aren't touched. `setup` lists the ones still missing. In the log, a mod's `.pchtxt` that matches the base version (e.g. `1.0.0.pchtxt` applied on an updated game) means the update's code isn't loaded.

Config files are edited key by key, so anything else you change in an emulator's own UI stays. Each file is backed up once as `*.itt-bak` before the first change.

### Patches and mods

- **Switch mods** are chosen by folder name: `SWITCH_MODS` (default: 60 FPS, stabilize, 1080p, no dynamic resolution, better LOD) minus `SWITCH_MODS_SKIP` (ultrawide, 120 FPS, ...). Mods the skill installed and you later deselect are removed again; mods you added yourself are left alone.
- A mod only applies to the game version in its `exefs/<version>.pchtxt`. Check that it matches the installed update.
- Some "60 FPS" patches make the game run faster instead of smoother, because the game ties speed to frame rate. The patch notes usually say so.

## Controllers

Made for Xbox-style pads (XInput), which is also what Moonlight's virtual pad is through Apollo.

| Emulator | Player 1 |
|---|---|
| Xenia | any XInput pad, nothing to set |
| RPCS3 | `XInput Pad #1`, RPCS3's XInput layout: A = ✕, B = ○, X = □, Y = △, Guide = PS |
| Eden | Pro Controller, buttons **by position**: bottom = B, right = A, left = Y, top = X (the Xbox labels differ, the feel is a Switch pad) |

Eden binds a pad by its SDL GUID, and your physical pad and Moonlight's virtual Xbox 360 pad have different ones. So Switch games in Apollo run `emulators pad stream` before the stream and `emulators pad desk` after it. `itt run emulators pads` lists connected pads with the GUID Eden sees; set `SWITCH_PAD` so the desk pad is known even when it's switched off.

### Portable Eden builds

Some Switch games come as their own Eden-based emulator bundle with a portable `user\` folder next to the exe instead of `%APPDATA%\eden`. `pad` can point at one: close it, run `itt run emulators pad desk --user "C:\Games\Game\user"` once (binds player 1 and the handheld slot to the desk pad, keeps everything else), then give its Apollo entry the switch through add-game `--batch`:

```json
[{"launcher": "C:\\Games\\Game\\game.exe", "name": "Game",
  "prep": [{"do": "\"<python.exe>\" -I \"<emulators.py>\" pad stream --user \"C:\\Games\\Game\\user\"",
            "undo": "\"<python.exe>\" -I \"<emulators.py>\" pad desk --user \"C:\\Games\\Game\\user\""}]}]
```

`SWITCH_HANDHELD` games are left alone there: they belong to the main Eden install.

A bundle keeps its saves in its own `user\nand\user\save`, under a random "Eden" profile, so uninstalling it deletes them. With the bundle closed, `itt run emulators saves --user "C:\Games\Game\user" [--system switch2]` moves them into the library:

- it copies the old folder to `save.bak-itt` next to it first, then moves each game's save to `saves/<system>/0000000000000000/<UUID>/<TitleID>/`. The UUID is the library's profile (`SWITCH_PROFILE`, or the one that owns `saves/<system>` or else `saves/switch`), so every bundle and Eden itself share one user;
- it replaces the folder with a junction to `saves/<system>` and gives the bundle's current user that UUID in `profiles.dat`, so the game finds its saves;
- a save already in the library is never overwritten: it stops and names the folder to merge by hand. Re-running is a no-op.

Use `--system switch2` for Switch 2 games, so they stay apart from the Switch library.

### Always-on games (Moonlight)

Streaming a game normally means a cold start every time: shaders, title screen, loading the save. And a quit from Moonlight closes the game. `stay` keeps a portable Eden-based build running on the host between streams instead, so the next stream drops you back where you left it, at full speed:

| Apollo hook | Command | What it does |
|---|---|---|
| app command and resume (`state-cmd` do) | `stay up --user "<folder>\user" -- "<folder>\game.exe" <args>` | returns at once (Apollo ends a session whose command runs on and then exits) and leaves the rest to a detached `stay work`. Game running and responsive: restore it, move it onto the primary display (the stream's virtual display), normal priority, focus it, and Eden carries on. Hung for 15 s: close it and start it again. Not running: start it through a Task Scheduler task (normal priority, no time limit), so it isn't Apollo's child process and a quit can't kill it, then focus its window once it appears (Eden pauses itself when it boots without focus). Before a start it turns on Eden's *pause when in background* and *mute when in background* and binds player 1 to Moonlight's pad |
| pause (`state-cmd` undo) and quit (`prep-cmd` undo) | `stay pause --user …` | minimize it (Eden pauses emulation and audio) and drop it to idle priority. It keeps its memory |

Every call into the game's window is asynchronous, so a hung game can't hang the command, and Apollo with it: Apollo waits for prep undo commands and keeps the virtual display, with the mouse trapped inside it, until they finish. Each step goes to `<folder>\user\log\itt-stay.log`, and one worker runs per game at a time (`itt-stay.lock`).

Add it through add-game `--batch` with `--no-steam`. Use `pythonw.exe`, so no console windows pop up on the stream. The game's own command comes after `--`:

```json
[{"launcher": "<pythonw.exe>", "name": "Game",
  "args": "-I \"<emulators.py>\" stay up --user \"C:\\Games\\Game\\user\" -- \"C:\\Games\\Game\\game.exe\" -f -g \"C:\\Games\\Game\\games\\game.nup\"",
  "prep": [{"do": "", "undo": "\"<pythonw.exe>\" -I \"<emulators.py>\" stay pause --user \"C:\\Games\\Game\\user\""}],
  "state": [{"do": "\"<pythonw.exe>\" <the same arguments as args>",
             "undo": "\"<pythonw.exe>\" -I \"<emulators.py>\" stay pause --user \"C:\\Games\\Game\\user\""}]}]
```

- The pad stays bound to Moonlight's virtual pad, since Eden only reads bindings at start, and it picks the pad up again on every reconnect. To play at the desk: close the game, `pad desk --user …`, start it from Steam.
- To really close it: quit from the game's own menu, or close it at the host. The scheduled task ends with it.
- After a reboot the first stream is a cold start again.

A paused game still holds its memory (a Switch 2 bundle: about 9 GB of RAM and 7 GB of VRAM), so only one stays at a time. Make `stay switch` Apollo's global prep command (`sunshine.conf`, admin write, then restart Apollo):

```text
global_prep_cmd = [{"do": "\"<pythonw.exe>\" -I \"<emulators.py>\" stay switch", "undo": "", "elevated": false}]
```

Before any app starts it reads `apps.json` and closes every running always-on game except the one being launched (it knows which from Apollo's `APOLLO_APP_UUID`). Resuming the paused game keeps it; launching any other game, Steam Big Picture included, closes it; a Desktop stream (no command) leaves it alone. Closing it is the same as an Apollo quit before: unsaved progress is lost.

## Games in Steam and Apollo

```text
GAME="xbox360|Some Game (USA).iso|Some Game"
GAME="ps3|Some Collection|Some Collection"
GAME="switch|Some Game [0100000000000000][v0].nsp|Some Game|<optional steamgriddb id>"
```

`games` builds the command line for each emulator (Eden `-f -g <rom>`, RPCS3 `--no-gui <EBOOT.BIN>`, Xenia `<iso>`) and hands the list to [add-game](../add-game/README.md) in one batch: one Steam restart and one UAC prompt, SteamGridDB art, Apollo virtual display. `--dry-run` shows the art matches first. The name is what Steam shows and what the art search uses, so prefer the store title.

## Safety

- **Downloads** come from each project's official releases: Xenia Canary's GitHub releases, RPCS3's `rpcs3-binaries-win` (checked against its `.sha256`), and Eden's own Forgejo (`git.eden-emu.dev`). Zip entries with absolute or `..` paths are refused.
- **Saves are never overwritten.** If an emulator's save folder already holds data, setup stops and tells you to merge it into `saves/` yourself. Only `saves --user` moves saves, after a backup, and only into folders that don't exist yet.
- **No game files are touched.** The ROM folder is only read.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `PS3 firmware not installed` | run the printed `rpcs3.exe --installfw "...PS3UPDAT.PUP"` once |
| Eden asks for a user, or a game shows no saves | the save folder must contain exactly one profile UUID, or set `SWITCH_PROFILE` |
| `already holds data` | the emulator has saves outside the library: copy them into `saves/<system>/`, delete the old folder, re-run setup |
| A 60 fps mod does nothing | the mod is for another game version; see its `.pchtxt` file names |
| Game runs at double speed | the 60 fps patch ties game speed to frame rate; take it out of the config and re-run setup |
| Steam art wrong | set the SteamGridDB id as the fourth `GAME=` field |
| Switch game crashes after a few seconds, or hangs on a black/blue screen while music plays | its update isn't installed to NAND (see Switch updates); `setup eden` names it |
| `Install Files to NAND` says one file failed | try that file again on its own; check it with `setup eden` afterwards |
| Pokemon Let's Go stuck on "Press a button on the controller you want to use" | it doesn't accept a Pro Controller when docked: add its title id to `SWITCH_HANDHELD` (handheld mode, button throws, 2× = 1440p) and re-run `setup eden` with Eden closed |
| Switch game doesn't react to the pad | at the desk: `emulators pad desk`. While streaming: run `emulators pads` inside the stream session; if Moonlight's pad shows another GUID, put it in `SWITCH_PAD_STREAM`, quit the game from Moonlight and start it again (its prep reads the config). Duo's virtual pad (HIDMaestro) is `030000005e0400008e02000010017801`, not Apollo's `...14017801`. Duo hides a session's pads from other sessions, so `pads` on the host desktop won't list it |
| Over Moonlight a PS3 or Switch game ignores the pad (Xbox 360 games work) | Apollo made a DualShock 4 (its log: `Gamepad 0 will be DualShock 4 controller`), which isn't XInput. Set `gamepad = x360` in Apollo's `sunshine.conf` (the prep-windows11 skill's Apollo step does) and restart Apollo |
| PS3 game listens to the wrong pad | RPCS3 uses the first XInput slot; switch the other pad off |
