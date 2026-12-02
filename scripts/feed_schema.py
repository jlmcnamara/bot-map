#!/usr/bin/env python3
"""Strict feed schema, shared sanitizers and activity allowlists.

generate.py calls validate_feed_schema() BEFORE writing the feed. Every
dict in the feed has an exact key set (unknown keys are errors).
"""
import re
import unicodedata

VERSION = 1
MAX_NAME, MAX_ROLE, MAX_CLUSTER, MAX_PROJECT = 48, 110, 60, 40
MAX_TICKER = 50

# ---- activity allowlists -------------------------------------------------
FIXED_ACTIVITY = frozenset({
    "Posted a reply", "Received a message", "Ran a command", "Ran a routine",
    "Last chatted with the owner", "Working", "Idle", "No activity yet",
    "Browsing the web", "Used an integration", "Searched email",
    "Checked the calendar", "Read a document", "Searched the web",
    "Edited a file",
})
SHELL_PROGRAMS = frozenset({
    "python", "python3", "node", "npm", "npx", "pip", "pip3", "git", "gh",
    "curl", "wget", "ls", "cat", "grep", "rg", "sed", "awk", "make", "cargo",
    "go", "bash", "sh", "ffmpeg", "convert", "pdftotext", "sqlite3", "jq",
    "tar", "zip", "unzip", "docker", "pytest", "tsc", "vite", "deno", "bun",
})
PUBLIC_DOMAINS = frozenset({
    "github.com", "google.com", "wikipedia.org", "x.com", "twitter.com",
    "youtube.com", "stackoverflow.com", "reddit.com", "npmjs.com", "pypi.org",
    "mozilla.org", "arxiv.org", "linkedin.com", "amazon.com", "openai.com",
    "anthropic.com", "threejs.org", "blender.org", "spotify.com",
})
# (server, tool) -> fixed label; labels must be members of FIXED_ACTIVITY
INTEGRATIONS = {
    ("gmail", "search_threads"): "Searched email",
    ("gmail", "search"): "Searched email",
    ("google-calendar", "list_events"): "Checked the calendar",
    ("google-calendar", "search"): "Checked the calendar",
    ("google-drive", "read_file"): "Read a document",
    ("google-docs", "get_document"): "Read a document",
    ("x", "search_posts"): "Searched the web",
}
assert set(INTEGRATIONS.values()) <= FIXED_ACTIVITY

_RUNNING = re.compile(r"^Running ([a-z0-9]+)$")
_BROWSING = re.compile(r"^Browsing ([a-z0-9.-]+)$")


def activity_ok(s):
    if not isinstance(s, str):
        return False
    if s in FIXED_ACTIVITY:
        return True
    m = _RUNNING.match(s)
    if m and m.group(1) in SHELL_PROGRAMS:
        return True
    m = _BROWSING.match(s)
    return bool(m and m.group(1) in PUBLIC_DOMAINS)


# ---- owner-written text filters -----------------------------------------
_TLDS = ("com|org|net|io|dev|ai|app|co|me|gov|edu|xyz|sh|us|uk|ly|info|biz|"
         "cloud|site|online|tech|page|link")
_URL = re.compile(
    r"(?i)(?:\b[a-z][a-z0-9+.-]{1,12}:\s*//|://|\bwww\.|\b(?:mailto|javascript|data|file):"
    r"|\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:%s)\b(?![a-z0-9]))" % _TLDS)
_PATH = re.compile(r"[/\\]|\.\./|~/")
_EMAIL = re.compile(r"@")
_QUERY = re.compile(r"\?\S|[?&][\w.-]+=")
_TOKEN = re.compile(
    r"(?i)\b(?:sk|pk|rk|ghp|gho|ghu|ghs|ghr|github_pat|xox[abprs]|akia|aiza|ya29|eyj)[-_A-Za-z0-9]{6,}"
    r"|\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"
    r"|\b[0-9a-f]{20,}\b"
    r"|\b[A-Za-z0-9_+=-]{32,}\b"
    r"|\b(?=[A-Za-z0-9_-]*\d)(?=[A-Za-z0-9_-]*[A-Za-z])[A-Za-z0-9_-]{20,}\b")
