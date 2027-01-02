"""3.0 Dec: 📲 SEND TO WHATSAPP (one tap, from your own WhatsApp).

WhatsApp does not let an app post into a group by itself (Meta's group sending is only for verified businesses,
8 people a group, paid). So the app prepares everything: the message, the comment of the HOD / Examiner /
supervisor (signed with name and role) and the file (PDF / Word / Excel), then opens WhatsApp ready to send:
* on a phone: the share screen with the file attached (pick the group, tap Send);
* on the PC: WhatsApp Desktop or WhatsApp Web with the message typed (the file is saved, drop it in the chat).
To one person: the chat with that person opens directly (his number is in his profile).

Requests: "Please send your course outline" goes to the group with a link; every staff member answers in the app
(text and / or a file), the requester sees who has answered and reminds the rest with one tap.
"""
import json
import os
import re
import secrets
from urllib.parse import quote

from allocation import EDITORS, norm_code

SCHEMA = """
CREATE TABLE IF NOT EXISTS wa_groups (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, link TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '', pos INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS wa_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, user_id INTEGER, kind TEXT NOT NULL DEFAULT '',
    grp TEXT NOT NULL DEFAULT '', text TEXT NOT NULL DEFAULT '', files TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS wa_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT, owner_id INTEGER, fname TEXT NOT NULL, stored TEXT NOT NULL, at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS wa_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '', due TEXT NOT NULL DEFAULT '',
    want_file INTEGER NOT NULL DEFAULT 0, who TEXT NOT NULL DEFAULT 'staff', created_by INTEGER, created_at TEXT NOT NULL,
    closed INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS wa_replies (
    req_id INTEGER NOT NULL, user_id INTEGER NOT NULL, at TEXT NOT NULL, text TEXT NOT NULL DEFAULT '',
    fname TEXT NOT NULL DEFAULT '', stored TEXT NOT NULL DEFAULT '', PRIMARY KEY (req_id, user_id)
);
"""
STAFF_ROLES = ("admin", "hod", "examiner", "coordinator", "lecturer")
LEVELS_OF = {"ND I": "ND 1", "ND II": "ND 2", "HND I": "HND 1", "HND II": "HND 2"}


def wa_number(raw):
    """'0803 123 4567' / '+234 803...' -> '2348031234567' (Nigeria), '' when not a phone number."""
    d = re.sub(r"\D", "", str(raw or ""))
    if not d:
        return ""
    if d.startswith("00"):
        d = d[2:]
    if d.startswith("0") and len(d) == 11:
        d = "234" + d[1:]
    elif len(d) == 10 and d[0] in "789":
        d = "234" + d
    return d if 10 <= len(d) <= 15 else ""


def wa_link(text, number=""):
    return f"https://wa.me/{number}?text={quote(text)}" if number else f"https://wa.me/?text={quote(text)}"


