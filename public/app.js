/* Shared code for the map, list and constellation pages.
   All feed text is inserted with textContent only (never innerHTML). */
(function () {
  "use strict";
  var B = (window.BotMap = {});
  var FEED = window.FEED_URL || "status.json";
  var TZ = window.DISPLAY_TZ || "UTC";
  var STALE = (window.STALE_MIN || 90) * 60000;
  var fmt, fmtClock;
  try {
    fmt = new Intl.DateTimeFormat("en-US", { timeZone: TZ, month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZoneName: "short" });
    fmtClock = new Intl.DateTimeFormat("en-US", { timeZone: TZ, hour: "numeric", minute: "2-digit" });
  } catch (e) {
    fmt = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
    fmtClock = new Intl.DateTimeFormat("en-US", { hour: "numeric", minute: "2-digit" });
  }
  B.feed = null; B.lastOk = 0; B.failed = false;
  B.W = 1000; B.H = 700;

  B.el = function (tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  };
  B.time = function (ts) { return ts ? fmt.format(new Date(ts)) : "never"; };
  B.clock = function (ts) { return fmtClock.format(new Date(ts)); };
  B.ago = function (ts) {
    if (!ts) return "never";
    var s = Math.max(0, Math.floor((Date.now() - ts) / 1000));
    if (s < 60) return "just now";
    if (s < 3600) return Math.floor(s / 60) + "m ago";
    if (s < 86400) return Math.floor(s / 3600) + "h ago";
    return Math.floor(s / 86400) + "d ago";
  };
  B.state = function (bot) {
    if (!bot.last_active_ts) return "dim";
    var d = Date.now() - bot.last_active_ts;
    return d <= 600000 ? "pulse" : d <= 86400000 ? "glow" : "dim";
  };
  B.clusterOf = function (feed, key) {
    for (var i = 0; i < feed.clusters.length; i++) if (feed.clusters[i].key === key) return feed.clusters[i];
    return null;
  };
  B.valid = function (f) {
    return f && typeof f === "object" && Array.isArray(f.bots) && Array.isArray(f.clusters) &&
      Array.isArray(f.projects) && Array.isArray(f.ticker) && f.stats && typeof f.generated_ts === "number";
  };
  // signature of everything except timestamps: pages skip work when it is unchanged
  B.signature = function (f) {
    return JSON.stringify([
      f.clusters,
      f.bots.map(function (b) { return [b.id, b.name, b.role, b.cluster, b.events_24h, b.events_1h, b.routines, b.routine_runs, b.doing]; }),
      f.projects,
      f.ticker.map(function (t) { return [t.bot, t.what]; })
    ]);
  };

  B.updateBadge = function () {
    var b = document.getElementById("live");
    if (!b) return;
    b.textContent = "";
    b.appendChild(document.createElement("i"));
    var txt, cls = "badge";
    if (!B.feed) { txt = B.failed ? "OFFLINE" : "LOADING"; cls += " off"; }
    else {
      var age = Date.now() - B.feed.generated_ts;
      if (B.failed) { txt = "OFFLINE · feed " + B.ago(B.feed.generated_ts); cls += " off"; }
      else if (age > STALE) { txt = "STALE · updated " + B.ago(B.feed.generated_ts); cls += " stale"; }
      else { txt = "LIVE · updated " + B.ago(B.feed.generated_ts); }
    }
    b.className = cls;
    b.appendChild(document.createTextNode(txt));
    b.title = B.feed ? "Feed generated " + B.feed.generated_ct : "";
  };

  B.renderStats = function (f) {
    var s = document.getElementById("stats");
    if (!s || !f) return;
    s.textContent = "";
    [["bots", f.stats.bots], ["active now", f.stats.active_10m], ["active 24h", f.stats.active_24h],
     ["events 24h", f.stats.events_24h], ["events 1h", f.stats.events_1h], ["routines", f.stats.routines]]
      .forEach(function (p) {
        var sp = B.el("span");
        sp.appendChild(B.el("b", null, String(p[1])));
        sp.appendChild(document.createTextNode(" " + p[0]));
        s.appendChild(sp);
      });
  };

  B.renderTicker = function (f) {
    var t = document.getElementById("ticker");
    if (!t || !f) return;
    t.textContent = "";
    var names = {};
    f.bots.forEach(function (b) { names[b.id] = b.name; });
    f.ticker.slice(0, 5).forEach(function (e) {
      var d = B.el("div");
      d.appendChild(document.createTextNode(B.clock(e.ts) + " · "));
      d.appendChild(B.el("em", null, names[e.bot] || "Bot"));
      d.appendChild(document.createTextNode(" — " + e.what));
      t.appendChild(d);
    });
    if (!f.ticker.length) t.appendChild(B.el("div", null, "No recent activity."));
  };

  // cb(feed, changed): changed=false means only timestamps moved
  B.start = function (cb) {
    var lastSig = null;
    function load() {
      var u = FEED + (FEED.indexOf("?") < 0 ? "?" : "&") + "_=" + Date.now();
      fetch(u, { cache: "no-store" }).then(function (r) {
        if (!r.ok) throw new Error("http");
        return r.json();
      }).then(function (f) {
        if (!B.valid(f)) throw new Error("shape");
        B.failed = false; B.lastOk = Date.now(); B.feed = f;
        var sg = B.signature(f), changed = sg !== lastSig;
        lastSig = sg;
        B.updateBadge();
        cb(f, changed);
      }).catch(function () { B.failed = true; B.updateBadge(); });
    }
    load();
    setInterval(load, 60000);
    setInterval(B.updateBadge, 10000);
  };

  // ---- stable layout: cluster hubs on an ellipse, bots on a ring around each hub
  B.layout = function (f) {
    var hubs = [], nodes = [], n = f.clusters.length, byId = {};
    f.bots.forEach(function (b) { byId[b.id] = b; });
    f.clusters.forEach(function (c, i) {
      var a = -Math.PI / 2 + i * 2 * Math.PI / n;
      var hx = B.W / 2 + 330 * Math.cos(a), hy = B.H / 2 + 225 * Math.sin(a);
      var m = c.bots.length, R = 118 + Math.max(0, m - 4) * 10;
      var hub = { key: c.key, name: c.name, color: c.color, x: hx, y: hy, bots: [] };
      c.bots.forEach(function (id, j) {
        var b = byId[id]; if (!b) return;
        var ang = a + Math.PI / 2 + j * 2 * Math.PI / m;
        var node = { id: id, bot: b, hub: hub, color: c.color, x: hx + R * Math.cos(ang), y: hy + R * Math.sin(ang),
          r: 8 + Math.min(10, 2 * Math.log2(1 + b.events_24h)) };
        nodes.push(node); hub.bots.push(node);
      });
      hubs.push(hub);
    });
    return { hubs: hubs, nodes: nodes };
  };

  B.hexA = function (hex, a) {
    var n = parseInt(hex.slice(1), 16);
    return "rgba(" + (n >> 16) + "," + ((n >> 8) & 255) + "," + (n & 255) + "," + a + ")";
  };

  // ---- canvas stage: pan, wheel zoom, animated zoom-to, hover/tap tooltip
  B.stage = function (cv, o) {
    var ctx = cv.getContext("2d"), dpr = 1, w = 1, h = 1, fit = 1;
    var view = { x: B.W / 2, y: B.H / 2, k: 1 }, tgt = { x: B.W / 2, y: B.H / 2, k: 1 };
    var moved = false, drag = null, pinned = null, hover = null;
    var tip = document.getElementById("tip");
    var stars = [], seed = 7;
    function rnd() { seed = (seed * 16807) % 2147483647; return seed / 2147483647; }
    for (var i = 0; i < 90; i++) stars.push([rnd(), rnd(), rnd() * 1.2 + 0.3, rnd()]);

    function resize() {
      var r = cv.getBoundingClientRect();
      dpr = window.devicePixelRatio || 1; w = Math.max(1, r.width); h = Math.max(1, r.height);
      cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr);
      fit = Math.min(w / B.W, h / B.H) * 0.86;
      if (!moved) { tgt = { x: B.W / 2, y: B.H / 2 + 45, k: fit }; view.k = fit; view.x = B.W / 2; view.y = B.H / 2 + 45; }
    }
    function toWorld(px, py) { return [(px - w / 2) / view.k + view.x, (py - h / 2) / view.k + view.y]; }
    function api() {}
    api.home = function () { moved = false; tgt = { x: B.W / 2, y: B.H / 2 + 45, k: fit }; };
    api.zoomTo = function (x, y, mult) { moved = true; tgt = { x: x, y: y, k: fit * mult }; };
    api.zoomBy = function (m) { moved = true; tgt.k = Math.min(fit * 8, Math.max(fit * 0.6, tgt.k * m)); };
    api.select = function (node) { pinned = node; showTip(node, null); };
    api.selected = function () { return pinned; };

    function showTip(node, ev) {
      if (!tip) return;
      if (!node) { tip.style.display = "none"; return; }
      var c = o.tipFor(node);
      tip.textContent = "";
      tip.appendChild(B.el("b", null, c[0]));
      for (var i = 1; i < c.length; i++) tip.appendChild(B.el("div", i === c.length - 1 ? "d" : null, c[i]));
      tip.style.display = "block";
      var sx = (node.x - view.x) * view.k + w / 2, sy = (node.y - view.y) * view.k + h / 2;
      if (ev) { var rr = cv.getBoundingClientRect(); sx = ev.clientX - rr.left; sy = ev.clientY - rr.top; }
      var tw = tip.offsetWidth, th = tip.offsetHeight;
      tip.style.left = Math.max(6, Math.min(w - tw - 6, sx + 14)) + "px";
      tip.style.top = Math.max(6, Math.min(h - th - 6, sy + 14)) + "px";
    }
    function hit(px, py) {
      var p = toWorld(px, py), best = null, bd = 1e9;
      o.nodes().forEach(function (n) {
        var d = Math.hypot(n.x - p[0], n.y - p[1]);
        if (d <= n.r + 10 / view.k && d < bd) { best = n; bd = d; }
      });
      return best;
    }
    function pos(e) { var r = cv.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; }
    cv.addEventListener("pointerdown", function (e) {
      cv.setPointerCapture(e.pointerId);
      var p = pos(e); drag = { x: p[0], y: p[1], vx: view.x, vy: view.y, moved: false };
    });
    cv.addEventListener("pointermove", function (e) {
      var p = pos(e);
      if (drag) {
        var dx = p[0] - drag.x, dy = p[1] - drag.y;
        if (Math.abs(dx) + Math.abs(dy) > 5) drag.moved = true;
        if (drag.moved) { moved = true; view.x = tgt.x = drag.vx - dx / view.k; view.y = tgt.y = drag.vy - dy / view.k; }
      } else if (e.pointerType === "mouse" && !pinned) {
        hover = hit(p[0], p[1]); showTip(hover, e); cv.style.cursor = hover ? "pointer" : "grab";
      }
    });
    cv.addEventListener("pointerup", function (e) {
      var p = pos(e);
      if (drag && !drag.moved) { var n = hit(p[0], p[1]); pinned = n; showTip(n, e); if (o.onSelect) o.onSelect(n); }
      drag = null;
    });
    cv.addEventListener("pointerleave", function () { if (!pinned && tip) tip.style.display = "none"; });
    cv.addEventListener("wheel", function (e) {
      e.preventDefault(); api.zoomBy(e.deltaY < 0 ? 1.15 : 1 / 1.15);
    }, { passive: false });
    window.addEventListener("resize", resize);
    resize();
    var zi = document.getElementById("zin"), zo = document.getElementById("zout"), zr = document.getElementById("zhome");
    if (zi) zi.onclick = function () { api.zoomBy(1.3); };
    if (zo) zo.onclick = function () { api.zoomBy(1 / 1.3); };
    if (zr) zr.onclick = function () { pinned = null; showTip(null); api.home(); };

    function frame(ms) {
      var t = ms / 1000, e = 0.12;
      view.x += (tgt.x - view.x) * e; view.y += (tgt.y - view.y) * e; view.k += (tgt.k - view.k) * e;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);
      for (var i = 0; i < stars.length; i++) {
        var s = stars[i];
        ctx.fillStyle = "rgba(180,200,255," + (0.15 + 0.25 * Math.abs(Math.sin(t * 0.5 + s[3] * 6))) + ")";
        ctx.fillRect(s[0] * w, s[1] * h, s[2], s[2]);
      }
      ctx.save();
      ctx.translate(w / 2, h / 2); ctx.scale(view.k, view.k); ctx.translate(-view.x, -view.y);
      o.draw(ctx, t, view.k, pinned);
      ctx.restore();
      if (pinned) showTip(pinned, null);
      requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame);
    return api;
  };

  // draw one bot node with its activity state
  B.drawNode = function (ctx, n, t, k, dimmed, selected) {
    var st = B.state(n.bot), a = dimmed ? 0.12 : 1;
    ctx.save();
    ctx.globalAlpha = a;
    if (st === "pulse") {
      var ph = (Math.sin(t * 3 + n.x) + 1) / 2;
      ctx.strokeStyle = B.hexA(n.color, 0.55 * (1 - ph) + 0.1);
      ctx.lineWidth = 2 / k;
      ctx.beginPath(); ctx.arc(n.x, n.y, n.r + 4 + ph * 14, 0, 6.2832); ctx.stroke();
    }
    if (st !== "dim") { ctx.shadowColor = n.color; ctx.shadowBlur = st === "pulse" ? 26 : 14; }
    ctx.fillStyle = st === "dim" ? B.hexA(n.color, 0.4) : n.color;
    ctx.beginPath(); ctx.arc(n.x, n.y, n.r, 0, 6.2832); ctx.fill();
    ctx.shadowBlur = 0;
    if (selected) { ctx.strokeStyle = "#fff"; ctx.lineWidth = 2 / k; ctx.beginPath(); ctx.arc(n.x, n.y, n.r + 5, 0, 6.2832); ctx.stroke(); }
    ctx.fillStyle = st === "dim" ? "rgba(200,210,230,.6)" : "#e6edf7";
    ctx.font = (11 / k) + "px system-ui,sans-serif"; ctx.textAlign = "center";
    ctx.fillText(n.bot.name, n.x, n.y + n.r + 14 / k);
    ctx.restore();
  };

  B.tipFor = function (n) {
    return [n.bot.name, n.bot.role, "Last active: " + B.time(n.bot.last_active_ts) + (n.bot.last_active_ts ? " (" + B.ago(n.bot.last_active_ts) + ")" : ""), n.bot.doing];
  };

  // cluster filter + search controls shared by the three pages
  B.fillClusterSelect = function (sel, f) {
    var cur = sel.value;
    sel.textContent = "";
    var all = B.el("option", null, "All groups"); all.value = "all"; sel.appendChild(all);
    f.clusters.forEach(function (c) { var o = B.el("option", null, c.name); o.value = c.key; sel.appendChild(o); });
    sel.value = cur && B.clusterOf(f, cur) ? cur : "all";
  };
  B.match = function (b, q) {
    q = q.trim().toLowerCase();
    return !q || b.name.toLowerCase().indexOf(q) >= 0 || b.role.toLowerCase().indexOf(q) >= 0;
  };
})();
