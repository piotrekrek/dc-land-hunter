# DC Land Hunter: build plan

This plan turns `PROJECT_BRIEF.md` into phases with concrete tasks, acceptance checks and risks.
It is a living document: update it when a phase finishes or the plan changes.

Last updated: 22.12.2026 (audit). Plans that were built are in [PLAN_ARCHIVE.md](PLAN_ARCHIVE.md); code comments that cite
"PLAN.md" for the parcel check, the UX steps, the MCP connector or the Rzepin tasks mean the sections there.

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
| Web | React 19, TypeScript, Vite, Tailwind, shadcn/ui (copied components), MapLibre GL, TanStack Query and Table, react-router. pnpm. | Brief. |
| Basemap | OpenFreeMap "dark" vector style (matches the dark UI) (free, no key, OSM data), configurable through `VITE_BASEMAP_STYLE`. The Geoportal orthophoto WMTS is used on the site card. | No paid service. Calm neutral look. |
| API client | `openapi-typescript` generates types from FastAPI's OpenAPI schema into `web/src/api/schema.d.ts`. | Brief: generate the TS client. |
| Jobs | A `jobs` table polled by the worker (no broker). The worker is the pipeline image running supercronic. | Brief. |
| Auth | argon2 password hashes with server-side sessions in an http-only cookie. Phase 4 adds the UI; tables come in Phase 1. | Brief. |
| Contact identity | The User-Agent contact email comes from `DCLH_CONTACT_EMAIL` (env), never hard-coded. | The repo is public. |

## Codex audit (29.12.2026)

Owner's brief of 29.12.2026 after an independent audit. Changes to scoring rules, stored data or production jobs wait for
the owner. Codex drafts (owner, 30.12.2026: merge what fits): #336, #337 and #340 are merged as offline
tools, and the planned-station check of #344. Not merged: #339 (against the decision on published MW below) and the other
two scripts of #344 (`granice` and `sources` replace them).

