---
name: wow-sim
description: Simulate WoW Forever (Classic+) builds and one-button macros from the live Wowhead talent calculator and spellbook - grills for gear and stats first, then ranks talent builds x weapon pairs x macros for open-world kill speed/survivability and dungeon dps, with poison/bleed-immune checks. Use when Ivan asks about a build, talents, macro, rotation, weapons or "which is better" in WoW Forever.
---

# WoW sim

Replaces: guessing from forum spreadsheets and sims that don't know Forever's reworked talents.
Private: `~/.config/ivan-the-terminal/wow-sim/profile.json` (template `config.example`): stats, weapons,
builds, preferences. Rogue is modelled. Other classes: write `<class>.py` + `<class>_builds.py` alike.

## 1. Grill first, every time
Before any sim, confirm the profile is current. Ask (AskUserQuestion, one round) whatever is missing or stale:
- level, and talent points if they differ (legacy points)
- best weapons by name, enchants, stones and poisons
- attack power, crit, dodge and +hit from gear

If there's an armory link, read it first: `itt run wow-sim armory <url>` gives level, AP, crit, dodge, parry,
hit items, gear, enchants and talents. Only ask what it can't answer.
Write the answers to the profile. `itt run wow-sim profile` checks it: it looks the weapons up on Wowhead and
derives base AP and crit.

## 2. Know the current game
- `wowhead.py talents rogue` lists the trees with tiers, prerequisites and max-rank text.
- `wowhead.py spells rogue --level N --costs` lists the spellbook at that level, with cost and cooldown.
- `wowhead.py decode <link>` validates a build link.

Talents and spells change between patches. If a talent's text differs from its effect in `scripts/rogue.py`, fix
the model first. The report lists talents the model doesn't cover.

## 3. Simulate
- `itt run wow-sim compare` runs every archetype in `scripts/rogue_builds.py` plus the profile's own build links.
  It ranks them over every legal weapon pair, keeps the best two pairs, then tries every macro variant on them.
  The poison- and bleed-immune checks run last. Takes about 20 s per scenario.
- `--kinds open,elite,dungeon` picks the scenarios (default `open,dungeon`) and `--hp N` sets the open-world or
  elite mob's health. Ask for the health of the mobs Ivan actually fights.
- `itt run wow-sim build <link> [--mh X --oh Y] [--kinds ...] [--hp N]` runs one build through every macro variant.
  Use it to compare off-hands: `compare` picks pairs on a cheap first pass.
- `ambush_swap` in the profile names a dagger kept in the bag. Ambush macros swap it in for the opener and back
  (`/equipslot`), as long as it isn't one of the equipped pair.
- Assumptions to state in the answer:
  - open world: 3,500 HP mob of your level, in front of you, stealth opener allowed, chain pulling
  - elite: 11,000 HP same-level elite, in front of you, stealth opener, Blade Flurry and Adrenaline Rush at every
    pull. That flatters Adrenaline Rush builds; check them with cooldowns off before recommending one.
  - dungeon: boss 3 levels higher, you behind it, 90 s fight, cooldowns used at the pull
  - "Hits taken" is the survivability measure.
  - Proc rates and coefficients that Wowhead doesn't publish are listed in `references/model.md`. Rerun with
    `"assume"` overrides in the profile to test them.

## 4. Answer
- **Per playstyle:**
  - the build link
  - the weapons for each hand
  - the macro text and which finishers to press by hand
  - time to kill, DPS and hits taken (open world) or DPS (dungeon)
  - the runner-up and why it lost
- **Respect the profile's preferences:** one button, no modifier keys, finishers by hand. Prefer deterministic
  builds when the difference is within noise (±2%).
- **Name what isn't modelled:**
  - talents the report lists as not covered
  - cooldowns left unused in the open world
  - in-game checks that are still pending (`references/model.md` → Verify in game)
- Save the conclusion to private memory. Ship model fixes via ship-public.

## Macro rules (WoW Classic macro semantics)
- `/cast X` lines run top to bottom. A line that fails (on cooldown, not usable) falls through to the next one.
  A line that succeeds takes the global cooldown, so the lines after it fail.
- `/cast [combat] Shank` keeps Shank from breaking stealth.
- `/castsequence reset=target` advances only on a successful cast. Pad it with the builder so it doesn't loop
  back to the opener during the fight.
- Ivan presses finishers himself: Eviscerate at 5 combo points, or early when it would kill.
