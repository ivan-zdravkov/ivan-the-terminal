# Rogue model: what it assumes

Numbers come from the Wowhead Forever spellbook and tooltips at the profile's level:
- Sinister Strike, Backstab, Ambush, Eviscerate, Garrote, Rupture, Slice and Dice, Expose Armor, Shank, Death Mark
- costs and cooldowns

Talent effects are coded by name in `scripts/rogue.py` (`MODELLED`) from the Forever talent text. Anything below
is an assumption, either because Wowhead doesn't publish it or because Classic data is used.

| What | Assumed | Override in profile `assume` |
|---|---|---|
| Fiery Weapon | 6 procs/min, 40 fire damage | `"fiery_ppm": 6` |
| Crusader | Classic: 1 proc/min per weapon, +100 Strength (+100 AP for a rogue) for 15 s; two weapons stack | `"crusader_ppm": 1` |
| Weapon Strength | 1 AP per point, like Agility | |
| Premeditation | off the global cooldown, needs stealth, 2 min cooldown (tooltip). Ready at a pull with chance (fight + downtime) / 120 s: about 20% for 5,000 HP chain pulls, 50% for elites | `PREMED_CD`, `premed` in `scenario()` |
| Ambush weapon swap | swapping costs no global cooldown in combat, only resets the main-hand swing timer | |
| Thrash Blade extra attack | 4% per landed hit (0% and 2% barely change the ranking) | `"thrash blade proc": 0.04` |
| Eviscerate AP scaling | 3% AP per combo point | edit `EVIS_AP` |
| Rupture AP scaling | TBC: 4/10/18/21/24% AP | edit `RUPTURE_AP` |
| Garrote AP scaling | 18% AP over the full duration | edit `GARROTE_AP` |
| Mutilate rank 2 (level 50) | rank 1's +44 (tooltip blank), so slightly understated | `mut_bonus` in `Abilities` |
| Poisons | Classic Instant Poison / Deadly Poison ranks, 20% / 30% base | `INSTANT`, `DEADLY` |
| Mob armor | 60 × level − 120 (about 3,000 at 52) | `mob_armor()` |
| Hit table | Classic: +3 levels = 9% yellow miss, 28% dual-wield white miss, 6.5% dodge, 40% glancing (−30%), −3% crit | `hit_table()` |
| Off-hand | 50% damage × (1 + 50% per Dual Wield Specialization rank) | |
| Hack and Slash | per hand: sword/axe extra main-hand attack, dagger/fist crit, mace armor ignore | |
| Shank | on the global cooldown, can't miss or be dodged, off-hand 50% damage | |
| Riposte disarm | the mob deals 50% damage for 6 s | |
| Death Mark | stores attack damage (bleeds ×2, not poisons) and deals it after 6 s, up to the tooltip's cap | |
| Player | finishers by hand after 0.3 s reaction; the macro is pressed every global cooldown | `react` in `Sim.fight` |

## Scenarios
- **Open world:**
  - same-level 3,500 HP mob, rogue in front (parry possible, no Backstab)
  - stealth opener from behind (Ambush, Garrote, Cheap Shot)
  - chain pulling (Remorseless Attacks on the first builder), no long cooldowns
  - Eviscerate early when it would kill
- **Elite** (`--kinds elite`):
  - same-level 11,000 HP elite (`--hp`), rogue in front, stealth opener from behind
  - Blade Flurry and Adrenaline Rush at every pull, which is optimistic for Adrenaline Rush builds when elites come
    more often than its cooldown
  - Slice and Dice, Rupture or Expose Armor kept up as well as plain Eviscerate
- **Dungeon:**
  - boss 3 levels higher, rogue behind it, 90 s fight
  - Adrenaline Rush and Blade Flurry at the pull, no stealth opener
  - no raid debuffs: "Expose kept up" assumes no warrior is stacking Sunder Armor, which doesn't stack with
    Expose Armor and is bigger (2,250 at 5 stacks)
- **Immune runs:**
  - no poisons: no poison damage, and no bonus for Mutilate's poisoned-target +50%
  - no bleeds: no Garrote or Rupture damage

## Not modelled
- Cold Blood, Preparation, Kidney Shot, Evasion and Sprint (cooldowns)
- Crusader buffs carried from one open-world kill into the next
- Talents without damage effects (stealth, Sap, Kick)
- Trinkets, group buffs, Windfury, crowd control, movement and multiple targets (Blade Flurry's cleave)

## Verify in game
Shank's global cooldown, the Thrash Blade proc rate, Fiery Weapon's and Crusader's rates, Mutilate rank 2's bonus,
and whether Premeditation and `/equipslot` fire on the same press as the opener. Correct the
model when Ivan reports combat-log numbers.
