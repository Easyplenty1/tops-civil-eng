"""v3.7 — 📚 Course materials and 📝 assignments.

Materials: the lecturer uploads notes, slides and past questions for a course; the students of that class download
them in their portal. Assignments: the lecturer sets one (details, optional attachment, due date, mark); students
upload their work before the due date; he marks each one; the average of the assignments can go into the CA
column of his result sheet (a missed assignment counts as 0) — only when he presses it.
"""
import io
import os
import re
import zipfile
from datetime import datetime

SCHEMA = """
CREATE TABLE IF NOT EXISTS materials (
    id INTEGER PRIMARY KEY AUTOINCREMENT, owner_id INTEGER NOT NULL,
    session TEXT NOT NULL, semester TEXT NOT NULL, code TEXT NOT NULL, ctitle TEXT NOT NULL DEFAULT '',
    level TEXT NOT NULL, programme TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL, fname TEXT NOT NULL, stored TEXT NOT NULL, size INTEGER NOT NULL DEFAULT 0,
    downloads INTEGER NOT NULL DEFAULT 0, at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS assignments (
    id INTEGER PRIMARY KEY AUTOINCREMENT, owner_id INTEGER NOT NULL,
    session TEXT NOT NULL, semester TEXT NOT NULL, code TEXT NOT NULL, ctitle TEXT NOT NULL DEFAULT '',
    level TEXT NOT NULL, programme TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL, details TEXT NOT NULL DEFAULT '', due_at TEXT NOT NULL, out_of REAL NOT NULL DEFAULT 10,
    allow_late INTEGER NOT NULL DEFAULT 0, fname TEXT NOT NULL DEFAULT '', stored TEXT NOT NULL DEFAULT '',
    closed INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS mat_progress (
    id INTEGER PRIMARY KEY AUTOINCREMENT, mid INTEGER NOT NULL REFERENCES materials(id) ON DELETE CASCADE,
    owner_id INTEGER NOT NULL, upto TEXT NOT NULL, topic TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
    at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS asg_subs (
    aid INTEGER NOT NULL REFERENCES assignments(id) ON DELETE CASCADE, matric TEXT NOT NULL, name TEXT NOT NULL DEFAULT '',
    fname TEXT NOT NULL, stored TEXT NOT NULL, size INTEGER NOT NULL DEFAULT 0, note TEXT NOT NULL DEFAULT '',
    at TEXT NOT NULL, late INTEGER NOT NULL DEFAULT 0, score REAL, remark TEXT NOT NULL DEFAULT '', marked_at TEXT,
    PRIMARY KEY (aid, matric)
);
"""
MAT_EXT = {".pdf", ".doc", ".docx", ".ppt", ".pptx", ".xls", ".xlsx", ".jpg", ".jpeg", ".png", ".zip", ".txt", ".dwg"}
SUB_EXT = {".pdf", ".doc", ".docx", ".jpg", ".jpeg", ".png", ".zip", ".xlsx", ".pptx", ".dwg"}
MAT_MAX, SUB_MAX = 30 * 1024 * 1024, 15 * 1024 * 1024


def safe(name):
    base, ext = os.path.splitext(os.path.basename(name or "file"))
    return (re.sub(r"[^A-Za-z0-9._ -]+", "_", base).strip(" ._")[:80] or "file") + ext.lower()


def size_text(n):
    return f"{n / 1048576:.1f} MB" if n >= 1048576 else f"{max(1, n // 1024)} KB"


