#!/usr/bin/env python3
"""Rogue model for WoW: Forever: talents by name, abilities parsed from the Wowhead spellbook, and a Monte Carlo
sim of a single-button macro plus manually pressed finishers.

The macro is what the player spams: `/cast [combat] Shank`, `/cast Riposte`, a once-per-target `/castsequence`
(opener, early finishers) and a fallback builder. Finishers outside the macro (Eviscerate, Death Mark, Rupture,
SnD refresh) are pressed by hand after a reaction delay, as listed in `finish`.
"""
import random
import re
import statistics

import wowhead

# Classic values: poisons are items, so Wowhead's spellbook doesn't list them. (level, min, max) / (level, total/12 s)
INSTANT = [(20, 19, 25), (28, 30, 38), (36, 44, 56), (44, 67, 85), (52, 92, 120), (60, 112, 148)]
DEADLY = [(30, 36), (38, 52), (46, 80), (54, 108), (60, 136)]
STONES = {"dense": 8, "solid": 6, "heavy": 4, "none": 0}
ENCHANT_PPM = {"fiery": (6.0, 40)}          # assumed: classic Fiery Weapon, ~6 procs/min, 40 fire damage
CRUSADER = (1.0, 100, 15.0)                   # classic: 1 proc/min, +100 Strength (= AP for rogues) for 15 s
PREMED_CD = 120.0                             # Forever tooltip: 2 min cooldown
ITEM_PROCS = {"thrash blade": 0.04}           # assumed chance per landed hit for one extra attack
RUPTURE_AP = [0.04, 0.10, 0.18, 0.21, 0.24]   # assumed TBC coefficients; tooltip says only "increased by AP"
EVIS_AP = 0.03                                # assumed per combo point
GARROTE_AP = 0.18                             # assumed over the full duration

MODELLED = {
    "Remorseless Attacks", "Malice", "Ruthlessness", "Improved Expose Armor", "Improved Slice and Dice", "Vigor",
    "Blood Splatter", "Lethality", "Vile Poisons", "Improved Poisons", "Relentless Strikes", "Venom", "Seal Fate",
    "Mutilate", "Coup de Grace", "Efficient Strikes", "Lightning Reflexes", "Puncturing Wounds", "Deflection",
    "Precision", "Riposte", "Composure", "Flawless Execution", "Weapon Expertise", "Aggression",
    "Dual Wield Specialization", "Blade Flurry", "Hack and Slash", "Flash of Steel", "Adrenaline Rush", "Setup",
    "Opportunity", "Dirty Deeds", "Improved Ambush", "Initiative", "Serrated Blades", "Ghostly Strike",
    "Hemorrhage", "Boot Knife", "Death Mark", "Premeditation",
}
FINISHERS = {"Eviscerate", "Slice and Dice", "Expose Armor", "Rupture", "Death Mark", "Kidney Shot"}
OFF_GCD = {"Premeditation"}


def _num(pattern, text, default, cast=float):
    m = re.search(pattern, text or "", re.S)
    return cast(m.group(1)) if m else default


