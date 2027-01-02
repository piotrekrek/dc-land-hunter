# Scoring

Implemented in `pipeline/dclh_pipeline/scoring/` (`score_site(features, config)`, a pure function), following
brief section 6. Defaults live in `config/scoring.yaml` (validated by `ScoringConfig`: weights must sum to 100,
distance ranges must be ordered). 54 tests, including property-based ones.

## How a score is built

1. **Hard filters** (6.1) run first. A site that trips an `exclude` filter is marked `excluded` with the reason in
   Polish, but it is **still scored** so the list can show how good it would have been. A filter in `penalty` mode
   subtracts its `penalty_points` instead. Missing input data never excludes a site (it lowers completeness).
   Since 16.12.2026 (TAK rule: never exclude automatically, the team decides) only flood Q10/Q1, Natura 2000 /
   park / reserve and active mining area exclude; area, forest, soil I–II, heritage and housing are `penalty`.
   A penalty filter that fires is a red flag: first on the card, in `red_flags` of both profile verdicts, which
   it caps at yellow (never "Warto"), and the parcel check never says "warto". After a mode change run
   `dclh rescore-all --write` (since 22.12.2026 it redoes the profile verdicts too; no `reprofile` after it).
2. **Five categories** each score 0–100 internally, then are multiplied by their weight (grid 45, zoning 25,
   land 15, connectivity 5, bonus 10), so the total is on 0–100 and the weights alone decide importance.
3. **Penalties** are subtracted afterwards (floor 0).
4. Every line of the breakdown is a `ScoreItem {points, max_points, confidence, source_id, as_of, explanation_pl}`.

## Confirmed built-up sites (22.12.2026)

Not a scoring rule but an admin's decision: a confirmed "Teren zabudowany" report sets the score and upside to 0
(penalty item `confirmed_built_up`), excludes the site and makes every profile red. A report covers a site when at least
half of the site's parcels were reported, or when the site holds all the reported parcels and they are at least half of
its area. See `pipeline/dclh_pipeline/built_up.py`.

## Lower minimum area near Warsaw (`area_zones`, 16.12.2026)

TAK Partners' investor checklist (v1.6, 15.12.2026) asks for 10 ha net, but 5 ha in Warsaw and up to about 50 km from
its centre. `area_zones` in `config/scoring.yaml` holds such circles (`pipeline/dclh_pipeline/scoring/zones.py`):

- **Centre of Warsaw** = Pałac Kultury i Nauki (52.2317 N, 21.0064 E), in EPSG:2180 `[636979, 486965]`. A standard
  site is in the zone when its **centroid** is at most `radius_km` (50) from that point, straight-line in EPSG:2180.
- In the zone `ha_min` (5) replaces `target.ha_min` for the area filter, the net-area filters (flood, forest,
  mining), the housing clearance and the land size points; the ideal range becomes 5–30 ha. The built profile's
  minimum drops to 5 ha too (container stays at 0.5 ha). Small plots keep their own range.
- `mw_per_ha` (12) replaces the 6 MW/ha density, so 5 ha still carries the 60 MW target (multi-storey building near a
  city). Without it a 5 ha site would show 30 MW and be hidden by every "od 60 MW" filter. `estimated_mw` and
  `spare_ha` follow the zone density.
- The search keeps clusters from the lowest minimum that can apply in the powiat and then holds each to its own zone.
  `search.min_parcel_ha` (1 ha) is unchanged. The list's area filter is off by default (it was 10 ha).

## The free part of a built-up site (owner, 2.01.2027; off)

A cluster with more than 5% under buildings is "Odpada" as a whole, also when empty parcels lie beside the halls. With
`search.split_free_land: true` the search cuts it along parcel borders (`model/free_land.py`):

- Parcels with up to 5% under buildings (`hard.built_up_pct_over`) are free. Their connected pieces of the minimum area become sites
  of their own, with their own area, housing distance and verdicts. The rest is a cluster too, held to the minimum area, so no
  parcel is in two sites.
