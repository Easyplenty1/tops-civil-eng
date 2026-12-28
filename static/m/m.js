/* TOPS Result Web: the phone app (3.0 Dec).
   Works offline. Everything is kept on the phone (IndexedDB); work done offline waits in the Outbox and is sent
   when the phone reaches the department PC. The same file runs in Chrome (installed app) and inside the APK. */
(function () {
  "use strict";
  var VERSION = "3.0";
  var APP = document.getElementById("app");
  var BRIDGE = window.AndroidBridge || null;          // inside the APK
  var S = { base: "", token: "", user: null, data: null, online: false, syncing: false, last: "", pinOk: false,
            route: "home", arg: null, lastActive: Date.now() };

  /* ------------------------------------------------------------------ helpers ---------------------------------- */
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
    return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function $(id) { return document.getElementById(id); }
  function toast(t, ms) {
    var el = $("toast"); el.textContent = t; el.hidden = false;
    clearTimeout(toast._t); toast._t = setTimeout(function () { el.hidden = true; }, ms || 3200);
  }
  function fmtAt(ms) { var d = new Date(ms), p = function (n) { return (n < 10 ? "0" : "") + n; };
    return p(d.getDate()) + "/" + p(d.getMonth() + 1) + "/" + d.getFullYear() + " " + p(d.getHours()) + ":" + p(d.getMinutes()); }
  function uid() { return Date.now().toString(36) + Math.random().toString(36).slice(2, 10); }
  function nowStr() { var d = new Date(), p = function (n) { return (n < 10 ? "0" : "") + n; };
    return p(d.getDate()) + "/" + p(d.getMonth() + 1) + "/" + d.getFullYear() + " " + p(d.getHours()) + ":" + p(d.getMinutes()); }
  function num(v) { if (v === null || v === undefined) return null; var t = String(v).trim().replace(",", ".");
    if (t === "" || /^(abs|-|--|na|n\/a)$/i.test(t)) return null; var n = Number(t); return isFinite(n) ? n : null; }

  /* sha256 (for the PIN; works without a secure address) */
  function sha256(ascii) {
    function rr(v, a) { return (v >>> a) | (v << (32 - a)); }
    var mp = Math.pow, mw = mp(2, 32), i, j, res = "", words = [], al = ascii.length * 8, hash = [], k = [], pc = 0, isC = {};
    for (var c = 2; pc < 64; c++) { if (!isC[c]) { for (i = 0; i < 313; i += c) isC[i] = c; hash[pc] = (mp(c, .5) * mw) | 0; k[pc++] = (mp(c, 1 / 3) * mw) | 0; } }
    hash = hash.slice(0, 8);
    ascii = unescape(encodeURIComponent(ascii)) + "\x80";
    while (ascii.length % 64 - 56) ascii += "\x00";
    for (i = 0; i < ascii.length; i++) { j = ascii.charCodeAt(i); words[i >> 2] |= j << ((3 - i) % 4) * 8; }
    words[words.length] = ((al / mw) | 0); words[words.length] = (al);
    for (j = 0; j < words.length;) {
      var w = words.slice(j, j += 16), oh = hash; hash = hash.slice(0, 8);
      for (i = 0; i < 64; i++) {
        var w15 = w[i - 15], w2 = w[i - 2], a = hash[0], e = hash[4];
        var t1 = hash[7] + (rr(e, 6) ^ rr(e, 11) ^ rr(e, 25)) + ((e & hash[5]) ^ ((~e) & hash[6])) + k[i] +
          (w[i] = (i < 16) ? w[i] : (w[i - 16] + (rr(w15, 7) ^ rr(w15, 18) ^ (w15 >>> 3)) + w[i - 7] + (rr(w2, 17) ^ rr(w2, 19) ^ (w2 >>> 10))) | 0);
        var t2 = (rr(a, 2) ^ rr(a, 13) ^ rr(a, 22)) + ((a & hash[1]) ^ (a & hash[2]) ^ (hash[1] & hash[2]));
        hash = [(t1 + t2) | 0].concat(hash); hash[4] = (hash[4] + t1) | 0;
      }
      for (i = 0; i < 8; i++) hash[i] = (hash[i] + oh[i]) | 0;
    }
    for (i = 0; i < 8; i++) for (j = 3; j + 1; j--) { var b = (hash[i] >> (j * 8)) & 255; res += ((b < 16) ? 0 : "") + b.toString(16); }
    return res;
  }

  /* ------------------------------------------------------------------ storage (IndexedDB) ---------------------- */
  var DB = null;
  function openDB() {
    return new Promise(function (ok, bad) {
      var r = indexedDB.open("tops_m", 1);
      r.onupgradeneeded = function () {
        var d = r.result;
        d.createObjectStore("kv");
        d.createObjectStore("outbox", { keyPath: "cid" });
        d.createObjectStore("local");
        d.createObjectStore("drafts", { keyPath: "id" });
      };
      r.onsuccess = function () { DB = r.result; ok(); };
      r.onerror = function () { bad(r.error); };
    });
  }
  function tx(store, mode, fn) {
    return new Promise(function (ok, bad) {
      var t = DB.transaction(store, mode), s = t.objectStore(store), out;
      var req = fn(s);
      if (req) req.onsuccess = function () { out = req.result; };
      t.oncomplete = function () { ok(out); }; t.onerror = function () { bad(t.error); };
    });
  }
  function kvGet(k) { return tx("kv", "readonly", function (s) { return s.get(k); }); }
  function kvSet(k, v) { return tx("kv", "readwrite", function (s) { return s.put(v, k); }); }
  function all(store) { return tx(store, "readonly", function (s) { return s.getAll(); }); }
  function put(store, v, key) { return tx(store, "readwrite", function (s) { return key === undefined ? s.put(v) : s.put(v, key); }); }
  function del(store, key) { return tx(store, "readwrite", function (s) { return s.delete(key); }); }
  function getOne(store, key) { return tx(store, "readonly", function (s) { return s.get(key); }); }
  function clearAll() {
    return Promise.all(["kv", "outbox", "local", "drafts"].map(function (n) {
      return tx(n, "readwrite", function (s) { return s.clear(); }); }));
  }

  /* ------------------------------------------------------------------ talking to the PC ------------------------ */
  function api(path, body, timeout) {
    var ctl = window.AbortController ? new AbortController() : null;
    var tm = setTimeout(function () { if (ctl) ctl.abort(); }, timeout || 15000);
    var opt = { method: body ? "POST" : "GET", headers: {}, signal: ctl ? ctl.signal : undefined };
    if (S.token) opt.headers.Authorization = "Bearer " + S.token;
    if (body) { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(body); }
    return fetch(S.base + path, opt).then(function (r) {
      clearTimeout(tm);
      return r.json().catch(function () { return { ok: false, error: "The PC gave an unexpected answer." }; })
        .then(function (j) { j._status = r.status; return j; });
    }, function (e) { clearTimeout(tm); throw e; });
  }
  function setNet(on, busy) {
    S.online = on;
    var b = $("net"); b.className = "net " + (busy ? "busy" : (on ? "on" : "off"));
    b.textContent = busy ? "Sending…" : (on ? "Connected" : "Offline");
  }
  var ONLINE = "https://tops-civil-eng.onrender.com";     // 3.0 Online: the department app on the internet
  function isOnline(b) { return String(b || "").indexOf(".onrender.com") > 0 || String(b || "") === ONLINE; }
  function ping() {
    if (!S.base) return Promise.resolve(false);
    return api("/api/m/ping", null, isOnline(S.base) ? 75000 : 4000).then(function (j) { setNet(!!j.ok); return !!j.ok; },
      function () { setNet(false); return false; });
  }

  function sync(manual) {
    if (S.syncing || !inApp()) return Promise.resolve();
    if (!S.token) {                                      // started without the PC: is the PC here now?
      return ping().then(function (on) {
        if (on && !S.linkTold) { S.linkTold = true; toast("🖥 The department PC is here: sign in once to send your work.", 6000); }
        if (manual && !on) toast("No connection to the department PC. Your work stays in the Outbox.");
        if (on && manual) go("link"); else if (S.route === "home") render();
      });
    }
    S.syncing = true;
    return ping().then(function (on) {
      if (!on) { if (manual) toast("No connection to the department PC. Your work stays in the Outbox."); return; }
      setNet(true, true);
      return pushOutbox().then(pull).then(function () {
        S.last = nowStr(); kvSet("last", S.last);
        kvGet("plans_at").then(function (t) {
          if (manual || !t || Date.now() - t > 3 * 864e5) api("/api/m/curriculum", null, 180000).then(function (j) {
            if (j.ok) { S.plans = j.plans; kvSet("plans", j.plans); kvSet("plans_at", Date.now()); }
          }, function () {});
        });
        if (manual) toast("✔ Up to date");
      });
    }).catch(function (e) {
      if (manual) toast("⚠ " + (e && e.message ? e.message : e));
    }).then(function () { S.syncing = false; setNet(S.online); badge(); softRender(); });
  }

  function pull() {
    return api("/api/m/pull", null, 30000).then(function (j) {
      if (j._status === 401 && j.signin) return signedOut(j.error);
      if (!j.ok) throw new Error(j.error || "The PC could not send your data.");
      S.data = j; S.user = j.user;
      return kvSet("data", j);
    });
  }

  function pushOutbox() {
    return all("outbox").then(function (items) {
      var todo = items.filter(function (x) { return x.state === "wait" || x.state === "retry"; })
                      .sort(function (a, b) { return a.at - b.at; });
      if (!todo.length) return;
      var batch = todo.slice(0, 10);
      batch.forEach(function (x) { x.state = "sending"; });
      return Promise.all(batch.map(function (x) { return put("outbox", x); })).then(function () {
        return api("/api/m/push", { items: batch.map(function (x) { return { cid: x.cid, kind: x.kind, data: x.data }; }) }, 60000);
      }).then(function (j) {
        if (j._status === 401 && j.signin) { batch.forEach(function (x) { x.state = "wait"; }); return Promise.all(batch.map(function (x) { return put("outbox", x); })).then(function () { return signedOut(j.error); }); }
        var byId = {}; (j.results || []).forEach(function (r) { byId[r.cid] = r; });
        return Promise.all(batch.map(function (x) {
          var r = byId[x.cid];
          if (!r) { x.state = "retry"; x.msg = "No answer from the PC. It will try again."; }
          else if (r.conflict) { x.state = "conflict"; x.msg = r.msg; x.server = r.server || r.paper; }
          else if (r.ok) { x.state = "sent"; x.msg = r.msg; x.done_at = nowStr(); afterSent(x, r); }
          else if (r.retry) { x.state = "retry"; x.msg = r.msg; }
          else { x.state = "problem"; x.msg = r.msg; }
          return put("outbox", x);
        })).then(function () { if (todo.length > batch.length) return pushOutbox(); });
      }, function (e) {
        batch.forEach(function (x) { x.state = "retry"; x.msg = "The connection dropped. It will try again."; });
        return Promise.all(batch.map(function (x) { return put("outbox", x); }));
      });
    });
  }
  function afterSent(x, r) {
    if ((x.kind === "exam" || x.kind === "cbt") && r.paper) {
      var ps = (S.data && S.data.papers) || [];
      if (S.data) { S.data.papers = ps.filter(function (p) { return !(p.kind === r.paper.kind && p.pid === r.paper.pid); }).concat([r.paper]); kvSet("data", S.data); }
      getOne("local", x.key).then(function (l) { if (!l) return; l.base = r.paper.updated_at; if (!l.dirty) put("local", l, x.key); });
    }
    if (x.kind === "sheet" && r.sheet) {
      getOne("local", x.key).then(function (l) {
        if (!l) return;
        l.base = r.sheet.updated_at; l.server_status = r.sheet.status; l.sid = r.sheet.id;
        if (x.data.send && r.sheet.status === "APPROVED") l.sent_at = nowStr();
        if (x.data.orig) l.orig_sent = true;
        put("local", l, x.key);
      });
    }
  }
  function queue(kind, data, label, key) {
    var it = { cid: uid(), kind: kind, data: data, label: label, key: key || "", state: "wait", at: Date.now(), msg: "" };
    return put("outbox", it).then(function () { badge(); sync(); return it; });
  }
  function badge() {
    all("outbox").then(function (xs) {
      var n = xs.filter(function (x) { return x.state !== "sent"; }).length;
      var i = $("ob-n"); i.hidden = !n; i.textContent = n;
    });
  }
  function signedOut(msg) {
    S.token = ""; kvSet("token", "");
    toast(msg || "Sign in again.", 5000);
    S.route = "login"; render();
  }

  /* ------------------------------------------------------------------ grading (same rules as the PC) ----------- */
  function ru(v, apply) { if (v === null) return null; var x = Math.floor(v + 0.5); if (apply && (x % 10 === 4 || x % 10 === 9)) x += 1; return x; }
  function gradeFor(t) {
    if (t === null) return ["", null];
    var sc = (S.data && S.data.scale) || [[75, "A", 4], [70, "AB", 3.5], [65, "B", 3.25], [60, "BC", 3], [55, "C", 2.75], [50, "CD", 2.5], [45, "D", 2.25], [40, "E", 2], [0, "F", 0]];
    for (var i = 0; i < sc.length; i++) if (t >= sc[i][0]) return [sc[i][1], sc[i][2]];
    return ["F", 0];
  }
  function limitAdj(o, cfg, emptyZero) {
    var changed = false;
    ["ca", "test", "cbt", "prac"].forEach(function (k) {
      var v = o[k];
      if (v === null && emptyZero && Number(cfg["adj_" + k] || 0) && (k !== "prac" || cfg.use_prac)) v = 0;
      if (v === null) return;
      var nv = v + Number(cfg["adj_" + k] || 0), mx = Number(cfg[k + "_max"] || 0);
      if (mx > 0) nv = Math.min(nv, mx);
      nv = Math.max(0, nv);
      if (nv !== v) changed = true;
      o[k] = Number.isInteger(nv) ? nv : Math.round(nv * 100) / 100;
    });
    return changed;
  }
  function compute(row, cfg) {
    var R = !!cfg.round_up, o = { ca: null, test: null, cbt: null, prac: null, pbt: null, total: null, grade: "", no_att: 0 };
    if (row.mode === "direct") {
      if (num(row.pbt) === null && num(row.total_given) === null) { /* ABS */ }
      else {
        o.ca = num(row.ca); o.test = num(row.test); o.cbt = num(row.cbt); o.pbt = num(row.pbt);
        if (cfg.formula_fill && o.pbt !== null) {
          var f = o.pbt / Math.max(Number(cfg.pbt_denom || 100), 1);
          ["ca", "test", "cbt"].forEach(function (k) { if (o[k] === null && !(k === "test" && cfg.sep_test)) o[k] = ru(f * Number(cfg[k + "_pct"] || 0), R); });
          if (cfg.use_prac) o.prac = ru(f * Number(cfg.prac_pct || 0), R);
        }
        var ch = limitAdj(o, cfg, o.pbt !== null), given = num(row.total_given);
        if (given !== null && !ch) o.total = Math.round(given);
        else if (["ca", "test", "cbt", "pbt"].some(function (k) { return o[k] !== null; }))
          o.total = ru((o.ca || 0) + (o.test || 0) + (o.cbt || 0) + (o.prac || 0) + (o.pbt || 0), R);
      }
    } else {
      var raw = num(row.pbt_raw);
      if (raw !== null) {
        var f2 = raw / Math.max(Number(cfg.pbt_denom || 100), 1);
        o.ca = ru(f2 * cfg.ca_pct, R);
        if (cfg.sep_test) { var t = num(row.test_raw); o.test = t !== null ? ru(t, R) : 0; } else o.test = ru(f2 * cfg.test_pct, R);
        o.cbt = ru(f2 * cfg.cbt_pct, R);
        if (cfg.use_prac) o.prac = ru(f2 * cfg.prac_pct, R);
        o.pbt = ru(raw, R);
        ["ca", "test", "cbt"].forEach(function (k) { var ov = num(row[k]); if (ov !== null && !(k === "test" && cfg.sep_test)) o[k] = ov; });
        limitAdj(o, cfg, false);
        o.total = ru(o.ca + o.test + o.cbt + (o.prac || 0) + o.pbt, R);
      }
    }
    var bonus = Number(cfg.adj_total || 0);
    if (o.total !== null && bonus) o.total = ru(o.total + bonus, R);
    if (o.total !== null) o.total = Math.max(0, Math.min(parseInt(Number(cfg.total_cap || 100), 10), o.total, 100));
    if (Number(cfg.use_att)) {
      var att = cfg.att_mode === "column" ? num(row.att) : Number(cfg.att_fixed);
      if (Number(cfg.gate_on) && att !== null && att < Number(cfg.att_threshold)) o.no_att = 1;
    }
    if (o.no_att) o.grade = "No ATT"; else o.grade = gradeFor(o.total)[0];
    return o;
  }
  function need(cfg) {
    var n = []; [["CA", "ca", "ca_pct"], ["TEST", "test", "test_pct"], ["CBT", "cbt", "cbt_pct"]].forEach(function (x) {
      if (Number(cfg[x[2]] || 0) > 0) n.push(x); });
    n.push(["PBT", "pbt"]); return n;
  }
  function missing(rows, cfg) {
    var out = [];
    rows.forEach(function (r) {
      var o = compute(r, cfg);
      var vals = {}; need(cfg).forEach(function (x) { vals[x[1]] = o[x[1]]; });
      var empty = need(cfg).every(function (x) { return vals[x[1]] === null; });
      if (o.total === null && empty) return;
      var gap = need(cfg).filter(function (x) { return vals[x[1]] === null; }).map(function (x) { return x[0]; });
      if (o.total === null) gap.push("Total");
      if (gap.length) out.push(r.matric + " (" + gap.join(", ") + ")");
    });
    return out;
  }

  /* ------------------------------------------------------------------ screens ---------------------------------- */
  function go(r, arg) { S.route = r; S.arg = arg === undefined ? null : arg; window.scrollTo(0, 0); render(); }
  document.getElementById("tabs").addEventListener("click", function (e) {
    var b = e.target.closest("button[data-go]"); if (b) go(b.getAttribute("data-go"));
  });
  $("net").addEventListener("click", function () { sync(true); });

  function setTabs() {
    var show = !!(inApp() && S.pinOk && ["setup", "login", "pin", "lock", "bio", "link"].indexOf(S.route) < 0);
    $("tabs").hidden = !show;
    document.querySelectorAll("#tabs button").forEach(function (b) {
      var g = b.getAttribute("data-go"); b.classList.toggle("on", g === S.route || (g === "results" && (S.route === "sheet" || S.route === "newsheet")) || (g === "more" && ["prac", "req", "alloc", "tt", "notes", "settings", "drafts", "exams", "paper", "reports", "report", "account", "curr", "mybs", "sfr", "praccov", "allocedit", "pcmode"].indexOf(S.route) >= 0));
    });
    $("t-sub").textContent = S.user ? (S.user.name + " · " + S.user.role_name) : "Department of Civil Engineering";
  }

  function softRender() {                               // after an update: refresh only screens with nothing being typed
    var a = document.activeElement, typing = a && /INPUT|TEXTAREA|SELECT/.test(a.tagName);
    if (!typing && ["home", "outbox"].indexOf(S.route) >= 0) render(); else setTabs();
  }
  function render() {
    setTabs();
    var f = SCREENS[S.route] || SCREENS.home;
    try { f(); } catch (e) { APP.innerHTML = '<div class="note bad">Something went wrong: ' + esc(e.message) + "</div>"; }
  }

  var SCREENS = {};

  SCREENS.setup = function () {
    APP.innerHTML = '<h1>Connect to the department app</h1><div class="card">' +
      '<p class="small" style="margin-top:0">Type the address of the department PC, as shown on its sign in page under <b>Open on another phone or PC</b>, or on the PC\'s <b>Phone app</b> page. For example <b>http://192.168.137.1:5000</b> or <b>http://tops.local:5000</b>.</p>' +
      '<label class="f">Address</label><input id="s-base" inputmode="url" autocapitalize="off" placeholder="192.168.137.1:5000" value="' + esc(normBase(S.base)) + '">' +
      '<div class="row" style="margin-top:.8rem"><button class="btn block" id="s-go">Connect</button></div><p id="s-out" class="small"></p>' +
      '<p class="small muted" style="margin-bottom:0">Connect while the phone is on the department WiFi (or the PC\'s hotspot). After that, the app works without a connection.</p></div>';
    $("s-go").onclick = function () {
      var b = normBase($("s-base").value);
      if (!b) { $("s-out").textContent = "Type the address like 192.168.137.1:5000"; return; }
      $("s-out").textContent = "Checking…";
      S.base = b;
      ping().then(function (ok) {
        if (!ok) { $("s-out").textContent = "⚠ The PC did not answer at " + b + ". Is the phone on the same WiFi, and is the address right?"; return; }
        kvSet("base", b).then(function () { toast("✔ PC address saved."); go(S.token ? "settings" : "login"); });
      });
    };
  };

  /* Always sign in first (3.0 Dec): the app opens on the sign in, the PC address is part of it. */
  function normBase(t) {                                // "http://http:" or "192.168.137.1:5000/m" -> a clean address, or ""
    var x = String(t || "").trim(), sec = /^https:/i.test(x);
    while (/^(https?:?\/*)/i.test(x)) x = x.replace(/^(https?:?\/*)/i, "");
    x = x.replace(/\/m\/?.*$/, "").replace(/\/+$/, "");
    if (!/^[a-z0-9]([a-z0-9.\-]*[a-z0-9])?(:\d{2,5})?$/i.test(x) || /^https?$/i.test(x)) return "";
    return (sec ? "https://" : "http://") + x;
  }
  function candidates(typed) {
    var c = [];
    if (normBase(typed)) c.push(normBase(typed));
    if (normBase(S.base)) c.push(normBase(S.base));
    if (isServed()) c.push(location.origin);
    try { if (BRIDGE && BRIDGE.pcState && JSON.parse(BRIDGE.pcState()).running) c.push("http://127.0.0.1:5000"); } catch (e) { /* not the APK */ }
    c.push("http://tops.local:5000", "http://192.168.137.1:5000", "http://tops.local", ONLINE);
    return c.filter(function (x, i) { return x && c.indexOf(x) === i; });
  }
  function findPC(list) {
    if (!list.length) return Promise.resolve("");
    var b = list[0], keep = S.base; S.base = b;
    return ping().then(function (ok) { if (ok) return b; S.base = keep; return findPC(list.slice(1)); });
  }
  function offlineData(un) {
    var now = new Date(), y = now.getFullYear(), m = now.getMonth() + 1;
    var ses = m >= 9 ? y + "/" + (y + 1) : (y - 1) + "/" + y;
    return { ok: true, offline: true, user: S.user, session: ses, semester: (m >= 9 || m <= 2) ? "First" : "Second", sessions: [ses],
      cfg: { pbt_denom: 100, ca_pct: 10, test_pct: 10, cbt_pct: 10, use_prac: 0, prac_pct: 0, sep_test: 0, total_cap: 85, ca_max: 0, test_max: 0, cbt_max: 0, prac_max: 0,
             adj_ca: 0, adj_test: 0, adj_cbt: 0, adj_prac: 0, adj_total: 0, course_type: "STANDARD", round_up: 1, formula_fill: 1 },
      courses: [], saved: [], sheets: [], register: [], curriculum: [], allocation: [], requests: [], notes: [], papers: [], views: {}, account: {},
      ai: { own: null, pc: false }, personal: false, inst: "The Oke-Ogun Polytechnic, Saki", dept: "" };
  }
  function linked() { return !!S.token; }
  function inApp() { return !!(S.token || (S.user && S.user.local)); }
  function pwHash(user, pw, salt) { var h = "tops-pw:" + salt + ":" + String(user).toLowerCase() + ":" + pw; for (var i = 0; i < 1500; i++) h = sha256(h + salt); return h; }
  function setPw(user, pw) { var salt = uid(); return kvSet("pwv", { salt: salt, h: pwHash(user, pw, salt), user: String(user).toLowerCase() }); }
  SCREENS.login = function () {
    var known = !!S.base;
    APP.innerHTML = '<div class="brand-sign"><img src="icon-192.png" alt=""><h1>Sign in</h1><p class="small muted">TOPS CIVIL ENG APP, Department of Civil Engineering</p></div><div class="card">' +
      '<label class="f" style="margin-top:0">Username</label><input id="l-u" autocapitalize="off" autocomplete="username" value="' + esc((S.user && S.user.username) || "") + '">' +
      '<label class="f">Password</label><div class="pw"><input id="l-p" type="password" autocomplete="current-password"><button type="button" class="eye" data-eye="l-p">👁</button></div>' +
      '<details id="l-adv"' + (known ? "" : " open") + '><summary class="small">PC address' + (known ? ": <b>" + esc(S.base) + "</b>" : " (found by itself: the department WiFi, or the online app " + ONLINE.replace("https://", "") + ")") + '</summary>' +
      '<input id="l-b" inputmode="url" autocapitalize="off" placeholder="for example http://192.168.137.1:5000" value="' + esc(normBase(S.base)) + '">' +
      '<p class="small muted" style="margin:.3rem 0 0">As shown on the PC\'s sign in page under <b>Open on another phone or PC</b>, or on its <b>Phone app</b> page.</p></details>' +
      '<div class="row" style="margin-top:.8rem"><button class="btn block" id="l-go">Sign in</button></div><p id="l-out" class="small"></p>' +
      '<p class="small muted" style="margin-bottom:0">Next you choose a <b>4 digit PIN</b>. After that the app opens with the PIN or your fingerprint, with or without a connection.</p></div>' +
      '<div class="card" id="l-off"><h2 style="margin-top:0">📴 No PC here? Start with a PIN only</h2><p class="small" style="margin-top:0">No username, no password, no connection needed now. The app works fully on this phone and keeps everything in the Outbox. Later, on the department WiFi, you sign in once and everything is sent to the PC.</p>' +
      '<label class="f">Your name (optional)</label><input id="l-nm" placeholder="Engr. A. Bello">' +
      '<div class="row"><div style="flex:1;min-width:8rem"><label class="f">Session now</label><input id="l-ses" value="' + esc(offlineData("").session) + '"></div>' +
      '<div style="flex:1;min-width:8rem"><label class="f">Semester now</label><select id="l-sem"><option' + (offlineData("").semester === "First" ? " selected" : "") + '>First</option><option' + (offlineData("").semester === "Second" ? " selected" : "") + '>Second</option></select></div></div>' +
      '<div class="row" style="margin-top:.6rem"><button class="btn block gold" id="l-offgo">🔢 Start with a 4 digit PIN</button></div></div>' +
      (BRIDGE && BRIDGE.pcState ? '<div class="card"><b>🖥 Or use this phone as the PC</b><p class="small" style="margin:.3rem 0">The full app runs on this phone; others join its hotspot.</p><button class="btn small" id="l-pc">Open This phone as the PC</button></div>' : "");
    bindEyes();
    var lpc = $("l-pc"); if (lpc) lpc.onclick = function () { S.pinOk = true; go("pcmode"); };
    $("l-offgo").onclick = function () {
      var u = $("l-u").value.trim(), p = $("l-p").value, nm = $("l-nm").value.trim();
      S.user = { username: u, name: nm || u || "Lecturer", role: "lecturer", role_name: "Lecturer", signature: false, local: true };
      if (!/^\d{4}\/\d{4}$/.test($("l-ses").value.trim())) { toast("Type the session like 2025/2026."); return; }
      S.data = offlineData(u); S.data.session = $("l-ses").value.trim(); S.data.sessions = [S.data.session]; S.data.semester = $("l-sem").value;
      Promise.all([kvSet("user", S.user), kvSet("data", S.data), u && p ? setPw(u, p) : kvSet("pwv", null)]).then(function () { S.pinOk = true; go("pin", { setup: true }); });
    };
    $("l-go").onclick = function () {
      var u = $("l-u").value.trim(), p = $("l-p").value;
      if (!u || !p) { $("l-out").textContent = "Type your username and password."; return; }
      $("l-out").textContent = "Looking for the department PC or the online app (the online app can take up to a minute to wake up)…";
      findPC(candidates($("l-b").value)).then(function (b) {
        if (!b) { $("l-out").innerHTML = "⚠ Neither the department PC nor the online app answered (no WiFi or mobile data, or the address is not right)."; $("l-off").scrollIntoView({ behavior: "smooth", block: "start" }); return; }
        S.base = b; kvSet("base", b);
        $("l-out").textContent = "Signing in…";
        return api("/api/m/login", { username: u, password: p, device: deviceName() }).then(function (j) {
          if (!j.ok) { $("l-out").textContent = "⚠ " + (j.error || "Could not sign in."); return; }
          var same = S.user && S.user.username && S.user.username.toLowerCase() === u.toLowerCase();
          if (S.user && S.user.local) same = true;            // a phone that started without the PC: now linked
          S.token = j.token; S.user = j.user;
          return Promise.all([kvSet("token", j.token), kvSet("user", j.user), setPw(u, p)]).then(function () { return kvGet("pin"); }).then(function (pin) {
            S.pinOk = true; S.lastActive = Date.now();
            if (same && pin) { toast("✔ Connected: your work is being sent to the PC.", 5000); go("home"); sync(); return; }
            go("pin", { setup: true }); sync();
          });
        });
      }).catch(function () { $("l-out").textContent = "⚠ No connection to the PC."; });
    };
  };
  function bindEyes() {
    APP.querySelectorAll("[data-eye]").forEach(function (b) { b.onclick = function () { var i = $(b.getAttribute("data-eye")); i.type = i.type === "password" ? "text" : "password"; }; });
  }

  SCREENS.link = function () {
    SCREENS.login();
    APP.querySelector("h1").textContent = "Connect to the PC";
    APP.querySelector(".brand-sign p").textContent = "Sign in once: your work on this phone is then sent to the PC.";
    var off = $("l-off"); if (off) off.remove();
    APP.insertAdjacentHTML("beforeend", '<div class="row" style="justify-content:center"><button class="btn ghost" id="lk-back">Not now</button></div>');
    $("lk-back").onclick = function () { go("home"); };
  };

  /* fingerprint (the Android app) */
  function bioState() { try { return BRIDGE && BRIDGE.bioState ? BRIDGE.bioState() : "no"; } catch (e) { return "no"; } }
  var bioCb = null;
  window.TOPS_bio = function (a) { var f = bioCb; bioCb = null; if (f) f(a); };
  function bioAsk(title, sub) {
    return new Promise(function (res) { bioCb = res; BRIDGE.bioAsk(title, sub || ""); });
  }
  SCREENS.bio = function () {
    APP.innerHTML = '<div class="brand-sign"><div style="font-size:3.4rem">🫆</div><h1>Use your fingerprint?</h1></div><div class="card"><p style="margin-top:0">Open TOPS Results with your fingerprint instead of typing the PIN. The PIN and your password still work.</p>' +
      '<div class="row"><button class="btn" id="b-yes">🫆 Yes, use my fingerprint</button><button class="btn ghost" id="b-no">Not now</button></div></div>';
    $("b-yes").onclick = function () {
      bioAsk("Fingerprint for TOPS Results", "Touch the sensor to confirm").then(function (a) {
        if (a === "ok") kvSet("bio", true).then(function () { toast("✔ Fingerprint sign in is on."); go("home"); });
        else toast("Fingerprint not confirmed. You can turn it on later in Settings.");
      });
    };
    $("b-no").onclick = function () { kvSet("bio", false); go("home"); };
  };

  function deviceName() {
    var ua = navigator.userAgent, m = /Android [\d.]+; ([^;)]+)/.exec(ua);
    return (BRIDGE ? "APK: " : "Chrome: ") + (m ? m[1].replace(/Build.*/, "").trim() : (/iPhone/.test(ua) ? "iPhone" : "Phone"));
  }
  function isServed() { return /^https?:/.test(location.protocol) && location.pathname.indexOf("/m") === 0 && !BRIDGE; }

  SCREENS.pin = function () {
    var setup = S.arg && S.arg.setup, first = S.arg && S.arg.first, typed = "";
    var title = setup ? (first ? "Type the PIN again" : "Choose a 4 digit PIN") : "Sign in";
    APP.innerHTML = (setup ? "" : '<div class="brand-sign"><img src="icon-192.png" alt=""></div>') + '<h1 style="text-align:center">' + title + '</h1><p class="small muted" style="text-align:center">' +
      (setup ? "The PIN opens the app on this phone and keeps your results and AI key safe." : "<b>" + esc(S.user ? S.user.name : "") + "</b><br>Type your 4 digit PIN (or use your fingerprint).") +
      '</p><div class="pin" id="dots"><i></i><i></i><i></i><i></i></div><p id="p-out" class="small" style="text-align:center;min-height:1.2em"></p>' +
      '<div class="keys">' + [1, 2, 3, 4, 5, 6, 7, 8, 9, "", 0, "⌫"].map(function (k) {
        return k === "" ? "<span></span>" : '<button type="button" data-k="' + k + '">' + k + "</button>"; }).join("") + "</div>" +
      (!setup ? '<div id="p-bio"></div><p style="text-align:center"><a href="#" id="p-pw" class="small">Use my password</a> · <a href="#" id="p-forget" class="small">Another person? Sign out</a></p>' +
        '<div class="card" id="p-pwbox" hidden><label class="f" style="margin-top:0">Password of ' + esc(S.user ? S.user.username : "") + '</label><div class="pw"><input id="p-pwi" type="password" autocomplete="current-password"><button type="button" class="eye" data-eye="p-pwi">👁</button></div>' +
        '<div class="row" style="margin-top:.6rem"><button class="btn block" id="p-pwgo">Sign in</button></div></div>' : "");
    function dots() { document.querySelectorAll("#dots i").forEach(function (d, i) { d.classList.toggle("f", i < typed.length); }); }
    APP.querySelector(".keys").onclick = function (e) {
      var b = e.target.closest("button"); if (!b) return;
      var k = b.getAttribute("data-k");
      if (k === "⌫") typed = typed.slice(0, -1); else if (typed.length < 4) typed += k;
      dots();
      if (typed.length === 4) setTimeout(done, 120);
    };
    function done() {
      var h = sha256("tops:" + typed);
      if (setup && !first) { go("pin", { setup: true, first: h }); return; }
      if (setup) {
        if (h !== first) { toast("The two PINs are not the same. Try again."); go("pin", { setup: true }); return; }
        kvSet("pin", h).then(function () { S.pinOk = true; kvSet("tries", 0); return kvGet("bio"); }).then(function (b) {
          if (S.arg && S.arg.change) { toast("✔ PIN changed."); go("settings"); return; }
          go(bioState() === "ok" && b !== true ? "bio" : "home"); });
        return;
      }
      kvGet("pin").then(function (p) {
        if (p === h) { unlocked(); return; }
        return kvGet("tries").then(function (t) {
          t = (t || 0) + 1; kvSet("tries", t);
          if (t >= 5) { wipe("5 wrong PINs: the app was cleared on this phone. Sign in again."); return; }
          typed = ""; dots(); $("p-out").textContent = "Wrong PIN. " + (5 - t) + " tries left.";
        });
      });
    }
    var fg = $("p-forget"); if (fg) fg.onclick = function (e) { e.preventDefault(); if (confirm("Sign out? Work still in the Outbox will be lost.")) wipe(); };
    if (setup) return;
    bindEyes();
    kvGet("pwv").then(function (v) { if (!v && !S.token) { var a = $("p-pw"); if (a) { a.nextSibling.remove(); a.remove(); } } });
    $("p-pw").onclick = function (e) { e.preventDefault(); $("p-pwbox").hidden = false; $("p-pwi").focus(); };
    $("p-pwgo").onclick = function () {
      var pw = $("p-pwi").value, un = S.user ? S.user.username : "";
      if (!pw) return;
      kvGet("pwv").then(function (v) {
        if (v && v.user === un.toLowerCase() && pwHash(un, pw, v.salt) === v.h) { unlocked(); return; }
        $("p-out").textContent = "Checking with the PC…";       // a password changed on the PC: the PC decides
        return api("/api/m/login", { username: un, password: pw, device: deviceName() }).then(function (j) {
          if (!j.ok) return bad("Wrong password.");
          S.token = j.token; S.user = j.user;
          return Promise.all([kvSet("token", j.token), kvSet("user", j.user), setPw(un, pw)]).then(unlocked);
        }, function () { bad("Wrong password (or the password was changed on the PC: connect to the PC to use the new one)."); });
      });
    };
    function bad(m) {
      return kvGet("tries").then(function (t) {
        t = (t || 0) + 1; kvSet("tries", t);
        if (t >= 5) { wipe("5 wrong tries: the app was cleared on this phone. Sign in again."); return; }
        $("p-out").textContent = m + " " + (5 - t) + " tries left.";
      });
    }
    kvGet("bio").then(function (on) {
      if (!on || bioState() !== "ok") return;
      $("p-bio").innerHTML = '<div class="row" style="justify-content:center;margin:.6rem 0"><button class="btn" id="p-fp">🫆 Sign in with fingerprint</button></div>';
      var ask = function () { bioAsk("Sign in to TOPS Results", S.user ? S.user.name : "").then(function (a) { if (a === "ok" && S.route === "pin") unlocked(); }); };
      $("p-fp").onclick = ask;
      ask();
    });
  };
  function unlocked() { S.pinOk = true; S.lastActive = Date.now(); kvSet("tries", 0); var to = S.afterLock || "home"; S.afterLock = ""; go(to === "pin" ? "home" : to); sync(); }

  function wipe(msg) {
    var base = S.base;
    return clearAll().then(function () { return kvSet("base", base); }).then(function () {
      S.token = ""; S.user = null; S.data = null; S.pinOk = false; if (msg) toast(msg, 6000); go("login");
    });
  }

  SCREENS.home = function () {
    var d = S.data;
    all("outbox").then(function (xs) {
      var wait = xs.filter(function (x) { return x.state !== "sent"; });
      var probs = xs.filter(function (x) { return x.state === "problem" || x.state === "conflict"; });
      if (!d) {
        APP.innerHTML = '<div class="card center">' + (S.online ? "Getting your data…" : "Your data comes the first time the phone reaches the department PC. Connect to the department WiFi.") + "</div>";
        return;
      }
      var reqN = (d.requests || []).filter(function (r) { return !r.my_text && !r.my_file; }).length;
      var pr = (d.practicals && d.practicals.rows) || [];
      var prN = pr.filter(function (r) { return r.done === null || r.done === undefined; }).length;
      APP.innerHTML =
        '<h1>Good day, ' + esc(((d.user || S.user || {}).name || "").split(" ").slice(-1)[0]) + '</h1>' +
        (!linked() ? '<div class="note"><b>📴 Working on this phone only.</b> Everything you do is kept here and waits in the Outbox. ' +
          (S.online ? "The department PC is reachable now: " : "When the phone is on the department WiFi (or the PC's hotspot), ") +
          'sign in once and it is all sent.<div class="row" style="margin-top:.5rem"><button class="btn small" id="h-link">🖥 Connect to the PC and send</button></div></div>' : "") +
        (probs.length ? '<div class="note bad">⚠ ' + probs.length + ' item(s) in the Outbox need your attention. <a href="#" data-go="outbox">Open the Outbox</a></div>' : "") +
        '<div class="card"><div class="row" style="justify-content:space-between"><div><b>' + (S.online ? "✔ Connected to the PC" : "📴 Working offline") + '</b><br><span class="small muted">Last update: ' + esc(S.last || "never") + "</span></div>" +
        '<button class="btn small" id="h-sync">⟳ Update now</button></div>' +
        (wait.length ? '<p class="small" style="margin:.5rem 0 0">📤 <b>' + wait.length + "</b> item(s) waiting in the Outbox" + (S.online ? "." : ": they go when the phone reaches the PC.") + "</p>" : "") + "</div>" +
        (d.due ? '<div class="note">📅 Results of ' + esc(d.semester) + " semester " + esc(d.session) + " are due <b>" + esc(d.due) + "</b>.</div>" : "") +
        fullCard() +
        '<div class="tiles">' +
        tile("results", "📄", "My results", (d.courses || []).length + " course(s) this semester") +
        tile("exams", "🖊", "Exam questions", "Theory, marking guide, CBT", (d.papers || []).filter(function (p) { return p.status === "RETURNED"; }).length) +
        tile("prac", "🧪", "Practicals", pr.length ? pr.length + " course(s)" : "None this semester", prN) +
        tile("req", "📨", "Requests", (d.requests || []).length + " open", reqN) +
        tile("ai", "✨", "AI", ownKey() ? "Your own key" : (d.ai && d.ai.pc ? "Through the PC" : "Add your key on the PC")) +
        tile("alloc", "📋", "Allocation", (d.allocation || []).length + " course(s)") +
        tile("tt", "🗓", "Time table", d.timetable ? (d.timetable.slots || []).length + " class(es)" : "Not published") +
        tile("notes", "🔔", "Notices", (d.notes || []).filter(function (n) { return !n.seen; }).length + " new") +
        (viewsHave().length ? tile("reports", "📊", "Reports", "Read offline, as at " + asAt().slice(0, 10)) : "") +
        tile("account", "👤", "My account", hasSig() ? "Password, signature, AI key" : "✍ Add your signature", hasSig() ? 0 : 1) +
        tile("settings", "⚙", "Settings", "Fingerprint, PIN, sign out") + "</div>";
      $("h-sync").onclick = function () { sync(true); };
      var hl = $("h-link"); if (hl) hl.onclick = function () { go("link"); };
      bindFull();
      APP.querySelectorAll("[data-go]").forEach(function (a) { a.onclick = function (e) { e.preventDefault(); go(a.getAttribute("data-go")); }; });
    });
  };
  function tile(go_, ic, t, sub, n) {
    return '<button class="tile" data-go="' + go_ + '"><span class="ic">' + ic + "</span><b>" + esc(t) + "</b><small>" + esc(sub) + "</small>" +
      (n ? '<span class="bd">' + n + "</span>" : "") + "</button>";
  }

  /* ---------------------------------- results ---------------------------------- */
  var LEVELS = ["ND I", "ND II", "HND I", "HND II"];
  function nk(c) { return String(c || "").toUpperCase().replace(/\s+/g, ""); }
  function ckey(c) { return [c.session, c.semester, c.level, c.programme || "", nk(c.code)].join("|"); }
  function savedOf(c) {                                  // the sheet on the PC for this course (if any)
    var d = S.data || {};
    return (d.saved || []).filter(function (s) { return ckey(s) === ckey(c); })[0] || null;
  }
  function stPill(c, l, ob) {
    var sh = c.sheet || savedOf(c);
    var waiting = ob.filter(function (x) { return x.key === ckey(c) && x.state !== "sent"; });
    return waiting.length ? '<span class="pill wait">📤 In the Outbox</span>' :
      (sh && sh.status === "APPROVED" ? '<span class="pill ok">✔ Sent</span>' :
        (sh ? '<span class="pill blue">Draft on the PC</span>' : (l ? '<span class="pill">On this phone</span>' : '<span class="pill">Not started</span>')));
  }
  function courseOfSaved(s) {
    return { session: s.session, semester: s.semester, level: s.level, code: s.code, title: s.title, units: s.units,
             programme: s.programme || "", roster: [], rows: s.rows || [], sheet: s, cfg: s.cfg, sid: s.id, course_type: s.course_type };
  }
  function newLocal(c) {
    var rows = (c.rows && c.rows.length ? c.rows : (c.roster || []).map(function (r) { return { matric: r.matric, name: r.name, mode: "direct" }; }))
      .map(function (r) {
        var x = { matric: r.matric, name: r.name || "", mode: r.mode === "formula" ? "formula" : "direct" };
        ["ca", "test", "cbt", "pbt", "pbt_raw", "test_raw", "total_given"].forEach(function (k) { x[k] = r[k] === undefined || r[k] === null ? "" : r[k]; });
        if (x.mode === "formula") { ["ca", "test", "cbt"].forEach(function (k) { x[k] = r[k + "_ov"] === undefined || r[k + "_ov"] === null ? "" : r[k + "_ov"]; }); }
        return x;
      });
    var mode = rows.length && rows.every(function (r) { return r.mode === "formula"; }) ? "formula" : "direct";
    var sh = c.sheet || null;
    return { course: c, rows: rows, mode: mode, base: sh ? sh.updated_at : "", sid: c.sid || (sh && sh.id) || "", saved: nowStr() };
  }

  /* reading a score sheet file on the phone (Excel, CSV, Word): no connection needed */
  function loadScript(src) {
    return new Promise(function (ok, bad) { var s = document.createElement("script"); s.src = src; s.onload = ok; s.onerror = function () { bad(new Error("could not load " + src)); }; document.head.appendChild(s); });
  }
  function xmlText(x) { return x.replace(/<[^>]+>/g, "").replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&apos;/g, "'"); }
  function pdfTables(buf) {                              // a PDF on the phone: its words in lines, split into cells by the gaps
    return (window.pdfjsLib ? Promise.resolve() : loadScript("pdf.min.js")).then(function () {
      var lib = window.pdfjsLib; lib.GlobalWorkerOptions.workerSrc = "pdf.worker.min.js";
      return lib.getDocument({ data: new Uint8Array(buf) }).promise;
    }).then(function (pdf) {
      var pages = [];
      for (var i = 1; i <= Math.min(pdf.numPages, 40); i++) pages.push(pdf.getPage(i).then(function (pg) { return pg.getTextContent(); }));
      return Promise.all(pages);
    }).then(function (contents) {
      var rows = [], text = [];
      contents.forEach(function (tc) {
        var lines = [];
        tc.items.forEach(function (it) {
          if (!it.str || !it.str.trim()) return;
          var x = it.transform[4], y = it.transform[5], w = it.width || it.str.length * 4;
          var ln = lines.filter(function (L) { return Math.abs(L.y - y) < 3; })[0];
          if (!ln) { ln = { y: y, items: [] }; lines.push(ln); }
          ln.items.push({ x: x, w: w, s: it.str });
        });
        lines.sort(function (p1, p2) { return p2.y - p1.y; });
        lines.forEach(function (L) {
          L.items.sort(function (p1, p2) { return p1.x - p2.x; });
          var cells = [], cur = null, end = -1e9;
          L.items.forEach(function (it) {
            if (cur !== null && it.x - end < 4) cur += (it.x - end > 1 ? " " : "") + it.s; else { if (cur !== null) cells.push(cur.trim()); cur = it.s; }
            end = it.x + it.w;
          });
          if (cur !== null) cells.push(cur.trim());
          rows.push(cells); text.push(cells.join(" "));
        });
      });
      var out = [rows]; out.text = text.join("\n");
      out.lines = []; for (var i = 0; i < text.length; i++) { if (/matric|reg\.?\s*no/i.test(text[i])) break; out.lines.push(text[i]); }
      return out;
    });
  }
  function isMatricHead(x) { return /matric|mat\.?\s*no|reg\.?\s*no|registration/i.test(String(x || "")); }
  /* the heading lines of a Word file, in order: paragraphs, then the rows of any table above the Matric No. row */
  function docxHeading(xml) {
    var lines = [];
    try {
      var doc = new DOMParser().parseFromString(xml, "application/xml"), body = doc.getElementsByTagNameNS("*", "body")[0];
      var textOf = function (el) { var t = ""; (function walk(n) { for (var k = n.firstChild; k; k = k.nextSibling) { if (k.nodeType !== 1) continue;
        var ln = k.localName; if (ln === "t") t += k.textContent; else if (ln === "br" || ln === "cr") t += "\n"; else if (ln === "tab") t += " "; else walk(k); } })(el); return t; };
      var kids = function (el, name) { return [].filter.call(el.childNodes, function (k) { return k.nodeType === 1 && k.localName === name; }); };
      for (var ch = body.firstChild; ch; ch = ch.nextSibling) {
        if (ch.nodeType !== 1) continue;
        if (ch.localName === "p") textOf(ch).split("\n").forEach(function (x) { lines.push(x); });
        else if (ch.localName === "tbl") {
          var trs = kids(ch, "tr");
          for (var i = 0; i < trs.length; i++) {
            var tcs = kids(trs[i], "tc");
            if (tcs.some(function (tc) { return isMatricHead(textOf(tc)); })) return lines.filter(function (x) { return x.trim(); });
            tcs.forEach(function (tc) { kids(tc, "p").forEach(function (p_) { textOf(p_).split("\n").forEach(function (x) { lines.push(x); }); }); });
          }
        }
      }
    } catch (e) { /* fall back to the plain text */ }
    return lines.filter(function (x) { return x.trim(); });
  }
  function tablesOfFile(f) {
    var name = f.name.toLowerCase();
    return f.arrayBuffer().then(function (buf) {
      if (/\.pdf$/.test(name)) return pdfTables(buf);
      if (/\.docx$/.test(name)) {
        return (window.JSZip ? Promise.resolve() : loadScript("jszip.min.js")).then(function () { return JSZip.loadAsync(buf); })
          .then(function (z) { return z.file("word/document.xml").async("string"); }).then(function (xml) {
            var out = [], head = xml.split(/<w:tbl>/)[0];
            (xml.match(/<w:tbl>[\s\S]*?<\/w:tbl>/g) || []).forEach(function (tb) {
              var t = [];
              (tb.match(/<w:tr[\s>][\s\S]*?<\/w:tr>/g) || []).forEach(function (tr) {
                var cells = [];                                // a merged cell (gridSpan) keeps the columns lined up with the rows below
                (tr.match(/<w:tc>[\s\S]*?<\/w:tc>|<w:tc [\s\S]*?<\/w:tc>/g) || []).forEach(function (tc) {
                  var sp = /<w:gridSpan w:val="(\d+)"/.exec(tc), n = sp ? Math.max(1, +sp[1]) : 1;
                  var tx = xmlText((tc.match(/<w:p[\s>][\s\S]*?<\/w:p>/g) || [tc]).map(function (p_) { return (p_.match(/<w:t[^>]*>[^<]*<\/w:t>/g) || []).join(""); }).join(" ")).replace(/\s+/g, " ").trim();
                  cells.push(tx); for (var k = 1; k < n; k++) cells.push("");
                });
                t.push(cells);
              });
              out.push(t);
            });
            out.text = (head.match(/<w:p[\s>][\s\S]*?<\/w:p>/g) || []).map(function (p_) { return xmlText((p_.match(/<w:t[^>]*>[^<]*<\/w:t>/g) || []).join("")); }).join("\n") + "\n" +
              out.map(function (t) { return t.slice(0, 8).map(function (r) { return r.join(" "); }).join("\n"); }).join("\n");
            out.lines = docxHeading(xml);
            return out;
          });
      }
      if (/\.(xlsx|xlsm|xls|ods|csv)$/.test(name)) {
        return (window.XLSX ? Promise.resolve() : loadScript("xlsx.min.js")).then(function () {
          var wb = XLSX.read(buf, { type: "array" });
          var out = wb.SheetNames.map(function (n) { return XLSX.utils.sheet_to_json(wb.Sheets[n], { header: 1, raw: false, defval: "" }); });
          out.text = out.map(function (t) { return t.slice(0, 14).map(function (r) { return r.join(" "); }).join("\n"); }).join("\n");
          out.lines = [];                                  // heading = the cells above the Matric No. row of the sheet with the scores
          var sh = out.filter(function (t) { return t.slice(0, 40).some(function (r) { return r.some(isMatricHead); }); })[0] || out[0] || [];
          for (var i = 0; i < sh.length; i++) { if (sh[i].some(isMatricHead)) break;
            sh[i].forEach(function (c2) { String(c2 || "").split(/\r?\n/).forEach(function (x) { if (x.trim()) out.lines.push(x); }); }); }
          return out;
        });
      }
      throw new Error("choose an Excel, Word, PDF or CSV file");
    });
  }
  var MATRIC_RE = /^\d{2}[A-Z]{1,8}\d{1,6}$/;
  function scoresOf(tables) {
    var best = null;
    tables.forEach(function (t) {
      for (var h = 0; h < Math.min(t.length, 40); h++) {
        var row = (t[h] || []).map(function (x) { return String(x || "").trim(); });
        var mi = row.findIndex(function (x) { return /matric|mat\.?\s*no|reg\.?\s*no|registration/i.test(x); });
        if (mi < 0) continue;
        var below = (t[h + 1] || []).map(function (x) { return String(x || "").trim(); });
        var col = function (re) {
          var i = row.findIndex(function (x, k) { return k !== mi && re.test(x); });
          if (i < 0) i = below.findIndex(function (x, k) { return k !== mi && re.test(x); });
          return i;
        };
        var sub = function (re) { return below.findIndex(function (x, k) { return k !== mi && re.test(x); }); };   // a second header row (CA | TEST | CBT | PBT) is the exact one
        var pick = function (re) { var i = sub(re); return i >= 0 ? i : col(re); };
        var c = { matric: mi, name: col(/name/i), ca: pick(/^c\.?\s*a\.?\b|continuous|^ca\b/i), test: pick(/test/i), cbt: pick(/cbt/i),
                  pbt: sub(/pbt|exam/i) >= 0 ? sub(/pbt|exam/i) : col(/pbt|exam/i), total: col(/total/i), att: col(/att/i) };
        if (sub(/pbt/i) >= 0) c.pbt = sub(/pbt/i);
        var rows = [];
        for (var r = h + 1; r < t.length; r++) {
          var cells = (t[r] || []).map(function (x) { return String(x || "").trim(); });
          var m = (cells[mi] || "").toUpperCase().replace(/\s+/g, "");
          if (!m || !/\d/.test(m) || /MATRIC/.test(m)) continue;
          var o = { matric: m, name: c.name >= 0 ? (cells[c.name] || "").toUpperCase() : "" };
          ["ca", "test", "cbt", "pbt", "total", "att"].forEach(function (k) { o[k] = c[k] >= 0 ? (cells[c[k]] || "").replace(/[^\d.]/g, "") : ""; });
          rows.push(o);
        }
        if (rows.length && (!best || rows.length > best.rows.length)) best = { cols: c, rows: rows };
        break;
      }
    });
    if (best && best.rows.length >= 2) return best;
    // no clear heading (a PDF, a scanned layout): every line that holds a matric number, then its name, then its numbers
    var rows2 = [], hasMany = 0;
    tables.forEach(function (t) { t.forEach(function (cells) {
      var words = cells.join(" ").replace(/\s+/g, " ").trim().split(" ");
      var mi = words.findIndex(function (w) { return MATRIC_RE.test(w.toUpperCase()); });
      if (mi < 0) return;
      var rest = words.slice(mi + 1), nums = [], nm = [];
      rest.forEach(function (w) { if (/^\d+(\.\d+)?$/.test(w)) nums.push(w); else if (!nums.length && /[A-Za-z]/.test(w) && !/^[A-F][+-]?$|^AB$|^BC$|^CD$|^ABS$/i.test(w)) nm.push(w); });
      var o = { matric: words[mi].toUpperCase(), name: nm.join(" ").toUpperCase(), ca: "", test: "", cbt: "", pbt: "", total: "", att: "" };
      if (nums.length >= 4) { o.ca = nums[0]; o.test = nums[1]; o.cbt = nums[2]; o.pbt = nums[3]; if (nums[4]) o.total = nums[4]; hasMany++; }
      else if (nums.length) o.pbt = nums[0];
      rows2.push(o);
    }); });
    if (!rows2.length) return best;
    return { cols: hasMany > rows2.length / 2 ? { ca: 1, test: 1, cbt: 1, pbt: 1, total: 1 } : { ca: -1, test: -1, cbt: -1, pbt: 1, total: -1 }, rows: rows2 };
  }

  /* ===================== Load Saved Work and New result sheet with the three tabs of the PC (offline) ===================== */
  var FONT_ST = 0;
  function sheetsAll() {                                 // every result sheet: from the PC (last update) and the ones on this phone
    var d = S.data || {};
    return Promise.all([all("outbox"), tx("local", "readonly", function (s) { return s.getAll(); })]).then(function (r) {
      var ob = r[0], locs = r[1] || [], by = {};
      (d.saved || []).forEach(function (sv) { var c = courseOfSaved(sv); by[ckey(c)] = { c: c, l: null, sv: sv }; });
      locs.forEach(function (l) { if (l && l.course && l.course.code && l.rows) { var k = ckey(l.course); by[k] = { c: l.course, l: l, sv: (by[k] || {}).sv || savedOf(l.course) }; } });
      var list = Object.keys(by).map(function (k) { var x = by[k]; x.key = k; return x; });
      list.forEach(function (x) {
        x.n = x.l ? x.l.rows.length : (x.sv ? x.sv.n : 0);
        x.at = x.l ? x.l.saved : (x.sv ? (x.sv.updated_at || "").slice(0, 16) : "");
        x.orig = (x.l && x.l.orig && x.l.orig.name) || (x.sv && x.sv.orig) || "";
        x.wait = ob.some(function (o) { return o.key === x.key && o.state !== "sent"; });
        x.status = x.wait ? "In the Outbox" : (x.sv ? ({ APPROVED: x.sv.can_unsend ? "Sent: not opened yet" : x.sv.seen ? "Sent: the HOD opened it" : "Sent", SUBMITTED: x.sv.seen ? "Sent: the HOD opened it" : "Sent: not opened yet", RETURNED: "Returned", DRAFT: "Draft" }[x.sv.status] || x.sv.status) : "On this phone");
        x.locked = !!(x.sv && (x.sv.status === "APPROVED" || x.sv.status === "SUBMITTED"));
      });
      list.sort(function (a, b) { return a.at < b.at ? 1 : -1; });
      return { list: list, ob: ob };
    });
  }
  /* a saved result ready to use: its local copy (made from the PC copy when needed), course and settings */
  function sheetData(x) {
    var d = S.data || {}, l = x.l;
    if (!l) {
      var c = courseOfSaved(x.sv); c.institution = x.sv.institution || d.inst || ""; c.department = x.sv.department || d.dept || "";
      l = newLocal(c); l.course = c; l.cfg = JSON.parse(JSON.stringify(x.sv.cfg || d.cfg || {}));
      l.way = x.sv.orig ? "finished" : (l.mode === "formula" ? "raw" : "all");
    }
    var cfg = l.cfg || {};
    cfg.round_up = d.cfg && d.cfg.round_up !== undefined ? d.cfg.round_up : (cfg.round_up === undefined ? 1 : cfg.round_up);
    cfg.formula_fill = l.way === "finished" ? 0 : 1;
    l.rows.forEach(function (r) { if (!r.mode) r.mode = l.mode; });
    return { l: l, c: l.course, cfg: cfg, key: ckey(l.course) };
  }
  function statsOf(rows, cfg) {
    var n = rows.length, pass = 0, fail = 0, sum = 0, k = 0;
    rows.forEach(function (r) { var o = compute(r, cfg); if (o.total === null) return; k++; sum += o.total; if (o.grade === "F" || o.grade === "No ATT") fail++; else pass++; });
    return { n: n, pass: pass, fail: fail, rate: k ? (100 * pass / k).toFixed(1) : "0.0", avg: k ? (sum / k).toFixed(1) : "0" };
  }
  /* the result sheet as a document (PDF, Word, Excel): o.only = Matric + Total; o.keep(row, computed) picks students */
  function resultSpec(c, rows, cfg, o) {
    o = o || {}; var d = S.data || {}, only = o.only;
    var pick = o.keep ? rows.filter(function (r) { return o.keep(r, compute(r, cfg)); }) : rows;
    var rr = rerunSet(rows, c.session, c.level), main = [], rer = [];
    pick.forEach(function (r) { (rr[nk(r.matric)] ? rer : main).push(r); });
    var mk = function (list) { return list.map(function (r, i) { var x = compute(r, cfg);
      if (only) return [i + 1, r.matric, r.name, x.total === null ? "ABS" : x.total, x.total === null ? "" : x.grade];
      var v = function (y) { return y === null ? "" : y; };
      return [i + 1, r.matric, r.name, v(x.ca), v(x.test), v(x.cbt)].concat(Number(cfg.use_prac) ? [v(x.prac)] : []).concat([v(x.pbt), x.total === null ? "ABS" : x.total, x.total === null ? "" : x.grade]); }); };
    var cols = only ? ["S/N", "MATRIC NO", "NAME", "TOTAL", "GRADE"] : ["S/N", "MATRIC NO", "NAME", "CA (" + cfg.ca_pct + ")", "TEST (" + (Number(cfg.sep_test) ? "" : cfg.test_pct) + ")", "CBT (" + cfg.cbt_pct + ")"].concat(Number(cfg.use_prac) ? ["PRACT (" + cfg.prac_pct + ")"] : []).concat(["PBT", "TOTAL", "GRADE"]);
    var st = statsOf(pick, cfg);
    var blocks = [{ table: { cols: cols, rows: mk(main) } }];
    if (rer.length) blocks.push({ h: "RERUNNERS", table: { cols: cols, rows: mk(rer) } });
    blocks.push({ p: "Students: " + st.n + "    Passed: " + st.pass + "    Failed: " + st.fail + "    Pass rate: " + st.rate + "%" });
    return { name: o.name || (c.code + "_" + c.level + "_" + c.semester + "_" + c.session + (only ? "_Matric_Total" : "") + (o.suffix || "")), land: false,
      title: [(c.institution || d.inst || "").toUpperCase(), c.department || d.dept || "", c.level + (c.programme ? " (" + c.programme + ")" : "") + ", " + String(c.semester || "").toUpperCase() + " SEMESTER " + c.session + " RESULT",
              "COURSE: " + c.code + " " + (c.title || "") + " (" + c.units + " units)", "Lecturer: " + ((S.user && S.user.name) || "")].concat(o.sub ? [o.sub] : []).filter(function (x) { return x; }),
      sign: acct().signature ? { img: acct().signature, label: "Lecturer's signature", name: (S.user && S.user.name) || "" } : null, blocks: blocks, n: pick.length,
      official: officialOf(c, cfg, main, rer, o) };
  }
  /* the official TOPS score sheet, exactly like the PC export: logo + heading, CA (CA, TEST) and Exam (CBT, PBT)
     under two header rows, Total, RERUNNERS at the bottom, Lecturer's and HOD's Sign/Date with the signatures */
  function sc1(v) { return v === null || v === undefined || v === "" ? "" : Number(v).toFixed(1); }
  function whole(v) { return v === null || v === undefined || v === "" ? "" : (Number.isInteger(Number(v)) ? String(Number(v)) : String(Number(v))); }
  function levelLine(c) {
    var out = String(c.level || "").toUpperCase(); if (c.semester) out += " " + String(c.semester).toUpperCase() + " SEMESTER";
    var m = String(c.programme || "").toLowerCase().replace(/-/g, " ");
    if (/part/.test(m)) out += " (PART - TIME)"; else if (/full/.test(m) && out.indexOf("HND") !== 0) out += " (FULL - TIME)";
    return out;
  }
  function dmy(iso) { var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || ""); if (m) return m[3] + "/" + m[2] + "/" + m[1]; var t = new Date(); return ("0" + t.getDate()).slice(-2) + "/" + ("0" + (t.getMonth() + 1)).slice(-2) + "/" + t.getFullYear(); }
  function signFor(c) {                                     // the same rules as the PC (sign_info)
    var d = S.data || {}, sv = savedOf(c), out = { lec: { img: acct().signature || "", date: dmy("") }, hod: { img: "", date: "" } };
    if (sv && /SUBMITTED|APPROVED|RETURNED/.test(sv.status) && sv.sub) out.lec.date = dmy(sv.sub);
    var hs = sv && (d.hod_sign || {})[sv.id];
    if (hs) out.hod = { img: (d.sigs || {})[hs.by] || "", date: dmy(hs.at) };
    else if (isLead() && sv && sv.status !== "DRAFT" && d.hod_any) out.hod = { img: (d.sigs || {})[d.hod_any.by] || "", date: dmy("") };
    return out;
  }
  function officialOf(c, cfg, main, rer, o) {
    var d = S.data || {}, only = !!o.only, grade = !!o.keep;
    var ca = only ? [] : [["CA", "ca"], ["TEST", "test"]].concat(Number(cfg.use_prac) ? [["PRACT", "prac"]] : []), ex = only ? [] : [["CBT", "cbt"], ["PBT", "pbt"]];
    var b = Number(cfg.adj_total || 0), tl = b ? "Total (" + (b > 0 ? "+" : "") + b + ")" : "Total";
    var body = function (list) { return list.map(function (r, i) { var x = compute(r, cfg);
      return [String(i + 1), r.matric, r.name || ""].concat(ca.map(function (k) { return sc1(x[k[1]]); })).concat(ex.map(function (k) { return sc1(x[k[1]]); }))
        .concat([x.no_att ? "No ATT" : (x.total === null ? "" : whole(x.total))]).concat(grade ? [x.no_att ? "No ATT" : (x.total === null ? "ABS" : x.grade)] : []); }); };
    var dept = String(c.department || d.dept || "").replace(/^\s*department\s+of\s+/i, "").trim().toUpperCase();
    return { title: c.institution || d.inst || "", lines: ["DEPARTMENT: " + dept, "PROGRAMME/LEVEL: " + levelLine(c),
        (c.session || "") + " SCORE SHEET FOR COURSE CODE: " + String(c.code || "").toUpperCase(), "COURSE TITLE: " + String(c.title || "").toUpperCase()].concat(o.sub ? [o.sub] : []),
      ca: ca.map(function (k) { return k[0]; }), ex: ex.map(function (k) { return k[0]; }), tail: [tl].concat(grade ? ["Grade"] : []),
      body: body(main), rer: body(rer), sign: signFor(c) };
  }
  /* several results in one file: each course under its own heading */
  function joinSpecs(specs, name, title) {
    var blocks = [];
    specs.forEach(function (sp) { blocks.push({ h: sp.title.slice(2).join("  ·  ") }); sp.blocks.forEach(function (b) { blocks.push(b); }); });
    var all = specs.every(function (sp) { return sp.official; });
    return { name: name, land: false, title: title, sign: specs[0] ? specs[0].sign : null, blocks: blocks, parts: all ? specs : null };
  }
  /* send a result sheet to the PC as a draft (or to the HOD): the newest one replaces any still waiting */
  function queueSheet(l, final) {
    var c = l.course, key = ckey(c);
    var rows = l.rows.map(function (r) { var x = {}; for (var k in r) x[k] = r[k]; x.mode = l.mode; return x; });
    var cf = {}; for (var k in (l.cfg || {})) if (k !== "round_up" && k !== "formula_fill") cf[k] = l.cfg[k];
    return all("outbox").then(function (xs) {
      return Promise.all(xs.filter(function (x) { return x.key === key && x.kind === "sheet" && (x.state === "wait" || x.state === "retry" || x.state === "problem"); })
        .map(function (x) { return del("outbox", x.cid); }));
    }).then(function () {
      return queue("sheet", { session: c.session, semester: c.semester, level: c.level, programme: c.programme || "", code: c.code,
        title: c.title, units: c.units, rows: rows, send: !!final, base: l.base || "", sid: l.sid || "", cfg: cf,
        orig: l.way === "finished" && l.orig && l.orig.b64 && !l.orig_sent ? l.orig : null }, c.code + " " + c.level + (final ? " (send)" : " (draft)"), key);
    });
  }
  function itemOf(x) { var c = x.c; return { sid: (x.l && x.l.sid) || (x.sv && x.sv.id) || "", session: c.session, semester: c.semester, level: c.level, programme: c.programme || "", code: c.code }; }
  /* folders of Load Saved Work: kept on the phone, the same folders as on the PC */
  function foldersNow(ob) {
    return kvGet("folders").then(function (kf) {
      kf = kf || []; var d = S.data || {};
      var pend = ob.some(function (o) { return o.kind === "folder_ops" && o.state !== "sent"; });
      if (pend || !d.folders) return kf;
      var bySid = {}, onPc = {};
      (d.saved || []).forEach(function (sv) { var k = ckey(courseOfSaved(sv)); bySid[sv.id] = k; onPc[k] = 1; });
      var out = d.folders.map(function (f) { return { name: f.name, keys: (f.sids || []).map(function (i) { return bySid[i]; }).filter(function (k) { return k; }) }; });
      kf.forEach(function (f) {
        var t = out.filter(function (g) { return g.name === f.name; })[0], extra = (f.keys || []).filter(function (k) { return !onPc[k]; });
        if (!t) { if (extra.length) out.push({ name: f.name, keys: extra }); } else extra.forEach(function (k) { if (t.keys.indexOf(k) < 0) t.keys.push(k); });
      });
      out.sort(function (a, b) { return a.name < b.name ? -1 : 1; });
      return out;
    });
  }
  function folderOp(fl, op, xs) {                        // change the folders here, and tell the PC
    var keys = (xs || []).map(function (x) { return x.key; }), f = fl.filter(function (g) { return g.name === op.name; })[0];
    if (op.op === "new" && !f) { f = { name: op.name, keys: [] }; fl.push(f); }
    if (op.op === "move") fl.forEach(function (g) { g.keys = g.keys.filter(function (k) { return keys.indexOf(k) < 0; }); });
    if ((op.op === "move" || op.op === "copy" || op.op === "new") && keys.length) {
      if (!f) { f = { name: op.name, keys: [] }; fl.push(f); }
      keys.forEach(function (k) { if (f.keys.indexOf(k) < 0) f.keys.push(k); });
    }
    if (op.op === "out" && f) f.keys = f.keys.filter(function (k) { return keys.indexOf(k) < 0; });
    if (op.op === "rename" && f) f.name = op.to;
    if (op.op === "remove" && f) fl.splice(fl.indexOf(f), 1);
    var ops = [{ op: op.op === "new" ? "new" : op.op, name: op.name, to: op.to || "" }];
    if (op.op === "new" && keys.length) ops.push({ op: "copy", name: op.name });
    ops[ops.length - 1].items = (xs || []).map(itemOf);
    var lab = { new: "New folder ", move: "Move to ", copy: "Copy to ", out: "Out of ", rename: "Rename folder ", remove: "Remove folder " }[op.op] + op.name;
    return kvSet("folders", fl).then(function () { return queue("folder_ops", { ops: ops }, lab); });
  }
  var GRADES = ["A", "AB", "B", "BC", "C", "CD", "D", "E", "F", "ABS", "No ATT"];
  SCREENS.results = function () {
    var d = S.data || {}, a = S.arg || {}, q = (a.q || "").toLowerCase(), f = a.f || "", sel = a.sel || {};
    kvGet("font_st").then(function (fs) { FONT_ST = fs || 0; return sheetsAll(); }).then(function (res) {
      return foldersNow(res.ob).then(function (fl) { res.fl = fl; return res; });
    }).then(function (res) {
      var list = res.list, fl = res.fl, cs = d.courses || [], sessions = [], lead = isLead(), v = d.views || {};
      var byKey = {}; list.forEach(function (x) { byKey[x.key] = x; });
      fl.forEach(function (g) { g.keys = g.keys.filter(function (k) { return byKey[k]; }); });
      list.forEach(function (x) { if (x.c.session && sessions.indexOf(x.c.session) < 0) sessions.push(x.c.session); });
      sessions.sort().reverse();
      var inFolder = {}; fl.forEach(function (g) { g.keys.forEach(function (k) { inFolder[k] = 1; }); });
      var fName = f.indexOf("fo:") === 0 ? f.slice(3) : "", fObj = fl.filter(function (g) { return g.name === fName; })[0];
      var shown = list.filter(function (x) {
        var t = (x.c.code + " " + (x.c.title || "") + " " + x.c.level + " " + x.c.session + " " + (x.c.programme || "")).toLowerCase();
        if (q && t.indexOf(q) < 0) return false;
        if (!f) return true;
        if (f === "__orig") return !!x.orig;
        if (fName) return !!fObj && fObj.keys.indexOf(x.key) >= 0;
        return x.c.session === f;
      });
      var groups = [];
      if (fName) groups.push(["🗂 " + fName, shown]);
      else {
        fl.forEach(function (g) { var gx = shown.filter(function (x) { return g.keys.indexOf(x.key) >= 0; }); if (gx.length) groups.push(["🗂 " + g.name, gx, 1]); });
        var og = shown.filter(function (x) { return x.orig && !inFolder[x.key]; }); if (og.length && f !== "__orig") groups.push(["📁 Results uploaded by lecturer", og]);
        if (f === "__orig") groups.push(["📁 Results uploaded by lecturer", shown]);
        else sessions.forEach(function (s_) {
          var g = shown.filter(function (x) { return x.c.session === s_ && !x.orig && !inFolder[x.key]; });
          if (g.length) groups.push(["📅 " + s_ + " SESSION", g]);
        });
      }
      Object.keys(sel).forEach(function (k) { if (!byKey[k]) delete sel[k]; });
      function chosen() { return Object.keys(sel).filter(function (k) { return sel[k]; }).map(function (k) { return byKey[k]; }); }
      function need() { var xs = chosen(); if (!xs.length) { toast("Tick one or more saved results first."); return null; } return xs; }
      function radio(n) { var e = APP.querySelector('input[name="' + n + '"]:checked'); return e ? e.value : ""; }
      function oneFile() { return radio("lw-comb") === "one"; }
      var me = (S.user && S.user.name) || "";
      function specsOf(xs, o, joinName) {
        var sp = xs.map(function (x) { var sd = sheetData(x); return resultSpec(sd.c, sd.l.rows, sd.cfg, o ? o(sd) : {}); });
        if (joinName && oneFile() && sp.length > 1) return joinSpecs(sp, joinName, ["RESULTS", me, sp.length + " course(s)"]);
        return sp;
      }
      var allMine = { name: "All_my_results", land: true, title: ["ALL MY RESULTS", me],
        blocks: [{ table: { cols: ["S/N", "Course", "Title", "Level", "Semester", "Full / Part", "Session", "Students", "Status", "Saved at"],
          rows: list.map(function (x, i) { return [i + 1, x.c.code, x.c.title || "", x.c.level, x.c.semester, x.c.programme || "", x.c.session, x.n, x.status, x.at]; }) } }] };
      var foldOpts = fl.map(function (g) { return '<option value="' + esc(g.name) + '">' + esc(g.name) + " (" + g.keys.length + ")</option>"; }).join("");
      var radios = function (n, opts) { return '<div class="row lw-radio">' + opts.map(function (o, i) { return '<label class="chk"><input type="radio" name="' + n + '" value="' + o[0] + '"' + (i ? "" : " checked") + "> " + o[1] + "</label>"; }).join("") + "</div>"; };
      var html = '<div class="lsw-head"><h1>📂 Load Saved Work</h1><p class="small muted">Tap a save to open it in Tab 3. Tick one or several, then use the buttons. Everything here works with no connection.</p></div>' +
        '<div class="card"><div class="row"><input id="lw-q" placeholder="🔎 Search saves: name, code, level or session" value="' + esc(a.q || "") + '" style="flex:1;min-width:10rem">' +
        '<button class="btn small ghost" id="lw-am">A−</button><button class="btn small ghost" id="lw-ap">A+</button></div>' +
        (v.collation || v.exams ? '<div class="row" style="margin-top:.5rem">' + (v.collation ? '<button class="btn small ghost" id="lw-rc">📁 📥 Results collation</button>' : "") + (v.exams ? '<button class="btn small ghost" id="lw-ec">📁 📝 Exam collation</button>' : "") + "</div>" : "") +
        '<div style="margin-top:.5rem">' + expBar("lw-all", function () { return allMine; }, "🧾 All my results (" + list.length + ")") + "</div>" +
        '<div class="row" style="margin-top:.5rem"><select id="lw-f" style="flex:1;min-width:9rem"><option value="">📁 Every folder &amp; session</option>' + (fl.some(function (g) { return g.name === "Results uploaded by lecturer"; }) ? "" : '<option value="__orig"' + (f === "__orig" ? " selected" : "") + '>Results uploaded by lecturer</option>') +
        fl.map(function (g) { return '<option value="fo:' + esc(g.name) + '"' + (fName === g.name ? " selected" : "") + ">🗂 " + esc(g.name) + "</option>"; }).join("") +
        sessions.map(function (s_) { return '<option' + (f === s_ ? " selected" : "") + ">" + esc(s_) + "</option>"; }).join("") + '</select><button class="btn small gold" id="r-new">＋ New result sheet</button></div>' +
        (fName ? '<div class="row" style="margin-top:.4rem"><button class="btn small ghost" id="lw-out">Take selected out of this folder</button></div>' : "") + "</div>";
      if (cs.length) {
        html += '<h2>⭐ This semester (your allocated courses)</h2>' + cs.map(function (c, i) {
          var x = byKey[ckey(c)];
          return '<div class="card row lw-row" style="justify-content:space-between"><div><b>' + esc(c.code) + "</b> " + esc(c.title) + '<br><span class="small muted">' + esc(c.level) + " · " + esc(c.semester) + " " + esc(c.session) + (c.practical ? " · practical" : "") + "</span></div>" +
            '<div style="text-align:right">' + (x ? '<span class="pill' + (/^Sent|Approved/.test(x.status) ? " ok" : x.wait ? " wait" : "") + '">' + esc(x.status) + "</span><br>" : '<span class="pill">Not started</span><br>') +
            '<button class="btn small" data-al="' + i + '" style="margin-top:.3rem">' + (x ? "Open" : "Start") + "</button></div></div>"; }).join("");
      }
      html += '<div class="row" style="justify-content:space-between;margin:.6rem 0 .2rem"><label class="chk small"><input type="checkbox" id="lw-allsel"> Tick all shown (' + shown.length + ")</label></div>";
      html += '<div id="lw-list" style="font-size:' + (100 + FONT_ST * 8) + '%">' + (groups.length ? groups.map(function (g) {
        return '<div class="lw-group' + (g[2] ? " fold" : "") + '"><span>' + esc(g[0]) + '</span><span class="pill">' + g[1].length + " result(s)</span></div>" + g[1].map(function (x) {
          var st = x.status, cls = /^Sent|Approved/.test(st) ? "ok" : st === "Returned" ? "bad" : st === "In the Outbox" ? "wait" : st === "Draft" ? "blue" : "";
          return '<div class="card lw-row' + (sel[x.key] ? " on" : "") + '" data-row="' + esc(x.key) + '"><label class="lw-tick"><input type="checkbox" data-sel="' + esc(x.key) + '"' + (sel[x.key] ? " checked" : "") + "></label>" +
            '<div class="lw-main" data-op="' + esc(x.key) + '"><b>' + esc(x.c.code) + "</b> " + esc(x.c.title || "") +
            '<div class="small muted">' + esc(x.c.level) + " · " + esc(x.c.semester) + " semester · " + esc(x.c.programme || "Full / Part not stated") + (x.orig ? ' · <span class="pill blue">📎 ' + esc(x.orig.split(".").pop().toUpperCase()) + "</span>" : "") + "</div>" +
            '<div class="small"><b>' + x.n + "</b> students · " + esc(x.c.session) + ' · <span class="pill ' + cls + '">' + esc(st) + '</span> · <span class="muted">' + esc(x.at) + "</span></div>" +
            '<div class="us-slot" data-uk="' + esc(x.key) + '"></div></div></div>';
        }).join("");
      }).join("") : '<div class="card muted small">No saved result yet. Press ＋ New result sheet.</div>') + "</div>";

      /* ---- the command cards: the same as the PC, always open ---- */
      html += '<div class="cmd-grid">' +
        '<div class="card cmd"><h3>📤 Export</h3><p class="small muted">Score sheets in the official TOPS layout</p>' +
          radios("lw-comb", [["sep", "Separate files"], ["one", "One combined file"]]) +
          expBar("lw-xs", function () { var xs = need(); return xs && specsOf(xs, null, "Selected_results"); }, "Selected") +
          expBar("lw-xa", function () { return shown.length ? specsOf(shown, null, "All_results") : (toast("No result in this list."), null); }, "All in this list") + "</div>" +
        '<div class="card cmd"><h3>📋 Matric &amp; Total</h3><p class="small muted">Portal file per course, e.g. CEC 301</p>' +
          expBar("lw-ms", function () { var xs = need(); return xs && specsOf(xs, function (sd) { return { only: true, name: sd.c.code }; }); }, "Selected results") +
          '<div class="row" style="margin:.3rem 0"><select id="lw-mf" style="flex:1"><option value="">Pick a folder…</option>' + foldOpts + "</select></div>" +
          expBar("lw-mfx", function () { var n = $("lw-mf").value, g = fl.filter(function (y) { return y.name === n; })[0]; if (!g) { toast("Pick a folder first."); return null; } return specsOf(g.keys.map(function (k) { return byKey[k]; }), function (sd) { return { only: true, name: sd.c.code }; }); }, "📁 Folder") +
          expBar("lw-ma", function () { return specsOf(shown, function (sd) { return { only: true, name: sd.c.code }; }); }, "ALL results in this list") + "</div>" +
        '<div class="card cmd"><h3>🎯 Export by grade / matric</h3><p class="small muted">Pick one or more grades, or type matric numbers: the sheet shows the Grade</p>' +
          '<div class="row lw-radio"><label class="chk"><input type="checkbox" id="lw-gall" checked> All</label>' + GRADES.map(function (g) { return '<label class="chk"><input type="checkbox" class="lw-g" value="' + g + '"> ' + g + "</label>"; }).join("") + "</div>" +
          '<textarea id="lw-gm" rows="2" placeholder="Matric numbers (optional): one per line or separated by commas"></textarea>' +
          radios("lw-gs", [["ticked", "Selected courses"], ["all", "All in list"]]) +
          expBar("lw-gx", function () {
            var gs = $("lw-gall").checked ? [] : [].slice.call(APP.querySelectorAll(".lw-g:checked")).map(function (e) { return e.value; });
            var ms = $("lw-gm").value.toUpperCase().split(/[\s,;]+/).map(nk).filter(function (m) { return m; });
            if (!gs.length && !ms.length && !$("lw-gall").checked) { toast("Pick a grade or type a matric number."); return null; }
            var xs = radio("lw-gs") === "all" ? shown : need(); if (!xs) return null;
            var sub = (gs.length ? "Grade: " + gs.join(", ") : "") + (ms.length ? (gs.length ? "   " : "") + "Matric: " + ms.length + " number(s)" : "");
            var keep = function (r, o) { var g = o.total === null ? "ABS" : o.grade; return (!gs.length || gs.indexOf(g) >= 0) && (!ms.length || ms.indexOf(nk(r.matric)) >= 0); };
            var sp = specsOf(xs, function () { return { keep: keep, sub: sub, suffix: "_filtered" }; }).filter(function (s2) { return s2.n; });
            if (!sp.length) { toast("No student matches in the chosen results."); return null; }
            return oneFile() && sp.length > 1 ? joinSpecs(sp, "Results_by_grade", ["RESULTS BY GRADE / MATRIC", me, sub]) : sp;
          }) + "</div>" +
        '<div class="card cmd"><h3>🚫 Students absent from the examination</h3><p class="small muted">No PBT (ABS): course by course, selected courses or all</p>' +
          radios("lw-ns", [["ticked", "Selected courses"], ["all", "All in list"]]) +
          radios("lw-nl", [["course", "A file per course"], ["one", "One file, a page per course"], ["list", "One list of all courses"]]) +
          expBar("lw-nx", function () {
            var xs = radio("lw-ns") === "all" ? shown : need(); if (!xs) return null;
            var lay = radio("lw-nl"), per = [];
            xs.forEach(function (x) {
              var sd = sheetData(x), ab = sd.l.rows.filter(function (r) { return compute(r, sd.cfg).total === null; });
              if (ab.length) per.push({ c: sd.c, ab: ab });
            });
            if (!per.length) { toast("Nobody is absent in the chosen results."); return null; }
            var one = function (p) { return { name: "Absent_" + p.c.code + "_" + p.c.level, land: false,
              title: ["STUDENTS ABSENT FROM THE EXAMINATION", p.c.code + " " + (p.c.title || "") + ", " + p.c.level + (p.c.programme ? " (" + p.c.programme + ")" : "") + ", " + p.c.semester + " semester " + p.c.session],
              blocks: [{ p: p.ab.length + " student(s) have no PBT (ABS). Lecturer to reach for a complaint: " + me + "." }, { table: { cols: ["S/N", "MATRIC NO", "NAME"], rows: p.ab.map(function (r, i) { return [i + 1, r.matric, r.name]; }) } }] }; };
            if (lay === "course") return per.map(one);
            if (lay === "one") return joinSpecs(per.map(one), "Students_absent", ["STUDENTS ABSENT FROM THE EXAMINATION", per.length + " course(s)"]);
            var rows = [], n = 0; per.forEach(function (p) { p.ab.forEach(function (r) { rows.push([++n, p.c.code, p.c.level, r.matric, r.name, me]); }); });
            return { name: "Students_absent_list", land: true, title: ["STUDENTS ABSENT FROM THE EXAMINATION", per.length + " course(s), " + n + " student(s)"],
              blocks: [{ table: { cols: ["S/N", "COURSE", "LEVEL", "MATRIC NO", "NAME", "LECTURER"], rows: rows } }] };
          }) + "</div>" +
        '<div class="card cmd"><h3>🗂 Folders</h3><p class="small muted">Group results your own way. The PC gets the same folders.</p>' +
          '<div class="row"><select id="lw-ft" style="flex:1"><option value="">Choose a folder…</option>' + fl.map(function (g) { return '<option value="' + esc(g.name) + '"' + (fName === g.name ? " selected" : "") + ">" + esc(g.name) + " (" + g.keys.length + ")</option>"; }).join("") + "</select>" +
          '<button class="btn small" id="lw-fn" style="background:#6d3fc0">＋ New</button></div>' +
          '<div class="tile-row"><button class="btn small ghost" id="lw-fmv">📁 Move here</button><button class="btn small ghost" id="lw-fcp">📑 Copy here</button><button class="btn small ghost" id="lw-frn">✏ Rename</button><button class="btn small red" id="lw-frm">✕ Remove</button></div>' +
          radios("lw-fc", [["sep", "Separate files"], ["one", "One combined file"]]) +
          expBar("lw-fx", function () { var n = $("lw-ft").value, g = fl.filter(function (y) { return y.name === n; })[0]; if (!g) { toast("Pick the folder to export."); return null; } if (!g.keys.length) { toast("That folder is empty."); return null; }
            var sp = g.keys.map(function (k) { var sd = sheetData(byKey[k]); return resultSpec(sd.c, sd.l.rows, sd.cfg, {}); });
            return radio("lw-fc") === "one" && sp.length > 1 ? joinSpecs(sp, safeName(n), ["FOLDER: " + n.toUpperCase(), me, sp.length + " course(s)"]) : sp; }, "Export folder") + "</div>" +
        '<div class="card cmd"><h3>🛠 Tools</h3><p class="small muted">Correct and check saved results</p><div class="tool-list">' +
          '<button class="btn ghost" id="lw-tadj">⚖ Adjust Saved Marks <small>add marks to chosen students</small></button>' +
          '<button class="btn ghost" id="lw-tnm">✏ Edit Matric / Name <small>fix a name everywhere</small></button>' +
          '<button class="btn ghost" id="lw-treg">👥 Student Register <small>names by level &amp; session</small></button>' +
          (lead ? '<button class="btn ghost" id="lw-tsfr">📊 Success Failure Rate <small>accreditation &amp; All Grade</small></button>' : "") + "</div></div>" +
        '<div class="card cmd"><h3>📥 Collate lecturer results</h3><p class="small muted">Bring in many score sheets at once: Word, Excel or PDF. Each one becomes a saved result here (and on the PC as a draft).</p>' +
          '<label class="f">Pick files (select many)</label><input type="file" id="lw-cf" multiple accept=".docx,.xlsx,.xls,.csv,.pdf">' +
          '<label class="f">…or pick a whole folder</label><input type="file" id="lw-cd" webkitdirectory multiple>' +
          '<div class="g2"><div><label class="f">Session</label><input id="lw-cs" placeholder="from the file"></div><div><label class="f">Semester</label><select id="lw-csem"><option value="">from the file</option><option>First</option><option>Second</option></select></div>' +
          '<div><label class="f">Level</label><select id="lw-clv"><option value="">from the file</option>' + LEVELS.map(function (x) { return "<option>" + x + "</option>"; }).join("") + '</select></div><div><label class="f">Mode</label><select id="lw-cpg"><option value="">from the file</option><option>Full Time</option><option>Part Time</option></select></div></div>' +
          '<label class="f">Put them in a folder (optional)</label><input id="lw-cfo" placeholder="e.g. 2025/2026 First semester">' +
          '<div class="row" style="margin-top:.5rem"><button class="btn small" id="lw-cgo">📥 Collate</button></div><div id="lw-cmsg" class="small"></div></div>' +
        (lead ? '<div class="card cmd"><h3>✅ Approve all in a folder</h3><p class="small muted">Choose any folder: every result in it is approved and signed at once (on the PC, as soon as the phone reaches it).</p>' +
          '<div class="row"><select id="lw-apf" style="flex:1"><option value="">Choose the folder…</option>' + (d.afolders || []).map(function (g) { return '<option value="' + g.id + '">' + esc(g.name) + " · " + esc(g.owner || "") + " (" + g.waiting + " waiting of " + g.n + ")</option>"; }).join("") + '</select><button class="btn small gold" id="lw-apgo">✅ Approve all</button></div>' +
          ((d.afolders || []).length ? "" : '<p class="small muted">No folder on the PC yet (as at the last update).</p>') + "</div>" : "") +
        "</div><div style=\"height:9rem\"></div>";

      /* ---- the bar at the bottom for the ticked results ---- */
      html += '<div class="sticky-act lw-bar"><span class="small lw-n" id="lw-n"></span>' +
        '<button class="btn small" id="lw-open">📂 Open in Tab 3</button>' +
        '<button class="btn small ghost" data-xf="pdf" data-xi="lw-bar">PDF</button><button class="btn small ghost" data-xf="docx" data-xi="lw-bar">Word</button><button class="btn small ghost" data-xf="xlsx" data-xi="lw-bar">Excel</button><button class="btn small wa" data-xf="all" data-xi="lw-bar">📲 All three</button>' +
        '<button class="btn small ghost" data-xf="all" data-xi="lw-barm">📋 Matric &amp; Total</button>' +
        '<select id="lw-mv" class="btn small ghost"><option value="">🗂 Move to folder…</option>' + foldOpts + '<option value="__new">＋ New folder…</option></select>' +
        '<button class="btn small red" id="lw-del">🗑 Delete</button><button class="btn small ghost" id="lw-clr" title="Clear the ticks">✕</button></div>';
      EXP["lw-bar"] = function () { var xs = need(); return xs && specsOf(xs, null, "Selected_results"); };
      EXP["lw-barm"] = function () { var xs = need(); return xs && specsOf(xs, function (sd) { return { only: true, name: sd.c.code }; }); };
      APP.innerHTML = html;

      function count() {
        var n = chosen().length;
        $("lw-n").innerHTML = "<b>" + n + "</b> selected · " + list.length + " saved";
        $("lw-open").disabled = n !== 1; $("lw-del").disabled = !n;
      }
      count();
      Promise.all([].map.call(APP.querySelectorAll("#lw-list .us-slot"), function (el) { var x = byKey[el.getAttribute("data-uk")];
        return unsendHtml("sheet", x.key, x.sv).then(function (h) { el.innerHTML = h; }); })).then(function () { bindUnsend(function () { go("results", { q: $("lw-q").value, f: $("lw-f").value }); }); });
      function re(extra) { var o = { q: $("lw-q").value, f: $("lw-f").value, sel: sel }; for (var k in extra) o[k] = extra[k]; go("results", o); }
      var t; $("lw-q").oninput = function () { var v2 = this.value; clearTimeout(t); t = setTimeout(function () { re(); var i = $("lw-q"); i.focus(); i.setSelectionRange(v2.length, v2.length); }, 350); };
      $("lw-f").onchange = function () { var v3 = this.value; re(); if (v3.indexOf("fo:") === 0) { var ft = $("lw-ft"); if (ft) ft.value = v3.slice(3); } };
      $("lw-am").onclick = function () { FONT_ST = Math.max(-2, FONT_ST - 1); kvSet("font_st", FONT_ST); $("lw-list").style.fontSize = (100 + FONT_ST * 8) + "%"; };
      $("lw-ap").onclick = function () { FONT_ST = Math.min(4, FONT_ST + 1); kvSet("font_st", FONT_ST); $("lw-list").style.fontSize = (100 + FONT_ST * 8) + "%"; };
      $("r-new").onclick = function () { go("sheet", { fresh: true }); };
      var rc = $("lw-rc"); if (rc) rc.onclick = function () { go("report", { k: "collation", i: 0 }); };
      var ec = $("lw-ec"); if (ec) ec.onclick = function () { go("report", { k: "exams", i: 0 }); };
      APP.querySelectorAll("[data-al]").forEach(function (b) { b.onclick = function () {
        var c = JSON.parse(JSON.stringify(cs[+b.getAttribute("data-al")])), x = byKey[ckey(c)];
        if (x) return openSave(x);
        c.institution = d.inst || ""; c.department = d.dept || ""; go("sheet", { c: c, tab: 1 }); }; });
      APP.querySelectorAll("[data-sel]").forEach(function (b) { b.onchange = function () {
        var k = b.getAttribute("data-sel"); sel[k] = b.checked;
        APP.querySelectorAll('[data-sel="' + CSS.escape(k) + '"]').forEach(function (e) { e.checked = b.checked; e.closest(".lw-row").classList.toggle("on", b.checked); });
        count(); }; });
      $("lw-allsel").onchange = function () { var on = this.checked; shown.forEach(function (x) { sel[x.key] = on; });
        APP.querySelectorAll("[data-sel]").forEach(function (e) { e.checked = on; e.closest(".lw-row").classList.toggle("on", on); }); count(); };
      $("lw-clr").onclick = function () { sel = {}; APP.querySelectorAll("[data-sel]").forEach(function (e) { e.checked = false; e.closest(".lw-row").classList.remove("on"); }); $("lw-allsel").checked = false; count(); };
      $("lw-gall").onchange = function () { if (this.checked) APP.querySelectorAll(".lw-g").forEach(function (e) { e.checked = false; }); };
      APP.querySelectorAll(".lw-g").forEach(function (e) { e.onchange = function () { if (e.checked) $("lw-gall").checked = false; }; });
      APP.querySelectorAll("[data-op]").forEach(function (b) { b.onclick = function () { openSave(byKey[b.getAttribute("data-op")]); }; });
      $("lw-open").onclick = function () { var xs = chosen(); if (xs[0]) openSave(xs[0]); };
      $("lw-del").onclick = function () {
        var xs = chosen(); if (!xs.length) return;
        if (!confirm("Delete " + xs.length + " result sheet(s)?\n\nOn this phone they are removed now. A draft on the PC is deleted there too when the phone reaches it; a result already sent is not deleted on the PC.")) return;
        Promise.all(xs.map(function (x) {
          var sid = (x.l && x.l.sid) || (x.sv && x.sv.id) || "";
          return del("local", x.key).then(function () {
            if (S.data && x.sv) { S.data.saved = (S.data.saved || []).filter(function (s_) { return s_.id !== x.sv.id; }); }
            return sid ? queue("sheet_del", { sid: sid }, x.c.code + " " + x.c.level + " (delete)") : null;
          });
        })).then(function () { if (S.data) kvSet("data", S.data); toast("🗑 " + xs.length + " deleted on this phone."); go("results", { q: $("lw-q").value, f: $("lw-f").value }); });
      };
      /* folders */
      function askName(msg, old) { var n = window.prompt(msg, old || ""); n = n === null ? "" : n.replace(/\s+/g, " ").trim().slice(0, 80); return n; }
      function after(msg) { toast(msg); re(); }
      $("lw-mv").onchange = function () {
        var n = this.value; this.value = ""; if (!n) return; var xs = need(); if (!xs) return;
        if (n === "__new") { n = askName("Name of the new folder (the selected results go into it):"); if (!n) return; if (fl.some(function (g) { return g.name === n; })) { toast("You already have a folder called " + n + "."); return; }
          return folderOp(fl, { op: "new", name: n }, xs).then(function () { after("🗂 " + n + " made with " + xs.length + " result(s)."); }); }
        folderOp(fl, { op: "move", name: n }, xs).then(function () { after("Moved " + xs.length + " result(s) to " + n + "."); });
      };
      $("lw-fn").onclick = function () { var n = askName("Name of the new folder (selected results go into it):"); if (!n) return;
        if (fl.some(function (g) { return g.name === n; })) { toast("You already have a folder called " + n + "."); return; }
        folderOp(fl, { op: "new", name: n }, chosen()).then(function () { after("🗂 Folder " + n + " made."); }); };
      function target() { var n = $("lw-ft").value; if (!n) toast("Choose a folder first."); return n; }
      $("lw-fmv").onclick = function () { var n = target(); if (!n) return; var xs = need(); if (!xs) return; folderOp(fl, { op: "move", name: n }, xs).then(function () { after("Moved " + xs.length + " result(s) to " + n + "."); }); };
      $("lw-fcp").onclick = function () { var n = target(); if (!n) return; var xs = need(); if (!xs) return; folderOp(fl, { op: "copy", name: n }, xs).then(function () { after("Copied " + xs.length + " result(s) to " + n + "."); }); };
      $("lw-frn").onclick = function () { var n = target(); if (!n) return; var to = askName("New name for the folder " + n + ":", n); if (!to || to === n) return;
        if (fl.some(function (g) { return g.name === to; })) { toast("You already have a folder called " + to + "."); return; }
        folderOp(fl, { op: "rename", name: n, to: to }).then(function () { after("Folder renamed to " + to + "."); re({ f: fName === n ? "fo:" + to : $("lw-f").value }); }); };
      $("lw-frm").onclick = function () { var n = target(); if (!n) return; if (!confirm("Remove the folder " + n + "? The results inside stay saved.")) return;
        folderOp(fl, { op: "remove", name: n }).then(function () { toast("Folder removed. The results stay saved."); re({ f: fName === n ? "" : $("lw-f").value }); }); };
      var out = $("lw-out"); if (out) out.onclick = function () { var xs = need(); if (!xs) return; folderOp(fl, { op: "out", name: fName }, xs).then(function () { after("Taken out of " + fName + " (still saved)."); }); };
      /* tools */
      $("lw-tadj").onclick = function () { go("adjsaved", { m: chosen().length ? "" : "" }); };
      $("lw-tnm").onclick = function () { go("editnames"); };
      $("lw-treg").onclick = function () { go("register"); };
      var sf = $("lw-tsfr"); if (sf) sf.onclick = function () { go("sfr"); };
      /* collate */
      $("lw-cgo").onclick = function () {
        var files = [].slice.call($("lw-cf").files || []).concat([].slice.call($("lw-cd").files || []))
          .filter(function (x) { return /\.(docx|xlsx|xlsm|xls|csv|pdf)$/i.test(x.name) && !/(^|[\\/])~\$/.test(x.name); });
        if (!files.length) { toast("Choose the lecturers' result files (you can select many at once)."); return; }
        var dflt = { session: $("lw-cs").value.trim(), semester: $("lw-csem").value, level: $("lw-clv").value, programme: $("lw-cpg").value };
        var fo = $("lw-cfo").value.replace(/\s+/g, " ").trim().slice(0, 80), msg = $("lw-cmsg"), filed = [], skipped = [], made = [];
        this.disabled = true;
        kvGet("mycfg").then(function (mycfg) {
          return files.reduce(function (pr, file, fi) { return pr.then(function () {
            msg.textContent = "Reading " + (fi + 1) + " of " + files.length + ": " + file.name + "…";
            return tablesOfFile(file).then(function (tbs) {
              var got = scoresOf(tbs); if (!got || !got.rows.length) { skipped.push(file.name + " (no Matric No. column)"); return; }
              var h = headingOf(tbs.text || "", got.rows, tbs.lines, file.name), c = {};
              ["session", "semester", "level", "programme"].forEach(function (k) { c[k] = h[k] || dflt[k] || ""; });
              c.code = h.code || ""; if (!c.code) { var mm = /([A-Z]{3})\s*_?(\d{3})/.exec(file.name.toUpperCase()); c.code = mm ? mm[1] + " " + mm[2] : ""; }
              var miss = ["code", "session", "semester", "level"].filter(function (k) { return !c[k]; });
              if (miss.length) { skipped.push(file.name + " (could not tell the " + miss.join(", ").replace("code", "course code") + ": fill the boxes and collate it again)"); return; }
              var cu = (d.curriculum || []).filter(function (r) { return nk(r.code) === nk(c.code); })[0];
              c.title = h.title || (cu && cu.title) || ""; c.units = h.units || (cu && cu.cu) || 2;
              c.institution = h.institution || d.inst || ""; c.department = h.department || d.dept || "";
              var k = ckey(c), old = byKey[k];
              if (old && old.locked) { skipped.push(file.name + " (" + c.code + " is already sent; not replaced)"); return; }
              return fileB64(file).then(function (b64) {
                var typed = got.rows.some(function (x) { return x.ca !== "" || x.test !== "" || x.cbt !== ""; }), md = typed ? "direct" : "formula";
                var rows = got.rows.map(function (x) { var r = blankRow(x.matric, x.name, md);
                  if (md === "formula") { r.pbt_raw = x.pbt !== "" ? x.pbt : (x.total !== "" ? x.total : ""); return r; }
                  ["ca", "test", "cbt", "pbt"].forEach(function (q2) { r[q2] = x[q2]; }); if (x.total !== "") r.total_given = x.total; return r; });
                var cfg = JSON.parse(JSON.stringify(mycfg || d.cfg || {}));
                if (rows.some(function (r) { return Number(r.total_given) > 85; })) cfg.total_cap = 100;
                var sv = old && old.sv;
                var l = { course: c, rows: rows, mode: md, way: typed ? "finished" : "raw", cfg: cfg, orig: { name: file.name, b64: b64, mime: file.type || "" },
                  base: sv ? sv.updated_at : "", sid: sv ? sv.id : "", saved: nowStr() };
                return put("local", l, k).then(function () { return queueSheet(l, false); }).then(function () {
                  filed.push(c.code + " (" + rows.length + ")"); made.push({ key: k, c: c, l: l, sv: sv }); });
              });
            }).catch(function (e) { skipped.push(file.name + " (" + (e && e.message ? e.message : e) + ")"); });
          }); }, Promise.resolve());
        }).then(function () {
          return fo && made.length ? folderOp(fl, { op: fl.some(function (g) { return g.name === fo; }) ? "copy" : "new", name: fo }, made) : null;
        }).then(function () {
          var t2 = (filed.length ? "✅ Collated " + filed.length + " result(s)" + (fo ? " into folder " + fo : "") + ": " + filed.join(", ") + "." : "") + (skipped.length ? " Skipped: " + skipped.join(" · ") : "");
          alert(t2 || "Nothing was collated.");
          go("results", { f: fo && made.length ? "fo:" + fo : "" });
        });
      };
      var ap = $("lw-apgo"); if (ap) ap.onclick = function () {
        var sl = $("lw-apf"), fid = sl.value; if (!fid) { toast("Choose the folder to approve."); return; }
        if (!hasSig()) { go("account", { sign: true, back: { r: "results", a: {} } }); toast("Save your signature first: approving signs every result."); return; }
        var nm = sl.options[sl.selectedIndex].text;
        if (!confirm("Approve and sign every result in " + nm + "?\n\nIt is done on the PC as soon as the phone reaches it.")) return;
        queue("approve_folder", { fid: +fid }, "Approve all in " + nm.split(" · ")[0]).then(function () { toast("✅ In the Outbox: approved on the PC when the phone reaches it.", 5000); });
      };
    });
  };
  function openSave(x) {
    if (x.c.course_type === "PROJECT") { toast("A project result (Supervisor, Panel, Examiner) is opened in the full app on the PC.", 5000); return; }
    var c = x.l ? x.l.course : x.c;
    go("sheet", { c: c, tab: 3 });
  }

  /* ---- Tools: Adjust Saved Marks (chosen students, across every saved result) ---- */
  SCREENS.adjsaved = function () {
    var a = S.arg || {}, ms = String(a.m || "").toUpperCase().split(/[\s,;]+/).map(nk).filter(function (m) { return m; });
    sheetsAll().then(function (res) {
      var hits = [];
      if (ms.length) res.list.forEach(function (x) {
        if (x.c.course_type === "PROJECT") return;
        var sd = sheetData(x);
        sd.l.rows.forEach(function (r, i) { if (ms.indexOf(nk(r.matric)) >= 0) hits.push({ x: x, sd: sd, r: r, i: i, o: compute(r, sd.cfg) }); });
      });
      var found = {}; hits.forEach(function (h) { found[nk(h.r.matric)] = 1; });
      var miss = ms.filter(function (m) { return !found[m]; });
      var v = function (y) { return y === null ? "" : y; };
      APP.innerHTML = '<h1>⚖ Adjust Saved Marks</h1><p class="small muted">Change CA, TEST or CBT of chosen students straight inside their saved results, course by course, without opening each result. Totals and grades work themselves out; course limits still apply.</p>' +
        '<div class="card"><label class="f">Matric numbers</label><textarea id="as-m" rows="3" placeholder="One per line, or separated by commas">' + esc(ms.join("\n")) + '</textarea><div class="row" style="margin-top:.5rem"><button class="btn small" id="as-find">🔎 Find</button><button class="btn small ghost" id="as-clr">Clear</button><button class="btn small ghost" id="as-back">← Load Saved Work</button></div></div>' +
        (miss.length ? '<div class="card small" style="color:var(--red)">Not found in your saved results: ' + esc(miss.join(", ")) + "</div>" : "") +
        (hits.length ? '<div class="card" style="overflow-x:auto"><table class="rt"><tr><th>Matric</th><th>Name</th><th>Course</th><th>CA</th><th>TEST</th><th>CBT</th><th>Total</th><th>Grade</th></tr>' + hits.map(function (h, j) {
          var lk = h.x.locked, lim = function (k) { var m = Number(h.sd.cfg[k + "_max"] || 0); return m ? ' placeholder="≤' + m + '"' : ""; };
          var box = function (k) { return '<input inputmode="decimal" data-j="' + j + '" data-k="' + k + '" value="' + esc(v(h.o[k])) + '"' + lim(k) + (lk ? " disabled" : "") + ">"; };
          return "<tr><td>" + esc(h.r.matric) + '</td><td style="text-align:left">' + esc(h.r.name || "") + "</td><td>" + esc(h.x.c.code) + '<br><span class="small muted">' + esc(h.x.c.level + " " + h.x.c.session) + "</span>" + (lk ? '<br><span class="pill ok">Sent: locked</span>' : "") + "</td><td>" + box("ca") + "</td><td>" + box("test") + "</td><td>" + box("cbt") + "</td><td><b>" + v(h.o.total) + "</b></td><td>" + esc(h.o.total === null ? "ABS" : h.o.grade) + "</td></tr>";
        }).join("") + '</table><div class="row" style="margin-top:.6rem"><button class="btn gold" id="as-save">💾 Save changes</button></div><p class="small muted">Saved on this phone at once, and each changed result goes to the PC as a draft. A result already sent (submitted or approved) cannot be changed.</p></div>' :
          (ms.length ? "" : '<div class="card small muted">Type the matric numbers and press Find.</div>'));
      $("as-find").onclick = function () { go("adjsaved", { m: $("as-m").value }); };
      $("as-clr").onclick = function () { go("adjsaved", { m: "" }); };
      $("as-back").onclick = function () { go("results"); };
      var sv = $("as-save"); if (sv) sv.onclick = function () {
        var changed = {}, done = 0, capped = 0, bad = 0;
        APP.querySelectorAll("input[data-j]").forEach(function (e) {
          var h = hits[+e.getAttribute("data-j")], k = e.getAttribute("data-k"), nv = e.value.trim(), ov = String(v(h.o[k]));
          if (nv === ov || nv === "" || h.x.locked) return;
          var val = Number(nv); if (isNaN(val) || val < 0) { bad++; return; }
          var mx = Number(h.sd.cfg[k + "_max"] || 0); if (mx && val > mx) { val = mx; capped++; }
          var base = val - Number(h.sd.cfg["adj_" + k] || 0);
          var r = h.sd.l.rows[h.i];
          if (h.sd.l.mode === "formula" || r.mode === "formula") r[k] = base; else { r[k] = base; r.total_given = ""; }
          changed[h.sd.key] = h.sd; done++;
        });
        var ks = Object.keys(changed);
        Promise.all(ks.map(function (k) { var sd = changed[k]; sd.l.saved = nowStr(); var keep = {}; for (var p in sd.l) keep[p] = sd.l[p];
          return put("local", keep, k).then(function () { return queueSheet(keep, false); }); })).then(function () {
          toast(done ? "Saved " + done + " change(s) in " + ks.length + " result(s); totals and grades recomputed." + (capped ? " " + capped + " value(s) were held at the course limit." : "") + (bad ? " " + bad + " box(es) had an invalid number." : "") : "Nothing was changed.", 6000);
          go("adjsaved", { m: ms.join(" ") });
        });
      };
    });
  };

  /* ---- Tools: Edit Matric / Name (fix a wrong matric number or a misspelt name in saved results) ---- */
  SCREENS.editnames = function () {
    var a = S.arg || {}, term = String(a.term || "").trim().toUpperCase();
    sheetsAll().then(function (res) {
      var hits = [];
      if (term) res.list.forEach(function (x) { var sd = sheetData(x);
        sd.l.rows.forEach(function (r, i) { if (String(r.name || "").toUpperCase().replace(/\s+/g, " ").indexOf(term.replace(/\s+/g, " ")) >= 0 || nk(r.matric).indexOf(nk(term)) >= 0) hits.push({ x: x, sd: sd, r: r, i: i }); }); });
      hits = hits.slice(0, 400);
      APP.innerHTML = '<h1>✏ Edit Matric / Name</h1><p class="small muted">Fix a wrong matric number or a misspelt name in your saved results.</p>' +
        '<div class="card"><div class="row"><input id="en-t" placeholder="Matric number or part of the name" value="' + esc(term) + '" style="flex:1"><button class="btn small" id="en-go">🔎 Find</button><button class="btn small ghost" id="en-back">← Load Saved Work</button></div></div>' +
        (hits.length ? '<div class="card" style="overflow-x:auto"><table class="rt"><tr><th>Course</th><th>Matric No</th><th>Name</th></tr>' + hits.map(function (h, j) {
          var lk = h.x.locked;
          return "<tr><td>" + esc(h.x.c.code) + '<br><span class="small muted">' + esc(h.x.c.level + " " + h.x.c.session) + "</span>" + (lk ? '<br><span class="pill ok">Sent: locked</span>' : "") + '</td><td><input class="mt-in" data-j="' + j + '" data-k="m" value="' + esc(h.r.matric) + '"' + (lk ? " disabled" : "") + '></td><td><input data-j="' + j + '" data-k="n" value="' + esc(h.r.name || "") + '"' + (lk ? " disabled" : "") + ' style="min-width:11rem"></td></tr>'; }).join("") +
          '</table><label class="chk" style="margin-top:.5rem"><input type="checkbox" id="en-all" checked> Change the same student\'s name in all my other results too</label><div class="row" style="margin-top:.5rem"><button class="btn gold" id="en-save">💾 Save corrections</button></div></div>' :
          (term ? '<div class="card small muted">Nothing found for ' + esc(term) + ".</div>" : ""));
      $("en-go").onclick = function () { go("editnames", { term: $("en-t").value }); };
      $("en-t").onkeydown = function (e) { if (e.key === "Enter") $("en-go").onclick(); };
      $("en-back").onclick = function () { go("results"); };
      var sv = $("en-save"); if (sv) sv.onclick = function () {
        var changed = {}, n = 0, clash = [], everywhere = $("en-all").checked, names = {};
        hits.forEach(function (h, j) {
          if (h.x.locked) return;
          var m = APP.querySelector('[data-j="' + j + '"][data-k="m"]').value.toUpperCase().replace(/\s+/g, ""), nm = APP.querySelector('[data-j="' + j + '"][data-k="n"]').value.toUpperCase().replace(/\s+/g, " ").trim();
          var r = h.sd.l.rows[h.i]; if (!m || (m === nk(r.matric) && nm === String(r.name || "").toUpperCase())) return;
          if (m !== nk(r.matric) && h.sd.l.rows.some(function (o, k) { return k !== h.i && nk(o.matric) === m; })) { clash.push(m + " in " + h.x.c.code); return; }
          if (nm !== String(r.name || "").toUpperCase()) names[m] = nm;
          r.matric = m; r.name = nm; changed[h.sd.key] = h.sd; n++;
        });
        if (everywhere && Object.keys(names).length) res.list.forEach(function (x) { if (x.locked) return; var sd = changed[x.key] || sheetData(x);
          sd.l.rows.forEach(function (r) { var m = nk(r.matric); if (names[m] !== undefined && String(r.name || "").toUpperCase() !== names[m]) { r.name = names[m]; changed[sd.key] = sd; n++; } }); });
        var ks = Object.keys(changed);
        Promise.all(ks.map(function (k) { var sd = changed[k]; sd.l.saved = nowStr(); return put("local", sd.l, k).then(function () { return queueSheet(sd.l, false); }); })).then(function () {
          if (clash.length) alert("Not changed: that matric number is already on the same sheet: " + clash.join("; "));
          toast(n ? "Saved " + n + " correction(s) in " + ks.length + " result(s)." : "Nothing was changed.", 5000);
          go("editnames", { term: term });
        });
      };
    });
  };

  /* ---- Tools: Student Register (names by level & session); the HOD, Examiner and admin can also edit it ---- */
  SCREENS.register = function () {
    var d = S.data || {}, a = S.arg || {}, lead = isLead(), dc = d.dept_copy || {};
    var regs = (lead && dc.register_all && dc.register_all.length ? dc.register_all : d.register || []).slice();
    var ents = []; regs.forEach(function (r) { if (r.entry_session && ents.indexOf(r.entry_session) < 0) ents.push(r.entry_session); }); ents.sort().reverse();
    var e = a.e || ents[0] || "", p = a.p || "", md = a.md || "", q = String(a.q || "").toUpperCase();
    var progs = []; regs.forEach(function (r) { if (r.programme && progs.indexOf(r.programme) < 0) progs.push(r.programme); });
    var shown = regs.filter(function (r) { return (!e || r.entry_session === e) && (!p || r.programme === p) && (!md || String(r.mode || "").toLowerCase() === md.toLowerCase()) &&
      (!q || (nk(r.matric) + " " + String(r.name || "").toUpperCase()).indexOf(q) >= 0); }).sort(function (x, y) { return x.matric < y.matric ? -1 : 1; });
    var sel = function (id, cur, opts, all_) { return '<select id="' + id + '" style="flex:1;min-width:7rem"><option value="">' + all_ + "</option>" + opts.map(function (o) { return "<option" + (o === cur ? " selected" : "") + ">" + esc(o) + "</option>"; }).join("") + "</select>"; };
    var spec = function () { return { name: "Student_Register_" + (p || "all") + "_" + (e || ""), land: false, title: ["STUDENT REGISTER", [p, md, e ? "entry " + e : ""].filter(function (y) { return y; }).join(", ") || "All students"],
      blocks: [{ table: { cols: ["S/N", "MATRIC NO", "NAME", "PROGRAMME", "MODE", "ENTRY"], rows: shown.map(function (r, i) { return [i + 1, r.matric, r.name, r.programme || "", r.mode || "", r.entry_session || ""]; }) } }] }; };
    APP.innerHTML = '<h1>👥 Student Register</h1><p class="small muted">Names by level and session' + (lead ? ". You can add, correct or remove a student: the PC gets it when the phone reaches it." : ", as at the last update from the PC.") + "</p>" +
      '<div class="card"><div class="row">' + sel("rg-e", e, ents, "Every entry session") + sel("rg-p", p, progs, "ND and HND") + sel("rg-md", md, ["Full Time", "Part Time"], "Full and Part Time") + "</div>" +
      '<div class="row" style="margin-top:.4rem"><input id="rg-q" placeholder="🔎 Matric or name" value="' + esc(a.q || "") + '" style="flex:1"><button class="btn small ghost" id="rg-back">← Load Saved Work</button></div>' +
      '<div style="margin-top:.5rem">' + expBar("rg", spec, shown.length + " student(s)") + "</div></div>" +
      (lead ? '<div class="card"><b>＋ Add or correct a student</b><div class="row" style="margin-top:.4rem"><input id="rg-am" placeholder="Matric No." class="mt-in" autocapitalize="characters" style="flex:1"><input id="rg-an" placeholder="Name" autocapitalize="characters" style="flex:2"><button class="btn small" id="rg-add">Save</button></div></div>' : "") +
      '<div class="card" style="overflow-x:auto"><table class="rt"><tr><th>#</th><th>Matric No</th><th>Name</th><th>Prog</th><th>Mode</th>' + (lead ? "<th></th>" : "") + "</tr>" +
      shown.slice(0, 600).map(function (r, i) { return "<tr><td>" + (i + 1) + "</td><td>" + esc(r.matric) + '</td><td style="text-align:left">' + esc(r.name || "") + "</td><td>" + esc(r.programme || "") + "</td><td>" + esc(r.mode || "") + "</td>" + (lead ? '<td><button class="xbtn" data-rgd="' + esc(r.matric) + '">✕</button></td>' : "") + "</tr>"; }).join("") +
      "</table>" + (shown.length > 600 ? '<p class="small muted">Showing 600 of ' + shown.length + ": search to narrow, the export has all.</p>" : "") + (shown.length ? "" : '<p class="small muted">No student here.</p>') + "</div>";
    var re = function () { go("register", { e: $("rg-e").value, p: $("rg-p").value, md: $("rg-md").value, q: $("rg-q").value }); };
    $("rg-e").onchange = re; $("rg-p").onchange = re; $("rg-md").onchange = re;
    var t; $("rg-q").oninput = function () { var v2 = this.value; clearTimeout(t); t = setTimeout(function () { re(); var i = $("rg-q"); i.focus(); i.setSelectionRange(v2.length, v2.length); }, 400); };
    $("rg-back").onclick = function () { go("results"); };
    function apply(op) {
      var lists = [d.register || []].concat(dc.register_all ? [dc.register_all] : []);
      lists.forEach(function (L) {
        var i = L.findIndex(function (r) { return nk(r.matric) === op.matric; });
        if (op.op === "del") { if (i >= 0) L.splice(i, 1); }
        else if (i >= 0) L[i].name = op.name || L[i].name; else L.push({ matric: op.matric, name: op.name, programme: op.programme, mode: op.mode, entry_session: op.entry });
      });
      kvSet("data", S.data);
      return queue("reg_ops", { ops: [op] }, "Student Register: " + op.matric);
    }
    var ad = $("rg-add"); if (ad) ad.onclick = function () {
      var m = $("rg-am").value.toUpperCase().replace(/\s+/g, ""), n = $("rg-an").value.toUpperCase().replace(/\s+/g, " ").trim();
      if (!m) { toast("Type the matric number."); return; }
      apply({ op: "set", matric: m, name: n, programme: p, mode: md, entry: e }).then(function () { toast("🎓 " + m + " saved."); re(); });
    };
    APP.querySelectorAll("[data-rgd]").forEach(function (b) { b.onclick = function () { var m = b.getAttribute("data-rgd");
      if (!confirm("Remove " + m + " from the Student Register?")) return; apply({ op: "del", matric: nk(m) }).then(function () { toast("Removed."); re(); }); }; });
  };

  function regRoster(session, level, programme) {
    var d = S.data || {}, n = LEVELS.indexOf(level) % 2 + 1, prog = String(level || "").split(" ")[0], y = parseInt(session, 10) - (n - 1);
    if (!y || LEVELS.indexOf(level) < 0) return [];
    var entry = y + "/" + (y + 1), mode = (programme || "").toLowerCase();
    return (d.register || []).filter(function (r) {
      return r.entry_session === entry && r.programme === prog && (!mode || !r.mode || r.mode.toLowerCase() === mode); })
      .map(function (r) { return { matric: r.matric, name: r.name }; });
  }
  SCREENS.newsheet = function () { go("sheet", { fresh: true }); };

  /* the heading of a result file: institution, department, level, semester, session, full/part time, course */
  /* course information from the heading: the same reader as the PC (heading.py) */
  function titleCase(v) { return String(v).toLowerCase().replace(/\b[a-z]/g, function (x) { return x.toUpperCase(); }).replace(/ Of /g, " of ").replace(/ And /g, " and ").replace(/ In /g, " in "); }
  function detectHeading(lines, matrics) {
    var info = {}, LEVEL = /\b(HND|ND|NCE|N\.D|H\.N\.D)(?:\s*-\s*[FP]T)?\s*\.?\s*(I{1,3}|[123])\b/i, SES = /\b((?:19|20)\d{2})\s*[\/\-]\s*((?:19|20)?\d{2})\b/,
      CODE = /\b([A-Z]{2,4})\s*[-.]?\s*(\d{3})\b/, SEM = /\b(FIRST|1ST|SECOND|2ND)\s*SEMESTER\b/i, PT = /PART\s*[-–]?\s*TIME/i, FT = /FULL\s*[-–]?\s*TIME/i,
      UNITS = /(?:\b(?:CREDIT\s*)?UNITS?\s*[:=]?\s*(\d{1,2})\b)|(?:\b(\d{1,2})\s*(?:CREDIT\s*)?UNITS?\b)/i;
    var roman = function (n) { return { 1: "I", 2: "II", 3: "III" }[n] || n.toUpperCase(); };
    var lvl = function (p, n) { p = p.toUpperCase().replace(/\./g, ""); if (p === "NCE") p = "ND"; var r = roman(n); if (r === "III") r = "II"; return p + " " + r; };
    var after = function (line) { for (var i = 1; i < arguments.length; i++) { var m = new RegExp(arguments[i] + "\\s*[:\\-–]?\\s*(.+)$", "i").exec(line);
      if (m && m[1].replace(/^[\s:.\-]+|[\s:.\-]+$/g, "")) return m[1].replace(/^[\s:.\-]+|[\s:.\-]+$/g, ""); } return null; };
    var raw = lines.map(function (x) { return String(x || "").trim(); }).filter(function (x) { return x; });
    var clean = raw.map(function (x) { return x.replace(/\s+/g, " "); });
    clean.forEach(function (line) {
      var up = line.toUpperCase(), v, m;
      if (!info.institution && /POLYTECHNIC|COLLEGE|UNIVERSITY|INSTITUTE/.test(up) && up.indexOf("DEPARTMENT") < 0 && up.indexOf("SCORE SHEET") < 0) info.institution = line.replace(/^[\s,.]+|[\s,.]+$/g, "");
      if (!info.department && up.indexOf("DEPARTMENT") >= 0) { v = after(line, "DEPARTMENT\\s*(?:OF)?"); var dm = /(department\s+of\s+.+)$/i.exec(line);
        if (dm) info.department = dm[1].replace(/[\s,.:]+$/, ""); else if (v) info.department = (v === v.toUpperCase() ? "DEPARTMENT OF " : "Department of ") + v; }
      if (/PROGRAMME|LEVEL|CLASS/.test(up) || LEVEL.test(line)) { m = LEVEL.exec(line); if (m && !info.level) info.level = lvl(m[1], m[2]); }
      if (!info.session) { m = SES.exec(line); if (m) { var y2 = m[2].length === 2 ? m[1].slice(0, 2) + m[2] : m[2]; info.session = m[1] + "/" + y2; } }
      if (!info.code) { v = after(line, "COURSE\\s*CODE"); m = v ? CODE.exec(v.toUpperCase()) : null; if (m) info.code = m[1] + " " + m[2]; }
      if (!info.title) { v = after(raw[clean.indexOf(line)] || line, "COURSE\\s*TITLE", "\\bTITLE"); if (v) { v = v.split(/\s{2,}|\s*\(?\d{1,2}\s*(?:CREDIT\s*)?UNITS?\b|\bUNITS?\b|\bCREDIT|\s+COURSE\s*(?:CODE|UNIT)/i)[0].replace(/^[\s:.\-(]+|[\s:.\-(]+$/g, "").replace(/\s+/g, " "); if (v) info.title = v; } }
      if (!info.semester) { m = SEM.exec(line); if (m) info.semester = /^(FIRST|1ST)$/i.test(m[1]) ? "First" : "Second"; }
      if (!info.programme) { if (PT.test(line) || /\b(H?ND)\s*-\s*PT\b/i.test(line)) info.programme = "Part Time"; else if (FT.test(line) || /\b(H?ND)\s*-\s*FT\b/i.test(line)) info.programme = "Full Time"; }
      if (!info.units && /UNIT/.test(up)) { m = UNITS.exec(line); if (m) info.units = +(m[1] || m[2]); }
    });
    if (!info.code) clean.some(function (line) { if (/POLYTECHNIC|DEPARTMENT/i.test(line)) return false; var m = CODE.exec(line.toUpperCase());
      if (m && !SES.test(m[0])) { info.code = m[1] + " " + m[2]; return true; } return false; });
    if (!info.title && info.code) { var cp = info.code.replace(" ", "\\s*");
      clean.some(function (line) { var m = new RegExp(cp + "\\s*[:\\-–]\\s*([A-Za-z][A-Za-z0-9 &,.()'/-]{2,})$", "i").exec(line);
        if (m && !/SCORE SHEET|SESSION/i.test(m[1])) { info.title = m[1].split(/\s*\(?\d{1,2}\s*(?:CREDIT\s*)?UNITS?\b/i)[0].trim(); return true; } return false; }); }
    var ft = 0, pt = 0, pr = { ND: 0, HND: 0 };                         // NCE ND FT, PCE ND PT, HCE HND FT, HPCE HND PT
    (matrics || []).forEach(function (mt) { var mm = /^\s*\d{2}\s*([A-Z]{2,6})\s*\d{2,4}\s*$/i.exec(mt || ""); if (!mm) return; var L = mm[1].toUpperCase();
      if (L[0] === "H") { pr.HND++; if (L.slice(1, 3).indexOf("P") >= 0) pt++; else ft++; } else if (L[0] === "N" || L[0] === "P") { pr.ND++; if (L[0] === "P") pt++; else ft++; } });
    if (!info.programme && (ft || pt)) info.programme = pt > ft ? "Part Time" : "Full Time";
    var prog = pr.HND || pr.ND ? (pr.HND > pr.ND ? "HND" : "ND") : "";
    var cm = /(\d)(\d)\d/.exec(info.code || "");
    if (cm) { var L2 = { 1: "ND I", 2: "ND II", 3: "HND I", 4: "HND II" }[cm[1]], S2 = { 1: "First", 2: "Second" }[cm[2]];
      if (!info.level && L2 && (!prog || L2.indexOf(prog) === 0)) info.level = L2;
      if (!info.semester && S2) info.semester = S2; }
    return info;
  }
  function headingOf(text, rows, lines, fname) {
    var h = lines && lines.length ? detectHeading(lines, (rows || []).map(function (r) { return r.matric; })) : {};
    var g = headingGuess(text, rows);
    Object.keys(g).forEach(function (k) { if (!h[k]) h[k] = g[k]; });
    if (!h.code && fname) { var mm = /([A-Z]{3})\s*_?(\d{3})/.exec(String(fname).toUpperCase()); if (mm) h.code = mm[1] + " " + mm[2]; }
    if (h.code && (!h.title || !h.units)) {                              // from the curriculum or an earlier sheet of this course
      var d = S.data || {}, cu = (d.curriculum || []).filter(function (r) { return nk(r.code) === nk(h.code); })[0],
        sv = (d.saved || []).filter(function (r) { return nk(r.code || r.course_code) === nk(h.code); })[0], ac = (d.courses || []).filter(function (r) { return nk(r.code) === nk(h.code); })[0];
      if (!h.title) h.title = (cu && cu.title) || (sv && (sv.title || sv.course_title)) || (ac && ac.title) || "";
      if (!h.units) h.units = (cu && cu.cu) || (sv && sv.units) || (ac && ac.units) || "";
    }
    return h;
  }
  function headingGuess(text, rows) {
    var t = String(text || "").replace(/\s+/g, " "), h = {};
    var m = /(\d{4})\s*\/\s*(\d{4})/.exec(t); if (m) h.session = m[1] + "/" + m[2];
    m = /\b(first|1st|second|2nd)\s*semester/i.exec(t); if (m) h.semester = /^(first|1st)$/i.test(m[1]) ? "First" : "Second";
    m = /\b(H\.?\s*N\.?\s*D|N\.?\s*D)\.?\s*(III|II|I|1|2|3)\b/i.exec(t);
    if (m) { var p = /H/i.test(m[1]) ? "HND" : "ND", n = { I: "I", II: "II", III: "II", 1: "I", 2: "II", 3: "II" }[m[2].toUpperCase()]; h.level = p + " " + n; }
    m = /\b(full|part)\s*-?\s*time\b/i.exec(t); if (m) h.programme = /full/i.test(m[1]) ? "Full Time" : "Part Time";
    m = /course\s*code\s*[:.\-]?\s*([A-Z]{3})\s*(\d{3})/i.exec(t) || /\b([A-Z]{3})\s?(\d{3})\b/.exec(t); if (m) h.code = m[1].toUpperCase() + " " + m[2];
    var lines = String(text || "").split(/\n/).map(function (x) { return x.replace(/\s+/g, " ").trim(); }).filter(function (x) { return x; });
    var cut = function (x) { return x.replace(/\s*[:\-]\s*$/, "").split(/\s+(?=\(?\d+\s*(credit\s*)?units?\b|course\s+(code|unit)|credit|level\b|session\b|semester\b|lecturer\b|s\/n\b|matric\b)/i)[0].replace(/[\s,;:\-]+$/, "").trim(); };
    lines.some(function (ln) { var mt = /course\s*title\s*[:.\-]?\s*(.+)$/i.exec(ln); if (mt && /[a-z]{3}/i.test(mt[1])) { h.title = cut(mt[1]); return true; } return false; });
    if (!h.title && h.code) lines.some(function (ln) {
      var mt = new RegExp(h.code.replace(" ", "\\s?") + "\\s*[:.\\-]?\\s*(.+)$", "i").exec(ln);
      if (mt && /^[A-Za-z]/.test(mt[1]) && !/^(s\/n|matric)/i.test(mt[1])) { h.title = cut(mt[1].replace(/^course\s*title\s*[:.\-]?\s*/i, "")); return true; } return false; });
    if (h.title && (h.title.length < 3 || /matric|s\/n/i.test(h.title))) delete h.title;
    m = /(\d)\s*(credit\s*)?units?\b/i.exec(t) || /units?\s*[:.\-]?\s*(\d)\b/i.exec(t); if (m) h.units = m[1];
    m = /(the\s+[a-z\- ]*polytechnic[^,.;]*(,\s*[A-Za-z]+)?)/i.exec(t); if (m) h.institution = m[1].trim();
    m = /(department\s+of\s+[A-Za-z &]+?)(?=\s+(result|course|semester|session|programme|level|nd|hnd|first|second|\d)|$)/i.exec(t); if (m) h.department = m[1].trim();
    if (!h.level && rows && rows.length && h.session) {                   // worked out from the matric numbers
      var mm = /^(\d{2})([A-Z])/.exec(rows[0].matric || "");
      if (mm) { var yr = parseInt(h.session, 10) % 100 - parseInt(mm[1], 10); h.level = (mm[2] === "H" ? "HND " : "ND ") + (yr >= 1 ? "II" : "I"); }
    }
    return h;
  }
  function rerunSet(rows, session, level) {
    var years = {}, out = {};
    rows.forEach(function (r) { var y = /^\s*(\d{2})[A-Za-z]/.exec(r.matric || ""); if (y) years[nk(r.matric)] = +y[1]; });
    var ys = Object.keys(years).map(function (k) { return years[k]; }); if (!ys.length) return out;
    var s_ = /(\d{4})/.exec(session || ""), lv = String(level || "").toUpperCase(), main = null;
    if (s_) main = (+s_[1] - (/\bII\b/.test(lv) ? 1 : 0)) % 100;
    if (main === null || ys.indexOf(main) < 0) { var cnt = {}; ys.forEach(function (y) { cnt[y] = (cnt[y] || 0) + 1; }); main = +Object.keys(cnt).sort(function (a, b) { return cnt[b] - cnt[a] || b - a; })[0]; }
    Object.keys(years).forEach(function (k) { if (years[k] < main) out[k] = 1; });
    return out;
  }
  var WAYS = [["raw", "📊", "Raw PBT scores", "Upload Matric | Name | PBT: the app works out CA, TEST and CBT with the formula"],
              ["finished", "📎", "My finished result", "PDF, Word or Excel with CA, TEST, CBT, PBT: rebuilt exactly like a result made in the app; your original file is kept"],
              ["pbt", "✍", "Type PBT only", "The class is listed from the Student Register: you type only the PBT; the formula works out CA, TEST and CBT"],
              ["all", "⌨", "Type everything", "The class is listed from the Student Register: you type CA, TEST, CBT and PBT; the TOTAL works itself out"]];
  function blankRow(m, n, mode) { return { matric: m, name: n || "", mode: mode, ca: "", test: "", cbt: "", pbt: "", pbt_raw: "", test_raw: "", total_given: "", att: "" }; }
  function fileB64(f) { return new Promise(function (ok, bad) { var r = new FileReader(); r.onload = function () { ok(String(r.result).split(",")[1]); }; r.onerror = bad; r.readAsDataURL(f); }); }

  SCREENS.sheet = function () {
    var a = S.arg || {}, d = S.data || {};
    if (a.code !== undefined && !a.c) a = { c: a, tab: 3 };              // an older way of opening a sheet
    var c = a.c ? JSON.parse(JSON.stringify(a.c)) : { session: d.session || (d.sessions || [])[0] || "", semester: d.semester || "First", level: "", programme: "", code: "", title: "", units: 2,
      institution: d.inst || "", department: d.dept || "" };
    if (!c.institution) c.institution = d.inst || ""; if (!c.department) c.department = d.dept || "";
    var key = c.code ? ckey(c) : "";
    Promise.all([key ? getOne("local", key) : Promise.resolve(null), kvGet("mycfg")]).then(function (r0) {
      var l = r0[0], mycfg = r0[1];
      if (!l) {
        var sv = c.code ? savedOf(c) : null;
        if (sv) { c.sid = sv.id; c.cfg = sv.cfg; c.rows = sv.rows; c.sheet = sv; c.programme = c.programme || sv.programme || ""; }
        l = newLocal(c);
        l.cfg = JSON.parse(JSON.stringify(c.cfg || mycfg || d.cfg || offlineData("").cfg));
        l.way = sv ? (sv.orig ? "finished" : (l.mode === "formula" ? "raw" : "all")) : (a.c && a.c.code ? "pbt" : "raw");
        l.fresh = !sv;
      }
      if (!l.cfg) l.cfg = JSON.parse(JSON.stringify(c.cfg || mycfg || d.cfg || {}));
      if (!l.way) l.way = l.mode === "formula" ? "raw" : "all";
      l.course = c = l.course && l.course.code ? l.course : c;
      if (l.course.institution === undefined) l.course.institution = d.inst || "";
      var tab = a.tab || (l.rows.length ? 3 : 1), pend = null, timer = null;
      var cfg = l.cfg; cfg.round_up = d.cfg && d.cfg.round_up !== undefined ? d.cfg.round_up : (cfg.round_up === undefined ? 1 : cfg.round_up);
      cfg.formula_fill = l.way === "finished" ? 0 : 1;
      function save() { if (!key) return Promise.resolve(); l.saved = nowStr(); return put("local", l, key); }
      function tabs() {
        return '<h1>' + (c.code ? esc(c.code) + ' <span class="small muted">' + esc(c.level) + (c.programme ? " · " + esc(c.programme) : "") + "</span>" : "New result sheet") + "</h1>" +
          '<div class="tabs3">' + [[1, "1. Import Data"], [2, "2. Formula & Percentages"], [3, "3. Results Table" + (l.rows.length ? " (" + l.rows.length + ")" : "")]].map(function (x) {
            return '<button data-tab="' + x[0] + '" class="' + (tab === x[0] ? "on" : "") + '">' + x[1] + "</button>"; }).join("") + "</div>";
      }
      function bindTabs() { APP.querySelectorAll("[data-tab]").forEach(function (b) { b.onclick = function () { var t = +b.getAttribute("data-tab"); if (t > 1 && !key) { toast("Fill the course information and press Load students first."); return; } tab = t; draw(); }; }); }
      function draw() { if (tab === 1) tab1(); else if (tab === 2) tab2(); else tab3(); bindTabs(); window.scrollTo(0, 0); }

      /* ---------------- Tab 1: Import Data ---------------- */
      function tab1() {
        var sh = c.sheet || savedOf(c), lock = sh && sh.status === "APPROVED";
        var allocs = d.courses || [], fileWay = l.way === "raw" || l.way === "finished";
        var reg = regRoster(c.session, c.level, c.programme);
        APP.innerHTML = tabs() +
          (lock ? '<div class="note">This result was already sent. Sending it again replaces it.</div>' : "") +
          '<h2>How will you give your results?</h2><div class="ways">' + WAYS.map(function (w) {
            return '<label class="way' + (l.way === w[0] ? " on" : "") + '"><input type="radio" name="way" value="' + w[0] + '"' + (l.way === w[0] ? " checked" : "") + '><b>' + w[1] + " " + w[2] + '</b><span class="small muted">' + w[3] + "</span></label>"; }).join("") + "</div>" +
          '<h2>Step 1: ' + (fileWay ? "Choose your score sheet / student file" : "The class from the Student Register") + "</h2>" +
          (fileWay ? '<div class="note small">Choose the Excel, Word, PDF or CSV file. <b>All the course information is read automatically from its heading</b> (institution, department, programme/level, semester, full/part time, session, course code and title); anything not written in the heading is worked out from the matric numbers. ' +
              (l.way === "raw" ? "The table needs Matric No. | Student Name | PBT score (Attendance optional)." : "The table needs Matric No. | Name | CA | TEST | CBT | PBT (and TOTAL).") + "</div>" +
              '<label class="btn block" style="margin:.4rem 0">📁 Choose file (Excel / Word / PDF / CSV)<input type="file" id="t1-file" accept=".xlsx,.xls,.xlsm,.csv,.ods,.docx,.pdf" hidden></label>' +
              '<p class="small" id="t1-fn">' + (pend ? "✔ " + esc(pend.name) + ": " + pend.rows.length + " student(s) read" : (l.orig && l.orig.name ? "Kept: 📎 " + esc(l.orig.name) : '<span class="muted">No file chosen</span>')) + "</p>" :
            '<div class="note small" id="t1-reg">' + (c.level && c.session ? (reg.length ? "<b>" + reg.length + "</b> student(s) of " + esc(c.level + (c.programme ? " " + c.programme : "")) + " are in the Student Register on this phone." : "No student of this class is in the Student Register on this phone: add them in Tab 3, or choose a file way.") : "Fill the level and session below.") + "</div>") +
          (allocs.length ? '<div class="card"><label class="f" style="margin-top:0">⭐ My allocated courses</label><select id="t1-al"><option value="">Pick one to fill the course information</option>' +
            allocs.map(function (x, i) { return '<option value="' + i + '">' + esc(x.code + " " + x.title + " (" + x.level + ")") + "</option>"; }).join("") + "</select></div>" : "") +
          '<div class="card"><h2 style="margin-top:0">Course Information <span class="small muted">(filled automatically, check and correct if needed)</span></h2>' +
          '<label class="f">Institution</label><input id="ci-inst" value="' + esc(c.institution || "") + '">' +
          '<label class="f">Department</label><input id="ci-dept" value="' + esc(c.department || "") + '">' +
          '<div class="row"><div style="flex:1;min-width:8rem"><label class="f">Programme / Level *</label><select id="ci-lv"><option value="">Choose</option>' + LEVELS.map(function (x) { return "<option" + (x === c.level ? " selected" : "") + ">" + x + "</option>"; }).join("") + "</select></div>" +
          '<div style="flex:1;min-width:8rem"><label class="f">Semester *</label><select id="ci-sem"><option' + (c.semester === "First" ? " selected" : "") + '>First</option><option' + (c.semester === "Second" ? " selected" : "") + ">Second</option></select></div></div>" +
          '<div class="row"><div style="flex:1;min-width:8rem"><label class="f">Full / Part time</label><select id="ci-pg"><option value="">Not stated</option><option' + (c.programme === "Full Time" ? " selected" : "") + '>Full Time</option><option' + (c.programme === "Part Time" ? " selected" : "") + ">Part Time</option></select></div>" +
          '<div style="flex:1;min-width:8rem"><label class="f">Session *</label><input id="ci-ses" value="' + esc(c.session || "") + '" placeholder="2025/2026"></div></div>' +
          '<div class="row"><div style="flex:1;min-width:8rem"><label class="f">Course code *</label><input id="ci-code" list="ci-codes" value="' + esc(c.code || "") + '" placeholder="CEC 413" autocapitalize="characters"><datalist id="ci-codes">' +
          (d.curriculum || []).map(function (x) { return '<option value="' + esc(x.code) + '">' + esc(x.title) + "</option>"; }).join("") + "</datalist></div>" +
          '<div style="flex:0 0 5.5rem"><label class="f">Units</label><input id="ci-u" inputmode="numeric" value="' + esc(c.units || 2) + '"></div></div>' +
          '<label class="f">Course title</label><input id="ci-title" value="' + esc(c.title || "") + '"></div>' +
          '<div class="sticky-act"><button class="btn block gold" id="t1-go">' + (key && l.rows.length && !pend ? "Save and go to Tab 2 ▶" : "Load students and go to Tab 2 ▶") + "</button></div>";
        APP.querySelectorAll('input[name="way"]').forEach(function (rb) { rb.onchange = function () { readForm(); l.way = rb.value; cfg.formula_fill = l.way === "finished" ? 0 : 1; tab1(); bindTabs(); }; });
        var al = $("t1-al"); if (al) al.onchange = function () { var x = allocs[+al.value]; if (!x) return;
          $("ci-code").value = x.code; $("ci-title").value = x.title || ""; $("ci-u").value = x.units || 2; $("ci-sem").value = x.semester; $("ci-ses").value = x.session; $("ci-lv").value = x.level; readForm(); refreshReg(); };
        ["ci-lv", "ci-ses", "ci-pg"].forEach(function (id) { $(id).addEventListener("change", function () { readForm(); refreshReg(); }); });
        $("ci-code").onchange = function () { var m = (d.curriculum || []).filter(function (x) { return nk(x.code) === nk($("ci-code").value); })[0];
          if (m) { if (!$("ci-title").value) $("ci-title").value = m.title; if (m.cu) $("ci-u").value = m.cu; if (m.semester) $("ci-sem").value = m.semester;
            var mm = /^(HND|ND)\s*(\d)/.exec(m.cls || ""); if (mm && !$("ci-lv").value) $("ci-lv").value = mm[1] + " " + (mm[2] === "1" ? "I" : "II"); } };
        function refreshReg() { var e = $("t1-reg"); if (!e) return; var n = regRoster(c.session, c.level, c.programme).length;
          e.innerHTML = c.level && c.session ? (n ? "<b>" + n + "</b> student(s) of " + esc(c.level + (c.programme ? " " + c.programme : "")) + " are in the Student Register on this phone." : "No student of this class is in the Student Register on this phone: add them in Tab 3, or choose a file way.") : "Fill the level and session below."; }
        var fi = $("t1-file"); if (fi) fi.onchange = function () {
          var f = fi.files[0]; if (!f) return;
          $("t1-fn").textContent = "Reading " + f.name + "…";
          tablesOfFile(f).then(function (tbs) {
            var got = scoresOf(tbs);
            if (!got) { $("t1-fn").innerHTML = '<span style="color:var(--red)">⚠ No list of students was found in ' + esc(f.name) + ". The file needs a Matric No. column.</span>"; return; }
            var h = headingOf(tbs.text || "", got.rows, tbs.lines, f.name);
            if (h.institution) $("ci-inst").value = h.institution; if (h.department) $("ci-dept").value = h.department;
            if (h.level) $("ci-lv").value = h.level; if (h.semester) $("ci-sem").value = h.semester; if (h.programme) $("ci-pg").value = h.programme;
            if (h.session) $("ci-ses").value = h.session; if (h.code) $("ci-code").value = h.code; if (h.title) $("ci-title").value = h.title; if (h.units) $("ci-u").value = h.units;
            if (h.code && !h.title) $("ci-code").onchange();
            return fileB64(f).then(function (b64) {
              pend = { name: f.name, rows: got.rows, cols: got.cols, b64: b64, mime: f.type || "" };
              readForm();
              var typed = got.rows.some(function (x) { return x.ca !== "" || x.test !== "" || x.cbt !== ""; });   // marks really written, not just the column names
              if (typed && l.way === "raw") { l.way = "finished"; cfg.formula_fill = 0; toast("Your file has CA, TEST and CBT marks: it is read as My finished result.", 5000); tab1(); bindTabs(); }
              else if (!typed && l.way === "finished" && got.rows.some(function (x) { return x.pbt !== ""; })) { l.way = "raw"; cfg.formula_fill = 1; toast("Your file has only the PBT (exam) scores: the app works out CA, TEST and CBT with the formula (Raw PBT scores).", 6000); tab1(); bindTabs(); }
              $("t1-fn").innerHTML = "✔ " + esc(f.name) + ": <b>" + got.rows.length + "</b> student(s) read" + (h.code || h.level || h.session ? ", course information filled from its heading" : "") + ". Check the course information, then press Load students.";
            });
          }).catch(function (e) { $("t1-fn").innerHTML = '<span style="color:var(--red)">⚠ Could not read ' + esc(f.name) + ": " + esc(e && e.message ? e.message : e) + "</span>"; });
        };
        $("t1-go").onclick = function () {
          readForm();
          if (!c.level) { toast("Choose the Programme / Level."); return; }
          if (!/^\d{4}\/\d{4}$/.test(c.session)) { toast("Type the session like 2025/2026."); return; }
          if (!/^[A-Z]{2,4} ?\d{3}[A-Z]?$/.test(c.code)) { toast("Type the course code like CEC 413."); return; }
          var nk2 = ckey(c);
          var go2 = function () {
            var rows = null, mode = l.way === "raw" || l.way === "pbt" ? "formula" : "direct";
            if ((l.way === "raw" || l.way === "finished") && pend) {
              rows = pend.rows.map(function (x) { var r = blankRow(x.matric, x.name, mode);
                if (mode === "formula") { r.pbt_raw = x.pbt !== "" ? x.pbt : (x.total !== "" && x.ca === "" ? x.total : ""); if (x.att !== undefined) r.att = x.att; }
                else { ["ca", "test", "cbt", "pbt"].forEach(function (k) { r[k] = x[k]; }); if (x.ca === "" && x.test === "" && x.cbt === "" && x.pbt === "" && x.total !== "") r.total_given = x.total; }
                return r; });
              if (l.way === "finished") l.orig = { name: pend.name, b64: pend.b64, mime: pend.mime };
            } else if ((l.way === "pbt" || l.way === "all") && !l.rows.length) {
              rows = regRoster(c.session, c.level, c.programme).map(function (x) { return blankRow(x.matric, x.name, mode); });
            }
            if (rows && l.rows.length && rows.length && !confirm("Replace the " + l.rows.length + " student(s) of this sheet with the " + rows.length + " just read?")) rows = null;
            if (rows) { l.rows = rows; l.mode = mode; }
            else if (l.rows.length && l.mode !== mode && confirm("Change how the scores are given for all " + l.rows.length + " student(s)?")) { l.mode = mode; l.rows.forEach(function (r) { r.mode = mode; }); }
            else if (!l.rows.length) l.mode = mode;
            pend = null;
            var old = key; key = nk2; l.course = c; l.fresh = false;
            save().then(function () { return old && old !== key ? del("local", old) : null; }).then(function () { tab = 2; draw(); });
          };
          if (nk2 !== key) getOne("local", nk2).then(function (ex) {
            if (ex && confirm(c.code + " " + c.level + " " + c.semester + " " + c.session + " is already on this phone. Open that one instead? (Cancel replaces it with this one.)")) { go("sheet", { c: ex.course, tab: 3 }); return; }
            go2(); });
          else go2();
        };
      }
      function readForm() {
        if (!$("ci-lv")) return;
        c.institution = $("ci-inst").value.trim(); c.department = $("ci-dept").value.trim(); c.level = $("ci-lv").value; c.semester = $("ci-sem").value;
        c.programme = $("ci-pg").value; c.session = $("ci-ses").value.trim(); c.code = $("ci-code").value.trim().toUpperCase().replace(/^([A-Z]{3})\s*(\d{3})/, "$1 $2");
        c.title = $("ci-title").value.trim(); c.units = parseInt($("ci-u").value, 10) || 2;
      }

      /* ---------------- Tab 2: Formula & Percentages ---------------- */
      function tab2() {
        var N = function (id, k, lab, help) { return '<div class="f2"><label class="f">' + lab + '</label><input inputmode="decimal" id="' + id + '" data-c="' + k + '" value="' + esc(cfg[k] === undefined ? "" : cfg[k]) + '">' + (help ? '<span class="small muted">' + help + "</span>" : "") + "</div>"; };
        var C = function (k, lab) { return '<label class="chk" style="margin:.5rem 0"><input type="checkbox" data-c="' + k + '"' + (Number(cfg[k]) ? " checked" : "") + "> " + lab + "</label>"; };
        APP.innerHTML = tabs() +
          (l.way === "finished" ? '<div class="note">📎 <b>My finished result:</b> the marks are kept exactly as in your file. The percentages below are shown on the result; empty boxes are not filled by the formula.</div>' : "") +
          '<div class="card"><h2 style="margin-top:0">Percentages</h2><p class="small muted">CA, TEST and CBT are worked out from the PBT (exam) score: e.g. PBT 60 out of 100 with CA 10% gives CA 6. The round up rule (4 and 9) applies.</p>' +
          '<div class="g2">' + N("c-den", "pbt_denom", "PBT (exam) out of", "the exam's own total") + N("c-cap", "total_cap", "Total maximum", "the PBT part is out of " + Math.max(0, Number(cfg.total_cap || 0) - Number(cfg.ca_pct || 0) - Number(cfg.test_pct || 0) - Number(cfg.cbt_pct || 0) - (Number(cfg.use_prac) ? Number(cfg.prac_pct || 0) : 0))) +
          N("c-ca", "ca_pct", "CA %") + N("c-te", "test_pct", "TEST %") + N("c-cb", "cbt_pct", "CBT %") + "</div>" +
          C("sep_test", "TEST typed separately (not from the formula)") + C("use_prac", "PRACTICAL column") + (Number(cfg.use_prac) ? '<div class="g2">' + N("c-pr", "prac_pct", "PRACT %") + "</div>" : "") + "</div>" +
          '<div class="card"><h2 style="margin-top:0">Max limits</h2><p class="small muted">No student gets more than these (0 = no limit).</p><div class="g2">' +
          N("c-cam", "ca_max", "CA at most") + N("c-tem", "test_max", "TEST at most") + N("c-cbm", "cbt_max", "CBT at most") + (Number(cfg.use_prac) ? N("c-prm", "prac_max", "PRACT at most") : "") + "</div></div>" +
          '<div class="card"><h2 style="margin-top:0">Attendance</h2>' + C("use_att", "Use attendance") +
          (Number(cfg.use_att) ? '<label class="f">Attendance from</label><select data-c="att_mode"><option value="all"' + (cfg.att_mode !== "column" ? " selected" : "") + '>The same for all students</option><option value="column"' + (cfg.att_mode === "column" ? " selected" : "") + ">Each student (a column in Tab 3)</option></select>" +
            (cfg.att_mode !== "column" ? '<div class="g2">' + N("c-af", "att_fixed", "Attendance % for all") + "</div>" : "") + C("gate_on", "No grade (No ATT) below the threshold") + (Number(cfg.gate_on) ? '<div class="g2">' + N("c-at", "att_threshold", "Threshold %") + "</div>" : "") : "") + "</div>" +
          '<p class="small muted">These settings are kept with this sheet and become the starting values of your next new sheet (as on the PC).</p>' +
          '<div class="sticky-act"><button class="btn ghost" id="t2-back">◀ Tab 1</button><button class="btn gold" id="t2-go" style="flex:1">Compute and go to Tab 3 ▶</button></div>';
        APP.querySelectorAll("[data-c]").forEach(function (el) {
          var k = el.getAttribute("data-c");
          var upd = function () {
            cfg[k] = el.type === "checkbox" ? (el.checked ? 1 : 0) : (el.tagName === "SELECT" ? el.value : (el.value.trim() === "" ? 0 : Number(el.value)));
            if (k === "total_cap" && cfg[k] > 100) cfg[k] = 100;
            clearTimeout(timer); timer = setTimeout(save, 300);
            if (el.type === "checkbox" || el.tagName === "SELECT") { save(); tab2(); bindTabs(); }
          };
          el.addEventListener(el.type === "checkbox" || el.tagName === "SELECT" ? "change" : "input", upd);
        });
        $("t2-back").onclick = function () { tab = 1; draw(); };
        $("t2-go").onclick = function () {
          var p = Number(cfg.ca_pct || 0) + Number(cfg.test_pct || 0) + Number(cfg.cbt_pct || 0) + (Number(cfg.use_prac) ? Number(cfg.prac_pct || 0) : 0);
          if (p >= Number(cfg.total_cap || 100)) { toast("CA + TEST + CBT must be below the Total maximum."); return; }
          var keep = {}; ["pbt_denom", "ca_pct", "test_pct", "cbt_pct", "use_prac", "prac_pct", "sep_test", "total_cap", "use_att", "att_mode", "att_fixed", "gate_on", "att_threshold", "ca_max", "test_max", "cbt_max", "prac_max"].forEach(function (k) { keep[k] = cfg[k]; });
          kvSet("mycfg", keep);
          save().then(function () { tab = 3; draw(); toast("Computed for " + l.rows.length + " student(s). Round up rule applied."); });
        };
      }

      /* ---------------- Tab 3: Results Table ---------------- */
      function stats() { return statsOf(l.rows, cfg); }
      function colsOf() { var cs2 = ["CA", "TEST", "CBT"]; if (Number(cfg.use_prac)) cs2.push("PRACT"); cs2.push("PBT"); return cs2; }
      function specOf(only) { return resultSpec(c, l.rows, cfg, { only: only }); }
      function tab3() {
        var st = stats(), adjOn = ["ca", "test", "cbt", "prac", "total"].some(function (k) { return Number(cfg["adj_" + k] || 0); });
        var rr = rerunSet(l.rows, c.session, c.level), formula = l.mode === "formula", lockPbt = l.way === "raw" || l.way === "finished";   // PBT from the file: locked, as on the PC
        var lim = function (k) { var m = Number(cfg[k + "_max"] || 0); return m > 0 ? "limit " + m : "no limit"; };
        var adjTxt = adjOn ? "Applied: " + ["ca", "test", "cbt", "prac", "total"].filter(function (k) { return Number(cfg["adj_" + k] || 0); }).map(function (k) { return (cfg["adj_" + k] > 0 ? "+" : "") + cfg["adj_" + k] + " " + k.toUpperCase(); }).join(", ") : "Nothing applied";
        var useP = Number(cfg.use_prac), attCol = Number(cfg.use_att) && cfg.att_mode === "column";
        APP.innerHTML = tabs() +
          '<div class="stats4"><div><b>' + st.n + "</b><span>Students</span></div><div class=\"ok\"><b>" + st.pass + "</b><span>Passed</span></div><div class=\"bad\"><b>" + st.fail + "</b><span>Failed</span></div><div class=\"gd\"><b>" + st.rate + "%</b><span>Pass rate · avg " + st.avg + "</span></div></div>" +
          '<div class="card t3bar"><div class="row">' +
          '<button class="btn small" id="t3-lsw" style="background:#173b26">📂 Load Saved Work</button><button class="btn small ghost" id="t3-prt">🖨 Print view</button>' +
          '<button class="btn small gold" data-xf="pdf" data-xi="t3a">PDF</button><button class="btn small ghost" data-xf="docx" data-xi="t3a">Word</button><button class="btn small ghost" data-xf="xlsx" data-xi="t3a">Excel</button><button class="btn small wa" data-xf="all" data-xi="t3a">📲 Send all three</button>' +
          (l.orig && l.orig.b64 ? '<button class="btn small ghost" id="t3-orig">📎 Original ' + esc((l.orig.name.split(".").pop() || "").toUpperCase()) + "</button>" : "") +
          '<button class="btn small red" id="t3-del">Delete sheet</button></div><div id="t3-us"></div>' +
          '<div style="margin-top:.5rem">' + expBar("t3b", function () { return specOf(true); }, "Matric + Total") + "</div>" +
          '<div class="row" style="margin-top:.4rem;align-items:center"><button class="btn small ghost" id="t3-mail">📧 Email me</button><label class="chk small"><input type="checkbox" id="t3-mw"> +Word</label><label class="chk small"><input type="checkbox" id="t3-mx"> +Excel</label>' +
          '<span class="small muted">' + (d.email ? "to " + esc(d.email) : "add your email in My Account on the PC") + "</span></div></div>" +
          '<div class="card adjbox"><div class="row" style="justify-content:space-between"><b>＋ Adjust marks for ALL students</b><span class="small muted">' + esc(adjTxt) + "</span></div>" +
          '<div class="adjg" style="margin-top:.4rem">' + [["ca", "+CA", lim("ca")], ["test", "+TEST", lim("test")], ["cbt", "+CBT", lim("cbt")]].concat(useP ? [["prac", "+PRACT", lim("prac")]] : []).concat([["total", "+TOTAL", "max " + (cfg.total_cap || 100)]]).map(function (x) {
            return '<div><label class="f">' + x[1] + '</label><input inputmode="decimal" id="aj-' + x[0] + '" value="' + esc(cfg["adj_" + x[0]] || 0) + '"><span class="small muted">' + x[2] + "</span></div>"; }).join("") + "</div>" +
          '<div class="row" style="margin-top:.45rem"><button class="btn small" id="aj-go">Apply to all</button><button class="btn small ghost" id="aj-0">Reset to 0</button></div>' +
          '<p class="small muted" style="margin:.4rem 0 0">CA, TEST and CBT marks are added to every student, then held under the Tab 2 max limits. +TOTAL is added straight to every Total (round up rule applies, never above the Total maximum). It stays with this sheet until you reset it.</p></div>' +
          '<div class="card"><div class="row" style="justify-content:space-between"><h2 style="margin:0">Results Table</h2><input id="t3-find" placeholder="🔎 Find matric or name" style="max-width:12rem"></div><p class="small muted">' + (formula ? "Type a CA, TEST or CBT mark to change it for that student (leave the box empty to use the formula: the grey number is the mark the student gets). " + (lockPbt ? "PBT is locked 🔒: it comes from the imported file. " : "") : "Type the marks; the TOTAL works itself out. " + (lockPbt ? "PBT is locked 🔒: it comes from your file. " : "")) +
          'The blue number under a box is the final mark. Students marked <span class="pill bad">RERUN</span> go into the RERUNNERS section of the exports.</p>' +
          '<div class="rt-wrap"><table class="rt" id="sts"><thead><tr><th>#</th><th>Matric No</th><th>Name</th><th>CA</th><th>TEST</th><th>CBT</th>' + (useP ? "<th>PRACT</th>" : "") + "<th>PBT" + (lockPbt ? " 🔒" : "") + "</th>" + (attCol ? "<th>ATT %</th>" : "") + "<th>Total</th><th>Grade</th><th></th></tr></thead><tbody>" +
          l.rows.map(function (r, i) { return rowHtml(r, i, rr, formula, lockPbt); }).join("") + "</tbody></table></div>" +
          '<div class="row" style="margin-top:.6rem"><input id="ad-m" placeholder="Matric No." style="flex:1;min-width:8rem" autocapitalize="characters"><input id="ad-n" placeholder="Name" style="flex:2;min-width:9rem" autocapitalize="characters"><button class="btn small" id="ad-go">＋ Add student</button></div></div>' +
          '<p class="small muted">Saved on this phone ' + esc(l.saved || "") + '. Every box is kept as you type.</p><div style="height:4.5rem"></div>' +
          '<div class="sticky-act"><button class="btn small" id="t3-save">💾 Save &amp; recompute</button><button class="btn ghost small" id="sh-draft">Draft to PC</button><button class="btn gold small" id="sh-send">📤 ' + (d.personal ? "Make it final" : "Send to HOD") + "</button></div>";
        EXP.t3a = function () { return specOf(false); };
        unsendHtml("sheet", key, savedOf(c)).then(function (h) { var e = $("t3-us"); if (e) { e.innerHTML = h; bindUnsend(function () { go("sheet", { c: c, tab: 3 }); }); } });
        $("t3-prt").onclick = function () { save().then(function () { printView(specOf(false)); }); };
        $("t3-mail").onclick = function () {
          if (!d.email) { toast("Add and confirm your email first: My Account on the PC (📧 My email). Then update the phone.", 6000); return; }
          var exts = ["pdf"].concat($("t3-mw").checked ? ["docx"] : []).concat($("t3-mx").checked ? ["xlsx"] : []);
          var sh = savedOf(c), editable = !sh || sh.status === "DRAFT" || sh.status === "RETURNED";
          save().then(function () { return editable ? queueSheet(l, false) : null; }).then(function () {
            return queue("mail_sheet", { sid: l.sid || (sh && sh.id) || "", session: c.session, semester: c.semester, level: c.level, programme: c.programme || "", code: c.code, exts: exts },
              "📧 " + c.code + " " + exts.map(function (e) { return e.toUpperCase(); }).join(" + ") + " to my email");
          }).then(function () { toast("📧 In the Outbox: the PC emails " + exts.map(function (e) { return e.toUpperCase(); }).join(", ") + " to " + d.email + " when the phone reaches it.", 6000); });
        };
        $("t3-lsw").onclick = function () { save().then(function () { go("results"); }); };
        var og = $("t3-orig"); if (og) og.onclick = function () { giveFiles([{ name: l.orig.name, mime: l.orig.mime || "application/octet-stream", b64: l.orig.b64 }], c.code + " original file"); };
        $("t3-del").onclick = function () {
          if (!confirm("Delete " + c.code + " " + c.level + " " + c.session + "?\n\nIt is removed from this phone now. A draft on the PC is deleted there too when the phone reaches it.")) return;
          del("local", key).then(function () { return l.sid ? queue("sheet_del", { sid: l.sid }, c.code + " " + c.level + " (delete)") : null; }).then(function () {
            if (S.data && l.sid) { S.data.saved = (S.data.saved || []).filter(function (s_) { return s_.id !== l.sid; }); kvSet("data", S.data); }
            toast("🗑 Deleted."); go("results"); });
        };
        $("aj-go").onclick = function () { ["ca", "test", "cbt", "prac", "total"].forEach(function (k) { var e = $("aj-" + k); if (e) cfg["adj_" + k] = Math.max(-100, Math.min(100, Number(e.value) || 0)); }); save().then(function () { toast("Adjustment applied to all students. Column limits still apply."); tab3(); bindTabs(); }); };
        $("aj-0").onclick = function () { ["ca", "test", "cbt", "prac", "total"].forEach(function (k) { cfg["adj_" + k] = 0; }); save().then(function () { toast("Adjustment reset to 0 for all students."); tab3(); bindTabs(); }); };
        $("t3-find").oninput = function () { var q = this.value.trim().toLowerCase(); document.querySelectorAll(".stu").forEach(function (el) { el.style.display = !q || el.getAttribute("data-s").indexOf(q) >= 0 ? "" : "none"; }); };
        $("sts").addEventListener("input", function (e) {
          var t = e.target, k = t.getAttribute("data-k"); if (!k) return;
          var i = +t.getAttribute("data-i"), r = l.rows[i];
          r[k] = k === "matric" || k === "name" ? t.value.toUpperCase() : t.value; r.mode = l.mode;
          var o = compute(r, cfg); updRow(i, o);
          if (formula) ["ca", "test", "cbt"].forEach(function (x) { var inp = APP.querySelector('[data-i="' + i + '"][data-k="' + x + '"]'); if (inp) inp.placeholder = phOf(r, x); });
          clearTimeout(timer); timer = setTimeout(save, 400);
        });
        $("sts").addEventListener("click", function (e) {
          var b = e.target.closest("[data-rm]"); if (!b) return;
          var i = +b.getAttribute("data-rm"); if (!confirm("Remove " + (l.rows[i].matric || "") + " " + (l.rows[i].name || "") + " from this sheet?")) return;
          l.rows.splice(i, 1); save().then(function () { tab3(); bindTabs(); });
        });
        $("ad-go").onclick = function () {
          var m = $("ad-m").value.trim().toUpperCase().replace(/\s+/g, ""), n = $("ad-n").value.trim().toUpperCase();
          if (!m) { toast("Type the matric number."); return; }
          if (l.rows.some(function (r) { return nk(r.matric) === m; })) { toast(m + " is already on the list."); return; }
          l.rows.push(blankRow(m, n, l.mode)); save().then(function () { tab3(); bindTabs(); var el = $("st-" + (l.rows.length - 1)); if (el) el.scrollIntoView({ block: "center" }); });
        };
        $("t3-save").onclick = function () { save().then(function () { tab3(); bindTabs(); toast("✔ Saved and recomputed on this phone."); }); };
        $("sh-draft").onclick = function () { send(false); };
        $("sh-send").onclick = function () { send(true); };
      }
      function phOf(r, k) {                              // the formula's mark, shown grey in an empty box
        var x = {}; for (var p in r) x[p] = r[p]; x.ca = ""; x.test = ""; x.cbt = "";
        var o = compute(x, cfg); return o[k] === null ? "" : String(o[k]);
      }
      function resHtml(o, formula) {
        if (o.total === null) return '<span class="muted">No score (ABS)</span><span></span>';
        var v = function (x) { return x === null ? "·" : x; };
        return '<span class="fin">CA ' + v(o.ca) + " · T " + v(o.test) + " · CBT " + v(o.cbt) + (o.prac !== null ? " · P " + o.prac : "") + " · PBT " + v(o.pbt) + "</span><span><b>" + o.total + "</b> " + esc(o.grade) + "</span>";
      }
      function rowHtml(r, i, rr, formula, lockPbt) {
        var o = compute(r, cfg), rer = rr[nk(r.matric)], v = function (y) { return y === null || y === undefined ? "" : y; };
        var box = function (k, fin, ph, ro) {
          if (ro) return '<td class="pbt-lock"><b>' + esc(v(o[fin])) + '</b><span class="lk">🔒</span><span class="fv" id="fv-' + i + '-' + fin + '" hidden>' + v(o[fin]) + "</span></td>";
          return '<td><input inputmode="decimal" data-i="' + i + '" data-k="' + k + '" value="' + esc(v(r[k])) + '"' + (ph !== undefined ? ' placeholder="' + esc(ph) + '"' : "") + (ro ? " readonly" : "") + '>' +
          (fin ? '<span class="fv" id="fv-' + i + '-' + fin + '">' + v(o[fin]) + "</span>" : "") + "</td>"; };
        var cells;
        if (formula) cells = box("ca", "ca", phOf(r, "ca")) + (Number(cfg.sep_test) ? box("test_raw", "test") : box("test", "test", phOf(r, "test"))) + box("cbt", "cbt", phOf(r, "cbt")) +
          (Number(cfg.use_prac) ? '<td><span class="fv" id="fv-' + i + '-prac">' + v(o.prac) + "</span></td>" : "") + box("pbt_raw", "pbt", undefined, lockPbt);
        else cells = box("ca", "ca") + box("test", "test") + box("cbt", "cbt") + (Number(cfg.use_prac) ? '<td><span class="fv" id="fv-' + i + '-prac">' + v(o.prac) + "</span></td>" : "") + box("pbt", "pbt", undefined, lockPbt);
        if (Number(cfg.use_att) && cfg.att_mode === "column") cells += box("att");
        return '<tr class="stu' + (o.total !== null ? " done" : "") + '" id="st-' + i + '" data-s="' + esc(((r.matric || "") + " " + (r.name || "")).toLowerCase()) + '"><td class="small muted">' + (i + 1) + "</td>" +
          '<td><input class="mt-in" data-i="' + i + '" data-k="matric" value="' + esc(r.matric) + '">' + (rer ? '<span class="pill bad">RERUN</span>' : "") + "</td>" +
          '<td><input class="nm-in" data-i="' + i + '" data-k="name" value="' + esc(r.name || "") + '" placeholder="Name"></td>' + cells +
          '<td><b id="rt-' + i + '">' + (o.total === null ? "ABS" : o.total) + '</b></td><td id="rg-' + i + '">' + esc(o.total === null ? "" : o.grade) + "</td>" +
          '<td><button class="xbtn" data-rm="' + i + '" title="Remove">✕</button></td></tr>';
      }
      function updRow(i, o) {
        ["ca", "test", "cbt", "prac", "pbt"].forEach(function (k) { var e = $("fv-" + i + "-" + k); if (e) e.textContent = o[k] === null ? "" : o[k]; });
        $("rt-" + i).textContent = o.total === null ? "ABS" : o.total; $("rg-" + i).textContent = o.total === null ? "" : o.grade;
        $("st-" + i).classList.toggle("done", o.total !== null);
      }
      function send(final) {
        if (!l.rows.length) { toast("Add the students first."); return; }
        var rows = l.rows.map(function (r) { var x = {}; for (var k in r) x[k] = r[k]; x.mode = l.mode; return x; });
        if (final && !hasSig()) { go("account", { sign: true, back: { r: "sheet", a: { c: c, tab: 3 } } }); return; }
        if (final) {
          var miss = missing(rows, cfg);
          if (miss.length) { alert("Not complete: " + miss.length + " student(s) have empty boxes:\n" + miss.slice(0, 10).join("\n") + (miss.length > 10 ? "\n…" : "") + "\n\nA student who did not write the exam stays empty (ABS)."); return; }
          if (!confirm((d.personal ? "Make " : "Send ") + c.code + " " + c.level + (d.personal ? " final" : " to the HOD") + "?\n\nIt goes now if the phone is connected to the PC, otherwise as soon as it is. It is final once it arrives.")) return;
        }
        var cf = {}; for (var k in cfg) if (k !== "round_up" && k !== "formula_fill") cf[k] = cfg[k];
        save().then(function () {
          return all("outbox").then(function (xs) {
            return Promise.all(xs.filter(function (x) { return x.key === key && x.kind === "sheet" && (x.state === "wait" || x.state === "retry" || x.state === "problem"); })
              .map(function (x) { return del("outbox", x.cid); }));
          });
        }).then(function () {
          return queue("sheet", { session: c.session, semester: c.semester, level: c.level, programme: c.programme || "", code: c.code,
            title: c.title, units: c.units, rows: rows, send: final, base: l.base || "", sid: l.sid || "", cfg: cf,
            orig: l.way === "finished" && l.orig && l.orig.b64 && !l.orig_sent ? l.orig : null }, c.code + " " + c.level + (final ? " (send)" : " (draft)"), key);
        }).then(function () {
          toast(final ? "📤 In the Outbox: it goes to the PC as soon as the phone reaches it." : "💾 In the Outbox as a draft for the PC.", 4500);
          go("outbox");
        });
      }
      if (key) put("local", l, key).then(draw); else draw();
    });
  };


  /* ---------------------------------- exam questions: theory with marking guide, and CBT (step 2) --------------- */
  var PST = { DRAFT: ["Draft on the PC", "blue"], SUBMITTED: ["✔ With the HOD / Examiner", "ok"], RETURNED: ["⚠ Returned for correction", "bad"],
              APPROVED: ["✔ Approved", "ok"] };
  function pkey(kind, c) { return "paper|" + kind + "|" + [c.session, c.semester, nk(c.code), c.cls || ""].join("|"); }
  function serverPaper(kind, c) {
    return ((S.data && S.data.papers) || []).filter(function (p) {
      return p.kind === kind && p.session === c.session && p.semester === c.semester && nk(p.code) === nk(c.code) && (p.cls || "") === (c.cls || ""); })[0] || null;
  }
  function paperCourses() {
    var d = S.data || {}, cs = (d.courses || []).slice(), have = {};
    cs.forEach(function (c) { have[nk(c.code) + "|" + c.cls] = 1; });
    (S.myCourses || []).forEach(function (c) { if (!have[nk(c.code) + "|" + c.cls]) { have[nk(c.code) + "|" + c.cls] = 1; cs.push(c); } });
    (d.papers || []).forEach(function (p) { if (!have[nk(p.code) + "|" + p.cls]) { have[nk(p.code) + "|" + p.cls] = 1;
      cs.push({ code: p.code, title: p.title, cls: p.cls, level: p.cls, units: p.units, session: p.session, semester: p.semester, topics: [] }); } });
    return cs;
  }
  function locked(sp) { return sp && (sp.status === "SUBMITTED" || sp.status === "APPROVED") && !(S.user && ["admin", "hod", "examiner"].indexOf(S.user.role) >= 0); }
  function pPill(kind, c, locs, ob) {
    var k = pkey(kind, c), sp = serverPaper(kind, c), l = locs[k];
    var w = ob.filter(function (x) { return x.key === k && x.state !== "sent"; });
    if (w.length) return '<span class="pill wait">📤 In the Outbox</span>';
    if (l && l.dirty) return '<span class="pill">✎ On this phone</span>';
    if (sp) { var t = PST[sp.status] || [sp.status, ""]; return '<span class="pill ' + t[1] + '">' + t[0] + "</span>"; }
    return '<span class="pill">Not started</span>';
  }
  /* ---- ↩ Cancel sending: while the HOD has not opened it (or it is still in the Outbox) ---- */
  function unsendHtml(what, okey, srv) {               // srv: the PC copy {id/pid, status, seen}
    return all("outbox").then(function (ob) {
      var w = ob.filter(function (x) { return x.key === okey && x.state !== "sent" && x.data && (x.data.send || x.data.submit); });
      if (w.length) return '<div class="row us-row"><button class="btn small red" data-unsend="' + what + '|0|' + esc(okey) + '">↩ Cancel sending</button><span class="small muted">Still in the Outbox: taken out at once.</span></div>';
      if (!srv || !/SUBMITTED|APPROVED/.test(srv.status)) return "";
      if (!srv.can_unsend && !srv.seen) return "";
      if (srv.seen) return '<div class="row us-row"><span class="small muted">👁 The HOD has opened it: to change it, ask the HOD to return it to you.</span></div>';
      return '<div class="row us-row"><button class="btn small red" data-unsend="' + what + "|" + (srv.id || srv.pid) + "|" + esc(okey) + '">↩ Cancel sending</button><span class="small muted">The HOD has not opened it yet: it comes back to you as a Draft.</span></div>';
    });
  }
  function bindUnsend(after) {
    APP.querySelectorAll("[data-unsend]").forEach(function (b) { b.onclick = function (ev) {
      ev.stopPropagation(); var a = b.getAttribute("data-unsend").split("|"), what = a[0], id = +a[1], okey = a.slice(2).join("|");
      if (!confirm("Cancel sending? It comes back to you as a Draft, to change and send again.")) return;
      all("outbox").then(function (ob) {
        var w = ob.filter(function (x) { return x.key === okey && x.state !== "sent" && x.data && (x.data.send || x.data.submit); });
        if (w.length) return Promise.all(w.map(function (x) { return del("outbox", x.cid); })).then(function () { badge(); toast("↩ Taken out of the Outbox: it was not sent. It is kept on this phone."); });
        var d = S.data || {}, list = what === "sheet" ? (d.saved || []).concat(d.sheets || []) : (d.papers || []);
        list.forEach(function (x) { if ((x.id || x.pid) === id && /SUBMITTED|APPROVED/.test(x.status)) { x.status = "DRAFT"; x.can_unsend = false; } });
        kvSet("data", d);
        return queue("unsend", { what: what, id: id }, "Cancel sending (" + (what === "sheet" ? "result" : what === "cbt" ? "CBT questions" : "theory questions") + ")").then(function () {
          toast("↩ Cancel sending is in the Outbox. If the HOD opens it before the phone reaches the PC, the PC will tell you.", 6000); });
      }).then(function () { if (after) after(); });
    }; });
  }
  SCREENS.exams = function () {
    var cs = paperCourses();
    Promise.all([all("outbox"), tx("local", "readonly", function (s) { return s.getAllKeys(); }), all("local")]).then(function (r) {
      var ob = r[0], locs = {}; r[1].forEach(function (k, i) { locs[k] = r[2][i]; });
      APP.innerHTML = '<h1>🖊 Exam questions</h1><p class="small muted">' + esc((S.data || {}).semester || "") + " semester " + esc((S.data || {}).session || "") +
        '. Write here even without the PC: theory questions with the marking guide, and the objective (CBT) questions. They wait in the Outbox and go to the PC when the phone reaches it.</p>' +
        (cs.length ? cs.map(function (c, i) {
          return '<div class="card"><b>' + esc(c.code) + "</b> " + esc(c.title || "") + '<br><span class="small muted">' + esc(c.cls || c.level || "") + "</span>" +
            '<div class="row" style="justify-content:space-between;margin-top:.5rem"><button class="btn small" data-pp="theory|' + i + '">📝 Theory and marking guide</button>' + pPill("theory", c, locs, ob) + "</div>" +
            '<div class="us-slot" data-uk="theory|' + i + '"></div>' +
            '<div class="row" style="justify-content:space-between;margin-top:.4rem"><button class="btn small" data-pp="cbt|' + i + '">☑ Objective (CBT)</button>' + pPill("cbt", c, locs, ob) + "</div>" +
            '<div class="us-slot" data-uk="cbt|' + i + '"></div>' +
            (function () { var sp = serverPaper("theory", c) || {}, sq = serverPaper("cbt", c) || {};
              return [sp, sq].filter(function (x) { return x.status === "RETURNED" && x.comment; }).map(function (x) {
                return '<div class="note bad small" style="margin:.5rem 0 0">' + (x.kind === "cbt" ? "CBT" : "Theory") + ": " + esc(x.comment) + "</div>"; }).join(""); })() + "</div>";
        }).join("") : '<div class="card">No course yet on this phone. Add your course below (the allocation comes when the phone reaches the PC).</div>') +
        '<details class="card"' + (cs.length ? "" : " open") + '><summary><b>➕ Add a course</b></summary>' +
        '<label class="f">Course code</label><input id="ec-code" list="ec-codes" placeholder="CEC 303" autocapitalize="characters"><datalist id="ec-codes">' +
        ((S.data || {}).curriculum || []).map(function (c) { return '<option value="' + esc(c.code) + '">' + esc(c.title) + "</option>"; }).join("") + "</datalist>" +
        '<label class="f">Course title</label><input id="ec-title"><label class="f">Class</label><select id="ec-cls">' +
        ["ND 1", "ND 2", "HND 1", "HND 2"].map(function (x) { return "<option>" + x + " " + "Civil</option>"; }).join("") + "</select>" +
        '<label class="f">Units</label><input id="ec-u" inputmode="numeric" value="2"><div class="row" style="margin-top:.6rem"><button class="btn small" id="ec-go">Add</button></div></details>';
      $("ec-go").onclick = function () {
        var code = $("ec-code").value.trim().toUpperCase().replace(/^([A-Z]{3})\s*(\d{3})$/, "$1 $2"), d0 = S.data || {};
        if (!code) { toast("Type the course code."); return; }
        var cl = $("ec-cls").value, lv = cl.replace(/ Civil$/, "").replace(/ 1$/, " I").replace(/ 2$/, " II");
        var c = { code: code, title: $("ec-title").value.trim(), cls: cl, level: lv, units: parseInt($("ec-u").value, 10) || 2, session: d0.session, semester: d0.semester, topics: [], mine: true };
        S.myCourses = (S.myCourses || []).filter(function (x) { return !(nk(x.code) === nk(code) && x.cls === cl); }).concat([c]);
        kvSet("mycourses", S.myCourses).then(function () { toast("✔ " + code + " added."); render(); });
      };
      var ecc = $("ec-code"); ecc.onchange = function () { var m = ((S.data || {}).curriculum || []).filter(function (x) { return nk(x.code) === nk(ecc.value); })[0]; if (m && !$("ec-title").value) $("ec-title").value = m.title; };
      APP.querySelectorAll("[data-pp]").forEach(function (b) { b.onclick = function () {
        var a = b.getAttribute("data-pp").split("|"); go("paper", { kind: a[0], c: cs[+a[1]] }); }; });
      Promise.all([].map.call(APP.querySelectorAll(".us-slot"), function (el) { var a = el.getAttribute("data-uk").split("|"), c = cs[+a[1]];
        return unsendHtml(a[0], pkey(a[0], c), serverPaper(a[0], c)).then(function (h) { el.innerHTML = h; }); })).then(function () { bindUnsend(function () { go("exams"); }); });
    });
  };

  function parseCBT(text) {                              // '1. question / A. … B. … / Answer: C' -> questions
    var qs = [], cur = null, lines = String(text || "").replace(/\r/g, "").split("\n");
    lines.forEach(function (ln) {
      var t = ln.trim(); if (!t) return;
      var a = t.match(/^\**\s*(?:correct\s+)?answers?\s*[:.\-]?\s*\**\s*\(?([A-Da-d])\b/i);
      if (a && cur) { cur.ans = "abcd".indexOf(a[1].toLowerCase()); return; }
      var m = t.match(/^\**\s*(?:Q(?:uestion)?\s*)?(\d{1,3})\s*[.):]\s*\**\s*(.*)$/i);
      if (m && (!cur || cur.opts.some(function (o) { return o; }) || !cur.q)) { cur = { q: m[2].replace(/\*\*/g, ""), opts: ["", "", "", ""], ans: null }; qs.push(cur); return; }
      var parts = t.split(/\s(?=\(?[A-Da-d][.)]\s)/), any = false;
      parts.forEach(function (pt) { var o = pt.match(/^\(?([A-Da-d])[.)]\s*(.*)$/); if (o && cur) { cur.opts["abcd".indexOf(o[1].toLowerCase())] = o[2].replace(/\*\*/g, "").trim(); any = true; } });
      if (any) return;
      if (cur && !cur.opts.some(function (o) { return o; })) cur.q = (cur.q + " " + t).trim();
    });
    return qs.filter(function (q) { return q.q || q.opts.some(function (o) { return o; }); });
  }
  function splitTheory(text) {                           // the AI writes the questions, then MARKING GUIDE
    var t = String(text || "").replace(/\r/g, ""), m = t.search(/^\s*[#*]*\s*marking\s+(guide|scheme)\b.*$/im);
    var clean = function (x) { return x.replace(/^\s*[#]+\s*/gm, "").replace(/\*\*/g, "").trim(); };
    if (m < 0) return { body: clean(t), guide: "" };
    return { body: clean(t.slice(0, m)), guide: clean(t.slice(m).replace(/^.*\n/, "")) };
  }
  function ownKey() { var d = S.data || {}; return S.ownAI || (d.ai && d.ai.own) || (d.ai && d.ai.dept) || null; }
  function aiRun(p, kind, code, prog) {
    var own = ownKey();
    if (own) return callAIFix(p, own, prog ? prog.text : null, prog ? prog.ctl : null);
    if (S.online) return api("/api/m/ai", { prompt: p, kind: kind, course: code }, 180000).then(function (j) { if (!j.ok) throw new Error(j.error); return j.text; });
    return Promise.reject(new Error("no connection to the PC, and you have no own AI key. Add your own free key: 👤 My account, 🤖 My own AI key."));
  }

  SCREENS.paper = function () {
    var a = S.arg || {}, c = a.c, kind = a.kind;
    if (!c) return go("exams");
    var key = pkey(kind, c), sp = serverPaper(kind, c), lock = locked(sp);
    getOne("local", key).then(function (l) {
      if (!l || (!l.dirty && sp && l.base !== sp.updated_at)) {
        l = { course: c, kind: kind, base: sp ? sp.updated_at : "", dirty: false, title: (sp && sp.title) || c.title || "",
              body: sp ? sp.body || "" : "", guide: sp ? sp.guide || "" : "",
              questions: sp && sp.questions ? sp.questions.map(function (q) { return { q: q.q, opts: q.opts.slice(), ans: q.ans }; }) : [] };
      }
      if (a.fill) { if (kind === "theory") { l.body = a.fill.body; if (a.fill.guide) l.guide = a.fill.guide; } else l.questions = l.questions.concat(a.fill.questions); l.dirty = true; a.fill = null; put("local", l, key); }
      draw(l);
    });
    function head(l) {
      var t = sp ? PST[sp.status] || [sp.status, ""] : null;
      return '<h1>' + (kind === "theory" ? "📝 Theory questions" : "☑ CBT questions") + '</h1><div class="card"><b>' + esc(c.code) + "</b> " + esc(c.title || "") + '<br><span class="small muted">' + esc(c.cls || c.level || "") + " · " + esc(c.semester) + " semester " + esc(c.session) + "</span>" +
        (t ? '<div style="margin-top:.4rem"><span class="pill ' + t[1] + '">' + t[0] + "</span>" + (sp.updated_at ? ' <span class="small muted">on the PC ' + esc(sp.updated_at.slice(0, 16)) + "</span>" : "") + "</div>" : "") +
        (sp && sp.status === "RETURNED" && sp.comment ? '<div class="note bad" style="margin:.5rem 0 0"><b>To correct:</b> ' + esc(sp.comment) + "</div>" : "") +
        (lock ? '<div class="note" style="margin:.5rem 0 0">This paper is with the HOD / Examiner, so it cannot be changed now. Ask for it to be returned if you must correct it.</div>' : "") +
        '<div style="margin-top:.6rem">' + expBar("pa", function () {
          var t = [c.code + " " + (c.title || ""), (c.cls || c.level || "") + ", " + c.semester + " semester " + c.session];
          if (kind === "theory") {
            var b = $("pa-b") ? $("pa-b").value : l.body, gd = $("pa-g") ? $("pa-g").value : l.guide;
            return { name: c.code + "_questions_and_marking_guide", title: t, blocks: [{ h: "QUESTIONS" }, { p: b }].concat(gd.trim() ? [{ h: "MARKING GUIDE" }, { p: gd }] : []) };
          }
          return { name: c.code + "_CBT_questions", title: t.concat(["OBJECTIVE (CBT) QUESTIONS"]), blocks: [{ table: { cols: ["S/N", "Question", "A", "B", "C", "D", "Answer"],
            rows: (l.questions || []).map(function (q, i) { return [i + 1, q.q || ""].concat(((q.opts || []).concat(["", "", "", ""])).slice(0, 4)).concat([q.ans !== null && q.ans !== undefined && q.ans >= 0 ? "ABCD"[q.ans] : ""]); }) } }], land: true };
        }) + "</div></div>";
    }
    function aiBox(n) {
      return lock ? "" : '<details class="card"><summary><b>✨ Let the AI write ' + (kind === "theory" ? "the questions and the marking guide" : "the questions") + "</b></summary>" +
        '<label class="f">How many questions</label><input id="pa-n" inputmode="numeric" value="' + n + '">' +
        '<label class="f">Topics or anything to add (optional)</label><textarea id="pa-e" rows="2" placeholder="For example: only weeks 1 to 8, include calculations"></textarea>' +
        '<div class="row" style="margin-top:.6rem"><button class="btn" id="pa-ai">✨ Write them</button></div><div id="pa-ao"></div></details>';
    }
    function buttons() {
      return lock ? "" : '<div class="sticky-act"><button class="btn ghost" id="pa-sv">💾 Keep on phone</button><button class="btn ghost" id="pa-dr">💾 Draft to PC</button><button class="btn" id="pa-go">📨 ' + (S.data && S.data.personal ? "Make final" : "Send to HOD") + "</button></div>";
    }
    function draw(l) {
      if (kind === "theory") {
        APP.innerHTML = head(l) + aiBox(6) +
          '<div class="card"><label class="f" style="margin-top:0">Questions</label><p class="small muted" style="margin:.2rem 0">Number them 1. 2. 3. and the parts (a) (b), sub parts (i) (ii). Put the marks in brackets, for example (10 marks).</p>' +
          '<textarea id="pa-b" rows="14"' + (lock ? " readonly" : "") + ' placeholder="1. (a) Define a beam. (4 marks)&#10;(b) Explain two types of supports. (6 marks)">' + esc(l.body) + "</textarea>" +
          '<label class="f">Marking guide</label><p class="small muted" style="margin:.2rem 0">Start each answer with its number: 1(a). … then (b). … or 2. … The PC puts each answer under its question.</p>' +
          '<textarea id="pa-g" rows="12"' + (lock ? " readonly" : "") + ' placeholder="1(a). A beam is a structural member that…&#10;(b) Pinned and roller supports…">' + esc(l.guide) + "</textarea>" +
          '<p class="small muted" id="pa-cnt"></p></div>' + buttons();
        var cnt = function () { var b = $("pa-b").value, n = (b.match(/^\s*(?:Q(?:uestion)?\s*)?\d{1,2}\s*[.)]/gim) || []).length;
          $("pa-cnt").textContent = n + " question(s) typed" + ((S.data || {}).personal ? "" : "") + "."; };
        cnt(); if (!lock) { $("pa-b").oninput = function () { l.body = this.value; l.dirty = true; cnt(); }; $("pa-g").oninput = function () { l.guide = this.value; l.dirty = true; }; }
      } else {
        var qs = l.questions;
        APP.innerHTML = head(l) + aiBox(20) +
          (lock ? "" : '<details class="card"><summary><b>📋 Paste questions</b></summary><p class="small muted">Paste questions in this form: <b>1. question</b>, then <b>A.</b> <b>B.</b> <b>C.</b> <b>D.</b> options, then <b>Answer: B</b>.</p><textarea id="pa-p" rows="8"></textarea><div class="row" style="margin-top:.5rem"><button class="btn small" id="pa-pg">Add them</button></div></details>') +
          '<div class="card"><b>' + qs.length + " question(s)</b>, " + qs.filter(function (q) { return q.ans !== null && q.ans !== undefined && q.ans >= 0; }).length + " with the answer chosen.</div>" +
          qs.map(function (q, i) {
            return '<div class="card"><div class="row" style="justify-content:space-between"><b>' + (i + 1) + ".</b>" + (lock ? "" : '<button class="btn small ghost" data-qd="' + i + '">Remove</button>') + "</div>" +
              '<textarea rows="2" data-qq="' + i + '"' + (lock ? " readonly" : "") + ">" + esc(q.q) + "</textarea>" +
              [0, 1, 2, 3].map(function (j) {
                return '<div class="row" style="margin-top:.3rem;flex-wrap:nowrap"><label style="white-space:nowrap"><input type="radio" name="an' + i + '" data-qa="' + i + '|' + j + '"' + (q.ans === j ? " checked" : "") + (lock ? " disabled" : "") + "> " + "ABCD"[j] + "</label>" +
                  '<input style="flex:1" data-qo="' + i + "|" + j + '" value="' + esc(q.opts[j] || "") + '"' + (lock ? " readonly" : "") + "></div>"; }).join("") + "</div>";
          }).join("") + (lock ? "" : '<div class="row" style="margin:.5rem 0 5rem"><button class="btn ghost" id="pa-add">➕ Add a question</button></div>') + buttons();
        if (!lock) {
          APP.querySelectorAll("[data-qq]").forEach(function (t) { t.oninput = function () { qs[+t.getAttribute("data-qq")].q = t.value; l.dirty = true; }; });
          APP.querySelectorAll("[data-qo]").forEach(function (t) { t.oninput = function () { var x = t.getAttribute("data-qo").split("|"); qs[+x[0]].opts[+x[1]] = t.value; l.dirty = true; }; });
          APP.querySelectorAll("[data-qa]").forEach(function (t) { t.onchange = function () { var x = t.getAttribute("data-qa").split("|"); qs[+x[0]].ans = +x[1]; l.dirty = true; }; });
          APP.querySelectorAll("[data-qd]").forEach(function (b) { b.onclick = function () { qs.splice(+b.getAttribute("data-qd"), 1); l.dirty = true; put("local", l, key).then(function () { draw(l); }); }; });
          $("pa-add").onclick = function () { qs.push({ q: "", opts: ["", "", "", ""], ans: null }); l.dirty = true; put("local", l, key).then(function () { draw(l); window.scrollTo(0, document.body.scrollHeight); }); };
          $("pa-pg").onclick = function () { var got = parseCBT($("pa-p").value); if (!got.length) { toast("No question was found in the text."); return; }
            l.questions = qs.concat(got); l.dirty = true; put("local", l, key).then(function () { toast("✔ " + got.length + " question(s) added."); draw(l); }); };
        }
      }
      if (lock) return;
      $("pa-ai").onclick = function () {
        var n = Math.max(1, Math.min(kind === "cbt" ? 100 : 15, parseInt($("pa-n").value, 10) || 6)), extra = $("pa-e").value.trim();
        var prog = aiProgress($("pa-ao"), kind === "cbt" ? n + " objective questions" : n + " theory questions");
        var p = kind === "theory" ? prompt("theory", c, n, extra) + "\nFormat: number the questions 1. 2. 3., parts (a) (b), marks in brackets like (10 marks). Then a line MARKING GUIDE, then each answer starting with its number like 1(a). or 2." :
          prompt("cbt", c, n, extra) + "\nFormat exactly: '1. question' on one line, then 'A. …', 'B. …', 'C. …', 'D. …' each on its own line, then 'Answer: X'.";
        aiRun(p, kind, c.code, prog).then(function (text) {
          prog.done();
          if (kind === "theory") {
            var sp2 = splitTheory(text);
            if (l.body.trim() && !confirm("Replace the questions and marking guide you have typed with the AI's?")) { $("pa-ao").innerHTML = ""; return; }
            l.body = sp2.body; l.guide = sp2.guide;
          } else {
            var got = parseCBT(text); if (!got.length) throw new Error("the AI's answer had no question in the expected form. Try again.");
            l.questions = l.questions.concat(got); toast("✔ " + got.length + " question(s) added. Check each one.", 5000);
          }
          l.dirty = true; return put("local", l, key).then(function () { draw(l); });
        }).catch(function (e) { prog.fail(); $("pa-ao").innerHTML = '<div class="note bad">⚠ ' + esc(e.message || e) + "</div>"; });
      };
      function send(submit) {
        if (kind === "theory") {
          l.body = $("pa-b").value; l.guide = $("pa-g").value;
          if (!l.body.trim()) { toast("Type the questions first."); return; }
          if (submit && !l.guide.trim() && !confirm("There is no marking guide. Send the questions without it?")) return;
        } else {
          l.questions = l.questions.filter(function (q) { return (q.q || "").trim() || q.opts.some(function (o) { return (o || "").trim(); }); });
          if (!l.questions.length) { toast("Add the questions first."); return; }
          var noAns = l.questions.filter(function (q) { return q.ans === null || q.ans === undefined || q.ans < 0; }).length;
          if (submit && noAns && !confirm(noAns + " question(s) have no answer chosen. Send anyway?")) return;
        }
        if (submit && !confirm("Send " + c.code + (kind === "theory" ? " theory questions and marking guide" : " CBT questions") + " to the HOD / Examiner? After that they cannot be changed unless returned.")) return;
        l.dirty = false;
        var data = { session: c.session, semester: c.semester, code: c.code, cls: c.cls || "", title: c.title || "", units: c.units || 2, submit: !!submit, base: l.base || "" };
        if (kind === "theory") { data.body = l.body; data.guide = l.guide; } else data.questions = l.questions;
        put("local", l, key).then(function () {
          return queue(kind === "theory" ? "exam" : "cbt", data, c.code + (kind === "theory" ? " theory" : " CBT") + (submit ? " (send)" : " (draft)"), key);
        }).then(function () { toast(submit ? "📤 In the Outbox: it goes to the HOD when the phone reaches the PC." : "💾 In the Outbox as a draft for the PC.", 4500); go("outbox"); });
      }
      $("pa-sv").onclick = function () { if (kind === "theory") { l.body = $("pa-b").value; l.guide = $("pa-g").value; } l.dirty = true; put("local", l, key).then(function () { toast("Kept on this phone."); }); };
      $("pa-dr").onclick = function () { send(false); };
      $("pa-go").onclick = function () { send(true); };
    }
  };

  /* ---------------------------------- PDF, Word and Excel made on the phone (the three exports rule) ------------ */
  var EXP = {};                                          // id -> function returning the document's spec
  function expBar(id, fn, label) {
    EXP[id] = fn;
    return '<div class="expbar"><span class="small muted">' + esc(label || "Save or share") + ':</span>' +
      '<button class="btn small ghost" data-xf="pdf" data-xi="' + id + '">PDF</button><button class="btn small ghost" data-xf="docx" data-xi="' + id + '">Word</button>' +
      '<button class="btn small ghost" data-xf="xlsx" data-xi="' + id + '">Excel</button><button class="btn small wa" data-xf="all" data-xi="' + id + '">📲 All three</button></div>';
  }
  APP.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("[data-xf]"); if (!b) return;
    e.preventDefault();
    var fn = EXP[b.getAttribute("data-xi")]; if (!fn) return;
    var got = fn(); if (!got) return;                    // null: the screen already said why (nothing selected, ...)
    var specs = [].concat(got), f = b.getAttribute("data-xf"), fmts = f === "all" ? ["pdf", "docx", "xlsx"] : [f];
    if (!specs.length) { toast("Nothing to export."); return; }
    toast("Making " + (specs.length * fmts.length > 1 ? specs.length * fmts.length + " files" : "the file") + "…", 8000);
    var jobs = []; specs.forEach(function (sp) { fmts.forEach(function (x) { jobs.push([sp, x]); }); });
    jobs.reduce(function (pr, j) { return pr.then(function (acc) { return makeFile(j[0], j[1]).then(function (o) { acc.push(o); return acc; }); }); }, Promise.resolve([]))
      .then(function (files) { giveFiles(files, specs.length > 1 ? specs.length + " results" : specs[0].title.join("\n")); }, function (er) { toast("⚠ Could not make the file: " + (er.message || er), 6000); });
  });
  /* Print view: the result on screen as it prints; Print gives the PDF to the phone's printer (or the browser's Print) */
  function printView(spec) {
    var old = document.getElementById("pv"); if (old) old.remove();
    var d = S.data || {}, w = document.createElement("div"); w.id = "pv";
    var head = [plain(d.inst || "").toUpperCase(), plain(d.dept || "")].filter(function (x) { return x; });
    spec.title.forEach(function (t) { if (head.indexOf(plain(t)) < 0) head.push(plain(t)); });
    w.innerHTML = '<div class="pv-bar"><button class="btn small gold" id="pv-p">🖨 Print / Save as PDF</button><button class="btn small ghost" id="pv-x">✕ Close</button></div><div class="pv-page">' +
      head.map(function (t, i) { return '<div class="pv-h' + (i < 2 ? " big" : "") + '">' + esc(t) + "</div>"; }).join("") +
      spec.blocks.map(function (b) { return (b.h ? "<h3>" + esc(plain(b.h)) + "</h3>" : "") + (b.p !== undefined ? "<p>" + esc(plain(b.p)) + "</p>" : "") +
        (b.table ? "<table><tr>" + b.table.cols.map(function (c2) { return "<th>" + esc(plain(c2)) + "</th>"; }).join("") + "</tr>" + b.table.rows.map(function (r) { return "<tr>" + r.map(function (v) { return "<td>" + esc(plain(v)) + "</td>"; }).join("") + "</tr>"; }).join("") + "</table>" : ""); }).join("") +
      (spec.sign ? '<div class="pv-sign"><img src="' + spec.sign.img + '" alt=""><div>' + esc(spec.sign.label) + ": " + esc(spec.sign.name) + "</div></div>" : "") + "</div>";
    document.body.appendChild(w); document.body.classList.add("pv-on"); window.scrollTo(0, 0);
    $("pv-x").onclick = function () { w.remove(); document.body.classList.remove("pv-on"); };
    $("pv-p").onclick = function () {
      if (BRIDGE && BRIDGE.shareFiles) { toast("Making the PDF… choose Print in the list that opens.", 6000); makeFile(spec, "pdf").then(function (f) { giveFiles([f], "Print"); }); }
      else window.print();
    };
  }
  var MIME = { pdf: "application/pdf", docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
               xlsx: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" };
  function plain(t) { return String(t == null ? "" : t).replace(/[\u{1F300}-\u{1FAFF}☀-➿️]/gu, "").replace(/\*\*/g, ""); }
  function safeName(t) { return String(t || "TOPS").replace(/[^\w]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 70) || "TOPS"; }
  function b64ToBlob(b64, mime) { var bin = atob(b64), a = new Uint8Array(bin.length); for (var i = 0; i < bin.length; i++) a[i] = bin.charCodeAt(i); return new Blob([a], { type: mime }); }
  function heads(spec) {
    var d = S.data || {};
    return [plain(d.inst || "").toUpperCase(), plain(d.dept || "")].filter(function (x) { return x; }).concat(spec.title.map(plain));
  }
  function sigSize(spec) {
    if (!spec.sign || !spec.sign.img || spec._sig) return Promise.resolve();
    return new Promise(function (res) { var im = new Image(); im.onload = function () { spec._sig = { w: im.width, h: im.height }; res(); }; im.onerror = function () { spec.sign = null; res(); }; im.src = spec.sign.img; });
  }
  function makeOfficial(spec, fmt) {
    var parts = spec.parts || [spec], name = safeName(spec.name) + "." + fmt;
    var sigs = []; parts.forEach(function (p_) { var sg = p_.official.sign; [sg.lec.img, sg.hod.img].forEach(function (u) { if (u && sigs.indexOf(u) < 0) sigs.push(u); }); });
    return logoUri().then(function (logo) {
      return Promise.all([imgSize(logo)].concat(sigs.map(imgSize))).then(function (sz) {
        var size = {}; if (logo) size[logo] = sz[0]; sigs.forEach(function (u, i) { size[u] = sz[i + 1]; });
        if (fmt === "xlsx") return offXlsx(parts, name);
        if (fmt === "docx") return offDocx(parts, name, logo, size);
        return offPdf(parts, name, logo, size);
      });
    });
  }
  function offHead(o) {
    var top = ["S/N", "Matric No.", "Student Name"], r2 = ["", "", ""];
    if (o.ca.length) { top.push("CA"); for (var i = 1; i < o.ca.length; i++) top.push(""); r2 = r2.concat(o.ca); }
    if (o.ex.length) { top.push("Exam"); for (var j = 1; j < o.ex.length; j++) top.push(""); r2 = r2.concat(o.ex); }
    top = top.concat(o.tail); r2 = r2.concat(o.tail.map(function () { return ""; }));
    return { top: top, r2: r2, two: !!(o.ca.length || o.ex.length) };
  }
  function offPdf(parts, name, logo, size) {
    return (window.jspdf ? Promise.resolve() : loadScript("jspdf.min.js")).then(function () { return window.jspdf.jsPDF.API.autoTable ? null : loadScript("jspdf.autotable.min.js"); }).then(function () {
      var pdf = new window.jspdf.jsPDF({ orientation: "portrait", unit: "mm", format: "a4" }), W = pdf.internal.pageSize.getWidth(), H = pdf.internal.pageSize.getHeight(), M = 14;
      parts.forEach(function (sp, pi) {
        var o = sp.official, y = 12; if (pi) pdf.addPage();
        if (logo) try { pdf.addImage(logo, "PNG", M, y, 24, 24); } catch (e) {}
        var x = M + (logo ? 30 : 0); pdf.setTextColor(0);
        pdf.setFont("times", "bold"); pdf.setFontSize(16); pdf.text(plain(o.title), x, y + 6);
        pdf.setFontSize(12); o.lines.forEach(function (t, i) { pdf.text(plain(t), x, y + 12 + i * 5.1); });
        y = Math.max(y + 27, y + 12 + o.lines.length * 5.1) + 3;
        var h = offHead(o), nc = h.top.length, nsc = o.ca.length + o.ex.length, extra = o.tail.length - 1;
        var head = h.two ? [h.top.map(function (t, i) {
            if (i < 3 || i >= 3 + nsc) return { content: t, rowSpan: 2 };
            if (i === 3 && o.ca.length) return { content: "CA", colSpan: o.ca.length };
            if (i === 3 + o.ca.length && o.ex.length) return { content: "Exam", colSpan: o.ex.length };
            return null; }).filter(function (c) { return c; }), o.ca.concat(o.ex)] : [h.top];
        var cw = {}; if (nsc) { cw[0] = { cellWidth: 12 }; cw[1] = { cellWidth: 27.5 }; cw[2] = { cellWidth: 71 - 15 * extra, halign: "left" }; for (var k = 3; k < 3 + nsc; k++) cw[k] = { cellWidth: 13.5, fontStyle: "bold" }; cw[3 + nsc] = { cellWidth: 19.5, fontStyle: "bold" }; if (extra) cw[4 + nsc] = { cellWidth: 15 }; }
        else { cw[0] = { cellWidth: 14 }; cw[1] = { cellWidth: 34 }; cw[2] = { cellWidth: 95 - 20 * extra, halign: "left" }; cw[3] = { cellWidth: 30, fontStyle: "bold" }; if (extra) cw[4] = { cellWidth: 20 }; }
        var table = function (body, startY) {
          pdf.autoTable({ startY: startY, head: head, body: body, theme: "grid", margin: { left: M, right: M }, showHead: "firstPage",
            styles: { font: "times", fontSize: 10, textColor: 0, lineColor: 0, lineWidth: 0.2, halign: "center", valign: "middle", cellPadding: 0.7 },
            headStyles: { fillColor: [255, 255, 255], textColor: 0, fontStyle: "bold", fontSize: 10.5 }, columnStyles: cw });
          return pdf.lastAutoTable.finalY;
        };
        y = table(o.body, y);
        if (o.rer.length) { if (y + 30 > H - 14) { pdf.addPage(); y = 14; } y += 7; pdf.setFont("times", "bold"); pdf.setFontSize(12); pdf.text("RERUNNERS", W / 2, y, { align: "center" }); y = table(o.rer, y + 3); }
        // Lecturer's and HOD's Sign/Date, the signature standing on the date
        y += 8; if (y + 26 > H - 10) { pdf.addPage(); y = 20; }
        var sg = o.sign, line = function (who, x0) {
          var s_ = sg[who], lab = (who === "lec" ? "Lecturer’s Sign/Date: " : "HOD’s Sign/Date: "), dt = s_.date || (who === "lec" ? "…………….." : "………………");
          pdf.setFont("times", "bold"); pdf.setFontSize(11.5);
          var lw = pdf.getTextWidth(lab), dw = pdf.getTextWidth(dt);
          if (s_.img && size[s_.img]) { var z = size[s_.img], sw = Math.min(40, 13.5 * z.w / z.h), sh = sw * z.h / z.w; try { pdf.addImage(s_.img, "PNG", x0 + lw + dw / 2 - sw / 2, y + 14 - sh, sw, sh); } catch (e) {} }
          pdf.text(lab + dt, x0, y + 17);
        };
        line("lec", M + 2); line("hod", M + 76);
      });
      var wm = wmNow();
      if (wm) for (var pgi = 1; pgi <= pdf.getNumberOfPages(); pgi++) {
        pdf.setPage(pgi); try { pdf.setGState(new pdf.GState({ opacity: 0.1 })); } catch (e) {}
        pdf.setTextColor(140); pdf.setFont("helvetica", "bold");
        pdf.setFontSize(Math.max(14, Math.min(60, Math.min(W, H) * 1.05 / Math.max(0.1, pdf.getStringUnitWidth(wm) / pdf.internal.scaleFactor))));
        pdf.text(wm, W / 2, H / 2, { align: "center", angle: 35, baseline: "middle" });
        try { pdf.setGState(new pdf.GState({ opacity: 1 })); } catch (e) {} pdf.setTextColor(0);
      }
      return { name: name, mime: MIME.pdf, b64: pdf.output("datauristring").split(",")[1] };
    });
  }
  function offXlsx(parts, name) {
    return (window.XLSX ? Promise.resolve() : loadScript("xlsx.min.js")).then(function () {
      var wb = XLSX.utils.book_new(), used = {};
      parts.forEach(function (sp) {
        var o = sp.official, h = offHead(o), aoa = [[plain(o.title)]].concat(o.lines.map(function (t) { return [plain(t)]; })), merges = [], nc = h.top.length;
        aoa.push([]); var r0 = aoa.length; aoa.push(h.top);
        if (h.two) { aoa.push(h.r2); [0, 1, 2].concat(o.tail.map(function (t, i) { return 3 + o.ca.length + o.ex.length + i; })).forEach(function (c) { merges.push({ s: { r: r0, c: c }, e: { r: r0 + 1, c: c } }); });
          if (o.ca.length > 1) merges.push({ s: { r: r0, c: 3 }, e: { r: r0, c: 2 + o.ca.length } });
          if (o.ex.length > 1) merges.push({ s: { r: r0, c: 3 + o.ca.length }, e: { r: r0, c: 2 + o.ca.length + o.ex.length } }); }
        var num = function (row) { return row.map(function (v, i) { return i >= 3 && v !== "" && !isNaN(Number(v)) ? Number(v) : v; }); };
        o.body.forEach(function (r) { aoa.push(num(r)); });
        if (o.rer.length) { aoa.push([]); aoa.push(["RERUNNERS"]); o.rer.forEach(function (r) { aoa.push(num(r)); }); }
        aoa.push([]); aoa.push(["Lecturer’s Sign/Date: " + (o.sign.lec.date || "") + (o.sign.lec.img ? " (signed)" : ""), "", "", "", "HOD’s Sign/Date: " + (o.sign.hod.date || "") + (o.sign.hod.img ? " (signed)" : "")]);
        for (var i = 0; i <= o.lines.length; i++) merges.push({ s: { r: i, c: 0 }, e: { r: i, c: nc - 1 } });
        var ws = XLSX.utils.aoa_to_sheet(aoa); ws["!merges"] = merges;
        ws["!cols"] = [{ wch: 5 }, { wch: 13 }, { wch: 34 }].concat(h.top.slice(3).map(function () { return { wch: 8 }; }));
        var sn = (sp.name.split("_")[0] || "Result").slice(0, 28), k = sn, n = 2; while (used[k]) k = sn.slice(0, 26) + " " + n++; used[k] = 1;
        XLSX.utils.book_append_sheet(wb, ws, k);
      });
      return { name: name, mime: MIME.xlsx, b64: XLSX.write(wb, { type: "base64", bookType: "xlsx" }) };
    });
  }
  function offDocx(parts, name, logo, size) {
    return (window.JSZip ? Promise.resolve() : loadScript("jszip.min.js")).then(function () {
      var x = function (t) { return esc(plain(t)); }, media = [], rels = "", nImg = 0;
      var img = function (uri, cxMm, cyMm) {                  // a picture in the text, from a data URI
        var id = "rIdImg" + (++nImg); media.push({ id: id, file: "img" + nImg + ".png", b64: uri.split(",")[1] });
        var cx = Math.round(cxMm * 36000), cy = Math.round(cyMm * 36000);
        return '<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="' + cx + '" cy="' + cy + '"/><wp:docPr id="' + nImg + '" name="Picture ' + nImg + '"/>' +
          '<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">' +
          '<pic:nvPicPr><pic:cNvPr id="' + nImg + '" name="p' + nImg + '.png"/><pic:cNvPicPr/></pic:nvPicPr><pic:blipFill><a:blip r:embed="' + id + '"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>' +
          '<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="' + cx + '" cy="' + cy + '"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>'; };
      var run = function (t, b, sz) { return '<w:r><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman"/>' + (b ? "<w:b/>" : "") + '<w:sz w:val="' + sz + '"/></w:rPr><w:t xml:space="preserve">' + x(t) + "</w:t></w:r>"; };
      var p = function (inner, jc, after) { return "<w:p><w:pPr>" + (jc ? '<w:jc w:val="' + jc + '"/>' : "") + '<w:spacing w:before="0" w:after="' + (after || 0) + '"/></w:pPr>' + inner + "</w:p>"; };
      var noB = '<w:tblBorders>' + ["top", "left", "bottom", "right", "insideH", "insideV"].map(function (k) { return "<w:" + k + ' w:val="nil"/>'; }).join("") + "</w:tblBorders>";
      var allB = '<w:tblBorders>' + ["top", "left", "bottom", "right", "insideH", "insideV"].map(function (k) { return "<w:" + k + ' w:val="single" w:sz="6" w:color="000000"/>'; }).join("") + "</w:tblBorders>";
      var body = "";
      parts.forEach(function (sp, pi) {
        var o = sp.official, h = offHead(o), nsc = o.ca.length + o.ex.length, extra = o.tail.length - 1;
        if (pi) body += '<w:p><w:r><w:br w:type="page"/></w:r></w:p>';
        body += '<w:tbl><w:tblPr><w:tblW w:w="9900" w:type="dxa"/><w:tblLayout w:type="fixed"/>' + noB + '</w:tblPr><w:tblGrid><w:gridCol w:w="1700"/><w:gridCol w:w="8200"/></w:tblGrid><w:tr>' +
          '<w:tc><w:tcPr><w:tcW w:w="1700" w:type="dxa"/></w:tcPr>' + p(logo ? img(logo, 24, 24) : "") + "</w:tc>" +
          '<w:tc><w:tcPr><w:tcW w:w="8200" w:type="dxa"/><w:vAlign w:val="center"/></w:tcPr>' + p(run(o.title, 1, 32), "", 40) + o.lines.map(function (t) { return p(run(t, 1, 24)); }).join("") + "</w:tc></w:tr></w:tbl>" + p("", "", 120);
        var ws = nsc ? [680, 1560, 4030 - 850 * extra, ].concat(Array(nsc).fill(765)).concat([1100]).concat(extra ? [850] : []) : [800, 1930, 5400 - 1130 * extra, 1700].concat(extra ? [1130] : []);
        var tw = ws.reduce(function (a, b) { return a + b; }, 0);
        var cell = function (t, i, o2) { o2 = o2 || {}; return '<w:tc><w:tcPr><w:tcW w:w="' + (o2.w || ws[i]) + '" w:type="dxa"/>' + (o2.span ? '<w:gridSpan w:val="' + o2.span + '"/>' : "") + (o2.vm ? '<w:vMerge' + (o2.vm === "r" ? ' w:val="restart"' : "") + "/>" : "") + '<w:vAlign w:val="center"/></w:tcPr>' +
          p(run(t, o2.b, o2.sz || 20), i === 2 && !o2.head ? "left" : "center") + "</w:tc>"; };
        var tbl = function (rows) {
          var out = '<w:tbl><w:tblPr><w:tblW w:w="' + tw + '" w:type="dxa"/><w:jc w:val="center"/><w:tblLayout w:type="fixed"/>' + allB + '<w:tblCellMar><w:left w:w="50" w:type="dxa"/><w:right w:w="50" w:type="dxa"/></w:tblCellMar></w:tblPr><w:tblGrid>' + ws.map(function (w) { return '<w:gridCol w:w="' + w + '"/>'; }).join("") + "</w:tblGrid>";
          if (h.two) {
            out += "<w:tr>" + [0, 1, 2].map(function (i) { return cell(h.top[i], i, { b: 1, vm: "r", head: 1, sz: 21 }); }).join("");
            if (o.ca.length) out += cell("CA", 3, { b: 1, span: o.ca.length, w: 765 * o.ca.length, head: 1, sz: 21 });
            if (o.ex.length) out += cell("Exam", 3 + o.ca.length, { b: 1, span: o.ex.length, w: 765 * o.ex.length, head: 1, sz: 21 });
            out += o.tail.map(function (t, i) { return cell(t, 3 + nsc + i, { b: 1, vm: "r", head: 1, sz: 21 }); }).join("") + "</w:tr><w:tr>" +
              [0, 1, 2].map(function (i) { return cell("", i, { vm: "c", head: 1 }); }).join("") + o.ca.concat(o.ex).map(function (t, i) { return cell(t, 3 + i, { b: 1, head: 1, sz: 21 }); }).join("") +
              o.tail.map(function (t, i) { return cell("", 3 + nsc + i, { vm: "c", head: 1 }); }).join("") + "</w:tr>";
          } else out += "<w:tr>" + h.top.map(function (t, i) { return cell(t, i, { b: 1, head: 1, sz: 21 }); }).join("") + "</w:tr>";
          rows.forEach(function (r) { out += "<w:tr>" + r.map(function (v, i) { return cell(v, i, { b: i >= 3 && i < 4 + nsc }); }).join("") + "</w:tr>"; });
          return out + "</w:tbl>";
        };
        body += tbl(o.body);
        if (o.rer.length) body += p("", "", 120) + p(run("RERUNNERS", 1, 24), "center", 60) + tbl(o.rer);
        body += p("", "", 200);
        var sgn = function (who) { var s_ = o.sign[who], lab = who === "lec" ? "Lecturer’s Sign/Date: " : "HOD’s Sign/Date: ", dt = s_.date || (who === "lec" ? "…………….." : "………………");
          var pic = ""; if (s_.img && size[s_.img]) { var z = size[s_.img], sw = Math.min(40, 13.5 * z.w / z.h); pic = p('<w:r><w:t xml:space="preserve">' + (who === "lec" ? "                              " : "                         ") + "</w:t></w:r>" + img(s_.img, sw, sw * z.h / z.w)); }
          return pic + p(run(lab + dt, 1, 23)); };
        body += '<w:tbl><w:tblPr><w:tblW w:w="9900" w:type="dxa"/><w:tblLayout w:type="fixed"/>' + noB + '</w:tblPr><w:tblGrid><w:gridCol w:w="4200"/><w:gridCol w:w="5700"/></w:tblGrid><w:tr>' +
          '<w:tc><w:tcPr><w:tcW w:w="4200" w:type="dxa"/><w:vAlign w:val="bottom"/></w:tcPr>' + sgn("lec") + '</w:tc><w:tc><w:tcPr><w:tcW w:w="5700" w:type="dxa"/><w:vAlign w:val="bottom"/></w:tcPr>' + sgn("hod") + "</w:tc></w:tr></w:tbl>";
      });
      var wm = wmNow();
      var doc = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"><w:body>' + body +
        "<w:sectPr>" + (wm ? '<w:headerReference w:type="default" r:id="rIdWm"/>' : "") + '<w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="720" w:right="850" w:bottom="720" w:left="850" w:header="400" w:footer="400" w:gutter="0"/></w:sectPr></w:body></w:document>';
      var z = new JSZip();
      z.file("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Default Extension="png" ContentType="image/png"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>' + (wm ? '<Override PartName="/word/header1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>' : "") + "</Types>");
      z.file("_rels/.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>');
      z.file("word/document.xml", doc);
      media.forEach(function (m) { rels += '<Relationship Id="' + m.id + '" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/' + m.file + '"/>'; z.file("word/media/" + m.file, m.b64, { base64: true }); });
      if (wm) { rels += '<Relationship Id="rIdWm" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="header1.xml"/>'; z.file("word/header1.xml", wmHeaderXml(wm)); }
      z.file("word/_rels/document.xml.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + rels + "</Relationships>");
      return z.generateAsync({ type: "base64" }).then(function (b) { return { name: name, mime: MIME.docx, b64: b }; });
    });
  }
  function wmHeaderXml(wm) { var ww = Math.min(520, 18 * wm.length + 40); return '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office" xmlns:w10="urn:schemas-microsoft-com:office:word" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">' +
          '<w:p><w:r><w:pict><v:shapetype id="_x0000_t136" coordsize="21600,21600" o:spt="136" adj="10800" path="m@7,l@8,m@5,21600l@6,21600e"><v:formulas><v:f eqn="sum #0 0 10800"/><v:f eqn="prod #0 2 1"/><v:f eqn="sum 21600 0 @1"/><v:f eqn="sum 0 0 @2"/><v:f eqn="sum 21600 0 @3"/><v:f eqn="if @0 @3 0"/><v:f eqn="if @0 21600 @1"/><v:f eqn="if @0 0 @2"/><v:f eqn="if @0 @4 21600"/><v:f eqn="mid @5 @6"/><v:f eqn="mid @8 @5"/><v:f eqn="mid @7 @8"/><v:f eqn="mid @6 @7"/><v:f eqn="sum @6 0 @5"/></v:formulas><v:path textpathok="t" o:connecttype="custom" o:connectlocs="@9,0;@10,10800;@11,21600;@12,10800" o:connectangles="270,180,90,0"/><v:textpath on="t" fitshape="t"/><o:lock v:ext="edit" text="t" shapetype="t"/></v:shapetype>' +
          '<v:shape id="TOPSWatermark" type="#_x0000_t136" style="position:absolute;margin-left:0;margin-top:0;width:' + ww + 'pt;height:' + Math.max(40, Math.round(ww / 8)) + 'pt;rotation:315;z-index:-251654144;mso-position-horizontal:center;mso-position-horizontal-relative:margin;mso-position-vertical:center;mso-position-vertical-relative:margin" fillcolor="#bfbfbf" stroked="f"><v:fill opacity=".35"/><v:textpath style="font-family:&quot;Arial&quot;;font-size:1pt" string="' + esc(wm) + '"/><w10:wrap anchorx="margin" anchory="margin"/></v:shape></w:pict></w:r></w:p></w:hdr>'; }
  function wmNow() { var w = (S.data || {}).wm; if (w && w.on === false) return ""; return String((w && w.text) || "CIVIL ENGINEERING DEPARTMENT").replace(/\s+/g, " ").trim().slice(0, 60); }
  function makeFile(spec, fmt) { return sigSize(spec).then(function () { return makeFile2(spec, fmt); }); }
  var LOGO = null;
  function logoUri() {
    if (LOGO) return Promise.resolve(LOGO);
    var d = S.data || {};
    if (d.logo) { LOGO = d.logo; return Promise.resolve(LOGO); }
    return fetch("logo.png").then(function (r) { return r.blob(); }).then(function (b) { return new Promise(function (ok) { var fr = new FileReader(); fr.onload = function () { LOGO = fr.result; ok(LOGO); }; fr.onerror = function () { ok(""); }; fr.readAsDataURL(b); }); }).catch(function () { return ""; });
  }
  function imgSize(uri) { return uri ? new Promise(function (ok) { var im = new Image(); im.onload = function () { ok({ w: im.width, h: im.height }); }; im.onerror = function () { ok(null); }; im.src = uri; }) : Promise.resolve(null); }
  function makeFile2(spec, fmt) {
    if (spec.official || spec.parts) return makeOfficial(spec, fmt);
    var name = safeName(spec.name) + "." + fmt, note = "Made on the phone" + (spec.asAt ? ", from the last update of " + spec.asAt : "") + ".";
    if (fmt === "xlsx") return (window.XLSX ? Promise.resolve() : loadScript("xlsx.min.js")).then(function () {
      var aoa = heads(spec).map(function (h) { return [h]; }), widths = [];
      aoa.push([]);
      spec.blocks.forEach(function (bl) {
        if (bl.h) aoa.push([plain(bl.h)]);
        if (bl.p !== undefined) String(bl.p).split("\n").forEach(function (ln) { aoa.push([plain(ln)]); });
        if (bl.table) {
          aoa.push(bl.table.cols.map(plain));
          bl.table.rows.forEach(function (r) { aoa.push(r.map(function (v) { return typeof v === "number" ? v : plain(v); })); });
          bl.table.cols.forEach(function (c, i) { var w = Math.max(String(c).length, ...bl.table.rows.map(function (r) { return String(r[i] == null ? "" : r[i]).length; })); widths[i] = Math.min(60, Math.max(widths[i] || 6, w + 2)); });
        }
        if (bl.foot) aoa.push([plain(bl.foot)]);
        aoa.push([]);
      });
      if (spec.sign) aoa.push([spec.sign.label + ": " + spec.sign.name + " (signed, the signature is on the PDF and the Word copy)"]);
      aoa.push([note]);
      var ws = XLSX.utils.aoa_to_sheet(aoa); ws["!cols"] = (widths.length ? widths : [100]).map(function (w) { return { wch: w }; });
      var wb = XLSX.utils.book_new(); XLSX.utils.book_append_sheet(wb, ws, "TOPS");
      return { name: name, mime: MIME.xlsx, b64: XLSX.write(wb, { type: "base64", bookType: "xlsx" }) };
    });
    if (fmt === "docx") return (window.JSZip ? Promise.resolve() : loadScript("jszip.min.js")).then(function () {
      var x = function (t) { return esc(plain(t)); }, land = !!spec.land;
      var run = function (t, b, sz) { return '<w:r><w:rPr>' + (b ? "<w:b/>" : "") + '<w:sz w:val="' + (sz || 22) + '"/></w:rPr><w:t xml:space="preserve">' + x(t) + "</w:t></w:r>"; };
      var para = function (t, o) { o = o || {}; return "<w:p><w:pPr>" + (o.c ? '<w:jc w:val="center"/>' : "") + '<w:spacing w:after="' + (o.after == null ? 80 : o.after) + '"/></w:pPr>' + run(t, o.b, o.sz) + "</w:p>"; };
      var body = heads(spec).map(function (h, i) { return para(h, { c: 1, b: 1, sz: i === 0 ? 28 : 24, after: 40 }); }).join("") + para("", {});
      var full = land ? 15400 : 10400;
      spec.blocks.forEach(function (bl) {
        if (bl.h) body += para(bl.h, { b: 1, sz: 24 });
        if (bl.p !== undefined) String(bl.p).split("\n").forEach(function (ln) { body += para(ln, {}); });
        if (bl.table) {
          var n = bl.table.cols.length, fs = n > 14 ? 14 : n > 9 ? 16 : 20;
          var wt = bl.table.cols.map(function (c) { return /^s\/?n$/i.test(c) ? 0.6 : /^(name|full name|title|course name|remark|lecturer|note|courses|question)$/i.test(c) ? 4 : /matric|sent|course|class/i.test(c) ? 2.2 : 1; });
          var tot = wt.reduce(function (a, b) { return a + b; }, 0), ws_ = wt.map(function (w) { return Math.floor(full * w / tot); });
          var cell = function (t, i, b) { return '<w:tc><w:tcPr><w:tcW w:w="' + ws_[i] + '" w:type="dxa"/></w:tcPr><w:p><w:pPr><w:spacing w:after="0"/></w:pPr>' + run(t, b, fs) + "</w:p></w:tc>"; };
          body += '<w:tbl><w:tblPr><w:tblW w:w="' + full + '" w:type="dxa"/><w:tblLayout w:type="fixed"/><w:tblBorders>' + ["top", "left", "bottom", "right", "insideH", "insideV"].map(function (k) { return "<w:" + k + ' w:val="single" w:sz="4" w:color="000000"/>'; }).join("") +
            "</w:tblBorders></w:tblPr><w:tblGrid>" + ws_.map(function (w) { return '<w:gridCol w:w="' + w + '"/>'; }).join("") + "</w:tblGrid>" +
            '<w:tr><w:trPr><w:tblHeader/></w:trPr>' + bl.table.cols.map(function (c, i) { return cell(c, i, true); }).join("") + "</w:tr>" +
            bl.table.rows.map(function (r) { return "<w:tr>" + r.map(function (v, i) { return cell(v, i, false); }).join("") + "</w:tr>"; }).join("") + "</w:tbl>" + para("", {});
        }
        if (bl.foot) body += para(bl.foot, { b: 1 });
      });
      var rels = "";
      if (spec.sign && spec._sig) {
        var cxw = 1600000, cyh = Math.round(cxw * spec._sig.h / spec._sig.w);
        if (cyh > 640000) { cxw = Math.round(cxw * 640000 / cyh); cyh = 640000; }
        body += para(spec.sign.label + ":", { b: 1, after: 0 }) +
          '<w:p><w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="' + cxw + '" cy="' + cyh + '"/><wp:docPr id="1" name="Signature"/>' +
          '<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">' +
          '<pic:nvPicPr><pic:cNvPr id="1" name="sig.png"/><pic:cNvPicPr/></pic:nvPicPr><pic:blipFill><a:blip r:embed="rIdSig"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>' +
          '<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="' + cxw + '" cy="' + cyh + '"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>' +
          para(spec.sign.name, { b: 1 });
        rels = '<Relationship Id="rIdSig" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/sig.png"/>';
      }
      body += para(note, { sz: 16 });
      var pg = land ? '<w:pgSz w:w="16838" w:h="11906" w:orient="landscape"/>' : '<w:pgSz w:w="11906" w:h="16838"/>';
      var wm = wmNow(), hdrRef = "";
      if (wm) { rels += '<Relationship Id="rIdWm" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="header1.xml"/>'; hdrRef = '<w:headerReference w:type="default" r:id="rIdWm"/>'; }
      var doc = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"><w:body>' + body +
        "<w:sectPr>" + hdrRef + pg + '<w:pgMar w:top="720" w:right="720" w:bottom="720" w:left="720" w:header="400" w:footer="400" w:gutter="0"/></w:sectPr></w:body></w:document>';
      var z = new JSZip();
      z.file("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Default Extension="png" ContentType="image/png"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>' + (wm ? '<Override PartName="/word/header1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>' : "") + "</Types>");
      z.file("_rels/.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>');
      z.file("word/document.xml", doc);
      if (wm) {
        var ww = Math.min(520, 18 * wm.length + 40);
        z.file("word/header1.xml", wmHeaderXml(wm));
      }
      if (rels) { z.file("word/_rels/document.xml.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + rels + "</Relationships>");
        if (rels.indexOf("rIdSig") >= 0) z.file("word/media/sig.png", spec.sign.img.split(",")[1], { base64: true }); }
      return z.generateAsync({ type: "base64" }).then(function (b) { return { name: name, mime: MIME.docx, b64: b }; });
    });
    return (window.jspdf ? Promise.resolve() : loadScript("jspdf.min.js")).then(function () {
      return window.jspdf.jsPDF.API.autoTable ? null : loadScript("jspdf.autotable.min.js");
    }).then(function () {
      var land = !!spec.land, pdf = new window.jspdf.jsPDF({ orientation: land ? "landscape" : "portrait", unit: "mm", format: "a4" });
      var W = pdf.internal.pageSize.getWidth(), H = pdf.internal.pageSize.getHeight(), y = 14, M = 12;
      heads(spec).forEach(function (h, i) { pdf.setFont("times", "bold"); pdf.setFontSize(i === 0 ? 13 : 11);
        pdf.splitTextToSize(h, W - 2 * M).forEach(function (ln) { pdf.text(ln, W / 2, y, { align: "center" }); y += 5.5; }); });
      y += 3;
      var room = function (h) { if (y + h > H - 12) { pdf.addPage(); y = 14; } };
      spec.blocks.forEach(function (bl) {
        if (bl.h) { room(8); pdf.setFont("helvetica", "bold"); pdf.setFontSize(11); pdf.splitTextToSize(plain(bl.h), W - 2 * M).forEach(function (ln) { room(6); pdf.text(ln, M, y); y += 5.5; }); }
        if (bl.p !== undefined) { pdf.setFont("times", "normal"); pdf.setFontSize(11.5);
          String(bl.p).split("\n").forEach(function (ln) { var ls = pdf.splitTextToSize(plain(ln), W - 2 * M); if (!ls.length) ls = [""]; ls.forEach(function (l2) { room(5.6); pdf.text(l2, M, y); y += 5.4; }); }); y += 2; }
        if (bl.table) {
          var n = bl.table.cols.length, fs = n > 16 ? 6.5 : n > 10 ? 7.5 : 9;
          var cs = {}; bl.table.cols.forEach(function (c, i) { if (/^(name|full name|title|course name|remark|lecturer|note|courses|question)$/i.test(c)) cs[i] = { cellWidth: "auto", halign: "left" }; });
          pdf.autoTable({ startY: y, head: [bl.table.cols.map(plain)], body: bl.table.rows.map(function (r) { return r.map(function (v) { return plain(v); }); }), theme: "grid", margin: { left: M, right: M },
            styles: { fontSize: fs, cellPadding: 1.2, lineColor: 0, lineWidth: 0.15, textColor: 0, halign: "center", valign: "middle" },
            headStyles: { fillColor: [231, 239, 233], textColor: 0, fontStyle: "bold" }, columnStyles: cs });
          y = pdf.lastAutoTable.finalY + 5;
        }
        if (bl.foot) { room(7); pdf.setFont("helvetica", "bold"); pdf.setFontSize(10.5); pdf.text(plain(bl.foot), M, y); y += 7; }
      });
      if (spec.sign && spec._sig) {
        var sw = 45, sh = sw * spec._sig.h / spec._sig.w; if (sh > 18) { sw = sw * 18 / sh; sh = 18; }
        room(sh + 18); pdf.setFont("helvetica", "bold"); pdf.setFontSize(10); pdf.text(spec.sign.label + ":", M, y + 4);
        try { pdf.addImage(spec.sign.img, "PNG", M, y + 6, sw, sh); } catch (e) {}
        y += sh + 11; pdf.text(spec.sign.name, M, y); y += 7;
      }
      room(6); pdf.setFont("helvetica", "italic"); pdf.setFontSize(8); pdf.text(note, M, y);
      var wm = wmNow();
      if (wm) for (var pgi = 1; pgi <= pdf.getNumberOfPages(); pgi++) {        // the watermark, faint and diagonal, on every page
        pdf.setPage(pgi);
        try { pdf.setGState(new pdf.GState({ opacity: 0.1 })); } catch (e) {}
        pdf.setTextColor(140); pdf.setFont("helvetica", "bold");
        var wsz = Math.max(14, Math.min(60, Math.min(W, H) * 1.05 / Math.max(0.1, pdf.getStringUnitWidth(wm) / pdf.internal.scaleFactor))); pdf.setFontSize(wsz);
        pdf.text(wm, W / 2, H / 2, { align: "center", angle: land ? 25 : 35, baseline: "middle" });
        try { pdf.setGState(new pdf.GState({ opacity: 1 })); } catch (e) {}
        pdf.setTextColor(0);
      }
      return { name: name, mime: MIME.pdf, b64: pdf.output("datauristring").split(",")[1] };
    });
  }
  function giveFiles(files, text) {
    if (BRIDGE && BRIDGE.shareFiles) { BRIDGE.shareFiles(JSON.stringify(files), text || ""); return; }
    var blobs = files.map(function (f) { return new File([b64ToBlob(f.b64, f.mime)], f.name, { type: f.mime }); });
    if (navigator.canShare && navigator.canShare({ files: blobs })) { navigator.share({ files: blobs, text: text || "" }).catch(function () {}); return; }
    blobs.forEach(function (bl, i) {
      setTimeout(function () { var a = document.createElement("a"); a.href = URL.createObjectURL(bl); a.download = bl.name; document.body.appendChild(a); a.click(); a.remove(); }, i * 400);
    });
    toast("✔ " + files.length + " file(s) saved to Downloads.");
  }

  /* ---------------------------------- department reports, offline (only for those allowed on the PC) ----------- */
  var VIEWS = [["broadsheet", "▦", "Broadsheet and GPA"], ["sfr", "📊", "Success Failure Rate"], ["collation", "📥", "Results collation"], ["exams", "📝", "Exam collation"]];
  function viewsHave() { var v = (S.data && S.data.views) || {}; return VIEWS.filter(function (x) { return v[x[0]] !== undefined; }); }
  function asAt() { var v = (S.data && S.data.views) || {}; return (v.at || "").slice(0, 16); }
  function vLabel(k, x) {
    if (k === "broadsheet") return (x.programme ? x.programme + " " : "") + x.level + ", " + x.semester + " semester " + x.session;
    if (k === "sfr") return x.level + ", " + x.sem.toLowerCase() + " semester " + x.session;
    return x.semester + " semester " + x.session;
  }
  SCREENS.reports = function () {
    var have = viewsHave(), v = (S.data && S.data.views) || {};
    APP.innerHTML = '<h1>📊 Reports</h1><div class="note">A copy from the last update (<b>' + esc(asAt()) + "</b>), to read without the PC. Update the phone at the PC for the newest.</div>" +
      (have.length ? '<div class="tiles">' + have.map(function (x) { return tile("report", x[1], x[2], (v[x[0]] || []).length ? (v[x[0]] || []).length + " list(s)" : "Nothing yet").replace('data-go="report"', 'data-go="report" data-k="' + x[0] + '"'); }).join("") + "</div>" :
        '<div class="card">No report is open to your account.</div>');
    APP.querySelectorAll("[data-k]").forEach(function (b) { b.onclick = function () { go("report", { k: b.getAttribute("data-k"), i: 0 }); }; });
  };
  function reportSpec(k, x) {
    var at = asAt();
    if (k === "broadsheet") {
      var cols = ["S/N", "MATRIC NO", "NAME"].concat(x.courses.map(function (c) { return c.code + " (" + c.units + ")"; })).concat(["TNU", "TCP", "GPA", "REMARK"]);
      return { name: "Broadsheet_" + vLabel(k, x), title: ["BROADSHEET: " + vLabel(k, x).toUpperCase()], land: true, asAt: at,
        blocks: [{ table: { cols: cols, rows: x.students.map(function (s, i) { return [i + 1, s.m, s.n].concat(s.c.map(function (c) { return c ? c[0] + " " + c[1] : ""; })).concat([s.tnu, s.tcp, s.gpa, s.remark]); }) } },
          { p: "Students: " + x.summary.students + "    Passed all: " + x.summary.clean + "    Average GPA: " + x.summary.avg_gpa }] };
    }
    if (k === "sfr") return { name: "Success_Failure_Rate_" + vLabel(k, x), title: ["SUCCESS AND FAILURE RATE", x.desc], asAt: at,
      blocks: [{ table: { cols: ["S/n", "Course code", "Course Name", "Registered Student", "No. of Passes", "No. of Failures", "% Success"],
        rows: x.courses.map(function (c, i) { return [i + 1, c.code, c.name, c.reg, c.passes, c.fails, c.pct]; }) }, foot: "OVERALL SUCCESS RATE = " + Number(x.overall).toFixed(2) + "%" }] };
    if (k === "collation") return { name: "Results_collation_" + vLabel(k, x), title: ["RESULTS COLLATION: " + vLabel(k, x).toUpperCase(), x.received + " of " + x.total + " allocated course(s) sent" + (x.due ? " (due " + x.due + ")" : "")], asAt: at, land: true,
      blocks: x.groups.map(function (g) { var rows = [], n = 0; g.rows.forEach(function (r) { n++;
        if (r.sent.length) r.sent.forEach(function (s) { rows.push([n, r.code, r.title, s.by, s.when, s.n, r.late ? "late" : ""]); });
        else rows.push([n, r.code, r.title, r.staff, "NOT SENT", "", (r.draft ? "draft started" : "nothing yet") + (r.late ? "; late" : "")]); });
        return { h: g.level, table: { cols: ["S/N", "Course", "Title", "Lecturer", "Sent (date and time)", "Students", "Note"], rows: rows } }; })
        .concat(x.missing.length ? [{ h: "NOT SENT YET", table: { cols: ["S/N", "Lecturer", "Courses"], rows: x.missing.map(function (m, i) { return [i + 1, m.staff, m.courses.join(", ")]; }) } }] : []) };
    return { name: "Exam_collation_" + vLabel(k, x), title: ["EXAM QUESTIONS COLLATION: " + vLabel(k, x).toUpperCase(), "Theory sent " + x.th_sent + ", CBT sent " + x.cbt_sent + " of " + x.total + (x.due ? " (due " + x.due + ")" : "")], asAt: at, land: true,
      blocks: x.groups.map(function (g) { return { h: g.level, table: { cols: ["S/N", "Course", "Class", "Lecturer", "Theory", "CBT", "Note"],
        rows: g.rows.map(function (r, i) { return [i + 1, r.code, r.cls, r.staff, r.th || "NOT SENT", r.cbt || "NOT SENT", r.late ? "late" : ""]; }) } }; })
        .concat(x.missing.length ? [{ h: "STILL OWED", table: { cols: ["S/N", "Lecturer", "Courses"], rows: x.missing.map(function (m, i) { return [i + 1, m.staff, m.courses.join(", ")]; }) } }] : []) };
  }
  var PC_PAGE = { broadsheet: "/broadsheet", sfr: "/accreditation", collation: "/saved/collation", exams: "/saved/exams" };
  SCREENS.report = function () {
    var a = S.arg || {}, k = a.k, list = ((S.data && S.data.views) || {})[k];
    if (!list) return go("reports");
    var name = (VIEWS.filter(function (x) { return x[0] === k; })[0] || [])[2], x = list[a.i || 0];
    var html = '<h1>' + esc(name) + '</h1><p class="small muted">From the last update: ' + esc(asAt()) + "</p>" +
      (list.length > 1 ? '<select id="rp-i">' + list.map(function (y, i) { return '<option value="' + i + '"' + (i === (a.i || 0) ? " selected" : "") + ">" + esc(vLabel(k, y)) + "</option>"; }).join("") + "</select>" : "");
    if (!x) { APP.innerHTML = html + '<div class="card">Nothing yet.</div>'; return; }
    var sp = reportSpec(k, x);
    html += '<div class="card">' + expBar("rp", function () { return sp; }) +
      (S.online ? '<button class="btn small ghost" style="margin-top:.4rem" id="rp-pc">🖥 Open it on the PC (newest, with the logo)</button>' : "") + "</div>";
    html += '<div class="card"><b>' + esc(sp.title.join(" · ")) + "</b></div>";
    sp.blocks.forEach(function (bl) {
      html += '<div class="card">' + (bl.h ? "<h2>" + esc(bl.h) + "</h2>" : "") +
        (bl.table ? '<div style="overflow-x:auto"><table class="t rp"><tr>' + bl.table.cols.map(function (c) { return "<th>" + esc(c) + "</th>"; }).join("") + "</tr>" +
          bl.table.rows.map(function (r) { return "<tr>" + r.map(function (v) { return "<td" + (/NOT SENT|^F$| F$/.test(String(v)) ? ' class="bad"' : "") + ">" + esc(v) + "</td>"; }).join("") + "</tr>"; }).join("") + "</table></div>" : "") +
        (bl.p ? '<p class="small">' + esc(bl.p) + "</p>" : "") + (bl.foot ? "<p><b>" + esc(bl.foot) + "</b></p>" : "") + "</div>";
    });
    APP.innerHTML = html;
    var sel = $("rp-i"); if (sel) sel.onchange = function () { go("report", { k: k, i: +sel.value }); };
    var pc = $("rp-pc"); if (pc) pc.onclick = function () { openFull(PC_PAGE[k]); };
  };

  /* ---------------------------------- course curriculum, kept on the phone ---------------------------------- */
  SCREENS.curr = function () {
    var d = S.data || {}, cur = (d.curriculum || []).slice(), plans = S.plans || {}, a = S.arg || {};
    (d.courses || []).forEach(function (c) { if (!cur.some(function (x) { return nk(x.code) === nk(c.code); })) cur.push({ code: c.code, title: c.title, cls: c.cls, cu: c.units }); });
    if (a.code) {
      var c = cur.filter(function (x) { return nk(x.code) === nk(a.code); })[0] || { code: a.code, title: "" };
      var rows = plans[c.code] || plans[a.code] || [];
      var mine = (d.courses || []).filter(function (x) { return nk(x.code) === nk(a.code); })[0];
      if (!rows.length && mine && mine.topics) rows = mine.topics.map(function (t, i) { return { k: "Theory", w: "", t: t, o: [] }; });
      var spec = { name: c.code + "_course_plan", title: [c.code + " " + (c.title || ""), "COURSE PLAN (NBTE CURRICULUM)"], land: true,
        blocks: [{ table: { cols: ["S/N", "Kind", "Week", "Topic", "Outcomes"], rows: rows.map(function (r, i) { return [i + 1, r.k, r.w, (r.go ? r.go + " " : "") + r.t, r.o.join("\n")]; }) } }] };
      APP.innerHTML = '<h1>' + esc(c.code) + "</h1><p class=\"small muted\">" + esc(c.title || "") + (c.cls ? " · " + esc(c.cls) : "") + (c.cu ? " · " + esc(c.cu) + " units" : "") + "</p>" +
        (rows.length ? '<div class="card">' + expBar("cp", function () { return spec; }) + "</div>" + rows.map(function (r) {
          return '<div class="card"><span class="pill' + (r.k === "Practical" ? " blue" : "") + '">' + esc(r.k) + (r.w ? " · Week " + esc(r.w) : "") + "</span><br><b>" + esc((r.go ? r.go + " " : "") + r.t) + "</b>" +
            (r.o.length ? '<ul class="small" style="margin:.4rem 0 0;padding-left:1.1rem">' + r.o.map(function (o) { return "<li>" + esc(o) + "</li>"; }).join("") + "</ul>" : "") +
            (r.a ? '<p class="small muted" style="margin:.4rem 0 0">' + esc(r.a) + "</p>" : "") + "</div>"; }).join("") :
          '<div class="card">The topics of this course come with the next update of the phone at the PC (from the curriculum uploaded there).</div>') +
        '<div class="row"><button class="btn ghost" id="cp-back">⬅ All courses</button><button class="btn" id="cp-ai">✨ Lecture note with AI</button></div>';
      $("cp-back").onclick = function () { go("curr"); };
      $("cp-ai").onclick = function () { go("ai", { kind: "note" }); };
      return;
    }
    var q = (a.q || "").toLowerCase();
    var list = cur.filter(function (x) { return !q || (x.code + " " + x.title + " " + (x.cls || "")).toLowerCase().indexOf(q) >= 0; });
    APP.innerHTML = '<h1>🗓 Course curriculum</h1><p class="small muted">' + (Object.keys(plans).length ? "Kept on this phone: the week by week topics of " + Object.keys(plans).length + " course(s)." : "The topics come with the next update of the phone at the PC.") + "</p>" +
      (isLead() ? '<div class="card"><b>📚 Upload a curriculum (NBTE PDF)</b><p class="small muted" style="margin:.3rem 0">The phone reads the list of courses at once (code, title, class, semester, units); the PC reads everything (with the week by week topics) when the phone reaches it.</p>' +
        '<label class="btn small">Choose the curriculum PDF<input type="file" id="cu-up" accept=".pdf" hidden></label><p class="small" id="cu-out"></p></div>' : "") +
      (list.length ? '<div class="card">' + expBar("cul", function () {
        var by = {}; list.forEach(function (x) { var k = (x.cls || "Other") + (x.semester ? ", " + x.semester + " semester" : ""); (by[k] = by[k] || []).push(x); });
        return { name: "Curriculum" + (q ? "_" + safeName(q) : ""), title: ["COURSE CURRICULUM (NBTE)", ((S.data || {}).dept || "")],
          blocks: Object.keys(by).sort().map(function (k) { return { h: k, table: { cols: ["S/N", "Course code", "Course title", "Units", "Contact hours", "Practical"],
            rows: by[k].map(function (x, i) { return [i + 1, x.code, x.title || "", x.cu || "", x.ch || "", x.practical ? "Yes" : ""]; }) } }; }) };
      }, "Course list (" + list.length + ")") + "</div>" : "") +
      '<input id="cu-q" placeholder="🔎 Find a course (code or title)" value="' + esc(a.q || "") + '">' +
      (list.length ? list.map(function (x) { return '<div class="card row" style="justify-content:space-between;margin-top:.6rem"><div><b>' + esc(x.code) + "</b> " + esc(x.title || "") + '<br><span class="small muted">' + esc(x.cls || "") + (x.semester ? " · " + esc(x.semester) + " semester" : "") + ((plans[x.code] || []).length ? " · " + plans[x.code].length + " topic(s)" : "") + '</span></div><button class="btn small" data-cc="' + esc(x.code) + '">Open</button></div>'; }).join("") :
        '<div class="card" style="margin-top:.6rem">No course yet. The curriculum comes with the first update of the phone at the PC.</div>');
    var t; $("cu-q").oninput = function () { var v = this.value; clearTimeout(t); t = setTimeout(function () { go("curr", { q: v }); setTimeout(function () { var i = $("cu-q"); i.focus(); i.setSelectionRange(v.length, v.length); }, 0); }, 350); };
    APP.querySelectorAll("[data-cc]").forEach(function (b) { b.onclick = function () { go("curr", { code: b.getAttribute("data-cc") }); }; });
    var up = $("cu-up"); if (up) up.onchange = function () {
      var f = up.files[0]; if (!f) return; $("cu-out").textContent = "Reading " + f.name + "…";
      f.arrayBuffer().then(function (buf) { return Promise.all([readCurriculum(buf.slice(0)), fileB64(f)]); }).then(function (r) {
        var got = r[0], dd = S.data || {}, dc = DC(), nNew = 0;
        dd.curriculum = dd.curriculum || [];
        got.forEach(function (c) {
          var ex = dd.curriculum.filter(function (x) { return nk(x.code) === nk(c.code) && (x.cls || "") === c.cls; })[0];
          if (ex) { ex.title = c.title; ex.cu = c.cu; ex.semester = c.semester; } else { dd.curriculum.push({ code: c.code, title: c.title, cu: c.cu, cls: c.cls, semester: c.semester }); nNew++; }
          if (dc) { dc.cur_full = dc.cur_full || []; var e2 = dc.cur_full.filter(function (x) { return nk(x.code) === nk(c.code) && x.cls === c.cls && x.semester === c.semester; })[0];
            if (e2) { e2.title = c.title; e2.cu = c.cu; e2.ch = c.ch; } else dc.cur_full.push({ id: 0, code: c.code, title: c.title, cls: c.cls, semester: c.semester, ch: c.ch, cu: c.cu }); }
        });
        return kvSet("data", dd).then(function () { return queue("curfile", { name: f.name, b64: r[1] }, "Curriculum " + f.name); }).then(function () {
          toast("📚 " + got.length + " course(s) read on the phone (" + nNew + " new). The PC reads the whole curriculum when the phone reaches it.", 7000); go("curr"); });
      }).catch(function (e) { $("cu-out").innerHTML = '<span style="color:var(--red)">⚠ ' + esc(e.message || e) + "</span>"; });
    };
  };

  /* ---------------------------------- Broadsheet and GPA from the result sheets on this phone ------------------ */
  function phoneSheets() {
    var d = S.data || {};
    return tx("local", "readonly", function (st) { return st.getAll(); }).then(function (locs) {
      var by = {};
      (d.saved || []).forEach(function (sv) { var c = courseOfSaved(sv); by[ckey(c)] = { c: c, rows: newLocal(c).rows, cfg: sv.cfg || d.cfg }; });
      (locs || []).forEach(function (l) { if (l && l.course && l.rows) by[ckey(l.course)] = { c: l.course, rows: l.rows.map(function (r) { var x = {}; for (var k in r) x[k] = r[k]; x.mode = l.mode; return x; }), cfg: l.course.cfg || d.cfg }; });
      return Object.keys(by).map(function (k) { return by[k]; });
    });
  }
  SCREENS.mybs = function () {
    var v = ((S.data || {}).views || {}).broadsheet;
    phoneSheets().then(function (all_) {
      var classes = {};
      all_.forEach(function (x) { var k = [x.c.session, x.c.semester, x.c.level, x.c.programme || ""].join("|"); (classes[k] = classes[k] || []).push(x); });
      var keys = Object.keys(classes).sort().reverse(), a = S.arg || {}, cur = a.k && classes[a.k] ? a.k : keys[0];
      var html = '<h1>▦ Broadsheet and GPA</h1>' +
        (v && v.length ? '<div class="card">The department Broadsheet from the PC (last update): <button class="btn small" id="bs-pc">Open it</button></div>' : "") +
        '<p class="small muted">Worked out on this phone from the result sheets here (yours and the ones the PC sent to the phone), with the same grading as the PC.</p>';
      if (!keys.length) { APP.innerHTML = html + '<div class="card">No result sheet on this phone yet. Make one in ➕ New result sheet.</div>'; bind(); return; }
      html += '<select id="bs-k">' + keys.map(function (k) { var p = k.split("|"); return '<option value="' + esc(k) + '"' + (k === cur ? " selected" : "") + ">" + esc((p[3] ? p[3] + " " : "") + p[2] + ", " + p[1] + " semester " + p[0]) + " (" + classes[k].length + " course(s))</option>"; }).join("") + "</select>";
      var cs = classes[cur], st = {}, order = [];
      cs.forEach(function (x, ci) { x.rows.forEach(function (r) { var m = nk(r.matric); if (!m) return; if (!st[m]) { st[m] = { m: r.matric, n: r.name, c: {} }; order.push(m); } if (!st[m].n && r.name) st[m].n = r.name;
        var o = compute(r, x.cfg || {}); if (o.total !== null) { var g = gradeFor(o.total); st[m].c[ci] = [o.total, g[0], g[1]]; } }); });
      order.sort();
      var rows = order.map(function (m, i) {
        var s_ = st[m], tnu = 0, tcp = 0, co = [];
        cs.forEach(function (x, ci) { var c = s_.c[ci]; if (!c) return; var u = Number(x.c.units) || 0; tnu += u; tcp += u * c[2]; if (c[1] === "F") co.push(x.c.code); });
        var gpa = tnu ? Math.round(tcp / tnu * 100) / 100 : "";
        return [i + 1, s_.m, s_.n].concat(cs.map(function (x, ci) { var c = s_.c[ci]; return c ? c[0] + " " + c[1] : ""; })).concat([tnu, Math.round(tcp * 100) / 100, gpa, co.length ? "Carry over: " + co.join(", ") : (tnu ? "Passed all" : "")]);
      });
      var p = cur.split("|");
      var spec = { name: "Broadsheet_" + p[2] + "_" + p[1] + "_" + p[0], land: true, title: ["BROADSHEET: " + ((p[3] ? p[3] + " " : "") + p[2] + ", " + p[1] + " semester " + p[0]).toUpperCase(), "From the result sheets on this phone"],
        blocks: [{ table: { cols: ["S/N", "MATRIC NO", "NAME"].concat(cs.map(function (x) { return x.c.code + " (" + x.c.units + ")"; })).concat(["TNU", "TCP", "GPA", "REMARK"]), rows: rows } }] };
      html += '<div class="card">' + expBar("bs", function () { return spec; }) + "</div>" +
        '<div class="card"><div style="overflow-x:auto"><table class="t rp"><tr>' + spec.blocks[0].table.cols.map(function (c) { return "<th>" + esc(c) + "</th>"; }).join("") + "</tr>" +
        rows.map(function (r) { return "<tr>" + r.map(function (x) { return "<td" + (/ F$|Carry/.test(String(x)) ? ' class="bad"' : "") + ">" + esc(x) + "</td>"; }).join("") + "</tr>"; }).join("") + "</table></div>" +
        '<p class="small muted">' + rows.length + " student(s), " + cs.length + " course(s). Average GPA: " + (function () { var g = rows.map(function (r) { return r[r.length - 2]; }).filter(function (x) { return x !== ""; }); return g.length ? (g.reduce(function (a2, b2) { return a2 + b2; }, 0) / g.length).toFixed(2) : "none"; })() + "</p></div>";
      APP.innerHTML = html; bind();
      $("bs-k").onchange = function () { go("mybs", { k: this.value }); };
      function bind() { var b = $("bs-pc"); if (b) b.onclick = function () { go("report", { k: "broadsheet", i: 0 }); }; }
    });
  };

  /* ===================== the department's work on the phone (HOD, Examiner, Admin), offline ===================== */
  function isLead() { return !!(S.user && ["admin", "hod", "examiner"].indexOf(S.user.role) >= 0); }
  function DC() { return (S.data && S.data.dept_copy) || null; }
  function dcSave() { if (S.data) return kvSet("data", S.data); return Promise.resolve(); }
  function needCopy() {
    APP.innerHTML += '<div class="card">The department copy comes to this phone with the next update at the PC (on the department WiFi). After that it works here with no connection.</div>';
  }
  function words2table(words, pm) {                       // words [{x,y,h,s}] of a broadsheet page -> per course scores
    var cols = [], rows = [];
    words.forEach(function (w, i) {
      var t = w.s.toUpperCase().replace(/[^A-Z0-9]/g, "");
      var m = /^([A-Z]{3})(\d{3})$/.exec(t);
      if (!m && /^[A-Z]{3}$/.test(t)) { var nx = words[i + 1]; if (nx && /^\d{3}$/.test(nx.s.replace(/\D/g, "")) && Math.abs(nx.y - w.y) < w.h) m = [0, t, nx.s.replace(/\D/g, "")]; }
      if (m && !cols.some(function (c) { return c.code === m[1] + " " + m[2]; })) cols.push({ code: m[1] + " " + m[2], x: w.x + w.w / 2, y: w.y });
      var mt = w.s.toUpperCase().replace(/O(?=\d)/g, "0").replace(/[^A-Z0-9]/g, "");
      if (/^\d{2}[A-Z]{2,6}\d{2,5}$/.test(mt)) rows.push({ matric: mt, y: w.y, h: w.h });
    });
    return { cols: cols, rows: rows };
  }
  /* a TOPS broadsheet PDF (SEMESTER DETAIL RESULT SHEET), read like the PC does: the course columns from the
     header (CEC over 101 over 2/C, up to OTHER COURSES), each student's score under each course (blank = not
     registered, ABS = registered but absent), the course titles from the legend on page 1 */
  function linesOf(words) {
    var ws = words.slice().sort(function (a, b) { return a.y - b.y || a.x - b.x; }), out = [], cur = null;
    ws.forEach(function (w) { if (cur && Math.abs(w.y - cur.y) <= Math.max(3, w.h * 0.45)) cur.ws.push(w); else { cur = { y: w.y, ws: [w] }; out.push(cur); } });
    return out.map(function (l) { return l.ws.sort(function (a, b) { return a.x - b.x; }).map(function (w) { return w.s; }).join(" "); });
  }
  var BS_MAT = /^\d{2}[A-Z]{2,6}\/?\d{2,5}$/;
  function bsPdf(pages) {
    var cols = null, students = {}, legend = {};
    var p0 = pages[0] ? pages[0].words : [];
    var codeHd = p0.filter(function (w) { return /^CODE$/i.test(w.s); })[0], stHd = p0.filter(function (w) { return /^status$/i.test(w.s); })[0];
    p0.forEach(function (w) {                                  // the legend: CODE | COURSE TITLE | Status | Units
      if (!/^[A-Z]{2,4}\d{3}$/.test(w.s) || (codeHd && Math.abs(w.x - codeHd.x) > 30)) return;
      var tw = p0.filter(function (v) { return Math.abs(v.y - w.y) <= 2.5 && v.x > w.x + w.w - 1 && (!stHd || v.x < stHd.x - 4); }).sort(function (a, b) { return a.x - b.x; });
      legend[w.s.slice(0, -3) + " " + w.s.slice(-3)] = tw.map(function (v) { return v.s; }).join(" ").trim();
    });
    pages.forEach(function (pg) {
      var ws = pg.words, other = ws.filter(function (w) { return /^OTHER$/i.test(w.s); })[0];
      var mats = ws.filter(function (w) { return BS_MAT.test(w.s.replace(/\s/g, "").toUpperCase()); }).sort(function (a, b) { return a.y - b.y; });
      if (!mats.length) return;
      var top = mats[0].y, found = [];
      ws.forEach(function (w) {                                // course columns: "CEC" with "101" under it, or "CEC101"
        if (w.y >= top - 2 || (other && w.x >= other.x - 2)) return;
        var one = /^([A-Z]{2,4})\s?(\d{3})$/.exec(w.s);
        if (one) { found.push({ code: one[1] + " " + one[2], x: w.x + w.w / 2 }); return; }
        if (!/^[A-Z]{2,4}$/.test(w.s) || /^(NOS|S\/NO|FULL|OTHER|TNU|TCP|GPA)$/.test(w.s)) return;
        var n = ws.filter(function (v) { return /^\d{3}$/.test(v.s) && v.y > w.y && v.y - w.y < 22 && Math.abs((v.x + v.w / 2) - (w.x + w.w / 2)) < 14; })[0];
        if (n) found.push({ code: w.s + " " + n.s, x: (w.x + w.w / 2 + n.x + n.w / 2) / 2 });
      });
      if (found.length) { found.sort(function (a, b) { return a.x - b.x; }); cols = { list: found, other: other ? other.x : null }; }
      if (!cols) return;
      var L = cols.list, gap = L.length > 1 ? (L[L.length - 1].x - L[0].x) / (L.length - 1) : 28;
      var lo = function (i) { return i ? (L[i - 1].x + L[i].x) / 2 : L[0].x - gap / 2; };
      var hi = function (i) { return i < L.length - 1 ? (L[i].x + L[i + 1].x) / 2 : Math.min(L[i].x + gap / 2, cols.other ? cols.other - 1 : 1e9); };
      mats = mats.filter(function (m) { return m.x < L[0].x - gap / 3; });
      mats.forEach(function (m, k) {
        var y0 = m.y - 6, y1 = k + 1 < mats.length ? mats[k + 1].y - 6 : m.y + 30;
        var key = m.s.replace(/\s/g, "").toUpperCase(), rec = students[key] = students[key] || {};
        L.forEach(function (c, i) {
          var cell = ws.filter(function (w) { var cx = w.x + w.w / 2; return w.y >= y0 && w.y < y1 && cx >= lo(i) && cx < hi(i); }).sort(function (a, b) { return a.y - b.y; });
          var num = cell.filter(function (w) { return /^\d{1,3}(\.\d+)?$/.test(w.s) && +w.s <= 100; })[0];
          if (num) rec[c.code] = +num.s;
          else if (cell.some(function (w) { return /^ABS/i.test(w.s); })) rec[c.code] = null;
        });
      });
    });
    if (!cols) return null;
    var codes = []; Object.keys(students).forEach(function (m) { Object.keys(students[m]).forEach(function (c) { if (codes.indexOf(c) < 0) codes.push(c); }); });
    var order = []; (cols.list || []).forEach(function (c) { if (order.indexOf(c.code) < 0) order.push(c.code); });
    codes.forEach(function (c) { if (order.indexOf(c) < 0) order.push(c); });
    return { legend: legend, students: students, codes: order, n: Object.keys(students).length };
  }
  function sheetStats(words, colsPrev, pm) {
    var tb = words2table(words), cols = tb.cols.length ? tb.cols : colsPrev, stats = {};
    if (!cols.length) return { cols: [], stats: {}, n: 0 };
    cols.sort(function (a, b) { return a.x - b.x; });
    var gap = cols.length > 1 ? (cols[cols.length - 1].x - cols[0].x) / (cols.length - 1) : 80;
    tb.rows.forEach(function (r) {
      var nums = words.filter(function (w) { return Math.abs(w.y - r.y) < Math.max(r.h, 8) * 0.7 && /^\d{1,3}$/.test(w.s.replace(/[^\d]/g, "")) && w.s.replace(/[^\d]/g, "").length === w.s.replace(/[A-Za-z+\-]/g, "").length; });
      cols.forEach(function (c) {
        var best = null; nums.forEach(function (w) { var d = Math.abs(w.x + w.w / 2 - c.x); if (d < gap * 0.45 && (!best || d < best.d)) best = { d: d, v: +w.s.replace(/[^\d]/g, "") }; });
        var st = stats[c.code] = stats[c.code] || { reg: 0, passes: 0 };
        if (best && best.v <= 100) { st.reg++; if (best.v >= pm) st.passes++; }
      });
    });
    return { cols: cols, stats: stats, n: tb.rows.length };
  }
  function pdfWords(buf) {
    return (window.pdfjsLib ? Promise.resolve() : loadScript("pdf.min.js")).then(function () {
      window.pdfjsLib.GlobalWorkerOptions.workerSrc = "pdf.worker.min.js"; return window.pdfjsLib.getDocument({ data: new Uint8Array(buf) }).promise;
    }).then(function (pdf) {
      var ps = []; for (var i = 1; i <= Math.min(pdf.numPages, 30); i++) ps.push(pdf.getPage(i).then(function (pg) { var vp = pg.getViewport({ scale: 1 });
        return pg.getTextContent().then(function (tc) { return { text: tc.items.map(function (it) { return it.str; }).join(" "),
          words: [].concat.apply([], tc.items.filter(function (it) { return it.str.trim(); }).map(function (it) {
            var parts = it.str.trim().split(/\s+/), x = it.transform[4], cw = (it.width || it.str.length * 5) / Math.max(it.str.length, 1), out = [], pos = 0;
            parts.forEach(function (p_) { var at = it.str.indexOf(p_, pos); pos = at + p_.length; out.push({ x: x + at * cw, w: p_.length * cw, y: vp.height - it.transform[5], h: Math.abs(it.transform[3]) || 8, s: p_ }); });
            return out; })) }; }); }));
      return Promise.all(ps);
    });
  }
  var OCRW = null;
  function ocrWorker(progress) {
    if (OCRW) return Promise.resolve(OCRW);
    return (window.Tesseract ? Promise.resolve() : loadScript("ocr/tesseract.min.js")).then(function () {
      var base = location.href.replace(/[^/]*$/, "");
      return window.Tesseract.createWorker("eng", 1, { workerPath: base + "ocr/worker.min.js", corePath: base + "ocr/tesseract-core-lstm.wasm.js",
        langPath: base + "ocr", gzip: false, workerBlobURL: false, cacheMethod: "none", logger: function (m) { if (progress && m.status) progress(m); } });
    }).then(function (w) { OCRW = w; return w; });
  }
  function photoWords(file, progress) {
    return new Promise(function (ok, bad) {
      var im = new Image(); im.onload = function () {
        var sc = Math.min(2, 3400 / Math.max(im.width, im.height)), cv = document.createElement("canvas");
        cv.width = Math.round(im.width * sc); cv.height = Math.round(im.height * sc);
        var cx = cv.getContext("2d"); cx.fillStyle = "#fff"; cx.fillRect(0, 0, cv.width, cv.height); cx.filter = "grayscale(1) contrast(1.3)"; cx.drawImage(im, 0, 0, cv.width, cv.height);
        try {                                            // the table lines are taken out, so the OCR sees only the writing
          var dd = cx.getImageData(0, 0, cv.width, cv.height), px = dd.data, W = cv.width, H = cv.height, kill = [];
          var dark = function (i) { return px[i * 4] < 140; };
          for (var y = 0; y < H; y++) { var run = 0; for (var x = 0; x <= W; x++) { if (x < W && dark(y * W + x)) run++; else { if (run > W * 0.05) for (var k = x - run; k < x; k++) kill.push(y * W + k); run = 0; } } }
          for (var x2 = 0; x2 < W; x2++) { var run2 = 0; for (var y2 = 0; y2 <= H; y2++) { if (y2 < H && dark(y2 * W + x2)) run2++; else { if (run2 > H * 0.03) for (var k2 = y2 - run2; k2 < y2; k2++) kill.push(k2 * W + x2); run2 = 0; } } }
          kill.forEach(function (i) { px[i * 4] = px[i * 4 + 1] = px[i * 4 + 2] = 255; }); cx.putImageData(dd, 0, 0);
        } catch (e) { /* keep the picture as it is */ }
        ok(cv);
      }; im.onerror = function () { bad(new Error("the picture could not be opened")); }; im.src = URL.createObjectURL(file);
    }).then(function (cv) { return ocrWorker(progress).then(function (w) { return w.setParameters({ tessedit_pageseg_mode: "6" }).then(function () { return w.recognize(cv); }); }); }).then(function (r) {
      return { text: r.data.text, words: (r.data.words || []).map(function (w) { return { x: w.bbox.x0, w: w.bbox.x1 - w.bbox.x0, y: (w.bbox.y0 + w.bbox.y1) / 2, h: w.bbox.y1 - w.bbox.y0, s: w.text }; }) };
    });
  }
  function curTitle(code) {
    var d = S.data || {}, x = ((DC() && DC().cur_full) || d.curriculum || []).filter(function (c) { return nk(c.code) === nk(code); })[0];
    return x ? x.title : "";
  }
  function sfrSpec(g, src) {
    return { name: "Success_Failure_Rate_" + g.desc, title: ["SUCCESS AND FAILURE RATE", g.desc], asAt: src === "results" ? (DC() || {}).at : "",
      blocks: [{ table: { cols: ["S/n", "Course code", "Course Name", "Registered Student", "No. of Passes", "No. of Failures", "% Success"],
        rows: g.courses.map(function (c, i) { return [i + 1, c.code, c.name, c.reg, c.passes, c.reg - c.passes, c.pct]; }) }, foot: "OVERALL SUCCESS RATE = " + Number(g.overall).toFixed(2) + "%" }] };
  }
  function sfrGroups(session, level, mode, approved) {         // the same as the PC: the newest sheet of each course
    var dc = DC() || {}, latest = {};
    (dc.results || []).filter(function (s_) { return s_.session === session && s_.level === level && (!mode || (s_.programme || "").toLowerCase() === mode.toLowerCase()) && (!approved || s_.status === "APPROVED"); })
      .sort(function (a, b) { return a.at < b.at ? -1 : 1; }).forEach(function (s_) { latest[s_.code + "|" + s_.semester] = s_; });
    var groups = {};
    Object.keys(latest).sort().forEach(function (k) { var s_ = latest[k], reg = s_.rows.length,
      passes = s_.rows.filter(function (r) { return r[1] !== null && !r[2] && r[1] >= 40; }).length;
      (groups[s_.semester] = groups[s_.semester] || []).push({ code: s_.code, name: s_.title || curTitle(s_.code), reg: reg, passes: passes, pct: reg ? Math.round(passes / reg * 100) : 0 }); });
    return ["First", "Second"].filter(function (x) { return groups[x]; }).map(function (sem) {
      var cs = groups[sem], ov = cs.length ? Math.round(cs.reduce(function (a, c) { return a + c.pct; }, 0) / cs.length * 10) / 10 : 0;
      return { sem: sem.toUpperCase(), desc: level.toUpperCase() + " " + (sem === "First" ? "1ST" : "2ND") + " SEMESTER " + session + ", SESSION (" + session.slice(0, 4) + " SET)", courses: cs, overall: ov };
    });
  }
  SCREENS.sfr = function () {
    var a = S.arg || {}, dc = DC(), src = a.src || "results";
    if (!isLead()) { APP.innerHTML = '<div class="card">The Success Failure Rate is for the HOD, the Examiner and the person who looks after the app.</div>'; return; }
    var html = '<h1>📊 Success Failure Rate</h1><div class="tabs3"><button data-src="results" class="' + (src === "results" ? "on" : "") + '">From the results</button><button data-src="scan" class="' + (src === "scan" ? "on" : "") + '">From broadsheets or photos</button></div>';
    if (src === "results") {
      if (!dc) { APP.innerHTML = html; needCopy(); bindSrc(); return; }
      var ss = [], lv = [];
      (dc.results || []).forEach(function (s_) { if (ss.indexOf(s_.session) < 0) ss.push(s_.session); if (lv.indexOf(s_.level) < 0) lv.push(s_.level); });
      ss.sort().reverse(); lv.sort(function (x, y) { return LEVELS.indexOf(x) - LEVELS.indexOf(y); });
      var ses = a.session || ss[0] || "", lev = a.level || lv[0] || "", mode = a.mode || "", appr = !!a.approved;
      var gs = ses && lev ? sfrGroups(ses, lev, mode, appr) : [];
      html += '<div class="card"><div class="g2"><div><label class="f">Session</label><select id="sf-s">' + ss.map(function (x) { return "<option" + (x === ses ? " selected" : "") + ">" + esc(x) + "</option>"; }).join("") + "</select></div>" +
        '<div><label class="f">Level</label><select id="sf-l">' + lv.map(function (x) { return "<option" + (x === lev ? " selected" : "") + ">" + esc(x) + "</option>"; }).join("") + "</select></div>" +
        '<div><label class="f">Full / Part time</label><select id="sf-m"><option value="">All</option><option' + (mode === "Full Time" ? " selected" : "") + '>Full Time</option><option' + (mode === "Part Time" ? " selected" : "") + ">Part Time</option></select></div>" +
        '<div><label class="chk" style="margin-top:1.8rem"><input type="checkbox" id="sf-a"' + (appr ? " checked" : "") + "> Approved only</label></div></div>" +
        '<p class="small muted">From the results on this phone (the department copy of ' + esc((dc.at || "").slice(0, 16)) + "). Registered = students on the result; a pass is 40 and above.</p></div>";
      html += sfrShow(gs, "results");
      APP.innerHTML = html; bindSrc(); bindShow(gs, "results");
      ["sf-s", "sf-l", "sf-m", "sf-a"].forEach(function (id) { $(id).onchange = function () { go("sfr", { src: "results", session: $("sf-s").value, level: $("sf-l").value, mode: $("sf-m").value, approved: $("sf-a").checked }); }; });
      return;
    }
    kvGet("sfr_scan").then(function (sc) {
      sc = sc || { groups: [], pm: 40 };
      if (!sc.groups) sc = { groups: [], pm: 40 };
      html += '<div class="card"><p class="small" style="margin-top:0">Choose broadsheet PDFs, or photos of the broadsheet pages (several at once). The phone reads them here with no connection: the course codes at the top, each student\'s score under each course. <b>Check the numbers</b> and correct any box before you save or share.</p>' +
        '<div class="row"><label class="f" style="margin:0">Pass mark</label><input id="sc-pm" inputmode="numeric" value="' + esc(sc.pm || 40) + '" style="width:5rem"></div>' +
        '<label class="btn block" style="margin-top:.5rem">📷 Choose broadsheet PDFs or photos<input type="file" id="sc-f" accept=".pdf,image/*" multiple hidden></label>' +
        '<p class="small" id="sc-out"></p>' + (sc.groups.length ? '<button class="btn small ghost" id="sc-clr">Clear what was read</button>' : "") + "</div>";
      html += sfrShow(sc.groups, "scan");
      APP.innerHTML = html; bindSrc(); bindShow(sc.groups, "scan", sc);
      var clr = $("sc-clr"); if (clr) clr.onclick = function () { kvSet("sfr_scan", { groups: [], pm: sc.pm }).then(function () { go("sfr", { src: "scan" }); }); };
      $("sc-f").onchange = function () {
        var files = [].slice.call(this.files); if (!files.length) return;
        var pm = Number($("sc-pm").value) || 40, out = $("sc-out"), pages = [], i = 0, done = [], probs = [];
        var lvlOf = function (h) { return h.level || ""; };
        var addGroup = function (head, stats, nst, legend) {
          var codes = Object.keys(stats); if (!codes.length) return 0;
          var lv = lvlOf(head), ses = head.session || (S.data || {}).session || "", sem = head.semester || "First";
          var y = /\bII\b/.test(lv) ? 2 : /\bIII\b/.test(lv) ? 3 : 1, set_ = parseInt(ses, 10) ? parseInt(ses, 10) - (y - 1) : "";
          var g = { sem: sem.toUpperCase(), level: lv, session: ses, desc: (lv + " " + (sem === "First" ? "1ST" : "2ND") + " SEMESTER " + ses + ", SESSION (" + set_ + " SET)").trim(),
            courses: codes.map(function (k) { var s_ = stats[k]; return { code: k, name: (legend && legend[k]) || curTitle(k), reg: s_.reg, passes: s_.passes, pct: s_.reg ? Math.round(s_.passes / s_.reg * 100) : 0 }; }) };
          g.overall = Math.round(g.courses.reduce(function (a2, c) { return a2 + c.pct; }, 0) / g.courses.length * 10) / 10;
          sc.groups.push(g); done.push(codes.length + " course(s), " + nst + " student(s)"); return codes.length;
        };
        var next = function () {
          if (i >= files.length) return Promise.resolve();
          var f = files[i++]; out.textContent = "Reading " + f.name + "…";
          var p = /\.pdf$/i.test(f.name) ? f.arrayBuffer().then(pdfWords).then(function (ps) {
              if (ps.every(function (q) { return q.words.length < 20; })) throw new Error(f.name + " is a scanned PDF: take photos of its pages, or choose them as pictures");
              var b = bsPdf(ps);                                // one broadsheet PDF = one section, as on the PC
              if (b && b.n) {
                var hl = linesOf(ps[0].words), head = headingOf(hl.join("\n"), null, hl), st = {};
                b.codes.forEach(function (c) { var reg = 0, pas = 0; Object.keys(b.students).forEach(function (m) { var v = b.students[m][c]; if (v === undefined) return; reg++; if (v !== null && v >= pm) pas++; }); if (reg) st[c] = { reg: reg, passes: pas }; });
                addGroup(head, st, b.n, b.legend);
              } else ps.forEach(function (q) { pages.push(q); });   // not the usual layout: read it like a photo
            }).catch(function (e) { probs.push(e.message || String(e)); })
            : photoWords(f, function (m) { out.textContent = "Reading " + f.name + ": " + m.status + (m.progress ? " " + Math.round(m.progress * 100) + "%" : ""); }).then(function (q) { pages.push(q); });
          return p.then(next);
        };
        next().then(function () {
          if (!pages.length) {
            if (!done.length) { out.innerHTML = '<span style="color:var(--red)">⚠ ' + esc(probs.join(" · ") || "No course code columns were found.") + "</span>"; return; }
            sc.pm = pm;
            return kvSet("sfr_scan", sc).then(function () { toast("✔ Read: " + done.join("; ") + "." + (probs.length ? " Not read: " + probs.join(" · ") : ""), 7000); go("sfr", { src: "scan" }); });
          }
          var head = headingOf(pages.map(function (q) { return q.text; }).join("\n"), null, pages.map(function (q) { return q.text; }).join("\n").split("\n")), all_ = {}, prev = [], nst = 0;
          pages.forEach(function (q) { var r = sheetStats(q.words, prev, pm); prev = r.cols; nst += r.n;
            Object.keys(r.stats).forEach(function (k) { var s_ = all_[k] = all_[k] || { reg: 0, passes: 0 }; s_.reg += r.stats[k].reg; s_.passes += r.stats[k].passes; }); });
          var codes = Object.keys(all_);
          if (!codes.length) { out.innerHTML = '<span style="color:var(--red)">⚠ No course code columns were found. Take the photo straight, in good light, with the course codes at the top in view.</span>'; return; }
          var lv = head.level || "", ses = head.session || (S.data || {}).session || "", sem = head.semester || "First";
          var g = { sem: sem.toUpperCase(), level: lv, session: ses, desc: (lv + " " + (sem === "First" ? "1ST" : "2ND") + " SEMESTER " + ses + ", SESSION (" + ses.slice(0, 4) + " SET)").trim(),
            courses: codes.sort().map(function (k) { var s_ = all_[k]; return { code: k, name: curTitle(k), reg: s_.reg, passes: s_.passes, pct: s_.reg ? Math.round(s_.passes / s_.reg * 100) : 0 }; }) };
          g.overall = Math.round(g.courses.reduce(function (a2, c) { return a2 + c.pct; }, 0) / g.courses.length * 10) / 10;
          sc.groups.push(g); sc.pm = pm;
          return kvSet("sfr_scan", sc).then(function () { toast("✔ " + codes.length + " course(s), " + nst + " student row(s) read. Check the numbers.", 6000); go("sfr", { src: "scan" }); });
        }).catch(function (e) { out.innerHTML = '<span style="color:var(--red)">⚠ ' + esc(e.message || e) + "</span>"; });
      };
    });
    function bindSrc() { APP.querySelectorAll("[data-src]").forEach(function (b) { b.onclick = function () { go("sfr", { src: b.getAttribute("data-src") }); }; }); }
  };
  function sfrShow(gs, src) {
    if (!gs.length) return '<div class="card muted">' + (src === "results" ? "No result for this choice." : "Nothing read yet.") + "</div>";
    return gs.map(function (g, gi) {
      return '<div class="card"><b>' + esc(g.desc) + '</b><div style="margin:.4rem 0">' + expBar("sf" + src + gi, function () { return sfrSpec(g, src); }) + "</div>" +
        '<div style="overflow-x:auto"><table class="t rp"><tr><th>S/n</th><th>Course code</th><th>Course Name</th><th>Registered</th><th>Passes</th><th>Failures</th><th>% Success</th></tr>' +
        g.courses.map(function (c, i) {
          var ed_ = src === "scan";
          var inp = function (k) { return ed_ ? '<input class="cell-in" inputmode="numeric" data-g="' + gi + '" data-c="' + i + '" data-k="' + k + '" value="' + esc(c[k]) + '">' : esc(c[k]); };
          return "<tr><td>" + (i + 1) + "</td><td>" + esc(c.code) + "</td><td style=\"text-align:left\">" + (ed_ ? '<input class="cell-in wide" data-g="' + gi + '" data-c="' + i + '" data-k="name" value="' + esc(c.name) + '">' : esc(c.name)) + "</td><td>" + inp("reg") + "</td><td>" + inp("passes") + "</td><td>" + (c.reg - c.passes) + "</td><td>" + c.pct + "</td></tr>"; }).join("") +
        '<tr><td colspan="6" style="text-align:right"><b>OVERALL SUCCESS RATE</b></td><td><b>' + Number(g.overall).toFixed(2) + "%</b></td></tr></table></div>" +
        (src === "scan" ? '<div class="row" style="margin-top:.4rem"><input class="cell-in" style="flex:1" data-g="' + gi + '" data-k="desc" value="' + esc(g.desc) + '"><button class="btn small ghost" data-rmg="' + gi + '">Remove</button></div>' : "") + "</div>";
    }).join("");
  }
  function bindShow(gs, src, sc) {
    if (src !== "scan") return;
    APP.querySelectorAll(".cell-in").forEach(function (el) { el.onchange = function () {
      var g = gs[+el.getAttribute("data-g")], k = el.getAttribute("data-k");
      if (k === "desc") g.desc = el.value; else { var c = g.courses[+el.getAttribute("data-c")]; c[k] = k === "name" ? el.value : Math.max(0, parseInt(el.value, 10) || 0);
        if (c.passes > c.reg) c.passes = c.reg; c.pct = c.reg ? Math.round(c.passes / c.reg * 100) : 0; }
      g.overall = Math.round(g.courses.reduce(function (a2, c2) { return a2 + c2.pct; }, 0) / g.courses.length * 10) / 10;
      kvSet("sfr_scan", sc).then(function () { go("sfr", { src: "scan" }); });
    }; });
    APP.querySelectorAll("[data-rmg]").forEach(function (b) { b.onclick = function () { gs.splice(+b.getAttribute("data-rmg"), 1); kvSet("sfr_scan", sc).then(function () { go("sfr", { src: "scan" }); }); }; });
  }

  /* ---------------- practical coverage (HOD) ---------------- */
  var PHEAD = ["S/N", "COURSE TITLE", "COURSE CODE", "TOTAL NO. OF PRACTICALS", "NO. OF PRACTICALS CARRIED OUT", "PRACTICAL COVERAGE (%)"];
  function pctOf(done, total) { return done === null || done === undefined || !total ? null : Math.round(done / total * 1000) / 10; }
  SCREENS.praccov = function () {
    if (!isLead()) return go("prac");
    var dc = DC(), a = S.arg || {};
    APP.innerHTML = '<h1>🧪 Practical coverage</h1>';
    if (!dc || !(dc.prac || []).length) { if (!dc) needCopy(); else APP.innerHTML += '<div class="card">No practical course yet: the curriculum and the allocation come from the PC.</div>'; return; }
    var sem = a.sem || ((S.data || {}).semester) || "First", gs = dc.prac.filter(function (g) { return g.semester === sem; }), ses = (dc.prac[0] || {}).session || "";
    var waiting = []; gs.forEach(function (g) { g.rows.forEach(function (x) { if (x.total && !x.nil && (x.done === null || x.done === undefined)) waiting.push(x); }); });
    var spec = function () {
      var blocks = [], levels = [];
      gs.forEach(function (g) { if (levels.indexOf(g.level) < 0) levels.push(g.level); });
      levels.forEach(function (lv) {
        blocks.push({ h: "PROGRAMME: " + lv + "    SESSION: " + ses });
        gs.filter(function (g) { return g.level === lv; }).forEach(function (g) {
          var tot = 0, dn = 0, anyD = false, rows = g.rows.map(function (x, i) { if (x.total && !x.nil) tot += x.total; if (x.done !== null && x.done !== undefined && x.total) { dn += x.done; anyD = true; }
            var pc = pctOf(x.done, x.total); return [i + 1 + ".", x.title + (x.status === "E" ? " (Elective)" : ""), x.code.replace(" ", ""), x.nil || !x.total ? "Nil" : x.total, x.done === null || x.done === undefined ? "" : x.done, pc === null ? "" : pc]; });
          rows.push(["", "TOTAL", "", tot, anyD ? dn : "", anyD ? pctOf(dn, tot) : ""]);
          blocks.push({ h: "SEMESTER: " + sem.toUpperCase() + ", " + lv + " (" + (g.set || "") + " SET)", table: { cols: PHEAD, rows: rows }, foot: "OVERALL SUCCESS RATE = ________ %" });
        });
      });
      return { name: "Practical_Coverage_" + sem + "_Semester_" + ses, title: ["DEPARTMENT: " + String((S.data || {}).dept || "").replace(/^department of\s+/i, "").toUpperCase(), "PRACTICAL COVERAGE"], blocks: blocks, asAt: (dc.at || "").slice(0, 16) };
    };
    APP.innerHTML += '<div class="tabs3">' + ["First", "Second"].map(function (x) { return '<button data-sm="' + x + '" class="' + (x === sem ? "on" : "") + '">' + x + " semester " + esc(ses) + "</button>"; }).join("") + "</div>" +
      '<div class="card">' + expBar("pc", spec, "Practical coverage form") + '<div class="row" style="margin-top:.5rem"><button class="btn small" id="pc-tell">🔔 Tell every lecturer</button>' +
      '<label class="btn small ghost">📄 Upload the form (Word / Excel)<input type="file" id="pc-form" accept=".docx,.xlsx,.xls" hidden></label></div>' +
      '<p class="small muted">From the department copy of ' + esc((dc.at || "").slice(0, 16)) + '. Numbers typed here and messages go to the PC by themselves.</p></div>' +
      (waiting.length ? '<div class="card"><b>⏰ Not entered yet (' + waiting.length + ")</b>" + waiting.map(function (x) { return '<label class="chk" style="font-weight:600"><input type="checkbox" class="pc-w" value="' + esc(x.code) + '" checked> ' + esc(x.code) + " " + esc(x.title) + ' <span class="small muted">' + esc((x.lect[0] || [])[1] || "no lecturer") + "</span></label>"; }).join("") +
        '<button class="btn small" id="pc-rem" style="margin-top:.4rem">⏰ Remind the ticked lecturers</button></div>' : "") +
      gs.map(function (g, gi) {
        return '<div class="card"><b>' + esc(g.level) + " · " + esc(g.cls) + '</b><div style="overflow-x:auto"><table class="t rp"><tr><th>S/N</th><th>Course</th><th>Title</th><th>Total</th><th>Done</th><th>%</th><th>Lecturer</th></tr>' +
          g.rows.map(function (x, i) { var pc = pctOf(x.done, x.total);
            return "<tr><td>" + (i + 1) + "</td><td>" + esc(x.code) + '</td><td style="text-align:left;white-space:normal;min-width:9rem">' + esc(x.title) + '</td><td><input class="cell-in" data-pg="' + gi + '" data-pi="' + i + '" value="' + (x.nil ? "Nil" : esc(x.total || "")) + '"></td><td>' +
              (x.done === null || x.done === undefined ? '<span class="pill wait">waiting</span>' : x.done) + "</td><td>" + (pc === null ? "" : pc) + "</td><td>" + esc((x.lect[0] || [])[1] || "") + "</td></tr>"; }).join("") + "</table></div></div>";
      }).join("");
    APP.querySelectorAll("[data-sm]").forEach(function (b) { b.onclick = function () { go("praccov", { sem: b.getAttribute("data-sm") }); }; });
    APP.querySelectorAll("[data-pg]").forEach(function (el) { el.onchange = function () {
      var x = gs[+el.getAttribute("data-pg")].rows[+el.getAttribute("data-pi")], v = el.value.trim().toLowerCase();
      if (v === "nil" || v === "0") { x.nil = true; x.total = null; } else if (/^\d+$/.test(v)) { x.nil = false; x.total = +v; } else { toast("Type a number of practicals or Nil."); return; }
      dcSave(); queue("prac_plan", { items: [{ code: x.code, total: x.nil ? "nil" : x.total }] }, "Practicals of " + x.code + ": " + (x.nil ? "Nil" : x.total));
    }; });
    $("pc-tell").onclick = function () { if (confirm("Tell every lecturer with a practical course this " + sem + " semester? The message goes when the phone reaches the PC.")) queue("prac_tell", { session: ses, semester: sem, what: "tell" }, "Tell lecturers: practicals " + sem).then(function () { toast("📤 In the Outbox."); }); };
    var rm = $("pc-rem"); if (rm) rm.onclick = function () { var codes = [].slice.call(APP.querySelectorAll(".pc-w:checked")).map(function (c) { return c.value; }); if (!codes.length) return;
      queue("prac_tell", { session: ses, semester: sem, what: "remind", codes: codes }, "Remind " + codes.length + " lecturer(s): practicals").then(function () { toast("📤 In the Outbox: the reminders go when the phone reaches the PC."); }); };
    $("pc-form").onchange = function () {                 // read here, with no connection (the same rule as the PC)
      var f = this.files[0]; if (!f) return;
      tablesOfFile(f).then(function (tbs) {
        var got = {}, cre = /^\s*([A-Z]{3})\s?(\d{3})\s*$/;
        tbs.forEach(function (t) { t.forEach(function (r) {
          var cells = r.map(function (c) { return String(c == null ? "" : c).replace(/\s+/g, " ").trim(); });
          var ci = cells.findIndex(function (c) { return cre.test(c.toUpperCase()); }); if (ci < 0) return;
          var m = cre.exec(cells[ci].toUpperCase()), code = m[1] + " " + m[2];
          var val = cells.slice(ci + 1).filter(function (c) { return c; })[0] || "";
          if (/^\d{1,3}$/.test(val)) got[code] = +val; else if (/^(nil|none|-|0)$/i.test(val)) got[code] = null;
        }); });
        var codes = Object.keys(got);
        if (!codes.length) { toast("No course codes with a number of practicals were found in " + f.name + ".", 6000); return; }
        var hit = 0;
        dc.prac.forEach(function (g) { g.rows.forEach(function (x) { if (got.hasOwnProperty(nk(x.code).replace(/^([A-Z]{3})(\d{3})$/, "$1 $2"))) {
          var v = got[nk(x.code).replace(/^([A-Z]{3})(\d{3})$/, "$1 $2")]; x.nil = v === null; x.total = v === null ? null : v; hit++; } }); });
        dcSave();
        return queue("prac_plan", { items: codes.map(function (c) { return { code: c, total: got[c] === null ? "nil" : got[c] }; }) }, "Practical form " + f.name + " (" + codes.length + " courses)").then(function () {
          toast("🧪 " + codes.length + " course(s) read from " + f.name + (hit ? ", " + hit + " shown here" : "") + ". The PC gets them by itself.", 6000); go("praccov", { sem: sem }); });
      }).catch(function (e) { toast("⚠ Could not read " + f.name + ": " + (e.message || e), 6000); });
    };
  };

  /* ---------------- course allocation (HOD) ---------------- */
  function allocKey(al) { return "alloc_ops|" + al.session + "|" + al.semester; }
  SCREENS.allocedit = function () {
    if (!isLead()) return go("alloc");
    var dc = DC(), a = S.arg || {};
    APP.innerHTML = '<h1>📋 Course allocation</h1>';
    if (!dc) { needCopy(); return; }
    var list = dc.alloc || [];
    if (!list.length) { APP.innerHTML += '<div class="card">No allocation yet on the PC. Make the first one on the PC; after that you can change it here.</div>'; return; }
    var al = list[a.i || 0], staff = dc.staff || [], sname = {}; staff.forEach(function (s_) { sname[s_.id] = s_.name; });
    al.items.forEach(function (it) { if (!it.title || nk(it.title) === nk(it.code)) it.title = curTitle(it.code) || it.title; });
    kvGet(allocKey(al)).then(function (ops) {
      ops = Array.isArray(ops) ? ops : [];
      var by = {}; al.items.forEach(function (it, i) { (by[it.staff_id] = by[it.staff_id] || []).push([it, i]); });
      var order = staff.map(function (s_) { return s_.id; }).filter(function (id) { return by[id]; });
      var cur = (dc.cur_full || []).filter(function (c) { return c.semester === al.semester; });
      var spec = function () { var rows = [], n = 0; order.forEach(function (sid) { by[sid].forEach(function (p, j) { n++; rows.push([n, j === 0 ? sname[sid] || "" : "", p[0].code, p[0].title, p[0].cls, p[0].cu || "", p[0].practical ? "Practical" : ""]); }); });
        return { name: "Course_Allocation_" + al.semester + "_" + al.session, land: true, title: ["COURSE ALLOCATION", al.semester.toUpperCase() + " SEMESTER " + al.session + " SESSION"],
          blocks: [{ table: { cols: ["S/N", "Lecturer", "Course code", "Course title", "Class", "Units", "Note"], rows: rows } }].concat(al.notice ? [{ p: al.notice }] : []), asAt: (dc.at || "").slice(0, 16) }; };
      APP.innerHTML += (list.length > 1 ? '<select id="ae-i">' + list.map(function (x, i) { return '<option value="' + i + '"' + (i === (a.i || 0) ? " selected" : "") + ">" + esc(x.semester + " semester " + x.session) + "</option>"; }).join("") + "</select>" : "") +
        '<div class="card"><span class="pill ' + (al.status === "PUBLISHED" ? "ok" : "") + '">' + (al.status === "PUBLISHED" ? "Published" : "Draft") + "</span> " + esc(al.semester) + " semester " + esc(al.session) +
        '<div style="margin-top:.4rem">' + expBar("ae", spec) + "</div>" +
        '<div class="row" style="margin-top:.4rem"><button class="btn small ghost" id="ae-pub">' + (al.status === "PUBLISHED" ? "Take back to draft" : "📢 Publish to the lecturers") + "</button></div>" +
        (ops.length ? '<div class="note" style="margin:.5rem 0 0">' + ops.length + ' change(s) not yet sent. <button class="btn small" id="ae-send">📤 Save changes to the PC</button></div>' : '<p class="small muted">Change a lecturer, tick Practical or remove a course; then press Save changes to the PC (it waits in the Outbox if there is no connection).</p>') + "</div>" +
        order.map(function (sid) { return '<div class="card"><b>' + esc(sname[sid] || "?") + "</b>" + by[sid].map(function (p) { var it = p[0], i = p[1];
          return '<div class="al-it"><div><b>' + esc(it.code) + "</b> " + esc(it.title || "") + '<br><span class="small muted">' + esc(it.cls) + (it.cu ? " · " + it.cu + " units" : "") + "</span></div>" +
            '<div class="row" style="gap:.3rem"><select data-mv="' + i + '">' + staff.filter(function (s_) { return s_.active; }).map(function (s_) { return '<option value="' + s_.id + '"' + (s_.id === it.staff_id ? " selected" : "") + ">" + esc(s_.name) + "</option>"; }).join("") + "</select>" +
            '<label class="chk small"><input type="checkbox" data-pr="' + i + '"' + (it.practical ? " checked" : "") + "> Practical</label><button class=\"xbtn\" data-dl=\"" + i + '">✕</button></div></div>'; }).join("") + "</div>"; }).join("") +
        '<div class="card"><b>➕ Allocate a course</b><select id="ae-c" style="margin-top:.4rem">' + cur.map(function (c, i) { return '<option value="' + i + '">' + esc(c.code + " " + c.title + " (" + c.cls + ")") + "</option>"; }).join("") + "</select>" +
        '<select id="ae-s" style="margin-top:.4rem">' + staff.filter(function (s_) { return s_.active; }).map(function (s_) { return '<option value="' + s_.id + '">' + esc(s_.name) + "</option>"; }).join("") + "</select>" +
        '<label class="chk"><input type="checkbox" id="ae-p"> Practical only</label><button class="btn small" id="ae-add">Allocate</button></div>';
      var keep = function (op, msg) { ops.push(op); return Promise.all([kvSet(allocKey(al), ops), dcSave()]).then(function () { if (msg) toast(msg); go("allocedit", { i: a.i || 0 }); }); };
      var sel_ = $("ae-i"); if (sel_) sel_.onchange = function () { go("allocedit", { i: +sel_.value }); };
      APP.querySelectorAll("[data-mv]").forEach(function (el) { el.onchange = function () { var it = al.items[+el.getAttribute("data-mv")]; it.staff_id = +el.value;
        if (!it.id) ops.forEach(function (o) { if (o && o.op === "add" && o.code === it.code && o.cls === it.cls) o.staff_id = it.staff_id; });
        keep(it.id ? { op: "upd", id: it.id, staff_id: it.staff_id, practical: it.practical, code: it.code } : null); }; });
      APP.querySelectorAll("[data-pr]").forEach(function (el) { el.onchange = function () { var it = al.items[+el.getAttribute("data-pr")]; it.practical = el.checked ? 1 : 0;
        if (!it.id) ops.forEach(function (o) { if (o && o.op === "add" && o.code === it.code && o.cls === it.cls) o.practical = it.practical; });
        keep(it.id ? { op: "upd", id: it.id, staff_id: it.staff_id, practical: it.practical, code: it.code } : null); }; });
      APP.querySelectorAll("[data-dl]").forEach(function (b) { b.onclick = function () { var i = +b.getAttribute("data-dl"), it = al.items[i];
        if (!confirm("Remove " + it.code + " from " + (sname[it.staff_id] || "") + "?")) return; al.items.splice(i, 1);
        if (!it.id) { var k_ = -1; ops.forEach(function (o, j) { if (o && o.op === "add" && o.code === it.code && o.cls === it.cls) k_ = j; }); if (k_ >= 0) ops.splice(k_, 1); }
        keep(it.id ? { op: "del", id: it.id, code: it.code } : null); }; });
      $("ae-add").onclick = function () { var c = cur[+$("ae-c").value]; if (!c) return;
        var it = { id: 0, staff_id: +$("ae-s").value, code: c.code, title: c.title, cls: c.cls, ch: c.ch, cu: c.cu, practical: $("ae-p").checked ? 1 : 0, pos: 99 };
        al.items.push(it); keep({ op: "add", staff_id: it.staff_id, code: it.code, title: it.title, cls: it.cls, ch: it.ch, cu: it.cu, practical: it.practical }, "✔ " + c.code + " allocated."); };
      $("ae-pub").onclick = function () { al.status = al.status === "PUBLISHED" ? "DRAFT" : "PUBLISHED"; keep({ op: al.status === "PUBLISHED" ? "publish" : "unpublish" }); };
      var sd = $("ae-send"); if (sd) sd.onclick = function () {
        var real = ops.filter(function (o) { return o; });
        queue("alloc_ops", { session: al.session, semester: al.semester, ops: real }, "Allocation " + al.semester + " " + al.session + " (" + real.length + " change(s))")
          .then(function () { return kvSet(allocKey(al), []); }).then(function () { toast("📤 In the Outbox: saved on the PC when the phone reaches it."); go("allocedit", { i: a.i || 0 }); });
      };
    });
  };

  /* ---------------- curriculum upload: read on the phone at once, and by the PC when connected ---------------- */
  function readCurriculum(buf) {
    return pdfTables(buf).then(function (tbs) {
      var rows = tbs[0], text = tbs.text, prog = /higher\s+national\s+diploma/i.test(text) ? "HND" : "ND", year = 1, sem = "First", out = [], last = -1;
      var dept = ((DC() && DC().cur_full) || []).map(function (c) { return (c.cls || "").replace(/^(H?ND)\s*\d\s*/, ""); }).filter(function (x) { return x; })[0] || "Civil";
      rows.forEach(function (cells) {
        var line = cells.join(" ").replace(/\s+/g, " ").trim();
        if (/^year\s+(one|1|i)\b/i.test(line)) year = 1; else if (/^year\s+(two|2|ii)\b/i.test(line)) year = 2;
        if (/^semester\s+(one|1|i)\b/i.test(line)) sem = "First"; else if (/^semester\s+(two|2|ii)\b/i.test(line)) sem = "Second";
        var m = /^([A-Z]{3,4})\s?(\d{3})\s+(.+?)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\b/.exec(line);
        if (!m && out.length && last === out.length && /^[A-Za-z][A-Za-z &,'()\-]{2,40}$/.test(line) && !/total|year|semester|course|code|elective|lecture|tutorial|practical|credit|hours?|units?/i.test(line)) {
          out[out.length - 1].title += " " + line; last = -1; return; }      // a long title that went on to the next line
        last = m ? out.length + 1 : -1;
        if (m) out.push({ code: m[1] + " " + m[2], title: m[3].trim(), cls: prog + " " + year + " " + dept, semester: sem, ch: +m[8], cu: +m[7], cr: "phone" });
      });
      var seen = {}; return out.filter(function (c) { var k = c.code + "|" + c.cls + "|" + c.semester; if (seen[k]) return false; seen[k] = 1; return true; });
    });
  }

  /* ===================== 🖥 this phone as the department PC (the real app runs inside the Android app) ===================== */
  function pcInfo() { try { return JSON.parse(BRIDGE.pcState()); } catch (e) { return null; } }
  var pcCb = null; window.TOPS_pc = function (what, r) { var f = pcCb; pcCb = null; if (f) f(what, r); };
  SCREENS.pcmode = function () {
    var st = BRIDGE && BRIDGE.pcState ? pcInfo() : null;
    if (!st) { APP.innerHTML = '<h1>🖥 This phone as the PC</h1><div class="card">This works in the TOPS Results Android app.</div>'; return; }
    var admin = S.user && S.user.role === "admin" && S.token && S.base && S.base.indexOf("127.0.0.1") < 0;
    var hot = (st.addresses || []).filter(function (a) { return a.url.indexOf("127.0.0.1") < 0; });
    APP.innerHTML = '<h1>🖥 This phone as the PC</h1>' +
      '<div class="card"><p style="margin-top:0">The real TOPS Result Web runs on this phone, the same as on the department PC. Turn on this phone\'s <b>hotspot</b>; other phones and laptops join it and open the address below. The HOD, lecturers and students use everything exactly as on the PC, and every export comes in PDF, Word and Excel.</p>' +
      '<div class="row" style="align-items:center"><span class="pill ' + (st.running ? "ok" : "") + '">' + (st.running ? "● Running" : "Stopped") + "</span>" +
      (st.running ? '<button class="btn small red" id="pc-stop">Stop</button><button class="btn small" id="pc-open">Open the full app here</button>' : '<button class="btn gold" id="pc-start">▶ Start as the PC</button>') + "</div>" +
      (st.error ? '<div class="note bad small" style="margin-top:.5rem;white-space:pre-wrap">' + esc(String(st.error).slice(-600)) + "</div>" : "") +
      (st.running ? '<h2>Addresses for the others</h2>' + (hot.length ? hot.map(function (a) { return '<div class="card" style="margin:.3rem 0"><b>' + esc(a.name) + '</b><br><span style="font-size:1.2rem;font-weight:800">' + esc(a.url) + '</span> <button class="btn small ghost" data-sh="' + esc(a.url) + '">📲 Share</button></div>'; }).join("") :
        '<div class="note small">Turn on the hotspot (or join a WiFi), then press ⟳.</div>') + '<button class="btn small ghost" id="pc-re">⟳ Refresh</button>' : "") +
      (!st.has_data && !st.running ? '<p class="small muted">The first start makes an empty app (Easyplenty, password 123), unless you take the department from the PC first (below).</p>' : "") + "</div>" +
      '<div class="card"><h2 style="margin-top:0">🔁 One department, one master</h2><p class="small">To work with the department\'s data here, take the whole department from the PC (every result, account, file). When you are back, send it back to the PC. Both keep a safety copy of what they had.</p>' +
      (admin ? '<div class="row"><button class="btn small" id="pc-take">⬇ Take the department from the PC</button><button class="btn small ghost" id="pc-give">⬆ Send it back to the PC</button></div><p class="small muted" id="pc-out">PC: ' + esc(S.base) + "</p>" :
        '<p class="small muted">To move the department, sign this phone app in to the department PC as the person who looks after the app (Easyplenty), on the department WiFi.</p>') + "</div>" +
      '<div class="card small muted">Keep the phone charging while it serves a class: the hotspot and the app use the battery. The phone keeps running the app with the screen off (see the notification).</div>' +
      (!inApp() ? '<div class="row"><button class="btn ghost" id="pc-back">◀ Back to sign in</button></div>' : "");
    if ($("pc-back")) $("pc-back").onclick = function () { S.pinOk = false; go("login"); };
    var b;
    if ((b = $("pc-start"))) b.onclick = function () { BRIDGE.pcStart(); toast("Starting… (the first start takes up to a minute)", 6000); var n = 0, t = setInterval(function () { var x = pcInfo(); if ((x && (x.running || x.error)) || ++n > 60) { clearInterval(t); go("pcmode"); } }, 1500); };
    if ((b = $("pc-stop"))) b.onclick = function () { if (confirm("Stop the app on this phone? The others are disconnected.")) { BRIDGE.pcStop(); setTimeout(function () { go("pcmode"); }, 1200); } };
    if ((b = $("pc-open"))) b.onclick = function () { location.href = st.local + "/"; };
    if ((b = $("pc-re"))) b.onclick = function () { go("pcmode"); };
    APP.querySelectorAll("[data-sh]").forEach(function (x) { x.onclick = function () { var u = x.getAttribute("data-sh");
      if (BRIDGE.shareText) BRIDGE.shareText("TOPS Result Web: join my hotspot, then open " + u); }; });
    if ((b = $("pc-take"))) b.onclick = function () {
      if (!confirm("Take the whole department from the PC to this phone?\n\nThe PC stays as it is (nothing is deleted there). Work on the phone from now on, and send it back to the PC when you return.")) return;
      $("pc-out").textContent = "⏳ Copying the department from the PC… (keep the phone on the department WiFi)";
      pcCb = function (w, r) { $("pc-out").textContent = r === "ok" ? "✔ The department is on this phone. Press Start as the PC." : "⚠ " + r; if (r === "ok") toast("✔ The department is on this phone.", 5000); };
      if (st.running) { BRIDGE.pcStop(); }
      setTimeout(function () { BRIDGE.pcTake(S.base, S.token); }, 800);
    };
    if ((b = $("pc-give"))) b.onclick = function () {
      if (!confirm("Send the whole department from this phone back to the PC?\n\nThe PC keeps a safety copy of what it had, then takes everything done on this phone.")) return;
      $("pc-out").textContent = "⏳ Sending the department to the PC…";
      pcCb = function (w, r) { $("pc-out").textContent = r === "ok" ? "✔ The department is back on the PC." : "⚠ " + r; if (r === "ok") toast("✔ The department is back on the PC.", 5000); };
      BRIDGE.pcGive(S.base, S.token);
    };
  };

  /* ---------------------------------- outbox ---------------------------------- */
  var KIND = { sheet: "📄 Result", prac: "🧪 Practicals", answer: "📨 Answer", draft: "✨ Draft", exam: "📝 Theory questions", cbt: "☑ CBT questions", note: "📘 Lecture note", acct: "👤 My account", sheet_del: "🗑 Delete", prac_tell: "🔔 Practicals", prac_plan: "🧪 Practicals", prac_form: "🧪 Practical form", alloc_ops: "📋 Allocation", curfile: "📚 Curriculum", folder_ops: "🗂 Folders", mail_sheet: "📧 Email", approve_folder: "✅ Approve folder", reg_ops: "👥 Register", unsend: "↩ Cancel sending" };
  SCREENS.outbox = function () {
    all("outbox").then(function (xs) {
      xs.sort(function (a, b) { return b.at - a.at; });
      var open = xs.filter(function (x) { return x.state !== "sent"; }), done = xs.filter(function (x) { return x.state === "sent"; });
      var html = '<h1>Outbox</h1><div class="card small">Everything you do on the phone waits here and goes to the department PC by itself when the phone reaches it. <div class="row" style="margin-top:.5rem"><button class="btn small" id="o-sync">⟳ Send now</button>' + (done.length ? '<button class="btn small ghost" id="o-clear">Clear the sent list</button>' : "") + "</div></div>";
      if (!xs.length) html += '<div class="card center muted">Nothing waiting.</div>';
      html += open.concat(done.slice(0, 20)).map(function (x) {
        var st = { wait: '<span class="pill wait">Waiting</span>', retry: '<span class="pill wait">Will try again</span>', sending: '<span class="pill blue">Sending…</span>',
          sent: '<span class="pill ok">✔ Sent</span>', problem: '<span class="pill bad">⚠ Not taken</span>', conflict: '<span class="pill bad">⚠ Choose</span>' }[x.state] || "";
        var act = "";
        if (x.state === "conflict") act = '<div class="note bad" style="margin:.5rem 0 0">' + esc(x.msg) + '<div class="row" style="margin-top:.5rem"><button class="btn small red" data-force="' + x.cid + '">Use mine (replace it)</button><button class="btn small ghost" data-drop="' + x.cid + '">Keep the PC\'s</button></div></div>';
        else if (x.state === "problem") act = '<div class="note bad" style="margin:.5rem 0 0">' + esc(x.msg) + '<div class="row" style="margin-top:.5rem"><button class="btn small" data-retry="' + x.cid + '">Try again</button><button class="btn small ghost" data-drop="' + x.cid + '">Remove</button></div></div>';
        else if (x.msg) act = '<p class="small ' + (x.state === "sent" ? "" : "muted") + '" style="margin:.3rem 0 0">' + esc(x.msg) + "</p>";
        return '<div class="card"><div class="row" style="justify-content:space-between"><div><b>' + (KIND[x.kind] || x.kind) + "</b> " + esc(x.label) + '<br><span class="small muted">' + fmtAt(x.at) + (x.done_at ? " · sent " + esc(x.done_at) : "") + "</span></div>" + st + "</div>" + act + "</div>";
      }).join("");
      APP.innerHTML = html;
      $("o-sync").onclick = function () { sync(true); };
      var cl = $("o-clear"); if (cl) cl.onclick = function () { Promise.all(done.map(function (x) { return del("outbox", x.cid); })).then(render); };
      APP.querySelectorAll("[data-force]").forEach(function (b) { b.onclick = function () {
        if (!confirm("Replace the copy on the PC with the one on this phone?")) return;
        getOne("outbox", b.getAttribute("data-force")).then(function (x) {
          return del("outbox", x.cid).then(function () { x.data.force = true; return queue(x.kind, x.data, x.label, x.key); }); }).then(render); }; });
      APP.querySelectorAll("[data-drop]").forEach(function (b) { b.onclick = function () {
        getOne("outbox", b.getAttribute("data-drop")).then(function (x) {
          return del("outbox", x.cid).then(function () { if (x.kind === "sheet" && x.key) return del("local", x.key); }); })
          .then(function () { toast("Removed. The PC's copy stays."); sync(); render(); }); }; });
      APP.querySelectorAll("[data-retry]").forEach(function (b) { b.onclick = function () {
        getOne("outbox", b.getAttribute("data-retry")).then(function (x) {
          return del("outbox", x.cid).then(function () { return queue(x.kind, x.data, x.label, x.key); }); }).then(render); }; });
    });
  };

  /* ---------------------------------- practicals, requests, lists ---------------------------------- */
  SCREENS.prac = function () {
    var p = (S.data && S.data.practicals) || { rows: [] };
    if (!p.rows.length) { APP.innerHTML = '<h1>Practicals</h1><div class="card">None of your courses this semester has practicals.</div>'; return; }
    APP.innerHTML = '<h1>Practicals</h1><p class="small muted">' + esc(p.semester) + " semester " + esc(p.session) + "</p>" + p.rows.map(function (r, i) {
      var items = r.items || [];
      return '<div class="card"><div class="row" style="justify-content:space-between"><div><b>' + esc(r.code) + "</b> " + esc(r.title) + '</div><span class="pill">' + r.total + " practicals</span></div>" +
        (items.length ? '<details style="margin-top:.5rem"><summary>What to cover (' + items.length + ")</summary><ol class=\"small\" style=\"padding-left:1.2rem\">" + items.map(function (it) {
          return "<li>" + (it.weeks ? "<b>Week " + esc(it.weeks) + ":</b> " : "") + esc(it.text) + "</li>"; }).join("") + "</ol></details>" : "") +
        '<label class="f">Number carried out (0 to ' + r.total + ')</label><div class="row"><input id="pr-' + i + '" inputmode="numeric" style="flex:1" value="' + (r.done === null || r.done === undefined ? "" : r.done) + '"><button class="btn" data-pr="' + i + '">Save</button></div>' +
        (r.pct !== null && r.pct !== undefined ? '<p class="small" style="margin:.3rem 0 0">On the PC: ' + r.done + " of " + r.total + " = <b>" + r.pct + "%</b></p>" : "") + "</div>";
    }).join("");
    APP.querySelectorAll("[data-pr]").forEach(function (b) { b.onclick = function () {
      var i = +b.getAttribute("data-pr"), r = p.rows[i], v = $("pr-" + i).value.trim();
      if (v !== "" && (!/^\d+$/.test(v) || +v > r.total)) { toast("Type a number from 0 to " + r.total + "."); return; }
      queue("prac", { session: p.session, semester: p.semester, code: r.code, done: v }, r.code + ": " + (v || "cleared"))
        .then(function () { r.done = v === "" ? null : +v; r.pct = v === "" ? null : Math.round(1000 * v / r.total) / 10; kvSet("data", S.data); toast("📤 In the Outbox."); });
    }; });
  };

  SCREENS.req = function () {
    var rs = (S.data && S.data.requests) || [];
    if (!rs.length) { APP.innerHTML = '<h1>Requests</h1><div class="card">No open request from the department.</div>'; return; }
    APP.innerHTML = '<h1>Requests</h1>' + rs.map(function (r, i) {
      return '<div class="card"><b>' + esc(r.title) + "</b>" + (r.due ? ' <span class="pill wait">by ' + esc(r.due) + "</span>" : "") +
        (r.body ? '<p class="small" style="white-space:pre-wrap">' + esc(r.body) + "</p>" : "") +
        (r.my_text || r.my_file ? '<p class="small"><span class="pill ok">✔ Answered</span> ' + esc(r.my_text || "") + (r.my_file ? " 📎 " + esc(r.my_file) : "") + "</p>" : "") +
        '<label class="f">Your answer</label><textarea id="rq-t' + i + '" rows="3">' + esc(r.my_text || "") + '</textarea>' +
        '<label class="f">File' + (r.want_file ? " (needed)" : "") + '</label><input type="file" id="rq-f' + i + '">' +
        '<div class="row" style="margin-top:.6rem"><button class="btn" data-rq="' + i + '">📨 Send my answer</button></div></div>';
    }).join("");
    APP.querySelectorAll("[data-rq]").forEach(function (b) { b.onclick = function () {
      var i = +b.getAttribute("data-rq"), r = rs[i], t = $("rq-t" + i).value.trim(), f = $("rq-f" + i).files[0];
      if (!t && !f) { toast("Type your answer or choose the file."); return; }
      if (f && f.size > 15 * 1024 * 1024) { toast("The file is too big (15 MB at most)."); return; }
      var go_ = function (b64) {
        queue("answer", { rid: r.id, text: t, fname: f ? f.name : "", b64: b64 || "" }, r.title).then(function () {
          r.my_text = t; if (f) r.my_file = f.name; kvSet("data", S.data); toast("📤 In the Outbox."); render(); });
      };
      if (!f) return go_("");
      var fr = new FileReader(); fr.onload = function () { go_(String(fr.result).split(",")[1]); }; fr.readAsDataURL(f);
    }; });
  };

  SCREENS.alloc = function () {
    var a = (S.data && S.data.allocation) || [], by = {};
    a.forEach(function (x) { (by[x.cls] = by[x.cls] || []).push(x); });
    APP.innerHTML = '<h1>Course allocation</h1><p class="small muted">' + esc(S.data.semester) + " semester " + esc(S.data.session) + "</p>" +
      (a.length ? Object.keys(by).map(function (k) {
        return '<div class="card"><h2>' + esc(k) + '</h2><table class="t">' + by[k].map(function (x) {
          var me = S.user && x.staff && S.user.name && x.staff.toLowerCase().indexOf(S.user.name.split(" ").slice(-1)[0].toLowerCase()) >= 0;
          return "<tr" + (me ? ' style="background:#effaf3"' : "") + "><td><b>" + esc(x.code) + "</b><br><span class=\"small\">" + esc(x.title) + (x.practical ? " (practical)" : "") + "</span></td><td class=\"small\">" + esc(x.staff) + "</td></tr>"; }).join("") + "</table></div>";
      }).join("") : '<div class="card">The Course Allocation is not published yet.</div>');
  };

  SCREENS.tt = function () {
    var t = S.data && S.data.timetable;
    if (!t || !t.slots.length) { APP.innerHTML = '<h1>Time table</h1><div class="card">' + (t ? "None of your courses is on the time table." : "The time table is not published yet.") + "</div>"; return; }
    var by = {}; t.slots.forEach(function (s) { (by[s.day] = by[s.day] || []).push(s); });
    APP.innerHTML = '<h1>My time table</h1>' + Object.keys(by).map(function (d) {
      return '<div class="card"><h2>' + esc(d) + '</h2><ul class="list">' + by[d].map(function (s) {
        return "<li><b>" + esc(s.period) + "</b> · " + esc(s.code) + " · " + esc(s.cls) + (s.venue ? " · " + esc(s.venue) : "") + "</li>"; }).join("") + "</ul></div>"; }).join("");
  };

  SCREENS.notes = function () {
    var n = (S.data && S.data.notes) || [];
    APP.innerHTML = '<h1>Notices</h1><div class="card">' + (n.length ? '<ul class="list">' + n.map(function (x) {
      return "<li>" + esc(x.icon) + " " + (x.seen ? "" : "<b>") + esc(x.text) + (x.seen ? "" : "</b>") + '<br><span class="small muted">' + esc((x.at || "").slice(0, 16)) + "</span></li>"; }).join("") + "</ul>" : "No notices.") + "</div>";
  };

  SCREENS.more = function () {
    APP.innerHTML = '<h1>More</h1>' + fullCard() + '<div class="tiles">' + tile("prac", "🧪", "Practicals", "Numbers carried out") + tile("req", "📨", "Requests", "Answer the department") +
      tile("alloc", "📋", "Allocation", "This semester") + tile("tt", "🗓", "Time table", "My classes") + tile("notes", "🔔", "Notices", "From the department") +
      tile("exams", "🖊", "Exam questions", "Theory and CBT") + (viewsHave().length ? tile("reports", "📊", "Reports", "Read offline") : "") + tile("drafts", "📘", "Notes and AI drafts", "Kept on this phone") + tile("account", "👤", "My account", "Password, signature, AI key") + (BRIDGE && BRIDGE.pcState ? tile("pcmode", "🖥", "This phone as the PC", "Hotspot, everyone connects") : "") + tile("settings", "⚙", "Settings", "Fingerprint, PIN, sign out") + "</div>";
    APP.querySelectorAll("[data-go]").forEach(function (a) { a.onclick = function () { go(a.getAttribute("data-go")); }; });
    bindFull();
  };

  /* the full app of the PC (everything the PC does), opened already signed in */
  var FULL = [["/", "🏠", "Full app"], ["/sheet/new", "➕", "New result sheet"], ["/saved", "📂", "Load saved work"],
              ["/exams", "🖊", "Exam questions"], ["/lecture-notes", "📘", "Lecture notes (AI)"], ["/draw", "🤖", "AI in class"],
              ["/broadsheet", "▦", "Broadsheet and GPA"], ["/curriculum/plans", "🗓", "Course curriculum"]];
  var FULL_LEAD = [["/allocation", "📋", "Course allocation"], ["/saved/collation", "📥", "Results collation"], ["/saved/exams", "📝", "Exam collation"],
                   ["/accreditation", "📊", "Success Failure Rate"], ["/practicals", "🧪", "Practical coverage"], ["/whatsapp", "📲", "WhatsApp"]];
  var PHONE_DO = { "/sheet/new": ["newsheet"], "/saved": ["results"], "/exams": ["exams"], "/lecture-notes": ["ai", { kind: "note" }],
    "/draw": ["ai", { kind: "class" }], "/broadsheet": ["mybs"], "/curriculum/plans": ["curr"], "/practicals": ["prac"], "/allocation": ["allocedit"] };
  function fullCard() {
    var lead = S.user && ["admin", "hod", "examiner"].indexOf(S.user.role) >= 0;
    var items = FULL.slice(1).concat(lead ? FULL_LEAD : []);
    return '<div class="card"><div class="row" style="justify-content:space-between"><b>📱 Everything the PC can do</b><span class="pill ok">Works offline</span></div>' +
      '<p class="small muted" style="margin:.3rem 0 .5rem">On this phone, with or without the PC. What you make waits in the Outbox and goes to the PC when the phone reaches it.</p>' +
      '<div class="row">' + items.map(function (x) {
        return '<button class="btn small ghost" data-do="' + x[0] + '">' + x[1] + " " + esc(x[2]) + "</button>"; }).join("") + "</div>" +
      '<div class="row" style="margin-top:.6rem;align-items:center"><button class="btn small" data-full="/"' + (S.online ? "" : " disabled") + '>🖥 Open the full app on the PC</button>' +
      '<span class="small muted">' + (S.online ? "Connected" : "Needs the department WiFi") + "</span></div></div>";
  }
  function bindFull() {
    APP.querySelectorAll("[data-full]").forEach(function (b) { b.onclick = function () { openFull(b.getAttribute("data-full")); }; });
    APP.querySelectorAll("[data-do]").forEach(function (b) { b.onclick = function () {
      var k = b.getAttribute("data-do"), t = PHONE_DO[k], v = (S.data && S.data.views) || {};
      if (isLead() && { "/accreditation": 1, "/practicals": 1 }[k]) return go(k === "/accreditation" ? "sfr" : "praccov");
      if (t) return go(t[0], t[1]);
      var rk = { "/saved/collation": "collation", "/saved/exams": "exams", "/accreditation": "sfr" }[k];
      if (rk) { if (v[rk]) return go("report", { k: rk, i: 0 }); toast("It comes from the PC with the next update of the phone (your copy to read offline).", 5000); return; }
      if (k === "/whatsapp") { toast("On the phone: open any report, result or paper and press 📲 All three, then choose WhatsApp.", 6000); return go("reports"); }
    }; });
  }
  function openFull(to) {
    toast("Opening the full app…");
    api("/api/m/web?to=" + encodeURIComponent(to || "/"), {}).then(function (j) {
      if (!j.ok) { toast("⚠ " + (j.error || "The PC did not open it.")); return; }
      location.href = S.base + j.path;
    }, function () { toast("No connection to the department PC."); });
  }

  SCREENS.settings = function () {
    var bs = bioState();
    APP.innerHTML = '<h1>Settings</h1><div class="card"><p style="margin-top:0">Signed in as <b>' + esc(S.user ? S.user.name : "") + "</b><br>PC address: <b>" + esc(S.base) + "</b><br>TOPS CIVIL ENG APP v" + VERSION + "</p>" +
      '<div class="row"><button class="btn" id="st-acc">👤 My account</button><button class="btn ghost" id="st-ai">🤖 My AI key</button></div></div>' +
      '<div class="card"><b>Opening the app</b><p class="small muted">The app always asks you to sign in when it opens, and again after a minute away.</p>' +
      (bs === "no" ? "" : '<label class="chk"><input type="checkbox" id="st-bio"' + (bs !== "ok" ? " disabled" : "") + "> 🫆 Sign in with my fingerprint</label>" +
        (bs === "none" ? '<p class="small muted">Add a fingerprint in the phone\'s settings (Security) first.</p>' : "")) +
      '<div class="row" style="margin-top:.6rem"><button class="btn ghost" id="st-pin">Change my PIN</button><button class="btn ghost" id="st-lock">🔒 Lock now</button>' +
      (BRIDGE || !isServed() ? '<button class="btn ghost" id="st-addr">Change the PC address</button>' : "") + "</div></div>" +
      '<div class="card"><b>Sign out of this phone</b><p class="small muted">Removes your results, drafts and AI key from this phone. Items still in the Outbox are lost.</p><button class="btn red" id="st-out">Sign out</button></div>';
    $("st-acc").onclick = function () { go("account"); };
    $("st-ai").onclick = function () { go("account", { ai: true }); };
    var cb = $("st-bio");
    if (cb) {
      kvGet("bio").then(function (v) { cb.checked = !!v; });
      cb.onchange = function () {
        if (!cb.checked) { kvSet("bio", false); toast("Fingerprint sign in is off."); return; }
        bioAsk("Fingerprint for TOPS Results", "Touch the sensor to confirm").then(function (a) {
          if (a === "ok") { kvSet("bio", true); toast("✔ Fingerprint sign in is on."); } else { cb.checked = false; }
        });
      };
    }
    $("st-pin").onclick = function () { go("pin", { setup: true, change: true }); };
    $("st-lock").onclick = function () { lock(); };
    var a = $("st-addr"); if (a) a.onclick = function () { go("setup"); };
    $("st-out").onclick = function () {
      all("outbox").then(function (xs) {
        var w = xs.filter(function (x) { return x.state !== "sent"; }).length;
        if (!confirm(w ? w + " item(s) are still waiting in the Outbox and will be lost. Sign out anyway?" : "Sign out of this phone?")) return;
        if (S.online) api("/api/m/logout", {}).catch(function () {});
        wipe("Signed out.");
      });
    };
  };

  /* ---------------------------------- My account: the same settings as on the PC ------------------------------ */
  function acct() { return (S.data && S.data.account) || {}; }
  function hasSig() { return !!((S.user && S.user.signature) || acct().signature); }
  function acctSend(data, label, onlineOnly) {
    var done = function (j) {
      if (j.account && S.data) { S.data.account = j.account; kvSet("data", S.data); }
      if (j.user) { S.user = j.user; kvSet("user", j.user); }
      toast((j.ok ? "" : "⚠ ") + j.msg, 5000);
      return j;
    };
    if (!S.online && onlineOnly) { toast("This needs the department PC (your password is checked there). Connect to the PC and try again.", 5500); return Promise.resolve({ ok: false }); }
    return (S.online ? api("/api/m/account", data, 90000).then(function (j) { if (!j.ok && j._status === 401) throw new Error("signin"); return done(j); }) : Promise.reject(new Error("offline")))
      .catch(function (e) {
        if (onlineOnly || (e && e.message === "signin")) { toast("⚠ No answer from the PC. Try again when connected."); return { ok: false }; }
        return queue("acct", data, label).then(function () { toast("📤 In the Outbox: it is saved on the PC as soon as the phone reaches it.", 4500); return { ok: true, queued: true }; });
      });
  }
  /* ---- 🤖 AI keys: my own key (works anywhere with internet), and for the Admin the department's key ---- */
  var AI_PROV = { gemini: "Google Gemini", openai: "OpenAI (ChatGPT)", claude: "Claude (Anthropic)" };
  var AI_MODELS = { gemini: ["gemini-flash-latest", "gemini-3.8-flash", "gemini-2.5-flash"],       // only used when the key cannot list its models
    openai: ["gpt-5-mini", "gpt-4.1-mini", "gpt-4o-mini"], claude: ["claude-haiku-4-5", "claude-sonnet-5-5", "claude-sonnet-4-5"] };
  var AI_GET = { gemini: "https://aistudio.google.com/apikey", openai: "https://platform.openai.com/api-keys", claude: "https://console.anthropic.com/settings/keys" };
  function openLink(u) { if (BRIDGE && BRIDGE.openUrl) BRIDGE.openUrl(u); else window.open(u, "_blank"); }
  /* the models this key may use, asked from the AI itself (Google retires models often), best first */
  function aiModels(pv, k) {
    var ver = function (m) { var x = /(\d+(?:\.\d+)?)/.exec(m); return x ? parseFloat(x[1]) : 0; };
    if (pv === "gemini") return fetch("https://generativelanguage.googleapis.com/v1beta/models?pageSize=200", { headers: { "x-goog-api-key": k } })
      .then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(aiErr(r.status, j));
        var ms = (j.models || []).filter(function (m) { return (m.supportedGenerationMethods || []).indexOf("generateContent") >= 0; })
          .map(function (m) { return String(m.name || "").replace(/^models\//, ""); })
          .filter(function (n) { return /^gemini/.test(n) && !/embed|image|tts|audio|live|vision|aqa|robotics|computer|learnlm|native/.test(n); });
        var score = function (n) { return (/flash/.test(n) ? 100 : 0) - (/lite/.test(n) ? 30 : 0) - (/preview|exp/.test(n) ? 20 : 0) + (/latest/.test(n) ? 5 : 0) + ver(n) * 10; };
        return ms.sort(function (x, y) { return score(y) - score(x); }); }); });
    if (pv === "openai") return fetch("https://api.openai.com/v1/models", { headers: { Authorization: "Bearer " + k } })
      .then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(aiErr(r.status, j));
        var ms = (j.data || []).map(function (m) { return m.id; }).filter(function (n) { return /^(gpt|o\d)/.test(n) && !/audio|realtime|image|transcribe|tts|search|instruct|embedding/.test(n); });
        var score = function (n) { return (/mini/.test(n) ? 100 : 0) - (/nano/.test(n) ? 20 : 0) + ver(n.replace(/^o/, "")) * 10; };
        return ms.sort(function (x, y) { return score(y) - score(x); }); }); });
    return fetch("https://api.anthropic.com/v1/models?limit=100", { headers: { "x-api-key": k, "anthropic-version": "2023-06-01", "anthropic-dangerous-direct-browser-access": "true" } })
      .then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(aiErr(r.status, j));
        var ms = (j.data || []).map(function (m) { return m.id; });
        var score = function (n) { return (/haiku/.test(n) ? 100 : /sonnet/.test(n) ? 80 : 0) + ver(n.replace(/^claude-[a-z]+-/, "")) * 10; };
        return ms.sort(function (x, y) { return score(y) - score(x); }); }); });
  }
  function aiTest(pv, k, model) {                       // try the key; the first model that answers is kept
    var list = [model].concat(AI_MODELS[pv] || []).filter(function (m) { return m; }), tried = {}, i = 0, found = [];
    var add = function (ms, front) { ms = ms.filter(function (m) { return m && !tried[m]; }); list = front ? ms.concat(list) : list.concat(ms); };
    var next = function (last) {
      while (i < list.length && tried[list[i]]) i++;
      if (i >= list.length) return Promise.reject(last || new Error("no model answered"));
      var m = list[i++]; tried[m] = 1;
      return callAI("Reply with the single word OK.", { provider: pv, key: k, model: m }).then(function () { S.aiFound = found; return m; }, function (e) {
        var t = String(e && e.message || e), sug = /models\/([A-Za-z0-9._\-]+)\s+for/.exec(t) || /use\s+(?:models\/)?((?:gemini|gpt|claude)[A-Za-z0-9._\-]*)/i.exec(t);
        if (/refused|limit/.test(t)) throw e;              // a wrong key or the daily limit: other models will not help
        if (sug) add([sug[1]], true);
        return next(e);
      });
    };
    return aiModels(pv, k).then(function (ms) { found = ms; add(ms.slice(0, 8), true); }, function (e) {
      if (/refused|limit/.test(String(e && e.message || e))) throw e; }).then(function () { if (model) { list = [model].concat(list.filter(function (x) { return x !== model; })); } return next(); });
  }
  function aiCard(ai, prov) {
    var own = S.ownAI || ((S.data || {}).ai || {}).own, pv = (own && own.provider) || ai.provider || "gemini";
    var now = own ? "✔ " + esc(AI_PROV[own.provider] || own.provider) + " key on this phone (" + esc(String(own.key || "").slice(0, 4) + "…" + String(own.key || "").slice(-4)) + "), model " + esc(own.model || "") + (own.ok_at ? ", tested " + esc(own.ok_at) : "")
      : (ai.has ? "On the PC: " + esc(prov[ai.provider] || ai.provider) + " " + esc(ai.masked) + (ai.ok_at ? " ✔ works" : (ai.error ? " ⚠ " + esc(ai.error) : "")) : "None yet.");
    var dept = ((S.data || {}).ai || {}).dept;
    return '<div class="card" id="ai-card"><h2>🤖 My own AI key</h2>' +
      '<p class="small">' + now + "</p>" +
      '<p class="small muted">With your own key the AI (exam questions, CBT, lecture notes, AI in class) works on this phone with mobile data or WiFi, without the PC. A free Google Gemini key is enough.' +
      (dept && !own ? " Until you add one, you use the department's key." : "") + "</p>" +
      '<label class="f">AI</label><select id="ai-p">' + Object.keys(AI_PROV).map(function (k) { return '<option value="' + k + '"' + (k === pv ? " selected" : "") + ">" + AI_PROV[k] + (k === "gemini" ? " (free key)" : "") + "</option>"; }).join("") + "</select>" +
      '<button class="btn small ghost" id="ai-get" style="margin-top:.4rem">🔗 Get a key</button>' +
      '<label class="f">Key</label><div class="row" style="flex-wrap:nowrap"><input id="ai-k" type="password" placeholder="Paste the key here" autocomplete="off" autocapitalize="off" spellcheck="false" style="flex:1"><button class="btn small ghost" id="ai-eye" title="Show the key">👁</button></div>' +
      '<label class="f">Model</label><select id="ai-m"></select>' +
      '<div class="row" style="margin-top:.6rem"><button class="btn small" id="ai-go">💾 Save and test</button>' + (own || ai.has ? '<button class="btn small ghost" id="ai-t">⚡ Test my key</button><button class="btn small red" id="ai-rm">Remove</button>' : "") + "</div>" +
      '<div id="ai-st" class="small" style="margin-top:.4rem"></div></div>';
  }
  function adminAiCard() {
    var ad = ((S.data || {}).ai || {}).admin; if (!ad || !S.user || S.user.role !== "admin") return "";
    var have = Object.keys(AI_PROV).filter(function (p) { return ad.has[p]; });
    return '<div class="card" id="aid-card"><h2>🏢 Department AI key (for everyone)</h2>' +
      '<p class="small">' + (have.length ? have.map(function (p) { return "✔ " + esc(AI_PROV[p]) + " " + esc(ad.masked[p] || "") + " (" + esc(ad.model[p] || "") + ")" + (p === ad.first ? " · used first" : ""); }).join("<br>") : "No department key yet.") + "</p>" +
      '<p class="small muted">Staff without their own key use this one. It is kept on the PC; this needs the PC.</p>' +
      '<label class="f">AI</label><select id="aid-p">' + Object.keys(AI_PROV).map(function (k) { return '<option value="' + k + '"' + (k === ad.first ? " selected" : "") + ">" + AI_PROV[k] + "</option>"; }).join("") + "</select>" +
      '<label class="f">Key</label><input id="aid-k" type="password" placeholder="Paste the department key" autocomplete="off" autocapitalize="off" spellcheck="false">' +
      '<div class="row" style="margin-top:.6rem"><button class="btn small" id="aid-go">💾 Save and test</button>' + (have.length ? '<button class="btn small red" id="aid-rm">Remove this AI\'s key</button>' : "") + "</div>" +
      '<label class="chk" style="margin-top:.6rem"><input type="checkbox" id="aid-sh"' + (ad.share ? " checked" : "") + '> Phones may use the department key without the PC</label>' +
      '<p class="small muted">When ticked, the key is kept on each staff phone at its next update, so the AI works away from the PC for everyone. Untick to keep it on the PC only.</p></div>';
  }
  function bindAiCard() {
    var fill = function () { var pv = $("ai-p").value, own = S.ownAI && S.ownAI.provider === pv ? S.ownAI.model : "";
      kvGet("aimodels_" + pv).then(function (got) {
        var ms = ["", own].concat(got || []).concat(AI_MODELS[pv] || []).filter(function (m, i, x) { return x.indexOf(m) === i; });
        $("ai-m").innerHTML = ms.map(function (m) { return '<option value="' + esc(m) + '"' + (m === own && m ? " selected" : "") + ">" + (m ? esc(m) : "Best one for my key (the app chooses)") + "</option>"; }).join("");
        if (!own) $("ai-m").value = "";
      }); };
    fill(); $("ai-p").onchange = fill;
    $("ai-get").onclick = function () { openLink(AI_GET[$("ai-p").value]); };
    $("ai-eye").onclick = function () { var k = $("ai-k"); k.type = k.type === "password" ? "text" : "password"; };
    var st = function (t, bad) { var e = $("ai-st"); e.innerHTML = t; e.style.color = bad ? "var(--red)" : ""; };
    var save = function (pv, k, model, okAt) {
      S.ownAI = { provider: pv, key: k, model: model || (AI_MODELS[pv] || [""])[0], ok_at: okAt || "" }; kvSet("ownai", S.ownAI);
      if (S.data) { S.data.ai = S.data.ai || {}; S.data.ai.own = S.ownAI; kvSet("data", S.data); }
      return acctSend({ act: "aikey", provider: pv, key: k }, "My AI key");
    };
    $("ai-go").onclick = function () {
      var k = $("ai-k").value.replace(/\s+/g, ""), pv = $("ai-p").value, m = $("ai-m").value;
      if (!k) { st("Paste your key in the Key box first.", 1); $("ai-k").focus(); return; }
      st("⏳ Testing the key with " + esc(AI_PROV[pv]) + "…");
      aiTest(pv, k, m).then(function (model) {
        if (S.aiFound && S.aiFound.length) kvSet("aimodels_" + pv, S.aiFound.slice(0, 15));
        st("✔ The key works (model " + esc(model) + "). Saved on this phone.");
        return save(pv, k, model, nowStr()).then(function () { setTimeout(function () { go("account", { ai: true }); }, 1500); });
      }, function (e) {
        var t = String(e && e.message || e);
        if (/Failed to fetch|NetworkError|network/i.test(t)) {
          st("📵 No internet to test it now. The key is saved; it will be used when the phone has data or WiFi.");
          return save(pv, k, m, "");
        }
        st("⚠ The key did not work: " + esc(t) + ". Check that you copied all of it, and that it is a " + esc(AI_PROV[pv]) + " key.", 1);
      });
    };
    var tb = $("ai-t"); if (tb) tb.onclick = function () {
      var own = S.ownAI || ((S.data || {}).ai || {}).own; if (!own) { st("Your key is on the PC only: paste it here to keep it on this phone too.", 1); return; }
      st("⏳ Testing…"); aiTest(own.provider, own.key, own.model).then(function (m) {
        if (S.aiFound && S.aiFound.length) kvSet("aimodels_" + own.provider, S.aiFound.slice(0, 15));
        if (m !== own.model) { own.model = m; S.ownAI = own; kvSet("ownai", own); }
        st("✔ Your key works (model " + esc(m) + ")."); }, function (e) { st("⚠ " + esc(e && e.message || e), 1); });
    };
    var rm = $("ai-rm"); if (rm) rm.onclick = function () {
      if (!confirm("Remove your own AI key from this phone and from the PC?")) return;
      S.ownAI = null; kvSet("ownai", null); if (S.data && S.data.ai) { S.data.ai.own = null; kvSet("data", S.data); }
      acctSend({ act: "aikey", key: "" }, "Remove my AI key").then(function () { go("account", { ai: true }); });
    };
    var ag = $("aid-go"); if (ag) {
      ag.onclick = function () {
        var k = $("aid-k").value.replace(/\s+/g, ""), pv = $("aid-p").value; if (!k) { toast("Paste the department key first."); return; }
        if (!S.online) { toast("The department key is kept on the PC: connect to the PC first.", 5000); return; }
        toast("⏳ Saving and testing on the PC…", 20000);
        aiTest(pv, k, "").then(function (m) { return m; }, function () { return ""; }).then(function (m) {
          return acctSend({ act: "deptkey", provider: pv, key: k, model: m }, "Department AI key", true); }).then(function (j) { if (j && j.ok) sync(); go("account", { ai: true }); });
      };
      var ar = $("aid-rm"); if (ar) ar.onclick = function () { var pv = $("aid-p").value; if (!confirm("Remove the department's " + AI_PROV[pv] + " key?")) return;
        acctSend({ act: "deptkey", provider: pv, remove: true }, "Department AI key", true).then(function () { sync(); go("account", { ai: true }); }); };
      $("aid-sh").onchange = function () { var on = this.checked;
        if (on && !confirm("Keep the department key on every staff phone? Anyone with the app can then use it away from the PC.")) { this.checked = false; return; }
        acctSend({ act: "deptshare", on: on }, "Department key on phones", true).then(function () { sync(); }); };
    }
  }
  SCREENS.account = function () {
    var a = acct(), arg = S.arg || {}, qs = a.questions || [], ai = a.ai || {}, prov = ai.providers || { gemini: "Google Gemini" };
    var ownQ = a.sec_q && qs.indexOf(a.sec_q) < 0;
    APP.innerHTML = '<h1>👤 My account</h1>' +
      (arg.sign ? '<div class="note bad"><b>Sign first.</b> As on the PC, your signature must be saved before you send results: it goes on every result sheet you send (screen, print, PDF, Word, Excel).</div>' : "") +
      '<div class="card" id="ac-sig"><h2>✍ My signature</h2>' +
      (a.signature ? '<p class="small muted">Now:</p><img class="sig-now" src="' + a.signature + '" alt="signature">' : '<p class="small">No signature yet.</p>') +
      '<p class="small muted">Sign with your finger in the box (or choose a picture of your signature on white paper).</p>' +
      '<canvas id="ac-pad" class="sigpad" width="900" height="300"></canvas>' +
      '<div class="row" style="margin-top:.5rem"><button class="btn small ghost" id="ac-clr">Clear</button><label class="btn small ghost">🖼 A picture<input type="file" id="ac-pic" accept="image/*" hidden></label><button class="btn small" id="ac-sv">💾 Save my signature</button></div></div>' +
      '<div class="card"><h2>🔑 Change my password</h2><label class="f">Current password</label><input id="pw-o" type="password">' +
      '<label class="f">New password (at least 4 characters)</label><input id="pw-n" type="password"><label class="f">New password again</label><input id="pw-c" type="password">' +
      '<div class="row" style="margin-top:.6rem"><button class="btn" id="pw-go">Change password</button></div></div>' +
      '<div class="card"><h2>🛡 Security question</h2><p class="small muted">For Forgot password. ' + (a.has_sec ? "Yours now: <b>" + esc(a.sec_q) + "</b>" : "<b>Not set yet.</b>") + '</p>' +
      '<select id="sq-q">' + qs.map(function (q) { return "<option" + (q === a.sec_q ? " selected" : "") + ">" + esc(q) + "</option>"; }).join("") + '<option value="__own__"' + (ownQ ? " selected" : "") + '>My own question…</option></select>' +
      '<input id="sq-own" placeholder="Type your own question" value="' + esc(ownQ ? a.sec_q : "") + '"' + (ownQ ? "" : " hidden") + ' style="margin-top:.4rem">' +
      '<label class="f">Answer</label><input id="sq-a" autocomplete="off"><label class="f">Current password</label><input id="sq-p" type="password">' +
      '<div class="row" style="margin-top:.6rem"><button class="btn" id="sq-go">Save question</button></div></div>' +
      '<div class="card"><h2>My name</h2><input id="pf-n" value="' + esc(a.name || (S.user && S.user.name) || "") + '"><div class="row" style="margin-top:.5rem"><button class="btn small" id="pf-go">Save name</button></div></div>' +
      (a.personal ? "" : '<div class="card"><h2>📲 My WhatsApp number</h2><p class="small muted">The department sends you reminders and files on WhatsApp.</p><input id="wa-n" inputmode="tel" value="' + esc(a.whatsapp || "") + '" placeholder="0803 000 0000"><div class="row" style="margin-top:.5rem"><button class="btn small" id="wa-go">Save number</button></div></div>') +
      aiCard(ai, prov) + adminAiCard() +
      '<div class="card"><h2>📧 My email</h2><p class="small">' + (a.email ? esc(a.email) + (a.email_ok ? " ✔ confirmed" : " (not confirmed)") : "None yet.") + '</p><p class="small muted">An email is confirmed with a code sent to it, on the PC.</p>' +
      (S.online ? '<button class="btn small ghost" id="em-go">🖥 Open My account on the PC</button>' : "") + "</div>" +
      '<div class="card"><button class="btn ghost" id="ac-set">⚙ Fingerprint, PIN and sign out</button></div>';
    // signature pad
    var cv = $("ac-pad"), cx = cv.getContext("2d"), inked = false, drawing = false, last = null, pic = "";
    function blank() { cx.fillStyle = "#fff"; cx.fillRect(0, 0, cv.width, cv.height); cx.strokeStyle = "#c9d6cd"; cx.beginPath(); cx.moveTo(30, 240); cx.lineTo(870, 240); cx.stroke(); inked = false; pic = ""; }
    blank();
    function pt(e) { var r = cv.getBoundingClientRect(), t = e.touches ? e.touches[0] : e; return [(t.clientX - r.left) * cv.width / r.width, (t.clientY - r.top) * cv.height / r.height]; }
    function down(e) { e.preventDefault(); drawing = true; last = pt(e); }
    function move(e) { if (!drawing) return; e.preventDefault(); var p2 = pt(e); cx.strokeStyle = "#0b1f4d"; cx.lineWidth = 6; cx.lineCap = "round"; cx.lineJoin = "round"; cx.beginPath(); cx.moveTo(last[0], last[1]); cx.lineTo(p2[0], p2[1]); cx.stroke(); last = p2; inked = true; }
    function up() { drawing = false; }
    cv.addEventListener("touchstart", down, { passive: false }); cv.addEventListener("touchmove", move, { passive: false }); cv.addEventListener("touchend", up);
    cv.addEventListener("mousedown", down); cv.addEventListener("mousemove", move); window.addEventListener("mouseup", up);
    $("ac-clr").onclick = blank;
    $("ac-pic").onchange = function () {
      var f = this.files[0]; if (!f) return;
      var rd = new FileReader(); rd.onload = function () {
        var im = new Image(); im.onload = function () { blank(); var sc = Math.min(cv.width / im.width, cv.height / im.height); cx.drawImage(im, (cv.width - im.width * sc) / 2, (cv.height - im.height * sc) / 2, im.width * sc, im.height * sc); inked = true; pic = rd.result; };
        im.src = rd.result; }; rd.readAsDataURL(f);
    };
    $("ac-sv").onclick = function () {
      if (!inked) { toast("Sign in the box first."); return; }
      if (!pic) { cx.strokeStyle = "#fff"; cx.lineWidth = 3; cx.beginPath(); cx.moveTo(30, 240); cx.lineTo(870, 240); cx.stroke(); }
      var png = pic || cv.toDataURL("image/png");
      acctSend({ act: "signature", png: png, drawn: !pic }, "My signature").then(function (j) {
        if (j.queued) {                                      // the sign first rule is met at once on this phone
          if (S.data) { S.data.account = S.data.account || {}; S.data.account.signature = png; kvSet("data", S.data); }
          if (S.user) { S.user.signature = true; kvSet("user", S.user); }
        }
        if (j.ok) { if (arg.back) go(arg.back.r, arg.back.a); else render(); }
      });
    };
    $("pw-go").onclick = function () {
      var o = $("pw-o").value, n = $("pw-n").value;
      if (n.length < 4) { toast("The new password must be at least 4 characters."); return; }
      if (n !== $("pw-c").value) { toast("The two new passwords are not the same."); return; }
      acctSend({ act: "password", old: o, new: n }, "Password", true).then(function (j) { if (j.ok) { setPw(S.user.username, n); render(); } });
    };
    $("sq-q").onchange = function () { $("sq-own").hidden = this.value !== "__own__"; };
    $("sq-go").onclick = function () {
      var q = $("sq-q").value === "__own__" ? $("sq-own").value.trim() : $("sq-q").value;
      acctSend({ act: "security", q: q, a: $("sq-a").value, old: $("sq-p").value }, "Security question", true).then(function (j) { if (j.ok) render(); });
    };
    $("pf-go").onclick = function () { acctSend({ act: "profile", name: $("pf-n").value }, "My name"); };
    var wa = $("wa-go"); if (wa) wa.onclick = function () { acctSend({ act: "whatsapp", whatsapp: $("wa-n").value }, "WhatsApp number"); };
    bindAiCard();
    var em = $("em-go"); if (em) em.onclick = function () { openFull("/account"); };
    $("ac-set").onclick = function () { go("settings"); };
    if (arg.ai) { var ac = $("ai-card"); if (ac) { ac.scrollIntoView({ block: "start" }); ac.classList.add("flash-hl"); var ki = $("ai-k"); if (ki) ki.focus(); } }
  };

  /* ---------------------------------- AI ---------------------------------- */
  var AIK = { theory: "Theory questions and marking guide", cbt: "Objective (CBT) questions", note: "Lecture note", class: "AI in class: explain a topic to the class" };
  function prompt(kind, c, n, extra) {
    var head = "You are an experienced lecturer at The Oke-Ogun Polytechnic, Saki, Nigeria (NBTE curriculum). Course: " + c.code + " " + c.title + " (" + c.level + ").";
    var topics = c.topics && c.topics.length ? "\nCourse topics from the NBTE curriculum:\n- " + c.topics.slice(0, 25).join("\n- ") : "";
    var more = extra ? "\nAlso: " + extra : "";
    if (kind === "theory") return head + topics + more + "\n\nWrite " + n + " examination theory questions for this course, each with parts (a), (b) and marks, then a detailed MARKING GUIDE with the expected answers and the marks for each point. Use clear numbering. Plain text, no markdown tables. Use SI units where they apply.";
    if (kind === "cbt") return head + topics + more + "\n\nWrite " + n + " objective (multiple choice) questions for a CBT examination. For each: the question, options A, B, C and D, then 'Answer: X'. Number them. Plain text.";
    if (kind === "class") return head + topics + more + "\n\nExplain this topic to the class as the lecturer would say it in the classroom: " + (extra || "the next topic of the course") +
      ". Simple words, step by step, a sketch described in words where a drawing helps, one worked example with SI units, three questions to ask the students with their answers, and a short summary. Plain text.";
    return head + topics + more + "\n\nWrite a clear lecture note for students on: " + (extra || "the main topics of the course") + ". Use headings, short paragraphs, worked examples where useful and a short summary. Plain text.";
  }
  /* the AI's answer as it is written (streaming): the text shows at once and grows; onText(textSoFar) */
  function gemCfg(m, fast) {
    var cfg = { temperature: 0.5, maxOutputTokens: 8192 };
    if (fast && /2\.5-flash/.test(m)) cfg.thinkingConfig = { thinkingBudget: 0 };
    else if (fast && /gemini-[3-9]/.test(m)) cfg.thinkingConfig = { thinkingLevel: "low" };   // much faster, the same quality for notes and questions
    return cfg;
  }
  function readSSE(r, pick, onText, sig) {
    if (!r.body || !r.body.getReader) return r.text().then(function (t) { var all = ""; t.split("\n").forEach(function (ln) { if (/^data:/.test(ln)) { try { all += pick(JSON.parse(ln.slice(5))) || ""; } catch (e) {} } }); onText(all); return all; });
    var rd = r.body.getReader(), dec = new TextDecoder(), buf = "", all = "";
    var pump = function () { return rd.read().then(function (x) {
      if (x.done) return all;
      buf += dec.decode(x.value, { stream: true }); var lines = buf.split("\n"); buf = lines.pop();
      lines.forEach(function (ln) { ln = ln.trim(); if (!/^data:/.test(ln)) return; var d = ln.slice(5).trim(); if (!d || d === "[DONE]") return;
        try { var piece = pick(JSON.parse(d)); if (piece) { all += piece; onText(all); } } catch (e) {} });
      return pump(); }); };
    return pump();
  }
  function callAIStream(p, own, onText, ctl, fast) {
    var k = own.key, m = own.model, pr = own.provider, sig = ctl ? ctl.signal : undefined;
    var fail = function (r) { return r.json().catch(function () { return {}; }).then(function (j) { throw new Error(aiErr(r.status, j)); }); };
    if (pr === "gemini") {
      var go1 = function (f) { return fetch("https://generativelanguage.googleapis.com/v1beta/models/" + m + ":streamGenerateContent?alt=sse", { method: "POST", signal: sig,
        headers: { "Content-Type": "application/json", "x-goog-api-key": k }, body: JSON.stringify({ contents: [{ role: "user", parts: [{ text: p }] }], generationConfig: gemCfg(m, f) }) }); };
      return go1(fast !== false).then(function (r) {
        if (r.status === 400 && fast !== false) return go1(false);          // a model that refuses the fast setting: ask it plainly
        return r; }).then(function (r) { if (!r.ok) return fail(r);
          return readSSE(r, function (j) { var c = j.candidates && j.candidates[0]; return c && c.content ? (c.content.parts || []).filter(function (x) { return !x.thought; }).map(function (x) { return x.text || ""; }).join("") : ""; }, onText, sig); });
    }
    if (pr === "claude") return fetch("https://api.anthropic.com/v1/messages", { method: "POST", signal: sig, headers: { "Content-Type": "application/json", "x-api-key": k, "anthropic-version": "2023-06-01",
        "anthropic-dangerous-direct-browser-access": "true" }, body: JSON.stringify({ model: m, max_tokens: 8000, stream: true, messages: [{ role: "user", content: p }] }) })
      .then(function (r) { if (!r.ok) return fail(r); return readSSE(r, function (j) { return j.type === "content_block_delta" && j.delta ? j.delta.text || "" : ""; }, onText, sig); });
    return fetch("https://api.openai.com/v1/chat/completions", { method: "POST", signal: sig, headers: { "Content-Type": "application/json", Authorization: "Bearer " + k },
      body: JSON.stringify({ model: m, stream: true, messages: [{ role: "user", content: p }] }) })
      .then(function (r) { if (!r.ok) return fail(r); return readSSE(r, function (j) { return j.choices && j.choices[0] && j.choices[0].delta ? j.choices[0].delta.content || "" : ""; }, onText, sig); });
  }
  /* a box that shows the AI writing: words so far, seconds, the text growing, and Stop */
  function aiProgress(box, what) {
    var t0 = Date.now(), ctl = window.AbortController ? new AbortController() : null, last = "", tm;
    box.innerHTML = '<div class="card ai-prog"><div class="row" style="justify-content:space-between;align-items:center"><b id="ap-st">✍ Starting… ' + esc(what || "") + '</b><button class="btn small red" id="ap-stop">■ Stop</button></div>' +
      '<div class="ap-bar"><span id="ap-fill"></span></div><div class="small muted" id="ap-n">Connecting to the AI…</div><pre class="ap-text" id="ap-text"></pre></div>';
    var stop = $("ap-stop"); if (stop) stop.onclick = function () { if (ctl) ctl.abort(); };
    try { box.scrollIntoView({ behavior: "smooth", block: "start" }); } catch (e) { box.scrollIntoView(); }
    var tick = function () { var s_ = Math.round((Date.now() - t0) / 1000), w = last ? last.split(/\s+/).filter(function (x) { return x; }).length : 0, e = $("ap-n");
      if (e) e.textContent = (w ? w + " words written" : "Waiting for the first words") + " · " + s_ + " s";
      var f = $("ap-fill"); if (f) f.style.width = Math.min(95, w ? 10 + w / 12 : s_ * 2) + "%"; };
    tm = setInterval(tick, 500);
    return { ctl: ctl, text: function (t) { last = t; var e = $("ap-text"); if (e) { e.textContent = t; e.scrollTop = e.scrollHeight; } var st = $("ap-st"); if (st) st.textContent = "✍ The AI is writing…"; tick(); },
      done: function () { clearInterval(tm); var sb = $("ap-stop"); if (sb) sb.hidden = true; var f = $("ap-fill"); if (f) f.style.width = "100%"; var st = $("ap-st"); if (st) st.textContent = "✔ Done in " + Math.round((Date.now() - t0) / 1000) + " s"; },
      fail: function () { clearInterval(tm); } };
  }
  function callAIFix(p, own, onText, ctl) {                          // a model Google has retired: find the one that works, keep it, and go on
    var once = function () { return onText ? callAIStream(p, own, onText, ctl) : callAI(p, own); };
    return once().catch(function (e) {
      if (e && e.name === "AbortError") throw new Error("stopped. Press Make it again when ready.");
      if (!/ 404| 400.*model|not found|no longer available/i.test(String(e && e.message || e))) throw e;
      return aiTest(own.provider, own.key, "").then(function (m) {
        own.model = m; if (S.ownAI && S.ownAI.key === own.key) { S.ownAI.model = m; kvSet("ownai", S.ownAI); }
        return once();
      });
    });
  }
  function callAI(p, own) {
    var k = own.key, m = own.model, pr = own.provider;
    if (pr === "gemini") {
      var cfg = { temperature: 0.5 };
      return fetch("https://generativelanguage.googleapis.com/v1beta/models/" + m + ":generateContent", { method: "POST",
        headers: { "Content-Type": "application/json", "x-goog-api-key": k }, body: JSON.stringify({ contents: [{ role: "user", parts: [{ text: p }] }], generationConfig: cfg }) })
        .then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(aiErr(r.status, j)); return (j.candidates[0].content.parts || []).map(function (x) { return x.text || ""; }).join(""); }); });
    }
    if (pr === "claude") {
      return fetch("https://api.anthropic.com/v1/messages", { method: "POST", headers: { "Content-Type": "application/json", "x-api-key": k, "anthropic-version": "2023-06-01",
        "anthropic-dangerous-direct-browser-access": "true" }, body: JSON.stringify({ model: m, max_tokens: 8000, messages: [{ role: "user", content: p }] }) })
        .then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(aiErr(r.status, j)); return (j.content || []).map(function (b) { return b.text || ""; }).join(""); }); });
    }
    return fetch("https://api.openai.com/v1/chat/completions", { method: "POST", headers: { "Content-Type": "application/json", Authorization: "Bearer " + k },
      body: JSON.stringify({ model: m, messages: [{ role: "user", content: p }] }) })
      .then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(aiErr(r.status, j)); return j.choices[0].message.content || ""; }); });
  }
  function aiErr(st, j) {
    if (st === 429) return "your daily limit is used up for now. Try later.";
    if (st === 401 || st === 403) return "your key was refused. Check it in 👤 My account, 🤖 My own AI key";
    return "the AI answered " + st + (j && j.error && j.error.message ? ": " + j.error.message : "");
  }
  SCREENS.ai = function () {
    var d = S.data || {}, cs = paperCourses(), own = ownKey(), pre = (S.arg && S.arg.kind) || "";
    APP.innerHTML = '<h1>✨ AI</h1>' +
      (own ? '<div class="note ok">Using <b>' + (S.ownAI || (d.ai && d.ai.own) ? "your own key" : "the department's key") + '</b> (' + esc(AI_PROV[own.provider] || own.provider) + '). It needs internet (mobile data or WiFi), not the PC. <button class="btn small ghost" id="ai-key">🔑 My AI key</button></div>' :
        (d.ai && d.ai.pc ? '<div class="note">You have no own key: the AI works through the department PC, so the phone must be connected to it. Add your own free key to use the AI anywhere. <button class="btn small" id="ai-key">🔑 Add my AI key</button></div>' :
          '<div class="note bad">Add your own free AI key (a free Google Gemini key is enough). Then the AI works here with mobile data, without the PC. <button class="btn small" id="ai-key">🔑 Add my AI key</button></div>')) +
      '<div class="card"><label class="f" style="margin-top:0">What do you want?</label><select id="ai-k">' + Object.keys(AIK).map(function (k) { return '<option value="' + k + '"' + (k === pre ? " selected" : "") + ">" + AIK[k] + "</option>"; }).join("") + "</select>" +
      '<label class="f">Course</label><select id="ai-c">' + cs.map(function (c, i) { return '<option value="' + i + '">' + esc(c.code + " " + c.title) + "</option>"; }).join("") + '<option value="x">Another course (type it)</option></select>' +
      '<div id="ai-x" hidden><input id="ai-xc" placeholder="Code, for example CEC 413"><input id="ai-xt" placeholder="Title" style="margin-top:.4rem"><input id="ai-xl" placeholder="Level, for example HND II" style="margin-top:.4rem"></div>' +
      '<label class="f">How many questions</label><input id="ai-n" inputmode="numeric" value="6">' +
      '<label class="f">Topic or anything to add (optional)</label><textarea id="ai-e" rows="2" placeholder="For example: flexible pavement design, with worked examples"></textarea>' +
      '<div class="row" style="margin-top:.7rem"><button class="btn block" id="ai-go">✨ Make it</button></div></div><div id="ai-out"></div>';
    $("ai-key").onclick = function () { go("account", { ai: true }); };
    $("ai-c").onchange = function () { $("ai-x").hidden = this.value !== "x"; };
    if (!cs.length) { $("ai-c").value = "x"; $("ai-x").hidden = false; }
    $("ai-go").onclick = function () {
      var kind = $("ai-k").value, ci = $("ai-c").value;
      var c = ci === "x" ? { code: $("ai-xc").value.trim().toUpperCase(), title: $("ai-xt").value.trim(), level: $("ai-xl").value.trim(), topics: [] } : cs[+ci];
      if (!c || !c.code) { toast("Choose or type the course."); return; }
      var n = Math.max(1, Math.min(60, parseInt($("ai-n").value, 10) || 6)), extra = $("ai-e").value.trim();
      var p = prompt(kind, c, n, extra), title = AIK[kind] + (kind === "note" && extra ? ": " + extra.slice(0, 60) : "");
      var out = $("ai-out"), prog = own ? aiProgress(out, AIK[kind]) : null;
      if (!own) out.innerHTML = '<div class="card center">⏳ The AI is writing on the PC… (up to a minute)</div>';
      var run = own ? callAIFix(p, own, prog.text, prog.ctl) : (S.online ? api("/api/m/ai", { prompt: p, kind: kind, course: c.code }, 180000).then(function (j) { if (!j.ok) throw new Error(j.error); return j.text; })
        : Promise.reject(new Error("no connection to the PC, and you have no own key.")));
      run.then(function (text) {
        if (prog) prog.done();
        if (!String(text || "").trim()) throw new Error("the AI sent back nothing. Try again.");
        var dr = { id: uid(), kind: kind, title: title, course: c.code, text: text, at: nowStr() };
        return put("drafts", dr).then(function () { setTimeout(function () { go("drafts", dr.id); }, prog ? 700 : 0); });
      }).catch(function (e) {
        if (prog) prog.fail();
        out.innerHTML = '<div class="note bad">⚠ ' + esc(e.message || e) + (own && !navigator.onLine ? " The phone has no internet now." : "") + "</div>";
      });
    };
  };

  SCREENS.drafts = function () {
    all("drafts").then(function (ds) {
      ds.sort(function (a, b) { return a.at < b.at ? 1 : -1; });
      var openId = S.arg;
      var cs = paperCourses();
      APP.innerHTML = '<h1>Notes and AI drafts</h1><div class="card"><label class="f" style="margin-top:0">Course</label><select id="dr-c">' + cs.map(function (c, i) { return '<option value="' + i + '">' + esc(c.code + " " + (c.title || "") + (c.cls ? " (" + c.cls + ")" : "")) + "</option>"; }).join("") + '</select><div class="row" style="margin-top:.5rem"><button class="btn small" id="dr-new">➕ Type a new lecture note</button><button class="btn small ghost" id="dr-ai">✨ Ask the AI</button></div>' +
        '<p class="small muted" style="margin:.4rem 0 0">A lecture note sent to the PC goes into Lecture notes there, ready to check, print and publish to the students. Start a topic with a line like <b># Topic name</b>.</p></div>' +
        (ds.length ? "" : '<div class="card muted">Nothing yet. Use ✨ AI to make questions, marking guides or lecture notes, or type a lecture note.</div>') + ds.map(function (d) {
        var open = d.id === openId;
        return '<div class="card"><div class="row" style="justify-content:space-between"><div><b>' + esc(d.course) + "</b> " + esc(d.title) + '<br><span class="small muted">' + esc(d.at) + (d.sent ? " · ✔ sent to the PC" : "") + "</span></div>" +
          '<button class="btn small ghost" data-tg="' + d.id + '">' + (open ? "Close" : "Open") + "</button></div>" +
          (open ? '<textarea id="dr-t" rows="16" style="margin-top:.6rem">' + esc(d.text) + '</textarea><div class="row" style="margin-top:.5rem">' +
            '<button class="btn small" data-sv="' + d.id + '">💾 Save</button>' +
            (d.kind === "theory" ? '<button class="btn small" data-use="' + d.id + '">📝 Use as exam questions</button>' : "") +
            (d.kind === "cbt" ? '<button class="btn small" data-use="' + d.id + '">☑ Use as CBT questions</button>' : "") +
            (d.kind === "note" ? '<button class="btn small" data-nt="' + d.id + '">📘 Send to the PC as a lecture note</button>' : '<button class="btn small ghost" data-pc="' + d.id + '">📤 Keep on the PC as a draft</button>') +
            '<button class="btn small wa" data-sh="' + d.id + '">📲 Share</button><button class="btn small ghost" data-cp="' + d.id + '">📋 Copy</button><button class="btn small ghost" data-rm="' + d.id + '">Remove</button></div>' +
            '<div style="margin-top:.5rem">' + expBar("dr", function () { var dd = txt(d.id); return { name: dd.course + "_" + dd.title, title: [dd.course + " " + dd.title], blocks: [{ p: dd.text.replace(/^#+\s*/gm, "") }] }; }) + "</div>" +
            '<p class="small muted">' + (d.kind === "note" ? "On the PC it goes into Lecture notes (one part for each # topic), where you can check it, add diagrams, print it and publish it to the students." : "Kept on the PC it appears in 📱 Phone app, From my phone, as PDF, Word and Excel.") + "</p>" : "") + "</div>";
      }).join("");
      function cur(id) { return ds.filter(function (x) { return x.id === id; })[0]; }
      function txt(id) { var t = $("dr-t"); var d = cur(id); if (t) d.text = t.value; return d; }
      APP.querySelectorAll("[data-tg]").forEach(function (b) { b.onclick = function () { go("drafts", b.getAttribute("data-tg") === openId ? null : b.getAttribute("data-tg")); }; });
      $("dr-ai").onclick = function () { go("ai"); };
      $("dr-new").onclick = function () {
        if (!cs.length) { toast("No course yet. Update the phone when connected to the PC."); return; }
        var c = cs[+$("dr-c").value]; if (!c) return;
        var dr = { id: uid(), kind: "note", title: "Lecture note", course: c.code, text: "# ", at: nowStr() };
        put("drafts", dr).then(function () { go("drafts", dr.id); });
      };
      function courseOf(d) { return cs.filter(function (c) { return nk(c.code) === nk(d.course); })[0] || null; }
      APP.querySelectorAll("[data-use]").forEach(function (b) { b.onclick = function () {
        var d = txt(b.getAttribute("data-use")), c = courseOf(d);
        if (!c) { toast(d.course + " is not one of your courses this semester."); return; }
        put("drafts", d).then(function () {
          go("paper", { kind: d.kind, c: c, fill: d.kind === "theory" ? splitTheory(d.text) : { questions: parseCBT(d.text) } }); });
      }; });
      APP.querySelectorAll("[data-nt]").forEach(function (b) { b.onclick = function () {
        var d = txt(b.getAttribute("data-nt")), c = courseOf(d) || { code: d.course, title: "", level: "", cls: "", session: (S.data || {}).session || "", semester: (S.data || {}).semester || "" };
        if (!d.text.replace(/#/g, "").trim()) { toast("The note is empty."); return; }
        d.sent = true;
        put("drafts", d).then(function () {
          return queue("note", { code: c.code, ctitle: c.title || "", level: c.level || "", cls: c.cls || "", session: c.session || "", semester: c.semester || "",
            title: d.title && d.title !== "Lecture note" ? d.course + " " + d.title : "", text: d.text }, d.course + " lecture note");
        }).then(function () { toast("📤 In the Outbox: it goes to Lecture notes on the PC."); render(); }); }; });
      APP.querySelectorAll("[data-sv]").forEach(function (b) { b.onclick = function () { put("drafts", txt(b.getAttribute("data-sv"))).then(function () { toast("Saved on this phone."); }); }; });
      APP.querySelectorAll("[data-pc]").forEach(function (b) { b.onclick = function () {
        var d = txt(b.getAttribute("data-pc")); d.sent = true;
        put("drafts", d).then(function () { return queue("draft", { kind: d.kind, title: d.title, course: d.course, text: d.text }, d.course + " " + d.title); })
          .then(function () { toast("📤 In the Outbox."); render(); }); }; });
      APP.querySelectorAll("[data-sh]").forEach(function (b) { b.onclick = function () {
        var d = txt(b.getAttribute("data-sh")), t = "*" + d.course + " " + d.title + "*\n\n" + d.text;
        if (BRIDGE && BRIDGE.shareText) BRIDGE.shareText(t);
        else if (navigator.share) navigator.share({ text: t }).catch(function () {});
        else window.open("https://wa.me/?text=" + encodeURIComponent(t), "_blank");
      }; });
      APP.querySelectorAll("[data-cp]").forEach(function (b) { b.onclick = function () {
        var d = txt(b.getAttribute("data-cp"));
        if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(d.text).then(function () { toast("Copied."); });
        else { var ta = document.createElement("textarea"); ta.value = d.text; document.body.appendChild(ta); ta.select(); try { document.execCommand("copy"); } catch (e) {} ta.remove(); toast("Copied."); }
      }; });
      APP.querySelectorAll("[data-rm]").forEach(function (b) { b.onclick = function () { if (confirm("Remove this draft from the phone?")) del("drafts", b.getAttribute("data-rm")).then(function () { go("drafts"); }); }; });
    });
  };

  /* ------------------------------------------------------------------ lock and start --------------------------- */
  function lock() { if (!inApp() || ["pin", "login", "setup", "bio"].indexOf(S.route) >= 0) return; S.pinOk = false; S.afterLock = S.route; go("pin"); }
  window.TOPS_lock = lock;
  document.addEventListener("visibilitychange", function () {
    if (document.hidden) { S.lastActive = Date.now(); return; }
    if (inApp() && S.pinOk && Date.now() - S.lastActive > 60 * 1000) lock();
    else if (inApp() && S.pinOk) sync();
  });
  window.addEventListener("online", function () { sync(); });
  setInterval(function () { if (!document.hidden && inApp() && S.pinOk) sync(); }, 60000);

  function start() {
    if (BRIDGE && BRIDGE.base) { try { S.base = BRIDGE.base() || ""; } catch (e) {} }
    openDB().then(function () {
      return Promise.all([kvGet("base"), kvGet("token"), kvGet("user"), kvGet("data"), kvGet("pin"), kvGet("last"), kvGet("mycourses")]);
    }).then(function (v) {
      S.myCourses = v[6] || [];
      kvGet("plans").then(function (x) { S.plans = x || {}; });
      kvGet("ownai").then(function (x) { S.ownAI = x || null; });
      S.base = v[0] || S.base || (isServed() ? location.origin : "");
      S.token = v[1] || ""; S.user = v[2] || null; S.data = v[3] || null; S.last = v[5] || "";
      badge();
      S.base = normBase(S.base);
      if (!inApp()) { if (S.base) ping(); return go("login"); }
      if (!S.data) S.data = offlineData(S.user.username);
      if (!v[4]) return go("pin", { setup: true });
      go("pin");
      ping();
    }, function (e) {
      APP.innerHTML = '<div class="note bad">This phone browser cannot keep data for the app (' + esc(e && e.message ? e.message : e) + "). Use Chrome, or the TOPS app (APK).</div>";
    });
    if ("serviceWorker" in navigator && window.isSecureContext && isServed()) {
      navigator.serviceWorker.register("sw.js", { scope: "./" }).catch(function () {});
    }
  }
  window.TOPS_M = { compute: compute, S: S, sync: sync, makeFile: makeFile, go: go, tablesOfFile: tablesOfFile, scoresOf: scoresOf, headingOf: headingOf, readCurriculum: readCurriculum };       // for tests
  window.TOPS_M_back = function () {                            // the Android back button (APK)
    if (["home", "login", "pin", "bio"].indexOf(S.route) >= 0) return false;
    if (S.route === "link") { go("home"); return true; }
    if (S.route === "pcmode" && !inApp()) { go("login"); return true; }
    if (S.route === "setup") { go(S.token ? "settings" : "login"); return true; }
    go(S.route === "paper" ? "exams" : S.route === "report" ? "reports" : S.route === "sheet" || S.route === "newsheet" ? "results" : (["prac", "req", "alloc", "tt", "notes", "settings", "drafts", "exams", "reports", "account", "curr", "mybs", "sfr", "praccov", "allocedit", "pcmode"].indexOf(S.route) >= 0 ? "more" : "home"));
    return true;
  };
  start();
})();
