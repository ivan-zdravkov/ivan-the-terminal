---
name: tv
description: Manage the Android / Google TV over adb - install and update sideloaded apps from official sources (Stremio, SmartTube ad-free YouTube, Tailscale, Key Mapper), open Stremio on power-on, Tailscale always-on for tailnet DNS, remote app buttons remapped; weekly updates. Use when Ivan asks about the TV, its apps or remote buttons, YouTube ads, Stremio, or the TV on Tailscale.
---

# TV

Replaces: the stock YouTube app's ads, Play Store-gated updates and the ad-filled Google TV home as the first screen.
Config: `~/.config/ivan-the-terminal/tv.conf` (template: `config.example`). The TV needs Network debugging on (Developer options).

- `itt run tv status` shows outdated or missing apps and settings drift (problems only; `-v` shows all).
- `itt run tv update [app...]` installs missing apps and updates outdated ones (`--dry-run` to preview). Checksums are verified when the source publishes them (SmartTube, Tailscale, Kodi).
- Kodi (`kodi` in `APPS`) plays local files from a USB drive with real artwork. Vendor media players often ignore embedded covers (MKV and MP4) and thumbnail a frame from each video instead. Kodi setup notes: `references/apps.md`.
- `itt run tv setup` (idempotent) gives the boot helper its permissions, makes Tailscale the always-on VPN, and keeps the `DISABLE` stock apps disabled (stock YouTube, so links open in SmartTube; undo with `adb shell pm enable <pkg>`).
- Remote app buttons (`REMAP=keymapper`): Key Mapper's key maps send them where Ivan wants (e.g. YouTube → SmartTube, Netflix/Disney+/Prime → Stremio). The firmware launches these buttons before accessibility services see them, so only Expert Mode works: a shell-user bridge that grabs the IR remote.
  It dies on every reboot. `setup` starts it, and `tv-bridge.timer` (every 3 min, silent while the TV is off) restarts it from the PC. Recording and the key maps themselves are done in the app; see `references/apps.md`.
- `itt run tv connect` connects adb. It falls back to mDNS when the TV's IP changed; then update `TV_ADB`.

The weekly update runs from `tv-update.timer`: it fires daily, but works at most once per `WEEKLY_DAYS`, so it retries while the TV is off. It skips an app that is open on screen and notifies on problems. Its last result is in `~/.local/state/ivan-the-terminal/tv/last.txt`.
Install it with `ln -sf $ITT/plugins/homelab/systemd/tv-{update,bridge}.{service,timer} ~/.config/systemd/user/ && systemctl --user enable --now tv-update.timer tv-bridge.timer`, then add both timers to `WATCH_USER_UNITS` in homelab.conf.

## First-time setup (new TV)
1. Turn on Developer options, then Network debugging, and accept the adb prompt on the TV. Reserve the TV's IP in the router.
2. Run `itt run tv update`, then `itt run tv setup`.
3. Tailscale login needs Ivan: open Tailscale on the TV (`adb shell monkey -p com.tailscale.ipn -c android.intent.category.LEANBACK_LAUNCHER 1`), press Log in, and he scans the QR code. Run `setup` again afterwards. It reports `vpn ... connected`.
4. Check DNS: `adb shell dumpsys connectivity | grep -A3 'VPN'`. The VPN's DNS should be Tailscale's quad-100 MagicDNS resolver, which forwards to the tailnet's global resolvers.

## Fixes
- `adb` unreachable: the TV is in deep standby or off, Network debugging is off after a firmware update, or the adb key was revoked. Ask Ivan to wake the TV and accept the prompt.
- Install fails with `INSTALL_FAILED_UPDATE_INCOMPATIBLE`: the signing key changed. Stop here. Never uninstall to force it; check the project's announcements first. SmartTube moved to `org.smarttube.stable` after its 2025 key leak.
- Stremio doesn't open on power-on: the helper only fires on a cold boot. Run `setup` and check `autostart`. For wake from standby, Projectivy Launcher's startup-app option covers it; ask before replacing the launcher.
- A remote app button opens its stock app or a Play Store page: the bridge isn't running (TV just booted and the PC is off, or Key Mapper was updated). Run `itt run tv setup`; `status` shows `remap:bridge`.
- Kodi opens and closes again (stuck on its splash): its log (`/sdcard/Android/data/org.xbmc.kodi/files/.kodi/temp/kodi.log`) ends in `addon '...builtin...' not installed` / `Unable to start CAddonMgr`. Kodi unpacks its built-in add-ons into the app cache, and Android trims caches when internal storage runs low. Kodi doesn't notice a partly deleted copy. Fix: `adb shell pm trim-caches 64G` (caches only; settings and library survive), then start Kodi: it unpacks a fresh copy. Keep 1 GB free on the TV (`adb shell df -h /data`).
- Kodi lists the films but none plays, and the drive is missing from the TV's inputs: the drive isn't mounted. The library stays in Kodi's database, but the log shows `Process directory '/storage/<uuid>/' does not exist` and `InputStream: Error opening`. Check `adb shell sm list-volumes all` (the films volume should be `mounted`). If it isn't, replug the drive. Once it shows `mounted`, restart Kodi (`am force-stop org.xbmc.kodi`, then launch it). The TV's own USB list fills a few seconds after the mount. If it keeps dropping, suspect the drive's power or enclosure, not Kodi.
- Picture fault (part of the screen tinted, bands, flicker): take a screenshot first (`adb exec-out screencap -p > tv.png`; in PowerShell, run it through `cmd /c`, since PowerShell's redirect corrupts binary output). A clean screenshot means Android is drawing correctly, so the fault is after it: the panel, T-con or picture processing. No app setting will fix it. Check for a firmware update (`logcat -d -s update_engine`). Then run the TV's own picture test from its Help menu. If the test image also shows the fault, it is hardware and needs service.
- Slow or apps crashing: check free space (`adb shell df -h /data`). Some TVs have a 4 GB /data, so keep 1 GB free. `pm trim-caches 64G` frees caches safely, and unused apps can be removed with `pm uninstall` (preinstalled ones with `pm uninstall --user 0 <pkg>`; restore with `cmd package install-existing <pkg>`). A running OTA (`update_engine` in `top`) also slows the TV until it finishes.
- Ads in SmartTube: update it. Its ad blocking depends on keeping up with YouTube changes, and NextDNS cannot block YouTube ads.
For sources, package names and why these apps, read `references/apps.md`.
