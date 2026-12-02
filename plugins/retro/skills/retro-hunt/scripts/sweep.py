#!/usr/bin/env python3
"""sweep: collect classified listings that may hold a wanted retro game, and keep only what is new since last run.
  sweep.py JOB.json          scrape OLX.bg, Bazar.bg and (if logged in) Facebook; write WORK/candidates.json,
                             WORK/photos/* and WORK/seen.next.json (run.py adopts it after a successful email)
  sweep.py --login PROFILE   open a real Edge window on that profile dir so the user logs in to Facebook once
Run by run.py. Stdlib only, except Playwright (driving the installed Edge) for Facebook, imported only when needed.
No model reads anything here: this is plain parsing, and every page is treated as untrusted data.
"""
import hashlib
import html
import json
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import quote, quote_plus, urlparse

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
BGN_PER_EUR = 1.95583  # the fixed conversion rate; Bulgaria has used the euro since 2026-01-01
MAX_PHOTO_BYTES, MAX_DESC = 5_000_000, 1500
ROMAN = {"ii": "2", "iii": "3", "iv": "4", "v": "5"}
SKIP_ROMS = re.compile(r"lock-on combination|seganet|genesis mini", re.I)  # never a cartridge of their own
GENERIC_TAILS = {"arcade game", "video game", "movie", "game", "special champion edition"}
# A listing must be about the system at all ("сега" alone means "now" in Bulgarian)
CONTEXT = re.compile(r"sega|mega ?drive|genesis|мега ?драйв|сега ?мега|за сега|сега игр|сега касет|сега дискет", re.I)
# Multi-game listings name the games only in photos or the description: keep them for the judge
LOT = re.compile(r"игри|games|дискет|касет|кутии|колекци|\bлот\b|\blot\b|cartridges|картридж|igri|disket|kaset", re.I)
# Hardware, clones and other systems: dropped unless a wanted title is named
NOT_GAMES = re.compile(r"r36|\bps ?[1-5]\b|playstation|switch|xbox|nintendo|psp|game ?boy|вграден|built.?in|"
                       r"\d{3,} ?(игри|games|in ?1|в ?1)|\bmini\b|classics|portable|преносим|lego|джойстик|"
                       r"контролер|геймпад|controller|joystick|адаптер|adapter|захранван|кабел|cable|everdrive|"
                       r"конзол|console|konzol|master system|game gear|dreamcast|saturn|електронн", re.I)
CURRENCY = r"(€|eur(?:o)?\b|евро|bgn|лв|лева)"
PRICE = re.compile(rf"{CURRENCY}?\s*(\d{{1,3}}(?:[  ]\d{{3}})+(?:[.,]\d{{1,2}})?|\d+(?:[.,]\d{{1,2}})?)\s*{CURRENCY}?",
                   re.I)
FREE = re.compile(r"безплат|подар|free", re.I)


# --- want list ----------------------------------------------------------------------------------------------------

