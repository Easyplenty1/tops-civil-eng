"""Comments on a result (v2.9).

The HOD (and the Admin) write to the lecturer directly on a result and the lecturer replies.
The Examiner can READ every conversation but not write in other people's
(when they submit their OWN results they talk with the HOD like any lecturer).
"""
SCHEMA = """
CREATE TABLE IF NOT EXISTS result_comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sheet_id INTEGER NOT NULL REFERENCES sheets(id) ON DELETE CASCADE,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    body TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'comment',      -- comment | return | approve | pullback
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_rc_sheet ON result_comments(sheet_id);
CREATE TABLE IF NOT EXISTS comment_reads (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    sheet_id INTEGER NOT NULL REFERENCES sheets(id) ON DELETE CASCADE,
    last_id INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, sheet_id)
);
"""


def can_post(u, s):
    """Owner of the result, the HOD, or the Admin (the Admin can do everything the HOD does)."""
    return bool(u) and (s["owner_id"] == u["id"] or u["role"] in ("hod", "admin"))


def can_read(u, s):
    return bool(u) and (s["owner_id"] == u["id"] or u["role"] in ("hod", "examiner", "admin"))


def add(con, sheet_id, user_id, body, kind="comment", when=None):
    from datetime import datetime
    con.execute("INSERT INTO result_comments(sheet_id, user_id, body, kind, created_at) VALUES(?,?,?,?,?)",
                (sheet_id, user_id, body.strip()[:4000], kind, when or datetime.now().strftime("%Y-%m-%d %H:%M:%S")))


def thread(con, sheet_id):
    return con.execute(
        "SELECT c.*, u.full_name, u.role, u.username FROM result_comments c LEFT JOIN users u ON u.id=c.user_id"
        " WHERE c.sheet_id=? ORDER BY c.id", (sheet_id,)).fetchall()


def thread_view(con, sheet_id, me_id):
    """v3.5: the thread with chat indicators — is_new (not read by me before this visit) and
    seen_by (who else has read MY message: ✓ sent, ✓✓ seen)."""
    rows = [dict(r) for r in thread(con, sheet_id)]
    r = con.execute("SELECT last_id FROM comment_reads WHERE user_id=? AND sheet_id=?", (me_id, sheet_id)).fetchone()
    prev = r[0] if r else 0
    reads = con.execute("SELECT r.user_id, r.last_id, u.full_name FROM comment_reads r JOIN users u ON u.id=r.user_id"
                        " WHERE r.sheet_id=?", (sheet_id,)).fetchall()
    first_new = True
    for c in rows:
        c["is_new"] = c["id"] > prev and c["user_id"] != me_id and not c.get("deleted_at")
        c["first_new"] = c["is_new"] and first_new
        if c["is_new"]:
            first_new = False
        c["seen_by"] = [x["full_name"] for x in reads if x["user_id"] != c["user_id"] and x["last_id"] >= c["id"]]
    return rows


def mark_read(con, user_id, sheet_id):
    r = con.execute("SELECT MAX(id) FROM result_comments WHERE sheet_id=?", (sheet_id,)).fetchone()[0] or 0
    con.execute("INSERT INTO comment_reads(user_id, sheet_id, last_id) VALUES(?,?,?)"
                " ON CONFLICT(user_id, sheet_id) DO UPDATE SET last_id=MAX(last_id, excluded.last_id)",
                (user_id, sheet_id, r))


def _scope(u):
    """SQL filter for the threads a user follows (owner: own results; HOD: all results)."""
    if u["role"] == "admin":
        return "1=1", ()
    if u["role"] == "hod":
        return "(s.owner_id=? OR s.status<>'DRAFT')", (u["id"],)
    return "s.owner_id=?", (u["id"],)


def unread_count(con, u):
    if not u or u["role"] not in ("hod", "lecturer", "coordinator", "examiner", "admin"):
        return 0
    where, args = _scope(u)
    return con.execute(
        "SELECT COUNT(*) FROM result_comments c JOIN sheets s ON s.id=c.sheet_id"
        " LEFT JOIN comment_reads r ON r.sheet_id=c.sheet_id AND r.user_id=?"
        f" WHERE {where} AND COALESCE(c.user_id,0)<>? AND c.id>COALESCE(r.last_id,0) AND c.deleted_at IS NULL",
        (u["id"], *args, u["id"])).fetchone()[0]


