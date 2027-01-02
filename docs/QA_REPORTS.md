# QA reports

Read-only answers about the live server for Codex, over `ssh dclh-qa <command>`. The key opens no shell; the command must be
one of a fixed list, and only `logs` takes arguments. How it is installed: `docs/RUNBOOK.md`, "Codex: review and QA".
All examples below are made up.

## Two kinds

| Kind | Commands | How it is made |
|---|---|---|
| On request | `version`, `jobs`, `resources` | Small queries with a 5 s limit when the command is run. |
| Prepared | `sources`, `powiaty`, `scoring`, `top100`, `gpz` | Job `qa_reports`, daily at 12:30 Warsaw. The command prints the file and never starts the job. |

`granice` is made on an isolated copy and imported by the owner; until then the command answers "not ready". A prepared report is at most a day old on a normal day; when
`generated_at_utc` is more than 26 hours old, the job did not run (look for `qa_reports` in `jobs`). All prepared reports of
one run come from one database snapshot and share a `snapshot_id`. When the data changes, the old reports are kept once more as
the version to compare with.

`status`, `health`, `disk` and `logs` print plain text, as before.

Both kinds read the database in one read-only transaction as the role `dclh_qa` (migration 0033). It cannot log in, cannot
write, and has no right to users, sessions, notes, project cards, job payloads or parcel ids.

## Fields every JSON report has

| Field | Meaning |
|---|---|
| `report`, `schema_version` | Name of the report and version of its format. A renamed or removed field raises the version; a new one does not. |
| `generated_at_utc` | When the report was made. |
| `data_as_of` | Newest change of the data it describes. |
| `snapshot_id` | Same id: same data, sources and rules, so two reports can be compared. Null for reports made on request. |
| `application_commit` | Commit that last changed the image's own files. Null when the image was built without it. |
| `scoring_config_version` | Hash of `scoring.yaml` and `profiles.yaml`. |
| `population_count`, `missing_count`, `coverage_pct` | What the report covers. Null when the idea does not apply. |
| `warnings`, `limitations` | What went wrong this time, and what the report can never tell. |
| `data` | The report itself. |

Null means unknown, never zero; the reason is next to it or under `limitations`. A share is always an object that names its
denominator: `{"n": 12, "of": 48, "of_what": "active standard sites", "pct": 25.0}`.

No report holds a site id, parcel id, coordinate, owner, note, e-mail address or raw error text.

## `version`

The commit of the checkout, and for each of `api`, `worker`, `check-worker`, `scheduler`, `web` the commit its image was built
from (`image_commit`), the commit the checkout expects (`expected_commit`), when the container was made, and whether they
match. Also the migration of the database and the one the image expects. Everything that does not match is listed in `mismatches`.

`image_commit` is the last commit that touched the image's files (`scripts/image_revision.sh`), so it can be older than
`checkout_commit` after a change to documents only. That is not a mismatch.

## `jobs`

The 60 newest jobs. `status` is the queue's word; `outcome` says what happened:

| `outcome` | Meaning |
|---|---|
| `completed` | All the work was done. Zero sites found is still a completed search. |
| `partial` | Some work was saved. `reason_code` says what is missing. |
| `skipped` | Nothing was saved; it is not an attempt and the powiat keeps its place in the queue. |
| `failed` | An error. |
| `pending`, `running` | Not finished. |

`reason_code`: `window_closed`, `too_little_time`, `plan_register_incomplete`, `source_failed_for_some`, `sites_locked`,
`worker_restarted`, `disk_full`, `out_of_memory`, `source_timeout`, `source_unreachable`, `source_http_error`,
`source_document_moved` (the page no longer links it), `source_bad_data`, `source_not_refreshed`, `database_error`,
`other_error`. The raw error is left out on purpose: it can hold addresses and parcel ids.

## `resources`

