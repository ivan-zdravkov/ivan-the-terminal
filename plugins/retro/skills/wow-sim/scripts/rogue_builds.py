"""Rogue build archetypes (talent priority lists) and the single-button macro variants tried for each.

Each archetype is a priority list spent legally by wowhead.allocate(); the player's own links can be added as
fixed builds. Macros follow Ivan's rules: one button (`/cast [combat] Shank`, `/cast Riposte`, an opener or early
finisher `/castsequence`, a fallback builder), no modifier keys, finishers pressed by hand (`finish`).
"""

COMBAT_CORE = [("Precision", 3), ("Efficient Strikes", 2), ("Coup de Grace", 3), ("Deflection", 3), ("Riposte", 1),
               ("Composure", 2), ("Lightning Reflexes", 1), ("Aggression", 3), ("Flawless Execution", 1), ("Weapon Expertise", 2),
               ("Dual Wield Specialization", 2), ("Hack and Slash", 5), ("Blade Flurry", 1)]
SUB_HEMO = [("Opportunity", 5), ("Setup", 3), ("Dirty Deeds", 2), ("Serrated Blades", 3), ("Initiative", 3),
            ("Ghostly Strike", 1), ("Camouflage", 3), ("Hemorrhage", 1)]

ARCHETYPES = {
    # Combat swords/axes: Sinister Strike, Flash of Steel Shank, Adrenaline Rush; Assassination crit on top.
    "combat-ss": dict(builder="Sinister Strike", talents=COMBAT_CORE + [
        ("Flash of Steel", 5), ("Adrenaline Rush", 1), ("Malice", 5), ("Remorseless Attacks", 2),
        ("Ruthlessness", 3), ("Lethality", 2), ("Improved Slice and Dice", 3), ("Setup", 3)]),
    # Same, but Seal Fate + Relentless Strikes instead of Flash of Steel / Adrenaline Rush.
    "combat-ss-sealfate": dict(builder="Sinister Strike", talents=[
        ("Malice", 5), ("Ruthlessness", 3), ("Remorseless Attacks", 2), ("Lethality", 2), ("Improved Slice and Dice", 3),
        ("Improved Poisons", 5), ("Relentless Strikes", 5), ("Seal Fate", 3)] + COMBAT_CORE),
    # Combat daggers + Subtlety Hemorrhage (Ivan's current shape).
    "hemo-combat": dict(builder="Hemorrhage", talents=COMBAT_CORE[:11] + SUB_HEMO + [
        ("Hack and Slash", 5), ("Blade Flurry", 1), ("Lightning Reflexes", 5)]),
    # Same without Deflection/Riposte: the points go to Lightning Reflexes (dodge feeds Setup).
    "hemo-combat-noriposte": dict(builder="Hemorrhage", talents=[t for t in COMBAT_CORE[:11] if t[0] not in (
        "Deflection", "Riposte")] + [("Lightning Reflexes", 5)] + SUB_HEMO + [("Hack and Slash", 5), ("Blade Flurry", 1), ("Endurance", 2)]),
    # Boot Knife: Shank gives 2 combo points every cooldown.
    "bootknife": dict(builder="Hemorrhage", talents=SUB_HEMO + [
        ("Elusiveness", 2), ("Preparation", 1), ("Heightened Senses", 2), ("Master of Deception", 3),
        ("Boot Knife", 5)] + COMBAT_CORE[:11] + [("Lightning Reflexes", 5)]),
    # Deep Subtlety: Boot Knife + Death Mark.
    "deathmark": dict(builder="Hemorrhage", talents=SUB_HEMO + [
        ("Elusiveness", 2), ("Preparation", 1), ("Heightened Senses", 2), ("Master of Deception", 3),
        ("Boot Knife", 5), ("Death Mark", 1)] + COMBAT_CORE[:11] + [("Lightning Reflexes", 5)]),
    # Mutilate + Seal Fate + Improved Expose Armor (daggers in both hands).
    # Combat daggers: Backstab from behind (Puncturing Wounds), Sinister Strike from the front, Expose Armor kept up.
    "combat-daggers": dict(builder="Sinister Strike", talents=[
        ("Coup de Grace", 3), ("Efficient Strikes", 2), ("Puncturing Wounds", 3), ("Precision", 3),
        ("Composure", 2), ("Endurance", 2), ("Aggression", 3), ("Flawless Execution", 1), ("Weapon Expertise", 2),
        ("Dual Wield Specialization", 2), ("Hack and Slash", 5), ("Blade Flurry", 1), ("Flash of Steel", 5),
        ("Adrenaline Rush", 1), ("Malice", 5), ("Remorseless Attacks", 2), ("Improved Expose Armor", 2),
        ("Lethality", 2), ("Improved Slice and Dice", 3), ("Vigor", 2)]),
    "mutilate": dict(builder="Mutilate", talents=[
        ("Malice", 5), ("Ruthlessness", 3), ("Improved Expose Armor", 2), ("Remorseless Attacks", 2),
        ("Lethality", 2), ("Vigor", 1), ("Improved Poisons", 5), ("Relentless Strikes", 5), ("Venom", 1),
        ("Seal Fate", 3), ("Cold Blood", 1), ("Mutilate", 1), ("Opportunity", 5), ("Setup", 3),
        ("Lightning Reflexes", 5), ("Puncturing Wounds", 3), ("Precision", 3), ("Vigor", 2)]),
}

