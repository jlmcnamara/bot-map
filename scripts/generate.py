#!/usr/bin/env python3
"""Read-only scan of the agent folders -> sanitized status.json.

Fail-closed: on any schema error, incomplete scan, zero bots, or a bot
count that fell to 50% or less of the previous feed, exit nonzero and
leave the last good feed untouched. Never prints paths or content.
"""
import datetime as dt
import json
import os
import re
import shutil
import sqlite3
import stat
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import feed_schema as fs  # noqa: E402

DEFAULT_AGENTS = "/home/box/agent-data/agents"
DEFAULT_INDEX = "/home/box/agent-data/search-index.db"
ID32 = re.compile(r"^[0-9a-f]{32}$")
ID_DASHED = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
MIN10, H1, H24 = 600_000, 3_600_000, 86_400_000
MAX_JSON = 2_000_000

_fallbacks = 0


class Incomplete(Exception):
    """Scan could not be completed; refuse to publish."""


def err(msg):
    sys.stderr.write("bot-map: %s\n" % msg)


# ---- read-only source access --------------------------------------------
def _open_ro(path):
    global _fallbacks
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0)
    noatime = getattr(os, "O_NOATIME", 0)
    try:
        return os.open(path, flags | noatime)
    except PermissionError:
        if not noatime:
            raise
        _fallbacks += 1
        return os.open(path, flags)


def read_source(path, tail=None, limit=MAX_JSON):
    """Read a regular file (never a symlink). tail=N reads only the last N bytes."""
    st = os.lstat(path)
    if not stat.S_ISREG(st.st_mode):
        raise OSError("not a regular file")
    fd = _open_ro(path)
    try:
        size = os.fstat(fd).st_size
        start = 0
        if tail is not None and size > tail:
            start = size - tail
            os.lseek(fd, start, os.SEEK_SET)
        elif size > limit and tail is None:
            raise OSError("too large")
        chunks, left = [], (tail if tail is not None else limit)
        while left > 0:
            b = os.read(fd, min(1 << 20, left))
            if not b:
                break
            chunks.append(b)
            left -= len(b)
        data = b"".join(chunks)
    finally:
        os.close(fd)
    if start:
        nl = data.find(b"\n")
        data = data[nl + 1:] if nl >= 0 else b""
    return data


def read_json(path):
    return json.loads(read_source(path).decode("utf-8"))


def sig(path):
    st = os.stat(path)
    return (st.st_size, st.st_mtime_ns, st.st_ino)


# ---- discovery -----------------------------------------------------------
def canon(name):
    n = str(name).lower()
    if ID32.match(n):
        return n
    if ID_DASHED.match(n):
        return n.replace("-", "")
    return None


def discover(agents_root):
    try:
        entries = list(os.scandir(agents_root))
    except OSError:
        raise Incomplete("agents root unreadable")
    found = {}
    for e in entries:
        c = canon(e.name)
        if c is None:
            continue
        try:
            if not e.is_dir(follow_symlinks=False):
                continue
        except OSError:
            raise Incomplete("agent folder unreadable")
        if c in found:
            raise Incomplete("duplicate agent folder ids")
        found[c] = e.path
    bots = {}
    for c, p in sorted(found.items()):
        pp = os.path.join(p, "profile.json")
        try:
            if not stat.S_ISREG(os.lstat(pp).st_mode):
                continue
        except FileNotFoundError:
            continue
        except OSError:
            raise Incomplete("profile unreadable")
        bots[c] = p
    short = {}
    for c in bots:
        if c[:8] in short:
            raise Incomplete("ambiguous 8-char ids")
        short[c[:8]] = c
    return bots


# ---- per-bot scan --------------------------------------------------------
_ROLE_BOILERPLATE = re.compile(r"\s+The user primarily works in\b.*$", re.S)
_PLACEHOLDER_ROLES = {"new bot", ""}


def first_sentence(text):
    text = _ROLE_BOILERPLATE.sub("", " ".join(str(text).split()))
    m = re.search(r"[.!?](?:\s|$)", text)
    if m:
        text = text[: m.start()]
    return text.strip()