def norm(text):
    """Comparable Latin form: lower case, no accents or punctuation, roman numerals as digits, no 'the'."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = text.replace("&", " and ").replace("'", "").replace("’", "")
    words = re.sub(r"[^0-9a-zа-я]+", " ", text).split()
    return " ".join(ROMAN.get(w, w) for w in words if w != "the")


def clean_title(rom_name):
    """'Jungle Book, The (USA).zip' -> 'The Jungle Book'."""
    name = re.sub(r"\.[A-Za-z0-9]{1,4}$", "", rom_name)
    name = re.sub(r"\s*[(\[].*?[)\]]", "", name).strip()
    return re.sub(r"^(.*?), (The|A)\b(.*)$", r"\2 \1\3", name)


def aliases(title):
    """The ways a seller may name a game: full title, title before ' - ' and a distinctive subtitle."""
    base = re.split(r"\s+starring\s+", title, flags=re.I)[0]
    found = {norm(base)}
    if " - " in base:
        head, tail = base.split(" - ", 1)
        found.add(norm(head))
        if len(norm(tail).split()) >= 2 and norm(tail) not in GENERIC_TAILS:
            found.add(norm(tail))
    return sorted(a for a in found if len(a) >= 4)


def parse_overrides(text):
    """wants.txt lines '<title> = <cap>' or '<title> = owned'; a title ending in * covers every title it starts."""
    rules = []
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if "=" not in line:
            continue
        title, value = (s.strip() for s in line.rsplit("=", 1))
        prefix = title.endswith("*")
        value = "owned" if value.lower() == "owned" else float(value.replace(",", "."))
        rules.append((norm(title.rstrip("* ")), prefix, value))
    return rules


def rule_for(title, rules):
    """Exact rules beat prefix rules; among prefix rules the longest wins."""
    key = norm(title)
    exact = [v for t, p, v in rules if not p and t == key]
    if exact:
        return exact[-1]
    prefix = sorted(((len(t), v) for t, p, v in rules if p and key.startswith(t)), key=lambda x: x[0])
    return prefix[-1][1] if prefix else None


def build_wants(rom_names, overrides_text, cap):
    """[{title, cap, aliases}] for every game in the ROM folder that is not owned."""
    rules, wants, seen = parse_overrides(overrides_text), [], set()
    for name in sorted(rom_names):
        if SKIP_ROMS.search(name):
            continue
        title = clean_title(name)
        if norm(title) in seen:
            continue
        seen.add(norm(title))
        rule = rule_for(title, rules)
        if rule == "owned":
            continue
        wants.append({"title": title, "cap": float(rule if rule is not None else cap), "aliases": aliases(title)})
    return wants


def hits(text, wants):
    """Wanted titles a listing names. Recall over precision: the judge decides which game it really is."""
    spaced = f" {norm(text)} "
    compact = spaced.replace(" ", "")
    found = []
    for want in wants:
        for alias in want["aliases"]:
            if f" {alias} " in spaced or (len(alias) >= 8 and alias.replace(" ", "") in compact):
                found.append(want["title"])
                break
    return found


def title_ok(listing, wants):
    """From the title alone: about the system, and not hardware or another system's games (unless it names a
    wanted game next to the system's name). Sellers stuff descriptions with keywords, so titles decide this."""
    title, named = listing["title"], hits(listing["title"], wants)
    if NOT_GAMES.search(title):
        return bool(named) and bool(CONTEXT.search(title))
    return bool(CONTEXT.search(title) or named)


def keep(listing, wants):
    """Worth the judge's time: names a wanted game, or is a multi-game lot of the system's games."""
    title, text = listing["title"], f"{listing['title']} {listing.get('description', '')}"
    listing["hits"] = hits(text, wants)
    if listing["source"] == "Facebook group":  # retro groups rarely name the system; a post has no real title
        return bool(listing["hits"]) or bool(CONTEXT.search(text) and LOT.search(text))
    if not title_ok(listing, wants) or not CONTEXT.search(text):
        return False
    return bool(listing["hits"]) or bool(LOT.search(title))


# --- prices -------------------------------------------------------------------------------------------------------

def to_eur(amount, currency):
    amount = float(amount)
    return round(amount / BGN_PER_EUR, 2) if currency and currency.lower().startswith(("bgn", "лв", "лева")) \
        else round(amount, 2)


def price_eur(text):
    """First price in a text, in euros (BGN converted at the fixed rate). A bare number counts only when it is the
    whole text (a price field); in prose a number needs a currency. None if there is no price."""
    if not text:
        return None
    if FREE.search(text):
        return 0.0
    for m in PRICE.finditer(text):
        currency = m.group(1) or m.group(3)
        if currency or m.group(0).strip() == text.strip():
            return to_eur(re.sub(r"[  ]", "", m.group(2)).replace(",", "."), currency)
    return None


# --- sources ------------------------------------------------------------------------------------------------------

def get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "bg,en;q=0.8"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(8_000_000).decode("utf-8", errors="replace")


def strip_html(text):
    text = re.sub(r"<br\s*/?>", "\n", text or "", flags=re.I)
    return html.unescape(re.sub(r"<[^>]+>", " ", text)).strip()


def short(text):
    text = re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", text or "")).strip()
    return text[:MAX_DESC]


