#!/usr/bin/env bash
# Fixture generate + schema + allowlist set compare + fail-closed negative tests.
# Never reads real agent data. Run before the first deploy (and before pushing site changes).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FIX="$ROOT/tests/fixtures"
TMP="$(mktemp -d /tmp/botmap-predeploy-XXXXXX)"
trap 'rm -rf "$TMP"' EXIT

mkdir -p "$TMP/idx"
python3 - "$FIX/index.sql" "$TMP/idx/index.db" <<'PY'
import sqlite3, sys
con = sqlite3.connect(sys.argv[2]); con.executescript(open(sys.argv[1]).read()); con.commit(); con.close()
PY

mkdir -p "$TMP/out" "$TMP/idx"
export BOT_MAP_AGENTS_ROOT="$FIX/agents" BOT_MAP_INDEX_DB="$TMP/idx/index.db"
export BOT_MAP_PROJECTS_JSON="$FIX/projects.json" BOT_MAP_PUBLISHED_PROJECTS_JSON="$FIX/published_projects.json"
export BOT_MAP_CLUSTERS_JSON="$FIX/clusters.json" BOT_MAP_NOW_MS=1800000000000
export BOT_MAP_TZ=America/Los_Angeles BOT_MAP_TZ_ABBR=PT OUT="$TMP/out/status.json"

echo "== fixture generate"
python3 "$ROOT/scripts/generate.py"
BOT_MAP_WORKERS=3 OUT="$TMP/out/status-workers.json" python3 "$ROOT/scripts/generate.py"
cmp "$TMP/out/status.json" "$TMP/out/status-workers.json"

echo "== schema, leak, allowlist and fail-closed checks"
python3 "$ROOT/scripts/predeploy_checks.py" "$ROOT" "$TMP"
echo "PREDEPLOY OK"
