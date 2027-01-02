"""3.0 Dec: 📱 THE PHONE APP (works offline, sends when it reaches this PC).

The phone app (static/m, at /m, also inside the Android APK) signs in once and keeps what the person needs on the
phone: his allocated courses and class lists, his result sheets, the allocation and time table, his practicals,
requests and notices, and his own AI key. Everything he does offline goes into an Outbox; when the phone reaches this
PC (same Wi-Fi or the PC's hotspot) the Outbox is sent here and treated exactly like work done on the PC.

API (JSON, with a token, never a cookie):  /api/m/ping  /api/m/login  /api/m/pull  /api/m/push  /api/m/ai
"""
import base64
import hashlib
import io
import json
import os
import re
import secrets
from datetime import datetime

import depts
from allocation import class_to_level, norm_code

TOKENS = """
CREATE TABLE IF NOT EXISTS m_webcodes (
    code_hash TEXT PRIMARY KEY, dept TEXT NOT NULL, username TEXT NOT NULL, until REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS m_tokens (
    token_hash TEXT PRIMARY KEY, dept TEXT NOT NULL, username TEXT NOT NULL, device TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, last_at TEXT NOT NULL
);
"""
SCHEMA = """
CREATE TABLE IF NOT EXISTS m_seen (
    cid TEXT PRIMARY KEY, user_id INTEGER, at TEXT NOT NULL, result TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS m_drafts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, kind TEXT NOT NULL DEFAULT 'note',
    title TEXT NOT NULL DEFAULT '', course TEXT NOT NULL DEFAULT '', text TEXT NOT NULL DEFAULT '', at TEXT NOT NULL
);
"""
KIND_NAMES = {"theory": "Theory questions and marking guide", "cbt": "Objective (CBT) questions",
              "note": "Lecture note", "other": "Draft"}


def _h(tok):
    return hashlib.sha256(tok.encode()).hexdigest()