class Abilities:
    """Numbers for the highest rank at `level`, parsed from the spellbook; defaults are level-52 values."""

    def __init__(self, level):
        book = wowhead.spellbook("rogue", level)
        self.warnings = []

        def text(name):
            return book.get(name, {}).get("text", "")

        def cost(name, default, cd_default=None):
            if name not in book:
                return default, cd_default
            c, cd = wowhead.cost_cd(book[name]["id"])
            return (c if c is not None else default), (cd if cd is not None else cd_default)

        self.ss_bonus = _num(r"causes (\d+) damage in addition", text("Sinister Strike"), 52)
        self.ss_cost, _ = cost("Sinister Strike", 45)
        self.bs_pct, self.bs_bonus = (_num(r"(\d+)% weapon damage plus", text("Backstab"), 150) / 100,
                                      _num(r"weapon damage plus (\d+)", text("Backstab"), 110))
        self.bs_cost, _ = cost("Backstab", 60)
        self.amb_pct, self.amb_bonus = (_num(r"(\d+)% weapon damage plus", text("Ambush"), 250) / 100,
                                        _num(r"weapon damage plus (\d+)", text("Ambush"), 230))
        self.amb_cost, _ = cost("Ambush", 60)
        ev = text("Eviscerate")
        self.ev_lo = _num(r"1 point\s*:\s*\[([\d.]+)", ev, 37.5)
        self.ev_per = _num(r"1 point\s*:\s*\[[\d.]+ \+ \(([\d.]+)", ev, 122)
        self.ev_hi = _num(r"\]-\[([\d.]+)", ev, 112.5)
        self.ev_cost, _ = cost("Eviscerate", 35)
        self.gar_total = _num(r"causing (\d+) damage over", text("Garrote"), 522)
        self.gar_cost, _ = cost("Garrote", 50)
        self.snd_haste = _num(r"attack speed by (\d+)%", text("Slice and Dice"), 30) / 100
        self.snd_cost, _ = cost("Slice and Dice", 25)
        self.ea_per = _num(r"1 point\s*:\s*(\d+) Armor", text("Expose Armor"), 360)
        self.ea_cost, _ = cost("Expose Armor", 25)
        rup = text("Rupture")
        self.rup = []   # (total damage, duration) per combo point
        for n in range(1, 6):
            m = re.search(rf"{n} points?\s*:\s*\[\(([\d.]+)\)\s*\*\s*\((\d+).*?over \[\((\d+)", rup)
            self.rup.append((float(m.group(1)) * int(m.group(2)), int(m.group(3))) if m else
                            ((30.89 + 4.89 * (n - 1)) * (3 + n), 6 + 2 * n))
        self.rup_cost, _ = cost("Rupture", 25)
        sh = text("Shank")
        self.shank_energy = _num(r"generating (\d+) Energy", sh, 25)
        self.shank_cost, self.shank_cd = cost("Shank", 5, 10.0)
        self.has_shank = "Shank" in book
        dm = text("Death Mark")
        self.dm_base = _num(r"1 point\s*:\s*12% stored, \[\(\((\d+)", dm, 98)
        self.dm_per = _num(r"1 point\s*:\s*12% stored, \[\(\(\d+ \+ (\d+)", dm, 158)
        self.dm_cost, self.dm_cd = cost("Death Mark", 25, 10.0)
        self.cs_cost, _ = cost("Cheap Shot", 60)
        self.mut_bonus = 44   # rank 2 (level 50) tooltip is blank on Wowhead; rank 1's +44 used
        self.mut_cost = 60
        self.hemo_cost, self.gs_cost, self.gs_cd = 35, 40, 20.0
        self.rip_cost, self.rip_cd = 10, 6.0
        self.ip = max((p for p in INSTANT if p[0] <= level), default=None)
        self.dp = max((p for p in DEADLY if p[0] <= level), default=None)
        if not ev:
            self.warnings.append("Eviscerate text not found; level-52 defaults used")


def mob_armor(level):
    return 60 * level - 120   # assumed: ~3000 at 52, ~3660 at 63


class Weapon:
    def __init__(self, w, stone, enchant, assume=None):
        assume = assume or {}
        self.name = w["name"]
        self.lo, self.hi, self.speed, self.type = w["min"], w["max"], w["speed"], w.get("type", "sword")
        self.agi, self.ap = w.get("agility", 0), w.get("attack_power", 0) + w.get("strength", 0)
        self.stone = STONES.get(stone, 0)
        ppm, dmg = ENCHANT_PPM.get((enchant or "").lower(), (0, 0))
        ppm = assume.get(f"{(enchant or '').lower()}_ppm", ppm)
        self.fiery = (ppm * self.speed / 60, dmg)
        crus = (enchant or "").lower() == "crusader"
        self.crusader = assume.get("crusader_ppm", CRUSADER[0]) * self.speed / 60 if crus else 0.0
        self.extra = assume.get(f"{self.name.lower()} proc", ITEM_PROCS.get(self.name.lower(), 0.0))

    def roll(self, rng, ap):
        return rng.uniform(self.lo, self.hi) + self.stone + ap / 14 * self.speed