- Nothing is cut when no free piece is large enough, or when the cluster is a powered brownfield (it is not rejected for its halls).
- The rest does not count as expansion land of the free part.
- A parcel is never divided. An empty parcel can be the yard of the plant next to it, so a free part is never "Warto" and asks for
  a look at the photo (check `built_neighbour`).
- A joined site over the 5% is not made: it would hide the free part again. One that is made with a free part keeps the
  question about the plant (`built_neighbour`).
- A powiat changes at its next search. No migration. Weights and points do not change.
- **Trial** (2.01.2027, a copy of 161,614 sites): of 1,636 built-up sites with enough free land, 898 give a part that is not
  rejected for DC budowane, 79 of them with 60 points or more.

## Sites across a powiat border (on since 31.12.2026)

Each powiat is searched on its own, so land that goes on across the border used to be two sites, or none when both parts were
too small. With `search.join_across_powiats: true` it becomes one site, by the rule used inside a powiat: parts at most 5 m
apart, together at most `target.large_site_split_ha` (80 ha), the smallest pair first, then the usual minimum area.

- Clusters inside a powiat do not change. Only whole clusters are joined, never single parcels.
- A joined site is scored with the area layers of all its powiats. If those of a neighbour cannot be loaded, the land is not joined
  that night. `expansion_ha` and the cable route proxy beyond the searched powiat stay missing or partly covered.
- Its powiat is the one with most of the land. The parts stay stored, excluded, with the reason on their card, so notes and links
  keep working. They come back when the joined site goes.
- A border is joined once **both** powiaty have been searched with the rule on (`border_pieces`), so it fills up over one full round
  of the nightly queue. No separate search of the country is needed.
- **Cost:** for every neighbour that shares a site, the search downloads its BDOT10k package (114 s on average) and the flood,
  mining and plan layers around the shared land.

## Interpretations (the brief does not fix these, so please confirm or change)

The brief gives distances and bonus sizes but not how sub-criteria share a category. These are my choices:

| Category | Sub-criterion | Max (of 100) |
|---|---|---|
| **Grid** | Proximity: the better of "110 kV line ≤ 1 km → 3 km" and "GPZ ≤ 2 km → 8 km", linear in between | 60 |
| | Two or more 110 kV line routes on the map within 3 km (a sign of N-1, not a confirmed second supply) | 10 |
| | 220/400 kV node within 25 km (20 instead of 10 when est. power > 100 MW) | 10 / 20 |
| | Planned PSE load station within 25 km | 5 |
| | DSO-published headroom at the nearest GPZ (signal only) | 5 |
| | PSE ODB entry within 15 km (demand signal) | 3 |
| | Powered brownfield | 15 |
| | Closed PSE switchyard nearby | −15 |
| **Land** | Size: 35 in the ideal 10–30 ha, 25–35 sliding down to 80 ha, 20 above (flagged "do podziału") | 35 |
| | Compactness: 0 at the configured minimum (0.35), linear to 1.0 | 25 |
| | Parcels: full at ≤ 3, zero at ≥ 30 (fewer owners) | 30 |
| | Expansion land: 3 points per 10 ha (config), capped. Hectares of other EGiB parcels within 20 m of the site | 10 |
| **Connectivity** | Telecom node: full ≤ 2 km, zero ≥ 15 km | 50 |
| | Large city: full ≤ 30 km, zero ≥ 120 km | 50 |
| **Zoning** | Lookup from `zoning:` in the config (MPZP 100, SG 80, SG outside the OUZ with no MPZP 60, procedure 50, unknown 30, other 0) | 100 |
| **Bonus** | In final-score points, capped at 10: heat network ≤ 5 km (3), PSI aid (up to 3), RES cluster ≤ 10 km (2), environmental decision (3), public seller (2) | 13 → 10 |

- The grid sub-criteria add up to 118 and are capped at 100: a site can reach the full grid score without every bonus.
- "Closer is never worse" is enforced with property tests (line, GPZ, telecom, city, parcels, compactness, flood).
- Hard filters on flood zones Q10/Q1, active mining area and forest decide on the **net area**: the site area minus
  the shares of Natura 2000 / park / reserve and those three layers (added, not unioned, so it errs low; forest under
  0.10 ha is a seam and does not count). A filter fires only when its share is over `threshold_pct` (0 for all three
  since 16.12.2026; forest was 30%) **and** the net area is under `target.ha_min`. A 13 ha site with 1 ha of forest is
  built around, not excluded. The profiles use the same net area (below), so the score and the verdicts agree.
