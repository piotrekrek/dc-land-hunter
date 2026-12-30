# Shadow scoring pilot

Run from the repo root on an isolated, migrated scratch copy with a read-only database role.
Use the normal pipeline database settings. Keep all snapshots, labels and reports outside git.
No scheduled work, migrations, production writes, score changes or external lookups are needed.

## Freeze the comparison

```sh
uv run python -m scripts.shadow_score 1421 built > /tmp/sites.json
uv run python -m scripts.shadow_validation /tmp/sites.json --budget 100
uv run python -m scripts.shadow_validation /tmp/sites.json --known /tmp/known.json --blind > /tmp/blind.json
uv run python -m scripts.shadow_validation /tmp/sites.json --known /tmp/known.json --labels /tmp/decisions.json
```

Profiles are built, container and pse100. Repeat per powiat. Use repeated
`--also /tmp/other.json` on all validation commands to pool same-day files with the same profile.
Freeze code, settings, seed and input files before requesting labels. Inspect deficits before review.

The standard and small arrays are separately ordered by colour (green, yellow, manual, red),
then the equally weighted mean of profile and technical scores, confidence and stable ID.
The v1 comparison uses the selected profile's promising list, 60 MW web default and stored score.
Only container includes small sites. The grid60 flag is a screening signal. Site area, a nearby
line and two mapped stations cannot confirm deliverable power or independent supplies.

## Optional input files

Build the layers of one powiat from the scratch database and a local copy of `data/raw`:

```sh
uv run python -m scripts.export_layers 1421 /tmp/raw /tmp/layers
uv run python -m scripts.shadow_score 1421 built --layers /tmp/layers/1421-layers.json > /tmp/sites.json
```

It needs the `manifest.jsonl` of gdos, isok, midas and bdot10k first. It then names the raw files to copy.
It takes the exact downloads the sites were scored with and never fetches anything. Sites scored with other
downloads (`other_dates`) keep the `snapshot_conflict` hold when a layer touches them.

Pass `--layers /tmp/layers.json` with four entries like
`{"forest":{"file":"constraints.gpkg","source_id":"example","as_of":"2026-01-01T00:00:00+00:00"}}`.
Keys and GeoPackage layer names are forest, flood_10_or_1, mining_area and protected_nature.
Use complete local EPSG:2180 polygon extracts from the original snapshots. Matching timestamps
(or null), source IDs and shares are required for cuts. A fully known zero overlap needs no extract.
The forest seam exception is preserved. Protected land keeps its own hard rule.
A fragmented site goes to review if its largest patch misses the minimum but total net area passes.
The legacy conservative estimate stays separate. Never infer exact overlap from percentages.

Pass `--reviews /tmp/reviews.json` keyed by site ID. Synthetic example:

```json
{"example":{"source_id":"review-1","profile":"built","as_of":"2026-12-01",
"analysis_verified":true,"scope_verified":false,"development_verified":false,"conflict":false,
"price_vs_market":50,"energy_readiness":70,"time_to_ready":40,"assembly":80,"uplift":60}}
```

A review without `source_id`, `profile` or `as_of` is ignored, as is one for another profile or out of date.
Use opaque provenance IDs only. Supply investor-assessed 0–100 ratings, higher is better.
Weights are respectively 25/25/20/15/15. Missing components leave investment null.
Use a common rubric and market date across sites. The script does not infer a valuation.
Review and published capacity freshness is an experimental 365 days. Future dates are ignored.
Only mark scope verified after checking the document against site, required profile MW and timing.
A conflict requests review. Do not copy document URLs, owners or contact data.

- E0 has no signal. E1 has nearby infrastructure. E2 has an operator GPZ or a PSE station.
- E3 adds recent published headroom or reviewed development. Zero is still a publication.
- E4 requires reviewed site analysis. Filing an application alone is insufficient.
- E5 requires reviewed scope, issued conditions or signed agreement, a document reference,
  non-future issue date and unexpired explicit validity. Missing expiry cannot establish E5.
  Green requires E5 and no critical gaps. This is a screening verdict only.

`critical` lists the gaps that hold a site back. `unknown` lists the ones that say nothing about the site:
the heritage register (no feed), a station operator not measured yet (`operator`, below) and published capacity (missing, or stale as `headroom_stale`; PGE publishes
none for loads). They never change the colour. Missing capacity earns no capacity points and lowers confidence.

Technical weights are energy 45, zoning 20, usable land 15, connectivity 10, road 5 and bonuses 5.
A site whose powiat was last searched before 12.11.2026 has no operator of the nearest 110 kV station. This is a gap in
our data: it is listed under `unknown` and costs points, but the colour uses the nearest GPZ of any owner, as v1 does.
The next search of the powiat fills it.

Existing penalties remain. For DC, energy combines operator proximity, published capacity and
evidence at 20/40/40. PSE uses station proximity and evidence at 40/60. Unknown GPZ class gets
at most half proximity credit in the profile. Missing grid data earns no proximity or capacity
credit. Confidence combines completeness, verified share, recent share and reviewed evidence
at 40/20/20/20 with a 25 point conflict deduction. These are pilot assumptions.

## Blind review and gates

The enrichment plan reserves watched and active projects first, then targets 60% high scores,
30% upside and 10% seeded exploration below 50. It backfills shortages without duplicates.
It skips fresh, excluded, held and red rows. It never submits jobs.

Use a JSON array of independently verified site IDs for known controls. Standard-site review
includes 30 current leaders, 15 distinct controls, 15 automatic rejects, 20 scores from 50 to 70
and 20 below 50. Extra IDs cover challenger top lists and a separate v2 rejection sample.
Supply only the blind ID file and independent unscored evidence to reviewers. Ask whether the
site merits the next diligence step for the selected profile. Replace null with JSON true or
false in a copy. Leave unresolved decisions null. Missing labels cannot count as negative.

Precision requires every label in the respective top 10 or 30. Pilot gates require 80% and 70%,
zero greens with critical gaps, all strata complete and less than 10% positive among 15 sampled
v2 rejects. This last metric estimates missed opportunities among rejects, not population recall.
Review uncertainty and v1 differences before deciding whether to roll out. Small sites are
exploratory and outside these metrics.

Optional `--training /tmp/train.json --train-labels /tmp/train-decisions.json` fits one 5-point
transfer between technical weights on at least 100 historical eligible labels (15 per class).
Use the same arguments for blind sampling and evaluation. Select by training precision at 30
then 10, keeping baseline on ties. The holdout must use the same profile and disjoint IDs.
Check spatial independence manually, since split clusters can have different IDs. Candidate
metrics are reported separately. Never tune on holdout outcomes or automatically deploy weights.
