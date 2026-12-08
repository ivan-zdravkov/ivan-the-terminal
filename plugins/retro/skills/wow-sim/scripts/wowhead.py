#!/usr/bin/env python3
"""Wowhead (WoW: Forever / Classic+) data: talent trees, spellbook, tooltips and items, cached locally.

  wowhead.py talents <class> [--level N]       talent trees with tiers, prerequisites and max-rank text
  wowhead.py spells <class> [--level N] [--costs] highest rank of every ability at that level (+ energy/cd)
  wowhead.py decode <url|build>                 talents and points in a talent-calc link; flags invalid builds
  wowhead.py item <name|id> [...]               weapon damage, speed, type, stats and on-hit text
  wowhead.py tooltip <spell-id> [...]           raw tooltip text (cost, cooldown, numbers)

Data comes from the talent calculator's own JSON (nether.wowhead.com/forever/data/talents-classic), refreshed
when older than 7 days or with --refresh. Stdlib only.
"""
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://nether.wowhead.com/forever"
SITE = "https://www.wowhead.com/forever"
UA = {"User-Agent": "Mozilla/5.0 (wow-sim; ivan-the-terminal)"}
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "ivan-the-terminal" / "wow-sim"
MAX_AGE = 7 * 86400
CLASSES = {"warrior": 1, "paladin": 2, "hunter": 3, "rogue": 4, "priest": 5, "shaman": 7, "mage": 8,
           "warlock": 9, "druid": 11}
# In-game tab order = talent-calc link order; matched against each tree's description ("RogueCombat").
TABS = {"warrior": ["Arms", "Fury", "Protection"], "paladin": ["Holy", "Protection", "Retribution"],
        "hunter": ["Beast", "Marksmanship", "Survival"], "rogue": ["Assassination", "Combat", "Subtlety"],
        "priest": ["Discipline", "Holy", "Shadow"], "shaman": ["Elemental", "Enhancement", "Restoration"],
        "mage": ["Arcane", "Fire", "Frost"], "warlock": ["Affliction", "Demonology", "Destruction"],
        "druid": ["Balance", "Feral", "Restoration"]}