- **Natura 2000 / national park / reserve exclude on any overlap**, never built around, as the TAK Partners investor
  checklist does (owner, 16.12.2026; was 20%, then net area). Only a geometry sliver passes: an overlap of 0.5% of the
  site or less (`threshold_pct: 0.5`), or under 0.1 ha (`min_ha: 0.1`). Both limits are needed: 0.1 ha alone would
  drop a 200 ha site for an edge seam, 0.5% alone would drop a 10 ha site for 0.05 ha. With the area unknown the share
  alone decides.
- A 110 kV-only station is not a GPZ (brief: GPZ = 110 kV plus a medium-voltage level).
- N-1 counts **physical 110 kV lines**, not OSM ways (`physical_lines` in `model/features.py`). Ways that meet end to
  end at a node no other way touches are joined into one line; a joined line under 200 m in total is a busbar or
  portal stub inside a substation and is not counted, nor is an unnamed one under 500 m (bay links).
- **Then lines are counted by name** (`count_lines`, since 29.12.2026), because one line is cut into pieces where another
  joins or leaves its towers. A piece named "A–B, C–D" carries both. Pieces of one name are one line, a branch ("odg.")
  included. Lines on exactly the same towers within 3 km count once, and so does a line with no stretch of its own next
  to one that has it. An unnamed piece counts as a line, so the count can still be too high where OSM lacks names.
  It is a proxy for "fed from more than one direction", not a check of independent feeds: the DSO has to confirm that.

## Missing data

- Missing data scores **0**, is shown as "?" (confidence `missing`) and lowers **completeness** (the share of
  scored criteria and hard-filter inputs that are backed by data).
- `upside_score` is what the site would score if every missing criterion turned out best-case; the list can sort by
  score, completeness or upside.
- **Zoning is the one exception**, because the config gives "unknown" its own value: no plan found scores
  30% of the zoning points (still counted as missing for completeness; upside assumes MPZP). The register is
  incomplete (deadline 30.11.2026, but see `docs/SOURCES.md`), so "no plan" means unknown, not bad, and must not rank below a known non-industrial plan.
- Criteria no source feeds yet (environmental decision, public seller, soil I–II, heritage register) are listed as not
  checked but, while missing, add no upside and do not lower completeness.
- Housing takes points once: when the hard filter (`residential_within_m`) fires, `pen_residential` is 0.
- Missing penalty inputs count as no penalty (their upside is also 0).

## Grid badge

"Opublikowana moc" when DSO capacity data exists for the nearest GPZ, "Bliskość sieci" when only distances are
known, "Brak danych" when neither. The score is a proxy: it never promises connection capacity.

## Estimated power and flags

`szacowana_moc_MW = area_ha × mw_per_ha` (6). Flags: above 100 MW "duży kampus" (needs a 220/400 kV node),
above 80 ha "duży teren, do podziału", under 60 MW a note that the estimate is below the minimum.

## Connection-cost calculator

Figures from the Prawo energetyczne amendment in force since 30.04.2026 are in `connection_cost`
(`verified: false`). They **need legal verification** and the UI labels them that way.
Example for 60 MW: 60 000 PLN application fee, 3.6 mln PLN advance, 1.8 mln PLN security.
Open question: whether "30 PLN/kW up to 100 MW" caps the secured capacity at 100 MW or limits the
obligation to connections up to 100 MW (to confirm with a lawyer before the calculator ships).

## RTB workstreams (not part of the score)

The RTB annex (`GET /api/sites/{id}/rtb`, page `/lokalizacje/:id/rtb`) proposes green / yellow / red for land, power,
planning, environment, concept and commercial (`pipeline/dclh_pipeline/rtb.py`). It reads the stored facts and the
manual `power_evidence` level, and changes no score. Thresholds are in the `rtb:` block of `config/scoring.yaml`.