def scenario(kind, level, hp=None):
    """Open world: same-level mob in front of you, 3500 HP, stealth opener allowed, chain pulling.
    Elite: same-level elite, 11000 HP, stealth opener, Blade Flurry/Adrenaline Rush at the pull.
    Dungeon: boss +3 levels, behind it, long fight, cooldowns at the pull.
    premed: chance that Premeditation's cooldown is ready at the pull (rough fight + downtime over 2 min)."""
    if kind == "open":
        hp = hp or 3500
        return dict(kind=kind, mob_level=level, hp=hp, behind=False, stealth=True, chain=True, duration=None,
                    mob_swing=2.0, cooldowns=False, premed=min(1.0, (hp / 400 + 15) / PREMED_CD))
    if kind == "elite":
        hp = hp or 11000
        return dict(kind=kind, mob_level=level, hp=hp, behind=False, stealth=True, chain=False, duration=None,
                    mob_swing=2.0, cooldowns=True, premed=min(1.0, (hp / 350 + 30) / PREMED_CD))
    return dict(kind=kind, mob_level=level + 3, hp=None, behind=True, stealth=False, chain=False, duration=90.0,
                mob_swing=2.0, cooldowns=True, premed=0.0)


def hit_table(player_level, mob_level, hit_bonus, expertise):
    sd = max(0, 5 * (mob_level - player_level))
    ymiss = 5 + 0.1 * sd if sd <= 10 else 6 + 0.4 * (sd - 10) + 1
    ymiss = max(0.0, ymiss - hit_bonus) / 100
    return dict(ymiss=ymiss, wmiss=min(1, ymiss + 0.19), dodge=max(0, 5 + 0.1 * sd - expertise) / 100,
                parry=max(0, 5 + 0.1 * sd - expertise) / 100, glance=(10 + 2 * sd) / 100,
                glance_pen=(5 + sd * 5 / 3) / 100, crit_sup=0.2 * sd / 100)


