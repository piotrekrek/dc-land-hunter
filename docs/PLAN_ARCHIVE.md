# Plan archive

Plans that were carried out, moved here from `PLAN.md` on 22.12.2026, unchanged. Their unticked boxes were not kept up to
date and do not mean open work.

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

