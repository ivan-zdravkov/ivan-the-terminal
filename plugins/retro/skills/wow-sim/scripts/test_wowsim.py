"""Tests for wow-sim: talent link decode/encode/allocate on a tiny fixture tree, and the rogue macro sim. No network."""
import sys
import unittest
import unittest.mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import rogue  # noqa: E402
import rogue_builds  # noqa: E402
import wowhead  # noqa: E402


def talent(tid, row, col, name, ranks, req=0, requires=()):
    return {"id": tid, "row": row, "col": col, "name": name, "ranks": [1] * ranks, "requiredPoints": req,
            "requires": [{"id": r, "qty": q} for r, q in requires], "descriptions": {str(ranks): f"{name} text"}}


CALC = {
    "hashVersion": "vtest",
    "trees": {"182": {"description": "RogueAssassination"}, "181": {"description": "RogueCombat"},
              "183": {"description": "RogueSubtlety"}},
    "talents": {
        "182": {"1": talent(1, 0, 0, "Malice", 5), "2": talent(2, 1, 0, "Ruthlessness", 3, 5),
                "3": talent(3, 2, 0, "Lethality", 2, 5, [(1, 5)])},
        "181": {"4": talent(4, 0, 0, "Precision", 5), "5": talent(5, 1, 1, "Aggression", 3, 5)},
        "183": {"6": talent(6, 0, 0, "Setup", 3)},
    },
    "abilities": {"4": []},
}


class Talents(unittest.TestCase):
    def setUp(self):
        self.patch = unittest.mock.patch.object(wowhead, "data", return_value=(CALC, {}))
        self.patch.start()

    def tearDown(self):
        self.patch.stop()

    def test_parse_strips_hash_and_suffix(self):
        cls, parts = wowhead.parse_build("https://www.wowhead.com/forever/talent-calc/rogue/vtest53-32-3_t0_r95/x")
        self.assertEqual((cls, parts), ("rogue", ["53", "32", "3"]))

    def test_decode_valid_and_invalid(self):
        ranks, problems = wowhead.decode("rogue", ["532", "52", "3"])
        self.assertEqual(ranks, {"Malice": 5, "Ruthlessness": 3, "Lethality": 2, "Precision": 5, "Aggression": 2,
                                 "Setup": 3})
        self.assertEqual(problems, [])
        _, problems = wowhead.decode("rogue", ["032"])   # Ruthlessness without 5 points above
        self.assertTrue(any("Ruthlessness" in p for p in problems))

    def test_encode_round_trip(self):
        link = wowhead.encode("rogue", {"Malice": 5, "Ruthlessness": 1, "Setup": 2})
        self.assertTrue(link.endswith("/talent-calc/rogue/vtest51--2"))

    def test_allocate_respects_gates_and_priority(self):
        ranks, left = wowhead.allocate("rogue", [("Lethality", 2), ("Ruthlessness", 3), ("Malice", 5)], 9)
        self.assertEqual(ranks, {"Malice": 5, "Lethality": 2, "Ruthlessness": 2})   # Lethality jumps in once legal
        self.assertEqual(left, 0)


PROFILE = {"level": 52, "base_ap": 500, "base_crit": 8.0, "dodge": 10, "hit": 0}
DAGGER = {"name": "Test Dagger", "min": 40, "max": 80, "speed": 1.8, "type": "dagger"}
SWORD = {"name": "Test Sword", "min": 60, "max": 120, "speed": 2.6, "type": "sword"}


