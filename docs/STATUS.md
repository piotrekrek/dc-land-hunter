# Status

This file holds the current state and the entries since 13.12.2026, newest first. Older entries are in
[STATUS_ARCHIVE.md](STATUS_ARCHIVE.md): each describes its day, so "not deployed" there means "not deployed then".

## Current state (22.12.2026)

- **Runs on the VPS:** nightly powiat search 21:00-07:00, deepening (KIUG soil, KIMPZP zoning) in its own slot before
  it, on-demand jobs on the check worker, weekly plan-register refresh, nightly backup to R2, the web app, the MCP
  connector. Phases 0 to 3 are done apart from the open items in `PLAN.md`.
- **Works:** site list and map, site card with score, three profile verdicts, parcel check, "Moje projekty", XLSX and
  annex export, site feedback, the queue, `what_changed` over MCP.
- **Not built:** phase 5 (the Nowości feed, watches that alert, the weekly e-mail) and offer import (KOWR).
- **No source yet:** soil classes I-II, heritage register, environmental decisions, public sellers. They are listed as
  "to check" and change no score.
- **Known limits:** the plan register (RU) has gaps, so a missing plan means "unknown"; the grid is 45% of the score and
  is built on distances and OSM tags; PSE publishes no free capacity for loads.
- **Waiting for the owner:** the review of the top 30 sites, the golden set.

## The free part of a built-up site (2.01.2027, on)

- **Owner's decision (2.01.2027):** rate the unbuilt part of a built-up site on its own. The search does it with
  `search.split_free_land: true` (`docs/SCORING.md`). It is **on**: the owner agreed to
  new sites in the database on 2.01.2027.
- Each powiat changes at its next search. No migration, no rescore.
- The search code gives the same free parts as the trial on all 503 trial sites of Mazowieckie and Dolnośląskie (326 come back).
- **Known limit:** a free part cut from a site gets its soil and KIMPZP answers only at the next deepening, like any new site.

## PSE 100+: one close station is enough for "Warunkowo" (2.01.2027)

- **Owner's decision (2.01.2027):** a site with one PSE station within 10 km and no second one within 20 km is no longer
  rejected by the grid rule. It is "Warunkowo" at best, and the card asks about the second feed (`docs/SCORING.md`).
- Trial on a copy of 161,614 visible sites: 5,773 leave "Odpada" (133 "Warunkowo", 5,640 "Do weryfikacji"). No other verdict changes.
- No migration. Stored sites change only after `dclh reprofile`, once, after the deploy and a backup; the
  owner agreed on 2.01.2027. Not deployed when written.

## Quality fixes before the second Codex audit (2.01.2027)

