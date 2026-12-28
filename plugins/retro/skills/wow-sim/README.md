# wow-sim

Simulate **WoW: Forever** (Classic+) builds the way you actually play them: one macro button plus finishers pressed
by hand. It reads Forever's current talents and spellbook from the Wowhead talent calculator, so reworked talents
like Shank, Hack and Slash, Boot Knife and Death Mark are modelled as they are now, not as in 2006.

```text
itt run wow-sim armory <armory link>   # stats, gear, enchants and talents from the Blizzard armory
itt run wow-sim profile                # check your profile: weapons from Wowhead, derived base AP and crit
itt run wow-sim compare                # rank builds x weapon pairs x macros for open world and dungeons
itt run wow-sim compare --kinds elite --hp 11000   # elites (or --kinds open --hp 5000 for bigger mobs)
itt run wow-sim build <talent link>    # one build through every macro variant
```

Replaces: spreadsheet sims and forum tier lists that don't know Forever's talents, and guessing which weapon goes in
which hand.

## What it does

| Step | What happens |
|---|---|
| Profile | Your level, talent points, attack power, crit, dodge, hit, weapons (looked up on Wowhead Forever by name), stones and poisons. The skill asks for anything missing before every run, or reads your armory page. |
| Builds | Archetypes are talent priority lists spent legally at your point total (tier gates, prerequisites), plus your own talent-calc links. |
| Weapons | Every legal main-hand/off-hand pair. Mutilate needs two daggers; Ambush, Backstab and the Hemorrhage/Ghostly Strike dagger bonus need a main-hand dagger. |
| Macros | Variants per build: plain builder spam, stealth openers (Ambush, Garrote, Cheap Shot, Ghostly Strike → Garrote, with Premeditation on the same press when talented), early Slice and Dice, Expose Armor at 5 points, and for elites and dungeons Slice and Dice, Rupture or Expose Armor kept up. Always one button with `/cast [combat] Shank` and `/cast Riposte`, never modifier keys. A dagger kept in the bag (`ambush_swap`) is swapped in for Ambush and back with `/equipslot`. A macro spec can also hold a repeating castsequence (`("loop", [builder, builder, "Eviscerate"])`), which waits on its current step while the lines below it still fire. |
| Monte Carlo | 500 open-world kills (3,500 HP mob of your level by default, `--hp` to change it, in front of you, stealth opener, chain pulling), 200 elite kills (11,000 HP, cooldowns at the pull) and 40 dungeon boss fights (+3 levels, from behind, 90 s, cooldowns at the pull). |
| Output | Time to kill ± spread, DPS and "hits taken" (survivability) per build, the best macro written out, and the same build against poison-immune and bleed-immune targets. |

Rogue is modelled today (`scripts/rogue.py`, `scripts/rogue_builds.py`). The talent/spellbook tools in
`scripts/wowhead.py` work for every class.

## Setup

Copy [config.example](config.example) to `~/.config/ivan-the-terminal/wow-sim/profile.json` and fill it in, or let
the skill do it from your answers and armory page. Wowhead data is cached in `~/.cache/ivan-the-terminal/wow-sim/`
for a week (`wowhead.py talents rogue --refresh` forces a reload).

## Assumptions

Wowhead doesn't publish some numbers, such as proc rates and some attack power coefficients. Those are listed in
[references/model.md](references/model.md), with how to override them. When the in-game combat log disagrees,
fix the model there.
