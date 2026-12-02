"""Want list, title matching, euro prices, page parsers, the keep filter and change detection."""
import importlib.util
import json
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("retro_hunt_sweep", HERE / "sweep.py")
sweep = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sweep)

ROMS = ["Aladdin (USA).zip", "Sonic The Hedgehog (Japan, Europe, Korea) (En).zip", "Sonic The Hedgehog 2 (World).zip",
        "Golden Axe II (World).zip", "Jungle Book, The (USA).zip", "QuackShot Starring Donald Duck (World) (Rev A).zip",
        "Teenage Mutant Ninja Turtles - The Hyperstone Heist (USA).zip", "Mortal Kombat 3 (USA).zip",
        "Ultimate Mortal Kombat 3 (USA).zip", "Spider-Man (USA, Europe) (Acclaim).zip", "Spider-Man (World) (Sega).zip",
        "Sonic & Knuckles + Sonic The Hedgehog 3 (USA) (Lock-on Combination).zip", "T2 - The Arcade Game (USA).zip"]
OVERRIDES = """Aladdin* = owned
Sonic The Hedgehog = owned   # only Sonic 1
Sonic* = 40
Golden Axe* = 40
Mortal Kombat 3 = 40
Teenage Mutant Ninja Turtles - The Hyperstone Heist = 60"""


def wants():
    return sweep.build_wants(ROMS, OVERRIDES, 20)


class WantList(unittest.TestCase):
    def test_owned_exact_beats_prefix_and_caps_apply(self):
        caps = {w["title"]: w["cap"] for w in wants()}
        self.assertNotIn("Aladdin", caps)
        self.assertNotIn("Sonic The Hedgehog", caps)
        self.assertEqual(40, caps["Sonic The Hedgehog 2"])
        self.assertEqual(40, caps["Golden Axe II"])
        self.assertEqual(40, caps["Mortal Kombat 3"])
        self.assertEqual(20, caps["Ultimate Mortal Kombat 3"])  # exact rule: no prefix spill
        self.assertEqual(60, caps["Teenage Mutant Ninja Turtles - The Hyperstone Heist"])
        self.assertEqual(20, caps["The Jungle Book"])

    def test_lock_on_and_duplicate_titles_are_dropped(self):
        titles = [w["title"] for w in wants()]
        self.assertEqual(1, titles.count("Spider-Man"))
        self.assertFalse(any("Lock-on" in t or "+" in t for t in titles))

    def test_aliases(self):
        self.assertIn("hyperstone heist", sweep.aliases("Teenage Mutant Ninja Turtles - The Hyperstone Heist"))
        self.assertEqual(["quackshot"], sweep.aliases("QuackShot Starring Donald Duck"))
        self.assertNotIn("arcade game", sweep.aliases("T2 - The Arcade Game"))
        self.assertEqual("golden axe 2", sweep.norm("Golden Axe II"))


class Matching(unittest.TestCase):
    def test_seller_spellings(self):
        w = wants()
        self.assertEqual(["Teenage Mutant Ninja Turtles - The Hyperstone Heist"],
                         sweep.hits("TMNT Hyperstone Heist за Sega Mega Drive", w))
        self.assertEqual(["QuackShot Starring Donald Duck"], sweep.hits("Quack Shot - Sega Mega Drive", w))
        self.assertEqual(["Golden Axe II"], sweep.hits("Golden Axe 2 Sega Mega Drive", w))
        self.assertEqual(["The Jungle Book"], sweep.hits("The Jungle Book - Sega", w))
        self.assertEqual([], sweep.hits("Sonic The Hedgehog Sega", w))  # owned

    def test_keep_filter(self):
        w = wants()
        game = {"source": "Bazar.bg", "title": "Golden Axe 2 Sega Mega Drive", "description": ""}
        lot = {"source": "OLX", "title": "Игри за Sega Mega Drive 2 - 10 € за брой", "description": ""}
        other = {"source": "OLX", "title": "Игри за Playstation 3, PS3", "description": "Sonic 2, Sega classics"}
        console = {"source": "OLX", "title": "Sega Mega Drive 2 конзола", "description": "+ Sonic The Hedgehog 2"}
        bundle = {"source": "OLX", "title": "Sega Mega Drive 2 конзола + Golden Axe 2", "description": ""}
        stuffed = {"source": "OLX", "title": "Mortal Kombat 3", "description": "PS4 игри"}
        self.assertTrue(sweep.keep(game, w))
        self.assertTrue(sweep.keep(lot, w))
        self.assertFalse(sweep.keep(other, w))
        self.assertFalse(sweep.keep(console, w))
        self.assertTrue(sweep.keep(bundle, w))
        self.assertFalse(sweep.keep(stuffed, w))  # names a game but nothing says Mega Drive