def clean(html):
    text = re.sub(r"<!--.*?-->", "", html or "", flags=re.S)
    text = re.sub(r"<br\s*/?>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text).replace("&nbsp;", " ")
    return re.sub(r"[ \t]+", " ", text).strip()


def fetch(url, cache_name, refresh=False, max_age=MAX_AGE):
    path = CACHE / cache_name
    if path.is_file() and not refresh and time.time() - path.stat().st_mtime < max_age:
        return path.read_text(encoding="utf-8")
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        body = r.read().decode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return body


_DATA = {}


def data(refresh=False):
    """(talent-calc JSON, spell id -> {name_enus, rank_enus, description_enus})."""
    if "d" not in _DATA or refresh:
        raw = fetch(f"{BASE}/data/talents-classic", "talents-classic.js", refresh)
        dec = json.JSONDecoder()
        calc, _ = dec.raw_decode(raw, raw.index("{"))
        spells = {}
        for m in re.finditer(r"WH\.Gatherer\.addData\(6,\s*\d+,\s*", raw):
            chunk, _ = dec.raw_decode(raw, m.end())
            spells.update(chunk)
        _DATA["d"] = (calc, spells)
    return _DATA["d"]


def trees(cls):
    """[(tab name, tree id, [talent dicts sorted by row, col])] in link order."""
    calc, _ = data()
    cid = str(CLASSES[cls])
    prefix = cls.capitalize()
    out = []
    for tab in TABS[cls]:
        tid = next(t for t, v in calc["trees"].items()
                   if v.get("description", "").startswith(prefix + tab) and t in calc["talents"])
        talents = sorted(calc["talents"][tid].values(), key=lambda t: (t["row"], t["col"]))
        out.append((tab, tid, talents))
    assert cid  # class ids are only used for the spellbook
    return out


def max_text(t, rank=None):
    d = t["descriptions"]
    key = str(rank) if rank and str(rank) in d else max(d, key=int)
    return clean(d[key])


def parse_build(link):
    """'…/talent-calc/rogue/vgakgd0253-3210-305_t0_r95/…' -> ('rogue', ['0253', '3210', '305'])."""
    m = re.search(r"talent-calc/(\w+)/([^/?#\s]+)", link)
    cls, code = (m.group(1), m.group(2)) if m else (None, link.strip())
    code = code.split("_")[0]
    calc, _ = data()
    hv = calc.get("hashVersion", "")
    if hv and code.startswith(hv):
        code = code[len(hv):]
    parts = (code.split("-") + ["", "", ""])[:3]
    return cls, parts


def decode(cls, parts):
    """{talent name: rank}, problems list. Validates tiers, prerequisites and rank caps."""
    ranks, problems, by_id = {}, [], {}
    for (tab, _tid, talents), code in zip(trees(cls), parts):
        if len(code) > len(talents):
            problems.append(f"{tab}: {len(code)} digits for {len(talents)} talents")
        spent = 0
        for t, ch in zip(talents, code):
            r = int(ch)
            by_id[t["id"]] = r
            if not r:
                continue
            if r > len(t["ranks"]):
                problems.append(f"{t['name']}: {r}/{len(t['ranks'])}")
            if spent < t.get("requiredPoints", 0) and t["row"] > 0:
                # points in rows above must reach the tier gate
                above = sum(int(c) for tt, c in zip(talents, code) if tt["row"] < t["row"])
                if above < t["requiredPoints"]:
                    problems.append(f"{t['name']}: needs {t['requiredPoints']} points above, has {above}")
            ranks[t["name"]] = r
            spent += r
    for tab, _tid, talents in trees(cls):
        for t in talents:
            if by_id.get(t["id"]):
                for req in t.get("requires", []):
                    if by_id.get(req["id"], 0) < req["qty"]:
                        name = next((x["name"] for _, _, ts in trees(cls) for x in ts if x["id"] == req["id"]), "?")
                        problems.append(f"{t['name']}: needs {name} {req['qty']}")
    return ranks, problems


def encode(cls, ranks):
    """{name: rank} -> talent-calc link (trailing zeros trimmed per tree)."""
    calc, _ = data()
    parts = []
    for _tab, _tid, talents in trees(cls):
        parts.append("".join(str(ranks.get(t["name"], 0)) for t in talents).rstrip("0"))
    while parts and not parts[-1]:
        parts.pop()
    return f"{SITE}/talent-calc/{cls}/{calc.get('hashVersion', '')}{'-'.join(parts)}"


def allocate(cls, priorities, points):
    """Spend `points` down a [(talent name, ranks)] priority list, legally (tier gates, prerequisites).
    One rank at a time, always to the highest-priority talent that is legal now, so a gated talent is
    picked up as soon as the points above it allow."""
    tabs = trees(cls)
    info = {t["name"]: (i, t) for i, (_tab, _tid, ts) in enumerate(tabs) for t in ts}
    ids = {t["id"]: t["name"] for _tab, _tid, ts in tabs for t in ts}
    ranks, left = {}, points
    unknown = [n for n, _ in priorities if n not in info]
    if unknown:
        raise ValueError(f"unknown talents: {unknown}")
    def legal(name, want):
        i, t = info[name]
        if ranks.get(name, 0) >= min(want, len(t["ranks"])):
            return False
        above = sum(r for n, r in ranks.items() if info[n][0] == i and info[n][1]["row"] < t["row"])
        return above >= t.get("requiredPoints", 0) and all(
            ranks.get(ids[q["id"]], 0) >= q["qty"] for q in t.get("requires", []))

    while left:
        name = next((n for n, w in priorities if legal(n, w)), None)
        if name is None:
            break
        ranks[name] = ranks.get(name, 0) + 1
        left -= 1
    return ranks, left


def spellbook(cls, level=60):
    """{ability name: {id, level, rank, text}} — highest rank trainable at `level`."""
    calc, spells = data()
    best = {}
    for a in calc["abilities"].get(str(CLASSES[cls]), []):
        if a["level"] > level:
            continue
        s = spells.get(str(a["id"]), {})
        name = s.get("name_enus")
        if name and (name not in best or a["level"] >= best[name]["level"]):
            best[name] = {"id": a["id"], "level": a["level"], "rank": s.get("rank_enus", ""),
                          "text": clean(s.get("description_enus", ""))}
    return best


def tooltip(spell_id, kind="spell"):
    raw = fetch(f"{BASE}/tooltip/{kind}/{spell_id}", f"tooltip-{kind}-{spell_id}.json", max_age=30 * 86400)
    d = json.loads(raw)
    return d.get("name", ""), clean(d.get("tooltip", ""))


def cost_cd(spell_id):
    """(energy/rage/mana cost or None, cooldown seconds or None) from the tooltip."""
    _, text = tooltip(spell_id)
    cost = re.search(r"(\d+)\s+(?:Energy|Rage|Mana)\b", text)
    cd = re.search(r"([\d.]+)\s+(sec|min)\s+cooldown", text)
    cdv = float(cd.group(1)) * (60 if cd and cd.group(2) == "min" else 1) if cd else None
    return (int(cost.group(1)) if cost else None), cdv


def find_item(query):
    if str(query).isdigit():
        return int(query)
    url = f"{SITE}/search/suggestions-template?q={urllib.parse.quote(query)}"
    raw = fetch(url, f"search-{re.sub(r'[^a-z0-9]+', '-', query.lower())}.json", max_age=30 * 86400)
    for r in json.loads(raw).get("results", []):
        if r.get("typeName") == "Item":
            return r["id"]
    return None


def item(query):
    """Weapon facts parsed from the item tooltip."""
    iid = find_item(query)
    if not iid:
        return None
    name, text = tooltip(iid, "item")
    out = {"id": iid, "name": name, "url": f"{SITE}/item={iid}"}
    if m := re.search(r"(\d+)\s*-\s*(\d+)\s+Damage", text):
        out["min"], out["max"] = int(m.group(1)), int(m.group(2))
    if m := re.search(r"Speed\s+([\d.]+)", text):
        out["speed"] = float(m.group(1))
    if m := re.search(r"(One-Hand|Main Hand|Off Hand|Two-Hand)\s+(Axe|Sword|Dagger|Mace|Fist Weapon|Staff|Polearm)",
                      text):
        out["slot"], out["type"] = m.group(1), m.group(2).split()[0].lower()
    for stat in ("Agility", "Strength", "Stamina"):
        if m := re.search(r"\+(\d+)\s+" + stat, text):
            out[stat.lower()] = int(m.group(1))
    if m := re.search(r"\+\s*(\d+)\s+Attack Power", text):
        out["attack_power"] = int(m.group(1))
    if m := re.search(r"Chance on hit:\s*(.+?)(?:\s{2,}|Sell Price|$)", text):
        out["on_hit"] = m.group(1).strip()
    return out


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd, rest = argv[0], argv[1:]
    level = int(rest[rest.index("--level") + 1]) if "--level" in rest else 60
    if "--refresh" in rest:
        data(refresh=True)
    if cmd == "talents":
        for tab, tid, talents in trees(rest[0]):
            print(f"## {tab} ({tid})")
            for t in talents:
                req = f" needs {t['requires']}" if t.get("requires") else ""
                print(f"r{t['row']}c{t['col']} {t['name']} ({len(t['ranks'])}) tier{t.get('requiredPoints', 0)}{req}: "
                      f"{max_text(t)[:200]}")
    elif cmd == "spells":
        for name, s in sorted(spellbook(rest[0], level).items()):
            extra = ""
            if "--costs" in rest:
                c, cd = cost_cd(s["id"])
                extra = f" cost={c} cd={cd}"
            print(f"{name} [{s['id']}] L{s['level']} {s['rank']}{extra}: {s['text'][:220]}")
    elif cmd == "decode":
        cls, parts = parse_build(rest[0])
        cls = cls or (rest[rest.index("--class") + 1] if "--class" in rest else "rogue")
        ranks, problems = decode(cls, parts)
        print(f"{cls} {'/'.join(str(sum(int(c) for c in p)) for p in parts)} ({sum(ranks.values())} points)")
        for name, r in ranks.items():
            print(f"  {name} {r}")
        for p in problems:
            print(f"  INVALID: {p}")
        return 1 if problems else 0
    elif cmd == "item":
        for q in rest:
            print(json.dumps(item(q), ensure_ascii=False))
    elif cmd == "tooltip":
        for sid in rest:
            name, text = tooltip(sid)
            print(f"{sid} {name}: {text}")
    else:
        print(f"unknown command {cmd}\n{__doc__}")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