def register(A):
    from flask import abort, flash, g, jsonify, redirect, render_template, request, send_file, url_for

    app, db, now = A.app, A.db, A.now
    con = A.connect()
    con.executescript(SCHEMA)
    if "whatsapp" not in {r[1] for r in con.execute("PRAGMA table_info(users)")}:
        con.execute("ALTER TABLE users ADD COLUMN whatsapp TEXT NOT NULL DEFAULT ''")
    con.commit()
    con.close()

    def folder():
        d = os.path.join(str(A.DATA_DIR), "wa_files")
        os.makedirs(d, exist_ok=True)
        return d

    def me():
        return A.current_user()

    def editor(u=None):
        u = u or me()
        return bool(u) and u["role"] in EDITORS

    def lead(u=None):
        """Who can message the department's groups: HOD, Examiner, the person who looks after the app, the
        project coordinator."""
        u = u or me()
        return bool(u) and u["role"] in EDITORS + ("coordinator",)

    def app_link():
        """The address the staff and students open (the PC's name or number on the WiFi / hotspot)."""
        try:
            import netserve
            for _label, url, _n in netserve.addresses(A.PORT):
                return url
        except Exception:                                    # noqa: BLE001
            pass
        return request.host_url.rstrip("/")

    def signed(text, comment=""):
        u = me()
        role = {"admin": "for the Department", "hod": "HOD", "examiner": "Examiner", "coordinator": "Project Coordinator",
                "lecturer": "Lecturer"}.get(u["role"], "") if u else ""
        out = text.rstrip()
        if comment.strip():
            out += f"\n\n*Note:* {comment.strip()}"
        if u:
            who = u["full_name"] if u["role"] != "admin" or A.PERSONAL else (A.setting("department") or u["full_name"])
            out += f"\n\n_{who}{', ' + role if role and u['role'] != 'admin' else ''}_"
        return out

    def ses_sem():
        a = request.values
        ss = A.known_sessions() or [""]
        ses = a.get("session") or ss[0]
        sem = a.get("semester") if a.get("semester") in ("First", "Second") else ""
        if not sem:
            try:
                r = db().execute("SELECT semester FROM allocations WHERE session=? ORDER BY semester='Second' DESC LIMIT 1",
                                 (ses,)).fetchone()
                sem = r[0] if r else "First"
            except Exception:                                # noqa: BLE001
                sem = "First"
        return ses, sem

    def number_of(uid):
        r = db().execute("SELECT whatsapp FROM users WHERE id=?", (uid,)).fetchone()
        return wa_number(r["whatsapp"]) if r else ""

    # ----------------------------------------------------------- what is owed ---
    def results_missing(ses, sem):
        """[(user_id, staff name, [codes])] of allocated courses whose result has not been sent."""
        sent = {norm_code(r[0]) for r in db().execute(
            "SELECT course_code FROM sheets WHERE status='APPROVED' AND session=? AND semester=?", (ses, sem))}
        out = {}
        try:
            for a in db().execute("SELECT a.code, a.cls, a.practical, st.name, st.user_id FROM allocations a JOIN staff st"
                                  " ON st.id=a.staff_id WHERE a.session=? AND a.semester=? ORDER BY st.name, a.code",
                                  (ses, sem)):
                if a["practical"] or norm_code(a["code"]) in sent:
                    continue
                out.setdefault((a["user_id"], a["name"]), []).append(
                    f"{norm_code(a['code'])} ({re.sub(' Civil$', '', a['cls'] or '')})")
        except Exception:                                    # noqa: BLE001
            pass
        return [(k[0], k[1], v) for k, v in out.items()]

    def exams_missing(ses, sem):
        try:
            c = A.exam_collate(ses, sem)
        except Exception:                                    # noqa: BLE001
            return [], ""
        rows = [(m["user_id"], m["staff"], [f"{x['code']} ({' and '.join(x['need'])})" for x in m["courses"]])
                for m in c["missing"]]
        return rows, c.get("due") or ""

    def prac_waiting(ses, sem, prog=""):
        rows = {}
        try:
            for g_ in A.prac_coverage(ses, [sem], prog):
                for x in g_["waiting"]:
                    for uid, name, _po in x["lect"][:1]:
                        rows.setdefault((uid, name), []).append(f"{x['code']} ({x['total']} practicals)")
        except Exception:                                    # noqa: BLE001
            pass
        return [(k[0], k[1], v) for k, v in rows.items()]

    def due_text(d):
        if not d:
            return ""
        from datetime import date
        try:
            return date.fromisoformat(d[:10]).strftime("%A %d %B %Y")
        except ValueError:
            return d

    # ----------------------------------------------------------- the messages ---
    def build(k):
        """-> {'title', 'text', 'files': [(url, label, on)], 'people': [(uid, name, text)], 'who': 'group'|'class'}"""
        a = request.values
        ses, sem = ses_sem()
        link = app_link()
        out = {"title": "Message", "text": "", "files": [], "people": [], "who": "group", "k": k}

        def three(endpoint, label, **kw):
            """The three exports rule: PDF, Word and Excel, all sent."""
            return [(url_for(endpoint, fmt=f, **kw), f"{label} ({n})", True)
                    for f, n in (("pdf", "PDF"), ("docx", "Word"), ("xlsx", "Excel"))]

        def lst(rows):
            return "\n".join(f"{i}. {name or 'Not linked to an account'}: {', '.join(c)}" for i, (_u, name, c) in
                             enumerate(rows, 1))

        if k == "res_start":
            due = A.due_of(ses, sem) if hasattr(A, "due_of") else ""
            out.update(title="Result preparation has started", text=(
                f"*{sem} semester {ses} results*\n\nResult preparation has started. Every lecturer should prepare the"
                f" result of each allocated course in the app and send it" + (f" by *{due_text(due)}*." if due else ".")
                + f"\n\nOpen the app: {link}"))
        elif k == "res_missing":
            rows = results_missing(ses, sem)
            due = A.due_of(ses, sem) if hasattr(A, "due_of") else ""
            out.update(title="Results not yet sent", text=(
                f"*{sem} semester {ses}: results not yet sent*\n\n" + (lst(rows) if rows else "Every allocated course"
                                                                         " has been sent. Thank you all.")
                + (f"\n\nDue date: *{due_text(due)}*" if due and rows else "") + f"\n\nOpen the app: {link}"))
            out["people"] = [(u, n, f"Good day {n}. Please send the result of {', '.join(c)} ({sem} semester {ses}) in"
                                    f" the app" + (f" by {due_text(due)}" if due else "") + f". {link}") for u, n, c in rows]
            out["files"] = three("collation_report", "Results collation", session=ses, semester=sem)
        elif k == "res_done":
            rows = results_missing(ses, sem)
            n_all = 0
            try:
                n_all = db().execute("SELECT COUNT(DISTINCT REPLACE(code,' ','')) FROM allocations WHERE session=? AND"
                                     " semester=? AND practical=0", (ses, sem)).fetchone()[0]
            except Exception:                                # noqa: BLE001
                pass
            got = max(n_all - sum(len(c) for _u, _n, c in rows), 0)
            out.update(title="Results received", text=(
                f"*{sem} semester {ses} results*\n\n{got} of {n_all} allocated course result(s) have been received"
                + (". All results are complete." if not rows else f". Still awaited:\n{lst(rows)}")))
            out["files"] = three("collation_report", "Results collation", session=ses, semester=sem)
            for lv in ("ND I", "ND II", "HND I", "HND II"):
                if db().execute("SELECT 1 FROM sheets WHERE status='APPROVED' AND session=? AND semester=? AND level=?"
                                " LIMIT 1", (ses, sem, lv)).fetchone():
                    out["files"] += three("broadsheet_export", f"Broadsheet {lv}", session=ses, semester=sem, level=lv)
        elif k == "res_released":
            lv = a.get("level") or ""
            out.update(title="Results released (class group)", who="class", text=(
                f"*{lv + ' ' if lv else ''}{sem} semester {ses} results*\n\nThe results are now out. Sign in with your"
                f" matric number to see yours: {link}/student\n\nIf you have a complaint about a result, send it in the"
                f" app (Complaints) within the time allowed."))
        elif k == "sfr":
            q = {x: a.get(x) for x in ("session", "level", "mode", "approved", "src") if a.get(x)}
            out.update(title="Success Failure Rate", text=(
                f"*Success Failure Rate*{(' ' + a.get('level')) if a.get('level') else ''}"
                f"{(', ' + a.get('session')) if a.get('session') else ''}\n\nPlease find the Success Failure Rate attached."))
            out["files"] = three("accreditation_export", "Success Failure Rate", **q)
        elif k == "exam_due":
            rows, due = exams_missing(ses, sem)
            out.update(title="Exam questions owed", text=(
                f"*{sem} semester {ses} exam questions*\n\n"
                + (f"Due date: *{due_text(due)}*\n\n" if due else "")
                + (f"Still owed:\n{lst(rows)}" if rows else "All exam questions (theory and CBT) have been sent. Thank you.")
                + f"\n\nOpen the app: {link}"))
            out["people"] = [(u, n, f"Good day {n}. Please send the exam questions of {', '.join(c)} ({sem} semester {ses})"
                                    f" in the app" + (f" by {due_text(due)}" if due else "") + f". {link}") for u, n, c in rows]
            out["files"] = three("exam_collation_report", "Exam questions collation", session=ses, semester=sem)
        elif k == "allocation":
            out.update(title="Course allocation", text=(
                f"*Course allocation, {sem} semester {ses}*\n\nPlease find the course allocation attached. Each lecturer"
                f" also sees his own courses in the app: {link}"))
            out["files"] = three("allocation_export", "Course allocation", session=ses, semester=sem)
        elif k == "nelfund":
            lv = a.get("level") or "all"
            what = "all levels" if lv == "all" else lv
            out.update(title="NELFUND list", text=(f"*NELFUND student information: {what}*\n\nPlease find the list attached."))
            out["files"] = three("nelfund_export", f"NELFUND {what}", level=lv, cols=a.get("cols", ""))
        elif k == "timetable":
            out.update(title="Time table", text=(
                f"*Time table, {sem} semester {ses}*\n\nPlease find the time table attached."))
            out["files"] = three("timetable_export", "Time table", session=ses, semester=sem)
        elif k == "projects":
            out.update(title="Project supervision", text=(
                f"*Project supervision, {ses}*\n\nPlease find the list of students and their supervisors attached."
                f" Students should meet their supervisors."))
            out["files"] = three("projects_export", "Project supervision", session=ses)
        elif k == "prac_tell":
            lines = []
            try:
                for g_ in A.prac_coverage(ses, [sem], a.get("prog") or ""):
                    for x in g_["rows"]:
                        if x["total"] and not x["nil"]:
                            who_ = ", ".join(l_[1] for l_ in x["lect"][:2]) or "not allocated"
                            lines.append(f"{x['code']} {x['title']}: *{x['total']}* practicals ({who_})")
            except Exception:                                # noqa: BLE001
                pass
            out.update(title="Practicals this semester", text=(
                f"*Practicals, {sem} semester {ses}*\n\n" + ("\n".join(lines) or "No course with practicals found.")
                + f"\n\nEach lecturer sees what to cover in the app, and enters the number of practicals carried out"
                  f" (Dashboard). {link}"))
            pq = {"session": ses, "semester": sem}
            if a.get("prog"):
                pq["prog"] = a.get("prog")
            out["files"] = three("prac_export", "Practical coverage", **pq)
        elif k == "prac_waiting":
            rows = prac_waiting(ses, sem, a.get("prog") or "")
            out.update(title="Practical numbers not yet entered", text=(
                f"*Practical coverage, {sem} semester {ses}*\n\n"
                + (f"Please enter the number of practicals carried out:\n{lst(rows)}" if rows else
                   "Every lecturer has entered the number of practicals carried out. Thank you.") + f"\n\n{link}"))
            out["people"] = [(u, n, f"Good day {n}. Please enter the number of practicals you carried out in"
                                    f" {', '.join(c)} ({sem} semester {ses}) on your Dashboard in the app. {link}")
                             for u, n, c in rows]
            pq = {"session": ses, "semester": sem}
            if a.get("prog"):
                pq["prog"] = a.get("prog")
            out["files"] = three("prac_export", "Practical coverage", **pq)
        elif k == "prac_form":
            q = {"session": ses, "semester": sem}
            if a.get("prog"):
                q["prog"] = a.get("prog")
            out.update(title="Practical coverage form", text=f"*Practical coverage, {sem} semester {ses}*\n\nPlease find"
                                                              f" the practical coverage attached.")
            out["files"] = three("prac_export", "Practical coverage", **q)
        elif k == "outline":
            cid = a.get("cid") or ""
            r = db().execute("SELECT * FROM curriculum WHERE id=?", (cid,)).fetchone() if cid.isdigit() else None
            if r:
                out.update(title=f"Course outline {r['code']}", who="class", text=(
                    f"*{r['code']} {r['title']}*\n\nPlease find the course outline (NBTE curriculum) attached."))
                out["files"] = [(url_for("course_content", cid=r["id"]), f"{r['code']} course outline (PDF)", True)]
        elif k == "request":
            rid = a.get("rid") or ""
            r = db().execute("SELECT * FROM wa_requests WHERE id=?", (rid,)).fetchone() if rid.isdigit() else None
            if r:
                out.update(title="Request", text=(
                    f"*{r['title']}*\n\n{r['body']}" + (f"\n\nPlease respond by *{due_text(r['due'])}*." if r["due"] else "")
                    + f"\n\nRespond in the app here: {link}{url_for('req_view', rid=r['id'])}"))
                waiting = req_waiting(r)
                out["people"] = [(u["id"], u["full_name"], f"Good day {u['full_name']}. Reminder: {r['title']}."
                                  f" Please respond in the app: {link}{url_for('req_view', rid=r['id'])}") for u in waiting]
        elif k == "notice":
            out.update(title="Meeting or notice", text="")
        elif k == "test":
            tid = a.get("tid") or ""
            t = db().execute("SELECT * FROM live_tests WHERE id=?", (tid,)).fetchone() if tid.isdigit() else None
            if t:
                rows = db().execute("SELECT * FROM live_attempts WHERE test_id=?", (t["id"],)).fetchall()
                tot = []
                for x in rows:
                    try:
                        m = sum(float(v) for v in json.loads(x["manual"] or "{}").values())
                    except (ValueError, TypeError, AttributeError):
                        m = 0
                    tot.append((x["auto"] or 0) + m)
                if tot:
                    pm = t["out_of"] * 0.4
                    body = (f"{len(tot)} student(s) wrote it. Average {sum(tot) / len(tot):.1f} of {t['out_of']:g},"
                            f" highest {max(tot):.1f}, {sum(1 for v in tot if v >= pm)} scored 40% or more.")
                else:
                    body = "Date and time: ______\nVenue: ______\nCome with your phone; the join code is given in class."
                out.update(title=f"{t['code']} {t['name']}", who="class",
                           text=f"*{t['code']} {t['name']}* ({t['level']}, {t['semester']} semester {t['session']})\n\n{body}")
                if tot:
                    out["files"] = three("live_test_scores", f"{t['code']} {t['name']} scores", tid=t["id"])
        elif k == "assignment":
            aid = a.get("aid") or ""
            x = db().execute("SELECT * FROM assignments WHERE id=?", (aid,)).fetchone() if aid.isdigit() else None
            if x:
                out.update(title=f"Assignment {x['code']}", who="class", text=(
                    f"*{x['code']} assignment: {x['title']}*\n\n{x['details'] or ''}\n\nSubmit in the app by"
                    f" *{x['due_at'].replace('T', ' ')[:16]}*: {link}/student"))
                if x["fname"]:
                    out["files"] = [(url_for("asg_attachment", aid=x["id"]), x["fname"], True)]
        elif k == "backup":
            last = ""
            try:
                fs = sorted((f for f in os.listdir(A.AUTO.folder) if f.endswith(".zip")),
                            key=lambda f: os.path.getmtime(os.path.join(A.AUTO.folder, f)))
                if fs:
                    from datetime import datetime
                    last = datetime.fromtimestamp(os.path.getmtime(os.path.join(A.AUTO.folder, fs[-1]))) \
                        .strftime("%d %B %Y at %I:%M %p")
            except Exception:                                # noqa: BLE001
                pass
            out.update(title="Backup", text=("*TOPS Result Web backup*\n\n" + (f"✔ The last backup was made on {last}."
                                             if last else "⚠ No backup has been made yet. Open the app and make one.")))
        else:
            out.update(title="Message", text="")
        return out

    KINDS = [
        ("Results", [("res_start", "Result preparation has started"), ("res_missing", "Who has not sent results"),
                     ("res_done", "Results received (with the Broadsheets)"), ("res_released", "Results released (class group)"),
                     ("sfr", "Success Failure Rate")]),
        ("Planning", [("allocation", "Course allocation"), ("timetable", "Time table"),
                      ("projects", "Project supervision list"), ("prac_tell", "Practicals: what each course covers"),
                      ("prac_waiting", "Practicals: who has not entered"), ("prac_form", "Practical coverage form"),
                      ("exam_due", "Exam questions: due date and who owes")]),
        ("Other", [("notice", "Meeting notice or minutes (with a file)"), ("free", "Any message"), ("backup", "Backup report")]),
    ]

    # ------------------------------------------------------------- composer ---
    @app.route("/whatsapp/send")
    @A.login_required
    def wa_send():
        k = request.args.get("k") or "free"
        if k in ("res_start", "res_missing", "res_done", "sfr", "exam_due", "prac_tell", "prac_waiting", "prac_form",
                 "backup") and not editor():
            abort(403)
        if k == "nelfund" and not (A.current_user() and A.current_user()["role"] in ("hod", "admin")):
            abort(403)
        if k in ("allocation", "timetable", "projects", "notice", "request", "res_released") and not lead():
            abort(403)
        m = build(k)
        fid = request.args.get("fid") or ""
        if fid.isdigit():
            f = db().execute("SELECT * FROM wa_files WHERE id=?", (fid,)).fetchone()
            if f:
                m["files"].append((url_for("wa_file", fid=f["id"]), f["fname"], True))
        groups = db().execute("SELECT * FROM wa_groups ORDER BY pos, name").fetchall()
        return render_template("wa_send.html", msg=m, groups=groups, k=k, args=request.args, signed=signed(m["text"]),
                               sig=signed("").strip(), people_url=url_for("wa_people", **request.args) if m["people"] else "")

    @app.route("/whatsapp/people")
    @A.login_required
    def wa_people():
        if not lead():
            abort(403)
        m = build(request.args.get("k") or "")
        rows = []
        for uid, name, text in m["people"]:
            n = number_of(uid) if uid else ""
            rows.append({"name": name, "num": n, "url": wa_link(signed(text), n) if n else "",
                         "any": wa_link(signed(text))})
        return render_template("wa_people.html", msg=m, rows=rows, back=url_for("wa_send", **request.args))

    @app.route("/whatsapp/log", methods=["POST"])
    @A.login_required
    def wa_log():
        f = request.form
        db().execute("INSERT INTO wa_log(at, user_id, kind, grp, text, files) VALUES(?,?,?,?,?,?)",
                     (now(), me()["id"], (f.get("k") or "")[:30], (f.get("grp") or "")[:80], (f.get("text") or "")[:4000],
                      (f.get("files") or "")[:1000]))
        db().commit()
        return jsonify(ok=True)

    @app.route("/whatsapp/upload", methods=["POST"])
    @A.login_required
    def wa_upload():
        if not lead():
            abort(403)
        x = request.files.get("file")
        back = {k: v for k, v in request.form.items() if k in ("k", "session", "semester", "level", "prog")}
        if not x or not x.filename:
            flash("Choose a file to attach.", "warn")
            return redirect(url_for("wa_send", **back))
        name = re.sub(r"[^\w .()-]+", "_", os.path.basename(x.filename))[:120] or "file"
        stored = secrets.token_hex(8) + os.path.splitext(name)[1].lower()
        x.save(os.path.join(folder(), stored))
        fid = db().execute("INSERT INTO wa_files(owner_id, fname, stored, at) VALUES(?,?,?,?)",
                           (me()["id"], name, stored, now())).lastrowid
        db().commit()
        return redirect(url_for("wa_send", fid=fid, **back))

    @app.route("/whatsapp/file/<int:fid>")
    @A.login_required
    def wa_file(fid):
        f = db().execute("SELECT * FROM wa_files WHERE id=?", (fid,)).fetchone()
        if not f:
            abort(404)
        p = os.path.join(folder(), f["stored"])
        if not os.path.isfile(p):
            abort(404)
        return send_file(p, as_attachment=True, download_name=f["fname"])

    # ------------------------------------------------------------- hub ---
    @app.route("/whatsapp", methods=["GET", "POST"])
    @A.login_required
    def wa_hub():
        if not lead():
            abort(403)
        u = me()
        if request.method == "POST":
            f = request.form
            act = f.get("act")
            if act == "grp_add" and (f.get("name") or "").strip():
                db().execute("INSERT INTO wa_groups(name, link, note) VALUES(?,?,?)",
                             (f["name"].strip()[:80], (f.get("link") or "").strip()[:200], (f.get("note") or "").strip()[:200]))
                flash("✔ Group added.", "ok")
            elif act == "grp_del" and (f.get("gid") or "").isdigit():
                db().execute("DELETE FROM wa_groups WHERE id=?", (int(f["gid"]),))
                flash("Group removed from the list.", "ok")
            elif act == "me":
                db().execute("UPDATE users SET whatsapp=? WHERE id=?", ((f.get("whatsapp") or "").strip()[:30], u["id"]))
                flash("✔ Your WhatsApp number is saved.", "ok")
            db().commit()
            return redirect(url_for("wa_hub"))
        ses, sem = ses_sem()
        groups = db().execute("SELECT * FROM wa_groups ORDER BY pos, name").fetchall()
        log_ = db().execute("SELECT l.*, u.full_name FROM wa_log l LEFT JOIN users u ON u.id=l.user_id ORDER BY l.id DESC"
                            " LIMIT 15").fetchall()
        reqs = req_list()
        n_nums = db().execute("SELECT COUNT(*) FROM users WHERE whatsapp<>'' AND COALESCE(status,'active')='active'"
                              ).fetchone()[0]
        n_staff = db().execute("SELECT COUNT(*) FROM users WHERE COALESCE(status,'active')='active'").fetchone()[0]
        return render_template("wa_hub.html", kinds=KINDS, groups=groups, log=log_, ses=ses, sem=sem,
                               sessions=A.known_sessions(), reqs=reqs, n_nums=n_nums, n_staff=n_staff,
                               editor=editor(), levels=list(LEVELS_OF))

    @app.route("/whatsapp/numbers", methods=["GET", "POST"])
    @A.login_required
    def wa_numbers():
        if not editor():
            abort(403)
        if request.method == "POST":
            n = 0
            for k, v in request.form.items():
                if k.startswith("w_") and k[2:].isdigit():
                    db().execute("UPDATE users SET whatsapp=? WHERE id=?", (v.strip()[:30], int(k[2:])))
                    n += 1
            db().commit()
            flash("✔ WhatsApp numbers saved.", "ok")
            return redirect(url_for("wa_numbers"))
        rows = db().execute("SELECT id, full_name, role, whatsapp FROM users WHERE COALESCE(status,'active')='active'"
                            " ORDER BY full_name").fetchall()
        return render_template("wa_numbers.html", rows=rows, ok=wa_number)

    @app.route("/whatsapp/me", methods=["POST"])
    @A.login_required
    def wa_me():
        db().execute("UPDATE users SET whatsapp=? WHERE id=?", ((request.form.get("whatsapp") or "").strip()[:30], me()["id"]))
        db().commit()
        flash("✔ Your WhatsApp number is saved.", "ok")
        back = request.form.get("back") or ""
        return redirect(back if back.startswith("/") else url_for("dashboard"))

    app.add_template_global(lambda: (me()["whatsapp"] if me() and "whatsapp" in me().keys() else ""), "my_whatsapp")
    app.add_template_global(lead, "wa_lead")

    # ------------------------------------------------------------- requests ---
    def req_people(r):
        roles = ("hod", "examiner", "coordinator", "lecturer") if r["who"] == "staff" else ("lecturer", "coordinator")
        return db().execute(f"SELECT id, full_name, role, whatsapp FROM users WHERE role IN ({','.join('?' * len(roles))})"
                            " AND COALESCE(status,'active')='active' AND id<>? ORDER BY full_name",
                            (*roles, r["created_by"] or 0)).fetchall()

    def req_waiting(r):
        got = {x[0] for x in db().execute("SELECT user_id FROM wa_replies WHERE req_id=?", (r["id"],))}
        return [p for p in req_people(r) if p["id"] not in got]

    def req_list():
        u = me()
        rows = []
        for r in db().execute("SELECT r.*, u.full_name AS by_name FROM wa_requests r LEFT JOIN users u ON"
                              " u.id=r.created_by ORDER BY r.closed, r.id DESC LIMIT 30"):
            n_got = db().execute("SELECT COUNT(*) FROM wa_replies WHERE req_id=?", (r["id"],)).fetchone()[0]
            rows.append(dict(r, got=n_got, of=len(req_people(r)), mine=r["created_by"] == u["id"]))
        return rows

    def my_open_requests():
        u = me()
        if not u:
            return []
        if getattr(g, "_my_reqs", None) is None:
            g._my_reqs = [dict(r) for r in db().execute(
                "SELECT r.* FROM wa_requests r WHERE r.closed=0 AND r.created_by<>? AND NOT EXISTS (SELECT 1 FROM"
                " wa_replies x WHERE x.req_id=r.id AND x.user_id=?) AND (r.who='staff' OR ? IN ('lecturer',"
                " 'coordinator')) ORDER BY r.id DESC", (u["id"], u["id"], u["role"]))]
        return g._my_reqs

    app.add_template_global(my_open_requests, "my_requests")

    def answer_api(u, rid, text, fname="", data=None):
        """The phone app: answer a request -> (ok, message)."""
        r = db().execute("SELECT * FROM wa_requests WHERE id=?", (rid,)).fetchone()
        if not r:
            return False, "That request was removed."
        if r["closed"]:
            return False, f"The request '{r['title']}' was closed."
        stored = ""
        if data:
            fname = re.sub(r"[^\w .()-]+", "_", os.path.basename(fname or "file"))[:120] or "file"
            stored = secrets.token_hex(8) + os.path.splitext(fname)[1].lower()
            with open(os.path.join(folder(), stored), "wb") as fh:
                fh.write(data)
        old = db().execute("SELECT * FROM wa_replies WHERE req_id=? AND user_id=?", (rid, u["id"])).fetchone()
        if old and not stored:
            fname, stored = old["fname"], old["stored"]
        if not (text or "").strip() and not stored:
            return False, "Empty answer."
        db().execute("INSERT OR REPLACE INTO wa_replies(req_id, user_id, at, text, fname, stored) VALUES(?,?,?,?,?,?)",
                     (rid, u["id"], now(), (text or "").strip()[:3000], fname if stored else "", stored))
        if r["created_by"] and getattr(A, "note_staff", None):
            A.note_staff(r["created_by"], f"{u['full_name']} answered: {r['title']}", f"/requests/{rid}", "📨")
        return True, f"Answer sent: {r['title']}"

    def open_for(u):
        return [dict(r) for r in db().execute(
            "SELECT r.*, (SELECT text FROM wa_replies x WHERE x.req_id=r.id AND x.user_id=?) AS my_text,"
            " (SELECT fname FROM wa_replies x WHERE x.req_id=r.id AND x.user_id=?) AS my_file FROM wa_requests r"
            " WHERE r.closed=0 AND r.created_by<>? AND (r.who='staff' OR ? IN ('lecturer', 'coordinator'))"
            " ORDER BY r.id DESC LIMIT 30", (u["id"], u["id"], u["id"], u["role"]))]

    A.req_answer_api = answer_api
    A.req_open_for = open_for

    @app.route("/requests/new", methods=["POST"])
    @A.login_required
    def req_new():
        if not lead():
            abort(403)
        f = request.form
        title = " ".join((f.get("title") or "").split())[:150]
        if not title:
            flash("Type what you are asking for.", "warn")
            return redirect(url_for("wa_hub"))
        rid = db().execute("INSERT INTO wa_requests(title, body, due, want_file, who, created_by, created_at)"
                           " VALUES(?,?,?,?,?,?,?)", (title, (f.get("body") or "").strip()[:2000], (f.get("due") or "")[:10],
                                                      1 if f.get("want_file") else 0,
                                                      f.get("who") if f.get("who") in ("staff", "lecturers") else "staff",
                                                      me()["id"], now())).lastrowid
        r = db().execute("SELECT * FROM wa_requests WHERE id=?", (rid,)).fetchone()
        for p in req_people(r):
            if getattr(A, "note_staff", None):
                A.note_staff(p["id"], f"Request: {title}" + (f" (by {due_text(r['due'])})" if r["due"] else ""),
                             url_for("req_view", rid=rid), "📨")
        A.log("request to staff", None, title)
        db().commit()
        flash("✔ Request made. Everyone sees it in the app. Now send it to the WhatsApp group.", "ok")
        return redirect(url_for("wa_send", k="request", rid=rid))

    @app.route("/requests/<int:rid>", methods=["GET", "POST"])
    @A.login_required
    def req_view(rid):
        u = me()
        r = db().execute("SELECT r.*, u.full_name AS by_name FROM wa_requests r LEFT JOIN users u ON u.id=r.created_by"
                         " WHERE r.id=?", (rid,)).fetchone()
        if not r:
            abort(404)
        owner = r["created_by"] == u["id"] or editor(u)
        if request.method == "POST":
            f = request.form
            if f.get("act") in ("close", "open") and owner:
                db().execute("UPDATE wa_requests SET closed=? WHERE id=?", (1 if f["act"] == "close" else 0, rid))
                db().commit()
                return redirect(url_for("req_view", rid=rid))
            text = (f.get("text") or "").strip()[:3000]
            x = request.files.get("file")
            fname = stored = ""
            if x and x.filename:
                fname = re.sub(r"[^\w .()-]+", "_", os.path.basename(x.filename))[:120] or "file"
                stored = secrets.token_hex(8) + os.path.splitext(fname)[1].lower()
                x.save(os.path.join(folder(), stored))
            if not text and not stored:
                flash("Type your answer or attach the file.", "warn")
                return redirect(url_for("req_view", rid=rid))
            old = db().execute("SELECT * FROM wa_replies WHERE req_id=? AND user_id=?", (rid, u["id"])).fetchone()
            if old and not stored:
                fname, stored = old["fname"], old["stored"]
            db().execute("INSERT OR REPLACE INTO wa_replies(req_id, user_id, at, text, fname, stored) VALUES(?,?,?,?,?,?)",
                         (rid, u["id"], now(), text, fname, stored))
            if r["created_by"] and getattr(A, "note_staff", None):
                A.note_staff(r["created_by"], f"{u['full_name']} answered: {r['title']}", url_for("req_view", rid=rid), "📨")
            db().commit()
            flash("✔ Sent. Thank you.", "ok")
            return redirect(url_for("req_view", rid=rid))
        mine = db().execute("SELECT * FROM wa_replies WHERE req_id=? AND user_id=?", (rid, u["id"])).fetchone()
        replies = db().execute("SELECT x.*, u.full_name FROM wa_replies x JOIN users u ON u.id=x.user_id WHERE x.req_id=?"
                               " ORDER BY x.at", (rid,)).fetchall() if owner else []
        waiting = req_waiting(r) if owner else []
        return render_template("wa_request.html", r=r, owner=owner, mine=mine, replies=replies, waiting=waiting,
                               due=due_text(r["due"]))

    @app.route("/requests/<int:rid>/file/<int:uid>")
    @A.login_required
    def req_file(rid, uid):
        u = me()
        r = db().execute("SELECT * FROM wa_requests WHERE id=?", (rid,)).fetchone()
        if not r or not (r["created_by"] == u["id"] or editor(u) or uid == u["id"]):
            abort(403)
        x = db().execute("SELECT * FROM wa_replies WHERE req_id=? AND user_id=?", (rid, uid)).fetchone()
        if not x or not x["stored"]:
            abort(404)
        return send_file(os.path.join(folder(), x["stored"]), as_attachment=True, download_name=x["fname"])