Load, memory, swap and disk now; the lowest values of the last night (21:00-07:00, one sample every 10 minutes by
`infra/host_sample.sh`); restarts and out-of-memory kills per container; kernel out-of-memory kills in 7 days; the newest
nightly dump, whether it could be listed and whether the copy to R2 worked; the longest jobs of 14 days.

`backup.upload` is `ok` only when the log shows a verified upload; null means that nothing proves one. Kernel kills are counted
across restarts of the server; `kernel_oom_kills_complete: false` means that the journal starts less than 7 days ago.

`restarts` counts from the container's creation, so a deploy resets it, and the workers restart on purpose after a quiet spell.

## `sources`

One row per source of `config/sources.yaml`; `accounted_for` must equal `configured`.

- `delivery`: `scheduled` (own job, see `schedule_warsaw_time`), `powiat_search` (downloaded again with every powiat),
  `per_site` (asked by deepening), `rcn_import`, `by_hand`, `on_demand`, `not_built`.
- `status`: `current`, `delayed`, `stale`, `no_data`, `fetch_error`, `parse_error`, `manual`, `on_demand`, `not_implemented`.
  The rule is in `staleness_rule`: up to 1.25 times the expected cadence is current, up to 2 times delayed, beyond stale.
- `no_data_reason` explains a source that only comes from a hand-made import. Enea is one (owner's decision, 19.10.2026):
  it publishes no load-capacity document for 110 kV, only a map for medium and low voltage.
- `version_in_use` is what a search reads now: the newest version that parsed. `older_good_version_in_use` is true when a
  newer one failed. `last_fetch_brought_the_same_file` tells a download from news.
- A finished job is not proof of a download. KIMPZP and KIUG count only answers that hold something, `rcn` only an import of a
  powiat, and `ru` only searches that got every page of the register (`powiats_with_incomplete_or_unrecorded_data` has the rest).
- `published_at` is the date printed in the data, never the fetch date. Null comes with `published_at_reason`.

## `powiaty`

Every powiat with at least 1% of its area in the search area, searched or not.

| `state` | Meaning |
|---|---|
| `ok` | The last search was complete. |
| `ok_plans_incomplete` | Complete except for the plan register; the planner comes back to it. |
| `ok_then_failed` | Data from an earlier search; the last one failed. |
| `failed_never_ok` | Tried, never finished. No data. |
| `never` | Never tried. |

`searches` counts attempts; a skipped job is not one. `last_search` is the funnel of the newest search that saved sites:
parcels fetched, in the seed area, dropped before clustering, clusters, sites. `found_no_site: true` is a complete search with
no result. `layers_pct` is the share of the powiat's active standard sites that have a value, per layer; null without sites.

```json
{"teryt": "9901", "state": "ok", "searches": {"attempts": 2, "full": 1, "failed": 1, "skipped": 3},
 "last_search": {"parcels_fetched": 41200, "parcels_in_seed": null, "found_no_site": false}}
```

## `scoring`

Standard and small sites, active and excluded, each with a histogram in steps of 5 and 100 on its own. The histogram and the
missing scores add up to the population (`histogram_sums_to_population`). Then points by category, verdicts per profile,
exclusion reasons, red flags, green verdicts that rest on an unknown layer, and the age of the scores.

`verdict_causes` says, per profile, why the active standard sites have their verdict. `main_cause` gives each site one cause,
so it adds up to the population; `every_cause` also counts the ones that come together. Red: the blockers, else
`score_below_yellow`. Manual: the checks that must be answered. Yellow: what caps it (`zoning` is a strefa gospodarcza,
`built_up` buildings, `road_access` a far road, `forest` / `flood` / `mining` an overlap that is built around), else
`score_below_green`. Caps are not stored: listed sites are rated again from their stored features with today's rules, and
`listed_verdicts_reproduced` says how many come out the same.

`level2` counts each active standard site once per service (KIUG soil, KIMPZP plan): `ok`, `partial` (some requests failed),
`no_coverage` (the powiat does not publish it), `unreadable`, `error`, `never_asked`; sites asked before 31.12.2026 have no
record: `answered_before_records` when they hold a fact of that service, else `no_record`. `last_answer_days_ago` is the age of
the last answer, never of a failed try.

`to_ask_again_soon` are `partial` and `error`: the planner asks those again after 3 days, every other answer after 180.

`lines_110kv` compares the stored count with the N-1 points, with the stored text, and with a new count for a fixed sample of
2000 sites. A difference on the `same_extract` points at the code; on an `older_extract` the map may have changed.

`changes_since_previous` gives the difference to the last report made from other data, and says whether the scoring config
or the application changed too.

## `top100`

The app's own list per profile: standard, not excluded, verdict green or yellow, by the site's score, then by site id. It is
never padded; `shortfall` says how many places are empty. `site` is a pseudonym that stays the same from report to report.
Distances and areas are rounded.

`score` is the list's score; `profile.score` is the profile's own, which decides the verdict. `profile` also has the score
with every gap at its worst and best (`score_low`, `score_high`), what the score alone would give (`score_alone_gives`), the
causes and caps as in `verdict_causes`, the blockers, the unknown inputs, and whether an admin holds the site. PSE 100+ can be
checked with `dist_pse_node_km`, `dist_second_pse_node_km` and `two_pse_nodes_rule`: `met`, `second_station_too_far`,
`no_second_station_known`, `no_station_in_range` or `stations_not_measured`. `level2` is the outcome of KIUG and KIMPZP for the
site, in the words of the `scoring` report. `depth` 2 means KIUG and KIMPZP were
asked, not that they answered: compare with `missing`. `possibly_the_same_land` lists pairs within 50 m of each other.

## `gpz`

Per operator: rows in the published list, how they were matched, zero values, group values, conflicts, and differences to
OpenStreetMap in name, operator or class. `unmatched_rows` names public stations that match nothing; they can be added to
`data/manual/gpz_mapping.csv`. `sites` counts what the active standard sites hold: the MW, whether the station is known, and
how many have a nearer GPZ without data.

`compared_with_nearest_station_only` (the rule of draft PR 339) is made on an isolated copy and is null until imported.

## `granice`

The search of one powiat at a time, against other ways to search the same frozen parcels. Made by hand:

```bash
uv run dclh qa borders 9901,9902 > granice.json   # on a copy with the stored PRG, OSM and EGiB snapshots
```

It reads stored EGiB pages, asks no server and writes nothing. It stops when a page is missing or a powiat has no stored parcels. Imported, it is `data/qa/latest/granice.json`.

- `variants`: sites and hectares of A (each powiat alone, as until 31.12.2026), B (one joint search across borders) and both without the 1 ha parcel minimum (D).
- `joint_vs_per_powiat`: every site of B is `same`, `new`, `extension`, `merge` or `changed`; `cross_border_sites` counts those with
  parcels of two powiaty, `cross_border_for_manual_review` those that the 80 ha cut touched.
- `production_joining`: what the searches do since 31.12.2026 (F): pieces at the border are joined with the neighbours' stored
  ones, up to 80 ha together. `parcels_in_two_sites` must be 0; `changed_by_a_second_round` and `not_found_in_reverse_order`
  say how far the result depends on the order of the searches.
- `compact_minimum_vs_per_powiat`: what a 3 ha minimum near Warsaw would add (E). An experiment; production keeps 5 ha.
- `contiguity`: sites that reach the minimum only across a gap of up to 5 m, such as a road.
- `retrieval`: parcels the distance rule before 29.12.2026 missed (C), and the check that a wider download changes nothing.
- `tiles`: 1 km tiles near the grid that a search needs, and how many of them are stored.
- `parcels.multiply_assigned` and `parcels.unassigned` must be 0.

The report changes no rule. The owner decided on 30.12.2026 that sites may cross a border.
