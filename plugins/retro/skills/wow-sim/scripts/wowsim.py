#!/usr/bin/env python3
"""WoW: Forever build and macro simulator (rogue). Profile: ~/.config/ivan-the-terminal/wow-sim/profile.json.

  wowsim.py profile                      check the profile; print derived base AP/crit and weapon facts
  wowsim.py armory <url>                 read a Blizzard armory page: stats, gear, enchants, talents (JSON)
  wowsim.py compare [--quick] [--json] [--kinds open,elite,dungeon] [--hp N]
                                         archetypes x weapon pairs x macros (default kinds: open,dungeon;
                                         --hp sets the open-world or elite mob's health)
  wowsim.py build <link> [--mh X --oh Y] [--kinds ...] [--hp N]
                                         one build (e.g. the player's own link) through every macro variant

Prints problems first, then ranked tables. Stdlib only; uses every CPU core.
"""
import itertools
import json
import multiprocessing
import os
import re
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import rogue  # noqa: E402
import rogue_builds  # noqa: E402
import wowhead  # noqa: E402

CONFIG = Path(os.environ.get("ITT_CONFIG") or Path.home() / ".config" / "ivan-the-terminal") / "wow-sim"
PROFILE = CONFIG / "profile.json"
HEAD = {
    "open": "Open world: {hp} HP same-level mob, from the front, stealth opener, chain pulling",
    "elite": "Elite: {hp} HP same-level elite, from the front, stealth opener, Blade Flurry/Adrenaline Rush at the pull",
    "dungeon": "Dungeon boss: +3 levels, from behind, 90 s, cooldowns at the pull",
}


def load_profile():
    if not PROFILE.is_file():
        sys.exit(f"missing {PROFILE}; copy config.example there and fill it in (the skill grills you for it)")
    p = json.loads(PROFILE.read_text(encoding="utf-8"))
    weapons = {}
    for w in p["weapons"]:
        info = wowhead.item(w.get("id") or w["name"])
        if not info or "speed" not in info:
            sys.exit(f"weapon not found on Wowhead Forever: {w['name']}")
        info.update({k: v for k, v in w.items() if k in ("min", "max", "speed", "type")})
        info["enchant"] = w.get("enchant", "")
        weapons[info["name"]] = info
    p["_weapons"] = weapons
    eq = [weapons[n] for n in (p["equipped"]["mh"], p["equipped"]["oh"])]
    agi = sum(w.get("agility", 0) for w in eq)
    p["base_ap"] = p["attack_power"] - agi - sum(w.get("attack_power", 0) + w.get("strength", 0) for w in eq)
    talent_crit = p.get("talent_crit_on_sheet", 0)
    p["base_crit"] = p["crit"] - talent_crit - agi / (29 * p["level"] / 60)
    p["dodge"] = p.get("dodge", 8) - p.get("talent_dodge_on_sheet", 0)
    return p


def weapon_pairs(p, arch):
    ws = list(p["_weapons"].values())
    for mh, oh in itertools.permutations(ws, 2):
        if arch == "mutilate" and not (mh.get("type") == oh.get("type") == "dagger"):
            continue
        yield mh, oh


def _job(args):
    p, ranks, mh, oh, macro, kind, n, poisons, bleeds = args
    abil = rogue.Abilities(p["level"])
    scen = rogue.scenario(kind, p["level"], p.get("_hp"))
    stone = p.get("stone", "dense")
    W = lambda w: rogue.Weapon(w, stone, w.get("enchant"), p.get("assume"))  # noqa: E731
    names = swap_names(p, mh["name"], oh["name"], macro)
    opener = W(p["_weapons"][names[0]]) if names else None
    return rogue.run(p, ranks, W(mh), W(oh), macro, scen, abil, n=n, poisons=poisons, bleeds=bleeds, opener_mh=opener)


def swap_names(p, mh, oh, macro):
    """(dagger, main hand) for the macro's /equipslot lines, or None. The dagger must be in the bag, not equipped."""
    swap = p.get("ambush_swap")
    if macro.get("swap") and swap and swap not in (mh, oh) and p["_weapons"][mh].get("type") != "dagger":
        return swap, mh
    return None


def pool_map(jobs):
    import wowsim   # by module name, so workers can unpickle the job even when this file runs as __main__
    with multiprocessing.Pool() as pool:
        return pool.map(wowsim._job, jobs)


def score(kind, r):
    return r["ttk"] if kind != "dungeon" else -r["dps"]


