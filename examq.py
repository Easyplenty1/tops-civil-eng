"""EXAM QUESTIONS (v4.4) — lecturers prepare / upload, the HOD, Examiner and Admin collate.

Lecturer (📝 Exam Questions): for each allocated course — type the questions or upload Word / PDF; the heading,
instruction, time allowed and marks follow the department's rules (by course units, Settings -> Exam paper
rules); the paper never goes beyond two A4 pages (the font is reduced); a MARKING GUIDE AND SOLUTIONS is
made for every paper (the lecturer writes the answers under each part). Submit -> the HOD / Examiner / Admin.
HOD / Examiner / Admin: every course of the semester with its status, open / return / approve, export each paper
and its marking guide in PDF, Word and Excel, and COLLATE a class (all its approved papers in one document).
"""
import io
import json
import os
import re
from datetime import datetime

import examcore as E

SCHEMA = """
CREATE TABLE IF NOT EXISTS exam_papers (
    id INTEGER PRIMARY KEY AUTOINCREMENT, owner_id INTEGER NOT NULL, session TEXT NOT NULL, semester TEXT NOT NULL,
    code TEXT NOT NULL, title TEXT NOT NULL DEFAULT '', cls TEXT NOT NULL DEFAULT '', units INTEGER NOT NULL DEFAULT 2,
    body TEXT NOT NULL DEFAULT '', answers TEXT NOT NULL DEFAULT '{}', printed INTEGER, answer_n INTEGER, each INTEGER,
    time_allowed TEXT NOT NULL DEFAULT '', instruction TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'DRAFT',
    comment TEXT NOT NULL DEFAULT '', orig_name TEXT, orig_path TEXT, orig_fmt TEXT, orig_at TEXT,
    font REAL, pages INTEGER, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, submitted_at TEXT,
    reviewed_by TEXT, reviewed_at TEXT, UNIQUE(session, semester, code, cls)
);
"""
STATUS = {"DRAFT": "Draft", "SUBMITTED": "Submitted", "RETURNED": "Returned for correction", "APPROVED": "Approved",
          "PAST": "Past paper (added)"}


