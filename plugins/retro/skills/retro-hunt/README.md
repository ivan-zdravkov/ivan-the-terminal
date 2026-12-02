# retro-hunt

Your want list, hunted on Bulgarian classifieds twice a day. It reads every game in a ROM folder as "wanted", sweeps
OLX.bg, Bazar.bg, Facebook Marketplace and the Facebook groups you name, and keeps only listings that are new or
cheaper since the last run. A headless Claude then looks at the text **and the photos** and drops bootlegs, repros
and multicarts. It emails you the original, boxed copies within your price caps, all in euros.

```text
itt run retro-hunt            # sweep + email (what the 09:00 / 19:00 task runs)
itt run retro-hunt --sweep    # sweep only, no email
itt run retro-hunt --login    # log in to Facebook once, in a real Edge window
```

Replaces: refreshing three marketplaces and two groups by hand, and saved searches that can't tell an original
boxed cartridge from a Chinese "дискета".

## What it does

| Piece | What it does |
|---|---|
| Want list | Every game in `WANT_DIR` (region tags stripped, lock-on combos skipped), minus `owned` lines in `wants.txt`. A default cap applies, with higher caps for favourites |
| Sweep | OLX.bg (the listing JSON in the search page), Bazar.bg (list + detail pages) and Facebook (Playwright driving your installed Edge on a profile you logged into once). Matches titles loosely ("Quack Shot", "TMNT Hyperstone Heist", "Golden Axe 2"), drops other systems and hardware by title, keeps multi-game lots for their photos |
| Euros | Every price is converted to euros (BGN at the fixed 1.95583) |
| Memory | `seen.json`: a listing reaches the judge once, and again only if its price drops 5% or more |
| Judge | `claude -p`, sections: Top picks (favourites, the top-wanted game first), Other wanted games, Lots, Loose (favourites only), Price drops. Each line has price vs cap, condition, region fit, an originality verdict, city and a link |
| Guard | The judge reads strangers' listings, so it may only read its work dir and send the one email: to you, plain HTML, no images |

No email when nothing qualifies. Problems (Facebook logged out, a site returning nothing) are emailed at most once a day.

## Setup

1. `python -m pip install --user playwright` (Facebook only; it drives the Edge you already have, no browser download).
2. Copy the three blocks of `config.example` to `~/.config/ivan-the-terminal/retro-hunt/`.
3. `itt run retro-hunt --dry-run` to check the want list and caps.
4. `itt run retro-hunt --login`: log in to Facebook, set the Marketplace radius, open the groups, close the window.
5. `itt run retro-hunt --install-task` (Windows Task Scheduler, one trigger per `RUN_AT` time).

Facebook doesn't allow automated access in its terms. This stays at personal-use levels: a few page loads twice a
day, as you, with no password stored. Your account is still yours to risk.