class Sim:
    def __init__(self, profile, ranks, mh, oh, macro, scen, abilities, poisons=True, bleeds=True, seed=1,
                 opener_mh=None):
        self.p, self.r, self.mh, self.oh, self.m, self.s, self.a = profile, ranks, mh, oh, macro, scen, abilities
        self.main_mh, self.opener_mh = mh, opener_mh   # opener_mh: dagger swapped in for Ambush, then back
        self.poisons_ok, self.bleeds_ok = poisons, bleeds
        self.rng = random.Random(seed)
        R = lambda n: ranks.get(n, 0)  # noqa: E731
        self.R = R
        lvl = profile["level"]
        self.ap = self.ap0 = profile["base_ap"] + mh.agi + oh.agi + mh.ap + oh.ap
        agi_per_crit = 29 * lvl / 60
        self.crit = (profile["base_crit"] + (mh.agi + oh.agi) / agi_per_crit + R("Malice")) / 100
        self.ht = hit_table(lvl, scen["mob_level"], profile.get("hit", 0) + R("Precision"), R("Weapon Expertise"))
        self.crit -= self.ht["crit_sup"]
        self.armor = mob_armor(scen["mob_level"]) * (1 - 0.03 * R("Serrated Blades"))
        self.maxe = 100 + 5 * R("Vigor")
        self.oh_mul = 0.5 * (1 + 0.5 * R("Dual Wield Specialization"))
        self.dodge = (profile.get("dodge", 8) + R("Lightning Reflexes")) / 100
        self.parry = (5 + 2 * R("Deflection")) / 100

    # --- helpers -------------------------------------------------------------------------------------------
    def hand_crit(self, w):
        return self.crit + (self.R("Hack and Slash") / 100 if w.type in ("dagger", "fist") else 0)

    def armor_mult(self, w=None):
        a = self.armor - (self.ea_amt if self.t < self.ea_until else 0)
        if w is not None and w.type == "mace":
            a *= 1 - 0.03 * self.R("Hack and Slash")
        a = max(0.0, a)
        return 1 - a / (a + 400 + 85 * self.p["level"])

    def deal(self, dmg, kind="phys", store=1.0):
        self.dmg += dmg
        if self.t < self.dm_until and kind != "poison":
            self.dm_store += dmg * store * self.dm_rate

    def poison(self, hand):
        if not self.poisons_ok:
            return
        v = self.t < self.venom_until
        chance = 0.02 * self.R("Improved Poisons") + (0.2 if v else 0)
        mult = (1 + 0.04 * self.R("Vile Poisons")) * (1.3 if v else 1)
        if hand == "mh" and self.a.ip and self.rng.random() < 0.20 + chance:
            d = self.rng.uniform(self.a.ip[1], self.a.ip[2]) * mult
            self.deal(d * (1.5 if self.rng.random() < self.crit else 1), "poison")
        elif hand == "oh" and self.a.dp and self.rng.random() < 0.30 + chance:
            self.dp_stacks = min(5, self.dp_stacks + 1)
            self.dp_until = self.t + 12
            if self.dp_next <= self.t:
                self.dp_next = self.t + 3

    def on_hit(self, w, hand, extra_ok=True):
        self.poison(hand)
        if w.crusader and self.rng.random() < w.crusader:
            self.crus[hand] = self.t + CRUSADER[2]
        chance, dmg = w.fiery
        if chance and self.rng.random() < chance:
            self.deal(dmg, "spell")
        if extra_ok:
            hs = self.R("Hack and Slash") / 100 if w.type in ("sword", "axe") else 0
            if self.rng.random() < hs + w.extra:
                self.white(self.mh, "mh", extra_ok=False)

    def avoided(self, yellow, can_parry=True):
        r = self.rng.random()
        miss = self.ht["ymiss"] if yellow else self.ht["wmiss"]
        if self.t < self.stun_until:
            return r < miss
        parry = self.ht["parry"] if (can_parry and not self.s["behind"]) else 0
        return r < miss + self.ht["dodge"] + parry

    def white(self, w, hand, extra_ok=True):
        if self.avoided(False):
            return
        d = w.roll(self.rng, self.ap) * (self.oh_mul if hand == "oh" else 1) * self.armor_mult(w)
        r = self.rng.random()
        if r < self.ht["glance"]:
            d *= 1 - self.ht["glance_pen"]
        elif r < self.ht["glance"] + self.hand_crit(w):
            d *= 2
        self.deal(d)
        self.on_hit(w, hand, extra_ok)

    def strike(self, base, w, hand, bonus_crit=0.0, mult=1.0, cp=1, builder=True):
        """Yellow attack. Returns (landed, crit)."""
        if self.avoided(True):
            return False, False
        if builder and self.remorseless:
            bonus_crit += 0.2 * self.R("Remorseless Attacks")
            self.remorseless = False
        c = self.rng.random() < self.hand_crit(w) + bonus_crit
        cm = 2 + (0.1 * self.R("Lethality") if builder else 0)
        self.deal(base * mult * (cm if c else 1) * self.armor_mult(w))
        self.on_hit(w, hand)
        if cp:
            self.add_cp(cp + (1 if (c and self.rng.random() < self.R("Seal Fate") / 3) else 0))
        return True, c

    def add_cp(self, n):
        self.cp = min(5, self.cp + n)

    # --- abilities -------------------------------------------------------------------------------------------
    def cost_of(self, name):
        a, R = self.a, self.R
        fin_discount = 10 if self.boot_knife else 0
        c = {"Sinister Strike": a.ss_cost - R("Efficient Strikes") * 2.5,
             "Hemorrhage": a.hemo_cost - R("Efficient Strikes") * 2.5, "Backstab": a.bs_cost,
             "Mutilate": a.mut_cost, "Ghostly Strike": a.gs_cost, "Shank": a.shank_cost, "Riposte": a.rip_cost,
             "Garrote": a.gar_cost - 10 * R("Dirty Deeds"), "Ambush": a.amb_cost,
             "Cheap Shot": a.cs_cost - 10 * R("Dirty Deeds"),
             "Eviscerate": a.ev_cost - 15 * R("Flawless Execution") - fin_discount,
             "Slice and Dice": a.snd_cost - fin_discount, "Expose Armor": a.ea_cost - 5 * R("Improved Expose Armor")
             - fin_discount, "Rupture": a.rup_cost - fin_discount, "Death Mark": a.dm_cost - fin_discount}[name]
        if self.poised and name not in FINISHERS:
            c -= 10 + 5 * R("Composure")
        return max(0, c)

    def usable(self, name):
        t, mh, R = self.t, self.mh, self.R
        talent_needed = {"Mutilate": "Mutilate", "Hemorrhage": "Hemorrhage", "Ghostly Strike": "Ghostly Strike",
                         "Riposte": "Riposte", "Death Mark": "Death Mark"}
        if name in talent_needed and not R(talent_needed[name]):
            return False
        if name == "Premeditation":
            return bool(R("Premeditation")) and self.stealthed and t >= self.cd.get(name, 0)
        if name == "Shank" and (not self.a.has_shank or t < self.cd.get("Shank", 0) or not self.in_combat):
            return False
        if name in ("Ghostly Strike", "Riposte", "Death Mark") and t < self.cd.get(name, 0):
            return False
        if name == "Riposte" and t > self.riposte_until:
            return False
        if name in ("Backstab", "Ambush", "Mutilate") and mh.type != "dagger":
            return False
        if name == "Mutilate" and self.oh.type != "dagger":
            return False
        if name == "Backstab" and not self.s["behind"]:
            return False
        if name in ("Ambush", "Cheap Shot") and not self.stealthed:
            return False
        if name == "Ambush" and not (self.s["behind"] or self.stealthed):
            return False
        if name == "Garrote" and not (self.stealthed or t < self.gs_garrote_until):
            return False
        if name == "Garrote" and not (self.stealthed or self.s["behind"] or R("Dirty Deeds") >= 2):
            return False
        if name in FINISHERS and self.cp < 1:
            return False
        return self.energy >= self.cost_of(name)

    def cast(self, name):
        """Assumes usable(). Spends energy, triggers GCD, applies the effect."""
        a, R, mh, oh, t = self.a, self.R, self.mh, self.oh, self.t
        if name == "Premeditation":   # off the global cooldown, keeps stealth
            self.cd[name] = t + PREMED_CD
            self.add_cp(2)
            return
        self.energy -= self.cost_of(name)
        if name not in FINISHERS:
            self.poised = False
        self.gcd = t + 1.0
        self.stealthed = False
        self.in_combat = True
        if name == "Sinister Strike":
            self.strike(mh.roll(self.rng, self.ap) + a.ss_bonus, mh, "mh", mult=1 + 0.1 * R("Aggression"))
        elif name == "Hemorrhage":
            pct = 2.1 if mh.type == "dagger" else 1.45
            self.strike(mh.roll(self.rng, self.ap) * pct, mh, "mh")
            self.hemo_until = t + 15
        elif name == "Backstab":
            ok, c = self.strike(mh.roll(self.rng, self.ap) * a.bs_pct + a.bs_bonus, mh, "mh",
                                bonus_crit=0.1 * R("Puncturing Wounds"), mult=1 + 0.04 * R("Opportunity"))
            if ok and self.rng.random() < 0.15 * R("Puncturing Wounds"):
                self.add_cp(1)
        elif name == "Ambush":
            self.strike(mh.roll(self.rng, self.ap) * a.amb_pct + a.amb_bonus, mh, "mh",
                        bonus_crit=0.15 * R("Improved Ambush"), mult=1 + 0.04 * R("Opportunity"))
            if self.rng.random() < R("Initiative") / 3:
                self.add_cp(1)
            if self.mh is not self.main_mh:   # swap the main-hand weapon back: resets the swing timer
                self.mh = self.main_mh
                self.swapped = True
        elif name == "Ghostly Strike":
            pct = 1.8 if mh.type == "dagger" else 1.25
            self.strike(mh.roll(self.rng, self.ap) * pct, mh, "mh")
            self.cd[name] = t + a.gs_cd
            self.gs_dodge_until = t + 7
            self.gs_garrote_until = t + 7
        elif name == "Mutilate":
            if not self.avoided(True):
                pois = 1.5 if (t < self.dp_until and self.poisons_ok) else 1.0
                mult = pois * (1 + 0.04 * R("Opportunity"))
                bonus = 0.05 * R("Puncturing Wounds") + (0.2 * R("Remorseless Attacks") if self.remorseless else 0)
                self.remorseless = False
                crit_any = False
                for w, hand, hm in ((mh, "mh", 1.0), (oh, "oh", self.oh_mul)):
                    c = self.rng.random() < self.hand_crit(w) + bonus
                    crit_any |= c
                    cm = 2 + 0.1 * R("Lethality")
                    self.deal((w.roll(self.rng, self.ap) + a.mut_bonus) * hm * mult * (cm if c else 1)
                              * self.armor_mult(w))
                    self.on_hit(w, hand)
                self.add_cp(2 + (1 if (crit_any and self.rng.random() < R("Seal Fate") / 3) else 0))
        elif name == "Shank":
            self.energy = min(self.maxe, self.energy + a.shank_energy + 3 * R("Flash of Steel"))
            self.cd[name] = t + a.shank_cd - 0.4 * R("Flash of Steel")
            c = self.rng.random() < self.hand_crit(oh)
            self.deal(oh.roll(self.rng, self.ap) * 0.5 * self.oh_mul * (2 if c else 1) * self.armor_mult(oh))
            self.on_hit(oh, "oh")
            if R("Venom"):
                self.venom_until = t + 6
            if self.rng.random() < 0.2 * R("Boot Knife"):
                self.add_cp(2)
                self.boot_knife = True
        elif name == "Riposte":
            self.cd[name] = t + a.rip_cd
            self.riposte_until = -1
            ok, _ = self.strike(mh.roll(self.rng, self.ap) * 1.5, mh, "mh", cp=0, builder=False)
            if ok:
                self.disarm_until = t + 6
        elif name == "Garrote":
            if not self.avoided(True, can_parry=not self.stealthed_at_start):
                ticks = 6 + 3 * R("Blood Splatter")
                self.gar = [ticks, t + 3, (a.gar_total + GARROTE_AP * self.ap) / 6 * (1 + 0.04 * R("Opportunity"))]
                self.add_cp(1 + (1 if self.rng.random() < R("Initiative") / 3 else 0))
        elif name == "Cheap Shot":
            self.stun_until = t + 4
            self.add_cp(2 + (1 if self.rng.random() < R("Initiative") / 3 else 0))
        else:
            self.finisher(name)

    def finisher(self, name):
        a, R, t, n = self.a, self.R, self.t, self.cp
        self.boot_knife = False
        if name in ("Eviscerate", "Rupture", "Expose Armor") and self.avoided(True):
            return
        if name == "Eviscerate":
            base = self.rng.uniform(a.ev_lo, a.ev_hi) + a.ev_per * n + EVIS_AP * self.ap * n
            mult = (1 + 0.1 * R("Aggression")) * (1 + 0.2 / 3 * R("Coup de Grace"))
            self.deal(base * mult * (2 if self.rng.random() < self.crit else 1) * self.armor_mult(self.mh))
        elif name == "Slice and Dice":
            self.snd_until = t + (6 + 3 * n) * (1 + 0.15 * R("Improved Slice and Dice"))
        elif name == "Expose Armor":
            self.ea_until, self.ea_amt = t + 30, a.ea_per * n
        elif name == "Rupture":
            total, dur = a.rup[n - 1]
            total += RUPTURE_AP[n - 1] * self.ap
            ticks = int(dur / 2) + 3 * R("Blood Splatter")
            self.rup = [ticks, t + 2, total / (dur / 2) * (1 + 0.1 * R("Serrated Blades"))]
        elif name == "Death Mark":
            self.cd[name] = t + a.dm_cd
            cdg = 1 + 0.2 / 3 * R("Coup de Grace")
            self.dm_until, self.dm_store, self.dm_rate = t + 6, 0.0, 0.12 * n * cdg
            self.dm_cap = (a.dm_base + a.dm_per * n + 0.04 * self.ap * n) * (1 + self.crit) * 1.5 * cdg
        refund = 2 if (name == "Expose Armor" and n == 5 and R("Improved Expose Armor") >= 2) else 0
        self.cp = refund
        if self.rng.random() < 0.2 * R("Ruthlessness"):
            self.add_cp(1)
        if self.rng.random() < 0.04 * R("Relentless Strikes") * n:
            self.energy = min(self.maxe, self.energy + 25)

    # --- macro ---------------------------------------------------------------------------------------------
    def press_macro(self):
        for line in self.m["lines"]:
            kind = line[0]
            if kind == "cast":
                if self.usable(line[1]):
                    self.cast(line[1])
                    if line[1] in OFF_GCD:
                        continue
                    return True
            elif kind == "seq":
                seq = line[1]
                if self.seq_i < len(seq):
                    name = seq[self.seq_i]
                    if self.usable(name):
                        self.cast(name)
                        self.seq_i += 1
                        return True
            elif kind == "loop":   # repeating castsequence: waits on its current step, lines below still fire
                name = line[1][self.loop_i % len(line[1])]
                if self.usable(name):
                    self.cast(name)
                    self.loop_i += 1
                    return True
        return False

    def manual_finisher(self):
        """Hand-pressed finisher the player wants now, or None."""
        for rule in self.m.get("finish", []):
            name, min_cp = rule[0], rule[1]
            cond = rule[2] if len(rule) > 2 else ""
            if self.cp < min_cp:
                continue
            if cond == "ready" and self.t < self.cd.get(name, 0):
                continue
            if cond == "down" and name == "Slice and Dice" and self.t < self.snd_until - 1:
                continue
            if cond == "down" and name == "Rupture" and self.rup[0] > 0:
                continue
            if cond == "down" and name == "Expose Armor" and self.t < self.ea_until - 1:
                continue
            if name in ("Rupture",) and not self.bleeds_ok:
                continue
            return name
        # kill shot: open world, Eviscerate that would finish the mob
        if self.cp >= 2 and self.hp is not None:
            exp = (self.a.ev_lo + self.a.ev_hi) / 2 + self.a.ev_per * self.cp + EVIS_AP * self.ap * self.cp
            exp *= (1 + 0.1 * self.R("Aggression")) * (1 + 0.2 / 3 * self.R("Coup de Grace")) * self.armor_mult()
            if exp >= self.hp - self.dmg:
                return "Eviscerate"
        return None

    # --- fight -------------------------------------------------------------------------------------------------
    def fight(self, react=0.3, dt=0.05):
        s, R = self.s, self.R
        self.t, self.dmg, self.energy, self.cp, self.gcd = 0.0, 0.0, float(self.maxe), 0, 0.0
        self.hp = s["hp"]
        self.cd, self.seq_i, self.loop_i, self.poised, self.boot_knife = {}, 0, 0, True, False
        if self.rng.random() >= s.get("premed", 0):
            self.cd["Premeditation"] = float("inf")
        self.mh, self.swapped = (self.opener_mh or self.main_mh), False
        self.crus, self.ap = {"mh": -1, "oh": -1}, self.ap0
        self.stealthed = self.stealthed_at_start = bool(s["stealth"])
        self.in_combat = not self.stealthed
        self.remorseless = bool(s["chain"]) and R("Remorseless Attacks") > 0
        self.snd_until = self.ea_until = self.dp_until = self.venom_until = self.hemo_until = -1
        self.ea_amt, self.dp_stacks, self.dp_next = 0, 0, 0
        self.gs_dodge_until = self.gs_garrote_until = self.stun_until = self.disarm_until = -1
        self.riposte_until, self.dm_until, self.dm_store, self.dm_rate, self.dm_cap = -1, -1, 0.0, 0.0, 0.0
        self.gar, self.rup = [0, 0, 0], [0, 0, 0]
        ar_until = bf_until = -1
        nmh = nob = None
        nmob = 0.0
        hits_taken = 0.0
        want_since = None
        end = s["duration"] or 120.0
        while self.t < end and (self.hp is None or self.dmg < self.hp):
            t = self.t
            if self.in_combat and nmh is None:
                nmh, nob, nmob = t, t + 0.2, t + 0.3
                if s["cooldowns"]:
                    if R("Adrenaline Rush"):
                        ar_until = t + 15
                    if R("Blade Flurry"):
                        bf_until = t + 15
            if self.swapped:
                self.swapped = False
                if nmh is not None:
                    nmh = t + self.mh.speed
            self.ap = self.ap0 + sum(CRUSADER[1] for u in self.crus.values() if t < u)
            if nmh is not None:
                haste = (1 + self.a.snd_haste if t < self.snd_until else 1) * (1.2 if t < bf_until else 1)
                if t >= nmh:
                    nmh += self.mh.speed / haste
                    self.white(self.mh, "mh")
                if t >= nob:
                    nob += self.oh.speed / haste
                    self.white(self.oh, "oh")
                if t >= nmob:
                    nmob += s["mob_swing"]
                    if t >= self.stun_until:
                        dodge = self.dodge + (0.15 if t < self.gs_dodge_until else 0)
                        r = self.rng.random()
                        if r < dodge:
                            if self.rng.random() < 0.15 * R("Setup"):
                                self.add_cp(1)
                        elif r < dodge + self.parry:
                            self.riposte_until = t + 5
                        else:
                            hits_taken += 0.5 if t < self.disarm_until else 1.0
            if self.dp_stacks and t >= self.dp_next and self.dp_next:
                if t < self.dp_until:
                    v = 1.3 if t < self.venom_until else 1
                    self.deal(self.a.dp[1] / 4 * self.dp_stacks * (1 + 0.04 * R("Vile Poisons")) * v, "poison")
                    self.dp_next = t + 3
                else:
                    self.dp_stacks, self.dp_next = 0, 0
            for dot, step in ((self.gar, 3), (self.rup, 2)):
                if dot[0] > 0 and t >= dot[1]:
                    dot[0] -= 1
                    dot[1] = t + step
                    if self.bleeds_ok:
                        self.deal(dot[2] * (1.4 if t < self.hemo_until else 1), "bleed", store=2.0)
            if self.dm_until > 0 and t >= self.dm_until:
                self.dmg += min(self.dm_store, self.dm_cap)
                self.dm_until = -1
            regen = 10 * (2 if t < ar_until else 1)
            if self.in_combat or self.energy < self.maxe:
                self.energy = min(self.maxe, self.energy + regen * dt)
            if t >= self.gcd:
                fin = self.manual_finisher()
                if fin:
                    want_since = t if want_since is None else want_since
                    if t - want_since >= react and self.usable(fin):
                        self.cast(fin)
                        want_since = None
                else:
                    want_since = None
                    self.press_macro()
            self.t += dt
        dur = self.t
        return dur, self.dmg / dur, hits_taken


