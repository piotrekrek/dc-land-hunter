# Future grid opportunities

Run from the repo root with a local, manually checked JSON snapshot. Keep real inputs and outputs
outside git. Use pseudonyms for project and site IDs. Never include contact or owner data.

```sh
uv run python -m scripts.grid_outlook /private/snapshot.json --as-of 2026-12-30
```

This offline research queue does not change scores or confirm connection capacity. It makes no
network calls and writes only JSON to stdout. Only feed in sites already screened for the selected
investor profile. There is no automatic check of land exclusions, roads or power here.

## Synthetic example

```json
{
  "crs": "EPSG:2180",
  "source_id": "pilot-export",
  "as_of": "2026-12-15",
  "confidence": "verified",
  "sites": [
    {"site_id": "A", "wkt": "POLYGON ((500000 500000,500200 500000,500200 500300,500000 500300,500000 500000))"}
  ],
  "revisions": [
    {"project_id": "P", "source_id": "operator-notice-1", "as_of": "2026-09-10",
     "confidence": "verified", "kind": "gpz", "status": "permitted", "purpose": "load",
     "target_year": 2029, "xy": [505100, 500200], "uncertainty_m": 100}
  ]
}
```

Here A ranks in the 5-year group. The station is 4,900 m from the nearest polygon edge and the
upper bound is 5,000 m. Raising the uncertainty to 101 m moves the pair into check_location.

## Evidence and interpretation

- Export up to 5,000 unique sites with valid polygon or multipolygon WKT in EPSG:2180, metres.
  A site snapshot older than 365 days, in the future or with missing confidence is rejected.
- Enter up to 1,000 project revisions with stable IDs across sources. Keep a private evidence
  register mapping each source_id to a dated document. Use publication dates for revisions,
  never the date a file was downloaded again. Use verified, estimated or missing confidence.
  Each entry replaces the earlier state completely. Reconcile conflicting same-day reports
  manually. Reports after the cutoff are ignored. Unknown fields must stay unknown.
- Only a documented load purpose qualifies. Generation, storage and unknown purpose are review
  cases. Classify mixed projects as load only if the demand scope is explicit. For future
  stations, record xy as projected easting and northing, and a defensible uncertainty radius.
  Use null if unavailable. Do not assign an invented municipal centre. Exclude operating,
  cancelled, delayed, unknown or stale projects from ranking. A missing target year, a past
  target year or a target beyond ten calendar years also stays outside. A permit deadline
  is not a target commissioning year. Project reasons are in projects.
- The full distance bound must fit the configured prefilter radius for gpz or pse. A radius
  crossing is flagged for location review. A clearly distant pair does not qualify.
- Order by calendar-year group (0–2, 3–5, 6–10), verified before estimated evidence, then
  building, contracted, permitted, planned. Ties use earlier target year, shorter upper
  distance, newer evidence and stable IDs. Each site appears once with alternate project IDs.
  Derived results are estimates dated by the older of site and project evidence.
- The 365-day window and ordering are pilot assumptions. Review manually before any use.
  Compare two frozen runs by project_id to spot stage changes. A change of source date alone
  does not indicate construction progress. No real data or automatic alerts are bundled.

The changes array compares successive revisions supplied in the same file through the cutoff.
Keep prior revisions to see delays, cancellations, shifts of purpose, dates or evidence quality.
A location change appears as a flag without coordinates. Publication date or source changes alone
do not create entries. No entry means no recorded change in this input, not confirmed stability.
