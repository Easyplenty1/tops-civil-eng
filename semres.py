"""SEMESTER RESULTS FROM BROADSHEETS (v4.7) — Success Failure Rate -> 🎓 Semester results.

The HOD / Examiner / Admin upload one or more detail broadsheet PDFs (one semester, two, four …). The app
reads every student — scores, grades, OTHER COURSES (carry-overs), GPA / CGPA and remark — and makes each
student's SEMESTER RESULT (PDF / Word / Excel), all semesters together or one paper per semester, for all
students or one. "📤 Send to students" puts the results on the students' dashboards at once — adding only
what is missing (results already in the app are kept) or replacing them, as the sender decides — and every
send can be cancelled.
"""
import json
import os
import re
from datetime import datetime

import semresult as SR

SCHEMA = """
CREATE TABLE IF NOT EXISTS result_batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT, label TEXT NOT NULL DEFAULT '', files TEXT NOT NULL DEFAULT '',
    mode TEXT NOT NULL DEFAULT 'missing', sent_by TEXT, sent_at TEXT NOT NULL, n_students INTEGER, n_rows INTEGER,
    n_kept INTEGER, cancelled_at TEXT, cancelled_by TEXT
);
CREATE TABLE IF NOT EXISTS result_batch_rows (
    batch INTEGER NOT NULL, matric TEXT NOT NULL, session TEXT NOT NULL, semester TEXT NOT NULL, code TEXT NOT NULL,
    old TEXT
);
"""
LEVEL_ORDER = {"ND I": 1, "ND II": 2, "ND III": 3, "HND I": 4, "HND II": 5, "HND III": 6}


def spaced(code):
    c = re.sub(r"\s+", "", code or "").upper()
    m = re.match(r"^([A-Z]+)(\d+)$", c)
    return f"{m.group(1)} {m.group(2)}" if m else c


