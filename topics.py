"""PROJECT TOPICS (v3.3 stage 5).

Supervisors send each project's topic (individual or group) from "My project students".
No approval step: a topic that is already taken this session, or was used in the last three
sessions (topic bank), is refused at once with a warning, and the lecturer chooses another.
First come, first served; one topic per project. Accepted topics are collated automatically for
the Project Coordinator and the Admin (the HOD sees them too) and saved in the topic bank.
"""
import difflib
import io
import re

STOP = {"a", "an", "the", "of", "for", "in", "on", "at", "to", "and", "with", "using", "its", "into", "by", "from",
        "selected", "some", "case", "study", "area", "local", "government"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS proj_topics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    group_id INTEGER NOT NULL UNIQUE REFERENCES proj_groups(id) ON DELETE CASCADE,
    session TEXT NOT NULL, topic TEXT NOT NULL, norm TEXT NOT NULL,
    sent_by INTEGER REFERENCES users(id) ON DELETE SET NULL, sent_at TEXT NOT NULL, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS topic_bank (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session TEXT NOT NULL, topic TEXT NOT NULL, norm TEXT NOT NULL,
    students TEXT NOT NULL DEFAULT '', supervisor TEXT NOT NULL DEFAULT '', programme TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'upload', created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_topic_norm ON proj_topics(norm);
"""


def normalise(t):
    words = re.findall(r"[a-z0-9]+", (t or "").lower())
    return " ".join(w for w in words if w not in STOP)


def similar(a, b):
    """a, b normalised. Same words in (almost) the same order, or nearly the same set of words."""
    if not a or not b:
        return False
    if a == b:
        return True
    sa, sb = set(a.split()), set(b.split())
    jac = len(sa & sb) / max(1, len(sa | sb))
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.86 or jac >= 0.8


def year_of(session):
    try:
        return int(str(session)[:4])
    except ValueError:
        return 0


def register(A):
    from flask import abort, flash, redirect, render_template, request, send_file, url_for

    app, db, now, log = A.app, A.db, A.now, A.log
    con = A.connect()
    con.executescript(SCHEMA)
    con.commit()
    con.close()

    def coordinator_of(session):
        return A.coordinator_id(session)                    # v5.3: the Project Coordinator account

    def can_manage(session, u=None):
        """Coordinator, Admin and HOD see and manage every topic."""
        u = u or A.current_user()
        return bool(u) and (u["role"] in ("admin", "hod") or coordinator_of(session) == u["id"])

    def is_supervisor(group_id, u):
        return bool(db().execute("SELECT 1 FROM proj_supervisors ps JOIN staff s ON s.id=ps.staff_id"
                                 " WHERE ps.group_id=? AND s.user_id=?", (group_id, u["id"])).fetchone())

    def check(topic, session, group_id=None):
        """None if the topic is free, else a warning text."""
        n = normalise(topic)
        if len(n.split()) < 2:
            return "Please write the full project topic."
        y = year_of(session)
        for r in db().execute("SELECT t.*, u.full_name FROM proj_topics t LEFT JOIN users u ON u.id=t.sent_by"):
            if group_id and r["group_id"] == group_id:
                continue
            if 0 <= y - year_of(r["session"]) < 3 and similar(n, r["norm"]):
                when = "this session" if r["session"] == session else f"in {r['session']}"
                return (f"This topic is already taken {when}: “{r['topic']}”"
                        + (f" (sent by {r['full_name']} on {r['sent_at'][:10]})" if r["full_name"] else "")
                        + ". A topic cannot be repeated within three years — please choose another one.")
        for r in db().execute("SELECT * FROM topic_bank"):
            if 0 <= y - year_of(r["session"]) < 3 and similar(n, r["norm"]):
                return (f"This topic was already used in {r['session']}: “{r['topic']}”. A topic cannot be repeated "
                        "within three years — please choose another one.")
        return None

    def topics_of(session):
        return {r["group_id"]: dict(r) for r in db().execute(
            "SELECT t.*, u.full_name AS sender FROM proj_topics t LEFT JOIN users u ON u.id=t.sent_by"
            " WHERE t.session=? ORDER BY t.sent_at", (session,))}

    A.topics_of = topics_of
    A.topic_can_manage = can_manage
    app.add_template_global(lambda s: can_manage(s), "topic_manager")

    @app.route("/topics/send", methods=["POST"])
    @A.login_required
    def topic_send():
        u = A.current_user()
        f = request.form
        try:
            gid = int(f.get("group_id"))
        except (TypeError, ValueError):
            abort(400)
        g = db().execute("SELECT * FROM proj_groups WHERE id=?", (gid,)).fetchone()
        if not g:
            abort(404)
        session = g["session"]
        if not (is_supervisor(gid, u) or can_manage(session, u)):
            abort(403)
        back = f.get("back") or url_for("projects", session=session, view="mine")
        topic = " ".join(f.get("topic", "").split()).strip(" .")
        if f.get("action") == "remove":
            db().execute("DELETE FROM proj_topics WHERE group_id=?", (gid,))
            log("topic removed", detail=f"group {gid}")
            db().commit()
            flash("Topic removed.", "warn")
            return redirect(back)
        warn = check(topic, session, gid)
        if warn and not (f.get("override") and can_manage(session, u)):
            flash("⚠ " + warn, "error")
            return redirect(back + ("&" if "?" in back else "?") + f"retry={gid}")
        cur = db().execute("SELECT id FROM proj_topics WHERE group_id=?", (gid,)).fetchone()
        if cur:
            db().execute("UPDATE proj_topics SET topic=?, norm=?, sent_by=?, updated_at=? WHERE id=?",
                         (topic, normalise(topic), u["id"], now(), cur["id"]))
        else:
            db().execute("INSERT INTO proj_topics(group_id, session, topic, norm, sent_by, sent_at) VALUES(?,?,?,?,?,?)",
                         (gid, session, topic, normalise(topic), u["id"], now()))
        log("topic sent", detail=f"group {gid}: {topic[:100]}")
        db().commit()
        flash("✅ Topic accepted and sent to the Project Coordinator — saved in the topic bank.", "ok")
        return redirect(back)

    @app.route("/topics")
    @A.login_required
    def topics_page():
        session = (request.args.get("session") or "").strip() or A.default_proj_session()
        if not can_manage(session):
            return redirect(url_for("projects", session=session, view="mine"))
        gs = A.proj_groups_of(session)
        tp = topics_of(session)
        names = A.proj_names_for({m for g in gs for m in g["matrics"]})
        order = sorted([g for g in gs if g["id"] in tp], key=lambda g: tp[g["id"]]["sent_at"])
        waiting = [g for g in gs if g["id"] not in tp]
        view = request.args.get("view", "received")
        q = (request.args.get("q") or "").strip()
        bank = []
        if view == "bank":
            rows = [dict(r, kind="app") for r in db().execute(
                "SELECT t.session, t.topic, t.sent_at AS created_at, g.programme, t.group_id FROM proj_topics t"
                " JOIN proj_groups g ON g.id=t.group_id")] + \
                [dict(r, kind="upload") for r in db().execute("SELECT * FROM topic_bank")]
            if q:
                nq = normalise(q)
                rows = [r for r in rows if nq in normalise(r["topic"]) or similar(nq, normalise(r["topic"]))]
            bank = sorted(rows, key=lambda r: (r["session"], r["topic"]), reverse=True)
        sessions = sorted({r[0] for r in db().execute("SELECT session FROM proj_meta")} | {session}, reverse=True)
        meta = A.proj_meta_of(session)
        return render_template("topics.html", session=session, groups=gs, tp=tp, order=order, waiting=waiting,
                               names=names, view=view, bank=bank, q=q, sessions=sessions, meta=meta)

    @app.route("/topics/bank/upload", methods=["POST"])
    @A.login_required
    def topic_bank_upload():
        session_now = request.form.get("current") or A.default_proj_session()
        if not can_manage(session_now):
            abort(403)
        file = request.files.get("file")
        sess = (request.form.get("session") or "").strip()
        if not re.fullmatch(r"(19|20)\d{2}/(19|20)\d{2}", sess):
            flash("Give the session of these old topics, e.g. 2023/2024.", "error")
            return redirect(url_for("topics_page", session=session_now, view="bank"))
        lines = []
        if file and file.filename:
            rows = A.read_table(file)
            for r in rows:
                cells = [str(c or "").strip() for c in r]
                best = max(cells, key=len, default="")
                if len(best.split()) >= 4 and not re.match(r"^(s/?n|project topic|topic)$", best, re.I):
                    lines.append((best, " ".join(c for c in cells if re.search(r"\d{2}\s*[A-Z]{2,5}\s*\d{2,4}", c))))
        for ln in (request.form.get("text") or "").splitlines():
            if len(ln.split()) >= 4:
                lines.append((ln.strip(), ""))
        n = 0
        for topic, studs in lines:
            topic = " ".join(re.sub(r"^\s*\d+[.)]\s*", "", topic).split())
            if not db().execute("SELECT 1 FROM topic_bank WHERE session=? AND norm=?", (sess, normalise(topic))).fetchone():
                db().execute("INSERT INTO topic_bank(session, topic, norm, students, source, created_at) VALUES(?,?,?,?,?,?)",
                             (sess, topic, normalise(topic), studs, "upload", now()))
                n += 1
        db().commit()
        flash(f"{n} old topic(s) from {sess} added to the topic bank." if n else "No topics found.", "ok" if n else "warn")
        return redirect(url_for("topics_page", session=session_now, view="bank"))

    @app.route("/topics/bank/save", methods=["POST"])
    @A.login_required
    def topic_bank_save():
        """v3.5: correct or remove old (uploaded) topics in the bank."""
        f = request.form
        session_now = f.get("current") or A.default_proj_session()
        if not can_manage(session_now):
            abort(403)
        ed = rm = bad = 0
        for r in db().execute("SELECT * FROM topic_bank").fetchall():
            k = str(r["id"])
            if f.get(f"del_{k}"):
                db().execute("DELETE FROM topic_bank WHERE id=?", (r["id"],))
                rm += 1
                continue
            if f"t_{k}" not in f:
                continue
            topic = " ".join(f.get(f"t_{k}", "").split()).strip(" .")
            sess = (f.get(f"s_{k}") or "").strip()
            prog = (f.get(f"p_{k}") or "").strip().upper()
            if not topic or not re.fullmatch(r"(19|20)\d{2}/(19|20)\d{2}", sess):
                bad += 1
                continue
            if (topic, sess, prog) != (r["topic"], r["session"], r["programme"]):
                db().execute("UPDATE topic_bank SET topic=?, norm=?, session=?, programme=? WHERE id=?",
                             (topic, normalise(topic), sess, prog if prog in ("ND", "HND") else "", r["id"]))
                ed += 1
        log("topic bank edit", detail=f"{ed} changed, {rm} removed")
        db().commit()
        msg = f"Topic bank saved — {ed} changed, {rm} removed."
        if bad:
            msg += f" {bad} row(s) were not changed: a topic and a session like 2023/2024 are needed."
        flash(msg, "warn" if bad else "ok")
        return redirect(url_for("topics_page", session=session_now, view="bank", q=f.get("q") or None))

    @app.route("/topics/export.<fmt>")
    @A.login_required
    def topics_export(fmt):
        session = (request.args.get("session") or "").strip() or A.default_proj_session()
        if not can_manage(session):
            abort(403)
        gs = A.proj_groups_of(session)
        tp = topics_of(session)
        names = A.proj_names_for({m for g in gs for m in g["matrics"]})
        meta = dict(A.proj_meta_of(session))
        meta["coordinator"] = meta.get("coord_name") or ""
        inst, dept = A.setting("institution"), A.setting("department")
        if request.args.get("what") == "bank":
            from openpyxl import Workbook
            wb = Workbook()
            ws = wb.active
            ws.title = "Topic bank"
            ws.append(["Session", "Programme", "Project Topic", "Source"])
            for r in db().execute("SELECT t.session, g.programme, t.topic FROM proj_topics t JOIN proj_groups g"
                                  " ON g.id=t.group_id ORDER BY t.session DESC, t.topic"):
                ws.append([r[0], r[1], r[2], "sent in the app"])
            for r in db().execute("SELECT session, programme, topic FROM topic_bank ORDER BY session DESC, topic"):
                ws.append([r[0], r[1], r[2], "uploaded"])
            ws.column_dimensions["C"].width = 90
            buf = io.BytesIO()
            wb.save(buf)
            buf.seek(0)
            return send_file(buf, as_attachment=True, download_name="Project_Topic_Bank.xlsx", mimetype=A.MIME["xlsx"])
        if fmt == "pdf":
            import projcore
            buf = projcore.build_topics_pdf(meta, gs, tp, names, inst, dept, A.logo_file())
        elif fmt == "xlsx":
            from openpyxl import Workbook
            from openpyxl.styles import Alignment, Font
            wb = Workbook()
            ws = wb.active
            ws.title = "Project topics"
            ws.append([f"FINAL YEAR PROJECT TOPICS — {session} SESSION"])
            ws["A1"].font = Font(bold=True, size=12)
            ws.append(["Programme", "Group", "Matric No.", "Student's Full Name", "Project Topic", "Supervisor(s)",
                       "Received", "Sent by"])
            for g in gs:
                t = tp.get(g["id"])
                for m in g["matrics"]:
                    ws.append([g["programme"], "Individual" if len(g["matrics"]) == 1 else f"Group {g['no']}", m,
                               names.get(m, ""), t["topic"] if t else "", " & ".join(g["supervisors"]),
                               t["sent_at"][:16] if t else "", (t or {}).get("sender") or ""])
            for col, w in zip("ABCDEFGH", [10, 11, 12, 34, 70, 30, 16, 24]):
                ws.column_dimensions[col].width = w
            for row in ws.iter_rows(min_row=3):
                row[4].alignment = Alignment(wrap_text=True)
            buf = io.BytesIO()
            wb.save(buf)
            buf.seek(0)
        elif fmt == "docx":
            import docx
            from docx.enum.section import WD_ORIENT
            from docx.shared import Cm, Pt
            d = docx.Document()
            sct = d.sections[0]
            sct.orientation = WD_ORIENT.LANDSCAPE
            sct.page_width, sct.page_height = Cm(29.7), Cm(21)
            sct.left_margin = sct.right_margin = Cm(1.3)
            d.styles["Normal"].font.name = "Times New Roman"
            d.styles["Normal"].font.size = Pt(9.5)
            for t_ in (inst.upper(), dept.upper(), f"FINAL YEAR PROJECT TOPICS — {session} SESSION"):
                d.add_paragraph().add_run(t_).bold = True
            tb = d.add_table(rows=1, cols=6)
            tb.style = "Table Grid"
            for j, h in enumerate(("S/N", "Matric No.", "Student's Full Name", "Project Topic", "Supervisor", "Received")):
                tb.rows[0].cells[j].text = h
            sn = 0
            for g in gs:
                t = tp.get(g["id"])
                for k, m in enumerate(g["matrics"]):
                    sn += 1
                    c = tb.add_row().cells
                    for j, v in enumerate((str(sn), m, names.get(m, ""), (t["topic"] if t else "awaiting topic") if k == 0 else "",
                                           " & ".join(g["supervisors"]) if k == 0 else "",
                                           (t["sent_at"][:10] if t else "") if k == 0 else "")):
                        c[j].text = v
            d.add_paragraph()
            d.add_paragraph(f"……………………   {meta['coordinator'] or ''}, Project Coordinator        "
                            f"……………………   {meta.get('hod_name') or ''}, Head of Department")
            buf = io.BytesIO()
            d.save(buf)
            buf.seek(0)
        else:
            abort(404)
        return send_file(buf, as_attachment=True, mimetype=A.MIME[fmt],
                         download_name=f"Project_Topics_{session.replace('/', '-')}.{fmt}")
