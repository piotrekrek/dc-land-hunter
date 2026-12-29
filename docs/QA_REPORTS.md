# QA reports

Read-only answers about the live server for Codex, over `ssh dclh-qa <command>`. The key opens no shell; the command must be
one of a fixed list, and only `logs` takes arguments. How it is installed: `docs/RUNBOOK.md`, "Codex: review and QA".
All examples below are made up.

## Two kinds

| Kind | Commands | How it is made |
|---|---|---|
| On request | `version`, `jobs`, `resources` | Small queries with a 5 s limit when the command is run. |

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
`source_bad_data`, `source_not_refreshed`, `database_error`, `other_error`. The raw error is left out on purpose: it can hold
addresses and parcel ids.

## `resources`

Load, memory, swap and disk now; the lowest values of the last night (21:00-07:00, one sample every 10 minutes by
`infra/host_sample.sh`); restarts and out-of-memory kills per container; kernel out-of-memory kills in 7 days; the newest
nightly dump, whether it could be listed and whether the copy to R2 worked; the longest jobs of 14 days.

`backup.upload` is `ok` only when the log shows a verified upload; null means that nothing proves one. Kernel kills are counted
across restarts of the server; `kernel_oom_kills_complete: false` means that the journal starts less than 7 days ago.

`restarts` counts from the container's creation, so a deploy resets it, and the workers restart on purpose after a quiet spell.