- **Energa** published a new edition (as of 30.11.2026) under a new file name and with other table columns, so the refresh of 2.01 failed.
  The connector now finds the PDF by its title on the page and the columns by their headings, and refuses a document with missing pages,
  double groups, mixed years or generation data (#375). A refused document never replaces the last good one.
- **Enea** has no data on purpose: it publishes nothing for loads at 110 kV, and its list is typed in by hand (owner, 19.10.2026).
- **Names of GPZ on stored sites:** each stored MW is compared with the edition it was read from (#376).
- **QA reports** show what `reprofile` would change, the outcome of the soil and plan checks per site, and how border joining
  behaves (#377, #378). The two odd 110 kV counts came from the circle before #346: the line lies 2,998 m away, the limit is 3,000 m.
- **Codex drafts:** #372 (near Warsaw the minimum follows each piece) and #374 (wording of published MW) merged after checks;
  #373 went in as a check to answer instead of a blocker, for `built` only (#379, owner).
- **Migration 0034** on 680,000 made-up sites: 1.3 s, data unchanged, downgrade and repeat work. It waits for long reads, so the
  queue must be empty.
- **Deployed 2.01.2027** (a9a835e6) with one `dclh reprofile`: 360 built, 205 container and 13 PSE 100+ sites went from "Warunkowo"
  to "Do weryfikacji". Every score stayed the same. There is still no "Warto"; `scoring.verdict_causes` gives the reason per site.
- No change of weights, thresholds or points.

## Codex report on ranking and verdicts (30.12.2026)

- **Verdicts and missing data:** a verdict knows its lowest and highest score and every cap. The careful rule
  (`profiles.yaml: unknown_inputs: verify`) is **on** since 31.12.2026 (owner's decision). After the deploy and a backup:
  `dclh reprofile`. In the trial 293 of 693 yellow built sites moved to "Do weryfikacji".
- **QA reports** give the cause of every verdict, the gaps, and the outcome of the soil and plan checks. A failed check is told
  apart from a powiat that publishes no soil classes (65% of the recent answers without a class).
- **Sites across powiat borders** can be joined (`docs/SCORING.md`). **On** since 31.12.2026 (owner). Migration 0034. Tried on
  the stored parcels of 26 powiaty: 27,783 sites become 27,253, 517 of them joined, no parcel twice.
- No rescore. Deployed with the entry above.

## Faster searches and no hidden schema downloads (30.12.2026)

Found while measuring `granice` on real parcels. Same results, less work:

- **Border cuts:** since #346 a search cut every parcel to the powiat, not only those on its border (Zabrze, 50,673 parcels: 12.5 s,
  now 0.14 s; larger powiaty cost minutes). Assigning parcels to their powiat uses the same prepared shape (3.2 s, now 0.07 s).
- **Joining small pieces** of an oversized cluster no longer rebuilds every piece in every round (5,835 parcels: 131 s, now 2 s).
- **EGiB pages:** GDAL asked Geoportal for the schema of every page it read, past our client and its request intervals. It no longer does.
- `granice` now says how many of the tiles a search needs are stored. No migration, no rescore.

## One local database dump, history in R2 (30.12.2026)

- **Why:** three dumps of 1.9 GB took 5.6 GB of the 59 GB disk, and R2 already holds the last 30 (owner's decision).
- **What:** `scripts/backup_db.sh` rotates after the upload and keeps only the newest dump once R2 confirmed it. When the
  upload fails or R2 is off, the newest 3 stay, as before. Stub tests in `tests/unit/test_backup_script.py`.
- **Production:** the two older local dumps were deleted by hand on 30.12.2026 (same size confirmed in R2 first).

## Codex drafts merged as offline tools (30.12.2026)

- `scripts/audit_parcels.py` (#336), `scripts/shadow_score.py`, `shadow_validation.py`, `export_layers.py` (#337,
  `docs/SHADOW_SCORING.md`), `scripts/site_pilot.py` (#340, `docs/SITE_PILOT.md`) and `scripts/audit_planned_stations.py`
  (from #344). Nothing in the app or its jobs calls them; they run by hand on local files or a copy of the database.
- **Scores and verdicts are unchanged.** #337 adds optional arguments to `score_site` and `profile_verdict`; without them
  4,000 made-up sites gave the same scores and verdicts as before. The shadow ranking has not been validated on real data,
  so it decides nothing.
- No migration, no rescore, no deploy needed.

## Codex audit fixes 7: prepared QA reports (30.12.2026)

- `ssh dclh-qa sources|powiaty|scoring|top100|gpz` print JSON prepared by the job `qa_reports` (daily 12:30, `docs/QA_REPORTS.md`).
  One read-only pass over `sites`; 60,000 made-up sites took 9 s on a development machine, so the live 602,000 should take minutes.
- A search now stores its funnel (`parcels_in_seed`, `clusters`, ...) in the run summary. Older runs show null.
- Nothing in the reports leads to a plot: pseudonyms, rounded distances, no parcel ids, coordinates or raw errors (tested).
- **First reports:** 12:30 on the day after the deploy, or at once with `docker exec dclh-worker-1 dclh enqueue qa_reports`.
- `dclh qa borders <teryt,teryt>` makes the report `granice` from stored EGiB pages. **Tested on made-up parcels only;** the
  numbers for real powiaty need a run on a copy of the server's data.
- No migration (uses the role of 0033), no rescore.

## Codex audit fixes 6: which GPZ the published MW belongs to (30.12.2026)

- Owner's decision 29.12.2026: use the nearest station **with data** and say when a nearer one has none. The MW and the points
  are what they were; the card, `/api/sites/{id}` (`published_gpz`), MCP and the RTB annex now name the station, its distance and
  group, and the nearer station.
- **Matching:** the operator's coordinates find the OSM station within 150 m even under another name; two busbar sections with one
  value are one station; two different values for one station are ambiguous and not used (none today). A tie in distance no
  longer depends on row order. On the lists of 19.10.2026: 761 of 787 used rows are tied to an OSM station, 26 have none at that place.
- **Known gap:** 122 of Energa's 396 stations match no OSM name. They can be added by hand in `gpz_mapping.csv`.
- **Stored sites** show the MW without the station until their next search or `dclh backfill-gpz` (docs/RUNBOOK.md). No migration,
  no rescore.

## Codex audit fixes 5: `version`, `jobs`, `resources` for Codex (29.12.2026)

- `ssh dclh-qa` answers in JSON (`docs/QA_REPORTS.md`): which commit each image runs and whether it matches the checkout,
  what each job really did, and memory, disk, last night's minimums, restarts and the last backup.
- Images carry the commit that last changed their files (`scripts/image_revision.sh`), so a change to documents does not
  restart the workers. Images built before this show null.
- **Migration 0033:** the role `dclh_qa` (no login, SELECT only, no users, notes, payloads or parcel ids) and the view `qa_jobs`.
- **By hand after the deploy:** `sudo bash scripts/codex_qa_setup.sh --update` on the VPS. Until then the old commands work.

## Codex audit fixes 4: what a job really did (29.12.2026)

- A search the night window stopped is `done` in the queue although it saved nothing. `job_outcome.py` now gives each job
  `completed`, `partial`, `skipped` or `failed` with a short reason code; `/api/ops/jobs` returns it next to `status` and
  `skipped`, which stay as they were, and Zadania shows "Częściowo" and the reason.
- **Fixed:** a skipped search hid the failure before it, so the powiat vanished from "Powiaty, których ostatnie wyszukiwanie
  się nie udało". Skipped searches no longer count there. A skip is still not an attempt: the powiat stays first in line.

## Codex audit fixes 3: source versions, schedule, request interval (29.12.2026)

- **Last good version:** searches, backfills and the nightly planner now read the newest PRG, OSM and GDOŚ version that
  parsed (`SnapshotStore.current`). Before, the check worker could read a file that the main worker was still checking. When a newer
  version is passed over, the log says which one is used.
- **Schedule:** PRG had cadence "monthly" but no schedule; it is now refreshed with GDOŚ on the 2nd, `admin_units` included.
  A file with under 98% of the powiats or gminas is refused; added and removed powiats are in the job result. The AOI is not
  rebuilt. Tauron's cadence is "monthly" in the registry, as scheduled. A test keeps schedule and registry in step.
- **Request interval:** two threads on one host could send closer than 1 s apart when a sleep ended late (this was the flaky
  `test_one_host_keeps_its_interval_across_threads`). The host's lock is now held through the sleep. The three timing tests
  use a fake clock and do not wait.

## Codex audit fixes 2: honest words for 110 kV lines (29.12.2026)

- The count of 110 kV lines comes from a map (OSM), so it cannot prove a second supply. Card, list ("weakest point"), MCP and the
  annex now say "W promieniu 3 km wykryto 2 trasy linii 110 kV. Niezależność zasilania wymaga potwierdzenia przez operatora."
- **Points are the same** (tested). Sites scored earlier get the new words when they are read (`with_current_wording`), so
  no rescore and no data change is needed. The JSON key `independent_110_lines_near` stays for existing clients.

## Codex audit fixes 1: exact search distances, parcels on a powiat border (29.12.2026)

- **Distances:** the grid pre-filter cut parcels by a 32-sided polygon that lay up to 120 m inside a 25 km circle (14 m at
  3 km), so a parcel 24.95 km from a node could vanish. Tiles now come from a slightly wider polygon and each parcel is
  held to its exact distance (`near_grid`). Radius searches of the facts (`GeomIndex`) had the same flaw at 0.12%.
- **Border:** a parcel whose representative point lies exactly on a powiat border belonged to no powiat. Now the powiat
  with the lower TERYT takes it (`owned_by`), so no parcel is lost or stored twice. If that powiat is outside the search
  area, the parcel is still not searched.
- **Cost,** synthetic powiat with 108,900 parcels: tiles 607 → 610, run 10.0 → 11.4 s, memory unchanged (400 MB).
- **Stored sites** change only at the next search of their powiat; a count of lines or a closed switchyard right at the
  radius can move by one. No rescore needed.
- **Not solved:** land split by a border (6 ha + 6 ha) is still two searches. To be measured first (`PLAN.md`, "Codex audit").
- **Left approximate on purpose:** the drawn zones (gas 15 m, housing 150 m, airport surfaces) lose at most 0.12%.

## Read-only server view for Codex (29.12.2026)

- `scripts/codex_qa_setup.sh` gives Codex its own SSH key with six read-only commands and no shell. Installed on the VPS
  on 29.12.2026. `AGENTS.md` allows `ssh dclh-qa` and nothing else on the server; steps in `RUNBOOK.md`, "Codex: review and QA".

## Recount of 110 kV lines on stored sites (29.12.2026)

- **Cause:** since 30.10.2026 the N-1 count means physical lines, not OSM ways, but only a new search wrote it. Sites last
  searched before kept the way count: 65 near Włocławek and 68 in Toruń (29.10), against 8 and 9 near PSE stations
  searched in December.
- **Fix:** `dclh backfill-lines` recounts every stored site by the search's own rule (`independent_lines_fact`). The card's
  text and the points follow with `rescore-all`. Steps: `RUNBOOK.md`, "Recount of 110 kV lines".
- **The rule itself counted pieces too:** checked on 21 sites with their real OSM lines, one line cut where others join its
  towers counted several times (Opole 12, Kraków 30). It now counts lines by name (`count_lines`, `SCORING.md`): Opole 5,
  Kraków 18, Włocławek 3. The count can only fall; a site falling below 2 loses its N-1 points.
- **Run on the VPS 29.12.2026, with the owner's yes:** 210,739 counts written (highest 115 to 28), then `rescore-all`:
  18,197 scores moved, mean 33.11 to 32.99, no change in the number of sites per verdict.

## Repo ready for Codex as reviewer and QA (28.12.2026)

- `AGENTS.md`, `web/AGENTS.md`, the `qa-pr` skill and `scripts/codex_setup.sh`; owner's steps in `RUNBOOK.md`, "Codex: review
  and QA". `STACK_MAP.md` brought up to date with the code.
- **Not tested with Codex itself:** the owner has to connect the repository first.

## Fields and buttons on a phone (28.12.2026)

- On touch screens text fields are 16px, so iOS does not zoom into them, and fields and buttons are 44px tall.
  The search hint in Kolejka is shorter, so it fits a phone.
- Checked in an emulated phone only, with an empty database: not on a real iPhone, and not the site card.

## "Mapa i lista" in three columns, the map follows the list (22.12.2026)

- **Goal of the page:** from the whole country to a few sites whose cards are worth opening. Jobs: pick promising sites
  anywhere, check one area with the grid around it, decide on a site without leaving the map.
- **Layout** (owner's choice of three): the dark list, the picked site (`SitePanel`), the map. With nothing picked the map
  takes the middle too. On a phone the list folds away behind a bar and the site lies under the map.
- **Verdict tabs** as on Stacje PSE: rokujące (green and yellow), do weryfikacji, odpada, with counts under the current
  filters (`groups` on `GET /api/sites`). The page opens on the promising ones; `?ocena=manual|red` opens another tab.
  "Wszystkie" takes the better of the built and container verdicts. The tabs replace "Ukryj odrzucone": the web's old
  `hideRed=1` is ignored and `hide_red` left the REST API (the MCP tools keep theirs).
- **Map:** the sites come from `GET /api/site-tiles/{z}/{x}/{y}` with the list's filters, not from Martin. Below zoom 11 a
  site is a dot sized by its area; a tile with over 800 sites counts them in bubbles. Colours follow the verdict, not the
  score. A picked site opens at zoom 12, so the lines a few km around it show.
- **Speed:** the promising sites (471 of 101k) are found through the verdict indexes, and a tile of points is read from
  `sites_map_ix` alone: migration 0031 stores each site's map point (`map_x`, `map_y`, kept by a trigger). First visit on
  production: about 6 s → 0,3 s. A country-wide tile "do weryfikacji": 3-8 s before 0031, on a local table of that size
  1,4 s → 0,15 s. The index is read alone only after a VACUUM of `sites` (docs/RUNBOOK.md); without one 0,4 s.
- **Left for later:** Martin's `tiles.sites` and `tiles.site_clusters` are no longer read by the web; dropping them needs a
  migration.

## Claude moved into Ustawienia (22.12.2026)

- "Claude" left the main navigation: it is a tab of Ustawienia (`/ustawienia/claude`), and `/claude` redirects there. The
  consent page `/polacz-claude` and the connector address are unchanged.

## Site card with the site list beside it (22.12.2026)

- **Layout** (owner's choice of three): the dark list on the left holds the sites of "Mapa i lista" with its filters, order
  and "Szukaj w tym obszarze" box; a site opened from a link is pinned on top. The card has two columns from 1280 px and,
  on a phone, the list behind "Zmień lokalizację" and the actions pinned at the bottom.
- **Top of the card:** one box with what decides (`web/src/lib/verdict.ts`), e.g. the power that fits without taking
  buildings down, then the profiles as a table. The aerial photo is on from the start.
- **Merged:** "Do sprawdzenia" joins the score's gaps with the profiles' checks, by whom to ask. "Okolica" shows every
  distance on one scale and replaces four boxes. The seven risk rows are one line. Sources show names, not ids.
- **Operator GPZ:** `nearby_grid` on the site API measures to the current station table. Sites searched before stations had
  classes store the nearest station, also a customer's, as "GPZ operatora": the card says so, and the scoring text no
  longer names an owner it does not know. Stored texts change at the next search or `rescore-all`; points do not change.
- **110 kV line count:** 65 near an Włocławek site was a stale count; see "Recount of 110 kV lines" (29.12.2026).

## Audit fixes 3: one backfill loop, shorter docs (22.12.2026)

- **Backfills:** nature, brownfield, buildings, airports, rail and private operators share one loop (`backfill.merge_facts`).
  `backfill-airports` is a dry run by default now, like the others: add `--write`. `backfill-route` (its own paging),
  `backfill-node-id` (columns, not facts) and `rescore-telecom` (moves scores) stay separate.
- **Docs:** finished plans and old status entries moved to `PLAN_ARCHIVE.md` and `STATUS_ARCHIVE.md`; `CLAUDE.md` lists what
  changed since the brief.

- **Plan register after 30.11.2026:** still far from complete (`SOURCES.md`, open questions), so the rule "missing plan =
  unknown" stays. Texts that promised a complete register after that date are corrected.

## Audit fixes 2: one rating path, PSE 100+ and housing (22.12.2026)

- **One rating module** (`scoring/rating.py`): search, deepening, `rescore-all` and `reprofile` pick rules, verdicts and
  columns in one place. `rescore-all` now redoes the verdicts with the scores, and its dry run lists both. Deepening uses
  the latest act list and keeps the "outside the search area" exclusion (it dropped both before).
- **PSE 100+:** the soft score reads the distance to the PSE station, not 110 kV GPZs and DSO headroom; the land minimum
  near Warsaw is 8,3 ha (100 MW), not 5 ha. The verdict is in `site_history` and `what_changed` (migration 0029).
- **Housing** costs points once: the hard filter or the 400 m band, not both. The 150 m limit (TAK) is unchanged.
- **Criteria without a source** no longer raise the upside or lower the completeness.
- Migration 0029 drops the unused tables `buildings` and `settings` when they are empty.
- **Production (22.12.2026):** b3695c02 deployed, then `rescore-all --write` in batches of 50,000 with `VACUUM sites`
  after each: 407,938 rows in 73 minutes. Mean score 30.25 → 33.59, 139,641 scores changed, 126 sites newly at 60+, none
  dropped below. Built and container verdicts unchanged; PSE 100+ yellow 79 → 97, manual 5,374 → 5,269. A second dry run
  found nothing to write. Backup before it: `dclh-nightly-20261222-1204.dump`.

## Audit fixes 1: queue, fresh grid data, on-demand jobs (22.12.2026)

- **Queue:** unsearched priority powiats go by prospect score, not by the date added, and every third slot among them is
  a powiat whose plan register (RU) was cut off. Before, 101 waiting priority powiats kept both rules from working.
- **RU pages last longer:** the answer cache stores gzipped bodies under the same 1.5 GB cap, so a catch-up finds the
  pages of the earlier search. Powiats cut off before the deploy lost their pages and start once more from zero.
- **Scheduled refresh** (`source_refresh.py`, job `refresh_sources`): OSM grid on Sundays 08:00, GDOŚ, Tauron and Energa on
  the 2nd of the month. A snapshot that does not parse, or a grid that lost over 10% of its stations or lines, is
  dropped and the last good one stays. The two newest OSM extracts are kept (disk and R2), older ones are deleted.
  First OSM run on the VPS (22.12.2026): 8 min 4 s, worker peak about 2.4 GB with file cache, lowest available memory
  357 MB, so do not run it next to another heavy job. Stations 13,200 → 13,487, lines 16,105 → 16,333. Stored sites
  get the new grid at their next search.
- **On demand:** "Sprawdź glebę i plan" is its own job kind (`deepen_site`) on the check worker, so it does not wait for
  the night's searches. A manual search (`search_now`) is claimed before the planned ones.

## Full rescore of stored sites; rescore-all keeps the outside-AOI exclusion (22.12.2026)

- **Bug (#302):** `rescore-all` dropped the planner's "outside the search area" exclusion, which is not a scoring
  rule; a dry run would have put 34,114 sites east of the Vistula back on the lists. It is now carried over.
- **Production:** backup `dclh-nightly-20261222-1036.dump`, deployed 0286b91e, then `rescore-all --write --limit
  50000` in 9 batches with `VACUUM sites` after each. 407,937 rows written (mostly wording), 516 scores changed
  (the #299 brownfield bonus), excluded 117,264 before and after. This closes the "not done" note below.

## Site list: profile tabs above the filters (22.12.2026)

- **Why:** the profile switch and "Filtry" shared one row, which did not fit the 400 px list column: "Kampus PSE" was
  cut off on phones and on every desktop width. The owner picked "tabs above the filters" out of three mock-ups.
- **List:** a row of profile tabs (Wszystkie, Budowane, Kontenerowe, PSE 100+), then "Filtry" and the sort order, then one
  line with the count, the active filters and "Wyczyść". Each row stays on one line from 320 px up.
- **Filters:** below 1024 px they open as a full-screen sheet (modal `<dialog>`), above it inside the column as before.
  "Ukryj odrzucone" moved in there and counts as a filter. "Szukaj w tym obszarze" moved onto the map.
- **Fixed on the way:** PSE 100+ rows were badged "Kontenerowe"; "Wyczyść filtry" also dropped the profile; "W widoku: N z M"
  counted M without the profile and "Ukryj odrzucone".
- **Known limit:** the filters still do not apply to the map tiles, only to the list. A fifth profile tab would not fit.

## "Stacje PSE": faster station list (22.12.2026)

- **Why:** `GET /api/stations` took 4-5 s in the browser, 11 s right after a deploy.
- **Causes:** `scoring.yaml` was parsed once per station; the distance to the station was computed again from every outline;
  every 220/400 kV line was compared with every station; Postgres compiled (JIT) the queries for longer than it ran them.
- **Now:** the config is read once, the distance is the stored `node_km` (the one the verdict uses), lines are found by the
  index, JIT is off for this request, and migration 0032 adds a covering index (`sites_node_kept_ix`).
- **Measured** on 170 000 generated sites: 1.6 s → 0.11 s, same answer. On production (28.12.2026, 581 000 sites) the list took
  0.9 s: the join that shows the second station made Postgres read the table beside the index. Counting no longer has that
  join; its two queries take 0.11 s there instead of 0.9 s.

## "Stacje PSE": new layout and station order (22.12.2026)

- **Why:** a UX audit of `/stacje`: rejected land decided the station order, the site list started with rejected sites
  and was cut at 200 without a word, and the column headings stood over the wrong columns.
- **Order (owner, 22.12.2026, replaces 19.12.2026):** `pse100.ranking` is `promising_sites` (green and yellow), then
  `to_verify_ha` (land of "Do weryfikacji"), then `best_score`. Rejected land counts in none of them. The old keys stay valid.
  The MCP tool `top_stations` follows the same order.
- **API:** station rows gain `promising_sites`, `to_verify_ha`, `voivodeship`; site rows gain `gmina` and the second station's
  point. `GET /api/stations/{id}/sites` takes `group` (`promising` | `manual` | `red`, best first) and `offset`.
- **Page:** station list with search on the left; the chosen station with its sites by verdict (20 at a time) and a 20 km
  diagram on the right. The station and the group live in the URL (`?stacja=..&ocena=..`), so "back" keeps them. "Na mapie"
  opens the map in the PSE 100+ profile.
- **Known issues:** the list has no filters
  beyond the search box. The diagram places a site by a point on its surface, while the distance in the list is to its edge.
- **Demo:** open `/stacje`, pick a station, switch "rokujące / do weryfikacji / odpada", open a site, go back.

## Search funnel levels 1-2: first deferred night (22.12.2026)

- **Live:** #289 (`deepen` job, level-2 carry-over), #290 (card button "Sprawdź glebę i plan",
  `POST /api/sites/{id}/deepen`, MCP `deepen_site`), #291 and #295 (`search.sampling: deferred`).
- **Night 21/22.12:** 8 powiats searched (2404, 2405, 2416, 2604, 2607, 2612, 3013, 3017), against 2-8 (about 4 on
  average) in the five nights before; 8 942 new sites, no verdict changes (all 8 were first searches). The other 8
  of the 16 queued were skipped at 07:00; the last search ran until 07:07. RU hit its 2 100 s budget in 4 of 8.
- **Known issue:** `deepen` got no time. The planner queues it behind the searches with the same 07:00 deadline, so
  it started at 07:07 and stopped with 0 of 6 542 sites. Fixed the same day: it is queued before the searches and runs for at
  most `funnel.night_hours` (2). Not yet seen on a production night.
- **Checked on production:** `deepen` jobs on 6 sites; MCP `deepen_site` on one site (done in 31 s, depth 2); the
  button text is in the served bundle; the POST route answers 401 without a session (not clicked in a browser).
- **Data gap:** KIUG often returns a parcel without an area, so soil stays "missing" (neutral).
- **Demo:** open a site card of a powiat searched on 22.12, press "Sprawdź glebę i plan", wait about a minute.

## Powered brownfield must lie on the plant; CI reads GML offline (22.12.2026)

Why: an orthophoto review of the 34 largest built-up brownfields ("Do weryfikacji", 21.12.2026) found housing
estates (Warszawa, Siechnice), fields (Łasin) and logistics parks among them.

- **#299**: `powered_brownfield()` needs OSM industrial areas covering half of the site; before, an area within 200 m
  was enough. Waterworks, PERN, ports, Gaz-System, the private DSO ESV, and operator tags naming a DSO in any `;`
  value no longer count as a plant's own station (`is_plant_operator`; `is_foreign_operator` and station classes
  are unchanged). New label "Teren przemysłowy z własną stacją 110 kV". New command `dclh backfill-brownfield`.
- **#300**: tests set `GML_DOWNLOAD_SCHEMA=NO`. GDAL fetched the EGiB XSD from mapy.geoportal.gov.pl for every GML
  fixture without a git-ignored `.gfs`; that host now hangs for GitHub runners, and the Python job timed out three
  times (main too). Production still reads the schema.
- **Production, 22.12.2026**: backup `dclh-nightly-20261222-0842.dump`; deployed cd9f5011; `backfill-brownfield --write`
  changed 522 sites, flag 689 → 167; `reprofile`: red in both profiles 153,476 → 153,519, sites with the
  brownfield built-up check 206 → 117. Spot checks: the Warszawa estate (site-66b9bfc79ddc) is red/red; Siechnice and
  Łasin lost the flag; Anwil Włocławek and the PASS Błonie park keep it.
- **Not done, owner to decide**: `rescore-all` was only dry-run. It would rewrite all 407,938 sites, change 34,617
  scores and move "wykluczone" 117,264 → 83,150: rule drift since the last rescore, far beyond this change. Until it
  runs (or the powiat is searched again), the 522 sites keep their old brownfield score bonus.

## R6 (C5): cable route proxy `route_corridor` (21.12.2026)

- **What:** fact `route_corridor` per site (`source_id osm_power`, `confidence estimated`, informational, no points): a straight
  line from the site to the nearest operator GPZ and the nearest PSE 220/400 kV node, in a corridor `route.corridor_m` wide
  (200 m, `verified: false`): shares of built-up land (BDOT10k `OT_PTZB_A`), protected areas (GDOŚ) and forest (BDOT10k),
  crossings of rail, motorways and rivers (OSM, `osm_route.py`; nearby crossings merged within 100 m). Routes over
  `route.max_km` (30) keep their length only. Card: Polish line in the RTB power workstream ("Trasa kabla do GPZ ...").
  Computed by `powiat_search` and by `dclh backfill-route` (RUNBOOK).
- **Limit:** BDOT10k covers one powiat, so built-up and forest shares cover only the part of the corridor inside the site's
  powiat (`covered_pct`, said on the card; 116,173 of 360,597 sites have a GPZ corridor not fully inside). OSM areas were the first
  choice, but `osmium tags-filter` of landuse=forest was OOM-killed at 1.8 GB on the 3.9 GB VPS.
- **Timing:** 4-7 ms per site (about 25 min for 360k sites in total) against about 1.6 h per powiat search: well under the 5%
  budget. Backfill on production 21.12.2026 (PRs #284, #293, #296): 360,597 sites (all 131 powiats) written in batches, no
  missing facts; 359,798 have a measured GPZ route (mean 6.5 km). The first rerun spent 50 min re-reading finished powiats
  (fixed in #296: one scan lists the powiats still to do).
- **Not done:** no points, no card line outside the RTB power block; the straight line is not a route.

## Private distribution operators (R7 / B5.2): production run (21.12.2026)

- **Shipped:** PR #282 (deployed 19.12.2026). `dclh fetch ure_osd` had not been run after the deploy (the 22,594
  `osd_private_in_gmina` values written by searches since then were all null, no snapshot), so the fact was empty.
- **Run (21.12.2026, 10:30-12:00 Warsaw, no job running):** `dclh fetch ure_osd` (188 operators with a legal form,
  about 9 min, 495 MB peak); backup `dclh-nightly-20261221-1052.dump` (1.1 GB); `dclh backfill-osd --write --limit
  30000` in 13 batches with `VACUUM (PARALLEL 0) sites` between them, until 0 left to write for both keys. No
  `rescore-all`, no score change.
- **Coverage on the 360,597 stored sites:** every site has the fact (0 missing). 49,849 sites (13.8%) have at least one
  private operator in their gmina, 31,486 (8.7%) one with a 110 kV or high-voltage network, 23,520 of the fact values
  are `verified` (every operator named from the hand-checked CSV). The most frequent: Energoserwis Kleszczów and PGE GiEK
  (powiat bełchatowski), KGHM (Legnica-Głogów), ArcelorMittal and Siarkopol Tarnobrzeg.
- **Known limits:** most operators without 110 kV name "teren zakładu" or a locality, so only those whose licence names a
  gmina are placed (`SIDE`, `Eltronik Acpro` show "napięcie nieznane": the text gives no kV). A new 110 kV licence needs a
  row in `config/ure_osd_areas.csv`. A powiat-wide licence (Energoserwis Kleszczów, all 8 gminas of powiat bełchatowski)
  inflates the counts around Bełchatów.

## Search funnel F0: level 0, powiat order (21.12.2026)

- **What:** `pick_powiats` orders never-attempted powiats by a prospect score (`powiat_prospects`, one SQL over
  `substations`, no new source): 10 per PSE 220/400 kV operator node in or within 20 km of the powiat (cap 3), 2 per
  operator 110 kV GPZ inside (cap 10), 3 per customer-owned 110 kV station inside, a powered brownfield candidate
  (cap 3). Weights in `config/scoring.yaml` `queue:` (`verified: false`); industrial land area is not used (not stored).
  Priority powiats, the RU catch-up slots and the longest-ago rotation of searched powiats are unchanged. The planner
  (`_job_plan_searches`), Kolejka (`/api/powiats` `next_up`) and MCP `get_queue` call the same function with the same
  scores.
- **Tests:** `test_pick_powiats_orders_never_attempted_by_prospect...`, DB `test_next_up_orders_never_searched_powiats...`,
  and API/MCP order parity `test_the_queue_order_matches_the_api_order_with_grid_prospects`.
- **First 16 the plan takes on production (21.12.2026, before deploy):** all are owner priority powiats not yet searched
  (they go first, in the saved order, whatever the score): 2404 częstochowski, 2405 gliwicki, 2416 zawierciański,
  2604 kielecki, 2607 ostrowiecki, 2612 staszowski, 3013 leszczyński, 3017 ostrowski, 3019 pilski, 3027 turecki,
  3204 goleniowski, 3206 gryfiński, 3207 kamieński, 3209 koszaliński, 0210 lubański, 1008 pabianicki.
  Without the priority list the top of the score is: 2261 Gdańsk, 2466 Gliwice, 2469 Katowice, 2475 Sosnowiec, 3064 Poznań
  (59 each), 2401 będziński 57, 2416 zawierciański 56, 2465 Dąbrowa Górnicza 55, 3262 Szczecin 55, 2462 Bytom 53,
  2262 Gdynia 52, 2413 tarnogórski 51, 2468 Jaworzno 51, 2478 Zabrze 50, 2604 kielecki 49, 2405 gliwicki 46.
  Big cities top the score (many stations in a small area); the owner may lower the caps in `queue:`.
- **Deployed 21.12.2026 12:50** (main at e6d6a01e, no migration, no job or backfill running): API health ok, `powiat_prospects`
  returns 380 scores (max 59) on production.

## PSE 100+: the second station must be independent of the first (19.12.2026)

- **Why:** "SE Świebodzice" and "Świebodzice" are two OSM points 329 m apart, one substation: each counted as the
  other's second station and they headed the ranking. Owner: "popraw".
- **What:** `pse100.min_station_separation_km` (default 1.0, `verified: false`). The second station of a site is the
  nearest one lying at least that far from the first; nearer twins are skipped. One SQL (`station_link._nearest`) serves
  the search and `dclh backfill-node-id`, which has a new `--redo` flag to recompute sites already filled. The profile
  rule reads the stored `node2_km`, so it follows. Test: two points 329 m apart and a third 10 km away
  (`test_a_station_beside_the_first_is_not_independent`). The assumptions block on `/stacje` states the separation.
- **Production run (19.12.2026, 09:21-09:32 Warsaw, no job, no migration, no backup needed):** deployed `9bcd4e0b`;
  `dclh backfill-node-id --write --redo` rewrote 123,047 sites, `dclh reprofile` 338,003; no `rescore-all`. Standard,
  not excluded sites by `verdict_pse100`: yellow 78, manual 4,437, red 87,821. Of 74,968 such sites with 100 MW or
  more, 40,050 have a station within 20 km and 8,899 have two independent ones. The page lists 62 stations (48 with a
  two-station site). The Świebodzice twins left the top 10 (new first: SE Gdańsk Przyjaźń, 603 two-station sites).
  Site totals also moved with other changes merged the same morning (AOI hide), so they are not a pure before/after.


## PSE stations: wind and PV nearby, owner's notes, Choczewo line (R4, 19.12.2026)

- **What:** migration `0028` adds `station_res` (wind and PV MW within `stations.res_km`, default 30 km, `verified: false`,
  per PSE 220/400 kV station) and `station_notes` (the owner's table), and appends `res_wind_mw`, `res_solar_mw`, `res_km`
  and `station_note` to the map view `tiles.substations`. The RES figures cannot be computed in the API (the OSM RES layer
  is parsed from the `osm_power` snapshot, not stored), so `dclh backfill-station-res [--write]` fills the table (a few
  minutes of parsing; dry run by default; rerun after each OSM refresh). Per source the larger of the object sum and the
  plant-outline sum counts, as for clusters; rooftop PV under 0.1 MW is dropped. Informational, estimated, not a ranking key.
- **Shown on:** `/stacje` row ("OZE w promieniu 30 km (OSM, szacunek): wiatr .. MW, PV .. MW", plus "Notatka"), `top_stations`
  (`res`, `notes`), the node popup on the map. Before the backfill `res` is `null`.
- **Owner's notes:** `data/manual/pse_stations_notes.csv` (osm_id, name, modernised_year, sections, note, date, source;
  empty template). `dclh import-manual pse_station_notes data/manual/pse_stations_notes.csv` validates it, stores the
  snapshot and replaces `station_notes`. `osm_id` is `123`, `n123` or `w123`.
- **Choczewo (B5.3):** the RTB power workstream says "Rejon Choczewa: nowa stacja 400 kV PSE (N km od lokalizacji), kolejka
  odbiorców w ODB" for sites of Pomorskie (`rtb.choczewo_voivodeship_teryt` 22) within `rtb.choczewo_km` (60) of the Choczewo
  400 kV station (`rtb.choczewo_station_osm_id`, OSM way 1119590976). A note only, no status change.
- **Production (21.12.2026):** PR #281 merged and deployed 11:00 Warsaw (backup first; migration head 0028, renumbered from
  0027 after R5 took it). `dclh backfill-station-res --write` stored 113 stations in 11 s (largest: 644 MW wind near one node;
  Choczewo node 353 MW wind, 207 MW PV within 30 km). `top_stations` shows `res` for all rows; no notes yet (empty template).
## R5 = D7: line description in the map popup (19.12.2026)

- **Measured first (production, read-only):** `lines` had 16,105 rows, **0** with `circuits`, `operator` or `dso`: the
  columns existed but `load_grid` never filled them.
- **What:** migration `0027` adds `lines.name`, `ref`, `cables` and recreates `tiles.lines` with them. The `osm_power`
  parse reads `ref`, `circuits`, `cables` (cache version 2, so the next parse rebuilds the table); `load_grid` stores
  name, ref, operator, `dso` (derived), circuits and cables (`circuits`/`cables` only when a plain integer, `2;1` or
  `yes` stay empty). Confidence stays `estimated`. No score reads them. The map popup titles a line "Linia 110 kV „name”
  (ref)" and lists Obwody ("2 tory"), Przewody, Operator and the OSM source with "szacowane".
- **Tests:** parse test on a small OSM fixture (tags reach `Line`), count-tag edge cases, `load_grid` -> `tiles.lines`
  on PostGIS, popup tests (full tags, Polish plural of "tor").
- **Production (21.12.2026):** PR #280 deployed 19.12 (migration 0027); `dclh load-grid` run 21.12 10:34 after a backup
  (`dclh-nightly-20261221-1030.dump`), using the cached parse of the saved extract. Coverage of 16,105 lines >= 110 kV:
  name 7,224 (45%), ref 3,683 (23%), operator 6,985 (43%), `dso` 6,743 (42%), circuits 4,690 (29%), cables 10,762
  (67%). 110 kV: 13,438 lines, 4,043 with circuits, 5,961 with a name. The rest is untagged in OSM; the popup shows
  only what is there. Map tile checked in the database (`tiles.lines`), not in a browser.

## R3 = D5: tier backup line (19.12.2026)

- **What:** an informational line "Rezerwa z innego źródła (tier): druga niezależna stacja PSE Y km / druga stacja
  operatora Z km; odległości z OSM, szacunek; do weryfikacji." Built by `tier_backup_pl` in `rtb.py`; it is a reason of the
  RTB power workstream (so also in the annex export `/api/sites/{id}/rtb`) and the field `tier_backup_pl` of MCP
  `get_site`. Y is `sites.node2_km` (E5), Z the feature `dist_second_gpz_km` (B2). A missing value says "brak danych" and
  names what fills it (`dclh backfill-node-id --write` or the next search in the powiat). No points, no status change,
  no migration, no backfill, no deploy-time data step.
- **Tests:** unit (both / one / none, status unchanged) in `test_rtb.py`; DB parity test API annex vs MCP in
  `test_mcp_tools_db.py`. Not on the web site card (not in the plan's scope).
- **Known:** `test_parallel_sampling.py::test_two_hosts_do_not_wait_for_each_other` is timing-based and failed once under
  the VPS load of other sessions (load average about 35); it passes alone most of the time and is untouched here.

## `large_campus_mw` 100 and the "Druga faza z PSE" line (19.12.2026, PLAN.md R1)

- `config/scoring.yaml` `target.large_campus_mw` 150 → 100 (owner decision). Comparison stays strict.
- RTB power workstream: a note "Druga faza z PSE" next to `project_mw`/`spare_ha`: spare land is room for a second
  phase, not power; above about 100 MW a separate PSE connection and own substation; nearest 220/400 kV node from
  `dist_node_220_400_km` (OSM, estimate; "brak danych" when unknown). For a target above the threshold: "wniosek od razu
  do PSE". A note only: no status, no points. Web card, RTB export and API all read the same reasons.
- Brief and CLAUDE.md non-goal wording fixed to ">500 MW" hyperscale.
- Measured read-only on production (19.12.2026): 338 003 sites, 0 with `large_campus`, 0 with `project_mw` > 100
  (max 60). No stored site or flag changes; no rescore.

## PSE 100+ E5: two independent stations and the "Kampus PSE 100+ (beta)" profile (19.12.2026)

- **Owner's decisions (19.12.2026):** (1) "two independent lines" means two independent PSE 220/400 kV **stations** within
  range of the site ("nobody lets you tap a line, you connect to a station"); (2) the PSE 100+ mode replaces the planned D2
  profile, as a third investor profile; (3) no "najwcześniej za 3–4 lata" line on site cards, the 3–4 years stay in the
  assumptions block only.
- **What:** migration `0026` adds `sites.node_km`, `node2_osm_id`, `node2_km` and `verdict_pse100` (index). `station_link`
  stores the two nearest stations (one SQL for the search and for `dclh backfill-node-id`, which now selects on
  `node_km IS NULL`). `config/scoring.yaml` `pse100`: `min_lines` replaced by `min_stations: 2`; ranking keys are now
  `two_station_ha`, `qualifying_ha`, `best_score`. Profile `pse100` ("Kampus PSE 100+ (beta)") in `config/profiles.yaml`,
  `profiles.py`: land minimum `min_mw / mw_per_ha`, nearest station and a second one within `max_km` (none: red with a
  Polish reason; distances not stored: "Do weryfikacji"), same net-area blockers as the others. Written by every search,
  refreshed by `dclh reprofile` (no `rescore-all`).
- **API, web, MCP:** `/api/stations` and `top_stations` count `two_station_sites` / `two_station_ha` per station and give
  each site its second station and distance; default profile `pse100`. `/stacje` shows the column "Z drugą stacją", the
  second station per site and the OSM line count as information. Third card on the site card, `profile=pse100` list
  filter, MCP `profile` argument. `docs/SCORING.md` and PLAN.md (D2 superseded, E5 decided) updated.
- **Known limits:** two OSM points of one physical substation count as two stations; `verdict_pse100` is computed with
  the configured `max_km`/`min_mw`, so the page's `max_km`/`min_mw` overrides change the counts but not the verdict.
- **Production run (19.12.2026):** PR #270 merged and deployed 08:30 Warsaw (outside the search window, no job running);
  backup `dclh-nightly-20261219-0825.dump` (986 MB) first; `alembic current` 0026, health OK. `dclh backfill-node-id
  --write` linked 123,047 standard sites (about 1.5 min), then `dclh reprofile` over 338,003 sites (6.5 min); no
  `rescore-all`. `verdict_pse100` of the 94,656 standard sites that are not excluded: green 1, yellow 117, manual 5,106
  (distances known, the rest of the answer missing), red 88,432. Of 75,942 such sites with 100 MW or more, 38,234 have a
  station within 20 km and 8,651 have two. The page lists 63 stations (47 with at least one two-station site);
  38,234 sites in range, 5,224 not red for the profile. `/api/stations` takes about 2 s.
- **Known overcount:** "SE Świebodzice" (220/110 kV) and "Świebodzice" (400/220/110 kV) are two OSM points 329 m apart,
  one physical substation, so each counts as the other's second station (they head the ranking). It is the only such
  pair within 1 km of the 113 operator stations. A minimum separation between the two stations would fix it (follow-up).

## Planner: powiats east of the Vistula no longer slip in; their sites are hidden (19.12.2026)

- **Bug:** `powiats_outside_aoi` counted any overlap with the AOI as inside. The AOI follows the OSM Vistula and the
  powiats follow PRG, so 26 powiats east of the river overlapped it by 0.01-0.6% of their area (mielecki,
  stalowowolski, tarnobrzeski, Tarnobrzeg, Grudziądz, chełmiński, otwocki, legionowski, wadowicki, bielski and
  others). On the night of 18/19.12 four of them took 4.1 h of the 10 h window. A powiat now needs 1% of its area
  in the AOI (`AOI_MIN_SHARE`); the smallest real overlap is oświęcimski with 7.3%. Same rule for the Kolejka
  `in_aoi` badge, `search_now`, the MCP queue and the monthly RCN import.
- **Hidden sites:** `plan_searches` marks stored sites in outside powiats as excluded, with an `outside_aoi`
  exclusion ("poza obszarem poszukiwań") on the card. About 7,800 listed sites in 17 such powiats on 19.12. They
  stay in the database and on the map as grey (excluded) shapes; they leave the lists, rankings and MCP answers.
  It runs every night, so a full rescore that un-hides them is undone by the next plan, and an owner who narrows
  the AOI gets the same. Widening the AOI does not un-hide them: the next search of the powiat rewrites its sites.

## Built-up brownfields go to "Do weryfikacji"; building backfill reads zips from R2 (19.12.2026)

- **Why:** the first "Zgłoś błąd" report (site-dd65f16738b8, Włocławek, "Teren zabudowany") was a working plant shown
  as "Warunkowo". Two causes: (1) only 25,049 of 338,003 stored sites (7 of 131 powiats) had `built_up_pct`, because
  `dclh backfill-buildings` kept only zips present on disk and #260 had evicted most of them to R2 (4 of 148 left
  locally), and `dclh reprofile` had not run since #258; (2) a powered brownfield was only capped at yellow however
  built over it was. On the real BDOT10k zip this site is 12.3% under buildings with 7.8 ha free.
- **What:** the backfill takes every powiat zip in the manifest and downloads an evicted one from R2 when its powiat
  comes up. A powered brownfield over the threshold (or with too little free land) is now "Do weryfikacji" with a
  blocking check "sprawdź, czy zakład działa i czy hale są do rozbiórki" (owner, 19.12.2026: not "Odpada", since
  the halls may come down); under the threshold it stays capped at yellow. `docs/SCORING.md` updated.
- **Production run (19.12.2026):** backup `dclh-nightly-20261219-0757.dump`; `dclh backfill-buildings --write` in 12
  batches of ~30,000 with a vacuum after each (in `docker compose run` one-off containers, since parallel deploys
  restarted `api` and cut the first try), then `dclh reprofile` at 19:18 (6 min). A reprofile by another session
  had run mid-backfill and left 182,292 sites with "Brak danych: zabudowy"; the final one fixed that.
  Building facts: 25,049 → 338,002 of 338,003 sites (powiat 1009 has no stored zip). Checks after: 0 sites over 5%
  built (not a brownfield) without a red verdict in either profile; 202 brownfields "Do weryfikacji" for buildings;
  site-dd65f16738b8 (Włocławek) is "Do weryfikacji" for both profiles. Verdicts (built/container), before 07:57 →
  after 19:24 (the PSE 100+ changes #270–#279 shipped in between, so not all of the shift is buildings): a site
  green or yellow in some profile 3,880 → 2,514; green in some profile 10 → 5; red in both 95,327 → 126,178.

## Review of "Teren zabudowany" reports (22.12.2026)

- **What:** a "Zgłoszenia" screen (flag icon in the bar, with a badge for admins) lists the "Zgłoś błąd" reports, new ones
  first, with "Zatwierdź", "Odrzuć" and the site's outline on the orthophoto. An admin can also decide on the site card.
  It replaces the table in Ustawienia.
- **Effect:** a confirmed `built_up` report takes all points from the site (score 0, red in every profile) and removes it
  from the list, the map, the PSE station ranking and MCP. "Cofnij decyzję" restores the exact values. Other reasons
  change no score.
- **How:** `pipeline/dclh_pipeline/built_up.py`; column `sites.built_up_confirmed` (migration `0030`) for the tiles. The
  hold survives a new search (matched by parcels, because a re-cut site gets a new id), deepen, rescore and reprofile;
  the planner syncs it every night.
- **Known limits:** the map can show the site for up to 10 minutes (Martin's tile cache). "Sprawdź działkę" does not
  know about the reports. A much larger site that contains the reported parcels as less than half of its area stays.

## Site feedback: "Zgłoś błąd" on the site card (18.12.2026)

- **What:** a team member reports from the card that the search got the site wrong (one of 8 reasons, optional text up
  to 1000 characters; the text is required for "Inne"). A signal for us: it changes no score. Plan: PLAN.md, "Site
  feedback". Owner's request 18.12.2026.
- **Where:** migration `0025` (`site_feedback`, no FK to `sites`, a JSONB snapshot of the site at report time);
  `api/dclh_api/routers/feedback.py` plus `GET/POST /api/sites/{id}/feedback` in `sites.py`; `SiteDetail.feedback_open` and
  `feedback_top_reason`. Web: `ReportProblem` dialog, "Zgłoszenia (n)" block and a warn badge on the card; Ustawienia →
  "Zgłoszenia błędów" (filters, admin status change, CSV with BOM and `;`). The text is personal data (brief 9.6): RODO
  notice in the dialog, hard delete by the author or an admin, never sent outside.
- **Tests:** `tests/unit/test_feedback_db.py` (18 DB tests: create, every 422, 404, 401, snapshot, delete rules, admin-only
  PATCH, filters, CSV); vitest for the dialog, the card block and the review table.
- **QA before deploy (on the branch):** ruff, mypy, pytest with a throwaway PostGIS
  (1882 passed after merging main, 8 skipped for missing `osmium`), pnpm lint, typecheck and vitest (415) all green; migration 0025
  up, down, up clean. Browser walk-through with Playwright (Chromium headless; the Chrome extension was unreachable)
  against a local API + Vite on a throwaway database, at 1280 px and 390 px: dialog, "Inne" blocked without text, send,
  confirmation, block and badge, Ustawienia table, status change, filter, CSV download (BOM, `;`, Polish characters),
  author deletes: all passed, no horizontal overflow. Console: only the expected 401 of the session check and an
  existing React duplicate-key warning on the card (`PowerEvidenceEditor` and `ConnectionCostCalculator` share
  `key={site.site_id}`, not from this change). Card regressions (watch, stage and note, power evidence, RTB link,
  connection cost) are covered by the existing vitest tests, not re-clicked in the browser.
- **QA after deploy (production):** deployed 18.12.2026 (about 14:20 Warsaw, no job
  running, outside the search window). Baseline: `alembic current` 0024, health OK, 312,954 sites. Backup
  `dclh-nightly-20261218-1415.dump` (933 MB, also in R2) taken first. After: `alembic current` 0025, health OK, all
  containers up, no errors in the api, web, worker, scheduler, check-worker or migrate logs, `site_feedback` exists.
  End-to-end on production against site-dd65f16738b8 (Włocławek), run inside the api container with the app's own
  code and an admin user override (no browser login, as the QA has no team password): `Inne` without text gave 422,
  a "TEST QA — usunąć" report gave 201 with a snapshot, the card showed `feedback_open` 1 and top reason `other`,
  the list and the site list showed it, PATCH set `confirmed`, the CSV had the BOM, DELETE gave 204, and
  `SELECT count(*) FROM site_feedback` is 0 again. **Not done:** the browser pass on production (login needed), and the
  MCP `get_site` call through the connector (unreachable); the MCP tool runs the same `sites.get_site` that was
  exercised above, and its tests passed in CI. Owner: please open one card on production in a browser and press "Zgłoś błąd" once.
## PSE 100+ beta: station-first view "Stacje PSE (beta)" (18.12.2026, PLAN.md E1-E4)

- **What:** a separate tab `/stacje` ranks PSE 220/400 kV stations by the land near them and expands each to its sites
  (nearest first, links to the card and to the map). The block "Założenia trybu PSE 100+" lists every rule from the
  `pse100` block of `config/scoring.yaml` (`verified: false`): 20 km, 100 MW, 110 kV does not qualify, no published
  capacity is no exclusion, two lines, 3-4 years, which station classes count, ranking keys. Rules from Aleksander's
  mail of 16.12; the instruction waits for Przemysław Pidek's acceptance, so the tab is marked beta.
- **E1:** migration 0024 `sites.node_osm_id` (nearest `NODE_220_400` of station class `operator_gpz`, any distance) and
  index. The search links the sites it writes (`station_link.link_powiat`); `dclh backfill-node-id [--write]` fills stored
  sites in batches, no rescore. Customer and generator switchyards do not count (default of the plan).
- **E2:** `GET /api/stations` (`max_km`, `min_mw`, `profile`, `limit`) and `GET /api/stations/{id}/sites`
  (`dclh_api/stations.py`). A site counts under its nearest operator station when within `max_km` of it, not excluded,
  and `estimated_mw >= min_mw`; "qualifying" also leaves out red verdicts of the profile (default `built`). Lines
  entering a station: OSM ways of 220 kV and above with an end within 300 m (`estimated`).
- **E4:** MCP `top_stations(max_km, min_mw, limit)`, same rows as the API.
- **Tests:** `tests/unit/test_node_stations_db.py` (two stations plus a closer customer one; counts equal the site list
  filtered by `max_node_km` for the same node; API/MCP parity), `StacjePage.test.tsx`, `focusFromParams`.
- **Open points (E5 and the final instruction):**
  - A site belongs to its nearest station only; a site within 20 km of two stations shows under one.
  - Closed-switchyard, ODB and planned-PSE-station flags per station are not shown: those lists live in raw snapshot
    files, not in the database the API reads.
  - (Decided 19.12.2026, see the E5 section above: two independent lines = two independent stations.)
  - The map link centres on the station (zoom 9); the 20 km ring is not drawn.
  - The profile of the verdicts is fixed to `built` in the page; no switch yet.
- **State:** see the deploy note below once shipped.

## Raw data and database dumps in Cloudflare R2 (18.12.2026)

- **What:** the VPS disk (59 GB) is nearly full, so `data/raw` (about 15 GB) and the nightly dumps move to the private
  R2 bucket `dc-land` (EU). App and database stay on the VPS. Plan: PLAN.md, "Raw data and backups in R2".
- **How:** `pipeline/dclh_pipeline/r2.py` (boto3, S3 API) behind `SnapshotStore`: write-through (same relative keys, sha256
  in object metadata), read-through (`latest()`, `latest_good()` and `stored_object()` download an evicted object), and a
  size cap with LRU eviction that deletes only objects R2 confirms (same size and hash). Without the four `DCLH_R2_*`
  variables nothing changes. New commands: `dclh migrate-raw-to-r2`, `dclh r2-put`, `dclh r2-lifecycle`.
  `scripts/backup_db.sh` uploads each dump to `backups/`.
- **Tests:** `tests/unit/test_r2.py` (moto): write, read-through, LRU, never evicting unconfirmed objects, migration
  verify-before-delete. Not covered by tests: the real Cloudflare endpoint.
- **State (18.12.2026):** deployed (#260, #262). The migration ran on the VPS: 117,676 objects (14.8 GB) verified in R2
  (size + sha256), `data/raw` trimmed from 15 GB to 2.1 GB, free disk 6.8 GB → 18 GB. A first dump went to
  `backups/` (940 MB, verified); read-through checked on prg, osm_power, isok, rcn and bdot10k. The bucket token cannot
  set lifecycle rules, so retention is done by `dclh r2-put --keep-newest 30`. First trim was one head request at a
  time (5 files/s); #262 made it parallel (120 files/s). Not yet seen: a full nightly search with R2 on.

## Existing buildings block a site: "teren zabudowany" (17.12.2026)

- **Why:** two sites near Wrocław (site-95bad491aa77, Biskupice Podgórne, built "Warto"; site-fdced9c27877, Bielany
  Wrocławskie, container "Warto") stand in working logistics parks. The app only read residential buildings, and
  production MPZP (25/25 points) is exactly what an already built industrial park has.
- **What:** BDOT10k `OT_BUBD_A`, every function (the same powiat zip as housing), feeds `built_up_pct` and
  `built_free_ha` (`model/features.py`). Profiles: over 5% under buildings or too little free land is red,
  any building caps at yellow with a satellite-photo check, a powered brownfield is only capped
  (`docs/SCORING.md`). The parcel check reports the share; the RTB facts table lists both facts; the site card links
  the Google Maps satellite photo.
- **Stored sites:** `dclh backfill-buildings` (dry run, then `--write`) reads the zips on disk, then `dclh reprofile`.
  Powiats without a zip on disk are listed; their next search fills the facts. Runbook: `docs/RUNBOOK.md`.
- **Checked on live data (powiat 0223 zip, 76,521 buildings; site outline approximated by a disc of its area, as
  the EGiB parcels were not at hand):** Bielany 75 ha site 32.6% built (26 buildings, mostly warehouses), red for both
  profiles; Biskupice 11 ha site 6.8% (three industrial halls), 8.3 ha free: red for built, and with the threshold at
  5% (owner, 17.12.2026; it was 10%) red for container too. The 20 m clearance is a desk choice.

## Housing distance aligned with TAK Partners: exclude under 150 m, penalty under 400 m (16.12.2026)

- **What:** TAK Partners investor checklist v1.6 (15.12.2026): nearest home over 400 m meets, 150–400 m is
  conditional (noise screens), under 150 m needs a special assessment. Owner's request 16.12.2026.
- **Changes:** `hard_filters.residential_within_m.threshold_m` 100 → 150 (the clear area `residential_clear_ha` is
  measured at this distance); the 10-point penalty now applies below 400 m (`RESIDENTIAL_PENALTY_M` in `engine.py`,
  was 300 m) and its key is `penalties.residential_near` (was `residential_100_300m`; Settings reads the YAML, no
  stored overrides to migrate). RTB "Koncepcja" yellow line `rtb.residential_yellow_m` 300 → 400. The parcel check
  buffer follows the engine constant. Profiles (`profiles.yaml`) are unchanged: "Budowane" already ramps 250–400 m.
- **Stored sites:** `rescore-all` moves the penalty (it uses the stored `residential_min_m`), but the hard filter
  reads `residential_clear_ha`, which stored sites have measured at 100 m. A site with 100–150 m housing is excluded
  only at its powiat's next search.

## 5 ha minimum within 50 km of Warsaw (TAK Partners criteria, 16.12.2026)

- **Why:** TAK Partners' investor checklist (v1.6, 15.12.2026) asks for 10 ha net, but 5 ha in Warsaw and up to about
  50 km from its centre. The owner asked to align (16.12.2026).
- **What:** `area_zones` in `config/scoring.yaml` (one zone: centre Pałac Kultury i Nauki, EPSG:2180 `[636979, 486965]`,
  50 km from the site centroid, 5 ha, 12 MW/ha so 5 ha still carries 60 MW). Applies to the area, net-area (flood,
  forest, mining) and housing filters, land size points, the built profile, the search's cluster minimum, the RTB land and concept workstreams,
  `dclh rescore-all` and `dclh reprofile`. Details in `docs/SCORING.md`. The list's default area filter is now off
  (it was 10 ha, which would hide the 5–10 ha sites); Settings shows the zone.
- **Data:** stored sites keep their old scores until `dclh rescore-all --write` and `dclh reprofile` run. 5–10 ha clusters
  were dropped by the earlier searches, so they appear only after a new search of the powiats in the circle: grójecki,
  piaseczyński, warszawski zachodni, grodziski, żyrardowski, nowodworski, Warszawa, pruszkowski, sochaczewski (and the
  edges of płoński, otwocki, legionowski, skierniewicki). Their last searches took about 13 hours together (KIMPZP and
  KIUG sampling of the new sites comes on top).

## Distance to protected nature areas: TAK question 4.4 (16.12.2026)

- **What:** four facts, `dist_natura2000_km` (SOO or OSO), `dist_nature_reserve_km`, `dist_national_park_km`,
  `dist_landscape_park_km` (the park, not its buffer zone): km in EPSG:2180 to the nearest area, 0 inside it,
  `gdos`, `verified`, `as_of` = the GDOŚ snapshot. Informational, no score change. Shown on the site card
  ("Odległość od form ochrony przyrody"), in the RTB facts table and in MCP `get_site` (`features`, and Polish
  lines in `context_pl`).
- **Extent:** the GDOŚ layers are loaded nationwide from one snapshot (not per searched powiat), so only the
  national border can cut them. When the nearest Polish area is farther than the border (the PRG country outline,
  territorial sea included), an area abroad may be nearer, so the fact is `missing`. On 3,000 random stored sites:
  national park missing 16%, landscape park 3%, reserve 2%, Natura 2000 0.5%.
- **Not done:** ecological corridors. GDOŚ publishes `GDOS:korytarzeEkologiczne` on the same WFS, but our `gdos`
  snapshot does not include it.
- **Existing sites:** `dclh backfill-nature` (RUNBOOK); new searches compute the facts themselves.
- **Tests:** `tests/unit/test_nature_distance.py`; web `NatureDistances.test.tsx`.

## Distance to the nearest passenger airport (16.12.2026)

- **What:** every site gets `dist_airport_km` and `airport_name` (TAK question 1.26): straight-line km in EPSG:2180
  to the nearest of 15 airports with scheduled traffic in `connectivity.airports` (scoring.yaml). The list is every
  Polish aerodrome OSM tags with an IATA code; the points are the OSM airport centres, checked 16.12.2026. Confidence
  `estimated` (a centre point, not the terminal). Shown on the site card ("Najbliższe lotnisko"), in the RTB facts
  table, in MCP `get_site` `context_pl` and `compare_sites` `airport` ("Lotnisko Katowice (KTW): 24 km"). No points.
- **Stored sites:** `dclh backfill-airports [--limit N]` merges the two facts into `detail.features`; scores,
  verdicts and `site_history` stay untouched, and a rerun skips filled sites.
- **Not done:** travel time. It needs a road router: a public routing API has usage limits or costs, and a
  self-hosted OSRM with the Poland extract needs several GB of RAM on the VPS. Foreign airports (Berlin BER near
  the western border) are not in the list; add them to `connectivity.airports` if wanted.

## Natura 2000, park and reserve exclude on any overlap (16.12.2026)

- **Why:** the TAK Partners investor checklist (v1.6) treats any location in Natura 2000 as a blocker. Since #247 a
  nature overlap that left 10 ha was built around; the owner chose to exclude instead ("A: wyklucza zawsze").
- **Rule:** score and both profiles exclude / go red on a Natura 2000, national park or reserve overlap over 0.5% of
  the site and at least 0.1 ha (smaller is a geometry sliver). Flood, forest and mining keep the net-area rule.

## A short act list no longer fails the weekly plan-register refresh (15.12.2026)

- **What happened:** job 1616 (14.12, 2 h 15 min, RU answering 504) failed on `got 1264 of 1272 plan acts`: no silent
  tile, but 8 acts the service refused even one by one (more than `MAX_ACTS_SKIPPED` = 5).
- **Fix:** a refused single act is asked once more. A list still short is filled in from the last good snapshot,
  as for a silent tile; `missing_acts` goes in the job summary. The fetch fails when no last list exists or when
  more than 5% of the nationwide count is missing. Not verified live: whether those 8 acts answer later (the worker
  logs of job 1616 were gone, and a full fetch takes 2 h).

## A silent tile no longer fails the weekly plan-register refresh (14.12.2026)

- **What happened:** job 1604 (13.12.2026) failed after 18 min on `RU: no answer for plan acts in tile (520000, 100000,
  615000, 200000)`; the 06.12 run was fine. Checked live on 14.12: a page of 10 acts in that tile is refused (400), but
  every single act answers (3 to 10 s each), so it was a service-side hiccup, not a permanent hole.
- **What the refresh does with the list:** the register is a JSON snapshot, not a DB table, so nothing is deleted. A
  failed fetch raised before writing and the verdicts kept the last good list. The real risk of an incomplete list is
  the other way round: a gmina missing from it reads as "planless".
- **Fix:** a tile with no answer is recorded (`silent_tiles`) and skipped. The acts of the last good snapshot are merged
  in next to the fresh ones, so nothing is lost for that tile (stale acts may stay until the next clean run). More than
  5 of the 56 tiles silent fails the job. The job summary has `silent_tiles`.

## A refused RU tile no longer fails a powiat search (13.12.2026)

- **What happened:** night of 12.12.2026, three powiat searches (1407, 1409, 1419) failed on
  `ValueError: RU: the server refused 10 features of app-mpzp:AktPlanowaniaPrzestrzennego`: one tile whose
  every page the service refused, so the layer could not be built complete and the whole search was lost.
- **Fix:** service-side RU failures (refused or failing tiles, an incomplete answer, a WFS exception report, an
  incomplete plan-act list) raise `RuServiceError` (a `ValueError`). `load_area_layers` treats it like an
  exhausted RU budget: all four RU layers are left out, zoning stays `unknown`, KIMPZP still answers per
  site, and the run summary's `ru.reason` reads `service error: ...`. Errors that point at our own code (a
  missing field, a wrong layer, the bbox check) still fail the search.
- **Not covered:** job 1597 (13.12.2026) failed on an EGIB parcel request (`400 Internal Server Error` from
  mapy.geoportal.gov.pl). Parcels cannot be left out, so that one still fails the search; the planner retries
  the powiat.
- **Throughput, still open:** with RU capped, KIUG (~53 min) and KIMPZP (~35 min) now take most of a powiat
  search (about 2.3 h), so one powiat a night gets done.
