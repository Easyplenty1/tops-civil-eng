"""3.0 (Nov): 🎨 Draw it with AI, for teaching.

The lecturer types what he wants to explain ("cross-section of a superelevated road on a curve, show e and θ") and the
AI draws a clean labelled diagram (SVG: sharp on the projector, works on the free Gemini key). He can ask for
changes ("bigger labels, add the angle"), show it full screen, put it on the board of his live class (the students
of that course see it on their phones), download it (PNG / PDF) or keep it in the course's materials.
A realistic picture can be asked too when the Admin has added a paid image service."""
import io
import json
import os

import aiq

SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_drawings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL, session TEXT, semester TEXT, code TEXT, ctitle TEXT, level TEXT, programme TEXT,
    title TEXT, prompt TEXT, kind TEXT NOT NULL DEFAULT 'diagram', svg TEXT, png TEXT, parent INTEGER,
    board_at TEXT, created_at TEXT, body TEXT
);
CREATE TABLE IF NOT EXISTS ai_chat (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL, conv TEXT NOT NULL, code TEXT, role TEXT NOT NULL, text TEXT NOT NULL, at TEXT
);
CREATE INDEX IF NOT EXISTS ix_ai_chat_conv ON ai_chat(owner_id, conv);
"""


def register(A):
    from flask import Response, abort, flash, jsonify, redirect, render_template, request, send_file, session, url_for

    app, db, now = A.app, A.db, A.now
    con = A.connect()
    con.executescript(SCHEMA)
    if "body" not in [r[1] for r in con.execute("PRAGMA table_info(ai_drawings)")]:
        con.execute("ALTER TABLE ai_drawings ADD COLUMN body TEXT")
    con.commit()
    con.close()
    folder = A.DeptPath("ai_drawings")

    def me():
        return A.current_user()

    def get(did, need_owner=False):
        d = db().execute("SELECT * FROM ai_drawings WHERE id=?", (did,)).fetchone()
        u = me()
        if not d or not u or (d["owner_id"] != u["id"] and (need_owner or u["role"] not in ("hod", "admin", "examiner"))):
            abort(404)
        return d

    def courses():
        out = list(A.live_my_courses())
        return out

    def info_of(d):
        return {"code": d["code"] or "", "title": d["ctitle"] or "", "level": d["level"] or ""}

    def png_path(d):
        return os.path.join(folder, d["png"]) if d["png"] else ""

    @app.route("/draw", methods=["GET", "POST"])
    @A.login_required
    def draw_home():
        u = me()
        cs = courses()
        mat = None
        if request.values.get("mid"):
            mat = db().execute("SELECT * FROM materials WHERE id=?", (int(request.values["mid"] or 0),)).fetchone()
        if request.method == "POST":
            try:
                A.ai_check_allowed()
            except A.AIError as exc:
                flash(str(exc), "error")
                return redirect(url_for("draw_home"))
            f = request.form
            desc = " ".join((f.get("desc") or "").split())
            if len(desc) < 6:
                flash("Describe what to draw (for example: cross-section of a road on a curve showing superelevation"
                      " e and the angle θ, with labels).", "error")
                return redirect(request.full_path)
            if mat is not None:
                c = {"session": mat["session"], "semester": mat["semester"], "code": mat["code"],
                     "title": mat["ctitle"], "level": mat["level"], "programme": mat["programme"]}
            else:
                try:
                    c = cs[int(f.get("course") or 0)] if cs else {}
                except (ValueError, IndexError):
                    c = {}
            info = {"code": c.get("code", ""), "title": c.get("title", ""), "level": c.get("level", "")}
            kind = "photo" if f.get("kind") == "photo" else "diagram"
            svg, png = None, None
            try:
                if kind == "photo":
                    data = aiq.make_photo(desc, info)
                    os.makedirs(folder, exist_ok=True)
                    png = f"{now().replace(':', '').replace(' ', '_').replace('-', '')}_{u['id']}.png"
                    with open(os.path.join(folder, png), "wb") as fh:
                        fh.write(data)
                else:
                    svg, _p = aiq.make_diagram(desc, info)
            except A.AIError as exc:
                A.ai_log(info["code"], "drawing", False, 0, str(exc))
                flash(f"🎨 The AI could not draw it: {exc}", "error")
                return redirect(request.full_path)
            A.ai_log(info["code"], "drawing", True, 1)
            did = db().execute("INSERT INTO ai_drawings(owner_id, session, semester, code, ctitle, level, programme,"
                               " title, prompt, kind, svg, png, created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                               (u["id"], c.get("session"), c.get("semester"), c.get("code"), c.get("title"),
                                c.get("level"), c.get("programme") or "", desc[:120], desc, kind, svg, png,
                                now())).lastrowid
            db().commit()
            return redirect(url_for("draw_view", did=did))
        mine = [dict(r) for r in db().execute("SELECT * FROM ai_drawings WHERE owner_id=? AND kind<>'note'"
                                              " ORDER BY id DESC LIMIT 40", (u["id"],))]
        return render_template("draw_home.html", courses=cs, mine=mine, mat=mat, ok=A.ai_allowed(),
                               photo=bool(aiq.image_provider()))

    @app.route("/draw/<int:did>", methods=["GET", "POST"])
    @A.login_required
    def draw_view(did):
        d = get(did)
        if request.method == "POST":
            f = request.form
            d = get(did, need_owner=True)
            act = f.get("act")
            if act == "redraw":
                try:
                    A.ai_check_allowed()
                except A.AIError as exc:
                    flash(str(exc), "error")
                    return redirect(url_for("draw_view", did=did))
                fix = " ".join((f.get("fix") or "").split())
                if d["kind"] != "diagram" or len(fix) < 3:
                    flash("Type what to change (for example: bigger labels, add the angle θ, show the drain).", "error")
                    return redirect(url_for("draw_view", did=did))
                try:
                    svg, _p = aiq.make_diagram(d["prompt"], info_of(d), d["svg"] or "", fix)
                except A.AIError as exc:
                    A.ai_log(d["code"] or "", "drawing", False, 0, str(exc))
                    flash(f"🎨 The AI could not change it: {exc}", "error")
                    return redirect(url_for("draw_view", did=did))
                A.ai_log(d["code"] or "", "drawing", True, 1)
                nid = db().execute("INSERT INTO ai_drawings(owner_id, session, semester, code, ctitle, level, programme,"
                                   " title, prompt, kind, svg, parent, created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                   (d["owner_id"], d["session"], d["semester"], d["code"], d["ctitle"], d["level"],
                                    d["programme"], d["title"], f"{d['prompt']} | changed: {fix}", "diagram", svg, did,
                                    now())).lastrowid
                db().commit()
                return redirect(url_for("draw_view", did=nid))
            if act == "board":
                on = not d["board_at"]
                db().execute("UPDATE ai_drawings SET board_at=? WHERE id=?", (now() if on else None, did))
                if on and d["code"]:
                    ros = A.course_roster(d["session"], d["semester"], d["code"], d["level"], d["programme"] or "")
                    A.notify_students([r["matric"] for r in ros], f"🎨 On the board in {d['code']}: {d['title']}",
                                      url_for("stu_live"), "🎨")
                flash("📺 It is on the board: the students of the class see it in Live class on their phones."
                      if on else "Taken off the board.", "ok")
            elif act == "save":
                if not d["code"]:
                    flash("This drawing is not for a course; it cannot go into materials.", "error")
                    return redirect(url_for("draw_view", did=did))
                data = pdf_of(d)
                fname, stored, size = A.class_save_bytes(f"{d['title'][:60]}.pdf", data)
                db().execute("INSERT INTO materials(owner_id, session, semester, code, ctitle, level, programme, title,"
                             " fname, stored, size, at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                             (d["owner_id"], d["session"], d["semester"], d["code"], d["ctitle"], d["level"],
                              d["programme"] or "", f"🎨 {d['title']}"[:150], fname, stored, size, now()))
                flash(f"📚 Saved in the materials of {d['code']} (PDF): the students can download it.", "ok")
            elif act == "delete":
                db().execute("DELETE FROM ai_drawings WHERE id=?", (did,))
                p = png_path(d)
                if p and os.path.exists(p):
                    os.remove(p)
                db().commit()
                flash("Deleted.", "ok")
                return redirect(url_for("draw_home"))
            A.log("AI drawing", None, f"{act} {d['code'] or ''}")
            db().commit()
            return redirect(url_for("draw_view", did=did))
        kids = [dict(r) for r in db().execute("SELECT id, created_at FROM ai_drawings WHERE parent=? ORDER BY id", (did,))]
        return render_template("draw_view.html", d=d, kids=kids, own=d["owner_id"] == me()["id"])

    def pdf_of(d):
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.pdfgen import canvas
        buf = io.BytesIO()
        W, H = landscape(A4)
        c = canvas.Canvas(buf, pagesize=(W, H))
        c.setTitle(d["title"] or "Drawing")
        if d["kind"] == "photo":
            from reportlab.lib.utils import ImageReader
            img = ImageReader(png_path(d))
            iw, ih = img.getSize()
            k = min((W - 60) / iw, (H - 60) / ih)
            c.drawImage(img, (W - iw * k) / 2, (H - ih * k) / 2, iw * k, ih * k)
        else:
            from reportlab.graphics import renderPDF
            from svglib.svglib import svg2rlg
            g = svg2rlg(io.StringIO(d["svg"]))
            if g is None:
                abort(500)
            k = min((W - 60) / max(g.width, 1), (H - 60) / max(g.height, 1))
            g.scale(k, k)
            renderPDF.draw(g, c, (W - g.width * k) / 2, (H - g.height * k) / 2)
        c.showPage()
        c.save()
        return buf.getvalue()

    def image_response(d):
        if d["kind"] == "photo":
            p = png_path(d)
            if not p or not os.path.exists(p):
                abort(404)
            return send_file(p, mimetype="image/png", max_age=3600)
        return Response(d["svg"] or "", mimetype="image/svg+xml",
                        headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
                                 "Cache-Control": "private, max-age=3600"})

    @app.route("/draw/<int:did>/img")
    @A.login_required
    def draw_img(did):
        return image_response(get(did))

    @app.route("/draw/<int:did>.pdf")
    @A.login_required
    def draw_pdf(did):
        d = get(did)
        return send_file(io.BytesIO(pdf_of(d)), mimetype="application/pdf", as_attachment=True,
                         download_name=f"{(d['code'] or 'drawing').replace(' ', '')}_{did}.pdf")

    @app.route("/draw/<int:did>.docx")
    @A.login_required
    def draw_docx(did):
        """3.0 Dec: the drawing as a Word file too (Excel cannot hold a drawing)."""
        d = get(did)
        import docx
        import pypdfium2
        from docx.enum.section import WD_ORIENT
        from docx.shared import Cm
        pdf = pypdfium2.PdfDocument(pdf_of(d))
        img = pdf[0].render(scale=2.5).to_pil()
        pdf.close()
        pic = io.BytesIO()
        img.save(pic, "PNG")
        pic.seek(0)
        doc = docx.Document()
        sec = doc.sections[0]
        sec.orientation = WD_ORIENT.LANDSCAPE
        sec.page_width, sec.page_height = Cm(29.7), Cm(21)
        sec.left_margin = sec.right_margin = sec.top_margin = sec.bottom_margin = Cm(1.2)
        if d["title"]:
            doc.add_heading(d["title"], level=2)
        doc.add_picture(pic, width=Cm(26))
        buf = io.BytesIO()
        doc.save(buf)
        buf.seek(0)
        return send_file(buf, as_attachment=True, download_name=f"{(d['code'] or 'drawing').replace(' ', '')}_{did}.docx")

    # --------------------------------------------------- 📺 the students' board ---
    def board_for(matric):
        """Drawings on the board in the last 4 hours, of the courses this student is on."""
        out = []
        from datetime import datetime, timedelta
        since = (datetime.now() - timedelta(hours=4)).strftime("%Y-%m-%d %H:%M:%S")
        for d in db().execute("SELECT * FROM ai_drawings WHERE board_at IS NOT NULL AND board_at>=? ORDER BY board_at"
                              " DESC", (since,)).fetchall():
            ros = A.course_roster(d["session"], d["semester"], d["code"], d["level"], d["programme"] or "")
            if any(r["matric"].upper() == matric.upper() for r in ros):
                out.append({"id": d["id"], "title": d["title"], "code": d["code"], "at": d["board_at"][11:16],
                            "kind": d["kind"], "body": d["body"] if d["kind"] == "note" else ""})
        return out

    app.add_template_global(lambda: board_for(session.get("student") or ""), "stu_board")

    @app.route("/s/board.json")
    def stu_board_json():
        m = session.get("student")
        if not m:
            return jsonify({"items": []}), 401
        return jsonify({"items": board_for(m)})

    @app.route("/s/board/<int:did>")
    def stu_board_img(did):
        m = session.get("student")
        if not m or did not in {x["id"] for x in board_for(m)}:
            abort(404)
        return image_response(db().execute("SELECT * FROM ai_drawings WHERE id=?", (did,)).fetchone())

    # ----------------------------------------------------------- 💬 Ask AI ---
    def conv_key(c):
        from datetime import datetime
        return f"{datetime.now().strftime('%Y-%m-%d')}|{(c or {}).get('code', '')}"

    @app.route("/ai/chat", methods=["POST"])
    @A.login_required
    def ai_chat_send():
        """One question to the AI (with the last turns of today's chat for this course) -> JSON answer."""
        try:
            A.ai_check_allowed()
        except A.AIError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        u = me()
        f = request.form
        q = (f.get("q") or "").strip()[:4000]
        if len(q) < 2:
            return jsonify({"ok": False, "error": "Type a question."}), 400
        cs = courses()
        c = {}
        if f.get("mid"):
            m = db().execute("SELECT * FROM materials WHERE id=?", (int(f.get("mid") or 0),)).fetchone()
            if m:
                c = {"code": m["code"], "title": m["ctitle"], "level": m["level"]}
        elif cs:
            try:
                c = cs[int(f.get("course") or 0)]
            except (ValueError, IndexError):
                c = {}
        conv = conv_key(c)
        hist = db().execute("SELECT role, text FROM ai_chat WHERE owner_id=? AND conv=? ORDER BY id DESC LIMIT 12",
                            (u["id"], conv)).fetchall()[::-1]
        page = ""
        if f.get("mid") and (f.get("page") or "").isdigit():
            m = db().execute("SELECT * FROM materials WHERE id=?", (int(f.get("mid")),)).fetchone()
            try:
                pg = A.mat_pages(m) if m else []
                page = pg[int(f["page"])][1][:12000] if pg and int(f["page"]) < len(pg) else ""
            except Exception:                                  # noqa: BLE001 - the chat still works without it
                page = ""
        try:
            ans = aiq.chat(q, [(r["role"], r["text"]) for r in hist],
                           {"code": c.get("code", ""), "title": c.get("title", ""), "level": c.get("level", "")}, page)
        except A.AIError as exc:
            A.ai_log(c.get("code", ""), "chat", False, 0, str(exc))
            return jsonify({"ok": False, "error": f"The AI could not answer: {exc}"}), 502
        A.ai_log(c.get("code", ""), "chat", True, 1)
        db().execute("INSERT INTO ai_chat(owner_id, conv, code, role, text, at) VALUES(?,?,?,?,?,?)",
                     (u["id"], conv, c.get("code", ""), "user", q, now()))
        aid = db().execute("INSERT INTO ai_chat(owner_id, conv, code, role, text, at) VALUES(?,?,?,?,?,?)",
                           (u["id"], conv, c.get("code", ""), "ai", ans, now())).lastrowid
        db().commit()
        return jsonify({"ok": True, "answer": ans, "id": aid})

    @app.route("/ai/chat/history")
    @A.login_required
    def ai_chat_history():
        u = me()
        rows = db().execute("SELECT id, role, text, at, code FROM ai_chat WHERE owner_id=? ORDER BY id DESC LIMIT 60",
                            (u["id"],)).fetchall()[::-1]
        return jsonify({"items": [dict(r) for r in rows]})

    @app.route("/ai/chat/clear", methods=["POST"])
    @A.login_required
    def ai_chat_clear():
        db().execute("DELETE FROM ai_chat WHERE owner_id=?", (me()["id"],))
        db().commit()
        return jsonify({"ok": True})

    @app.route("/ai/chat/<int:cid>/board", methods=["POST"])
    @A.login_required
    def ai_chat_board(cid):
        """Put an AI answer on the board of the class (the students see it in Live class)."""
        u = me()
        r = db().execute("SELECT * FROM ai_chat WHERE id=? AND owner_id=? AND role='ai'", (cid, u["id"])).fetchone()
        if not r:
            abort(404)
        c = next((x for x in courses() if x["code"] == r["code"]), None) or {}
        q = db().execute("SELECT text FROM ai_chat WHERE owner_id=? AND id<? AND role='user' ORDER BY id DESC LIMIT 1",
                         (u["id"], cid)).fetchone()
        title = (q["text"] if q else "From the lecturer")[:120]
        did = db().execute("INSERT INTO ai_drawings(owner_id, session, semester, code, ctitle, level, programme, title,"
                           " prompt, kind, body, board_at, created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                           (u["id"], c.get("session"), c.get("semester"), r["code"], c.get("title"), c.get("level"),
                            c.get("programme") or "", title, title, "note", r["text"], now(), now())).lastrowid
        if r["code"] and c:
            ros = A.course_roster(c["session"], c["semester"], c["code"], c["level"], c.get("programme") or "")
            A.notify_students([x["matric"] for x in ros], f"📝 On the board in {r['code']}: {title[:80]}",
                              url_for("stu_live"), "📝")
        db().commit()
        return jsonify({"ok": True, "id": did,
                        "msg": "📺 On the board: the students of the class see it in Live class." if c else
                               "Saved, but no course was chosen, so no class sees it."})
