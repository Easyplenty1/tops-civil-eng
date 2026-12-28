"""📍 Live attendance and ✍ live test in class (v3.3) — on the students' phones over the department Wi-Fi.

Attendance: the lecturer starts it for a course; a 4-digit code (and QR) changes every 30 seconds; students type
it (or scan) on their phones; the lecturer sees the list fill in, can tick a student by hand, then closes it.
The record (dates, present, %) is kept and can be exported / printed when it is needed — it does not go into
the result sheet.

Test: objective (marked by the app), fill in the gap (marked by the app; several answers allowed: "gradient /
slope") and write-the-answer (marked by the lecturer). Each student gets the questions (and options) in his own
order, one attempt, a timer, answers saved as he goes, submitted by itself when time is up. The lecturer
watches it live, marks written answers and, if he wants, puts the scores (scaled) into the TEST column of his
result sheet. Students see their score straight away (instant) or when the lecturer releases it.
"""
import base64
import hashlib
import hmac
import io
import json
import os
import random
import re
import secrets
import time
from datetime import datetime, timedelta

SCHEMA = """
CREATE TABLE IF NOT EXISTS att_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, owner_id INTEGER NOT NULL, session TEXT NOT NULL, semester TEXT NOT NULL,
    code TEXT NOT NULL, title TEXT NOT NULL DEFAULT '', level TEXT NOT NULL DEFAULT '', programme TEXT NOT NULL DEFAULT '',
    secret TEXT NOT NULL, started_at TEXT NOT NULL, closed_at TEXT
);
CREATE TABLE IF NOT EXISTS att_marks (
    sess_id INTEGER NOT NULL, matric TEXT NOT NULL, name TEXT NOT NULL DEFAULT '', at TEXT NOT NULL,
    how TEXT NOT NULL DEFAULT 'code', PRIMARY KEY(sess_id, matric)
);
CREATE TABLE IF NOT EXISTS live_tests (
    id INTEGER PRIMARY KEY AUTOINCREMENT, owner_id INTEGER NOT NULL, session TEXT NOT NULL, semester TEXT NOT NULL,
    code TEXT NOT NULL, title TEXT NOT NULL DEFAULT '', level TEXT NOT NULL DEFAULT '', programme TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL DEFAULT 'Test 1', minutes INTEGER NOT NULL DEFAULT 20, out_of REAL NOT NULL DEFAULT 20,
    show_mode TEXT NOT NULL DEFAULT 'release', corrections INTEGER NOT NULL DEFAULT 0,
    questions TEXT NOT NULL DEFAULT '[]', status TEXT NOT NULL DEFAULT 'DRAFT', join_code TEXT NOT NULL DEFAULT '',
    started_at TEXT, closed_at TEXT, released INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS live_attempts (
    test_id INTEGER NOT NULL, matric TEXT NOT NULL, name TEXT NOT NULL DEFAULT '', started_at TEXT NOT NULL,
    deadline REAL NOT NULL, submitted_at TEXT, answers TEXT NOT NULL DEFAULT '{}', qorder TEXT NOT NULL DEFAULT '[]',
    oorder TEXT NOT NULL DEFAULT '{}', auto REAL NOT NULL DEFAULT 0, manual TEXT NOT NULL DEFAULT '{}',
    leaves INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(test_id, matric)
);
"""
WINDOW = 30            # seconds a code lives
KINDS = {"obj": "Objective", "gap": "Fill in the gap", "write": "Write the answer"}
MAX_WARN = 3           # warnings 1 and 2, the 3rd submits the test
EVENTS = {"hidden": "left the test page (switched tab / app or minimized)", "blur": "left the test window",
          "noface": "no face seen on the camera", "multiface": "more than one face on the camera",
          "camera": "the camera was switched off or blocked"}
EVENT_MSG = {"hidden": "You left the test page (switched tab / app or minimized).",
             "blur": "You left the test window.", "noface": "No face was seen on the camera.",
             "multiface": "More than one face was seen on the camera.",
             "camera": "The camera was switched off or blocked."}
RULES_ATT = """Mark only yourself — never mark for another student.
Type the code that is on the board now; it changes every 30 seconds.
You must be in the class: marking from outside the class is cheating.
Any student caught marking for another student loses the attendance and is reported to the HOD."""
RULES_TEST = """Write the test alone — no talking, no notes, no help from anybody.
Your answers are saved as you go and the test is submitted by itself when the time is up.
You have one attempt only."""
RULES_STRICT = """Stay on the test page. Do not switch to another tab or app and do not minimize the browser.
Leaving the page: 1st time a warning, 2nd time a final warning, 3rd time the test is submitted automatically."""
RULES_FACE = """Keep your face in front of the camera all the time. Nobody else may appear on the camera.
No face, or more than one face, counts as a warning (the 3rd warning submits the test). A photo is kept for your lecturer."""


