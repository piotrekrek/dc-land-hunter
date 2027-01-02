# Runbook

How to run, develop and operate DC Land Hunter. Production deployment (Polish VPS, HTTPS, backups)
is added in Phase 6.

## Run the whole stack (one command)

Requirements: Docker with Compose v2.24+.

```bash
cp infra/.env.example infra/.env        # optional: every value has a local default
docker compose -f infra/docker-compose.yml up --build
```

Open http://localhost:8080. Services:

| Service | What it does | Port (inside) |
|---|---|---|
| `db` | PostgreSQL 16 + PostGIS 3.5 | 5432 (host: 127.0.0.1:55432) |
| `migrate` | `alembic upgrade head`, then exits | – |
| `api` | FastAPI under `/api` (docs at `/api/docs` only with `DCLH_API_DOCS=1`) | 8000 |
| `worker` | Polls the `jobs` table and runs jobs one at a time | – |
| `scheduler` | supercronic; enqueues scheduled jobs (`infra/crontab`, Europe/Warsaw) | – |
| `martin` | Vector tiles under `/tiles` (publishes only the `tiles` schema) | 3000 |
| `web` | Caddy: static web app, proxies `/api` and `/tiles` | 80 (host: 8080) |

Useful commands:

```bash
docker compose -f infra/docker-compose.yml ps
docker compose -f infra/docker-compose.yml logs -f api worker
docker compose -f infra/docker-compose.yml exec api dclh enqueue discover   # queue a job by hand
docker compose -f infra/docker-compose.yml down        # stop (data volumes are kept)
docker compose -f infra/docker-compose.yml down -v     # stop and DELETE all data
```

## Users and login

There is no self-signup. Create users from the command line (passwords: at least 12 characters, stored as argon2id;
sessions last 14 days, 5 failed logins per email+IP block further attempts for 15 minutes):

```bash
docker compose -f infra/docker-compose.yml exec api dclh user create you@example.org --role admin   # prompts for the password
docker compose -f infra/docker-compose.yml exec api dclh user create partner@example.org
docker compose -f infra/docker-compose.yml exec api dclh user list
docker compose -f infra/docker-compose.yml exec api dclh user set-password you@example.org          # signs the user out everywhere
```

Non-interactive (scripts, CI): `--password-env VAR` reads the password from an environment variable.
Admins see "Uruchom teraz" on the Sources page; everything except `/api/health` requires login.
The session cookie is `Secure` automatically when the request arrives over HTTPS (Caddy forwards the scheme).

## Claude connector (MCP)

Lets a person connect Claude (claude.ai on the web, the desktop and phone apps, or Claude Code) to this app. Claude
can then search sites, read site cards, coverage, the deal pipeline (stages only, never notes) and parcel checks, and
can watch a site, queue a parcel check, or add and remove priority powiats in the search queue (Kolejka; the
list is shared by the team). Everything is done as the person who connected it, and Claude asks before
it runs a tool that changes something. Design and decisions: `docs/PLAN.md`, "Claude connector (MCP)".

**What leaves the server:** everything a tool returns goes to Anthropic. The pipeline `owner_note` is never returned
(it may hold personal data, brief 9.6). Before adding a field to `SiteDetail` or a new tool, run the leak tests
(`tests/unit/test_mcp_tools_db.py`, `tests/unit/test_mcp_write_db.py`) and extend them.

### Switch it on (once)

1. On the VPS, append the public address to `infra/.env` **by hand** (never overwrite that file). `SITE_ADDRESS` must
   already be the domain, so Caddy serves HTTPS; Claude's servers only reach an HTTPS address:

   ```
   DCLH_PUBLIC_URL=https://<domain>
   ```

   No trailing slash and no path. It must be exactly what people type in the browser.
2. Deploy as usual (`scripts/deploy.sh`). Check `curl https://<domain>/.well-known/oauth-authorization-server`
   (JSON) and `docker compose -f infra/docker-compose.yml logs api` (no error).
3. Allow each person: in the app, tab **Claude → Dostęp zespołu** (admins only; "Kopiuj zaproszenie" copies a message
   with the steps to send them), or from the CLI. Off also drops that person's tokens, so Claude is signed out at once:

   ```bash
   docker compose -f infra/docker-compose.yml exec api dclh user mcp-access partner@example.org --on
   docker compose -f infra/docker-compose.yml exec api dclh user mcp-access partner@example.org --off
   docker compose -f infra/docker-compose.yml exec api dclh oauth list     # who connected which app
   docker compose -f infra/docker-compose.yml exec api dclh oauth purge    # expired rows; also daily at 04:30 (crontab)
   ```

4. The person opens the **Claude** tab in the app: it shows the address, the steps, example prompts and their apps.
   - claude.ai, desktop, phone: Customize → Connectors → + Add → Add custom connector → name `DC Land Hunter`, the
     address → Add → Connect → log in to the app → "Zezwól". The Free plan allows one custom connector; on Team or
     Enterprise only an owner adds it. The phone app uses the connector added on the web.
   - Claude Code: `claude mcp add --transport http dclh https://<domain>/mcp`, then `/mcp` inside Claude Code to log in.

### Switch it off

Remove `DCLH_PUBLIC_URL` from `infra/.env` and redeploy: `/mcp` and the OAuth endpoints disappear and the rest of the
app is unchanged. To cut one person off, use `dclh user mcp-access … --off`. A person can also disconnect an app
themselves in the Claude tab. Clients, codes and tokens are rows in the `oauth_*` tables; secrets are stored as SHA-256.

### Nightly search window

The nightly powiat search runs from 21:00 to 07:00 Warsaw time (since 14.12.2026; before that 01:00–05:00).
At 21:00 the scheduler queues `plan_searches` (16 powiats); every search job carries `not_after` = 07:00 and is
skipped, without counting as an attempt, if it starts later or would start with too little time left. The hours
live in `WINDOW_START_HOUR` / `WINDOW_END_HOUR` (`pipeline/dclh_pipeline/powiat_search.py`) and the
`plan_searches` line of `infra/crontab`; a unit test keeps them in step. Deploys, backups (host cron 07:15), the
Monday `discover` (07:30) and other heavy jobs stay outside the window.