def register(A):
    from flask import abort, flash, g, jsonify, make_response, redirect, render_template, request, send_file, \
        send_from_directory, url_for
    from werkzeug.security import check_password_hash

    app, db, now = A.app, A.db, A.now
    c = depts.raw(depts.MAIN)
    c.executescript(TOKENS)
    c.commit()
    c.close()
    con = A.connect()
    con.executescript(SCHEMA)
    con.commit()
    con.close()
    MDIR = os.path.join(app.static_folder, "m")

    # ------------------------------------------------------------ sign in ---
    def tokens():
        return depts.raw(depts.MAIN)

    def api(path):
        return path.startswith("/api/m/")

    @app.before_request
    def _m_auth():
        if not api(request.path):
            return None
        if request.method == "OPTIONS":
            return cors(make_response("", 204))
        if request.path in ("/api/m/ping", "/api/m/login"):
            return None
        tok = (request.headers.get("Authorization") or "").replace("Bearer", "").strip()
        if not tok:
            return cors(make_response(jsonify(ok=False, error="Sign in again.", signin=True), 401))
        c = tokens()
        r = c.execute("SELECT * FROM m_tokens WHERE token_hash=?", (_h(tok),)).fetchone()
        if r:
            c.execute("UPDATE m_tokens SET last_at=? WHERE token_hash=?", (now(), _h(tok)))
            c.commit()
        c.close()
        if not r:
            return cors(make_response(jsonify(ok=False, error="This phone was signed out. Sign in again.",
                                              signin=True), 401))
        g.dept_force = r[1]
        u = db().execute("SELECT * FROM users WHERE username=? AND COALESCE(status,'active')='active'",
                         (r[2],)).fetchone()
        if not u:
            return cors(make_response(jsonify(ok=False, error="Your account is not active. Ask the HOD.",
                                              signin=True), 401))
        g.user = u
        g.m_token = _h(tok)
        return None

    # run right after the department routing, before the form checks (the phone sends JSON with a token)
    funcs = app.before_request_funcs.setdefault(None, [])
    funcs.remove(_m_auth)
    funcs.insert(1, _m_auth)

    def cors(resp):
        resp.headers["Access-Control-Allow-Origin"] = "*"
        resp.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
        resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        resp.headers["Access-Control-Max-Age"] = "86400"
        return resp

    @app.after_request
    def _m_cors(resp):
        if api(request.path):
            cors(resp)
            resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.route("/api/m/ping")
    def m_ping():
        return jsonify(ok=True, app="TOPS Result Web", version=A.VERSION, dept=A.setting("department"),
                       inst=A.setting("institution"), personal=bool(getattr(A, "PERSONAL", False)), time=now())

    @app.route("/api/m/login", methods=["POST"])
    def m_login():
        d = request.get_json(silent=True) or {}
        un, pw = (d.get("username") or "").strip(), d.get("password") or ""
        k = depts.find_staff(un) or depts.MAIN
        g.dept_force = k
        u = db().execute("SELECT * FROM users WHERE username=? COLLATE NOCASE", (un,)).fetchone()
        if not u or not check_password_hash(u["password_hash"], pw):
            return jsonify(ok=False, error="Wrong username or password."), 401
        if (u["status"] if "status" in u.keys() else "active") in ("pending", "removed"):
            return jsonify(ok=False, error="Your account is not active yet. Ask the HOD."), 403
        if u["must_change"]:
            return jsonify(ok=False, error="Sign in on the PC first and set your new password, then sign in here."), 403
        if getattr(A, "PERSONAL", False) and u["role"] != "admin":
            return jsonify(ok=False, error="TOPS Result Web Personal has just one login."), 403
        tok = secrets.token_urlsafe(32)
        c = tokens()
        c.execute("INSERT INTO m_tokens(token_hash, dept, username, device, created_at, last_at) VALUES(?,?,?,?,?,?)",
                  (_h(tok), k, u["username"], (d.get("device") or "Phone")[:80], now(), now()))
        c.commit()
        c.close()
        g.user = u
        A.log("phone app sign in", None, (d.get("device") or "")[:80])
        db().commit()
        return jsonify(ok=True, token=tok, user=user_info(u))

    @app.route("/api/m/logout", methods=["POST"])
    def m_logout():
        c = tokens()
        c.execute("DELETE FROM m_tokens WHERE token_hash=?", (g.m_token,))
        c.commit()
        c.close()
        return jsonify(ok=True)

    def user_info(u):
        return {"id": u["id"], "name": u["full_name"], "username": u["username"], "role": u["role"],
                "role_name": A.ROLES.get(u["role"], u["role"]), "signature": A.has_signature(u["id"])}

    # ------------------------------------------------------------ pull ---
    def cfg_for(u):
        import persist
        from grading import DEFAULT_CFG
        cfg = dict(DEFAULT_CFG)
        cfg.update(persist.get_cfg(db(), u["id"]))
        cfg["round_up"] = 1 if A.setting("round_up") == "1" else 0
        cfg["formula_fill"] = 1
        return cfg

    def topics_of(code):
        try:
            rows = A.course_plan(code) or []
        except Exception:                                    # noqa: BLE001
            return []
        out = []
        for r in rows[:40]:
            t = (r.get("go_title") or "").strip()
            o = "; ".join((r.get("outcomes") or [])[:4])
            out.append(f"{'Week ' + str(r.get('week')) + ': ' if r.get('week') else ''}{t}{(' (' + o + ')') if o else ''}"
                       [:300])
        return out

    def img_uri(path, max_side):
        """A small PNG data URI of a picture (the logo, a signature), or ''."""
        try:
            if not path or not os.path.exists(path):
                return ""
            from PIL import Image
            with Image.open(path) as im:
                im = im.convert("RGBA")
                im.thumbnail((max_side, max_side))
                b = io.BytesIO(); im.save(b, "PNG", optimize=True)
            return "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()
        except Exception:                                    # noqa: BLE001
            return ""

    def sheet_brief(s):
        n = db().execute("SELECT COUNT(*) FROM scores WHERE sheet_id=?", (s["id"],)).fetchone()[0]
        return {"id": s["id"], "code": s["course_code"], "title": s["course_title"], "level": s["level"],
                "semester": s["semester"], "session": s["session"], "programme": s["programme"] or "",
                "status": s["status"], "updated_at": s["updated_at"], "n": n, "note": s["note"] or "",
                "units": s["units"], "orig": (s["orig_name"] if "orig_name" in s.keys() else "") or "",
                "institution": (s["institution"] if "institution" in s.keys() else "") or "",
                "department": (s["department"] if "department" in s.keys() else "") or "",
                "sub": (s["submitted_at"] or "")[:10] if "submitted_at" in s.keys() else "",
                "seen": bool(getattr(A, "unsend_seen", None) and A.unsend_seen(s)),
                "can_unsend": bool(getattr(A, "unsend_can", None) and A.unsend_can("sheet", s))}

    @app.route("/api/m/pull")
    def m_pull():
        u = A.current_user()
        out = {"ok": True, "server_time": now(), "user": user_info(u), "inst": A.setting("institution"),
               "dept": A.setting("department"), "personal": bool(getattr(A, "PERSONAL", False)),
               "cfg": cfg_for(u), "scale": [list(x) for x in __import__("grading").GRADE_SCALE]}
        try:
            mine = A.alloc_my_courses(u)
        except Exception:                                    # noqa: BLE001
            mine = []
        ses, sem = (mine[0]["session"], mine[0]["semester"]) if mine else ("", "")
        out["session"], out["semester"] = ses, sem
        out["due"] = A.due_of(ses, sem) if ses and hasattr(A, "due_of") else ""
        sheets = [dict(r) for r in db().execute(
            "SELECT * FROM sheets WHERE owner_id=? AND status<>'REPLACED' ORDER BY updated_at DESC LIMIT 80", (u["id"],))]
        out["sheets"] = [sheet_brief(s) for s in sheets]
        full = []                                            # Load saved work, offline: every sheet with its scores
        for s_ in sheets:
            try:
                cfg = A.sheet_cfg(s_)
                cfg["round_up"] = 1 if A.setting("round_up") == "1" else 0
                full.append(dict(sheet_brief(s_), cfg=cfg, course_type=cfg.get("course_type") or "STANDARD",
                                 rows=[A.row_source(r) for r in A.sheet_scores(s_["id"])]))
            except Exception:                                # noqa: BLE001 - one odd sheet never stops the rest
                continue
        out["saved"] = full
        try:                                                 # 3.0 Dec: the official heading (logo) and the Sign/Date lines
            out["logo"] = img_uri(A.logo_file(), 260)
            sigs, rv = {}, {}
            for s_ in sheets:
                if s_["status"] == "APPROVED" and s_["reviewed_by"]:
                    r = db().execute("SELECT role, full_name FROM users WHERE id=?", (s_["reviewed_by"],)).fetchone()
                    if r and r["role"] == "hod":
                        rv[s_["id"]] = {"by": s_["reviewed_by"], "name": r["full_name"], "at": (s_["reviewed_at"] or "")[:10]}
                        if s_["reviewed_by"] not in sigs and A.has_signature(s_["reviewed_by"]):
                            sigs[s_["reviewed_by"]] = img_uri(os.path.join(A.SIG_DIR, f"{s_['reviewed_by']}.png"), 400)
            out["hod_sign"] = rv
            if u["role"] in ("admin", "hod", "examiner"):    # the HOD, Examiner and Admin export with the HOD's signature, as on the PC
                h = db().execute("SELECT id, full_name FROM users WHERE role='hod' AND COALESCE(status,'active')<>'pending' ORDER BY id LIMIT 1").fetchone()
                if h and A.has_signature(h["id"]):
                    sigs.setdefault(h["id"], img_uri(os.path.join(A.SIG_DIR, f"{h['id']}.png"), 400))
                    out["hod_any"] = {"by": h["id"], "name": h["full_name"]}
            out["sigs"] = {str(k): v for k, v in sigs.items() if v}
        except Exception:                                    # noqa: BLE001
            pass
        try:                                                 # the Student Register: class lists for new sheets
            ents = sorted({r[0] for r in db().execute("SELECT DISTINCT entry_session FROM register") if r[0]},
                          reverse=True)[:3]
            out["register"] = [dict(r) for r in db().execute(
                "SELECT matric, name, programme, mode, entry_session FROM register WHERE entry_session IN (%s)"
                " ORDER BY matric" % ",".join("?" * len(ents)), ents)] if ents else []
        except Exception:                                    # noqa: BLE001
            out["register"] = []
        out["sessions"] = (A.known_sessions() or [])[:4]
        try:
            out["curriculum"] = [{"code": norm_code(r["code"]), "title": r["title"], "cu": r["cu"], "cls": r["cls"],
                                  "semester": r["semester"]} for r in db().execute(
                "SELECT code, title, cu, cls, semester FROM curriculum ORDER BY code")]
        except Exception:                                    # noqa: BLE001
            out["curriculum"] = []
        courses, seen = [], set()
        for a in mine:
            if (a["session"], a["semester"]) != (ses, sem):
                continue
            key = (norm_code(a["code"]), a["cls"])
            if key in seen:
                continue
            seen.add(key)
            level = class_to_level(a["cls"])
            try:
                roster = A.course_roster(ses, sem, a["code"], level, "")
            except Exception:                                # noqa: BLE001
                roster = []
            same = next((s for s in sheets if norm_code(s["course_code"]) == norm_code(a["code"])
                         and s["level"] == level and s["session"] == ses and s["semester"] == sem), None)
            rows = []
            if same and same["status"] in ("DRAFT", "RETURNED"):
                rows = [A.row_source(r) for r in A.sheet_scores(same["id"])]
            cur = db().execute("SELECT cu, title FROM curriculum WHERE REPLACE(code,' ','')=? LIMIT 1",
                               (norm_code(a["code"]).replace(" ", ""),)).fetchone()
            title = a["title"] if a["title"] and norm_code(a["title"]) != norm_code(a["code"]) else (cur[1] if cur else a["title"])
            courses.append({"code": norm_code(a["code"]), "title": title, "cls": a["cls"], "level": level,
                            "units": (a.get("cu") or (cur[0] if cur else None) or 2), "practical": bool(a["practical"]),
                            "session": ses, "semester": sem, "programme": "",
                            "roster": [{"matric": r["matric"], "name": r["name"], "kind": r.get("kind", "")} for r in roster],
                            "sheet": sheet_brief(same) if same else None, "rows": rows, "topics": topics_of(a["code"])})
        out["courses"] = courses
        try:
            out["allocation"] = [{"code": norm_code(r["code"]), "title": r["title"], "cls": r["cls"], "staff": r["name"],
                                  "practical": bool(r["practical"])} for r in db().execute(
                "SELECT a.code, a.title, a.cls, a.practical, st.name FROM allocations a JOIN staff st ON st.id=a.staff_id"
                " JOIN alloc_meta m ON m.session=a.session AND m.semester=a.semester WHERE a.session=? AND"
                " a.semester=? AND m.status='PUBLISHED' ORDER BY a.cls, a.pos", (ses, sem))]
        except Exception:                                    # noqa: BLE001
            out["allocation"] = []
        out["timetable"] = timetable_for(ses, sem, {c["code"] for c in courses})
        try:
            ps, psem, prows = A.prac_my_courses(u)
            out["practicals"] = {"session": ps, "semester": psem, "rows": prows}
        except Exception:                                    # noqa: BLE001
            out["practicals"] = {"session": "", "semester": "", "rows": []}
        try:
            out["requests"] = A.req_open_for(u)
        except Exception:                                    # noqa: BLE001
            out["requests"] = []
        try:
            out["notes"] = [dict(r) for r in db().execute(
                "SELECT id, icon, text, at, seen FROM notes WHERE kind='staff' AND who=? ORDER BY id DESC LIMIT 30",
                (str(u["id"]),))]
        except Exception:                                    # noqa: BLE001
            out["notes"] = []
        own = A.ai_own_of(u) if hasattr(A, "ai_own_of") else None
        out["ai"] = {"own": {"provider": own[0], "key": own[1], "model": own[2]} if own else None,
                     "pc": bool(A.ai_allowed(u)) if hasattr(A, "ai_allowed") else False}
        try:                                                 # 3.0 Dec: the department's key, on the phones too when the Admin allows it
            import aiq
            share = aiq.gset("ai_share_phones") == "1"
            first = (aiq.order() or [""])[0]
            out["ai"]["share"] = share
            if share and first and out["ai"]["pc"]:
                out["ai"]["dept"] = {"provider": first, "key": aiq.key_of(first), "model": aiq.model_of(first)}
            if u["role"] == "admin":
                out["ai"]["admin"] = {"first": aiq.gset("ai_provider") or "gemini", "share": share,
                                      "has": {p: bool(aiq.key_of(p)) for p in aiq.PROVIDERS},
                                      "masked": {p: (aiq.key_of(p)[:4] + "…" + aiq.key_of(p)[-4:]) if len(aiq.key_of(p)) > 10 else ""
                                                 for p in aiq.PROVIDERS},
                                      "model": {p: aiq.model_of(p) for p in aiq.PROVIDERS}}
        except Exception:                                    # noqa: BLE001
            pass
        out["drafts_on_pc"] = db().execute("SELECT COUNT(*) FROM m_drafts WHERE user_id=?", (u["id"],)).fetchone()[0]
        out["papers"] = papers_of(u, ses, sem)
        out["views"] = views_for(u)
        out["wm"] = {"on": str(A.setting("wm_on") or "1") == "1", "text": A.setting("wm_text") or "CIVIL ENGINEERING DEPARTMENT"}
        try:                                                 # Load Saved Work folders (mine), and for leads every folder
            fl = {}
            for r in db().execute("SELECT f.name, sf.sheet_id FROM folders f LEFT JOIN sheet_folders sf ON sf.folder_id=f.id"
                                  " WHERE f.owner_id=? ORDER BY f.name", (u["id"],)):
                fl.setdefault(r["name"], [])
                if r["sheet_id"]:
                    fl[r["name"]].append(r["sheet_id"])
            out["folders"] = [{"name": k, "sids": v} for k, v in fl.items()]
            out["email"] = (u["email"] or "") if u["email_ok"] else ""
            if A.is_reviewer(u) and hasattr(A, "all_folders"):
                out["afolders"] = [dict(r) for r in A.all_folders()]
        except Exception:                                    # noqa: BLE001
            out["folders"] = []
        if u["role"] in ("admin", "hod", "examiner"):
            try:
                out["dept_copy"] = dept_copy()
            except Exception:                                # noqa: BLE001
                out["dept_copy"] = None
        try:
            out["account"] = account_info(db().execute("SELECT * FROM users WHERE id=?", (u["id"],)).fetchone())
        except Exception:                                    # noqa: BLE001
            pass
        return jsonify(out)

    def dept_do(u, kind, d):
        from allocation import norm_class, norm_code as nc
        if kind == "prac_tell":
            ses, sem, remind, picked, n = d.get("session") or "", d.get("semester") or "First", d.get("what") == "remind", set(d.get("codes") or []), 0
            for g_ in A.prac_coverage(ses, [sem]):
                for x in g_["rows"]:
                    if x["nil"] or not x["total"] or (remind and (x["code"] not in picked or x["done"] is not None)):
                        continue
                    for uid, _name, _po in x["lect"][:2]:
                        if not uid:
                            continue
                        txt = (f"Reminder: please enter the number of practicals you carried out in {x['code']} ({x['total']}"
                               f" practicals, {sem} semester {ses}).") if remind else (
                               f"{x['code']} {x['title']} has {x['total']} practical(s) this semester ({sem} {ses}). See what to cover and"
                               " enter the number you carried out.")
                        A.note_staff(uid, txt, "/practicals/course?code=" + x["code"].replace(" ", "+") + f"&session={ses}&semester={sem}",
                                     "⏰" if remind else "🧪")
                        n += 1
            A.log("practicals: " + ("reminder" if remind else "tell lecturers") + " (phone)", None, f"{sem} {ses}: {n}")
            return {"ok": True, "msg": f"🧪 {n} message(s) sent to the lecturers in the app."}
        if kind == "prac_plan":
            n = 0
            for x in (d.get("items") or [])[:300]:
                code = nc(x.get("code"))
                raw = str(x.get("total") if x.get("total") is not None else "").strip().lower()
                if not code:
                    continue
                if raw in ("", "auto"):
                    db().execute("DELETE FROM prac_plan WHERE code=?", (code,))
                    continue
                total, nil = (None, 1) if raw in ("nil", "0", "none") else ((int(raw), 0) if raw.isdigit() else (None, 0))
                db().execute("INSERT INTO prac_plan(code, total, nil, set_by, set_at) VALUES(?,?,?,?,?) ON CONFLICT(code) DO UPDATE"
                             " SET total=excluded.total, nil=excluded.nil, set_by=excluded.set_by, set_at=excluded.set_at",
                             (code, total, nil, u["id"], now()))
                n += 1
            A.log("practicals: numbers of practicals (phone)", None, f"{n} course(s)")
            return {"ok": True, "msg": f"🧪 Numbers of practicals saved for {n} course(s)."}
        if kind == "prac_form":
            got = A.prac_read_form(base64.b64decode(d.get("b64") or ""), d.get("name") or "form.docx")
            for code, total in got.items():
                db().execute("INSERT INTO prac_plan(code, total, nil, set_by, set_at) VALUES(?,?,?,?,?) ON CONFLICT(code) DO UPDATE"
                             " SET total=excluded.total, nil=excluded.nil, set_by=excluded.set_by, set_at=excluded.set_at",
                             (code, total, 1 if total is None else 0, u["id"], now()))
            return {"ok": bool(got), "msg": f"🧪 {len(got)} course(s) read from the practical form." if got else
                    "No course codes with a number of practicals were found in that form."}
        if kind == "curfile":
            data = base64.b64decode(d.get("b64") or "")
            info, n_new, n_upd, no_spec = A.cur_import_pdf(d.get("name") or "curriculum.pdf", data)
            A.log("curriculum upload (phone)", None, d.get("name") or "")
            return {"ok": True, "msg": f"📚 {d.get('name')}: {info['programme']}, {len(info['courses'])} courses ({n_new} new,"
                    f" {n_upd} updated)." + (f" No specification pages for: {', '.join(no_spec)}." if no_spec else "")}
        if kind == "alloc_ops":
            ses, sem = d.get("session") or "", d.get("semester") or "First"
            if not ses:
                return {"ok": False, "msg": "The session is missing."}
            done, skipped = 0, []
            for op in (d.get("ops") or [])[:500]:
                o = op.get("op")
                if o in ("upd", "del"):
                    row = db().execute("SELECT * FROM allocations WHERE id=? AND session=? AND semester=?",
                                       (int(op.get("id") or 0), ses, sem)).fetchone()
                    if not row:
                        skipped.append(op.get("code") or "?")
                        continue
                    if o == "del":
                        db().execute("DELETE FROM allocations WHERE id=?", (row["id"],))
                    else:
                        db().execute("UPDATE allocations SET staff_id=?, practical=? WHERE id=?",
                                     (int(op.get("staff_id") or row["staff_id"]), 1 if op.get("practical") else 0, row["id"]))
                    done += 1
                elif o == "add":
                    sid = op.get("staff_id")
                    if op.get("staff_name") and not sid:
                        sid = A.alloc_staff_id_for(op["staff_name"])
                    if not sid or not op.get("code"):
                        continue
                    pos = (db().execute("SELECT MAX(pos) FROM allocations WHERE session=? AND semester=? AND staff_id=?",
                                        (ses, sem, int(sid))).fetchone()[0] or 0) + 1
                    db().execute("INSERT INTO allocations(session, semester, staff_id, code, title, cls, ch, cu, practical, pos)"
                                 " VALUES(?,?,?,?,?,?,?,?,?,?)", (ses, sem, int(sid), nc(op["code"]), op.get("title") or "",
                                                                  norm_class(op.get("cls") or ""), op.get("ch"), op.get("cu"),
                                                                  1 if op.get("practical") else 0, pos))
                    done += 1
                elif o in ("publish", "unpublish"):
                    st = "PUBLISHED" if o == "publish" else "DRAFT"
                    db().execute("INSERT INTO alloc_meta(session, semester, status, published_at, updated_at) VALUES(?,?,?,?,?)"
                                 " ON CONFLICT(session, semester) DO UPDATE SET status=excluded.status,"
                                 " published_at=COALESCE(excluded.published_at, alloc_meta.published_at), updated_at=excluded.updated_at",
                                 (ses, sem, st, now() if st == "PUBLISHED" else None, now()))
                    done += 1
            A.log("allocation (phone)", None, f"{ses} {sem}: {done} change(s)")
            return {"ok": True, "msg": f"📋 Allocation {sem} {ses}: {done} change(s) saved on the PC." +
                    (f" Not found on the PC (changed there meanwhile): {', '.join(skipped)}." if skipped else "")}
        if kind == "rev_comment":
            import comments
            r = db().execute("SELECT id, owner_id, course_code, level FROM sheets WHERE id=?", (int(d.get("sid") or 0),)).fetchone()
            text = (d.get("text") or "").strip()
            if not r or not text:
                return {"ok": False, "msg": "That result is no longer on the PC." if not r else "Empty comment."}
            comments.add(db(), r["id"], u["id"], text, "comment")
            A.note_staff(r["owner_id"], f"{u['full_name']} wrote on your result {r['course_code']} {r['level']}: {text[:120]}",
                         f"/sheet/{r['id']}#comments", "💬")
            A.log("comment on result (phone)", r["id"], text[:200])
            return {"ok": True, "msg": f"💬 Comment on {r['course_code']} {r['level']} saved; the lecturer was told."}
        if kind == "release":
            if u["role"] not in ("hod", "admin"):
                return {"ok": False, "msg": "Only the HOD or the person who looks after the app releases results."}
            if d.get("sid"):
                s_ = db().execute("SELECT * FROM sheets WHERE id=?", (int(d["sid"]),)).fetchone()
                if not s_ or s_["status"] != "APPROVED":
                    return {"ok": False, "msg": "That result is no longer the sent one on the PC (a newer one replaced it)."}
                if d.get("act") == "hold":
                    db().execute("UPDATE sheets SET released_at=NULL, released_by=NULL WHERE id=?", (s_["id"],))
                    return {"ok": True, "msg": f"🔒 {s_['course_code']} {s_['level']} held back."}
                n = A.release_sheets([s_], u["full_name"])
                return {"ok": True, "msg": f"🔓 {s_['course_code']} {s_['level']} released to the students." if n else "It was already released."}
            q = "SELECT * FROM sheets WHERE status='APPROVED' AND released_at IS NULL AND session=? AND semester=?"
            args = [d.get("session") or "", d.get("semester") or ""]
            if d.get("level"):
                q += " AND level=?"
                args.append(d["level"])
            n = A.release_sheets(db().execute(q, args).fetchall(), u["full_name"])
            A.log("results released (phone)", None, f"{args[1]} {args[0]}: {n}")
            return {"ok": True, "msg": f"🔓 {n} result(s) released to the students." if n else "Nothing new to release."}
        if kind == "paper_rev":
            tbl = "exam_papers" if d.get("kind") == "theory" else "cbt_papers"
            p_ = db().execute(f"SELECT * FROM {tbl} WHERE id=?", (int(d.get("pid") or 0),)).fetchone()
            if not p_:
                return {"ok": False, "msg": "That paper is no longer on the PC."}
            act, com = d.get("act"), " ".join((d.get("comment") or "").split())[:500]
            if act == "return" and not com:
                return {"ok": False, "msg": "Write what the lecturer should correct."}
            db().execute(f"UPDATE {tbl} SET status=?, comment=?, reviewed_by=?, reviewed_at=?, updated_at=? WHERE id=?",
                         ("APPROVED" if act == "approve" else "RETURNED", com, u["full_name"], now(), now(), p_["id"]))
            what = "theory questions" if tbl == "exam_papers" else "CBT questions"
            A.note_staff(p_["owner_id"], f"Your {what} of {p_['code']} {p_['cls']} " + ("were approved." if act == "approve" else
                         f"were returned for correction: {com}"), "/exams" if tbl == "exam_papers" else "/cbt", "🖊")
            A.log(f"{what} {act} (phone)", None, f"{p_['code']} {p_['cls']}")
            return {"ok": True, "msg": f"🖊 {p_['code']} {what} " + ("approved." if act == "approve" else "returned to the lecturer.")}
        if kind in ("req_new", "notice"):
            title = " ".join((d.get("title") or "").split())[:150]
            if not title:
                return {"ok": False, "msg": "Empty."}
            roles = ("lecturer",) if d.get("who") == "lecturers" else ("admin", "hod", "examiner", "coordinator", "lecturer")
            people = [r["id"] for r in db().execute("SELECT id, role FROM users WHERE COALESCE(status,'active')='active'")
                      if r["role"] in roles and r["id"] != u["id"]]
            if kind == "req_new":
                rid = db().execute("INSERT INTO wa_requests(title, body, due, want_file, who, created_by, created_at) VALUES(?,?,?,?,?,?,?)",
                                   (title, (d.get("body") or "").strip()[:2000], (d.get("due") or "")[:10], 1 if d.get("want_file") else 0,
                                    "lecturers" if d.get("who") == "lecturers" else "staff", u["id"], now())).lastrowid
                for pid in people:
                    A.note_staff(pid, f"Request: {title}" + (f" (by {d.get('due')})" if d.get("due") else ""), f"/requests/{rid}", "📨")
                A.log("request to staff (phone)", None, title)
                return {"ok": True, "msg": f"📨 Request made; {len(people)} people see it in the app."}
            for pid in people:
                A.note_staff(pid, f"{u['full_name']}: {title}" + (f" {d.get('body')}" if d.get("body") else ""), "/", "📢")
            A.log("notice to staff (phone)", None, title)
            return {"ok": True, "msg": f"📢 Notice sent to {len(people)} people in the app."}
        if kind == "reg_ops":
            n = 0
            for op in (d.get("ops") or [])[:3000]:
                m = "".join(str(op.get("matric") or "").upper().split())
                if not m:
                    continue
                if op.get("op") == "del":
                    db().execute("DELETE FROM register WHERE matric=?", (m,))
                else:
                    if op.get("old") and op["old"] != m:
                        db().execute("UPDATE register SET matric=? WHERE matric=? AND NOT EXISTS (SELECT 1 FROM register WHERE matric=?)",
                                     ("".join(op["old"].upper().split()) and m, "".join(op["old"].upper().split()), m))
                    A.reg_upsert(m, op.get("name") or "", op.get("programme") or "", op.get("mode") or "", op.get("entry") or "", source="phone")
                n += 1
            A.log("register edit (phone)", None, f"{n} change(s)")
            return {"ok": True, "msg": f"🎓 Student Register: {n} change(s) saved on the PC."}
        if kind == "tt_set":
            ses, sem = d.get("session") or "", d.get("semester") or ""
            m = A.tt["meta_of"](ses, sem)
            if not d.get("force") and d.get("base") and (m.get("updated_at") or "") and m.get("updated_at") != d["base"]:
                return {"ok": False, "conflict": True, "msg": f"The time table of {sem} {ses} was changed on the PC on"
                        f" {(m.get('updated_at') or '')[:16]} after your phone got it."}
            db().execute("DELETE FROM tt_slots WHERE session=? AND semester=?", (ses, sem))
            for x in (d.get("slots") or [])[:2000]:
                A.tt["put"](ses, sem, x.get("cls") or "", int(x.get("d") or 0), int(x.get("p") or 0),
                            {"code": x.get("code") or "", "title": x.get("title") or "", "venue": x.get("venue") or "",
                             "lecturers": x.get("lecturers") or []}, x.get("kind") or "dept", 1 if x.get("locked") else 0)
            if d.get("status") in ("PUBLISHED", "DRAFT"):
                if d["status"] == "PUBLISHED" and m.get("status") != "PUBLISHED":
                    m["published_at"] = now()
                m["status"] = d["status"]
            A.tt["save_meta"](m)
            A.log("timetable (phone)", None, f"{sem} {ses}: {len(d.get('slots') or [])} periods")
            return {"ok": True, "msg": f"🗓 Time table {sem} {ses} saved on the PC ({len(d.get('slots') or [])} periods" +
                    (", published" if d.get("status") == "PUBLISHED" else "") + ")."}
        return {"ok": False, "msg": "Unknown."}

    # ------------------------------------------------------------ the department copy (HOD, Examiner, Admin) ---
    def dept_copy():
        """Everything the HOD, Examiner and Admin work with, for the phone with no connection: the results of the
        newest sessions (for the Success Failure Rate), the course allocation, the curriculum, practical coverage."""
        from allocation import norm_code as nc
        out = {"at": now()}
        ss = [r[0] for r in db().execute("SELECT DISTINCT session FROM sheets WHERE status<>'REPLACED' ORDER BY session DESC LIMIT 2")]
        res = []
        if ss:
            q = ("SELECT s.id, s.course_code, s.course_title, s.level, s.semester, s.session, s.programme, s.status,"
                 " s.updated_at, s.units, s.released_at, s.submitted_at, u.full_name AS owner FROM sheets s JOIN users u ON u.id=s.owner_id"
                 " WHERE s.status<>'REPLACED' AND s.session IN (%s)" % ",".join("?" * len(ss)))
            sc = {}
            for r in db().execute("SELECT sheet_id, matric, total, no_att, name, grade FROM scores WHERE sheet_id IN"
                                  " (SELECT id FROM sheets WHERE status<>'REPLACED' AND session IN (%s))" % ",".join("?" * len(ss)), ss):
                sc.setdefault(r[0], []).append([r[1], r[2], r[3], r[4] or "", r[5] or ""])
            for r in db().execute(q, ss):
                res.append({"id": r["id"], "code": nc(r["course_code"]), "title": r["course_title"] or "", "level": r["level"],
                            "semester": r["semester"], "session": r["session"], "programme": r["programme"] or "",
                            "status": r["status"], "at": r["updated_at"], "units": r["units"], "owner": r["owner"],
                            "released": r["released_at"] or "", "sent": r["submitted_at"] or "",
                            "comments": [dict(by=c["full_name"] or "", body=c["body"], at=c["created_at"])
                                         for c in db().execute("SELECT c.body, c.created_at, u.full_name FROM result_comments c"
                                                               " LEFT JOIN users u ON u.id=c.user_id WHERE c.sheet_id=? ORDER BY c.id",
                                                               (r["id"],))],
                            "rows": sc.get(r["id"], [])})
        out["results"] = res
        try:                                                 # exam questions of every lecturer, for approval
            pp = []
            for kind, tbl in (("theory", "exam_papers"), ("cbt", "cbt_papers")):
                for p_ in db().execute(f"SELECT t.*, u.full_name AS owner FROM {tbl} t LEFT JOIN users u ON u.id=t.owner_id"
                                       " WHERE t.copy_of IS NULL AND t.status<>'PAST' AND t.status<>'DRAFT'"
                                       " ORDER BY t.session DESC, t.code LIMIT 300"):
                    b = paper_brief(dict(p_), kind)
                    b["owner"] = p_["owner"] or ""
                    pp.append(b)
            out["papers_all"] = pp
        except Exception:                                    # noqa: BLE001
            out["papers_all"] = []
        try:
            out["requests_all"] = [dict(id=r["id"], title=r["title"], body=r["body"], due=r["due"], who=r["who"], at=r["created_at"],
                                        closed=r["closed"], replies=[dict(name=x["full_name"], text=x["text"], fname=x["fname"], at=x["at"])
                                                                     for x in db().execute("SELECT w.*, u.full_name FROM wa_replies w JOIN users u"
                                                                                           " ON u.id=w.user_id WHERE w.req_id=?", (r["id"],))])
                                   for r in db().execute("SELECT * FROM wa_requests ORDER BY id DESC LIMIT 30")]
        except Exception:                                    # noqa: BLE001
            out["requests_all"] = []
        try:
            out["register_all"] = [dict(r) for r in db().execute(
                "SELECT matric, name, programme, mode, entry_session FROM register ORDER BY matric")]
        except Exception:                                    # noqa: BLE001
            out["register_all"] = []
        out["users"] = [dict(id=r["id"], name=r["full_name"], role=r["role"]) for r in db().execute(
            "SELECT id, full_name, role FROM users WHERE COALESCE(status,'active')='active' AND role<>'student' ORDER BY full_name")]
        try:
            out["staff"] = [dict(id=r["id"], name=r["name"], designation=r["designation"], active=r["active"])
                            for r in db().execute("SELECT id, name, designation, active FROM staff ORDER BY active DESC, pos, id")]
            metas = [dict(r) for r in db().execute("SELECT * FROM alloc_meta ORDER BY session DESC, semester LIMIT 4")]
            al = []
            for m in metas:
                items = [dict(id=r["id"], staff_id=r["staff_id"], code=r["code"], title=r["title"], cls=r["cls"], ch=r["ch"],
                              cu=r["cu"], practical=r["practical"], pos=r["pos"])
                         for r in db().execute("SELECT * FROM allocations WHERE session=? AND semester=? ORDER BY pos, id",
                                               (m["session"], m["semester"]))]
                al.append({"session": m["session"], "semester": m["semester"], "status": m["status"], "ref": m["ref"],
                           "notice": m["notice"], "hod_name": m["hod_name"], "items": items})
            out["alloc"] = al
            out["cur_full"] = [dict(r) for r in db().execute("SELECT id, code, title, cls, semester, ch, cu FROM curriculum ORDER BY cls, semester, code")]
        except Exception:                                    # noqa: BLE001
            out["alloc"], out["staff"], out["cur_full"] = [], [], []
        try:                                                 # the time table of the newest allocation
            if out["alloc"] and hasattr(A, "tt"):
                ses_, sem_ = out["alloc"][0]["session"], out["alloc"][0]["semester"]
                m = A.tt["meta_of"](ses_, sem_)
                days, periods, short, hrs = A.tt["dims"](m)
                out["tt"] = {"session": ses_, "semester": sem_, "status": m.get("status") or "DRAFT", "classes": m["classes_list"],
                             "days": days, "periods": periods, "short": short, "hours": hrs, "updated_at": m.get("updated_at") or "",
                             "courses": A.tt["courses_for"](ses_, sem_),
                             "slots": [dict(cls=r["cls"], d=r["day"], p=r["period"], code=r["code"], title=r["title"], venue=r["venue"],
                                            lecturers=json.loads(r["lecturers"] or "[]"), kind=r["kind"], locked=r["locked"])
                                       for r in db().execute("SELECT * FROM tt_slots WHERE session=? AND semester=?", (ses_, sem_))]}
        except Exception:                                    # noqa: BLE001
            out["tt"] = None
        try:
            pc = []
            ses = (out["alloc"][0]["session"] if out["alloc"] else (ss[0] if ss else ""))
            for g in A.prac_coverage(ses, ["First", "Second"]) if ses else []:
                pc.append({"level": g["level"], "cls": g["cls"], "semester": g["semester"], "set": g.get("set"), "session": ses,
                           "rows": [{"code": x["code"], "title": x["title"], "total": x["total"], "nil": x["nil"], "done": x["done"],
                                     "status": x.get("status") or "", "lect": [[a, b] for a, b, _c in x["lect"][:2]]} for x in g["rows"]]})
            out["prac"] = pc
        except Exception:                                    # noqa: BLE001
            out["prac"] = []
        return out

    # ------------------------------------------------------------ offline views (step 3) ---
    def views_for(u):
        """A copy of the department reports, for offline reading on the phone. ONLY what this person may see on the
        PC: the Broadsheet as the PC allows it (Admin's permissions), the rest for the HOD, Examiner and Admin."""
        v = {"at": now()}
        lead = u["role"] in ("admin", "hod", "examiner")
        try:
            if A.may_use("bs", u):
                bs, ch = [], A.broadsheet_choices()
                ses = ch["sessions"][0] if ch["sessions"] else ""
                combos = [(r["semester"], r["level"], r["programme"] or "") for r in db().execute(
                    "SELECT DISTINCT semester, level, programme FROM sheets WHERE status='APPROVED' AND session=?"
                    " ORDER BY level, semester, programme", (ses,))] if ses else []
                for sem_, lv, prog in combos[:16]:
                    courses, students, summary = A.build_broadsheet(ses, sem_, lv, prog)
                    if not students:
                        continue
                    bs.append({"session": ses, "semester": sem_, "level": lv, "programme": prog, "summary": summary,
                               "courses": [{"code": c["code"], "title": c["title"], "units": c["units"]} for c in courses],
                               "students": [{"m": s["matric"], "n": s["name"],
                                             "c": [[s["cells"][c["id"]]["total"], s["cells"][c["id"]]["grade"]]
                                                   if c["id"] in s["cells"] else None for c in courses],
                                             "tnu": s["tnu"], "tcp": s["tcp"], "gpa": s["gpa"], "remark": s["remark"]}
                                            for s in students]})
                v["broadsheet"] = bs
        except Exception:                                    # noqa: BLE001 - a view that fails is simply left out
            pass
        if not lead:
            return v
        try:
            sessions, levels, _modes = A.sfr_choices()
            if sessions:
                v["sfr"] = [dict(g, level=lv, session=sessions[0],
                                 courses=[{k: c[k] for k in ("code", "name", "reg", "passes", "fails", "pct")}
                                          for c in g["courses"]])
                            for lv in levels for g in A.sfr_data(sessions[0], lv, "", False)]
        except Exception:                                    # noqa: BLE001
            pass
        try:
            ses = A.res_sessions()[0]
            col = []
            for sem_ in ("First", "Second"):
                c = A.res_collate(ses, sem_)
                if not c["total"] and not c["other"]:
                    continue
                col.append({"session": ses, "semester": sem_, "total": c["total"], "received": c["received"],
                            "late": c["late"], "due": c["due"],
                            "groups": [{"level": g["level"], "rows": [
                                {"code": r["code"], "title": r["title"] or "", "staff": r["staff"] or "",
                                 "sent": [{"by": s["owner_name"], "when": s["when"], "n": s["n"]} for s in r["sheets"]],
                                 "draft": bool(r["draft"]), "late": bool(r["late"])} for r in g["rows"]] + [
                                {"code": s["course_code"], "title": (s["course_title"] or "") + " (not in the allocation)",
                                 "staff": s["owner_name"], "sent": [{"by": s["owner_name"], "when": s["when"], "n": s["n"]}],
                                 "draft": False, "late": False} for s in g["other"]]} for g in c["groups"]],
                            "missing": [{"staff": m["staff"] or "(no name)",
                                         "courses": [f"{x['code']} ({x['level']})" for x in m["courses"]]}
                                        for m in c["missing"]]})
            v["collation"] = col
        except Exception:                                    # noqa: BLE001
            pass
        try:
            ses = A.exam_sessions()[0]
            ex = []
            st = {"DRAFT": "Draft", "SUBMITTED": "Sent", "RETURNED": "Returned", "APPROVED": "Approved"}
            for sem_ in ("First", "Second"):
                c = A.exam_collate(ses, sem_)
                if not c["total"]:
                    continue
                ex.append({"session": ses, "semester": sem_, "total": c["total"], "th_sent": c["th_sent"],
                           "cbt_sent": c["cbt_sent"], "approved": c["approved"], "late": c["late"], "due": c["due"],
                           "groups": [{"level": g["level"], "rows": [
                               {"code": r["code"], "title": r["title"] or "", "cls": r["cls"], "staff": r["staff"] or "",
                                "th": st.get(r["th"]["status"], r["th"]["status"]) if r["th"] else "",
                                "cbt": (st.get(r["cbt"]["status"], r["cbt"]["status"]) + f" ({r['cbt']['n']})") if r["cbt"] else "",
                                "late": bool(r["late_th"] or r["late_cbt"])} for r in g["rows"]]} for g in c["groups"]],
                           "missing": [{"staff": m["staff"] or "(no name)",
                                        "courses": [f"{x['code']} ({', '.join(x['need'])})" for x in m["courses"]]}
                                       for m in c["missing"]]})
            v["exams"] = ex
        except Exception:                                    # noqa: BLE001
            pass
        return v

    # ------------------------------------------------------------ exam questions (step 2) ---
    G_Q = re.compile(r"^\s*(?:Q(?:uestion)?\.?\s*(\d{1,2})|(\d{1,2})(?=\s*[.):]\s|\s*[.):]?\s*\())\s*[.):]?\s*"
                     r"(?:\(([a-hA-H])\)|([a-h])[.)](?=\s))?\s*(?:\(([ivx]{1,4})\))?\s*[.:\-]?\s*(.*)$")
    G_P = re.compile(r"^\s*(?:\(([a-h])\)|([a-h])[.)](?=\s))\s*(?:\(([ivx]{1,4})\))?\s*[.:\-]?\s*(.*)$")
    G_S = re.compile(r"^\s*\(([ivx]{1,4})\)\s*[.:\-]?\s*(.*)$")

    def guide_answers(qs, text):
        """The marking guide typed on the phone ('1(a) …', '(b) …', '2. …') -> the answers of the PC's paper."""
        import examcore as E
        keys = E.guide_keys(qs)
        if not keys:
            return {}

        def resolve(n, a, s):
            for k in (f"{n}|{a}|{s}", f"{n}|{a}|"):
                if k in keys:
                    return k
            pre = f"{n}|{a}|" if a else f"{n}|"
            return next((k for k in keys if k.startswith(pre)), None)

        out, cur, n, a, s = {}, None, None, "", ""
        for line in (text or "").replace("\r", "").split("\n"):
            m = G_Q.match(line)
            if m:
                n, a, s, body = int(m.group(1) or m.group(2)), (m.group(3) or m.group(4) or "").lower(), m.group(5) or "", m.group(6)
            elif n is not None and G_P.match(line) and not (G_S.match(line) and resolve(n, a, G_S.match(line).group(1)) ==
                                                          f"{n}|{a}|{G_S.match(line).group(1)}"):
                pm = G_P.match(line)
                a, s, body = (pm.group(1) or pm.group(2)).lower(), pm.group(3) or "", pm.group(4)
            elif n is not None and G_S.match(line):
                sm = G_S.match(line)
                s, body = sm.group(1), sm.group(2)
            else:
                if cur:
                    out[cur] = (out[cur] + "\n" + line.rstrip()).strip("\n")
                continue
            cur = resolve(n, a, s)
            if cur:
                out[cur] = ((out.get(cur, "") + "\n") if out.get(cur) else "") + body.strip()
        return {k: v.strip() for k, v in out.items() if v.strip()}

    def guide_text(qs, answers):
        import examcore as E
        lines = []
        for k in E.guide_keys(qs):
            v = (answers.get(k) or "").strip()
            if v:
                n, a, s = k.split("|")
                lines.append(f"{n}" + (f"({a})" if a else "") + (f"({s})" if s else "") + ". " + v)
        return "\n".join(lines)

    def paper_brief(p, kind):
        x = {"pid": p["id"], "kind": kind, "session": p["session"], "semester": p["semester"], "code": p["code"],
             "cls": p["cls"], "title": p["title"], "units": p["units"], "status": p["status"],
             "comment": p["comment"] or "", "updated_at": p["updated_at"], "mine": p["owner_id"] == g.user["id"],
             "seen": bool(getattr(A, "unsend_seen", None) and A.unsend_seen(p)),
             "can_unsend": bool(getattr(A, "unsend_can", None) and A.unsend_can(kind, p))}
        if kind == "theory":
            import examcore as E
            try:
                ans = json.loads(p["answers"] or "{}")
            except ValueError:
                ans = {}
            x["body"] = p["body"] or ""
            x["guide"] = guide_text(E.parse(p["body"] or ""), ans)
        else:
            try:
                x["questions"] = [{"q": q.get("q", ""), "opts": (q.get("opts") or ["", "", "", ""])[:4], "ans": q.get("ans"),
                                   "fig": bool(q.get("fig"))} for q in json.loads(p["questions"] or "[]")]
            except ValueError:
                x["questions"] = []
        return x

    def papers_of(u, ses, sem):
        out = []
        for kind, tbl in (("theory", "exam_papers"), ("cbt", "cbt_papers")):
            try:
                for p in db().execute(f"SELECT * FROM {tbl} WHERE owner_id=? AND copy_of IS NULL AND status<>'PAST'"
                                      " AND session=? AND semester=? ORDER BY code", (u["id"], ses, sem)):
                    out.append(paper_brief(dict(p), kind))
            except Exception:                                # noqa: BLE001 - an older PC without these tables
                continue
        return out

    def push_paper(u, d, kind):
        import allocation as AL
        tbl = "exam_papers" if kind == "theory" else "cbt_papers"
        ses, sem, code = A.clean_session(d.get("session") or ""), d.get("semester") or "", AL.norm_code(d.get("code"))
        cls = " ".join((d.get("cls") or "").split())
        what = "Theory questions" if kind == "theory" else "CBT questions"
        label = f"{code} {what}"
        if not (ses and sem in ("First", "Second") and code):
            return {"ok": False, "msg": "The course, session or semester is missing."}
        p = db().execute(f"SELECT * FROM {tbl} WHERE session=? AND semester=? AND code=? AND cls=? AND copy_of IS NULL",
                         (ses, sem, code, cls)).fetchone()
        editor = A.exam_is_editor(u)
        if p:
            p = dict(p)
            if p["owner_id"] != u["id"] and not editor:
                return {"ok": False, "msg": f"{label}: the paper of {code} {cls} belongs to another lecturer."}
            if p["status"] in ("SUBMITTED", "APPROVED") and not editor:
                st = "approved" if p["status"] == "APPROVED" else "already sent to the HOD / Examiner"
                return {"ok": False, "msg": f"{label} is {st} on the PC, so it cannot be changed from the phone."
                        " Ask the HOD to return it if you must correct it.", "paper": paper_brief(p, kind)}
            if not d.get("force") and d.get("base") and p["updated_at"] != d["base"]:
                return {"ok": False, "conflict": True, "paper": paper_brief(p, kind),
                        "msg": f"{label} was changed on the PC on {p['updated_at'][:16]} after your phone last got it."}
            pid = p["id"]
        else:
            pid = db().execute(f"INSERT INTO {tbl}(owner_id, session, semester, code, title, cls, units, created_at,"
                               " updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                               (u["id"], ses, sem, code, " ".join((d.get("title") or "").split()), cls,
                                int(float(d.get("units") or 2) or 2), now(), now())).lastrowid
            p = dict(db().execute(f"SELECT * FROM {tbl} WHERE id=?", (pid,)).fetchone())
        upd = {"updated_at": now()}
        if kind == "theory":
            import examcore as E
            body = (d.get("body") or "").replace("\r", "").strip()
            if not body:
                return {"ok": False, "msg": f"{label}: there are no questions."}
            upd["body"] = body[:200000]
            try:
                ans = json.loads(p["answers"] or "{}")
            except ValueError:
                ans = {}
            new = guide_answers(E.parse(body), d.get("guide") or "")
            if (d.get("guide") or "").strip():
                ans = new
            upd["answers"] = json.dumps(ans)
            n_q, n_a = len(E.parse(body)), len(ans)
        else:
            import cbtcore as C
            qs = []
            for q in (d.get("questions") or [])[:400]:
                if not isinstance(q, dict):
                    continue
                opts = [str(o or "").strip() for o in (q.get("opts") or [])][:4]
                opts += [""] * (4 - len(opts))
                a = q.get("ans")
                a = int(a) if str(a).isdigit() and 0 <= int(a) < 4 else None
                if str(q.get("q") or "").strip() or any(opts):
                    qs.append({"q": C.tidy(str(q.get("q") or "")), "opts": [C.tidy(o) for o in opts], "ans": a, "fig": ""})
            old = []
            try:
                old = json.loads(p["questions"] or "[]")
            except ValueError:
                pass
            for i, q in enumerate(qs):                       # a picture added on the PC stays with its question
                if i < len(old) and old[i].get("fig") and old[i].get("q") == q["q"]:
                    q["fig"] = old[i]["fig"]
            if not qs:
                return {"ok": False, "msg": f"{label}: there are no questions."}
            upd["questions"] = json.dumps(qs)
            upd["undo"] = json.dumps({"questions": old, "what": "before the phone's copy"})
            n_q, n_a = len(qs), sum(1 for q in qs if q["ans"] is not None)
        if d.get("submit"):
            upd.update(status="SUBMITTED", submitted_at=now())
        elif p["status"] == "RETURNED":
            upd["status"] = "DRAFT"
        db().execute(f"UPDATE {tbl} SET " + ", ".join(f"{k}=?" for k in upd) + " WHERE id=?", (*upd.values(), pid))
        if kind == "theory" and hasattr(A, "exam_refresh"):
            try:
                A.exam_refresh(pid)
            except Exception:                                # noqa: BLE001
                pass
        A.log(("exam paper" if kind == "theory" else "CBT questions") + (" submitted" if d.get("submit") else " saved")
              + " (phone)", None, f"{code} {cls}")
        p2 = paper_brief(dict(db().execute(f"SELECT * FROM {tbl} WHERE id=?", (pid,)).fetchone()), kind)
        extra = (f"{n_q} question(s), marking guide for {n_a} part(s)" if kind == "theory"
                 else f"{n_q} question(s), {n_a} with the answer")
        if d.get("submit"):
            try:
                for r in db().execute("SELECT id FROM users WHERE role IN ('hod','examiner','admin') AND"
                                      " COALESCE(status,'active')='active' AND id<>?", (u["id"],)):
                    A.note_staff(r["id"], f"{u['full_name']} sent the {what.lower()} of {code} {cls} from the phone.",
                                 "/exams" if kind == "theory" else "/cbt", "🖊")
            except Exception:                                # noqa: BLE001
                pass
            word = "made final" if getattr(A, "PERSONAL", False) else "sent to the HOD / Examiner"
            return {"ok": True, "paper": p2, "msg": f"✔ {label} {word} ({extra})."}
        return {"ok": True, "paper": p2, "msg": f"{label} saved on the PC as a draft ({extra})."}

    def push_note(u, d):
        text = (d.get("text") or "").replace("\r", "").strip()
        code = norm_code(d.get("code") or "")
        if not text or not code:
            return {"ok": False, "msg": "The lecture note or its course is missing."}
        ct = (d.get("ctitle") or "").strip()
        title = (d.get("title") or f"{code} {ct}: Lecture Notes").strip()[:200]
        nid = db().execute("INSERT INTO ai_notes(owner_id, session, semester, code, ctitle, level, programme, cls, title,"
                           " opts, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                           (u["id"], d.get("session") or "", d.get("semester") or "", code, ct, d.get("level") or "", "",
                            d.get("cls") or "", title, json.dumps({"from": "phone"}), now(), now())).lastrowid
        parts, buf, head = [], [], ""
        for ln in text.split("\n"):                          # a heading line starts a new topic of the note
            h = re.match(r"^\s*(?:#{1,3}\s+|(?:TOPIC|WEEK)\s*\d*\s*[:.\-]\s*)(.+)$", ln, re.I)
            if h and buf and any(x.strip() for x in buf):
                parts.append((head, "\n".join(buf).strip()))
                buf = []
            if h:
                head = h.group(1).strip().strip("*#")
            buf.append(ln)
        if any(x.strip() for x in buf):
            parts.append((head, "\n".join(buf).strip()))
        for i, (h, b) in enumerate(parts, 1):
            db().execute("INSERT INTO ai_note_parts(note_id, pos, kind, week, go, go_title, head, outcomes, activities,"
                         " title, body, status, checked, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (nid, i, "Theory", "", "", (h or title)[:150], "", "[]", "", (h or title)[:150], b, "done", 0,
                          now()))
        A.log("lecture note from the phone", None, f"{code}: {len(parts)} part(s)")
        return {"ok": True, "note": nid, "msg": f"📘 {code} lecture note is on the PC in Lecture notes ({len(parts)}"
                f" part(s)). Open it there to check it, add diagrams and print."}

    def timetable_for(ses, sem, codes):
        try:
            m = db().execute("SELECT * FROM tt_meta WHERE session=? AND semester=? AND status='PUBLISHED'",
                             (ses, sem)).fetchone()
            if not m:
                return None
            import ttcore
            days = [x for x in (m["days"] or "").split("|") if x] or list(ttcore.DAYS)
            periods = [x for x in (m["periods"] or "").split("|") if x] or list(ttcore.PERIODS)
            slots = []
            for r in db().execute("SELECT * FROM tt_slots WHERE session=? AND semester=?", (ses, sem)):
                if norm_code(r["code"]) in codes:
                    def nm(lst, i):
                        try:
                            return lst[int(i)]
                        except (ValueError, IndexError, TypeError):
                            return str(i)
                    slots.append({"day": nm(days, r["day"]), "d": r["day"], "period": nm(periods, r["period"]),
                                  "p": r["period"], "cls": r["cls"], "code": norm_code(r["code"]),
                                  "venue": r["venue"] or ""})
            slots.sort(key=lambda s: (int(s["d"]) if str(s["d"]).isdigit() else 0, int(s["p"]) if str(s["p"]).isdigit() else 0))
            return {"days": days, "periods": periods, "slots": slots}
        except Exception:                                    # noqa: BLE001
            return None

    # ------------------------------------------------------------ push ---
    @app.route("/api/m/push", methods=["POST"])
    def m_push():
        u = A.current_user()
        d = request.get_json(silent=True) or {}
        results = []
        for it in (d.get("items") or [])[:50]:
            cid = str(it.get("cid") or "")[:64]
            if cid:
                old = db().execute("SELECT result FROM m_seen WHERE cid=? AND user_id=?", (cid, u["id"])).fetchone()
                if old:
                    results.append(json.loads(old[0]))
                    continue
            try:
                res = handle(u, it.get("kind"), it.get("data") or {})
            except Exception as exc:                         # noqa: BLE001 - one bad item never stops the rest
                db().rollback()
                res = {"ok": False, "msg": f"The PC could not take it: {exc}", "retry": True}
            res["cid"] = cid
            if cid and not res.get("conflict") and not res.get("retry"):
                db().execute("INSERT OR REPLACE INTO m_seen(cid, user_id, at, result) VALUES(?,?,?,?)",
                             (cid, u["id"], now(), json.dumps(res)))
            db().commit()
            results.append(res)
        return jsonify(ok=True, results=results)

    def handle(u, kind, d):
        if kind == "sheet":
            return push_sheet(u, d)
        if kind == "prac":
            ok, msg = A.prac_enter_api(u, d.get("session") or "", d.get("semester") or "", d.get("code") or "",
                                       d.get("done"), d.get("note") or "")
            return {"ok": ok, "msg": msg}
        if kind == "answer":
            data = base64.b64decode(d["b64"]) if d.get("b64") else None
            ok, msg = A.req_answer_api(u, int(d.get("rid") or 0), d.get("text") or "", d.get("fname") or "", data)
            return {"ok": ok, "msg": msg}
        if kind == "draft":
            k = d.get("kind") if d.get("kind") in KIND_NAMES else "other"
            text = (d.get("text") or "").strip()
            if not text:
                return {"ok": False, "msg": "Empty draft."}
            db().execute("INSERT INTO m_drafts(user_id, kind, title, course, text, at) VALUES(?,?,?,?,?,?)",
                         (u["id"], k, (d.get("title") or KIND_NAMES[k])[:200], (d.get("course") or "")[:40],
                          text[:200000], now()))
            return {"ok": True, "msg": f"Draft kept on the PC: {(d.get('title') or KIND_NAMES[k])[:60]}"}
        if kind in ("exam", "cbt"):
            return push_paper(u, d, "theory" if kind == "exam" else "cbt")
        if kind == "note":
            return push_note(u, d)
        if kind == "acct":
            return account_do(u, d)
        if kind in ("prac_tell", "prac_plan", "prac_form", "alloc_ops", "curfile", "rev_comment", "release", "paper_rev",
                    "req_new", "notice", "reg_ops", "tt_set"):
            if u["role"] not in ("admin", "hod", "examiner"):
                return {"ok": False, "msg": "Only the HOD, Examiner or the person who looks after the app can do this."}
            return dept_do(u, kind, d)
        if kind == "unsend":                                   # cancel sending, while the HOD has not opened it
            ok, msg = A.unsend_cancel(u, d.get("what") or "sheet", d.get("id") or 0)
            if not ok and d.get("what") == "sheet" and not str(d.get("id") or "").isdigit():
                return {"ok": False, "msg": msg}
            return {"ok": ok, "msg": msg}
        if kind == "folder_ops":
            return folder_ops(u, d)
        if kind == "mail_sheet":
            return mail_sheet_do(u, d)
        if kind == "approve_folder":
            return approve_folder(u, d)
        if kind == "sheet_del":
            if not str(d.get("sid") or "").isdigit():
                return {"ok": True, "msg": "Deleted on the phone."}
            r = db().execute("SELECT id, status, course_code, level, session FROM sheets WHERE id=? AND owner_id=?",
                             (int(d["sid"]), u["id"])).fetchone()
            if not r:
                return {"ok": True, "msg": "It was already deleted on the PC."}
            if r["status"] != "DRAFT":
                return {"ok": False, "msg": f"{r['course_code']} {r['level']} is not a draft on the PC (it was sent),"
                        " so it was not deleted there. Only drafts can be deleted."}
            db().execute("DELETE FROM scores WHERE sheet_id=?", (r["id"],))
            db().execute("DELETE FROM sheets WHERE id=?", (r["id"],))
            A.log("delete sheet (phone)", r["id"], f"{r['course_code']} {r['level']} {r['session']}")
            return {"ok": True, "msg": f"{r['course_code']} {r['level']} draft deleted on the PC too."}
        return {"ok": False, "msg": "The PC does not know this kind of item. Update the app on the PC."}

    def sheet_of(u, it):
        """A sheet of this user from {sid} or its course (session, semester, level, programme, code)."""
        if str(it.get("sid") or "").isdigit():
            r = db().execute("SELECT id FROM sheets WHERE id=? AND owner_id=?", (int(it["sid"]), u["id"])).fetchone()
            if r:
                return r["id"]
        v = {"session": it.get("session") or "", "semester": it.get("semester") or "", "level": it.get("level") or "",
             "programme": it.get("programme") or "", "course_code": norm_code(it.get("code"))}
        if not v["course_code"]:
            return None
        try:
            return A.find_same_sheet(u["id"], v)
        except Exception:                                    # noqa: BLE001
            r = db().execute("SELECT id FROM sheets WHERE owner_id=? AND session=? AND semester=? AND level=?"
                             " AND REPLACE(UPPER(course_code),' ','')=? AND status<>'REPLACED' ORDER BY id DESC",
                             (u["id"], v["session"], v["semester"], v["level"],
                              v["course_code"].upper().replace(" ", ""))).fetchone()
            return r["id"] if r else None

    def folder_ops(u, d):
        """Folders of Load Saved Work made on the phone: new, move, copy, rename, remove, out."""
        def fid_of(name, make=False):
            name = " ".join(str(name or "").split())[:80]
            if not name:
                return None
            r = db().execute("SELECT id FROM folders WHERE owner_id=? AND name=?", (u["id"], name)).fetchone()
            if r:
                return r["id"]
            if not make:
                return None
            return db().execute("INSERT INTO folders(owner_id, name, created_at) VALUES(?,?,?)",
                                (u["id"], name, now())).lastrowid
        done, miss = 0, 0
        for op in d.get("ops") or []:
            o = op.get("op")
            if o == "new":
                fid_of(op.get("name"), True)
            elif o == "rename":
                fid = fid_of(op.get("name"))
                new = " ".join(str(op.get("to") or "").split())[:80]
                if fid and new and not fid_of(new):
                    db().execute("UPDATE folders SET name=? WHERE id=?", (new, fid))
            elif o == "remove":
                fid = fid_of(op.get("name"))
                if fid:
                    db().execute("DELETE FROM sheet_folders WHERE folder_id=?", (fid,))
                    db().execute("DELETE FROM folders WHERE id=?", (fid,))
            elif o in ("move", "copy", "out"):
                fid = fid_of(op.get("name"), o != "out")
                for it in op.get("items") or []:
                    sid = sheet_of(u, it)
                    if not sid:
                        miss += 1
                        continue
                    if o == "out":
                        if fid:
                            db().execute("DELETE FROM sheet_folders WHERE folder_id=? AND sheet_id=?", (fid, sid))
                        continue
                    if o == "move":
                        db().execute("DELETE FROM sheet_folders WHERE sheet_id=? AND folder_id IN"
                                     " (SELECT id FROM folders WHERE owner_id=?)", (sid, u["id"]))
                    db().execute("INSERT OR IGNORE INTO sheet_folders VALUES(?,?)", (fid, sid))
            done += 1
        A.log("folders (phone)", detail=f"{done} change(s)")
        return {"ok": True, "msg": f"Folders updated on the PC ({done} change(s))"
                + (f"; {miss} result(s) were not on the PC yet" if miss else "") + "."}

    def mail_sheet_do(u, d):
        if not hasattr(A, "mail_sheet"):
            return {"ok": False, "msg": "Email is not set up on the PC."}
        to = (u["email"] or "") if u["email_ok"] else ""
        if not to:
            return {"ok": False, "msg": "Add and confirm your email first (My Account, My email)."}
        sid = sheet_of(u, d)
        if not sid:
            return {"ok": False, "retry": True, "msg": "The result is not on the PC yet: send it as a draft first."}
        exts = [e for e in ("pdf", "docx", "xlsx") if e in (d.get("exts") or [])] or ["pdf"]
        A.mail_sheet(A.get_sheet(sid), to, exts, "The copy you asked for (from the phone).")
        A.log("result emailed (phone)", sid, ", ".join(exts))
        return {"ok": True, "msg": f"{', '.join(e.upper() for e in exts)} is on its way to {to}."}

    def approve_folder(u, d):
        if not A.is_reviewer(u):
            return {"ok": False, "msg": "Only the HOD, Examiner or the person who looks after the app can approve."}
        if not A.has_signature(u["id"]):
            return {"ok": False, "msg": "Save your signature under My Account before approving."}
        fid = d.get("fid")
        r = db().execute("SELECT id, name FROM folders WHERE id=?", (int(fid),)).fetchone() if str(fid or "").isdigit() else None
        if not r:
            return {"ok": False, "msg": "That folder is no longer on the PC."}
        sheets = db().execute("SELECT s.*, o.full_name AS owner_name FROM sheets s JOIN sheet_folders sf"
                              " ON sf.sheet_id=s.id JOIN users o ON o.id=s.owner_id WHERE sf.folder_id=?", (r["id"],)).fetchall()
        done, skipped = [], []
        for s in sheets:
            if s["status"] == "APPROVED":
                continue
            n = db().execute("SELECT COUNT(*) FROM scores WHERE sheet_id=?", (s["id"],)).fetchone()[0]
            if not n:
                skipped.append(f"{s['course_code']} (no students)")
                continue
            if s["status"] in ("DRAFT", "RETURNED") and s["owner_id"] != u["id"]:
                skipped.append(f"{s['course_code']} ({s['owner_name']} has not submitted it)")
                continue
            db().execute("UPDATE sheets SET status='APPROVED', submitted_at=COALESCE(submitted_at, ?), reviewed_by=?,"
                         " reviewed_at=?, note=?, updated_at=?, approval_seen=0 WHERE id=?",
                         (now(), u["id"], now(), "Approved with the folder.", now(), s["id"]))
            try:
                A.comments.add(db(), s["id"], u["id"], "Approved and signed (approve all in folder).", "approve")
            except Exception:                                # noqa: BLE001
                pass
            A.log("approve (folder, phone)", s["id"], "")
            done.append(s["course_code"])
        msg = (f"Approved {len(done)} result(s) in {r['name']}: {', '.join(done)}." if done
               else "Everything in that folder is already approved." if not skipped else "Nothing approved.")
        if skipped:
            msg += " Not approved: " + "; ".join(skipped)
        return {"ok": bool(done) or not skipped, "msg": msg}

    def push_sheet(u, d):
        vals = {"session": d.get("session") or "", "semester": d.get("semester") or "", "level": d.get("level") or "",
                "programme": d.get("programme") or "", "course_code": norm_code(d.get("code")),
                "course_title": (d.get("title") or "").strip(), "units": int(d.get("units") or 2),
                "institution": A.setting("institution"), "department": A.setting("department")}
        if not all(vals[k] for k in ("session", "semester", "level", "course_code")):
            return {"ok": False, "msg": "The course details are missing."}
        label = f"{vals['course_code']} {vals['level']}"
        same = None
        if str(d.get("sid") or "").isdigit():                # a saved sheet opened on the phone (Load saved work)
            r = db().execute("SELECT id, status FROM sheets WHERE id=? AND owner_id=?", (int(d["sid"]), u["id"])).fetchone()
            if r and r["status"] != "REPLACED":
                same = r["id"]
        if not same:
            same = A.find_same_sheet(u["id"], vals)
        base = d.get("base") or ""
        sid = None
        if same:
            s = A.get_sheet(same)
            changed_since = bool(base) and s["updated_at"] != base
            unknown = not base
            if s["status"] in ("SUBMITTED", "APPROVED"):
                if not d.get("force") and (unknown or changed_since):
                    return {"ok": False, "conflict": True, "msg": f"{label} was already sent from another device"
                            f" on {(s['submitted_at'] or '')[:16]}.", "server": sheet_brief(s)}
                sid = A.copy_sheet(s, u["id"])
            else:
                if not d.get("force") and changed_since:
                    return {"ok": False, "conflict": True, "msg": f"{label} was changed on the PC on"
                            f" {s['updated_at'][:16]} after your phone last got it.", "server": sheet_brief(s)}
                sid = same
        if not sid:
            cur = db().execute(
                "INSERT INTO sheets(owner_id, session, semester, level, programme, course_code, course_title, units,"
                " institution, department, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (u["id"], vals["session"], vals["semester"], vals["level"], vals["programme"], vals["course_code"],
                 vals["course_title"], vals["units"], vals["institution"], vals["department"], now(), now()))
            sid = cur.lastrowid
            import persist
            persist.apply_cfg(db(), sid, u["id"])
        cfg_in = d.get("cfg") if isinstance(d.get("cfg"), dict) else None
        if cfg_in:                                           # Tab 2 and the adjust for all, made on the phone
            keys = {"pbt_denom": (1, 10000), "ca_pct": (0, 100), "test_pct": (0, 100), "cbt_pct": (0, 100),
                    "use_prac": (0, 1), "prac_pct": (0, 100), "sep_test": (0, 1), "total_cap": (1, 100),
                    "use_att": (0, 1), "att_fixed": (0, 100), "gate_on": (0, 1), "att_threshold": (0, 100),
                    "ca_max": (0, 100), "test_max": (0, 100), "cbt_max": (0, 100), "prac_max": (0, 100),
                    "adj_ca": (-100, 100), "adj_test": (-100, 100), "adj_cbt": (-100, 100), "adj_prac": (-100, 100),
                    "adj_total": (-100, 100)}
            upd = {}
            for k, (lo, hi) in keys.items():
                try:
                    if cfg_in.get(k) is not None and str(cfg_in.get(k)) != "":
                        upd[k] = max(lo, min(hi, float(cfg_in[k])))
                except (TypeError, ValueError):
                    pass
            if cfg_in.get("att_mode") in ("all", "column"):
                upd["att_mode"] = cfg_in["att_mode"]
            if cfg_in.get("course_type") in ("STANDARD", "PROJECT"):
                upd["course_type"] = cfg_in["course_type"]
                for k in ("proj_n", "proj_w1", "proj_w2", "proj_w3"):
                    try:
                        if cfg_in.get(k) not in (None, ""):
                            upd[k] = max(0, min(100, float(cfg_in[k])))
                    except (TypeError, ValueError):
                        pass
                if "proj_n" in upd:
                    upd["proj_n"] = int(min(3, max(1, upd["proj_n"])))
                for k in ("proj_lbl1", "proj_lbl2", "proj_lbl3"):
                    if cfg_in.get(k):
                        upd[k] = " ".join(str(cfg_in[k]).split())[:30]
                if cfg_in.get("proj_combine") in ("AVERAGE", "WEIGHTED"):
                    upd["proj_combine"] = cfg_in["proj_combine"]
            if upd:
                db().execute("UPDATE sheets SET " + ", ".join(f"{k}=?" for k in upd) + " WHERE id=?", (*upd.values(), sid))
                import persist
                persist.remember_cfg(db(), u["id"], {k: v for k, v in upd.items() if not k.startswith("adj_")})
        o = d.get("orig") if isinstance(d.get("orig"), dict) else None
        if o and o.get("b64") and o.get("name"):             # "My finished result": the lecturer's own file is kept
            try:
                A.keep_original(sid, o["name"], base64.b64decode(o["b64"]))
            except Exception:                                # noqa: BLE001
                pass
        s = A.get_sheet(sid)
        rows = []
        for r in (d.get("rows") or [])[:3000]:
            if not str(r.get("matric") or "").strip():
                continue
            x = {k: r.get(k) for k in ("matric", "name", "mode", "pbt_raw", "test_raw", "att", "ca", "test", "cbt",
                                       "pbt", "total_given")}
            if x.get("mode") != "direct":
                for k in ("ca", "test", "cbt"):
                    x[k + "_ov"] = x.pop(k)
            rows.append(x)
        count, dupes = A.save_rows(s, rows)
        A.log("phone: save scores", sid, f"{count} students")
        s = A.get_sheet(sid)
        res = {"ok": True, "sheet": sheet_brief(s), "msg": f"{label}: {count} student(s) saved on the PC as a draft."}
        if not d.get("send"):
            return res
        sc = A.sheet_scores(sid)
        if not sc:
            return dict(res, ok=False, msg=f"{label}: no students, so it was not sent.")
        if not A.has_signature(u["id"]):
            return dict(res, ok=False, kept=True, msg=f"{label} is saved on the PC but NOT sent: sign first (My account,"
                        " My signature, on the phone or the PC), then press Send again.")
        miss = A.missing_parts(s, sc)
        if miss:
            return dict(res, ok=False, kept=True, msg=f"{label} is saved on the PC but NOT sent: {len(miss)} student(s)"
                        " have empty boxes (" + "; ".join(f"{m} ({', '.join(c)})" for m, c in miss[:6]) + ").")
        replaced = A.send_sheet(s)
        A.log("send to HOD (phone)", sid, f"replaced {len(replaced)} earlier result(s)" if replaced else "")
        A.notify_event("sent", sheet=A.get_sheet(sid))
        s = A.get_sheet(sid)
        word = "made final" if getattr(A, "PERSONAL", False) else "sent to the HOD"
        return {"ok": True, "sheet": sheet_brief(s), "msg": f"✔ {label} {word}." +
                (" It replaced the earlier one." if replaced else "")}

    # ------------------------------------------------------------ the full app on the phone ---
    # ------------------------------------------------------------ my account from the phone ---
    def account_info(u):
        import aiq
        import security
        p = os.path.join(A.SIG_DIR, f"{u['id']}.png")
        sig = ""
        if A.has_signature(u["id"]) and os.path.exists(p):
            with open(p, "rb") as fh:
                sig = "data:image/png;base64," + base64.b64encode(fh.read()).decode()
        k = A.ai_own_of(u) if hasattr(A, "ai_own_of") else None
        keys = u.keys()
        return {"name": u["full_name"], "username": u["username"], "role": u["role"],
                "role_name": A.ROLES.get(u["role"], u["role"]), "signature": sig,
                "sec_q": u["sec_q"] if "sec_q" in keys else "", "has_sec": bool("sec_a" in keys and u["sec_a"]),
                "questions": security.QUESTIONS, "whatsapp": u["whatsapp"] if "whatsapp" in keys else "",
                "email": u["email"] if "email" in keys else "", "email_ok": bool("email_ok" in keys and u["email_ok"]),
                "ai": {"has": bool(k), "provider": (k[0] if k else (u["ai_provider"] if "ai_provider" in keys else "")) or "gemini",
                       "masked": (k[1][:4] + "…" + k[1][-4:]) if k and len(k[1]) > 10 else "",
                       "ok_at": u["ai_ok_at"] if "ai_ok_at" in keys else "", "error": u["ai_error"] if "ai_error" in keys else "",
                       "providers": aiq.PROVIDERS},
                "personal": bool(getattr(A, "PERSONAL", False))}

    def account_do(u, d):
        """The same settings as My account on the PC: password, security question, name, signature, WhatsApp
        number, own AI key. Each change needs nothing more than on the PC (password and question: the current
        password)."""
        from werkzeug.security import check_password_hash, generate_password_hash
        act = d.get("act")
        u = db().execute("SELECT * FROM users WHERE id=?", (u["id"],)).fetchone()
        if act == "password":
            old, new = d.get("old") or "", d.get("new") or ""
            if not check_password_hash(u["password_hash"], old):
                return {"ok": False, "msg": "Password not changed: your current password is wrong."}
            if len(new) < 4:
                return {"ok": False, "msg": "Password not changed: the new password must be at least 4 characters."}
            db().execute("UPDATE users SET password_hash=?, must_change=0 WHERE id=?", (generate_password_hash(new), u["id"]))
            A.log("change password", None, "phone app")
            return {"ok": True, "msg": "🔑 Your password is changed (here and on the PC)."}
        if act == "security":
            q, a = " ".join((d.get("q") or "").split())[:160], (d.get("a") or "").strip()
            if not check_password_hash(u["password_hash"], d.get("old") or ""):
                return {"ok": False, "msg": "Security question not saved: your current password is wrong."}
            if len(q) < 5:
                return {"ok": False, "msg": "Choose a security question."}
            if not a and (not u["sec_a"] or q != (u["sec_q"] or "")):
                return {"ok": False, "msg": "Type the answer to your security question."}
            if a:
                A.set_security_question(u["id"], q, a)
            else:
                db().execute("UPDATE users SET sec_q=? WHERE id=?", (q, u["id"]))
            A.log("security question", None, "phone app")
            return {"ok": True, "msg": "🛡 Security question saved. If you forget your password, use Forgot password."}
        if act == "profile":
            name = " ".join((d.get("name") or "").split())[:120]
            if not name:
                return {"ok": False, "msg": "Type your name."}
            db().execute("UPDATE users SET full_name=? WHERE id=?", (name, u["id"]))
            if hasattr(A, "relink"):
                A.relink()
            A.log("name changed", None, "phone app")
            return {"ok": True, "msg": "Name saved."}
        if act == "whatsapp":
            db().execute("UPDATE users SET whatsapp=? WHERE id=?", ((d.get("whatsapp") or "").strip()[:30], u["id"]))
            return {"ok": True, "msg": "✔ Your WhatsApp number is saved."}
        if act == "signature":
            from werkzeug.datastructures import FileStorage
            drawn = d.get("png") or ""
            if not drawn.startswith("data:image/"):
                return {"ok": False, "msg": "Sign in the box first."}
            p = os.path.join(A.SIG_DIR, f"{u['id']}.png")
            tmp = os.path.join(A.SIG_DIR, f"{u['id']}.new.png")      # the old signature stays until the new one is good
            os.makedirs(A.SIG_DIR, exist_ok=True)
            raw = base64.b64decode(drawn.split(",", 1)[1])
            try:
                A.save_image(FileStorage(stream=__import__("io").BytesIO(raw), filename="signed.png"), tmp,
                             max_w=600 if d.get("drawn") else 2400, trim=bool(d.get("drawn")))
                if not A.clean_signature(tmp):
                    os.remove(tmp)
                    return {"ok": False, "msg": "No signature could be seen. Sign again (or a dark pen on white paper)."}
                os.replace(tmp, p)
            except ValueError as exc:
                if os.path.exists(tmp):
                    os.remove(tmp)
                return {"ok": False, "msg": str(exc)}
            A.signature_everywhere(u["id"])
            A.log("upload signature", None, "phone app")
            return {"ok": True, "msg": "✍ Signature saved: it is on all your results now, also those already sent."}
        if act in ("deptkey", "deptshare"):                     # the department's AI key: the Admin only
            import aiq
            if u["role"] != "admin":
                return {"ok": False, "msg": "Only the person who looks after the app sets the department key."}
            if act == "deptshare":
                aiq.gput("ai_share_phones", "1" if d.get("on") else "0")
                A.log("AI key on phones", None, "on" if d.get("on") else "off")
                return {"ok": True, "msg": "Phones use the department key without the PC." if d.get("on")
                        else "Phones use the department key only through the PC."}
            p = d.get("provider") if d.get("provider") in aiq.PROVIDERS else "gemini"
            k = " ".join((d.get("key") or "").split())
            if d.get("remove"):
                aiq.gput(f"ai_key_{p}", "")
                A.log("department AI key", None, f"{aiq.PROVIDERS[p]} removed (phone)")
                return {"ok": True, "msg": f"The department's {aiq.PROVIDERS[p]} key was removed."}
            if not k:
                return {"ok": False, "msg": "Paste the key first."}
            aiq.gput(f"ai_key_{p}", k)
            aiq.gput("ai_provider", p)
            if d.get("model"):
                aiq.gput(f"ai_model_{p}", str(d["model"]).strip()[:80])
            try:
                ms = aiq.list_models(p, timeout=20)
                if ms and aiq.model_of(p) not in ms:
                    aiq.gput(f"ai_model_{p}", ms[0])
                ok, why = True, ""
            except Exception as e:                           # noqa: BLE001
                ok, why = False, str(e)[:200]
            A.log("department AI key", None, f"{aiq.PROVIDERS[p]}: {'works' if ok else 'not working'} (phone)")
            return ({"ok": True, "msg": f"✔ The department's {aiq.PROVIDERS[p]} key works (model {aiq.model_of(p)}). Everyone without an own key uses it."}
                    if ok else {"ok": False, "msg": f"The department key was saved but did not work yet: {why}"})
        if act == "aikey":
            model, why = A.ai_save_own(u, d.get("provider") or "gemini", " ".join((d.get("key") or "").split()))
            if model == "":
                return {"ok": True, "msg": "Your own AI key was removed."}
            if model:
                return {"ok": True, "msg": f"✔ Your AI key works (model {model}). The AI now uses your own key first."}
            return {"ok": False, "msg": f"Your key was saved but did not work yet: {why}"}
        return {"ok": False, "msg": "Unknown setting."}

    @app.route("/api/m/account", methods=["GET", "POST"])
    def m_account():
        u = A.current_user()
        if request.method == "POST":
            res = account_do(u, request.get_json(silent=True) or {})
            db().commit()
            u = A.current_user() if not res.get("ok") else db().execute("SELECT * FROM users WHERE id=?", (u["id"],)).fetchone()
            res["account"] = account_info(u)
            res["user"] = user_info(u)
            return jsonify(res)
        return jsonify(ok=True, account=account_info(u))

    # ------------------------------------------------------------ 🔁 the department to the phone (as the PC) and back ---
    @app.route("/api/m/handover/zip")
    def m_handover_zip():
        """The whole department (every database and file) for the phone that will work as the PC. Admin only."""
        import handover
        u = A.current_user()
        if u["role"] != "admin":
            return jsonify(ok=False, error="Only the person who looks after the app can take the department to a phone."), 403
        out = os.path.join(str(A.ROOT_DIR), "handover", "out.zip")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        handover.make_zip(str(A.ROOT_DIR), out)
        A.log("handover to a phone", None, f"{os.path.getsize(out) // 1024} KB")
        db().commit()
        return send_file(out, as_attachment=True, download_name="TOPS_department_handover.zip", mimetype="application/zip")

    @app.before_request
    def _big_handover():                                     # a whole department can be bigger than other uploads
        if request.path == "/api/m/handover/restore":
            request.max_content_length = 2 * 1024 * 1024 * 1024

    @app.route("/api/m/handover/restore", methods=["POST"])
    def m_handover_restore():
        """The department comes back from the phone: every database and file is put in place (what was here is kept
        first in auto_backups). Admin only."""
        import handover
        u = A.current_user()
        if u["role"] != "admin":
            return jsonify(ok=False, error="Only the person who looks after the app can bring the department back."), 403
        inc = os.path.join(str(A.ROOT_DIR), "handover", "in.zip")
        os.makedirs(os.path.dirname(inc), exist_ok=True)
        with open(inc, "wb") as fh:
            fh.write(request.get_data())
        why = handover.restore_zip(str(A.ROOT_DIR), inc)
        os.remove(inc)
        if why:
            return jsonify(ok=False, error=why), 400
        A.log("handover back from a phone", None, "")
        return jsonify(ok=True, msg="✔ The department is back on this PC, with all the work done on the phone.")

    @app.route("/api/m/curriculum")
    def m_curriculum():
        """3.0 Dec: the week by week topics of every course in the curriculum, kept on the phone for offline use."""
        out = {}
        try:
            codes = [norm_code(r[0]) for r in db().execute("SELECT DISTINCT code FROM curriculum ORDER BY code")]
        except Exception:                                    # noqa: BLE001
            codes = []
        for code in codes[:200]:
            try:
                rows = A.course_plan(code) or []
            except Exception:                                # noqa: BLE001
                rows = []
            out[code] = [{"k": r.get("kind") or "Theory", "w": str(r.get("week") or ""), "go": r.get("go") or "",
                          "t": r.get("go_title") or "", "o": [str(x) for x in (r.get("outcomes") or [])][:20],
                          "a": (r.get("activities") or "")[:600], "r": (r.get("resources") or "")[:300]} for r in rows]
        return jsonify(ok=True, plans=out, at=now())

    @app.route("/api/m/web", methods=["POST"])
    def m_web():
        """The phone app opens the full app of the PC (everything the PC can do) already signed in: a code that
        works once, within a minute."""
        import time
        u = A.current_user()
        code = secrets.token_urlsafe(24)
        c = tokens()
        c.execute("DELETE FROM m_webcodes WHERE until<?", (time.time(),))
        c.execute("INSERT INTO m_webcodes(code_hash, dept, username, until) VALUES(?,?,?,?)",
                  (_h(code), depts.current(), u["username"], time.time() + 60))
        c.commit()
        c.close()
        return jsonify(ok=True, path=f"/m/open?c={code}&to={request.args.get('to') or ''}")

    @app.route("/m/open")
    def m_open():
        import time
        code = request.args.get("c") or ""
        c = tokens()
        r = c.execute("SELECT dept, username, until FROM m_webcodes WHERE code_hash=?", (_h(code),)).fetchone()
        c.execute("DELETE FROM m_webcodes WHERE code_hash=?", (_h(code),))
        c.commit()
        c.close()
        if not r or r[2] < time.time():
            flash("Open the full app again from the phone app (the link works once, within a minute).", "warn")
            return redirect(url_for("login"))
        g.dept_force = r[0]
        u = db().execute("SELECT * FROM users WHERE username=? AND COALESCE(status,'active')='active'", (r[1],)).fetchone()
        if not u:
            return redirect(url_for("login"))
        to = request.args.get("to") or ""
        return A.staff_sign_in(u, to if to.startswith("/") and not to.startswith("//") else "/", how="phone app: full app")

    @app.context_processor
    def _in_apk():
        ua = request.headers.get("User-Agent") or ""
        return {"in_apk": "TOPSApp" in ua and "TOPSApp/3." not in ua}   # the old offline app only (3.x is online)

    # ------------------------------------------------------------ AI through the PC ---
    @app.route("/api/m/ai", methods=["POST"])
    def m_ai():
        import aiq
        d = request.get_json(silent=True) or {}
        try:
            A.ai_check_allowed()
            text, p = aiq.ask(str(d.get("prompt") or "")[:60000], json_out=bool(d.get("json")))
        except aiq.AIError as exc:
            return jsonify(ok=False, error=str(exc))
        A.ai_log(d.get("course") or "", "phone " + (d.get("kind") or ""), True, 1)
        return jsonify(ok=True, text=text, provider=p)

    # ------------------------------------------------------------ the app itself (/m) ---
    @app.route("/m")
    def m_app_slash():
        return redirect("/m/")

    @app.route("/m/")
    def m_app():
        resp = make_response(send_from_directory(MDIR, "index.html"))
        resp.headers["Cache-Control"] = "no-cache"
        return resp

    @app.route("/m/<path:name>")
    def m_file(name):
        if not re.fullmatch(r"(ocr/)?[\w.-]+", name):
            abort(404)
        resp = make_response(send_from_directory(MDIR, name))
        if name in ("sw.js", "index.html", "manifest.webmanifest", "m.js", "m.css"):
            resp.headers["Cache-Control"] = "no-cache"
        if name == "sw.js":
            resp.headers["Service-Worker-Allowed"] = "/m/"
        return resp

    # ------------------------------------------------------------ on the PC: my phone ---
    @app.route("/phone", methods=["GET", "POST"])
    @A.login_required
    def phone_page():
        u = A.current_user()
        c = tokens()
        if request.method == "POST":
            f = request.form
            if f.get("act") == "out" and f.get("t"):
                c.execute("DELETE FROM m_tokens WHERE token_hash=? AND username=?", (f["t"], u["username"]))
                c.commit()
                flash("That phone is signed out.", "ok")
            elif f.get("act") == "del" and (f.get("id") or "").isdigit():
                db().execute("DELETE FROM m_drafts WHERE id=? AND user_id=?", (int(f["id"]), u["id"]))
                db().commit()
                flash("Draft removed.", "ok")
            c.close()
            return redirect(url_for("phone_page"))
        devs = [dict(zip(("t", "device", "created_at", "last_at"), r)) for r in c.execute(
            "SELECT token_hash, device, created_at, last_at FROM m_tokens WHERE username=? AND dept=? ORDER BY last_at DESC",
            (u["username"], depts.current()))]
        c.close()
        drafts = [dict(r) for r in db().execute("SELECT * FROM m_drafts WHERE user_id=? ORDER BY id DESC", (u["id"],))]
        addrs = []
        try:
            import netserve
            for label, url, note in netserve.addresses(A.PORT):
                addrs.append({"label": label, "url": url + "/m", "note": note, "qr": netserve.qr_svg(url + "/m")})
        except Exception:                                    # noqa: BLE001
            addrs.append({"label": "This address", "url": request.host_url.rstrip("/") + "/m", "note": "", "qr": ""})
        secure = ""
        try:
            info = app.jinja_env.globals.get("pk_info")
            secure = (info() or {}).get("local") if info else ""
        except Exception:                                    # noqa: BLE001
            secure = ""
        return render_template("phone.html", devs=devs, drafts=drafts, addrs=addrs, kinds=KIND_NAMES,
                               secure=(secure + "/m") if secure else "")

    @app.route("/phone/draft/<int:did>.<fmt>")
    @A.login_required
    def phone_draft(did, fmt):
        """A draft from the phone as PDF, Word or Excel (three exports rule)."""
        u = A.current_user()
        r = db().execute("SELECT * FROM m_drafts WHERE id=? AND user_id=?", (did, u["id"])).fetchone()
        if not r or fmt not in ("pdf", "docx", "xlsx"):
            abort(404)
        lines = [ln for ln in (r["text"] or "").splitlines()]
        heads = [A.setting("institution").upper(), (r["course"] + " " if r["course"] else "") + r["title"]]
        name = re.sub(r"[^\w]+", "_", f"{r['course']}_{r['title']}").strip("_")[:60] or "draft"
        if fmt == "xlsx":
            from openpyxl import Workbook
            from openpyxl.styles import Alignment, Font
            import io
            wb = Workbook()
            ws = wb.active
            ws.title = "Draft"
            for i, h in enumerate(heads, 1):
                ws.cell(i, 1, h).font = Font(bold=True)
            for i, ln in enumerate(lines, len(heads) + 2):
                ws.cell(i, 1, ln).alignment = Alignment(wrap_text=True)
            ws.column_dimensions["A"].width = 110
            buf = io.BytesIO()
            wb.save(buf)
            buf.seek(0)
        else:
            buf = draft_doc(fmt, heads, lines)
        return send_file(buf, as_attachment=True, download_name=f"{name}.{fmt}", mimetype=A.MIME[fmt])

    def draft_doc(fmt, heads, lines):
        import io
        if fmt == "docx":
            import docx
            from docx.shared import Pt
            d = docx.Document()
            for i, h in enumerate(heads):
                p = d.add_paragraph()
                r = p.add_run(h)
                r.bold, r.font.size = True, Pt(13 if i == 0 else 12)
            for ln in lines:
                d.add_paragraph(ln.replace("**", ""))
            buf = io.BytesIO()
            d.save(buf)
            buf.seek(0)
            return buf
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.units import cm
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
        from xml.sax.saxutils import escape
        buf = io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=1.8 * cm,
                                bottomMargin=1.8 * cm)
        H = ParagraphStyle("h", fontName="Times-Bold", fontSize=13, leading=16)
        N = ParagraphStyle("n", fontName="Times-Roman", fontSize=11.5, leading=15)
        story = [Paragraph(escape(h), H) for h in heads] + [Spacer(1, 8)]
        for ln in lines:
            story.append(Paragraph(escape(ln.replace("**", "")) or "&nbsp;", N))
        doc.build(story)
        buf.seek(0)
        return buf

    app.add_template_global(lambda: datetime.now().strftime("%Y"), "this_year")