def code_at(secret, t=None):
    w = int((t if t is not None else time.time()) // WINDOW)
    h = hmac.new(secret.encode(), str(w).encode(), hashlib.sha256).hexdigest()
    return f"{int(h[:10], 16) % 10000:04d}"


def norm_ans(s):
    return " ".join(re.sub(r"[^\w\s.\-/]", " ", str(s or "").lower()).split()).strip(" .")


def gap_ok(given, accepted):
    g = norm_ans(given)
    return bool(g) and any(g == norm_ans(a) for a in re.split(r"\s*(?:/|;|\|)\s*", accepted or "") if a.strip())


def clean_questions(raw):
    out = []
    for q in raw if isinstance(raw, list) else []:
        t = q.get("t") if q.get("t") in KINDS else "obj"
        text = " ".join(str(q.get("q") or "").split())
        if not text:
            continue
        try:
            marks = max(0.5, min(100.0, float(q.get("marks") or 1)))
        except (TypeError, ValueError):
            marks = 1.0
        item = {"t": t, "q": text, "marks": marks}
        if t == "obj":
            opts = [" ".join(str(o or "").split()) for o in (q.get("opts") or [])][:6]
            opts = [o for o in opts if o]
            try:
                ans = int(q.get("ans"))
            except (TypeError, ValueError):
                ans = None
            item.update(opts=opts, ans=ans if ans is not None and 0 <= ans < len(opts) else None)
        elif t == "gap":
            item["ans"] = " ".join(str(q.get("ans") or "").split())
        else:
            item["ans"] = " ".join(str(q.get("ans") or "").split())       # a marking note for the lecturer
        out.append(item)
    return out


def problems(qs):
    p = []
    for i, q in enumerate(qs, 1):
        if q["t"] == "obj" and (len(q.get("opts") or []) < 2 or q.get("ans") is None):
            p.append(f"Question {i}: give at least 2 options and tick the correct one.")
        if q["t"] == "gap" and not q.get("ans"):
            p.append(f"Question {i}: type the correct answer for the gap.")
    if not qs:
        p.append("Add at least one question.")
    return p


def register(A):
    from flask import abort, flash, redirect, render_template, request, send_file, session, url_for

    app, db, now, log = A.app, A.db, A.now, A.log
    con = A.connect()
    con.executescript(SCHEMA)
    con.executescript("""CREATE TABLE IF NOT EXISTS live_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT, test_id INTEGER NOT NULL, matric TEXT NOT NULL, at TEXT NOT NULL,
        kind TEXT NOT NULL, snap TEXT NOT NULL DEFAULT '');
    CREATE TABLE IF NOT EXISTS class_people (                 -- v4.6: students added to one course's list
        session TEXT NOT NULL, semester TEXT NOT NULL, code TEXT NOT NULL, level TEXT NOT NULL,
        matric TEXT NOT NULL, name TEXT NOT NULL DEFAULT '', how TEXT NOT NULL DEFAULT 'added',
        added_by TEXT NOT NULL DEFAULT '', added_at TEXT NOT NULL, PRIMARY KEY(session, semester, code, level, matric));
    CREATE TABLE IF NOT EXISTS live_refused (                 -- v4.6: a student not on the list tried to join
        kind TEXT NOT NULL, ref INTEGER NOT NULL, matric TEXT NOT NULL, name TEXT NOT NULL DEFAULT '',
        at TEXT NOT NULL, PRIMARY KEY(kind, ref, matric));""")
    for t, col, ddl in (("live_tests", "strict", "INTEGER NOT NULL DEFAULT 1"), ("live_tests", "face", "INTEGER NOT NULL DEFAULT 0"),
                        ("live_attempts", "warns", "INTEGER NOT NULL DEFAULT 0"),
                        ("live_tests", "who", "TEXT NOT NULL DEFAULT 'anyone'"),       # v4.6: list | anyone
                        ("att_sessions", "who", "TEXT NOT NULL DEFAULT 'anyone'"),
                        ("live_attempts", "reason", "TEXT NOT NULL DEFAULT ''")):
        if col not in [r[1] for r in con.execute(f"PRAGMA table_info({t})")]:
            con.execute(f"ALTER TABLE {t} ADD COLUMN {col} {ddl}")
    con.commit()
    con.close()
    snapdir = A.DeptPath("live_snaps")

    # ------------------------------------------------------------ helpers ---
    def me():
        return A.current_user()

    def mine(row):
        u = me()
        if not row or not u or (row["owner_id"] != u["id"] and u["role"] != "admin"):
            abort(404)
        return row

    def roster(ses, level, programme):
        """The class list from the Student Register (same rule as 'Type the scores')."""
        if level not in A.LEVELS:
            return []
        n = A.LEVELS.index(level) % 2 + 1
        try:
            y = int(str(ses)[:4]) - (n - 1)
        except ValueError:
            return []
        rows = db().execute("SELECT matric, name, mode FROM register WHERE entry_session=? AND programme=?"
                            " ORDER BY matric", (f"{y}/{y + 1}", level.split()[0])).fetchall()
        mode = (programme or "").lower()
        return [{"matric": r["matric"].upper(), "name": r["name"]} for r in rows
                if not (mode and r["mode"] and r["mode"].lower() != mode)]

    def my_courses():
        u = me()
        out, seen = [], set()
        try:
            for a in A.alloc_my_courses(u):
                from allocation import class_to_level
                lv = class_to_level(a["cls"])
                k = (a["session"], a["semester"], a["code"], a["cls"])
                if k in seen:
                    continue
                seen.add(k)
                out.append({"session": a["session"], "semester": a["semester"], "code": a["code"],
                            "title": a["title"], "level": lv, "cls": a["cls"]})
        except Exception:                                   # noqa: BLE001 - no allocation yet
            pass
        return out

    A.live_roster, A.live_my_courses = roster, my_courses

    # ------------------------------------------- v4.6: the list of ONE course (the lecturer's allocation) ---
    def ncode(c):
        return "".join((c or "").upper().split())

    def is_service(ses, sem, code, level):
        """A course we teach to another department (its class is not Civil): the class list is uploaded."""
        from allocation import class_to_level
        try:
            rows = db().execute("SELECT cls FROM allocations WHERE session=? AND semester=?"
                                " AND REPLACE(UPPER(code),' ','') LIKE ?", (ses, sem, f"%{ncode(code)}%")).fetchall()
        except Exception:                                   # noqa: BLE001 - no allocation table yet
            return False
        mine_ = [r["cls"] for r in rows if class_to_level(r["cls"]) == level] or [r["cls"] for r in rows]
        def other_dept(cls):                                # 'ND 1 Mechanical Engineering' -> True; 'HND 2 Civil', 'HND II' -> False
            rest = re.sub(r"^\s*H?ND\s*(\d|I{1,3})\b", "", (cls or "").upper())
            rest = re.sub(r"\b(FULL|PART)\s*TIME\b|\bFT\b|\bPT\b|[^A-Z ]", " ", rest).strip()
            return bool(rest) and "CIVIL" not in rest
        return bool(mine_) and all(other_dept(c) for c in mine_)

    def carry_overs(ses, code):
        """Students whose last result of this course (a session before) is F or ABS: they rerun it."""
        last = {}
        for r in db().execute("SELECT sc.matric, sc.name, sc.grade, sc.total FROM scores sc JOIN sheets s"
                              " ON s.id=sc.sheet_id WHERE s.status='APPROVED' AND s.session<?"
                              " AND REPLACE(UPPER(s.course_code),' ','')=? ORDER BY s.session, s.semester DESC",
                              (ses, ncode(code))):
            last[r["matric"].upper()] = r
        return {m: r["name"] for m, r in last.items() if r["grade"] == "F" or r["total"] is None}

    def course_roster(ses, sem, code, level, programme=""):
        """[{matric, name, kind}] — kind: class | rerun | service | added | admitted."""
        out = {}
        service = is_service(ses, sem, code, level)
        if not service:
            for r in roster(ses, level, programme):
                out[r["matric"]] = {"matric": r["matric"], "name": r["name"], "kind": "class"}
            for m, nm in carry_overs(ses, code).items():
                out.setdefault(m, {"matric": m, "name": nm, "kind": "rerun"})
        for r in db().execute("SELECT * FROM class_people WHERE session=? AND semester=? AND code=? AND level=?",
                              (ses, sem, ncode(code), level)):
            out.setdefault(r["matric"].upper(), {"matric": r["matric"].upper(), "name": r["name"], "kind": r["how"]})
        from grading import rerun_set, is_matric
        rr = rerun_set(out.keys(), ses, level)
        for m, v in out.items():
            if v["kind"] == "class" and m in rr:
                v["kind"] = "rerun"
            v["form"] = not is_matric(m)
        return sorted(out.values(), key=lambda x: ({"class": 0, "rerun": 1}.get(x["kind"], 2), x["matric"]))

    def roster_of(row):
        return course_roster(row["session"], row["semester"], row["code"], row["level"], row["programme"])

    def allowed(row, matric):
        if (row["who"] if "who" in row.keys() else "anyone") == "anyone":
            return True
        return matric.upper() in {r["matric"] for r in roster_of(row)}

    def refuse(kind, row, s):
        db().execute("INSERT OR IGNORE INTO live_refused(kind, ref, matric, name, at) VALUES(?,?,?,?,?)",
                     (kind, row["id"], s["matric"].upper(), s.get("reg_name") or s["name"], now()))
        db().commit()
        return (f"This is for {row['code']} · {row['level']}. You are not on its class list — see your lecturer"
                " (he can admit you).")

    def refused(kind, ref):
        return [dict(r) for r in db().execute("SELECT * FROM live_refused WHERE kind=? AND ref=? ORDER BY at",
                                              (kind, ref))]

    def admit(row, matric, name, who):
        db().execute("INSERT OR IGNORE INTO class_people(session, semester, code, level, matric, name, how, added_by,"
                     " added_at) VALUES(?,?,?,?,?,?, 'admitted', ?,?)",
                     (row["session"], row["semester"], ncode(row["code"]), row["level"], matric.upper(), name, who, now()))

    def my_course_of(c):
        """The allocated course the lecturer chose (v4.6: lectures and tests only for an allocated course)."""
        for x in my_courses():
            if (x["session"], x["semester"], ncode(x["code"]), x["level"]) == (c["session"], c["semester"],
                                                                             ncode(c["code"]), c["level"]):
                return x
        return None

    A.course_roster, A.course_is_service, A.course_admit = course_roster, is_service, admit

    def course_from_form(f):
        pick = f.get("pick") or ""
        if pick:
            try:
                c = json.loads(pick)
                return {k: str(c.get(k) or "") for k in ("session", "semester", "code", "title", "level")} | {
                    "programme": f.get("programme") or ""}
            except ValueError:
                pass
        return {"session": (f.get("session") or A.setting("session") or "").strip(),
                "semester": f.get("semester") or "First", "code": " ".join((f.get("code") or "").upper().split()),
                "title": (f.get("title") or "").strip(), "level": f.get("level") or "",
                "programme": f.get("programme") or ""}

    A.live_course_from_form = course_from_form

    def stu():
        return A.current_student() if hasattr(A, "current_student") else None

    # ------------------------------------------------------------ the hub ---
    @app.route("/live")
    @A.login_required
    def live_hub():
        u = me()
        atts = [dict(r) for r in db().execute(
            "SELECT a.*, (SELECT COUNT(*) FROM att_marks m WHERE m.sess_id=a.id) AS n FROM att_sessions a"
            " WHERE a.owner_id=? ORDER BY a.id DESC LIMIT 60", (u["id"],))]
        courses = {}
        for a in atts:
            courses.setdefault((a["session"], a["semester"], a["code"], a["level"], a["programme"]), []).append(a)
        tests = [dict(r) for r in db().execute(
            "SELECT t.*, (SELECT COUNT(*) FROM live_attempts x WHERE x.test_id=t.id) AS n FROM live_tests t"
            " WHERE t.owner_id=? ORDER BY t.id DESC", (u["id"],))]
        for t in tests:
            t["nq"] = len(json.loads(t["questions"] or "[]"))
        import tlsserve
        mats = A.my_mats() if A.feature_on("materials") and hasattr(A, "my_mats") else []
        return render_template("live_hub.html", atts=atts, courses=courses, tests=tests, my=my_courses(), mats=mats,
                               levels=A.LEVELS, ses_now=A.setting("session") or "", rules_att=rules("att"),
                               rules_test=rules("test"), tls=tlsserve.STATE,
                               secure_link=secure_url("/login") if tlsserve.STATE["running"] else "")

    # --------------------------------------------------------- attendance ---
    @app.route("/live/att/start", methods=["POST"])
    @A.login_required
    def live_att_start():
        c = course_from_form(request.form)
        if not my_course_of(c):
            flash("Choose one of YOUR allocated courses — a lecture belongs to the class of that course only. "
                  "No course? Ask the HOD to allocate it to you (Course Allocation).", "error")
            return redirect(url_for("live_hub"))
        who = "anyone" if request.form.get("who") == "anyone" else "list"
        aid = db().execute("INSERT INTO att_sessions(owner_id, session, semester, code, title, level, programme, secret,"
                           " started_at, who) VALUES(?,?,?,?,?,?,?,?,?,?)",
                           (me()["id"], c["session"], c["semester"], c["code"], c["title"], c["level"], c["programme"],
                            secrets.token_hex(16), now(), who)).lastrowid
        log("attendance started", detail=f"{c['code']} {c['level']}")
        db().commit()
        return redirect(url_for("live_att", aid=aid))

    def att_row(aid):
        return mine(db().execute("SELECT * FROM att_sessions WHERE id=?", (aid,)).fetchone())

    @app.route("/live/att/<int:aid>")
    @A.login_required
    def live_att(aid):
        a = att_row(aid)
        return render_template("live_att.html", a=a)

    @app.route("/live/att/<int:aid>/state")
    @A.login_required
    def live_att_state(aid):
        a = att_row(aid)
        marks = {r["matric"]: dict(r) for r in db().execute("SELECT * FROM att_marks WHERE sess_id=?", (aid,))}
        ros = roster_of(a)
        names = {r["matric"]: r["name"] for r in ros}
        kinds = {r["matric"]: r["kind"] for r in ros}
        rows = [{"matric": m, "name": names.get(m, ""), "at": marks[m]["at"][11:16] if m in marks else "",
                 "how": marks[m]["how"] if m in marks else "", "kind": kinds.get(m, "")} for m in names]
        rows += [{"matric": m, "name": v["name"], "at": v["at"][11:16], "how": v["how"], "extra": 1}
                 for m, v in marks.items() if m not in names]
        open_ = not a["closed_at"]
        t = time.time()
        return {"open": open_, "code": code_at(a["secret"]) if open_ else "", "left": WINDOW - int(t % WINDOW),
                "qr": url_for("live_att_qr", aid=aid, w=int(t // WINDOW)) if open_ else "",
                "present": sum(1 for m in marks if m in names), "total": len(ros),
                "absent": sum(1 for m in names if m not in marks), "who": a["who"],
                "refused": [r for r in refused("att", aid) if r["matric"] not in marks],
                "admit": url_for("live_admit", kind="att", ref=aid), "rows": rows}

    @app.route("/live/att/<int:aid>/qr.svg")
    @A.login_required
    def live_att_qr(aid):
        a = att_row(aid)
        import segno
        import tlsserve
        link = (secure_url(url_for("stu_att_link", aid=aid, c=code_at(a["secret"]))) if tlsserve.STATE["running"]
                else request.host_url.rstrip("/") + url_for("stu_att_link", aid=aid, c=code_at(a["secret"])))
        buf = io.BytesIO()
        segno.make(link, error="m").save(buf, kind="svg", scale=6, border=1, dark="#124d29")
        buf.seek(0)
        r = send_file(buf, mimetype="image/svg+xml")
        r.headers["Cache-Control"] = "no-store"
        return r

    @app.route("/live/att/<int:aid>/tick", methods=["POST"])
    @A.login_required
    def live_att_tick(aid):
        a = att_row(aid)
        m = (request.form.get("matric") or "").strip().upper()
        if m:
            if request.form.get("on") == "1":
                name = request.form.get("name") or ""
                db().execute("INSERT OR IGNORE INTO att_marks(sess_id, matric, name, at, how) VALUES(?,?,?,?, 'hand')",
                             (aid, m, name, now()))
            else:
                db().execute("DELETE FROM att_marks WHERE sess_id=? AND matric=?", (aid, m))
            db().commit()
        return {"ok": True}

    @app.route("/live/admit/<kind>/<int:ref>", methods=["POST"])
    @A.login_required
    def live_admit(kind, ref):
        """✓ Admit a student who is not on the list: he is kept on this course's list (and marked present)."""
        row = (att_row(ref) if kind == "att" else test_row(ref))
        m = (request.form.get("matric") or "").strip().upper()
        r = db().execute("SELECT * FROM live_refused WHERE kind=? AND ref=? AND matric=?", (kind, ref, m)).fetchone()
        name = (r["name"] if r else "") or request.form.get("name") or ""
        if m:
            admit(row, m, name, me()["full_name"])
            if kind == "att":
                db().execute("INSERT OR IGNORE INTO att_marks(sess_id, matric, name, at, how) VALUES(?,?,?,?, 'admitted')",
                             (ref, m, name, now()))
            db().execute("DELETE FROM live_refused WHERE kind=? AND ref=? AND matric=?", (kind, ref, m))
            log("student admitted", detail=f"{m} to {row['code']} {row['level']}")
            db().commit()
        if request.headers.get("X-Requested-With") == "fetch":
            return {"ok": True}
        flash(f"{m} admitted and kept on the list of {row['code']} {row['level']}.", "ok")
        return redirect(request.referrer or url_for("live_hub"))

    @app.route("/live/att/<int:aid>/close", methods=["POST"])
    @A.login_required
    def live_att_close(aid):
        a = att_row(aid)
        if not a["closed_at"]:
            db().execute("UPDATE att_sessions SET closed_at=? WHERE id=?", (now(), aid))
            log("attendance closed", detail=f"{a['code']} {a['level']}")
            db().commit()
        flash("Attendance closed and kept in the record.", "ok")
        return redirect(url_for("live_att_record", code=a["code"], session=a["session"], semester=a["semester"],
                                level=a["level"], programme=a["programme"]))

    @app.route("/live/att/<int:aid>/delete", methods=["POST"])
    @A.login_required
    def live_att_delete(aid):
        att_row(aid)
        db().execute("DELETE FROM att_marks WHERE sess_id=?", (aid,))
        db().execute("DELETE FROM att_sessions WHERE id=?", (aid,))
        db().commit()
        flash("That attendance was deleted.", "ok")
        return redirect(url_for("live_hub"))

    def record_of(code, ses, sem, level, programme):
        u = me()
        q = "SELECT * FROM att_sessions WHERE code=? AND session=? AND semester=? AND level=? AND programme=?"
        args = [code, ses, sem, level, programme]
        if u["role"] != "admin":
            q += " AND owner_id=?"
            args.append(u["id"])
        days = [dict(r) for r in db().execute(q + " ORDER BY started_at", args)]
        ros = course_roster(ses, sem, code, level, programme)
        names = {r["matric"]: r["name"] for r in ros}
        marks = {}
        for d in days:
            for r in db().execute("SELECT matric, name FROM att_marks WHERE sess_id=?", (d["id"],)):
                marks.setdefault(r["matric"], set()).add(d["id"])
                names.setdefault(r["matric"], r["name"])
        rows = []
        for m in sorted(names):
            got = marks.get(m, set())
            rows.append({"matric": m, "name": names[m], "days": [d["id"] in got for d in days], "n": len(got),
                         "pct": round(100 * len(got) / len(days)) if days else 0})
        return days, rows

    @app.route("/live/att/record")
    @A.login_required
    def live_att_record():
        a = request.args
        code, ses, sem, level, prog = (a.get("code") or "", a.get("session") or "", a.get("semester") or "",
                                      a.get("level") or "", a.get("programme") or "")
        days, rows = record_of(code, ses, sem, level, prog)
        fmt = a.get("fmt")
        head = f"{code} · {level}{' · ' + prog if prog else ''} · {sem} Semester {ses}"
        if fmt == "xlsx":
            from openpyxl import Workbook
            from openpyxl.styles import Alignment, Font
            wb = Workbook()
            ws = wb.active
            ws.title = "Attendance"
            ws.append([f"ATTENDANCE RECORD — {head}"])
            ws["A1"].font = Font(bold=True, size=12)
            ws.append(["S/N", "Matric No", "Name"] + [d["started_at"][:10] for d in days] + ["Present", "%"])
            for c in ws[2]:
                c.font = Font(bold=True)
                c.alignment = Alignment(horizontal="center", wrap_text=True)
            for i, r in enumerate(rows, 1):
                ws.append([i, r["matric"], r["name"]] + ["✓" if x else "—" for x in r["days"]]
                          + [f"{r['n']}/{len(days)}", r["pct"]])
            ws.column_dimensions["B"].width = 14
            ws.column_dimensions["C"].width = 32
            buf = io.BytesIO()
            wb.save(buf)
            buf.seek(0)
            return send_file(buf, as_attachment=True, download_name=f"Attendance {code} {level}.xlsx")
        if fmt == "pdf":
            from reportlab.lib import colors
            from reportlab.lib.pagesizes import A4, landscape
            from reportlab.lib.styles import getSampleStyleSheet
            from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
            buf = io.BytesIO()
            doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=24, rightMargin=24, topMargin=24,
                                    bottomMargin=24)
            st = getSampleStyleSheet()
            data = [["S/N", "Matric No", "Name"] + [d["started_at"][5:10] for d in days] + ["Present", "%"]]
            for i, r in enumerate(rows, 1):
                data.append([i, r["matric"], r["name"][:30]] + ["✓" if x else "-" for x in r["days"]]
                            + [f"{r['n']}/{len(days)}", f"{r['pct']}%"])
            t = Table(data, repeatRows=1)
            t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), .4, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 8),
                                   ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8f3ec")),
                                   ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold")]))
            doc.build([Paragraph(f"<b>ATTENDANCE RECORD</b> — {head}", st["Title"]),
                       Paragraph(f"Lecturer: {me()['full_name']} · {len(days)} class(es)", st["Normal"]),
                       Spacer(1, 8), t])
            buf.seek(0)
            return send_file(buf, as_attachment=True, download_name=f"Attendance {code} {level}.pdf",
                             mimetype="application/pdf")
        if fmt == "docx":                                  # 3.0 Online: the three exports (PDF, Word, Excel)
            import tables3
            cols = ["S/N", "Matric No", "Name"] + [d["started_at"][5:10] for d in days] + ["Present", "%"]
            data = [[i, r["matric"], r["name"]] + ["✓" if x else "-" for x in r["days"]] + [f"{r['n']}/{len(days)}", f"{r['pct']}%"]
                    for i, r in enumerate(rows, 1)]
            heads = [A.setting("institution").upper(), "ATTENDANCE RECORD", head,
                     f"Lecturer: {me()['full_name']}, {len(days)} class(es)"]
            buf = tables3.to_docx(heads, cols, data, A.logo_file(), landscape=len(days) > 8)
            return send_file(buf, as_attachment=True, download_name=f"Attendance {code} {level}.docx")
        return render_template("live_att_record.html", days=days, rows=rows, head=head, code=code, ses=ses,
                               sem=sem, level=level, prog=prog, printing=a.get("print") == "1")

    # -------------------------------------------- attendance (students) ----
    def mark_student(s, code_typed=None, aid=None):
        """-> (ok, message)."""
        t = time.time()
        opens = db().execute("SELECT * FROM att_sessions WHERE closed_at IS NULL" +
                             (" AND id=?" if aid else "") + " AND started_at>=?",
                             ((aid,) if aid else ()) + ((datetime.now() - timedelta(hours=6)).isoformat(" ", "seconds"),)
                             ).fetchall()
        hits = [a for a in opens if code_typed in (code_at(a["secret"], t), code_at(a["secret"], t - WINDOW))]
        if not hits:
            return False, "That code is wrong or has expired. Type the code showing on the board now."
        hit = next((a for a in hits if allowed(a, s["matric"])), None)      # v4.6: only the course's own students
        if not hit:
            return False, refuse("att", hits[0], s)
        if db().execute("SELECT 1 FROM att_marks WHERE sess_id=? AND matric=?", (hit["id"], s["matric"])).fetchone():
            return True, f"You are already marked present for {hit['code']}."
        db().execute("INSERT INTO att_marks(sess_id, matric, name, at, how) VALUES(?,?,?,?, 'code')",
                     (hit["id"], s["matric"], s.get("reg_name") or s["name"], now()))
        db().commit()
        return True, f"✅ Present · {hit['code']} · {now()[11:16]}"

    def student_page(view):
        return A.student_required(view)

    @app.route("/s/live", methods=["GET", "POST"])
    @student_page
    def stu_live():
        s = stu()
        if request.method == "POST":
            k = f"att_try_{int(time.time() // 60)}"
            session[k] = session.get(k, 0) + 1
            if session[k] > 6:
                flash("Too many tries — wait a minute and type the code on the board.", "error")
            elif not request.form.get("agree"):
                flash("Read the attendance rules and tick “I have read and I agree” first.", "error")
            else:
                ok, msg = mark_student(s, (request.form.get("code") or "").strip())
                flash(msg, "ok" if ok else "error")
            return redirect(url_for("stu_live"))
        tests = [dict(r) for r in db().execute("SELECT * FROM live_tests WHERE status='OPEN' ORDER BY id DESC")
                 if allowed(r, s["matric"])]                          # v4.6: only the tests of his own courses
        mine_ = {r["test_id"]: dict(r) for r in db().execute("SELECT * FROM live_attempts WHERE matric=?",
                                                              (s["matric"],))}
        done = []
        for r in db().execute("SELECT t.*, x.submitted_at, x.auto, x.manual, x.reason, x.warns FROM live_attempts x JOIN live_tests t"
                              " ON t.id=x.test_id WHERE x.matric=? ORDER BY t.id DESC", (s["matric"],)):
            t = dict(r)
            t["visible"] = can_see_score(t, t)
            if t["visible"]:
                t["score"], t["total"] = score_of(t, t)
            done.append(t)
        today = [dict(r) for r in db().execute(
            "SELECT a.code, a.title, m.at FROM att_marks m JOIN att_sessions a ON a.id=m.sess_id WHERE m.matric=?"
            " ORDER BY m.at DESC LIMIT 10", (s["matric"],))]
        return render_template("stu_live.html", s=s, tests=tests, mine=mine_, done=done, today=today)

    @app.route("/s/att/<int:aid>/<c>")
    @student_page
    def stu_att_link(aid, c):
        """The QR on the board: show the rules first, then mark (the code is checked when he agrees)."""
        return render_template("stu_att_rules.html", s=stu(), code=c, rules=[x for x in rules("att").splitlines() if x.strip()])

    # -------------------------------------------------------------- tests ---
    def test_row(tid):
        return mine(db().execute("SELECT * FROM live_tests WHERE id=?", (tid,)).fetchone())

    def qs_of(t):
        try:
            return json.loads(t["questions"] or "[]")
        except ValueError:
            return []

    def score_of(t, x):
        """(score, full marks) of an attempt: app-marked + lecturer-marked."""
        qs = qs_of(t)
        full = sum(q["marks"] for q in qs)
        manual = json.loads(x["manual"] or "{}") if isinstance(x["manual"], str) else (x["manual"] or {})
        return round((x["auto"] or 0) + sum(float(v or 0) for v in manual.values()), 2), full

    def can_see_score(t, x):
        return bool(x["submitted_at"]) and (t["show_mode"] == "instant" or t["released"])

    def auto_mark(qs, answers):
        got = 0.0
        for i, q in enumerate(qs):
            a = answers.get(str(i))
            if a in (None, ""):
                continue
            if q["t"] == "obj":
                try:
                    if int(a) == q.get("ans"):
                        got += q["marks"]
                except (TypeError, ValueError):
                    pass
            elif q["t"] == "gap" and gap_ok(a, q.get("ans")):
                got += q["marks"]
        return got

    def finish(t, x, reason=""):
        """Submit an attempt (by the student, the timer, the lecturer ending the test or the 3rd warning)."""
        if x["submitted_at"]:
            return
        answers = json.loads(x["answers"] or "{}")
        db().execute("UPDATE live_attempts SET submitted_at=?, auto=?, reason=? WHERE test_id=? AND matric=?",
                     (now(), auto_mark(qs_of(t), answers), reason, t["id"], x["matric"]))

    def rules(kind):
        return (A.setting(f"live_rules_{kind}") or (RULES_ATT if kind == "att" else RULES_TEST)).strip()

    def test_rules(t):
        r = [x for x in rules("test").splitlines() if x.strip()]
        if t["strict"]:
            r += [x for x in RULES_STRICT.splitlines() if x.strip()]
        if t["face"]:
            r += [x for x in RULES_FACE.splitlines() if x.strip()]
        return r

    app.add_template_global(lambda: [x for x in rules("att").splitlines() if x.strip()], "live_att_rules")

    def secure_url(path):
        import tlsserve
        host = request.host.split(":")[0]
        return f"https://{host}:{tlsserve.STATE['port']}{path}"

    @app.route("/live/test/new", methods=["POST"])
    @A.login_required
    def live_test_new():
        c = course_from_form(request.form)
        if not my_course_of(c):
            flash("Choose one of YOUR allocated courses — a test belongs to the class of that course only. "
                  "No course? Ask the HOD to allocate it to you (Course Allocation).", "error")
            return redirect(url_for("live_hub"))
        who = "anyone" if request.form.get("who") == "anyone" else "list"
        n = db().execute("SELECT COUNT(*) FROM live_tests WHERE owner_id=? AND code=? AND session=? AND semester=?",
                         (me()["id"], c["code"], c["session"], c["semester"])).fetchone()[0]
        tid = db().execute("INSERT INTO live_tests(owner_id, session, semester, code, title, level, programme, name,"
                           " created_at, updated_at, who) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                           (me()["id"], c["session"], c["semester"], c["code"], c["title"], c["level"], c["programme"],
                            f"Test {n + 1}", now(), now(), who)).lastrowid
        db().commit()
        return redirect(url_for("live_test_edit", tid=tid))


    # ---------------------------------------- v4.1: save the questions of a test, use them again ---
    def qx_book(t, qs):
        """Excel in the department's layout: title row, then Q / A rows with TRUE in column C.
        Objective = 4 A rows; fill in the gap = 1 A row (the answer, TRUE); write the answer = A row with the
        model answer and 'W' in column C."""
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font
        wb = Workbook()
        ws = wb.active
        ws.title = "Questions"
        ws.cell(1, 1, f"{(t['title'] or '').upper()} {t['level']} ({t['code']}) — {t['name']}").font = Font(bold=True)
        wrap = Alignment(wrap_text=True, vertical="top")
        r = 2
        for q in qs:
            ws.cell(r, 1, "Q")
            ws.cell(r, 2, q["q"]).alignment = wrap
            ws.cell(r, 4, q.get("marks") or 1)
            r += 1
            if q["t"] == "obj":
                for j, o in enumerate(q.get("opts") or []):
                    ws.cell(r, 1, "A")
                    ws.cell(r, 2, o).alignment = wrap
                    if q.get("ans") == j:
                        ws.cell(r, 3, True)
                    r += 1
            elif q["t"] == "gap":
                ws.cell(r, 1, "A")
                ws.cell(r, 2, q.get("ans") or "")
                ws.cell(r, 3, True)
                r += 1
            else:
                ws.cell(r, 1, "A")
                ws.cell(r, 2, q.get("ans") or "").alignment = wrap
                ws.cell(r, 3, "W")
                r += 1
        ws.column_dimensions["A"].width = 5
        ws.column_dimensions["B"].width = 95
        ws.column_dimensions["C"].width = 8
        ws.column_dimensions["D"].width = 7
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        return buf

    def read_qx(data):
        from openpyxl import load_workbook
        try:
            ws = load_workbook(io.BytesIO(data), data_only=True).active
        except Exception:                                         # noqa: BLE001
            return []
        out, cur = [], None
        for row in ws.iter_rows(values_only=True):
            tag = str(row[0] or "").strip().upper()
            txt = " ".join(str(row[1] or "").split()) if len(row) > 1 else ""
            mark = row[3] if len(row) > 3 else None
            flag = [v for v in row[2:] if v not in (None, "")] if len(row) > 2 else []
            if tag == "Q" and txt:
                cur = {"q": txt, "opts": [], "ans": None, "flags": [], "marks": mark}
                out.append(cur)
            elif tag == "A" and cur is not None:
                cur["opts"].append(txt)
                cur["flags"].append(flag)
        qs = []
        for c in out:
            try:
                marks = float(c["marks"] or 1)
            except (TypeError, ValueError):
                marks = 1.0
            if len(c["opts"]) >= 2:
                ans = next((i for i, fl in enumerate(c["flags"]) if any(v is True or str(v).strip().upper() in
                                                                           ("TRUE", "YES", "X", "✓") for v in fl)), None)
                qs.append({"t": "obj", "q": c["q"], "opts": c["opts"], "ans": ans, "marks": marks})
            elif len(c["opts"]) == 1 and any(str(v).strip().upper() == "W" for v in c["flags"][0]):
                qs.append({"t": "write", "q": c["q"], "ans": c["opts"][0], "marks": marks})
            elif len(c["opts"]) == 1:
                qs.append({"t": "gap", "q": c["q"], "ans": c["opts"][0], "marks": marks})
            else:
                qs.append({"t": "write", "q": c["q"], "marks": marks})
        return qs

    @app.route("/live/test/<int:tid>/questions.xlsx")
    @A.login_required
    def live_test_qx(tid):
        t = test_row(tid)
        qs = json.loads(t["questions"] or "[]")
        name = re.sub(r"[^A-Za-z0-9 ._-]+", "_", f"{t['code']} {t['name']}").strip()
        return send_file(qx_book(t, qs), as_attachment=True, download_name=f"{name}.xlsx", mimetype=A.MIME["xlsx"])

    @app.route("/live/test/<int:tid>/copy", methods=["POST"])
    @A.login_required
    def live_test_copy(tid):
        """⧉ Use again — the same questions in a new test (another session, class or course)."""
        t = test_row(tid)
        c = course_from_form(request.form) if (request.form.get("pick") or request.form.get("code")) else \
            {k: t[k] for k in ("session", "semester", "code", "title", "level", "programme")}
        if not c["code"] or not c["session"]:
            c = {k: t[k] for k in ("session", "semester", "code", "title", "level", "programme")}
        tt = now()
        cur = db().execute(
            "INSERT INTO live_tests(owner_id, session, semester, code, title, level, programme, name, minutes, out_of,"
            " show_mode, corrections, questions, strict, face, created_at, updated_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (me()["id"], c["session"], c["semester"], c["code"], c["title"], c["level"], c["programme"],
             (" ".join((request.form.get("name") or "").split()) or t["name"])[:60], t["minutes"], t["out_of"],
             t["show_mode"], t["corrections"], t["questions"], t["strict"], t["face"], tt, tt))
        db().execute("UPDATE live_tests SET who=? WHERE id=?", ("anyone" if t["who"] == "anyone" else "list", cur.lastrowid))
        log("live test copied", detail=f"{t['code']} {t['name']} -> {c['code']} {c['level']} {c['session']}")
        db().commit()
        flash("A copy is ready — same questions, nothing taken yet. Change anything, then Start.", "ok")
        return redirect(url_for("live_test_edit", tid=cur.lastrowid))

    @app.route("/live/test/<int:tid>/to-cbt", methods=["POST"])
    @A.login_required
    def live_test_tocbt(tid):
        """→ Exam Questions: add the objective questions of the test to the course's CBT paper."""
        t = test_row(tid)
        objs = [{"q": q["q"], "opts": (q.get("opts") or [])[:4], "ans": q.get("ans")}
                for q in json.loads(t["questions"] or "[]") if q.get("t") == "obj" and len(q.get("opts") or []) == 4]
        if not objs:
            flash("This test has no objective question with 4 options to send.", "warn")
            return redirect(url_for("live_test", tid=tid))
        res = A.cbt_put(me()["id"], t["session"], t["semester"], t["code"], t["title"], t["level"], None, objs, "add")
        flash(res["msg"], "ok" if res["ok"] else "error")
        return redirect(url_for("cbt_edit", pid=res["pid"]) if res["ok"] else url_for("live_test", tid=tid))

    @app.route("/live/test/<int:tid>/edit", methods=["GET", "POST"])
    @A.login_required
    def live_test_edit(tid):
        t = test_row(tid)
        if request.method == "POST":
            f = request.form
            act = f.get("action") or "save"
            try:
                raw = json.loads(f.get("questions") or "[]")
            except ValueError:
                raw = []
            qs = clean_questions(raw)
            if act == "import_cbt" and (f.get("cbt") or "").isdigit():
                p = db().execute("SELECT * FROM cbt_papers WHERE id=?", (int(f.get("cbt")),)).fetchone()
                if p and (p["owner_id"] == me()["id"] or me()["role"] == "admin"):
                    for q in json.loads(p["questions"] or "[]"):
                        qs.append({"t": "obj", "q": q.get("q", ""), "opts": list(q.get("opts") or []),
                                   "ans": q.get("ans"), "marks": 1.0})
                    qs = clean_questions(qs)
                    flash(f"{len(json.loads(p['questions'] or '[]'))} CBT questions added.", "ok")
            if act == "import_x":                                    # v4.1: questions saved before (Excel)
                fx = request.files.get("qfile")
                got = read_qx(fx.read()) if fx and fx.filename else []
                if got:
                    qs = clean_questions(qs + got)
                    flash(f"{len(got)} question(s) added from {fx.filename}.", "ok")
                else:
                    flash("No question found in that file. Use an Excel file saved from a test (⬇ Save questions).",
                          "error")
            try:
                minutes = max(1, min(240, int(f.get("minutes") or t["minutes"])))
                out_of = max(1.0, min(100.0, float(f.get("out_of") or t["out_of"])))
            except ValueError:
                minutes, out_of = t["minutes"], t["out_of"]
            db().execute("UPDATE live_tests SET name=?, minutes=?, out_of=?, show_mode=?, corrections=?, questions=?,"
                         " strict=?, face=?, updated_at=? WHERE id=?",
                         ((f.get("name") or t["name"]).strip()[:60], minutes, out_of,
                          "instant" if f.get("show_mode") == "instant" else "release",
                          1 if f.get("corrections") else 0, json.dumps(qs),
                          1 if f.get("strict") else 0, 1 if f.get("face") else 0, now(), tid))
            db().commit()
            if act == "start":
                p = problems(qs)
                if p:
                    for x in p[:5]:
                        flash(x, "error")
                    return redirect(url_for("live_test_edit", tid=tid))
                code = f"{random.randint(1000, 9999)}"
                db().execute("UPDATE live_tests SET status='OPEN', join_code=?, started_at=?, closed_at=NULL WHERE id=?",
                             (code, now(), tid))
                log("live test started", detail=f"{t['code']} {t['name']}")
                A.notify_event("live_test", test=t, matrics=[r["matric"] for r in roster_of(t)])
                db().commit()
                return redirect(url_for("live_test", tid=tid))
            if act != "import_cbt":
                flash("Saved.", "ok")
            return redirect(url_for("live_test_edit", tid=tid))
        cbts = [dict(r) for r in db().execute(
            "SELECT id, code, session, semester, questions FROM cbt_papers WHERE owner_id=? ORDER BY id DESC",
            (me()["id"],))] if db().execute("SELECT 1 FROM sqlite_master WHERE name='cbt_papers'").fetchone() else []
        for c in cbts:
            c["n"] = len(json.loads(c["questions"] or "[]"))
        return render_template("live_test_edit.html", t=t, qs=qs_of(t), cbts=cbts, KINDS=KINDS)

    @app.route("/live/test/<int:tid>")
    @A.login_required
    def live_test(tid):
        t = test_row(tid)
        if t["status"] == "DRAFT":
            return redirect(url_for("live_test_edit", tid=tid))
        sheets = [dict(r) for r in db().execute(
            "SELECT id, course_code, level, programme, session, semester, max_test, status FROM sheets WHERE owner_id=?"
            " AND REPLACE(UPPER(course_code),' ','')=? AND status IN ('DRAFT','RETURNED') ORDER BY id DESC",
            (me()["id"], t["code"].upper().replace(" ", "")))]
        return render_template("live_test.html", my=my_courses(), t=t, qs=qs_of(t), sheets=sheets)

    def close_if_due(t):
        if t["status"] == "OPEN":
            for x in db().execute("SELECT * FROM live_attempts WHERE test_id=? AND submitted_at IS NULL",
                                  (t["id"],)).fetchall():
                if time.time() > x["deadline"] + 20:
                    finish(t, x, "Submitted by the timer (time up)")
            db().commit()

    @app.route("/live/test/<int:tid>/state")
    @A.login_required
    def live_test_state(tid):
        t = test_row(tid)
        close_if_due(t)
        qs = qs_of(t)
        has_write = any(q["t"] == "write" for q in qs)
        xs = {r["matric"]: dict(r) for r in db().execute("SELECT * FROM live_attempts WHERE test_id=?", (tid,))}
        ros = roster_of(t)
        names = {r["matric"]: r["name"] for r in ros}
        for m, x in xs.items():
            names.setdefault(m, x["name"])
        rows = []
        for m in sorted(names):
            x = xs.get(m)
            r = {"matric": m, "name": names[m], "status": "not joined", "score": None, "answered": 0, "leaves": 0}
            if x:
                sc, full = score_of(t, x)
                man = json.loads(x["manual"] or "{}")
                r.update(status="submitted" if x["submitted_at"] else "writing",
                         answered=len([v for v in json.loads(x["answers"] or "{}").values() if v not in (None, "")]),
                         leaves=x["leaves"], warns=x["warns"], reason=x["reason"],
                         events=url_for("live_test_events", tid=tid, matric=m) if x["warns"] or x["leaves"] else "",
                         score=sc if x["submitted_at"] else None,
                         to_mark=has_write and x["submitted_at"] and
                         len(man) < sum(1 for q in qs if q["t"] == "write"))
            rows.append(r)
        full = sum(q["marks"] for q in qs)
        return {"status": t["status"], "joined": len(xs), "total": len(ros),
                "absent": sum(1 for r in ros if r["matric"] not in xs), "who": t["who"],
                "refused": [r for r in refused("test", tid) if r["matric"] not in xs],
                "admit": url_for("live_admit", kind="test", ref=tid), "writing": sum(1 for x in xs.values() if not x["submitted_at"]),
                "submitted": sum(1 for x in xs.values() if x["submitted_at"]), "rows": rows, "full": full,
                "nq": len(qs), "left": max(0, int(datetime.fromisoformat(t["started_at"]).timestamp()
                                                 + t["minutes"] * 60 - time.time())) if t["started_at"] else 0}

    @app.route("/live/test/<int:tid>/close", methods=["POST"])
    @A.login_required
    def live_test_close(tid):
        t = test_row(tid)
        for x in db().execute("SELECT * FROM live_attempts WHERE test_id=? AND submitted_at IS NULL", (tid,)).fetchall():
            finish(t, x, "Submitted when the lecturer ended the test")
        db().execute("UPDATE live_tests SET status='CLOSED', closed_at=? WHERE id=?", (now(), tid))
        log("live test ended", detail=f"{t['code']} {t['name']}")
        db().commit()
        flash("The test has ended. Every student's answers were submitted.", "ok")
        return redirect(url_for("live_test", tid=tid))

    @app.route("/live/test/<int:tid>/reopen", methods=["POST"])
    @A.login_required
    def live_test_reopen(tid):
        test_row(tid)
        db().execute("UPDATE live_tests SET status='DRAFT' WHERE id=? AND status<>'OPEN'"
                     " AND NOT EXISTS (SELECT 1 FROM live_attempts WHERE test_id=?)", (tid, tid))
        db().commit()
        return redirect(url_for("live_test_edit", tid=tid))

    @app.route("/live/test/<int:tid>/release", methods=["POST"])
    @A.login_required
    def live_test_release(tid):
        t = test_row(tid)
        on = 0 if t["released"] else 1
        db().execute("UPDATE live_tests SET released=? WHERE id=?", (on, tid))
        db().commit()
        flash("📢 Scores released — the students can see them now." if on else "Scores hidden from the students again.",
              "ok")
        return redirect(url_for("live_test", tid=tid))

    @app.route("/live/test/<int:tid>/delete", methods=["POST"])
    @A.login_required
    def live_test_delete(tid):
        test_row(tid)
        db().execute("DELETE FROM live_attempts WHERE test_id=?", (tid,))
        db().execute("DELETE FROM live_tests WHERE id=?", (tid,))
        db().commit()
        flash("Test deleted.", "ok")
        return redirect(url_for("live_hub"))

    @app.route("/live/test/<int:tid>/mark", methods=["GET", "POST"])
    @A.login_required
    def live_test_mark(tid):
        t = test_row(tid)
        qs = qs_of(t)
        w = [i for i, q in enumerate(qs) if q["t"] == "write"]
        xs = [dict(r) for r in db().execute("SELECT * FROM live_attempts WHERE test_id=? AND submitted_at IS NOT NULL"
                                            " ORDER BY matric", (tid,))]
        if request.method == "POST":
            for x in xs:
                man = json.loads(x["manual"] or "{}")
                for i in w:
                    v = request.form.get(f"m_{x['matric']}_{i}", "").strip()
                    if v == "":
                        man.pop(str(i), None)
                        continue
                    try:
                        man[str(i)] = max(0.0, min(float(qs[i]["marks"]), float(v)))
                    except ValueError:
                        pass
                db().execute("UPDATE live_attempts SET manual=? WHERE test_id=? AND matric=?",
                             (json.dumps(man), tid, x["matric"]))
            db().commit()
            flash("Marks saved.", "ok")
            return redirect(url_for("live_test_mark", tid=tid))
        for x in xs:
            x["ans"] = json.loads(x["answers"] or "{}")
            x["man"] = json.loads(x["manual"] or "{}")
        return render_template("live_test_mark.html", t=t, qs=qs, w=w, xs=xs)

    def results(t):
        qs = qs_of(t)
        rows = []
        for x in db().execute("SELECT * FROM live_attempts WHERE test_id=? ORDER BY matric", (t["id"],)):
            sc, full = score_of(t, x)
            rows.append({"matric": x["matric"], "name": x["name"], "score": sc, "full": full,
                         "scaled": round(sc / full * t["out_of"], 1) if full else 0, "leaves": x["leaves"],
                         "submitted": x["submitted_at"]})
        return qs, rows

    @app.route("/live/test/<int:tid>/scores.<fmt>")
    @A.login_required
    def live_test_scores(tid, fmt):
        """3.0 Dec: the scores of a test as PDF and Word too (three exports rule)."""
        if fmt == "xlsx":
            return redirect(url_for("live_test_export", tid=tid))
        if fmt not in ("pdf", "docx"):
            abort(404)
        import tables3
        t = test_row(tid)
        _qs, rows = results(t)
        heads = [A.setting("institution").upper(), f"{t['name']}: {t['code']} {t['title']}",
                 f"{t['level']}, {t['semester']} Semester {t['session']}"]
        cols = ["S/N", "Matric No", "Name", "Score", "Out of", f"Scaled (/{t['out_of']:g})"]
        data = [[i, r["matric"], r["name"], r["score"], r["full"], r["scaled"]] for i, r in enumerate(rows, 1)]
        buf = (tables3.to_pdf if fmt == "pdf" else tables3.to_docx)(heads, cols, data, A.logo_file(), landscape=False)
        return send_file(buf, as_attachment=True, download_name=f"{t['code']} {t['name']}.{fmt}")

    @app.route("/live/test/<int:tid>/export.xlsx")
    @A.login_required
    def live_test_export(tid):
        t = test_row(tid)
        _qs, rows = results(t)
        from openpyxl import Workbook
        from openpyxl.styles import Font
        wb = Workbook()
        ws = wb.active
        ws.append([f"{t['name']} — {t['code']} {t['title']} · {t['level']} · {t['semester']} Semester {t['session']}"])
        ws["A1"].font = Font(bold=True)
        ws.append(["S/N", "Matric No", "Name", "Score", "Out of", f"Scaled (/{t['out_of']:g})"])
        for c in ws[2]:
            c.font = Font(bold=True)
        for i, r in enumerate(rows, 1):
            ws.append([i, r["matric"], r["name"], r["score"], r["full"], r["scaled"]])
        ws.column_dimensions["B"].width = 14
        ws.column_dimensions["C"].width = 32
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        return send_file(buf, as_attachment=True, download_name=f"{t['code']} {t['name']}.xlsx")

    @app.route("/live/test/<int:tid>/print")
    @A.login_required
    def live_test_print(tid):
        t = test_row(tid)
        _qs, rows = results(t)
        return render_template("live_test_print.html", t=t, rows=rows)

    @app.route("/live/test/<int:tid>/to-sheet", methods=["POST"])
    @A.login_required
    def live_test_to_sheet(tid):
        t = test_row(tid)
        sid = request.form.get("sheet_id") or ""
        s = db().execute("SELECT * FROM sheets WHERE id=? AND owner_id=? AND status IN ('DRAFT','RETURNED')",
                         (int(sid) if sid.isdigit() else 0, me()["id"])).fetchone()
        if not s:
            flash("Choose one of your result sheets that is not sent yet.", "error")
            return redirect(url_for("live_test", tid=tid))
        _qs, rows = results(t)
        mx = float(s["max_test"] or 20)
        got = {r["matric"]: (r, round(r["score"] / r["full"] * mx, 1) if r["full"] else 0) for r in rows}
        src = [A.row_source(r) for r in A.sheet_scores(s["id"])]
        have = set()
        for r in src:
            m = str(r["matric"]).strip().upper()
            if m in got:
                have.add(m)
                if r["mode"] == "direct":
                    r["test"] = got[m][1]
                else:
                    r["test_ov"] = got[m][1]
        added = 0
        for m, (r, v) in got.items():
            if m not in have:
                src.append({"matric": m, "name": r["name"], "mode": "direct", "test": v})
                added += 1
        A.save_rows(s, src)
        A.log("live test to sheet", s["id"], f"{t['name']}: {len(got)} TEST scores (/{mx:g})")
        db().commit()
        flash(f"{len(got)} TEST scores (out of {mx:g}) put into {s['course_code']} {s['level']}"
              + (f"; {added} student(s) added to the sheet" if added else "") + ". You can still change them there.", "ok")
        return redirect(url_for("sheet_view", sheet_id=s["id"], tab="results"))

    # ------------------------------------- v3.5 semester test average -----
    def course_args():
        a = request.values
        return {k: (a.get(k) or "") for k in ("code", "session", "semester", "level", "programme")}

    def course_tests(c):
        u = me()
        q = ("SELECT * FROM live_tests WHERE code=? AND session=? AND semester=? AND level=? AND programme=?"
             " AND status<>'DRAFT'")
        args = [c["code"], c["session"], c["semester"], c["level"], c["programme"]]
        if u["role"] != "admin":
            q += " AND owner_id=?"
            args.append(u["id"])
        return [dict(r) for r in db().execute(q + " ORDER BY started_at, id", args)]

    def test_summary(c, picked, out_of):
        """Each student's score in every test (scaled to out_of) and the average: the sum divided by the number
        of tests picked — a test he missed counts as 0."""
        tests = course_tests(c)
        use = [t for t in tests if (not picked or t["id"] in picked)]
        names = {r["matric"]: r["name"] for r in course_roster(c["session"], c["semester"], c["code"], c["level"],
                                                             c.get("programme") or "")}
        got = {}
        for t in use:
            for x in db().execute("SELECT * FROM live_attempts WHERE test_id=?", (t["id"],)):
                sc, full = score_of(t, x)
                got[(x["matric"], t["id"])] = round(sc / full * out_of, 2) if full else 0.0
                names.setdefault(x["matric"], x["name"])
        rows = []
        for m in sorted(names):
            each = [got.get((m, t["id"])) for t in use]
            avg = round(sum(v or 0 for v in each) / len(use), 1) if use else 0.0
            rows.append({"matric": m, "name": names[m], "each": each, "avg": avg})
        return tests, use, rows

    def put_avg(sh, c, picked):
        """Put each student's average of the picked tests into the TEST column of sheet sh.
        A formula row gets it as its separate TEST score (the sheet switches to 'separate TEST'); a typed row in
        its TEST box. A student not yet on the sheet is added. Returns the number of tests used (0 = nothing done)."""
        _tests, use, rows = test_summary(c, picked, float(sh["max_test"] or 20))
        if not use:
            flash("Tick at least one test.", "error")
            return 0
        avg = {r["matric"]: r for r in rows}
        src = [A.row_source(r) for r in A.sheet_scores(sh["id"])]
        have, formula = set(), False
        for r in src:
            m = str(r["matric"]).strip().upper()
            if r["mode"] != "direct":
                formula = True
            if m in avg:
                have.add(m)
                if r["mode"] == "direct":
                    r["test"] = avg[m]["avg"]
                else:
                    r["test_raw"], r["test_ov"] = avg[m]["avg"], None
        for m, r in avg.items():
            if m not in have:
                if formula:
                    src.append({"matric": m, "name": r["name"], "mode": "formula", "test_raw": r["avg"]})
                else:
                    src.append({"matric": m, "name": r["name"], "mode": "direct", "test": r["avg"]})
        if formula:
            db().execute("UPDATE sheets SET sep_test=1 WHERE id=?", (sh["id"],))
            sh = db().execute("SELECT * FROM sheets WHERE id=?", (sh["id"],)).fetchone()
        A.save_rows(sh, src)
        A.log("test average to sheet", sh["id"], f"{len(use)} test(s): {', '.join(t['name'] for t in use)}")
        db().commit()
        flash(f"The average of {len(use)} test(s) put in the TEST column of {sh['course_code']} {sh['level']} "
              f"(out of {float(sh['max_test'] or 20):g}). You can still change any of them before you send it.", "ok")
        return len(use)

    def tests_for_sheet(sh):
        """The lecturer's live tests (held, not drafts) of the course of a result sheet."""
        return [dict(r) for r in db().execute(
            "SELECT * FROM live_tests WHERE owner_id=? AND REPLACE(UPPER(code),' ','')=? AND session=? AND semester=?"
            " AND level=? AND status<>'DRAFT' ORDER BY started_at, id",
            (sh["owner_id"], (sh["course_code"] or "").upper().replace(" ", ""), sh["session"], sh["semester"],
             sh["level"]))]

    A.live_tests_for_sheet = tests_for_sheet

    @app.route("/sheet/<int:sheet_id>/live-tests", methods=["POST"])
    @A.login_required
    def sheet_live_tests(sheet_id):
        """Tab 1: bring the average of the ticked live tests into the TEST boxes."""
        u = me()
        sh = db().execute("SELECT * FROM sheets WHERE id=? AND owner_id=? AND status IN ('DRAFT','RETURNED')",
                          (sheet_id, u["id"])).fetchone()
        if not sh:
            abort(404)
        picked = {int(x) for x in request.form.getlist("t") if x.isdigit()}
        mine = [t for t in tests_for_sheet(sh) if t["id"] in picked]
        if not mine:
            flash("Tick at least one test.", "error")
        else:
            t0 = mine[0]
            c = {k: t0[k] or "" for k in ("code", "session", "semester", "level", "programme")}
            put_avg(sh, c, {t["id"] for t in mine})
        return redirect(url_for("sheet_view", sheet_id=sheet_id, tab="import", way=request.form.get("way") or None)
                        + "#type")

    @app.route("/live/tests/summary", methods=["GET", "POST"])
    @A.login_required
    def live_test_summary():
        c = course_args()
        picked = {int(x) for x in request.values.getlist("t") if x.isdigit()}
        u = me()
        sheets = [dict(r) for r in db().execute(
            "SELECT id, course_code, level, programme, session, semester, max_test, status FROM sheets WHERE owner_id=?"
            " AND REPLACE(UPPER(course_code),' ','')=? AND status IN ('DRAFT','RETURNED') ORDER BY id DESC",
            (u["id"], c["code"].upper().replace(" ", "")))]
        try:
            out_of = max(1.0, min(100.0, float(request.values.get("out_of") or (sheets[0]["max_test"] if sheets else 20))))
        except ValueError:
            out_of = 20.0
        if request.method == "POST":                      # put the average in the TEST column of a sheet
            sid = request.form.get("sheet_id") or ""
            sh = db().execute("SELECT * FROM sheets WHERE id=? AND owner_id=? AND status IN ('DRAFT','RETURNED')",
                              (int(sid) if sid.isdigit() else 0, u["id"])).fetchone()
            if not sh:
                flash("Choose one of your result sheets that is not sent yet.", "error")
                return redirect(url_for("live_test_summary", **c))
            if not put_avg(sh, c, picked):
                return redirect(url_for("live_test_summary", **c))
            return redirect(url_for("sheet_view", sheet_id=sh["id"], tab="results"))
        tests, use, rows = test_summary(c, picked, out_of)
        fmt = request.args.get("fmt")
        head = f"{c['code']} · {c['level']}{' · ' + c['programme'] if c['programme'] else ''} · {c['semester']} Semester {c['session']}"
        if fmt == "xlsx":
            from openpyxl import Workbook
            from openpyxl.styles import Font
            wb = Workbook()
            ws = wb.active
            ws.title = "Tests"
            ws.append([f"SEMESTER TEST — {head} (each test out of {out_of:g}; average = total ÷ {len(use)})"])
            ws["A1"].font = Font(bold=True)
            ws.append(["S/N", "Matric No", "Name"] + [t["name"] for t in use] + [f"Average (/{out_of:g})"])
            for cell in ws[2]:
                cell.font = Font(bold=True)
            for i, r in enumerate(rows, 1):
                ws.append([i, r["matric"], r["name"]] + [v if v is not None else 0 for v in r["each"]] + [r["avg"]])
            ws.column_dimensions["B"].width = 14
            ws.column_dimensions["C"].width = 32
            buf = io.BytesIO()
            wb.save(buf)
            buf.seek(0)
            return send_file(buf, as_attachment=True, download_name=f"Semester test {c['code']} {c['level']}.xlsx")
        if fmt == "pdf":
            data = [["S/N", "Matric No", "Name"] + [t["name"] for t in use] + [f"Average /{out_of:g}"]]
            for i, r in enumerate(rows, 1):
                data.append([i, r["matric"], r["name"][:30]] + [f"{v:g}" if v is not None else "0 (absent)" for v in r["each"]]
                            + [f"{r['avg']:g}"])
            return pdf_table(f"SEMESTER TEST — {head}",
                             f"Lecturer: {u['full_name']} · each test out of {out_of:g} · average = total ÷ {len(use)}"
                             " (a missed test counts as 0)", data, f"Semester test {c['code']} {c['level']}.pdf")
        return render_template("live_test_summary.html", c=c, tests=tests, use=use, rows=rows, out_of=out_of,
                               sheets=sheets, head=head, picked=picked)

    def pdf_table(title, sub, data, name):
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
        buf = io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=24, rightMargin=24, topMargin=24, bottomMargin=24)
        st = getSampleStyleSheet()
        t = Table(data, repeatRows=1)
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), .4, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                               ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8f3ec")),
                               ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold")]))
        story = [Paragraph(f"<b>{title}</b>", st["Title"]), Paragraph(sub, st["Normal"]), Spacer(1, 8), t]
        u = me()                                       # v3.7: the lecturer's signature at the foot
        story.append(Spacer(1, 18))
        sig = os.path.join(A.SIG_DIR, f"{u['id']}.png") if A.has_signature(u["id"]) else None
        cells = []
        if sig:
            from reportlab.platypus import Image
            cells.append(Image(sig, width=110, height=38, kind="proportional", hAlign="LEFT"))
        cells.append(Paragraph(f"<b>Lecturer’s Sign/Date: {datetime.now():%d/%m/%Y}</b><br/>{u['full_name']}",
                               st["Normal"]))
        story += cells
        doc.build(story)
        buf.seek(0)
        return send_file(buf, as_attachment=True, download_name=name, mimetype="application/pdf")

    # ------------------------------ v3.5 result with attendance (separate) ---
    @app.route("/live/att/with-result")
    @A.login_required
    def live_att_with_result():
        """A separate printout: the result (Total, Grade) with each student's attendance %. It changes nothing."""
        c = course_args()
        u = me()
        sheets = [dict(r) for r in db().execute(
            "SELECT id, course_code, level, programme, session, semester, status FROM sheets WHERE owner_id=?"
            " AND REPLACE(UPPER(course_code),' ','')=? AND status<>'REPLACED' ORDER BY id DESC",
            (u["id"], c["code"].upper().replace(" ", "")))]
        sid = request.args.get("sheet_id") or (str(sheets[0]["id"]) if sheets else "")
        sh = next((x for x in sheets if str(x["id"]) == sid), None)
        days, att = record_of(c["code"], c["session"], c["semester"], c["level"], c["programme"])
        pct = {r["matric"]: r for r in att}
        rows = []
        if sh:
            for r in A.sheet_scores(sh["id"]):
                a = pct.get(str(r["matric"]).upper())
                rows.append({"matric": r["matric"], "name": r["name"], "total": r["total"], "grade": r["grade"],
                             "n": a["n"] if a else 0, "pct": a["pct"] if a else 0})
        head = f"{c['code']} · {c['level']}{' · ' + c['programme'] if c['programme'] else ''} · {c['semester']} Semester {c['session']}"
        fmt = request.args.get("fmt")
        if fmt == "xlsx":
            from openpyxl import Workbook
            from openpyxl.styles import Font
            wb = Workbook()
            ws = wb.active
            ws.append([f"RESULT WITH ATTENDANCE — {head} ({len(days)} classes)"])
            ws["A1"].font = Font(bold=True)
            ws.append(["S/N", "Matric No", "Name", "Total", "Grade", "Classes present", "Attendance %"])
            for cell in ws[2]:
                cell.font = Font(bold=True)
            for i, r in enumerate(rows, 1):
                ws.append([i, r["matric"], r["name"], r["total"], r["grade"], f"{r['n']}/{len(days)}", r["pct"]])
            ws.column_dimensions["B"].width = 14
            ws.column_dimensions["C"].width = 32
            buf = io.BytesIO()
            wb.save(buf)
            buf.seek(0)
            return send_file(buf, as_attachment=True, download_name=f"Result with attendance {c['code']} {c['level']}.xlsx")
        if fmt == "pdf":
            data = [["S/N", "Matric No", "Name", "Total", "Grade", "Present", "Attendance %"]]
            for i, r in enumerate(rows, 1):
                data.append([i, r["matric"], r["name"][:32], "" if r["total"] is None else r["total"], r["grade"],
                             f"{r['n']}/{len(days)}", f"{r['pct']}%"])
            return pdf_table(f"RESULT WITH ATTENDANCE — {head}",
                             f"Lecturer: {u['full_name']} · {len(days)} class(es) · for information only — the official "
                             "result is not changed", data, f"Result with attendance {c['code']} {c['level']}.pdf")
        return render_template("live_att_with_result.html", c=c, sheets=sheets, sh=sh, rows=rows, days=days, head=head)

    # --------------------------------------------------- tests (students) ---
    @app.route("/s/test/join", methods=["POST"])
    @student_page
    def stu_test_join():
        s = stu()
        code = (request.form.get("code") or "").strip()
        t = db().execute("SELECT * FROM live_tests WHERE status='OPEN' AND join_code=?", (code,)).fetchone()
        if not t:
            flash("That join code is wrong, or the test is not on.", "error")
            return redirect(url_for("stu_live"))
        x = db().execute("SELECT * FROM live_attempts WHERE test_id=? AND matric=?", (t["id"], s["matric"])).fetchone()
        if not x and not allowed(t, s["matric"]):                        # v4.6: only the course's own students
            flash(refuse("test", t, s), "error")
            return redirect(url_for("stu_live"))
        if not x and not request.form.get("agree"):
            import tlsserve
            return render_template("stu_test_rules.html", s=s, t=t, code=code, rules=test_rules(t),
                                   need_secure=bool(t["face"]) and not request.is_secure,
                                   secure_link=secure_url(url_for("stu_live")), tls_on=tlsserve.STATE["running"])
        if not x and t["face"] and not request.is_secure:
            flash("This test uses the camera: open the secure link first.", "error")
            return redirect(url_for("stu_live"))
        if not x:
            qs = qs_of(t)
            order = list(range(len(qs)))
            random.shuffle(order)
            oo = {}
            for i, q in enumerate(qs):
                if q["t"] == "obj":
                    p = list(range(len(q["opts"])))
                    random.shuffle(p)
                    oo[str(i)] = p
            db().execute("INSERT INTO live_attempts(test_id, matric, name, started_at, deadline, qorder, oorder)"
                         " VALUES(?,?,?,?,?,?,?)", (t["id"], s["matric"], s.get("reg_name") or s["name"], now(),
                                                    time.time() + t["minutes"] * 60, json.dumps(order), json.dumps(oo)))
            db().commit()
        return redirect(url_for("stu_test", tid=t["id"]))

    def attempt(tid, m):
        t = db().execute("SELECT * FROM live_tests WHERE id=?", (tid,)).fetchone()
        x = db().execute("SELECT * FROM live_attempts WHERE test_id=? AND matric=?", (tid, m)).fetchone()
        if not t or not x:
            abort(404)
        return t, x

    @app.route("/s/test/<int:tid>")
    @student_page
    def stu_test(tid):
        s = stu()
        t, x = attempt(tid, s["matric"])
        if not x["submitted_at"] and (t["status"] != "OPEN" or time.time() > x["deadline"] + 20):
            finish(t, x)
            db().commit()
            t, x = attempt(tid, s["matric"])
        qs = qs_of(t)
        if x["submitted_at"]:
            sc, full = score_of(t, x)
            ans = json.loads(x["answers"] or "{}")
            return render_template("stu_test_done.html", s=s, t=t, x=x, qs=qs, ans=ans, score=sc, full=full,
                                   visible=can_see_score(t, x), gap_ok=gap_ok)
        order = json.loads(x["qorder"] or "[]")
        oo = json.loads(x["oorder"] or "{}")
        items = [{"i": i, "q": qs[i], "opts": [(j, qs[i]["opts"][j]) for j in oo.get(str(i), [])]} for i in order
                 if i < len(qs)]
        return render_template("stu_test.html", s=s, t=t, x=x, items=items, ans=json.loads(x["answers"] or "{}"),
                               left=max(0, int(x["deadline"] - time.time())), max_warn=MAX_WARN)

    @app.route("/s/test/<int:tid>/save", methods=["POST"])
    @student_page
    def stu_test_save(tid):
        s = stu()
        t, x = attempt(tid, s["matric"])
        if x["submitted_at"]:
            return {"ok": False, "done": True}
        late = time.time() > x["deadline"] + 20 or t["status"] != "OPEN"
        if not late:
            try:
                ans = json.loads(request.form.get("answers") or "{}")
            except ValueError:
                ans = {}
            ans = {str(k): str(v)[:4000] for k, v in ans.items() if str(k).isdigit()}
            db().execute("UPDATE live_attempts SET answers=? WHERE test_id=? AND matric=?",
                         (json.dumps(ans), tid, s["matric"]))
        if request.form.get("final") == "1" or late:
            t, x = attempt(tid, s["matric"])
            finish(t, x)
        db().commit()
        return {"ok": True, "done": request.form.get("final") == "1" or late}

    @app.route("/s/test/<int:tid>/leave", methods=["POST"])
    @student_page
    def stu_test_leave(tid):
        return stu_test_event(tid)

    @app.route("/s/test/<int:tid>/event", methods=["POST"])
    @student_page
    def stu_test_event(tid):
        """A warning: left the page / no face / two faces / camera off. The 3rd (MAX_WARN) submits the test."""
        s = stu()
        t, x = attempt(tid, s["matric"])
        kind = request.form.get("kind") or "hidden"
        if kind not in EVENTS:
            kind = "hidden"
        if x["submitted_at"]:
            return {"count": x["warns"], "limit": MAX_WARN, "done": True, "reason": x["reason"]}
        if kind in ("hidden", "blur") and not t["strict"]:
            db().execute("UPDATE live_attempts SET leaves=leaves+1 WHERE test_id=? AND matric=?", (tid, s["matric"]))
            db().commit()
            return {"count": 0, "limit": MAX_WARN, "done": False, "counted": False}
        snap = ""
        data = request.form.get("snap") or ""
        if data.startswith("data:image/jpeg;base64,") and len(data) < 400_000:
            folder = os.path.join(snapdir, str(tid))
            os.makedirs(folder, exist_ok=True)
            snap = f"{s['matric'].replace('/', '_')}_{int(time.time() * 1000)}.jpg"
            with open(os.path.join(folder, snap), "wb") as f:
                f.write(base64.b64decode(data.split(",", 1)[1]))
        db().execute("INSERT INTO live_events(test_id, matric, at, kind, snap) VALUES(?,?,?,?,?)",
                     (tid, s["matric"], now(), kind, snap))
        n = x["warns"] + 1
        db().execute("UPDATE live_attempts SET warns=?, leaves=leaves+? WHERE test_id=? AND matric=?",
                     (n, 1 if kind in ("hidden", "blur") else 0, tid, s["matric"]))
        reason = ""
        if n >= MAX_WARN:
            counts = {}
            for r in db().execute("SELECT kind FROM live_events WHERE test_id=? AND matric=?", (tid, s["matric"])):
                counts[r["kind"]] = counts.get(r["kind"], 0) + 1
            reason = (f"Auto-submitted at {now()[11:16]} after {n} warnings: "
                      + ", ".join(f"{EVENTS[k]} {v}×" for k, v in counts.items()))
            t, x = attempt(tid, s["matric"])
            finish(t, x, reason)
        db().commit()
        return {"count": n, "limit": MAX_WARN, "done": n >= MAX_WARN, "reason": reason, "what": EVENT_MSG[kind],
                "counted": True}

    @app.route("/live/test/<int:tid>/events/<matric>")
    @A.login_required
    def live_test_events(tid, matric):
        t = test_row(tid)
        x = db().execute("SELECT * FROM live_attempts WHERE test_id=? AND matric=?", (tid, matric)).fetchone()
        ev = [dict(r) for r in db().execute("SELECT * FROM live_events WHERE test_id=? AND matric=? ORDER BY id",
                                            (tid, matric))]
        return render_template("live_test_events.html", t=t, x=x, ev=ev, EVENTS=EVENTS)

    @app.route("/live/test/<int:tid>/snap/<name>")
    @A.login_required
    def live_test_snap(tid, name):
        test_row(tid)
        p = os.path.join(snapdir, str(tid), os.path.basename(name))
        if not os.path.exists(p):
            abort(404)
        return send_file(p, mimetype="image/jpeg")

    @app.route("/live/rules", methods=["POST"])
    @A.login_required
    def live_rules_save():
        if me()["role"] not in ("admin", "hod"):
            abort(403)
        for k in ("att", "test"):
            v = (request.form.get(k) or "").strip()
            db().execute("INSERT OR REPLACE INTO settings(key, value) VALUES(?,?)", (f"live_rules_{k}", v[:3000]))
        from flask import g
        g.pop("_settings", None)
        db().commit()
        flash("Rules saved — students read them before marking attendance and before every test.", "ok")
        return redirect(url_for("live_hub"))
