"""STUDENT PORTAL (v4.0).

Students sign in on the same sign-in page with their MATRIC NUMBER (first password 123 — they are asked to
change it). Only students in the Student Register, or with an approved result, can sign in.

On their dashboard a student can:
  * fill / correct their details (phone, e-mail, address, state, next of kin ...) — saved at once;
    a change of NAME is a request that the HOD / Examiner / Admin approves or rejects;
  * upload a passport photograph and other documents (admission letter, O'Level, JAMB ...), and delete them;
  * see their own APPROVED results for the semesters the HOD has RELEASED (with GPA and CGPA);
  * change the password, or press "Forgot password" -> the HOD / Examiner / Admin resets it to 123.
The public "Student result check" is closed: results are seen only after signing in.

The HOD, Examiner and Admin see every change (old -> new, when) with a count in the menu, approve or
reject name corrections, reset passwords, release results, and export the student records and the
changes list in PDF, Word and Excel.
"""
import os
import re
import shutil
from datetime import datetime

DEFAULT_PW = "123"
FIELDS = [  # key, label, needs approval
    ("surname", "Surname", True), ("other_names", "Other names", True),
    ("sex", "Sex", False), ("dob", "Date of birth", False), ("phone", "Phone number", False),
    ("email", "E-mail", False), ("address", "Home address", False), ("state", "State of origin", False),
    ("lga", "Local government area", False), ("nationality", "Nationality", False),
    ("nok_name", "Next of kin — name", False), ("nok_phone", "Next of kin — phone", False),
    ("nok_rel", "Next of kin — relationship", False), ("jamb", "JAMB registration number", False),
]
LABEL = {k: lab for k, lab, _ in FIELDS}
LABEL.update({"passport": "Passport photograph", "document": "Document", "password": "Password"})
DOC_KINDS = ["Admission letter", "O'Level result", "JAMB result / letter", "Birth certificate",
             "State of origin certificate", "Medical report", "School fees receipt", "Other"]
SCHEMA = """
CREATE TABLE IF NOT EXISTS student_auth (
    matric TEXT PRIMARY KEY, password_hash TEXT NOT NULL, must_change INTEGER NOT NULL DEFAULT 1,
    reset_requested TEXT, last_login TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS student_profile (
    matric TEXT NOT NULL, field TEXT NOT NULL, value TEXT NOT NULL DEFAULT '', updated_at TEXT,
    PRIMARY KEY (matric, field)
);
CREATE TABLE IF NOT EXISTS student_docs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, matric TEXT NOT NULL, kind TEXT NOT NULL, filename TEXT NOT NULL,
    path TEXT NOT NULL, size INTEGER NOT NULL DEFAULT 0, uploaded_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS student_changes (
    id INTEGER PRIMARY KEY AUTOINCREMENT, matric TEXT NOT NULL, field TEXT NOT NULL, old TEXT NOT NULL DEFAULT '',
    new TEXT NOT NULL DEFAULT '', at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'DONE',
    seen INTEGER NOT NULL DEFAULT 0, decided_by TEXT, decided_at TEXT, note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_stch_seen ON student_changes(seen);
CREATE TABLE IF NOT EXISTS student_results_saved (
    matric TEXT NOT NULL, session TEXT NOT NULL, semester TEXT NOT NULL, level TEXT NOT NULL DEFAULT '',
    code TEXT NOT NULL, title TEXT NOT NULL DEFAULT '', units INTEGER, total REAL, grade TEXT NOT NULL DEFAULT '',
    gp REAL, saved_at TEXT NOT NULL, PRIMARY KEY (matric, session, semester, code)
);
CREATE TABLE IF NOT EXISTS result_release (
    session TEXT NOT NULL, semester TEXT NOT NULL, released_at TEXT NOT NULL, released_by TEXT,
    PRIMARY KEY (session, semester)
);
"""
MATRIC_LIKE = re.compile(r"^\d{2}[A-Z]{2,6}\d{2,4}$")


def norm(m):
    return re.sub(r"\s+", "", str(m or "")).upper()