def parse_olx(page):
    """OLX search pages embed every listing as JSON (window.__PRERENDERED_STATE__)."""
    start = page.index('"', page.index("window.__PRERENDERED_STATE__"))
    state = json.loads(json.JSONDecoder().raw_decode(page[start:])[0])["listing"]["listing"]
    out = []
    for ad in state["ads"]:
        price = ad.get("price") or {}
        regular = price.get("regularPrice") or {}
        eur = 0.0 if price.get("free") else to_eur(regular["value"], regular.get("currencyCode")) \
            if regular.get("value") is not None else None
        out.append({"key": f"olx:{ad['id']}", "source": "OLX", "url": ad["url"].split("?")[0],
                    "title": ad["title"].strip(), "price_eur": eur,
                    "negotiable": bool(regular.get("negotiable")), "city": (ad.get("location") or {}).get("cityName", ""),
                    "posted": (ad.get("createdTime") or "")[:10], "description": short(strip_html(ad.get("description"))),
                    "photo_urls": [re.sub(r";s=\d+x\d+", ";s=1000x700", p) for p in (ad.get("photos") or [])[:3]]})
    return out, int(state.get("totalPages") or 1)


def parse_bazar_list(page):
    out = []
    for chunk in page.split('class="listItemContainer')[1:]:
        link = re.search(r'href="(https://bazar\.bg/obiava-(\d+)/[^"]*)"', chunk)
        title = re.search(r'<span class="title">(.*?)</span>', chunk, re.S)
        if not (link and title):
            continue
        field = lambda cls: strip_html((re.search(rf'<span class="{cls}">(.*?)</span>\s*(?:</span>)?', chunk, re.S)
                                        or [None, ""])[1])
        price = re.search(r'<span class="price">(.*?)</span>\s*</span>', chunk, re.S)
        out.append({"key": f"bazar:{link.group(2)}", "source": "Bazar.bg", "url": link.group(1),
                    "title": " ".join(strip_html(title.group(1)).split()), "city": field("location"),
                    "posted": field("date"), "price_eur": price_eur(strip_html(price.group(1))) if price else None})
    return out


def parse_bazar_detail(page):
    desc = re.search(r'itemprop="description"[^>]*>(.*?)</div>', page, re.S)
    photos = re.findall(r'<img itemprop="image"[^>]*?src="(//[^"]+)"', page)
    return short(strip_html(desc.group(1))) if desc else "", ["https:" + p for p in photos[:3]]


def olx(queries, notes, pause):
    found = {}
    for q in queries:
        url = f"https://www.olx.bg/ads/q-{quote(q.replace(' ', '-'))}/"
        try:
            ads, pages = parse_olx(get(url))
            for n in range(2, min(pages, 3) + 1):
                time.sleep(pause)
                ads += parse_olx(get(f"{url}?page={n}"))[0]
        except (OSError, ValueError, KeyError) as e:
            notes.append(f"OLX '{q}' failed: {type(e).__name__}: {e}")
            continue
        found.update((a["key"], a) for a in ads)
        time.sleep(pause)
    return list(found.values())


def bazar(queries, notes, pause):
    found = {}
    for q in queries:
        for n in range(1, 5):
            url = f"https://bazar.bg/obiavi?page={n}&q={quote_plus(q)}" if n > 1 else f"https://bazar.bg/obiavi?q={quote_plus(q)}"
            try:
                items = parse_bazar_list(get(url))
            except OSError as e:
                if not (n > 1 and getattr(e, "code", None) == 404):  # past the last page
                    notes.append(f"Bazar.bg '{q}' page {n} failed: {e}")
                break
            found.update((i["key"], i) for i in items)
            time.sleep(pause)
            if len(items) < 30:
                break
    return list(found.values())


def bazar_details(listing, notes):
    try:
        listing["description"], listing["photo_urls"] = parse_bazar_detail(get(listing["url"]))
        return True
    except OSError as e:
        notes.append(f"Bazar.bg listing {listing['url']} failed: {e}")
        return False


# --- Facebook (Playwright + the installed Edge, on a profile the user logged into once) -----------------------------

def edge(p, profile, headless):
    # Headless gets a tall fixed page (more cards per scroll); a visible window follows the real screen, or dialogs
    # such as the cookie banner end up below it
    size = {"viewport": {"width": 1280, "height": 1600}} if headless else {"no_viewport": True,
                                                                          "args": ["--start-maximized"]}
    ctx = p.chromium.launch_persistent_context(str(profile), channel="msedge", headless=headless, locale="bg-BG",
                                               **size)
    ua = ctx.pages[0].evaluate("navigator.userAgent") if ctx.pages else ""
    if "Headless" in ua:  # Facebook serves headless browsers a degraded page
        ctx.close()
        ctx = p.chromium.launch_persistent_context(str(profile), channel="msedge", headless=headless, locale="bg-BG",
                                                   user_agent=ua.replace("Headless", ""), **size)
    return ctx


