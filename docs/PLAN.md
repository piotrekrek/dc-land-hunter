# DC Land Hunter: build plan

This plan turns `PROJECT_BRIEF.md` into phases with concrete tasks, acceptance checks and risks.
It is a living document: update it when a phase finishes or the plan changes.

Last updated: 19.10.2026 (Phase 1 closed; source verification round 2); 12.10.2026 (plan review: vertical slice gate, grid-first seed, owner count in scope; Phase 3 code on fixtures, acceptance pending live data).

**Status words used in checklists:** `[x]` = verified on live data; `[f]` = done on fixtures/test data only; `[ ]` = not done.
A phase is finished only when its acceptance check passes on live data.

## Key decisions

| Topic | Decision | Why |
|---|---|---|
| Python layout | One `uv` workspace at repo root, with two packages: `pipeline` (`dclh_pipeline`) and `api` (`dclh_api`). The API imports scoring and config code from the pipeline package. | Scoring runs both in batch (pipeline) and on the fly (Sprawdź działkę). One shared implementation means no drift between the two. |
| Python version | 3.12, pinned in `.python-version`. | Brief. |
| Geo stack | PostGIS for heavy spatial work. GeoPandas, Shapely 2 and pyogrio for per-source parsing and unit-testable geometry. pyosmium for the OSM extract. | Boring and well known. PostGIS does the big joins; Python stays testable. |
| CRS | EPSG:2180 for all storage and computation. 4326 only in tile and API output. | Metric distances and areas, matching GUGiK data. |
| DB migrations | Alembic, with hand-written migrations (no autogenerate for PostGIS types). | Predictable DDL. |
| Tiles | Martin serving PostGIS tables and functions. | Brief. |
| Web | React 18, TypeScript, Vite, Tailwind, shadcn/ui (copied components), MapLibre GL, TanStack Query and Table, react-router. pnpm. | Brief. |
| Basemap | OpenFreeMap "dark" vector style (matches the dark UI) (free, no key, OSM data), configurable through `VITE_BASEMAP_STYLE`. The Geoportal orthophoto WMTS is used on the site card. | No paid service. Calm neutral look. |
| API client | `openapi-typescript` generates types from FastAPI's OpenAPI schema into `web/src/api/schema.d.ts`. | Brief: generate the TS client. |
| Jobs | A `jobs` table polled by the worker (no broker). The worker is the pipeline image running supercronic. | Brief. |
| Auth | argon2 password hashes with server-side sessions in an http-only cookie. Phase 4 adds the UI; tables come in Phase 1. | Brief. |
| Contact identity | The User-Agent contact email comes from `DCLH_CONTACT_EMAIL` (env), never hard-coded. | The repo is public. |

## Phase 0: Setup and source discovery

Goal: one-command local stack, green CI, hello-world map, and a verified status for every MVP source.

Tasks:
- [x] Repo layout from brief 9.1, `CLAUDE.md`, this plan.
- [x] Python workspace: config loaders (`config/scoring.yaml`, `config/sources.yaml`) with pydantic validation.
- [x] Connector framework: `pipeline/sources/base.py` (`fetch()` → snapshot with date + sha256 → `parse()`), polite HTTP client (User-Agent with contact email, ≤1 req/s per host, robots.txt, retries, cache).
- [x] Discovery spike tooling: `dclh discover` probes every MVP source (OGC GetCapabilities, robots.txt, HEAD/GET, content type, response time) and writes `data/discovery/<date>.json` plus a Markdown table for `docs/SOURCES.md`.
- [x] FastAPI app: `/api/health`, `/api/sources`. Alembic migration with PostGIS plus `sources`, `snapshots`, `runs`, `jobs`.
- [x] Web: Polish app shell (nav for all 8 screens, placeholder pages), MapLibre map centred on the AOI, Polish number and date formatters, light and dark themes.
- [x] Docker Compose: `db` (PostGIS 16-3.4), `martin`, `api`, `web` (Caddy serving the static build and proxying `/api` and `/tiles`), `worker` (supercronic).
- [x] CI: ruff, mypy, pytest, eslint, tsc, vitest, image builds, compose smoke test with Playwright.
- [x] **Run `dclh discover` from a machine in Poland** and record ✓/⚠/✗ per source in `docs/SOURCES.md` (19.10.2026: 20 ✓, 1 ⚠ `uke`; `enea` manual CSV only by owner decision).
- [ ] Research golden-set coordinates (Hillwood Reguły, Tauron Jaworzno, Bełchatów/Domiechowice, CGE Konin, Data4 Jawczyce, Atman Duchnice, Switch Mory) and verify them on Geoportal.

Acceptance: `docker compose up` starts everything; CI green; every MVP source has a verified status.

## Phase 1: Base and grid layers

**Finished 19.10.2026.** Acceptance met on live data: the per-voivodeship counts are in STATUS.md ("Phase 1 close-out"),
and the AOI tests pass. Toruń was decided on 20.10.2026: it is in the AOI via the include list in `config/aoi.yaml`.

Tasks:
- [x] `prg` connector: voivodeship, powiat and gmina boundaries with TERYT → `admin_units` (`dclh load-admin`: 16 / 380 / 2,479 units).
- [x] `osm_power` connector: download the Geofabrik `poland-latest.osm.pbf` (with ETag/size check), extract with pyosmium into substations, lines and generators. (`osm_land`, for landuse and buildings, moved to Phase 2.)
- [x] AOI builder (`dclh aoi build`): country polygon from PRG, Vistula main stem from OSM (`waterway=river` + `name=Wisła`, longest connected chain), extended upstream to the border, split, keep the western/northern part. Write `data/aoi/aoi.geojson`.
  - Unit tests: Warsaw left bank, Kraków north bank, Katowice, Łódź, Poznań, Gdańsk-Wrzeszcz (west of the Vistula) are in; Bielsko-Biała, Lublin, Białystok and Warsaw Praga are out.
- [x] Grid model: classify substations (`GPZ_110_SN`, `NODE_220_400`, `OTHER`, `UNKNOWN_VOLTAGE`), derive DSO from the `operator` tag, lines by voltage. (The DSO territory-polygon fallback and the count of independent circuits moved to Phase 3.)
- [x] Tables: `admin_units`, `substations`, `lines`, `buildings`, `users`, `settings` (migration 0002; `buildings` is still empty, see Phase 2).
- [x] Martin layers for the AOI, lines by voltage and substations by class. Map toggles.
- [x] Sources page (Źródła danych) live from the `sources` and `runs` tables. "Uruchom teraz" creates a job (admin only, after login).
- [x] Docs: substation counts per voivodeship compared with plausibility references (`dclh grid-counts`; PSE 107 tagged nodes vs 110 published stations, Tauron 512 OSM GPZs vs 513 in its API).

Acceptance: plausible substation counts are documented and AOI tests pass.

## Phase 1.5: Vertical slice (gate before more phases)

Goal: prove the whole chain on real data for one powiat before widening any layer. Phase 3 live work does not continue until this passes.

Tasks:
- [x] Real AOI (`dclh aoi build`) loaded on the VPS (about 188,000 km²). PRG admin units loaded on 19.10.2026 (`dclh load-admin`).
- [x] OSM power layers loaded (13,200 substations, 16,105 lines).
- [x] `dclh search <teryt>` chains: seeds → grid pre-filter → EGiB parcels → cluster → constraints → score → write sites. Missing layers stay `missing`, never zero.
- [ ] Pilot powiat: the one containing Reguły (Pruszków). Check whether the Hillwood site appears and where it ranks.
- [ ] Measure per powiat: EGiB request count, runtime, peak memory. Extrapolate to the AOI and fix the weekly-run plan (R7).
- [ ] "Sprawdź działkę" minimal version (pulled forward from Phase 4): one parcel via ULDK → live layers → the same scorer. Fast test of every layer on real land.

Acceptance: one powiat runs end to end on the VPS; the sites list in the app shows real results; the measurements are recorded in STATUS.md.

## Phase 2: Candidates, sites, constraints, scoring v1

Tasks:
- `ru` connector: MPZP designations (P, PU, P/U, U/P, E, infrastructure) and plan ogólny SG zones from the APP GML. Zone codes are checked against the APP schema. `kimpzp` WMS GetFeatureInfo fallback, sampled per candidate.
- Fallback zones from OSM and BDOT10k industrial areas (`zoning=unknown`). Powered-brownfield detection.
- `osm_land` connector (moved from Phase 1, 19.10.2026): landuse and buildings from the same Geofabrik extract. Feeds the fallback zones above and the tile skip for built-up areas in `dclh search`.
- `buildings` table (moved from Phase 1, 19.10.2026): residential buildings from BDOT10k (per powiat), cached, so the housing distance does not need a live request per search.
- **Grid-first seed** (decision 12.10.2026, runs next to the zoning seed): candidate land is every parcel cluster of at least `ha_min` inside the grid buffers (110 kV line ≤ 3 km, GPZ ≤ 5 km, node ≤ 25 km), whether or not a plan exists. Un-zoned or unplanned land gets `zoning=unknown` (30 points, `missing` or `estimated` confidence) and a flag "wymaga zmiany planu"; it can rank but never above a comparable site with production zoning. Seeds are merged by parcel id so a site found twice is scored once, and the seed(s) that found it are stored.
- Re-run the seeds after 30.11.2026, when the Rejestr Urbanistyczny is complete.
- Grid pre-filter (3 km line / 5 km GPZ / 25 km node, configurable).
- Owner count (decision 12.10.2026: in scope, automatic): `owners_count` per site from the parcel register if a verified source gives it; store the count only, never names or other personal data. Feeds "few owners" (value driver) and "too many owners" (deal killer, threshold in `scoring.yaml`). If no source is verified, the fact is `missing`. Needs an owner check before any personal data is read or stored (brief 0, 9.6).
- `egib` connector: parcels by bbox tiles inside the pre-filtered zones, with retries and cache. `uldk` for single lookups.
- Site clustering: adjacent parcels (touching or gap ≤ 5 m) per zone, area, Polsby-Popper compactness, stable `site_id`, >80 ha split suggestion, `expansion_ha`.
- Constraint connectors: `gdos`, `isok`, `midas`, `nid`, `kiug` (sampled), residential distance. A `constraints` table with % area and minimum distances.
- Scoring engine: hard filters, weighted criteria, a per-criterion `ScoreItem {value, points, max_points, confidence, source_id, as_of, explanation_pl}`, data completeness and the upside score. Hypothesis tests for monotonicity.
- API: sites list (filters, pagination, sort), site detail. Web: ranked card list, map choropleth, site card with score breakdown, filter state in the URL.
- Golden-set check (`tests/golden/sites.yaml`) and the first top-30 manual review (admin view to label sites "sensowna / niesensowna").

Acceptance: a full AOI run completes, the golden-set report is produced and the review is logged in STATUS.md.

## Phase 3: Grid capacity and PSE data

Tasks:
- [x] `energa` and `tauron` connectors on live data (19.10.2026): Tauron JSON search endpoint (513 GPZs with locations), Energa statutory PDF (396 stations in 48 groups of 110 kV nodes). `enea` stays manual CSV by owner decision. Manual CSV (`dclh import-manual`) remains the fallback for all three.
- [x] GPZ name matching (rapidfuzz) plus `data/manual/gpz_mapping.csv`, with the match score stored. Matching needs OSM substation names (Phase 1 OSM connector).
- [x] `pse_closed` and `pse_odb` (both XLSX as published) through `dclh import-manual`, located on OSM 220/400 kV nodes by name; the art. 7 ust. 8l applicant column is never stored. `pse_avail` (planned stations, PDF): [ ] still to geocode by hand into `data/manual/` (canonical CSV with coordinates).
- [x] Grid confidence badges: Opublikowana moc / Bliskość sieci / Brak danych (list and card, from Phase 2).
- [~] OSM power connector (`osm_power`): written and tested on a generated file; first real run on the VPS. Brings substation names and operators.
- [x] GPZ match report (`dclh gpz-report`, the match rate per source) and `dclh search` loading these layers; run on the VPS 19.10.2026 (results in `docs/STATUS.md`).
- [ ] DSO territory-polygon fallback (moved from Phase 1, 19.10.2026): 399 of 1,594 OSM GPZs have no DSO in their `operator` tag.
- [ ] Count of independent 110 kV circuits per station (moved from Phase 1, 19.10.2026): `lines.circuits` is still empty.

Acceptance: at least 70% of GPZs in Enea and Energa areas are matched to published capacity (or the reason is documented), and scores use them.

## Penalty sources (21.10.2026)

