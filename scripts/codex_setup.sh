#!/usr/bin/env bash
# Setup script for a Codex cloud environment (paste `bash scripts/codex_setup.sh` in the environment's settings; use
# the same line as the maintenance script). Codex has internet only while this runs, so it installs everything the
# checks in AGENTS.md need. No secrets are needed. Not for the VPS.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

command -v uv >/dev/null || { echo "uv is missing: use the 'universal' image or install uv first" >&2; exit 1; }
command -v pnpm >/dev/null || { echo "pnpm is missing: set Node.js 22 in the environment" >&2; exit 1; }

uv sync --frozen
(cd web && pnpm install --frozen-lockfile)

echo "Ready. Database tests skip here (no PostGIS); CI runs them."
