#!/usr/bin/env bash
# One-shot: regenerate the feed, and if it changed (ignoring timestamps) commit + push
# status.json to the Pages branch as a single commit. No loop, no cron. Safe to run any time.
#
# Auth for pushes: git uses `gh auth git-credential` (stored gh login, or GH_TOKEN /
# GITHUB_TOKEN with `repo` scope in the environment). No token is ever written to the repo.
#
# Env (all optional): BOT_MAP_REPO (default jlmcnamara/bot-map), BOT_MAP_SITE_DIR,
# BOT_MAP_AGENTS_ROOT, BOT_MAP_INDEX_DB, BOT_MAP_TZ/BOT_MAP_TZ_ABBR,
# BOT_MAP_HEARTBEAT_MIN (default 0 = never push an unchanged feed).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

export BOT_MAP_TZ="${BOT_MAP_TZ:-America/Los_Angeles}" BOT_MAP_TZ_ABBR="${BOT_MAP_TZ_ABBR:-PT}"
export BOT_MAP_AGENTS_ROOT="${BOT_MAP_AGENTS_ROOT:-/home/box/agent-data/agents}"
if [ -z "${BOT_MAP_INDEX_DB+x}" ] && [ -f /home/box/agent-data/search-index.db ]; then
  export BOT_MAP_INDEX_DB=/home/box/agent-data/search-index.db   # set => strict: unreadable index refuses publish
fi
export OUT="${OUT:-$ROOT/state/status.json}"
REPO="${BOT_MAP_REPO:-jlmcnamara/bot-map}"
SITE="${BOT_MAP_SITE_DIR:-$ROOT/pages-site}"
HEARTBEAT_MIN="${BOT_MAP_HEARTBEAT_MIN:-0}"
GIT=(git -c credential.helper= -c "credential.helper=!gh auth git-credential")

mkdir -p "$ROOT/state"
exec 9>"$ROOT/state/refresh.lock"
flock -n 9 || { echo "refresh: another run is in progress; skipping"; exit 0; }

# 1. regenerate (fail-closed: nonzero exit leaves the last good feed and Pages untouched)
python3 "$ROOT/scripts/generate.py"

# 2. make sure the Pages checkout exists and is current
if [ ! -d "$SITE/.git" ]; then
  "${GIT[@]}" clone --quiet --branch gh-pages --single-branch "https://github.com/$REPO.git" "$SITE"
fi
"${GIT[@]}" -C "$SITE" pull --quiet --ff-only origin gh-pages

# 3. skip when unchanged except timestamps
new_sig="$(python3 "$ROOT/scripts/feed_sig.py" "$OUT")"
old_sig="$(python3 "$ROOT/scripts/feed_sig.py" "$SITE/status.json")"
if [ "$new_sig" = "$old_sig" ]; then
  due=0
  if [ "$HEARTBEAT_MIN" -gt 0 ] 2>/dev/null; then
    due="$(python3 - "$SITE/status.json" "$HEARTBEAT_MIN" <<'PY'
import json, sys, time
try:
    age = time.time() * 1000 - json.load(open(sys.argv[1]))["generated_ts"]
    print(1 if age > int(sys.argv[2]) * 60000 else 0)
except Exception:
    print(1)
PY
)"
  fi
  if [ "$due" != 1 ]; then
    echo "refresh: feed unchanged (timestamps aside); nothing pushed"
    exit 0
  fi
fi

# 4. publish: single commit, status.json only
cp "$OUT" "$SITE/status.json.tmp" && mv "$SITE/status.json.tmp" "$SITE/status.json"
"${GIT[@]}" -C "$SITE" add status.json
if "${GIT[@]}" -C "$SITE" diff --cached --quiet; then
  echo "refresh: nothing to commit"; exit 0
fi
"${GIT[@]}" -C "$SITE" -c user.name="bot-map" -c user.email="jlmcnamara@users.noreply.github.com" \
  commit --quiet -m "Update status.json"
"${GIT[@]}" -C "$SITE" push --quiet origin gh-pages
echo "refresh: pushed status.json to $REPO (gh-pages)"
