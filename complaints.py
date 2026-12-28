"""v3.7 — ⚑ Student result complaints. A student reports a problem with one course's score; the lecturer who sent the
result and the HOD see it, reply and mark it solved (after correcting and resending the result when needed).
Everything is kept, so complaints no longer travel by WhatsApp."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS complaints (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    matric TEXT NOT NULL, name TEXT NOT NULL DEFAULT '',
    sheet_id INTEGER, owner_id INTEGER,
    code TEXT NOT NULL, title TEXT NOT NULL DEFAULT '', session TEXT NOT NULL, semester TEXT NOT NULL,
    level TEXT NOT NULL DEFAULT '', score TEXT NOT NULL DEFAULT '', grade TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'OPEN',          -- OPEN | ANSWERED | SOLVED
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_cmp_m ON complaints(matric);
CREATE TABLE IF NOT EXISTS complaint_msgs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, cid INTEGER NOT NULL REFERENCES complaints(id) ON DELETE CASCADE,
    who TEXT NOT NULL, user_id INTEGER, name TEXT NOT NULL DEFAULT '', body TEXT NOT NULL, at TEXT NOT NULL
);
"""
REASONS = ["My score is missing (shows ABS)", "My score is lower than I expected", "My CA / test score was not added",
           "My name or matric number is wrong", "Other"]
STATUS = {"OPEN": "Waiting for reply", "ANSWERED": "Replied", "SOLVED": "Solved"}