def make_role(name_raw, desc_raw):
    role = first_sentence(desc_raw) if isinstance(desc_raw, str) else ""
    if role.lower() in _PLACEHOLDER_ROLES or role.lower() == str(name_raw).strip().lower():
        return "General-purpose assistant"
    return fs.clean_text(role, fs.MAX_ROLE, "General-purpose assistant")


def to_ms(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        v = float(v)
        return int(v * 1000) if v < 1e11 else int(v)
    if isinstance(v, str):
        try:
            d = dt.datetime.fromisoformat(v.replace("Z", "+00:00"))
            if d.tzinfo is None:
                d = d.replace(tzinfo=dt.timezone.utc)
            return int(d.timestamp() * 1000)
        except ValueError:
            return None
    return None


def _domain(v):
    if not isinstance(v, str):
        return None
    h = re.sub(r"^[a-z][a-z0-9+.-]*://", "", v.strip().lower())
    h = re.split(r"[/:?#]", h, maxsplit=1)[0]
    parts = [p for p in h.split(".") if p]
    return ".".join(parts[-2:]) if len(parts) >= 2 else None


def audit_label(rec):
    """Fixed label for one audit record; never copies record text."""
    kind = next((rec[k] for k in ("type", "event", "kind", "action")
                 if isinstance(rec.get(k), str)), "").lower()
    if kind in ("shell", "bash", "exec", "command", "run_command"):
        prog = rec.get("program") if isinstance(rec.get("program"), str) else rec.get("command")
        if isinstance(prog, str) and prog.split():
            p = os.path.basename(prog.split()[0]).lower()
            if p in fs.SHELL_PROGRAMS:
                return "Running " + p
        return "Ran a command"
    if kind in ("browser", "browse", "web", "fetch"):
        d = _domain(rec.get("domain") or rec.get("url"))
        return "Browsing " + d if d in fs.PUBLIC_DOMAINS else "Browsing the web"
    if kind in ("integration", "mcp", "connector", "tool_call"):
        key = (str(rec.get("server", "")).lower(), str(rec.get("tool", "")).lower())
        return fs.INTEGRATIONS.get(key, "Used an integration")
    if kind in ("routine", "automation", "automation_run"):
        return "Ran a routine"
    if kind in ("reply", "assistant", "post"):
        return "Posted a reply"
    if kind in ("edit", "write", "write_file"):
        return "Edited a file"
    return "Working"


def scan_bot(cid, path, now, tail_bytes):
    """Returns profile + audit events + routine counts for one bot."""
    try:
        prof = read_json(os.path.join(path, "profile.json"))
    except (OSError, ValueError):
        raise Incomplete("profile unreadable")
    if not isinstance(prof, dict):
        raise Incomplete("profile malformed")
    name_raw = prof.get("name")
    name = fs.clean_text(name_raw, fs.MAX_NAME, "Unnamed bot")
    role = make_role(name_raw, prof.get("description"))

    events = []  # (ts_ms, label)
    ap = os.path.join(path, "audit.jsonl")
    if os.path.lexists(ap):
        try:
            raw = read_source(ap, tail=tail_bytes)
        except OSError:
            raw = b""
        for line in raw.splitlines():
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if not isinstance(rec, dict):
                continue
            ts = next((to_ms(rec[k]) for k in ("ts", "timestamp_ms", "timestamp", "time")
                       if k in rec and to_ms(rec[k]) is not None), None)
            if ts is None or ts > now + 300_000:
                continue
            events.append((ts, audit_label(rec)))

    routines = runs = 0
    adir = os.path.join(path, "automations")
    if os.path.isdir(adir) and not os.path.islink(adir):
        for ent in sorted(os.scandir(adir), key=lambda e: e.name):
            try:
                if not ent.is_dir(follow_symlinks=False):
                    continue
                a = read_json(os.path.join(ent.path, "automation.json"))
            except (OSError, ValueError):
                continue
            if not isinstance(a, dict):
                continue
            routines += 1
            try:
                r = read_json(os.path.join(ent.path, "runs.json"))
            except (OSError, ValueError):
                r = None
            if isinstance(r, dict):
                r = r.get("runs")
            if isinstance(r, list):
                runs += len(r)
    return {"cid": cid, "name": name, "role": role, "events": events,
            "routines": routines, "runs": runs}


# ---- chat index overlay (byte-copy snapshot; text column never selected) ---
def snapshot_index(db_path, tmpdir):
    names = [""]
    for suffix in ("-wal", "-journal"):
        if os.path.lexists(db_path + suffix):
            names.append(suffix)
    for _ in range(4):
        try:
            before = {s: sig(db_path + s) for s in names}
            for s in names:
                with open(os.path.join(tmpdir, "idx.db" + s), "wb") as out:
                    out.write(read_source(db_path + s, limit=2 << 30))
            after = {s: sig(db_path + s) for s in names}
        except OSError:
            raise Incomplete("chat index unreadable")
        if before == after:
            return os.path.join(tmpdir, "idx.db")
    raise Incomplete("chat index unstable")


def read_index(db_path, bots, now):
    """Returns {cid: {"last": ms|None, "recent": [(ts, role)]}}."""
    out = {c: {"last": None, "recent": []} for c in bots}
    tmp = tempfile.mkdtemp(prefix="botmap-idx-")
    try:
        copy = snapshot_index(db_path, tmp)
        try:
            con = sqlite3.connect(copy)
            con.execute("PRAGMA query_only=ON")
            for aid, last in con.execute(
                    "SELECT agent_id, MAX(timestamp_ms) FROM messages GROUP BY agent_id"):
                c = canon(aid)
                if c in out and isinstance(last, int) and last <= now + 300_000:
                    out[c]["last"] = last
            for aid, ts, role in con.execute(
                    "SELECT agent_id, timestamp_ms, role FROM messages "
                    "WHERE timestamp_ms >= ? AND timestamp_ms <= ?",
                    (now - H24, now + 300_000)):
                c = canon(aid)
                if c in out and role in ("user", "assistant"):
                    out[c]["recent"].append((ts, role))
            con.close()
        except sqlite3.Error:
            raise Incomplete("chat index unreadable")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out


# ---- config --------------------------------------------------------------
def load_clusters(path):
    try:
        cfg = read_json(path)
        raw = cfg["clusters"]
        assert isinstance(raw, list)
    except (OSError, ValueError, KeyError, AssertionError):
        raise Incomplete("clusters.json unreadable")
    out, keys, assigned = [], set(), {}
    for c in raw:
        key = c.get("key") if isinstance(c, dict) else None
        if not (isinstance(key, str) and re.match(r"^[a-z][a-z0-9_]{0,23}$", key)) or key in keys:
            raise Incomplete("clusters.json bad key")
        keys.add(key)
        color = c.get("color")
        if not (isinstance(color, str) and re.match(r"^#[0-9a-f]{6}$", color.lower())):
            raise Incomplete("clusters.json bad color")
        prefixes = c.get("bots", [])
        for p in prefixes:
            if not (isinstance(p, str) and re.match(r"^[0-9a-f]{8}$", p)) or p in assigned:
                raise Incomplete("clusters.json bad or duplicate bot prefix")
            assigned[p] = key
        out.append({"key": key, "name": fs.clean_text(c.get("name"), fs.MAX_CLUSTER, "Cluster"),
                    "color": color.lower(), "prefixes": list(prefixes)})
    if "other" not in keys:
        out.append({"key": "other", "name": "Other / unsorted", "color": "#94a3b8", "prefixes": []})
    return out


def load_projects(catalog_path, allow_path):
    try:
        cat = read_json(catalog_path)
        projects = cat["projects"]
        allow = read_json(allow_path)
        assert isinstance(projects, list) and isinstance(allow, list)
    except (OSError, ValueError, KeyError, AssertionError, TypeError):
        raise Incomplete("project catalog or allowlist unreadable")
    allowed = {s for s in allow if isinstance(s, str)}
    return projects, allowed


def resolve_projects(projects, allowed, short_ids):
    out, seen, unlinked = [], set(), 0
    for p in projects:
        if not isinstance(p, dict):
            continue
        slug = p.get("slug")
        if not (isinstance(slug, str) and fs._SLUG.match(slug)) or fs._TOKEN.search(slug):
            continue
        if slug not in allowed or slug in seen:
            continue
        seen.add(slug)
        refs, linked = p.get("bots", []), []
        for r in refs if isinstance(refs, list) else []:
            r = str(r).lower().replace("-", "")
            hits = [s for s in short_ids if r and len(r) >= 8 and s.startswith(r[:8])
                    and (len(r) == 8 or short_ids[s].startswith(r))]
            if len(hits) == 1 and hits[0] not in linked:
                linked.append(hits[0])
            else:
                unlinked += 1
        out.append({"slug": slug,
                    "name": fs.clean_text(p.get("name"), fs.MAX_PROJECT, "Untitled project"),
                    "bots": linked})
    if unlinked:
        err("project bot refs unlinked: %d" % unlinked)
    return out, allowed


# ---- output --------------------------------------------------------------
def _inside(path, tree):
    try:
        return os.path.commonpath([path, tree]) == tree
    except ValueError:
        return False


def write_atomic(out, data, source_trees):
    out_dir = os.path.dirname(os.path.abspath(out))
    if not os.path.isdir(out_dir):
        raise Incomplete("output directory missing")
    real_out = os.path.join(os.path.realpath(out_dir), os.path.basename(out))
    for t in source_trees:
        if t and _inside(real_out, os.path.realpath(t)):
            raise Incomplete("output inside a source tree")
    if os.path.lexists(out):
        st = os.lstat(out)
        if stat.S_ISLNK(st.st_mode) or st.st_nlink > 1 or not stat.S_ISREG(st.st_mode):
            raise Incomplete("output is a symlink or hard link")
    fd, tmp = tempfile.mkstemp(prefix=".status-", suffix=".tmp", dir=out_dir)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, out)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def fmt_ct(now_ms, tzname, abbr):
    d = dt.datetime.fromtimestamp(now_ms / 1000, ZoneInfo(tzname))
    h = d.hour % 12 or 12
    return "%s %d, %d %d:%02d %s %s" % (d.strftime("%b"), d.day, d.year, h, d.minute,
                                        "AM" if d.hour < 12 else "PM", abbr)


