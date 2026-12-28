"""v4.6 — 🔓 Release of results to the students: a result the lecturer sends goes to the HOD, Examiner and Admin; the
students see it only when the HOD or the Admin releases it (one course, or every received result of a semester).
'🔒 Hold back' takes it off the students' dashboards again. A corrected result sent for a course that was already
released stays released (the students see the correction)."""


def register(A):
    from flask import abort, flash, redirect, request, url_for

    app, db, now = A.app, A.db, A.now
    con = A.connect()
    if not con.execute("SELECT 1 FROM settings WHERE key='v46_release'").fetchone():
        # results sent before v4.6 were already visible to the students: they stay released
        con.execute("UPDATE sheets SET released_at=COALESCE(submitted_at, reviewed_at, updated_at),"
                    " released_by='(sent before v4.6)' WHERE status IN ('APPROVED','SUBMITTED','REPLACED')"
                    " AND released_at IS NULL")
        con.execute("INSERT OR REPLACE INTO settings(key, value) VALUES('v46_release', '1')")
        con.commit()
    con.close()

    def can_release(u=None):
        u = u or A.current_user()
        return bool(u) and u["role"] in ("hod", "admin")

    app.add_template_global(can_release, "can_release")

    def norm(c):
        return (c or "").upper().replace(" ", "")

    def release(sheets, who):
        n = 0
        for s in sheets:
            if s["status"] != "APPROVED" or s["released_at"]:
                continue
            db().execute("UPDATE sheets SET released_at=?, released_by=? WHERE id=?", (now(), who, s["id"]))
            A.notify_students([r["matric"] for r in A.sheet_scores(s["id"])],
                              f"Your result of {s['course_code']} {s['course_title'] or ''} ({s['semester']} "
                              f"{s['session']}) is out.", url_for("student_home", tab="results"), "📊")
            n += 1
        for ses, sem in {(s["session"], s["semester"]) for s in sheets}:
            A.keep_student_results(ses, sem)
        return n

    def hold(s):
        db().execute("UPDATE sheets SET released_at=NULL, released_by=NULL WHERE id=?", (s["id"],))
        for r in A.sheet_scores(s["id"]):                 # off the students' dashboards (their own copies)
            db().execute("DELETE FROM student_results_saved WHERE UPPER(matric)=? AND session=? AND semester=?"
                         " AND REPLACE(UPPER(code),' ','')=? AND batch IS NULL",
                         (str(r["matric"]).strip().upper(), s["session"], s["semester"], norm(s["course_code"])))

    A.release_sheets = release

    @app.route("/results/release", methods=["POST"])
    @A.login_required
    def results_release():
        u = A.current_user()
        if not can_release(u):
            abort(403)
        f = request.form
        back = f.get("back") if (f.get("back") or "").startswith("/") else url_for("inbox", session=f.get("session"),
                                                                                   semester=f.get("semester"))
        if f.get("sheet"):
            s = db().execute("SELECT * FROM sheets WHERE id=?", (int(f["sheet"]),)).fetchone()
            if not s or s["status"] != "APPROVED":
                abort(404)
            if f.get("act") == "hold":
                hold(s)
                A.log("result held back", s["id"], f"{s['course_code']} {s['level']}")
                flash(f"🔒 {s['course_code']} {s['level']} held back — the students no longer see it.", "ok")
            else:
                release([s], u["full_name"])
                A.log("result released", s["id"], f"{s['course_code']} {s['level']}")
                flash(f"🔓 {s['course_code']} {s['level']} released — the students can see it now.", "ok")
        else:
            ses, sem = f.get("session") or "", f.get("semester") or ""
            q = "SELECT * FROM sheets WHERE status='APPROVED' AND released_at IS NULL AND session=? AND semester=?"
            args = [ses, sem]
            if f.get("level"):
                q += " AND level=?"
                args.append(f["level"])
            n = release(db().execute(q, args).fetchall(), u["full_name"])
            A.log("results released", None, f"{sem} {ses} {f.get('level') or 'all levels'}: {n}")
            flash(f"🔓 {n} result(s) released to the students." if n else "Nothing new to release.", "ok" if n else "warn")
        db().commit()
        return redirect(back)
