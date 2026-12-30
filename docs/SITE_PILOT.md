# Site evidence pilot

Offline review only. Use local files outside git, including for all command outputs. No database or
network calls are made by this script. The results are aggregate diagnostics. Keep live weights and
the default 60 MW filter unchanged while testing.

## Geometry and heritage

```sh
uv run python -m scripts.site_pilot compare seed.gpkg --expanded halo.gpkg
uv run python -m scripts.site_pilot compare unit.gpkg --nid /path/to/archives --gmina 0000001
```

Supply 1–10,000 valid EPSG:2180 polygon parcels with unique text parcel_id. Use the same seed parcels
as the original search before the individual lot cutoff. A standalone WFS tile can test geometry
sensitivity but cannot reproduce grid eligibility. Compare the four arms on exactly the same input.

- Baseline uses configured individual lot, clustering, split and zone rules.
- Compact lowers only the final Warsaw cluster floor to 3 ha. It leaves the split rules unchanged.
- All lots removes only the minimum parcel size. Combined changes both.
- Standalone reports individual Warsaw lots in [3,5) ha, including lots already inside larger clusters.
  Do not treat them as independent new opportunities.

Added/lost counts refer to parcel membership. Merges can reduce site counts while increasing the
area covered. Review splits, thin shapes and road chains with #336. Supply a larger extraction from
the same vintage to test whether compact clusters survive with the exact same parcel set. Try wider
windows until stable. No result here implies a buildable site, eligible grid connection or legal access.

For the optional heritage check, use a single administrative extract with a seven-digit text gmina
column including leading zeros. Supply the official [NID downloads](https://nid.pl/zasoby/) named
ZRN-0000001.zip and ZRA-0000001.zip (replace the example code). Use the matching administrative
unit code in both filenames and inside the archives. Check rural and urban units separately.
The original municipal archives contain point, line and area Shapefiles. The reader requests only
geometry and INSPIRE_ID, reprojects to EPSG:2180 and counts distinct objects per register. Keep
the inventory (ZEN and ZEA) separate. Partial files abort the run. Empty layers do not establish
legal clearance. A spatial hit including a boundary touch flags review only. No automatic exclusion.
Check municipal boundaries, dates and cross-border coverage independently.

## Completeness and time

```sh
uv run python -m scripts.site_pilot coverage /path/to/powiat-*.json
uv run python -m scripts.site_pilot history /path/to/manifest.json
```

Pass one frozen shadow_score JSON export from #337 per powiat and profile. Compare the list of
exports against the expected administrative inventory separately. Rows count stored sites including
holds. Keep small and standard denominators separate. Never add duplicate profiles. Counts describe
the recorded fact and its date. A dated record may still contain an unknown value or a fetch date.
The station of a published MW (`published_gpz`) is missing on sites searched before #352, until
their next search or `dclh backfill-gpz`. Report green verdicts with critical gaps and
other unknowns separately, with the green denominator. No green rows cannot validate a rule.

For history, supply a JSON array, one case per entry. Minimal deliberately incomplete example:

```json
[{"cutoff":"2021-12-29","first_commitment":null,"footprint_verified":false,
"inputs":{"grid":{"source_id":"example","effective":"2021-01-01","published":"2021-02-01"}}}]
```

Supply aoi, parcels, grid, zoning, buildings, constraints, roads and fibre. Include additional
inputs used, such as a separate price series. Each needs source_id, effective and published dates.
The gate also requires a verified historical footprint and earliest known commitment after cutoff.
This screens the manifest only. Verify each file, parcel lineage and the eligible historical
comparison set independently. Do not use current buildings or post-investment infrastructure.
Report unsupported cases as missing. Never estimate historical precision from this check.