def register(A):
    from flask import abort, flash, g, redirect, render_template, request, send_file, session, url_for
    from werkzeug.security import check_password_hash, generate_password_hash
    import secrets

    import reportpdf

    app, db, now, log = A.app, A.db, A.now, A.log
    con = A.connect()
    con.executescript(SCHEMA)
    con.commit()
    con.close()
    folder = A.DeptPath("students")
    os.makedirs(folder, exist_ok=True)
    A.STUDENT_DIR = folder
    EDIT = ("admin", "hod", "examiner")

    # --------------------------------------------------------------- helpers --
    def known(matric):
        """A student may sign in when in the Student Register or with an approved result."""
        r = db().execute("SELECT name FROM register WHERE UPPER(matric)=?", (matric,)).fetchone()
        if r:
            return r["name"] or ""
        r = db().execute("SELECT sc.name FROM scores sc JOIN sheets s ON s.id=sc.sheet_id WHERE UPPER(sc.matric)=?"
                         " AND s.status='APPROVED' LIMIT 1", (matric,)).fetchone()
        if r:
            return r["name"] or ""
        r = db().execute("SELECT 1 FROM student_results_saved WHERE UPPER(matric)=? LIMIT 1", (matric,)).fetchone()
        return "" if r else None

    def auth_row(matric, create=True):
        r = db().execute("SELECT * FROM student_auth WHERE matric=?", (matric,)).fetchone()
        if not r and create:
            db().execute("INSERT INTO student_auth(matric, password_hash, must_change, created_at) VALUES(?,?,1,?)",
                         (matric, generate_password_hash(DEFAULT_PW), now()))
            r = db().execute("SELECT * FROM student_auth WHERE matric=?", (matric,)).fetchone()
        return r

    def me():
        m = session.get("student")
        if not m:
            return None
        if getattr(g, "_student", None) is None:
            name = known(m)
            if name is None:
                return None
            prof = profile(m)
            full = (" ".join(x for x in (prof.get("surname"), prof.get("other_names")) if x) or name or m)
            rn = " ".join((name or "").replace(",", " , ").split())
            if "," in rn:
                sur, oth = [x.strip() for x in rn.split(",", 1)]
            else:
                sur, _sp, oth = rn.partition(" ")
            g._student = {"matric": m, "name": full, "reg_name": name, "profile": prof,
                          "defaults": {"surname": sur.upper(), "other_names": oth.title()},
                          "passport": passport_path(m) is not None, "auth": auth_row(m)}
        return g._student

    A.current_student = me
    A.student_required = lambda v: student_required(v)

    def profile(m):
        return {r["field"]: r["value"] for r in db().execute("SELECT field, value FROM student_profile WHERE matric=?", (m,))}

    def passport_path(m):
        p = os.path.join(folder, m, "passport.png")
        return p if os.path.exists(p) else None

    def record(m, field, old, new, status="DONE"):
        db().execute("INSERT INTO student_changes(matric, field, old, new, at, status) VALUES(?,?,?,?,?,?)",
                     (m, field, old or "", new or "", now(), status))

    def student_required(view):
        from functools import wraps

        @wraps(view)
        def wrapped(*a, **k):
            s = me()
            if not s:
                session.pop("student", None)
                flash("Please sign in with your matric number.", "warn")
                return redirect(url_for("login"))
            if s["auth"]["must_change"] and request.endpoint not in ("student_password", "student_logout"):
                flash("Welcome! Please choose your own password first (the first password is 123).", "warn")
                return redirect(url_for("student_password"))
            return view(*a, **k)
        return wrapped

    def is_editor():
        u = A.current_user()
        return bool(u) and u["role"] in EDIT

    def need_editor():
        if not is_editor():
            abort(403)

    def unseen_changes():
        try:
            return db().execute("SELECT COUNT(*) FROM student_changes WHERE seen=0").fetchone()[0]
        except Exception:                                  # noqa: BLE001
            return 0
    app.add_template_global(lambda: unseen_changes() if is_editor() else 0, "student_changes_count")
    app.add_template_global(me, "current_student")

    # ------------------------------------------------------------- sign in ----
    def try_login(username, password):
        """Called by the sign-in page when no staff account matches: matric number + password."""
        m = norm(username)
        if not MATRIC_LIKE.match(m) and not db().execute("SELECT 1 FROM register WHERE UPPER(matric)=?", (m,)).fetchone():
            return None                                  # v4.6: a new student may sign in with his Form No.
        name = known(m)
        if name is None:
            return None
        r = auth_row(m)
        if not check_password_hash(r["password_hash"], password):
            return None
        if r["must_change"] and (name or "").strip():
            # v5.4: first sign-in (or after a reset to 123): prove it is you — type your full name
            d = A.current_dept()
            session.clear()
            session["dept"] = d                          # 3.0 Nov: the student's department
            session["stu_verify"] = m
            session["csrf"] = secrets.token_hex(16)
            db().commit()
            return redirect(url_for("student_verify"))
        resp = sign_in(m)
        session["pk_ask"] = 1                            # 3.0 Nov: offer fingerprint / face if not set here
        return resp

    def sign_in(m):
        d = A.current_dept()
        session.clear()
        session["dept"] = d                              # 3.0 Nov: the student's department
        session["student"] = m
        session["csrf"] = secrets.token_hex(16)
        session.permanent = True
        db().execute("UPDATE student_auth SET last_login=? WHERE matric=?", (now(), m))
        db().commit()
        return redirect(url_for("student_home"))

    A.student_try_login = try_login
    A.student_sign_in = sign_in

    def name_words(t):
        return sorted(w for w in re.sub(r"[^A-Z ]+", " ", (t or "").upper().replace("-", " ")).split() if w)

    def verify_lock(m):
        r = db().execute("SELECT n, until FROM reset_tries WHERE username=?", ("stu:" + m,)).fetchone()
        from datetime import datetime
        return r["until"] if r and r["until"] and r["until"] > datetime.now().isoformat(timespec="seconds") else None

    @app.route("/student/verify", methods=["GET", "POST"])
    def student_verify():
        """v5.4: the first sign-in asks the student's full name; it must match the name the department has."""
        m = session.get("stu_verify")
        if not m:
            return redirect(url_for("login"))
        if request.method == "POST":
            if verify_lock(m):
                flash("Too many wrong names — try again after 15 minutes, or see the HOD / Examiner.", "error")
                return redirect(url_for("login"))
            name = known(m) or ""
            typed = request.form.get("full_name", "")
            if name_words(typed) and name_words(typed) == name_words(name):
                db().execute("DELETE FROM reset_tries WHERE username=?", ("stu:" + m,))
                return sign_in(m)
            r = db().execute("SELECT n FROM reset_tries WHERE username=?", ("stu:" + m,)).fetchone()
            n = (r["n"] if r else 0) + 1
            until = None
            if n >= 3:
                from datetime import datetime, timedelta
                until = (datetime.now() + timedelta(minutes=15)).isoformat(timespec="seconds")
            db().execute("INSERT INTO reset_tries(username, n, until) VALUES(?,?,?) ON CONFLICT(username)"
                         " DO UPDATE SET n=excluded.n, until=excluded.until", ("stu:" + m, 0 if until else n, until))
            record(m, "sign-in", typed[:80], "WRONG NAME at first sign-in — denied", "DENIED")
            db().commit()
            session.pop("stu_verify", None)
            flash("Sign-in denied: that name does not match this matric number." +
                  (" Too many wrong names — locked for 15 minutes." if until else
                   f" {3 - n} more tr{'y' if 3 - n == 1 else 'ies'}."), "error")
            return redirect(url_for("login"))
        return render_template("student_verify.html", matric=m)

    @app.route("/student/logout")
    def student_logout():
        session.pop("student", None)
        return redirect(url_for("login"))

    def reset_request(matric):
        """The student asks for a reset; the HOD / Examiner / Admin resets it to 123. False: not a student."""
        m = norm(matric)
        if not (MATRIC_LIKE.match(m) and known(m) is not None):
            return False
        auth_row(m)
        db().execute("UPDATE student_auth SET reset_requested=? WHERE matric=?", (now(), m))
        record(m, "password", "", "reset requested", "REQUEST")
        db().commit()
        return True
    A.student_reset_request = reset_request

    @app.route("/student/forgot", methods=["GET", "POST"])
    def student_forgot():
        """v5.3: one 'Forgot password?' for staff and students (an old link / form still works)."""
        if request.method == "POST":
            reset_request(request.form.get("matric"))
            flash("Your request has been sent. The HOD or Examiner will reset your password to 123 — then sign in "
                  "with your matric number and 123, and choose a new one.", "ok")
            return redirect(url_for("login"))
        return redirect(url_for("forgot"))

    # ----------------------------------------------------------- dashboard ----
    def released():
        """v4.6: a result is visible to the students once the HOD or Admin releases it."""
        return {(r["session"], r["semester"]) for r in db().execute(
            "SELECT session, semester FROM result_release UNION SELECT session, semester FROM sheets"
            " WHERE status='APPROVED' AND released_at IS NOT NULL")}

    def keep_results(session, semester, matric=None):
        """v4.0: copy the approved results of a released semester into the students' own saved results.
        Once saved they stay on the student's dashboard for good — a later semester, a deleted or reset result
        sheet never removes them. A corrected (re-approved) result updates the saved copy."""
        sql = ("SELECT sc.matric, sc.total, sc.grade, sc.gp, s.session, s.semester, s.level, s.course_code, s.course_title,"
               " s.units FROM scores sc JOIN sheets s ON s.id=sc.sheet_id WHERE s.status='APPROVED' AND s.session=?"
               " AND s.semester=? AND s.released_at IS NOT NULL")
        args = [session, semester]
        if matric:
            sql += " AND UPPER(sc.matric)=?"
            args.append(matric)
        n = 0
        for r in db().execute(sql, args).fetchall():
            m = norm(r["matric"])
            if not m:
                continue
            db().execute("INSERT INTO student_results_saved(matric, session, semester, level, code, title, units, total, grade,"
                         " gp, saved_at) VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(matric, session, semester, code) DO UPDATE"
                         " SET level=excluded.level, title=excluded.title, units=excluded.units, total=excluded.total,"
                         " grade=excluded.grade, gp=excluded.gp, saved_at=excluded.saved_at, batch=NULL"
                         " WHERE student_results_saved.batch IS NULL OR student_results_saved.batch IN"
                         " (SELECT id FROM result_batches WHERE mode='missing')",
                         (m, r["session"], r["semester"], r["level"], r["course_code"], r["course_title"], r["units"],
                          r["total"], r["grade"] or "", r["gp"], now()))
            n += 1
        return n

    A.keep_student_results = keep_results

    def my_results(m):
        """The student's saved results of every released semester (they stay for good), with GPA / CGPA."""
        from detailpdf import half_up                     # rounded exactly like the official broadsheet
        for ses, sem in released():                       # pick up results approved after the release
            keep_results(ses, sem, m)
        db().commit()
        rows = db().execute("SELECT * FROM student_results_saved WHERE matric=? ORDER BY session,"
                            " CASE semester WHEN 'First' THEN 1 ELSE 2 END, code", (m,)).fetchall()
        terms = []
        for r in rows:
            key = (r["session"], r["semester"])
            if not terms or terms[-1]["key"] != key:
                terms.append({"key": key, "session": r["session"], "semester": r["semester"], "level": r["level"],
                              "rows": []})
            terms[-1]["rows"].append({"course_code": r["code"], "course_title": r["title"], "units": r["units"],
                                      "total": r["total"], "grade": r["grade"], "gp": r["gp"],
                                      "other": r["other"] if "other" in r.keys() else 0})

        def calc(pairs):
            tnu = sum(u or 0 for u, gp in pairs)
            tcp = sum((u or 0) * gp for u, gp in pairs)
            return tnu, half_up(tcp, 1), (half_up(tcp / tnu, 2) if tnu else 0.0)
        pairs = []
        for t in terms:
            mine = [(r["units"], r["gp"]) for r in t["rows"] if r["gp"] is not None]
            pairs += mine
            t["tnu"], t["tcp"], t["gpa"] = calc(mine)
            t["cum"] = calc(pairs)
        cg = calc(pairs)[2] if pairs else 0.0
        return terms, cg

    A.student_my_results = my_results

    @app.route("/student")
    @student_required
    def student_home():
        s = me()
        terms, cg = my_results(s["matric"])
        filled = sum(1 for k, _l, _a in FIELDS if s["profile"].get(k)) + (1 if s["passport"] else 0)
        docs = db().execute("SELECT * FROM student_docs WHERE matric=? ORDER BY id", (s["matric"],)).fetchall()
        pend = db().execute("SELECT * FROM student_changes WHERE matric=? AND status='PENDING' ORDER BY id",
                            (s["matric"],)).fetchall()
        return render_template("student_home.html", s=s, terms=terms, cgpa=cg, cls=A.class_of_gpa(cg) if terms else "",
                               filled=filled, total=len(FIELDS) + 1, docs=docs, pend=pend, fields=FIELDS,
                               kinds=DOC_KINDS, label=LABEL, tab=request.args.get("tab") or "profile")

    @app.route("/student/profile", methods=["POST"])
    @student_required
    def student_profile():
        s = me()
        m = s["matric"]
        f = request.form
        prof = s["profile"]
        changed, asked = [], []
        for k, lab, approve in FIELDS:
            if k not in f:
                continue
            v = " ".join((f.get(k) or "").split())[:160]
            old = prof.get(k, "")
            if v == old:
                continue
            if approve and old:                                 # correcting a name: the HOD approves it
                if db().execute("SELECT 1 FROM student_changes WHERE matric=? AND field=? AND status='PENDING' AND new=?",
                                (m, k, v)).fetchone():
                    continue
                record(m, k, old, v, "PENDING")
                asked.append(lab)
                continue
            db().execute("INSERT INTO student_profile(matric, field, value, updated_at) VALUES(?,?,?,?)"
                         " ON CONFLICT(matric, field) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                         (m, k, v, now()))
            record(m, k, old, v)
            changed.append(lab)
        db().commit()
        if changed:
            flash("Saved: " + ", ".join(changed) + ".", "ok")
        if asked:
            flash("Your correction of " + " and ".join(asked) + " has been sent to the HOD / Examiner / Admin for approval.",
                  "warn")
        if not changed and not asked:
            flash("Nothing changed.", "ok")
        return redirect(url_for("student_home", tab="profile"))

    @app.route("/student/passport", methods=["POST"])
    @student_required
    def student_passport():
        s = me()
        file = request.files.get("passport")
        if not file or not file.filename:
            flash("Choose your passport photograph (JPG or PNG).", "warn")
            return redirect(url_for("student_home", tab="profile"))
        os.makedirs(os.path.join(folder, s["matric"]), exist_ok=True)
        had = passport_path(s["matric"]) is not None
        try:
            A.save_image(file, os.path.join(folder, s["matric"], "passport.png"), max_w=420)
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("student_home", tab="profile"))
        record(s["matric"], "passport", "photo" if had else "", "new photo uploaded")
        db().commit()
        flash("Passport photograph saved.", "ok")
        return redirect(url_for("student_home", tab="profile"))

    @app.route("/student/passport/<matric>.png")
    def student_passport_img(matric):
        m = norm(matric)
        s = me()
        if not (s and s["matric"] == m) and not A.current_user():
            abort(403)
        p = passport_path(m)
        if not p:
            abort(404)
        return send_file(p, mimetype="image/png", max_age=0)

    @app.route("/student/docs", methods=["POST"])
    @student_required
    def student_docs():
        s = me()
        m = s["matric"]
        f = request.form
        if f.get("delete", "").isdigit():
            d = db().execute("SELECT * FROM student_docs WHERE id=? AND matric=?", (int(f["delete"]), m)).fetchone()
            if d:
                try:
                    os.remove(d["path"])
                except OSError:
                    pass
                db().execute("DELETE FROM student_docs WHERE id=?", (d["id"],))
                record(m, "document", f"{d['kind']}: {d['filename']}", "deleted")
                db().commit()
                flash(f"{d['kind']} deleted.", "ok")
            return redirect(url_for("student_home", tab="docs"))
        file = request.files.get("doc")
        kind = f.get("kind") if f.get("kind") in DOC_KINDS else "Other"
        if not file or not file.filename or not re.search(r"\.(pdf|jpe?g|png)$", file.filename, re.I):
            flash("Choose a PDF, JPG or PNG file.", "warn")
            return redirect(url_for("student_home", tab="docs"))
        data = file.read()
        if len(data) > 5 * 1024 * 1024:
            flash("That file is larger than 5 MB — scan it smaller.", "error")
            return redirect(url_for("student_home", tab="docs"))
        d = os.path.join(folder, m, "docs")
        os.makedirs(d, exist_ok=True)
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", os.path.basename(file.filename))[-80:]
        path = os.path.join(d, f"{datetime.now().strftime('%Y%m%d%H%M%S')}_{safe}")
        with open(path, "wb") as fh:
            fh.write(data)
        db().execute("INSERT INTO student_docs(matric, kind, filename, path, size, uploaded_at) VALUES(?,?,?,?,?,?)",
                     (m, kind, safe, path, len(data), now()))
        record(m, "document", "", f"{kind}: {safe}")
        db().commit()
        flash(f"{kind} uploaded.", "ok")
        return redirect(url_for("student_home", tab="docs"))

    @app.route("/student/doc/<int:did>")
    def student_doc(did):
        d = db().execute("SELECT * FROM student_docs WHERE id=?", (did,)).fetchone()
        s = me()
        if not d or not ((s and s["matric"] == d["matric"]) or is_editor()):
            abort(404)
        return send_file(d["path"], as_attachment=False, download_name=d["filename"])

    @app.route("/student/password", methods=["GET", "POST"])
    def student_password():
        s = me()
        if not s:
            return redirect(url_for("login"))
        if request.method == "POST":
            f = request.form
            r = s["auth"]
            if not check_password_hash(r["password_hash"], f.get("old", "")):
                flash("Your present password is not correct.", "error")
            elif len(f.get("new", "")) < 6:
                flash("The new password must be at least 6 characters.", "error")
            elif f.get("new") != f.get("confirm"):
                flash("The two new passwords do not match.", "error")
            elif f.get("new") == DEFAULT_PW:
                flash("Choose a password other than 123.", "error")
            else:
                db().execute("UPDATE student_auth SET password_hash=?, must_change=0, reset_requested=NULL WHERE matric=?",
                             (generate_password_hash(f["new"]), s["matric"]))
                record(s["matric"], "password", "", "changed by the student")
                db().commit()
                flash("Password changed.", "ok")
                return redirect(url_for("student_home"))
        return render_template("student_password.html", s=s)

    @app.route("/student/results.<fmt>")
    @student_required
    def student_results_export(fmt):
        if fmt not in ("pdf", "docx", "xlsx"):
            abort(404)
        s = me()
        terms, cg = my_results(s["matric"])
        if not terms:
            flash("No released results yet.", "warn")
            return redirect(url_for("student_home", tab="results"))
        import semresult as SR
        want = request.args.get("term") or ""
        if want:
            terms = [t for t in terms if f"{t['session']}|{t['semester']}" == want] or terms
        rg = db().execute("SELECT programme, mode FROM register WHERE UPPER(matric)=?", (s["matric"],)).fetchone()
        prog = f"{rg['programme']} {rg['mode'] or ''}".strip() if rg and rg["programme"] else ""
        person = {"matric": s["matric"], "name": s["name"], "programme": prog, "terms": [
            {"session": t["session"], "semester": t["semester"], "level": t["level"], "remark": "",
             "rows": [{"code": r["course_code"], "title": r["course_title"], "units": r["units"], "score": r["total"],
                       "grade": r["grade"], "gp": r["gp"], "other": r.get("other")} for r in t["rows"]],
             "tnu": t["tnu"], "tcp": t["tcp"], "gpa": t["gpa"], "ctnu": t["cum"][0], "ctcp": t["cum"][1],
             "cgpa": t["cum"][2]} for t in terms]}
        together = request.args.get("sep") != "1" and not want
        buf = SR.build(fmt, A.semres_info(), [person], together, A.class_of_gpa,
                       title="STATEMENT OF RESULT" if together else None)
        if fmt == "pdf" and getattr(A, "verify_stamp", None):          # v3.7 QR verification
            buf = A.verify_stamp(buf, "student", f"{s['matric'].upper()}|{want}")
        suffix = ("_" + re.sub(r"[^A-Za-z0-9]+", "_", want)) if want else ("_statement" if together else "_by_semester")
        return send_file(buf, as_attachment=True, mimetype=A.MIME[fmt], download_name=f"{s['matric']}{'' if suffix == '_statement' else '_semester_result'}{suffix}.{fmt}")

    def staff_info():
        dept = A.setting("department") or ""
        return {"inst": (A.setting("institution") or "").upper(),
                "school": re.sub(r"(?i)^school\s+of\s+", "", A.setting("faculty") or "Engineering"),
                "dept": re.sub(r"(?i)^department\s+of\s+", "", dept), "programme": "",
                "printed": datetime.now().strftime("%d/%m/%Y %I:%M %p"), "logo": A.logo_file(), "ab": "",
                "sig": {}}

    # ========================================================== staff side ====
    def all_students():
        """Everyone in the register and everyone who signed in, with their details."""
        rows = {}
        for r in db().execute("SELECT matric, name, programme, mode, entry_session FROM register"):
            rows[norm(r["matric"])] = {"matric": norm(r["matric"]), "name": r["name"], "programme": r["programme"],
                                       "mode": r["mode"], "entry": r["entry_session"]}
        for r in db().execute("SELECT matric FROM student_auth"):
            rows.setdefault(r["matric"], {"matric": r["matric"], "name": known(r["matric"]) or "", "programme": "",
                                          "mode": "", "entry": ""})
        prof = {}
        for r in db().execute("SELECT * FROM student_profile"):
            prof.setdefault(r["matric"], {})[r["field"]] = r["value"]
        auth = {r["matric"]: r for r in db().execute("SELECT * FROM student_auth")}
        ndocs = {r[0]: r[1] for r in db().execute("SELECT matric, COUNT(*) FROM student_docs GROUP BY matric")}
        out = []
        for m, r in sorted(rows.items()):
            p = prof.get(m, {})
            r.update(profile=p, passport=passport_path(m) is not None, docs=ndocs.get(m, 0), auth=auth.get(m),
                     shown=" ".join(x for x in (p.get("surname"), p.get("other_names")) if x) or r["name"])
            out.append(r)
        return out

    @app.route("/students", methods=["GET", "POST"])
    @A.login_required
    def students_page():
        need_editor()
        u = A.current_user()
        if request.method == "POST":
            f = request.form
            act = f.get("action")
            if act in ("approve", "reject") and f.get("cid", "").isdigit():
                c = db().execute("SELECT * FROM student_changes WHERE id=? AND status='PENDING'", (int(f["cid"]),)).fetchone()
                if c:
                    if act == "approve":
                        db().execute("INSERT INTO student_profile(matric, field, value, updated_at) VALUES(?,?,?,?)"
                                     " ON CONFLICT(matric, field) DO UPDATE SET value=excluded.value,"
                                     " updated_at=excluded.updated_at", (c["matric"], c["field"], c["new"], now()))
                    db().execute("UPDATE student_changes SET status=?, decided_by=?, decided_at=?, seen=1, note=? WHERE id=?",
                                 ("APPROVED" if act == "approve" else "REJECTED", u["full_name"], now(),
                                  " ".join((f.get("note") or "").split())[:200], c["id"]))
                    log(f"student change {act}", detail=f"{c['matric']} {c['field']}: {c['old']} -> {c['new']}")
                    flash(f"{c['matric']}: {LABEL.get(c['field'], c['field'])} change {act}d.", "ok")
            elif act == "reset" and f.get("matric"):
                m = norm(f["matric"])
                auth_row(m)
                db().execute("UPDATE student_auth SET password_hash=?, must_change=1, reset_requested=NULL WHERE matric=?",
                             (generate_password_hash(DEFAULT_PW), m))
                db().execute("UPDATE student_changes SET status='DONE', seen=1, decided_by=?, decided_at=? WHERE matric=?"
                             " AND field='password' AND status='REQUEST'", (u["full_name"], now(), m))
                record(m, "password", "", f"reset to 123 by {u['full_name']}")
                db().execute("UPDATE student_changes SET seen=1 WHERE id=last_insert_rowid()")
                log("student password reset", detail=m)
                flash(f"{m}: password reset to 123 — tell the student to sign in with 123 and choose a new one.", "ok")
            elif act == "seen":
                db().execute("UPDATE student_changes SET seen=1 WHERE seen=0 AND status<>'PENDING'")
                flash("All changes marked as seen.", "ok")
            elif act == "release":
                ses, sem = A.clean_session(f.get("session")), f.get("semester")
                if ses and sem in ("First", "Second"):
                    db().execute("INSERT OR REPLACE INTO result_release VALUES(?,?,?,?)", (ses, sem, now(), u["full_name"]))
                    A.release_sheets(db().execute("SELECT * FROM sheets WHERE status='APPROVED' AND released_at IS NULL"
                                                  " AND session=? AND semester=?", (ses, sem)).fetchall(), u["full_name"])
                    n = keep_results(ses, sem)
                    flash(f"{sem} Semester {ses} released — {n} result(s) saved on the students' dashboards. They stay there"
                          " for good, with every earlier semester.", "ok")
                    log("results released", detail=f"{sem} {ses}: {n}")
                else:
                    flash("Type the session like 2024/2025 and choose the semester.", "error")
            db().commit()
            return redirect(url_for("students_page", tab=f.get("tab") or request.args.get("tab") or "changes"))
        tab = request.args.get("tab") or "changes"
        q = (request.args.get("q") or "").strip().upper()
        studs = all_students()
        if q:
            studs = [s_ for s_ in studs if q in s_["matric"] or q in (s_["shown"] or "").upper()]
        changes = db().execute("SELECT * FROM student_changes ORDER BY CASE status WHEN 'PENDING' THEN 0 WHEN 'REQUEST' THEN 1"
                               " ELSE 2 END, id DESC LIMIT 400").fetchall()
        names = {s_["matric"]: s_["shown"] for s_ in all_students()}
        one = None
        if request.args.get("m"):
            m = norm(request.args.get("m"))
            one = next((s_ for s_ in all_students() if s_["matric"] == m), None)
            if one:
                one["doclist"] = db().execute("SELECT * FROM student_docs WHERE matric=? ORDER BY id", (m,)).fetchall()
                one["history"] = db().execute("SELECT * FROM student_changes WHERE matric=? ORDER BY id DESC", (m,)).fetchall()
        return render_template("students.html", tab=tab, studs=studs, changes=changes, names=names, label=LABEL,
                               fields=FIELDS, one=one, q=q, released=sorted(released(), reverse=True),
                               n_unseen=unseen_changes(),
                               n_pending=sum(1 for c in changes if c["status"] in ("PENDING", "REQUEST")))

    @app.route("/students/export.<fmt>")
    @A.login_required
    def students_export(fmt):
        need_editor()
        if fmt not in ("pdf", "docx", "xlsx"):
            abort(404)
        what = request.args.get("what") or "records"
        if what == "changes":
            rows = db().execute("SELECT * FROM student_changes ORDER BY id DESC").fetchall()
            names = {s_["matric"]: s_["shown"] for s_ in all_students()}
            blocks = [{"head": [["S/No", "Date", "Matric No", "Name", "What", "Old", "New", "Status"]],
                       "widths": [5, 14, 11, 20, 14, 18, 18, 10], "left": {3, 4, 5, 6},
                       "rows": [[i, c["at"][:16], c["matric"], names.get(c["matric"], ""), LABEL.get(c["field"], c["field"]),
                                 c["old"], c["new"], c["status"]] for i, c in enumerate(rows, 1)]}]
            title, sheet = "STUDENTS' CHANGES.", "Student changes"
        else:
            studs = all_students()
            blocks = [{"head": [["S/No", "Matric No", "Name", "Sex", "Phone", "E-mail", "State", "Next of kin", "Passport",
                                 "Docs"]],
                       "widths": [4, 10, 20, 5, 11, 17, 9, 15, 6, 5], "left": {2, 5, 7},
                       "rows": [[i, s_["matric"], s_["shown"], s_["profile"].get("sex", ""), s_["profile"].get("phone", ""),
                                 s_["profile"].get("email", ""), s_["profile"].get("state", ""),
                                 " ".join(x for x in (s_["profile"].get("nok_name"), s_["profile"].get("nok_phone")) if x),
                                 "Yes" if s_["passport"] else "—", s_["docs"] or ""] for i, s_ in enumerate(studs, 1)]}]
            title, sheet = "STUDENTS' RECORDS.", "Student records"
        doc = {"info": staff_info(), "title": title, "line": datetime.now().strftime("%d %B %Y"), "orient": "landscape",
               "blocks": blocks, "sheet": sheet}
        buf = reportpdf.build(fmt, doc)
        return send_file(buf, as_attachment=True, mimetype=A.MIME[fmt],
                         download_name=f"{sheet.replace(' ', '_')}_{datetime.now():%Y%m%d}.{fmt}")

    @app.route("/students/<matric>/delete-files", methods=["POST"])
    @A.login_required
    def student_delete_files(matric):
        """Remove a student's passport and documents (e.g. after they have left)."""
        need_editor()
        m = norm(matric)
        shutil.rmtree(os.path.join(folder, m), ignore_errors=True)
        db().execute("DELETE FROM student_docs WHERE matric=?", (m,))
        log("student files deleted", detail=m)
        db().commit()
        flash(f"{m}: passport and documents deleted.", "ok")
        return redirect(url_for("students_page", tab="records", m=m))