class Sim(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with unittest.mock.patch.object(wowhead, "spellbook", return_value={}), \
                unittest.mock.patch.object(wowhead, "cost_cd", return_value=(None, None)):
            cls.abil = rogue.Abilities(52)
        cls.abil.has_shank = True

    def sim(self, ranks, mh=DAGGER, oh=SWORD, macro=None, kind="open", seed=3):
        macro = macro or {"lines": [("cast", "Shank"), ("cast", "Sinister Strike")], "finish": [("Eviscerate", 5)]}
        W = lambda w: rogue.Weapon(w, "dense", None)  # noqa: E731
        return rogue.Sim(PROFILE, ranks, W(mh), W(oh), macro, rogue.scenario(kind, 52), self.abil, seed=seed)

    def test_defaults_without_spellbook(self):
        self.assertEqual((self.abil.ev_cost, self.abil.ss_bonus, self.abil.shank_energy), (35, 52, 25))

    def test_fight_is_seeded_and_kills(self):
        a = self.sim({"Aggression": 3}).fight()
        b = self.sim({"Aggression": 3}).fight()
        self.assertEqual(a, b)
        self.assertLess(a[0], 60)

    def test_talents_speed_up_kills(self):
        base = rogue.run(PROFILE, {}, rogue.Weapon(DAGGER, "dense", None), rogue.Weapon(SWORD, "dense", None),
                         rogue_builds.macros("combat-ss", {}, "open")["spam"], rogue.scenario("open", 52),
                         self.abil, n=60)
        strong = rogue.run(PROFILE, {"Aggression": 3, "Dual Wield Specialization": 2},
                           rogue.Weapon(DAGGER, "dense", None), rogue.Weapon(SWORD, "dense", None),
                           rogue_builds.macros("combat-ss", {}, "open")["spam"], rogue.scenario("open", 52),
                           self.abil, n=60)
        self.assertLess(strong["ttk"], base["ttk"])

    def test_mutilate_needs_two_daggers(self):
        s = self.sim({"Mutilate": 1})
        s.fight()
        s.energy, s.t = 100, 0
        self.assertFalse(s.usable("Mutilate"))
        s2 = self.sim({"Mutilate": 1}, oh=DAGGER)
        s2.fight()
        s2.energy = 100
        self.assertTrue(s2.usable("Mutilate"))

    def test_finisher_needs_combo_points_and_expose_refund(self):
        s = self.sim({"Improved Expose Armor": 2})
        s.fight()
        s.cp, s.energy = 0, 100
        self.assertFalse(s.usable("Eviscerate"))
        s.cp, s.rng = 5, unittest.mock.Mock(random=lambda: 0.99, uniform=lambda a, b: a)
        s.finisher("Expose Armor")
        self.assertEqual(s.cp, 2)
        self.assertEqual(s.ea_amt, 5 * self.abil.ea_per)

    def test_poison_immune_is_slower(self):
        kw = dict(n=60)
        args = (PROFILE, {}, rogue.Weapon(DAGGER, "dense", None), rogue.Weapon(SWORD, "dense", None),
                rogue_builds.macros("combat-ss", {}, "open")["spam"], rogue.scenario("open", 52), self.abil)
        self.assertGreater(rogue.run(*args, poisons=False, **kw)["ttk"], rogue.run(*args, **kw)["ttk"])

    def test_macro_text_pads_castsequence(self):
        m = {"lines": [("cast", "Shank"), ("seq", ["Ghostly Strike", "Garrote"]), ("cast", "Hemorrhage")]}
        text = rogue.macro_text(m, fight_len=4)
        self.assertIn("/cast [combat] Shank", text)
        self.assertIn("/castsequence reset=target Ghostly Strike, Garrote, Hemorrhage, Hemorrhage", text)
        self.assertNotIn("/cast Hemorrhage", text)

    def test_macro_text_stealth_opener_and_swap(self):
        m = {"lines": [("cast", "Shank"), ("cast", "Premeditation"), ("seq", ["Ambush"]), ("cast", "Hemorrhage")]}
        text = rogue.macro_text(m, swap=("Test Dagger", "Test Mace"))
        self.assertEqual(text.splitlines()[1:], [
            "/equipslot [stealth] 16 Test Dagger", "/equipslot [nostealth] 16 Test Mace", "/cast [combat] Shank",
            "/cast [stealth] Premeditation", "/cast [stealth] Ambush", "/stopmacro [stealth]", "/cast Hemorrhage"])

    def test_ambush_swap_and_premeditation(self):
        mace = {"name": "Test Mace", "min": 80, "max": 150, "speed": 2.8, "type": "mace"}
        m = rogue_builds.macros("ambush-hemo", {"Premeditation": 1, "Hemorrhage": 1}, "open")["Ambush opener"]
        self.assertTrue(m["swap"])
        W = lambda w: rogue.Weapon(w, "dense", None)  # noqa: E731
        s = rogue.Sim(PROFILE, {"Premeditation": 1, "Hemorrhage": 1}, W(mace), W(SWORD), m,
                      dict(rogue.scenario("open", 52), premed=1.0), self.abil, seed=1, opener_mh=W(DAGGER))
        s.fight()
        self.assertEqual(s.mh.name, "Test Mace")   # swapped back after Ambush
        no_dagger = rogue.Sim(PROFILE, {"Hemorrhage": 1}, W(mace), W(SWORD), m, rogue.scenario("open", 52),
                              self.abil, seed=1)
        self.assertGreater(no_dagger.fight()[0], 0)   # without the swap Ambush never fires, the builder still does

    def test_loop_castsequence_repeats(self):
        m = {"lines": [("loop", ["Sinister Strike", "Eviscerate"]), ("cast", "Sinister Strike")], "finish": []}
        s = self.sim({}, macro=m, kind="dungeon")
        casts = []
        orig = s.cast
        s.cast = lambda name: (casts.append(name), orig(name))[1]
        s.fight()
        self.assertGreater(casts.count("Eviscerate"), 5)   # loops instead of stopping after one pass
        self.assertIn("/castsequence reset=target Sinister Strike, Eviscerate", rogue.macro_text(m))

    def test_crusader_raises_dps(self):
        args = (PROFILE, {}, rogue.Weapon(SWORD, "dense", "crusader"), rogue.Weapon(SWORD, "dense", "crusader"),
                rogue_builds.macros("combat-ss", {}, "open")["spam"], rogue.scenario("dungeon", 52), self.abil)
        plain = (PROFILE, {}, rogue.Weapon(SWORD, "dense", None), rogue.Weapon(SWORD, "dense", None)) + args[4:]
        self.assertGreater(rogue.run(*args, n=60)["dps"], rogue.run(*plain, n=60)["dps"])   # ~+2.5%; n=8 is noise

    def test_elite_scenario_hp(self):
        self.assertEqual(rogue.scenario("elite", 60)["hp"], 11000)
        self.assertEqual(rogue.scenario("open", 60, 5000)["hp"], 5000)
        self.assertIn("Ambush opener, Rupture kept up", rogue_builds.macros("hemo-combat", {"Hemorrhage": 1}, "elite"))


if __name__ == "__main__":
    unittest.main()