- Environment: never green with a deposit overlap (the reason names the deposit); red when a hard environmental filter
  (Natura 2000, flood, mining area, forest, soil I-II, heritage) fired in `exclude` mode; yellow for lesser overlaps or
  a constraint with no data.
- Power: never better than yellow below `conditions_issued` (also after the conditions expired); red when neither a
  110 kV line (`line110_acceptable_km`) nor a GPZ (`gpz110_acceptable_km`) is that close; yellow when the distances are unknown.
- Planning: green only with an MPZP in force that allows production; red when the zoning excludes production;
  otherwise yellow (plan ogolny, MPZP or ZPI needed, WZ, procedure, no data).
- Land: red under `target.ha_min` or over `land.parcels_zero` parcels; yellow for poor compactness or more than
  `parcels_yellow_over` parcels.
- Concept and commercial are the team's call: yellow ("do oceny przez zespol"); concept is red only when housing
  excludes the site or the area is under the minimum.

## Investor profiles (DC budowane / DC kontenerowe / Kampus PSE 100+ (beta))

A lens on the same features as the score (`pipeline/dclh_pipeline/profiles.py`, values in `config/profiles.yaml`). It does
not change the score. Each profile gets a category: **green** (worth pursuing), **yellow** (conditional), **red** (a blocker
or a low soft score) or **manual** (a missing answer decides it, mostly the zoning).

- **Blockers** use data we have: area below the profile minimum (10 ha built, 5 ha within 50 km of Warsaw; 0.5 ha
  container), heritage register,
  any overlap with Natura 2000 / park / reserve past a sliver (`protected_nature_pct_over: 0.5`,
  `protected_nature_min_ha: 0.1`, same as the score), and overlap with flood zones Q10/Q1, forest or mining area
  **when the net area left outside the four layers is under the profile minimum** (same net area as the score). An overlap that leaves the
  minimum is built around: it caps the verdict at yellow and is listed to check with the hectares left. With the site
  area unknown, any overlap still blocks. `built` also blocks on a zoning
  that is neither production nor service; for `container` that is "to check" (we cannot tell U from other symbols yet).
  Forest counts only from 0.10 ha (`forest_min_ha`; a forest is at least 0.10 ha under ustawa o lasach, art. 3): smaller
  overlaps are seams between EGiB parcels and BDOT10k outlines. The UI shows the legal basis of each blocker
  (`web/src/lib/legalBasis.ts`).
- **Existing buildings** (owner, 17.12.2026, after two "Warto" sites stood in the Bielany Wrocławskie logistics park):
  every BDOT10k building, any function, ruins left out. `built_up_pct` is the share of the site under footprints,
  `built_free_ha` the largest piece of the site at least 20 m (`BUILDING_CLEARANCE_M`) from every building.
  More than `built_up_pct_over` (5%; 10% until the evening of 17.12.2026) under buildings, or `built_free_ha` below the profile minimum, is a working
  business: a blocker ("teren zabudowany"). Any smaller share caps the verdict at yellow and asks for a look at the
  satellite photo (a farm, a shed). A powered brownfield is never blocked by its buildings: its old halls may
  come down. Over the threshold (or with too little free land) it is "Do weryfikacji" with a blocking check (is the
  plant still working, are the halls to be demolished?), since BDOT10k cannot tell a closed plant from a working one
  (owner, 19.12.2026, after the first "Zgłoś błąd" report); under it, only capped at yellow. Missing data is listed, not capped (stored sites get the facts from `dclh backfill-buildings`).
  A `built` site with no building on it whose largest free piece is under the minimum (two parts across a road, or a hall next
  door) is "Do weryfikacji" with the blocking check `clear_area` (owner, 2.01.2027; 2,637 sites, 96% of them in parts). The
  other profiles do not ask. Yards, car parks and roads are not buildings, and BDOT10k lags new halls by a year or two, so the card links the
  satellite photo either way. No score points: the facts drive the verdicts only.