def register(A):
    from flask import abort, flash, redirect, render_template, request, send_file, url_for

    import broadsheet_pdf
    from detailpdf import half_up
    from grading import GRADE_SCALE

    app, db, now, log = A.app, A.db, A.now, A.log
    con = A.connect()
    con.executescript(SCHEMA)
    for col, typ in (("batch", "INTEGER"), ("other", "INTEGER NOT NULL DEFAULT 0")):
        try:
            con.execute(f"ALTER TABLE student_results_saved ADD COLUMN {col} {typ}")
        except Exception:                                      # noqa: BLE001 - already there
            pass
    con.commit()
    con.close()
    GP = {g: gp for _m, g, gp, _r in GRADE_SCALE}
    EDIT = ("admin", "hod", "examiner")

    def editor():
        u = A.current_user()
        if not u or u["role"] not in EDIT:
            abort(403)
        return u

    def path():
        d = os.path.join(A.DATA_DIR, "uploads")
        os.makedirs(d, exist_ok=True)
        return os.path.join(d, f"semres_{A.current_user()['id']}.json")

    def load():
        try:
            with open(path(), encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return None

    def keep(files):
        """[(filename, bytes)] -> read and keep (also called by the Success Failure Rate upload)."""
        sheets, errors = [], []
        for name, data in files:
            try:
                b = broadsheet_pdf.parse_full(data, name)
                if not b["students"]:
                    raise ValueError("no students found")
                sheets.append(b)
            except Exception as exc:                           # noqa: BLE001
                errors.append(f"{name}: {exc}")
        if sheets:
            with open(path(), "w", encoding="utf-8") as fh:
                json.dump({"sheets": sheets, "uploaded": now()}, fh)
        return sheets, errors

    A.semres_keep = keep

    # -------------------------------------------------------- the students --
    def units_titles(store):
        """code -> (title, units) from every uploaded legend, then the curriculum, then saved result sheets."""
        out = {}
        for b in store["sheets"]:
            for code, v in b["legend"].items():
                t, u = out.get(code, ("", None))
                out[code] = (t or v.get("title") or "", u if u is not None else v.get("units"))
        try:
            for r in db().execute("SELECT code, title, cu FROM curriculum"):
                k = re.sub(r"\s+", "", r["code"]).upper()
                t, u = out.get(k, ("", None))
                out[k] = (t or r["title"] or "", u if u is not None else r["cu"])
        except Exception:                                      # noqa: BLE001
            pass
        for r in db().execute("SELECT course_code, course_title, units FROM sheets"):
            k = re.sub(r"\s+", "", r["course_code"] or "").upper()
            t, u = out.get(k, ("", None))
            out[k] = (t or r["course_title"] or "", u if u is not None else r["units"])
        return out

    def students_of(store, matric=None):
        lookup = units_titles(store)
        sheets = sorted(store["sheets"], key=lambda b: (b["head"]["session"], LEVEL_ORDER.get(b["head"]["level"], 9),
                                                        0 if b["head"]["semester"] == "First" else 1))
        people, order = {}, []
        for b in sheets:
            h = b["head"]
            for st in b["students"]:
                m = st["matric"]
                if matric and m != matric:
                    continue
                if m not in people:
                    order.append(m)
                    people[m] = {"matric": m, "name": st["name"], "programme": f"{h['prog']} {h['mode']}",
                                 "terms": []}
                rows = []
                for code, (score, grade) in st["courses"].items():
                    leg = b["legend"].get(code) or {}
                    t, u = lookup.get(code, ("", None))
                    rows.append({"code": spaced(code), "title": leg.get("title") or t,
                                 "units": leg.get("units") if leg.get("units") is not None else u,
                                 "score": score, "grade": grade, "gp": GP.get(grade), "other": 0})
                for code, score, grade in st.get("others", []):
                    leg = b["legend"].get(code) or {}
                    t, u = lookup.get(code, ("", None))
                    rows.append({"code": spaced(code), "title": leg.get("title") or t,
                                 "units": leg.get("units") if leg.get("units") is not None else u,
                                 "score": score, "grade": grade, "gp": GP.get(grade), "other": 1})
                term = {"session": h["session"], "semester": h["semester"], "level": h["level"], "rows": rows,
                        "remark": st.get("remark", ""), "file": b["file"]}
                calc = [(r["units"], r["gp"]) for r in rows if r["units"] and r["gp"] is not None]
                tnu = sum(u for u, _g in calc)
                tcp = sum(u * g for u, g in calc)
                pres, cum = st.get("sums", {}).get("pres"), st.get("sums", {}).get("cum")
                if pres and pres[0]:
                    term.update(tnu=pres[0], tcp=pres[1], gpa=pres[2])
                else:
                    term.update(tnu=tnu, tcp=half_up(tcp, 1), gpa=half_up(tcp / tnu, 2) if tnu else 0.0)
                prev = people[m]["terms"][-1] if people[m]["terms"] else None
                if cum and cum[0]:
                    term.update(ctnu=cum[0], ctcp=cum[1], cgpa=cum[2])
                else:
                    ctnu = (prev["ctnu"] if prev else 0) + term["tnu"]
                    ctcp = (prev["ctcp"] if prev else 0) + term["tcp"]
                    term.update(ctnu=ctnu, ctcp=half_up(ctcp, 1), cgpa=half_up(ctcp / ctnu, 2) if ctnu else 0.0)
                people[m]["terms"].append(term)
        return [people[m] for m in order]

    def info():
        dept = A.setting("department") or "Civil Engineering"
        return {"inst": (A.setting("institution") or "").upper(),
                "school": re.sub(r"(?i)^school\s+of\s+", "", A.setting("faculty") or "Engineering"),
                "dept": re.sub(r"(?i)^department\s+of\s+", "", dept), "logo": A.logo_file(),
                "printed": datetime.now().strftime("%d/%m/%Y %I:%M %p")}

    A.semres_info = info

    # ------------------------------------------------------------- pages ----
    @app.route("/semester-results")
    @A.login_required
    def semres_page():
        editor()
        store = load()
        people = students_of(store) if store else []
        q = (request.args.get("q") or "").strip().upper()
        shown = [p for p in people if not q or q in p["matric"] or q in p["name"].upper()]
        batches = db().execute("SELECT * FROM result_batches ORDER BY id DESC LIMIT 30").fetchall()
        return render_template("semres.html", store=store, people=shown, total=len(people), q=q, batches=batches,
                               src="sr", pm=40)

    @app.route("/semester-results/upload", methods=["POST"])
    @A.login_required
    def semres_upload():
        editor()
        files = [(f.filename, f.read()) for f in request.files.getlist("files") if f and f.filename]
        files = [x for x in files if x[0].lower().endswith(".pdf")]
        if not files:
            flash("Choose one or more broadsheet PDFs (hold Ctrl or Shift to pick several).", "error")
            return redirect(url_for("semres_page"))
        sheets, errors = keep(files)
        if sheets:
            log("semester results: broadsheets read", detail=", ".join(b["file"] for b in sheets))
            db().commit()
            flash(f"Read {len(sheets)} broadsheet(s): " + "; ".join(
                f"{b['head']['level']} {b['head']['semester']} {b['head']['session']} ({len(b['students'])} students)"
                for b in sheets), "ok")
        if errors:
            flash("Skipped: " + " | ".join(errors), "warn")
        return redirect(url_for("semres_page"))

    @app.route("/semester-results/export.<fmt>")
    @A.login_required
    def semres_export(fmt):
        editor()
        if fmt not in ("pdf", "docx", "xlsx"):
            abort(404)
        store = load()
        if not store:
            flash("Upload the broadsheet PDF(s) first.", "warn")
            return redirect(url_for("semres_page"))
        m = (request.args.get("matric") or "").upper() or None
        people = students_of(store, m)
        if not people:
            abort(404)
        together = request.args.get("sep") != "1"
        buf = SR.build(fmt, info(), people, together, A.class_of_gpa)
        log("semester results exported", detail=f"{m or 'all students'} {'together' if together else 'separate'} {fmt}")
        db().commit()
        name = (m or f"All_{len(people)}_students") + ("" if together else "_by_semester")
        return send_file(buf, as_attachment=True, mimetype=A.MIME[fmt],
                         download_name=f"Semester_Result_{re.sub(r'[^A-Za-z0-9]+', '_', name)}.{fmt}")

    # ------------------------------------------------------- send / cancel --
    @app.route("/semester-results/send", methods=["POST"])
    @A.login_required
    def semres_send():
        u = editor()
        store = load()
        if not store:
            flash("Upload the broadsheet PDF(s) first.", "warn")
            return redirect(url_for("semres_page"))
        mode = "replace" if request.form.get("mode") == "replace" else "missing"
        m = (request.form.get("matric") or "").upper() or None
        people = students_of(store, m)
        terms = sorted({(t["session"], t["semester"], t["level"]) for p in people for t in p["terms"]})
        label = "; ".join(f"{lv} {sem} {ses}" for ses, sem, lv in terms) + (f" — {m}" if m else "")
        bid = db().execute("INSERT INTO result_batches(label, files, mode, sent_by, sent_at) VALUES(?,?,?,?,?)",
                           (label, ", ".join(b["file"] for b in store["sheets"]), mode, u["full_name"], now())).lastrowid
        n_rows = n_kept = 0
        for p in people:                                   # every student can sign in: put them in the register
            t0 = p["terms"][0]
            prog, pmode = (p["programme"].split(" ", 1) + [""])[:2]
            yr = 2 if t0["level"].endswith("II") else 1
            try:
                st_y = int(t0["session"][:4]) - (yr - 1)
                entry = f"{st_y}/{st_y + 1}"
            except ValueError:
                entry = ""
            if not db().execute("SELECT 1 FROM register WHERE UPPER(matric)=?", (p["matric"],)).fetchone():
                db().execute("INSERT INTO register(matric, name, programme, mode, entry_session, source, updated_at)"
                             " VALUES(?,?,?,?,?,?,?)", (p["matric"], p["name"].upper().replace(",", ""), prog, pmode,
                                                        entry, "broadsheet", now()))
        for p in people:
            for t in p["terms"]:
                for r in t["rows"]:
                    key = (p["matric"], t["session"], t["semester"], r["code"])
                    old = db().execute("SELECT * FROM student_results_saved WHERE matric=? AND session=? AND semester=?"
                                       " AND code=?", key).fetchone()
                    if old and mode == "missing":
                        n_kept += 1
                        continue
                    vals = (t["level"], r["title"], r["units"], r["score"], r["grade"] if r["grade"] != "ABS" else "ABS",
                            r["gp"], now(), bid, r["other"])
                    if old:
                        db().execute("UPDATE student_results_saved SET level=?, title=?, units=?, total=?, grade=?, gp=?,"
                                     " saved_at=?, batch=?, other=? WHERE matric=? AND session=? AND semester=? AND code=?",
                                     (*vals, *key))
                    else:
                        db().execute("INSERT INTO student_results_saved(level, title, units, total, grade, gp, saved_at,"
                                     " batch, other, matric, session, semester, code) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                     (*vals, *key))
                    db().execute("INSERT INTO result_batch_rows(batch, matric, session, semester, code, old)"
                                 " VALUES(?,?,?,?,?,?)", (bid, *key, json.dumps(dict(old)) if old else None))
                    n_rows += 1
        db().execute("UPDATE result_batches SET n_students=?, n_rows=?, n_kept=? WHERE id=?",
                     (len(people), n_rows, n_kept, bid))
        log("semester results sent to students", detail=f"{label}: {n_rows} result(s), mode {mode}")
        db().commit()
        flash(f"📤 Sent to {len(people)} student(s): {n_rows} course result(s) are now on their dashboards"
              + (f"; {n_kept} already in the app were kept" if n_kept else "") + ". You can cancel this send below.",
              "ok")
        return redirect(url_for("semres_page"))

    @app.route("/semester-results/cancel/<int:bid>", methods=["POST"])
    @A.login_required
    def semres_cancel(bid):
        u = editor()
        b = db().execute("SELECT * FROM result_batches WHERE id=?", (bid,)).fetchone()
        if not b or b["cancelled_at"]:
            flash("Already cancelled.", "warn")
            return redirect(url_for("semres_page"))
        n = 0
        for r in db().execute("SELECT * FROM result_batch_rows WHERE batch=?", (bid,)).fetchall():
            key = (r["matric"], r["session"], r["semester"], r["code"])
            cur = db().execute("SELECT batch FROM student_results_saved WHERE matric=? AND session=? AND semester=?"
                               " AND code=?", key).fetchone()
            if not cur or cur["batch"] != bid:
                continue                                    # changed since (a later send or a lecturer's result)
            if r["old"]:
                o = json.loads(r["old"])
                db().execute("UPDATE student_results_saved SET level=?, title=?, units=?, total=?, grade=?, gp=?,"
                             " saved_at=?, batch=?, other=? WHERE matric=? AND session=? AND semester=? AND code=?",
                             (o.get("level"), o.get("title"), o.get("units"), o.get("total"), o.get("grade"), o.get("gp"),
                              o.get("saved_at"), o.get("batch"), o.get("other") or 0, *key))
            else:
                db().execute("DELETE FROM student_results_saved WHERE matric=? AND session=? AND semester=? AND code=?",
                             key)
            n += 1
        db().execute("UPDATE result_batches SET cancelled_at=?, cancelled_by=? WHERE id=?", (now(), u["full_name"], bid))
        log("semester results send cancelled", detail=f"{b['label']}: {n} result(s) taken back")
        db().commit()
        flash(f"Cancelled — {n} result(s) taken back from the students' dashboards"
              + (" (results already in the app were put back)." if b["mode"] == "replace" else "."), "ok")
        return redirect(url_for("semres_page"))
