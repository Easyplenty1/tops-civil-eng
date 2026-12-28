"""v4.6 — 👥 My classes. Everything a lecturer does in class starts from his allocated courses (Course Allocation):
each course has ONE list of students — the class (the main set of the level in the Student Register), the rerunners
of that course (below the set, or failed it before), and the students he adds (a service course's list, a late
registration, a student admitted at the door). Lectures, attendance, tests, materials and assignments of the course
are only for the students on its list, so two classes in halls side by side never mix. Present / absent are known
from the start because the list is known before anything starts."""
import io
import re

KIND = {"class": "Class", "rerun": "Rerunner", "service": "Service list", "added": "Added", "admitted": "Admitted"}


def register(A):
    from flask import abort, flash, redirect, render_template, request, send_file, url_for

    app, db, now = A.app, A.db, A.now

    def ncode(c):
        return "".join((c or "").upper().split())

    def course_args(src):
        return {k: (src.get(k) or "") for k in ("session", "semester", "code", "level", "programme")}

    def my_course(c):
        u = A.current_user()
        for x in A.live_my_courses():
            if (x["session"], x["semester"], ncode(x["code"]), x["level"]) == (c["session"], c["semester"],
                                                                             ncode(c["code"]), c["level"]):
                return x
        if u["role"] in ("hod", "admin"):
            return {"session": c["session"], "semester": c["semester"], "code": c["code"], "title": "", "level": c["level"],
                    "cls": ""}
        abort(404)

    def att_days(c, owner=None):
        q = ("SELECT * FROM att_sessions WHERE REPLACE(UPPER(code),' ','')=? AND session=? AND semester=? AND level=?")
        args = [ncode(c["code"]), c["session"], c["semester"], c["level"]]
        if owner:
            q += " AND owner_id=?"
            args.append(owner)
        return [dict(r) for r in db().execute(q + " ORDER BY started_at", args)]

    @app.route("/classes")
    @A.login_required
    def my_classes():
        u = A.current_user()
        groups = {}
        for c in A.live_my_courses():
            ros = A.course_roster(c["session"], c["semester"], c["code"], c["level"], "")
            days = att_days(c, u["id"])
            pct = 0
            if days and ros:
                ids = [d["id"] for d in days]
                n = db().execute(f"SELECT COUNT(*) FROM att_marks WHERE sess_id IN ({','.join('?' * len(ids))})",
                                 ids).fetchone()[0]
                pct = round(100 * n / (len(ids) * len(ros)))
            c = dict(c, total=len(ros), n_class=sum(1 for r in ros if r["kind"] == "class"),
                     n_rerun=sum(1 for r in ros if r["kind"] == "rerun"),
                     n_extra=sum(1 for r in ros if r["kind"] not in ("class", "rerun")),
                     n_form=sum(1 for r in ros if r.get("form")), lectures=len(days), pct=pct,
                     service=A.course_is_service(c["session"], c["semester"], c["code"], c["level"]))
            groups.setdefault((c["session"], c["semester"], c["cls"] or c["level"]), []).append(c)
        return render_template("my_classes.html", groups=groups)

    @app.route("/classes/course", methods=["GET", "POST"])
    @A.login_required
    def my_class_course():
        c = course_args(request.values)
        x = my_course(c)
        c["title"] = x.get("title") or ""
        c["cls"] = x.get("cls") or ""
        service = A.course_is_service(c["session"], c["semester"], c["code"], c["level"])
        u = A.current_user()
        if request.method == "POST":
            act = request.form.get("act")
            if act == "remove":
                m = (request.form.get("matric") or "").strip().upper()
                db().execute("DELETE FROM class_people WHERE session=? AND semester=? AND code=? AND level=? AND matric=?",
                             (c["session"], c["semester"], ncode(c["code"]), c["level"], m))
                flash(f"{m} taken off the list of {c['code']}.", "ok")
            elif act == "add":
                pairs = []
                for ln in (request.form.get("people") or "").splitlines():
                    ln = ln.strip()
                    mm = re.match(r"^\s*([A-Za-z0-9/\-. ]*\d[A-Za-z0-9/\-.]*)\s*[,;\t|]?\s*(.*)$", ln)
                    if ln and mm:
                        pairs.append(("".join(mm.group(1).upper().split()), mm.group(2).strip(" ,;-").upper()))
                f = request.files.get("file")
                if f and f.filename:
                    try:
                        rows, _ = A.read_file(f)
                        _, headers, start = A.find_header(rows)
                        mp = A.guess_mapping(headers)
                        for r in rows[start:]:
                            cell = lambda i: "" if i is None or i >= len(r) or r[i] is None else str(r[i]).strip()  # noqa: E731
                            mat = "".join(cell(mp.get("matric")).upper().split())
                            if len(mat) >= 4 and re.search(r"\d", mat):
                                pairs.append((mat, cell(mp.get("name")).upper()))
                    except Exception as exc:                 # noqa: BLE001
                        flash(f"Could not read {f.filename}: {exc}. Use an Excel / CSV with Matric No. (or Form No.) and Name.",
                              "error")
                n = 0
                for m, nm in pairs:
                    cur = db().execute("INSERT OR IGNORE INTO class_people(session, semester, code, level, matric, name, how,"
                                       " added_by, added_at) VALUES(?,?,?,?,?,?,?,?,?)",
                                       (c["session"], c["semester"], ncode(c["code"]), c["level"], m, nm,
                                        "service" if service else "added", u["full_name"], now()))
                    n += cur.rowcount
                flash(f"{n} student(s) added to the list of {c['code']} {c['level']}." if n else
                      "Nobody new was added — type one student per line: Matric No. (or Form No.) and Name.",
                      "ok" if n else "warn")
            A.log("class list changed", None, f"{c['code']} {c['level']} {act}")
            db().commit()
            return redirect(url_for("my_class_course", **{k: c[k] for k in ("session", "semester", "code", "level",
                                                                              "programme")}))
        ros = A.course_roster(c["session"], c["semester"], c["code"], c["level"], c["programme"])
        days = att_days(c, None if u["role"] == "admin" else u["id"])
        marks = {}
        for d in days:
            for r in db().execute("SELECT matric FROM att_marks WHERE sess_id=?", (d["id"],)):
                marks[r["matric"].upper()] = marks.get(r["matric"].upper(), 0) + 1
        tests = [dict(r) for r in db().execute(
            "SELECT id FROM live_tests WHERE REPLACE(UPPER(code),' ','')=? AND session=? AND semester=? AND level=?"
            " AND status<>'DRAFT'", (ncode(c["code"]), c["session"], c["semester"], c["level"]))]
        wrote = {}
        for t in tests:
            for r in db().execute("SELECT matric FROM live_attempts WHERE test_id=?", (t["id"],)):
                wrote[r["matric"].upper()] = wrote.get(r["matric"].upper(), 0) + 1
        for r in ros:
            r["present"] = marks.get(r["matric"], 0)
            r["pct"] = round(100 * r["present"] / len(days)) if days else None
            r["tests"] = wrote.get(r["matric"], 0)
        if request.args.get("x") == "xlsx":
            from openpyxl import Workbook
            wb = Workbook()
            ws = wb.active
            ws.title = "Class list"
            ws.append([f"{c['code']} {c['title']} — {c['level']} — {c['semester']} Semester {c['session']}"])
            ws.append(["S/N", "Matric No", "Name", "On the list as", f"Lectures present (of {len(days)})", "Attendance %",
                       f"Tests written (of {len(tests)})"])
            for i, r in enumerate(ros, 1):
                ws.append([i, r["matric"], r["name"], KIND.get(r["kind"], r["kind"]) + (" (Form No.)" if r["form"] else ""),
                           r["present"], r["pct"], r["tests"]])
            buf = io.BytesIO()
            wb.save(buf)
            buf.seek(0)
            return send_file(buf, as_attachment=True, download_name=f"{ncode(c['code'])}_{c['level'].replace(' ', '')}_list.xlsx",
                             mimetype=A.MIME["xlsx"])
        return render_template("my_class_course.html", c=c, ros=ros, days=days, tests=tests, service=service, KIND=KIND)

    # ------------------------------------------------- 🔗 Form No. -> Matric No. ---
    def move_student(old, new):
        """Every record of the student moves from his Form No. to his Matric No. -> rows moved."""
        moved = 0
        for (t,) in db().execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
            cols = [r[1] for r in db().execute(f"PRAGMA table_info({t})")]
            if "matric" in cols:
                moved += db().execute(f"UPDATE OR IGNORE {t} SET matric=? WHERE UPPER(matric)=?", (new, old)).rowcount
                db().execute(f"DELETE FROM {t} WHERE UPPER(matric)=?", (old,))      # a copy the new number already had
        moved += db().execute("UPDATE notes SET who=? WHERE kind='student' AND UPPER(who)=?", (new, old)).rowcount
        import os
        import shutil
        src, dst = os.path.join(A.DATA_DIR, "students", old), os.path.join(A.DATA_DIR, "students", new)
        if os.path.isdir(src) and not os.path.exists(dst):            # the passport and documents
            shutil.move(src, dst)
            for (i, p) in db().execute("SELECT id, path FROM student_docs WHERE matric=?", (new,)).fetchall():
                if p and p.startswith(src):
                    db().execute("UPDATE student_docs SET path=? WHERE id=?", (dst + p[len(src):], i))
        return moved

    A.move_student = move_student

    @app.route("/register-book/link-matric", methods=["POST"])
    @A.login_required
    def register_link_matric():
        u = A.current_user()
        if u["role"] not in ("hod", "examiner", "admin"):
            abort(403)
        pairs = []
        for ln in (request.form.get("pairs") or "").splitlines():
            p = [x for x in re.split(r"[\s,;\t|]+", ln.strip()) if x]
            if len(p) >= 2:
                pairs.append((p[0].upper(), p[-1].upper()))
        f = request.files.get("file")
        if f and f.filename:
            try:
                rows, _ = A.read_file(f)
                for r in rows:
                    cells = ["".join(str(x or "").upper().split()) for x in r if str(x or "").strip()]
                    if len(cells) >= 2 and re.search(r"\d", cells[0]) and re.search(r"\d", cells[1]):
                        pairs.append((cells[0], cells[1]))
            except Exception as exc:                         # noqa: BLE001
                flash(f"Could not read {f.filename}: {exc}", "error")
        from grading import is_matric
        done, missing, used, bad = 0, [], [], []
        for old, new in pairs:
            if not is_matric(new):
                bad.append(f"{old} → {new}")
                continue
            if not db().execute("SELECT 1 FROM register WHERE UPPER(matric)=?", (old,)).fetchone() and not \
                    db().execute("SELECT 1 FROM student_auth WHERE UPPER(matric)=?", (old,)).fetchone():
                missing.append(old)
                continue
            if new in {n for _, n in pairs[:pairs.index((old, new))]}:
                used.append(new)                             # two Form Nos given the same matric number
                continue
            move_student(old, new)                           # (if the matric is already in the register, they merge)
            done += 1
        A.log("form no -> matric no", None, f"{done} changed")
        db().commit()
        msg = f"🔗 {done} student(s) changed from Form No. to Matric No. — everything moved with them."
        if missing:
            msg += f" Form No. not found: {', '.join(missing[:8])}{' …' if len(missing) > 8 else ''}."
        if used:
            msg += f" Matric No. given twice (not changed again): {', '.join(used[:8])}."
        if bad:
            msg += f" Not a matric number: {', '.join(bad[:5])}."
        flash(msg, "ok" if done and not (missing or used or bad) else "warn")
        return redirect(request.referrer or url_for("student_register"))
