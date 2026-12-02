#!/usr/bin/env python3
"""Print DRAFT allowlist candidates from projects.json to stdout. The owner must edit
published_projects.json by hand; this script never writes it."""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import feed_schema as fs

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
cat = json.load(open(os.environ.get("BOT_MAP_PROJECTS_JSON", os.path.join(root, "projects.json"))))
cands = []
for p in cat.get("projects", []):
    s = p.get("slug") if isinstance(p, dict) else None
    if isinstance(s, str) and fs._SLUG.match(s) and not fs._TOKEN.search(s):
        cands.append({"slug": s, "name": fs.clean_text(p.get("name"), fs.MAX_PROJECT, "Untitled project")})
print("# DRAFT - copy only the slugs you approve into published_projects.json", file=sys.stderr)
print(json.dumps(cands, indent=2))
