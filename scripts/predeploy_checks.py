#!/usr/bin/env python3
"""Assertions run by predeploy_check.sh (fixture data only)."""
import copy, json, os, re, shutil, subprocess, sys

ROOT, TMP = sys.argv[1], sys.argv[2]
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import feed_schema as fs  # noqa: E402
import generate as gen  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixtures")
OUT = os.path.join(TMP, "out", "status.json")
raw = open(OUT, encoding="ascii").read()
feed = json.loads(raw)
fails = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails.append(msg)


published = json.load(open(os.path.join(FIX, "published_projects.json")))
catalog = json.load(open(os.path.join(FIX, "projects.json")))["projects"]

check(fs.validate_feed_schema(feed, published) == [], "fixture feed passes schema")
ids = {b["id"] for b in feed["bots"]}
check(ids == {"aaaaaaaa", "bbbbbbbb", "cccccccc", "dddddddd", "eeeeeeee"},
      "discovery: dashed + plain ids, folder without profile.json skipped, junk ignored")
by = {b["id"]: b for b in feed["bots"]}
check(by["cccccccc"]["name"] == "Unnamed bot" and by["cccccccc"]["role"] == "General-purpose assistant",
      "token-shaped name / secret-word role fall back to generics")
check(by["bbbbbbbb"]["role"] == "General-purpose assistant", "URL+email role falls back to generic")
check(by["aaaaaaaa"]["role"] == "Placeholder alpha bot", "role is the first sentence only")
check(by["eeeeeeee"]["routines"] == 1 and by["eeeeeeee"]["routine_runs"] == 2, "routines + runs counted")
check(by["aaaaaaaa"]["events_24h"] == 2 and by["aaaaaaaa"]["doing"] == "Posted a reply", "chat overlay counts")
check(by["cccccccc"]["events_24h"] == 0 and by["cccccccc"]["doing"] == "Idle", "old chat -> Idle")
labels = {t["what"] for t in feed["ticker"] if t["bot"] == "dddddddd"}
check(labels == {"Running python3", "Ran a command", "Browsing github.com", "Browsing the web",
                 "Searched email", "Ran a routine", "Working"}, "audit events become fixed labels only")
check(by["dddddddd"]["doing"] == "Running python3", "doing-now from newest audit event")
check(by["eeeeeeee"]["cluster"] == "other" and by["aaaaaaaa"]["cluster"] == "one", "cluster mapping + other")

# allowlist set compare: emitted slugs == catalog ∩ published (valid, non token-shaped)
want = {p["slug"] for p in catalog if p["slug"] in published and fs._SLUG.match(p["slug"])
        and not fs._TOKEN.search(p["slug"])}
got = {p["slug"] for p in feed["projects"]}
check(got == want == {"approved-demo", "empty-demo"}, "approved slug set (catalog vs emitted) matches: %s" % sorted(got))
pm = {p["slug"]: p for p in feed["projects"]}
check(pm["approved-demo"]["bots"] == ["aaaaaaaa", "bbbbbbbb"] and pm["empty-demo"]["bots"] == [],
      "project bot refs resolved; unknown dropped; empty project kept")

for needle in ("SECRET", "http", "example", "@", "/", "\\", "hunter2", "tok_", "?", "passwd", "private"):
    check(needle not in raw, "feed does not contain %r" % needle)

# schema negative tests
def bad(mutate, label):
    f = copy.deepcopy(feed); mutate(f)
    check(fs.validate_feed_schema(f, published) != [], "schema rejects: " + label)

bad(lambda f: f["bots"][0].update(extra="x"), "unknown bot key")
bad(lambda f: f.update(extra=1), "unknown top-level key")
bad(lambda f: f["bots"][0].update(role="see https://a.example/x"), "URL in role")
bad(lambda f: f["bots"][0].update(name="me@example.org"), "email in name")
bad(lambda f: f["bots"][0].update(role="/home/box/x"), "path in role")
bad(lambda f: f["bots"][0].update(doing="Running rm -rf /"), "non-allowlisted activity")
bad(lambda f: f["ticker"][0].update(what="Browsing evil.example.net"), "non-allowlisted ticker label")
bad(lambda f: f["ticker"][0].update(bot="zzzzzzzz"), "ticker bot unknown")
bad(lambda f: f["projects"].append({"slug": "sneaky", "name": "x", "bots": []}), "project not in allowlist")
bad(lambda f: f["bots"][0].update(events_24h="5"), "wrong type")
bad(lambda f: f["bots"][0].update(name="Key sk-FAKEFAKEFAKEFAKEFAKE"), "token-shaped text")

# fail-closed generator tests
base = dict(os.environ)
def run(env_over, out_name="neg.json", prev=None):
    out = os.path.join(TMP, "out", out_name)
    if prev is not None:
        open(out, "w").write(prev)
    env = dict(base, OUT=out, **env_over)
    r = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "generate.py")], env=env,
                       capture_output=True, text=True)
    return r, out

