# Status

## Full rescore of stored sites; rescore-all keeps the outside-AOI exclusion (22.12.2026)

- **Bug (#302):** `rescore-all` dropped the planner's "outside the search area" exclusion, which is not a scoring
  rule; a dry run would have put 34,114 sites east of the Vistula back on the lists. It is now carried over.
- **Production:** backup `dclh-nightly-20261222-1036.dump`, deployed 0286b91e, then `rescore-all --write --limit
  50000` in 9 batches with `VACUUM sites` after each. 407,937 rows written (mostly wording), 516 scores changed
  (the #299 brownfield bonus), excluded 117,264 before and after. This closes the "not done" note below.

## Audit fixes 2: one rating path, PSE 100+ and housing (22.12.2026)

- **One rating module** (`scoring/rating.py`): search, deepening, `rescore-all` and `reprofile` pick rules, verdicts and
  columns in one place. `rescore-all` now redoes the verdicts with the scores, and its dry run lists both. Deepening uses
  the latest act list and keeps the "outside the search area" exclusion (it dropped both before).
- **PSE 100+:** the soft score reads the distance to the PSE station, not 110 kV GPZs and DSO headroom; the land minimum
  near Warsaw is 8,3 ha (100 MW), not 5 ha. The verdict is in `site_history` and `what_changed` (migration 0029).
- **Housing** costs points once: the hard filter or the 400 m band, not both. The 150 m limit (TAK) is unchanged.
- **Criteria without a source** no longer raise the upside or lower the completeness.
- Migration 0029 drops the unused tables `buildings` and `settings` when they are empty.
- **To do after the deploy:** a dry run of `rescore-all`, then `--write` once the owner agrees. Until then stored sites
  keep the old scores and a re-searched powiat gets the new ones.

## Audit fixes 1: queue, fresh grid data, on-demand jobs (22.12.2026)

- **Queue:** unsearched priority powiats go by prospect score, not by the date added, and every third slot among them is
  a powiat whose plan register (RU) was cut off. Before, 101 waiting priority powiats kept both rules from working.
- **RU pages last longer:** the answer cache stores gzipped bodies under the same 1.5 GB cap, so a catch-up finds the
  pages of the earlier search. Powiats cut off before the deploy lost their pages and start once more from zero.
- **Scheduled refresh** (`source_refresh.py`, job `refresh_sources`): OSM grid on Sundays 08:00, GDOŚ, Tauron and Energa on
  the 2nd of the month. A snapshot that does not parse, or a grid that lost over 10% of its stations or lines, is
  dropped and the last good one stays. The two newest OSM extracts are kept (disk and R2), older ones are deleted.
  Not measured yet: time and memory of a full run on the VPS. Stored sites get the new grid at their next search.
- **On demand:** "Sprawdź glebę i plan" is its own job kind (`deepen_site`) on the check worker, so it does not wait for
  the night's searches. A manual search (`search_now`) is claimed before the planned ones.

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
- **Known issues:** `/api/stations` took 3-10 s from the owner's browser on 22.12.2026; not changed here. The list has no filters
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

## Realistic connection timing and closed-switchyard wording: backlog D1 + D4 (11.12.2026)

- **D1:** `connection_timing` in `config/scoring.yaml` gained `design_permits_months` 12, `mpzp_change_months_max` 36,
  `transformer_lead_months` 24, `cable_lead_months` 18, `switchgear_lead_months` 18 (all unverified, from the
  grid expert meeting of 10.12.2026; same for 110 kV and 220/400 kV). The card's "Harmonogram" now lists conditions,
  design and permits (parallel to equipment orders), the three deliveries, an MPZP change, and the build; the note
  names the transformer as the usual critical path ("ponad 2 lata od warunków do zasilania"). MCP `connection_costs`
  `timing` returns the same keys; `/api/config/scoring`, `openapi.json` and `schema.d.ts` regenerated; the parity
  test covers the new keys. The RTB annex has no timing block (C1 kept it out), so nothing to change there.
- **D4 (owner's call, to confirm):** `closed_switchyard_penalty` lowered 15 → 5, not removed. The score line says the
  PSE list is not a dead end because PSE shares bays; the "do sprawdzenia" hint asks PSE about sharing. The
  "strong" to "possible" tier downgrade for small plots is unchanged. `sources.yaml` `pse_avail` `used_for` now reads
  "Planowane stacje PSE, nie dostępna moc".
- **Rescore needed:** the penalty change moves the stored score of the 142 sites with a closed switchyard nearby (2
  with score 60+). It reaches them only through `dclh rescore-all` (RUNBOOK, dry run first, backup, owner's yes) or
  their next powiat search. Nothing was run. The timing change needs no rescore.
- **Tests:** web needed no DB; the DB-backed tests (incl. `test_mcp_mount`) skip or fail locally without Postgres.

## KIMPZP and KIUG sampled at the same time (14.12.2026)

- **What:** a powiat search asks KIMPZP (mapy.geoportal.gov.pl) and KIUG (integracja.gugik.gov.pl) about the kept
  sites on two threads instead of one after the other (`_sample_concurrently` in `search.py`). On the December runs
  they took about 2100–3900 s and 3200–4900 s, so a search should get about 35–65 min shorter.
- **Per-host rate unchanged:** `PoliteClient._throttle` reserves each host's next slot under a lock and sleeps
  outside it; two threads on one host still go out `1/rate_limit_per_s` apart. The response cache's hit/miss
  counters are locked. EGiB (also geoportal) runs before the sampling, never beside KIMPZP.
- **Not parallel:** RU (`area_ru`) feeds the hard filters that pick the sampled sites, so it still runs first, with
  its budget unchanged. Overlapping RU with the EGiB parcel download is possible but not done.
- **Failures:** the first failure is raised after both threads end; the other sampler stops at its next point
  (`SamplingAbortedError`). The night-window stop reaches both through `stop_sampling`. No DB access in the threads.

## One slow service can no longer eat the night window: RU budget and deadline checks (11.12.2026)

- **What happened:** night of 11.12.2026, jobs 1578–1580 succeeded but 1580 (powiat gostyniński, 1404) took 3 h 53 min:
  the Rejestr Urbanistyczny WFS answered 504 for most of 02:40–04:40 UTC and its fetch took about 2 h 45 min. Jobs
  1581–1585 were skipped ("after the night window closed"). The RU step was also missing from `step_seconds`.
- **RU budget:** `RuBudget` (`sources/ru.py`) caps the RU requests of one powiat search: `DCLH_RU_BUDGET_S` (default
  2100 s, never beyond the job's `not_after`) and `DCLH_RU_MAX_CONSECUTIVE_FAILURES` (default 15 failed requests in a
  row: 5xx or timeout; a 400 on a broken feature does not count). When it runs out, the search carries on without
  the RU layers (all four or none, so a half-fetched plan never reads as "no plan"): zoning is `unknown`, as for a
  place with no plan, and KIMPZP still answers per site. Pages already answered stay in the response cache, so the
  powiat's next run resumes instead of starting over. WARNING in the log; the run summary has
  `ru_budget_exhausted` and `ru` (reason, seconds, requests, failures, `tiles_fetched`, `tiles_skipped`).
- **Timing:** `step_seconds` now also has `area_flood`, `area_mining`, `area_bdot10k` and `area_ru`.
- **Deadline during a job:** `search_powiat(not_after=…)` checks the window after the static and area layers, after
  the parcels (before clustering and scoring) and before KIMPZP/KIUG sampling. Past it, the job ends with
  `skipped: "after the night window closed"` and `stopped_before: <step>`, writes nothing and records no attempt,
  so the planner offers the powiat again. Finishing without KIMPZP/KIUG would have replaced stored sites with
  worse ones.
- **Not covered:** a single request can still run for `timeout_s` × retries (several minutes) past a deadline, and
  the EGIB parcel download is not interruptible mid-way (checked only after it). A powiat that is stopped every
  night keeps its place at the front of the queue.
- **Tests:** `test_ru_budget.py`, `test_search_window.py`, three cases in `test_search.py`.

## Nightly search stalled 27.11–10.12.2026: OSM parse kept on disk (10.12.2026)

- **What happened:** from 27.11 to 10.12 the nightly planner ran 120 powiat searches and 109 failed: 96 at the disk
  guard (5,6–8,9 GB free, a search wants 10 GB), 6 at the OSM memory guard (574–777 MB available, the parse wants
  800 MB), 4 at the `rstrip` bug (fixed in #219), 1 at a source answering 400. New facts (second GPZ, PV farm,
  node distance column) only reach a site when its powiat is searched again, so they stopped spreading too.
- **Memory:** every search parsed the OSM power cut again. On the 3,9 GB VPS, open Claude Code sessions hold about
  1,7 GB and push the rest to swap, so the guard refused. `OsmPowerConnector.parse` now keeps its table next to the
  snapshot (`<snapshot>.power-<filter>.parsed-v1.pkl.gz`, `PARSE_CACHE_VERSION` bumps it); only the first parse
  of a new extract needs the memory. Tests in `test_osm_power.py`.
- **Disk:** 16 GB free on 10.12 at 21:00 (8,9 GB at 01:00 the same night); the cause of the swing was not found.
  The 10 GB guard is unchanged. Watch the next nights in Zadania.
- **Known gap:** nothing tells the team when the nightly search fails night after night; it showed only in Zadania.

## Full rescore of stored sites: `dclh rescore-all` (07.12.2026; PRs #204, #207, #210)

- **What:** every stored site rescored by today's `config/scoring.yaml` from its stored features (no new search).
  Owner's yes 07.12.2026. Kept: features, profile verdicts, `scored_at`; no `site_history` rows. Dry run by default;
  `--write` writes only sites whose stored score detail differs; `--limit` batches the rewrite (RUNBOOK).
- **Run on production 07.12.2026 21:59–22:18** after backup `dclh-nightly-20261207-2142.dump`, with C4 (#208)
  deployed: 225 248 sites, 216 482 written (mostly newer wording), 84 047 scores moved. Average score 42,00 → 40,95.
  "Duży kampus" 56 463 → 0 (the stale flag from before 12.11, which doubled the 220/400 kV node item). 1 647 sites
  fell below 60 (stale flag plus C4's scaled "Opublikowana moc"), 4 rose to 60+. Kąty Wrocławskie
  `site-95bad491aa77` 84,46 → 82,84. A second dry run writes 0. `sites` 3,38 GB after vacuum.
- **Not covered:** facts added after a site's search (second GPZ, PV farm 50 MW+) still wait for the next search of
  its powiat; the rescore uses stored features only.
## Search near PSE stations: `max_node_km` (C2, 07.12.2026)

- **What:** optional filter "Węzeł 220/400 kV PSE do X km" on the site list (`/api/sites?max_node_km=`, web filter
  bar, URL key `wezel`, typed with a Polish comma) and on MCP `search_sites`, `top_picks`, `sites_near` (and so in
  their `verdict_counts`). Sites without the `dist_node_220_400_km` fact drop out when it is set; off by default.
  The MCP description suggests 10–15 km for 200 MW+ projects (grid expert, 07.12.2026).
- **Storage:** migration 0022 adds `sites.dist_node_km` (plain column, partial index `sites_list_node_ix`). Measured
  on production before the change: the JSON read took 12,7 s for a count; an expression index was ignored by the
  planner (6,6 s). A stored generated column was ruled out: it rewrites the 3,4 GB table and the VPS disk had
  2,4 GB free. The search writes the column next to the detail; the migration backfills `standard` rows only, small
  plots get it on their powiat's next search. `rescore-telecom` does not touch the node fact, so it cannot drift.
- **Tests:** `tests/unit/test_node_filter_db.py` (API and MCP totals equal, NULL fact left out, no filter = no
  change, write path and backfill); web `sites.test.ts` and `SiteList.test.tsx`.
## C3: RTB power checklist and large PV farm fact (07.12.2026)

- **RTB "Moc":** four fixed "Do weryfikacji" lines from the grid expert (two-sided PSE supply and a separate bay, room
  for a new bay, cable route, GPZ layout H4/H6); no status. The nearest OSM solar plant of 50 MW or more is named
  with MW and distance within 20 km, with the note that a station with many generation connections welcomes a large
  load. Informational only.
- **OSM:** `power=plant` multipolygon relations are now read (most large PV farms), which also feeds `bonus_res`.
- **Not populated yet:** stored sites get `dist_pv_farm_50mw_km` at the next search of their powiat; no backfill
  command. Power-plant audit: see `docs/PLAN.md`, C3.
## RCN price units and multi-parcel deals (07.12.2026; PR #201; deployed 07.12.2026)

- **Bug:** the site card's RCN prices were 10 000 x too low in powiats that send areas in m² (Kąty Wrocławskie
  `site-95bad491aa77`: agricultural median 0,02 zł/m²). The WFS sends `DZI_POW_EWID` / `NIER_POW_GRUNTU` without a
  unit; 167 powiats send ha, 98 m², 6 mix both, and we read everything as ha. Multi-parcel deals also used only the
  first feature's price and area. Details and the field list in `docs/SOURCES.md` (`rcn`).
- **Fix:** unit per parcel from its polygon area; deal price `TRAN_CENA_BRUTTO`, area summed over parcels; deals that
  mix built and unbuilt property, mix shares or have parcels outside the powiat are not comparable. An import replaces
  the powiat's rows and fails when the powiat's agricultural median is outside `rcn.sanity_agri_median_zl_m2`
  (0,5–500 zł/m², `config/scoring.yaml`). `dclh rcn-check` checks stored data per powiat and AOI-wide.
- **Done:** powiat 0223 re-imported 07.12.2026 (15 min; 89 880 deals, 11 597 comparable, powiat agricultural median
  11,30 zł/m²). Card of `site-95bad491aa77` after it: agricultural 124 sales, median 100,67 zł/m² (p25 8,46, p75
  269,95); other 44, median 403,71.
- **Known issue until the full re-import:** every other powiat still holds rows parsed the old way, and a 10 km circle
  that crosses into one mixes them in (the card above: "other" p25 0,79 comes from Wrocław city 0264). The full
  re-import is queued by a one-off entry in `piotr`'s crontab on the VPS for **08.12.2026 10:00**
  (`dclh enqueue import_rcn --payload '{"all": true}'`, log `~/rcn_reimport_20261208.log`; remove the entry after it
  ran). Old snapshots cannot be re-parsed: they hold no polygon area.
- **After the re-import:** `dclh rcn-check`; card of `site-95bad491aa77` again; the three worked examples in the
  geoportal RCN viewer (docs/PLAN.md, "Handoff 07.12.2026"); `asking_outlier` on one site with a typed asking price.

## Fibre nodes for `conn_telecom` (UKE SIIS archive, 20.11.2026)

- **Why:** partner request (19.11.2026): say whether fibre is near a site. `conn_telecom` (2.5 of the 5 connectivity
  points, full at 2 km, zero at 15 km) had no data, so every site scored 0 there.
- **Source:** UKE's live services are closed (PIT GeoServer 404 on every documented path, SIIS API host times out;
  details and HTTP answers in `docs/SOURCES.md`, `uke`). The data is the last SIIS archive on dane.gov.pl (CC0, data
  as of 31.12.2021). `dclh fetch uke` downloads the 780 MB RAR, reads two CSV views with `bsdtar` (added to the
  Python image) and keeps **97,534 nodes with a fibre interface** and coordinates as a 1 MB CSV. Radio-only and
  copper-only nodes are dropped: with them 83.5% of sites would sit within 2 km of a node.
- **Fact:** `dist_telecom_node_km` (`telecom_node_km_fact`, source `uke`, confidence `estimated`, `as_of` 31.12.2021:
  the data date, not the download date). Missing when the layer is not loaded.
- **No-data handling off:** `conn_telecom` left `NO_DATA_YET`, `NOT_YET_KEYS` and `_NOT_WEAKEST_KEYS`; a missing node
  distance is now a real gap (listed under "Nie wiemy", a row in the Protokół). The "to check" line points to the
  fibre operators and says the distance is an estimate from 2021.
- **Backfill:** `dclh rescore-telecom` fills the distance on every stored site and moves its score by the telecom
  item only (`rescore.py`). The stored scores were computed by older rules: on a 1% sample, 1,827 of 2,273 sites
  differ from today's rules, mostly `grid_node` (446 sites, −4.5 points each). A full rescore would have slipped
  that in; it is left for the next search of each powiat, or an owner decision. No `site_history` rows.
- **Dry run (2,000 sampled sites, polygon distance):** score +0 to +2.5 (median +2.5), no verdict changes. Distance
  quantiles 10/25/50/75/90%: 0.25 / 0.8 / 1.84 / 3.16 / 4.47 km. So about half the sites get the full 2.5 points
  and almost none reach the 15 km zero. **Threshold proposal (not applied):** full at 1 km, zero at 8 km, which
  would spread the points over the range the data actually covers.
- **Production (20.11.2026, deployed 9f3c4db):** `dclh fetch uke` 97,534 nodes (32,894 fibre nodes without
  coordinates left out), snapshot 974 KB. `dclh rescore-telecom` 225,248 sites in 5 min 40 s; `sites` grew from
  2.3 to 3.0 GB (vacuumed; `VACUUM` needs `parallel 0`, the db container's /dev/shm is too small for parallel
  workers). Kept sites by voivodeship (TERYT prefix): coverage **100% everywhere**; median km / share within 2 km:
  02 dolnośląskie 1.97 / 51% · 04 kujawsko-pomorskie 1.99 / 50% · 06 lubelskie 2.72 / 32% · 08 lubuskie 2.02 / 50%
  · 10 łódzkie 2.01 / 50% · 12 małopolskie 1.52 / 76% · 14 mazowieckie 0.95 / 82% · 22 pomorskie 1.74 / 55% ·
  30 wielkopolskie 2.56 / 39%. `site-95bad491aa77` (Kąty Wrocławskie): a fibre node lies on the site, 0,0 km,
  2.5 of 2.5 points, `uke`, `estimated`, as of 31.12.2021.
- **Thresholds 1 / 8 km (owner decision 20.11.2026, PR #193, deployed ea9008a):** `config/scoring.yaml` now gives
  full points up to 1 km and zero from 8 km. `dclh rescore-telecom --was-full 2 --was-zero 15` moved each stored score
  by the telecom difference only (225,248 sites in 5 min 32 s, backup `dclh-nightly-20261120-1123.dump`, vacuumed).
  Telecom points now: full 30.1% of sites, partial 69.2%, zero 0.7% (was about half on full); average 2.02 of 2.5.
  Average site score 42.33 → 42.00. Kąty Wrocławskie unchanged (0 km, 2.5 points, score 84.46).
- **Not done:** SIIS lines are not in the archive as geometry (only node-to-node links in other views), so no
  `dist_siis_line_km`. The 2021 data will not be refreshed by UKE; PIT replaces SIIS but needs a login.

Demo:

```bash
docker exec dclh-api-1 dclh fetch uke --reuse     # parsed 97534 rows
docker compose -f infra/docker-compose.yml exec -T db psql -U dclh -d dclh -Atc \
  "select detail->'features'->'dist_telecom_node_km' from sites where site_id = 'site-95bad491aa77'"
# → {"value": 0.1…, "source_id": "uke", "as_of": "2021-12-31T00:00:00+00:00", "confidence": "estimated"}
```

In the app: open the Kąty Wrocławskie card (`site-95bad491aa77`). "Węzeł telekomunikacyjny w pobliżu" is a row
of the Protokół with source UKE and "szacunek", not under "Kryteria bez danych w tej wersji".

## Plan ogólny of the gmina: a frozen gmina is named on the site (13.11.2026)

- **Why:** unknown zoning holds about 13,400 kept 10 ha+ sites at "do weryfikacji", all with the same text. Since the
  31.08.2026 deadline a gmina with no plan ogólny issues no WZ decision and adopts no new or changed MPZP, so a plot
  there with no MPZP is frozen until the gmina adopts its plan. That is a different case from "the plan was not read".
- **New source `ru_acts`:** the register's nationwide list of plan ogólny acts (`RuActRegisterConnector` in
  `sources/ru.py`, `docs/SOURCES.md`). On 13.11.2026: 789 acts, **504 in force** (245 in preparation, 39 at adoption).
  `dclh fetch ru_acts` asks the country in 100 km tiles (deep paging times out), takes about 10 minutes and keeps a
  small JSON (gmina, status, title, date), not the extents.
- **New fact `gmina_plan_ogolny`** (`in_force` verified | `none` estimated), by the six TERYT digits of the site's
  first parcel. A search stores it with the site; `dclh reprofile` reads the latest list for every stored site (into
  the verdict only, the stored features are not rewritten: that would cost about 1 GB of disk).
- **Verdict:** the category does not change (unknown is not bad until the register is complete on 30.11.2026). The
  blocking "to check" item of a site with no plan found now says either that the gmina has no plan ogólny (no WZ, no
  new or changed MPZP; ask the gmina about an MPZP and the plan's date) or that the gmina has a plan and only the
  zone was not read. With no act list fetched the old text stays.
- **Measured on production (13.11.2026, kept 10 ha+ sites):** of the 13,757 "do weryfikacji" built sites, 13,288 lie
  in 401 gminas with no plan ogólny in force (frozen unless an MPZP exists) and 469 in gminas that have one (the zone
  was not read, mostly because the plan is newer than the search: search those powiats again).
- **Follow-up (15.11.2026):** the job `refresh_plan_register` (crontab, Sundays 10:00) refetches the list and redoes the
  verdicts; the site list has a filter "Gmina bez planu ogólnego" (`frozen_gmina`, URL `zamrozone=1`), which matches the
  new to-check key `zoning_frozen`. The profile card already shows the gmina text, so the "Ścieżka planistyczna" block
  stays as it was (the stored features do not hold this fact). No map layer.
- **Not done:** a site spanning two gminas takes the gmina of its first parcel; a draft plan's stage (elaboration,
  adoption) is in the snapshot but not used. After 30.11.2026 the
  owner can decide whether "no MPZP and no plan ogólny" should become red.

## RCN land-price comparables (12.11.2026; Rzepin RTB spec 6; PRs #180, #182, #184; deployed 12.11.2026)

- New source `rcn` (`sources/rcn.py`): the national RCN WFS (`ms:dzialki`), checked live 12.11.2026. **The service uses
  northing-first axis order** (BBOX and `posList`); the connector swaps both and rejects points outside Poland. Features
  are filtered by powiat `TERYT`; a transaction on several parcels becomes one row (area-weighted point). The notary
  (`DOK_TWORCA`), deed numbers and the parties are never read, not even into the raw snapshot (tests check this).
- Table `land_transactions` (migration 0020) holds a point per transaction, not the polygon; `site_asking_prices`
  holds the team-wide asking price per site. `dclh import-rcn <powiat>` upserts by transaction id; job kind `import_rcn`
  (`{"powiat": ...}` or `{"all": true}`, which queues one job per AOI powiat); crontab queues the `all` job on the 1st
  of each month at 10:00. Apartments are not stored.
- `comparables.py` (pure, table-driven tests): undeveloped, free market, share 1/1, price and area above zero,
  zł/m² = price / (ha x 10 000), agricultural (`gruntyRolne`) apart from the rest, 10 km and 36 months, median/p25/p75,
  count, date range. Thresholds are the `rcn:` block of `config/scoring.yaml` (agricultural sales under 0,5 ha and
  other under 0,1 ha are left out; radius, months, min count, outlier factor). Each group widens to the powiat on its
  own when it has fewer than 5 transactions in the circle (`widened` per group). Confidence per group: `verified`
  (n >= 5, not widened), `estimated` (widened or fewer than 5), `missing`. The outlier check uses the agricultural
  median shown (`asking_outlier_widened` says it was the powiat's).
  Transactions dated in the future (the live register has a few) are ignored.
- API `GET /api/sites/{id}/prices` and `PUT /api/sites/{id}/asking-price` (`{zl_m2: number | null}`); outlier flag when
  asking > 10 x the agricultural median. MCP `get_site` carries a compact `price_comparables`. `coverage` has an `rcn`
  item (an area counts as covered from 20 transactions) and `rcn_count` / `rcn_weak` per area; the Sources page table
  shows "Transakcje RCN" with "słabe dane" under 20. Site card section "Ceny transakcyjne (RCN)".
- No score impact. First all-powiat import 12.11.2026: 163 of 270 powiats done (1,31 mln transactions). 99 failed on a
  GUGiK outage (`Database connection failed`, from 15:06) and are re-queued with `dclh enqueue import_rcn`; 8 failed on
  connector bugs fixed in PR #184 (big cities over the page cap now split into quadrants; control characters in
  free text are stripped). Rzepin (0805): no qualifying sales within 10 km, the powiat medians are used (agricultural
  15,05 zł/m2 from 5 sales). The DB tests (`tests/unit/test_prices_db.py`) were not run locally
  (no PostGIS here, CI runs them). Small plots (a few hundred m2) are included in the medians as the register has them.

## RTB evidence: power evidence ladder and annex export (12.11.2026, Rzepin RTB spec 9; PRs #181, #182, #183; deployed 12.11.2026)

- Table `power_evidence` (migration `0021`, no free text): level `rumour` | `informal_opinion` | `application_filed` |
  `conditions_issued` | `agreement_signed`, document date, conditions expiry (only for the last two), http(s) link,
  updated by/at. No row reads `rumour`. `PUT` / `DELETE /api/sites/{id}/power-evidence`; the site detail carries
  `power_evidence`; MCP `get_site` shows the level and dates (read only, no link). Card editor "Dowod mocy".
- `rtb.py` proposes six workstream statuses with Polish reasons (fact, source, date); thresholds in `rtb:` of
  `scoring.yaml`; rules in `docs/SCORING.md`. Rzepin, as stored on 12.11.2026 (rumour): land yellow (compactness 0,24),
  power yellow, planning yellow, environment yellow (deposit "Rzepin", 63%), concept and commercial yellow.
- `GET /api/sites/{id}/rtb` (JSON) and print page `/lokalizacje/:id/rtb` ("Aneks RTB" link on the card): map, red flags,
  statuses, power evidence, connection cost (at `project_mw`, from `scoring.yaml`), RCN section, facts table with
  verified / estimated / missing. "Pobierz PDF" is the browser print dialog (A4); "Pobierz JSON" saves the export.
- `price_comparables` comes from `site_prices` (wired in PR #182); "Brak danych RCN" shows until the powiat is imported.
- Fixed in PR #183: sites on a deposit (2833) returned 500 on the card, the annex and parcel checks, because the
  list-valued `deposit_list` fact failed `FactOut`. `_fact_map` now leaves list-valued facts out.
- Known gap: forest, flood, Natura 2000 and deposit outlines are not stored (only their share of the site), so the
  annex map draws the site, 110 kV lines and stations; the share of each constraint is in the facts table.
- Migration number: this branch uses `0021` (down revision `0019`); renumber against the parallel `0020`.


## Target MW and the large-campus flag (11.11.2026; Rzepin RTB spec 4, task 3; PR #179; deployed 12.11.2026)

- `target.target_mw` (default 60, must be at least `mw_min`) is the project size sought. `project_mw = min(estimated_mw,
  target_mw)` is now the headline power; `spare_ha = max(0, area_ha - target_mw / mw_per_ha)` is land left for a second
  phase. `estimated_mw` stays (area x 6 MW/ha) and is labelled "pojemność terenu" in the UI.
- The "duży kampus" flag and the 220/400 kV requirement fire only when `target_mw > large_campus_mw`, so a 41 ha site
  is a 60 MW project with spare land, not a 248 MW campus.
- Spare land is added to the expansion reserve (`land_expansion`) next to the neighbouring parcels. They are different
  land, so nothing is counted twice; the explanation names both parts.
- `project_mw` and `spare_ha` are in `SiteScore` (and so in `sites.detail`), the API summary, `search_sites`,
  `get_site` and `compare_sites`, and the web card and list. Rows scored before this get them computed from the area.
  Re-run scoring to refresh the stored flags. `min_mw` still filters on `estimated_mw`.
- The connection cost calculator on the card now starts from `project_mw`.
- Not done: Settings still only displays the target block (it is read-only), so `target_mw` is edited in
  `config/scoring.yaml`.

## Mineral deposits: penalty and PSI cancel (11.11.2026, Rzepin RTB spec 2)

- `sources/midas.py` now also loads MIDAS layer 0 (documented deposits) as kind `mineral_deposit`. Live fields checked
  11.11.2026: `NR_ZLOZA`, `NAZWA_ZL`, `KOPALINA`, `AKTUALIZACJA`. Layer 0 has **no status field**, so the deposit
  development status (P/R/E/Z) is not available: `deposit_list[].status` is empty. Needs another source if the owner wants it.
- Site facts `deposit_overlap_pct` and `deposit_list` (name, mineral, status) carry `midas` / `as_of` / `verified`.
  A snapshot taken before this change has no layer 0: the facts stay missing (not "no deposit") until `dclh fetch midas`.
- Penalty `mineral_deposit` (8 pts) for any overlap, no hard filter (status E included for now).
  `bonus.deposit_cancels_psi: true` sets `bonus_psi` to 0 with a reason "do weryfikacji z KSSSE". The legal basis is unconfirmed.
- Parcel check: new next step `deposit` (geological opinion, plan ogólny); site card "do sprawdzenia" lists the fired penalty.
  The sheet draws the deposit outline.
- `scoring_rules` lists the penalty and the switch; `coverage` accepts `pen_mineral_deposit` (share of sites with the layer, per area).
- Not run here: web checks (no node/pnpm on this machine) and database tests. Rescore on the VPS after `dclh fetch midas`.

## Substation classification: only DSO/PSE stations are connection points (11.11.2026, Rzepin RTB spec 1)

- `classify_station()` (`model/grid.py`) gives every OSM substation a `station_class`: `operator_gpz`, `generator`,
  `customer` or `unknown`, with a `class_source` (`osm_substation_tag`, `osm_operator_tag`, `name_pattern`,
  `operator_list`) and a confidence. `substation=generation|industrial` and names such as "GPO …", farma, FW, PV,
  elektrownia, stacja odbiorcza mean "not the operator's". A station named in a DSO capacity list is upgraded to
  `operator_gpz`, `verified` (`upgrade_listed_stations`, used in `layers.py`).
- `osm_power.parse()` now keeps the `owner` and `substation` tags. Migration 0018 adds `station_class`, `class_source`,
  `class_confidence` to `substations`; run `dclh load-grid` once to fill them (old rows read `unknown`).
- Score: GPZ distance points are full for `operator_gpz`, `grid.unknown_station_weight` (0.5) for `unknown`, none for
  `generator`/`customer`. A generator or customer station within `grid.other_station_context_km` (3 km) is a context
  line with 0 points ("możliwy cable pooling lub PPA"). Features stored before this change count all GPZs in full
  until the next rescore.
- MCP: `nearest_gpz` is the nearest operator GPZ (else the nearest `unknown`, labelled); `nearest_other_station` is new.
  `coverage` returns `station_classes` (counts and `unknown_share` per voivodeship). The map popup of a station shows
  the class and its source.
- **Not done / to check:** `dclh load-grid` classifies from tags only (no DSO-list upgrade), so the map and
  `nearest_gpz` can show `unknown` for a station the score treats as verified. The class shares are not measured on
  production yet: after `load-grid`, read `coverage` (`station_classes`); if `unknown_share` is above ~40% in a
  voivodeship, report it before relying on the 0.5 weight. The web checks were not run (no Node in the build sandbox).
## OUZ and the planning path from the Rejestr Urbanistyczny (11.11.2026, task 4 of the Rzepin RTB spec; PR #179; deployed 12.11.2026)

- `sources/ru.py` also reads the OUZ layer, the plan act and the zone limits (`docs/SOURCES.md`). `model/planning.py`
  turns them into site facts with source `ru`: `in_ouz` (yes / no / partial), `planning_path` (MPZP obowiązuje,
  potrzebny MPZP lub ZPI, WZ możliwa; `estimated`), `plan_ogolny_act` (resolution number) and `plan_ogolny_from`,
  and the zone limits `zone_max_height_m`, `zone_max_build_up_pct`, `zone_min_pbc_pct`, `zone_max_intensity`.
  Checked live on gm. Rzepin: a site in a strefa gospodarcza outside the OUZ gets "potrzebny MPZP lub ZPI", 20 m,
  70%, 20%.
- A gmina with no plan ogólny in force in the register gets no facts: it stays "do sprawdzenia", not bad. Where the
  facts exist, the "OUZ" to-check item is gone. New to-check items: the path (outside OUZ), the plan's validity
  (journal publication, not annulled, with the resolution number) and, at a height limit of 20 m or less, the
  chimney and cooling flag (`HEIGHT_FLAG_M` in `profiles.py`).
- Score: `zoning.zone_allows_dc_outside_ouz: 60` (SG zone, no MPZP, site outside the OUZ or only partly in it);
  `plan_ogolny_SG` 80 stays for sites inside the OUZ or without OUZ data; an MPZP in force stays 100.
- Site card has a "Ścieżka planistyczna" block; `get_site` (MCP and API) carry the facts in `features`.
  The coverage view has a new item `plan_ogolny`: the share of kept sites with a planning path, per area (use
  `level=gmina` for the share of gminas).
- Not done: the adoption date from `DokumentFormalny` (the card shows "obowiązuje od"); sites already stored need a
  new scoring run to get the facts; a WZ possible inside the OUZ is a rule of the reform, not a legal opinion.

## Bug-hunt fixes (11.11.2026)

- **Tests no longer depend on free disk:** three search tests failed on a VPS with under 10 GB free because
  `make_room` read the real disk. They now use the `enough_disk` fixture (`tests/conftest.py`).
- **Check page:** a missing check (`/sprawdz-dzialke/<bad id>`) polled the API every 2 s without end; a 4xx now stops it.
- **Zadania:** a search the worker took after the night window is shown as "Pominięte", not "Zakończone".
- **Score texts:** Polish plurals ("1 działka ewidencyjna", "5 niezależnych linii"); the "built" profile no longer lists the
  container-only plan check. Stored sites show the new texts after their powiat is searched again.
- **Not fixed (found in the same pass):** the same powiats head the nightly queue without being checked (cause not found),
  the "independent 110 kV lines" count (branch `claude/n1-physical-lines`), powiat 0210 failing since 20.10, free disk
  under the 10 GB a search needs, missing HSTS/CSP headers.

## Profile verdicts: green is reachable, both profiles measured against 60 MW (11.11.2026)

- **Why:** no stored site was green in either profile. Measured on production, two causes: the heritage register has no
  source, and a missing answer capped every site at yellow; and 188 of the 196 yellow built sites are plan ogólny
  economic zones, capped at yellow on purpose until the OUZ is confirmed (unchanged).
- **Changed:** a missing heritage answer is still listed but no longer caps the verdict; published GPZ headroom earns
  full marks at 60 MW in both profiles (was 10 MW built, 2 MW container); the container minimum area is 0.5 ha (was
  0.15 ha), the owner's target of 60 MW+ on 0.5 to 2 ha.
- **Replay on the 2,224 production sites that were yellow** (new rules, stored features, kept sites only):
  built 196 yellow becomes 3 green, 183 yellow, 10 red; container (10 ha+) 146 becomes 1 green, 127 yellow, 18 red;
  container small plots 1,554 become 1,523 yellow, 31 red. Red and "do weryfikacji" sites cannot improve under these
  changes, so they were not replayed.
- **Not changed:** the container housing distance (150 m / 80 m) stays; a better number needs an acoustic estimate.
  Unknown zoning still gives "do weryfikacji" (13,538 kept sites): that, not the verdict rules, is what keeps the
  shortlist short. Next: a per-gmina "plan ogólny in force" fact (the 31.08.2026 deadline has passed).
- **After deploy:** run `dclh reprofile` (RUNBOOK). Parcel checks already stored keep their old verdicts.

## MCP: set_stage and remove_from_pipeline (11.11.2026)

- Claude can move a site to a pipeline stage (`set_stage`, the note is kept) and remove its card
  (`remove_from_pipeline`, destructive: the owner note is deleted with it, so Claude asks first).
- Not verified against PROD; covered by `tests/unit/test_mcp_deals_db.py`.

## MCP: sites near a place (11.11.2026)

- New read tool `sites_near`: sites within a radius (default 20 km, cap 100) of a gmina or powiat (name or TERYT) or of a
  lat/lon point, nearest first, each with `distance_km` (from the border or point to the site outline; 0 = inside).
  Same lines, filters and `verdict_counts` as `search_sites`.
- Towns and villages that are not a gmina cannot be found by name (no geocoder, no cost): the error asks for a gmina name,
  a TERYT code or lat/lon.
- Not checked: query time on the production-size table (the index use is proven with EXPLAIN on test data only).
  A large powiat polygon as the place is slower than a point.

## MCP: search a powiat now (11.11.2026)

- New write tool `search_now(powiat)`: queues a `search` job for one powiat immediately (same `jobs.enqueue` call and
  payload as the planner, without `not_after`). Admin only, write scope, powiat inside the AOI, refused while the powiat
  has a pending or running search, capped at 3 manual searches per UTC day for the whole team (`requested_by` is a
  user's email). Follow it with `get_queue` (`in_progress`). The worker's disk guard applies as for any search.
- Not verified against PROD: nothing was queued there.

## MCP: what changed since last week (11.11.2026)

- Migration 0018 adds `site_history` (index on `scored_at` and on `site_id, scored_at`). `write_sites` diffs the powiat's old
  kept rows against the new ones in the same transaction and stores a row only when a kept standard site is new, drops,
  or changes its score (rounded to 0.1) or a per-profile verdict. The migration seeds a `baseline` row per kept site,
  so the first nightly run after deploy shows real differences.
- **The history starts on the deploy date.** Nothing earlier is known; `what_changed` says so (`history_since`).
- New read tool `what_changed(since, voivodeship?, powiat?, profile?, limit?)`: new and dropped sites, verdict changes
  (from/to), score jumps of at least 5 points, powiats searched for the first time. The web "Nowości" tab is unchanged.
- Known limits: a powiat whose earlier searches found no sites shows as "searched for the first time" when it first
  has sites; a dropped site has no card (no `url`); sites that become excluded count as dropped.
- Cost, measured on a throwaway database with 130k `sites` rows (29.9k kept): the migration (table + baseline seed) takes
  0.3 s; the diff reads one powiat's kept rows through `sites_list_ix` (69 rows, 0.12 ms, no scan of other powiats) and
  writes only changes.

## Claude can price a grid connection: `connection_costs` (11.11.2026)

- New read tool `connection_costs(mw)` (or `site_id`, which uses the site's `estimated_mw`): application fee, advance, security,
  frozen total, caps flagged, 12-month validity, caveats, and source/as_of/confidence per figure (`estimated` while
  `connection_cost.verified` is false in `config/scoring.yaml`).
- The site card keeps its own copy of the defaults in `web/src/lib/connectionCost.ts`; `tests/unit/test_mcp_costs.py` fails if they drift from the yaml.
- Open legal question: the brief gives security "up to 100 MW" only; above that we keep 3 mln PLN, like the card.

## Search runs keep the time per step and the cache use (05.11.2026)

- `runs.summary` of a search now also has `step_seconds`, the time per step: seed, parcels (the EGiB download), cluster,
  score, small, kimpzp and kiug. It also has `cache` (response-cache hits and misses) and `tiles`.
  Before, only the total was kept, and the worker log that had the detail is lost on each deploy.
- Read them with:
  `SELECT summary->>'powiat', summary->'step_seconds', summary->'cache' FROM runs WHERE kind = 'search' ORDER BY id DESC`.
- Used to decide whether to speed up the parcel download (rate, or fewer tiles) once a few nights are recorded.
## Site list: partial indexes for the count and the sorts (05.11.2026)

- Migration 0017 adds partial indexes on the kept standard sites (`kind = 'standard' AND NOT excluded`).
  - The covering index `sites_list_ix` serves the list's count.
  - One sort index each for upside, completeness, area and MW.
- On production data:
  - the count with the default filters went from 295 ms to 3 ms;
  - a voivodeship filter sorted by upside went from 120 ms to 3 ms.
- The list now writes `AND NOT excluded` literally, not `(:include_excluded OR NOT excluded)`. Only the literal form lets
  the planner use the partial indexes. With "show excluded" on, the list reads the table as before.
- Needs migration 0016 (PR "Operations: nightly database backup...") first.
- **Checked:** the full suite with the database tests, on a throwaway PostGIS 16-3.5. That run passes `test_mcp_mount.py` too.

## Operations: nightly backup, kept logs, query statistics (05.11.2026)

- **Backup:** `scripts/backup_db.sh` dumps the database to `~/backups` and keeps the newest 7 nightly dumps.
  It runs from host cron at 05:15. Before this, the only dump was a manual one from 25.10.
  The dumps are on the same disk; off-site copies are still by hand.
- **Logs:**
  - Every container's Docker log is capped at 20 MB × 3. Before, the cap was unbounded.
  - The workers also log to `/data/logs/*.log` (20 MB × 5), so a deploy no longer wipes the night's log.
- **Slow queries:** `pg_stat_statements` is on (db preload plus migration 0016). The query is in RUNBOOK, "Slow queries".
  Deploying this restarts the database once, so deploy outside the search window.
- **Checked:**
  - The backup ran against production: 377 MB in 40 s, `pg_restore --list` passed, and rotation kept the newest dumps by name.
  - Unit tests for the log file. The compose file validates.

## MCP: the search queue (11.11.2026)

- **What works:** `get_queue` (priority powiats with state, next up, running and failing searches), `add_priority` and
  `remove_priority` (names or TERYT codes, write scope, through the app's own save so Kolejka shows the same list).
  Plan and AC: PLAN.md "MCP: the search queue". Existing connections get the new tools without reconnecting.
- **Known limits:** powiats added in one call are ordered by code (they share `added_at`), as in the Kolejka tab.

## Claude tab: share the connector with the team (11.11.2026)

- **Readiness:** the connector was already live on PROD (OAuth discovery 200, `/mcp` 401 without a token, the owner's
  Claude connection answers tool calls), so it can be shared. The blockers were access over SSH only and steps hidden
  in Ustawienia with outdated claude.ai wording.
- **What works:** a top-level tab **Claude** (`/claude`): access status, the address with copy, steps for claude.ai
  (Customize → Connectors) and Claude Code (copyable command), example prompts, what Claude sees, connected apps
  (disconnect), and for admins "Dostęp zespołu": switch access per user (`PUT /api/team/{email}/mcp-access`, the same
  as the CLI, off signs Claude out) and "Kopiuj zaproszenie". Ustawienia links to the tab. Plan and AC: PLAN.md
  "Claude tab".
- **Not covered:** new accounts are still created with `dclh user create` (no self-signup, by design).
- **Test note:** DB test modules that sort after `test_sites_db.py` abort the run (that module leaves `sites` rows and
  the guard refuses a populated database), so the new test is `test_oauth_team_db.py`.

## MCP: distance between picks (05.11.2026)

- **`min_distance_km`** on `search_sites` and `top_picks` keeps only sites at least that far apart (outline to outline,
  outlines thinned by 25 m), best first, so a cluster that crosses gmina borders shows once. `top_picks` uses 10 km by
  default; `search_sites` is unchanged unless it is set. `total` and the cursor follow the spread list. With the region cap
  the cap is applied together with the distance, so a site hidden by a pick in another voivodeship does not use up a place.
- **On production data** (container, green and yellow): the top 10 drops Komorniki (inside 10 km of Dopiewo) and the second
  and third Włocławek sites; 141 sites become 43. Without the verdict filter the pass takes 1.4 s.

## MCP: richer search for Claude (05.11.2026; after the first real use)

- **`search_sites`** now returns per site why (blockers and what is left to check, per profile), the nearest GPZ 110 kV
  (name from OSM, distance and confidence from the grid facts), parcel ids and obręb (the form `check_parcel` takes) and
  how many facts are verified, estimated or missing. `detail="full"` lifts the cap of 3 "to check" items. New filters:
  `verdict` (one or more, needs `profile`) and `max_per_gmina`; `verdict_counts` gives the sites per verdict under the other
  filters, and `total` follows every filter. `powiat` and `voivodeship` take a Polish name or a code; an ambiguous name
  (two "średzki") is an error that lists the candidates.
- **New tools:** `top_picks` (best site per voivodeship, one per gmina, green and yellow by default, on the same SQL) and
  `compare_sites` (2 to 8 sites side by side, with score by category and the grid facts). `get_site` takes `site_ids`
  (up to 10) and lists unknown ids instead of failing.
- **Neighbours:** in the data the top container sites in Włocławek touch each other (0 to 7 m apart), so the cap is per
  gmina. Two sites that touch across a gmina border can both still appear.
- **Paging:** the cursor is now an offset (the old keyset cursor is refused with a message). The web list is unchanged.
- **Not changed:** scoring weights and thresholds; grid values stay estimates; the write tools still act only on request.
  Tools being loaded on demand is Claude's own behaviour (tool search), not a server setting, so there is nothing to change here.
- **Checked:** unit and PostGIS tests (1180 Python); the new search also ran read-only against the production data
  (a capped top 5 takes 0.4 s).

## Claude connector: a remote MCP server with OAuth (05.11.2026; plan in PR #148, code in PRs #149 to #153 and the Settings PR; not deployed)

- **What it is:** with `DCLH_PUBLIC_URL` set, the API serves an MCP server at `/mcp` and its OAuth endpoints, so a person can
  add the app as a custom connector in claude.ai (web, desktop, phone) or Claude Code, log in with their app account and
  approve. It is off without that variable, so merging and deploying changes nothing by itself. RUNBOOK "Claude connector".
- **What Claude can do:** read: `search_sites`, `get_site`, `list_pipeline` (stages, never notes), `list_powiaty`, `coverage`,
  `get_check`, `scoring_rules`. Write, each confirmed by the user in Claude: `watch_site`, `unwatch_site`, `check_parcel`.
  Every grid answer carries a note that the figure is a proxy, not a confirmed capacity.
- **Access:** an admin switches it on per user (`dclh user mcp-access EMAIL --on`); `--off` signs Claude out at once. Tokens
  and clients are in Postgres (migration 0015), secrets stored hashed; the redirect allowlist is Claude's callback and
  loopback only. Ustawienia has a card "Połączenie z Claude" with the address, the steps and a list to disconnect.
- **Checked:** unit and PostGIS tests (1157 Python, 283 web); mutation checks on the security rules (access switch, redirect
  allowlist, single-use codes, the write scope, the owner-note leak); and a local end-to-end run through the real Caddyfile
  with the official MCP client (36 checks: discovery, consent, token, tools, refresh rotation, restart, switch-off).
- **Not checked:** claude.ai itself and the live ULDK lookup behind `check_parcel` (tests stub it). Acceptance with the owner:
  PLAN.md "Claude connector", Task 6, step 3.
- **To do after deploy:** add `DCLH_PUBLIC_URL` to `infra/.env` by hand, redeploy, enable the owner's account, run the
  acceptance list in the plan.
- **Known limits:** anyone can register an OAuth client, but it grants nothing without a user's approval (200 clients max, idle
  ones purged after 7 days); every connection has both scopes, since the SDK advertises the required scopes.

## Disk space: compressed EGiB pages, a capped answer cache, a disk check before each search (30.10.2026; not deployed)

- **Why:** on 30.10.2026 the VPS disk filled up (59 GB, 0 MB free). EGiB pages took 14 GB and the answer cache 9.9 GB,
  together about 2.5 GB more every night, with no cleanup. The searches of 0801 and 0802 failed with "No space left on
  device" and were counted as attempts. The cache was deleted by hand (18 GB free after).
- **What works:** new EGiB pages are gzipped (`.gml.gz`, named by the hash of the plain page, so dedup and old bundles still
  work); `dclh compact-egib` gzips the pages already stored; each search prunes the cache to 4 GB and stops before it starts
  with under 10 GB free; a full disk (`ENOSPC`) is not recorded as an attempt. RUNBOOK "Disk space".
- **Checked:** a real 894 kB page from the VPS reads the same gzipped (604 parcels, same geometry and attributes).
- **To do after deploy:** run `dclh compact-egib` once while no search runs; check that 0801 and 0802 are searched again.
- **Not covered:** `data/raw` of other sources (bdot10k 2.1 GB, osm_power 2 GB) still grows without a limit, but slowly.

## N-1 counts physical 110 kV lines, not OSM ways (30.10.2026; not yet deployed)

- **Bug:** `independent_110_lines_near` counted distinct OSM way ids within 3 km. Rzepin (site-4755d239dc1f, parcel
  080504_5.0008.4/36) showed "11 niezależne linie 110 kV". The 7 consecutive ids 1000733005478–84 are not a split line but
  10–40 m busbar and portal ways inside GPZ Lubiechnia Wielka. The real picture is 4 lines: west, east and south out of
  Lubiechnia (south ends at GPZ Rzepin) plus Rzepin's line further south.
- **Fix:** ways joined end to end at nodes no other way touches, joined lines under 200 m dropped as stubs (docs/SCORING.md).
  Across the AOI's 13,438 110 kV ways: 7,066 are stubs (313 km of 29,300 km, median 32 m); the rest form 3,941 lines.
- **Measured on the stored sites (production `lines` table, 30.10.2026):**

  | Powiat | Sites | Mean count before → after | Max before → after | Sites with ≥ 2 lines before → after |
  |---|---|---|---|---|
  | 0805 (Rzepin) | 995 | 2.8 → 1.6 | 22 → 4 | 426 → 382 |
  | 1421 | 318 | 6.2 → 2.5 | 73 → 16 | 216 → 171 |

  Sites that drop below 2 lose the N-1 points and the "silne" 60 MW tier when that tier rested on a GPZ.
- **Known limits:** T-junctions keep their legs apart (the site with 16 in 1421 sits in a dense 110 kV mesh with tees);
  the `circuits` tag is not read.
- **To deploy:** the stored sites keep the old count until their powiat is searched again (`dclh search <powiat>`);
  `dclh reprofile` reads stored features and does not recount.

## Investor profiles: DC budowane and DC kontenerowe (25.10.2026, PRs #123, #124, #127; not deployed)

- **What works:** a verdict per profile (green / yellow / red / manual) with blockers, things to check and positives, computed from
  existing features (`profiles.py`, `config/profiles.yaml`). Sprawdź działkę shows two cards with a "Dlaczego?" (source and date per
  reason). The list has a profile switch, "Ukryj odrzucone" and a per-row badge; the site card shows the same cards.
- **Stubbed / missing:** no MPZP text parsing, raw MPZP symbol, OUZ, road access, closed areas, fibre or acoustic calculator; those
  appear as "do sprawdzenia". The map does not follow the profile. Container sites under 10 ha are not searched in bulk, only checked.
- **Not verified:** migrations 0012 and 0013 and the DB tests ran only in CI; the UI was not opened in a browser.
- **To deploy:** merge in order #123, then #124 and #127 (#122 is superseded by #123), migrate, run `dclh reprofile` (RUNBOOK).
- All thresholds are assumptions (docs/SCORING.md, "Investor profiles"); legal items need a lawyer and an urban planner.

## Step 4 of the UX plan: an actionable site card (25.10.2026, tested on PostGIS; not yet deployed)

- Migration `0011`: `watches(user_id, site_id)` (per user) and `project_cards(site_id, stage, owner_note, updated_at, updated_by)`
  (one row per site, shared by the team). No foreign key to `sites`, because the nightly search rewrites that table by powiat.
- API: `PUT/DELETE /api/sites/{id}/watch`, `PUT/DELETE /api/sites/{id}/project` (stage, optional note; DELETE removes the card
  and the note for good). All idempotent. `GET /api/sites/{id}` carries `watched`, `stage`, `project_note`. The list does **not**
  carry them yet.
- Stages (one list: `ProjectStage` in `schemas.py`, labels in `web/src/lib/stages.ts`): Nowe, Obserwuję, Analiza, Kontakt z
  właścicielem, Negocjacje, Odrzucone, Kupione/Zabezpieczone. Step 5b reads the same table and list.
- Card: Obserwuj, Dodaj do projektu, stage select, note with the RODO notice (brief 9.6), "Usuń z projektów i skasuj notatkę".
- Card: "Do sprawdzenia" lists every item with confidence `missing`, biggest possible gain first, each with a static "who to
  ask" line (`web/src/lib/toCheck.ts`, keyed by score-item key; unknown keys get a generic line).
- Card: connection-cost calculator (`web/src/lib/connectionCost.ts`, figures in `DEFAULT_CONNECTION_RULES`), labelled
  "wymaga weryfikacji prawnej", plus the SPV note. 60 MW gives 60 tys. fee, 3,6 mln advance, 1,8 mln security, 5,4 mln frozen.
- **Assumptions to confirm:** security "up to 100 MW" is read as charged on at most 100 MW (so 3 mln above that); the fee is
  counted as spent, only advance and security as frozen.
- **Not done (follow-up after Step 2 merges):** the "Obserwowane" filter and the watched marker on list rows; `watched` and
  `stage` are not on `GET /api/sites` yet. The Playwright smoke has no site card (the e2e database has no sites), so the card is
  covered by jsdom tests only; axe contrast of the new blocks was not scanned in a browser.

## Step 2 of the UX plan: the map and the list talk to each other (25.10.2026, API tested on PostGIS, web unit tests; Playwright not run locally; not yet deployed)

- `GET /api/sites` takes `bbox=west,south,east,north` (WGS84; a site counts when its polygon touches the box, the box is densified before
  it is projected to 2180), `grid_badge`, `large_campus` and `split_suggested`. A malformed or reversed box is a 422. `total` follows the
  filters, so the cursor logic is unchanged; the web keys the query on the box, so a new box restarts from page one.
- `SiteSummary.weakest_label_pl`: the scored item with the lowest points/max_points (ties go to the one worth more points), skipping
  bonuses, penalties and the three criteria no data feeds yet; "(brak danych)" is appended for a missing item; null when nothing falls
  short. It is the item's label only: the value is not in the label because items have no unit field. Rows show "najsłabsze: …".
  `detail` is now read for every listed row (50 per page).
- List: "Szukaj w tym obszarze" checkbox (off by default, not in the URL: the box changes with every pan). On, the list asks with the
  map's box (rounded to about 100 m, reported on load and moveend, not while the map is hidden on a phone) and the line reads
  "W widoku: N z <all>" (a second `limit=1` request without the box). An empty view has its own message.
- Hover: a row outlines its site on the map (`sites-hover` layer) and rings its position (a marker, so it shows from far out where sites
  are bubbles); the pointer on a site on the map highlights and scrolls to its row.
- Layers panel: open/closed is kept in `localStorage` (`dclh.layersOpen`, try/catch; the breakpoint default only decides the first
  visit). New "Sieć energetyczna" switch above the 110/220/400 kV lines and the stations; while off the children are disabled and hidden.
  Defaults are unchanged (grid on).
- Filters in the URL: `siec` (Opublikowana moc / Bliskość sieci), `kampus=1`, `podzial=1`.
- Not done: the "best in this powiat" view still needs the user to pick the powiat and sort; no map-fit to the powiat filter.

## Honest navigation and a Kolejka limited to the AOI (UX plan step 3, 25.10.2026, tested on PostGIS; not yet deployed)

- **Bug fixed in the nightly plan:** `plan_searches` took every powiat from the PRG snapshot, so it also searched ones east of the
  Vistula (lubelskie and others) and spent search slots there. It now drops powiats that do not reach the stored `aoi` table
  (`powiats_outside_aoi`; a powiat the river cuts through stays in, one that only touches the edge is out; with no AOI loaded nothing
  is dropped). A priority powiat outside the AOI is skipped too. Needs the owner's attention: powiats already searched outside the
  AOI keep their sites in the database; this change only stops new searches.
- `GET /api/powiats` items carry `in_aoi` (same function as the planner); `next_up` no longer lists outside powiats.
- Kolejka hides powiats outside the AOI by default ("pokaż poza obszarem (N)" checkbox, shown only when some exist). One queue list
  replaces "Kolejka priorytetowa" and "Następne w kolejce"; rows say `następny o 01:00` / `sprawdzony` / `poza obszarem` / `czeka`.
  "Niezapisane zmiany" sits next to Zapisz while changes are staged.
- Nav: `soon` flag in `nav.ts`; Moje projekty, Eksport and the Nowości bell show "wkrótce" and a muted style. **Sprawdź działkę is not
  tagged**: it is a working screen since #105 (the plan listed it from the audit time). Routes are unchanged.
- `document.title` per route ("Kolejka · DC Land Hunter"), also for the login and 404 pages.

## Step 1 of the UX plan: say where a site is (25.10.2026, tested on PostGIS; not yet deployed)

- `GET /api/sites` and the card now carry `gmina`, `powiat`, `voivodeship` (names, null when unknown). Joined at query
  time for the page only: gmina by `ST_Covers(admin_units.geom, point-on-surface)` (the GiST index already exists), powiat
  and voivodeship from `sites.powiat`. `EXPLAIN ANALYZE` on the live data, 51 rows: about 55 ms with a cold cache, so no
  migration and no stored names.
- Filters `powiat` (4 digits) and `voivodeship` (2 digits) on `GET /api/sites`; the list has two selects, kept in the URL
  as `woj=` and `powiat=`. The options come from `/api/coverage` (areas with at least one kept site).
- List rows show "gm. X, pow. Y"; the card header adds "woj. Z".
- Card: a map block (the site outline in metres, as on the parcel check sheet) with an "Ortofotomapa" switch fed by
  the new `GET /api/sites/{id}/orthophoto` (same Geoportal WMS and cache as the check sheet), and the plot ids with
  Kopiuj / Kopiuj wszystkie and a Geoportal link.
- **Unverified:** the Geoportal link `mapy.geoportal.gov.pl/imap/Imgp_2.html?identifyParcel=<id>` was not opened from
  Poland; click it once after deploy. Parcel checks still show no place names (their rows carry no powiat).

## Forest filter live: `dclh search 1421` on main (22.10.2026, VPS)

- Forest (`forest_pct_over`, 30%) is fed from the BDOT10k land cover (`rodzaj = "las"`, PR #81, merged and deployed as dc92df1).
  The same run loaded the psi and heat bonus layers and the KIUG soil penalty, all from main.
- Funnel: 138,232 parcels fetched, 112,763 in the seed area, 786 clusters, 318 scored, **94 kept and 224 excluded**. 73 of the
  excluded sites carry a forest exclusion (`las: 100% terenu` in the top example). Zoning: KIMPZP `no_plan` for 282 sites, 94 `unknown`.
- Runtime: parcels 533 s, KIMPZP 294 s, KIUG 473 s, score 10 s. Peak memory 808 MB, no memory guard trip.
- **Not measured:** the effect of forest alone. The 19.10 baseline (355 scored, 194 excluded) ran on older code (site split, soil,
  flood 0.2%, bonus layers), so the difference is not attributable to the forest filter.
- Still missing (per the CLI line): soil I–II hard filter, heritage (`nid`, no coordinates in the open data).
- Log on the VPS: `data/reports/search-1421-forest.log` (not committed).

## Penalty sources: landscape parks, gas, airport OLS, soil class III (21.10.2026, PRs #76–#78)

Before: seven penalties showed "Brak danych". Three (flood 0,2%, mining terrain, housing) already had sources and
only need a rerun. The other four had no source. After these PRs:

| Penalty | Source | Confidence | Notes |
|---|---|---|---|
| Park krajobrazowy / OChK | GDOŚ WFS `ParkiKrajobrazowe`, `ObszaryChronionegoKrajobrazu` | verified | penalty only, never the protected-area exclusion; buffer zones dropped |
| Strefa gazociągu | OSM `man_made=pipeline` + gas (877 ways, 8,771 km) | estimated | about 80% of the transmission network; distribution mostly missing |
| OLS lotniska | OSM `aeroway=runway` (327 of 413 used) | estimated | ICAO Annex 14 inner horizontal radius by runway length |
| Gleby klasy III | KIUG GetFeatureInfo per parcel, kept sites only | estimated | contour shares estimated; I–II exclusion not fed; powiat 1432 publishes no contours |

Verified live on the VPS: GDOŚ layers (213 and 406 features), the OSM reader on the real extract, KIUG on 5 sites of
1421 (43 points in 43 s, 0–32%). **Not done:** merge, deploy, `dclh fetch gdos` and the rerun of the 8 powiats with
sites, so no card shows the new values yet. KIUG adds about 1 s per sample point (5 per kept site): about 67 min for
0201, about 6 hours for all 8.

## Phase 3 live data: DSO and PSE loaded, GPZ match report (19.10.2026, VPS)

- Connectors on live data: `dclh fetch tauron` (513 GPZs, locations published, 100% matched by location) and
  `dclh fetch energa` (PDF of 31.08.2026, 48 groups, 396 stations). `dclh import-manual pse_closed` (37 rows, 33 stations) and
  `dclh import-manual pse_odb` (ODB only, 24 stations; the applicant column is not stored).
- `dclh gpz-report` (CSV under `data/reports/`, not committed):

| Source | Matched | Rate | Method |
|---|---|---|---|
| Energa (acceptance ≥ 70%) | 274 / 396 | 69% | fuzzy name match, score ≥ 90 |
| PSE closed switchyards | 32 / 33 | 97% | fuzzy, on OSM 220/400 kV nodes |
| PSE ODB | 18 / 24 | 75% | fuzzy, on OSM 220/400 kV nodes |
| Tauron | 513 / 513 | 100% | published location |

Energa misses 122 names. Most are below the threshold ("najlepsza zgodność" 60–89) or are ambiguous between
two OSM stations of the same name. Energa at 69% is just under the 70% acceptance line; the gap is documented,
not forced with guessed mappings. Next step: add reviewed lines to `data/manual/gpz_mapping.csv` for the
ambiguous names (Sławno, Pomorska, Ostrów, Bojanowo, Kalisz Pomorski), then re-run the report.
- Matching fixes made on the live names: OSM voltage specs ("110/15kV") and "SE"/"RPZ"/"Systemowa" prefixes
  removed, roman numerals equal digits, busbar sections folded, a DSO's name does not match another DSO's
  station, and one OSM station keeps only its best name. Threshold raised 88 → 90 (88 let "Ostrowite" match
  "Ostrowiec").
- **Not done:** `dclh search 1421 --write` has not been run with these layers, so the score changes are not yet measured.
  The baseline for comparison is the 19.10.2026 run above (315 sites, all "Bliskość sieci", 22 not excluded).
  `pse_avail` (planned stations) still needs its ~24 stations geocoded by hand.

Last updated: 19.10.2026 · Phase 1 closed (admin_units loaded, substation counts per voivodeship); Zoning layer (`ru`, `kimpzp`), 1421 rerun (writes 315 sites); Phase 3 live DSO/PSE data and GPZ match report; earlier: Flood (`isok`) and housing (`bdot10k`) connectors, pilot rerun; earlier: source verification round 2 (20 of 23 MVP sources ✓, Enea manual-only); earlier: Phase 1.5 pilot run on the VPS (powiat 1421); Phase 1 started; Phase 2 code done on test data; Phase 3 code done on fixtures (no live data yet)

## Zoning layer: `ru` and `kimpzp` connectors (19.10.2026, run on the VPS)

- `sources/ru.py` pages the RU WFS over the powiat bbox: `app-pog:StrefaPlanistyczna` (plan ogólny zones) and
  `app-mpzp:AktPlanowaniaPrzestrzennego` (MPZP outlines, no designations). 10 features per request (the server's
  limit), `startIndex` paging, `numberMatched` check, northing-first axes checked. The zone type and plan status are
  xlinks, read via GDAL's `GML_ATTRIBUTES_TO_OGR_FIELDS`. The server refuses (400) any page that holds a broken
  feature; the connector then asks that page one by one and skips only the refused features (logged, kept in
  `skipped.json`; it fails above 20). In 1421 one MPZP outline is broken and skipped.
- `sources/kimpzp.py` asks WMS 1.1.1 GetFeatureInfo at up to 3 points per site (middle, then each half), **only for
  the sites the hard filters keep**, and keeps every raw answer in the snapshot. It reads Warsaw's XML rows
  (`FUN_SYMB`), GeoServer tables, ESRI `FIELDS` and "brak wyniku"/"brak serwisu". Anything else is "unparsed". A gmina
  server that fails leaves that point without a plan; it does not fail the search.
- **Correction: the strefa gospodarcza is `SP`, not `SG`** (`nazwa = …/strefaGospodarcza`). The zoning model reads the
  zone type, not the symbol. The UI label now says "(SP)"; the config key `plan_ogolny_SG` keeps its name.
- Mapping (`model/zoning.py`): MPZP P / PU / P-U / U-P / E / IT → production (area numbers like `3k U-O/US` are read).
  Plan ogólny in force: SP → `plan_ogolny_SG` (80), other zones → `other`. Plan ogólny draft: SP → `procedure_in_progress`
  (50), other draft zones are ignored (not binding). MPZP outline in procedure → `procedure_in_progress`; in force →
  ignored (no designation; KIMPZP has to say what it allows).
- Precedence, first layer with a zone covering ≥1% of the site wins: KIMPZP designation (`estimated`, point samples) >
  RU MPZP procedure > RU plan ogólny (`verified`). No plan anywhere stays `unknown` (30%, `missing`).

Layers for 1421 (bbox of the powiat): 52 MPZP outlines (42 in force, 10 in procedure; 1 more skipped as broken) and
1,149 plan ogólny zones, **all drafts** (`elaboration`), of which 49 SP. KIMPZP: 66 points at the 22 kept sites, all
"no plan" (gminas answer "brak wyniku dla wskazanego obszaru" or an empty GeoServer page). RU fetch about 2.5 min, KIMPZP 68 s.

`dclh search 1421 --write` rerun (branch code, same 315 sites and the same 293 exclusions):

| Zoning of the 315 sites | Before | After |
|---|---|---|
| `unknown`, no source (`missing`) | 315 | 0 |
| `unknown`, register loaded but no plan (`missing`) | – | 310 |
| `procedure_in_progress` from RU (`verified`) | – | 5 (1 not excluded) |
| MPZP production / plan ogólny SP in force | – | 0 |

- Score change: +5.0 points for those 5 sites (zoning 7.5 → 12.5 of 25), completeness 0.314 → 0.343. The other 310
  sites are unchanged (unknown scores the same 30% as before, now with a source).
- The one kept site that changed is `site-87f9a89cc8ea` (10.6 ha, Ożarów Mazowiecki): 52.9 → 57.9, now first among
  the 22 kept sites (it was third). The two top-scored sites of the powiat (`site-26997a0277e7` 61.6,
  `site-fb36cfdca6bf` 60.6) are procedure sites but excluded by the hard filters.
- Zoning confidence among the 22 kept sites: 21 `missing`, 1 `verified`. Zoning is still mostly unknown in 1421,
  because no plan ogólny there is in force yet and KIMPZP has no vector plan at any kept site.
- Not done: the zoning seed (search inside SP zones far from the grid); plan ogólny drafts of other zones as a
  negative signal; a flag for "MPZP in force, designation unknown". **Rerun after 30.11.2026**, when the Rejestr
  Urbanistyczny must be complete and plans ogólne come into force. The nightly job runs the old code until this
  branch is merged and deployed.

## Housing filter and cluster split: why Reguły was excluded (19.10.2026)

The 19.10.2026 run of `dclh search 1421 --write` (section below) excluded 293 of 315 sites, all six sites in obręb
0013 Reguły among them, and no golden parcel reached a scored site. Replayed offline from the same snapshots
(identical funnel: 315 scored, 293 excluded) and checked:

- **(a) Which buildings trigger it.** Real homes, not a data fault. Of 43,015 residential buildings in the powiat,
  94% are `budynek jednorodzinny`, 3% `wielorodzinny`, 1% `dom letniskowy`; 99.1% are in use. Only 24 are tagged
  together with `budynek gospodarczy` (farm outbuildings are a separate function and do not pass the filter). 159 of the 286 housing-excluded sites have a home inside the cluster
  (median 1, max 195: town fringes); the other 127 have one 0–100 m outside the edge.
- **(b) How distance was measured.** From the site edge to the nearest building; a building inside the site is 0 m.
  That is the fault: a 69.8 ha Reguły site was excluded for one house 2.3 m past its boundary although 57.9 ha of it
  lie more than 100 m from every home. Of the 199 sites excluded by housing alone, 127 still have a connected
  part of 10 ha or more beyond 100 m from any home.
- **(c) Threshold.** 100 m is fine and unchanged. The brief's deal killer is "housing too close" to the data centre,
  which on a 30–70 ha site can stand 100 m+ from the fence.
- **(d) Golden parcels.** `.409` (0.22 ha) falls under the 1 ha lot cut, which leaves `.408` (1.77 ha) on its own.
  `.562/2`, `.562/3` and `.562/4` touch each other (13.1 ha together), but the 80 ha grid cut put them in different
  cells: one piece of 4.3 ha and one of 8.75 ha, both dropped as under 10 ha. `.564/2` was in a 35.6 ha site,
  excluded for a house 1.2 m away. The cut dropped 546 pieces (2,044 ha) under 10 ha across the powiat.

**Fix** (PR "Housing filter: clear area, not edge distance; keep split pieces of 10 ha+"):

- New fact `residential_clear_ha`: the largest connected part of the site 100 m or more from every residential
  building (buildings inside count). `residential_within_m` excludes a site when that is under `target.ha_min`
  (10 ha). `residential_min_m` stays for display; the 10-point penalty now applies to any kept site with a home
  under 300 m (it was 100–300 m, and under 100 m was always excluded).
- After the 80 ha cut, a piece under 10 ha joins the smallest piece it touches. Separate clusters never merge.

Replay with the fix (same snapshots):

| Measure | Before | After |
|---|---|---|
| Clusters / under 10 ha | 1,239 / 924 | 825 / 470 |
| Scored sites | 315 | 355 |
| Excluded | 293 | 194 |
| · housing (only) | 286 (199) | 111 (83) |
| · flood (only) | 85 (6) | 102 (75) |
| · GDOŚ | 9 | 9 |
| Not excluded | 22 | 161 |

Live rerun on the VPS with this branch (`dclh search 1421 --write`, 19.10.2026): 355 sites written, 194 excluded, same as the replay. The first attempt stopped on the OSM memory guard (745 MB free, 800 MB wanted) and wrote nothing.

Reguły after the fix: `.562/2`–`.562/4` form an 18.1 ha site (a home inside, 11.9 ha clear), not excluded, rank 75
of 161. `.564/2` is in a 41.1 ha site (33.1 ha clear), rank 19 of 161 (top 12%). The 69.8 ha site is still out, for
flood. Two small Reguły sites stay excluded for housing (1.4 and 2.4 ha clear). `.408` is still not scored (1 ha lot
cut). The golden expectation (top 20%) is met by the `.564/2` site; the golden coordinates are still unverified.

## Flood and housing hard filters: `isok` and `bdot10k` connectors (19.10.2026, run on the VPS)

- `sources/isok.py` fetches the ISOK `wms_nz-core:NZ.Fluvial` zones with `loo_ql_probabilityofoccurrence = 0.01`
  (Q1%, including the levee-breach scenario) for the powiat bbox, pages with `startIndex`, checks `numberMatched`,
  swaps the northing-first axes and clips the zones to the bbox. It fails if no zone touches the bbox (wrong axes).
  The 10% zones are not fetched: they lie inside the 1% extent. The 0.2% zones (a penalty) are not fetched yet.
- `sources/bdot10k.py` looks up `URL_GML` for the powiat in `ms:BDOT10k_powiaty`, downloads the zip (only from
  `opendata.geoportal.gov.pl`, only that powiat's file) and keeps `OT_BUBD_A` buildings with
  `funkcjaOgolnaBudynku = "budynki mieszkalne"` that are not `zniszczony` (buildings under construction count).
- `dclh search` (and the nightly `search` job) download both for the powiat at run time, like the parcels, and feed
  them as `flood_10_or_1` and `residential` (confidence `verified`). A failed download fails the search rather than
  scoring without the filters. Neither is in `dclh fetch` (both need a powiat).
- Layer sizes for 1421: 6 Q1% zones (9.1 km² of the 246 km² powiat; maps valid to 21.12.2025, second cycle);
  43,015 residential buildings (of 60,434). Download: ISOK 3.4 MB zip, BDOT10k 18.6 MB.

`dclh search 1421 --write` rerun (same funnel as 14.10.2026; 315 sites written):

| Measure | 14.10.2026 | 19.10.2026 |
|---|---|---|
| Scored sites | 315 | 315 |
| **Excluded by hard filters** | 0 | **293** |
| · housing within 100 m (`residential_within_m`) | – | 286 (199 for this reason only) |
| · flood zone 10% or 1% (`flood_10_or_1_pct`) | – | 85 (6 only) |
| · Natura 2000 / park / reserve over 20% (`protected_nature_pct_over`) | – | 9 |
| Not excluded | 315 | 22 |
| EGiB download | 1,300 s | 513 s |
| Peak memory | 703 MB | 747 MB |

Flood vs housing among the 293: 199 housing only, 6 flood only, 79 both; the other 9 include the GDOŚ filter.
Removing the flood filter would bring back 6 sites; removing the housing filter would bring back 199.

Hillwood / Reguły: none of the three candidate parcels in `tests/golden/sites.yaml` (obręb 0013: `.408`, `.409`,
`.562/2`) is in any scored site, so the Hillwood plot is not among the 315 (not checked why: too small after the
1 ha lot cut, or outside the seed). Six scored sites contain other parcels of obręb 0013 Reguły; all six are excluded
by housing (nearest residential building 0–17 m), two of them also by flood. The three sites nearest the Reguły village
centre (394–456 m away) are among them. The golden-set coordinates are still unverified.

Reading the numbers: Pruszków is suburban, so almost every 10 ha+ cluster of farm parcels has a house within 100 m.
The 100 m threshold (`config/scoring.yaml`) is the owner's call; with it, 22 sites survive. The top ten by score are
all excluded.

## Phase 1 close-out (19.10.2026, on the VPS)

Phase 1 is finished: both acceptance items pass on live data.
- `dclh load-admin` loads the PRG snapshot of 12.10.2026 into `admin_units`: 16 voivodeships, 380 powiats, 2,479 gminas,
  parent TERYT from the code prefix. TERYT lengths were checked on the real snapshot (2 / 4 / 7 digits, no duplicates).
- `dclh grid-counts` (read-only) counts the loaded substations per voivodeship, by class and, for GPZs, by DSO. A station
  on a shared border is counted once.
- Tests: `tests/unit/test_admin_units.py` (parents, Polygon → MultiPolygon, reload replaces, bad TERYT keeps the old rows,
  wrong CRS refused, border and outside-Poland stations, counts need `admin_units`).

| TERYT | Voivodeship | GPZ 110/SN | Node 220/400 | Unknown voltage | GPZ by DSO tag |
|---|---|---:|---:|---:|---|
| 02 | dolnośląskie | 145 | 11 | 2,132 | Tauron 120, Energa 1, none 24 |
| 04 | kujawsko-pomorskie | 77 | 6 | 559 | Energa 40, Enea 7, none 30 |
| 06 | lubelskie | 47 | 6 | 827 | PGE 27, none 20 |
| 08 | lubuskie | 52 | 5 | 337 | Enea 33, none 19 |
| 10 | łódzkie | 87 | 9 | 1,016 | PGE 45, Energa 9, Tauron 1, none 32 |
| 12 | małopolskie | 137 | 7 | 124 | Tauron 124, PGE 2, none 11 |
| 14 | mazowieckie | 183 | 21 | 774 | PGE 72, Stoen 45, Energa 29, none 37 |
| 16 | opolskie | 62 | 5 | 296 | Tauron 54, none 8 |
| 18 | podkarpackie | 51 | 5 | 422 | PGE 24, Tauron 6, none 21 |
| 20 | podlaskie | 50 | 2 | 370 | PGE 45, none 5 |
| 22 | pomorskie | 106 | 9 | 1,069 | Energa 69, none 37 |
| 24 | śląskie | 222 | 23 | 1,135 | Tauron 206, none 16 |
| 26 | świętokrzyskie | 58 | 5 | 132 | PGE 51, Tauron 1, none 6 |
| 28 | warmińsko-mazurskie | 72 | 5 | 336 | Energa 46, PGE 11, none 15 |
| 30 | wielkopolskie | 152 | 10 | 896 | Enea 49, Energa 39, none 64 |
| 32 | zachodniopomorskie | 92 | 10 | 912 | Enea 31, Energa 7, PSE 1, none 53 |
| | outside Poland | 1 | 5 | 125 | none 1 |
| | **total** | **1,594** | **144** | **11,462** | Tauron 512, PGE 277, Energa 240, Enea 120, Stoen 45, PSE 1, none 399 |

Plausibility:
- **220/400 kV nodes:** 107 of the 144 carry the PSE operator tag. PSE reports 110 extra-high-voltage stations
  ("Inwestycje sieciowe PSE", 03.2024). The other 37 are power-plant and industrial switchyards (23 foreign or untagged)
  and DSO stations with a 220 kV side (14).
- **GPZs:** Tauron-tagged GPZs (512) match the 513 GPZs in Tauron's load-capacity API (`docs/SOURCES.md`). No published
  GPZ count was found for Enea, Energa or PGE. Their tagged counts are lower bounds: 399 GPZs (25%) have no DSO in the
  `operator` tag, most in Enea and Energa territory (wielkopolskie 64, zachodniopomorskie 53). The territory-polygon
  fallback for those is now a Phase 3 task.
- **Distribution:** śląskie, mazowieckie, wielkopolskie and dolnośląskie lead; lubuskie, opolskie and podlaskie trail.
  That matches population and industry.
- **Unknown voltage (11,462):** stations without a readable voltage tag, mostly small MV/LV transformer stations (only
  1,246 have a name, 911 a DSO). They are on the map at confidence `missing`. Search seeds and scoring do not use them.

Moved out of Phase 1 (see `docs/PLAN.md`): `osm_land` and the `buildings` table to Phase 2; the DSO territory fallback and
the count of independent circuits to Phase 3. Toruń is in the AOI by the owner's decision of 20.10.2026 (see "The AOI" below).

## Source verification round 2 (19.10.2026, from the VPS)

Details and request recipes: `docs/SOURCES.md` ("Current state"). Samples: `tests/fixtures/live/source-verification-2026-10-19/`.
Docs, probe config and fixtures only. No connector code changed.

- **20 ✓, 1 ⚠, 2 manual.** Newly confirmed: `bdot10k`, `ru`, `isok`, `pse_closed`, `pse_odb`, `pse_avail`, `energa`,
  `tauron`, `psi`, `heat`. Still ⚠: `uke` (lead only). `enea` is manual CSV only (owner decision 19.10.2026): its Power BI map covers MV/LV only and Enea has no statutory load-capacity PDF; its art. 7 ust. 8l PDFs list about 82 load entries at 110 kV (queue signal, hard to parse).
- Hard filters now have verified data: flood = ISOK `NZ.Fluvial` with probability 0.01; housing = BDOT10k
  `OT_BUBD_A` with `funkcjaOgolnaBudynku = "budynki mieszkalne"`. Both are now loaded (section above).
- Zoning: RU WFS gives plan ogólny zones (`symbol`; the strefa gospodarcza is SP, see the zoning section) and MPZP **outlines** only. MPZP designations come from
  KIMPZP GetFeatureInfo (WMS 1.1.1 only), point by point and in a different format per gmina.
- Grid: Tauron has a JSON API per GPZ (513 GPZs). Energa publishes a statutory PDF per group of 110 kV nodes. PSE's
  art. 7 ust. 8l list is an XLSX with 33 load (ODB) projects, mostly data centres. Enea's map is Power BI and covers
  MV/LV only.
- Axis order differs per service: ISOK and RU answer northing-first in EPSG:2180, BDOT10k is easting-first.
- `dclh discover-followup` reported the KIMPZP WFS as "available" although it lists 0 layers (wrong verdict text, not
  fixed here). It also missed the RU route modules; the RU WFS addresses were found in the browser instead.
- Decisions for the owner: (1) Tauron terms before a scheduled connector; (2) the PSE and DSO 8l lists name applicants.
  The plan is to store station, MW, type and status only.

## Protected areas: `gdos` connector (14.10.2026, code and tests)

- `sources/gdos.py` fetches the four GDOŚ WFS layers (Natura 2000 SOO and OSO, national parks, reserves) into one zip
  snapshot, with the same paging and truncation checks as PRG. `dclh fetch gdos` saves and parses it.
- `dclh search` now needs a saved `gdos` snapshot (like `prg` and `osm_power`) and feeds it as `protected_nature`, so the
  hard filter `protected_nature_pct` (threshold 20%) acts. Before, that filter never ran.
- Fetched on the VPS on 14.10.2026 (snapshot in `data/raw/gdos`, 26 MB). In the 19.10.2026 rerun of 1421 it
  excludes 9 sites (see the flood and housing section).

## Phase 1.5: pilot powiat on the VPS (14.10.2026)

`dclh search 1421 --write` (pruszkowski) ran end to end on the VPS and wrote 315 sites, so the app's list now has real rows.
DB before the run: 1 AOI (about 188,000 km², valid), 13,200 substations, 16,105 lines; `admin_units` is empty (PRG is read from the snapshot at run time).

| Measure | Value |
|---|---|
| Grid seed area | 246 km² |
| EGiB tiles (1 km) / HTTP requests | 314 / 350 |
| Parcels downloaded / inside seed | 138,183 / 113,969 |
| Parcels under the minimum area (dropped) | 110,319 (97%) |
| Clusters / under minimum area / scored | 1,239 / 924 / 315 |
| Excluded by hard filters | 0 (no constraint layers loaded yet) |
| Runtime | parcels 1,300 s (about 4.1 s per tile); seed, cluster, score under 2 s |
| Peak memory | 703 MB |

Reading the numbers:
- EGiB download is the whole cost: about 5.3 s per km² of seed. At that rate every 10,000 km² of seed takes about 15 h, so a full AOI run needs a smaller seed or a smarter tile choice (97% of downloaded parcels are discarded as too small). This is risk R7.
- Scores are 57.8 to 59.3 and all 315 sites are close together: zoning, constraints, housing and DSO/PSE data are all `missing`, so the ranking only reflects grid distance and size. Do not read it as a real ranking yet.
- Not checked: whether Reguły (Hillwood) is among the sites; its coordinates are still unverified.

## Discovery follow-up for the open sources (code on mock answers; not yet run from Poland)

`dclh discover-followup` (`followup.py`, run instructions in `docs/RUNBOOK.md`) asks the next question for `bdot10k`
(download link in the powiat index?), `kimpzp` (WFS next to the WMS? answer at Reguły), `isok` (services on the INSPIRE
page) and `ru` (API addresses in the JavaScript of its federated modules). It exists because the 12.10.2026 discovery run
found only that these are reachable: `ru` is an Angular app whose data calls the browser capture never saw, `bdot10k` has a
single WFS layer and a dead page, and the `isok` capture stopped at the home page. KIMPZP is included because it is already
verified and has vector layers (`wektor-pow`, `plany`), so it may give zoning without `ru`.
14 tests on canned answers (parsing, WMS 1.1.1 axis order, per-section failure isolation, CLI). **Next on the VPS:** run it,
paste the report, and record the confirmed endpoints in `docs/SOURCES.md`.

## Per-powiat search and nightly queue (code, tested; deploy after merge)

- Sites now belong to a powiat (migration `0005`, rows from the 1421 pilot tagged as such). A search replaces only its own
  powiat's sites (`write_sites(..., powiat=)`), which fixes a bug that would have wiped the other powiats.
- `search_powiat` (`powiat_search.py`) is shared by `dclh search` and the `search` job. A failed attempt is recorded in
  `search_runs` in its own transaction, so the planner moves a failing powiat to the back of the queue.
- `plan_searches` job (cron `0 1 * * *` Warsaw): queues the 8 powiats attempted longest ago (never-attempted first), skipping
  any already queued. Each search job carries `not_after` = 05:00 Warsaw and is skipped if it starts after that.
- Not done yet: the tile skip for built-up areas (needs `osm_land`), the per-tile parcel cache, and the admin_units load.
  Measure the seed (step 1 of the optimisation plan) before tuning these.

## Phase 0: what works

- Repo layout, `CLAUDE.md`, `docs/PLAN.md` (phases, decisions, risks).
- `docker compose -f infra/docker-compose.yml up --build` starts db (PostGIS), migrate, api, worker,
  scheduler, martin and web (Caddy). Verified locally: all services healthy, `/api/health` reports PostGIS,
  `/tiles/health` OK, deep links work, security headers set.
- Python workspace (`pipeline` + `api`): typed config loaders for `scoring.yaml` / `sources.yaml`,
  polite HTTP client (User-Agent + contact, 1 req/s per host, robots.txt, backoff), content-addressed
  snapshot store, connector base class, runner with graceful degradation (last good snapshot + `SOURCE_FAILURE`),
  job queue worker, `dclh discover` spike tool. 50 tests (45 without a database).
- API: `/api/health`, `/api/sources`, `/api/config/scoring`; OpenAPI exported and TS types generated.
- Web (Polish UI): shell with all screens, MapLibre map centred on the AOI (position kept in URL),
  Źródła danych and Ustawienia (read-only) pages, light/dark themes, mobile layout, Polish formatters.
  12 unit tests; Playwright smoke + axe tests pass on desktop and mobile.
- CI workflow (`.github/workflows/ci.yml`): ruff, mypy, pytest with PostGIS, eslint, tsc, vitest, build,
  generated-types check, image build, compose + Playwright smoke. **Green on GitHub** (run 1 on `dc-land-hunter` main, with the real Martin image).

## Phase 0: NOT done

- **Source verification (the main acceptance item) is not done.** The cloud environment this was built in
  cannot reach any Polish public host (403 from its egress policy), and many of those services block foreign
  IPs anyway. All 24 MVP sources are "not yet checked" in `docs/SOURCES.md`.
  **Next step for the owner:** run `uv run dclh discover --capture-network --write-docs` from a machine in
  Poland and commit `data/discovery/` + `docs/SOURCES.md` (instructions in `docs/SOURCES.md`).
- Golden-set coordinates: a first web search found descriptions but no verifiable coordinates (left empty on purpose). Hillwood Reguły, Bełchatów/Domiechowice and CGE Konin are located textually in `tests/golden/sites.yaml`; the Tauron Jaworzno / Wysoki Brzeg data centre could not be confirmed by any source found.

## Stubbed / placeholders

- Home list is an empty state; Nowości, Sprawdź działkę, Moje projekty, Eksport are placeholder pages.
- `tiles` schema is empty, so the map shows only the basemap.

## Known issues / caveats

- Martin image: this sandbox could not pull `ghcr.io`, so Martin was tested with the official 1.16.1 release
  binary in a local stand-in image. The compose file uses the official `ghcr.io/maplibre/martin:1.16.1` image;
  CI will exercise it for real.
- Basemap is the free OpenFreeMap style; it could not be loaded in the sandbox (blocked), so only the
  no-basemap fallback was seen. Check it renders on a normal network.
- Docker Hub rate limits (429) can slow image pulls on shared IPs.
- The GitHub repository is public: keep secrets and personal data out (`.env` is gitignored).

## Demo script

1. `docker compose -f infra/docker-compose.yml up --build`, open http://localhost:8080.
2. Mapa i lista: Polish shell, map, empty-state list. Toggle the theme (top right); resize to phone width.
3. Źródła danych: 28 sources with status; run `docker compose -f infra/docker-compose.yml exec api dclh enqueue discover`
   and refresh after ~30 s to see the discovery result appear.
4. Ustawienia: scoring weights and profile read from `config/scoring.yaml`.

## Phase 3: grid capacity and PSE data (code and fixtures; acceptance not yet measurable)

What works (tests: 339 Python passing with PostGIS, 34 web):
- **GPZ name matching** (`model/gpz_match.py`): names are folded (diacritics, case, "GPZ"/"stacja") and matched with
  rapidfuzz at `grid.gpz_match_min_score` (88). A tie with another station is ambiguous and stays unmatched, with
  the reason kept. A manual mapping in `data/manual/gpz_mapping.csv` always wins (verified, confidence "verified").
- **Manual CSV/XLSX imports** (`sources/manual.py`, `dclh import-manual <source> <file>`) for `enea`, `energa`,
  `tauron` (published MW per GPZ) and `pse_closed`, `pse_odb`, `pse_avail` (point lists). Every row is validated and
  a bad row fails the import with its row number. The file is copied into the snapshot store; the original stays put.
- **Layers and features** (`model/features.py`, `model/capacity.py`): `published_gpz_headroom_mw` from the nearest
  matched GPZ within `grid.published_gpz_km` (5 km) that has a published value; `closed_switchyard_nearby` within
  `closed_switchyard_km` (3 km); `dist_pse_odb_km` and `dist_pse_planned_station_km`. A list that is not loaded gives
  missing, never zero. A published 0 MW is a real zero.
- **Grid badges**: "Opublikowana moc" is set when a published headroom exists (engine, Phase 2). The list and card show
  the three badges (Opublikowana moc / Bliskość sieci / Brak danych).

Not done, and why:
- **No live endpoints.** Discovery (10.10.2026) found no data endpoint for Enea, Energa or Tauron, and only candidate
  links for the PSE lists. No connector calls a live URL. The manual CSV is the fallback in the plan; a JSON endpoint
  or Playwright capture comes only after one is verified in `docs/SOURCES.md`.
- **PSE PDFs (`pse_odb`, `pse_avail`)**: the pdfplumber parser is not written. Without a real file the layout is a guess,
  so the parser would be untested. Until then, the owner converts the PDF table to CSV/XLSX.
- **OSM connector, first real run (12.10.2026, VPS with 1.9 GB RAM).** The 2.1 GB download worked (extract
  `poland-261010`, size check passed). The first parser was killed for memory (`Killed`): it kept a location for every
  node in Poland. It now reads in three passes and keeps only the nodes that power ways use, with `dclh fetch osm_power
  --reuse` to re-parse the saved snapshot. **The new parser is tested on generated files only; the next real run on the
  VPS will show the counts and the peak memory.** Relation-mapped substations and generators are not read. `dclh aoi
  build` and the BDOT10k/PRG loading are still open.
- **OSM extract `poland-261010`, what the real data showed (12.10.2026).** 32,277 substations and 17,274 `power=line`
  ways. Of 1,591 GPZs (110 kV + MV), 1,581 (99%) have a name and 1,343 (84%) an operator tag, so name matching has data
  to work with. Two parser faults found only on real data, both fixed with tests built from the real tag strings:
  1. `voltage=15000;400` (a 15 kV station with a 400 V side) was read as a 400 kV node: 16,426 "220/400 kV nodes"
     instead of about a hundred. Bare numbers are now volts, except `110`. This also decides the node pre-filter.
  2. Operators written as `Tauron` (510), `Energa` (203), `Enea` (72) were treated as foreign owners, which would have
     marked utility GPZs as "powered brownfields". Short names now count as DSOs, and `Stoen Operator` (Warsaw) was added.
     Generation and industry (`Tauron Ekoenergia`, `PGE GiEK`, `KGHM`) stay foreign. Rail traction stations
     (`PGE Energetyka Kolejowa`, 49) are still counted as foreign owners; whether they belong in the brownfield bonus
     is a question for the owner.
  Peak memory of the parse was 1,689 MB with one `IdFilter` over all node ids: it keeps a dense bitmap over the id
  range (ids reach about 13 billion), about 1.3 GB. The node pass now runs in id-range batches (`MAX_ID_SPAN`), and the
  parse refuses to start with less than 800 MB available. **Measured on the VPS: 470 MB peak**, with the cut cached.
  These memory changes and the refined voltage rule (known low-voltage levels, all-kV tags such as `110;15`) were
  found as uncommitted edits in the VPS checkout, written there and tested on the real file; they are ported here with
  tests, together with the operator fix that the VPS did not have.
  Real counts after the voltage fix: 144 220/400 kV nodes (was 16,426), 1,594 GPZs of which 1,584 have a name.
- **Acceptance (≥70% of Enea/Energa GPZs matched)** cannot be measured. It needs the real OSM extract and the real
  DSO files, both on the VPS. The report command for the match rate is not written yet.
- **Scoring run**: `dclh search --write` scores and writes sites (there is no separate `dclh score`), but the new
  layers are not yet loaded in a real run. `build_site_features` and the engine already consume them, and tests cover that path.

Code review and QA of this work (high effort; every finding reproduced before fixing, each has a regression test):
- Matching: a number in a name must be identical ("Gdańsk 10" no longer matches "Gdańsk 1"); "Stacja
  elektroenergetyczna X" and "X 110/15 kV" normalise to "X"; tied stations within 500 m count as one station mapped
  twice in OSM; a manual mapping may point at any substation, including unnamed ones.
- Import: Excel date cells are accepted; names that normalise alike count as duplicates; `import-manual` now validates
  before storing, so a rejected file leaves no trace, and an accepted one is marked good (usable as the fallback
  snapshot).
- Download: asks for an uncompressed body (so the size check is exact) and honours `Retry-After`.
- **Two changes to Phase 2 behaviour, found by the review (please confirm you agree):**
  1. *Powered brownfield* now requires the OSM `operator` tag to name an owner that is not a DSO or PSE. Before, any
     industrial area near any 110 kV station got the +15, including every utility GPZ. A substation with no operator
     tag is not counted (unknown, not claimed), so recall drops until OSM operators are checked.
  2. *Zoning* ignores a plan zone that covers less than 1% of the site. Before, a zone that only touched the site
     (or overlapped by centimetres) counted as the site's zoning, verified, and earned the full zoning points.
- Open, not fixed: nothing from the review. The end-to-end QA test (`test_phase3_end_to_end.py`) runs the chain
  OSM file → DSO/PSE files → matching → features → score.

Decisions to check:
- Fuzzy-matched GPZs get "estimated" confidence; manual mappings get "verified". Fuzzy matching below 88 is not used.
- PSE point layers are "estimated" (coordinates from a list are approximate).
- Empty PSE lists give missing distances, not "far away", so an empty file does not inflate the score.

Demo script (Phase 3):
1. `uv run pytest tests/unit/test_gpz_match.py tests/unit/test_manual_sources.py tests/unit/test_capacity_features.py -q`
2. Save a DSO file with the columns from `data/manual/README.md`, then `uv run dclh import-manual enea <file>`.
   A bad value prints the row number and nothing is stored as valid.
3. `uv run dclh config-check` passes with the three new grid keys (`published_gpz_km`, `closed_switchyard_km`,
   `gpz_match_min_score`) in `config/scoring.yaml`.

## Manual review loop (top 30 sites)

Starts in Phase 2.

## Phase 1 progress (code, fixtures only)

Done:
- Substation classifier (`GPZ_110_SN`, `NODE_220_400`, `OTHER`, `UNKNOWN_VOLTAGE`) and operator → DSO mapping, with
  tests (incl. hypothesis). Decision: a 110 kV-only station is `OTHER` (the brief defines a GPZ as 110 kV + SN).
- AOI builder (extend the river line, split the country, keep the side with a reference point) with synthetic tests.
- Migration 0002: `aoi`, `admin_units`, `substations`, `lines`, `buildings`, `users`, `settings`, and Martin views in `tiles`.
  Checked with the real Martin 1.16.1 binary: the three layers are published and a tile containing a test
  substation is served.
- Map: AOI, lines by voltage (110/220/400 kV) and substations layers with a toggle panel and legend.

Not done yet (needs real data from a machine in Poland):
- PRG, OSM and BDOT10k connectors, the real AOI (`data/aoi/aoi.geojson`), loading substations and lines,
  per-voivodeship counts and the plausibility check (Phase 1 acceptance).
- "Uruchom teraz" on the Sources page: deliberately not added until login exists (Phase 4), because an
  unauthenticated button would let anyone trigger crawls.

## Login (pulled forward from Phase 4)

- Email + password (argon2id, min 12 chars), server-side sessions in an http-only `SameSite=Lax` cookie
  (token hashed in the DB), `Secure` over HTTPS, 14-day expiry, logout, password change signs out everywhere.
- Roles `admin` / `member`; users are created with `dclh user create|set-password|list`; no self-signup.
- Every API route except `/api/health` requires login; the web app redirects to `/logowanie`.
- "Uruchom teraz" on the Sources page (admin only) queues a discovery check for the worker.
- Login throttle is in memory (one API process): 5 failures per email+IP / 15 min.
- Not done: CSRF tokens (mitigated by `SameSite=Lax` + JSON-only bodies, no CORS), password reset by email,
  per-user audit log. Fine for 2–5 invited users; revisit before wider use.
- Tests: 101 Python (with PostGIS), 16 web unit, 16 Playwright (desktop + mobile, incl. axe on the login page).

## Phase 2: scoring engine (done, on test data)

- `score_site()` with hard filters, five weighted categories, penalties, completeness and the upside score;
  Polish explanation per line; grid badge; estimated MW and flags. Details and my interpretation choices:
  `docs/SCORING.md` (**please review the table of sub-criterion weights**).
- 54 tests, including hypothesis properties (monotonicity, bounds, well-formed output for random sites).
- Not yet: live data for the features (EGiB connector written, not yet run live), the golden-set run. Sites list and card are built (see below).
- Site clustering (`model/sites.py`): parcels touching or within 5 m in the same zone form one site; area in ha,
  Polsby-Popper compactness, estimated MW (6 MW/ha), stable `site_id`, >80 ha split suggestion (flag only).
  9 tests on synthetic parcels. `expansion_ha` (score item "Rezerwa na rozbudowę"): the area of other fetched EGiB
  parcels within 20 m of the site (`EXPANSION_GAP_M`, about one road width), outside the site, overlaps counted once.
  It includes the small lots dropped by `search.min_parcel_ha`, parcels of other sites and parcels across a powiat
  border. Fact: source `egib`, confidence `verified` (the geometry is authoritative). Limits: EGiB has no land use
  here, so road and water parcels count too; nobody checks a neighbour's zoning, owner or whether it is for sale (the
  card says so); land beyond the fetched 1 km tiles is not seen.
- Feature layer (`model/features.py`, `model/zoning.py`): grid distances (110 kV line, GPZ, 220/400 kV node), N-1
  count of distinct 110 kV lines within 3 km, the grid pre-filter (3 / 5 / 25 km, any one keeps a zone), powered
  brownfields (industrial area ≤ 200 m from the site with a 110 kV substation ≤ 100 m from that area), zoning
  (RU zone with most overlap → verified; industrial area without a plan → `unknown`, estimated; loaded register
  without any plan → `unknown`, missing), constraint overlap in % of site area, boolean touch checks, residential
  distance in metres, and `build_site_features()` which assembles `SiteFeatures` from a `Site` and the loaded layers.
  Every fact carries source_id, as_of and confidence; a layer that is not loaded gives a missing fact, never zero.
  Zone-code mapping (`P`, `PU`, `P/U`, `U/P`, `E`, `IT` → production; `SG` → plan ogólny; procedures outrank codes)
  is an assumption until the APP schema is checked on real data. 43 new tests on synthetic geometry with exact
  distances.
- Scored sites are stored: migration `0004` (`sites` table with PostGIS geometry, provenance-carrying `detail`
  JSON), `scoring/run.py` (`score_candidates`, `write_sites`: one run replaces the table, excluded sites kept).
- API: `GET /api/sites` (sort by score, upside, completeness, area or MW; filters `min_mw`, `min_ha`,
  `include_excluded`; paging) and `GET /api/sites/{id}` (score breakdown, features with source, confidence and
  as-of, exclusion reasons, GeoJSON outline). Login required, whitelisted sort columns.
- Web: the home list ("Lokalizacje") is the ranked list with filters that live in the URL (defaults 60 MW and
  10 ha, the brief's target) and "Pokaż więcej" paging; the site card at `/lokalizacje/:id` shows the score,
  the breakdown per category with confidence and source, and the exclusion reasons. All UI text is Polish.
  26 web tests; Playwright smoke text updated.
- Tests: 223 Python tests. The 16 PostGIS tests now run locally too: PostGIS 3.4 is installed in this
  sandbox's PostgreSQL 16 (`dclh` role and database). Sites DB tests cover the write, list, filters, paging,
  card and login requirement against real PostGIS.
- Not done in this step: the map choropleth over the sites, and a `dclh score` command. The command has no
  parcel input until the `egib` connector loads parcels, so it would produce an empty table today.
- EGiB connector (`sources/egib.py`): parcels by WFS in 1 km tiles aligned to the grid, inside candidate zones
  only. Paged with `numberReturned`/`numberMatched`, WFS exceptions raised (HTTP 200 included), each page kept as
  a raw object, the snapshot is a JSON bundle, and parcels on tile edges are de-duplicated. Layer `ms:dzialki` and
  EPSG:2180 come from the 10.10.2026 discovery report. **Attribute names (`identyfikator`, `gml_id`) are not yet
  checked against a real response**: the first live run from Poland must confirm them. Tests use synthetic pages
  (`tests/fixtures/egib/`). Not yet wired into the scheduled runner (it needs the candidate zones from the DB).
- Live sample capture (`dclh capture-sample`, see `docs/RUNBOOK.md`; the bbox is now northing-first): one EGiB WFS page (20 parcels) and one
  ULDK lookup for a point, with metadata, for committing as fixtures. Built and tested with mocked responses. To
  be run on the VPS for CGE Konin (estimated point, to be checked on Geoportal).
- **Real EGiB and ULDK responses** (`tests/fixtures/live/poddebice-axis-order-check/`, captured 11.10.2026 on the
  VPS). The request bbox was sent easting-first, but WFS 2.0 with the EPSG:2180 URN expects northing-first, so the
  sample came back as **Poddębice** parcels, not Konin. The request now sends northing first (test:
  `test_request_bbox_is_northing_first`). Confirmed against ULDK: parcel `101103_5.0011.1` is in Poddębice gmina,
  at about 51.90 N, 18.78 E, and the parcel attributes were correct.
  Also from the sample: the parcel id is `ID_DZIALKI` (the same form as ULDK, e.g. `306201_1.0002.1573`); GDAL
  gives easting-northing geometries (no swap, the earlier swap was wrong); `numberMatched="unknown"`, so paging
  continues while pages are full; the registered area (`POLE_EWIDENYJNE`) and land-use class are empty, so the
  land score uses the geometry area.
  Next: capture the CGE Konin sample again with the corrected request (`dclh capture-sample`).
- Still missing for Phase 2: the live connectors (`ru`, `egib` + `uldk`, `gdos`, `isok`, `midas`, `nid`, `kiug`,
  residential buildings) that fill the layers, the golden-set run, and the first manual top-30 review. They all
  need a Polish machine (Phase 0). Not yet: the map choropleth, the `dclh score` command, and the
  PSE/telecom/city/heat-network distances.

## Ready for real data (PRG first)

- `sources/prg.py`: PRG connector. Fetches the WFS layers A00 (country), A01 (voivodeships), A02 (powiats)
  and A03 (gminas) and bundles them in one zip snapshot. Parses to one table in EPSG:2180 with
  `level`, `teryt`, `name`. Fails loudly on missing fields or coordinates outside Poland.
- `dclh fetch prg` runs fetch and parse without the database and prints row counts per level.
- 4 tests on synthetic GML. **Not yet checked against a real PRG payload**: the field names
  (`jpt_kod_je`, `jpt_nazwa_`) and the axis order are assumptions until the first VPS run.

Next on the VPS: `uv run dclh fetch prg`. If it fails on fields or bounds, paste the error; the report lists the
available columns, which settles the names.

## Stations on the map: `dclh load-grid` (12.10.2026, tested on PostGIS, not yet run on the VPS)

- `dclh load-grid` parses the saved `osm_power` snapshot (no download) and replaces `substations` and `lines` in one
  transaction, so the existing Martin views and map layers show them. Loaded: 110 kV + SN stations, 220/400 kV
  nodes, stations with an unreadable voltage (confidence "missing"), and lines of 110 kV and above. Not loaded: the
  medium-voltage-only and 110 kV-only stations (`OTHER`), which would bury the GPZs. A 110 kV-only switchyard is
  therefore not on the map; say so if you want it.
- `dso` and `foreign_operator` come from the OSM `operator` tag. `circuits` and line `operator` stay empty.
- Tests: `tests/unit/test_grid_load.py` (rows, SRID, tile views, reload replaces, failed load keeps the old grid).
- **Next on the VPS:** deploy, `dclh fetch osm_power --reuse`, `dclh load-grid`, hard-refresh and zoom in (stations
  from zoom 5, lines from zoom 4). Compare the printed counts with 1,594 GPZs and 144 nodes at 220/400 kV.
- Click popups (`web/src/components/map/popup.ts`): clicking a station or a 110 kV+ line opens a Polish popup with name,
  class, voltages, operator (+ DSO, "obcy operator" flag), confidence and source, WGS84 coordinates with a copy button,
  and links to Google Maps and the OSM object. The position is labelled "wg OpenStreetMap, nie pomiar geodezyjny".
  Tested with a mocked MapLibre (no WebGL in vitest) and pure-function tests, including that OSM text is never
  interpreted as HTML. **Not yet seen in a real browser against Martin tiles:** how Martin encodes the `voltages` array
  is unverified, so the parser accepts an array, a JSON string and `{a,b}` text. The tile has no `as_of`, so the popup
  shows no date. Station coordinates come from the tile geometry (quantised, roughly metres at high zoom).
- Not done: clipping to the AOI.

## The AOI: `dclh aoi build` (12.10.2026 run on the real PRG and OSM snapshots)

- Builds `data/aoi/aoi.geojson` (WGS84) and replaces the `aoi` row (EPSG:2180, one MultiPolygon, 187,923 km²
  against 322,508 km² for the PRG country polygon). Martin serves it as `tiles/aoi`.
- The Vistula is **not** one way in OSM. The name `Wisła` matches about 50 `waterway=river` ways: the stem, parallel
  channels, loops round weirs and stubs. `main_stem` takes the path between the two free ends that are farthest apart,
  so side channels and stubs cannot cut the country. The stem is 1,013 km long. Stream ways named `Wisła` are excluded.
- Result, share of each voivodeship inside the AOI: 100% for wielkopolskie, łódzkie, dolnośląskie, lubuskie, opolskie,
  zachodniopomorskie and świętokrzyskie; 87% śląskie; 85% pomorskie; 64% kujawsko-pomorskie; 33% mazowieckie;
  22% małopolskie; 1% lubelskie; 0% podkarpackie, warmińsko-mazurskie and podlaskie.
  Checked points: Bielsko-Biała, Żywiec, Lublin, Praga, Elbląg, Malbork, Tarnów and the south bank of Kraków are out;
  Cieszyn, Kraków north of the river, Warsaw's left bank, Gdańsk, Bydgoszcz and Łódź are in.
- **Toruń is in the AOI (owner decision, 20.10.2026).** The river bends west there (through Fordon), so the split alone
  puts Toruń's centre (18.60 E, 53.01 N) on the south bank. `config/aoi.yaml` now lists the units to add whole after
  the split: gmina `0463011` Toruń (PRG name `Toruń`, which contains the centre). Each TERYT must match one PRG unit by
  level and code, or the build fails. The build prints the area of each unit it adds and records the codes in the
  `aoi` note. The committed `data/aoi/aoi.geojson` and the VPS `aoi` row still show the split without Toruń until
  `dclh aoi build` is run again (see the PR for the command).
- Checked locally on the real PRG and OSM snapshots (21.10.2026, no DB or file writes): the AOI goes from 187,923 km²
  to 188,009 km². Gmina 0463011 adds 115.6 km², of which about 86 km² was not already in the AOI. Toruń's centre is
  out without the list and in with it. Praga (21.05 E, 52.25 N) and Lublin (22.57 E, 51.25 N) stay out. Warsaw's
  left bank and Poznań stay in.
- **Run it in the container** (21.10.2026): `docker compose -f infra/docker-compose.yml exec api dclh aoi build` (about 4.5 min).
  The GeoJSON is written to `<data dir>/aoi/aoi.geojson`: the data volume in the containers, the repo's tracked
  `data/aoi/aoi.geojson` on the host. Before this fix the container run computed for minutes and then failed on
  `PermissionError: /app/data/aoi` (nothing was written to the database). The output folder is now created first, so a
  bad path fails at once. To refresh the tracked file, run the build on the host and commit the result; the container
  copy is identical (same SHA-256 on the 12.10.2026 snapshots).
- **Martin returned empty tiles after the first load.** `tiles/aoi` gave 204 from zoom 5 up, although PostGIS returned
  the feature for the same tile. A restart of `martin` fixed it. The cause is not confirmed (most likely its cached
  table metadata from startup, when the table was empty). Until it is understood, restart Martin after a first load
  of `aoi`, `substations` or `lines`: `docker compose -f infra/docker-compose.yml restart martin`.
- Tests: `tests/unit/test_aoi_build.py` (main stem with a loop, a stub and shuffled, reversed ways; the PBF reader on a
  synthetic extract; GeoJSON round trip; voivodeship shares; the include list: TERYT matching by level, config
  validation, the committed `config/aoi.yaml`; the DB row replace, which needs PostGIS). `tests/unit/test_aoi.py`
  checks that an included unit on the excluded side is added whole and that a neighbour not on the list stays out
  (synthetic, so Toruń and Praga are stand-ins).

## Phase 1.5: `dclh search` (code on fixtures; not yet run live)

- `dclh search <powiat TERYT> [--write]` (`search.py`): grid-first seed (110 kV line 3 km / GPZ 5 km / node 25 km,
  from `scoring.yaml` `prefilter`, cut to the powiat) → 1 km EGiB tiles that touch the seed → parcels in the seed →
  clusters → clusters under `target.ha_min` dropped and counted → `score_candidates` → optional `write_sites`.
  Prints the funnel counts, timings per stage and peak memory (the R7 measurement).
- Needs saved `prg` and `osm_power` snapshots (`dclh fetch prg`, `dclh fetch osm_power`) and runs from Poland.
- 9 tests on synthetic geometry (funnel counts, seed shape, tiles, empty cases, CLI preconditions).
- Not yet: the zoning seed (no `ru` connector), constraint and housing layers (sites are scored with those facts
  missing, so hard filters for flood, Natura, forest and housing do not act), DSO/PSE layers, the "wymaga zmiany
  planu" flag, the owner count. The `parcel_id` is the only EGiB attribute used.
- **First real run, powiat 1421 (12.10.2026, VPS 3.9 GB):** 314 tiles, 138,160 parcels fetched (473 s), 113,957 in
  the seed, peak memory 827 MB. Result: **one** cluster of 26,174 ha, because adjacency chained the whole built-up
  area together; the Hillwood area could not be told apart. Fix: parcels under `search.min_parcel_ha` (1 ha) are
  dropped before clustering and clusters above `target.large_site_split_ha` (80 ha) are cut on a grid into pieces of
  about that size (flag `split_cluster`). Both are blunt stand-ins for the missing zoning layer. **Next on the VPS:**
  rerun `uv run dclh search 1421` and check whether the Hillwood area appears as its own site.

## Ops: job health panel "Zadania" (21.10.2026, tested on PostGIS; not yet deployed)

- Admin-only `GET /api/ops/jobs` and a **Zadania** page: job counts (24 h), powiats whose latest search job failed
  (with the error), and the last 50 jobs. Read-only, from `jobs`; no migration.
- Alert: a red count on the nav entry (admins only) = failing powiats + failed non-search jobs of the last 24 h.
  Refreshes every 5 minutes.
- Why `jobs` and not `search_runs`: a failed search rolls back, so `search_runs` kept showing `ok` for powiats whose
  nightly job had been failing since 14 Oct (duplicate `site_id`, fixed by giving each border parcel to one powiat).
- Not done on purpose: email/push alerts (no SMTP until the Phase 5 digest), retry button, log viewer, charts.

## Powiat checklist and priority list "Powiaty" (23.10.2026, tested on PostGIS; not yet deployed)

- New **Powiaty** page: all powiats grouped by województwo, *checked* = a successful search exists (automatic), a
  "Priorytet" toggle for not-checked powiats, and Zapisz / Cofnij. Backed by `GET /api/powiats` and
  `PUT /api/powiats/priority` (any logged-in user) and the new table `powiat_priority` (migration `0008`).
- `plan_searches` merges the cron payload's `priority` (PR #90: 0805, 3021, 1465) with the saved list and forces them
  ahead of the rotation until each has one successful search. A saved list applies from the next 01:00 run.
- Not done on purpose: manual "checked" ticks, re-prioritising a checked powiat, "search now" button.
- Deploy needs the migration (`alembic upgrade head` runs with the stack) and a hard refresh.

## Powiaty tab: search and "Następne w kolejce" (23.10.2026, tested on PostGIS; not yet deployed)

- Search box above the list: from 3 letters it filters live (name, TERYT or województwo name; case and Polish accents
  ignored) and opens only the województwa with a match. It combines with the Sprawdzone / Niesprawdzone filter.
- New card next to "Kolejka priorytetowa": the next 4 powiats the nightly run would search, from the saved list
  (`next_up` in `GET/PUT /api/powiats`, computed with the planner's own `pick_powiats`). Unsaved toggles are not simulated.
- Migration `0009` moves the starter priorities (0805, 3021, 1465) from `infra/crontab` into `powiat_priority`
  (`added_by = 'seed'`); the crontab payload no longer carries `priority`, so the tab is the only place to change it.

## Navbar: "Kolejka" second, Źródła danych under Ustawienia (23.10.2026, web tests green; not yet deployed)

- The "Powiaty" tab is now **Kolejka** (route is `/kolejka` since 23.10.2026; `/powiaty` redirects) and sits second in the navbar, right after "Mapa i lista".
- "Źródła danych" left the navbar: it is a section at the bottom of Ustawienia. `/zrodla` redirects to `/ustawienia`.

## Sprawdź działkę, step 1: spike on the VPS (24.10.2026)

`dclh check-spike` run in the worker container (Poland), one parcel in a powiat searched before and one in a powiat never
searched. Area layers only, for a 1.5 km buffer; the static layers (grid, OSM cuts, GDOŚ and so on) are not in these
numbers. "Warm" is the second pass, read from the response cache. No step failed. Raw log: `data/reports/check-spike-2026-10-24.log` (on the VPS, not in git).

| Step | Reguły `142104_2.0013.562/2` cold / warm | Konin `306201_1.0002.1573` cold / warm |
|---|---|---|
| ULDK by id, by point | 0 s, 1.0 s / 0 s | 0 s, 0.9 s / 0 s |
| EGiB neighbours (1 km tiles, 1 request/s) | **34.7 s** / 7.4 s (16,245 rows) | **24.4 s** / 5.2 s (9,669 rows) |
| Flood zones (isok) | 8.5 s / 1.2 s (6.7 MB) | 10.8 s / 1.5 s (8.6 MB) |
| Mining (midas) | 4.1 s / 0 s | 4.1 s / 0 s |
| RU zoning (MPZP + plan ogólny) | 2.1 s / 0 s | 2.1 s / 0 s |
| BDOT10k powiat zip (housing, forest) | 4.4 s / 3.0 s (18.6 MB, 43,015 rows) | 2.5 s / 1.1 s (9.6 MB, 8,043 rows) |
| KIMPZP and KIUG point | 1.4 s / 0 s | 1.6 s / 0 s |
| **Total** | **56.2 s / 11.6 s** | **46.5 s / 7.8 s** |

Peak process memory 282 MB and 273 MB (about 157 MB of it is the Python start-up).

What this settles for the plan:
- **Assumption C holds:** `GetParcelById` returns EPSG:2180 geometry, the same parcel as the by-point lookup
  (fixtures in `tests/fixtures/live/check-spike-2026-10-24/`). An unknown id and a malformed id give the same
  `-1 brak wyników` answer with HTTP 200.
- **The 30 s promise holds for a warm check** (8 to 12 s of area layers). A cold check is about a minute, below the
  75 s the plan assumed. Default estimates for the loader: cold about 55 s, warm about 12 s.
- **EGiB neighbours are the cold cost** (25 to 35 s: tiles at 1 request/s, used only for the expansion land). A smaller
  radius or fewer tiles is the first lever if cold checks must be faster.
- **BDOT10k is not the bottleneck** (2.5 to 4.4 s cold, 18.6 MB), so no derived per-powiat file: a small in-process
  cache of the parsed frames is enough (step 3).
- **Not measured:** memory of the static layers. Step 3 must measure the check worker's peak before the `mem_limit` is final.
- **Name search is not usable yet:** `GetParcelByIdOrNr` with "Konin 0002 1573" returns no result, so "obręb + numer"
  needs another request form before the UI offers it.
- Bug found and fixed: `check-spike --out` failed when the target folder did not exist.

## Sprawdź działkę, step 2: the job queue splits by kind (24.10.2026, tested on PostGIS; not yet deployed)

- `dclh worker` takes `--kinds` and `--exclude-kinds` (comma lists); `claim_next`, `fail_interrupted` and `work` take the
  same filters. Without them nothing changes.
- **`fail_interrupted` is scoped to the worker's own kinds.** It used to mark every running job failed at start-up, which
  assumed one worker: restarting the check worker would have killed a search that was still running.
- Compose: `worker` runs with `--exclude-kinds check_parcel` (so a new job kind is never orphaned) and the new
  `check-worker` with `--kinds check_parcel --interval 2` and `mem_limit: 800m`. The check worker is idle until the
  `check_parcel` job exists (step 5). A test keeps every handled kind with exactly one worker.
- The Zadania page labels the new kind "Sprawdzenie działki".
- Deploying adds one idle container; no migration.

## Sprawdź działkę, step 6: web foundations (24.10.2026; not yet deployed)

- Tokens for the survey sheet (`--paper`, `--ink`, `--ink-2`, `--ink-3`, `--layer-*`, `--fill-*`) in light and dark, and
  the font IBM Plex Sans Condensed (`@fontsource/ibm-plex-sans-condensed` 5.3.0, 400 and 500) for sheet annotations.
- Shared components in `web/src/components/site/`: `Mark` and `MarkLegend` (✓ ≈ ? ✕, each a shape and a word),
  `Ruler` (score on a 0 to 100 ruler with the potential hatched and ticks at 40 and 70) and `Protokol` (the ruled
  inspection table, with failed conditions first).
- **The site card page now uses them** (owner verdict, 24.10.2026): the round badge becomes the ruler, the stack of
  category cards becomes the Protokół, and the "Lokalizacja nie spełnia warunków minimalnych" card becomes the
  "Warunki konieczne" group. The list keeps its round badge.
- Not done on purpose: the verdict sentence (needs the pipeline, step 4), the sheet (step 7), a visual review in a browser.

## Sprawdź działkę, steps 3 to 5: the check pipeline, job and API (25.10.2026; not yet deployed)

- **Layers (`layers.py`):** `search_powiat` now builds `StaticLayers` (grid, OSM proxies, GDOŚ, DSO/PSE capacity, heat, PSI,
  cities; `cached_static_layers` keeps them per process, rebuilt when any snapshot manifest changes) and `AreaLayers`
  (flood, mining, BDOT10k, RU) through `load_static_layers` and `load_area_layers`. A search is `strict` (a failed download
  fails it); a check is not: the step is reported and the criteria it feeds stay missing. Behaviour of the search is
  unchanged (compared on powiat 0213, see the PR).
- **`parcel_check.py`:** ULDK by id or point, one `Site` per parcel (a parcel over 80 ha is kept whole and flagged), the same
  scorer, layers for the parcel plus 500 m, KIMPZP and KIUG always asked (also for an excluded parcel). The verdict
  ("Odpada" / "Wymaga wyjaśnień" / "Warto sprawdzać dalej") uses only scorer output; "warto" needs a score of 70 and 70% of
  the data (the ruler's upper tick). Hard filters that could not be evaluated are listed as "Nie sprawdzono: …". The
  survey sheet is made on the server (`check_sheet.py`): layers as simplified paths in local metres, capped per layer.
- **CLI:** `dclh check <id|coordinates|link>` prints the steps, verdict, score, unknowns and next steps. No DB writes.
- **Job `check_parcel` (`check_job.py`):** commits the step list after every step (progress is visible while it runs),
  stores one result per parcel, records step timings in `check_step_stats` (warm = every answer from the response cache)
  and fails the check when the worker restarts (`fail_interrupted`), so the page never waits for ever.
- **Migration `0010`:** `parcel_checks`, `parcel_check_sites` (the `sites` columns plus verdict, unknowns, next steps, sheet,
  layer ages), `check_step_stats`. Checks are kept, not expired.
- **API:** `POST /api/parcels/resolve` (server-side parsing, ULDK, WGS84 outline), `POST /api/checks` (ids or points, 20 at
  most, 3 open per user), `GET /api/checks`, `GET /api/checks/{id}` (steps, remaining-time estimate), `GET /api/checks/{id}/sites/{n}`
  (a `SiteDetail` plus verdict, sheet, unknowns, next steps, layer ages).
- Not done: the web pages (steps 7 to 10) and the orthophoto.

## Sprawdź działkę, steps 7 to 10: the pages (25.10.2026; not yet deployed)

- **`/sprawdz-dzialke`:** one field for what people are sent (ids, coordinates, a Google Maps link, several at once; the server
  parses it), "Wskaż na mapie" (a click drops a pin and looks the parcel up), then **"Czy to ta działka?"** (outline, gmina,
  obręb, area, "poza obszarem zainteresowania") before anything expensive starts. Problems are listed by entry with what to do.
  The recent checks of the whole team are below.
- **`/sprawdz-dzialke/:checkId`:** while it runs, a progress bar (steps done over all, never a fake animation), the remaining
  time, a ledger of what each step found, a polite live region and the state in the browser tab; the same address becomes the
  result: the verdict sentence, the ruler (score and potential), "Nie wiemy", next steps with copyable letters, the survey
  sheet (SVG: hatches, scale bar, north arrow, layer toggles) with the title block, the Protokół and the layer ages. Several
  parcels get a comparison list (`?n=` picks one). A failed layer is shown as such and the check goes on; a failed check keeps
  the parcels that finished. "Sprawdź ponownie" starts a new check with the same parcels.
- The site card links to a check of its parcels ("Sprawdź tę działkę z aktualnymi danymi").
- Not done on purpose: the drawing appears when a parcel is finished, not layer by layer (the server saves the sheet per
  parcel); "Dodaj do projektów" (the kanban does not exist yet); "Sprawdź tę działkę" in the map popups; the orthophoto;
  a Playwright test that pastes a real id (it needs live GUGiK services).

## Sprawdź działkę: first real checks on the VPS (25.10.2026)

Deployed #102 to #106. A real check (Żarów `021908_5.0007.238/1`) takes about 28 s through the queue (static layers 16 s the
first time after a worker start, then 8 to 10 s of area layers). What the first runs found and fixed:
- ISOK and RU rejected loosely matched answers ("a feature must touch the box"); they now share `bbox_check`: a feature
  within 2 km of the box passes, swapped axes are still caught. The RU plan ogólny service returned a zone 213 m outside a
  parcel-sized box. Flood and zoning steps no longer fail on parcels with nothing nearby.
- A check gives the **same score and score items as the nightly search** for the same land (three single-parcel sites of
  powiat 0219 compared: identical scores).
- **Memory:** the OSM parse refuses to start below 800 MB available on the host, which a nightly search can use up. The check
  worker waits (6 x 30 s) and then fails with "Na serwerze brakuje teraz wolnej pamięci…", and gives the static layers back
  after 10 minutes without a check, so a quiet check worker does not starve the nightly search. Its container limit is 1200 MB
  (first check peaked at about 740 MB).
- The first check after a worker restart is slower (the static layers are loaded again); the estimate counts that step.

## Workers exit when idle (25.10.2026)

A Python worker keeps the memory a job used: after a nightly search the general worker held about 790 MB, which left too little
for a check's OSM parse (it refuses to start below 800 MB free), and the first check of the day failed. `dclh worker
--exit-after-idle N` now ends the loop once the worker has run a job and then sat idle N seconds; `restart: unless-stopped`
starts the container lean. Compose: general worker 900 s, check worker 600 s (the release of the static layers did not shrink
its process, so it restarts too). A worker that has run nothing keeps waiting. The cost is one restart per quiet spell and
a 16 s static-layer load on the first check after it.

## Checks: own only, steps from the start (25.10.2026)

- A member sees only their own checks (the list and the check and result addresses; someone else's check answers 404, like
  a check that does not exist); an admin sees everyone's. The page says which it is.
- The step list is written when a check is created, so the page shows the whole plan and a progress bar from the first poll
  instead of "0 z 0 kroków". With no steps at all (an old check) it says "Przygotowuję sprawdzenie…".

## Criteria without data, and a wrong source (25.10.2026)

Audit of the 15,955 stored sites: four criteria are missing for every site, because no data feeds them in this version:
`conn_telecom` (UKE: the map cannot be downloaded, owner decision needed), `bonus_env` (Baza OOŚ, manual-only),
`bonus_seller` (KOWR, manual-only) and `grid_planned_station` (PSE planned load stations: planned for the MVP, not loaded
yet). Together up to 9.8 points that always count as 0. The Protokół now folds them into one collapsed line ("Kryteria bez
danych w tej wersji (4)", still in the score and in the completeness) and "Nie wiemy" no longer lists them, so it holds only
what a person can find out (zoning, grid capacity, soil, flood). Expected gaps stay as rows: zoning (82% of sites, the register
is incomplete until 30.11.2026), class III soil (only sampled for sites that pass the hard filters), published grid capacity (61%,
not every operator publishes it), PSI (22%, gmina matching).
- An unknown zoning no longer shows "źródło: osm_power" (it came from the industrial area the site lies in, which says
  nothing about zoning). Sites already stored keep the old text until the next search of their powiat.

## CI minutes (25.10.2026)

The repo is private, and GitHub's free Actions allowance for a private repo (2,000 minutes a month on the Free plan) ran out in one
day of PRs: every PR ran Python, web and the slow Docker + Playwright job (about 16 job-minutes, roughly 100 runs). Jobs then
refused to start ("recent account payments have failed or your spending limit needs to be increased"). Now: docs-only changes
run nothing; `stack.yml` (Docker + Playwright) runs on pushes to `main`, by hand, and on PRs touching `web/`, `api/`, `infra/` or
`tests/e2e/`; jobs have timeouts. If the allowance runs out again: wait for the monthly reset, set a small budget in GitHub
Billing, or run the checks locally (RUNBOOK).

## Road access (26.10.2026)

`dist_public_road_m` comes from the BDOT10k road layer (`parse_roads`), loaded with the housing and forest layers of the
same zip, clipped with a 3 km margin in a check. Profiles show the distance with a plus (up to 25 m), a note on easements
(up to 300 m) or a yellow cap (beyond); the sheet draws the roads as dashed lines with a layer toggle. Sites stored before this
change have no road distance until they are scored again, and keep the manual wording. The KW number, closed areas and heritage
register were looked for and are not available (SOURCES.md).

## PSE planned stations, map popups, orthophoto (25.10.2026)

Deployed with #113, #114 and #115 (plan in PLAN.md, "Next round").

- **PSE planned load stations.** `pse_avail` was imported from the 30.09.2026 PDF: 8 stations placed (MKA Legnica,
  LWN and WRS Opole, KUZ Złoczew, ZER Poznań, GNA Konin, DSC Trójmiasto, DZO Toruń), 6 left out and logged (NOR, WIG,
  WYP, EPK east of the Vistula; REM, SWR "w rejonie Warszawy"). Positions are town centres, so the bonus is an estimate.
  The criterion left the "no data yet" list. Sites already stored take it at their next scoring; searches and checks
  use it at once. Import again each month (RUNBOOK).
- **Map popups.** Station, line and bare-map clicks offer "Sprawdź działkę w tym miejscu".
- **Orthophoto.** Toggle "Ortofotomapa" on the sheet. The Geoportal WMS gives an empty 404 to about one valid request
  in four, and its cookie pins a client to the bad node; each attempt is cookie-free, up to 5. Measured 1.2 s for a
  800 x 600 m sheet. Not yet seen in a browser by the author (only the picture itself was looked at).
- **Last night.** Of the nightly list, 3021 (Poznań) was interrupted at 23:00 by our own deploy, and 0223 to 0225 were
  skipped because the 04:00 UTC window had closed. Queued by hand at 10:50 UTC (jobs 113 to 116).

## Sprawdź działkę: 5a closed (25.10.2026)

The UX plan's step 5a was already built by the Sprawdź działkę steps above (#102 to #117). What was missing was the stated test: `test_a_checked_parcel_scores_the_same_as_the_batch_site_for_the_same_land` scores one piece of land as a batch cluster and as a checked parcel against the same layers and compares the results. Still open: "Dodaj do projektów" on the result (needs the kanban, 5b).