_SECRET = re.compile(
    r"(?i)\b(?:password|passwd|passphrase|secret|secrets|api[ _-]?key|apikey|"
    r"access[ _-]?token|auth[ _-]?token|token|tokens|bearer|private[ _-]?key|"
    r"credential|credentials|session[ _-]?cookie)\b")
_BAD_CATS = {"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"}


def unsafe_text(s):
    """Return a reason string if s must not be published, else None."""
    if not isinstance(s, str):
        return "type"
    if not s or s != s.strip():
        return "empty-or-padded"
    if any(unicodedata.category(c) in _BAD_CATS or c == "\ufffd" for c in s):
        return "control-chars"
    if not any(unicodedata.category(c)[0] in ("L", "N") for c in s):
        return "no-visible-chars"
    for name, rx in (("url", _URL), ("path", _PATH), ("email", _EMAIL),
                     ("query", _QUERY), ("token", _TOKEN), ("secret", _SECRET)):
        if rx.search(s):
            return name
    return None


def clean_text(value, cap, fallback):
    """Sanitize owner-written text; fall back to a generic on any failure."""
    if not isinstance(value, str):
        return fallback
    s = " ".join(value.split())
    if len(s) > cap:
        cut = s[: cap - 1]
        if " " in cut[cap // 2:]:
            cut = cut.rsplit(" ", 1)[0]
        s = cut.rstrip(" ,;:-\u2014(") + "\u2026"
    if unsafe_text(s) or len(s) > cap:
        return fallback
    return s


# ---- schema --------------------------------------------------------------
_ID = re.compile(r"^[0-9a-f]{8}$")
_KEY = re.compile(r"^[a-z][a-z0-9_]{0,23}$")
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,29}$")
_COLOR = re.compile(r"^#[0-9a-f]{6}$")
_CT = re.compile(r"^[A-Z][a-z]{2} \d{1,2}, \d{4} \d{1,2}:\d{2} [AP]M [A-Za-z]{1,6}$")
_ABBR = re.compile(r"^[A-Za-z]{1,6}$")
_DEEP_BAD = re.compile(r"://|[/\\@?]|\.\./|\bwww\.|[A-Za-z0-9_+=-]{32,}")

TOP = {"version", "generated_ts", "generated_ct", "tz_abbr", "stats",
       "clusters", "bots", "projects", "ticker"}
STATS = {"bots", "active_10m", "active_24h", "events_24h", "events_1h", "routines"}
CLUSTER = {"key", "name", "color", "bots"}
BOT = {"id", "name", "role", "cluster", "last_active_ts", "events_24h",
       "events_1h", "routines", "routine_runs", "doing"}
PROJECT = {"slug", "name", "bots"}
TICK = {"ts", "bot", "what"}


def _int(v, lo=0):
    return isinstance(v, int) and not isinstance(v, bool) and v >= lo


def _keys(obj, want, where, errs):
    if not isinstance(obj, dict):
        errs.append("%s: not an object" % where)
        return False
    extra, missing = set(obj) - want, want - set(obj)
    if extra:
        errs.append("%s: unknown keys %s" % (where, sorted(extra)))
    if missing:
        errs.append("%s: missing keys %s" % (where, sorted(missing)))
    return not extra and not missing


def _deep(v, where, errs):
    if isinstance(v, dict):
        for k, x in v.items():
            if not isinstance(k, str) or not re.match(r"^[a-z_0-9]+$", k):
                errs.append("%s: bad key" % where)
            _deep(x, where + "." + str(k), errs)
    elif isinstance(v, list):
        for i, x in enumerate(v):
            _deep(x, "%s[%d]" % (where, i), errs)
    elif isinstance(v, str):
        if _DEEP_BAD.search(v):
            errs.append("%s: forbidden substring" % where)
    elif v is None or isinstance(v, (bool, int)):
        pass
    else:
        errs.append("%s: unsupported type" % where)


