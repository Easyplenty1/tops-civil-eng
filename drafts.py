"""UNFINISHED WORK IS NEVER LOST (v4.1).

Every form in the app keeps what you type or choose, as you go — on the host PC (so it survives a refresh,
closing the browser or moving to another computer) and in the browser too. It stays a DRAFT until you press
Save: come back to the page and a green bar says "Your unfinished work was brought back" with
"💾 Save it now" and "✖ Discard it", and you are put back where you were on the page. A small
"✏ Unfinished work" chip on every page takes you back to any page you left half-done.

Also: "+ Add a new lecturer…" in every lecturer drop-down adds the name to the Lecturers list without
leaving the page — your other choices are kept.
"""
import json
import re

SCHEMA = """
CREATE TABLE IF NOT EXISTS drafts (
    owner TEXT NOT NULL, key TEXT NOT NULL, url TEXT NOT NULL, title TEXT NOT NULL DEFAULT '',
    data TEXT NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY (owner, key)
);
"""


def register(A):
    from flask import g, jsonify, request, session

    app, db, now = A.app, A.db, A.now
    con = A.connect()
    con.executescript(SCHEMA)
    con.commit()
    con.close()

    def owner():
        u = A.current_user()
        if u:
            return f"u{u['id']}"
        if session.get("student"):
            return "s" + session["student"]
        return None

    @app.route("/drafts/save", methods=["POST"])
    def drafts_save():
        o = owner()
        if not o:
            return jsonify(ok=False), 403
        f = request.form
        key = (f.get("key") or "")[:400]
        data = f.get("data") or ""
        if not key or len(data) > 2_000_000:
            return jsonify(ok=False), 400
        try:
            json.loads(data)
        except ValueError:
            return jsonify(ok=False), 400
        url = (f.get("url") or "/")[:600]
        if not url.startswith("/"):
            url = "/"
        db().execute("INSERT INTO drafts(owner, key, url, title, data, updated_at) VALUES(?,?,?,?,?,?)"
                     " ON CONFLICT(owner, key) DO UPDATE SET url=excluded.url, title=excluded.title, data=excluded.data,"
                     " updated_at=excluded.updated_at",
                     (o, key, url, re.sub(r"\s+", " ", f.get("title") or "")[:160], data, now()))
        db().commit()
        return jsonify(ok=True, at=now())

    @app.route("/drafts/delete", methods=["POST"])
    def drafts_delete():
        o = owner()
        if not o:
            return jsonify(ok=False), 403
        keys = request.form.getlist("key")
        for k in keys:
            db().execute("DELETE FROM drafts WHERE owner=? AND key=?", (o, k))
        db().commit()
        return jsonify(ok=True)

    def draft_ctx():
        """Drafts for the page being shown (to bring back) and the list of all unfinished work (for the chip)."""
        o = owner()
        if not o:
            return None
        if getattr(g, "_draft_ctx", None) is None:
            try:
                rows = db().execute("SELECT key, url, title, data, updated_at FROM drafts WHERE owner=?"
                                    " ORDER BY updated_at DESC LIMIT 40", (o,)).fetchall()
            except Exception:                              # noqa: BLE001
                rows = []
            here = request.full_path.rstrip("?")
            g._draft_ctx = {
                "owner": o,
                "here": {r["key"]: {"data": r["data"], "at": r["updated_at"]} for r in rows if r["url"] == here},
                "all": [{"key": r["key"], "url": r["url"], "title": r["title"], "at": r["updated_at"][:16]} for r in rows],
                "save": "/drafts/save", "del": "/drafts/delete", "csrf": session.get("csrf", ""),
                "quick_staff": "/allocation/staff/quick" if A.current_user() and A.current_user()["role"] in
                ("admin", "hod", "examiner") else "",
            }
        return g._draft_ctx

    app.add_template_global(draft_ctx, "draft_ctx")

    # ------------------------------------------------ + Add a new lecturer ----
    @app.route("/allocation/staff/quick", methods=["POST"])
    def staff_quick():
        u = A.current_user()
        if not u or u["role"] not in ("admin", "hod", "examiner"):
            return jsonify(ok=False, error="Only the HOD, Examiner or Admin can add a lecturer."), 403
        name = " ".join((request.form.get("name") or "").split())[:80]
        if len(name) < 4:
            return jsonify(ok=False, error="Type the lecturer's full name, with the title (e.g. Engr. Bello Musa)."), 400
        had = db().execute("SELECT id FROM staff WHERE LOWER(name)=LOWER(?)", (name,)).fetchone()
        sid = A.alloc_staff_id_for(name)
        db().execute("UPDATE staff SET active=1 WHERE id=?", (sid,))
        if not had:
            A.log("lecturer added (quick)", detail=name)
        db().commit()
        return jsonify(ok=True, id=sid, name=name, existed=bool(had))
