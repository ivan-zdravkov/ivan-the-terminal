---
name: emulators
description: Install, update and configure the Xbox 360 (Xenia Canary), PS3 (RPCS3) and Switch (Eden) emulators around one emulation folder - saves kept there, BIOS/keys/firmware, 1440p upscaling, 60 fps patches and mods - and add games to Steam + Apollo. Use when Ivan sets up or updates emulators, asks where emulator saves/ROMs live, or wants a console game in Steam or Moonlight.
compatibility: Windows (official Windows builds, junctions, Apollo). Config and tests are portable Python.
---

# Emulators

Replaces: EmuDeck / RetroBat-style installers and Steam ROM Manager; hand-editing three emulators' configs.
Config: `~/.config/ivan-the-terminal/emulators.conf` (template: `config.example`). The emulation folder is the source of truth; emulators only point at it, so a reinstall never touches ROMs or saves.

1. Update or install the emulators (latest official release, verified where a checksum is published; settings kept):
   `itt run emulators install [xenia rpcs3 eden]`
2. Wire them to the emulation folder (safe to re-run after any change to the config or the folder):
   `itt run emulators setup [xenia rpcs3 eden]`
   - Saves: Xenia `content_root` → `saves/xbox360`; RPCS3 `dev_hdd0/home/00000001/savedata` and Eden `nand/user/save` are junctions to `saves/ps3` and `saves/switch`. A folder that already holds saves is never replaced: setup stops with a PROBLEM; merge it into the library by hand, with Ivan.
   - Eden gets the profile UUID that owns `saves/switch`, so old saves show up. DLC next to the ROMs loads without installing; updates don't (Eden takes their data but not their code), so setup reports each uninstalled update of a `GAME=` Switch game as a PROBLEM: Ivan installs them in Eden with File > Install Files to NAND.
   - Mods: folders in `mods/switch/<Game> [<TitleID>][mods]/` matching `SWITCH_MODS` (and not `SWITCH_MODS_SKIP`) are copied to Eden's `load/`. Patches: `XENIA_PATCH_<titleid>` / `RPCS3_PATCH_<serial>` regexes.
3. Fix each `PROBLEM`. The PS3 firmware needs RPCS3 to run once; hand Ivan the exact `--installfw` command from the output.
4. Add games to Steam + Apollo: add `GAME="<system>|<rom or PS3 folder>|<name>"` lines to the config, then
   `itt run emulators games --dry-run` (check every `note art:` names the right game), then without `--dry-run`.
   One Steam restart and one UAC prompt for the whole batch; ask first if Ivan might be playing or streaming.
5. `itt run emulators status` shows versions and save links; `itt run emulators command "<rom>"` prints a launch line.
6. Controllers (setup does this; the pad must be connected or `SWITCH_PAD` set): Xenia reads XInput as is; RPCS3 player 1 = `XInput Pad #1`; Eden player 1 = Pro Controller bound to the pad's SDL GUID, by button position (Xbox A/bottom acts as Switch B). Eden binds by GUID, so Switch games in Apollo run `pad stream` before and `pad desk` after a stream. `itt run emulators pads` lists connected pads and GUIDs; `pad desk|stream|<guid>` switches by hand. A portable Eden-based build (its own `user\` folder next to the exe, e.g. a per-game bundle) takes `--user "<folder>\user"`: run `pad desk --user …` once with it closed, then add it with add-game `--batch` and the same `pad stream/desk --user …` prep (README: "Portable Eden builds").
7. Saves of a portable Eden-based build: with it closed, `itt run emulators saves --user "<folder>\user" [--system switch2]` backs up its `nand\user\save` (`save.bak-itt`), moves the saves into `saves/<system>` under the library's profile UUID, links the folder there and makes that UUID the build's current user. Switch 2 games go to `switch2`.
8. Always-on streaming for such a build (no cold start per stream, a Moonlight quit doesn't close it): Apollo command and resume command `stay up --user … -- <exe> <args>` (through `pythonw.exe`: no consoles on the stream), pause command and prep undo `stay pause`, added with add-game `--batch --no-steam` (README: "Always-on games"). Paused = minimized: Eden pauses itself in the background, idle priority. One kept at a time (a paused bundle holds ~9 GB RAM + 7 GB VRAM): Apollo's `global_prep_cmd` runs `stay switch`, which closes the other always-on games before any app but the Desktop starts.

For the folder layout, what each setting does and why, read `README.md`.

## Rules
- Never move, merge or delete saves without Ivan's go-ahead (asking for saves to live in the library counts for `saves --user`); back up `saves/` first if a merge is needed.
- Skip ultrawide mods (16:9 monitors). A mod made for another game version silently does nothing: compare its `exefs/<version>.pchtxt` with the installed update.
- Avoid games that have a better PC port on Steam; ask before assuming a console exclusive has none.
- Don't run the downloaded emulators headlessly from the session; ask Ivan to launch one when a first run is needed.

## Fixes
- Switch game asks to create a user, or saves are missing: `status`/`setup` again; several UUIDs in `saves/switch` need `SWITCH_PROFILE`.
- `keys`/firmware errors in Eden: `prod.keys`, `title.keys` and a `Firmware*.zip` must be under `bios/`; re-run setup after replacing them.
- Game too fast/slow after a 60 fps patch: the patch ties game speed to frame rate; turn it off in the config (`SWITCH_MODS`, `*_PATCH_*`) and re-run setup.
- Stream shows the desktop: see add-game's Fixes (Apollo virtual display + `ensure_primary`).
- Switch game crashes within seconds, or hangs on a black/blue screen with music: its update isn't in NAND (`setup eden` says which). Confirm in `%APPDATA%\eden\log\eden_log.txt` (written when Eden exits; the previous run is `.old.txt`): a mod's base-version `.pchtxt` (e.g. `1.0.0`) being applied means the base code runs. Don't chase renderer settings first.
- Switch game stuck on "Press a button on the controller you want to use" (Pokemon Let's Go): it refuses a Pro Controller when docked; add its title id to `SWITCH_HANDHELD` and re-run `setup eden` with Eden closed (it rewrites its config on exit).
- PS3/Switch game ignores the pad over Moonlight while Xenia works: Apollo's `sunshine.log` says `Gamepad 0 will be DualShock 4` (client reported a PlayStation pad). Apollo needs `gamepad = x360` in `sunshine.conf` (admin write + Apollo restart, which ends the stream).
- Always-on game misbehaves: read `<folder>\user\log\itt-stay.log` (every pause/resume/start with the window state, `HUNG`, kills) next to Apollo's `sunshine.log` and the build's `user\log\eden_log.txt`. A Lichii bundle's emulator process is `fritchii.exe` (`lichii.exe` starts it). Pad dead after a reconnect: it was started at the desk with the desk pad; close it and stream again.
- Switch game ignores the pad: during a stream run `pads`; if Moonlight's pad GUID differs from `pad stream`'s, set `SWITCH_PAD_STREAM` to it and re-run `games switch`. At the desk: `pad desk`. A PS3 game on the wrong pad: XInput slot order, the first connected pad is `#1`.
