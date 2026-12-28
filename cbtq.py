"""CBT (OBJECTIVE) QUESTIONS (v5.0) — Exam Questions -> 🖥 CBT.

Lecturer, for each allocated course: type the questions one by one (question, options (a)–(d), tick the
correct one, a drawing if needed), paste many at once, or upload PDF / Word / Excel — the app reads them
(headings in the file are not needed and are ignored) and checks every question. Submit -> HOD / Examiner / Admin
approve or return, and download the CBT Excel exactly in the department's arrangement (Q, A, A, A, A with TRUE on
the correct option) named by the course code, e.g. "CEC 101.xlsx"; PDF / Word print with the answer key;
collate a class (one file per course in a zip).
"""
import io
import json
import os
import re
import zipfile

import cbtcore as C

SCHEMA = """
CREATE TABLE IF NOT EXISTS cbt_papers (
    id INTEGER PRIMARY KEY AUTOINCREMENT, owner_id INTEGER NOT NULL, session TEXT NOT NULL, semester TEXT NOT NULL,
    code TEXT NOT NULL, title TEXT NOT NULL DEFAULT '', cls TEXT NOT NULL DEFAULT '', units INTEGER NOT NULL DEFAULT 2,
    questions TEXT NOT NULL DEFAULT '[]', status TEXT NOT NULL DEFAULT 'DRAFT', comment TEXT NOT NULL DEFAULT '',
    orig_name TEXT, orig_path TEXT, orig_fmt TEXT, orig_at TEXT, undo TEXT,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, submitted_at TEXT, reviewed_by TEXT, reviewed_at TEXT,
    UNIQUE(session, semester, code, cls)
);
"""
STATUS = {"DRAFT": "Draft", "SUBMITTED": "Submitted", "RETURNED": "Returned for correction", "APPROVED": "Approved"}


