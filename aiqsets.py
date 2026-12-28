"""3.0 Nov: ✨ Questions with AI, the exam way.

Theory: the AI writes THREE complete sets (A, B and C) that follow the exam rules already in the app (number of
questions by the course units, marks each, Question ONE compulsory, (a)(b)(c) parts and (i)(ii)(iii) sub-parts, the
heading, the instruction and the time). The lecturer looks at each set exactly as it prints, with its marking guide,
can swap single questions between the sets, then uses ONE set as the course's theory paper. The other sets are kept
in the Question bank only if he ticks them (and he can delete them there later).

Objective: ONE set in the CBT format (the CBT number of questions, 4 options A to D, one correct, answer key),
written in batches, then put in the course's CBT questions.

Source: the week-by-week topics of the uploaded curriculum, or topics he types, or the whole of one of his materials.
Everything sits under the one ✨ AI switch (aiq.allowed / check_allowed).
"""
import json
import re

import aiq
import aisource as SRC

SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_qsets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL, session TEXT, semester TEXT, code TEXT, title TEXT, level TEXT, cls TEXT,
    units INTEGER NOT NULL DEFAULT 2, kind TEXT NOT NULL DEFAULT 'theory', source TEXT NOT NULL DEFAULT '',
    src_text TEXT NOT NULL DEFAULT '', areas TEXT NOT NULL DEFAULT '[]', extra TEXT NOT NULL DEFAULT '',
    calc INTEGER NOT NULL DEFAULT 1, sets TEXT NOT NULL DEFAULT '{}', cbt TEXT NOT NULL DEFAULT '[]',
    target INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'draft', chosen TEXT NOT NULL DEFAULT '',
    kept TEXT NOT NULL DEFAULT '[]', error TEXT NOT NULL DEFAULT '', created_at TEXT, updated_at TEXT
);
"""
LETTERS = ("A", "B", "C")
BATCH = 40                                  # objective questions asked for in one go


def split_qs(body):
    """Theory text -> {number: [lines]} (a question starts with "N. " at the start of a line)."""
    out, cur = {}, None
    for ln in (body or "").split("\n"):
        m = re.match(r"^\s*(\d+)\.\s", ln)
        if m:
            cur = int(m.group(1))
            out.setdefault(cur, [])
        if cur is not None:
            out[cur].append(ln)
    return out


def join_qs(parts):
    return "\n".join(ln for n in sorted(parts) for ln in parts[n])


def renumber(lines, old, new):
    if not lines:
        return lines
    return [re.sub(r"^(\s*)%d\.(\s)" % old, r"\g<1>%d.\2" % new, lines[0], count=1)] + lines[1:]


def swap(sets, n, a, b):
    """Swap question n of set a with question n of set b (the questions, their marks and their marking guide)."""
    sa, sb = sets[a], sets[b]
    qa, qb = split_qs(sa["body"]), split_qs(sb["body"])
    if n not in qa or n not in qb:
        return False
    qa[n], qb[n] = qb[n], qa[n]
    ka = {k: v for k, v in sa["answers"].items() if k.split("|")[0] == str(n)}
    kb = {k: v for k, v in sb["answers"].items() if k.split("|")[0] == str(n)}
    for k in ka:
        sa["answers"].pop(k)
    for k in kb:
        sb["answers"].pop(k)
    sa["answers"].update(kb)
    sb["answers"].update(ka)
    sa["body"], sb["body"] = join_qs(qa), join_qs(qb)
    return True


def first_lines(sets):
    """The opening line of every question already written (so the next set is different)."""
    out = []
    for s in sets.values():
        for lines in split_qs(s.get("body")).values():
            t = re.sub(r"^\s*\d+\.\s*(\([a-z]\)\s*)?", "", lines[0])
            t = re.sub(r"\(\d+\s*marks?\)\s*$", "", t).strip()
            if t:
                out.append(t[:150])
    return out


def register(A):
    from flask import abort, flash, jsonify, redirect, render_template, request, url_for
    import examcore as E
    from allocation import norm_code

    app, db, now = A.app, A.db, A.now
    con = A.connect()
    con.executescript(SCHEMA)
    cols = {r[1] for r in con.execute("PRAGMA table_info(ai_qsets)")}
    if "spec" not in cols:
        con.execute("ALTER TABLE ai_qsets ADD COLUMN spec TEXT NOT NULL DEFAULT '{}'")
    if "ready" not in cols:
        con.execute("ALTER TABLE ai_qsets ADD COLUMN ready INTEGER NOT NULL DEFAULT 1")
    con.commit()
    con.close()

    def me():
        return A.current_user()

    def load(sid, own=True):
        r = db().execute("SELECT * FROM ai_qsets WHERE id=?", (sid,)).fetchone()
        u = me()
        if not r or (r["owner_id"] != u["id"] and (own or u["role"] != "admin")):
            abort(404)
        r = dict(r)
        r["sets"] = json.loads(r["sets"] or "{}")
        r["cbt"] = json.loads(r["cbt"] or "[]")
        r["kept"] = json.loads(r["kept"] or "[]")
        r["areas"] = json.loads(r["areas"] or "[]")
        return r

    def put(r, **kw):
        r.update(kw)
        db().execute("UPDATE ai_qsets SET sets=?, cbt=?, kept=?, status=?, chosen=?, error=?, updated_at=? WHERE id=?",
                     (json.dumps(r["sets"]), json.dumps(r["cbt"]), json.dumps(r["kept"]), r["status"], r["chosen"],
                      r["error"], now(), r["id"]))
        db().commit()

    def fake_paper(r, letter):
        s = r["sets"].get(letter) or {"body": "", "answers": {}}
        return {"id": 0, "owner_id": r["owner_id"], "session": r["session"], "semester": r["semester"],
                "code": r["code"], "title": r["title"], "cls": r["cls"], "units": r["units"], "body": s["body"],
                "answers": json.dumps(s["answers"]), "printed": None, "answer_n": None, "each": None,
                "time_allowed": "", "instruction": "", "font": None, "pages": None, "status": "DRAFT"}

    def paper_of(r):
        return db().execute("SELECT * FROM exam_papers WHERE session=? AND semester=? AND code=? AND cls=? AND"
                            " copy_of IS NULL", (r["session"], r["semester"], norm_code(r["code"]), r["cls"])).fetchone()

    def info(r):
        return {"code": r["code"], "title": r["title"] or "", "level": r["level"] or r["cls"], "areas": r["areas"]}

    # ------------------------------------------------------------- start ---
    @app.route("/exams/ai", methods=["GET", "POST"])
    @A.login_required
    def ai_questions():
        u = me()
        courses = A.live_my_courses()
        if request.method == "POST":
            try:
                A.ai_check_allowed()
            except A.AIError as exc:
                flash(str(exc), "error")
                return redirect(url_for("ai_questions"))
            f = request.form
            try:
                c = courses[int(f.get("course") or -1)]
            except (ValueError, IndexError):
                flash("Choose one of your courses.", "error")
                return redirect(url_for("ai_questions"))
            parts, areas, srcs, spec = [], [], [], {}
            if f.get("src_plan"):
                plan = A.course_plan(c["code"])
                pick = {int(x) for x in f.getlist("w") if x.isdigit()}
                rows = [t for i, t in enumerate(plan) if i in pick] if pick else plan
                if not rows:
                    flash("No curriculum topic was found for this course. Upload its curriculum in Curriculum, "
                          "or use another source.", "error")
                    return redirect(url_for("ai_questions", course=f.get("course")))
                out = []
                for t in rows:
                    wk = f"Week {t.get('week') or t.get('w')}: " if (t.get("week") or t.get("w")) else ""
                    outc = "; ".join(t.get("outcomes") or [])
                    out.append(f"{wk}{t.get('go', '')} {t.get('go_title', '')}" + (f" - {outc}" if outc else ""))
                    g = (t.get("go_title") or "").strip()
                    if g and g not in areas:
                        areas.append(g)
                parts.append("COURSE TOPICS FROM THE NBTE CURRICULUM, week by week:\n" + "\n".join(out))
                srcs.append(f"{len(rows)} curriculum topic(s)")
            if f.get("src_typed"):
                lines = [" ".join(x.split()) for x in (f.get("topics") or "").split("\n") if x.strip()]
                if not lines:
                    flash("Type the topics (one per line), or untick “Topics I type”.", "error")
                    return redirect(url_for("ai_questions", course=f.get("course")))
                areas += [x for x in lines[:12] if x not in areas]
                parts.append("TOPICS GIVEN BY THE LECTURER:\n" + "\n".join(lines))
                srcs.append(f"{len(lines)} topic(s) you typed")
            files = []
            if f.get("src_whole"):
                m = db().execute("SELECT * FROM materials WHERE id=? AND owner_id=?",
                                 (f.get("mat") or 0, u["id"])).fetchone()
                try:
                    src = SRC.from_material(A, dict(m)) if m else None
                except Exception:                              # noqa: BLE001
                    src = None
                if not src or not src["labels"]:
                    flash("Choose one of your materials that can be read (PDF, Word, PowerPoint, text or a photo).",
                          "error")
                    return redirect(url_for("ai_questions", course=f.get("course")))
                pick = SRC.pick(src, [], None, None)
                files.append({"token": src["token"], "pick": pick})
                if not areas:
                    areas = [sc["name"] for sc in src["sections"]][:12]
                srcs.append(f"the whole material “{src['name']}” ({len(src['labels'])} pages"
                            f"{', scanned: read by the AI' if src['scanned'] else ''})")
            if f.get("src_file"):
                src = SRC.load(A, f.get("token") or "")
                if not src:
                    flash("Choose one of your materials or upload a file first.", "error")
                    return redirect(url_for("ai_questions", course=f.get("course")))
                pick = SRC.pick(src, f.getlist("sec"), f.get("pfrom"), f.get("pto"))
                if not pick:
                    flash("Tick at least one part of the file (or widen the pages).", "error")
                    return redirect(url_for("ai_questions", course=f.get("course")))
                files.append({"token": src["token"], "pick": pick})
                if not areas:
                    areas = [sc["name"] for i, sc in enumerate(src["sections"])
                             if str(i) in f.getlist("sec") or not f.getlist("sec")][:12]
                labs = [src["labels"][i] for i in pick]
                span = labs[0] if len(labs) == 1 else f"{labs[0]} to {labs[-1]}"
                srcs.append(f"“{src['name']}” ({span}{', scanned: read by the AI' if src['scanned'] else ''})")
            if files:
                spec = {"files": files, "notes_first": not parts}
            if not parts and not spec:
                flash("Tick at least one source: curriculum topics, topics you type, or a file.", "error")
                return redirect(url_for("ai_questions", course=f.get("course")))
            text = "\n\n".join(parts)
            if not spec:
                text += "\n(No lecture notes were given: use standard textbook knowledge of these topics at this level.)"
            source = " + ".join(srcs)
            kind = "cbt" if f.get("kind") == "cbt" else "theory"
            cls, units = A.cls_units(u["id"], c["code"], c["session"], c["semester"], c["level"])
            try:
                target = int(A.setting("cbt_target") or 120)
            except ValueError:
                target = 120
            sid = db().execute(
                "INSERT INTO ai_qsets(owner_id, session, semester, code, title, level, cls, units, kind, source, src_text,"
                " areas, extra, calc, target, spec, ready, created_at, updated_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (u["id"], c["session"], c["semester"], norm_code(c["code"]), c.get("title") or "", c.get("level") or "",
                 cls, units, kind, source, text, json.dumps(areas[:12]), (f.get("extra") or "").strip()[:500],
                 1 if f.get("calc") == "1" else 0, max(5, min(200, target)), json.dumps(spec), 0 if spec else 1,
                 now(), now())).lastrowid
            db().commit()
            return redirect(url_for("ai_qset", sid=sid, go=1))
        try:
            ci = int(request.args.get("course") or 0)
        except ValueError:
            ci = 0
        ci = ci if 0 <= ci < len(courses) else 0
        plans = [A.course_plan(courses[ci]["code"])] if courses else []
        mats = [m for m in A.my_mats() if (m.get("fname") or "").lower().endswith(SRC.EXTS)]
        mine = [dict(r) for r in db().execute("SELECT * FROM ai_qsets WHERE owner_id=? ORDER BY id DESC", (u["id"],))]
        for r in mine:
            r["n_sets"] = len(json.loads(r["sets"] or "{}"))
            r["n_cbt"] = len(json.loads(r["cbt"] or "[]"))
            r["kept"] = json.loads(r["kept"] or "[]")
        try:
            target = int(A.setting("cbt_target") or 120)
        except ValueError:
            target = 120
        crule = None
        if courses:
            c = courses[ci]
            _cls, units = A.cls_units(u["id"], c["code"], c["session"], c["semester"], c["level"])
            crule = (units,) + tuple(A.exam_rules(units))
        return render_template("ai_questions.html", courses=courses, plan=plans[ci] if plans else [], mats=mats, ci=ci,
                               mine=mine, ok=A.ai_allowed(), ready=aiq.ready() or bool(aiq.own_key()), target=target, crule=crule)

    # ------------------------------------------------------- file sources ---
    @app.route("/exams/ai/source", methods=["POST"])
    @A.login_required
    def ai_source_upload():
        f = request.files.get("file")
        if not f or not f.filename:
            return jsonify(ok=False, msg="Choose a file.")
        try:
            src = SRC.from_upload(A, f.filename, f.read(), me()["id"])
        except ValueError as exc:
            return jsonify(ok=False, msg=str(exc))
        return jsonify(SRC.ui(src))

    @app.route("/exams/ai/source/mat/<int:mid>")
    @A.login_required
    def ai_source_mat(mid):
        m = db().execute("SELECT * FROM materials WHERE id=? AND owner_id=?", (mid, me()["id"])).fetchone()
        if not m:
            abort(404)
        if not m["fname"].lower().endswith(SRC.EXTS):
            return jsonify(ok=False, msg="This file cannot be read (use PDF, Word, PowerPoint, text or a photo).")
        try:
            src = SRC.from_material(A, dict(m))
        except Exception as exc:                               # noqa: BLE001
            return jsonify(ok=False, msg=f"Could not read the material: {exc}")
        return jsonify(SRC.ui(src))

    # -------------------------------------------------------------- write ---
    @app.route("/exams/ai/<int:sid>/step", methods=["POST"])
    @A.login_required
    def ai_qset_step(sid):
        """Write the next piece: the next missing set (theory) or the next batch (objective)."""
        r = load(sid)
        try:
            A.ai_check_allowed()
        except A.AIError as exc:
            return jsonify(ok=False, done=True, msg=str(exc))
        if r["status"] != "draft":
            return jsonify(ok=True, done=True, msg="")
        if not r.get("ready", 1):                             # a file is the source: read it first
            spec = json.loads(r.get("spec") or "{}")
            files = spec.get("files") or ([{"token": spec["token"], "pick": spec["pick"]}] if spec.get("token") else [])
            srcs = [(SRC.load(A, fl["token"], owner_id=r["owner_id"]), fl["pick"]) for fl in files]
            if not srcs or any(sc is None for sc, _p in srcs):
                put(r, error="The file is no longer there. Start again.")
                return jsonify(ok=False, done=True, msg="The file is no longer there. Start again.")
            total = sum(len(p) for sc, p in srcs if sc.get("scanned"))
            left = sum(len(SRC.missing(sc, p)) for sc, p in srcs)
            for src, pk in srcs:
                miss = SRC.missing(src, pk)
                if not miss:
                    continue
                batch = miss[:SRC.OCR_BATCH]
                try:
                    texts = aiq.read_scanned([SRC.page_image(src, i) for i in batch],
                                             [src["labels"][i] for i in batch])
                    A.ai_log(r["code"], "scan", True, len(batch))
                except A.AIError as exc:
                    A.ai_log(r["code"], "scan", False, 0, str(exc))
                    put(r, error=str(exc))
                    return jsonify(ok=False, done=False, msg=f"✨ The AI could not read the scanned pages: {exc}")
                for i, t in zip(batch, texts):
                    src.setdefault("ocr", {})[str(i)] = t
                SRC.save_ocr(A, src)
                return jsonify(ok=True, done=False, have=0, target=1,
                               msg=f"📷 Reading the scanned pages: {total - left + len(batch)} of {total} read…")
            notes = "\n\n".join(f"LECTURE NOTES ({sc['name']}):\n{SRC.notes_text(sc, p)}" for sc, p in srcs
                                 if SRC.notes_text(sc, p).strip())
            if not notes.strip():
                put(r, error="No text was found on those pages.")
                return jsonify(ok=False, done=True, msg="No text was found on those pages. Choose other pages.")
            if spec.get("notes_first"):
                text = notes
            else:
                text = (r["src_text"] + "\n\nSet the questions on the topics above. Use the LECTURE NOTES below for the"
                        " content, the worked examples, the numbers and the wording wherever they cover a topic; for a"
                        " topic they do not cover, use standard textbook knowledge at this level.\n\n" + notes)
            db().execute("UPDATE ai_qsets SET src_text=?, ready=1 WHERE id=?", (text, r["id"]))
            db().commit()
            r["src_text"], r["ready"] = text, 1
        if r["kind"] == "cbt":
            have = len(r["cbt"])
            if have >= r["target"]:
                return jsonify(ok=True, done=True, msg=f"{have} questions written.")
            n = min(BATCH, r["target"] - have)
            extra = r["extra"]
            if have:
                seen = "; ".join(q["q"][:90] for q in r["cbt"][-80:])
                extra = (extra + "\n" if extra else "") + "Do NOT repeat or rephrase any of these questions already " \
                                                           "written: " + seen
            try:
                qs = A.ai_cbt(r["src_text"], n, info(r), extra)
            except A.AIError as exc:
                put(r, error=str(exc))
                return jsonify(ok=False, done=False, msg=f"✨ The AI could not write this batch: {exc}")
            old = {q["q"].lower() for q in r["cbt"]}
            r["cbt"] += [q for q in qs if q["q"].lower() not in old]
            put(r, error="")
            got = len(r["cbt"])
            return jsonify(ok=True, done=got >= r["target"], have=got, target=r["target"],
                           msg=f"{got} of {r['target']} objective questions written.")
        todo = [x for x in LETTERS if x not in r["sets"]]
        if not todo:
            return jsonify(ok=True, done=True, msg="The three sets are ready.")
        letter = todo[0]
        printed, _answer, each, _t = A.exam_rules(r["units"])
        extra = r["extra"]
        if r["sets"]:
            extra = (extra + "\n" if extra else "") + (
                f"This is SET {letter} of three different papers on the same course. It must be clearly DIFFERENT from"
                " the sets already written: other questions, other definitions, other calculations with other numbers."
                " Do not repeat these questions: " + " | ".join(first_lines(r["sets"])))
        try:
            body, ans, made = A.ai_theory(r["src_text"], printed, each, info(r), extra, calc=bool(r["calc"]))
        except A.AIError as exc:
            put(r, error=str(exc))
            return jsonify(ok=False, done=False, msg=f"✨ The AI could not write Set {letter}: {exc}")
        r["sets"][letter] = {"body": body, "answers": ans, "made": made}
        put(r, error="")
        left = [x for x in LETTERS if x not in r["sets"]]
        return jsonify(ok=True, done=not left, have=len(r["sets"]), target=3,
                       msg=f"Set {letter} is ready ({made} question{'s' if made != 1 else ''})." +
                           (f" Writing Set {left[0]}…" if left else " The three sets are ready."))

    # --------------------------------------------------------------- view ---
    @app.route("/exams/ai/<int:sid>", methods=["GET", "POST"])
    @A.login_required
    def ai_qset(sid):
        r = load(sid, own=request.method == "POST")
        u = me()
        own = r["owner_id"] == u["id"]
        if request.method == "POST":
            f = request.form
            act = f.get("act")
            back = url_for("ai_qset", sid=sid, set=f.get("set") or None)
            if act == "delete":
                db().execute("DELETE FROM ai_qsets WHERE id=?", (sid,))
                db().commit()
                flash("Deleted.", "ok")
                return redirect(url_for("ai_questions"))
            if act == "swap" and r["kind"] == "theory":
                a, b = f.get("set"), f.get("with")
                try:
                    n = int(f.get("n") or 0)
                except ValueError:
                    n = 0
                if a in r["sets"] and b in r["sets"] and a != b and swap(r["sets"], n, a, b):
                    put(r)
                    flash(f"Question {n} of Set {a} and Question {n} of Set {b} were swapped (with their marking "
                          "guide).", "ok")
                else:
                    flash("That question is not in both sets.", "error")
                return redirect(back)
            if act == "again" and r["status"] == "draft":
                if r["kind"] == "theory":
                    r["sets"].pop(f.get("set") or "", None)
                else:
                    r["cbt"] = []
                put(r)
                return redirect(url_for("ai_qset", sid=sid, go=1, set=f.get("set") or None))
            if act == "unkeep" and r["kind"] == "theory":
                x = f.get("set")
                r["kept"] = [k for k in r["kept"] if k != x]
                if r["status"] != "draft" and x != r["chosen"]:
                    r["sets"].pop(x, None)
                if r["status"] != "draft" and not r["kept"]:
                    db().execute("DELETE FROM ai_qsets WHERE id=?", (sid,))
                    db().commit()
                    flash(f"Set {x} was deleted from the Question bank.", "ok")
                    return redirect(url_for("exam_bank"))
                put(r)
                flash(f"Set {x} was deleted from the Question bank.", "ok")
                return redirect(url_for("ai_qset", sid=sid))
            if act == "use" and r["kind"] == "theory":
                x = f.get("set")
                if x not in r["sets"]:
                    abort(400)
                ex = paper_of(r)
                if ex and ex["status"] in ("SUBMITTED", "APPROVED"):
                    flash(f"The theory questions of {r['code']} are already "
                          f"{'submitted' if ex['status'] == 'SUBMITTED' else 'approved'}: nothing was changed.", "error")
                    return redirect(back)
                s = r["sets"][x]
                if ex:
                    pid = ex["id"]
                    db().execute("UPDATE exam_papers SET body=?, answers=?, units=?, status=CASE WHEN status='RETURNED'"
                                 " THEN 'DRAFT' ELSE status END, updated_at=? WHERE id=?",
                                 (s["body"], json.dumps(s["answers"]), r["units"], now(), pid))
                else:
                    pid = db().execute(
                        "INSERT INTO exam_papers(owner_id, session, semester, code, title, cls, units, body, answers,"
                        " created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                        (r["owner_id"], r["session"], r["semester"], norm_code(r["code"]), r["title"], r["cls"],
                         r["units"], s["body"], json.dumps(s["answers"]), now(), now())).lastrowid
                keep = [k for k in f.getlist("keep") if k in r["sets"] and k != x] if r["status"] == "draft" else \
                    [k for k in r["kept"] if k != x] + ([r["chosen"]] if r["chosen"] and r["chosen"] != x else [])
                if not keep:
                    db().execute("DELETE FROM ai_qsets WHERE id=?", (sid,))
                    db().commit()
                else:
                    r["sets"] = {k: v for k, v in r["sets"].items() if k in keep or k == x}
                    put(r, status="used", chosen=x, kept=sorted(keep))
                A.log("theory questions by AI", None, f"{r['code']} {r['cls']}: Set {x}")
                db().commit()
                flash(f"✨ Set {x} is now the theory paper of {r['code']}." +
                      (f" Kept in the Question bank: Set {', Set '.join(sorted(keep))}." if keep else "") +
                      " Check every question, mark and answer, then submit as usual.", "ok")
                return redirect(url_for("exam_edit", pid=pid))
            if act == "save_cbt" and r["kind"] == "cbt":
                drop = {int(x) for x in f.getlist("drop") if x.isdigit()}
                qs = [q for i, q in enumerate(r["cbt"]) if i not in drop]
                if not qs:
                    flash("No question to save.", "error")
                    return redirect(back)
                res = A.cbt_put(r["owner_id"], r["session"], r["semester"], r["code"], r["title"], r["level"],
                                r["cls"], qs, "replace" if f.get("mode") == "replace" else "add")
                if not res["ok"]:
                    flash(res["msg"], "error")
                    return redirect(back)
                db().execute("DELETE FROM ai_qsets WHERE id=?", (sid,))
                db().commit()
                flash("✨ " + res["msg"], "ok")
                return redirect(url_for("cbt_edit", pid=res["pid"]))
            abort(400)
        view = []
        for x in LETTERS:
            if x not in r["sets"]:
                continue
            p = fake_paper(r, x)
            qs, notes, pl, ans = A.exam_build(p)
            try:
                _b, fs, npg = E.paper_pdf(A.exam_info_of(p), pl, qs, A.logo_file())
                p.update(font=fs, pages=npg)
            except Exception:                                  # noqa: BLE001
                pass
            view.append({"letter": x, "p": p, "qs": qs, "notes": notes, "pl": pl, "ans": ans,
                         "info": A.exam_info_of(p), "nums": [q["n"] for q in qs],
                         "kept": x in r["kept"], "chosen": x == r["chosen"]})
        ex = paper_of(r)
        printed, answer, each, tm = A.exam_rules(r["units"])
        show = request.args.get("set") or (r["chosen"] if r["chosen"] else (view[0]["letter"] if view else "A"))
        return render_template("ai_qset.html", r=r, view=view, E=E, own=own, ex=dict(ex) if ex else None,
                               show=show, go=request.args.get("go") == "1" and r["status"] == "draft",
                               rule=(printed, answer, each, tm), letters=LETTERS, fig_url=lambda n: "")

    def kept_sets():
        u = me()
        if not u:
            return []
        q = "SELECT * FROM ai_qsets WHERE kind='theory' AND status='used'"
        rows = db().execute(q + ("" if u["role"] == "admin" else " AND owner_id=?") + " ORDER BY code, id DESC",
                            () if u["role"] == "admin" else (u["id"],)).fetchall()
        out = []
        for r in rows:
            for k in json.loads(r["kept"] or "[]"):
                out.append({"sid": r["id"], "letter": k, "code": r["code"], "title": r["title"], "cls": r["cls"],
                            "session": r["session"], "semester": r["semester"], "at": r["updated_at"],
                            "owner_id": r["owner_id"]})
        return out

    app.add_template_global(kept_sets, "ai_kept_sets")
