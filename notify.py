"""v3.7 — 🔔 Notifications, and result deadlines with a submission tracker.

Notifications: a bell for every staff member and every student. Things that happen in the app (a result sent,
a comment, a live test opened, a complaint, a new assignment, …) drop a short note to the people concerned.
Deadlines: the HOD / Admin sets the date results of a semester are due; 📥 Received results then shows every
allocated course as Received / In draft / Not started, late ones in red, with a Remind button.
"""
from datetime import date

SCHEMA = """
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,                 -- staff | student
    who TEXT NOT NULL,                  -- user id (staff) or matric (student)
    icon TEXT NOT NULL DEFAULT '🔔', text TEXT NOT NULL, link TEXT NOT NULL DEFAULT '',
    at TEXT NOT NULL, seen INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_notes_who ON notes(kind, who, seen);
CREATE TABLE IF NOT EXISTS result_deadlines (
    session TEXT NOT NULL, semester TEXT NOT NULL, due_on TEXT NOT NULL,
    set_by INTEGER, set_at TEXT,
    PRIMARY KEY (session, semester)
);
"""
KEEP = 200            # notes kept per person


def register(A):
    from flask import abort, flash, redirect, render_template, request, url_for

    app, db, now = A.app, A.db, A.now
    con = A.connect()
    con.executescript(SCHEMA)
    con.commit()
    con.close()

    # ------------------------------------------------------------------ sending ---
    def add(kind, who, text, link="", icon="🔔"):
        if who in (None, "") or not A.feature_on("notes"):
            return
        who = str(who).strip().upper() if kind == "student" else str(who)
        db().execute("INSERT INTO notes(kind, who, icon, text, link, at) VALUES(?,?,?,?,?,?)",
                     (kind, who, icon, text[:300], link or "", now()))
        old = db().execute("SELECT id FROM notes WHERE kind=? AND who=? ORDER BY id DESC LIMIT -1 OFFSET ?",
                           (kind, who, KEEP)).fetchall()
        if old:
            db().execute(f"DELETE FROM notes WHERE id IN ({','.join(str(r[0]) for r in old)})")

    def to_staff(uid, text, link="", icon="🔔"):
        add("staff", uid, text, link, icon)

    def to_roles(roles, text, link="", icon="🔔", but=None):
        for r in db().execute(f"SELECT id FROM users WHERE role IN ({','.join('?' * len(roles))})"
                              " AND COALESCE(status,'active')<>'pending'", tuple(roles)).fetchall():
            if r["id"] != but:
                to_staff(r["id"], text, link, icon)

    def to_students(matrics, text, link="", icon="🔔"):
        for m in {str(x).strip().upper() for x in matrics if x}:
            add("student", m, text, link, icon)

    A.notify_staff, A.notify_roles, A.notify_students = to_staff, to_roles, to_students

    def event(kind, **kw):
        """Called from the other modules when something happens. Never breaks the action itself."""
        try:
            _event(kind, **kw)
        except Exception as exc:                                  # noqa: BLE001
            print("notify:", kind, exc)

    def _event(kind, **kw):
        if kind == "sent":                                        # a lecturer sent a result
            s = kw["sheet"]
            owner = db().execute("SELECT full_name FROM users WHERE id=?", (s["owner_id"],)).fetchone()
            name = owner["full_name"] if owner else "A lecturer"
            what = f"{s['course_code']} {s['level']}"
            to_roles(("hod", "examiner", "admin"), f"{name} sent the result of {what} ({s['semester']} {s['session']}).",
                     url_for("sheet_view", sheet_id=s["id"], tab="results"), "📥", but=s["owner_id"])
            if s["released_at"]:                                  # v4.6: a correction of a released result
                to_students([r["matric"] for r in A.sheet_scores(s["id"])],
                            f"Your result of {s['course_code']} {s['course_title'] or ''} ({s['semester']} {s['session']})"
                            " was corrected.", url_for("student_home", tab="results"), "📊")
        elif kind == "comment":                                   # a comment on a result
            s, u = kw["sheet"], kw["user"]
            link = url_for("sheet_view", sheet_id=s["id"], tab="results") + "#comments"
            if u["id"] != s["owner_id"]:
                to_staff(s["owner_id"], f"{u['full_name']} commented on your {s['course_code']} {s['level']} result.",
                         link, "💬")
            else:
                to_roles(("hod", "admin"), f"{u['full_name']} replied on {s['course_code']} {s['level']}.", link, "💬",
                         but=u["id"])
        elif kind == "staff_pending":                             # a lecturer registered himself
            to_roles(("hod", "admin"), f"{kw['name']} created a staff account and is waiting for your approval.",
                     url_for("users"), "👤")
        elif kind == "live_test":                                 # a live test opened
            t = kw["test"]
            to_students(kw["matrics"], f"Live test “{t['name']}” of {t['code']} is open now. Get the code from your "
                                       "lecturer.", url_for("stu_live"), "✍")

    A._notify_event = event
    A.note_staff = to_staff          # 3.0 Dec: practical coverage, WhatsApp requests

    # ------------------------------------------------------------------ reading ---
    def me_key():
        u = A.current_user()
        if u:
            return "staff", str(u["id"])
        cs = getattr(A, "current_student", None)
        s = cs() if cs else None
        if s:
            return "student", s["matric"].upper()
        return None, None

    def bell():
        kind, who = me_key()
        if not kind:
            return {"n": 0}
        n = db().execute("SELECT COUNT(*) FROM notes WHERE kind=? AND who=? AND seen=0", (kind, who)).fetchone()[0]
        return {"n": n, "kind": kind}

    app.add_template_global(bell, "bell")

    def page(kind, who, tpl, base):
        rows = [dict(r) for r in db().execute("SELECT * FROM notes WHERE kind=? AND who=? ORDER BY id DESC LIMIT 100",
                                              (kind, who))]
        db().execute("UPDATE notes SET seen=1 WHERE kind=? AND who=? AND seen=0", (kind, who))
        db().commit()
        return render_template(tpl, rows=rows, base=base)

    @app.route("/notes")
    @A.login_required
    def notes_page():
        return page("staff", str(A.current_user()["id"]), "notes.html", "base.html")

    @app.route("/s/notes")
    def stu_notes():
        kind, who = me_key()
        if kind != "student":
            return redirect(url_for("login"))
        return page("student", who, "notes.html", "student_base.html")

    @app.route("/notes/<int:nid>/go")
    def note_go(nid):
        kind, who = me_key()
        n = db().execute("SELECT * FROM notes WHERE id=? AND kind=? AND who=?", (nid, kind, who)).fetchone()
        if not n:
            abort(404)
        db().execute("UPDATE notes SET seen=1 WHERE id=?", (nid,))
        db().commit()
        return redirect(n["link"] or url_for("notes_page" if kind == "staff" else "stu_notes"))

    @app.route("/notes/clear", methods=["POST"])
    def notes_clear():
        kind, who = me_key()
        if not kind:
            abort(403)
        db().execute("DELETE FROM notes WHERE kind=? AND who=?", (kind, who))
        db().commit()
        return redirect(url_for("notes_page" if kind == "staff" else "stu_notes"))

    # ------------------------------------------------------------------ deadlines ---
    def due_of(ses, sem):
        if not A.feature_on("deadlines"):
            return ""
        r = db().execute("SELECT due_on FROM result_deadlines WHERE session=? AND semester=?", (ses, sem)).fetchone()
        return r["due_on"] if r else ""

    A.due_of = due_of

    @app.route("/inbox/due", methods=["POST"])
    @A.roles_required("hod", "admin")
    def inbox_due():
        f = request.form
        ses, sem, due = f.get("session") or "", f.get("semester") or "First", (f.get("due_on") or "").strip()
        if due:
            db().execute("INSERT OR REPLACE INTO result_deadlines(session, semester, due_on, set_by, set_at)"
                         " VALUES(?,?,?,?,?)", (ses, sem, due, A.current_user()["id"], now()))
            for uid in lecturers_of(ses, sem):
                to_staff(uid, f"Results of {sem} semester {ses} are due on {nice(due)}.", url_for("dashboard"), "📅")
            flash(f"Due date set: {nice(due)}. Every lecturer with an allocated course was told.", "ok")
        else:
            db().execute("DELETE FROM result_deadlines WHERE session=? AND semester=?", (ses, sem))
            flash("Due date removed.", "ok")
        A.log("result due date", None, f"{sem} {ses}: {due or 'none'}")
        db().commit()
        return redirect((request.values.get("back") if (request.values.get("back") or "").startswith("/") else url_for("inbox", session=ses, semester=sem)))

    def lecturers_of(ses, sem):
        try:
            return sorted({r[0] for r in db().execute(
                "SELECT st.user_id FROM allocations a JOIN staff st ON st.id=a.staff_id WHERE a.session=?"
                " AND a.semester=? AND st.user_id IS NOT NULL", (ses, sem))})
        except Exception:                                         # noqa: BLE001
            return []

    def nice(d):
        try:
            return date.fromisoformat(d).strftime("%a %d %b %Y")
        except ValueError:
            return d

    app.add_template_filter(nice, "nice_date")

    @app.route("/inbox/remind", methods=["POST"])
    @A.roles_required("hod", "admin", "examiner")
    def inbox_remind():
        f = request.form
        ses, sem = f.get("session") or "", f.get("semester") or "First"
        due = due_of(ses, sem)
        sent = 0
        for item in f.getlist("who"):                             # "user_id|CODE"
            uid, _, code = item.partition("|")
            if uid.isdigit():
                if f.get("what") == "exam":                           # 3.0 Nov: from Exam collation
                    edue = A.setting(f"exam_due|{ses}|{sem}") or ""
                    to_staff(int(uid), f"Reminder: please send the exam questions (theory and CBT) of {code}"
                             f" ({sem} {ses})" + (f", due {nice(edue)}." if edue else "."), url_for("exams"), "⏰")
                else:
                    to_staff(int(uid), f"Reminder: please send the result of {code} ({sem} {ses})"
                             + (f" — due {nice(due)}." if due else "."), url_for("saved_work"), "⏰")
                sent += 1
        A.log("remind lecturers", None, f"{sent} reminder(s) {sem} {ses}")
        db().commit()
        flash(f"{sent} reminder(s) sent." if sent else "Nobody to remind.", "ok" if sent else "warn")
        return redirect((request.values.get("back") if (request.values.get("back") or "").startswith("/") else url_for("inbox", session=ses, semester=sem)))

    def my_due():
        """The lecturer's dashboard line: due date + his allocated courses not sent yet."""
        u = A.current_user()
        if not u:
            return None
        try:
            mine = A.alloc_my_courses(u)
        except Exception:                                         # noqa: BLE001
            return None
        if not mine:
            return None
        ses, sem = mine[0]["session"], mine[0]["semester"]
        due = due_of(ses, sem)
        if not due:
            return None
        sent = {(r[0] or "").upper().replace(" ", "") for r in db().execute(
            "SELECT course_code FROM sheets WHERE owner_id=? AND session=? AND semester=? AND status='APPROVED'",
            (u["id"], ses, sem))}
        left = sorted({a["code"] for a in mine if (a["session"], a["semester"]) == (ses, sem)
                       and not a.get("practical") and a["code"].upper().replace(" ", "") not in sent})
        days = (date.fromisoformat(due) - date.today()).days if len(due) == 10 else None
        return {"ses": ses, "sem": sem, "due": due, "left": left, "days": days}

    app.add_template_global(my_due, "my_due")
