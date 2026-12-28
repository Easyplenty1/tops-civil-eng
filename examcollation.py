"""3.0 Nov: 📝 EXAM COLLATION, a closed folder in Load Saved Work (HOD, Examiner, Admin): nothing of it shows there
until it is opened.

Inside: session by session (each year apart), semester, level: every allocated course with its THEORY paper (and
marking guide) and its OBJECTIVE (CBT) questions: who sent each, the date and time, status (sent / approved /
returned / draft / not started), late against the exam due date. "Not sent yet": each lecturer with the courses
expected from him, ⏰ Remind. Exports: each course alone (questions, marking guide, CBT in PDF / Word / Excel), at
once (a level or the whole semester; questions, guides, CBT or everything; PDF, Word, Excel or all three in a ZIP),
and the exam collation report. 🔎 Search any course in every session: it is also the QUESTION BANK (old papers,
kept papers and the papers of every year).
"""
import io
import json
import re
import zipfile


def register(A):
    from flask import abort, flash, redirect, render_template, request, send_file, url_for
    from allocation import class_key, class_to_level

    app, db, now = A.app, A.db, A.now
    SENT = ("SUBMITTED", "APPROVED")
    LAB = {"DRAFT": "Draft", "SUBMITTED": "Sent, waiting", "RETURNED": "Returned for correction", "APPROVED": "Approved",
           "PAST": "Question bank"}

    def norm(c):
        return (c or "").upper().replace(" ", "")

    def lt(cls):
        return A.exam_level_text(cls) if hasattr(A, "exam_level_text") else cls

    def sessions():
        rows = db().execute("SELECT DISTINCT session FROM allocations UNION SELECT DISTINCT session FROM exam_papers"
                            " UNION SELECT DISTINCT session FROM cbt_papers").fetchall()
        return sorted({r[0] for r in rows if r[0]}, reverse=True) or [A.setting("session") or ""]

    def due_of(ses, sem):
        return A.setting(f"exam_due|{ses}|{sem}") or ""

    def papers(ses, sem):
        th = {}
        for r in db().execute("SELECT e.*, u.full_name AS owner_name FROM exam_papers e JOIN users u ON u.id=e.owner_id"
                              " WHERE e.session=? AND e.semester=? AND e.status!='PAST' AND e.copy_of IS NULL",
                              (ses, sem)):
            th[(norm(r["code"]), r["cls"])] = dict(r)
        cb = {}
        for r in db().execute("SELECT c.*, u.full_name AS owner_name FROM cbt_papers c JOIN users u ON u.id=c.owner_id"
                              " WHERE c.session=? AND c.semester=? AND c.copy_of IS NULL", (ses, sem)):
            d = dict(r)
            try:
                d["n"] = len(json.loads(d["questions"] or "[]"))
            except ValueError:
                d["n"] = 0
            cb[(norm(r["code"]), r["cls"])] = d
        return th, cb

    def collate(ses, sem):
        th, cb = papers(ses, sem)
        due, today = due_of(ses, sem), now()[:10]
        try:
            alloc = [dict(r) for r in db().execute(
                "SELECT a.code, a.title, a.cls, a.cu, st.name AS staff, st.user_id FROM allocations a JOIN staff st"
                " ON st.id=a.staff_id WHERE a.session=? AND a.semester=? AND a.practical=0 AND a.code NOT LIKE '%&%'"
                " ORDER BY a.cls, a.code", (ses, sem))]
        except Exception:                                  # noqa: BLE001
            alloc = []
        levels, seen = {}, set()

        def late(p):
            if not due:
                return False
            if p and p["status"] in SENT:
                return (p.get("submitted_at") or p["updated_at"] or "")[:10] > due
            return today > due
        for a in alloc:
            k = (norm(a["code"]), a["cls"])
            if k in seen:
                continue
            seen.add(k)
            t, c = th.get(k), cb.get(k)
            lv = class_to_level(a["cls"]) or a["cls"]
            levels.setdefault(lv, []).append({"code": a["code"], "title": a["title"], "cls": a["cls"], "staff": a["staff"],
                                              "user_id": a["user_id"], "th": t, "cbt": c, "late_th": late(t),
                                              "late_cbt": late(c)})
        for k, p in list(th.items()) + list(cb.items()):
            if k not in seen:
                seen.add(k)
                lv = class_to_level(p["cls"]) or p["cls"]
                levels.setdefault(lv, []).append({"code": p["code"], "title": p["title"], "cls": p["cls"],
                                                  "staff": p["owner_name"], "user_id": p["owner_id"], "th": th.get(k),
                                                  "cbt": cb.get(k), "late_th": False, "late_cbt": False, "extra": True})
        order = {lv: i for i, lv in enumerate(A.LEVELS)}
        groups = [{"level": lv, "rows": rows} for lv, rows in sorted(levels.items(), key=lambda x: order.get(x[0], 99))]
        missing = {}
        for g in groups:
            for r in g["rows"]:
                need = []
                if not (r["th"] and r["th"]["status"] in SENT):
                    need.append("theory")
                if not (r["cbt"] and r["cbt"]["status"] in SENT):
                    need.append("CBT")
                if need:
                    missing.setdefault((r["staff"], r["user_id"]), []).append(dict(r, level=g["level"], need=need))
        missing = [{"staff": k[0], "user_id": k[1], "courses": v}
                   for k, v in sorted(missing.items(), key=lambda x: x[0][0] or "")]
        rows = [r for g in groups for r in g["rows"]]
        return {"groups": groups, "missing": missing, "due": due, "total": len(rows),
                "th_sent": sum(1 for r in rows if r["th"] and r["th"]["status"] in SENT),
                "cbt_sent": sum(1 for r in rows if r["cbt"] and r["cbt"]["status"] in SENT),
                "approved": sum(1 for r in rows if r["th"] and r["th"]["status"] == "APPROVED"),
                "late": sum(1 for r in rows if r["late_th"] or r["late_cbt"])}

    def search(q):
        """Every paper of every session whose code, title or lecturer matches: the question bank."""
        like = f"%{q.strip()}%"
        qn = f"%{norm(q)}%"
        out = []
        for r in db().execute("SELECT e.*, u.full_name AS owner_name FROM exam_papers e JOIN users u ON u.id=e.owner_id"
                              " WHERE e.copy_of IS NULL AND (REPLACE(UPPER(e.code),' ','') LIKE ? OR e.title LIKE ?"
                              " OR u.full_name LIKE ?) ORDER BY e.session DESC, e.semester, e.code", (qn, like, like)):
            out.append(dict(r, kind="theory"))
        for r in db().execute("SELECT c.*, u.full_name AS owner_name FROM cbt_papers c JOIN users u ON u.id=c.owner_id"
                              " WHERE c.copy_of IS NULL AND (REPLACE(UPPER(c.code),' ','') LIKE ? OR c.title LIKE ?"
                              " OR u.full_name LIKE ?) ORDER BY c.session DESC, c.semester, c.code", (qn, like, like)):
            try:
                n = len(json.loads(r["questions"] or "[]"))
            except ValueError:
                n = 0
            out.append(dict(r, kind="cbt", n=n))
        try:
            kept = db().execute("SELECT * FROM ai_qsets WHERE kind='theory' AND status='used' AND (REPLACE(UPPER(code),"
                                "' ','') LIKE ? OR title LIKE ?)", (qn, like)).fetchall()
        except Exception:                                  # noqa: BLE001
            kept = []
        for r in kept:
            for k in json.loads(r["kept"] or "[]"):
                out.append({"kind": "aiset", "id": r["id"], "letter": k, "code": r["code"], "title": r["title"],
                            "cls": r["cls"], "session": r["session"], "semester": r["semester"], "status": "KEPT",
                            "owner_name": "", "updated_at": r["updated_at"]})
        by = {}
        for p in out:
            by.setdefault(norm(p["code"]), {"code": p["code"], "title": p.get("title") or "", "papers": []})["papers"].append(p)
        for g in by.values():
            g["papers"].sort(key=lambda p: (p["session"] or "", p["semester"] != "Second"), reverse=True)
        return sorted(by.values(), key=lambda g: g["code"])

    A.exam_collate = collate
    A.exam_sessions = sessions                                    # 3.0 Dec: the phone's offline view          # 3.0 Dec: WhatsApp, who still owes exam questions

    @app.route("/saved/exams")
    @A.roles_required("hod", "admin", "examiner")
    def exam_collation():
        q = (request.args.get("q") or "").strip()
        ss = sessions()
        ses = request.args.get("session") if request.args.get("session") in ss else ss[0]
        sem = request.args.get("semester") if request.args.get("semester") in ("First", "Second") else "First"
        lv = request.args.get("level") or ""
        if q:
            return render_template("exam_collation.html", search=search(q), q=q, ses=ses, sem=sem, sessions=ss, c=None,
                                   lv=lv, levels=A.LEVELS, lab=LAB, lt=lt, back=request.full_path.rstrip("?"))
        c = collate(ses, sem)
        return render_template("exam_collation.html", search=None, q="", ses=ses, sem=sem, sessions=ss, c=c, lv=lv,
                               levels=A.LEVELS, lab=LAB, lt=lt, back=request.full_path.rstrip("?"))

    @app.route("/saved/exams/due", methods=["POST"])
    @A.roles_required("hod", "admin")
    def exam_collation_due():
        f = request.form
        ses, sem = f.get("session") or "", f.get("semester") or "First"
        d = (f.get("due_on") or "").strip()
        if d and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
            d = ""
        db().execute("INSERT OR REPLACE INTO settings(key, value) VALUES(?, ?)", (f"exam_due|{ses}|{sem}", d))
        A.log("exam questions due date", None, f"{sem} {ses}: {d or 'none'}")
        db().commit()
        flash(f"Exam questions due date {'set to ' + d if d else 'removed'} for {sem} Semester {ses}.", "ok")
        return redirect(url_for("exam_collation", session=ses, semester=sem))

    # ------------------------------------------------------------- exports ---
    def file_name(p, what, fmt):
        base = re.sub(r"[^A-Za-z0-9]+", "_", f"{p['code']}_{lt(p['cls'])}").strip("_")
        tag = {"paper": "QUESTIONS", "guide": "MARKING_GUIDE", "cbt": "CBT"}[what]
        return f"{base}_{tag}.{fmt}"

    def doc(p, what, fmt):
        if what == "cbt":
            return A.cbt_doc(p, fmt)
        return A.exam_doc_for(p, what, fmt)

    @app.route("/saved/exams/cbt/<int:pid>.<fmt>")
    @A.roles_required("hod", "admin", "examiner")
    def exam_collation_cbt(pid, fmt):
        if fmt not in ("pdf", "docx", "xlsx"):
            abort(404)
        p = db().execute("SELECT * FROM cbt_papers WHERE id=?", (pid,)).fetchone()
        if not p:
            abort(404)
        p = dict(p)
        return send_file(doc(p, "cbt", fmt), as_attachment=True, download_name=file_name(p, "cbt", fmt),
                         mimetype=A.MIME[fmt])

    @app.route("/saved/exams/export")
    @A.roles_required("hod", "admin", "examiner")
    def exam_collation_export():
        a = request.args
        ses, sem = a.get("session") or "", a.get("semester") or "First"
        cls_lv = a.get("level") or ""
        what = a.get("what") if a.get("what") in ("paper", "guide", "both", "cbt", "all") else "paper"
        fmt = a.get("fmt") if a.get("fmt") in ("pdf", "docx", "xlsx", "all") else "pdf"
        which = ("APPROVED",) if a.get("only") == "approved" else SENT
        th, cb = papers(ses, sem)
        th = [p for p in th.values() if p["status"] in which and (not cls_lv or class_to_level(p["cls"]) == cls_lv)]
        cb = [p for p in cb.values() if p["status"] in which and (not cls_lv or class_to_level(p["cls"]) == cls_lv)]
        kinds = {"paper": ["paper"], "guide": ["guide"], "both": ["paper", "guide"], "cbt": ["cbt"],
                 "all": ["paper", "guide", "cbt"]}[what]
        fmts = ["pdf", "docx", "xlsx"] if fmt == "all" else [fmt]
        items = [(p, k) for k in kinds for p in (cb if k == "cbt" else th)]
        items.sort(key=lambda x: (class_key(x[0]["cls"]), x[0]["code"], kinds.index(x[1])))
        back = a.get("back") if (a.get("back") or "").startswith("/") else url_for("exam_collation", session=ses,
                                                                                  semester=sem)
        if not items:
            flash("Nothing to export: no " + ("approved " if which == ("APPROVED",) else "sent ") + "paper"
                  + (f" for {cls_lv}" if cls_lv else "") + " yet.", "warn")
            return redirect(back)
        base = re.sub(r"[^A-Za-z0-9]+", "_", f"EXAMS_{cls_lv or 'ALL_LEVELS'}_{sem}_{ses}").strip("_")
        one = a.get("mode") == "one" and len(fmts) == 1 and fmts[0] == "pdf"
        if one:                                                     # one PDF, each paper on its own pages
            from pypdf import PdfReader, PdfWriter
            w = PdfWriter()
            for p, k in items:
                for pg in PdfReader(doc(p, k, "pdf")).pages:
                    w.add_page(pg)
            buf = io.BytesIO()
            w.write(buf)
            buf.seek(0)
            A.log("exam collation export", None, f"{len(items)} file(s) {sem} {ses} one PDF")
            db().commit()
            return send_file(buf, as_attachment=True, download_name=base + ".pdf", mimetype="application/pdf")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for fm in fmts:
                sub = {"pdf": "PDF/", "docx": "Word/", "xlsx": "Excel/"}[fm] if len(fmts) > 1 else ""
                for p, k in items:
                    lvd = re.sub(r"[^A-Za-z0-9]+", "_", class_to_level(p["cls"]) or p["cls"]) + "/"
                    z.writestr(sub + lvd + file_name(p, k, fm), doc(p, k, fm).getvalue())
        buf.seek(0)
        A.log("exam collation export", None, f"{len(items)} file(s) {sem} {ses} {','.join(fmts)}")
        db().commit()
        return send_file(buf, as_attachment=True, download_name=base + ".zip", mimetype="application/zip")

    @app.route("/saved/exams/report.<fmt>")
    @A.roles_required("hod", "admin", "examiner")
    def exam_collation_report(fmt):
        if fmt not in ("pdf", "docx", "xlsx"):
            abort(404)
        ses, sem = request.args.get("session") or "", request.args.get("semester") or "First"
        c = collate(ses, sem)
        title = f"EXAM QUESTIONS COLLATION: {sem.upper()} SEMESTER {ses}"
        summary = (f"{c['th_sent']} of {c['total']} theory papers sent ({c['approved']} approved) · {c['cbt_sent']} of"
                   f" {c['total']} CBT sent" + (f" · {c['late']} late (due {c['due']})" if c["due"] else "")
                   + f" · printed {now()[:16]}")
        head = ["S/N", "Course", "Title", "Lecturer", "Theory paper", "CBT"]

        def st(p, late):
            if not p:
                return "NOT SENT"
            s_ = LAB.get(p["status"], p["status"])
            when = (p.get("submitted_at") or "")[:16]
            return s_ + (f" {when}" if when and p["status"] in SENT else "") + (" (late)" if late else "")
        tables = []
        for g in c["groups"]:
            rows = []
            for i, r in enumerate(g["rows"], 1):
                cb = st(r["cbt"], r["late_cbt"])
                if r["cbt"]:
                    cb += f" · {r['cbt']['n']} questions"
                rows.append([i, r["code"], r["title"] or "", r["staff"] or "", st(r["th"], r["late_th"]), cb])
            tables.append((g["level"], rows))
        miss = [[i, m["staff"] or "(no name)", ", ".join(f"{x['code']} ({x['level']}: {' + '.join(x['need'])})"
                                                         for x in m["courses"])] for i, m in enumerate(c["missing"], 1)]
        name = re.sub(r"[^A-Za-z0-9]+", "_", f"Exam_collation_{sem}_{ses}").strip("_")
        A.log("exam collation report", None, f"{sem} {ses} ({fmt})")
        db().commit()
        return A.collation_table_file(fmt, name, title, summary, head, tables, miss,
                                      "NOT SENT YET: lecturers and the papers expected from them")