def register(A):
    from flask import abort, flash, redirect, render_template, request, url_for

    app, db, now = A.app, A.db, A.now
    con = A.connect()
    con.executescript(SCHEMA)
    con.commit()
    con.close()

    def norm(c):
        return (c or "").upper().replace(" ", "")

    def stu():
        s = A.current_student()
        if not s:
            abort(403)
        return s

    def staff_sees(u, c):
        return u["role"] in ("hod", "admin", "examiner") or c["owner_id"] == u["id"]

    def can_answer(u, c):
        return u["role"] in ("hod", "admin") or c["owner_id"] == u["id"]

    def find_sheet(matric, code, ses, sem):
        for s in db().execute("SELECT * FROM sheets WHERE status='APPROVED' AND released_at IS NOT NULL AND session=?"
                              " AND semester=?"
                              " AND REPLACE(UPPER(course_code),' ','')=? ORDER BY id DESC", (ses, sem, norm(code))):
            r = db().execute("SELECT total, grade FROM scores WHERE sheet_id=? AND UPPER(matric)=?",
                             (s["id"], matric)).fetchone()
            if r:
                return s, r
        return None, None

    def thread(cid):
        return [dict(r) for r in db().execute("SELECT * FROM complaint_msgs WHERE cid=? ORDER BY id", (cid,))]

    def tell_staff(c, text):
        link = url_for("complaint_view", cid=c["id"])
        if c["owner_id"]:
            A.notify_staff(c["owner_id"], text, link, "⚑")
        A.notify_roles(("hod",), text, link, "⚑", but=c["owner_id"])

    def open_count():
        u = A.current_user()
        if not u or not A.feature_on("complaints"):
            return 0
        if u["role"] in ("hod", "admin"):
            return db().execute("SELECT COUNT(*) FROM complaints WHERE status='OPEN'").fetchone()[0]
        return db().execute("SELECT COUNT(*) FROM complaints WHERE status='OPEN' AND owner_id=?", (u["id"],)).fetchone()[0]

    app.add_template_global(open_count, "open_complaints")

    def my_open_keys():
        s = A.current_student()
        if not s:
            return {}
        return {f"{norm(r['code'])}|{r['session']}|{r['semester']}": r["id"] for r in db().execute(
            "SELECT id, code, session, semester FROM complaints WHERE matric=? AND status<>'SOLVED'", (s["matric"],))}

    app.add_template_global(my_open_keys, "my_complaint_keys")

    # ------------------------------------------------------------------ student ---
    @app.route("/s/complain/new", methods=["GET", "POST"])
    @A.student_required
    def stu_complain_new():
        s = stu()
        m = s["matric"].upper()
        f = request.values
        code, ses, sem = f.get("code") or "", f.get("session") or "", f.get("semester") or ""
        sheet, sc = find_sheet(m, code, ses, sem)
        if not sheet:
            flash("That result was not found. Complain only about a result shown in My results.", "error")
            return redirect(url_for("student_home", tab="results"))
        old = db().execute("SELECT id FROM complaints WHERE matric=? AND REPLACE(UPPER(code),' ','')=? AND session=?"
                           " AND semester=? AND status<>'SOLVED'", (m, norm(code), ses, sem)).fetchone()
        if old:
            return redirect(url_for("stu_complain_view", cid=old["id"]))
        if request.method == "POST":
            why = (f.get("why") or "").strip()
            detail = " ".join((f.get("detail") or "").split())[:1500]
            if why not in REASONS or (why == "Other" and not detail):
                flash("Choose what is wrong and explain it.", "error")
                return redirect(request.full_path)
            reason = why + (f": {detail}" if detail else "")
            t = now()
            cur = db().execute(
                "INSERT INTO complaints(matric, name, sheet_id, owner_id, code, title, session, semester, level, score,"
                " grade, reason, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (m, s["name"], sheet["id"], sheet["owner_id"], sheet["course_code"], sheet["course_title"] or "", ses,
                 sem, sheet["level"], "" if sc["total"] is None else str(sc["total"]), sc["grade"] or "", reason, t, t))
            c = db().execute("SELECT * FROM complaints WHERE id=?", (cur.lastrowid,)).fetchone()
            tell_staff(c, f"{s['name']} ({m}) complained about {c['code']}: {why}.")
            A.log("student complaint", sheet["id"], f"{m} {c['code']}: {reason[:100]}")
            db().commit()
            flash("Sent. Your lecturer and the HOD will reply here — you will see it under 🔔.", "ok")
            return redirect(url_for("stu_complain_view", cid=c["id"]))
        return render_template("stu_complain_new.html", s=s, sheet=sheet, sc=sc, reasons=REASONS, code=code, ses=ses,
                               sem=sem)

    @app.route("/s/complaints")
    @A.student_required
    def stu_complain_list():
        s = stu()
        rows = db().execute("SELECT * FROM complaints WHERE matric=? ORDER BY id DESC", (s["matric"].upper(),)).fetchall()
        return render_template("stu_complaints.html", s=s, rows=rows, ST=STATUS)

    @app.route("/s/complaints/<int:cid>", methods=["GET", "POST"])
    @A.student_required
    def stu_complain_view(cid):
        s = stu()
        c = db().execute("SELECT * FROM complaints WHERE id=? AND matric=?", (cid, s["matric"].upper())).fetchone()
        if not c:
            abort(404)
        if request.method == "POST":
            body = " ".join((request.form.get("body") or "").split())[:1500]
            if body and c["status"] != "SOLVED":
                db().execute("INSERT INTO complaint_msgs(cid, who, name, body, at) VALUES(?,?,?,?,?)",
                             (cid, "student", s["name"], body, now()))
                db().execute("UPDATE complaints SET status='OPEN', updated_at=? WHERE id=?", (now(), cid))
                tell_staff(c, f"{s['name']} replied on the {c['code']} complaint.")
                db().commit()
            return redirect(url_for("stu_complain_view", cid=cid))
        return render_template("stu_complaint.html", s=s, c=c, msgs=thread(cid), ST=STATUS)

    # ------------------------------------------------------------------ staff ---
    @app.route("/complaints")
    @A.login_required
    def complaint_list():
        u = A.current_user()
        st = request.args.get("st") or "open"
        where, args = [], []
        if u["role"] not in ("hod", "admin", "examiner"):
            where.append("owner_id=?")
            args.append(u["id"])
        if st == "open":
            where.append("status<>'SOLVED'")
        elif st == "solved":
            where.append("status='SOLVED'")
        rows = db().execute("SELECT * FROM complaints" + (" WHERE " + " AND ".join(where) if where else "")
                            + " ORDER BY CASE status WHEN 'OPEN' THEN 0 WHEN 'ANSWERED' THEN 1 ELSE 2 END, id DESC",
                            args).fetchall()
        return render_template("complaints.html", rows=rows, st=st, ST=STATUS)

    @app.route("/complaints/<int:cid>", methods=["GET", "POST"])
    @A.login_required
    def complaint_view(cid):
        u = A.current_user()
        c = db().execute("SELECT * FROM complaints WHERE id=?", (cid,)).fetchone()
        if not c or not staff_sees(u, c):
            abort(404)
        if request.method == "POST":
            if not can_answer(u, c):
                abort(403)
            act = request.form.get("act")
            body = " ".join((request.form.get("body") or "").split())[:1500]
            if body:
                db().execute("INSERT INTO complaint_msgs(cid, who, user_id, name, body, at) VALUES(?,?,?,?,?,?)",
                             (cid, "staff", u["id"], u["full_name"], body, now()))
            if act == "solved":
                db().execute("UPDATE complaints SET status='SOLVED', updated_at=? WHERE id=?", (now(), cid))
                A.notify_students([c["matric"]], f"Your complaint about {c['code']} is solved."
                                  + (f" {body[:120]}" if body else ""), url_for("stu_complain_view", cid=cid), "✅")
                flash("Marked solved. The student was told.", "ok")
            elif body:
                db().execute("UPDATE complaints SET status='ANSWERED', updated_at=? WHERE id=?", (now(), cid))
                A.notify_students([c["matric"]], f"{u['full_name']} replied to your complaint about {c['code']}.",
                                  url_for("stu_complain_view", cid=cid), "⚑")
                flash("Reply sent to the student.", "ok")
            elif act == "reopen":
                db().execute("UPDATE complaints SET status='OPEN', updated_at=? WHERE id=?", (now(), cid))
            A.log("complaint " + (act or "reply"), c["sheet_id"], f"{c['matric']} {c['code']}")
            db().commit()
            return redirect(url_for("complaint_view", cid=cid))
        cur = db().execute("SELECT s.id, s.status, sc.total, sc.grade FROM sheets s JOIN scores sc ON sc.sheet_id=s.id"
                           " WHERE s.status='APPROVED' AND s.session=? AND s.semester=?"
                           " AND REPLACE(UPPER(s.course_code),' ','')=? AND UPPER(sc.matric)=? ORDER BY s.id DESC",
                           (c["session"], c["semester"], norm(c["code"]), c["matric"])).fetchone()
        return render_template("complaint.html", c=c, msgs=thread(cid), ST=STATUS, cur=cur, can=can_answer(u, c))