def compare(p, quick=False, only=None, as_json=False, kinds=("open", "dungeon")):
    points = p.get("talent_points", p["level"] - 9)
    builds = {}
    for name, arch in rogue_builds.ARCHETYPES.items():
        if only and name not in only:
            continue
        ranks, left = wowhead.allocate("rogue", arch["talents"], points)
        builds[name] = (name, ranks, left)
    for label, link in p.get("builds", {}).items():
        _cls, parts = wowhead.parse_build(link)
        ranks, problems = wowhead.decode("rogue", parts)
        arch = label.split(":")[0]
        if arch in rogue_builds.ARCHETYPES and not problems:
            builds[f"{label} (yours)"] = (arch, ranks, 0)
    sizes = {"open": 500, "elite": 200, "dungeon": 40}
    results = {}
    for kind in kinds:
        n = sizes[kind] // (4 if quick else 1)
        # stage 1: every weapon pair with the plain spam macro
        jobs, keys = [], []
        for bname, (arch, ranks, _) in builds.items():
            spam = rogue_builds.macros(arch, ranks, kind)["spam"]
            for mh, oh in weapon_pairs(p, arch):
                jobs.append((p, ranks, mh, oh, spam, kind, max(6 if kind == "dungeon" else 30, n // 3),
                             True, True))
                keys.append((bname, mh["name"], oh["name"]))
        stage1 = dict(zip(keys, pool_map(jobs)))
        # stage 2: best two pairs per build, every macro variant, full sample
        jobs, keys = [], []
        for bname, (arch, ranks, _) in builds.items():
            pairs = sorted((k for k in stage1 if k[0] == bname), key=lambda k: score(kind, stage1[k]))[:2]
            for _b, mhn, ohn in pairs:
                for mname, macro in rogue_builds.macros(arch, ranks, kind).items():
                    jobs.append((p, ranks, p["_weapons"][mhn], p["_weapons"][ohn], macro, kind, n, True, True))
                    keys.append((bname, mhn, ohn, mname))
        stage2 = dict(zip(keys, pool_map(jobs)))
        # stage 3: immunities for each build's best line
        best = {}
        for k, r in stage2.items():
            if k[0] not in best or score(kind, r) < score(kind, stage2[best[k[0]]]):
                best[k[0]] = k
        jobs, keys = [], []
        for bname, k in best.items():
            arch, ranks, _ = builds[bname]
            macro = rogue_builds.macros(arch, ranks, kind)[k[3]]
            for tag, po, bl in (("no poisons", False, True), ("no bleeds", True, False)):
                jobs.append((p, ranks, p["_weapons"][k[1]], p["_weapons"][k[2]], macro, kind, n, po, bl))
                keys.append((bname, tag))
        stage3 = dict(zip(keys, pool_map(jobs)))
        results[kind] = dict(stage1=stage1, stage2=stage2, best=best, immune=stage3)
    if as_json:
        out = {kind: [dict(build=k[0], mh=k[1], oh=k[2], macro=k[3], **v) for k, v in res["stage2"].items()]
               for kind, res in results.items()}
        print(json.dumps(out, indent=1))
        return
    report(builds, results, p)


def report(builds, results, p):
    for bname, (arch, ranks, left) in builds.items():
        um = rogue.unmodelled(ranks)
        tree = wowhead.encode("rogue", ranks)
        print(f"# {bname}: {tree}" + (f"  ({left} points unspent)" if left else ""))
        if um:
            print(f"  not modelled (no direct damage or a cooldown left unused): {', '.join(um)}")
    for kind, res in results.items():
        print(f"\n## {HEAD[kind].format(hp=rogue.scenario(kind, p['level'], p.get('_hp'))['hp'])}")
        rows = sorted(res["best"].items(), key=lambda kv: score(kind, res["stage2"][kv[1]]))
        for bname, k in rows:
            r = res["stage2"][k]
            imm = res["immune"]
            if kind != "dungeon":
                main = f"{r['ttk']:5.2f} s ±{r['ttk_sd']:.1f}  {r['dps']:4.0f} dps  {r['hits']:4.1f} hits taken"
                ip = f"no poisons {imm[(bname, 'no poisons')]['ttk']:5.2f} s, no bleeds {imm[(bname, 'no bleeds')]['ttk']:5.2f} s"
            else:
                main = f"{r['dps']:4.0f} dps"
                ip = f"no poisons {imm[(bname, 'no poisons')]['dps']:4.0f}, no bleeds {imm[(bname, 'no bleeds')]['dps']:4.0f}"
            print(f"- {bname:28s} {k[1]} / {k[2]} | {k[3]}: {main} | {ip}")
        print("  macro variants of the top three:")
        for bname, k in rows[:3]:
            vs = sorted(((m, v) for m, v in res["stage2"].items() if m[0] == bname and m[1:3] == k[1:3]),
                        key=lambda mv: score(kind, mv[1]))
            txt = ", ".join(f"{m[3]} {v['ttk']:.2f}s" if kind != "dungeon" else f"{m[3]} {v['dps']:.0f}" for m, v in vs)
            print(f"    {bname}: {txt}")
        top = rows[0]
        arch, ranks, _ = builds[top[0]]
        macro = rogue_builds.macros(arch, ranks, kind)[top[1][3]]
        text = rogue.macro_text(macro, swap=swap_names(p, top[1][1], top[1][2], macro))
        print(f"  macro for {top[0]} ({top[1][1]} / {top[1][2]}):\n" + "\n".join("    " + ln for ln in text.splitlines()))
        print(f"  by hand: {', '.join(f'{f[0]} at {f[1]}+ CP' + (' when ' + f[2] if len(f) > 2 else '') for f in macro['finish'])}"
              + (", plus Eviscerate early when it would kill" if kind != "dungeon" else ""))


def armory(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    html = urllib.request.urlopen(req, timeout=60).read().decode("utf-8")
    i = html.index("characterProfileInitialState = ") + len("characterProfileInitialState = ")
    c, _ = json.JSONDecoder().raw_decode(html, i)
    c = c["character"]
    out = {"level": c["level"], "class": c["class"]["slug"], "updated": c["lastUpdatedTimestamp"]["iso8601"],
           "stats": {}, "gear": {}, "talents": {}}
    for g in c["stats"]["groups"]:
        for st in g["stats"]:
            v = st["value"]
            if "min" in v:
                out["stats"][st["slug"]] = [v["min"]["value"], v["max"]["value"]]
            elif "value" in v:  # level 60 sheets list item level and leech with no value
                out["stats"][st["slug"]] = v["value"]
    for slot, it in c["gear"].items():
        out["gear"][slot] = {"name": it["name"], "id": it["id"],
                             "enchants": [e["display_string"] for e in it.get("enchantments") or []],
                             "effects": [s.get("description") for s in it.get("spells") or []]}
    for sp in c["specs"]:
        out["talents"].update({t["name"]: t["rank"] for t in sp.get("talents", [])})
    print(json.dumps(out, indent=1, ensure_ascii=False))


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if argv[0] == "armory":
        armory(argv[1])
        return 0
    p = load_profile()
    if "--hp" in argv:
        p["_hp"] = int(argv[argv.index("--hp") + 1])
    kinds = argv[argv.index("--kinds") + 1].split(",") if "--kinds" in argv else ["open", "dungeon"]
    if argv[0] == "profile":
        print(f"level {p['level']}, {p.get('talent_points')} talent points, base AP {p['base_ap']:.0f}, "
              f"base crit {p['base_crit']:.2f}%, dodge {p['dodge']:.1f}%, hit {p.get('hit', 0)}%")
        for w in p["_weapons"].values():
            print(f"  {w['name']}: {w['type']} {w['min']}-{w['max']} @ {w['speed']} "
                  f"({(w['min'] + w['max']) / 2 / w['speed']:.1f} dps) {w.get('enchant', '')} {w.get('on_hit', '')}")
        return 0
    if argv[0] == "compare":
        only = argv[argv.index("--only") + 1].split(",") if "--only" in argv else None
        compare(p, quick="--quick" in argv, only=only, as_json="--json" in argv, kinds=kinds)
        return 0
    if argv[0] == "build":
        _cls, parts = wowhead.parse_build(argv[1])
        ranks, problems = wowhead.decode("rogue", parts)
        for pr in problems:
            print(f"INVALID: {pr}")
        arch = argv[argv.index("--arch") + 1] if "--arch" in argv else (
            "mutilate" if ranks.get("Mutilate") else "hemo-combat" if ranks.get("Hemorrhage") else "combat-ss")
        mh = argv[argv.index("--mh") + 1] if "--mh" in argv else p["equipped"]["mh"]
        oh = argv[argv.index("--oh") + 1] if "--oh" in argv else p["equipped"]["oh"]
        for kind in kinds:
            for mname, macro in rogue_builds.macros(arch, ranks, kind).items():
                r = _job((p, ranks, p["_weapons"][mh], p["_weapons"][oh], macro, kind, 30 if kind == "dungeon" else 300,
                          True, True))
                print(f"{kind:7s} {mname:34s} ttk {r['ttk']:6.2f}s dps {r['dps']:4.0f} hits {r['hits']:.1f}")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
