# ivan-the-terminal

> A self-hosted copilot that lives in my terminal. Claude Code skills that keep my home infrastructure in order, my retro game library playable and streamable, my job search moving and my health on track, plus civic tools anyone can use. Each one is built to replace a subscription.

> 🆕 **[Подай глобата](https://zdravkov.dev/podai-globata)**: photograph a wrongly parked car in Bulgaria, and Claude writes the formal report to the right authority, with GPS, address, plate and the article of the law. A free, open-source Claude skill that runs on your phone. [Bulgarian page](plugins/civic/skills/podai-globata/README.md) · [English](plugins/civic/skills/podai-globata/README.en.md)

The name? Ivan the Terrible had secrets. This repo is **Ivan the Terminal**: everything that's safe to share. The secrets live in a private sibling.

## Why

- **Own the stack.** Every skill replaces a paid, ad-driven or enshittified service with something local, scriptable and mine.
- **Lean on tokens.** Skills are short, push deterministic work into scripts with terse output, and load details only on demand. ([conventions](docs/skill-authoring.md))
- **Private by construction.** Public skills are generic. Personal values are injected at runtime from a private overlay, and a multi-layer guard stops anything personal from reaching this repo.

## How it fits together

```mermaid
flowchart LR
  subgraph public["ivan-the-terminal (public)"]
    S[skills] --> B[bin/itt]
    L[leakguard]
  end
  subgraph private["ivan-the-terrible (private)"]
    P[profile + config]
    M[Claude memory]
    X[secrets<br/>sops + age]
  end
  P -- "~/.config/ivan-the-terminal" --> S
  X -- "sops exec-env" --> S
  L -. "blocks tier 1/2 data" .-> public
```

| Tier | Where | Examples |
|---|---|---|
| 0 · public | this repo | skills, scripts, docs, ideas |
| 1 · private | overlay repo | family, schedules, addresses, network topology, devices, paths |
| 2 · encrypted | overlay, sops+age | API keys, passwords, tokens |

## Leak defence in depth

| Layer | When | What |
|---|---|---|
| Claude `PreToolUse` hook | before Claude writes a file here or runs `gh pr/issue/…` | leakguard on the content |
| `pre-commit` / `commit-msg` | every commit | leakguard (staged lines, message) + gitleaks |
| `pre-push` | before anything leaves the machine | leakguard on every outgoing commit + gitleaks on full history; direct pushes to `main` refused |
| `ship-public` skill | every change | `itt ship-check` + `/security-review` before the first push |
| CI (`guard.yml`) | every PR, required to merge | leakguard (tree, every commit, PR text) with the private denylist from an encrypted secret, gitleaks, tests on Linux and Windows |
| GitHub | always | protected `main`, secret scanning + push protection, read-only Actions token, pinned actions |

[leakguard](tools/leakguard/leakguard.py) is a dependency-free Python scanner with two parts. Generic rules catch IPs, MACs, phone numbers, home paths, tailnet names, private keys, IBANs, coordinates and image EXIF. A **private denylist** covers names, places, serials, and sha256-hashed secrets, so even the denylist never stores credentials in plaintext. See [SECURITY.md](SECURITY.md).

## Plugins

| Plugin | Skill | What it does | Status |
|---|---|---|---|
| 🆕 **[civic](plugins/civic)** | **[`podai-globata`](plugins/civic/skills/podai-globata/README.md)** | Подай глобата: photos of a wrongly parked car in Bulgaria → a formal report to the right authority, from the phone ([zdravkov.dev/podai-globata](https://zdravkov.dev/podai-globata)) | ✅ |
| [foundation](plugins/foundation) | [`doctor`](plugins/foundation/skills/doctor) | health-check of the whole setup: toolchain, auth, git hooks, leak guards, overlay | ✅ |
|  | [`new-machine`](plugins/foundation/skills/new-machine) | set up or migrate the environment onto a fresh Linux or Windows machine | ✅ |
|  | [`ship-public`](plugins/foundation/skills/ship-public) | safe publishing: branch, leak scan, gitleaks, tests, security review, PR, auto-merge | ✅ |
|  | [`kaizen`](plugins/foundation/skills/kaizen) | continuous-improvement pass after every task | ✅ |
| [homelab](plugins/homelab) | [`homelab-check`](plugins/homelab/skills/homelab-check) | daily machine health check with notifications: updates, disks, SMART, mounts, services, tailnet | ✅ |
|  | [`system-updates`](plugins/homelab/skills/system-updates) | updates across every layer of an atomic Fedora / Bazzite machine | ✅ |
|  | [`tv`](plugins/homelab/skills/tv) | Android TV over adb: apps from official sources, weekly updates | ✅ |
|  | [`prep-windows11-installation-iso`](plugins/homelab/skills/prep-windows11-installation-iso) | debloated, unattended Windows 11 USB: local account, ~50 apps removed, chosen apps installed silently at first logon, keys and Git restored | ✅ |
| [career](plugins/career) | [`job-digest`](plugins/career/skills/job-digest) | headless daily run: ranked digest by email, reply drafts, LinkedIn noise archived; sends nothing else | ✅ |
| [retro](plugins/retro) | [`rom-library`](plugins/retro/skills/rom-library) | audit the ROM library: CHD/RVZ, playlists, 50 Hz, duplicates | ✅ |
|  | [`rom-sync`](plugins/retro/skills/rom-sync) | mirror systems to a device over adb or to an SD card | ✅ |
|  | [`ps2-opl`](plugins/retro/skills/ps2-opl) | a real PS2 with RiptOPL: the whole PS2 + PS1 CHD library over the network with no extra space, favourites as ZSO on the USB, covers + info page (screenshots, backgrounds, descriptions), cheats checked against each disc with 60 fps patches, FreeMcBoot autoboot, CRT flicker fixes | ✅ |
|  | [`wii-media`](plugins/retro/skills/wii-media/README.md) | series and films for WiiMC on a 4:3 CRT: what plays as-is, the rest encoded to one smooth recipe (14:9 crop of 16:9, H.264 High@3.0, ≤ 30 fps, stereo AAC), S01E01 names, torrent hole check | ✅ |
|  | [`add-game`](plugins/retro/skills/add-game/README.md) | a game's launcher → Steam non-Steam game + Apollo/Sunshine app, both with SteamGridDB art; streams on its own virtual display | ✅ |
|  | [`emulators`](plugins/retro/skills/emulators/README.md) | Xbox 360 / PS3 / Switch emulators (Xenia Canary, RPCS3, Eden) wired to one emulation folder: saves stay there, keys + firmware, 1440p, 60 fps patches and mods, games into Steam + Apollo | ✅ |
|  | [`game-graphics`](plugins/retro/skills/game-graphics/README.md) | PC games' graphics tuned to your rig and taste: fps tier per genre, FSR 4 / frame gen / OptiScaler, costly settings cut, motion blur off; written into game configs with backups, daily pass for new games | ✅ |
|  | [`retro-hunt`](plugins/retro/skills/retro-hunt/README.md) | want list from your ROM folder → OLX.bg, Bazar.bg and Facebook swept twice a day; bootlegs dropped from the photos, original boxed games within your caps (in €) emailed | ✅ |
| [health](plugins/health) | [`daily-coach`](plugins/health/skills/daily-coach) | ring/Apple Health, synced to a private repo with no hands → a tiny gamified daily plan by email; check-ins by replying, XP, seasonal recipe | ✅ |

## Use it

```bash
# as a Claude Code plugin marketplace
/plugin marketplace add ivan-zdravkov/ivan-the-terminal
/plugin install foundation@ivan-the-terminal

# or the full setup (Linux + Homebrew, or Windows + winget)
gh repo clone ivan-zdravkov/ivan-the-terminal ~/Repositories/ivan-the-terminal
python3 ~/Repositories/ivan-the-terminal/bin/itt bootstrap && itt doctor
```

Without a private overlay everything runs in generic mode. To make it yours, create your own overlay repo and point `ITT_PRIVATE_REPO` at it.

Built on Linux (Bazzite, atomic Fedora), now also at home on Windows 11, with [Claude Code](https://claude.com/claude-code). MIT licensed.
