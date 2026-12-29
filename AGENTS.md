# AGENTS.md: DC Land Hunter

Instructions for Codex (and any other agent that reads `AGENTS.md`). `CLAUDE.md` holds the project rules for every
agent: read it before you review or change anything. This file adds only what is specific to Codex.

## Your role

Claude Code writes the code; Codex checks it independently. Unless Piotr (the owner) asks for more:

- Review and test. Report what you find; do not fix it, push, merge or deploy.
- Never run a command against production: the VPS, its database, its jobs or `scripts/deploy.sh`.
- The one exception is `ssh dclh-qa <command>`, a read-only view of the server (`ssh dclh-qa` lists the commands,
  `docs/QA_REPORTS.md` explains the JSON reports). Use it
  when Piotr asks about the live server. Never log in to the VPS with another user or key, `piotr@` included. Log lines
  can hold IP addresses: do not copy them into a report, a PR or a file.
- Answer Piotr in Polish. Code, comments and docs stay in English.
- The skills named in `CLAUDE.md` live in `.claude/skills/`. Read the `SKILL.md` as a plain file when one applies.

To test a pull request, follow `.agents/skills/qa-pr/SKILL.md`.

## Where to look

- What the product is for, and the domain: `CLAUDE.md`, sections 1-3. "What changed since the brief" wins over them.
- What works now: `docs/STATUS.md`, "Current state". Plans and acceptance criteria: `docs/PLAN.md`.
- Services, code layout, schedule: `docs/STACK_MAP.md`. Commands: `docs/RUNBOOK.md`.
- Scoring rules: `docs/SCORING.md` and `config/scoring.yaml`. Terms: `GLOSSARY.md`.

## Checks

```bash
uv sync --frozen
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run dclh config-check && uv run pytest
cd web && pnpm install --frozen-lockfile && pnpm lint && pnpm typecheck && pnpm test && pnpm build
```

Database tests skip without `DCLH_TEST_DATABASE_URL`. They wipe the schema, so it must name a throwaway `*_test`
database, never the compose `db` (`docs/RUNBOOK.md`, "Local development"). Report skipped tests as skipped, not passed.
With no PostgreSQL running, `test_mcp_with_a_made_up_token_is_401` fails (connection refused); CI has a database.

## Code Review Rules

CI covers formatting, lint and types: do not comment on them. Report only what would reach a user, the data or production.

### Honest data

- Missing data stays `missing` and visible. It must never become zero, a pass, or a better verdict: an absent plan
  means "unknown", not "bad" or "good".
- A derived value keeps its `source_id`, `as_of` and `confidence`.
- Grid scores are proxies. No text, API field or MCP answer may say or imply that connection power is available.

### Geometry and scoring

- Distances, areas and buffers are computed in EPSG:2180. EPSG:4326 is only for display and tiles.
- Search, deepening, parcel check and rescore must rate a site the same way (`scoring/rating.py` picks the rules).
  A scoring change in one path only is a defect; so is one that says nothing about the stored sites (`rescore-all`).

### Production safety

- A migration must run on the live `sites` table (hundreds of thousands of rows) without a long lock or data loss.
- Automated tests and QA never write to a real database or call live public services.
- This repository is public. No secrets, personal data or land-owner contacts in code, fixtures, logs or docs.
