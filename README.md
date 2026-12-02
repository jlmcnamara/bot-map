# Live bot map

Animated map of every bot John runs: names, roles, times and generic activity labels only.
Never message content, prompts, URLs, paths, command arguments, emails or secrets.

- `scripts/generate.py` read-only scan -> sanitized `state/status.json` (fail-closed, schema-gated)
- `scripts/predeploy_check.sh` fixture generate + schema + leak + fail-closed tests
- `refresh.sh` one-shot regenerate; pushes `status.json` to the `gh-pages` branch only if it changed
- `scripts/deploy_pages.sh` sync `public/` to `gh-pages`
- `clusters.json`, `published_projects.json`, `projects.json` editable config

The live feed is never committed on `main`; it lives only on `gh-pages`. No tokens in this repo:
pushes use `gh auth git-credential` (stored gh login, or `GH_TOKEN`/`GITHUB_TOKEN` in env).
