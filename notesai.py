"""3.0 (Nov): 📘 Lecture notes written with AI, following the NBTE curriculum of the course.

The lecturer chooses one of his allocated courses; the app reads the week-by-week plan of the course from the
curriculum uploaded in Curriculum (week, General Objective, Specific Learning Outcomes) and the AI writes the notes
topic after topic IN THAT ORDER (Week 1, Week 1 again, Week 2 ...), each saved as soon as it is written:
explanation, definitions, formulas (proper maths), worked examples step by step, labelled diagrams, summary,
exercises and their answers. The lecturer reads, edits, rewrites or redraws anything, then publishes: the PDF goes
straight into the course's Materials for the students (📖 Teach and 🧠 Questions from notes work on it), and a Word
file (real equations) can be downloaded. The same on/off switch as all the AI (✨ AI for questions)."""
import json
import os
import re
import threading
import time
from datetime import datetime

import aiq
import depts
import notesdoc as N

SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL, session TEXT, semester TEXT, code TEXT, ctitle TEXT, level TEXT, programme TEXT,
    cls TEXT, title TEXT, opts TEXT NOT NULL DEFAULT '{}', status TEXT NOT NULL DEFAULT 'draft',
    job TEXT NOT NULL DEFAULT '', job_msg TEXT NOT NULL DEFAULT '', material_id INTEGER, published_at TEXT,
    created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS ai_note_parts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    note_id INTEGER NOT NULL, pos INTEGER NOT NULL, kind TEXT, week TEXT, go TEXT, go_title TEXT, head TEXT,
    outcomes TEXT NOT NULL DEFAULT '[]', activities TEXT, title TEXT, body TEXT NOT NULL DEFAULT '',
    figs TEXT NOT NULL DEFAULT '[]', status TEXT NOT NULL DEFAULT 'wait', checked INTEGER NOT NULL DEFAULT 0,
    error TEXT NOT NULL DEFAULT '', updated_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_note_parts ON ai_note_parts(note_id, pos);