def register(A):
    from flask import abort, flash, redirect, render_template, request, send_file, url_for

    import allocation as AL

    app, db, now, log = A.app, A.db, A.now, A.log
    con = A.connect()
    con.executescript(SCHEMA)
    try:
        con.execute("ALTER TABLE exam_papers ADD COLUMN undo TEXT")      # v4.9: Undo the last big change
    except Exception:                                      # noqa: BLE001 - already there
        pass
    con.commit()
    con.close()
    folder = A.DeptPath("exam_papers")
    os.makedirs(folder, exist_ok=True)
    EDIT = ("admin", "hod", "examiner")

    def is_editor(u=None):
        u = u or A.current_user()
        return bool(u) and u["role"] in EDIT

    def rl():
        return E.rules(A.setting("exam_rules"))

    def level_text(cls):
        c = AL.norm_class(cls or "")
        m = re.match(r"^(HND|ND) (\d)\s*(.*)$", c)
        if not m:
            return (cls or "").upper()
        dept = (m.group(3) or "Civil").strip()
        if dept.lower() == "civil":
            dept = "Civil Engineering"
        return f"{m.group(1)} {m.group(2)} {dept}".upper()

    def exam_inst():
        return A.setting("exam_institution") or "MICHEAL ADENIYI KOLEOSHO POLYTECHNIC, SAKI"

    def info_of(p):
        dept = A.setting("department") or "Civil Engineering"
        if not re.match(r"(?i)^department", dept):
            dept = "Department of " + dept
        school = A.setting("faculty") or "Engineering"
        if not re.match(r"(?i)^school", school):
            school = "School of " + school
        return {"inst": exam_inst(), "school": school, "dept": dept,
                "exam_line": f"{p['semester'].upper()} SEMESTER EXAMINATION FOR {p['session']} SESSION",
                "title_c": p["title"], "code": p["code"], "level": level_text(p["cls"]), "units": p["units"],
                "title": f"{p['code']} {p['session']}"}

    def plan(p):
        pl = E.plan_for(p["units"], rl())
        printed = p["printed"] or pl["printed"]
        answer_n = p["answer_n"] or pl["answer"]
        each = p["each"] or (int(rl().get("total") or 60) // max(1, answer_n))
        return {"printed": printed, "answer": answer_n, "each": each,
                "time": p["time_allowed"] or pl["time"],
                "instruction": p["instruction"] or E.instruction(answer_n, bool(rl().get("q1_compulsory", True)))}

    def figdir(pid):
        return os.path.join(folder, str(pid), "figs")

    def read_upload(pid, filename, data):
        """Questions + drawings of an uploaded Word / PDF paper (drawings saved as the paper's figures)."""
        d = figdir(pid)
        if os.path.isdir(d):
            for fn in os.listdir(d):
                if re.fullmatch(r"fig\d+\.png", fn):
                    os.remove(os.path.join(d, fn))
        text = E.strip_heading(E.upload_with_figs(filename, data, d))
        return E.renumber_figs(text, d)

    def pendir(pid):
        return os.path.join(folder, str(pid), "pending")

    def build(p, body=None, pending=False):
        """(questions with marks, notes, plan, answers)"""
        pl = plan(p)
        pl["figs"] = E.figs_in(os.path.join(pendir(p["id"]), "figs") if pending else figdir(p["id"]))
        qs = E.question_range_words(E.parse(p["body"] if body is None else body))
        notes = E.allocate(qs, pl["each"], rl().get("weights") or "2,2,1")
        if qs and len(qs) != pl["printed"]:
            notes.insert(0, f"{len(qs)} question(s) found — the rule for a {p['units']}-unit course is {pl['printed']} "
                            f"printed, answer {pl['answer']}.")
        try:
            ans = json.loads(p["answers"] or "{}")
        except ValueError:
            ans = {}
        return qs, notes, pl, ans

    def get(pid, edit=False):
        p = db().execute("SELECT e.*, u.full_name AS owner_name FROM exam_papers e JOIN users u ON u.id=e.owner_id"
                         " WHERE e.id=?", (pid,)).fetchone()
        u = A.current_user()
        if not p or (p["owner_id"] != u["id"] and not is_editor(u)):
            abort(404)
        if edit and (p["owner_id"] != u["id"] and not is_editor(u) or p["status"] in ("SUBMITTED", "APPROVED")
                     and not is_editor(u)):
            abort(403)
        return dict(p)

    def pick():
        a = request.values
        ses = A.clean_session(a.get("session")) or (A.known_sessions() or [""])[0]
        sem = a.get("semester") if a.get("semester") in ("First", "Second") else "First"
        return ses, sem

    # --------------------------------------------------------------- lists --
    @app.route("/exams")
    @A.login_required
    def exams():
        u = A.current_user()
        ses, sem = pick()
        view = request.args.get("view") or ("all" if is_editor(u) else "mine")
        papers = {(r["code"], r["cls"]): dict(r) for r in db().execute(
            "SELECT e.*, u.full_name AS owner_name FROM exam_papers e JOIN users u ON u.id=e.owner_id"
            " WHERE e.session=? AND e.semester=? AND e.status!='PAST' AND e.copy_of IS NULL", (ses, sem))}
        if view == "all" and is_editor(u):
            allocs = db().execute("SELECT a.code, a.title, a.cls, a.cu, s.name AS staff, s.user_id FROM allocations a"
                                  " JOIN staff s ON s.id=a.staff_id WHERE a.session=? AND a.semester=? AND a.practical=0"
                                  " AND a.code NOT LIKE '%&%' ORDER BY a.cls, a.code", (ses, sem)).fetchall()
            rows, seen = [], set()
            for a in allocs:
                k = (a["code"], a["cls"])
                if k in seen:
                    continue
                seen.add(k)
                rows.append({"code": a["code"], "title": a["title"], "cls": a["cls"], "units": a["cu"],
                             "staff": a["staff"], "user_id": a["user_id"], "paper": papers.get(k)})
            for k, p in papers.items():
                if k not in seen:
                    rows.append({"code": p["code"], "title": p["title"], "cls": p["cls"], "units": p["units"],
                                 "staff": p["owner_name"], "paper": p})
            classes = sorted({r["cls"] for r in rows}, key=AL.class_key)
            counts = {s: sum(1 for r in rows if (r["paper"] or {}).get("status") == s) for s in STATUS}
            counts["NONE"] = sum(1 for r in rows if not r["paper"])
            return render_template("exams.html", view=view, rows=rows, classes=classes, ses=ses, sem=sem, counts=counts,
                                   status=STATUS, editor=True, level_text=level_text)
        mine = [a for a in A.alloc_my_courses(u) if a["session"] == ses and a["semester"] == sem
                and not a["practical"] and "&" not in a["code"]]
        rows, seen = [], set()
        for a in mine:
            k = (a["code"], a["cls"])
            if k in seen:
                continue
            seen.add(k)
            rows.append({"code": a["code"], "title": a["title"], "cls": a["cls"], "units": a["cu"], "paper": papers.get(k)})
        for k, p in papers.items():
            if p["owner_id"] == u["id"] and k not in seen:
                rows.append({"code": p["code"], "title": p["title"], "cls": p["cls"], "units": p["units"], "paper": p})
        return render_template("exams.html", view="mine", rows=rows, ses=ses, sem=sem, status=STATUS,
                               editor=is_editor(u), level_text=level_text, classes=[], counts={})

    @app.route("/exams/open", methods=["POST"])
    @A.login_required
    def exam_open():
        """Start (or open) the paper of a course."""
        u = A.current_user()
        f = request.form
        ses, sem = A.clean_session(f.get("session")), f.get("semester")
        code = AL.norm_code(f.get("code"))
        cls = " ".join((f.get("cls") or "").split())
        if not (ses and sem in ("First", "Second") and code):
            flash("Choose the course, session and semester.", "error")
            return redirect(url_for("exams"))
        r = db().execute("SELECT id FROM exam_papers WHERE session=? AND semester=? AND code=? AND cls=?"
                         " AND copy_of IS NULL",
                         (ses, sem, code, cls)).fetchone()
        if r:
            return redirect(url_for("exam_edit", pid=r["id"]))
        units = int(float(f.get("units") or 2) or 2)
        owner = u["id"]
        if is_editor(u) and (f.get("owner") or "").isdigit():
            if db().execute("SELECT 1 FROM users WHERE id=?", (int(f["owner"]),)).fetchone():
                owner = int(f["owner"])
        pid = db().execute("INSERT INTO exam_papers(owner_id, session, semester, code, title, cls, units, created_at,"
                           " updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                           (owner, ses, sem, code, " ".join((f.get("title") or "").split()), cls, units, now(),
                            now())).lastrowid
        log("exam paper started", detail=f"{code} {cls} {sem} {ses}")
        db().commit()
        return redirect(url_for("exam_edit", pid=pid))

    # --------------------------------------------------------------- edit ---
    @app.route("/exams/<int:pid>", methods=["GET", "POST"])
    @A.login_required
    def exam_edit(pid):
        p = get(pid)
        u = A.current_user()
        mine = p["owner_id"] == u["id"]
        locked = p["status"] in ("SUBMITTED", "APPROVED") and not is_editor(u)
        if request.method == "POST":
            f = request.form
            act = f.get("action") or "save"
            if p.get("copy_of") and act in ("submit", "approve", "return"):
                act = "save"                                  # a copy in Saved work is a personal working file
            if act in ("approve", "return") and is_editor(u):
                if act == "return" and not (f.get("comment") or "").strip():
                    flash("Write what the lecturer should correct.", "error")
                    return redirect(url_for("exam_edit", pid=pid))
                if act == "approve" and not (p["body"] or "").strip():
                    flash("There are no questions to approve yet.", "error")
                    return redirect(url_for("exam_edit", pid=pid))
                db().execute("UPDATE exam_papers SET status=?, comment=?, reviewed_by=?, reviewed_at=?, updated_at=?"
                             " WHERE id=?", ("APPROVED" if act == "approve" else "RETURNED",
                                             " ".join((f.get("comment") or "").split())[:500], u["full_name"], now(), now(),
                                             pid))
                log(f"exam paper {act}", detail=f"{p['code']} {p['cls']}")
                db().commit()
                flash(f"{p['code']}: " + ("approved." if act == "approve" else "returned to the lecturer for correction."),
                      "ok")
                return redirect(url_for("exams", session=p["session"], semester=p["semester"]))
            if locked:
                flash("This paper is with the HOD / Examiner — it cannot be changed now.", "warn")
                return redirect(url_for("exam_edit", pid=pid))
            upd = {}
            file = request.files.get("file")
            if file and file.filename:
                if not re.search(r"\.(docx|pdf)$", file.filename, re.I):
                    flash("Upload a Word (.docx) or PDF question paper.", "error")
                    return redirect(url_for("exam_edit", pid=pid))
                data = file.read()
                try:
                    text = read_upload(pid, file.filename, data)
                except Exception as exc:                       # noqa: BLE001
                    flash(f"Could not read {file.filename}: {exc}", "error")
                    return redirect(url_for("exam_edit", pid=pid))
                nf = len(E.figs_in(figdir(pid)))
                d = os.path.join(folder, str(pid))
                os.makedirs(d, exist_ok=True)
                safe = re.sub(r"[^A-Za-z0-9._ -]+", "_", os.path.basename(file.filename))[-100:]
                path = os.path.join(d, safe)
                with open(path, "wb") as fh:
                    fh.write(data)
                upd.update(body=text, orig_name=safe, orig_path=path, orig_at=now(),
                           orig_fmt="Word" if safe.lower().endswith(".docx") else "PDF")
                flash(f"{file.filename} read — check the questions below"
                      + (f" ({nf} drawing{'s' if nf != 1 else ''} placed in the questions)" if nf else "")
                      + ". Your original is kept with the paper.", "ok")
            elif "body" in f:
                upd["body"] = f.get("body") or ""
            if f.get("pending") and os.path.isdir(pendir(pid)):      # a file read and previewed: keep it now
                import shutil
                meta = {}
                try:
                    meta = json.load(open(os.path.join(pendir(pid), "meta.json"), encoding="utf-8"))
                except (OSError, ValueError):
                    meta = {}
                if os.path.isdir(figdir(pid)):
                    shutil.rmtree(figdir(pid))
                if os.path.isdir(os.path.join(pendir(pid), "figs")):
                    os.replace(os.path.join(pendir(pid), "figs"), figdir(pid))
                if meta.get("name") and os.path.exists(os.path.join(pendir(pid), meta["name"])):
                    dst = os.path.join(folder, str(pid), meta["name"])
                    os.replace(os.path.join(pendir(pid), meta["name"]), dst)
                    upd.update(orig_name=meta["name"], orig_path=dst, orig_at=now(),
                               orig_fmt="Word" if meta["name"].lower().endswith(".docx") else "PDF")
                shutil.rmtree(pendir(pid), ignore_errors=True)
            for k, col in (("printed", "printed"), ("answer_n", "answer_n"), ("each", "each")):
                if (f.get(k) or "").isdigit():
                    upd[col] = int(f[k])
            for k in ("time_allowed", "instruction", "title"):
                if k in f:
                    upd[k] = " ".join((f.get(k) or "").split())
            if (f.get("units") or "").isdigit():
                upd["units"] = int(f["units"])
            ans = {}
            try:
                ans = json.loads(p["answers"] or "{}")
            except ValueError:
                pass
            for k, v in f.items():
                if k.startswith("ans_"):
                    ans[k[4:]] = v.strip()
            upd["answers"] = json.dumps(ans)
            upd["updated_at"] = now()
            if act == "submit" and p["status"] != "PAST":
                upd.update(status="SUBMITTED", submitted_at=now())
            elif p["status"] == "RETURNED":
                upd["status"] = "DRAFT"
            db().execute("UPDATE exam_papers SET " + ", ".join(f"{k}=?" for k in upd) + " WHERE id=?",
                         (*upd.values(), pid))
            p2 = get(pid)
            qs, notes, pl, an = build(p2)
            try:
                _buf, fs, n = E.paper_pdf(info_of(p2), pl, qs, A.logo_file())
                db().execute("UPDATE exam_papers SET font=?, pages=? WHERE id=?", (fs, n, pid))
            except Exception:                                  # noqa: BLE001
                pass
            log("exam paper " + ("submitted" if act == "submit" else "saved"), detail=f"{p['code']} {p['cls']}")
            db().commit()
            if act == "submit":
                flash(f"📨 {p['code']} question paper and marking guide sent to the HOD / Examiner / Admin.", "ok")
                return redirect(url_for("exams", session=p["session"], semester=p["semester"]))
            if not (file and file.filename):
                flash("Saved.", "ok")
            return redirect(url_for("exam_edit", pid=pid))
        qs, notes, pl, ans = build(p)
        keys = E.guide_keys(qs)
        undo = None
        try:
            undo = json.loads(p.get("undo") or "null")
        except ValueError:
            undo = None
        return render_template("exam_edit.html", p=p, qs=qs, notes=notes, pl=pl, ans=ans, keys=keys, mine=mine,
                               locked=locked, editor=is_editor(u), status=STATUS, E=E, level_text=level_text,
                               rules=rl(), info=info_of(p), undo=undo,
                               fig_url=lambda n: url_for("exam_fig", pid=pid, n=n))

    # ------------------------------------------- live preview / drawings (v4.9) --
    @app.route("/exams/<int:pid>/live", methods=["POST"])
    @A.login_required
    def exam_live(pid):
        """The preview as the lecturer types — nothing is saved."""
        p = dict(get(pid))
        f = request.form
        for k, col in (("printed", "printed"), ("answer_n", "answer_n"), ("each", "each"), ("units", "units")):
            if (f.get(k) or "").isdigit():
                p[col] = int(f[k])
        for k in ("time_allowed", "instruction"):
            if k in f:
                p[k] = " ".join((f.get(k) or "").split())
        pend = bool(f.get("pending")) and os.path.isdir(pendir(pid))
        qs, notes, pl, ans = build(p, f.get("body") or "", pending=pend)
        for k, v in f.items():
            if k.startswith("ans_"):
                ans[k[4:]] = v.strip()
        try:
            _b, fs, n = E.paper_pdf(info_of(p), pl, qs, A.logo_file())
            p.update(font=fs, pages=n)
        except Exception:                                      # noqa: BLE001
            pass
        return render_template("_exam_preview.html", p=p, qs=qs, pl=pl, ans=ans, E=E, info=info_of(p), notes=notes,
                               fig_url=lambda n: url_for("exam_fig", pid=pid, n=n, pending=1 if pend else None),
                               live=True)

    @app.route("/exams/<int:pid>/read", methods=["POST"])
    @A.login_required
    def exam_read(pid):
        """Read an uploaded Word / PDF paper for the PREVIEW — nothing is saved until the lecturer presses Save."""
        from flask import jsonify
        p = get(pid)
        if p["status"] in ("SUBMITTED", "APPROVED") and not is_editor():
            abort(403)
        file = request.files.get("file")
        if not file or not file.filename or not re.search(r"\.(docx|pdf)$", file.filename, re.I):
            return jsonify(ok=False, error="Choose a Word (.docx) or PDF question paper."), 400
        import shutil
        data = file.read()
        shutil.rmtree(pendir(pid), ignore_errors=True)
        d = os.path.join(pendir(pid), "figs")
        try:
            text = E.renumber_figs(E.strip_heading(E.upload_with_figs(file.filename, data, d)), d)
        except Exception as exc:                               # noqa: BLE001
            return jsonify(ok=False, error=f"Could not read {file.filename}: {exc}"), 400
        safe = re.sub(r"[^A-Za-z0-9._ -]+", "_", os.path.basename(file.filename))[-100:]
        with open(os.path.join(pendir(pid), safe), "wb") as fh:
            fh.write(data)
        with open(os.path.join(pendir(pid), "meta.json"), "w", encoding="utf-8") as fh:
            json.dump({"name": safe}, fh)
        return jsonify(ok=True, body=text, figs=len(E.figs_in(d)), name=file.filename)

    @app.route("/exams/<int:pid>/fig/<int:n>.png")
    @A.login_required
    def exam_fig(pid, n):
        get(pid)
        path = os.path.join(os.path.join(pendir(pid), "figs") if request.args.get("pending") else figdir(pid),
                            f"fig{n}.png")
        if not os.path.exists(path):
            abort(404)
        return send_file(path, mimetype="image/png", max_age=0)

    @app.route("/exams/<int:pid>/figure", methods=["POST"])
    @A.login_required
    def exam_figure(pid):
        """Add a drawing (photo / scan / picture) to a typed paper — "[Figure n]" marks where it goes."""
        from flask import jsonify
        p = get(pid)
        if p["status"] in ("SUBMITTED", "APPROVED") and not is_editor():
            abort(403)
        file = request.files.get("figure")
        if not file or not file.filename:
            return jsonify(ok=False, error="Choose the picture of the drawing."), 400
        from PIL import Image
        try:
            im = Image.open(file.stream)
            im.load()
        except Exception:                                      # noqa: BLE001
            return jsonify(ok=False, error="That file is not a picture (use JPG or PNG)."), 400
        d = figdir(pid)
        os.makedirs(d, exist_ok=True)
        n = max(E.figs_in(d) or {0: None}) + 1
        if max(im.size) > 1800:
            im.thumbnail((1800, 1800))
        im.convert("RGBA" if im.mode in ("RGBA", "LA", "P") else "RGB").save(os.path.join(d, f"fig{n}.png"))
        log("exam drawing added", detail=f"{p['code']} figure {n}")
        db().commit()
        if request.form.get("ajax"):
            return jsonify(ok=True, n=n, marker=f"[Figure {n}]", url=url_for("exam_fig", pid=pid, n=n))
        db().execute("UPDATE exam_papers SET body=?, updated_at=? WHERE id=?",
                     ((p["body"] or "").rstrip() + f"\n[Figure {n}]", now(), pid))
        db().commit()
        flash(f"Figure {n} added at the end — move the line [Figure {n}] to where it belongs.", "ok")
        return redirect(url_for("exam_edit", pid=pid))

    # ------------------------------------------------------------- exports --
    def doc_for(p, what, fmt):
        qs, notes, pl, ans = build(p)
        info = info_of(p)
        logo = A.logo_file()
        if what == "guide":
            if fmt == "pdf":
                return E.guide_pdf(info, pl, qs, ans, logo)
            if fmt == "docx":
                return E.to_docx(lambda d: E.guide_docx_into(d, info, pl, qs, ans, logo))
            return E.to_xlsx([(p["code"], info, E.g_rows(qs, ans), ["MARKING GUIDE AND SOLUTIONS"])])
        if fmt == "pdf":
            return E.paper_pdf(info, pl, qs, logo)[0]
        fs = E.paper_pdf(info, pl, qs, logo)[1]
        if fmt == "docx":
            return E.to_docx(lambda d: E.paper_docx_into(d, info, pl, qs, logo, fs))
        return E.to_xlsx([(p["code"], info, E.q_rows(qs), [f"Instruction: {pl['instruction']}",
                                                          f"Time Allowed: {pl['time']}"])])

    @app.route("/exams/<int:pid>/<what>.<fmt>")
    @A.login_required
    def exam_export(pid, what, fmt):
        if what not in ("paper", "guide", "original") or fmt not in ("pdf", "docx", "xlsx"):
            abort(404)
        p = get(pid)
        if what == "original":
            if not p["orig_path"] or not os.path.exists(p["orig_path"]):
                abort(404)
            return send_file(p["orig_path"], as_attachment=True, download_name=p["orig_name"])
        buf = doc_for(p, what, fmt)
        name = re.sub(r"[^A-Za-z0-9]+", "_", f"{p['code']}_{level_text(p['cls'])}_{p['semester']}_{p['session']}")
        name += "_MARKING_GUIDE" if what == "guide" else "_QUESTIONS"
        return send_file(buf, as_attachment=request.args.get("view") != "1", download_name=f"{name}.{fmt}",
                         mimetype=A.MIME[fmt])

    @app.route("/exams/collate.<fmt>")
    @A.login_required
    def exam_collate(fmt):
        """All APPROVED papers of a class (or of the whole semester) in one document — each paper on its own pages."""
        if not is_editor() or fmt not in ("pdf", "docx", "xlsx"):
            abort(403)
        ses, sem = pick()
        cls = request.args.get("cls") or ""
        what = "guide" if request.args.get("what") == "guide" else "paper"
        q = "SELECT * FROM exam_papers WHERE session=? AND semester=? AND status='APPROVED' AND copy_of IS NULL"
        args = [ses, sem]
        if cls:
            q += " AND cls=?"
            args.append(cls)
        papers = sorted([dict(r) for r in db().execute(q, args)], key=lambda r: (AL.class_key(r["cls"]), r["code"]))
        if not papers:
            flash("No approved paper to collate yet" + (f" for {cls}" if cls else "") + ".", "warn")
            return redirect(url_for("exams", session=ses, semester=sem))
        logo = A.logo_file()
        if fmt == "pdf":
            from pypdf import PdfReader, PdfWriter
            w = PdfWriter()
            for p in papers:
                for pg in PdfReader(doc_for(p, what, "pdf")).pages:
                    w.add_page(pg)
            buf = io.BytesIO()
            w.write(buf)
            buf.seek(0)
        elif fmt == "docx":
            def fill(d):
                for i, p in enumerate(papers):
                    if i:
                        E.page_break(d)
                    qs, _n, pl, ans = build(p)
                    info = info_of(p)
                    if what == "guide":
                        E.guide_docx_into(d, info, pl, qs, ans, logo)
                    else:
                        E.paper_docx_into(d, info, pl, qs, logo, E.paper_pdf(info, pl, qs, logo)[1])
            buf = E.to_docx(fill)
        else:
            items = []
            for p in papers:
                qs, _n, pl, ans = build(p)
                info = info_of(p)
                items.append((p["code"], info, E.g_rows(qs, ans) if what == "guide" else E.q_rows(qs),
                              ["MARKING GUIDE AND SOLUTIONS"] if what == "guide" else
                              [f"Instruction: {pl['instruction']}", f"Time Allowed: {pl['time']}"]))
            buf = E.to_xlsx(items)
        log("exam papers collated", detail=f"{cls or 'all classes'} {sem} {ses}: {len(papers)}")
        db().commit()
        name = re.sub(r"[^A-Za-z0-9]+", "_", f"{level_text(cls) if cls else 'ALL_CLASSES'}_{sem}_{ses}")
        name += "_MARKING_GUIDES" if what == "guide" else "_EXAM_QUESTIONS"
        return send_file(buf, as_attachment=True, download_name=f"{name}.{fmt}", mimetype=A.MIME[fmt])

    # -------------------------------------------------------------- rules ---
    @app.route("/exams/rules", methods=["POST"])
    @A.login_required
    def exam_rules():
        if not is_editor():
            abort(403)
        f = request.form
        r = E.rules(A.setting("exam_rules"))
        for u in ("1", "2", "3", "4"):
            for k in ("printed", "answer"):
                v = f.get(f"r{u}_{k}")
                if (v or "").isdigit() and 1 <= int(v) <= 15:
                    r[u][k] = int(v)
            if f.get(f"r{u}_time"):
                r[u]["time"] = " ".join(f[f"r{u}_time"].split())[:30]
        if (f.get("total") or "").isdigit():
            r["total"] = int(f["total"])
        r["q1_compulsory"] = bool(f.get("q1"))
        if re.fullmatch(r"\s*\d+(\s*,\s*\d+)*\s*", f.get("weights") or ""):
            r["weights"] = re.sub(r"\s", "", f["weights"])
        db().execute("INSERT OR REPLACE INTO settings(key, value) VALUES('exam_rules', ?)", (json.dumps(r),))
        if "exam_institution" in f:
            db().execute("INSERT OR REPLACE INTO settings(key, value) VALUES('exam_institution', ?)",
                         (" ".join(f["exam_institution"].split()),))
        from flask import g
        g.pop("_settings", None)
        log("exam rules saved")
        db().commit()
        flash("Exam paper rules saved — they apply to every paper that has not set its own.", "ok")
        return redirect(request.form.get("back") or url_for("exams"))

    app.add_template_global(lambda: E.rules(A.setting("exam_rules")), "exam_rules_now")
    app.add_template_global(exam_inst, "exam_institution_now")
    # ------------------------------------------------------ question bank (v4.5) --
    def bank_rows(u, code=None):
        """Papers this user may REUSE: his own papers; the Admin may reuse every paper."""
        q = ("SELECT e.*, u.full_name AS owner_name FROM exam_papers e JOIN users u ON u.id=e.owner_id"
             " WHERE TRIM(e.body)!='' AND e.copy_of IS NULL")
        args = []
        if u["role"] != "admin":
            q += " AND e.owner_id=?"
            args.append(u["id"])
        if code:
            q += " AND e.code=?"
            args.append(code)
        rows = [dict(r) for r in db().execute(q, args)]
        rows.sort(key=lambda r: (r["code"], r["session"], r["semester"] == "First"), reverse=True)
        rows.sort(key=lambda r: r["code"])
        return rows

    def refresh(pid):
        p2 = get(pid)
        qs, _n, pl, _a = build(p2)
        try:
            _b, fs, n = E.paper_pdf(info_of(p2), pl, qs, A.logo_file())
            db().execute("UPDATE exam_papers SET font=?, pages=? WHERE id=?", (fs, n, pid))
        except Exception:                                      # noqa: BLE001
            pass

    def editable(p):
        u = A.current_user()
        if p["owner_id"] != u["id"] and not is_editor(u):
            abort(403)
        if p["status"] in ("SUBMITTED", "APPROVED") and not is_editor(u):
            abort(403)

    @app.route("/exams/bank")
    @A.login_required
    def exam_bank():
        u = A.current_user()
        rows = bank_rows(u)
        courses = {}
        for r in rows:
            courses.setdefault(r["code"], []).append(r)
        return render_template("exam_bank.html", courses=courses, status=STATUS, level_text=level_text,
                               admin=u["role"] == "admin", sessions=A.known_sessions())

    @app.route("/exams/bank/add", methods=["POST"])
    @A.login_required
    def exam_bank_add():
        """Put an OLD paper (set before this app) in the question bank — optional."""
        u = A.current_user()
        f = request.form
        ses = A.clean_session(f.get("session"))
        sem = f.get("semester") if f.get("semester") in ("First", "Second") else ""
        code = AL.norm_code(f.get("code"))
        cls = " ".join((f.get("cls") or "").split())
        file = request.files.get("file")
        if not (ses and sem and code and cls):
            flash("Give the course code, class, session and semester of the past paper.", "error")
            return redirect(url_for("exam_bank"))
        if db().execute("SELECT 1 FROM exam_papers WHERE session=? AND semester=? AND code=? AND cls=? AND copy_of IS NULL",
                        (ses, sem, code, cls)).fetchone():
            flash(f"{code} {cls} {sem} Semester {ses} is already in the bank.", "warn")
            return redirect(url_for("exam_bank"))
        body, orig = f.get("body") or "", None
        if file and file.filename:
            if not re.search(r"\.(docx|pdf)$", file.filename, re.I):
                flash("Upload a Word (.docx) or PDF paper.", "error")
                return redirect(url_for("exam_bank"))
            data = file.read()
            import tempfile
            tmpd = tempfile.mkdtemp(dir=folder)
            try:
                body = E.renumber_figs(E.strip_heading(E.upload_with_figs(file.filename, data, tmpd)), tmpd)
            except Exception as exc:                           # noqa: BLE001
                flash(f"Could not read {file.filename}: {exc}", "error")
                return redirect(url_for("exam_bank"))
            orig = (file.filename, data, tmpd)
        if not body.strip():
            flash("Upload the past paper or type its questions.", "error")
            return redirect(url_for("exam_bank"))
        units = int(f["units"]) if (f.get("units") or "").isdigit() else 2
        pid = db().execute("INSERT INTO exam_papers(owner_id, session, semester, code, title, cls, units, body, status,"
                           " created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,'PAST',?,?)",
                           (u["id"], ses, sem, code, " ".join((f.get("title") or "").split()), cls, units, body, now(),
                            now())).lastrowid
        if orig:
            os.makedirs(os.path.join(folder, str(pid)), exist_ok=True)
            if os.path.isdir(figdir(pid)):
                import shutil
                shutil.rmtree(figdir(pid))
            os.replace(orig[2], figdir(pid))
            d = os.path.join(folder, str(pid))
            os.makedirs(d, exist_ok=True)
            safe = re.sub(r"[^A-Za-z0-9._ -]+", "_", os.path.basename(orig[0]))[-100:]
            with open(os.path.join(d, safe), "wb") as fh:
                fh.write(orig[1])
            db().execute("UPDATE exam_papers SET orig_name=?, orig_path=?, orig_at=?, orig_fmt=? WHERE id=?",
                         (safe, os.path.join(d, safe), now(), "Word" if safe.lower().endswith(".docx") else "PDF", pid))
        refresh(pid)
        log("past exam paper added", detail=f"{code} {cls} {sem} {ses}")
        db().commit()
        flash(f"{code} {sem} Semester {ses} added to the question bank — check the questions it read.", "ok")
        return redirect(url_for("exam_edit", pid=pid))

    @app.route("/exams/<int:pid>/reorder", methods=["POST"])
    @A.login_required
    def exam_reorder(pid):
        """Move questions: 1 -> 6, 2 -> 7 … the answers of the marking guide move with them."""
        p = get(pid)
        editable(p)
        try:
            ans = json.loads(p["answers"] or "{}")
        except ValueError:
            ans = {}
        qs = E.tag_answers(E.parse(p["body"]), ans)
        targets = {}
        for q in qs:
            v = request.form.get(f"to_{q['n']}") or ""
            if v.isdigit():
                targets[q["n"]] = int(v)
        db().execute("UPDATE exam_papers SET undo=? WHERE id=?",
                     (json.dumps({"body": p["body"], "answers": p["answers"], "what": "rearrange"}), pid))
        if request.form.get("clear"):                      # 🗑 Remove all questions (Undo brings them back)
            db().execute("UPDATE exam_papers SET body='', answers='{}', undo=?, updated_at=? WHERE id=?",
                         (json.dumps({"body": p["body"], "answers": p["answers"], "what": "remove all"}), now(), pid))
            log("exam questions removed (all)", detail=f"{p['code']} {p['cls']}")
            db().commit()
            flash("All the questions were removed. Changed your mind? Press ↶ Undo.", "ok")
            return redirect(url_for("exam_edit", pid=pid))
        drop = {int(x) for x in request.form.getlist("drop") if x.isdigit()}
        qs2 = E.reorder(qs, targets)
        qs2 = [q for q in qs2 if q["n"] not in drop]
        body, answers = E.finish(qs2)
        db().execute("UPDATE exam_papers SET body=?, answers=?, updated_at=? WHERE id=?",
                     (body, json.dumps(answers), now(), pid))
        refresh(pid)
        log("exam questions rearranged", detail=f"{p['code']} {p['cls']}")
        db().commit()
        flash("Questions rearranged — the marking guide answers moved with them.", "ok")
        return redirect(url_for("exam_edit", pid=pid))

    @app.route("/exams/<int:pid>/undo", methods=["POST"])
    @A.login_required
    def exam_undo(pid):
        p = get(pid)
        editable(p)
        try:
            u = json.loads(p.get("undo") or "null")
        except ValueError:
            u = None
        if not u:
            flash("Nothing to undo.", "warn")
            return redirect(url_for("exam_edit", pid=pid))
        db().execute("UPDATE exam_papers SET body=?, answers=?, undo=NULL, updated_at=? WHERE id=?",
                     (u["body"], u["answers"], now(), pid))
        refresh(pid)
        log("exam paper undo", detail=f"{p['code']} {u.get('what', '')}")
        db().commit()
        flash(f"↶ Undone — the questions are back as they were before \"{u.get('what', 'the last change')}\".", "ok")
        return redirect(url_for("exam_edit", pid=pid))

    @app.route("/exams/<int:pid>/build", methods=["GET", "POST"])
    @A.login_required
    def exam_build(pid):
        """Make this paper from questions of past papers — one year or two / three years together."""
        p = get(pid)
        editable(p)
        u = A.current_user()
        allowed = {r["id"]: r for r in bank_rows(u) if r["id"] != pid}
        if request.method == "POST":
            f = request.form
            groups, order = {}, 0
            srcs = {}
            for k, v in f.items(multi=True):
                if not k.startswith("to:") or not v.strip().isdigit():
                    continue
                _, sid, key = k.split(":", 2)
                sid = int(sid) if sid.isdigit() else -1
                if sid not in allowed and sid != 0:
                    abort(403)
                if sid not in srcs:
                    r = p if sid == 0 else allowed[sid]
                    try:
                        a = json.loads(r["answers"] or "{}")
                    except ValueError:
                        a = {}
                    srcs[sid] = E.tag_answers(E.parse(r["body"]), a)
                obj = E.find(srcs[sid], key)
                if obj is None:
                    continue
                kind = "q" if key.count("|") == 0 else "p" if key.count("|") == 1 else "s"
                order += 1
                groups.setdefault(int(v), []).append((order, kind, obj))
            if not groups:
                flash("Tick the questions (or parts) you want and give each one its new question number.", "error")
                return redirect(request.full_path)
            new = [E.build_question([(k, o) for _o, k, o in sorted(groups[t], key=lambda x: x[0])])
                   for t in sorted(groups)]
            body, answers = E.finish(new)
            db().execute("UPDATE exam_papers SET undo=? WHERE id=?",
                         (json.dumps({"body": p["body"], "answers": p["answers"], "what": "build from past papers"}), pid))
            db().execute("UPDATE exam_papers SET body=?, answers=?, updated_at=?, status=CASE WHEN status='RETURNED'"
                         " THEN 'DRAFT' ELSE status END WHERE id=?", (body, json.dumps(answers), now(), pid))
            refresh(pid)
            log("exam paper built from past papers", detail=f"{p['code']} {p['cls']}: {len(new)} questions")
            db().commit()
            flash(f"Your paper now has {len(new)} question(s) from the past papers — check it, add the answers that"
                  " are missing, then Save.", "ok")
            return redirect(url_for("exam_edit", pid=pid))
        chosen = [int(x) for x in request.args.getlist("src") if x.isdigit() and int(x) in allowed]
        if not chosen and "src" not in request.args:
            chosen = [r["id"] for r in allowed.values() if r["code"] == p["code"]]
        show = []
        if p["body"].strip():
            show.append((0, dict(p, session="This paper", semester=""), E.item_keys(E.parse(p["body"]))))
        for sid in chosen:
            show.append((sid, allowed[sid], E.item_keys(E.parse(allowed[sid]["body"]))))
        return render_template("exam_build.html", p=p, allowed=sorted(allowed.values(), key=lambda r: (
            r["code"] != p["code"], r["code"], r["session"]), reverse=False), chosen=chosen, show=show,
            level_text=level_text, status=STATUS, admin=u["role"] == "admin")

    A.exam_doc_for = doc_for
    A.exam_level_text = level_text                      # v5.0: shared with the CBT questions
    A.exam_info_of = info_of
    A.exam_build = build                                # v5.1: Saved work preview
    A.exam_pick = pick
    A.exam_is_editor = is_editor
    A.exam_refresh = refresh                            # 3.0 Dec: after a paper comes from the phone
    _ = datetime