def logged_out(page):
    return "/login" in page.url or "checkpoint" in page.url or page.locator("input[name=email]").count() > 0


def scroll(page, times):
    for _ in range(times):
        page.mouse.wheel(0, 3500)
        page.wait_for_timeout(1800)


BADGES = re.compile(r"^(just listed|току-що обявен\w*|partner listing|sponsored|спонсорирано)$", re.I)
# Facebook pads posts with hidden "Facebook" spans and UI words; none of it is the seller's text
UI_LINES = {"facebook", "·", "follow", "последване", "like", "comment", "share", "харесвам", "коментар", "споделяне",
            "admin", "администратор", "very responsive", "see more", "виж още", "top contributor", "anonymous member"}


def parse_card(href, text, img):
    """A Marketplace search card: price line(s), then title, then location."""
    m = re.search(r"/marketplace/item/(\d+)", href)
    lines = [l.strip() for l in (text or "").splitlines() if l.strip() and not BADGES.match(l.strip())]
    prices = [l for l in lines if re.match(r"^(€|\$|bgn|лв|\d[\d\s.,]*\s*(€|лв|bgn|eur)|free|безплат)", l, re.I)]
    rest = [l for l in lines if l not in prices]
    if not (m and rest):
        return None
    return {"key": f"fbm:{m.group(1)}", "source": "Facebook Marketplace",
            "url": f"https://www.facebook.com/marketplace/item/{m.group(1)}/", "title": rest[0],
            "city": rest[-1] if len(rest) > 1 else "", "price_eur": price_eur(prices[0]) if prices else None,
            "price_shown": prices[0] if prices else "", "posted": "",
            "photo_urls": [img] if img.startswith("https://") else []}


def parse_post(group, href, text, imgs):
    lines = [l.strip() for l in (text or "").splitlines() if l.strip() and l.strip().lower() not in UI_LINES]
    body = short("\n".join(lines))
    if len(body) < 30:  # the feed's sort bar, an empty shell
        return None
    m = re.search(r"/(?:posts|permalink)/(\d+)|story_fbid=(\d+)|multi_permalinks=(\d+)|/marketplace/item/(\d+)", href or "")
    post_id = next((g for g in m.groups() if g), None) if m else None
    key = post_id or hashlib.sha1(body[:300].encode()).hexdigest()[:16]
    gid = re.search(r"/groups/([^/?]+)", group)
    title = next((l for l in lines[1:6] if len(l) > 12), lines[0] if lines else "")
    return {"key": f"fbg:{gid.group(1) if gid else 'x'}:{key}", "source": "Facebook group",
            "url": href if post_id else group, "title": title[:140], "description": body, "city": "",
            "price_eur": price_eur(" ".join(l for l in lines if re.search(r"€|лв|bgn|eur|цена", l, re.I))),
            "posted": "", "photo_urls": [i for i in imgs if i.startswith("https://")][:3]}


CARDS_JS = """els => els.map(a => ({href: a.href, text: a.innerText,
  img: (a.querySelector('img') || {}).src || ''}))"""
POSTS_JS = """() => [...document.querySelectorAll('div[role="feed"] > div')].map(d => ({
  href: [...d.querySelectorAll('a[href]')].map(x => x.href)
        .find(h => /\\/(posts|permalink)\\/\\d+|story_fbid=|multi_permalinks=|\\/marketplace\\/item\\//.test(h)) || '',
  text: d.innerText,
  imgs: [...d.querySelectorAll('img')].filter(i => i.naturalWidth > 200).map(i => i.src).slice(0, 3)}))"""
SEE_MORE = re.compile(r"^(See more|Виж още|Още)$")