- **Soft score** (0-100): distance to housing (400 m built, 150 m container, zero at 250/80 m), distance to a 110 kV GPZ,
  published GPZ headroom, soil classes. An input with no data counts 50 and is listed, never passed silently.
  Headroom earns full marks at 60 MW in both profiles (the target power; it was 10 MW built and 2 MW container
  until 11.11.2026).
- **Unknown inputs** (`unknown_inputs` in `config/profiles.yaml`; Codex audit, 30.12.2026). `neutral` (until
  31.12.2026): a gap counts 50, so a site with *no* published MW can get a better verdict than the same site with a
  published 0 MW (+12.9 points built, +10.4 container). `verify` (in use, owner's decision 31.12.2026): the verdict rests on `score_low`, the
  score with every gap at its worst. When the gap decides the yellow threshold the verdict is "Do weryfikacji"; when it
  decides green, the verdict stays yellow and the card says what to check. A missing building or road fact then caps at
  yellow, like the other layers. The ranking score is untouched. `ProfileVerdict` carries `score_low`, `score_high`
  and `caps` (why it cannot be green) in both modes; they are computed for the QA reports and not stored.
- **Soil classes I–II** have no source, so a known class III share alone sets the soil points, which is the best case.
  The gap is listed (`soil_i_ii`) but is not part of the range: like the heritage register it is on every site.
- **Heritage register:** no source feeds it, so it is missing on every site. It is listed under "to check" but does
  not cap the verdict at yellow (it did until 11.11.2026, which made green unreachable). A missing nature, flood,
  forest or mining layer still caps at yellow: those have sources, so a gap there is a failed load.
- **Road access** is measured: the distance to the nearest public road (BDOT10k, every road class except
  `droga wewnętrzna`). Up to 25 m it is a plus; up to 300 m it is listed with the distance and the easement question;
  beyond that it caps the result at yellow. It never rejects a plot (the legal right to use a road is a land-register
  question), and with no road measured the old manual wording stays.
- **Plan ogólny of the gmina** (`gmina_plan_ogolny`: `in_force` | `none`, source `ru_acts`, the register's nationwide
  act list): when no plan was found for a site, the "to check" text says which case it is. `none`: the gmina has no plan
  ogólny, so without an MPZP in force there is no WZ decision and no new or changed MPZP until the gmina adopts one
  (the plot is frozen). `in_force`: the gmina has a plan, only the site's zone was not read. Both stay "do
  weryfikacji": an old MPZP may be missing from the register (still incomplete), so "none" is `estimated`
  and never a blocker. The gmina is taken from the site's first parcel id (six TERYT digits).
- **Kampus PSE 100+ (beta)** (`pse100`, 19.12.2026, PLAN.md E5; replaces the planned D2 profile). The same blockers
  and thresholds as DC budowane, with three differences:
  - **Land minimum from power:** `pse100.min_mw / target.mw_per_ha` (100 MW / 6 MW/ha = 16,7 ha), filled in by
    `load_profiles`. Near Warsaw it is the same 100 MW at the zone's 12 MW/ha: 8,3 ha (until 22.12.2026 the zone's 5 ha,
    which carries only 60 MW).
  - **Grid input of the soft score:** the distance to the nearest PSE station (weight 35; full to 5 km, zero from 40 km).
    110 kV GPZs and published DSO headroom weigh nothing here (until 22.12.2026 they carried those 35 points).
  - **Grid rule: two independent PSE stations.** The site has a PSE 220/400 kV station (`substations`, `cls
    NODE_220_400`, `station_class` in `pse100.station_classes`, default `operator_gpz`) within `pse100.max_km` (20 km)
    **and a second, distinct one** within the same distance (owner: "nobody lets you tap a line, you connect to a
    station"). Distances are site outline to station point, EPSG:2180, stored in `sites.node_km` / `node2_km`
    (migration 0026; a search writes them with the site, `dclh backfill-node-id` fills stored sites). No second
    station in range: **red**, "brak drugiej niezależnej stacji PSE 220/400 kV w promieniu 20 km (najbliższa: …)". Nearest
    station beyond range: red. **One station is enough for "Warunkowo"** (owner, 2.01.2027) when it is within
    `pse100.single_station_max_km` (10 km; 0 switches it off): never "Warto", and the card asks about the second feed (check
    `pse_second_station`). PSE issued conditions near Konin (5,4 km) and Domiechowice, where the second station is 25-33 km
    away. Distances not stored yet: **"Do weryfikacji"** (blocking check), never red. `min_stations: 1`
    in `scoring.yaml` drops the second-station rule. Two OSM station points of one physical substation count as two
    stations; that overstates the second station near such pairs and is a known limit.
  - **No published capacity needed:** PSE publishes nothing for loads, so a missing figure does not exclude a station;
    the card lists it as a check, with the 3–4 years to power. OSM line counts are information on the `/stacje` row only.
  - Shown as a third card on the site card, a list filter (`profile=pse100`), the MCP `profile` argument, and as the
    verdict of the `/stacje` page. Written by every search, `rescore-all` and `reprofile`; changes are in `site_history` since
    migration 0029.
- **Planning rent** (`planning_rent`, TAK question 3.13, added 16.12.2026): when the newest MPZP in force over at
  least 1% of the site took effect less than 5 years ago (`mpzp_from`, RU `obowiazujeOd`, `estimated`), "to check" says
  "Możliwa renta planistyczna – plan (MPZP) obowiązuje od dd.mm.rrrr (do 30% wzrostu wartości przez 5 lat, …)". Art. 36
  ust. 4 upzp: when adopting or changing a plan miejscowy (an MPZP or a ZPI) raised the value and the plot is sold within
  5 years, the gmina may charge up to 30% of the increase. A plan ogólny is not a plan miejscowy, so a fresh plan ogólny
  alone raises no flag. Never blocking, no score change. An MPZP known only from KIMPZP has no date and gets no flag;
  sites scored before 16.12.2026 get the date at their next search.
- **To check** is always shown: closed areas (MON), MPZP text (container and temporary-structure bans,
  minimum intensity and height), land register. A plan ogólny zone caps the result at yellow until OUZ is confirmed.
- Not covered yet because no data feeds it: the raw MPZP symbol, MPZP text parsing, OUZ, closed areas,
  fibre, an acoustic calculator. All numbers are practice assumptions from the desk research, not law; legal questions
  (is a container DC a building, is a data centre "infrastruktura techniczna", art. 5b ugrl) are for a lawyer and an urban planner.
- A container used permanently is a building for building-law purposes; the 180-day notification route is not offered.

## What is not built yet

The engine scores whatever features it is given. `model/features.py` now computes the grid, zoning, brownfield,
constraint and residential features from geometry (see `docs/STATUS.md`), and missing layers stay missing. The
live connectors that load those layers, the site list and card in the web app, and the golden-set check
(`tests/golden/sites.yaml`, which needs real parcel data) are still to do.

## Rules added in the Phase 3 review

- **Powered brownfield** ("Teren przemysłowy z własną stacją 110 kV") needs OSM industrial or brownfield areas
  covering at least half of the site (`POWERED_BROWNFIELD_MIN_SHARE`), one of them with a 110 kV substation within
  100 m whose OSM `operator` names a plant owner (`is_plant_operator`): not a DSO or PSE (in any `;`-separated
  value), not rail traction, and not a utility or network (waterworks, PERN, ports, Gaz-System, the private DSO
  ESV). A substation without an operator tag is not counted either. Until 21.12.2026 an industrial area within
  200 m of the site was enough, which flagged housing and fields beside plants (orthophoto review of the 34
  largest flagged sites). OSM does not tell a working plant from a closed one, hence the label.
- **Zoning** uses a plan zone only if it covers at least 1% of the site. A zone that merely touches the site is
  ignored, so the site falls back to "unknown" (not bad).
- **Published headroom** (Opublikowana moc) comes from the nearest matched GPZ within 5 km that has a published
  value, even when another GPZ is nearer (owner's decision 29.12.2026). `published_gpz` names that station and the nearer
  one without data. Two different values for one station are ambiguous and not used. A fuzzy name match gives `estimated`
  confidence, a manual mapping `verified`.