def register(A):
    from flask import abort, flash, redirect, render_template, request, send_file, url_for

    app, db, now = A.app, A.db, A.now
    con = A.connect()
    con.executescript(SCHEMA)
    if "pages" not in {c[1] for c in con.execute("PRAGMA table_info(materials)")}:
        con.execute("ALTER TABLE materials ADD COLUMN pages TEXT")          # v3.9: JSON list of page labels
    con.commit()
    con.close()
    folder = A.DeptPath("classroom")
    os.makedirs(folder, exist_ok=True)
    app.add_template_filter(size_text, "fsize")

    def save_upload(f, sub, allowed, limit):
        """-> (fname, stored, size) or an error text."""
        if not f or not f.filename:
            return "Choose a file."
        ext = os.path.splitext(f.filename)[1].lower()
        if ext not in allowed:
            return f"That kind of file ({ext or 'no extension'}) is not allowed. Use: " + ", ".join(sorted(allowed))
        data = f.read()
        if len(data) > limit:
            return f"The file is too big (max {limit // 1048576} MB)."
        if not data:
            return "The file is empty."
        d = os.path.join(folder, sub)
        os.makedirs(d, exist_ok=True)
        stored = os.path.join(sub, datetime.now().strftime("%Y%m%d%H%M%S%f") + ext)
        with open(os.path.join(folder, stored), "wb") as out:
            out.write(data)
        return safe(f.filename), stored, len(data)

    def save_bytes(name, data, sub="materials"):
        """3.0 Nov: a file made by the app (an AI drawing) kept like an uploaded one -> (fname, stored, size)."""
        os.makedirs(os.path.join(folder, sub), exist_ok=True)
        stored = os.path.join(sub, datetime.now().strftime("%Y%m%d%H%M%S%f") + os.path.splitext(name)[1].lower())
        with open(os.path.join(folder, stored), "wb") as out:
            out.write(data)
        return safe(name), stored, len(data)

    A.class_save_bytes = save_bytes

    def path_of(stored):
        p = os.path.normpath(os.path.join(folder, stored or ""))
        if not stored or not p.startswith(os.path.normpath(folder)) or not os.path.exists(p):
            abort(404)
        return p

    A.mat_file = lambda stored: path_of(stored)

    def remove(stored):
        try:
            if stored:
                os.remove(os.path.join(folder, stored))
        except OSError:
            pass

    def me():
        return A.current_user()

    def mine(table, i):
        r = db().execute(f"SELECT * FROM {table} WHERE id=?", (i,)).fetchone()
        u = me()
        if not r or (r["owner_id"] != u["id"] and u["role"] not in ("hod", "admin")):
            abort(404)
        return r

    def roster_of(r):
        return A.course_roster(r["session"], r["semester"], r["code"], r["level"], r["programme"])

    def due_passed(a):
        return datetime.now().strftime("%Y-%m-%dT%H:%M") > a["due_at"]

    def nice_due(d):
        try:
            return datetime.strptime(d, "%Y-%m-%dT%H:%M").strftime("%a %d %b %Y, %I:%M %p")
        except ValueError:
            return d

    app.add_template_filter(nice_due, "nice_due")

    # ------------------------------------------------------------------ staff hub ---
    @app.route("/class")
    @A.login_required
    def class_hub():
        if not (A.feature_on("materials") or A.feature_on("assign")):
            flash("That feature is turned off.", "warn")
            return redirect(url_for("dashboard"))
        u = me()
        mats = [dict(r) for r in db().execute("SELECT * FROM materials WHERE owner_id=? ORDER BY id DESC", (u["id"],))]
        for m in mats:                                   # v4.6: test / CBT / theory straight from each readable file
            m["readable"] = qgen.can_read(m["fname"]) and m.get("pages") != "[]"      # None = not read yet
        asgs = [dict(r) for r in db().execute(
            "SELECT a.*, (SELECT COUNT(*) FROM asg_subs s WHERE s.aid=a.id) AS n,"
            " (SELECT COUNT(*) FROM asg_subs s WHERE s.aid=a.id AND s.score IS NULL) AS unmarked"
            " FROM assignments a WHERE owner_id=? ORDER BY id DESC", (u["id"],))]
        for a in asgs:
            a["passed"] = due_passed(a)
        groups = {}
        for a in asgs:
            groups.setdefault((a["code"], a["session"], a["semester"], a["level"], a["programme"]), []).append(a)
        return render_template("class_hub.html", mats=mats, asgs=asgs, groups=groups, my=A.live_my_courses(),
                               levels=A.LEVELS, ses_now=A.setting("session") or "", live_on=A.feature_on("live"),
                               today=datetime.now().strftime("%Y-%m-%d"))

    @app.route("/class/guide")
    @A.login_required
    def mat_guide():
        """v4.6: ❓ how to make tests, CBT and theory questions (with answers) from your notes."""
        return render_template("mat_guide.html", live_on=A.feature_on("live"),
                               has_pdf=os.path.exists(os.path.join(app.static_folder, "guides", "Questions_from_notes_guide.pdf")))

    def course_ok(c):
        if not c["code"] or c["level"] not in A.LEVELS or not c["session"]:
            flash("Choose the course (or type its code, level and session).", "error")
            return False
        return True

    # ------------------------------------------------------------------ materials ---
    @app.route("/class/mat/add", methods=["POST"])
    @A.login_required
    def mat_add():
        c = A.live_course_from_form(request.form)
        if not course_ok(c):
            return redirect(url_for("class_hub") + "#mat")
        files = [f for f in request.files.getlist("file") if f and f.filename]
        if not files:
            flash("Choose a file to upload.", "error")
            return redirect(url_for("class_hub") + "#mat")
        title = " ".join((request.form.get("title") or "").split())[:150]
        done = []
        for f in files:
            got = save_upload(f, "materials", MAT_EXT, MAT_MAX)
            if isinstance(got, str):
                flash(f"{f.filename}: {got}", "error")
                continue
            fname, stored, size = got
            t = title if len(files) == 1 and title else (title + " · " if title else "") + os.path.splitext(fname)[0]
            db().execute("INSERT INTO materials(owner_id, session, semester, code, ctitle, level, programme, title, fname,"
                         " stored, size, at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                         (me()["id"], c["session"], c["semester"], c["code"], c["title"], c["level"], c["programme"],
                          t[:150], fname, stored, size, now()))
            done.append(t)
        back = request.form.get("back") == "live"
        if done:
            A.notify_students([r["matric"] for r in A.course_roster(c["session"], c["semester"], c["code"], c["level"], c["programme"])],
                              f"New material for {c['code']}: {', '.join(done)[:150]}", url_for("stu_class"), "📚")
            A.log("material upload", None, f"{c['code']} {c['level']}: {len(done)} file(s)")
            flash(f"{len(done)} file(s) uploaded for {c['code']} {c['level']}. The students of the class can download "
                  "them now.", "ok")
        db().commit()
        return redirect(url_for("live_hub") + "#mat" if back else url_for("class_hub") + "#mat")

    @app.route("/class/mat/<int:mid>/file")
    @A.login_required
    def mat_file(mid):
        m = mine("materials", mid)
        return send_file(path_of(m["stored"]), as_attachment=True, download_name=m["fname"])

    @app.route("/class/mat/<int:mid>/delete", methods=["POST"])
    @A.login_required
    def mat_delete(mid):
        m = mine("materials", mid)
        db().execute("DELETE FROM materials WHERE id=?", (mid,))
        remove(m["stored"])
        A.log("material delete", None, f"{m['code']} {m['title']}")
        db().commit()
        flash("Deleted.", "ok")
        return redirect(url_for("live_hub") + "#mat" if request.form.get("back") == "live" else url_for("class_hub") + "#mat")

    # ---------------------------------------------- v3.9: where the class stopped + test from pages ---
    import json as _json

    import qgen

    def page_list(m):
        """[(label, text)] of the material (read once, labels kept)."""
        p = path_of(m["stored"])
        if not qgen.can_read(m["fname"]):
            return []
        try:
            pages = qgen.read_pages(p)
        except Exception as exc:                                  # noqa: BLE001
            print("read material:", exc)
            return []
        if sum(len(t.split()) for _lb, t in pages) < 40:           # pictures only (a scanned copy): nothing to read
            pages = []
        if m["pages"] is None:
            db().execute("UPDATE materials SET pages=? WHERE id=?", (_json.dumps([lb for lb, _t in pages]), m["id"]))
            db().commit()
        return pages

    def labels_of(m):
        if m["pages"] is not None:
            try:
                return _json.loads(m["pages"])
            except ValueError:
                pass
        return [lb for lb, _t in page_list(m)]

    def last_stop(mid):
        r = db().execute("SELECT * FROM mat_progress WHERE mid=? ORDER BY id DESC LIMIT 1", (mid,)).fetchone()
        return dict(r) if r else None

    A.mat_last_stop = last_stop
    app.add_template_global(last_stop, "mat_last_stop")

    def my_mats():
        u = me()
        rows = [dict(r) for r in db().execute("SELECT * FROM materials WHERE owner_id=? ORDER BY id DESC", (u["id"],))]
        for r in rows:
            r["stop"] = last_stop(r["id"])
            r["readable"] = qgen.can_read(r["fname"]) and r["pages"] != "[]"
        return rows

    A.my_mats = my_mats

    @app.route("/class/mat/<int:mid>", methods=["GET", "POST"])
    @A.login_required
    def mat_view(mid):
        m = mine("materials", mid)
        if request.method == "POST":                              # 📌 where we stopped
            f = request.form
            upto = " ".join((f.get("upto") or "").split())[:80]
            if not upto:
                flash("Choose where the class stopped.", "error")
            else:
                db().execute("INSERT INTO mat_progress(mid, owner_id, upto, topic, note, at) VALUES(?,?,?,?,?,?)",
                             (mid, me()["id"], upto, " ".join((f.get("topic") or "").split())[:150],
                              " ".join((f.get("note") or "").split())[:300], now()))
                A.log("class stopped at", None, f"{m['code']} {m['title']}: {upto}")
                db().commit()
                flash(f"Saved: the class stopped at {upto}. Next time Live class shows where to continue.", "ok")
            return redirect(url_for("mat_view", mid=mid))
        hist = [dict(r) for r in db().execute("SELECT * FROM mat_progress WHERE mid=? ORDER BY id DESC", (mid,))]
        labels = labels_of(m) if qgen.can_read(m["fname"]) else []
        stop = hist[0] if hist else None
        start = 0
        if stop and stop["upto"] in labels:
            start = labels.index(stop["upto"])
        return render_template("mat_view.html", mat=m, hist=hist, labels=labels, stop=stop, start=start,
                               readable=qgen.can_read(m["fname"]), live_on=A.feature_on("live"))

    # ================================================== v4.1: 📖 Teach, CBT / theory from the material ===
    def cls_units(owner_id, code, session, semester, level):
        """The class text the exam papers use (e.g. 'HND 2 Civil') and the course units, from the allocation."""
        from allocation import class_to_level
        nc = (code or "").upper().replace(" ", "")
        try:
            rows = db().execute(
                "SELECT a.cls, a.cu FROM allocations a LEFT JOIN staff st ON st.id=a.staff_id WHERE a.session=?"
                " AND a.semester=? AND REPLACE(UPPER(a.code),' ','')=? ORDER BY (st.user_id=?) DESC",
                (session, semester, nc, owner_id)).fetchall()
        except Exception:                                         # noqa: BLE001
            rows = []
        for r in rows:
            if class_to_level(r["cls"]) == level:
                return r["cls"], int(r["cu"] or 2)
        m = re.match(r"(HND|ND)\s*(I{1,2}|\d)", level or "", re.I)
        num = {"I": "1", "II": "2"}.get(m.group(2).upper(), m.group(2)) if m else "1"
        return f"{m.group(1).upper() if m else 'ND'} {num} Civil", 2

    def cbt_put(owner_id, session, semester, code, title, level, cls, qs, mode):
        """Add (or replace) objective questions in the course's CBT paper. -> {ok, pid, msg}"""
        if not cls:
            cls, units = cls_units(owner_id, code, session, semester, level)
        else:
            units = 2
        from allocation import norm_code
        code = norm_code(code)
        p = db().execute("SELECT * FROM cbt_papers WHERE session=? AND semester=? AND code=? AND cls=?"
                         " AND copy_of IS NULL", (session, semester, code, cls)).fetchone()
        if p and p["status"] in ("SUBMITTED", "APPROVED"):
            return {"ok": False, "pid": p["id"], "msg": f"The CBT questions of {code} are already "
                    f"{'submitted' if p['status'] == 'SUBMITTED' else 'approved'} — nothing was changed."}
        if not p:
            pid = db().execute("INSERT INTO cbt_papers(owner_id, session, semester, code, title, cls, units, created_at,"
                               " updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                               (owner_id, session, semester, code, title or "", cls, units, now(), now())).lastrowid
            old = []
        else:
            pid = p["id"]
            old = _json.loads(p["questions"] or "[]") if mode == "add" else []
        new = old + [{"q": q["q"], "opts": q["opts"][:4], "ans": q["ans"], "fig": ""} for q in qs]
        db().execute("UPDATE cbt_papers SET questions=?, status=CASE WHEN status='RETURNED' THEN 'DRAFT' ELSE status END,"
                     " updated_at=? WHERE id=?", (_json.dumps(new), now(), pid))
        A.log("CBT questions from material" if mode else "CBT questions added", None, f"{code} {cls}: +{len(qs)}")
        db().commit()
        return {"ok": True, "pid": pid, "msg": f"{len(qs)} objective question(s) {'added to' if old else 'put in'} the "
                f"CBT exam questions of {code} — now {len(new)} in all. Check them, then submit as usual."}

    A.cbt_put = cbt_put
    A.cls_units = cls_units

    _spec_cache = {}

    def course_objectives(code):
        """The General Objectives (1.0, 2.0 …) of the course, read from the NBTE curriculum uploaded in Curriculum."""
        nc = " ".join((code or "").upper().split())
        try:
            docs = db().execute("SELECT * FROM cur_docs ORDER BY id DESC").fetchall()
        except Exception:                                         # noqa: BLE001
            return []
        for d in docs:
            try:
                sp = _json.loads(d["specs"] or "{}")
            except ValueError:
                continue
            key = next((k for k in sp if k.upper().replace(" ", "") == nc.replace(" ", "")), None)
            if not key:
                continue
            pages = sorted(set(sp[key].get("Theoretical") or []) | set(sp[key].get("Practical") or []))
            ck = (d["id"], key)
            if ck not in _spec_cache:
                text = ""
                try:
                    import pdfplumber
                    with pdfplumber.open(d["path"]) as pdf:
                        for n in pages:                     # the page numbers of Curriculum count from 1
                            if 1 <= n <= len(pdf.pages):
                                text += (pdf.pages[n - 1].extract_text() or "") + "\n"
                except Exception:                                 # noqa: BLE001
                    text = ""
                _spec_cache[ck] = qgen.objectives(text)
            if _spec_cache[ck]:
                return _spec_cache[ck]
        return []

    _plan_cache = {}

    def course_plan(code):
        """3.0 Nov: the week-by-week topics of the course in the NBTE curriculum uploaded in Curriculum."""
        nc = " ".join((code or "").upper().split())
        try:
            docs = db().execute("SELECT * FROM cur_docs ORDER BY id DESC").fetchall()
        except Exception:                                         # noqa: BLE001
            return []
        for d in docs:
            try:
                sp = _json.loads(d["specs"] or "{}")
            except ValueError:
                continue
            key = next((k for k in sp if k.upper().replace(" ", "") == nc.replace(" ", "")), None)
            if not key:
                continue
            ck = (d["id"], key)
            if ck not in _plan_cache:
                _plan_cache[ck] = qgen.course_plan(d["path"], [n - 1 for n in sp[key].get("Theoretical") or []],
                                                   [n - 1 for n in sp[key].get("Practical") or []])
            if _plan_cache[ck]:
                return _plan_cache[ck]
        objs = course_objectives(code)                           # no tables found: the objectives alone
        return [{"kind": "Theory", "go": f"{n}.0", "go_title": t, "week": "", "w": i + 1, "outcomes": [t], "head": "",
                 "activities": "", "resources": ""} for i, (n, t) in enumerate(objs)]

    A.course_plan = course_plan

    def exam_rules(units):
        import examcore as E
        r = E.rules(A.setting("exam_rules"))
        u = r.get(str(units)) or r.get("2")
        printed, answer = int(u["printed"]), int(u["answer"])
        return printed, answer, int(round(float(r.get("total") or 60) / max(answer, 1))), u.get("time") or ""

    A.course_objectives, A.exam_rules = course_objectives, exam_rules
    A.mat_pages = lambda m: page_list(m) if qgen.can_read(m["fname"]) else []

    @app.route("/class/mat/<int:mid>/exam", methods=["GET", "POST"])
    @A.login_required
    def mat_exam(mid):
        """🖥 CBT or 📝 theory exam questions from pages of the material, spread over the course's areas."""
        m = mine("materials", mid)
        f = request.values
        kind = "theory" if f.get("kind") == "theory" else "cbt"
        pages = page_list(m)
        if not pages:
            flash("No text could be read from this file. Upload the typed copy (PDF, PowerPoint or Word).", "error")
            return redirect(url_for("mat_view", mid=mid))
        try:
            a, b = int(f.get("from") or 0), int(f.get("to") if f.get("to") is not None else len(pages) - 1)
        except ValueError:
            a, b = 0, len(pages) - 1
        a, b = max(0, min(a, b)), min(len(pages) - 1, max(a, b))
        sub = pages[a:b + 1]
        objs = course_objectives(m["code"]) if f.get("by", "cur") == "cur" else []
        areas = qgen.split_areas(sub, objs or None)
        for ar in areas:
            ar["pages"] = [sub[i][0] for i in ar["idx"]]
        picked = {int(x) for x in f.getlist("area") if x.isdigit()} if request.method == "POST" or f.get("area") \
            else {i for i, ar in enumerate(areas) if ar["idx"]}
        use = [ar for i, ar in enumerate(areas) if i in picked and ar["idx"]]
        cls, units = cls_units(m["owner_id"], m["code"], m["session"], m["semester"], m["level"])
        try:
            units = int(f.get("units") or units)
        except ValueError:
            pass
        printed, answer, each, time_allowed = exam_rules(units)
        try:
            total = max(5, min(400, int(f.get("n") or 120)))
        except ValueError:
            total = 120
        from allocation import norm_code
        table = "cbt_papers" if kind == "cbt" else "exam_papers"
        existing = db().execute(f"SELECT * FROM {table} WHERE session=? AND semester=? AND code=? AND cls=?"
                                " AND copy_of IS NULL", (m["session"], m["semester"], norm_code(m["code"]), cls)).fetchone()
        plan = qgen.share(total, [ar["words"] for ar in use]) if kind == "cbt" else []
        for ar, n_ in zip(use, plan):
            ar["plan"] = n_
        if kind == "theory":                                      # which areas the printed questions come from
            per = qgen.share(max(printed - 1, 0), [1 if ar["idx"] else 0 for ar in use])
            for ar, n_ in zip(use, per):
                ar["plan"] = n_
        if request.method == "POST" and f.get("go"):
            if not use:
                flash("Tick at least one area that has pages.", "error")
                return redirect(request.full_path)
            span = sub[0][0] if len(sub) == 1 else f"{sub[0][0]} – {sub[-1][0]}"
            ai = f.get("go") == "ai"                          # 3.0 Nov: ✨ written by the online AI instead
            info = {"code": m["code"], "title": m["ctitle"] or "", "level": m["level"] or cls,
                    "areas": [ar["name"] for ar in use]}
            text = "\n\n".join(f"[{sub[i][0]}]\n{sub[i][1]}" for ar in use for i in ar["idx"])
            if ai:
                try:
                    A.ai_check_allowed()
                except A.AIError as exc:
                    flash(str(exc), "error")
                    return redirect(request.full_path)
            if kind == "cbt" and ai:
                try:
                    qs = A.ai_cbt(text, total, info, f.get("extra") or "")
                except A.AIError as exc:
                    flash(f"✨ The AI could not make the questions: {exc}", "error")
                    return redirect(request.full_path)
                res = cbt_put(m["owner_id"], m["session"], m["semester"], m["code"], m["ctitle"], m["level"], cls, qs,
                              "replace" if f.get("mode") == "replace" else "add")
                flash("✨ " + res["msg"] + f" (written by the AI from {span}; check every question and answer)",
                      "ok" if res["ok"] else "error")
                return redirect(url_for("cbt_edit", pid=res["pid"]) if res["ok"] else url_for("mat_view", mid=mid))
            if kind == "cbt":
                qs, got = qgen.gen_cbt(sub, use, total)
                if not qs:
                    flash("No question could be made from those pages.", "error")
                    return redirect(url_for("mat_view", mid=mid))
                res = cbt_put(m["owner_id"], m["session"], m["semester"], m["code"], m["ctitle"], m["level"], cls, qs,
                              "replace" if f.get("mode") == "replace" else "add")
                flash(res["msg"] + (f" (from {span}; you asked for {total} — those pages gave {len(qs)}. Choose more "
                                    "pages for more.)" if len(qs) < total else f" (from {span})"),
                      "ok" if res["ok"] else "error")
                return redirect(url_for("cbt_edit", pid=res["pid"]) if res["ok"] else url_for("mat_view", mid=mid))
            style = "detailed" if f.get("style") == "detailed" else "simple"
            try:
                n_a, n_b = int(f.get("n_a") or 3), int(f.get("n_b") or 0)
            except ValueError:
                n_a, n_b = 3, 0
            if ai:
                try:
                    body, ans, made = A.ai_theory(text, printed, each, info, f.get("extra") or "", style=style,
                                                  n_a=n_a, n_b=n_b, calc=f.get("calc") == "1")
                except A.AIError as exc:
                    flash(f"✨ The AI could not make the questions: {exc}", "error")
                    return redirect(request.full_path)
                simple_left, short, calcs = [], [], []
            else:
                body, ans, used, made, simple_left = qgen.gen_theory(sub, use, printed, each, style=style, n_a=n_a,
                                                                     n_b=n_b, calc=f.get("calc") == "1")
                short = getattr(qgen.gen_theory, "short", [])
                calcs = getattr(qgen.gen_theory, "calcs", [])
            if not made:
                flash("No theory question could be made from those pages.", "error")
                return redirect(url_for("mat_view", mid=mid))
            if existing and existing["status"] in ("SUBMITTED", "APPROVED"):
                flash(f"The theory questions of {m['code']} are already submitted — nothing was changed.", "error")
                return redirect(url_for("mat_view", mid=mid))
            if existing and (existing["body"] or "").strip() and f.get("mode") != "replace":
                flash("This course already has theory questions. Tick “Replace them” to put the new ones.", "error")
                return redirect(request.full_path)
            if existing:
                pid = existing["id"]
                db().execute("UPDATE exam_papers SET body=?, answers=?, units=?, status=CASE WHEN status='RETURNED'"
                             " THEN 'DRAFT' ELSE status END, updated_at=? WHERE id=?",
                             (body, _json.dumps(ans), units, now(), pid))
            else:
                pid = db().execute("INSERT INTO exam_papers(owner_id, session, semester, code, title, cls, units, body,"
                                   " answers, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                                   (m["owner_id"], m["session"], m["semester"], norm_code(m["code"]), m["ctitle"] or "",
                                    cls, units, body, _json.dumps(ans), now(), now())).lastrowid
            A.log("theory questions from material", None, f"{m['code']} {cls}: {made} questions from {span}")
            db().commit()
            if ai:
                flash(f"✨ {made} theory question(s) and the full marking guide written by the AI from {span}."
                      + (f" The rules ask for {printed}; add the rest yourself." if made < printed else "")
                      + " Check every question, mark and answer, then submit as usual.", "ok" if made >= printed else "warn")
                return redirect(url_for("exam_edit", pid=pid))
            flash(f"📝 {made} theory question(s) made from {span}, with the marking guide filled from the notes."
                  + (f" Question {', '.join(map(str, calcs))} got a calculation part from the worked examples, with its"
                     " full solution in the marking guide." if calcs else "")
                  + (f" The rules ask for {printed}: choose more pages or add the rest yourself." if made < printed else "")
                  + (f" Question {', '.join(map(str, simple_left))} stayed simple ((a) and (b)) — that part of the notes"
                     " has too few terms to define; add (i) (ii) (iii) yourself if you want." if simple_left else "")
                  + ("".join((f" Question {qn_} has no {p_} — the notes ran out; add it yourself." if not got_ else
                              f" Question {qn_} {p_} has {got_} of the {want_} roman parts you asked (not enough in"
                              " the notes).") for qn_, p_, want_, got_ in short[:5]) if short else "")
                  + " Check the questions and the guide, then submit as usual.",
                  "ok" if made >= printed else "warn")
            return redirect(url_for("exam_edit", pid=pid))
        return render_template("mat_exam.html", mat=m, kind=kind, areas=areas, picked=picked, total=total, a=a, b=b,
            labels=[lb for lb, _t in pages],
            objs=objs, by=f.get("by", "cur"), cls=cls, units=units, printed=printed, answer=answer, each=each,
            time_allowed=time_allowed, existing=existing, style=f.get("style") or "simple",
            n_a=f.get("n_a") or "3", n_b=f.get("n_b") or "0", nq=len(_json.loads(existing["questions"] or "[]"))
            if existing is not None and kind == "cbt" else 0)

    # --------------------------------------------------------------------------------- 📖 Teach ---
    def is_pdf(m):
        return m["fname"].lower().endswith(".pdf")

    @app.route("/class/mat/<int:mid>/teach")
    @A.login_required
    def mat_teach(mid):
        m = mine("materials", mid)
        pages = page_list(m) if qgen.can_read(m["fname"]) else []
        labels = [lb for lb, _t in pages]
        if not labels and is_pdf(m):
            try:
                import pypdfium2 as pdfium
                labels = [f"Page {i + 1}" for i in range(len(pdfium.PdfDocument(path_of(m["stored"]))))]
            except Exception:                                     # noqa: BLE001
                labels = []
        if not labels:
            flash("This file cannot be shown page by page. Use a PDF, PowerPoint or Word file.", "error")
            return redirect(url_for("mat_view", mid=mid))
        stop = last_stop(mid)
        start = labels.index(stop["upto"]) if stop and stop["upto"] in labels else 0
        texts = [t for _lb, t in pages] if not is_pdf(m) else []
        return render_template("mat_teach.html", mat=m, labels=labels, start=start, pdf=is_pdf(m), texts=texts, stop=stop)

    @app.route("/class/mat/<int:mid>/page/<int:i>.png")
    @A.login_required
    def mat_page(mid, i):
        m = mine("materials", mid)
        cache = os.path.join(folder, "cache")
        os.makedirs(cache, exist_ok=True)
        out = os.path.join(cache, f"{mid}_{i}.png")
        if not os.path.exists(out):
            import pypdfium2 as pdfium
            doc = pdfium.PdfDocument(path_of(m["stored"]))
            if not 0 <= i < len(doc):
                abort(404)
            doc[i].render(scale=1.7).to_pil().save(out)
        return send_file(out, mimetype="image/png", max_age=3600)

    @app.route("/class/mat/<int:mid>/at", methods=["POST"])
    @A.login_required
    def mat_at(mid):
        """Every page turn in 📖 Teach: today's line of the Class record moves to this page (saved by itself)."""
        mine("materials", mid)
        upto = " ".join((request.form.get("upto") or "").split())[:80]
        if not upto:
            return {"ok": False}
        today = datetime.now().strftime("%Y-%m-%d")
        r = db().execute("SELECT id FROM mat_progress WHERE mid=? AND note='📖 saved by Teach' AND substr(at,1,10)=?"
                         " ORDER BY id DESC LIMIT 1", (mid, today)).fetchone()
        if r:
            db().execute("UPDATE mat_progress SET upto=?, at=? WHERE id=?", (upto, now(), r["id"]))
        else:
            db().execute("INSERT INTO mat_progress(mid, owner_id, upto, topic, note, at) VALUES(?,?,?,?,?,?)",
                         (mid, me()["id"], upto, "", "📖 saved by Teach", now()))
        db().commit()
        return {"ok": True, "upto": upto}

    # ------------------------------------------- v4.5: ✍ fill the marking guide from the notes ---
    def course_mats(code, owner_id):
        nc = (code or "").upper().replace(" ", "")
        return [dict(r) for r in db().execute(
            "SELECT * FROM materials WHERE owner_id=? AND REPLACE(UPPER(code),' ','')=? ORDER BY id DESC", (owner_id, nc))]

    app.add_template_global(course_mats, "course_mats")

    @app.route("/class/mat/fill-guide/<int:pid>", methods=["POST"])
    @A.login_required
    def mat_fill_guide(pid):
        """Every empty answer of the theory paper's marking guide is filled from the uploaded notes of the course."""
        import examcore as E
        u = me()
        p = db().execute("SELECT * FROM exam_papers WHERE id=?", (pid,)).fetchone()
        if not p or (p["owner_id"] != u["id"] and u["role"] != "admin"):
            abort(404)
        if p["status"] in ("SUBMITTED", "APPROVED") and u["role"] != "admin":
            flash("The paper is already submitted — the marking guide cannot be changed now.", "error")
            return redirect(url_for("exam_edit", pid=pid))
        mats = course_mats(p["code"], p["owner_id"])
        want = request.form.get("mid") or ""
        if want.isdigit():
            mats = [m_ for m_ in mats if m_["id"] == int(want)]
        text = "\n\n".join(t for m_ in mats for _lb, t in page_list(m_))
        if not text.strip():
            flash("Upload the notes of this course first (Live class → Materials, or Materials & assignments).", "error")
            return redirect(url_for("exam_edit", pid=pid))
        examples = qgen.worked_examples(text)
        qs = E.parse(p["body"] or "")
        try:
            ans = _json.loads(p["answers"] or "{}")
        except ValueError:
            ans = {}
        redo = request.form.get("redo") == "1"
        filled, method, missing = 0, [], []
        for q in qs:
            for part, s in E.leaves(q):
                k = f"{q['n']}|{(part or {}).get('label', '')}|{(s or {}).get('label', '')}"
                if (ans.get(k) or "").strip() and not redo:
                    continue
                ask = " ".join(x for x in ((part or {}).get("text") if s else "", (s or part or q).get("text"),
                                           q.get("text") if not part else "") if x)
                if s and re.search(r"\bdefine\b", (part or {}).get("text", ""), re.I):
                    ask = "Define " + s.get("text", "")
                a_ = qgen.answer_from_notes(ask, text, examples)
                if a_:
                    ans[k] = a_
                    filled += 1
                    if a_.startswith("Same method as"):
                        method.append(E.key_label(k))
                else:
                    missing.append(E.key_label(k))
        db().execute("UPDATE exam_papers SET answers=?, updated_at=? WHERE id=?", (_json.dumps(ans), now(), pid))
        A.log("marking guide from notes", None, f"{p['code']}: {filled} filled, {len(missing)} not in the notes")
        db().commit()
        msg = f"✍ {filled} answer(s) of the marking guide filled from the notes."
        if method:
            msg += (f" {', '.join(method[:6])}: the notes have a worked example with other numbers — its method is written;"
                    " put this question's values.")
        if missing:
            msg += f" Not found in the notes: {', '.join(missing[:8])}{' …' if len(missing) > 8 else ''} — type those yourself."
        flash(msg, "ok" if filled else "warn")
        return redirect(url_for("exam_edit", pid=pid))

    @app.route("/class/mat/<int:mid>/stop/<int:pid>/delete", methods=["POST"])
    @A.login_required
    def mat_stop_delete(mid, pid):
        mine("materials", mid)
        db().execute("DELETE FROM mat_progress WHERE id=? AND mid=?", (pid, mid))
        db().commit()
        return redirect(url_for("mat_view", mid=mid))

    @app.route("/class/mat/<int:mid>/test", methods=["POST"])
    @A.login_required
    def mat_test(mid):
        """✍ Make a live test from pages a..b of the material — offline, objective + fill in the gap."""
        m = mine("materials", mid)
        if not A.feature_on("live"):
            flash("Live class is turned off.", "warn")
            return redirect(url_for("mat_view", mid=mid))
        f = request.form
        pages = page_list(m)
        if not pages:
            flash("No text could be read from this file (a scanned copy is pictures only). Upload the typed copy."
                  if qgen.can_read(m["fname"]) else
                  "This file cannot be read for questions. Use a PDF, PowerPoint (.pptx) or Word (.docx) file.", "error")
            return redirect(url_for("mat_view", mid=mid))
        try:
            a, b = int(f.get("from") or 0), int(f.get("to") or 0)
        except ValueError:
            a = b = 0
        a, b = max(0, min(a, b)), min(len(pages) - 1, max(a, b))

        def num(k, d, lo, hi):
            try:
                return max(lo, min(hi, int(f.get(k) or d)))
            except ValueError:
                return d
        n_obj, n_gap = num("n_obj", 10, 0, 60), num("n_gap", 10, 0, 60)
        if n_obj + n_gap == 0:
            flash("Ask for at least one question.", "error")
            return redirect(url_for("mat_view", mid=mid))
        text = "\n\n".join(t for _lb, t in pages[a:b + 1])
        if len(text.split()) < 40:
            flash("Those pages have almost no text the app can read (a scanned page is a picture). Choose other pages "
                  "or upload the typed copy.", "error")
            return redirect(url_for("mat_view", mid=mid))
        qs, info = qgen.generate(text, n_obj, n_gap)
        if not qs:
            flash("No question could be made from those pages — choose more pages.", "error")
            return redirect(url_for("mat_view", mid=mid))
        span = pages[a][0] if a == b else f"{pages[a][0]} – {pages[b][0]}"
        name = " ".join((f.get("name") or "").split())[:80] or f"Test — {span}"
        t = now()
        cur = db().execute(
            "INSERT INTO live_tests(owner_id, session, semester, code, title, level, programme, name, minutes, out_of,"
            " questions, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (me()["id"], m["session"], m["semester"], m["code"], m["ctitle"], m["level"], m["programme"], name,
             num("minutes", 20, 1, 240), float(len(qs)), _json.dumps(qs), t, t))
        db().execute("UPDATE live_tests SET who='list' WHERE id=?", (cur.lastrowid,))     # v4.6: the course's list only
        A.log("test from material", None, f"{m['code']} {m['title']} {span}: {len(qs)} questions")
        db().commit()
        flash(f"✍ {len(qs)} questions made from {span} ({info['objective']} objective, {info['gap']} fill in the gap)."
              " Check each one — change, delete or add — then press Start." + (
                  " Those pages did not give as many as you asked; choose more pages for more." if info["short"] else ""),
              "ok")
        return redirect(url_for("live_test_edit", tid=cur.lastrowid))

    # ------------------------------------------------------------------ assignments ---
    @app.route("/class/asg/new", methods=["POST"])
    @A.login_required
    def asg_new():
        f = request.form
        c = A.live_course_from_form(f)
        if not course_ok(c):
            return redirect(url_for("class_hub") + "#asg")
        title = " ".join((f.get("title") or "").split())[:150]
        due = (f.get("due_on") or "") + "T" + (f.get("due_time") or "23:59")
        try:
            datetime.strptime(due, "%Y-%m-%dT%H:%M")
        except ValueError:
            flash("Give the assignment a title and a due date.", "error")
            return redirect(url_for("class_hub") + "#asg")
        if not title:
            flash("Give the assignment a title and a due date.", "error")
            return redirect(url_for("class_hub") + "#asg")
        try:
            out_of = max(1.0, min(100.0, float(f.get("out_of") or 10)))
        except ValueError:
            out_of = 10.0
        fname = stored = ""
        att = request.files.get("file")
        if att and att.filename:
            got = save_upload(att, "assignments", MAT_EXT, MAT_MAX)
            if isinstance(got, str):
                flash(got, "error")
                return redirect(url_for("class_hub") + "#asg")
            fname, stored, _size = got
        cur = db().execute(
            "INSERT INTO assignments(owner_id, session, semester, code, ctitle, level, programme, title, details, due_at,"
            " out_of, allow_late, fname, stored, created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (me()["id"], c["session"], c["semester"], c["code"], c["title"], c["level"], c["programme"], title,
             (f.get("details") or "").strip()[:5000], due, out_of, 1 if f.get("allow_late") else 0, fname, stored,
             now()))
        A.notify_students([r["matric"] for r in A.course_roster(c["session"], c["semester"], c["code"], c["level"], c["programme"])],
                          f"New assignment for {c['code']}: “{title}” — submit by {nice_due(due)}.", url_for("stu_class"),
                          "📝")
        A.log("assignment set", None, f"{c['code']} {c['level']}: {title}")
        db().commit()
        flash("Assignment set. The students of the class can see it and upload their work.", "ok")
        return redirect(url_for("asg_view", aid=cur.lastrowid))

    @app.route("/class/asg/<int:aid>", methods=["GET", "POST"])
    @A.login_required
    def asg_view(aid):
        a = mine("assignments", aid)
        if request.method == "POST":
            f = request.form
            act = f.get("act")
            if act == "marks":
                n = 0
                for s in db().execute("SELECT * FROM asg_subs WHERE aid=?", (aid,)).fetchall():
                    raw = (f.get("score_" + s["matric"]) or "").strip()
                    rem = " ".join((f.get("remark_" + s["matric"]) or "").split())[:300]
                    try:
                        sc = None if raw == "" else max(0.0, min(float(a["out_of"]), float(raw)))
                    except ValueError:
                        continue
                    if sc != s["score"] or rem != s["remark"]:
                        db().execute("UPDATE asg_subs SET score=?, remark=?, marked_at=? WHERE aid=? AND matric=?",
                                     (sc, rem, now() if sc is not None else None, aid, s["matric"]))
                        if sc is not None:
                            A.notify_students([s["matric"]], f"Your {a['code']} assignment “{a['title']}” is marked:"
                                                             f" {sc:g}/{a['out_of']:g}.", url_for("stu_class"), "📝")
                        n += 1
                flash(f"Marks saved ({n} changed). Each student sees his mark and remark.", "ok")
            elif act in ("close", "open"):
                db().execute("UPDATE assignments SET closed=? WHERE id=?", (1 if act == "close" else 0, aid))
                flash("Closed — no more uploads." if act == "close" else "Opened again.", "ok")
            elif act == "edit":
                due = (f.get("due_on") or "") + "T" + (f.get("due_time") or "23:59")
                try:
                    datetime.strptime(due, "%Y-%m-%dT%H:%M")
                    db().execute("UPDATE assignments SET due_at=?, allow_late=? WHERE id=?",
                                 (due, 1 if f.get("allow_late") else 0, aid))
                    flash("Due date changed.", "ok")
                except ValueError:
                    flash("Choose a date.", "error")
            elif act == "delete":
                for s in db().execute("SELECT stored FROM asg_subs WHERE aid=?", (aid,)).fetchall():
                    remove(s["stored"])
                remove(a["stored"])
                db().execute("DELETE FROM asg_subs WHERE aid=?", (aid,))
                db().execute("DELETE FROM assignments WHERE id=?", (aid,))
                A.log("assignment delete", None, f"{a['code']} {a['title']}")
                db().commit()
                flash("Assignment and all its submissions deleted.", "ok")
                return redirect(url_for("class_hub") + "#asg")
            A.log("assignment " + (act or ""), None, f"{a['code']} {a['title']}")
            db().commit()
            return redirect(url_for("asg_view", aid=aid))
        subs = {s["matric"].upper(): dict(s) for s in db().execute("SELECT * FROM asg_subs WHERE aid=?", (aid,))}
        rows = []
        for r in roster_of(a):
            rows.append({"matric": r["matric"], "name": r["name"], "sub": subs.pop(r["matric"].upper(), None)})
        for m, s in subs.items():                                    # submitted but not on the class list
            rows.append({"matric": m, "name": s["name"], "sub": s})
        return render_template("asg_view.html", a=a, rows=rows, passed=due_passed(a),
                               n=sum(1 for r in rows if r["sub"]))

    @app.route("/class/asg/<int:aid>/file")
    @A.login_required
    def asg_attachment(aid):
        a = mine("assignments", aid)
        return send_file(path_of(a["stored"]), as_attachment=True, download_name=a["fname"])

    @app.route("/class/asg/<int:aid>/sub/<matric>")
    @A.login_required
    def asg_sub_file(aid, matric):
        mine("assignments", aid)
        s = db().execute("SELECT * FROM asg_subs WHERE aid=? AND matric=?", (aid, matric.upper())).fetchone()
        if not s:
            abort(404)
        return send_file(path_of(s["stored"]), as_attachment=request.args.get("view") != "1",
                         download_name=f"{s['matric']}_{s['fname']}")

    @app.route("/class/asg/<int:aid>/all.zip")
    @A.login_required
    def asg_zip(aid):
        a = mine("assignments", aid)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for s in db().execute("SELECT * FROM asg_subs WHERE aid=? ORDER BY matric", (aid,)):
                p = os.path.join(folder, s["stored"])
                if os.path.exists(p):
                    z.write(p, f"{s['matric']}_{safe(s['name']).replace(' ', '_')}_{s['fname']}")
        buf.seek(0)
        name = re.sub(r"[^A-Za-z0-9]+", "_", f"{a['code']}_{a['title']}").strip("_")
        return send_file(buf, as_attachment=True, download_name=f"{name}_submissions.zip", mimetype="application/zip")

    # ---------------------------------------------------- assignments average -> CA ---
    def course_asgs(c):
        u = me()
        q = ("SELECT * FROM assignments WHERE REPLACE(UPPER(code),' ','')=? AND session=? AND semester=? AND level=?"
             " AND COALESCE(programme,'')=COALESCE(?,'')")
        args = [c["code"].upper().replace(" ", ""), c["session"], c["semester"], c["level"], c["programme"]]
        if u["role"] != "admin":
            q += " AND owner_id=?"
            args.append(u["id"])
        return [dict(r) for r in db().execute(q + " ORDER BY due_at, id", args)]

    def summary(c, picked, out_of):
        asgs = course_asgs(c)
        use = [a for a in asgs if not picked or a["id"] in picked]
        people = {r["matric"].upper(): r["name"] for r in A.course_roster(c["session"], c["semester"], c["code"], c["level"],
                                                                         c.get("programme") or "")}
        marks = {}
        for a in use:
            for s in db().execute("SELECT matric, name, score FROM asg_subs WHERE aid=?", (a["id"],)):
                m = s["matric"].upper()
                people.setdefault(m, s["name"])
                if s["score"] is not None:
                    marks[(a["id"], m)] = s["score"] / float(a["out_of"] or 10) * out_of
        rows = []
        for m in sorted(people):
            each = [None if (a["id"], m) not in marks else round(marks[(a["id"], m)], 1) for a in use]
            avg = round(sum(v or 0 for v in each) / len(use), 1) if use else 0
            rows.append({"matric": m, "name": people[m], "each": each, "avg": avg})
        unmarked = db().execute(
            f"SELECT COUNT(*) FROM asg_subs WHERE score IS NULL AND aid IN ({','.join(str(a['id']) for a in use) or '0'})"
        ).fetchone()[0]
        return asgs, use, rows, unmarked

    def course_args():
        v = request.values
        return {k: v.get(k) or "" for k in ("code", "session", "semester", "level", "programme")}

    @app.route("/class/asg/summary", methods=["GET", "POST"])
    @A.login_required
    def asg_summary():
        c = course_args()
        picked = {int(x) for x in request.values.getlist("a") if x.isdigit()}
        if request.method == "POST":
            sh = db().execute("SELECT * FROM sheets WHERE id=? AND owner_id=? AND status IN ('DRAFT','RETURNED')",
                              (request.form.get("sheet_id"), me()["id"])).fetchone()
            if not sh:
                flash("Choose one of your result sheets that is not sent yet.", "error")
                return redirect(url_for("asg_summary", **c))
            _a, use, rows, _u = summary(c, picked, float(sh["max_ca"] or 10))
            if not use:
                flash("Tick at least one assignment.", "error")
                return redirect(url_for("asg_summary", **c))
            avg = {r["matric"]: r for r in rows}
            src = [A.row_source(r) for r in A.sheet_scores(sh["id"])]
            have, formula = set(), False
            for r in src:
                m = str(r["matric"]).strip().upper()
                formula = formula or r["mode"] != "direct"
                if m in avg:
                    have.add(m)
                    if r["mode"] == "direct":
                        r["ca"] = avg[m]["avg"]
                    else:
                        r["ca_ov"] = avg[m]["avg"]
            for m, r in avg.items():
                if m not in have:
                    src.append({"matric": m, "name": r["name"], "mode": "direct", "ca": r["avg"]})
            A.save_rows(sh, src)
            A.log("assignment average to CA", sh["id"], f"{len(use)} assignment(s)")
            db().commit()
            flash(f"The average of {len(use)} assignment(s) put in the CA column (out of {float(sh['max_ca'] or 10):g})."
                  " You can still change any of them before you send it.", "ok")
            return redirect(url_for("sheet_view", sheet_id=sh["id"], tab="results"))
        try:
            out_of = max(1.0, float(request.args.get("out_of") or 10))
        except ValueError:
            out_of = 10.0
        asgs, use, rows, unmarked = summary(c, picked, out_of)
        fmt = request.args.get("fmt")
        head = f"{c['code']} · {c['level']}{' · ' + c['programme'] if c['programme'] else ''} · {c['semester']} {c['session']}"
        if fmt == "xlsx":
            from openpyxl import Workbook
            wb = Workbook()
            ws = wb.active
            ws.title = "Assignments"
            ws.append([f"ASSIGNMENTS — {head}"])
            ws.append(["S/N", "Matric No", "Name"] + [f"{a['title']} (/{out_of:g})" for a in use] + [f"Average (/{out_of:g})"])
            for i, r in enumerate(rows, 1):
                ws.append([i, r["matric"], r["name"]] + [v or 0 for v in r["each"]] + [r["avg"]])
            buf = io.BytesIO()
            wb.save(buf)
            buf.seek(0)
            return send_file(buf, as_attachment=True, download_name=f"{c['code'].replace(' ', '')}_assignments.xlsx",
                             mimetype=A.MIME["xlsx"])
        sheets = [dict(s) for s in db().execute(
            "SELECT * FROM sheets WHERE owner_id=? AND status IN ('DRAFT','RETURNED') AND REPLACE(UPPER(course_code),' ','')=?"
            " ORDER BY id DESC", (me()["id"], c["code"].upper().replace(" ", "")))]
        return render_template("asg_summary.html", c=c, asgs=asgs, use=use, rows=rows, out_of=out_of, head=head,
                               sheets=sheets, unmarked=unmarked)

    # ------------------------------------------------------------------ students ---
    def my_class_items(m):
        """Materials and assignments of every course whose list the student is on (v4.6: the course's own list —
        the class, its rerunners and the students added to it)."""
        out, cache = {}, {}

        def on_list(r):
            k = (r["session"], r["semester"], r["code"], r["level"], r["programme"])
            if k not in cache:
                cache[k] = m in {x["matric"].upper() for x in A.course_roster(*k)}
            return cache[k]
        mine_keys = set()
        if A.feature_on("materials"):
            for r in db().execute("SELECT * FROM materials ORDER BY id DESC"):
                if on_list(r):
                    mine_keys.add((r["session"], r["level"], r["programme"]))
                    out.setdefault((r["code"], r["ctitle"], r["semester"], r["session"]), {"mats": [], "asgs": []})["mats"].append(dict(r))
        if A.feature_on("assign"):
            for r in db().execute("SELECT * FROM assignments ORDER BY due_at DESC"):
                if on_list(r):
                    mine_keys.add((r["session"], r["level"], r["programme"]))
                    out.setdefault((r["code"], r["ctitle"], r["semester"], r["session"]), {"mats": [], "asgs": []})["asgs"].append(dict(r))
        subs = {s_["aid"] for s_ in db().execute("SELECT aid FROM asg_subs WHERE matric=?", (m,))}
        for a in db().execute(f"SELECT * FROM assignments WHERE id IN ({','.join(map(str, subs)) or '0'})"):
            g = out.setdefault((a["code"], a["ctitle"], a["semester"], a["session"]), {"mats": [], "asgs": []})
            if not any(x["id"] == a["id"] for x in g["asgs"]):
                g["asgs"].append(dict(a))
        return out, mine_keys

    def stu_may(table, i):
        s = A.current_student()
        r = db().execute(f"SELECT * FROM {table} WHERE id=?", (i,)).fetchone()
        if not r or not any(x["matric"].upper() == s["matric"].upper() for x in roster_of(r)) and not (
                table == "assignments" and db().execute("SELECT 1 FROM asg_subs WHERE aid=? AND matric=?",
                                                        (i, s["matric"].upper())).fetchone()):
            abort(404)
        return s, r

    @app.route("/s/class")
    @A.student_required
    def stu_class():
        if not (A.feature_on("materials") or A.feature_on("assign")):
            return redirect(url_for("student_home"))
        s = A.current_student()
        m = s["matric"].upper()
        items, _k = my_class_items(m)
        subs = {r["aid"]: dict(r) for r in db().execute("SELECT * FROM asg_subs WHERE matric=?", (m,))}
        for g in items.values():
            for a in g["asgs"]:
                a["passed"] = due_passed(a)
                a["mine"] = subs.get(a["id"])
                a["can"] = not a["closed"] and (not a["passed"] or a["allow_late"])
        courses = sorted(items.items(), key=lambda kv: (kv[0][3], kv[0][2], kv[0][0]), reverse=True)
        return render_template("stu_class.html", s=s, courses=courses)

    @app.route("/s/class/mat/<int:mid>")
    @A.student_required
    def stu_mat_file(mid):
        _s, r = stu_may("materials", mid)
        db().execute("UPDATE materials SET downloads=downloads+1 WHERE id=?", (mid,))
        db().commit()
        return send_file(path_of(r["stored"]), as_attachment=True, download_name=r["fname"])

    @app.route("/s/class/asg/<int:aid>/file")
    @A.student_required
    def stu_asg_file(aid):
        _s, a = stu_may("assignments", aid)
        return send_file(path_of(a["stored"]), as_attachment=True, download_name=a["fname"])

    @app.route("/s/class/asg/<int:aid>/mine")
    @A.student_required
    def stu_asg_mine(aid):
        s, _a = stu_may("assignments", aid)
        r = db().execute("SELECT * FROM asg_subs WHERE aid=? AND matric=?", (aid, s["matric"].upper())).fetchone()
        if not r:
            abort(404)
        return send_file(path_of(r["stored"]), as_attachment=True, download_name=r["fname"])

    @app.route("/s/class/asg/<int:aid>", methods=["POST"])
    @A.student_required
    def stu_asg_submit(aid):
        s, a = stu_may("assignments", aid)
        m = s["matric"].upper()
        old = db().execute("SELECT * FROM asg_subs WHERE aid=? AND matric=?", (aid, m)).fetchone()
        if a["closed"] or (due_passed(a) and not a["allow_late"]):
            flash("The due date has passed. Uploads are closed.", "error")
            return redirect(url_for("stu_class") + f"#a{aid}")
        if old and old["score"] is not None:
            flash("Your work is already marked; it cannot be changed.", "error")
            return redirect(url_for("stu_class") + f"#a{aid}")
        got = save_upload(request.files.get("file"), "submissions", SUB_EXT, SUB_MAX)
        if isinstance(got, str):
            flash(got, "error")
            return redirect(url_for("stu_class") + f"#a{aid}")
        fname, stored, size = got
        if old:
            remove(old["stored"])
        db().execute("INSERT OR REPLACE INTO asg_subs(aid, matric, name, fname, stored, size, note, at, late)"
                     " VALUES(?,?,?,?,?,?,?,?,?)", (aid, m, s["name"], fname, stored, size,
                                                    " ".join((request.form.get("note") or "").split())[:300], now(),
                                                    1 if due_passed(a) else 0))
        db().commit()
        flash(("Your work is replaced with the new file. " if old else "Submitted. ")
              + "You can replace it until the due date.", "ok")
        return redirect(url_for("stu_class") + f"#a{aid}")