def register(A):
    from flask import abort, flash, redirect, render_template, request, url_for

    app, db = A.app, A.db
    con = A.connect()
    con.executescript(SCHEMA)
    cols = {r[1] for r in con.execute("PRAGMA table_info(result_comments)")}
    for c in ("edited_at", "deleted_at"):                # v3.5: edit / delete your own comment
        if c not in cols:
            con.execute(f"ALTER TABLE result_comments ADD COLUMN {c} TEXT")
    con.commit()
    con.close()

    @app.route("/sheet/<int:sheet_id>/comment", methods=["POST"])
    @A.login_required
    def sheet_comment(sheet_id):
        s = A.get_sheet(sheet_id)
        u = A.current_user()
        if not can_post(u, s):
            abort(403)
        body = request.form.get("body", "").strip()
        if not body:
            flash("Type your comment first.", "warn")
        else:
            add(db(), sheet_id, u["id"], body)
            mark_read(db(), u["id"], sheet_id)
            A.log("comment", sheet_id, body[:120])
            A.notify_event("comment", sheet=s, user=u)
            db().commit()
            flash("Comment sent." if s["owner_id"] != u["id"] else "Reply sent.", "ok")
        if (request.form.get("back") or "").startswith("/"):            # 3.0 Nov: from Results collation
            return redirect(request.form["back"])
        return redirect(url_for("sheet_view", sheet_id=sheet_id, tab=request.form.get("tab") or None) + "#comments")

    def own_comment(cid):
        c = db().execute("SELECT * FROM result_comments WHERE id=?", (cid,)).fetchone()
        if not c:
            abort(404)
        u = A.current_user()
        if c["user_id"] != u["id"] or c["deleted_at"]:
            abort(403)                                   # only the writer, and not after deleting
        return c

    @app.route("/comment/<int:cid>/edit", methods=["POST"])
    @A.login_required
    def comment_edit(cid):
        c = own_comment(cid)
        body = request.form.get("body", "").strip()
        if not body:
            flash("A comment cannot be empty — use Delete to remove it.", "warn")
        elif body != c["body"]:
            from datetime import datetime
            db().execute("UPDATE result_comments SET body=?, edited_at=? WHERE id=?",
                         (body[:4000], datetime.now().strftime("%Y-%m-%d %H:%M:%S"), cid))
            A.log("comment edited", c["sheet_id"], body[:120])
            db().commit()
            flash("Comment edited.", "ok")
        return redirect(url_for("sheet_view", sheet_id=c["sheet_id"], tab=request.form.get("tab") or None)
                        + f"#cm{cid}")

    @app.route("/comment/<int:cid>/delete", methods=["POST"])
    @A.login_required
    def comment_delete(cid):
        c = own_comment(cid)
        from datetime import datetime
        db().execute("UPDATE result_comments SET body='', deleted_at=? WHERE id=?",
                     (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), cid))
        A.log("comment deleted", c["sheet_id"], "")
        db().commit()
        flash("Comment deleted.", "warn")
        return redirect(url_for("sheet_view", sheet_id=c["sheet_id"], tab=request.form.get("tab") or None)
                        + "#comments")

    @app.route("/comments")
    @A.login_required
    def comments_page():
        u = A.current_user()
        if u["role"] in ("examiner", "admin", "hod"):
            where, args = "1=1" + A.sheet_scope(u), ()          # see everything sent to them
        else:
            where, args = _scope(u)
        rows = db().execute(
            "SELECT s.id, s.course_code, s.course_title, s.level, s.session, s.semester, s.status,"
            " o.full_name AS owner_name, COUNT(c.id) AS n, MAX(c.id) AS last_id, MAX(c.created_at) AS last_at,"
            " COALESCE(r.last_id,0) AS seen"
            " FROM result_comments c JOIN sheets s ON s.id=c.sheet_id JOIN users o ON o.id=s.owner_id"
            " LEFT JOIN comment_reads r ON r.sheet_id=s.id AND r.user_id=?"
            f" WHERE {where} GROUP BY s.id ORDER BY last_id DESC", (u["id"], *args)).fetchall()
        last = {}
        for r in rows:
            last[r["id"]] = db().execute(
                "SELECT c.body, c.kind, c.user_id, c.deleted_at, c.edited_at, u.full_name FROM result_comments c LEFT JOIN users u"
                " ON u.id=c.user_id WHERE c.id=?", (r["last_id"],)).fetchone()
        return render_template("comments.html", rows=rows, last=last)