def validate_feed_schema(feed, published_slugs):
    errs = []
    if not _keys(feed, TOP, "feed", errs):
        return errs
    _deep(feed, "feed", errs)
    if feed["version"] != VERSION:
        errs.append("version")
    if not _int(feed["generated_ts"], 1):
        errs.append("generated_ts")
    if not (isinstance(feed["generated_ct"], str) and _CT.match(feed["generated_ct"])):
        errs.append("generated_ct")
    if not (isinstance(feed["tz_abbr"], str) and _ABBR.match(feed["tz_abbr"])):
        errs.append("tz_abbr")
    if _keys(feed["stats"], STATS, "stats", errs):
        for k, v in feed["stats"].items():
            if not _int(v):
                errs.append("stats.%s" % k)

    ckeys, cbots = set(), {}
    if not isinstance(feed["clusters"], list):
        errs.append("clusters: not a list")
    else:
        for i, c in enumerate(feed["clusters"]):
            w = "clusters[%d]" % i
            if not _keys(c, CLUSTER, w, errs):
                continue
            if not (isinstance(c["key"], str) and _KEY.match(c["key"])) or c["key"] in ckeys:
                errs.append(w + ".key")
            ckeys.add(c["key"])
            if unsafe_text(c["name"]) or len(c["name"]) > MAX_CLUSTER:
                errs.append(w + ".name")
            if not (isinstance(c["color"], str) and _COLOR.match(c["color"])):
                errs.append(w + ".color")
            if not isinstance(c["bots"], list) or not all(
                    isinstance(b, str) and _ID.match(b) for b in c["bots"]):
                errs.append(w + ".bots")
            else:
                cbots[c["key"]] = list(c["bots"])

    ids = set()
    if not isinstance(feed["bots"], list):
        errs.append("bots: not a list")
    else:
        for i, b in enumerate(feed["bots"]):
            w = "bots[%d]" % i
            if not _keys(b, BOT, w, errs):
                continue
            if not (isinstance(b["id"], str) and _ID.match(b["id"])) or b["id"] in ids:
                errs.append(w + ".id")
            ids.add(b["id"])
            if unsafe_text(b["name"]) or len(b["name"]) > MAX_NAME:
                errs.append(w + ".name")
            if unsafe_text(b["role"]) or len(b["role"]) > MAX_ROLE:
                errs.append(w + ".role")
            if b["cluster"] not in ckeys:
                errs.append(w + ".cluster")
            elif b["id"] not in cbots.get(b["cluster"], []):
                errs.append(w + ".cluster-membership")
            if b["last_active_ts"] is not None and not _int(b["last_active_ts"], 1):
                errs.append(w + ".last_active_ts")
            for k in ("events_24h", "events_1h", "routines", "routine_runs"):
                if not _int(b[k]):
                    errs.append("%s.%s" % (w, k))
            if not activity_ok(b["doing"]):
                errs.append(w + ".doing")
    listed = [x for v in cbots.values() for x in v]
    if sorted(listed) != sorted(ids):
        errs.append("clusters/bots mismatch")

    allowed = set(published_slugs or [])
    slugs = set()
    if not isinstance(feed["projects"], list):
        errs.append("projects: not a list")
    else:
        for i, p in enumerate(feed["projects"]):
            w = "projects[%d]" % i
            if not _keys(p, PROJECT, w, errs):
                continue
            s = p["slug"]
            if not (isinstance(s, str) and _SLUG.match(s)) or s in slugs or _TOKEN.search(s):
                errs.append(w + ".slug")
            elif s not in allowed:
                errs.append(w + ".slug-not-published")
            slugs.add(s)
            if unsafe_text(p["name"]) or len(p["name"]) > MAX_PROJECT:
                errs.append(w + ".name")
            if not isinstance(p["bots"], list) or not all(b in ids for b in p["bots"]):
                errs.append(w + ".bots")

    if not isinstance(feed["ticker"], list) or len(feed["ticker"]) > MAX_TICKER:
        errs.append("ticker")
    else:
        for i, t in enumerate(feed["ticker"]):
            w = "ticker[%d]" % i
            if not _keys(t, TICK, w, errs):
                continue
            if not _int(t["ts"], 1):
                errs.append(w + ".ts")
            if t["bot"] not in ids:
                errs.append(w + ".bot")
            if not activity_ok(t["what"]):
                errs.append(w + ".what")
    return errs


def validate_or_raise(feed, published_slugs):
    errs = validate_feed_schema(feed, published_slugs)
    if errs:
        raise ValueError("feed schema rejected (%d errors): %s" % (len(errs), "; ".join(errs[:8])))