class Prices(unittest.TestCase):
    def test_euro_and_lev(self):
        self.assertEqual(34.77, sweep.price_eur("34,77 €"))
        self.assertEqual(20.0, sweep.price_eur("€20"))
        self.assertEqual(20.0, sweep.price_eur("39,12 лв."))
        self.assertEqual(20.45, sweep.price_eur("BGN 40"))
        self.assertEqual(613.55, sweep.price_eur("1 200 лв"))
        self.assertEqual(15.0, sweep.price_eur("15"))
        self.assertEqual(0.0, sweep.price_eur("Безплатно"))
        self.assertIsNone(sweep.price_eur("Размяна"))

    def test_prose_needs_a_currency(self):
        self.assertEqual(5.11, sweep.price_eur("Mega Drive 2 игри по 10лв"))
        self.assertIsNone(sweep.price_eur("Sega Mega Drive 2 с 3 игри"))

    def test_olx_bgn_is_converted(self):
        ad = {"id": 1, "title": "Sonic 2", "url": "https://www.olx.bg/d/ad/x.html?r=1", "createdTime": "2026-11-30T10:00",
              "price": {"regularPrice": {"value": 39.12, "currencyCode": "BGN"}}, "location": {"cityName": "София"},
              "description": "Оригинал<br />с кутия", "photos": ["https://cdn/x/image;s=4032x3024"]}
        state = {"listing": {"listing": {"ads": [ad], "totalPages": 1}}}
        page = "<script>window.__PRERENDERED_STATE__= " + json.dumps(json.dumps(state)) + ";</script>"
        [item], pages = sweep.parse_olx(page)
        self.assertEqual((20.0, "https://www.olx.bg/d/ad/x.html", "olx:1"),
                         (item["price_eur"], item["url"], item["key"]))
        self.assertEqual("Оригинал\nс кутия", item["description"])
        self.assertTrue(item["photo_urls"][0].endswith(";s=1000x700"))


class Bazar(unittest.TestCase):
    LIST = """<div class="listItemContainer listItemContainerV2  ">
    <a title=" Golden Axe II" href="https://bazar.bg/obiava-31752764/golden-axe-ii" data-id="31752764" class="listItemLink">
        <img class="cover" src="//cdn5.focus.bg/a.jpg">
        <div class="title"><span class="title"> Golden Axe II Sega Mega Drive </span>
            <span class="location">гр. Враца</span>
            <span class="date">16 ноември</span>
            <span class="price">34,77 <span class="currency">€</span> </span>
        </div></a></div>"""
    DETAIL = """<img itemprop="image" data-index="1" class="picture" src="//cdn5.focus.bg/1.jpg" alt="x">
    <div itemprop="description" class="clearfix text">Оригинална игра<br />made in Japan</div>"""

    def test_list_and_detail(self):
        [item] = sweep.parse_bazar_list(self.LIST)
        self.assertEqual(("bazar:31752764", "Golden Axe II Sega Mega Drive", "гр. Враца", 34.77),
                         (item["key"], item["title"], item["city"], item["price_eur"]))
        desc, photos = sweep.parse_bazar_detail(self.DETAIL)
        self.assertEqual(("Оригинална игра\nmade in Japan", ["https://cdn5.focus.bg/1.jpg"]), (desc, photos))


class Facebook(unittest.TestCase):
    def test_card(self):
        card = sweep.parse_card("https://www.facebook.com/marketplace/item/123/?ref=x", "€25\n€30\nStreets of Rage 2\nSofia",
                                "https://scontent/x.jpg")
        self.assertEqual(("fbm:123", "Streets of Rage 2", "Sofia", 25.0),
                         (card["key"], card["title"], card["city"], card["price_eur"]))

    def test_card_badges_and_shown_price(self):
        card = sweep.parse_card("https://www.facebook.com/marketplace/item/9/", "BGN12\nJust listed\nИгри за Sega\nSofia", "")
        self.assertEqual(("Игри за Sega", "BGN12", 6.14), (card["title"], card["price_shown"], card["price_eur"]))

    def test_post_without_permalink_gets_a_stable_key(self):
        text = "Facebook\nFacebook\nName\n·\nFollow\n·\nПродавам Comix Zone 30лв, пишете"
        a = sweep.parse_post("https://www.facebook.com/groups/42/", "", text, [])
        b = sweep.parse_post("https://www.facebook.com/groups/42/", "", text, [])
        self.assertEqual(a["key"], b["key"])
        self.assertEqual(15.34, a["price_eur"])
        self.assertEqual("Name\nПродавам Comix Zone 30лв, пишете", a["description"])
        self.assertIsNone(sweep.parse_post("https://www.facebook.com/groups/42/", "", "sort group feed by\nNew posts", []))

    def test_group_posts_need_no_system_name_when_they_name_a_wanted_game(self):
        post = {"source": "Facebook group", "title": "x", "description": "1. Golden Axe 2 - 30 евро"}
        other = {"source": "Facebook group", "title": "x", "description": "Продавам PS2 с 20 игри"}
        self.assertTrue(sweep.keep(post, wants()))
        self.assertFalse(sweep.keep(other, wants()))


class Changes(unittest.TestCase):
    def test_new_drop_and_unchanged(self):
        seen = {"a": {"price": 30.0}, "b": {"price": 30.0}}
        self.assertEqual("new", sweep.change({"key": "c", "price_eur": 5}, seen))
        self.assertEqual("price drop from 30 €", sweep.change({"key": "a", "price_eur": 25.0}, seen))
        self.assertIsNone(sweep.change({"key": "b", "price_eur": 29.0}, seen))


if __name__ == "__main__":
    unittest.main()