def run(profile, ranks, mh, oh, macro, scen, abilities, n=300, poisons=True, bleeds=True, seed=7, opener_mh=None):
    sim = Sim(profile, ranks, mh, oh, macro, scen, abilities, poisons, bleeds, seed, opener_mh)
    res = [sim.fight() for _ in range(n)]
    ttk = [r[0] for r in res]
    return dict(ttk=statistics.mean(ttk), ttk_sd=statistics.pstdev(ttk), dps=statistics.mean(r[1] for r in res),
                hits=statistics.mean(r[2] for r in res))


def unmodelled(ranks):
    return sorted(n for n, r in ranks.items() if r and n not in MODELLED)


STEALTH_ONLY = {"Ambush", "Garrote", "Cheap Shot", "Premeditation"}


def macro_text(macro, fight_len=12, swap=None):
    """Single-button macro text for a macro spec. A lone stealth opener becomes `/cast [stealth] X` plus
    `/stopmacro [stealth]`; other sequences become a castsequence padded with the fallback builder.
    swap=(dagger, main hand) adds the /equipslot lines that put the dagger in for Ambush and back after it."""
    lines = ["#showtooltip"]
    if swap:
        lines += [f"/equipslot [stealth] 16 {swap[0]}", f"/equipslot [nostealth] 16 {swap[1]}"]
    fallback = next((ln[1] for ln in reversed(macro["lines"]) if ln[0] == "cast"), None)
    stealth_seq = any(x[0] == "seq" and len(x[1]) == 1 and x[1][0] in STEALTH_ONLY for x in macro["lines"])
    for ln in macro["lines"]:
        if ln[0] == "cast" and ln[1] == "Shank":
            lines.append("/cast [combat] Shank")
        elif ln[0] == "cast" and ln[1] == fallback and any(x[0] == "seq" for x in macro["lines"]) and not stealth_seq:
            continue
        elif ln[0] == "cast" and ln[1] in STEALTH_ONLY:
            lines.append(f"/cast [stealth] {ln[1]}")
        elif ln[0] == "cast":
            lines.append(f"/cast {ln[1]}")
        elif ln[0] == "loop":
            lines.append(f"/castsequence reset=target {', '.join(ln[1])}")
        elif stealth_seq:
            lines += [f"/cast [stealth] {ln[1][0]}", "/stopmacro [stealth]"]
        else:
            seq = list(ln[1]) + ([fallback] * max(0, fight_len - len(ln[1])) if fallback else [])
            lines.append(f"/castsequence reset=target {', '.join(seq)}")
    return "\n".join(lines)