def facebook(job, alerts, notes):
    """Marketplace searches and group feeds. Item pages are opened later, only for listings worth judging."""
    profile = Path(job["fb_profile"])
    if not (job["fb_marketplace"] or job["fb_groups"]):
        return [], None
    if not profile.is_dir():
        alerts.append("Facebook is not set up yet: run `itt run retro-hunt --login` and log in once.")
        return [], None
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        alerts.append("Facebook skipped: Playwright is missing (python -m pip install --user playwright).")
        return [], None
    found = {}
    pw = sync_playwright().start()
    ctx = edge(pw, profile, headless=True)
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    try:
        for q in job["fb_queries"] if job["fb_marketplace"] else []:
            page.goto(job["fb_marketplace"].replace("{q}", quote(q)), wait_until="domcontentloaded")
            page.wait_for_timeout(3500)
            if logged_out(page):
                alerts.append("Facebook logged this sweep out: run `itt run retro-hunt --login` and log in again.")
                break
            scroll(page, 3)
            for c in page.eval_on_selector_all("a[href*='/marketplace/item/']", CARDS_JS):
                card = parse_card(c["href"], c["text"], c["img"])
                if card:
                    found[card["key"]] = card
        for group in job["fb_groups"] if not alerts else []:
            page.goto(group.rstrip("/") + "/?sorting_setting=CHRONOLOGICAL", wait_until="domcontentloaded")
            page.wait_for_timeout(3500)
            if logged_out(page):
                alerts.append("Facebook logged this sweep out: run `itt run retro-hunt --login` and log in again.")
                break
            for _ in range(5):
                scroll(page, 1)
                for b in page.locator('div[role="feed"] div[role="button"]').filter(has_text=SEE_MORE).all()[:10]:
                    try:
                        b.click(timeout=1000)
                    except Exception:  # noqa: BLE001 - a button that scrolled away is fine to skip
                        pass
            posts = [p for p in (parse_post(group, p["href"], p["text"], p["imgs"]) for p in page.evaluate(POSTS_JS))
                     if p]
            found.update((p["key"], p) for p in posts)
            if not posts:
                notes.append(f"Facebook group {group}: no posts found (layout change?)")
    except Exception as e:  # noqa: BLE001 - Facebook changes often; the other sources still count
        notes.append(f"Facebook failed: {type(e).__name__}: {str(e)[:200]}")
    return list(found.values()), (pw, ctx, page)


def fb_details(session, listing, notes):
    """Marketplace item page: description and photos."""
    _, _, page = session
    try:
        page.goto(listing["url"], wait_until="domcontentloaded")
        page.wait_for_timeout(3000)
        main = page.locator("[role=main]")
        text = main.first.inner_text(timeout=5000) if main.count() else page.inner_text("body")
        at = text.find(listing["title"])
        text = text[at:] if at >= 0 else text
        end = re.search(r"\n(Seller information|Информация за продавача|Related searches|Свързани търсения)", text)
        listing["description"] = short(text[:end.start()] if end else text)
        imgs = page.eval_on_selector_all("[role=main] img", "els => els.filter(i => i.naturalWidth > 300).map(i => i.src)")
        listing["photo_urls"] = [i for i in imgs if i.startswith("https://")][:3] or listing["photo_urls"]
        return True
    except Exception as e:  # noqa: BLE001
        notes.append(f"Facebook item {listing['url']} failed: {type(e).__name__}")
        return False


def login(profile):
    from playwright.sync_api import sync_playwright
    Path(profile).mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        ctx = edge(p, Path(profile), headless=False)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto("https://www.facebook.com/login")
        print("Log in to Facebook in the Edge window (2FA too). Then open Marketplace, set the location radius as\n"
              "wide as you want, open both groups once, and close the window.")
        ctx.wait_for_event("close", timeout=0)
    ok = any(c.get("name") == "c_user" for c in _cookies(profile))
    print("Facebook: logged in, the sweep will use this session" if ok else "Facebook: not logged in")
    return 0 if ok else 1


def _cookies(profile):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(str(profile), channel="msedge", headless=True)
        cookies = ctx.cookies("https://www.facebook.com")
        ctx.close()
    return cookies


# --- the sweep ----------------------------------------------------------------------------------------------------

def photo(url, dest_stem):
    if urlparse(url).scheme != "https":
        return None
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            kind = resp.headers.get_content_type()
            data = resp.read(MAX_PHOTO_BYTES + 1)
    except (OSError, ValueError):
        return None
    ext = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/gif": ".gif"}.get(kind)
    if not ext or len(data) > MAX_PHOTO_BYTES:
        return None
    path = dest_stem.with_suffix(ext)
    path.write_bytes(data)
    return path