- [x] Exact pre-filter distances and one owner for a parcel on a powiat border (P1.2, P1.3).
- [x] 110 kV wording: routes counted on a map, never "independent supply" (P1.4). No change of points.
- [f] Job outcome in the API and Zadania (P2.1).
- [f] Job outcome, image commit and host resources in `ssh dclh-qa` (P2.1, P2.3, P2.5).
- [x] Sources: last good snapshot, schedule, request intervals (P2.2, P2.4).
- [f] Read-only reports `sources`, `powiaty`, `scoring`, `top100`, `gpz` (`docs/QA_REPORTS.md`).
- [f] Report `granice`: comparison and command.
- [ ] `granice` measured on real neighbouring powiaty (needs the server's stored EGiB pages).
- [f] Published MW tied to one station (P1.1). Owner's decision 29.12.2026: keep the nearest station **with data**, name it,
  and say when another station is nearer but has no data. No change of points. Stored sites: `dclh backfill-gpz`, **owner decides** when.
- [f] Sites across powiat borders. Owner's decision 30.12.2026: join them. Built behind `search.join_across_powiats` (off);
  **owner decides** when to turn it on, because the nightly searches get longer (`docs/SCORING.md`, "Sites across a powiat border").
- [ ] Offline experiments: net area, no 1 ha parcel floor, 3 ha near Warsaw, heritage layers, planned PSE stations.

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
  30.12.2026: parcels of 12 announced or running projects, checked in ULDK, are in `tests/golden/reference_projects.yaml` (Bełchatów and Jaworzno still have none).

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
- [x] Measure per powiat: EGiB request count, runtime, peak memory. Extrapolate to the AOI and fix the weekly-run plan (R7).
- [x] "Sprawdź działkę" minimal version (pulled forward from Phase 4): one parcel via ULDK → live layers → the same scorer. Fast test of every layer on real land.

Acceptance: one powiat runs end to end on the VPS; the sites list in the app shows real results; the measurements are recorded in STATUS.md.

## Phase 2: Candidates, sites, constraints, scoring v1

Tasks:
- `ru` connector: MPZP designations (P, PU, P/U, U/P, E, infrastructure) and plan ogólny SG zones from the APP GML. Zone codes are checked against the APP schema. `kimpzp` WMS GetFeatureInfo fallback, sampled per candidate.
- Fallback zones from OSM and BDOT10k industrial areas (`zoning=unknown`). Powered-brownfield detection.
- `osm_land` connector (moved from Phase 1, 19.10.2026): landuse and buildings from the same Geofabrik extract. Feeds the fallback zones above and the tile skip for built-up areas in `dclh search`.
- `buildings` table (moved from Phase 1, 19.10.2026): residential buildings from BDOT10k (per powiat), cached, so the housing distance does not need a live request per search.
- **Grid-first seed** (decision 12.10.2026, runs next to the zoning seed): candidate land is every parcel cluster of at least `ha_min` inside the grid buffers (110 kV line ≤ 3 km, GPZ ≤ 5 km, node ≤ 25 km), whether or not a plan exists. Un-zoned or unplanned land gets `zoning=unknown` (30 points, `missing` or `estimated` confidence) and a flag "wymaga zmiany planu"; it can rank but never above a comparable site with production zoning. Seeds are merged by parcel id so a site found twice is scored once, and the seed(s) that found it are stored.
- Re-run the seeds once the Rejestr Urbanistyczny is close to complete (it was not after the deadline of 30.11.2026).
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

**State 22.12.2026:** built, except watches that alert (phase 5) and the WeasyPrint PDF (the site and annex pages print from the browser).

## Phase 5: Monitoring

Tasks: snapshot diffs → events (all nine types), Nowości feed with "mark as seen", watches, weekly digest email (SMTP, Monday 07:00), scheduled runs (Monday 05:00 Europe/Warsaw plus per-source cadence), manual offer CSV import (`kowr` is manual-only, no connector) with template.

Acceptance: two consecutive fixture runs produce the expected events, and a test digest renders correctly.

**State 22.12.2026:** not built. `site_history` and MCP `what_changed` cover new, changed and dropped sites; the Nowości page, alerts and
the weekly e-mail wait for the owner's decision.

## Phase 6: Hardening and deploy

Tasks: Polish VPS, Caddy HTTPS, nightly `pg_dump` to off-site storage (30 days) plus a restore test, RUNBOOK, performance (first paint under 2 s, filter under 300 ms, Lighthouse ≥ 85), axe a11y, final golden-set and manual-review report.

Acceptance: deployed, restore tested, all checks green, no blockers in STATUS.md.

## Risks

| ID | Risk | Impact | Mitigation |
|---|---|---|---|
| R1 | **Source access.** The build environment (Claude Code cloud) cannot reach any Polish public service: its egress policy blocks them. Many of them also block non-Polish IPs. | Phase 0 discovery and all live connector work need a Polish machine. | `dclh discover` is one command that writes a report to commit. Connector tests use recorded fixtures. Live smoke tests run from the Polish VPS. Option: allow the hosts in the cloud environment's network settings (geo-blocking still applies). |
| R2 | EGiB aggregate WFS has gaps (some powiats not federated), limits on features per request, and slow responses. | Missing parcels mean missing sites. | Fetch inside pre-filtered zones only, with bbox tiling, retries and cache. ULDK for single lookups. Report coverage per powiat in the data-quality report. |
| R3 | Rejestr Urbanistyczny is incomplete, also after 30.11.2026, and APP GML zone codes vary. | Zoning shows as unknown for many sites. | Missing plan means "unknown", not "bad". KIMPZP fallback. Monitor RU for `ZONING_NEW` events. |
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
   `two_station_ha`); the ranking is `two_station_ha`, `qualifying_ha`, `best_score` (replaced on
   22.12.2026 by `promising_sites`, `to_verify_ha`, `best_score`; see STATUS.md).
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
