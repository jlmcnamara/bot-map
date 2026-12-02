#!/usr/bin/env bash
# Sync public/ (static pages) to the gh-pages branch and push. status.json is owned by
# refresh.sh; the first deploy seeds it from state/status.json if the branch has none.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REPO="${BOT_MAP_REPO:-jlmcnamara/bot-map}"
SITE="${BOT_MAP_SITE_DIR:-$ROOT/pages-site}"
GIT=(git -c credential.helper= -c "credential.helper=!gh auth git-credential")
ID=(-c user.name="bot-map" -c user.email="jlmcnamara@users.noreply.github.com")

if [ ! -d "$SITE/.git" ]; then
  if "${GIT[@]}" ls-remote --exit-code --heads "https://github.com/$REPO.git" gh-pages >/dev/null 2>&1; then
    "${GIT[@]}" clone --quiet --branch gh-pages --single-branch "https://github.com/$REPO.git" "$SITE"
  else
    git init --quiet -b gh-pages "$SITE"
    git -C "$SITE" remote add origin "https://github.com/$REPO.git"
  fi
else
  "${GIT[@]}" -C "$SITE" pull --quiet --ff-only origin gh-pages || true
fi
for f in "$ROOT"/public/*; do cp "$f" "$SITE/$(basename "$f")"; done
touch "$SITE/.nojekyll"
[ -f "$SITE/status.json" ] || cp "$ROOT/state/status.json" "$SITE/status.json"
git -C "$SITE" add -A
if git -C "$SITE" diff --cached --quiet; then echo "deploy: site already up to date"; exit 0; fi
git -C "$SITE" "${ID[@]}" commit --quiet -m "Deploy static pages"
"${GIT[@]}" -C "$SITE" push --quiet -u origin gh-pages
echo "deploy: pushed pages to $REPO (gh-pages)"