r, out = run({"BOT_MAP_INDEX_DB": os.path.join(TMP, "missing.db")}, prev="LAST-GOOD")
check(r.returncode != 0 and open(out).read() == "LAST-GOOD", "missing index db (var set) refuses, keeps last good feed")
r, out = run({"BOT_MAP_PROJECTS_JSON": os.path.join(TMP, "missing.json")}, prev="LAST-GOOD")
check(r.returncode != 0 and open(out).read() == "LAST-GOOD", "missing project catalog refuses")
empty = os.path.join(TMP, "empty-agents"); os.makedirs(empty, exist_ok=True)
r, out = run({"BOT_MAP_AGENTS_ROOT": empty}, prev="LAST-GOOD")
check(r.returncode != 0 and open(out).read() == "LAST-GOOD", "zero bots refuses")
dup = os.path.join(TMP, "dup-agents"); shutil.copytree(os.path.join(FIX, "agents"), dup)
os.makedirs(os.path.join(dup, "aaaaaaaa11114111811" + "1aaaaaaaaaaaa"), exist_ok=True)
r, out = run({"BOT_MAP_AGENTS_ROOT": dup}, prev="LAST-GOOD")
check(r.returncode != 0 and open(out).read() == "LAST-GOOD", "duplicate canonical ids refuse")
big = copy.deepcopy(feed); big["bots"] = big["bots"] * 3
r, out = run({}, prev=json.dumps(big))
check(r.returncode != 0 and json.loads(open(out).read()) == big, "bot count <=50% of previous feed refuses")
tgt = os.path.join(TMP, "out", "real.json"); open(tgt, "w").write("LAST-GOOD")
link = os.path.join(TMP, "out", "link.json")
if os.path.lexists(link): os.unlink(link)
os.symlink(tgt, link)
r2 = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "generate.py")],
                                               env=dict(base, OUT=link), capture_output=True, text=True)
check(r2.returncode != 0 and open(tgt).read() == "LAST-GOOD", "symlink output refused")
hard = os.path.join(TMP, "out", "hard.json"); os.link(tgt, hard)
r3 = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "generate.py")],
                    env=dict(base, OUT=hard), capture_output=True, text=True)
check(r3.returncode != 0 and open(tgt).read() == "LAST-GOOD", "hard-link output refused")
r4 = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "generate.py")],
                    env=dict(base, OUT=os.path.join(FIX, "agents", "status.json")),
                    capture_output=True, text=True)
check(r4.returncode != 0 and not os.path.exists(os.path.join(FIX, "agents", "status.json")),
      "output inside a source tree refused")
r5 = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "generate.py")],
                    env=dict(base, OUT=os.path.join(TMP, "nodir", "status.json")), capture_output=True, text=True)
check(r5.returncode != 0, "missing output directory refused")
for rr in (r2, r3, r4):
    check("/tmp" not in rr.stderr and "/workspace" not in rr.stderr and "/home" not in rr.stderr,
          "stderr carries no paths")

# real config sanity
cl = gen.load_clusters(os.path.join(ROOT, "clusters.json"))
check(len({c["key"] for c in cl}) == len(cl) and len({c["color"] for c in cl}) == len(cl),
      "clusters.json: unique keys and distinct colors")
check(json.load(open(os.path.join(ROOT, "published_projects.json"))) == [], "published_projects.json is empty")

# static site checks
pub = os.path.join(ROOT, "public")
for f in ("index.html", "list.html", "constellation.html", "config.js", "app.js", "style.css", "robots.txt"):
    check(os.path.isfile(os.path.join(pub, f)), "public/%s exists" % f)
for f in ("index.html", "list.html", "constellation.html"):
    t = open(os.path.join(pub, f)).read()
    check('name="robots" content="noindex' in t, "%s has noindex meta" % f)
cfg = open(os.path.join(pub, "config.js")).read()
check(re.search(r'FEED_URL\s*=\s*"status\.json"', cfg) and "DISPLAY_TZ" in cfg, "config.js: relative FEED_URL + DISPLAY_TZ")
check("Disallow: /" in open(os.path.join(pub, "robots.txt")).read(), "robots.txt disallows all")
for f in ("app.js", "config.js"):
    r = subprocess.run(["node", "--check", os.path.join(pub, f)], capture_output=True)
    check(r.returncode == 0, "node --check public/%s" % f)
secret = re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}")
for d, _, files in os.walk(ROOT):
    if ".git" in d.split(os.sep) or "/tests" in d or "pages-site" in d or d.endswith("state"):
        continue
    for f in files:
        p = os.path.join(d, f)
        if f == "predeploy_checks.py":  # contains deliberate fake tokens for negative tests
            continue
        try:
            if secret.search(open(p, errors="ignore").read()):
                check(False, "no token in %s" % os.path.relpath(p, ROOT))
        except OSError:
            pass
check(not os.path.exists(os.path.join(ROOT, "public", "status.json")), "no live feed inside public/")

if fails:
    print("\nPREDEPLOY FAILED: %d check(s)" % len(fails))
    sys.exit(1)