def register(A):
    from flask import abort, flash, jsonify, redirect, render_template, request, send_file, url_for

    import allocation as AL
    import examcore as E

    app, db, now, log = A.app, A.db, A.now, A.log
    con = A.connect()
    con.executescript(SCHEMA)
    con.commit()
    con.close()
    folder = A.DeptPath("cbt_papers")
    os.makedirs(folder, exist_ok=True)
    is_editor, level_text, pick = A.exam_is_editor, A.exam_level_text, A.exam_pick

    def target():
        try:
            return int(A.setting("cbt_target") or 120)
        except ValueError:
            return 120

    def get(pid):
        p = db().execute("SELECT c.*, u.full_name AS owner_name FROM cbt_papers c JOIN users u ON u.id=c.owner_id"
                         " WHERE c.id=?", (pid,)).fetchone()
        u = A.current_user()
        if not p or (p["owner_id"] != u["id"] and not is_editor(u)):
            abort(404)
        return dict(p)

    def qs_of(p):
        try:
            return json.loads(p["questions"] or "[]")
        except ValueError:
            return []

    def figdir(pid):
        return os.path.join(folder, str(pid), "figs")

    def fig_paths(pid, qs):
        out = {}
        for i, q in enumerate(qs, 1):
            if q.get("fig"):
                path = os.path.join(figdir(pid), q["fig"])
                if os.path.exists(path):
                    out[i] = path
        return out

    def locked(p, u=None):
        return p["status"] in ("SUBMITTED", "APPROVED") and not is_editor(u or A.current_user())

    def save(pid, qs, undo=None, **extra):
        cols = {"questions": json.dumps(qs), "updated_at": now(), **extra}
        if undo is not None:
            cols["undo"] = json.dumps(undo)
        db().execute("UPDATE cbt_papers SET " + ", ".join(f"{k}=?" for k in cols) + " WHERE id=?", (*cols.values(), pid))

    def clean_q(q):
        opts = [(o or "").strip() for o in (q.get("opts") or [])][:4]
        while len(opts) < 4:
            opts.append("")
        ans = q.get("ans")
        return {"q": C.tidy(q.get("q") or ""), "opts": [C.tidy(o) for o in opts],
                "ans": ans if isinstance(ans, int) and 0 <= ans < 4 else None, "fig": q.get("fig") or ""}

    def title_of(p):
        return C.title_line(p["title"], level_text(p["cls"]), p["code"])

    # ------------------------------------------------------------- lists ----
    @app.route("/cbt")
    @A.login_required
    def cbt_list():
        u = A.current_user()
        ses, sem = pick()
        view = request.args.get("view") or ("all" if is_editor(u) else "mine")
        papers = {(r["code"], r["cls"]): dict(r) for r in db().execute(
            "SELECT c.*, u.full_name AS owner_name FROM cbt_papers c JOIN users u ON u.id=c.owner_id"
            " WHERE c.session=? AND c.semester=? AND c.copy_of IS NULL", (ses, sem))}
        for p in papers.values():
            p["n"] = len(qs_of(p))
        rows, seen = [], set()
        if view == "all" and is_editor(u):
            for a in db().execute("SELECT a.code, a.title, a.cls, a.cu, s.name AS staff, s.user_id FROM allocations a"
                                  " JOIN staff s ON s.id=a.staff_id WHERE a.session=? AND a.semester=? AND a.practical=0"
                                  " AND a.code NOT LIKE '%&%' ORDER BY a.cls, a.code", (ses, sem)):
                k = (a["code"], a["cls"])
                if k not in seen:
                    seen.add(k)
                    rows.append({"code": a["code"], "title": a["title"], "cls": a["cls"], "units": a["cu"],
                                 "staff": a["staff"], "user_id": a["user_id"], "paper": papers.get(k)})
            for k, p in papers.items():
                if k not in seen:
                    rows.append({"code": p["code"], "title": p["title"], "cls": p["cls"], "units": p["units"],
                                 "staff": p["owner_name"], "paper": p})
        else:
            view = "mine"
            for a in A.alloc_my_courses(u):
                if a["session"] != ses or a["semester"] != sem or a["practical"] or "&" in a["code"]:
                    continue
                k = (a["code"], a["cls"])
                if k not in seen:
                    seen.add(k)
                    rows.append({"code": a["code"], "title": a["title"], "cls": a["cls"], "units": a["cu"],
                                 "paper": papers.get(k)})
            for k, p in papers.items():
                if p["owner_id"] == u["id"] and k not in seen:
                    rows.append({"code": p["code"], "title": p["title"], "cls": p["cls"], "units": p["units"], "paper": p})
        classes = sorted({r["cls"] for r in rows}, key=AL.class_key)
        counts = {s: sum(1 for r in rows if (r["paper"] or {}).get("status") == s) for s in STATUS}
        counts["NONE"] = sum(1 for r in rows if not r["paper"])
        return render_template("cbt_list.html", rows=rows, view=view, ses=ses, sem=sem, classes=classes, counts=counts,
                               status=STATUS, editor=is_editor(u), level_text=level_text, target=target())

    @app.route("/cbt/open", methods=["POST"])
    @A.login_required
    def cbt_open():
        u = A.current_user()
        f = request.form
        ses, sem = A.clean_session(f.get("session")), f.get("semester")
        code = AL.norm_code(f.get("code"))
        cls = " ".join((f.get("cls") or "").split())
        if not (ses and sem in ("First", "Second") and code):
            flash("Choose the course, session and semester.", "error")
            return redirect(url_for("cbt_list"))
        r = db().execute("SELECT id FROM cbt_papers WHERE session=? AND semester=? AND code=? AND cls=?"
                         " AND copy_of IS NULL",
                         (ses, sem, code, cls)).fetchone()
        if r:
            return redirect(url_for("cbt_edit", pid=r["id"]))
        owner = u["id"]
        if is_editor(u) and (f.get("owner") or "").isdigit() and db().execute(
                "SELECT 1 FROM users WHERE id=?", (int(f["owner"]),)).fetchone():
            owner = int(f["owner"])
        pid = db().execute("INSERT INTO cbt_papers(owner_id, session, semester, code, title, cls, units, created_at,"
                           " updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                           (owner, ses, sem, code, " ".join((f.get("title") or "").split()), cls,
                            int(float(f.get("units") or 2) or 2), now(), now())).lastrowid
        log("CBT questions started", detail=f"{code} {cls} {sem} {ses}")
        db().commit()
        return redirect(url_for("cbt_edit", pid=pid))

    # -------------------------------------------------------------- edit ----
    @app.route("/cbt/<int:pid>", methods=["GET", "POST"])
    @A.login_required
    def cbt_edit(pid):
        p = get(pid)
        u = A.current_user()
        qs = qs_of(p)
        if request.method == "POST":
            f = request.form
            act = f.get("action") or "save"
            if p.get("copy_of") and act in ("submit", "approve", "return"):
                act = "save"                                  # a copy in Saved work is a personal working file
            if act in ("approve", "return") and is_editor(u):
                if act == "return" and not (f.get("comment") or "").strip():
                    flash("Write what the lecturer should correct.", "error")
                    return redirect(url_for("cbt_edit", pid=pid))
                if act == "approve" and not qs:
                    flash("There are no questions to approve yet.", "error")
                    return redirect(url_for("cbt_edit", pid=pid))
                db().execute("UPDATE cbt_papers SET status=?, comment=?, reviewed_by=?, reviewed_at=?, updated_at=?"
                             " WHERE id=?", ("APPROVED" if act == "approve" else "RETURNED",
                                             " ".join((f.get("comment") or "").split())[:500], u["full_name"], now(),
                                             now(), pid))
                log(f"CBT questions {act}", detail=f"{p['code']} {p['cls']}")
                db().commit()
                flash(f"{p['code']} CBT: " + ("approved." if act == "approve" else "returned for correction."), "ok")
                return redirect(url_for("cbt_list", session=p["session"], semester=p["semester"]))
            if locked(p, u):
                flash("These questions are with the HOD / Examiner — they cannot be changed now.", "warn")
                return redirect(url_for("cbt_edit", pid=pid))
            undo = {"questions": qs, "what": ""}
            # 1. the questions on the page (manual input)
            if "count" in f:
                new = []
                for i in range(int(f.get("count") or 0)):
                    if f.get(f"del_{i}"):
                        continue
                    q = {"q": f.get(f"q_{i}", ""), "opts": [f.get(f"o_{i}_{j}", "") for j in range(4)],
                         "ans": int(f[f"ans_{i}"]) if (f.get(f"ans_{i}") or "").isdigit() else None,
                         "fig": f.get(f"fig_{i}", "")}
                    if q["q"].strip() or any(o.strip() for o in q["opts"]):
                        new.append(clean_q(q))
                qs = new
            # 2. pictures for questions
            for k, file in request.files.items():
                m = re.fullmatch(r"figup_(\d+)", k)
                if not (m and file and file.filename):
                    continue
                i = int(m.group(1))
                if i >= len(qs):
                    continue
                from PIL import Image
                try:
                    im = Image.open(file.stream)
                    im.load()
                except Exception:                              # noqa: BLE001
                    flash(f"Question {i + 1}: that file is not a picture.", "error")
                    continue
                os.makedirs(figdir(pid), exist_ok=True)
                import uuid
                name = f"q{uuid.uuid4().hex[:10]}.png"
                if max(im.size) > 1600:
                    im.thumbnail((1600, 1600))
                im.convert("RGBA" if im.mode in ("RGBA", "LA", "P") else "RGB").save(os.path.join(figdir(pid), name))
                qs[i]["fig"] = name
            # 3. questions read from a file / pasted, already PREVIEWED by the lecturer
            added, how = [], f.get("how") or "add"
            if f.get("incoming"):
                try:
                    added = [x for x in json.loads(f["incoming"]) if isinstance(x, dict)]
                except ValueError:
                    added = []
                pend = os.path.join(folder, str(pid), "pending")
                meta = os.path.join(pend, "meta.json")
                if added and os.path.exists(meta):
                    try:
                        name = json.load(open(meta, encoding="utf-8")).get("name")
                    except ValueError:
                        name = None
                    if name and os.path.exists(os.path.join(pend, name)):
                        dst = os.path.join(folder, str(pid), name)
                        os.replace(os.path.join(pend, name), dst)
                        db().execute("UPDATE cbt_papers SET orig_name=?, orig_path=?, orig_fmt=?, orig_at=? WHERE id=?",
                                     (name, dst, name.rsplit(".", 1)[-1].upper(), now(), pid))
                import shutil
                shutil.rmtree(pend, ignore_errors=True)
                undo["what"] = f.get("incoming_what") or "questions read from a file"
            file = request.files.get("file")
            if not added and file and file.filename:
                if not re.search(r"\.(pdf|docx|xlsx|xlsm|txt)$", file.filename, re.I):
                    flash("Upload a PDF, Word (.docx) or Excel (.xlsx) file.", "error")
                    return redirect(url_for("cbt_edit", pid=pid))
                data = file.read()
                try:
                    added, _t = C.read_upload(file.filename, data)
                except Exception as exc:                       # noqa: BLE001
                    flash(f"Could not read {file.filename}: {exc}", "error")
                    return redirect(url_for("cbt_edit", pid=pid))
                d = os.path.join(folder, str(pid))
                os.makedirs(d, exist_ok=True)
                safe = re.sub(r"[^A-Za-z0-9._ -]+", "_", os.path.basename(file.filename))[-100:]
                with open(os.path.join(d, safe), "wb") as fh:
                    fh.write(data)
                db().execute("UPDATE cbt_papers SET orig_name=?, orig_path=?, orig_fmt=?, orig_at=? WHERE id=?",
                             (safe, os.path.join(d, safe), safe.rsplit(".", 1)[-1].upper(), now(), pid))
                if not added:
                    flash(f"No questions were found in {file.filename}. Each question needs its options (a)–(d) and "
                          "an answer (e.g. 'Answer: b', or TRUE beside the correct option in Excel).", "error")
                    return redirect(url_for("cbt_edit", pid=pid))
                undo["what"] = f"upload of {file.filename}"
            elif not added and (f.get("paste") or "").strip():
                added = C.parse(f["paste"])
                if not added:
                    flash("No questions found in what you pasted — see the example under the box.", "error")
                    return redirect(url_for("cbt_edit", pid=pid))
                undo["what"] = "pasted questions"
            if added:
                added = [clean_q(q) for q in added]
                qs = added if how == "replace" else qs + added
                flash(f"{len(added)} question(s) read" + (" — they replaced the old ones" if how == "replace" else
                                                          " and added") + ". Check the list below.", "ok")
            n_blank = int(f.get("add_blank") or 0) if (f.get("add_blank") or "").isdigit() else 0
            for _ in range(min(n_blank, 50)):
                qs.append({"q": "", "opts": ["", "", "", ""], "ans": None, "fig": ""})
            if f.get("clear"):
                undo["what"] = "remove all"
                qs = []
            upd = {}
            if act == "submit":
                probs = C.problems([q for q in qs]) or ([] if qs else ["there are no questions yet"])
                if probs:
                    flash("Not sent — fix these first: " + " · ".join(probs[:8]) + (" …" if len(probs) > 8 else ""),
                          "error")
                    save(pid, qs, undo if undo["what"] else None)
                    db().commit()
                    return redirect(url_for("cbt_edit", pid=pid))
                upd.update(status="SUBMITTED", submitted_at=now())
            elif p["status"] == "RETURNED":
                upd["status"] = "DRAFT"
            save(pid, qs, undo if undo["what"] else None, **upd)
            log("CBT questions " + ("submitted" if act == "submit" else "saved"), detail=f"{p['code']} {len(qs)} q")
            db().commit()
            if act == "submit":
                flash(f"📨 {p['code']}: {len(qs)} CBT questions sent to the HOD / Examiner / Admin.", "ok")
                return redirect(url_for("cbt_list", session=p["session"], semester=p["semester"]))
            if f.get("clear"):
                flash("All the questions were removed. Changed your mind? Press ↶ Undo.", "ok")
            elif not added and not n_blank:
                flash("Saved.", "ok")
            return redirect(url_for("cbt_edit", pid=pid) + (f"#q{len(qs) - 1}" if n_blank else ""))
        try:
            undo = json.loads(p.get("undo") or "null")
        except ValueError:
            undo = None
        past = [dict(r) for r in db().execute(
            "SELECT id, session, semester, code, cls FROM cbt_papers WHERE id!=? AND questions!='[]'" +
            ("" if u["role"] == "admin" else " AND owner_id=?") + " ORDER BY session DESC",
            (pid,) if u["role"] == "admin" else (pid, u["id"]))]
        return render_template("cbt_edit.html", p=p, qs=qs, problems=C.problems(qs) if qs else [], status=STATUS,
                               locked=locked(p, u), mine=p["owner_id"] == u["id"], editor=is_editor(u), undo=undo,
                               level_text=level_text, title_line=title_of(p), target=target(), past=past)

    @app.route("/cbt/<int:pid>/read", methods=["POST"])
    @A.login_required
    def cbt_read(pid):
        """Read a file / pasted text for the PREVIEW — nothing is saved until the lecturer confirms."""
        p = get(pid)
        if locked(p):
            abort(403)
        file = request.files.get("file")
        what = "pasted questions"
        try:
            if file and file.filename:
                if not re.search(r"\.(pdf|docx|xlsx|xlsm|txt)$", file.filename, re.I):
                    return jsonify(ok=False, error="Choose a PDF, Word (.docx) or Excel (.xlsx) file."), 400
                data = file.read()
                got, _t = C.read_upload(file.filename, data)
                import shutil
                pend = os.path.join(folder, str(pid), "pending")
                shutil.rmtree(pend, ignore_errors=True)
                os.makedirs(pend, exist_ok=True)
                safe = re.sub(r"[^A-Za-z0-9._ -]+", "_", os.path.basename(file.filename))[-100:]
                with open(os.path.join(pend, safe), "wb") as fh:
                    fh.write(data)
                with open(os.path.join(pend, "meta.json"), "w", encoding="utf-8") as fh:
                    json.dump({"name": safe}, fh)
                what = f"upload of {file.filename}"
            else:
                got = C.parse(request.form.get("paste") or "")
        except Exception as exc:                               # noqa: BLE001
            return jsonify(ok=False, error=f"Could not read it: {exc}"), 400
        got = [clean_q(x) for x in got]
        if not got:
            return jsonify(ok=False, error="No questions were found. Each question needs its options (a)–(d) and the "
                                           "answer (e.g. 'Answer: b', or TRUE beside the correct option in Excel)."), 400
        return jsonify(ok=True, questions=got, problems=C.problems(got), what=what, title=title_of(p))

    @app.route("/cbt/<int:pid>/undo", methods=["POST"])
    @A.login_required
    def cbt_undo(pid):
        p = get(pid)
        if locked(p):
            abort(403)
        try:
            u = json.loads(p.get("undo") or "null")
        except ValueError:
            u = None
        if not u:
            flash("Nothing to undo.", "warn")
        else:
            db().execute("UPDATE cbt_papers SET questions=?, undo=NULL, updated_at=? WHERE id=?",
                         (json.dumps(u["questions"]), now(), pid))
            db().commit()
            flash(f"↶ Undone — the questions are back as before \"{u.get('what') or 'the last change'}\".", "ok")
        return redirect(url_for("cbt_edit", pid=pid))

    @app.route("/cbt/<int:pid>/reuse", methods=["GET", "POST"])
    @A.login_required
    def cbt_reuse(pid):
        """Add questions from past CBT papers (his own; the Admin: any)."""
        p = get(pid)
        if locked(p):
            abort(403)
        u = A.current_user()
        ok = lambda r: u["role"] == "admin" or r["owner_id"] == u["id"]  # noqa: E731
        srcs = [int(x) for x in request.values.getlist("src") if x.isdigit()]
        papers = []
        for sid in srcs:
            r = db().execute("SELECT * FROM cbt_papers WHERE id=?", (sid,)).fetchone()
            if r and ok(r):
                papers.append(dict(r, qs=qs_of(r)))
        if request.method == "POST":
            qs = qs_of(p)
            add = []
            for r in papers:
                for i, q in enumerate(r["qs"]):
                    if request.form.get(f"pick_{r['id']}_{i}"):
                        q2 = clean_q(q)
                        if q2.get("fig"):
                            src = os.path.join(figdir(r["id"]), q2["fig"])
                            if os.path.exists(src):
                                import shutil
                                os.makedirs(figdir(pid), exist_ok=True)
                                shutil.copy(src, os.path.join(figdir(pid), q2["fig"]))
                        add.append(q2)
            save(pid, qs + add, {"questions": qs, "what": "questions from past papers"})
            db().commit()
            flash(f"{len(add)} question(s) added from past papers.", "ok")
            return redirect(url_for("cbt_edit", pid=pid))
        return render_template("cbt_reuse.html", p=p, papers=papers, level_text=level_text)

    @app.route("/cbt/<int:pid>/fig/<name>")
    @A.login_required
    def cbt_fig(pid, name):
        get(pid)
        path = os.path.join(figdir(pid), os.path.basename(name))
        if not os.path.exists(path):
            abort(404)
        return send_file(path, mimetype="image/png", max_age=0)

    # ------------------------------------------------------------ exports ---
    def printable(p, qs, fmt, key=True):
        """PDF / Word to read and print: heading, the questions with (a)–(d), and the answer key."""
        info = A.exam_info_of(p)
        figs = fig_paths(p["id"], qs)
        letters = "abcd"
        if fmt == "pdf":
            from reportlab.platypus import Image, KeepTogether, PageBreak, Paragraph, Spacer, Table, TableStyle

            def body(st, fs, W):
                out = [Paragraph("<b><i>OBJECTIVE (CBT) QUESTIONS</i></b>", st(fs + 0.5, True, 1, True)),
                       Paragraph(f"<i>{len(qs)} questions — choose the correct option (a, b, c or d).</i>",
                                 st(fs - 1, False, 1, True)), Spacer(1, 5)]
                for i, q in enumerate(qs, 1):
                    blk = [Table([[Paragraph(f"<b>{i}.</b>", st(fs, True)), Paragraph(E._esc(q["q"]), st(fs))]],
                                 colWidths=[fs * 2.6, W - fs * 2.6],
                                 style=[("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0),
                                        ("BOTTOMPADDING", (0, 0), (-1, -1), 0), ("VALIGN", (0, 0), (-1, -1), "TOP")])]
                    if figs.get(i):
                        try:
                            from reportlab.lib.utils import ImageReader
                            iw, ih = ImageReader(figs[i]).getSize()
                            k = min(W * 0.5 / iw, fs * 12 / ih, 1.5)
                            im = Image(figs[i], width=iw * k, height=ih * k)
                            blk.append(im)
                        except Exception:                      # noqa: BLE001
                            pass
                    cells = [Paragraph(f"({letters[j]}) {E._esc(o)}", st(fs)) for j, o in enumerate(q["opts"][:4])]
                    short = max([len(o) for o in q["opts"][:4]] or [0]) < 38
                    rows = [cells[0:2], cells[2:4]] if short and len(cells) == 4 else [[c] for c in cells]
                    ww = W - fs * 2.6
                    blk.append(Table(rows, colWidths=[ww / 2] * 2 if short and len(cells) == 4 else [ww], hAlign="RIGHT",
                                     style=[("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0),
                                            ("BOTTOMPADDING", (0, 0), (-1, -1), 0.5),
                                            ("VALIGN", (0, 0), (-1, -1), "TOP")]))
                    out += [KeepTogether(blk), Spacer(1, fs * 0.45)]
                if key:
                    out += [PageBreak(), Paragraph("<b>ANSWER KEY</b>", st(fs + 1, True, 1))]
                    cols, rows = 6, []
                    keys = [f"{i}. {letters[q['ans']] if q.get('ans') is not None else '—'}" for i, q in enumerate(qs, 1)]
                    per = -(-len(keys) // cols)
                    for r in range(per):
                        rows.append([keys[c * per + r] if c * per + r < len(keys) else "" for c in range(cols)])
                    if rows:
                        out.append(Table(rows, colWidths=[W / cols] * cols,
                                         style=[("FONTSIZE", (0, 0), (-1, -1), fs - 1)]))
                return out
            return E._pdf(info, body, 10.5, A.logo_file())
        d = E._docx_doc()
        E._docx_head(d, info, A.logo_file())
        E._para(d, [("OBJECTIVE (CBT) QUESTIONS", True, True)], 11, "center")
        for i, q in enumerate(qs, 1):
            E._para(d, [(f"{i}. ", True, False), (q["q"], False, False)], 10.5)
            if figs.get(i):
                from docx.shared import Mm
                try:
                    d.add_paragraph().add_run().add_picture(figs[i], width=Mm(70))
                except Exception:                              # noqa: BLE001
                    pass
            for j, o in enumerate(q["opts"][:4]):
                E._para(d, [(f"({letters[j]}) {o}", False, False)], 10.5, indent=8)
        if key:
            E.page_break(d)
            E._para(d, [("ANSWER KEY", True, False)], 11, "center")
            E._para(d, [("    ".join(f"{i}. {letters[q['ans']] if q.get('ans') is not None else '—'}"
                                     for i, q in enumerate(qs, 1)), False, False)], 10.5)
        buf = io.BytesIO()
        d.save(buf)
        buf.seek(0)
        return buf

    def code_name(p):
        return re.sub(r'[\\/:*?"<>|]+', "-", p["code"]).strip()

    def cbt_doc(p, fmt):
        """3.0 Nov (Exam collation): the CBT file (Excel) or a printable copy with the answer key (PDF / Word)."""
        qs = [clean_q(q) for q in qs_of(p)]
        if fmt == "xlsx":
            return C.to_xlsx(title_of(p), qs, fig_paths(p["id"], qs))
        return printable(p, qs, fmt)

    A.cbt_doc = cbt_doc
    A.cbt_name = lambda p: code_name(p)

    @app.route("/cbt/<int:pid>/export.<fmt>")
    @A.login_required
    def cbt_export(pid, fmt):
        if fmt in ("pdf", "docx"):                      # v4.0: the CBT is the Excel file only
            return redirect(url_for("cbt_export", pid=pid, fmt="xlsx"))
        if fmt not in ("xlsx", "orig"):
            abort(404)
        p = get(pid)
        if fmt == "orig":
            if not p["orig_path"] or not os.path.exists(p["orig_path"]):
                abort(404)
            return send_file(p["orig_path"], as_attachment=True, download_name=p["orig_name"])
        qs = [clean_q(q) for q in qs_of(p)]
        buf = C.to_xlsx(title_of(p), qs, fig_paths(pid, qs))
        return send_file(buf, as_attachment=request.args.get("view") != "1", mimetype=A.MIME[fmt],
                         download_name=f"{code_name(p)}.{fmt}")

    @app.route("/cbt/collate.zip", defaults={"fmt": "zip"})
    @app.route("/cbt/collate.<fmt>")
    @A.login_required
    def cbt_collate(fmt="zip"):
        if not is_editor():
            abort(403)
        if fmt != "zip":                                  # v4.0: Excel files only (no PDF)
            return redirect(url_for("cbt_collate", fmt="zip", **request.args))
        ses, sem = pick()
        cls = request.args.get("cls") or ""
        q = "SELECT * FROM cbt_papers WHERE session=? AND semester=? AND status='APPROVED' AND copy_of IS NULL"
        args = [ses, sem]
        if cls:
            q += " AND cls=?"
            args.append(cls)
        papers = [dict(r) for r in db().execute(q, args)]
        if not papers:
            flash("No approved CBT questions to collate yet" + (f" for {cls}" if cls else "") + ".", "warn")
            return redirect(url_for("cbt_list", session=ses, semester=sem))
        papers.sort(key=lambda r: (AL.class_key(r["cls"]), r["code"]))
        zname = re.sub(r"[^A-Za-z0-9]+", "_", f"CBT_{level_text(cls) if cls else 'ALL_CLASSES'}_{sem}_{ses}")
        buf = io.BytesIO()
        names = set()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for p in sorted(papers, key=lambda r: (AL.class_key(r["cls"]), r["code"])):
                qs = [clean_q(x) for x in qs_of(p)]
                name = f"{code_name(p)}.xlsx"
                if name in names:                          # the same code for two classes
                    name = f"{code_name(p)} ({level_text(p['cls'])}).xlsx"
                names.add(name)
                z.writestr(name, C.to_xlsx(title_of(p), qs, fig_paths(p["id"], qs)).getvalue())
        buf.seek(0)
        log("CBT questions collated", detail=f"{cls or 'all classes'} {sem} {ses}: {len(papers)}")
        db().commit()
        zname = re.sub(r"[^A-Za-z0-9]+", "_", f"CBT_{level_text(cls) if cls else 'ALL_CLASSES'}_{sem}_{ses}")
        return send_file(buf, as_attachment=True, download_name=f"{zname}.zip", mimetype="application/zip")

    @app.route("/cbt/target", methods=["POST"])
    @A.login_required
    def cbt_target():
        if not is_editor():
            abort(403)
        v = request.form.get("target") or ""
        if v.isdigit() and 1 <= int(v) <= 1000:
            db().execute("INSERT OR REPLACE INTO settings(key, value) VALUES('cbt_target', ?)", (v,))
            from flask import g
            g.pop("_settings", None)
            db().commit()
            flash(f"CBT: {v} questions expected per course (more is accepted).", "ok")
        return redirect(request.form.get("back") or url_for("cbt_list"))

    _ = jsonify