Four penalties had no source and showed "Brak danych" (0 pts) on every card. Owner decisions 21.10.2026: gas and
airport OLS from an OSM proxy (no public source exists); soil from KIUG as an estimate that feeds only the
class III penalty, never the I–II exclusion. One PR each, stacked (#76 → #77 → #78), merged in that order.

Tasks:
- [x] Landscape parks and OChK from GDOŚ, penalty only, park buffer zones ("otulina") dropped (#76). Deploy step: `dclh fetch gdos`.
- [x] Gas pipelines (zone `proxies.gas_zone_m`) and runways (ICAO Annex 14 radius by length) from the `osm_power` extract, `estimated` (#77).
- [x] Class III soil share from KIUG point samples on kept sites, `estimated`, at most `search.soil_points_per_site` per site (#78).
- [ ] After merge and deploy: `dclh fetch gdos`, then `dclh search <TERYT> --write` for the 8 powiats with sites (0201, 0202, 0203, 0205, 0206, 0213, 0215, 1421). This also fills the already-wired flood 0,2%, mining terrain and housing penalties. KIUG adds about 6 hours over all 8.
- [ ] Owner: tune `proxies.gas_zone_m` (15 m) once the controlled-zone widths are checked.

Acceptance: on a rescored site card none of the seven penalties shows "Brak danych" unless the source has nothing there (e.g. KIUG parcels a starosta does not publish).

## Phase 4: Investor workflow

Tasks: Sprawdź działkę (ULDK + cached layers, under 30 s), kanban (Moje projekty) with drag and drop, notes with RODO notice and full delete, watches, XLSX export, PDF one-pager (WeasyPrint), connection-cost calculator (configurable figures, flagged "wymaga weryfikacji prawnej"), login UI, keyboard shortcuts.

Acceptance: E2E flows pass (login, filter + open card, check parcel, move deal, export, watch → Nowości).

## Phase 5: Monitoring

Tasks: snapshot diffs → events (all nine types), Nowości feed with "mark as seen", watches, weekly digest email (SMTP, Monday 07:00), scheduled runs (Monday 05:00 Europe/Warsaw plus per-source cadence), manual offer CSV import (`kowr` is manual-only, no connector) with template.

Acceptance: two consecutive fixture runs produce the expected events, and a test digest renders correctly.

## Ops: job health panel ("Zadania")

**Problem.** The nightly search failed for a week (14–20 Oct, 39 failed jobs) and nobody saw it; it was found by querying
`jobs` by hand. `search_runs` cannot show it: a failed job rolls back, so it never updates its powiat's row.

**Users.** Admins only (the owner). Members have no use for it.

**Must have**
1. `GET /api/ops/jobs` (admin only): job counts for the last 24 h by status, the powiats whose *latest* search job
   failed (with the error), and the last 50 jobs. Read-only, from `jobs` and `admin_units`; no new tables.
2. A "Zadania" page for admins: three blocks (counts, powiats needing attention, recent jobs with the error text).
3. An in-app alert: the nav entry shows a red count when a powiat's latest search failed or any job failed in the
   last 24 h. This is the "someone should look" signal that was missing.

**Deliberately not now**
- Grafana, Kibana, Loki, Prometheus: the data already sits in Postgres and the stack is one VPS.
- Email, push or Slack alerts: no SMTP exists yet (it arrives with the Phase 5 digest) and a channel means a
  new service or credentials, which the owner must approve. Revisit with the digest.
- Retry buttons, log viewer, charts, history beyond 50 jobs, per-source health (the Sources page covers it).

**Done when:** an admin sees yesterday's failures within one page load, a member gets 403 and no nav entry, and
the numbers match `SELECT status, count(*) FROM jobs GROUP BY 1`.

## Ops: powiat checklist and priority list (tab "Kolejka", formerly "Powiaty")

**Problem.** The nightly planner picks the powiats searched longest ago, and the only way to push a powiat to the front
was editing `infra/crontab` (PR #90). The team needs to see which of the 380 powiats still have no successful search and
to say which ones come first.

**Must have**
1. `GET /api/powiats` (any logged-in user): every powiat grouped by województwo, with *checked* (= it has a successful
   search, `search_runs.last_ok_at`), the last attempt or error, sites found and whether it is on the priority list.
2. `PUT /api/powiats/priority`: replaces the saved list (table `powiat_priority`, migration `0008`). Unknown codes give 422.
3. A "Powiaty" page: counts, filter, one section per województwo, a "Priorytet" toggle per not-checked powiat, and
   Zapisz / Cofnij. Changes are staged until saved.
4. `plan_searches` takes the cron payload's `priority` first, then the saved list, and forces them ahead of the rotation
   until each has one successful search. After that they join the normal rotation.

**Deliberately not now**
- A manual "checked" tick (checked is automatic), re-prioritising an already checked powiat, a "search now" button
  (a saved list applies from the next 01:00 run), per-user lists, and drag-and-drop ordering.

**Done when:** saving 0805 in the tab makes the next `plan_searches` queue it first, and the page shows it as checked
after its search succeeds.

## Sprawdź działkę (plan of 24.10.2026)

**Problem.** "Someone offered me this plot. Is it any good?" The nightly search only finds land inside the grid
pre-filter and writes it per powiat. The team has no way to ask about one given parcel, and no way to test every
layer on land whose answer they already know (golden set).

**Users.** All logged-in users, desktop first, phone for a quick look.

**What exists.** `uldk.py` parses `GetParcelByXY` only. `search_powiat` loads everything for a whole powiat (flood,
mining, BDOT10k housing, RU, plus three OSM parses of the full extract) and `run_search` drops parcels under
`min_parcel_ha` and clusters under `ha_min`. `write_sites` replaces a powiat's rows. The site card and
`GET /api/sites/{id}` already render a scored site from `sites.detail`.

**Assumptions (to verify in step 1, none are measured yet)**
- A: a check can reuse the scorer unchanged. It can: `score_candidates(sites, layers, cfg)` takes any `Site`.
- B: the heavy part is loading layers, not scoring. Per-powiat downloads (BDOT10k, flood, RU) and the OSM parses
  are too slow and too big for 30 s on the VPS if repeated per request (R7). The VPS reports 3.9 GB RAM (24.10.2026), about 1.5 GB free with everything running.
- C: ULDK `GetParcelById` returns the same `SRID=2180` geometry as `GetParcelByXY` (only the XY form is confirmed live).

### Design

1. **Pipeline, new `dclh_pipeline/parcel_check.py`.** `check_parcels(ids_or_points) -> list[ParcelCheck]`:
   ULDK resolves each input to a parcel (id and geometry); each parcel is its own site and card (decision 2).
   No grid pre-filter, no `min_parcel_ha` drop, no `ha_min` drop: a small or far-away parcel is scored and shown with
   its hard-filter reasons ("poniżej 10 ha"), not silently omitted.
2. **Layer loading, split in two.** Refactor `search_powiat` into (a) *static layers* from saved snapshots (grid,
   gas, runways, industrial, residential clusters, GDOŚ, DSO/PSE capacity, heat, PSI, cities), built once per worker
   process and cached in memory, and (b) *area layers* downloaded for a bbox (flood, mining, RU, BDOT10k, EGiB
   neighbours for `expansion_ha`, KIMPZP and KIUG points). For a check the bbox is the parcel buffered by the
   largest distance any constraint needs. `search_powiat` keeps its behaviour and calls the same two functions, so
   there is one implementation (PLAN key decision).
   - BDOT10k is per powiat (a big download). Use the existing 40-day response cache; the first check in a powiat is
     "cold" and slower, which the loader and estimate cover (decision 4). No OSM fallback.
3. **Async by job.** New job kind `check_parcel` (payload: inputs, `requested_by`). The API creates a `parcel_checks`
   row (`pending`) and returns its id; the page polls it. Progress is a list of layer steps with status, so a cold
   run shows "Pobieranie: strefy zalewowe…" rather than a frozen spinner. Worker poll is 10 s today: add a short
   poll for this kind, or a wake-up, so a warm check is not 10 s late.
4. **Storage, migration `0010`** (`0009` is the priority seed). Tables `check_step_stats` (loader estimates), `parcel_checks` (`id`, `requested_by`, `created_at`, `status`, `steps` jsonb,
   `inputs` text[], `error`) and `parcel_check_sites` (one row per resulting site: the same columns as `sites`,
   including `detail` and `geom`). Not the `sites` table: its writer deletes by powiat. Parcel ids and geometry
   only; no owner data, no notes (brief 9.6). A member sees only their own checks; an admin sees all (owner, 25.10.2026).
5. **API.** `POST /api/parcels/resolve` (inputs → parcel id, outline, gmina, obręb, registered area, within the
   seconds; synchronous, no job; powers the "Czy to ta działka?" screen and the map click). `POST /api/checks` (body: `parcels: string[]` or `point: {x,y}`; max 20 ids; 422 on malformed ids),
   `GET /api/checks/{id}` (status, steps, sites), `GET /api/checks/{id}/sites/{n}` (same shape as
   `SiteDetail`), `GET /api/checks` (my recent). A map click calls `POST` with a point; ULDK is reached only from
   the worker, never from the browser.
6. **Web.** `/sprawdz-dzialke`: textarea (ids separated by space, comma or newline) and "Wskaż na mapie", recent
   checks list. `/sprawdz-dzialke/:checkId`: progress, then the result cards. The site card body is extracted from
   `SiteCardPage` into a shared component so both routes render the same thing. The card says "Sprawdzenie
   jednej działki, poza wyszukiwaniem" and shows the layer ages. All text Polish, `12,5 ha`, `dd.mm.rrrr`.
7. **Honesty rules.**
   - A layer that failed or was skipped is `missing`, and an inactive hard filter is listed as "nie sprawdzono"
     (R13). A check never reports "no flood" because the flood download failed.
   - A parcel outside the AOI is scored and labelled "poza obszarem zainteresowania" (decision 1 below).
   - Zoning "unknown" stays "unknown", not "bad" (brief 3).
   - The card carries the manual next steps (KW, MPZP query to the gmina, DSO query), as for any site.

### Architecture addendum (24.10.2026)

Settled after reading the worker, `search_powiat` and the site card; it refines the Design above.

1. **A dedicated check worker.** The existing worker runs one job at a time and a powiat search takes 1 to 3 hours, so
   a check would wait behind it. Run `dclh worker --kinds search,discover,plan_searches` (existing service) and
   `dclh worker --kinds check_parcel --interval 2` (new `check-worker` service with a `mem_limit`). `claim_next` and
   `work` take the kinds. **`fail_interrupted` must be scoped to the worker's own kinds:** today it marks every
   `running` job failed at start-up, so restarting one worker would kill the other's live job.
2. **Progress needs commits.** `jobs.execute` runs the handler in one transaction, so step progress would only appear
   at the end. The `check_parcel` handler calls `session.commit()` after every step; the page polls every 2 s.
3. **Layer loading, one implementation.** `search_powiat` splits into `load_static_layers` (grid, gas, runways,
   industrial, residential clusters, GDOŚ, DSO/PSE capacity, heat, PSI, cities; cached per process, keyed by snapshot
   hashes) and `load_area_layers(bbox, teryt, on_step)` (flood, mining, BDOT10k, RU). A search uses the whole powiat as
   the bbox; a check uses the parcel buffered by `check_buffer_m(cfg)`, the largest distance any criterion looks at.
   BDOT10k is an 18.6 MB zip per powiat and took 2.5 to 4.4 s cold in the spike (STATUS, 24.10.2026), so a small
   in-process cache of the parsed frames is enough; no derived per-powiat file.
4. **The sheet is made on the server.** Each step returns a finding string and a simplified geometry in local metres
   (EPSG:2180 minus the parcel centroid, clipped, about 500 KB cap per check). The browser draws SVG paths directly.
5. **The input parser stays in Python.** The web calls `POST /api/parcels/resolve`; no TypeScript copy of the regexes.
6. **Contract first.** Step 5 ships typed schemas and JSON fixtures of real output (`tests/fixtures/check/`), so the
   web steps can start before the backend is finished.
7. **Retry a layer = run the check again.** Successful answers sit in the 40-day response cache, so a re-run repeats
   only what failed.

Decisions (owner, 24.10.2026): a dedicated check worker; the Geoportal orthophoto comes later as its own step (the
first version draws the sheet on a plain background); checks are kept indefinitely.

**Revised sequence** (supersedes the numbering of the steps below; each row is one PR):

| # | Step | Needs |
|---|---|---|
| 0 | **[x]** Docs: this addendum | none |
| 1 | **[x] done 24.10.2026.** Run `dclh check-spike` on the VPS; numbers in STATUS; ULDK by-id fixtures. Result: warm 8 to 12 s, cold about 1 min, assumption C holds, name search unusable, static-layer memory still to measure in step 3 | 0 |
| 2 | **[x]** Worker kinds, scoped `fail_interrupted`, `check-worker` service (#102) | 0 |
| 3 | **[x]** Layer-loading refactor, no behaviour change (#104; 540 of 540 sites of powiat 0213 identical) | 1 |
| 4 | **[x]** `parcel_check`, `dclh check`, verdict, findings and sheet geometry (#104; same scores as the search on three real parcels) | 3 |
| 5 | **[x]** Migration `0010`, job, progress, estimates, API (#104; no JSON contract fixtures: the web tests carry typed ones) | 2, 4 |
| 6 | **[x]** Web foundations: fonts, tokens, `Protokol` and `Ruler` (#103) | 0 |
| 7 | **[x]** Web: the `Sheet` SVG component (#105) | 6 |
| 8 | **[x]** Web: input, confirmation, recent list, map click (#105) | 6, API contract |
| 9 | **[x]** Web: progress, result, several parcels, partial failure, a11y, Playwright smoke of the page (#105) | 5, 7, 8 |
| 10 | **[x]** "Sprawdź ponownie" and "Sprawdź tę działkę" on the site card, history list (#105). **Left:** "Dodaj do projektów" (needs the kanban). The map-popup action is done (25.10.2026) | 9 |
| 11 | **[x]** Orthophoto: the API fetches the Geoportal WMS for the sheet's box (free of charge, cached, retried: one answer in four is an empty 404), the sheet has a toggle "Ortofotomapa", off by default | 9 |

Backend (1 to 5) and web (6 to 8) can run in parallel. The UI/UX audit section above (its step 1 changes the site card
header, its step 5 adds a map block to the card) overlaps step 6 and step 7: do step 6 first or rebase.

### UI and UX design

**Why this needs its own design.** The app today is the standard kit: cool grey, steel-blue accent, round score
badge, a stack of identical bordered cards. Sprawdź działkę is the screen where someone holds a broker's message and
a decision to make, so it gets a point of view instead of the default.

**The person and the moment.** A partner gets "I have a plot for you, id 141906_2.0001.141/9" in a chat, often on a
phone. They want, in this order: (1) is this the plot I think it is, (2) should I spend time on it, (3) why, (4) what
do I do next. Waiting up to two minutes is acceptable only if the wait shows real progress and teaches them
something.

**Design idea: the check is a survey drawing that fills in as the work is done.** Cadastral and utility maps are
this domain's own visual language: thin ink outlines, hatch patterns for zones, a scale bar, a north arrow, and a
title block in the corner. One big drawing, centred on the parcel, is the memorable element. Everything around it
stays quiet. The loader *is* that drawing: each finished step lays its layer onto the sheet and writes its finding
into the ledger beside it, so the wait is the investigation happening in front of the user.

**Flow (three screens, one URL each)**

1. `/sprawdz-dzialke` **Wskaż działkę.** One field that takes what people really have: a TERYT id
   (`306201_1.0002.1573`), "obręb + numer", coordinates, a Google Maps link, or several of these pasted at once. A map
   beside it takes a click. Both lead to the same next step.
2. **Czy to ta działka?** (a confirmation, before any expensive work). A fast lookup (seconds) draws the outline on
   the orthophoto with gmina, obręb and registered area. Wrong id or wrong click costs two seconds, not two minutes.
   Only then "Sprawdź" starts the job.
3. `/sprawdz-dzialke/:checkId` **Wynik**, which first shows the progress state and then becomes the result in place,
   so the URL never changes under the user and can be shared with a partner.

**Wireframes (desktop; mobile stacks the columns in the same order)**

Step 1, input:
```
 Sprawdź działkę
 ┌──────────────────────────────────────────────┐   ┌───────────────────────────┐
 │ Wklej numer działki, współrzędne lub link     │   │                           │
 │ z Map Google. Możesz wkleić kilka naraz.      │   │   map (click to pick)     │
 │                                               │   │                           │
 └──────────────────────────────────────────────┘   └───────────────────────────┘
  Rozpoznano: [306201_1.0002.1573  identyfikator]  [52,13 N 20,80 E  współrzędne]
  ✕ „141/9": brak obrębu. Dopisz obręb albo wklej pełny identyfikator.
                                           [ Sprawdź działki ]
  Ostatnie sprawdzenia
  141/9 Jawczyce      24.10.2026   odpada: strefa zalewowa
  ...
```
Step 3, running (the drawing fills in):
```
 ┌─ sheet ─────────────────────────────────────┐  Sprawdzam działkę 1573, obręb 0002
 │      N↑                 ┄┄┄┄ 110 kV (laid)   │  ████████░░░░  5 z 9 · ok. 1 min 10 s
 │   ░░░░ flood hatch (laid)  ┌────┐           │  ✓ Linia 110 kV: 1,4 km
 │                            │parc│           │  ✓ Strefa zalewowa: brak
 │   ▒▒▒ forest (waiting…)    └────┘           │  ⟳ Budynki mieszkalne (BDOT10k)
 │ ─────── 0   250   500 m                     │  · Plany miejscowe
 └─ 1573 · Jawczyce · 12,5 ha · 24.10.2026 ────┘  Możesz wyjść z tej strony. Wynik zapisze się
                                                  na liście „Ostatnie sprawdzenia".
```
Step 3, result:
```
 Odpada: 62% działki leży w strefie zalewowej 1%.          (verdict, one sentence, the reason first)
 ┌ sheet (large, layer toggles) ──────────┐  Wynik 38 ├──────●────┼──────────┤
 │                                        │             0   40    70       100
 │                                        │  do 61 pkt po wyjaśnieniu danych (hatched part of the ruler)
 └ title block: id · gmina · ha · MW · date┘  Nie wiemy: plan miejscowy, grunty rolne klasy I–II
                                              Następne kroki (checklist)
 Protokół sprawdzenia (full width, below): one row per criterion, finding + source + mark
```

**What makes it not the standard kit (each one encodes information)**
- *The sheet.* Hatches, not colour fills: flood = wave lines, forest = stipple, protected nature = cross-hatch,
  housing = small squares, 110 kV = dashed ink line with its voltage written on it, nodes 220/400 kV = solid.
  Colour-blind safe by construction, and it prints well for the PDF one-pager later.
- *The title block* in the sheet's corner (parcel id, gmina, obręb, area, estimated MW, check date, who asked) is
  the card's header. It replaces the "Lokalizacja: 12,5 ha" heading and the round badge.
- *The ruler instead of a round badge.* The score sits on a 0–100 ruler with ticks at the 40 and 70 thresholds. The
  solid part runs to the score, the hatched part to the "after the data is clarified" potential. Current and
  potential are the two numbers the user needs; the ruler shows both at a glance.
- *The verdict is a sentence, not a colour.* Written first, the deciding reason leading. Three outcomes, derived
  from existing logic only (no new thresholds): "Odpada: …" when a hard filter fires; "Wymaga wyjaśnień: …" when no
  filter fires but completeness is low or the grid is proxy-only; "Warto sprawdzać dalej: …" otherwise. State is
  carried by words and a shape (✕, ?, ✓) as well as colour.
- *The Protokół instead of category cards.* A ruled table like an inspection record: criterion, finding in plain
  Polish, mark, source and date in a quieter second line. Marks: ✓ sprawdzone, ≈ szacunek, ? brak danych (the brief's
  ✓ / ~ / ?). Rows with no data are grouped under "Nie wiemy" at the top, not hidden at the bottom.
- *One boldness budget.* The sheet gets the character. Buttons, inputs and tables stay on the existing shadcn
  components and tokens. No gradients, no all-caps labels, no numbered steps (the flow is a flow, but the user
  never needs to count it), no cards of equal weight.

**Type and colour.** Keep IBM Plex Sans for the UI and tabular numbers (already in the app). Add *IBM Plex Sans
Condensed* for the sheet's annotations, which is close to technical drafting lettering. The verdict sentence is
plain IBM Plex Sans (owner, 24.10.2026: the serif looked too formal). Both faces are in `@fontsource` (no new
service). Tokens: reuse `--ok/--warn/--bad` and `--accent`; add `--ink` (sheet lines, = foreground), `--paper`
(sheet background, = surface, slightly lifted from the page), `--layer-flood`, `--layer-forest`, `--layer-nature`,
`--layer-housing`, `--layer-grid`, each defined for light and dark. Contrast pairs checked for AA in both themes,
and hatches stay legible at 1× and 2× zoom.

**Waiting well (the loader)**
- Real progress only: the bar is steps done over steps total, never a fake animation. The estimate comes from the
  history table (decision 4) and says *why* when slow ("pierwsze sprawdzenie w tym powiecie pobiera dane o
  budynkach"). The first useful number appears within 2 s; before then the page says "Sprawdzam…" with no figure.
- Each step, when it ends, adds its layer to the sheet and its finding to the ledger. This needs the pipeline to
  return, per step, a short finding string and a simplified geometry clipped to the sheet (cap about 500 KB per
  check; if over the cap the layer is listed but not drawn).
- The browser tab title carries the state ("(5/9) Sprawdzam…", then "Gotowe: …") so people can switch tabs. The
  job continues if they leave. No push or email in this scope.
- Failure is visible and local: a failed step shows ✕ in the ledger with the reason and a "Spróbuj tę warstwę
  jeszcze raz" action; the check still completes with that layer under "Nie wiemy".

**Several parcels.** One card per parcel (decision 2). The result page becomes a compact comparison list while they
run: one row per parcel (id, gmina, ha, MW, verdict, ruler) with its own mini progress; a finished row opens its
full result immediately. Rows sort by completion, then can sort by score. Duplicates collapse with a note. More than
20 ids: the form says how many were kept and why.

**Map click.** Hover does nothing (a lookup per hover would hammer ULDK). Click drops a pin, resolves the parcel,
outlines it and offers "Sprawdź tę działkę". The same "Sprawdź tę działkę" action is added to map popups and the
site card, so an existing site can be re-checked with fresh live layers.

**Accessibility and input quality**
- Everything the sheet shows is also in the ledger as text, so the sheet is never the only carrier of information.
- Progress is `role="progressbar"` with `aria-valuetext` ("5 z 9 kroków, ok. 1 min 10 s"); step changes go to one
  polite live region, not once per second. After submit, focus moves to the progress heading; after completion, to
  the verdict.
- Input errors are inline, tied to the field with `aria-describedby`, name the exact token and say how to fix it. A
  focusable summary appears when several tokens fail. Validation runs on paste and blur, not per keystroke.
- Touch targets 44 px, the textarea works with mobile paste, the map is optional on phones (the id path is
  primary), layers toggles are buttons not a drag. `prefers-reduced-motion`: layers appear without animation.
- Polish formatting through `format.ts`; dates `dd.mm.rrrr`; ids selectable and with a "Kopiuj" button.

**Copy (Polish, sentence case, one name per action)**
Actions: "Sprawdź", "Sprawdź ponownie", "Kopiuj link", "Dodaj do projektów". Errors say what happened and what to do:
"Nie znaleziono działki 141/9. Dopisz obręb albo wklej pełny identyfikator, np. 306201_1.0002.1573." "Serwer
GUGiK nie odpowiedział. Spróbuj za chwilę." "Sprawdzenie przerwane przez restart serwera. Uruchom je ponownie."
Empty list: "Jeszcze nic nie sprawdzano. Wklej numer działki od pośrednika."

**Look-and-feel check before merging web code.** Screenshots (Playwright) at 390, 768 and 1440 px in light and
dark, for: empty, recognised input, invalid input, confirm, running (cold and warm), done (odpada / wymaga wyjaśnień /
warto), partial failure, multi-parcel, ULDK error. Reviewed against the list under "What makes it not the standard
kit" and the owner's reaction; `axe` run on each state.

### Steps (one PR each, stacked in this order)

1. **Spike and measurement (no feature code).** `dclh check-spike <id>`: ULDK by id, then time each area layer
   for one parcel in Reguły (Pruszków, golden set) and one far from the existing powiats. Record the seconds,
   peak memory and cold/warm difference in STATUS.md; confirm assumptions B and C; save the ULDK `GetParcelById`
   answers as fixtures. *Done when* the numbers seed the loader's default estimates and say what "warm" costs.
2. **ULDK by id, by point and by "obręb + numer"** (name search unverified: the spike checks `GetParcelByIdOrNr`) (`parse_by_id`, `fetch_by_id`/`by_xy` through `PoliteClient`) with tests on the live fixtures:
   ok, not found, malformed id, multi-record, ULDK error text, geometry in EPSG:2180.
3. **Refactor `search_powiat` into static + area layers** with no behaviour change. *Done when* the existing
   search tests pass unchanged and a powiat search produces the same sites as before on the fixture.
4. **`check_parcels` + `dclh check <ids>` CLI.** Prints the score breakdown. *Done when* the consistency test
   passes: checking the parcels of a site already in `sites` gives the same score and features as the search did.
5. **Migration `0010`, job `check_parcel`, step tracking and estimate, API.** Tests: 401 without login, 422 on bad input, the 20-id cap,
   a failing source gives `missing` and an "nie sprawdzono" line, DB tests under `*_test` only.
6a. **[x] Design prototype, approved 24.10.2026** (`docs/design/sprawdz-dzialke-prototype.html`, static HTML, example data). Owner verdicts: the ruler reads faster than the round badge (keep); the serif verdict is too formal (use Plex Sans); the Protokół replaces the cards on the existing site card page too (shared component). Original brief: The sheet, ruler, Protokół and loader in light and
   dark at three widths, for the owner to react to *before* the React code. *Done when* the owner approves or redirects.
6b. **Web.** Page, polling, loader with progress bar and estimated time, shared card component, empty/loading/error states, map click. Vitest for parsing the
   id list and for each state; one Playwright smoke test (paste a golden id, see a card).
7. **Polish.** "Sprawdź ponownie", "Dodaj do projektów" (arrives with the Moje projekty kanban, so only a stub link
   until then), check history.

### Test cases that matter (beyond the happy path)
Malformed and duplicated ids, an id that does not exist, ids from different powiats in one request, two
adjacent parcels (two cards), a parcel under 1 ha, a parcel over 80 ha (split suggestion), a parcel straddling a powiat
border, a parcel outside the AOI (labelled, not refused), outside Poland (ULDK error), ULDK or one area source down (partial result, not a
failed check), the worker restarting mid-check (`fail_interrupted` marks it failed, the page shows it), two users
checking the same parcel at once, and a parcel in a powiat with no saved snapshots.

### Risks
| Risk | Mitigation |
|---|---|
| Cold powiat takes minutes (BDOT10k, RU) and the 30 s promise breaks | Measure in step 1; loader with estimated time; promise 30 s only for warm checks |
| Memory: static layers held in a second worker process on a 3.9 GB VPS (about 1.5 GB free) | Build lazily, drop after idle, measure peak in step 1; the worker already runs one job at a time |
| ULDK blocks non-Polish IPs and rate-limits | Runs on the VPS only; `PoliteClient` rate limit; tests use fixtures |
| A check and a nightly search disagree on the same land | The consistency test in step 4 |
| Scoring a small or off-grid parcel looks like a recommendation | Hard-filter reasons shown first; the "poza wyszukiwaniem" and "poza obszarem" labels; no rank, only a score and its explanation |

### Decisions (owner, 24.10.2026)
1. A parcel outside the AOI is scored and labelled "poza obszarem zainteresowania".
2. Adjacent ids are **not** merged: one card per parcel for now. Step 1 of "Design" therefore drops the clustering
   of inputs; `expansion_ha` still counts neighbouring parcels. Combining parcels is a later option.
3. "Check only on demand" (interpreted): a check runs only when a user asks. No automatic re-check or refresh, and
   no expiry job; a result is re-run by pressing "Sprawdź ponownie". The card always shows the check date and
   layer ages. Old checks are kept indefinitely (owner, 24.10.2026).
4. BDOT10k housing stays, with no OSM fallback. A cold powiat is slow, so the page must show a loader with an
   estimated time instead of shortening the check (below).

### Loader and estimated time
- The job writes `steps` as it goes: `[{key, label_pl, status: waiting|running|done|failed|skipped, started_at,
  seconds}]`, in layer order (ULDK, EGiB neighbours, flood, mining, RU, BDOT10k housing and forest, KIMPZP, KIUG,
  scoring). The page polls every 2 s and shows a progress bar (done steps over all), the running step's Polish
  label ("Pobieranie budynków mieszkalnych (BDOT10k)…") and a step list with ticks.
- Estimate: a table `check_step_stats` (`step_key`, `warm`, `seconds`, `at`) filled by every check. The estimate
  is the median of the last 10 runs of each step, **cold** when the powiat's BDOT10k/RU answers are not in the
  response cache and **warm** otherwise, summed over the steps still to do. Before any history exists, the step 1
  spike numbers are the defaults. The page shows "Szacowany czas: ok. 2 min (pierwsze sprawdzenie w tym powiecie)"
  or "ok. 25 s", counts down, and says "trwa dłużej niż zwykle" when it overruns instead of showing 100% early.
- The user can leave the page: the job continues and the check shows in the recent list ("w trakcie").
- Tests: estimate from history, default without history, cold vs warm, a failed or skipped step counts as done
  for progress, and the overrun message.

**Done when:** pasting the golden-set parcel of Data4 Jawczyce or Reguły returns a card with all layers and their
confidence in under 30 s (warm), the card equals the search result for the same land, and a layer failure shows as
"nie sprawdzono".

## UX improvements from the 23.10.2026 audit

Source: a walkthrough of the live site (desktop and 390 px). Five steps, one PR each, in this order. Every step follows
the repo rules: UI text in Polish, tests with the change, `docs/STATUS.md` updated, `api/openapi.json` and
`web/src/api/schema.d.ts` regenerated when the API changes.

Corrections to the audit after reading the code: the layers panel already starts collapsed on a phone (it looked open only
because the window was resized after load), and clicking a candidate on the map already selects its list row
(`onSiteClick`, `scrollIntoView`). What is missing is hover highlight and the list following the map.

### Step 1: say where a site is (small, API + web)

**Problem.** List rows and the card say only "21 ha · 126,1 MW". `parcel_ids` is in `SiteDetail` but never shown.

**Work**
1. API: add `gmina`, `powiat`, `voivodeship` (names, nullable) to `SiteSummary`. Resolve with the same join the coverage
   endpoint uses (`admin_units`, `ST_Covers(a.geom, ST_PointOnSurface(s.geom))`).
   *Decide first:* join at query time for the 50-row page (needs a GiST index on `admin_units.geom`; check with
   `EXPLAIN`) or store the three names in `sites` at scoring time (migration + backfill, cheaper reads). Prefer the join
   if a page stays under about 50 ms.
2. API: optional `powiat` and `voivodeship` filters on `GET /api/sites` (TERYT codes).
3. Web: one muted line under the headline in `SiteRow` ("gm. X, pow. Y"); the same plus województwo in the card header.
4. Web: powiat/województwo select in `SiteFilterBar`, kept in the URL like the other filters (`lib/sites.ts`).
5. Web, card: a map block with the site polygon (`detail.geometry` is already WGS84 GeoJSON), a switch to the Geoportal
   orthophoto (the plan already names it for the card), and the plot IDs with a copy button and a Geoportal link.

**Tests.** API: names resolve for a fixture site and are null outside any unit; filter returns only that powiat.
Web: row shows the place line; filter writes and reads the URL; card renders plot IDs.
**Done when:** the top of the list shows places, and filtering by powiat narrows the list and the URL is shareable.
**Risk:** polygons straddling a border; use the point-on-surface, as coverage does, and say "główna gmina" only if the
team asks.

### Step 2: connect the map and the list (small to medium, web, one API param)

**Work**
1. List follows the map: a "Szukaj w tym obszarze" toggle that adds `bbox` (west,south,east,north, EPSG:4326) to
   `GET /api/sites`; the count line reads "w widoku: N z 3400". Off by default, so today's behaviour stays.
2. Hover on a row highlights its pin (a feature-state or a second highlight layer) and the reverse.
3. Layers panel: remember open/closed in `localStorage` (wrapped in try/catch), group "Sieć" (110/220/400 kV, stations)
   under one switch so the blue dots do not bury the candidates; keep the panel open only on first visit.
4. Show the weakest factor on each row ("najsłabsze: węzeł 220/400 kV 28,7 km"), from the lowest `points/max_points`
   item in the detail. Needs the summary to carry it (add `weakest_label_pl`), or a second request only for visible rows;
   prefer the summary field.
5. More filters: grid badge (Opublikowana moc / Bliskość sieci), "Duży kampus", "Do podziału".

**Tests.** API: bbox filter and total. Web: toggle changes the query key; hover sets the highlight; panel state restores.
**Done when:** panning with the toggle on changes the list, and a user can find "the best in this powiat view" without scrolling 3400 rows.
**Risk:** bbox on a keyset cursor: the cursor must be reset when the bbox changes (same as filters today).

### Step 3: honest navigation and a Kolejka limited to the AOI (small)

**Work**
1. Placeholders: a `soon` flag in `nav.ts`; those items show a small "wkrótce" tag and a muted style, the bell loses its
   dead-end look the same way. Routes stay, so deep links keep working. `PlaceholderPage` keeps its scope list.
2. Kolejka: add `in_aoi` to `PowiatItem` (powiat geometry intersects the AOI polygon). *Check first* whether
   `plan_searches` already skips powiats outside the AOI; if not, that is a bug in the nightly plan (it searches
   lubelskie), so fix it there and cover it with a test before touching the UI.
3. Kolejka UI: hide powiats outside the AOI by default with a "pokaż poza obszarem" switch; replace the two lists
   (Priorytetowa 5, Następne 4) with one list, each row showing its state (sprawdzony / następny o 01:00 / poza obszarem);
   show "Niezapisane zmiany" next to Zapisz when staged changes exist.
4. Page titles: set `document.title` per route ("Kolejka · DC Land Hunter"), including the 404.

**Tests.** API: `in_aoi` for a west and an east powiat. Web: outside-AOI rows are hidden and revealed; titles change.
**Done when:** Kolejka shows only the AOI by default and the nightly plan matches what the page claims.
**Risk:** the AOI is owner-editable (brief 2.1), so compute `in_aoi` from the stored AOI, never from a hard-coded list.

### Step 4: make the card actionable (medium, API + web, migration)

**Work**
1. Data model (migration `0009`): `watches(user_id, site_id, created_at)` and `project_cards(site_id, stage, owner_note,
   updated_at, updated_by)` with the brief-8 stages. Notes are personal data: RODO notice and full delete (Phase 4).
   This is the table Step 5's kanban reads, so settle the stage list here.
2. API: `PUT/DELETE /api/sites/{id}/watch`, `PUT /api/sites/{id}/project` (stage), both idempotent; the list and detail
   carry `watched` and `stage`.
3. Card: "Obserwuj" and "Dodaj do projektu" buttons, a stage select once added.
4. Card: "Do sprawdzenia" block at the top, built from every `confidence = missing` item and each with a static
   "who to ask and how" line (gmina for MPZP, operator for grid, starostwo for soil classes, UKE). Lives in one config
   file keyed by score-item key; the "po wyjaśnieniu do N pkt" figure is split per item so the list is ordered by points
   to gain.
5. Card: connection-cost calculator from the brief (fee 1 PLN/kW max 100k; advance 60 PLN/kW max 6 mln; security
   30 PLN/kW up to 100 MW), figures from config, MW pre-filled from the estimate and editable, label "wymaga weryfikacji
   prawnej". Pure function in `lib/`, unit tested with the 60 MW example (about 5,4 mln PLN frozen).
6. List: "Obserwowane" filter and a small marker on watched rows.

**Tests.** API: watch/unwatch idempotent, per-user; stage change recorded. Web: buttons toggle; checklist ordering;
calculator numbers incl. caps.
**Done when:** from a card a user can watch it, put it in a stage and see what to phone about and what 60 MW costs.
**Risk:** the calculator figures are legal interpretations (R8): config-driven and labelled, never hard-coded.

### Step 5: Sprawdź działkę, Moje projekty, Eksport (large, Phase 4; split into three PRs)

**5a Sprawdź działkę.** *Done (#102 to #117, see the "Sprawdź działkę" plan above and STATUS; only "Dodaj do projektów" waits for 5b).* Input: TERYT parcel IDs (one or several) or a click on the map. Backend: ULDK lookup, then the
shared scoring code from `dclh_pipeline` on the fly (one implementation, per the key decisions) against cached layers;
return the same `SiteDetail` shape so the card page renders it. Target under 30 s, shown with a progress state; a failed
source is shown as "nie sprawdzono" and not as a pass. Needs the `uldk` source (verified) and the cached layers from Phase 1.
*Test:* fixture parcel scored equal to the batch result for the same parcel.

**5b Moje projekty.** Kanban over `project_cards` with the brief stages, drag and drop (use a standard library such as
dnd-kit, plus a "Przenieś do…" menu for keyboard and phone), column counts and hectares, notes and history. *Test:*
move persists, history records who and when.

**5c Eksport.** XLSX of the current list view (same filters as the URL) and a one-page PDF per site (map, score,
key facts, next steps, sources; WeasyPrint). Needs the map image rendered server side; decide static tiles vs a drawn
polygon on a plain background before starting. *Test:* the XLSX row count equals the list total; the PDF renders on a fixture.

**Dependencies.** Steps 1 to 3 are independent and can run in parallel in separate branches (different files, except
`lib/sites.ts` and `SiteList.tsx` shared by 1 and 2, so do those two in order). Step 4 comes after 1 (card header)
and gives 5b its table. 5a can start any time after 1.

**Release checks for every step:** `uv run ruff check . && uv run ruff format --check . && uv run mypy`, `uv run pytest`,
`cd web && pnpm lint && pnpm typecheck && pnpm test`, then a check on the live site after the deploy.

## Phase 6: Hardening and deploy

Tasks: Polish VPS, Caddy HTTPS, nightly `pg_dump` to off-site storage (30 days) plus a restore test, RUNBOOK, performance (first paint under 2 s, filter under 300 ms, Lighthouse ≥ 85), axe a11y, final golden-set and manual-review report.

Acceptance: deployed, restore tested, all checks green, no blockers in STATUS.md.

## Risks

| ID | Risk | Impact | Mitigation |
|---|---|---|---|
| R1 | **Source access.** The build environment (Claude Code cloud) cannot reach any Polish public service: its egress policy blocks them. Many of them also block non-Polish IPs. | Phase 0 discovery and all live connector work need a Polish machine. | `dclh discover` is one command that writes a report to commit. Connector tests use recorded fixtures. Live smoke tests run from the Polish VPS. Option: allow the hosts in the cloud environment's network settings (geo-blocking still applies). |
| R2 | EGiB aggregate WFS has gaps (some powiats not federated), limits on features per request, and slow responses. | Missing parcels mean missing sites. | Fetch inside pre-filtered zones only, with bbox tiling, retries and cache. ULDK for single lookups. Report coverage per powiat in the data-quality report. |
| R3 | Rejestr Urbanistyczny is incomplete until 30.11.2026, and APP GML zone codes vary. | Zoning shows as unknown for many sites. | Missing plan means "unknown", not "bad". KIMPZP fallback. Monitor RU for `ZONING_NEW` events. |
| R4 | DSO capacity maps are interactive and may change format without notice. | Phase 3 connectors break. | Snapshot plus hash, graceful degradation, and Playwright or manual CSV fallback. Weekly live smoke test alerts. |
| R5 | GPZ name matching between OSM and DSO lists falls below 70%. | Published capacity isn't used. | Manual mapping table, match score in the UI, and a documented shortfall. |
| R6 | OSM voltage tags are incomplete. | Substations get misclassified. | `UNKNOWN_VOLTAGE` is kept at low confidence and never dropped. Cross-check against DSO GPZ lists. |
| R7 | **The VPS has 1.9 GB RAM** (the earlier 4 vCPU / 16 GB assumption was wrong; the OSM parse was already killed once). EGiB at 1 req/s and 1000 features per page may also be the bottleneck. | A full AOI run may not fit in memory or in a week. | Run per powiat; measure requests, time and memory in Phase 1.5; funnel order (pre-filter before parcels); incremental refresh; upsize the VPS or run heavy jobs elsewhere if the measurements say so. |
| R13 | `ru`, `isok` (flood), `bdot10k` (housing) and all DSO/PSE feeds are not verified (`docs/SOURCES.md`). Flood and housing are hard exclusions. | A dead source leaves hard filters inactive. | Verify each from Poland before relying on it; fallbacks: flood from KZGW/ISOK WMS or manual layer, housing from OSM buildings. An inactive hard filter is shown on every site as "nie sprawdzono". |
| R14 | Grid is 45% of the score but built on the thinnest data. | Ranking looks precise and is not. | Show confidence on every site; measure OSM voltage coverage in Phase 1.5; do not tune weights until live grid data exists. |
| R15 | Golden set is weak: unverified coordinates, one site with no source, one (Bełchatów, 500 MW) out of scope. | Cannot tell whether the ranking is good. | Reclassify Bełchatów as "reference only"; add negative controls (flood, forest, under 10 ha) and a recall check on verified sites. |
| R16 | Owner count may need personal data from the register. | RODO. | Count only; ask the owner before reading or storing anything else. |
| R17 | **VPS drift.** The VPS checkout was edited by hand (OSM memory/voltage work found there) and absolute snapshot paths differed between host and Docker. | Lost or unreviewed changes; a pipeline that works in one place and fails in the other. | Deploy only from `main` with `scripts/deploy.sh` (refuses dirty tree or other branch); manifest paths relative to the data folder; RUNBOOK rule "no edits on the VPS". |
| R8 | Connection-fee figures and the conditions-transfer note are legal interpretations. | Misleading numbers. | Configurable values, visible "wymaga weryfikacji prawnej" label, no legal advice. |
| R9 | Terms and robots rules for KOWR and other HTML sources. | Scraping isn't allowed. | Check the terms before Phase 5. Manual CSV import is always available. Ask the owner before automating anything marked manual. |
| R10 | AOI split topology: the Vistula centreline has gaps, braids and reservoirs. | Wrong in/out decisions near the river. | Longest-chain main stem, snapping, explicit test cities, and owner-editable AOI in Settings. |
| R11 | **The GitHub repo is public.** | Code, docs and the brief are visible to anyone. | No secrets, contact emails or personal data in the repo (`.env` is gitignored). The owner can decide whether to make the repo private. |
| R12 | Golden-set coordinates are approximate (press releases). | False alarms in the sanity check. | Verify on Geoportal and treat as a sanity check, not ground truth. |

**State after 25.10.2026.** Steps 0 to 10 are deployed (#102 to #107). Follow-ups found while building:
- the sheet is saved per parcel, so it appears when a parcel finishes, not layer by layer;
- a check that is queued while a nightly search runs can wait for host memory (the OSM parse needs 800 MB free); it waits
  up to 3 minutes and then says so;
- the general worker and the scheduler were not restarted after the last two fixes (a nightly search was running); they pick up
  the new code at their next restart, which changes nothing for the search;
- not browser-checked by the author: the pages were tested with jsdom, one Playwright smoke test and an accessibility scan.

### Follow-up (26.10.2026): road access, and what cannot be fetched

The check card listed six things to check by hand. One is now measured: the distance to the nearest public road from the
BDOT10k zip that is already downloaded (`dist_public_road_m`, profiles only, drawn on the sheet as "Drogi publiczne").
The rest were looked for and are not available (SOURCES.md, "Looked for and not available"). **Reminder: after
30.11.2026, re-run the checks and searches whose zoning says "Brak planu miejscowego w rejestrze"**, because the register
is expected to be complete by then.

### Next round (25.10.2026): PSE planned stations, map popups, orthophoto

Owner's order: (1) the PSE planned-stations loader, (2) a look at the nightly search of powiat 3021, (3) "Sprawdź tę
działkę" in map popups, (4) the orthophoto background on the sheet. Each is its own PR, merged and deployed in turn.

1. **PSE planned stations (`pse_avail`).** PSE's monthly PDF lists new stations "dedicated to new customers" (section
   5, first table: symbol, name, MW, 14 rows on 30.09.2026) and a second table of stations for network reliability
   and generation. Only the first table is read: those are the load stations the brief means. The PDF gives a region,
   not coordinates ("stacja w rejonie Poznania"), so a committed table `data/manual/pse_planned_station_coords.csv`
   (`symbol, lat, lon, basis`) places each station at the centre of the town it names, labelled `estimated`. A station
   without a row in that table is left out and logged (Warsaw stations REM and SWR have no named place; stations east
   of the Vistula cannot reach the area of interest). `dclh import-manual pse_avail <pdf>` stores the reduced CSV, as for
   the other PSE lists. Nothing is scored differently except `grid_planned_station` (bonus) leaving the "no data yet"
   set; sites already stored pick it up at their next scoring.
2. **Nightly 3021.** Read the 01:00 run's log and the job row; report. No code unless the failure is ours.
3. **Map popups.** Clicking an empty spot or a station or line on the main map opens a popup with a link "Sprawdź
   działkę w tym miejscu" to `/sprawdz-dzialke?q=<lat> <lon>`, which the page already resolves (ULDK by point). A click
   on a site polygon still picks the site (its card has the link already).
4. **Orthophoto.** `GET /api/checks/{id}/sites/{n}/orthophoto` fetches one JPEG from the Geoportal WMS
   (`mapy.geoportal.gov.pl/wss/service/PZGIK/ORTO/WMS/StandardResolution`, EPSG:2180, free of charge per its
   capabilities) for exactly the sheet's box, through the response cache, behind the same owner/admin rule as the
   site. The sheet gets a toggle "Ortofotomapa" (off by default, so nothing is downloaded until asked) and the credit
   "Źródło: Geoportal, GUGiK". The photo sits under a pale veil so the hatching stays readable.


### Investor profiles (25.10.2026)

Two verdict lenses, DC budowane and DC kontenerowe, over the existing site features (plan agreed with the owner: container works
first in Sprawdź działkę, existing data only). Steps, each its own PR: (1) engine and `config/profiles.yaml`, (2) Sprawdź działkę
backend and migration 0012, (3) profile cards in the result, (4) list switch, hide rejected, migration 0013 and `dclh reprofile`,
(5) site card and docs. Next, each needing data work: MPZP symbol and text rules (container bans, minima), OUZ and plan ogólny
zones, road access (OSM), closed areas (MON), fibre, acoustic calculator, bulk search of small plots for containers, profile
colours on the map.

### Small plots with 60 MW grid (26.10.2026)

Request from a partner (A. Kusz, 26.10.2026): "a report of plots up to 2 ha with 60 MW plus". The owner confirmed the
meaning: a **small plot where the grid can support at least 60 MW**. This is the "bulk search of small plots for
containers" from the profiles round. Today it cannot be answered: the `sites` table holds 23,509 sites from 21 powiats,
all of them 10 ha or more, because the search drops parcels under `search.min_parcel_ha` (1 ha) and clusters under
`target.ha_min` (10 ha). Also `estimated_mw` is area × 6 MW/ha, so 2 ha shows about 12 MW. For these plots the 60 MW
is a property of the grid nearby, not of the land.

**Assumptions (owner confirmed the 2 ha cap and the grid meaning, 26.10.2026):**
- Small plot: one parcel of `small.ha_min`–`small.ha_max` ha (0,5–2 ha). The owner confirmed 26.10.2026: at most
  2 ha. Single parcels only: one parcel usually means one owner, and adjacent small parcels would need a second
  clustering rule. A parcel that is part of a 10 ha+ site stays in that site only.
  Under about 0,5 ha a 60 MW container set plus its own 110/SN transformer bay does not fit.
- "Grid can support 60 MW" is a proxy built from data we have, labelled `estimated`, never a promise
  (brief section 3: no public 110 kV load headroom exists; DSO headroom is MV only). New config `small.grid60`:
  - **strong** ("Sieć 60 MW+: prawdopodobnie"): a GPZ 110/SN ≤ 1 km **and** at least two independent 110 kV lines
    ≤ 3 km (N-1), **or** a PSE 220/400 kV node ≤ 3 km;
  - **possible** ("Sieć 60 MW+: do sprawdzenia"): a GPZ 110/SN ≤ 2 km, or a 110 kV line ≤ 0,5 km;
  - anything else is not stored as a small site at all (this is what keeps the volume sane).
  The rule also uses the facts we already have: a closed PSE switchyard near the GPZ downgrades strong → possible.
- Small sites live in the same `sites` table with a new column `kind` (`standard` | `small`), so map, card, profiles,
  watches and export work unchanged. `estimated_mw` stays area × density (honest about the land); the list and card
  show the grid tier next to it.

**Steps (one PR each):**
1. **Engine.** `config/scoring.yaml` gets `small: {ha_min, ha_max, grid60: {...}}`; a pure function
   `grid60_tier(features, cfg)` from the existing grid facts; unit tests for each branch (missing grid facts → no tier,
   never "strong").
2. **Search.** `run_search` takes the parcels it already fetched and, in the same pass, keeps the single parcels of
   the small size range inside the tight grid seed (GPZ ≤ 2 km, line ≤ 0,5 km, node ≤ 3 km), scores them with
   `kind = small` (`small_site_config`: the small size range replaces the 10 ha minimum, no "below 60 MW" flag) and
   stores `grid60` in its column and in `detail`. The other hard filters apply. KIMPZP/KIUG sampling only for small
   sites with tier strong (cost: 1 request per point per second). Report gets its own funnel lines ("Małe działki
   …"). Migration 0014: `kind` and `grid60` columns plus an index; until step 3 the list API, the map tiles and the
   coverage view read `kind = 'standard'` only, so nothing changes on screen.
3. **API and list.** `GET /api/sites` gets `kind` (`standard` default, so nothing changes for the 10 ha list),
   `max_ha` and `grid60` (`strong` | `possible`). The filter bar gets "Typ: Duże (od 10 ha) / Małe (do 2 ha)" and, for
   small, "Sieć 60 MW+" (prawdopodobnie / do sprawdzenia). Row and card show the tier badge with the honest label
   "szacunek z odległości do sieci, nie potwierdzona moc".
4. **Backfill and report.** Re-run the search for the 21 powiats already done (the nightly queue picks them up in
   priority order), then export the small-plot list (CSV/one-pager, existing export) for the partner.

**Risks:** volume (thousands of farm parcels near lines; the tight seed and hard filters are the guard, measured on one
powiat before backfill); a 60 MW load on 0,5–2 ha needs ~30–120 MW/ha, which only dense liquid-cooled containers reach,
so the card says so; zoning for most small plots will be "unknown".

## Claude connector (MCP) (plan of 05.11.2026)

**Goal:** a person with an app account adds DC Land Hunter as a custom connector in Claude (claude.ai web, desktop or
phone, or Claude Code), logs in with their app login, and Claude can then search sites, read site cards, coverage and
pipeline stages, watch sites and queue a parcel check.

**Architecture:** a remote MCP server (official Python MCP SDK, `FastMCP`, Streamable HTTP, stateless) mounted inside
the existing `api` container. The same SDK's OAuth 2.1 authorization server module issues tokens. Clients, codes and
tokens live in Postgres. Login and consent use the app's own login: the SDK's `/authorize` sends the browser to a new
web page, `/polacz-claude`, where a logged-in user approves or denies. The tools call the existing router functions
in-process, so Claude sees exactly what the UI shows. No new container and no paid service.

**Tech stack:** `mcp` (PyPI, latest 1.x, exact version locked in `uv.lock`), FastAPI, SQLAlchemy, Alembic, React.

**Executor:** written for Sonnet 5.5. Each task is one PR, in order. Do not merge: the owner merges.

### Decisions (owner, 04–05.11.2026)

| Topic | Decision |
|---|---|
| Route | Option A: remote server with OAuth, so claude.ai, the phone app and Claude Code all work. It will be handed over to other users. |
| Pipeline data | Claude sees **stages only, never `owner_note`** (it may hold personal data; brief 9.6). |
| Writes | **Safe writes only:** watch or unwatch a site, and queue a parcel check. No pipeline edits, no priority list changes. |
| Access | **An admin enables each user** (`users.mcp_access`, `dclh user mcp-access`). Turning it off kills that user's tokens at once. |
| Registration | Dynamic Client Registration (RFC 7591), which claude.ai supports. CIMD is out of scope. |

Facts checked 05.11.2026 (re-check them at Task 4, they move fast):
- Claude's OAuth callback is `https://claude.ai/api/mcp/auth_callback`. Anthropic says it may move to
  `https://claude.com/api/mcp/auth_callback`, so allow both.
- Claude supports DCR, token expiry and refresh. Custom connectors need a Pro, Max, Team or Enterprise plan.
- MCP spec 2025-11-25 makes Protected Resource Metadata (RFC 9728) mandatory. A 401 must carry
  `WWW-Authenticate` with `resource_metadata`.
- Sources: [Anthropic: building custom connectors](https://support.claude.com/en/articles/11503834-building-custom-connectors-via-remote-mcp-servers),
  [connector authentication](https://claude.com/docs/connectors/building/authentication),
  [MCP authorization 2025-11-25](https://modelcontextprotocol.io/specification/2025-11-25/basic/authorization).

### Global constraints

- Every rule in `CLAUDE.md` applies. In particular: code and docs in English, every UI text in Polish, a PR per task,
  never merge, DB tests only against a `*_test` database, invoke the `karpathy-guidelines` skill before coding.
- **Never return `project_cards.owner_note`**, from any tool, in any field.
- Every tool result that carries grid information also carries `GRID_NOTE` (Task 1) and the `confidence` values
  the API already has. Claude must not be able to say "60 MW is available" from our data.
- Tokens, codes and request ids are stored as SHA-256 hashes only (as `sessions` does in `dclh_pipeline/auth.py`).
- Lifetimes: consent request 10 min, authorization code 5 min, access token 1 h, refresh token 30 days with rotation.
- Scopes: `dclh.read` (all read tools) and `dclh.write` (write tools). Both are offered by default.
- The server is stateless (`stateless_http=True`, `json_response=True`): no in-memory session or token state, so an
  `api` restart breaks nothing.
- The MCP and OAuth routes exist only when `DCLH_PUBLIC_URL` is set (for example `https://<domain>`, no trailing
  slash). Without it, the API behaves exactly as today.
- Tool names and descriptions in English (Claude reads them). Messages Claude passes on to a user are in Polish.

### Review focus

1. A user whose `mcp_access` was switched off still has a valid access token → the next call must get a 401 (test in Task 2).
2. Someone registers a client with a non-Claude redirect URI to phish a code → registration is rejected (Task 2).
3. A consent link opened twice, or after 10 minutes → a clear Polish message, no second code (Task 3).
4. `api` restarts between connect and the next call, or between two refreshes → everything keeps working, because
   the provider has no memory state (Task 2 builds a fresh provider between steps).
5. A planted `owner_note` must never appear in any tool output (Task 1 and Task 5 tests serialise every tool result
   and search for the note text).

### Task 1: MCP server with the read tools (not exposed yet)

**Files:**
- Modify: `api/pyproject.toml` (add `mcp`), `uv.lock`, `api/dclh_api/main.py`
- Create: `api/dclh_api/mcp/__init__.py`, `api/dclh_api/mcp/server.py`, `api/dclh_api/mcp/context.py`,
  `api/dclh_api/mcp/tools_read.py`
- Test: `tests/unit/test_mcp_tools.py` (no DB), `tests/unit/test_mcp_tools_db.py` (DB-gated, like the other `*_db.py`)

**Interfaces:**
- Produces: `build_mcp(public_url: str, provider: OAuthAuthorizationServerProvider | None) -> FastMCP` in `server.py`
  (Task 1 passes `None`, Task 4 passes the provider); `tool_user(session: Session) -> UserRow` in `context.py`
  (reads the SDK's `get_access_token()`, expects a `DclhAccessToken` with `user_id: int` from Task 2, raises
  `ToolError` otherwise); `GRID_NOTE: str`; `site_url(public_url: str, site_id: str) -> str`.

- [ ] **Step 1:** read the installed SDK source (`mcp/server/fastmcp/server.py`, `mcp/server/auth/`) and note the real
  names of `FastMCP`, `AuthSettings`, `ClientRegistrationOptions`, `RevocationOptions`, `get_access_token` and
  `OAuthAuthorizationServerProvider`. If a name in this plan differs, use the SDK's and say so in the PR.
- [ ] **Step 2: failing tests.** In `test_mcp_tools.py`, with `tool_user` and the router functions monkeypatched:
  `test_tools_listed` (the server lists exactly `search_sites`, `get_site`, `list_pipeline`, `list_powiaty`,
  `coverage`, `get_check`, `scoring_rules`, each with `readOnlyHint=True`); `test_search_limit_clamped`
  (`limit=500` → the router gets `limit=50`); `test_search_result_has_grid_note`; `test_get_site_drops_heavy_fields`
  (no `geometry`, `map`, `project_note` keys); `test_http_error_becomes_tool_error` (router raises
  `HTTPException(404, "Nie ma takiej lokalizacji.")` → `ToolError` with that text). In `test_mcp_tools_db.py`:
  `test_owner_note_never_leaks` (insert a project card with note `"TAJNA-NOTATKA-123"`, call every read tool,
  `json.dumps` each result, assert the string is absent) and `test_list_pipeline_returns_stage`.
- [ ] **Step 3:** run `uv run pytest tests/unit/test_mcp_tools.py -v`. Expected: FAIL (module missing).
- [ ] **Step 4: implement.** The tools (each opens its own session from `db_session()` and calls the router function
  directly with explicit arguments):
  - `search_sites(powiat: str | None = None, voivodeship: str | None = None, min_mw: float = 60, min_ha: float = 0,
    profile: Literal["built", "container"] | None = None, hide_red: bool = False,
    sort: Literal["score", "upside", "area", "mw"] = "score", limit: int = 20, cursor: str | None = None) -> dict`:
    calls `routers.sites.list_sites`; returns `total`, `next_cursor`, `grid_note`, and per site `site_id`, place,
    `area_ha`, `estimated_mw`, `score`, both verdicts, `grid_badge`, `flags`, `url`.
  - `get_site(site_id: str) -> dict`: `routers.sites.get_site` minus `geometry`, `map`, `project_note`; plus `url`
    and `grid_note`.
  - `list_pipeline() -> list[dict]`: new SQL `SELECT site_id, stage, updated_at FROM project_cards` joined to `sites`
    for place and score. Name the columns explicitly; never `SELECT *`.
  - `list_powiaty()`, `coverage(voivodeship: str | None = None)`, `get_check(check_id: str)`, `scoring_rules()`:
    thin wrappers around `powiats.list_powiats`, `coverage`, `checks` get and `config` scoring.
  - Server `instructions` (English, ≤ 15 lines): what the app is, what green/yellow/red/manual verdicts mean
    (Warto / Warunkowo / Odpada / Do weryfikacji), that grid scores are proxies, to answer the user in Polish
    and to give each site's `url`.
  - `GRID_NOTE = "Ocena sieci to szacunek z odległości do sieci i danych publicznych operatorów, a nie potwierdzona
    moc przyłączeniowa. Wiążą tylko warunki przyłączenia wydane przez OSD."`
  - `main.py`: nothing is mounted yet (Task 4 mounts it). Only `build_mcp` exists and is tested in-process.
- [ ] **Step 5:** run `uv run pytest tests/unit/test_mcp_tools.py -v` (PASS), then the full checks from `CLAUDE.md`.
- [ ] **Step 6:** commit, push, open the PR "MCP: server with read tools (not exposed yet)".

### Task 2: OAuth storage and provider

**Files:**
- Create: `api/alembic/versions/0015_oauth.py`, `api/dclh_api/mcp/oauth.py`
- Modify: `pipeline/dclh_pipeline/db/models.py`
- Test: `tests/unit/test_mcp_oauth.py` (no DB), `tests/unit/test_mcp_oauth_db.py` (DB-gated)

**Interfaces:**
- Consumes: the SDK provider protocol and its types (`OAuthClientInformationFull`, `AuthorizationParams`,
  `AuthorizationCode`, `RefreshToken`, `AccessToken`, `OAuthToken`).
- Produces: `class DclhAccessToken(AccessToken)` with `user_id: int`;
  `class DclhOAuthProvider(public_url: str, session_factory: Callable[[], Session])`;
  `redirect_uri_allowed(uri: str) -> bool`; `approve_request(session, req_id: str, user: UserRow) -> str`
  and `deny_request(session, req_id: str) -> str` (each returns the redirect URL; raise `LookupError` for an unknown
  or expired request); `purge_oauth(session, now: datetime) -> int`.

- [ ] **Step 1: migration 0015.** `users.mcp_access boolean NOT NULL DEFAULT false`, plus:
  - `oauth_clients(client_id text PK, info jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now())`
  - `oauth_requests(id_hash text PK, client_id text FK ON DELETE CASCADE, params jsonb NOT NULL, expires_at timestamptz NOT NULL)`
  - `oauth_codes(code_hash text PK, client_id FK CASCADE, user_id FK users CASCADE, params jsonb NOT NULL, expires_at timestamptz NOT NULL)`
  - `oauth_tokens(token_hash text PK, kind text CHECK (kind IN ('access','refresh')), client_id FK CASCADE,
    user_id FK users CASCADE, scopes text[] NOT NULL, resource text, expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now())`, with an index on `(user_id)`.

  Add the matching rows to `models.py`.
- [ ] **Step 2: failing tests.** In `test_mcp_oauth.py` (pure): `test_redirect_uri_allowed` (true:
  both Claude callbacks, `http://localhost:33418/callback`, `http://127.0.0.1:6274/oauth/callback`; false:
  `https://claude.ai.evil.com/api/mcp/auth_callback`, `http://claude.ai/api/mcp/auth_callback`,
  `https://example.com/cb`, `http://localhost.evil.com/cb`). In `test_mcp_oauth_db.py`, build a **new
  `DclhOAuthProvider` before every step** (restart safety):
  - `test_full_flow`: register → authorize returns `{public_url}/polacz-claude?req=…` → `approve_request` returns the
    redirect with `code` and `state` → exchange gives access and refresh tokens → `load_access_token` gives the
    user id → refresh rotates (the old refresh token no longer works) → revoke → `load_access_token` returns `None`.
  - `test_register_rejects_foreign_redirect`.
  - `test_code_single_use_and_expiry`: a second exchange fails; a code older than 5 min fails.
  - `test_mcp_access_off_kills_token`: approve, then set `mcp_access = false` → `load_access_token` returns `None`.
  - `test_approve_needs_mcp_access`: a user without the flag gets `PermissionError`.
  - `test_purge` removes expired requests, codes and tokens, and clients older than 7 days with no tokens.
- [ ] **Step 3:** run them. Expected: FAIL.
- [ ] **Step 4: implement `oauth.py`.** The SDK methods are `async`. Run the sync DB work with
  `anyio.to_thread.run_sync`. Random values come from `secrets.token_urlsafe(32)`. `register_client` raises the
  SDK's registration error (`invalid_redirect_uri`) when any URI fails `redirect_uri_allowed`, and refuses when
  200 clients already exist. `load_access_token` joins `users` and returns `None` when the token is expired or
  `mcp_access` is false.
- [ ] **Step 5:** tests PASS, then the full checks. Commit, push, open the PR "MCP: OAuth storage and provider".

### Task 3: consent API and the `/polacz-claude` page

**Files:**
- Create: `api/dclh_api/routers/oauth.py`, `web/src/pages/PolaczClaudePage.tsx`, `web/src/pages/PolaczClaudePage.test.tsx`
- Modify: `api/dclh_api/main.py` (router), `api/dclh_api/routers/auth.py` (`UserOut.mcp_access: bool`),
  `web/src/` router (route under `RequireAuth`, not in the nav), `web/src/api/schema.d.ts` (regenerate)
- Test: `tests/unit/test_oauth_router.py` (DB-gated), plus the web test

**Interfaces:**
- Consumes: `approve_request`, `deny_request` (Task 2).
- Produces: `GET /api/oauth/requests/{req_id}` → `ConsentInfo{client_name: str, scopes: list[ScopeOut{id, label}],
  user_email: str, can_connect: bool}`; `POST /api/oauth/requests/{req_id}/decision` with `{approve: bool}` →
  `{redirect_to: str}`; `GET /api/oauth/connections` → the current user's clients (`client_name`, `connected_at`);
  `DELETE /api/oauth/connections/{client_id}` → deletes that user's tokens for the client (204).

- [ ] **Step 1: failing tests.** API: unknown or expired request → 404 with
  `"Prośba o połączenie wygasła lub została już użyta. Zacznij łączenie w Claude od nowa."`; a user without access →
  `can_connect: false` on GET and 403 on POST with `"Twoje konto nie ma włączonego dostępu dla Claude. Poproś
  administratora."`; approve → `redirect_to` starts with the registered redirect URI and has `code` and `state`;
  deny → `error=access_denied`; a second POST → 404; `GET /api/oauth/connections` lists only the current user's
  clients; `DELETE` on one makes that user's token for it fail `load_access_token`. Web: renders the client name, the account email and both
  scope labels; "Zezwól" posts `approve: true` and navigates to `redirect_to`; the 404 and 403 texts render;
  it does **not** navigate when `redirect_to` is neither `https:` nor `http://localhost` / `http://127.0.0.1`.
- [ ] **Step 2:** run them. Expected: FAIL.
- [ ] **Step 3: implement.** Page copy (exact):
  - Title: "Połączyć Claude z DC Land Hunter?"
  - Body: "Claude będzie działać w Twoim imieniu (konto: {email}) i będzie mógł:"
  - `dclh.read`: "czytać lokalizacje, oceny, pokrycie powiatów i etapy projektów (bez notatek)"
  - `dclh.write`: "obserwować lokalizacje i zlecać sprawdzenie działki"
  - Footer: "Dane, które Claude odczyta, trafią do Anthropic. Notatki z projektów nie są udostępniane.
    Połączenie możesz odłączyć w Ustawieniach."
  - Buttons: "Zezwól" (primary) and "Odmów".
- [ ] **Step 4:** tests PASS, then the full checks (Python and web). Commit, push, open the PR
  "MCP: consent page for connecting Claude".

### Task 4: mount the server, Caddy routes, admin CLI

**Files:**
- Modify: `api/dclh_api/main.py`, `pipeline/dclh_pipeline/settings.py` (`public_url: str | None = None`, env
  `DCLH_PUBLIC_URL`), `infra/Caddyfile`, `infra/crontab`, `pipeline/dclh_pipeline/cli.py`, `.env.example`
- Test: `tests/unit/test_mcp_mount.py` (no DB)

**Interfaces:**
- Consumes: `build_mcp` (Task 1), `DclhOAuthProvider` and `purge_oauth` (Task 2).
- Produces: the public endpoints `/mcp`, `/authorize`, `/token`, `/register`, `/revoke`,
  `/.well-known/oauth-authorization-server` and `/.well-known/oauth-protected-resource…` (the exact paths come from
  the SDK); CLI `dclh user mcp-access EMAIL --on|--off` (`--off` also deletes the user's tokens),
  `dclh oauth list` and `dclh oauth purge`.

- [ ] **Step 1: failing tests.** With `DCLH_PUBLIC_URL=https://dclh.example`:
  `test_protected_resource_metadata` (`authorization_servers` holds the issuer); `test_as_metadata` (has
  `registration_endpoint`, `code_challenge_methods_supported == ["S256"]`, scopes `dclh.read` and `dclh.write`);
  `test_mcp_without_token_401` (`WWW-Authenticate` contains `resource_metadata=`); `test_api_routes_unchanged`
  (`/api/health` still answers). Without the variable: `test_mcp_absent` (`/mcp` → 404).
- [ ] **Step 2: implement.**
  - `create_app()` mounts `build_mcp(...).streamable_http_app()` at `/` **after** all `/api` routers, and runs the
    SDK session manager in the app lifespan.
  - `AuthSettings`: `issuer_url = public_url`, `resource_server_url = f"{public_url}/mcp"`, registration enabled
    (`valid_scopes` and `default_scopes` both `["dclh.read", "dclh.write"]`), revocation enabled,
    `required_scopes = ["dclh.read"]`.
  - Caddy: one `handle` with a path matcher for exactly the routes above, proxied to `api:8000`, placed before the SPA
    fallback. Responses must not be cached (`Cache-Control: no-store`).
  - Crontab: `dclh oauth purge` daily at 04:30.
  - Validate the Caddyfile with
    `docker run --rm -v $PWD/infra/Caddyfile:/etc/caddy/Caddyfile caddy:2 caddy validate --config /etc/caddy/Caddyfile`.
- [ ] **Step 3: local end-to-end.** Run the compose stack with `DCLH_PUBLIC_URL=http://localhost` (the SDK accepts
  `http` only for localhost) and connect the MCP Inspector (`npx @modelcontextprotocol/inspector`, run in a
  `node:22` container since the host has no Node). Expected: register, the consent page, the token exchange, and
  `search_sites` returning sites. Put the Inspector screenshots in the PR.
- [ ] **Step 4:** full checks. Commit, push, open the PR "MCP: expose the server with OAuth behind Caddy".

### Task 5: write tools

**Files:**
- Create: `api/dclh_api/mcp/tools_write.py`
- Modify: `api/dclh_api/mcp/server.py`
- Test: `tests/unit/test_mcp_write.py` (no DB), `tests/unit/test_mcp_write_db.py`

**Interfaces:**
- Consumes: `tool_user` (Task 1); the token's `scopes` from `get_access_token()`.
- Produces: `watch_site(site_id: str)`, `unwatch_site(site_id: str)` (both `readOnlyHint=False`,
  `destructiveHint=False`, `idempotentHint=True`); `check_parcel(parcel_id: str) -> {check_id, status, url}`
  (`readOnlyHint=False`, `destructiveHint=False`). It calls `routers.checks.resolve` and then `start_check`, so the
  existing check limits apply.

- [ ] **Step 1: failing tests.** No `dclh.write` scope → `ToolError("Brak uprawnienia do zapisu (dclh.write).")`;
  watching twice leaves one row; a malformed `parcel_id` gives the router's Polish message as `ToolError`;
  `check_parcel` returns a `check_id` that `get_check` (Task 1) can read; the owner-note leak test from Task 1
  is extended to the write tools.
- [ ] **Step 2:** implement until the tests pass, run the full checks, then commit, push and open the PR
  "MCP: watch sites and queue a parcel check".

### Task 6: Settings section, docs, rollout

**Files:**
- Modify: `web/src/pages/SettingsPage.tsx` (+ test), `docs/RUNBOOK.md`, `docs/STATUS.md`, this section's checklist

**Steps:**
- [ ] **Step 1: Settings card "Połączenie z Claude".** It shows the connector URL `{window.location.origin}/mcp` with a
  copy button, and the steps:
  1. "W Claude otwórz Ustawienia → Konektory → Dodaj własny konektor."
  2. "Nazwa: DC Land Hunter. Adres: {url}."
  3. "Kliknij Połącz, zaloguj się i wybierz Zezwól."

  Then "Claude na telefonie użyje tego samego konektora.", and a status line from `/api/auth/me`:
  "Twoje konto ma dostęp." or "Poproś administratora o włączenie dostępu dla Claude.". Below that, the list from
  `GET /api/oauth/connections` with an "Odłącz" button. Web tests cover both statuses and the "Odłącz" call.
- [ ] **Step 2: RUNBOOK.**
  - The owner appends `DCLH_PUBLIC_URL=https://<domain>` to `infra/.env` **by hand**. Never overwrite that file.
  - Commands to enable and disable a user, list and purge clients.
  - Claude Code: `claude mcp add --transport http dclh https://<domain>/mcp`.
  - What to do when Claude says the connection expired (reconnect from the Settings card).
- [ ] **Step 3: production acceptance**, run with the owner after the merge and deploy. Each item passes or the
  PR notes why:
  - [ ] `dclh user mcp-access <owner> --on`; the connector is added in claude.ai web; the consent page shows; the
    connection succeeds.
  - [ ] "Pokaż 5 najlepszych lokalizacji w powiecie lęborskim dla DC budowanego" → `search_sites` is called, the
    answer is in Polish, has links and says the grid figures are an estimate.
  - [ ] "Obserwuj pierwszą z nich" → Claude asks for confirmation; the site shows as watched in the app.
  - [ ] The same question works in the Claude phone app.
  - [ ] `dclh user mcp-access <owner> --off` → the next question fails and Claude asks to reconnect.
  - [ ] `docker compose restart api` mid-conversation → the next question still works.
- [ ] **Step 4:** update `docs/STATUS.md`, commit, push, open the PR "MCP: Settings card, runbook".

### Risks

- **claude.ai connector bugs.** There are public reports of the web flow stalling at the token step while Claude
  Code works with the same server. Mitigation: Task 4's Inspector run proves the server is correct, so a failure
  there is Anthropic's; Claude Code is the fallback.
- **SDK churn.** The MCP SDK changes its auth API between minor versions. Pin the exact version; Task 1 step 1 reads
  the source before coding.
- **Data leaves the server.** Everything a tool returns goes to Anthropic. The no-notes rule and the leak tests are
  the guard. Adding a field to `SiteDetail` later means re-checking that test.
- **Output size.** Large results eat Claude's context: list limit 50, no geometry, detail only through `get_site`.
- **Abuse of DCR.** Anyone can register a client; it is useless without a user with `mcp_access`, and the
  redirect URI allowlist plus the 200-client cap and the daily purge keep the table small.

## Rzepin RTB review: improvement spec (plan of 11.11.2026)

Source: the doc "DC Land Hunter: improvement spec after the Rzepin RTB review" (11.11.2026). Nine changes; the
fixed test case is gm. Rzepin (powiat słubicki, TERYT 080504). Integration branch: `spec/rzepin-rtb`. Each task
below is its own branch and PR into `spec/rzepin-rtb`; the integration branch goes to `main` as one PR after a
rescore on the VPS shows the expected Rzepin diff.

### What already exists (checked 11.11.2026, so the spec's effort estimates shrink or grow)

- `sources/midas.py` already pages the CBDG MIDAS MapServer for layers 1 (mining areas) and 2 (mining terrains).
  Deposits are layer 0 of the same service and were left out on purpose. Spec 2 is "add layer 0", not a new source.
- `sources/ru.py` already reads plan ogólny zones (`app-pog:StrefaPlanistyczna`) and MPZP outlines. Spec 5 adds the
  OUZ layer and the zone parameters to the same connector.
- `model/grid.py` classifies substations by voltage only; `derive_operator()` already maps the OSM `operator` tag
  to a DSO/PSE. `model/gpz_match.py` already fuzzy-matches DSO capacity lists to OSM names. Spec 1 builds on both.
- "Sprawdź działkę" takes up to 20 parcels but scores **each parcel alone** (`parcel_check.py`). Spec 3's
  `check_set` (score the union) is new work.
- `model/sites.py` already cuts clusters above `large_site_split_ha` into ~80 ha pieces (`split_cluster`). It does
  not look for the best 10–30 ha part. That part of spec 3 is the hardest item here (L, not M).
- `connection_cost` rules exist in `config/scoring.yaml` (`verified: false`).

### Defaults taken for the spec's open questions (owner can override)

- `unknown` station class: 50% of the GPZ distance points (spec default). Measure the class shares first (task 1,
  step 1); if `unknown` is above ~40% in a voivodeship, report it before turning the weight on.
- Deposit status E (exploited): penalty, not exclusion, until the owner decides.
- PSI: "deposit cancels the PSI bonus" is behind `bonus.deposit_cancels_psi: true` and the reason text says
  "do weryfikacji". The legal basis is not confirmed in this repo; the bonus is only 3 points.
- Parcel 208 (resolved 13.11.2026 via ULDK): `080504_5.0007.208`, obręb Lubiechnia Wielka, 6,25 ha, sharing a 392 m
  border with 4/36 (`080504_5.0008.4/36`, Drzeńsko). The other three parcels 208 in gmina Rzepin are 0,75–5 km away.
  `check_set` acceptance uses this pair.

### Task 0 (critical, S): Rzepin regression snapshot

- [ ] `dclh snapshot-sites --gmina 080504 --site <ids…> --out <file.json>`: read-only dump of score, verdict per
  profile, category scores, flags, nearest GPZ for the 5 sites in the spec table plus one Dolnośląskie control.
- [ ] `dclh diff-snapshots a.json b.json`: lists sites whose verdict changed or score moved > 5 points.
- [ ] Unit tests on the diff logic. No DB writes.

### Task 1 (critical, M): substation classification (spec 1)

- [ ] Step 1: `station_class` (`operator_gpz` | `generator` | `customer` | `unknown`) + `class_source` +
  confidence on `Substation`, from OSM tags in `model/grid.py`: `operator` via `derive_operator`; `substation=
  generation|industrial`; name patterns (GPO, farma, FW, PV, elektrownia, stacja odbiorcza) → not operator.
  An operator-list match (`gpz_match`) upgrades to `operator_gpz`, `verified`. Pure function, table-driven tests.
- [ ] Step 2: carry the class through `osm_power.parse()` and the substations table (alembic migration; parse the
  `substation` tag too).
- [ ] Step 3: scoring: GPZ distance points full for `operator_gpz`, `grid.unknown_station_weight` (0.5) for
  `unknown`, 0 for `generator`/`customer`; those stay as a context line ("stacja farmy wiatrowej 0,7 km — możliwy
  cable pooling lub PPA").
- [ ] Step 4: API/MCP: `nearest_gpz` = nearest `operator_gpz` (falls back to `unknown`, labelled);
  `nearest_other_station` for the rest. Site card shows class + source. `coverage` reports the `unknown` share per
  voivodeship.
- [ ] Tests: "GPO Lubiechnia Wielka 110/20 kV" → `generator`; an Enea-tagged GPZ → `operator_gpz`; untagged →
  `unknown` at half weight.

### Task 2 (critical, S): mineral deposits (spec 2)

- [ ] Add MIDAS layer 0 as kind `mineral_deposit` (keep name, mineral, status, source date) in `sources/midas.py`.
  Check the layer's field names against the live service first (the server 400s on unknown `outFields`).
- [ ] Site facts `deposit_overlap_pct`, `deposit_list`; penalty `mineral_deposit` (8 pts) when overlap > 0;
  `bonus_psi` = 0 with the reason when `deposit_cancels_psi`; a new "do sprawdzenia" item (geological opinion,
  deposit in plan ogólny). `scoring_rules` lists it; `coverage` reports the layer.
- [ ] Tests: overlap → penalty + PSI 0; no overlap → unchanged.

### Task 3 (critical, S): target MW and the large-campus flag (spec 4)

- [ ] `target.target_mw` (default = `mw_min`), `project_mw = min(estimated_mw, target_mw)`,
  `spare_ha = max(0, area_ha − target_mw / mw_per_ha)`.
- [ ] Large-campus flag and the 220/400 kV requirement in `_grid_items` fire only when `target_mw >
  large_campus_mw`. Spare land feeds the existing expansion bonus.
- [ ] API/MCP/UI expose `project_mw` and `spare_ha`; `estimated_mw` is relabelled "pojemność terenu";
  `min_mw` still filters on land capacity.
- [ ] Tests: 41 ha → 60 MW, no flag; `target_mw = 200` → flag back.

### Task 4 (high, M): Rejestr Urbanistyczny OUZ and zone parameters (spec 5)

- [ ] Find the OUZ layer and the zone parameter fields in `app-pog/wfs` GetCapabilities/DescribeFeatureType
  (record in `docs/SOURCES.md`). Add them to `sources/ru.py`.
- [ ] Site facts `in_ouz` (yes/no/partial), `planning_path`, `zone_params` (max height, build-up %, PBC %), plan
  number and adoption date. A gmina with no plan ogólny in the register stays "do sprawdzenia".
- [ ] Planning score: new `zoning.zone_allows_dc_outside_ouz: 60`. Height flag at ≤ 20 m.
- [ ] Tests on the classification of `planning_path` from fixtures.

### Task 5 (high, M–L): parcel sets (spec 3)

- [ ] `check_set`: the parcel-check pipeline on the union of 2–20 parcels; one score, verdicts, constraints and
  unknowns for the set; warning when a gap > 50 m; per-id errors for ids ULDK does not know. Web: "Sprawdź jako
  jeden teren" in Sprawdź działkę; MCP `check_set`.
- [ ] Saved, named sets that can be watched (reuse the watch table with a set id).
- [ ] Later step, after task 1 lands: best-subset child site for sites > 80 ha (greedy growth from the parcel
  nearest the operator GPZ, skipping parcels with forest/flood/protected overlap, stop at 30 ha); `parent_site_id`;
  `max_per_gmina` treats parent + child as one cluster.

### Task 6 (nice, M): RCN price comparables (spec 6)

Information only, no score impact. Monthly bulk import per powiat; median and p25–p75 zł/m² within 10 km over 36
months; `asking_price_zl_m2` with a > 10× flag. Starts after the format of the RCN bulk files is checked from a
Polish IP.

### Task 7 (nice, S): connection timing (spec 7)

Cost block at `project_mw` (needs task 3) and a timing note from `planning_path` (needs task 4). The security value
(30 zł/kW) needs a lawyer or the operator tariff; code cannot verify it.
Closed by C1 (07.12.2026): the timing is the expert's general figures, not derived from `planning_path`.

### Task 8 (not now, L): cable route and easements (spec 8)

Deferred. A least-cost path over a cost raster plus the parcels it crosses is a large piece of GIS work for an
"indicative line". Straight-line distance to an **operator** GPZ (task 1) removes most of today's error.

### Task 9 (nice, M): RTB evidence export (spec 9)

Split: the manual `power_evidence` field (S, worth doing early) and the PDF/JSON annex with RAG rules (M, after
tasks 1–5 so the annex has the new facts).

### Wave 3 detail: tasks 6 and 9 (owner's go, 12.11.2026)

Integration branch `spec/rzepin-wave3`. Two parallel branches, then one PR to `main`.

**6. RCN price comparables (branch `rtb/t6-rcn`).** Source checked from the VPS on 12.11.2026: the national RCN WFS
`https://mapy.geoportal.gov.pl/wss/service/rcn` (WFS 2.0.0, open, no key), feature type `ms:dzialki` (parcel
transactions, polygon, EPSG:2180). Fields used: `TERYT` (powiat), `TRAN_LOKALNY_ID_IIP`, `TRAN_RODZAJ_TRANS`,
`DOK_DATA`, `NIER_RODZAJ`, `NIER_UDZIAL`, `DZI_ID_DZIALKI`, `DZI_POW_EWID`, `DZI_SPOSOB_UZYT`, `DZI_PRZEZN_WMPZP`,
`DZI_CENA_BRUTTO`/`NIER_CENA_BRUTTO`, `NIER_POW_GRUNTU`. **Never stored:** `DOK_TWORCA` (the notary's name),
`DOK_OZNACZENIE` (deed number), buyer/seller fields (personal-data rule, brief 9.6).
- [ ] Connector `sources/rcn.py` (paged GetFeature per powiat bbox, filtered to the powiat's TERYT), table
  `land_transactions` (migration), job/CLI `dclh import-rcn <powiat>` plus a monthly scheduler entry for powiats in scope.
- [ ] Comparable rules: undeveloped land only (`nieruchomoscGruntowaNiezabudowana`), free market, share 1/1, price and
  area > 0; zł/m² = price / (area_ha × 10 000); split `agricultural` (`DZI_SPOSOB_UZYT` = grunty rolne) vs `other`;
  within 10 km of the site over 36 months; median, p25, p75, count, date range. Fewer than 5 → widen to the powiat
  and say so. Each figure carries `source_id = rcn`, `as_of` = import date, confidence `verified` (n ≥ 5) or `estimated`.
- [ ] API `GET /api/sites/{id}/prices`; asking price `PUT /api/sites/{id}/asking-price` (zł/m², team-wide, not
  personal data); outlier flag when asking > 10 × the agricultural median. Card section "Ceny transakcyjne (RCN)".
  `coverage` item `rcn` (transactions per powiat, "słabe dane" below 20). MCP `get_site` gains the comparables. No score impact.

**9. RTB evidence (branch `rtb/t9-evidence`).**
- [ ] `power_evidence` per site, manual only: level `rumour` | `informal_opinion` | `application_filed` |
  `conditions_issued` | `agreement_signed`, document date, conditions expiry (for `conditions_issued`), attachment
  link, updated by/at. Missing row = `rumour`. Table + migration, `PUT/DELETE /api/sites/{id}/power-evidence`, card editor.
- [ ] RAG proposal, a pure function (`pipeline/dclh_pipeline/rtb.py`, table-driven tests): six workstreams
  (land, power, planning, environment, concept, commercial), each green/yellow/red with reasons in Polish. Rules include:
  environment never green with a deposit overlap; power never better than yellow below `conditions_issued`.
- [ ] Export: `GET /api/sites/{id}/rtb` (JSON: every value with source, date, confidence) and a print page
  `/lokalizacje/:id/rtb` (map sheet, red flags, RAG, RCN comparables, connection cost, facts table with
  verified/estimated/missing); "Pobierz PDF" uses the browser's print to PDF, no server PDF library.
- Not in this wave: parcel sets (task 5, so exports are per site), the timing note (task 7), the cable route (task 8).

### Execution order

Wave 1, in parallel (separate worktrees, Sonnet): tasks 0, 1, 2, 3, 4. Tasks 1–3 all touch
`scoring/engine.py` and `config/scoring.yaml` in different functions; merge order 0 → 3 → 2 → 1 → 4, rebasing each.
Wave 2: task 5 (`check_set`, then best-subset), task 7, `power_evidence`. Wave 3 on the owner's go: tasks 6, 9.

### Risks

- Deposit polygons are large (lignite, sand, gravel). An 8-point penalty on any overlap may move many sites, not
  just Rzepin. Task 0's diff over a whole voivodeship shows the spread before merge.
- OSM `operator` tags are patchy. If most stations end `unknown`, the grid score drops everywhere by up to half of
  the GPZ points. Step 1 of task 1 measures this first.
- Acceptance on live Rzepin data needs a rescore on the VPS; the worktrees have no production database.

## Claude tab: share the connector with the team (plan of 11.11.2026)

**Readiness check (11.11.2026, PROD):** the connector is live at `https://dc-land-hunter.online/mcp`. OAuth discovery
answers, `/mcp` refuses a request without a token (401), the owner's Claude connection works (a real `top_picks` call
returned sites). So it can be shared. What stops a second person today:

1. Their Claude access can only be switched on over SSH (`dclh user mcp-access … --on`).
2. The steps sit at the bottom of Ustawienia, a screen a partner has no reason to open, and the wording is out of date:
   claude.ai now says **Customize → Connectors → + Add → Add custom connector** (Anthropic help, 11.11.2026), and the
   Free plan allows one custom connector (not "Pro or higher"). On Team/Enterprise only an owner adds the connector.
3. Nothing shows what to ask Claude once it is connected.

New accounts still need the CLI (`dclh user create`, it sets a password). Out of scope: no self-signup (brief).

### UX decisions

- **Where:** a labelled top-level tab **"Claude"** (`/claude`, icon `Sparkles`) after "Sprawdź działkę". It is a working
  screen, used once per person, but the owner wants to point partners at it, so a name in the bar beats an icon. The
  Ustawienia card shrinks to one line with a link to the tab (one source of truth for the steps).
- **Layout, top to bottom:** status of my access (Włączony / brak: poproś administratora) → the address with "Kopiuj" →
  steps per app, chosen with two buttons (claude.ai / Claude Code) → "Wypróbuj" example prompts with copy →
  "Co widzi Claude" (data goes to Anthropic, notes never, changes only on request, grid is an estimate) → Połączone
  aplikacje (disconnect) → admin only: "Dostęp zespołu" (switch per user, plus "Kopiuj zaproszenie": a Polish message
  with the app address and steps, to paste into an email or chat).
- **Phone:** the tab is in the mobile menu; the text says the phone app uses the connector added on the web.

### Acceptance criteria

- AC1: "Claude" is in the main nav (desktop bar and mobile menu) for every logged-in user and opens `/claude`; the browser
  tab reads "Claude · DC Land Hunter".
- AC2: the page shows the connector address (`DCLH_PUBLIC_URL` + `/mcp`) and copies it with one click; with the connector
  off it says so and shows no steps.
- AC3: steps for claude.ai (web, desktop, phone) use the current Claude wording; the Claude Code tab shows a copyable
  `claude mcp add --transport http dclh <address>` command.
- AC4: the page states whether my account has access; without access it says to ask the administrator.
- AC5: at least three example prompts in Polish, each copyable.
- AC6: connected apps are listed and can be disconnected (as in Ustawienia today).
- AC7: an admin sees every user with their access state and can switch it on or off; off also signs that user's Claude out
  (same as the CLI). A member sees no such section and the API answers 403 to a member.
- AC8: an admin can copy an invitation text with the app address, the connector address and the steps.
- AC9: Ustawienia links to the tab instead of repeating the steps.
- AC10: tests: API (admin list, switch on/off drops tokens, 403 for a member, unknown email 404), web (each AC above),
  full fast checks green; after deploy a smoke test on PROD: `/claude` loads, `/api/admin/users` 401 without a session,
  OAuth discovery 200, `/mcp` 401 without a token, and a real MCP tool call works.

## MCP: the search queue (plan of 11.11.2026)

The owner wants Claude to read the search queue (Kolejka) and add or remove priority powiats.

- `get_queue` (read): the priority list in order, each with its state (`waiting`, `in_progress`, `searched`,
  `outside_aoi`), who added it and when, the last search (date, status, sites, error); `next_up` (the first 4 of the
  nightly plan); search jobs pending or running; powiats whose latest search failed; a note on how the planner works.
- `add_priority` / `remove_priority` (write scope, "use only on request"): 1 to 20 powiats by Polish name or TERYT.
  They go through the app's `save_priority`, so the order (`added_at`) and `added_by` match the Kolejka tab.

Acceptance criteria:

- AC1: names ("wrocławski", "powiat Wrocławski") and codes both work; an unknown or ambiguous name is a Polish error.
- AC2: adding appends; a powiat already on the list keeps its place and is reported as `already_in_queue`.
- AC3: a powiat outside the AOI is refused with a Polish reason and nothing is saved (the planner would skip it).
- AC4: removing keeps the rest in order and reports `not_in_queue` for powiats that were not there; both are idempotent.
- AC5: `get_queue` shows the states above, next_up (a waiting priority powiat first, never a running one), running
  jobs and failing powiats.
- AC6: a read-only token can read the queue but not change it; `added_by` is the connected user.
- AC7: the consent page and the Claude tab say Claude can change queue priorities; the leak test covers `get_queue`.

## MCP: manage deals from Claude (plan of 11.11.2026)

Claude can read the pipeline (`list_pipeline`) but not change it. Two write tools finish "track my deals":

- `set_stage(site_id, stage)`: puts a site in a pipeline stage, creating its project card if needed. It goes through
  the app's `put_project` with the stage only, so an existing `owner_note` is kept.
- `remove_from_pipeline(site_id)`: deletes the project card through `delete_project`. The card's private owner note
  goes with it, so the tool is marked `destructiveHint` and its description tells Claude to ask the user first.

Acceptance criteria:

- AC1: a valid stage (`new`, `watching`, `analysis`, `owner_contact`, `negotiation`, `rejected`, `secured`) creates or
  moves the card and returns `site_id`, `stage`, `url`; repeating it changes nothing.
- AC2: an unknown stage gives a Polish error listing the valid stages; an unknown site gives "Nie ma takiej
  lokalizacji." and creates no card.
- AC3: `set_stage` on a card that has an owner note keeps the note; the note is never in any tool output.
- AC4: `remove_from_pipeline` deletes only that site's card (other cards stay), and is idempotent when there is none.
- AC5: a read-only token (or none) can call neither tool.
- AC6: `list_pipeline` shows the new stage; the leak test still passes.

## MCP: sites near a place (plan of 11.11.2026)

"Someone mentioned Kutno, what is within 20 km?" Claude could only filter by powiat or voivodeship.

- `sites_near(place | lat+lon, radius_km=20, ...)` (read): the same ranked lines and `verdict_counts` as `search_sites`
  plus `distance_km` per site, nearest first (or `sort="score"`). The place is a gmina or powiat (name or TERYT code) from
  the boundaries in `admin_units`, or a WGS84 point. No geocoder and no new cost: a village or town that is not a gmina
  cannot be found by name, and the error says to give a gmina name, a code or lat/lon.
- Built on `search.py`: an optional `Near` filter (`ST_DWithin` on `sites.geom` in EPSG:2180; a point is converted with
  `ST_Transform`), a distance sort and a `dist_m` column for the page rows only. `areas.py` gains the gmina level.

Acceptance criteria:

- AC1: a gmina name (any case and diacritics), a gmina TERYT (7 digits), a powiat name or code (4 digits) and lat/lon all work.
- AC2: an ambiguous name ("Brzeziny") is a Polish error listing the candidates with TERYT, powiat and voivodeship; an unknown
  name or code, a code of a wrong length, and a gmina and a powiat of one name (the gmina wins) behave as documented.
- AC3: lat/lon outside Poland (also swapped) is refused; `place` together with lat/lon, neither, or one of lat/lon is refused.
- AC4: `radius_km` default 20, capped at 100 (the answer says so); zero or negative is refused.
- AC5: on a synthetic geometry in EPSG:2180 `distance_km` is the distance from the place's border or point to the site's
  outline (1.0 and 6.0 km in the test; 0 inside a gmina), results are nearest first, the radius cuts by that distance.
- AC6: `min_mw`, `min_ha`, `profile`, `verdict`, `hide_red`, `max_per_gmina`, `detail`, `sort`, `limit` and `cursor` work, and
  `verdict_counts` covers the sites in the radius.
- AC7: the owner note never reaches Claude; `sites_near` is in `READ_TOOLS` of the leak test.
- AC8: EXPLAIN with sequential scans disallowed shows `sites_geom_gix` for both place kinds; `search_sites` is unchanged
  (no near filter adds no SQL; its tests still pass).

## MCP: search a powiat now (plan of 11.11.2026)

Claude can queue one powiat search right now instead of waiting for the 01:00 run. Searches are heavy (long calls to
public services, disk), so the tool is admin-only and capped.

- `search_now(powiat)` (write scope, admin only, "use only on explicit request", `openWorldHint`): enqueues the same
  `search` job the planner does, through `jobs.enqueue`, with payload `{"powiat": teryt}` and `requested_by` = the
  user's email (the planner uses `planner`, the CLI `scheduler`, a memory retry `memory-retry`). No `not_after`: that
  window only stops a nightly run at 05:00; a manual run has no deadline. The worker's disk guard (`make_room`) runs
  inside the search, so it applies unchanged.
- Cap: `MANUAL_SEARCHES_PER_DAY = 3` per UTC day across all users, counted as `search` jobs created today whose
  `requested_by` is a user's email (failed ones count too).

Acceptance criteria:

- AC1: an admin queues a powiat by name and by TERYT code; the `jobs` row is kind `search`, status `pending`, payload
  `{"powiat": teryt}`, `requested_by` = the admin's email; the answer has job_id, powiat name, status, requested_by,
  searches left today and a note to follow it with `get_queue` (`in_progress`).
- AC2: a member is refused (Polish message), and nothing is queued.
- AC3: a read-only token is refused.
- AC4: an unknown powiat, and one outside the AOI, are refused in Polish; nothing is queued.
- AC5: a powiat with a pending or running search job is refused, naming the job; another powiat is fine.
- AC6: the 4th manual search of a UTC day is refused; planner jobs do not count; the count resets the next day.
- AC7: the tool is write (not read-only, not destructive, not idempotent, open world); the leak test covers nothing new
  (no read tool added).

## MCP: "what changed since last week?" (plan of 11.11.2026)

The app kept no history: each powiat search rewrites that powiat's rows in `sites`. A small history table and a
read tool answer the brief's job "What changed since last week?".

Design:

- Migration 0018 adds `site_history`. One row per event, written only on change: `new` (a kept site appears),
  `changed` (its score, rounded to 0.1, or a per-profile verdict changed; the row has the new values and the
  `prev_*` ones), `dropped` (it left the kept set; the row has the last values and the gmina). `baseline` rows are
  seeded from `sites` by the migration and mark the history start. Only kept standard sites are tracked
  (`kind = 'standard' AND NOT excluded`, what the list shows).
- `write_sites` diffs the powiat's old rows (read by `powiat`, the `sites_powiat_ix` index) against the new rows
  in Python and inserts the events in the same transaction. No pass over other powiats.
- `what_changed(since, voivodeship?, powiat?, profile?, limit?)` (read): new sites, dropped sites, verdict
  changes (with from/to), score jumps of at least `SCORE_JUMP` (5 points) and powiats searched for the first time.
  The history starts at the deploy date: `history_since` says so. No web tab.

Acceptance criteria:

- AC1: the migration upgrades and downgrades cleanly (downgrade drops the table and its indexes).
- AC2: the first write of a site records `new`; an unchanged re-search writes nothing.
- AC3: a verdict change and a score change are recorded as `changed` with the previous values.
- AC4: a site missing from the new run (or now excluded) is recorded as `dropped`.
- AC5: the migration seeds a `baseline` row for every kept site, so the first nightly run after deploy records
  real differences, not "everything is new".
- AC6: `what_changed` filters by period (ISO date or `Nd`/`Nw`, default 7 days, at most 90) and by area
  (voivodeship, powiat by name or code), caps `limit` (default 20, at most 50 per category), reports counts per
  category and `history_since`, and says so when `since` is before the history start.
- AC7: net per site over the period: a site new and dropped again shows in neither list; a verdict change reports
  the first "from" and the last "to"; sites of a powiat searched for the first time are listed under
  `first_searched_powiats`, not as new.
- AC8: the owner note never leaks; `what_changed` is in `READ_TOOLS` (leak test) and in `TOOLS` (read-only).
- AC9: cost: the diff reads one powiat's rows through an index and writes only changes; the migration seed is one
  `INSERT ... SELECT`. Checked on a table of about 130k rows with 30k kept sites (numbers in STATUS.md).

## MCP: connection cost calculator (`connection_costs`)

Claude can answer "what does securing 80 MW tie up?". The figures live in `config/scoring.yaml` (`connection_cost`,
served by `/api/config/scoring`). The web calculator keeps its own copy of the defaults in
`web/src/lib/connectionCost.ts`; a test proves the two agree (changing the web to read the API is a larger change, left out).

- Read tool `connection_costs(mw, site_id?)` in `api/dclh_api/mcp/tools_costs.py`. With `site_id` and no `mw` it uses
  the site's `estimated_mw` (land capacity, not grid power).

Acceptance criteria:

- AC1: 60 MW gives fee 60 000 + advance 3 600 000 + security 1 800 000 PLN; frozen (advance + security) 5 400 000.
- AC2: the fee cap (100 000 PLN) applies from 100 MW, the advance cap (6 mln PLN) from 100 MW; each is flagged `cap_applied`.
- AC3: security is charged on at most 100 MW (as in the site card); above that it stays at 3 mln PLN and the answer says so.
  OPEN QUESTION (legal): the brief says "30 PLN/kW up to 100 MW" and does not say what happens above; we follow the
  existing code and flag it.
- AC4: `mw` <= 0, NaN or above 1000 is refused in Polish; neither `mw` nor `site_id` is refused too.
- AC5: validity (12 months), milestone expiry, operator re-verification and the caveats (figures need legal verification,
  conditions are contested when transferred to a buyer with the SPV share-sale workaround, not legal advice) are present.
- AC6: every figure carries `source_id`, `as_of`, `confidence` (`estimated` while `verified: false` in the config).
- AC7: the Python numbers equal the web constants (test parses `connectionCost.ts`); the tool is covered by the owner-note leak test.

## Backlog from the grid expert call (04.12.2026)

Source: the team's notes of a call with an experienced grid-connection expert (energy sector since 1994, works with
PSE), sent to the owner on 04.12.2026. These are ideas, not commitments: each needs an owner decision before it is
built. Ordered by how much they change what the app tells a user.

### B1 (high, S–M): check what "Opublikowana moc" really measures

The expert says the operators' available-capacity tables are for connecting **generation** (renewables). An operator
cannot refuse to connect a load; the real bottleneck is the last 110 kV lines. Today the item
"Opublikowana moc w pobliskim GPZ" gives up to 2.3 points, marked `verified`, and its text says "dostępnej mocy
odbiorczej" (Kąty Wrocławskie: 16,0 MW from Tauron).

- Re-read each operator's publication (Enea, Energa, Tauron; `docs/SOURCES.md`) and record per operator whether the
  table is for loads, for generation or both.
- Depending on the answer: reword the item and the "Opublikowana moc" grid badge, lower its weight, or keep it only
  where the table really covers loads. Weight changes need the owner's yes.
- Done when: SOURCES.md says per operator what the table covers, and the card text matches it.
- **Result (06.12.2026):** all three tables are for **loads**; each operator publishes a separate generation table
  (`docs/SOURCES.md`, "Loads or generation?"). The item text now says "dla odbiorców, nie dla źródeł", calls the value
  the operator's estimate and adds an MV/LV-only caveat for Enea. The badge name stays. Points unchanged.
- **Open for the owner:** the item is all or nothing: any value above 0 MW gives the full 2,25 points (36 700 sites;
  median value 10 MW). Proposal: scale it as `2,25 × min(MW / 60, 1)`, like the profiles already do. On production that
  lowers 31 325 sites by 1,74 points on average (17 496 of them have under 10 MW); 3 051 sites scoring ≥ 60 move, and
  788 of them drop below 60. Needs a rescore.

### B2 (high, M): second independent GPZ for full backup

The expert expects 100% backup power for a data centre, ideally from separate lines or bays and from **two GPZs**
within about 50 km. Today "Dwa niezależne zasilania 110 kV" only counts 110 kV lines within 3 km.

- New fact `dist_second_gpz_km`: distance to the second-nearest operator GPZ (110 kV, not the nearest one).
  Informational first (RTB facts), scored only after the owner sets a threshold.
- Done when: the fact is on the card with `source_id`, `as_of`, `confidence` (`estimated`), and unit tests cover a site
  with one and with two GPZs in range.

### B3 (high, S): line-building cost in the connection calculator

Expert figures from a PV project near Szczecin: 20 km of double-circuit 110 kV line about 80 mln zł (about 4 mln zł/km),
about 100 mln zł with a second GPZ. A 400/110 kV 380 MVA transformer cost 24 mln zł with a 1.5–2 year lead time. The
calculator today shows only the statutory fee, advance and security.

- Add an indicative "budowa linii" block: distance to the nearest 110 kV line or GPZ × a configurable zł/km
  (`connection_cost.line_pln_per_km`, default 4 mln, `verified: false`), plus the lead-time note.
- Keep it clearly labelled as a rough estimate; the straight-line distance underestimates the route (see Task 8 above).
- Done when: web, API and the MCP `connection_costs` tool show the same figure, and the parity test covers it.
- Shipped (06.12.2026): the card's calculator has a "Budowa linii" block (nearer of `dist_line110_km` and
  `dist_gpz110_operator_km` × `line_pln_per_km`); `connection_costs` with a `site_id` returns the same as `line_build`;
  `/api/config/scoring` serves the rate. Not in the RTB annex yet.

### B4 (medium, S): where the operator ends and PSE begins

The expert puts the DSO limit at about 50–60 MW and PSE from about 100 MW, depending on the GPZ. The app assumes the
110 kV DSO network carries up to about 150 MW (`target.large_campus_mw: 150`). The team's own plan is 50–100 MW by
2029 for a first phase, then 200–300 MW and more from PSE.

- Owner decision: lower `large_campus_mw` (for example to 100) and/or show a "druga faza z PSE" line on the card
  (distance to a 220/400 kV node next to the phase-1 grid path).
- Note: a 400–600 MW target (the Warszawa-Bielany case) is above the brief's 500 MW hyperscale cut-off.

#### B4 analysis and proposal (06.12.2026; awaiting the owner's decision)

**Where the threshold acts.** `large_campus_mw` is compared with the project target, not with the site's land:

- Scoring (`pipeline/dclh_pipeline/scoring/engine.py`, `_is_large_campus`): `target.target_mw > large_campus_mw`. When
  true, every site gets the "Duży kampus (cel X MW > Y MW): potrzebny węzeł 220/400 kV" flag, `sites.large_campus`, and
  the "Węzeł 220/400 kV PSE w pobliżu" item doubles its weight (`GRID_NODE_MAX` 10 → `GRID_NODE_MAX_LARGE` 20 raw;
  4,5 → 9 points after the grid weight) with "Duży kampus – to ważny atut / poważna słabość" in its text.
- RTB power workstream (`pipeline/dclh_pipeline/rtb.py`, `_power`): when `project_mw > large_campus_mw`
  (`project_mw = min(area × 6, target_mw)`) and no 220/400 kV node is within `rtb.node_220_400_km` (25 km), the
  card adds a yellow line "Projekt X MW wymaga węzła 220/400 kV w promieniu 25 km".
- Not used by: the profile verdicts (`verdict_built`, `verdict_container`, `profiles.py`), the container `grid60` tier,
  the prefilter or the hard filters. Web and API only pass the stored `large_campus` flag through (list filter "duży
  kampus").

**Measured on production (read-only, 06.12.2026).** Active (not excluded) standard sites: 37 342; small sites: 47 631.

| Question | Result |
|---|---|
| Sites, flags or verdicts that change if `large_campus_mw` goes 150 → 100 (with `target_mw: 60`) | **0**: 60 is below both, `project_mw` never exceeds 60, and verdicts do not read it |
| RTB power colour changes from the 25 km node rule | **0** today in any case: `power_evidence` has no rows, so power is already capped at yellow ("Bez wydanych warunków…") |
| Standard sites with a 220/400 kV node ≤ 25 km | 25 401 of 37 342 (**68,0%**); ≤ 10 km: 5 480 (14,7%); median 20,6 km |
| Same, by land capacity | < 100 MW 66,0%; 100–150 MW 66,6%; 150–300 MW 68,3%; > 300 MW 69,1% |
| Same, among the best sites | score ≥ 60: 987 of 1 116 (88,4%); top 100 by score: 92 |
| Small (container) sites with a node ≤ 25 km | 24 044 of 47 631 (50,5%); median 24,7 km |
| Node distance missing | 0 sites (the node layer covers all) |

**Side finding (data, not B4).** 23 950 active standard sites (and 32 513 excluded ones) still have `large_campus =
true` and the "Duży kampus" flag, with the node item at 9 points instead of 4,5. They were scored on or before
12.11.2026, before PR #179 moved the rule to `target_mw`; rows scored later are correct. A full re-score fixes it
(writes to production, so the owner's yes first). This, not the threshold, is what users see today.

**Options.**

- (a) Lower `large_campus_mw` to 100. Zero effect on today's data (target 60 MW). It only matters once `target_mw`
  goes above 100; then every site gets the flag, the doubled node weight, and the RTB node requirement. It aligns the
  config with the expert's "PSE from about 100 MW". Note the comparison is strict: a 100 MW target with a 100 MW
  limit is still not a "duży kampus".
- (b) Card line "Druga faza z PSE" (information only, no points): next to `project_mw` and the spare land, "Najbliższy
  węzeł 220/400 kV: X km" with `source_id` `osm_power`, `as_of` and `confidence` `estimated`, plus the honest caveat that
  PSE reports no free load capacity at existing nodes. The fact already exists (`dist_node_220_400_km`, in the RTB
  facts and the score item), so this is a small UI/API change. It answers the team's plan (phase 1 50–100 MW from the
  DSO, phase 2 200–300 MW from PSE) on every card without changing any ranking. With 68% of sites inside 25 km it
  does not filter much; the value is in the number, and a "≤ 25 km" tick would be noise.
- (c) Both.

**Recommendation: (c).** (b) is the change users will see and it is safe because it scores nothing. (a) is a
one-line config change with no effect today that keeps the threshold right for the day the team raises
`target_mw` for phase 1. Do the re-score from the side finding first (or together), otherwise most cards keep the
stale "Duży kampus" flag whatever the threshold says.

**Hyperscale.** The brief cuts off at 500 MW ("hyperscale projects above 500 MW" out of scope) and the non-goals say
"No hyperscale (>100 MW) screening", which contradicts the 60–150 MW sweet spot and the team's 200–300 MW phase 2.
The Warszawa-Bielany case (400–600 MW) straddles the 500 MW line. Proposal: treat 500 MW as a soft label, not an
exclusion (nothing in the code excludes by MW today; sites above 300 MW of land capacity already make up 14 531 of
the 37 342), fix the ">100 MW" non-goal wording to ">500 MW", and handle 400–600 MW cases as manual expert work.

### B5 (medium, M each): new layers to consider

- **Private grid operators (OSDP)** built for renewables, which may supply or back up a data centre. Needs a source:
  URE's list of operators is a first lead.
- **Large PV farms** as co-location sites (a grid built for PV can become an operator grid; energy sale is a separate
  deal; PV cannot be the only source). The OZE cluster bonus already uses OSM; a "PV farm ≥ 50 MW nearby" fact could
  reuse it.
- **Choczewo**: the offshore wind connection; the expert thinks capacity there exists. A watch-list region rather
  than code.

**Source spike done 06.12.2026** (details, URLs and HTTP answers in `docs/SOURCES.md`, "B5 spike"). Proposals, each
waiting for the owner's yes:

1. **Large PV farm nearby (build first, S).** Fact `dist_pv_farm_50mw_km`: distance to the nearest OSM solar plant
   with `plant:output:electricity` ≥ 50 MW (or outline area × `SOLAR_MW_PER_HA` ≥ 50 when untagged), with its name and MW
   in the card text. Source `osm_power` (already loaded), `confidence: estimated`, `as_of` = extract date. Work: let
   `osm_res` read `power=plant` **relations** too (the 18 tagged farms ≥ 50 MW in Poland are multipolygons it skips
   today; this also fixes the existing OZE cluster for them), then one nearest-point fact. Informational first (RTB facts);
   score it only after the owner sets a distance, and never as a power source on its own.
2. **Private operators (OSDP) (M, partly manual).** URE's register (`api.ure.gov.pl/api/operatorelectricitysystem/xml`)
   lists 197 electricity OSDs but no area; the area (gminas, voltage) sits in each licence PDF. Proposal: a connector
   that reads the register, downloads the licence PDFs politely (25 requests/min limit), extracts section 1 (miejscowość,
   gmina, powiat, voltage) and places each operator on its PRG gminas. Fact `osd_private_110kv_in_gmina` (name and
   voltage of private OSDs whose licence area covers the site's gmina; informational). On 06.12.2026 the PDFs gave an area for 154 of 197 and 110 kV for 37; parsing gmina names
   out of free text needs a hand-checked table for the 37 (S), a parser for all (M). Most 110 kV private OSDs are heavy
   industry, not renewables, so the more useful output may be a "własna sieć 110 kV (OSD)" flag that strengthens
   `powered_brownfield`. Store only names with
   a legal form (no NIP, REGON or addresses). Side find: URE's closed distribution systems (21, with a text address) are
   a lead list for powered brownfields; check them by hand, no connector.
3. **Choczewo: watch-list note, no new layer.** The 400 kV station is built (July 2026) and already in the OSM grid with
   its lines, so `dist_node_220_400_km` covers it; PSE's `pse_odb` list already shows several 390–800 MW **load**
   conditions issued at Choczewo, Krzemienica and Gdańsk Przyjaźń in 2026, so others are already queuing there.
   Action: one line in the RTB note for Pomorskie sites ("rejon Choczewa: nowa stacja 400 kV PSE, kolejka odbiorców
   ODB") or nothing; add Krzemienica by hand to `pse_planned_station_coords.csv` only if PSE lists it as a planned load
   station.

### Confirmed by the call (no change needed)

- Powered brownfields are worth detecting (the former steelworks at Bielany drew about 1 TWh a year).
- Fibre is good along the German border, which matches the SIIS fibre layer.
- Nobody can see from public data how much capacity is promised in issued but unconnected conditions: keep the
  "proxy, not a promise" wording.
- The full process cannot be automated; DC Hunter is the 15–30 minute desktop screen before the expert's case work.

## Handoff 07.12.2026: RCN price units, OSM grid map link (plan of 07.12.2026)

Two PRs: A (RCN prices, data bug, first) and B (grid map link). The OSM cadence is a report only.

### A. RCN price comparables: diagnosis (done 07.12.2026, read-only)

The card for `site-95bad491aa77` (Kąty Wrocławskie, powiat 0223) shows agricultural median 0,02 zł/m². Two bugs in
`pipeline/dclh_pipeline/sources/rcn.py` (`transactions_frame`), checked against the 01.12.2026 snapshot of powiat 0223
and a live WFS sample around the site:

1. **Area unit (main cause, factor exactly 10 000).** `NIER_POW_GRUNTU` and `DZI_POW_EWID` are read as hectares
   (`*_area_ha`), and `comparables.price_per_m2` multiplies by 10 000. The WFS sends no unit (`DescribeFeatureType`:
   plain `double`, no `uom`), and the unit **differs by powiat**: over the latest snapshots of 269 powiats, 167 send
   hectares (`0.1278`), 98 send square metres (`1092`), 6 mix both across years. Powiat 0223 is all m²
   (199 052 integer values, 0 decimal). So m² powiats are 10 000 x too cheap; ha powiats are right today.
   The same mistake disables the area filters there: `min_area_ha_agricultural: 0.5` compares against 895 "ha" that is
   really 895 m², so building plots tagged `gruntyRolne` flood the agricultural group. That is why the median, once
   multiplied back, would be about 200 zł/m² rather than a farmland price.
2. **Multi-parcel and multi-property transactions take the first feature only.** Price and area come from
   `first["nier_price"]` and `first["nier_area_ha"]`, but each feature carries the figures of its own property (or of
   its own parcel), `NIER_CENA_BRUTTO` is often empty, and the whole-deal price sits in `TRAN_CENA_BRUTTO`, which we do
   not read. `NIER_RODZAJ` and `NIER_UDZIAL` also come from the first feature only, so a deal of one built and one
   unbuilt property can pass as undeveloped land. In the sampled snapshots 29 % of transactions have several parcels and
   24 % of those differ in `NIER_*` between features.

Worked examples (powiat 0223, within 10 km of the site, raw → ours → correct):

| tx (prefix) | type | raw | ours | correct |
|---|---|---|---|---|
| `1db27114` 26.01.2024 | agricultural, 1 parcel | `NIER_CENA_BRUTTO` 840000, `NIER_POW_GRUNTU` 1622, `DZI_POW_EWID` 1622, share 1/1 | 840000 / (1622 x 10⁴) = 0,05 | 1622 m² → 517,88 zł/m² (a building plot: under 0,5 ha, so left out of the agricultural group once the unit is right) |
| `fb6395da` 14.10.2024 | other, 1 parcel | 92250, 895, 895 | 0,0103 | 103,07 zł/m² |
| `fe0d058f` 12.09.2024 | multi-parcel (2) | features: (`DZI_POW_EWID` 541, `DZI_CENA_BRUTTO` 10000, `NIER_*` 541/10000) and (1048, 490000) | 10000 / (541 x 10⁴) = 0,0018 (second parcel ignored) | 500000 zł / 1589 m² = 314,66 zł/m² (sum of both; live `TRAN_CENA_BRUTTO` is 500000) |

Still to do: compare these three in the geoportal RCN viewer (manual, browser).

Result of the new parser on live data around the site (07.12.2026, 12 km box, before deploy): agricultural 96 sales,
p25 7,83 / median 58,43 / p75 223,99 zł/m², `verified`; other 17 sales, 378,67 / 419,30 / 702,49 zł/m². Of 34 023
deals in the box, 215 (0,6 %) have an area matching neither unit and 44 no price.

### A. Fix (PR A)

- **Connector (`sources/rcn.py`).** Read `TRAN_CENA_BRUTTO` too (not personal data; add to `KEPT_FIELDS`). Keep each
  parcel's polygon area in m² from the geometry already parsed in `_centroid` (`parcel_geom_m2`).
- **Unit per parcel, from the geometry.** For `DZI_POW_EWID` pick the unit (m² or ha) whose value is closer, on a log
  scale, to the polygon area, and require it within a factor of 2; otherwise the parcel's area is unknown and the
  transaction is dropped. Apply the same unit to that feature's `NIER_POW_GRUNTU`. This handles the 6 mixed powiats and
  needs no per-powiat table. Rename the parsed fields to `*_raw` so nothing calls them hectares before conversion.
- **One figure per transaction.** Price = `TRAN_CENA_BRUTTO`; if empty, the parcels' `DZI_CENA_BRUTTO` summed when
  every parcel has one; else drop. Area = sum of distinct parcels (after units). Comparable only when **every** feature
  is `nieruchomoscGruntowaNiezabudowana`, free market, and share 1/1 on every feature that states one (empty everywhere
  → drop, as today). Drop a transaction whose largest `NIER_POW_GRUNTU` exceeds the parcel sum by more than 5 %: some
  of its parcels are outside the powiat, so the price covers land we cannot see.
- **Import (`rcn_import.py`).** Delete the powiat's rows before the upsert, in the same transaction: an upsert alone
  would keep today's wrong rows for transactions that the new rules drop.
- **Sanity guard.** New `rcn.sanity_agri_median_zl_m2: [0.5, 500]` in `config/scoring.yaml` (`RcnParams`). Each
  `import_rcn` job computes its powiat's agricultural median (≥ 0,5 ha, last `months`, at least `min_count`) and fails
  loudly before writing (`RCN powiat 0223: agricultural median 0,02 zł/m² outside 0,5–500`). The unit differs per
  powiat, so a per-powiat check catches what an AOI-wide median would average away. `dclh rcn-check` prints the
  AOI-wide and per-powiat medians and exits non-zero on the same bounds, for after the full rebuild.
- **Unchanged:** `source_id` `rcn`, `as_of` from the snapshot, confidence rules, no score impact.
- **Tests** (unit, fixtures built like the live features): agricultural in m², agricultural in ha, other, multi-parcel
  (sum of parcels, `TRAN_CENA_BRUTTO`), mixed built and unbuilt (dropped), parcel area that matches neither unit
  (dropped), incomplete deal (dropped), guard fails on 0,02 and on 900, guard passes on 25. Existing comparables tests
  keep their hectare inputs.
- **Rebuild.** All snapshots must be fetched again (they hold no polygon area): `dclh enqueue import_rcn --payload
  '{"all": true}'` after deploy, outside 01:00–05:00. The first full import took most of a day with GUGiK outages;
  failed powiats are re-queued as before. No rescore.
- **Check.** Card of `site-95bad491aa77`: medians in range and the three examples match the viewer. Type an asking
  price on one site (e.g. 60 zł/m²) and confirm `asking_outlier` is false; then 2000 → true; then clear it.
- **Docs.** `docs/SOURCES.md` `rcn` entry: fields used, units (none sent, inferred per parcel from the polygon), what
  was wrong. `docs/STATUS.md` after deploy, with the new 0223 medians and the count of dropped transactions.

### B. Grid map link (PR B)

- `web/src/lib/gridMap.ts`: `gridMapUrl(lat, lon)` → `https://ebin.josm.pl/electricity/#13/{lat}/{lon}` with
  `toFixed(4)`; `null` when either is missing, not finite, or ≤ 0 (the AOI is all positive). Unit test: rounding
  (51.04244 → 51.0424, 16.88545 → 16.8855 or as `toFixed` rounds, pinned in the test), missing, NaN, negative.
- Placement: the card has no separate grid note; the grid section is the "Sieć" group of `Protokol`. Add an optional
  `gridFooter` slot to `Protokol`, filled only by `SiteCardPage`, rendered at the end of that group: link
  "Zobacz sieć elektroenergetyczną na mapie (OSM)" (`target="_blank"`, `rel="noopener noreferrer"`), and under it in
  small muted text: "Mapa społeczności OpenStreetMap. Te same dane co w ocenie sieci, mogą być nowsze niż nasza kopia
  z {dd.mm.rrrr}." The date is the newest `as_of` among the card's items or features with `source_id` `osm_power`;
  without one the sentence ends at "nasza kopia".
- Plain outbound link: nothing fetched, no tiles, no embed. Component test: link and hint present with the date; no
  link without coordinates.

### Report: OSM refresh cadence (no change made)

- `config/sources.yaml` says `osm_power: cadence: weekly`, but **nothing schedules it**: `infra/crontab` has no OSM
  job, the nightly `plan_searches` only reads the saved snapshot, and the last fetch is 12.10.2026 (8 weeks old). The
  refresh is manual (`dclh fetch osm_power`, `docs/RUNBOOK.md`).
- Proposal: a weekly job `refresh_osm_power`, Sunday 06:00 Warsaw (after the search window, before the 10:00 plan
  register job): check Geofabrik's `.md5` and stop if unchanged; otherwise fetch (~2 GB, a few minutes), parse (three
  passes, peak memory on the 3 GB VPS to watch), reload the grid tables and layers, then rescore. Load: one 2 GB
  download a week; the parse and rescore durations are not recorded yet and should be timed on one manual run before
  the job is added. Owner's call.

## Backlog from the grid expert meeting (07.12.2026, plan of 07.12.2026)

Source: the team's notes of a meeting with a grid-connection expert about the Bielany (Warszawa) and Sieroszowice
(Polkowice) connections. What the expert said that matters for the app:

- Lack of capacity **for a load** is rare; at most something has to be built. (The expert also said the published
  tables are for generation; B1 already checked that all three DSO tables we read are load tables, so no rewording.)
- A cable is formally easier than an overhead line (public-purpose investment, no environmental decision; pylons need
  one, plus probably WZ) and only somewhat dearer. Reference: 1,5 km of 800 mm aluminium cable cost about 10 mln zł
  (about 6,7 mln zł/km); copper about four times that.
- High-voltage connection conditions take **150 days** (PSE or DSO alike). Building takes 6–12 months; permits and
  planning are the real delay; cable length moves the date by a few months. Power by 2029 is unlikely for new sites.
- For data centres from about 200 MW: search within **10–15 km of large PSE stations**, excluding Natura 2000.
  Rate the connection point by: two-sided supply of the PSE station (full backup from a separate bay), room for a new
  bay on PSE land, and how hard the cable route out is (built-up land, Natura 2000, environmental limits).
- A station where many **generation** conditions were issued (Polkowice: 200 and 180 MW sources) welcomes a large load.
- Being next to a power plant (Pątnów, Adamów, Konin) is not a merit on its own.
- GPZ backup shows in its layout (H4, H6: a bus coupler switches to the other section).
- Process: desktop screen of 10–50 sites, then about 5 for manual expert work. Matches `top_picks`.

Items, in the order they can run. C1–C3 touch separate files and run in parallel sessions; C4 and C5 wait.

### C1 (high, S): calculator: cable cost and connection timing (also closes Task 7)

- `connection_cost.cable_pln_per_km` (default 6 700 000, under `verified: false`). The "Budowa linii" block shows a
  range: overhead line (`line_pln_per_km`) to aluminium cable (`cable_pln_per_km`), with one sentence that a cable is
  formally easier (no environmental decision). Copper is mentioned in text only.
- New "Harmonogram" block: conditions 150 days (`connection_timing.conditions_days`), build 6–12 months
  (`build_months_min/max`), plus a note that permits and planning usually take longest and route length adds months.
  No date promises: "orientacyjnie", "wymaga weryfikacji".
- Same figures in web, API (`/api/config/scoring`) and MCP `connection_costs`; parity test extended.
- Done when: the card and `connection_costs(site_id=…)` show the same range and timing; tests cover both.
- Shipped (07.12.2026): `connection_cost.cable_pln_per_km` and a `connection_timing` block in `scoring.yaml`
  (served by `/api/config/scoring`). The card's "Budowa linii" shows "ok. X–Y zł" (line → Al cable) and a cable note;
  a new "Harmonogram" block shows 150 dni / 6–12 mies. `connection_costs` returns `line_build.pln_cable` and `timing`
  (with or without a `site_id`); `test_mcp_costs.py` checks both against the web constants. Not in the RTB annex.

### C2 (high, M): search near PSE stations

- New filter "max distance to a 220/400 kV node" (`max_node_km`) on the site list (API + web filter, Polish label
  "Węzeł 220/400 kV PSE do X km") and on MCP `search_sites`, `top_picks`, `sites_near`, `verdict_counts`. Uses the
  existing `dist_node_220_400_km` fact; sites without the fact are left out when the filter is set. Natura 2000 is
  already a hard filter / deal killer, so nothing new there.
- MCP tool description: suggests 10–15 km for 200 MW+ projects.
- Done when: API, web and MCP give the same counts for the same filter (test), and the filter is off by default.
- **Built 07.12.2026** (migration 0022): the fact is copied to a plain column `sites.dist_node_km` (written by the
  search, backfilled for `standard` rows), because the JSON read took 12,7 s on production and an expression index
  was not used. Web URL key `wezel`; MCP results echo `max_node_km`. Details in `docs/STATUS.md`.

### C3 (medium, M): RTB power workstream: expert checklist, PV farm fact, power-plant audit

- Power workstream of the RTB card/annex gets fixed "do weryfikacji" lines (no points): two-sided supply of the
  nearest PSE station and a separate bay; room for a new bay on the station plot; cable route out of the station
  (built-up land, Natura 2000); GPZ layout (H4/H6, bus coupler).
- Build B5.1: fact `dist_pv_farm_50mw_km` (OSM `power=plant` relations too), informational, with the farm's name and
  MW, and the expert's note that a station with many generation connections welcomes a large load.
- Audit: confirm no score item rewards proximity to a conventional power plant as such; report, change nothing
  without the owner.
- Done when: the RTB card and annex show the checklist and the PV fact with `source_id`, `as_of`, `confidence`; unit
  tests cover a site with and without a PV farm in range. No production rescore without the owner's yes.

**Built 07.12.2026 (C3 PR):**

- `rtb.py` `_power`: four fixed "Do weryfikacji: …" lines (`POWER_CHECKLIST_PL`) after the evidence lines; no source,
  no status. `_pv_farm`: the nearest PV farm of 50 MW or more is named with its MW and distance when within
  `PV_FARM_NOTE_KM` (20 km), with the expert's note ("Stacja z wieloma przyłączonymi źródłami zwykle chętnie przyjmie
  duży odbiór") and "PV nie zastąpi zasilania z sieci"; farther away only its distance; no status either way.
- `osm_res.read_res` reads `power=plant` multipolygon relations (outer minus inner rings, a ring may span several
  ways); the cut filter adds `r/power=plant`, so the first load after deploy builds a new `res-*` cut. Facts
  `dist_pv_farm_50mw_km`, `pv_farm_50mw_name`, `pv_farm_50mw_mw` (`osm_power`, `estimated`, `as_of` = extract
  date), three rows in the RTB facts table. Not a score item.
- Side effect, as planned: the OZE cluster (`bonus_res`) now sees multipolygon farms, so a site near one can gain
  `bonus.res_cluster_pts` at its next search. Stored scores do not move until then.

**Audit: does any score item reward a conventional power plant as such? (07.12.2026, read-only, nothing changed)**

No item detects or names a conventional power plant. Three items can still pay out near one, indirectly:

1. `grid_brownfield` (`powered_brownfield_bonus`, 15 points): an OSM industrial area within 200 m of the site
   with a 110 kV substation whose named operator is not a DSO, PSE or rail. Generation companies (ZE PAK, Enea
   Wytwarzanie, PGE GiEK) are deliberately "foreign" (`model/grid.py`), so the site of a **working** plant
   (Pątnów, Adamów, Konin) qualifies the same as a closed one. The brief means closed or underused sites; the code
   cannot tell. This is the one place where "next to a power plant" earns points. Options for the owner: leave it
   (the RTB checklist and the expert's view are on the card), or exclude operators of working plants by name
   (a short hand list), or require a closed/disused tag. Rescore needed for any of them.
2. `grid_node` (10 points, 20 for a large campus): any substation with 220 kV or more counts as a node, whoever
   owns it. A plant's own 220/400 kV switchyard therefore counts as a PSE node. Next to the big plants there is
   usually a PSE station as well, so the effect is small, but the item rewards the voltage, not PSE ownership.
3. `grid_proximity`: generator-class stations (`substation=generation`, names with "elektrownia", "GPO", "PV")
   earn nothing, but a plant switchyard with no tags is `unknown` and earns `unknown_station_weight` of the points.

Items that do not reward a plant: `grid_other_station` (0 points, context only), `bonus_res` (wind and solar only),
`grid_n1` (counts 110 kV lines, which do run out of plants, but that is a real second feed).

### C4 (decision): weight of "Opublikowana moc"

The expert's "a load rarely lacks capacity" supports the B1 proposal to scale the item as `2,25 × min(MW / 60, 1)`
(or to lower it further). Changes rankings on production and needs a rescore: owner's call.
- **Decided 07.12.2026 (owner): scale.** The item now earns `bonus × min(MW / target_mw, 1)` (target 60 MW). Production
  rescore with `dclh rescore-all` after PR #207 (writes only changed rows).

### C5 (later, M–L): cable route difficulty proxy

After C3 (same feature files): share of built-up / residential land and Natura 2000 in a corridor (for example 200 m)
along the straight line from the nearest operator GPZ or PSE node to the site, as an informational fact first. A
cheaper step towards Task 8. Data: OSM landuse and buildings or BDOT10k, to be checked.

### Manual (no code)

- The expert shared a map of the grid at all voltages (said to be about 99% reliable). Find out what it is and its
  terms of use before considering it as a source.

## Backlog from the grid expert meeting (10.12.2026, plan of 10.12.2026)

Source: the Wispr Flow recording of the team's meeting with a grid-connection expert (half a career issuing
connection conditions, half on the applicant side) on 10.12.2026. Next meeting: Tuesday 15.12.2026, 13:30.
Classified by a product council (product manager, investment project manager, land hunter, CPO) on impact, effort
and feasibility, with data coverage measured on production the same day (read-only).

What the expert said that matters for the app:

- **Time is the deciding factor.** Most investors buy at RTB4 (MPZP, power, environmental decision) or with a
  building permit. The team's success: show this year a site where building can start in 2027 or 2028.
- **Lead times are the same for 110 kV (DSO) and 220/400 kV (PSE).** Design and permits about 1 year; an MPZP change
  up to 3 years; cable 1,5 years, power transformer 2 years, switchgear 1,5 years. Two years from conditions is "very
  little"; faster only with Chinese substitutes, which an investor may not accept. Physical building is a few months.
- **From about 100 MW go to PSE.** Outside Warsaw the team now targets 200–300 MW (search range about 50–500 MW).
  A DSO first phase plus a PSE second phase means two separate stations, each with full backup; tens to hundreds of
  mln zł more, and no time saved. An 80 MW connection cannot be grown to 300 MW (current transformers work within
  about ±20% of rating); it is a rebuild. For a 200–300 MW plan the expert would go to PSE from day one.
- **Zero published capacity is an economic limit, not a technical one**; an investment can fix it within a few years.
- **PSE shares bays**: two to four customers can connect to one outgoing bay, so a station without a free bay is not
  a dead end. PSE's "available capacity" document lists only planned stations, not real headroom.
- **Picking a PSE station:** about 110 of them; prefer recently modernised ones and regions with much wind (and PV),
  where a large load improves power flows. Krajnik (400/220 kV) can give backup from different sections; 20 km of
  line is a small cost against the whole investment.
- **Tier backup:** a data-centre investor may want backup from a completely different source, not a second circuit
  of the same GPZ.
- DSO networks with large capacity are still worth keeping (around Kozienice, Płock, Słupsk, Szczecinek).

### Data coverage on production (10.12.2026, 37 923 active standard sites)

| Fact | Coverage |
|---|---|
| `zoning` | `unknown` 29 801 (79%), `other` 6 654, `procedure_in_progress` 1 025, `plan_ogolny_SG` 427, `mpzp_production` 16 |
| `power_evidence` rows | 0 |
| `closed_switchyard_nearby` true | 142 (2 with score ≥ 60) |
| `dist_second_gpz_km` present | 581 (the rest get it at the next search of their powiat) |
| PSE operator nodes (`NODE_220_400`, `operator_gpz`) | 113 |
| Sites ≥ 35 ha (fit 200 MW at 6 MW/ha) | 20 887; within 15 km of a 220/400 kV node 6 003; of those with any zoning signal 352 |
| `lines` 110 kV+ | 16 105, none with `operator` or `circuits` stored |

### Classification

Scale 1–5 (effort: 1 = little work; feasibility: 5 = data fully available).

| # | Item | Impact | Effort | Feasibility | Class |
|---|---|---|---|---|---|
| D1 | Realistic connection timing (done 11.12.2026) | 4 | 1 | 5 | Must have |
| D2 | Grid path by project size (DSO vs PSE), 200–300 MW profile | 5 | 3 | 4 | Must have |
| D3 | Time to power, v1 (year range per scenario) | 5 | 3 | 2 | Must have (v1 only) |
| D4 | Closed PSE switchyard: shared bays (done 11.12.2026) | 1 | 1 | 5 | Nice to have (ship with D1) |
| D5 | Tier backup: second independent station | 3 | 1 | 3 | Nice to have |
| D6 | PSE station attractiveness | 3 | 2–3 | 2 | Nice to have (RES and hand table) / Future (bays) |
| D7 | Line description in the map popup | 1 | 2 | 1 | Future |

Order: D1 with D4 in one small PR, then D2, then D3. D3 waits for the expert's thresholds (Tuesday 15.12).

### D1 (must, S): realistic connection timing (done 11.12.2026)

Today the card's "Harmonogram" (`connection_timing`: conditions 150 days, build 6–12 months, from C1) understates
the path: the build months are only physical work.

- Add to `connection_timing` (all `verified: false`): `design_permits_months` 12, `mpzp_change_months_max` 36,
  `transformer_lead_months` 24, `cable_lead_months` 18, `switchgear_lead_months` 18.
- "Harmonogram" text: conditions → design and permits (parallel to equipment orders) → build; critical path is
  usually the transformer; an MPZP change adds up to 3 years; the same for DSO and PSE; "orientacyjnie, wymaga
  weryfikacji". Same figures in web, `/api/config/scoring`, MCP `connection_costs` and the RTB annex.
- Done when: the parity test covers the new keys and the card no longer suggests power within about 1,5 years.

### D2 (must, M): grid path by project size

> **Superseded by E5 (owner, 19.12.2026): the third profile is "Kampus PSE 100+ (beta)" (`pse100`), not "Kampus PSE
> 200–300 MW".** The `large_campus_mw` 100 decision below stands; the profile bullet, its node-within-15-km rule and
> the `rescore-all` done-when no longer apply (the new profile needs only `backfill-node-id` and `reprofile`).

- Owner decision on B4 option (a), backed by this meeting: `large_campus_mw` 150 → 100.
- A third investor profile (next to DC budowane and DC kontenerowe), working name "Kampus PSE 200–300 MW":
  `target_mw` 250 (configurable), minimum land from `target_mw / mw_per_ha`, a 220/400 kV node within 15 km
  (configurable) as the grid requirement, its own verdict. List filter, MCP `profile` argument and `top_picks`.
- Card text: the spare land (`spare_ha`) is land for a second phase, not grid; a second phase above the DSO limit
  needs its own PSE connection and station. For a 200 MW+ plan: "wniosek od razu do PSE".
- Done when: the profile verdict is computed for all stored sites by `rescore-all` (owner's yes before the
  production run) and API, web and MCP give the same counts (test). Expected pool: about 6 000 sites, about 350 with
  a zoning signal.

### D3 (must, M; v1 only): time to power

Goal: "najwcześniej zasilanie: ok. 2029–2030" on the card and a list filter/sort "start budowy do 2028".

- v1 is a lookup, not a model: scenario = zoning state (`mpzp_production` / `plan_ogolny_SG` /
  `procedure_in_progress` / unknown or other) × grid path (existing GPZ or node within threshold / new line or
  station needed) × power evidence level. Each cell gives a year range from D1's lead times. Thresholds confirmed by
  the expert before build.
- Unknown inputs give a wider range and say why ("plan nieznany: +0–3 lata"); never a single date. Fact
  `time_to_power_years` with `source_id` `dclh_model`, `as_of` = scoring date, `confidence` `estimated` (or `missing`
  when the zoning is unknown).
- Expect most sites to read "nieznane" today (79% unknown zoning, no power evidence). That is the honest answer and
  a reason to fill power evidence for the shortlist.
- Success measure (CPO): in Q1 2027, three sites with a "start budowy do 2028" estimate confirmed by the expert.

### D4 (nice, S; with D1): closed PSE switchyard (done 11.12.2026, penalty lowered 15 to 5; rescore pending)

- `closed_switchyard_penalty` 15: lower it or turn the item into "Do weryfikacji: współdzielenie pola w stacji
  PSE" (owner's call; 142 sites, 2 with score ≥ 60, so rankings barely move). Card text names bay sharing.
- `pse_avail` wording: "planowane stacje PSE, nie dostępna moc".

### D5 (nice, S): tier backup

- RTB power line: distance to a second independent station (the second PSE node, or the second operator GPZ from
  B2's `dist_second_gpz_km`), "do weryfikacji: rezerwa z innego źródła (tier)". Informational, no points.
- Coverage grows as powiats are searched again; no backfill command needed for v1.

### D6 (nice / future, M): PSE station attractiveness

- Nice: per PSE node, wind and PV MW within X km from the existing OSM RES layer (`osm_res`), shown on the node
  popup and in the RTB power workstream.
- Nice, manual: a hand table of the 113 PSE stations (`data/manual/pse_stations_notes.csv`: recent modernisation,
  sections, expert's note, date, source), filled with the expert; imported with `dclh import-manual`.
- Future: free bays and bay sharing per station; no public source known.

### D7 (future): line description in the map popup

The `lines` table keeps only the voltage (no name, operator or circuits), so a richer popup needs a new OSM load of
those tags first. Low value for the effort; revisit with the OSM refresh.

### Outside the app

- The expert's own 400/110 kV station (energised, permits and transformers in place, 20 km of 110 kV line and a
  second GPO to build, about 8 500 ha of land) is a deal lead; it goes to the team's own pipeline, not the app.
- Check whether Płock and Kozienice lie inside the AOI before suggesting DSO sites there.
- Questions for 15.12: the D3 thresholds; going through the 113 PSE stations (D6); whether "nieznane" is an
  acceptable time-to-power answer for the team.

## Raw data and backups in R2 (18.12.2026)

Why: 59 GB disk, about 10 GB free; `data/raw` is 15 GB and grows 0.05 GB per searched powiat. Owner's decision: app and
database stay on the VPS, only data goes to Cloudflare R2 (bucket `dc-land`, EU, private, token scoped to the bucket).

Design (boring tools: boto3 over the S3 API, no new framework):
- `data/raw` stays the working copy, because GDAL (`/vsizip/`, `/vsigzip/`), `zipfile` and `open()` need real paths. R2 is
  the full store, the disk a bounded cache. Same relative keys, so the sha256 content addressing is untouched.
- Write-through in `SnapshotStore` (objects and manifests); read-through where paths are handed out (`latest`,
  `latest_good`, `stored_object`); LRU eviction by mtime, only for objects R2 holds with equal size and sha256.
- Without the four `DCLH_R2_*` variables: local disk only (dev, tests). The secret is a `SecretStr`, never logged.
- Backups: `scripts/backup_db.sh` runs `dclh r2-put` in a one-off container after `pg_restore --list` succeeds; retention
  is a bucket lifecycle rule on `backups/` (30 days).
- One-time `dclh migrate-raw-to-r2`: upload, verify (size + sha256), then trim; refuses during a search.

Steps: 1. code and tests (one PR), 2. deploy in the day window, run the migration, 3. check a night's searches and the
first uploaded dump, 4. lifecycle rule. Risks: R2 outage during a search (the search fails on a missing object; uploads
fail soft and keep the file), first night after migration downloads big BDOT10k zips again (cache 2 GB), R2 token
cannot set lifecycle rules (dashboard fallback documented).

## PSE 100+ mode: a station-first view (draft of 18.12.2026; waits for the accepted instruction)

Status: **plan only, nothing to build yet.** Aleksander's mail of 16.12 ("DC Hunter: tryb PSE 100+ – instrukcja do
akceptacji") asks to implement only after Przemysław Pidek accepts the rules; Aleksander then sends a final version
and expects a feedback report. The instruction itself (a claude.ai artifact) was not readable from here, so the
items below follow the rules quoted in the mail and must be checked against the final text before building.

Rules from the mail:

- From 100 MW, only PSE 220/400 kV stations within **20 km** of the site count; 110 kV alone does not qualify.
- No published capacity at a station does **not** exclude it (PSE publishes nothing for loads).
- Two independent supply lines are required.
- Connection takes at least 3–4 years, for DSO and PSE alike.

Why a station-first view and not just a filter: the filter already exists (`max_node_km`, C2), and 20 km is wide.
On production (18.12.2026) 62 544 of 118 013 sites of 10 ha or more lie within 20 km of a 220/400 kV node (53%).
Narrowing the search to the 20 km rings would halve the list, not make it readable. PSE allocates capacity per
station, so the team decides on a station first and a plot second: the view should rank **stations** and show the
best plots under each. Searching everything costs little (the nightly search already covers it), so the search
itself stays as it is.

Data we have:

- `substations` with `cls = 'NODE_220_400'`: 144 nodes in Poland, 116 tagged as PSE, 101 inside the AOI;
  `station_class` operator_gpz 113, customer 14, generator 7, unknown 10. 61 operator nodes have a site of 10 ha or
  more within 20 km today (the number grows with search coverage).
- Per station already in features: closed PSE switchyard (`closed_switchyard_nearby`), PSE ODB entries
  (`dist_pse_odb_km`), planned PSE load stations (`pse_avail`), RES nearby (D6 idea).
- `lines` has the voltage and `circuits` of each line, so the number of 220/400 kV lines entering a station can be
  counted (OSM, confidence `estimated`).
- `sites.dist_node_km` holds the distance, but not **which** node is nearest.

### E1 (S): nearest station per site

- Migration: `sites.node_osm_id` (nearest `NODE_220_400` of station class operator_gpz, any distance) next to the
  existing `dist_node_km`; index on `node_osm_id`. The search writes it; a one-off backfill uses a KNN (`<->`) lookup
  per site in batches, like the C2 backfill.
- Open point: whether customer and generator switchyards (21 nodes) count as PSE stations. Default: no.
- Done when: every `standard` site with `dist_node_km` has `node_osm_id`, and a unit test covers two stations at
  different distances.

### E2 (M): stations API

- `GET /api/stations?max_km=20&min_mw=100&profile=…`: one row per station with name, voltages, operator, distance
  rules, number of 220/400 kV lines entering it (from `lines`, `estimated`), closed switchyard flag, ODB entries
  nearby, planned PSE station flag, and per station: number of sites in range by verdict, total land of qualifying
  sites, the best N sites (score, area, MW, distance, verdict).
- Ranking (configurable in `scoring.yaml`, `verified: false`): qualifying land in range, then lines entering the
  station (two or more), then the best site's score. A station without published capacity is not penalised; the row
  says "brak danych o mocy (PSE nie publikuje dla odbiorów)".
- Done when: API counts per station equal the site list filtered by `max_node_km` and the same node (test).

### E3 (M): web page "Stacje PSE"

- New route `/stacje`, its own nav tab "Stacje PSE (beta)" (owner, 18.12.2026: a separate tab marked beta, so
  everyone knows it is a test). A block "Założenia trybu PSE 100+" at the top lists every rule the page applies
  (20 km, 100 MW, 110 kV does not qualify, no published capacity is not an exclusion, two lines, 3–4 years, which
  stations count), each read from config, so the page itself shows what the instruction says and what is assumed.
- A table of stations (name, odległość do najbliższej dobrej działki,
  liczba działek ≥ 100 MW w promieniu 20 km, linie 220/400 kV, uwagi) that expands to the site list sorted by
  distance from the station; links to the site card and to the map centred on the station with the 20 km ring.
- Done when: page tests cover an empty state and a station with sites; Polish formatting via `web/src/lib/format.ts`.

### E4 (S): MCP `stations`

- Same rows as E2 for Claude (`top_stations(max_km, min_mw, limit)`), so "które stacje PSE warto sprawdzić?" has an
  answer outside the web. Parity test with the API.

### E5 (S, with the final instruction): mode rules

Decided by the owner on 19.12.2026 (built the same day):

1. **"Two independent lines" = two independent PSE 220/400 kV stations** within `pse100.max_km` of the site ("nikt nie
   pozwoli się wciąć do linii, tylko podłączyć do stacji"). A site attribute: the nearest and the second-nearest
   station (same `station_classes`) and their distances, stored as `sites.node_km`, `node2_osm_id`, `node2_km`
   (migration 0026; `dclh backfill-node-id` fills stored sites). `min_lines` is replaced by `min_stations: 2`. The OSM
   line count stays on the station row as information (estimated), never a rule or a ranking key. `/api/stations`,
   `/stacje` and `top_stations` count per station the sites that have a second station (`two_station_sites`,
   `two_station_ha`); the ranking is `two_station_ha`, `qualifying_ha`, `best_score`.
2. **The mode replaces D2** as the third investor profile `pse100`, "Kampus PSE 100+ (beta)": minimum power
   `pse100.min_mw`, minimum land `min_mw / mw_per_ha`, nearest station ≤ `max_km` and a second independent one
   ≤ `max_km` as the grid rule (none = red with a clear Polish reason, distances not stored yet = "Do weryfikacji"),
   the same net-area blockers as the other profiles, its own verdict (`sites.verdict_pse100`, filled by
   `dclh reprofile`, no `rescore-all`), the list filter and the MCP `profile` argument. `/stacje` reads this verdict.
3. **No "najwcześniej za 3–4 lata" line on site cards** ("tego raczej nie będzie"). The 3–4 years stay only in the
   "Założenia trybu PSE 100+" block.

### Order and report

E1 → E2 → E3 and E4 in parallel → E5 once the instruction is final. No production rescore is needed for E1–E4
(new column and backfill only; backup before the migration). After shipping, send Aleksander the feedback report the
instruction asks for: what was built, what differs from the instruction and why, station and site counts.

## Site feedback: "Zgłoś błąd" on the site card (plan of 18.12.2026)

Owner, 18.12.2026: the team looks at a site (orthophoto, Street View, a visit) and sees that the search got it wrong,
for example the land is already built up. Collect that as structured feedback, one reason plus free text, and use it
to improve the search. No automatic effect on scores in this version: a report is a signal for us, not a verdict.
(Changed 22.12.2026 by the owner: a confirmed `built_up` report removes the site, see STATUS.md.)

### Product design

- **Entry point:** a "Zgłoś błąd" button (icon `Flag`, `variant="outline" size="sm"`) in the card header next to
  the watch and pipeline buttons (`ProjectActions`). Logged-in users only (the card already requires login).
- **Dialog** (the existing `Sheet`/dialog pattern from `components/check`), title "Zgłoś błąd w tej lokalizacji":
  1. "Co się nie zgadza?" — one choice from a radio list (required):

     | code | label (PL) | hint under the label |
     |---|---|---|
     | `built_up` | Teren zabudowany | budynki, hale, magazyny na działce |
     | `land_use` | Inne użytkowanie terenu | las, woda, osiedle, aktywna uprawa, droga |
     | `zoning` | Błędne przeznaczenie w planie | MPZP / plan ogólny mówi co innego |
     | `grid` | Błędne dane o sieci | GPZ lub linia 110 kV nie istnieje albo jest gdzie indziej |
     | `parcels` | Błędne granice lub powierzchnia | działki, kształt, hektary |
     | `restriction` | Pominięte ograniczenie | Natura 2000, powódź, teren górniczy, domy zbyt blisko |
     | `unavailable` | Teren niedostępny | sprzedany, w budowie, inna inwestycja |
     | `other` | Inne | — |

  2. "Opis (opcjonalnie)" — textarea, max 1000 characters, with a counter. **Required for `other`.**
     Placeholder: "np. na ortofoto z 2025 widać trzy hale w północnej części".
  3. RODO notice under the field (brief 9.6): "Nie wpisuj danych osobowych (np. nazwisk właścicieli, telefonów).
     Zgłoszenie można usunąć w każdej chwili."
  4. Buttons "Wyślij zgłoszenie" / "Anuluj". On success: the dialog closes, a short confirmation
     "Dziękujemy, zgłoszenie zapisane" and the card refreshes. On error: a Polish error in the dialog, the input
     stays.
- **On the card after a report:** a small "Zgłoszenia (n)" block under the header badges lists open reports
  (reason label, first 140 characters of text, author email, date `dd.mm.rrrr`, status). The author and an admin see
  "Usuń". Plus a warning badge in the header, `variant="warn"`: "Zgłoszono: teren zabudowany" (the most frequent
  open reason), so the next person sees it before reading the score.
- **Review (admin):** Ustawienia gets a section "Zgłoszenia błędów": a table (date, site link, place, reason,
  text, author, status) with filters by status and reason, a status select per row (`new` → `confirmed` /
  `rejected` / `fixed`) and "Eksportuj CSV" for the analysis. Non-admins see the table read-only.
- **Out of scope now:** reports from the map popup and the list, a link from MCP/Claude, an automatic exclusion or
  score penalty, photos/attachments, e-mail notifications. Candidates for v2 once we see real volume.

### Data model (migration 0024)

```sql
CREATE TABLE site_feedback (
    id          bigserial PRIMARY KEY,
    site_id     text NOT NULL,              -- no FK: the nightly search rewrites `sites` by powiat
    reason      text NOT NULL CHECK (reason IN ('built_up','land_use','zoning','grid','parcels',
                                                 'restriction','unavailable','other')),
    comment     text CHECK (comment IS NULL OR char_length(comment) <= 1000),
    snapshot    jsonb NOT NULL,             -- the site as the reporter saw it, see below
    status      text NOT NULL DEFAULT 'new' CHECK (status IN ('new','confirmed','rejected','fixed')),
    created_at  timestamptz NOT NULL DEFAULT now(),
    created_by  integer REFERENCES users (id) ON DELETE SET NULL,
    resolved_at timestamptz,
    resolved_by integer REFERENCES users (id) ON DELETE SET NULL,
    CHECK (reason <> 'other' OR comment IS NOT NULL)
);
CREATE INDEX site_feedback_site_ix ON site_feedback (site_id);
CREATE INDEX site_feedback_status_ix ON site_feedback (status, created_at DESC);
```

- `snapshot` is written by the API from the `sites` row at report time: `parcel_ids`, `teryt`, `powiat`, `gmina`,
  `area_ha`, `score`, `verdict_built`, `verdict_container`, `scored_at`, the built-up share if the row has one, and
  the centroid in EPSG:4326. Why: `site_id` hashes the parcel set, so a later search can give the same land a new id;
  the snapshot keeps the report usable for analysis (e.g. "how many `built_up` reports had a built-up share under
  5 %?" → tune the threshold from #259).
- The free text is personal-data-adjacent (brief 9.6): it can be deleted entirely (hard delete), and it is never sent
  to outside services.

### API (router `sites.py` plus a small `feedback.py`)

- `POST /api/sites/{site_id}/feedback` (any logged-in user) → 201 with the row. 404 if the site does not exist,
  422 on a bad reason, a text over 1000 characters, or `other` without text. The text is stripped; empty → null.
- `GET /api/sites/{site_id}/feedback` → reports for this site (all statuses, newest first), also for a site that has
  since left the list. `SiteDetail` gains `feedback_open: int` and `feedback_top_reason: str | null` for the badge.
- `GET /api/feedback?status=&reason=&limit=&offset=` → the review table, joined with `users.email`.
  `GET /api/feedback.csv` → the same as CSV (UTF-8 with BOM for Excel, `;` separator).
- `PATCH /api/feedback/{id}` `{status}` → admin only (`admin_user` in `security.py`), sets `resolved_at/by` for a final status.
- `DELETE /api/feedback/{id}` → the author or an admin; 403 otherwise; 204, idempotent on a missing row.
- Regenerate `api/openapi.json` and `web/src/api/schema.d.ts`.

### Tasks

- F1 (S) Migration 0024 + API endpoints + pytest (DB tests): create, each 422 case, 404 site, 401 anonymous,
  snapshot content, delete by author / admin / other user (403), admin-only PATCH, list filters, CSV header and BOM.
- F2 (M) Web: `ReportProblem` dialog + "Zgłoszenia (n)" block + header badge on `SiteCardPage`; labels in
  `web/src/lib/feedback.ts` (one map, used by the card and the review table); vitest: opens, `other` needs text,
  1000-char limit, submit sends the right body, error state keeps input, badge and list render, delete shown only to
  author/admin.
- F3 (S) Ustawienia section "Zgłoszenia błędów" with filters, status change (admin), CSV export; vitest.
- F4 (S) Docs: STATUS.md entry, GLOSSARY.md "zgłoszenie błędu", RUNBOOK one-liner on exporting reports.

Done when: a teammate can report "Teren zabudowany" with a comment from the card on production, the card shows it,
the admin sees it in Ustawienia, can mark it `confirmed` and export it to CSV, and the author can delete it.

### QA path (before and after the production deploy)

**Before the deploy (on the branch):**
1. Fast checks: `uv run ruff check . && uv run ruff format --check . && uv run mypy`, `uv run pytest` **with**
   `DCLH_TEST_DATABASE_URL` set to a throwaway `*_test` database (so the new DB tests run, not skip),
   `cd web && pnpm lint && pnpm typecheck && pnpm test`.
2. `alembic upgrade head` then `alembic downgrade -1` then `upgrade head` on the test database (migration reversible).
3. Local stack (`docker compose -f infra/docker-compose.yml up --build` or the CI compose smoke test) and a browser
   walk-through: log in → open a site card → "Zgłoś błąd" → pick `Teren zabudowany`, type text → send → block and badge
   appear → `Inne` without text is blocked → Ustawienia → change status → CSV opens in Excel with Polish characters →
   delete. Repeat at phone width (390 px). Check the browser console for errors.
4. Regression on the card: watch, pipeline stage + note, power evidence, RTB link, connection cost calculator.
5. CI green on the PR; then merge with `gh pr merge <n> --squash`.

**Production baseline right before the deploy:**
6. Time is outside 21:00–07:00 Warsaw and no job runs (`/zadania` or the jobs table). Record `alembic current`
   (expect 0023), `/api/health`, and that a known site card opens.
7. `scripts/backup_db.sh` (the deploy runs a migration), confirm the dump exists.

**Deploy:** `scripts/deploy.sh` on a clean `main`.

**After the deploy (production):**
8. `alembic current` = 0024; `/api/health` OK; `docker compose ps` all healthy; API and web logs have no new errors.
9. Hard-refresh the browser, open the same known site card: it renders as before (regression: score, profiles,
   map, power evidence, project actions).
10. End-to-end on production: submit a test report (`Inne`, text "TEST QA — usunąć"), see the block and badge, find it
    in Ustawienia, change its status, export CSV, then **delete it** and confirm the table is empty again
    (`SELECT count(*) FROM site_feedback`).
11. MCP still answers (`get_site` on the same site) — the `SiteDetail` change must not break it.
12. Write the result (both QA rounds, what passed, anything skipped) in STATUS.md and in the PR.

Rollback: `scripts/deploy.sh` of the previous `main` commit plus `alembic downgrade 0023` (the table is new, so the
only loss is reports typed since the deploy), or restore the backup from step 7.

## Backlog round of 19.12.2026: plans for the open items

Owner, 19.12.2026: "przygotuj plany dla każdego punktu i zróbmy wszystkie punkty w osobnych sesjach". Open items
after E5 (#270, which replaced the D2 profile) and C3 (which shipped the B5.1 PV farm fact). Each item runs in its own
session and worktree and ends in its own PR. The session refines its section here before coding.

**Rules for every session in this round**

- Informational facts first: a new fact carries `source_id`, `as_of`, `confidence` and moves no score unless the
  section says so. No `dclh rescore-all` on production without the owner's yes.
- Facts on stored sites come from a backfill command run on the VPS between 07:00 and 21:00, in batches of at most
  a few thousand rows per transaction, rows taken with `FOR UPDATE SKIP LOCKED` or in `site_id` order (19.12.2026: two
  backfills and an UPDATE deadlocked on `sites`). Run it with `docker compose run --rm`, not `docker exec` into
  `api`/`worker`, so a deploy does not kill it.
- Migrations: take the next free number from `origin/main` right before the PR; if another PR took it first, renumber
  (merge `main` into the branch, no force-push). Backup (`scripts/backup_db.sh`) before deploying a migration.
- Deploy with `scripts/deploy.sh` (it waits for a running deploy) only 07:00–21:00, with no running or pending job and
  no backfill running (`pgrep -af 'dclh backfill|compose run'`).
- UI text Polish, formats from `web/src/lib/format.ts`; web/API/MCP parity test for every new field.

### R1 = D2 remainder (S): `large_campus_mw` 100 and the phase-2 line

- `config/scoring.yaml` `target.large_campus_mw` 150 → 100 (owner decision, B4 option (a)). Strict comparison stays
  (`target_mw > large_campus_mw`). Zero effect on stored data while `target_mw` is 60: measure it read-only and
  say so in the PR; no rescore.
- Card (RTB power workstream and the site card's power block): a line "Druga faza z PSE" next to `project_mw` and
  `spare_ha`: "Zapas terenu X ha to miejsce na drugą fazę, nie moc. Powyżej ok. 100 MW potrzebne osobne przyłączenie
  do PSE i własna stacja; najbliższy węzeł 220/400 kV: Y km (OSM, szacunek)." For a target above `large_campus_mw`:
  "wniosek od razu do PSE". Reuse `dist_node_220_400_km` / `dist_node_km`; no new fact.
- Fix the brief's non-goal wording (">100 MW" hyperscale) to ">500 MW" in `PROJECT_BRIEF.md` and CLAUDE.md section 2.3.
- Done when: config, card, API and MCP agree (test), the PR states the measured zero effect.

### R2 = D3 (M, v1): time to power. **Skipped (owner, 19.12.2026: "Pomiń D3")**

Not built. The owner's decision of the same day (no "najwcześniej za 3–4 lata" line on site cards) stands; the
plan below is kept for reference only.


Lookup, not a model: zoning state × grid path × power-evidence level → a year range from D1's lead times
(`connection_timing`), never a single date; unknown inputs widen the range and say why. Fact `time_to_power_years`
(`source_id` `dclh_model`, `confidence` `estimated` or `missing`). List filter "start budowy do 2028".
Open before building: (1) on 19.12.2026 the owner decided "no 'najwcześniej za 3–4 lata' line on site cards" for the
PSE 100+ mode; does that also drop D3's card line, or only the PSE wording? (2) The expert's thresholds (meeting of
15.12) are not recorded here.

### R3 = D5 (S): tier backup line

- RTB power workstream: "Rezerwa z innego źródła (tier): druga niezależna stacja PSE Y km (`node2_km`, E5) /
  druga stacja operatora Z km (`dist_second_gpz_km`, B2); do weryfikacji." Missing values say "brak danych" and name
  the backfill or the next search that fills them. No points, no verdict change.
- Same line in the RTB annex export and MCP `get_site`.
- Done when: unit tests for the three cases (both, one, none), parity test API/MCP.

### R4 = D6 nice part + B5.3 (M): PSE station attractiveness

- Per PSE node (`substations.cls = 'NODE_220_400'`): wind and PV MW within `stations.res_km` (default 30 km,
  `verified: false`) from the OSM RES layer (`osm_res`), stored on the station row or computed in `api/dclh_api/stations.py`
  (prefer computed if it stays under 1 s for all stations; else a cached column filled by a command). Shown on
  `/stacje`, `top_stations` (MCP) and the node popup on the map; informational, not a ranking key.
- Hand table `data/manual/pse_stations_notes.csv` (osm_id, name, modernised_year, sections, note, date, source),
  empty template plus `dclh import-manual` support; notes shown on the station row when present.
- B5.3 Choczewo: one line in the RTB power note for sites in Pomorskie within 60 km of the Choczewo 400 kV station
  ("rejon Choczewa: nowa stacja 400 kV PSE, kolejka odbiorców w ODB"), from config, no new layer.
- Done when: station rows carry the RES numbers (test on two stations), page and MCP show them, the CSV imports.

### R5 = D7 (M): line description in the map popup

- `lines` already has `circuits`, `operator`, `dso` columns; check how many rows have them filled (most are empty).
  Load `name`, `ref`, `operator`, `circuits`, `cables` from the OSM extract on the next `dclh fetch osm_power` parse
  (migration for `name`, `ref`), keep `confidence: estimated`.
- Martin tile/function for lines exposes the new tags; the web popup shows "Linia 110 kV „name” (ref), operator,
  2 tory; OSM, szacunek".
- Done when: a parse test on a small OSM fixture fills the tags, the popup test shows them, production coverage
  is reported after the refresh.

### R6 = C5 (M–L): cable route difficulty proxy

- Fact `route_corridor` for each site: straight line from the site to the nearest operator GPZ and to the nearest PSE
  node; in a corridor of `route.corridor_m` (default 200 m) the share (%) of built-up land (BDOT10k buildings /
  OSM landuse residential), Natura 2000 / parks / reserves, forest, and the count of crossings of rail, motorways
  and rivers. `confidence: estimated`, informational on the card ("Trasa kabla do GPZ X: 12% zabudowy, przecina
  autostradę A2 i rzekę"). No points in v1.
- Compute at search time and with a backfill for stored sites; measure time per site first (budget: under 5% of a
  powiat search).
- Done when: unit tests on synthetic geometries for each share and crossing, card text test, backfill timing reported.

### R7 = B5.2 (M): private distribution operators (OSDP) — done 19.12.2026 (`sources/ure_osd.py`, `docs/STATUS.md`)

- Source: URE register `https://api.ure.gov.pl/api/operatorelectricitysystem` (JSON, verified in `docs/SOURCES.md`)
  plus each operator's licence PDF for the area (polite: at most 25 requests/min, cached, raw snapshot to R2).
- Parse section 1 of the licence (miejscowość, gmina, powiat, voltage) and match to PRG gminas; a hand-checked CSV
  for operators with 110 kV (about 37) is acceptable as v1 if the parser is unreliable.
- Fact `osd_private_in_gmina`: names (legal form only: no NIP, REGON or addresses) and voltages of private OSDs whose
  licence covers the site's gmina; informational. A 110 kV private OSD strengthens the `powered_brownfield` note.
- Done when: connector test on saved fixtures, matching test, card line, `docs/SOURCES.md` updated.

## Search funnel: levels 0-2 (plan of 21.12.2026)

Owner, 21.12.2026: check every powiat first and look deeper only at the plots that qualify; more than two levels
where it pays. Measured on production the same day (92 336 active standard sites):

- KIUG (soil) and KIMPZP (zoning points) take about 60% of a powiat search (they run in parallel; e.g. pajęczański
  9 507 s total, KIUG 6 332 s, KIMPZP 5 763 s). They are asked for every kept site not red in every profile
  (88 681 sites).
- KIUG gives only the class III share (penalty 8 points, profile weight 8, never an exclusion). 10 216 sites have more
  than 30% class III; only 53 of them are green or yellow. Class I–II has no source today.
- KIMPZP answered "unknown" for 38 543 of 38 868 sampled sites; 325 useful answers (0,8%), 16 `mpzp_production`. RU
  gives most zoning (about 20 000 sites with an answer).
- 120 of 243 powiats in the AOI have a successful search; 3–4 powiats a night.

Goal: the whole AOI searched in about two weeks, with soil and point zoning for the sites worth it.

### Levels

| Level | What | For which sites |
|---|---|---|
| 0. Powiat order | Rank the never-searched powiats by grid prospects already in the database | All powiats in the AOI |
| 1. Overview | Today's search without KIUG and KIMPZP: parcels, clusters, hard filters, grid, RU, environment, buildings, score, verdicts | All sites |
| 2. Deepening | KIUG soil and KIMPZP zoning points (later: other per-site heavy facts, e.g. R6 route corridor if it costs more than 5% of a search) | Qualifying sites (below) |
| 3. Dossier | The existing RTB checklist, EKW, calls | Manual, unchanged |

### F0 (S): level 0, powiat order (done 21.12.2026, `docs/STATUS.md`)

- `pick_powiats` (`pipeline/dclh_pipeline/powiat_search.py`) orders never-attempted powiats by a prospect score instead
  of by code: PSE 220/400 kV nodes (operator class) in or within 20 km of the powiat, 110 kV GPZ count, powered
  brownfield candidates, industrial land area if cheaply available. Weights in `config/scoring.yaml` (`queue:`),
  `verified: false`. Priority powiats and the RU catch-up slots keep their place; already-searched powiats keep the
  longest-ago rotation.
- One SQL query per plan (no new source). Kolejka (`/api/powiats` `next_up`) and MCP `get_queue` show the same order.
- Done when: a DB test with three powiats orders them by the score, the API and MCP order match, and the PR lists the
  first 16 powiats the plan would take on production.

### F1 (M): level 1, overview without point sampling

- Config `search.sampling: deferred` (default after this PR; `inline` keeps today's behaviour). In `deferred` the
  nightly search passes no `sample_zoning` / `sample_soil` (`powiat_search.search_powiat`), so a powiat takes about
  40% of today's time.
- **Carry-over (must):** `write_sites` deletes and rewrites a powiat's sites. A re-search must keep level-2 facts
  (`soil_class_iii_pct`, KIMPZP zoning) of a site whose `site_id` is unchanged (same parcel set), and re-score with
  them; a changed site loses them (honest: different land).
- "Not checked yet" is not "bad": a site without level 2 shows soil and point zoning as `missing` with a reason
  "nie sprawdzono jeszcze (poziom 2)"; the score must not drop for it compared with a sampled neutral answer, and the
  verdict must not turn to "Do weryfikacji" for missing soil alone (check `profiles.py`; zoning unknown already gives
  manual today, unchanged).
- Done when: tests for deferred vs inline, carry-over on re-search, and the "not checked" wording.

### F2 (M): level 2, deepening job

- New job kind `deepen` with payload `{"site_ids": [...]}` or `{"powiat": "…"}`: runs the existing KIMPZP and KIUG
  samplers (same code, same per-host throttle, both in parallel) for those sites only, then re-scores and re-profiles
  them in place (UPDATE of `sites`, rows in `site_id` order, small transactions), records `detail.depth = 2` and
  `deepened_at`. Writes `site_history` like a search would for changed verdicts.
- **Qualifying sites** (config `funnel:` in `scoring.yaml`, `verified: false`): not red in at least one profile and
  `score >= funnel.min_score` (default 50; about 6 500 sites today), plus every watched or pipeline site, plus a
  site asked for on demand. Already deepened within `funnel.max_age_days` (default 180) are skipped.
- Scheduling: `plan_searches` queues level-1 searches as now; after the last search of the night (or when the queue
  is empty) the worker runs `deepen` for the qualifying sites of the powiats searched that night, oldest first,
  until the window end (`not_after`). A daytime `deepen` for on-demand sites runs at once (it is a few requests).
- On demand: `POST /api/sites/{site_id}/deepen` (any signed-in user; at most N per user per day, config) returns the
  job; the site card shows "Gleba i plan: nie sprawdzono (poziom 2)" with a button "Sprawdź glebę i plan" and the
  job state; MCP gets `deepen_site(site_id)` (acts for the user: on request only).
- Done when: job tests (qualifying set, skip when fresh, update in place, history), API and MCP tests, card test,
  and on production one night of deferred searching plus deepening with measured times and counts.

### Refinements found in the code (F2 session, 21.12.2026)

- "Not checked yet" is already neutral: a site without `soil_class_iii_pct` gets no penalty (`missing_upside=0`)
  and a non-blocking "Brak danych: klasy gleb" check, and the soil weight in `profiles.py` counts 50. So F1 needs
  no scoring change for soil; only the card wording is new. Unknown zoning already gives "Do weryfikacji".
- `deepen` does not rebuild layers. It patches the stored features (`detail.features`): `soil_class_iii_pct`
  and, when KIMPZP answers a plan, `zoning` (source `kimpzp`, `estimated`) plus `planning_path` =
  `mpzp_in_force` when the site has one (what `planning_facts(mpzp_from_kimpzp=True)` does). Then it runs
  `score_site` by today's rules and reprofiles. A site with no KIMPZP plan keeps the RU zoning.
- `detail.depth` (1 or 2) and `detail.deepened_at` are stored in the JSON, no migration. Rows written before
  this with a KIUG soil fact count as level 2 (the soil `as_of` is their date).
- A search that samples inline (`inline`) stamps the sites it asked about with `depth = 2`.
- F1: `search.sampling: inline|deferred` (default `inline` until the switch). `plan_searches` queues one
  `deepen {"all": true, not_after}` job after the night's searches (qualifying sites of the whole AOI by score, so
  a night that leaves time also works off earlier nights' backlog; no per-night powiat list needed). Searches queued
  by `plan_searches` still fill the night first; deepening gets what they leave (a measured night decides whether
  `limit` in the crontab should drop).
- Safety: a chunk with over half of the KIUG points unanswered is refused; two failed chunks fail the job.

### Order, sessions and risks

- F0 is independent (own session). F1 and F2 change the same search and job code: one session, F2's job and
  carry-over first, then F1 switches the default to `deferred` once F2 can fill the gap.
- Risk: sites just under `min_score` never get soil; mitigated by on-demand and by soil weighing at most 8 points.
- Change after the first night (22.12.2026): behind the searches the deepen job got no time (8 searches ran until
  07:07). It is now queued before them, for at most `funnel.night_hours` (2); the searches get the rest.
- Risk: a re-search that changes the parcel set loses level 2 for that site; it is re-qualified at the next deepen.
- Risk: deepening for 6 500 sites at about 8 requests each is about 15 hours of KIUG at 1 request/s; spread over
  nights after the overview, most valuable first (score order).
- R6 (route corridor, running in its own session now) lands as it is; moving it to level 2 is a follow-up only if
  its measured cost per search is above 5%.