"""
JOBS = {}
DIAG_RE = re.compile(r"^\s*\[DIAGRAM:\s*(.+?)\s*\]\s*$", re.M)


def stamp():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def title_of(body, fallback):
    m = re.search(r"^##\s+(.+)$", body or "", re.M)
    return (m.group(1).strip() if m else fallback)[:150]


def write_part(dept, note, part, opts, done_titles, fix=""):
    """The AI writes one topic (and draws its diagrams) -> (body, figs)."""
    info = {"code": note["code"], "title": note["ctitle"] or "", "level": note["level"] or ""}
    topic = {"kind": part["kind"], "week": part["week"], "go": part["go"], "go_title": part["go_title"],
             "head": part["head"], "outcomes": json.loads(part["outcomes"] or "[]"), "activities": part["activities"]}
    n_diag = int(opts.get("diagrams", 1))
    body = aiq.note_topic(info, topic, done_titles, opts.get("detail", "standard"), int(opts.get("examples", 2)),
                          n_diag, int(opts.get("exercises", 5)), fix=fix, before=part["body"] if fix else "")
    old = {f.get("desc"): f for f in json.loads(part["figs"] or "[]")} if fix else {}
    figs = []

    def put(m):
        raw = m.group(1)
        desc, _, cap = raw.partition("|")
        desc, cap = desc.strip(), (cap.strip() or desc.strip())[:160]
        if len(figs) >= max(n_diag, 0):
            return ""
        f = {"desc": desc, "caption": cap, "svg": ""}
        if desc in old and old[desc].get("svg"):
            f["svg"] = old[desc]["svg"]
        else:
            try:
                f["svg"], _p = aiq.make_diagram(desc + ". Caption: " + cap, info)
            except aiq.AIError as exc:
                f["error"] = str(exc)
        figs.append(f)
        return f"[[FIG {len(figs)}]]"
    body = DIAG_RE.sub(put, body)
    return body, figs


def log_ai(dept, owner, code, ok, err=""):
    try:
        c = depts.raw(depts.MAIN)
        u = depts.raw(dept).execute("SELECT username FROM users WHERE id=?", (owner,)).fetchone()
        c.execute("INSERT INTO ai_log(at, dept, username, course, kind, provider, model, ok, made, error)"
                  " VALUES(?,?,?,?,?,?,?,?,?,?)", (datetime.now().strftime("%Y-%m-%d %H:%M"), dept, u[0] if u else "",
                                                   code, "notes", (aiq.order() or [""])[0],
                                                   aiq.model_of((aiq.order() or ["gemini"])[0]), 1 if ok else 0,
                                                   1 if ok else 0, (err or "")[:300]))
        c.commit()
        c.close()
    except Exception:                                          # noqa: BLE001
        pass


def run_job(dept, note_id):
    """Write the topics still waiting, in curriculum order, saving each one (runs in the background)."""
    con = depts.raw(dept)
    try:
        note = con.execute("SELECT * FROM ai_notes WHERE id=?", (note_id,)).fetchone()
        opts = json.loads(note["opts"] or "{}")
        while True:
            if JOBS.get((dept, note_id), {}).get("stop"):
                con.execute("UPDATE ai_notes SET job='stopped', job_msg='Stopped by you. Press Continue to go on.'"
                            " WHERE id=?", (note_id,))
                con.commit()
                break
            part = con.execute("SELECT * FROM ai_note_parts WHERE note_id=? AND status IN ('wait','error')"
                               " ORDER BY pos LIMIT 1", (note_id,)).fetchone()
            if not part:
                con.execute("UPDATE ai_notes SET job='done', job_msg='All topics are written.', updated_at=?"
                            " WHERE id=?", (stamp(), note_id))
                con.commit()
                break
            total = con.execute("SELECT COUNT(*) FROM ai_note_parts WHERE note_id=?", (note_id,)).fetchone()[0]
            con.execute("UPDATE ai_notes SET job='running', job_msg=? WHERE id=?",
                        (f"Writing topic {part['pos']} of {total}"
                         + (f" (Week {part['week']})" if part["week"] else "") + "…", note_id))
            con.execute("UPDATE ai_note_parts SET status='writing' WHERE id=?", (part["id"],))
            con.commit()
            done = [r[0] for r in con.execute("SELECT title FROM ai_note_parts WHERE note_id=? AND status='done'"
                                              " ORDER BY pos", (note_id,))]
            try:
                body, figs = write_part(dept, note, part, opts, done)
            except aiq.AIError as exc:
                con.execute("UPDATE ai_note_parts SET status='error', error=? WHERE id=?", (str(exc)[:400], part["id"]))
                con.execute("UPDATE ai_notes SET job='stopped', job_msg=? WHERE id=?",
                            (f"Stopped at topic {part['pos']}: {exc} Press Continue later; the topics written are"
                             " kept.", note_id))
                con.commit()
                log_ai(dept, note["owner_id"], note["code"], False, str(exc))
                break
            con.execute("UPDATE ai_note_parts SET body=?, figs=?, title=?, status='done', error='', updated_at=?"
                        " WHERE id=?", (body, json.dumps(figs), title_of(body, part["go_title"] or "Topic"), stamp(),
                                        part["id"]))
            con.execute("UPDATE ai_notes SET updated_at=? WHERE id=?", (stamp(), note_id))
            con.commit()
            log_ai(dept, note["owner_id"], note["code"], True)
    except Exception as exc:                                   # noqa: BLE001
        try:
            con.execute("UPDATE ai_note_parts SET status='wait' WHERE note_id=? AND status='writing'", (note_id,))
            con.execute("UPDATE ai_notes SET job='stopped', job_msg=? WHERE id=?", (f"Stopped: {exc}", note_id))
            con.commit()
        except Exception:                                      # noqa: BLE001
            pass
    finally:
        con.close()
        JOBS.pop((dept, note_id), None)


def start_job(dept, note_id):
    if (dept, note_id) in JOBS:
        return False
    JOBS[(dept, note_id)] = {"stop": False}
    con = depts.raw(dept)
    con.execute("UPDATE ai_note_parts SET status='wait' WHERE note_id=? AND status='writing'", (note_id,))
    con.execute("UPDATE ai_notes SET job='running', job_msg='Starting…' WHERE id=?", (note_id,))
    con.commit()
    con.close()
    threading.Thread(target=run_job, args=(dept, note_id), daemon=True, name=f"notes-{note_id}").start()
    return True


# ===================================================================== pages ===
def register(A):
    from flask import abort, flash, jsonify, redirect, render_template, request, send_file, url_for
    import io

    app, db, now = A.app, A.db, A.now
    con = A.connect()
    con.executescript(SCHEMA)
    con.commit()
    con.close()

    def me():
        return A.current_user()

    def get_note(nid, edit=False):
        n = db().execute("SELECT * FROM ai_notes WHERE id=?", (nid,)).fetchone()
        u = me()
        if not n or not u or (n["owner_id"] != u["id"] and (edit or u["role"] not in ("hod", "admin", "examiner"))):
            abort(404)
        return n

    def parts(nid):
        out = []
        for r in db().execute("SELECT * FROM ai_note_parts WHERE note_id=? ORDER BY pos", (nid,)):
            d = dict(r)
            d["outcomes_l"] = json.loads(d["outcomes"] or "[]")
            d["figs_l"] = json.loads(d["figs"] or "[]")
            out.append(d)
        return out

    def label(p):
        bits = []
        if p.get("week"):
            bits.append(f"Week {p['week']}")
        if p.get("go"):
            bits.append(f"General Objective {p['go']}")
        if p.get("kind") == "Practical":
            bits.append("Practical")
        return " · ".join(bits)

    def part_html(p, nid):
        figs = p["figs_l"]
        return N.to_html(p["body"], figs, lambda k: N.svg_data_uri(figs[k - 1]["svg"])
                         if 0 < k <= len(figs) and figs[k - 1].get("svg") else "")

    @app.route("/lecture-notes", methods=["GET", "POST"])
    @A.login_required
    def notes_home():
        u = me()
        cs = A.live_my_courses()
        if request.method == "POST":
            try:
                A.ai_check_allowed()
            except A.AIError as exc:
                flash(str(exc), "error")
                return redirect(url_for("notes_home"))
            f = request.form
            try:
                c = cs[int(f.get("course") or -1)]
            except (ValueError, IndexError):
                flash("Choose one of your courses.", "error")
                return redirect(url_for("notes_home"))
            plan = A.course_plan(c["code"])
            typed = [ln.strip() for ln in (f.get("topics") or "").splitlines() if ln.strip()]
            if not plan and not typed:
                flash(f"The curriculum of {c['code']} was not found (upload it in Curriculum), so type the topics, one"
                      " per line.", "error")
                return redirect(url_for("notes_home", course=f.get("course")))
            if plan:
                keep = set(f.getlist("pick"))
                plan = [t for i, t in enumerate(plan) if str(i) in keep] if keep else plan
                if not f.get("practical"):
                    plan = [t for t in plan if t["kind"] != "Practical"] or plan
            else:
                plan = [{"kind": "Theory", "week": str(i + 1), "go": f"{i + 1}.0", "go_title": t, "head": "",
                         "outcomes": [t], "activities": ""} for i, t in enumerate(typed)]
            opts = {"detail": f.get("detail") or "standard", "examples": int(f.get("examples") or 2),
                    "diagrams": int(f.get("diagrams") or 1), "exercises": int(f.get("exercises") or 5)}
            nid = db().execute("INSERT INTO ai_notes(owner_id, session, semester, code, ctitle, level, programme, cls,"
                               " title, opts, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                               (u["id"], c["session"], c["semester"], c["code"], c.get("title") or "", c["level"],
                                c.get("programme") or "", c.get("cls") or "",
                                f"{c['code']} {c.get('title') or ''}: Lecture Notes".strip(), json.dumps(opts), now(),
                                now())).lastrowid
            for i, t in enumerate(plan, 1):
                db().execute("INSERT INTO ai_note_parts(note_id, pos, kind, week, go, go_title, head, outcomes,"
                             " activities, title) VALUES(?,?,?,?,?,?,?,?,?,?)",
                             (nid, i, t["kind"], t["week"], t["go"], t["go_title"], t.get("head") or "",
                              json.dumps(t["outcomes"]), t.get("activities") or "", t["go_title"][:150]))
            db().commit()
            start_job(depts.current(), nid)
            flash(f"📘 Writing {len(plan)} topic(s) of {c['code']} in the order of the curriculum. Each topic is saved"
                  " as soon as it is written: you can leave this page and come back.", "ok")
            return redirect(url_for("note_view", nid=nid))
        sel = request.args.get("course")
        plan = []
        if sel not in (None, "") and cs:
            try:
                plan = A.course_plan(cs[int(sel)]["code"])
            except (ValueError, IndexError):
                plan = []
        mine = [dict(r) for r in db().execute("SELECT n.*, (SELECT COUNT(*) FROM ai_note_parts p WHERE p.note_id=n.id)"
                                              " AS n_all, (SELECT COUNT(*) FROM ai_note_parts p WHERE p.note_id=n.id"
                                              " AND p.status='done') AS n_done FROM ai_notes n WHERE owner_id=?"
                                              " ORDER BY id DESC", (u["id"],))]
        return render_template("notes_home.html", courses=cs, sel=sel, plan=plan, mine=mine, ok=A.ai_allowed())

    @app.route("/lecture-notes/<int:nid>", methods=["GET", "POST"])
    @A.login_required
    def note_view(nid):
        n = get_note(nid)
        if request.method == "POST":
            n = get_note(nid, edit=True)
            f = request.form
            act = f.get("act")
            dept = depts.current()
            if act in ("continue", "retry"):
                try:
                    A.ai_check_allowed()
                except A.AIError as exc:
                    flash(str(exc), "error")
                    return redirect(url_for("note_view", nid=nid))
                if act == "retry" and f.get("pid"):
                    db().execute("UPDATE ai_note_parts SET status='wait' WHERE id=? AND note_id=?",
                                 (int(f["pid"]), nid))
                    db().commit()
                start_job(dept, nid)
                flash("📘 Writing again from where it stopped.", "ok")
            elif act == "stop":
                if (dept, nid) in JOBS:
                    JOBS[(dept, nid)]["stop"] = True
                flash("It stops after the topic being written now.", "ok")
            elif act == "save":
                p = db().execute("SELECT * FROM ai_note_parts WHERE id=? AND note_id=?", (int(f.get("pid") or 0),
                                                                                         nid)).fetchone()
                if p:
                    body = (f.get("body") or "").replace("\r", "")
                    db().execute("UPDATE ai_note_parts SET body=?, title=?, status='done', updated_at=? WHERE id=?",
                                 (body, title_of(body, p["go_title"] or "Topic"), now(), p["id"]))
                    flash("Saved.", "ok")
            elif act == "check":
                db().execute("UPDATE ai_note_parts SET checked=1-checked WHERE id=? AND note_id=?",
                             (int(f.get("pid") or 0), nid))
            elif act == "rewrite":
                try:
                    A.ai_check_allowed()
                except A.AIError as exc:
                    flash(str(exc), "error")
                    return redirect(url_for("note_view", nid=nid))
                p = db().execute("SELECT * FROM ai_note_parts WHERE id=? AND note_id=?", (int(f.get("pid") or 0),
                                                                                         nid)).fetchone()
                fix = " ".join((f.get("fix") or "").split())
                if p and len(fix) >= 3:
                    done = [r[0] for r in db().execute("SELECT title FROM ai_note_parts WHERE note_id=? AND pos<? AND"
                                                       " status='done' ORDER BY pos", (nid, p["pos"]))]
                    try:
                        body, figs = write_part(dept, n, p, json.loads(n["opts"] or "{}"), done, fix=fix)
                    except aiq.AIError as exc:
                        flash(f"The AI could not rewrite it: {exc}", "error")
                        return redirect(url_for("note_view", nid=nid) + f"#t{p['pos']}")
                    db().execute("UPDATE ai_note_parts SET body=?, figs=?, title=?, checked=0, updated_at=? WHERE id=?",
                                 (body, json.dumps(figs), title_of(body, p["go_title"]), now(), p["id"]))
                    log_ai(dept, n["owner_id"], n["code"], True)
                    flash("🔄 Rewritten. Check it again.", "ok")
                    db().commit()
                    return redirect(url_for("note_view", nid=nid) + f"#t{p['pos']}")
            elif act == "redraw":
                p = db().execute("SELECT * FROM ai_note_parts WHERE id=? AND note_id=?", (int(f.get("pid") or 0),
                                                                                         nid)).fetchone()
                k = int(f.get("fig") or 0)
                figs = json.loads(p["figs"] or "[]") if p else []
                if p and 0 < k <= len(figs):
                    try:
                        A.ai_check_allowed()
                        svg, _p = aiq.make_diagram(figs[k - 1]["desc"], {"code": n["code"], "title": n["ctitle"],
                                                                         "level": n["level"]},
                                                   figs[k - 1].get("svg") or "", f.get("fix") or "redraw it clearly")
                        figs[k - 1]["svg"], figs[k - 1]["error"] = svg, ""
                        db().execute("UPDATE ai_note_parts SET figs=?, updated_at=? WHERE id=?",
                                     (json.dumps(figs), now(), p["id"]))
                        flash("🎨 Redrawn.", "ok")
                    except A.AIError as exc:
                        flash(f"The AI could not redraw it: {exc}", "error")
                    db().commit()
                    return redirect(url_for("note_view", nid=nid) + f"#t{p['pos']}")
            elif act == "move":
                p = db().execute("SELECT * FROM ai_note_parts WHERE id=? AND note_id=?", (int(f.get("pid") or 0),
                                                                                         nid)).fetchone()
                d = -1 if f.get("dir") == "up" else 1
                q = db().execute("SELECT * FROM ai_note_parts WHERE note_id=? AND pos=?", (nid, p["pos"] + d)).fetchone() \
                    if p else None
                if p and q:
                    db().execute("UPDATE ai_note_parts SET pos=? WHERE id=?", (q["pos"], p["id"]))
                    db().execute("UPDATE ai_note_parts SET pos=? WHERE id=?", (p["pos"], q["id"]))
            elif act == "delete_part":
                p = db().execute("SELECT * FROM ai_note_parts WHERE id=? AND note_id=?", (int(f.get("pid") or 0),
                                                                                         nid)).fetchone()
                if p:
                    db().execute("DELETE FROM ai_note_parts WHERE id=?", (p["id"],))
                    db().execute("UPDATE ai_note_parts SET pos=pos-1 WHERE note_id=? AND pos>?", (nid, p["pos"]))
            elif act == "title":
                db().execute("UPDATE ai_notes SET title=? WHERE id=?", ((f.get("title") or n["title"])[:200], nid))
            elif act == "publish":
                return publish(n)
            elif act == "delete":
                if (dept, nid) in JOBS:
                    JOBS[(dept, nid)]["stop"] = True
                db().execute("DELETE FROM ai_note_parts WHERE note_id=?", (nid,))
                db().execute("DELETE FROM ai_notes WHERE id=?", (nid,))
                db().commit()
                flash("Deleted (a PDF already published stays in Materials).", "ok")
                return redirect(url_for("notes_home"))
            db().execute("UPDATE ai_notes SET updated_at=? WHERE id=?", (now(), nid))
            db().commit()
            anchor = f"#t{f.get('pos')}" if f.get("pos") else ""
            return redirect(url_for("note_view", nid=nid) + anchor)
        ps = parts(nid)
        for p in ps:
            p["html"] = part_html(p, nid) if p["body"] else ""
            p["label"] = label(p)
        return render_template("note_view.html", n=n, ps=ps, own=n["owner_id"] == me()["id"],
                               running=(depts.current(), nid) in JOBS, browser=bool(N.find_browser()))

    @app.route("/lecture-notes/<int:nid>/status")
    @A.login_required
    def note_status(nid):
        n = get_note(nid)
        rows = db().execute("SELECT pos, status FROM ai_note_parts WHERE note_id=? ORDER BY pos", (nid,)).fetchall()
        return jsonify({"job": n["job"], "msg": n["job_msg"], "running": (depts.current(), nid) in JOBS,
                        "done": sum(1 for r in rows if r["status"] == "done"), "total": len(rows),
                        "parts": {r["pos"]: r["status"] for r in rows}})

    def document_html(n, ps, for_pdf=True):
        inst = A.setting("institution") or ""
        dept = A.setting("department") or ""
        u = db().execute("SELECT full_name FROM users WHERE id=?", (n["owner_id"],)).fetchone()
        logo = A.logo_file()
        logo_uri = ""
        if logo and os.path.exists(logo):
            import base64
            with open(logo, "rb") as fh:
                logo_uri = "data:image/png;base64," + base64.b64encode(fh.read()).decode()
        kx = "file:///" + os.path.join(app.static_folder, "katex").replace("\\", "/").lstrip("/") + "/" if for_pdf \
            else url_for("static", filename="katex/")
        body = []
        for p in ps:
            if not p["body"]:
                continue
            body.append(f'<section class="topic"><div class="lbl">{label(p)}</div>{part_html(p, n["id"])}</section>')
        return render_template("note_print.html", n=n, ps=[p for p in ps if p["body"]], body="\n".join(body),
                               inst=inst, dept=dept, lecturer=u["full_name"] if u else "", logo=logo_uri, kx=kx,
                               for_pdf=for_pdf, label=label)

    def pdf_bytes(n):
        ps = [p for p in parts(n["id"]) if p["body"]]
        if not ps:
            raise RuntimeError("no topic is written yet.")
        raw = N.html_to_pdf(document_html(n, ps, True))
        return N.number_pages(raw, f"{n['code']} {n['ctitle'] or ''} · Lecture notes")

    @app.route("/lecture-notes/<int:nid>/print")
    @A.login_required
    def note_print(nid):
        n = get_note(nid)
        return document_html(n, parts(nid), for_pdf=False)

    @app.route("/lecture-notes/<int:nid>.pdf")
    @A.login_required
    def note_pdf(nid):
        n = get_note(nid)
        try:
            data = pdf_bytes(n)
        except Exception as exc:                               # noqa: BLE001
            flash(f"The PDF could not be made ({exc}). Use 🖨 Print → Save as PDF instead.", "error")
            return redirect(url_for("note_view", nid=nid))
        return send_file(io.BytesIO(data), mimetype="application/pdf", as_attachment=True,
                         download_name=f"{(n['code'] or 'notes').replace(' ', '')}_lecture_notes.pdf")

    @app.route("/lecture-notes/<int:nid>.docx")
    @A.login_required
    def note_docx(nid):
        n = get_note(nid)
        ps = [p for p in parts(nid) if p["body"]]
        u = db().execute("SELECT full_name FROM users WHERE id=?", (n["owner_id"],)).fetchone()
        title = [A.setting("institution") or "", A.setting("department") or "", n["title"] or "",
                 f"{n['level'] or ''} · {n['semester'] or ''} Semester {n['session'] or ''}",
                 f"Lecturer: {u['full_name'] if u else ''}"]
        data = N.to_docx([t for t in title if t.strip()],
                         [{"label": label(p), "text": p["body"], "figs": p["figs_l"]} for p in ps], A.logo_file())
        return send_file(io.BytesIO(data), as_attachment=True,
                         download_name=f"{(n['code'] or 'notes').replace(' ', '')}_lecture_notes.docx",
                         mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document")

    def publish(n):
        try:
            data = pdf_bytes(n)
        except Exception as exc:                               # noqa: BLE001
            flash(f"Not published: the PDF could not be made ({exc}).", "error")
            return redirect(url_for("note_view", nid=n["id"]))
        name = f"{(n['code'] or 'notes').replace(' ', '')}_lecture_notes.pdf"
        fname, stored, size = A.class_save_bytes(name, data)
        m = db().execute("SELECT * FROM materials WHERE id=?", (n["material_id"],)).fetchone() if n["material_id"] \
            else None
        if m:
            db().execute("UPDATE materials SET fname=?, stored=?, size=?, at=?, title=? WHERE id=?",
                         (fname, stored, size, now(), f"📘 {n['title']}"[:150], m["id"]))
            mid = m["id"]
        else:
            mid = db().execute("INSERT INTO materials(owner_id, session, semester, code, ctitle, level, programme,"
                               " title, fname, stored, size, at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                               (n["owner_id"], n["session"], n["semester"], n["code"], n["ctitle"], n["level"],
                                n["programme"] or "", f"📘 {n['title']}"[:150], fname, stored, size, now())).lastrowid
        db().execute("UPDATE ai_notes SET status='published', material_id=?, published_at=? WHERE id=?",
                     (mid, now(), n["id"]))
        A.log("lecture notes published", None, f"{n['code']} {n['level']}")
        db().commit()
        flash(f"📚 Published in the Materials of {n['code']}: the students can download it now"
              + (" (the old copy was replaced)." if m else "."), "ok")
        return redirect(url_for("note_view", nid=n["id"]))