def build(env):
    now = int(env.get("BOT_MAP_NOW_MS") or dt.datetime.now(dt.timezone.utc).timestamp() * 1000)
    agents_root = env.get("BOT_MAP_AGENTS_ROOT", DEFAULT_AGENTS)
    index_set = "BOT_MAP_INDEX_DB" in env
    index_db = env.get("BOT_MAP_INDEX_DB") or DEFAULT_INDEX
    use_index = index_set or os.path.isfile(index_db)
    tzname = env.get("BOT_MAP_TZ", "UTC")
    abbr = env.get("BOT_MAP_TZ_ABBR", "UTC")
    try:
        ZoneInfo(tzname)
    except Exception:
        raise Incomplete("bad timezone")
    if not re.match(r"^[A-Za-z]{1,6}$", abbr):
        raise Incomplete("bad timezone label")
    workers = int(env.get("BOT_MAP_WORKERS") or 0)
    tail = int(env.get("BOT_MAP_AUDIT_TAIL_BYTES") or 300_000)
    out_path = env.get("OUT", os.path.join(ROOT, "state", "status.json"))
    cat_path = env.get("BOT_MAP_PROJECTS_JSON", os.path.join(ROOT, "projects.json"))
    allow_path = env.get("BOT_MAP_PUBLISHED_PROJECTS_JSON",
                         os.path.join(ROOT, "published_projects.json"))
    clusters = load_clusters(env.get("BOT_MAP_CLUSTERS_JSON", os.path.join(ROOT, "clusters.json")))
    projects, allowed = load_projects(cat_path, allow_path)

    bots = discover(agents_root)
    items = sorted(bots.items())
    if workers > 1:
        with ThreadPoolExecutor(workers) as ex:
            scans = list(ex.map(lambda kv: scan_bot(kv[0], kv[1], now, tail), items))
    else:
        scans = [scan_bot(c, p, now, tail) for c, p in items]

    overlay = read_index(index_db, bots, now) if use_index else \
        {c: {"last": None, "recent": []} for c in bots}

    prefix_cluster = {p: c["key"] for c in clusters for p in c["prefixes"]}
    feed_bots, all_ticks = [], []
    for s in scans:
        c = s["cid"]
        ov = overlay[c]
        ev = [(ts, "Posted a reply" if role == "assistant" else "Received a message")
              for ts, role in ov["recent"]] + list(s["events"])
        ev = [e for e in ev if now - H24 <= e[0] <= now + 300_000]
        ev.sort(reverse=True)
        lasts = [t for t in (ov["last"], max((e[0] for e in s["events"]), default=None))
                 if t is not None]
        last = max(lasts) if lasts else None
        if last is None:
            doing = "No activity yet"
        elif ev and now - ev[0][0] <= MIN10:
            doing = ev[0][1]
        elif now - last <= H24:
            doing = "Last chatted with the owner"
        else:
            doing = "Idle"
        bid = c[:8]
        feed_bots.append({
            "id": bid, "name": s["name"], "role": s["role"],
            "cluster": prefix_cluster.get(bid, "other"), "last_active_ts": last,
            "events_24h": len(ev), "events_1h": sum(1 for e in ev if now - e[0] <= H1),
            "routines": s["routines"], "routine_runs": s["runs"], "doing": doing})
        all_ticks += [(ts, bid, what) for ts, what in ev]

    feed_bots.sort(key=lambda b: b["id"])
    short_ids = {b["id"]: b["id"] for b in feed_bots}
    short_full = {c[:8]: c for c in bots}
    proj, _ = resolve_projects(projects, allowed, short_full)
    proj = [{"slug": p["slug"], "name": p["name"], "bots": [b[:8] for b in p["bots"]]}
            for p in proj]
    members = {c["key"]: [b["id"] for b in feed_bots if b["cluster"] == c["key"]] for c in clusters}
    feed_clusters = [{"key": c["key"], "name": c["name"], "color": c["color"],
                      "bots": members[c["key"]]}
                     for c in clusters if members[c["key"]] or c["key"] != "other"]
    all_ticks.sort(reverse=True)
    stats = {
        "bots": len(feed_bots),
        "active_10m": sum(1 for b in feed_bots if b["last_active_ts"] and now - b["last_active_ts"] <= MIN10),
        "active_24h": sum(1 for b in feed_bots if b["last_active_ts"] and now - b["last_active_ts"] <= H24),
        "events_24h": sum(b["events_24h"] for b in feed_bots),
        "events_1h": sum(b["events_1h"] for b in feed_bots),
        "routines": sum(b["routines"] for b in feed_bots)}
    feed = {"version": fs.VERSION, "generated_ts": now, "generated_ct": fmt_ct(now, tzname, abbr),
            "tz_abbr": abbr, "stats": stats, "clusters": feed_clusters, "bots": feed_bots,
            "projects": proj,
            "ticker": [{"ts": t, "bot": b, "what": w} for t, b, w in all_ticks[:30]]}
    return feed, allowed, out_path, [agents_root, os.path.dirname(os.path.abspath(index_db))]


def main():
    try:
        feed, allowed, out_path, trees = build(os.environ)
        if not feed["bots"]:
            raise Incomplete("bot count is zero")
        fs.validate_or_raise(feed, allowed)
        try:
            prev = json.loads(read_source(out_path).decode("utf-8"))
            prev_n = len(prev["bots"])
        except (OSError, ValueError, KeyError, TypeError):
            prev_n = 0
        if prev_n and len(feed["bots"]) <= prev_n * 0.5:
            raise Incomplete("bot count dropped to 50%% or less of previous feed (%d -> %d)"
                             % (prev_n, len(feed["bots"])))
        data = json.dumps(feed, separators=(",", ":"), ensure_ascii=True).encode("ascii")
        write_atomic(out_path, data, trees)
    except (Incomplete, ValueError) as e:
        err("REFUSING to publish: %s" % e)
        return 2
    except Exception as e:  # fail closed on anything unexpected
        err("REFUSING to publish: unexpected %s" % type(e).__name__)
        return 3
    if _fallbacks:
        err("noatime fallbacks: %d" % _fallbacks)
    err("ok: %d bots, %d projects, %d ticker events" %
        (len(feed["bots"]), len(feed["projects"]), len(feed["ticker"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