def change(listing, seen):
    """'new', 'price drop from X', or None when nothing worth reporting changed."""
    old = seen.get(listing["key"])
    if old is None:
        return "new"
    was, now = old.get("price"), listing.get("price_eur")
    if was and now is not None and now < was * 0.95:
        return f"price drop from {was:g} €"
    return None


def sweep(job):
    work, today = Path(job["work"]), date.today().isoformat()
    seen = json.loads(Path(job["seen"]).read_text(encoding="utf-8")) if Path(job["seen"]).is_file() else {}
    wants, alerts, notes, pause = job["wants"], [], [], job.get("pause", 1.0)
    per_source = {"OLX": olx(job["queries"], notes, pause), "Bazar.bg": bazar(job["queries"], notes, pause)}
    fb, session = facebook(job, alerts, notes)
    per_source["Facebook"] = fb
    for source, items in per_source.items():
        if not items and (source != "Facebook" or (session and not alerts)):
            alerts.append(f"{source} returned no listings at all: the site may have changed or blocked the sweep.")

    candidates, deferred, detail_budget = [], 0, {"Bazar.bg": job["max_details"], "Facebook": job["max_fb_items"]}
    nxt = dict(seen)
    for items in per_source.values():
        for listing in items:
            what = change(listing, seen)
            if what is None:
                nxt[listing["key"]] = {**seen[listing["key"]], "last": today}
                continue
            needs_detail = listing["source"] in ("Bazar.bg", "Facebook Marketplace") and "description" not in listing
            if needs_detail and not title_ok(listing, wants):
                needs_detail = False  # the title already rules it out: no page load
                listing["description"] = ""
            if needs_detail:
                budget_key = "Bazar.bg" if listing["source"] == "Bazar.bg" else "Facebook"
                if detail_budget[budget_key] <= 0:
                    deferred += 1  # not marked seen: the next run looks at it
                    continue
                detail_budget[budget_key] -= 1
                ok = bazar_details(listing, notes) if budget_key == "Bazar.bg" else fb_details(session, listing, notes)
                time.sleep(pause)
                if not ok:
                    continue
            nxt[listing["key"]] = {"price": listing.get("price_eur"), "first": seen.get(listing["key"], {}).get(
                "first", today), "last": today}
            if keep(listing, wants):
                listing["change"] = what
                candidates.append(listing)
    if session:
        session[1].close()
        session[0].stop()

    photos_dir, budget = work / "photos", job["max_photos"]
    photos_dir.mkdir(exist_ok=True)
    candidates.sort(key=lambda l: (not l["hits"], l["source"]))
    urls = {l["key"]: l.pop("photo_urls", [])[:2 if l["hits"] else 3] for l in candidates}  # lots: games in photos
    for listing in candidates:
        listing["photos"] = []
    for n in range(3):  # round-robin: every listing gets its first photo before any gets a second
        for listing in candidates:
            if budget <= 0 or n >= len(urls[listing["key"]]):
                continue
            stem = photos_dir / f"{re.sub(r'[^A-Za-z0-9]+', '_', listing['key'])}_{n}"
            if path := photo(urls[listing["key"]][n], stem):
                listing["photos"].append(f"photos/{path.name}")
                budget -= 1
    cutoff = (date.today() - timedelta(days=90)).isoformat()
    nxt = {k: v for k, v in nxt.items() if v.get("last", today) >= cutoff}
    stats = {s: len(i) for s, i in per_source.items()}
    (work / "candidates.json").write_text(json.dumps({"listings": candidates, "alerts": alerts, "notes": notes,
                                                      "scanned": stats, "deferred": deferred},
                                                     ensure_ascii=False, indent=1), encoding="utf-8")
    (work / "seen.next.json").write_text(json.dumps(nxt, ensure_ascii=False), encoding="utf-8")
    print(f"sweep: scanned {stats}, {len(candidates)} candidates, {deferred} deferred, "
          f"{len(alerts)} alerts, {len(notes)} notes")
    return 0


def main(argv):
    if sys.stdout:
        sys.stdout.reconfigure(encoding="utf-8")
    if argv[:1] == ["--login"] and len(argv) == 2:
        return login(argv[1])
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    return sweep(json.loads(Path(argv[0]).read_text(encoding="utf-8")))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