To start a missed night by hand (the deadline is still the next 07:00):

```bash
docker exec dclh-scheduler-1 dclh enqueue plan_searches --payload '{"limit": 16}'
```

The same refresh runs on its own every Sunday at 08:00 (`dclh enqueue refresh_sources --payload '{"sources":
["osm_power"]}'`): fetch, parse, `load-grid`, `backfill-node-id --redo` and `backfill-station-res` in one job. To run it now,
enqueue that line in the day window; the result is in Zadania.

## Troubleshooting

| Symptom | Check |
|---|---|
| The Claude tab says "Połączenie z Claude jest wyłączone na tym serwerze" | `DCLH_PUBLIC_URL` is missing from `infra/.env`, or the `api` container was not recreated after adding it |
| The consent page says the account has no access | Claude tab → Dostęp zespołu → Włącz dostęp (or `dclh user mcp-access <email> --on`) |
| Claude says the connection expired | Access tokens last 1 hour and are refreshed for 30 days. If that fails, disconnect in the Claude tab and connect again (Claude Code: `/mcp`) |
| `/mcp` answers 421 | The Host header is not the public host. `DCLH_PUBLIC_URL` must match the address exactly (scheme and host) |
| The consent page says "Prośba o połączenie wygasła…" | A request lives 10 minutes and works once. Start again from Claude |
| claude.ai fails at "Connect", but Claude Code connects with the same address | There are public reports of the claude.ai web flow stalling at the token step ([#215](https://github.com/anthropics/claude-ai-mcp/issues/215), [#313](https://github.com/anthropics/claude-ai-mcp/issues/313)). If Claude Code works, the server is right: retry later and report it to Anthropic |

### Trying it without Claude

Set `DCLH_PUBLIC_URL=http://localhost:<port>` (plain http is accepted for localhost only) and point the MCP Inspector
(`npx @modelcontextprotocol/inspector`, from a Node container if the host has none) at `http://localhost:<port>/mcp`.
The automated checks do the same with the official MCP client: see the tests named `test_mcp_*` and `test_oauth_*`.

## Local development (without Docker for the app)

```bash
uv sync                                  # Python 3.12 workspace (pipeline + api)
cp .env.example .env                     # DATABASE_URL points at the compose db on :55432
docker compose -f infra/docker-compose.yml up -d db migrate
uv run uvicorn dclh_api.main:app --reload --port 8000
cd web && pnpm install && pnpm dev       # http://localhost:5173, proxies /api to :8000
```

Checks (run before every commit; CI runs the same; `ci.yml` runs Python and web on every PR except docs-only ones, `stack.yml` the
Docker + Playwright smoke test on `main` and on PRs that touch `web/`, `api/`, `infra/` or `tests/e2e/`; GitHub's free minutes for a
private repo are limited, see STATUS.md):

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest
cd web && pnpm lint && pnpm typecheck && pnpm test && pnpm build
```

Database tests (`migrated_db` in `tests/conftest.py`) **downgrade and re-create the schema**, so they never
use `DATABASE_URL`. They run only when `DCLH_TEST_DATABASE_URL` is set and are skipped otherwise. The run
aborts (exit 3) if that database's name does not end in `_test` or its `sites` table has rows. Use a
throwaway container, never the compose `db` service (on the VPS it is production):

```bash
docker run -d --rm --name dclh-test-pg -e POSTGRES_USER=dclh -e POSTGRES_PASSWORD=dclh -e POSTGRES_DB=dclh_test -p 127.0.0.1:55439:5432 postgis/postgis:16-3.4
DCLH_TEST_DATABASE_URL=postgresql+psycopg://dclh:dclh@127.0.0.1:55439/dclh_test uv run pytest
docker rm -f dclh-test-pg
```

End-to-end smoke tests (Playwright, against the running stack):

```bash
cd tests/e2e && pnpm install && pnpm exec playwright install chromium && pnpm test
```

## Codex: review and QA

Codex (OpenAI) checks what Claude Code writes. Its rules are in `AGENTS.md` and `web/AGENTS.md` ("Code Review Rules"),
its test procedure in `.agents/skills/qa-pr/SKILL.md`. Only the owner starts it (28.12.2026); merges do not wait for it.

1. **Review of a PR on GitHub:** connect GitHub to Codex for this repository once and leave "Automatic review" off
   (<https://chatgpt.com/settings/code-review>). Then comment `@codex review` on the PR to be checked. On GitHub Codex
   reports only P0 and P1 findings.
2. **QA in the app or CLI:** open the repository folder in Codex and ask for `qa-pr` with the PR number. This is the
   way to test the running app, because it can use Docker on the computer. Use your own clone, never the VPS checkout.
3. **Codex cloud (optional):** in the environment set Python 3.12 and Node.js 22, and `bash scripts/codex_setup.sh` as
   both the setup and the maintenance script. Add no secrets. It runs the checks, but not the Docker stack or the
   database tests.
4. **View of the live server (read-only):** `ssh dclh-qa` lists the commands; what the JSON ones return is in
   `docs/QA_REPORTS.md`. The key belongs to the account `codex-qa`, opens no shell and runs only `/usr/local/sbin/dclh-qa`,
   a copy of `scripts/dclh_qa.sh`. First installation and removal: usage in the header of `scripts/codex_qa_setup.sh`.
   A deploy does not install a new version, because what the checkout holds must not run as root on its own. After a
   change to `dclh_qa.sh`, on the VPS: `sudo bash ~/dc-land-hunter/scripts/codex_qa_setup.sh --update`. Codex runs under the
   owner's account on the Mac, so approve `ssh dclh-qa` only, never `ssh piotr@…` or every `ssh`.

## API types for the web app

The TypeScript types are generated from the FastAPI schema. After changing an API model:

```bash
uv run python -m dclh_api.export_openapi    # writes api/openapi.json (a test fails if it is stale)
cd web && pnpm gen:api                      # writes web/src/api/schema.d.ts (CI fails if it is stale)
```

## Source discovery (Phase 0 spike, and the weekly live check)

Must run from a machine in Poland; see `docs/SOURCES.md`.

```bash
uv sync --extra discovery && uv run playwright install chromium
DCLH_CONTACT_EMAIL=you@example.com uv run dclh discover --capture-network --write-docs --ran-from "…"
```

`--source egib --source gdos` limits the run. The scheduler runs the same check every Monday at 07:30
(without `--capture-network`) and stores the report in the data volume; the Sources page shows the latest
status from either place.

## Database migrations

Migrations are hand-written in `api/alembic/versions/` (no autogenerate for PostGIS types).

```bash
uv run alembic -c api/alembic.ini upgrade head
uv run alembic -c api/alembic.ini revision -m "add substations"   # then edit the new file
```

After migration 0031 (the map point of every site) vacuum the table once, so the map's tiles are read from their index
alone; the map works without it, only slower:

```bash
docker exec dclh-db-1 psql -U dclh -d dclh -c "VACUUM (ANALYZE, PARALLEL 0) sites"
```

## Investor profile verdicts (backfill)

`dclh search` writes the profile verdicts with every site. Sites stored before migration 0013 have none until:

```bash
uv run alembic -c api/alembic.ini upgrade head
uv run dclh reprofile        # recomputes every stored site from detail.features, no new search
```

Run it again after editing `config/profiles.yaml`. `dclh reprofile --dry-run` stores nothing and prints, per profile, how many
active standard sites would change their verdict and from what to what. Until then a profile filter does not hide those rows (no verdict is not red).

The "to check" text of a site with no plan found says whether its gmina has a plan ogólny in force. That comes from the
register's nationwide act list. The scheduler queues `refresh_plan_register` on Sundays at 10:00 (fetch, then
reprofile). To refresh by hand:

```bash
uv run dclh fetch ru_acts    # about 10 minutes (56 tiles); keeps a small JSON, not the plan extents
uv run dclh reprofile
```

On the VPS run both inside the API container (`docker exec dclh-api-1 dclh …`), outside the nightly search window.

## UKE fibre nodes (`conn_telecom`)

The SIIS archive is static (data as of 31.12.2021), so it is fetched once, not on a schedule. On the VPS, outside
the nightly search window, inside the API container:

```bash
docker exec dclh-api-1 dclh fetch uke            # downloads 780 MB to data/raw/uke/tmp, keeps a 1 MB CSV
docker exec dclh-api-1 dclh rescore-telecom      # fills the node distance on every stored site (back up first)
```

`rescore-telecom` moves each score by the telecom item only; the other items keep what their search saw. New
searches and parcel checks read the layer on their own.

After a change of `connectivity.telecom_node_km_full` / `_zero` in `config/scoring.yaml`, deploy, back up, and pass
the old thresholds so the stored scores move by the difference (20.11.2026: 2 / 15 km became 1 / 8 km):

```bash
docker exec dclh-api-1 dclh rescore-telecom --was-full 2 --was-zero 15
```

Running it twice is safe: a site whose telecom item already has the new points is left alone.

## Full rescore (`rescore-all`)

Brings every stored score up to today's `config/scoring.yaml` from the stored features, without a new search. Only
with the owner's yes: it moves every score at once. Outside the nightly window and with no job running:

```bash
docker exec dclh-api-1 dclh rescore-all            # dry run: how many scores and verdicts move
scripts/backup_db.sh
docker exec dclh-api-1 dclh rescore-all --write --limit 30000   # repeat, vacuuming between, until 0 written
```

Only sites whose stored score or verdicts differ are written, so a rerun continues where the last one stopped. Rewriting
all of `sites` at once (3.4 GB with TOAST) could fill the VPS disk; vacuum `sites` (see above) after every batch. Features and `scored_at` stay; the profile verdicts are redone with the scores (no `reprofile` after it); nothing goes to `site_history`.

## Nature distances (`backfill-nature`)

Fills the distance to the nearest Natura 2000 area, nature reserve, national park and landscape park (GDOŚ, TAK
question 4.4) on every stored site, without a new search. Informational: no score, profile or `site_history` change.
Outside the nightly window and with no job running:

```bash
docker exec dclh-api-1 dclh backfill-nature                       # dry run: how many sites would be written
docker exec dclh-api-1 dclh backfill-nature --write --limit 30000 # repeat, vacuuming between, until 0 written
docker exec dclh-db-1 psql -U dclh -d dclh -c "VACUUM (PARALLEL 0) sites"   # after every batch
```

`(PARALLEL 0)` matters: a plain `VACUUM sites` uses parallel workers, which fail in the db container ("could not
resize shared memory segment … No space left on device", 16.12.2026) because its `/dev/shm` is only 64 MB.

Only sites whose stored distances differ are written, so a rerun continues where the last one stopped; vacuum `sites`
after every batch, as for `rescore-all`. A distance stays missing when the nearest Polish area is farther than the
border (the GDOŚ layers stop there); about one site in six has no national park distance for that reason. A site with
all four missing keeps no keys (about 1,000 of 282k), so the card hides the section.

## Recount of 110 kV lines (`backfill-lines`)

Recounts `independent_110_lines_near` on every stored site from the current OSM extract. Needed after a change to
`physical_lines`; a new search writes the count by itself. Back up first and run outside 21:00-07:00:

```bash
docker exec dclh-api-1 dclh backfill-lines                       # dry run: sites to write, highest count before and after
docker exec dclh-api-1 dclh backfill-lines --write --limit 30000 # repeat, vacuuming `sites` between, until 0 written
docker exec dclh-api-1 dclh rescore-all                          # dry run; --write (points and card text) with the owner's yes
```

## Which GPZ the published MW belongs to (`backfill-gpz`)

Fills `published_gpz` (station name, distance, group, and the nearer GPZ without data) on stored sites. The MW, the score
and the verdicts do not change. Each MW is compared with the saved edition of the list it was read from, so a monthly refresh does not get in
the way. Only sites where the station is certain are written ("zgodne"). A site whose edition was not kept, whose nearest
station has another MW in that edition ("konfliktowe"), or where another station within reach publishes the same MW
("nierozstrzygnięte"), is counted and left to its next search. New searches write it by themselves.
Back up first and run outside 21:00-07:00:

```bash
docker exec dclh-api-1 dclh backfill-gpz                       # dry run
docker exec dclh-api-1 dclh backfill-gpz --write --limit 30000 # with the owner's yes; vacuum `sites` between, until 0 written
```

## PSE station information (`backfill-station-res`, `import-manual pse_station_notes`)

Wind and PV MW near each PSE node (from the latest `osm_power` snapshot) and the owner's station notes; informational.

```bash
docker compose -f infra/docker-compose.yml run --rm api dclh backfill-station-res           # dry run: top stations
docker compose -f infra/docker-compose.yml run --rm api dclh backfill-station-res --write   # after each OSM refresh
docker compose -f infra/docker-compose.yml run --rm api dclh import-manual pse_station_notes data/manual/pse_stations_notes.csv
```

## Context facts on stored sites (`backfill-rail`)

`dist_rail_km`, the distance to the nearest railway line in use (TAK 1.24, OSM `railway=rail` without `service=*`
or `usage=tourism`), scores no points. A search fills it; for stored sites it comes from their geometry and the
stored OSM extract, with no score change and nothing in `site_history`. Outside the nightly window:

```bash
docker exec dclh-api-1 dclh backfill-rail                           # dry run: how many sites would be written
scripts/backup_db.sh
docker exec dclh-api-1 dclh backfill-rail --write --limit 30000     # repeat until 0 written
docker exec dclh-db-1 psql -U dclh -d dclh -c "VACUUM (PARALLEL 0) sites"   # after every batch
```

Each written row rewrites its `detail`, so batch it and vacuum between batches, as for `rescore-all`. Only sites
whose stored distance differs are written, so a rerun continues where the last one stopped.

## Cable route proxy on stored sites (`backfill-route`)

`route_corridor` (C5): a straight line from the site to the nearest operator GPZ and to the nearest PSE 220/400 kV
node, with the shares of built-up land, protected areas (GDOŚ) and forest in a corridor `route.corridor_m` wide
(default 200 m, `verified: false`) and the crossings of rail, motorways and rivers (OSM). `estimated`,
informational: no score, profile or `site_history` change. A route longer than `route.max_km` (30) keeps its length
only. Built-up land (BDOT10k `OT_PTZB_A`) and forest come from the powiat's BDOT10k zip, so for a corridor that
leaves the powiat they cover only its inside part (`covered_pct`, said on the card). A search fills the fact for its
powiat; stored sites get it from their geometry, powiat by powiat; a powiat without a stored zip is skipped and
reported. Outside the nightly window, with no job or other backfill running (`pgrep -af 'dclh backfill|compose
run'`), after `scripts/backup_db.sh`. `docker compose run --rm`, not `docker exec`, so a deploy does not kill it:

```bash
docker compose -f infra/docker-compose.yml run --rm worker dclh backfill-route --powiat 0810   # dry run, one powiat
docker compose -f infra/docker-compose.yml run --rm worker dclh backfill-route --write --limit 30000
docker exec dclh-db-1 psql -U dclh -d dclh -c "VACUUM (PARALLEL 0) sites"   # after every batch
```

The first run cuts the motorways and rivers out of the OSM extract (`osmium tags-filter`, about 1.5 min, needs
about 1.8 GB free memory; cached next to the snapshot). Sites that already hold the key are skipped, so a rerun
continues where the last stopped; `--refresh` recomputes them. Pages are taken in `site_id` order, one short
transaction each. The output reports the BDOT10k read time and the milliseconds per site.

## Private distribution operators (`ure_osd`, `backfill-osd`)

`osd_private_in_gmina` and `osd_private_110kv_in_gmina` name the private distribution operators (URE register)
whose licence area covers the site's gmina; informational, no points. The data comes from the register and the licence
PDFs (`docs/SOURCES.md`, `ure_osd`), not from the database, so no migration. The 35 operators with a 110 kV network are
placed by `config/ure_osd_areas.csv` (read by hand, keyed by `dkn`); the others by the text parser. Refresh when the
register changes (a new 110 kV licence needs a CSV row):

```bash
docker compose -f infra/docker-compose.yml run --rm worker dclh fetch ure_osd        # about 10 min (one PDF per 2.6 s)
docker compose -f infra/docker-compose.yml run --rm worker dclh backfill-osd         # dry run
scripts/backup_db.sh
docker compose -f infra/docker-compose.yml run --rm worker dclh backfill-osd --write --limit 30000   # repeat until 0 written
docker exec dclh-db-1 psql -U dclh -d dclh -c "VACUUM (PARALLEL 0) sites"   # after every batch
```

Searches pick the layer up from the saved snapshot. A site in no PRG gmina keeps the fact missing; a gmina with no
operator gets an empty value ("none found": the register's areas are free text, so this is not "none exist").

## Search funnel level 2 (`deepen` job)

KIUG soil and KIMPZP zoning points for stored sites, in place, without searching the powiat again
(PLAN.md, "Search funnel"). Qualifying sites: not excluded, not red in every profile, `score >= funnel.min_score`
(`config/scoring.yaml`), plus watched and pipeline sites; one deepened within `funnel.max_age_days` is skipped.

```bash
docker compose -f infra/docker-compose.yml exec api dclh enqueue deepen --payload '{"powiat": "1002"}'
docker compose -f infra/docker-compose.yml exec api dclh enqueue deepen --payload '{"site_ids": ["site-0123456789ab"]}'
```

Add `"not_after": "<ISO time>"` to stop at a time (the night window end), `"limit": N` to cap a powiat run. The
job runs in chunks of 50 sites (about 5 minutes each) and writes each chunk in its own transaction, so a stop
loses at most one chunk (its answers stay in the response cache). The run summary in Zadania shows `deepened`,
`changed` (score or verdict moved), `remaining`, the KIUG/KIMPZP answer counts and `step_seconds`. A chunk
where over half of the KIUG points got no answer is refused (an outage must not stamp sites as checked); two
failed chunks in a row fail the job. Sites deepened get today's scoring rules (not only the soil effect).
A re-search of a powiat keeps the soil and KIMPZP facts of a site whose `site_id` did not change.

`search.sampling` in `config/scoring.yaml` picks where level 2 happens. `inline` (until 21.12.2026): the search asks
KIUG and KIMPZP for every kept site. `deferred` (default): the search stops at level 1, and `plan_searches` (21:00)
queues one `deepen` job `{"all": true, "not_after": ...}` **before** the night's searches. It takes the qualifying
sites of the whole AOI, highest score first, for at most `funnel.night_hours` (2); the searches get the rest of the
window, and leftovers wait for the next night (one such job at a time). On 21/22.12.2026 the job stood behind the
searches and got no time. Config is read at job start, so changing it needs a deploy of the file only (no restart of
the database). To go back, set `inline`: sites stay as they are.

## Existing buildings on stored sites (`backfill-buildings`)

`built_up_pct` and `built_free_ha` (every BDOT10k building, any function) block a site that is already built on
(`docs/SCORING.md`, profiles). A search fills them; for stored sites they come from the powiat BDOT10k zips already
in the snapshot store. No score change and nothing in `site_history`, but the verdicts change, so `reprofile` follows.
Outside the nightly window and with no job running:

```bash
docker exec dclh-api-1 dclh backfill-buildings                        # dry run: powiats, sites to write, zips missing
scripts/backup_db.sh
docker exec dclh-api-1 dclh backfill-buildings --write --limit 30000  # repeat until 0 written
docker exec dclh-db-1 psql -U dclh -d dclh -c "VACUUM (PARALLEL 0) sites"   # after every batch
docker exec dclh-api-1 dclh reprofile
```

Zips evicted from the local cache are downloaded from R2 as their powiat comes up (since 19.12.2026), so the local
cache fills and evicts as the run goes. A powiat listed as missing has stored sites but no stored zip at all: its
sites keep "Brak danych: zabudowy terenu" until its next search.

## Site snapshots (regression check around scoring changes)

Two read-only commands; they never write to the database. Snapshot before and after a rescore, then diff:

```bash
uv run dclh snapshot-sites --site site-8cb533d084db --site site-5b98a44d8408 --site site-0e03a53b846f \
  --site site-4755d239dc1f --site site-cb505a5f0870 --gmina 080504 --out before.json
# ... change scoring, `dclh search <powiat> --write` ...
uv run dclh snapshot-sites <same arguments> --out after.json
uv run dclh diff-snapshots before.json after.json [--threshold 5]
```

`--site` and `--gmina` (TERYT) add up: every listed site plus every site whose representative point lies in the
gmina. Each entry has score, upside, verdict per profile, category points, flags, nearest 110/SN GPZ (name,
distance) and estimated MW and area. The diff lists verdict changes in any profile, score moves above the
threshold (default 5 points) and sites present in only one file. The five Rzepin RTB sites above are the
reference set for the Rzepin improvement spec.

## RCN land prices (transactions)

The site card's "Ceny transakcyjne (RCN)" reads the table `land_transactions`, filled from the national RCN WFS.
Needs migration 0020 and `DCLH_CONTACT_EMAIL`. Import one powiat (about 1 s per 1,000 parcel records, a few
minutes for a big powiat; safe to repeat, rows are upserted by transaction id):

```bash
docker compose -f infra/docker-compose.yml run --rm worker dclh import-rcn 0805   # powiat słubicki
```

Or queue the jobs: `dclh enqueue import_rcn --payload '{"powiat": "0805"}'` for one powiat, `'{"all": true}'` for one job
per powiat of the AOI. The scheduler does the `all` run on the 1st of each month at 10:00. Check
"Pokrycie danych" on the Sources page: "Transakcje RCN" per powiat, "słabe dane" under 20. No notary, deed number or
party is stored. If a powiat returns nothing, check the axis order first (the service wants northing first).

## Adding a source connector

1. Add or update the entry in `config/sources.yaml` (id, plan, cadence, probes).
2. Create `pipeline/dclh_pipeline/sources/<id>.py` with a `Source` subclass: `fetch()` saves the raw response
   through `SnapshotStore`, and `parse()` returns a normalised (Geo)DataFrame in EPSG:2180.
3. Save a small real response as a fixture under `tests/fixtures/<id>/` and test `parse()` against it.
4. Run it through `run_source()`, which handles failure, fallback to the last good snapshot and the
   `SOURCE_FAILURE` event.

## Grid capacity: DSO and PSE data (Phase 3)

Tauron and Energa have connectors (endpoints verified 19.10.2026, `docs/SOURCES.md`). Run them from the VPS:

```bash
uv run dclh fetch tauron    # 513 GPZs with MW, group and location; about 6 POST requests
uv run dclh fetch energa    # the statutory load-capacity PDF, per group of 110 kV nodes
```

The PSE lists are monthly XLSX files on the PSE page "Wykaz obiektów planowanych do przyłączenia" (the date is in
the file name). Download the newest ones and import them as they are:

```bash
uv run dclh import-manual pse_closed ~/20260204_Lista_rozdzielni-brak_mozliwosci_przylaczenia.xlsx
uv run dclh import-manual pse_odb ~/Informacje_publikowane_zgodnie_z_Art_7_ust_8l_ustawy_PE_stan_na_31_08_2026.xlsx
rm ~/Informacje_publikowane_*.xlsx   # it names applicants; only the reduced table is stored
```

The planned load stations come from PSE's monthly PDF "Informacja o dostępności mocy przyłączeniowej do sieci
przesyłowej" (link on `…/krajowy-system-elektroenergetyczny/informacja-o-dostepnosci-mocy-przylaczeniowej`). Import
the PDF as it is; the stations are placed from `data/manual/pse_planned_station_coords.csv` and any station without a
row there is reported in the log and left out:

```bash
uv run dclh import-manual pse_avail ~/informacja_o_dostepnosci_mocy_przylaczeniowej_do_sieci_przesylowej.pdf
```

Sites already stored pick the new layer up at their next scoring; a new search or check uses it at once.

`pse_odb` keeps only the `ODB` rows and only station, voltage, MW, status and dates: the applicant column is
never read, and the snapshot is the reduced CSV, not PSE's file. Enea (owner decision) and anything else without
a connector still go through the canonical CSV/XLSX columns (`data/manual/README.md`):

```bash
uv run dclh import-manual enea  data/manual/enea_2026-10.csv     # or energa, tauron as a fallback
uv run dclh import-manual pse_avail  data/manual/pse_avail_2026-10.csv   # planned stations as a CSV with coordinates (or PSE's PDF)
```

The command checks every row first and stores a snapshot under `data/raw/<source>/` only if all are valid (the
original file stays where it is). A bad row fails the whole import and prints its row number; nothing is stored,
so fix the file and run it again.

`dclh search` uses the newest good snapshot of each of these sources; a source never loaded stays "brak danych".
Tauron gives locations. Energa and Enea GPZ names are matched to OSM GPZs, and the PSE stations to OSM 220/400 kV
nodes, by name: a fuzzy match needs a score of at least `grid.gpz_match_min_score` (90), a clear winner and no
station of another DSO. Check the result, and put any other match in `data/manual/gpz_mapping.csv` (it always
wins; it is copied into the image, so rebuild after editing it):

```bash
uv run dclh gpz-report   # match rate per source; CSV of every name and its reason under data/reports/
```

## OSM power grid (substations and lines)

```bash
uv run dclh fetch osm_power   # streams the ~2 GB Poland extract; run on the VPS
```

A download whose size differs from `Content-Length` is rejected, as is an extract with fewer than 1,000
substations or substations outside Poland. Substation names and operators feed the GPZ matching.

The download is about 2 GB and takes minutes. To parse the snapshot you already have without downloading again:

```bash
uv run dclh fetch osm_power --reuse
```

After the row counts, `fetch osm_power` prints a breakdown: substations by class, how many 110 kV GPZs have a name
and an operator tag (and which DSO), 110 kV substations owned by someone else (powered-brownfield candidates), and
lines by voltage. The first real numbers go into `docs/STATUS.md`.

The last line before the counts shows the peak memory of the parse. On the 2 GB VPS the first version of the parser
(one pass with a location index for every node in Poland) was killed by the out-of-memory killer (`Killed` at the end
of the log). The parser now reads in three passes and keeps only the nodes that power ways use. Run long fetches in the
background (`exec -d worker sh -c '... > /data/osm_fetch.log 2>&1'`) and check the end of the log.

## Troubleshooting

| Symptom | Check |
|---|---|
| Top bar says "Baza danych niedostępna" | `docker compose … ps db` and `logs migrate` |
| Top bar says "API niedostępne" | `logs api`; is `migrate` finished (exit 0)? |
| Map has no background ("Podkład mapowy niedostępny") | The VPS cannot reach `tiles.openfreemap.org` through Caddy `/basemap/*` (check `docker compose logs caddy`), or `VITE_BASEMAP_STYLE` points to an unreachable style |
| `/tiles/catalog` is empty | Expected until Phase 1 creates views in the `tiles` schema |
| Discovery shows ✗ everywhere | Running outside Poland, or outbound traffic is filtered |
| Scheduler restarts in a loop | It must be started with the absolute path `/usr/local/bin/supercronic` |

## Disk space

The VPS disk (59 GB) filled up on 30.10.2026: the nightly search keeps every EGiB page (`data/raw/egib`) and every
answer it downloads (`/data/http-cache` in the `dclh-data` volume), and nothing was ever deleted. Now:

- New EGiB pages are stored gzipped (`<sha256>.gml.gz`, about 14 times smaller). Pages stored before that stay plain
  until you compact them once, when no search is running (it refuses otherwise; it frees about 13 GB):
  `docker compose -f infra/docker-compose.yml exec worker dclh compact-egib`
- RCN snapshots (one JSON per powiat) are stored gzipped since 13.11.2026 (`<sha256>.json.gz`). Older ones stay
  plain until compacted once, when no RCN import is pending or running (it refuses otherwise):
  `docker compose -f infra/docker-compose.yml exec worker dclh compact-rcn`
- Each search first deletes expired cache answers (40 days) and then the oldest ones until the cache is at most 1.5 GB
  (about the last 8 powiats; a search adds about 0.17 GB, measured 15/16.12.2026).
- A search that starts with less than 3 GB free (data folder or temp folder) stops at once with
  `No space left on device` in the job error. It is not counted as an attempt, so the planner retries the powiat.
  Measured 15/16.12.2026: free space fell by at most 0.33 GB during a search; outside the cache, a search leaves
  about 40 MB behind (raw data and database), so a 16-powiat night uses about 0.7 GB.

- **Raw data in Cloudflare R2.** With the four `DCLH_R2_*` variables in `infra/.env`, every new object and manifest of
  `data/raw` is also uploaded to the private bucket under the same key (`<source>/objects/<xx>/<sha256><suffix>`), with
  its sha256 in the object metadata. `data/raw` then keeps only the most recently used objects, at most
  `DCLH_R2_CACHE_GB` (default 2 GB); an evicted object is downloaded again when a search or check needs it. An object
  leaves the disk only when R2 reports the same size and sha256, so a failed upload (logged as `R2 upload of ... failed`)
  never loses data. Files used in the last hour are never evicted. Derived files (`*.power-*.osm.pbf`, parsed pickles,
  GDAL `.gfs`/`.properties` sidecars) are not uploaded and stay local; they are small.
  Without the variables everything works as before on the local disk.
- **One-time move of the existing `data/raw`** (about 15 GB, a few hours; run it in the day window, 07:00–21:00,
  it refuses while a search runs and is safe to repeat): `docker compose -f infra/docker-compose.yml exec worker dclh
  migrate-raw-to-r2` (`--dry-run` only counts; `--keep` verifies without freeing). It uploads with 8 parallel
  connections, verifies size and sha256 of every object in R2, and only then trims the disk down to the cache cap.
  If any object fails verification nothing is deleted; run it again. R2 cost: stored GB above the free 10 GB
  (about 0.015 USD per GB-month), no egress fees.
- `dclh r2-trim` trims `data/raw` to the cap on demand (parallel checks against R2; use it if the migration stopped
  before its last step). The cap is also enforced during searches, once about 10 % of it was added.
- Keep the bucket private (no r2.dev URL, no custom domain): the backups hold the team's notes.

To see what takes the space: `df -h /`, `docker system df`, `du -sh data/raw/*`, and
`docker compose -f infra/docker-compose.yml exec worker du -sh /data/http-cache`. Deleting `/data/http-cache`
is always safe (searches download again); `data/raw` holds the evidence behind stored sites, so do not delete it (with R2 on, the bucket is the full copy and
`data/raw` is the cache, but still never delete the manifests there).

## Site feedback ("Zgłoś błąd")

Reports are on the "Zgłoszenia" screen (flag icon; an admin approves or rejects them there; button "Eksportuj CSV", UTF-8 with BOM, `;` separator, opens in Excel).
From the shell: `docker exec dclh-db-1 psql -U dclh -d dclh -c "SELECT reason, status, count(*) FROM site_feedback GROUP BY 1, 2"`.
The free text is personal data: delete a report from the card (author or admin) or with `DELETE FROM site_feedback WHERE id = ...`.

## Database backups

`scripts/backup_db.sh` dumps the database (pg_dump custom format, about 1.9 GB at the end of December 2026) to
`~/backups/dclh-nightly-<date>-<time>.dump`, checks that `pg_restore` can read the dump, uploads it to R2 and then
keeps only the newest nightly dump on the disk (`KEEP=3` keeps more, `BACKUP_DIR=...` writes elsewhere). One, because
the dumps share the 59 GB disk with the database and R2 holds the last 30 (owner's decision 30.12.2026). When R2 did
not take the dump, the newest 3 stay. Dumps with other names, such as the ones made by hand before a risky deploy, are never deleted. Nightly host cron, after the 21:00–07:00 search window
(the VPS runs on Warsaw time):

```
15 7 * * * /home/piotr/dc-land-hunter/scripts/backup_db.sh >> /home/piotr/backups/backup.log 2>&1
```

**Off-site copy in R2.** With the `DCLH_R2_*` variables set, the script also uploads each dump to the bucket as
`backups/<name>.dump` (a one-off `scheduler` container runs `dclh r2-put`, which verifies size and sha256). A failed
upload is printed as `WARNING: R2 upload failed` and makes the script exit 1; the local dump stays. Without the
variables the script prints "R2 not configured" and skips the upload (`R2_UPLOAD=0` skips it on purpose). So the
dumps now also cover a lost VPS, and `KEEP` can stay small.

Retention in R2: after each upload `dclh r2-put --keep-newest 30` deletes all but the 30 newest dumps in `backups/`
(`R2_KEEP=14 scripts/backup_db.sh` changes it). The bucket token (Object Read & Write) cannot set lifecycle rules,
which is why this is done by the script; `dclh r2-lifecycle` exists for a token that may edit the bucket.

To fetch a dump for a restore, download it in the Cloudflare dashboard, or
`aws s3 cp --endpoint-url <DCLH_R2_ENDPOINT> s3://dc-land/backups/<name>.dump .` with the same keys.

Restore into a fresh database (stop the app first: `docker compose -f infra/docker-compose.yml stop api worker
check-worker scheduler martin`):

```bash
docker compose -f infra/docker-compose.yml exec -T db sh -c \
  'dropdb -U "$POSTGRES_USER" --if-exists dclh_restore && createdb -U "$POSTGRES_USER" dclh_restore'
docker compose -f infra/docker-compose.yml exec -T db sh -c \
  'pg_restore -U "$POSTGRES_USER" -d dclh_restore --no-owner' < ~/backups/dclh-nightly-<date>-<time>.dump
```

Check `dclh_restore`, then rename it to the live name with `ALTER DATABASE` (or point `POSTGRES_DB` at it).

## Logs

Docker drops a container's log when the container is recreated, which every deploy does, and a capped json log
(20 MB × 3 per container) is all it keeps otherwise. The two workers therefore also write their log to the
`dclh-data` volume, rotated at 20 MB × 5:

```bash
docker compose -f infra/docker-compose.yml exec worker tail -n 200 /data/logs/worker.log
docker compose -f infra/docker-compose.yml exec worker grep -h ERROR /data/logs/worker.log*
```

## Slow queries

The db service preloads `pg_stat_statements`, and migration 0016 creates the extension. The slowest queries since
the last database restart (or `SELECT pg_stat_statements_reset()`):

```bash
docker compose -f infra/docker-compose.yml exec db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "
  SELECT calls, round(mean_exec_time) AS mean_ms, round(total_exec_time / 1000) AS total_s, left(query, 100)
  FROM pg_stat_statements ORDER BY total_exec_time DESC LIMIT 15"'
```

## Source discovery on the VPS (automatic publish)

`scripts/publish_discovery.sh` runs `dclh discover` with the browser capture, commits the new report and
`docs/SOURCES.md` only when they changed, then pulls and pushes to `main`. It never force-pushes; if the
rebase or push fails it stops and leaves the commit local.

Prerequisites on the VPS: the repo clone with push access, `uv sync --extra discovery`, Chromium and its
system libraries (`playwright install chromium` and `install-deps`), and a clean tracked tree.

Weekly cron (Mondays 05:30 Warsaw time, the VPS's local time zone):

```
30 5 * * 1 cd /home/piotr/dc-land-hunter && RAN_FROM="VPS" scripts/publish_discovery.sh >> /home/piotr/discovery.log 2>&1
```

Check the log after each run. A failed run prints the reason and exits non-zero.

## Discovery follow-up for the open sources (run on the VPS)

`dclh discover` only says a source is reachable. `dclh discover-followup` asks the next question for the sources that
block the hard filters and the zoning layer, and prints a verdict for each (it needs `DCLH_CONTACT_EMAIL`, which the
containers take from the VPS `infra/.env`):

```bash
cd ~/dc-land-hunter
docker compose -f infra/docker-compose.yml exec worker dclh discover-followup
```

It takes a few minutes (one request per second per host). The report is printed first, then saved to
`<data dir>/discovery/followup-<date>.md` (`/data/discovery` in Docker, `data/discovery` on the host). If the save fails
it says so and the printed report is still complete. Keep a copy of the output with `| tee ~/followup.md`. Sections:
1. **bdot10k**: does the powiat index (`BDOT10k_powiaty`) carry a download link per powiat?
2. **kimpzp**: is there a WFS next to the WMS, and what does the WMS answer at a parcel in the Reguły plan area?
3. **isok**: which WFS, WMS or ATOM services does the INSPIRE page list, and do they answer GetCapabilities?
4. **ru**: which API addresses are in the JavaScript of the Rejestr Urbanistyczny modules?

A section that fails prints `FAILED` and a verdict "could not be checked"; the others still run. Paste the report back,
then record the confirmed endpoints in `docs/SOURCES.md`. No connector uses an endpoint before that.

## KW number coverage probe (test ride, run on the VPS)

`dclh kw-probe` measures how many parcels of the scored sites show a land register (KW) number in the public EGiB
services. For each parcel it asks ULDK for a point inside it and KIEG (`integracja.gugik.gov.pl`) GetFeatureInfo at that
point. It writes nothing to the database. Each parcel costs about 3 s, so the defaults take the top 50 sites and stop at
300 parcels (about 15 minutes):

```bash
cd ~/dc-land-hunter
docker compose -f infra/docker-compose.yml exec worker dclh kw-probe | tee ~/kw-probe.txt
# options: --sites 50 --max-parcels 300 --powiat 1421
```

The report shows each status as a share of all parcels (`kw`, `answer_without_kw`, `no_answer`, `error`), a table per
powiat, and how many sites have at least one KW number. It ends with one raw answer per powiat and status. It is saved
to `<data dir>/discovery/kw-probe-<date>.md` and `.csv`. Paste the report back. The raw samples show whether a
county's answer has a KW field under another format, which the pattern `AAAA/NNNNNNNN/C` would miss.

## Live samples for test fixtures (run once per place, on the VPS)

`dclh capture-sample` records one small live response from EGiB (WFS, 20 parcels) and ULDK for a point, plus a
metadata file with URLs, status codes and hashes. It writes to `tests/fixtures/live/<place>/` and is meant to be
committed, so the parsers can be tested against what the services really return.

```bash
cd /home/piotr/dc-land-hunter
git pull --ff-only origin claude/bold-mayer-shpf2t
uv sync
export DCLH_CONTACT_EMAIL="<your contact address>"   # goes into the User-Agent, not into git
uv run dclh capture-sample --name "CGE Konin" --lon 18.2514 --lat 52.2360 --radius-m 300
git add tests/fixtures/live && git commit -m "Live sample: CGE Konin" && git push origin claude/bold-mayer-shpf2t
```

The Konin coordinates are an estimate ("north of Konin near a retail park"; the plot is not public). Check the
point on the Geoportal map first and pass the right `--lon`/`--lat`. Keep `--radius-m` small.

## Deploying to the VPS

The repo is checked out at `/home/piotr/dc-land-hunter`. **No edits on the VPS, deploy only from `main`.**
Every change goes through a pull request and is merged to `main` first; the VPS only ever pulls.
Editing files there (it happened with the OSM memory and voltage work) makes the checkout drift from git and
the next `git pull` fails or silently loses the change.

```
cd ~/dc-land-hunter
scripts/deploy.sh
```

The script refuses to run on a dirty tree or on any branch other than `main`, fast-forwards to
`origin/main`, rebuilds, shows `docker compose ps`, removes dangling images and caps the BuildKit cache at 2 GB
(`DCLH_BUILD_CACHE_KEEP=3GB scripts/deploy.sh` changes the cap), prints the free disk and the commit it deployed.
A second `scripts/deploy.sh` started while one runs waits for it (lock `/tmp/dclh-deploy.lock`, up to 15 minutes)
and then deploys the `main` of that moment. The lock covers only this script: do not run `docker compose up` or
`build` for production by hand, and do not deploy while a command runs in the `api` or `worker` container.
Docker has no "keep the last N images" setting; tagged images (`postgis`, `martin`, the `node` build base) are
deliberately kept, so they are not pulled again from Docker Hub. If it refuses because
of local changes, do not stash them blindly: look at `git diff`, move anything worth keeping into a branch
on your own machine and open a pull request, then `git checkout -- .` on the VPS.

Hard-refresh the browser afterwards (Ctrl+Shift+R). `infra/.env` exists only on the VPS and is not in git.

Snapshot manifests (`data/raw/<source>/manifest.jsonl`) store paths relative to the data folder, and the
compose file bind-mounts the repo's `data/raw` at `/data/raw`. The host and the containers therefore share
**one** snapshot store: `uv run dclh ...` on the host and `docker compose exec worker dclh ...` see the same
snapshots. The container user `dclh` is uid 1000, the same as the VPS owner; keep it that way or the mount
becomes unwritable. Other runtime output (discovery reports, logs) stays in the `dclh-data` volume.

## Production checklist

Before the VPS serves real users, the owner confirms these in `infra/.env` on the VPS (the file is not in git, so the
compose defaults apply to anything unset):

- `POSTGRES_PASSWORD` is set to a strong value. The compose default is `dclh`, which must not reach production.
- `DCLH_CONTACT_EMAIL` is a real address. The pipeline puts it in the User-Agent of its requests to public sources,
  and the default is a placeholder (`.invalid`).
- `SITE_ADDRESS` is the public domain, so Caddy serves HTTPS with its own certificate. The default `:80` is plain HTTP.
- Port 8080 (`HTTP_PORT`) must not be reachable from the internet. The compose file publishes it on all interfaces
  (`"${HTTP_PORT:-8080}:80"`), and Docker-published ports bypass UFW, so `ufw deny 8080` does not close it. Check
  from outside (for example `curl -m 5 http://<vps-ip>:8080/` from another machine), then set
  `HTTP_PORT=127.0.0.1:8080` in `infra/.env` if it answers, and recreate the web container.

## Dependency audit

`.github/workflows/audit.yml` runs `pip-audit` on the runtime part of `uv.lock` and `pnpm audit --prod
--audit-level high` on `web/pnpm-lock.yaml`: on every PR that changes a lock file or a manifest, every Monday
06:00 UTC, and by hand (Actions tab, "Run workflow"). A failure names the package and the fixed version. Fix with a
patch bump on a branch (`uv lock --upgrade-package <name>`; `pnpm add <name>@<version>` in `web/`), then deploy.
The same checks locally:

```bash
uv export --frozen --no-dev --no-emit-workspace --no-hashes -o /tmp/req.txt && uvx pip-audit==2.10.1 -r /tmp/req.txt --disable-pip --no-deps
```

```bash
cd web && pnpm audit --prod --audit-level high
```