WEAPON_PAIRS = "all"   # every legal main/off-hand pair from the profile; Mutilate keeps dagger/dagger only


def macros(arch, ranks, scen_kind):
    """{label: macro spec} for an archetype's builder and talents."""
    b = ARCHETYPES[arch]["builder"]
    top = [("cast", "Shank")] + ([("cast", "Riposte")] if ranks.get("Riposte") else [])
    fin_cp = 4 if ranks.get("Seal Fate") or b == "Mutilate" else 5
    evis = [("Eviscerate", fin_cp)]
    if ranks.get("Death Mark"):
        evis = [("Death Mark", 5, "ready")] + evis
    out = {"spam": dict(lines=top + [("cast", b)], finish=evis)}
    if scen_kind == "open":
        out["Cheap Shot opener"] = dict(lines=top + [("seq", ["Cheap Shot"]), ("cast", b)], finish=evis)
        out["Garrote opener"] = dict(lines=top + [("seq", ["Garrote"]), ("cast", b)], finish=evis)
        out["Ambush opener"] = dict(lines=top + [("seq", ["Ambush"]), ("cast", b)], finish=evis)
        if ranks.get("Ghostly Strike"):
            out["GS, Garrote"] = dict(lines=top + [("seq", ["Ghostly Strike", "Garrote"]), ("cast", b)], finish=evis)
        out["early SnD"] = dict(lines=top + [("seq", [b, "Slice and Dice"]), ("cast", b)], finish=evis)
    else:
        out["SnD kept up"] = dict(lines=top + [("cast", b)], finish=[("Slice and Dice", 1, "down")] + evis)
        if ranks.get("Hemorrhage") or ranks.get("Serrated Blades"):
            out["Rupture kept up"] = dict(lines=top + [("cast", b)], finish=[("Rupture", 5, "down")] + evis)
        if b != "Mutilate":
            out["Backstab"] = dict(lines=top + [("cast", "Backstab"), ("cast", b)], finish=evis)
    if ranks.get("Improved Expose Armor"):
        out["Expose at 5"] = dict(lines=top + [("seq", [b, b, "Expose Armor"]), ("cast", b)], finish=evis)
    if scen_kind != "open":
        keep_ea = [("Expose Armor", 5, "down")] + evis
        out["Expose kept up"] = dict(lines=top + [("cast", b)], finish=keep_ea)
        if b != "Mutilate":
            out["Backstab, Expose kept up"] = dict(lines=top + [("cast", "Backstab"), ("cast", b)], finish=keep_ea)
    return out
