"""Cancel sending (3.0 Dec): a result or exam paper sent to the HOD can be taken back by the lecturer
as long as the HOD (or the Examiner / the person who looks after the app) has not opened it yet.

* The first time a reviewer opens or exports something that was sent, the time is kept (seen_at).
* "Seen" means seen after the last sending, so a result returned and sent again can be cancelled again.
* Cancelling puts it back to Draft, exactly as before it was sent.
"""
from datetime import datetime

TABLES = {"sheet": "sheets", "theory": "exam_papers", "cbt": "cbt_papers"}
WATCH = {"sheet_view": ("sheet", "sheet_id"), "sheet_export": ("sheet", "sheet_id"),
         "exam_edit": ("theory", "pid"), "exam_export": ("theory", "pid"),
         "cbt_edit": ("cbt", "pid"), "cbt_export": ("cbt", "pid")}
REVIEW = ("admin", "hod", "examiner")
LABEL = {"sheet": "result", "theory": "theory questions", "cbt": "CBT questions"}


def _has_table(con, tbl):
    return bool(con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tbl,)).fetchone())


def migrate(con):
    for tbl in TABLES.values():
        if _has_table(con, tbl) and "seen_at" not in {r[1] for r in con.execute(f"PRAGMA table_info({tbl})")}:
            con.execute(f"ALTER TABLE {tbl} ADD COLUMN seen_at TEXT")
    con.commit()


def seen(row):
    """True when a reviewer has opened it since it was last sent."""
    try:
        s, sub = row["seen_at"], row["submitted_at"]
    except (KeyError, IndexError):
        return False
    return bool(s) and (not sub or s >= sub)


def register(A):
    from flask import flash, redirect, request, url_for

    app, db, now, log = A.app, A.db, A.now, A.log
    con = A.connect()
    migrate(con)
    con.close()

    def ensure():
        try:
            migrate(db())
        except Exception:                                    # noqa: BLE001
            pass

    @app.before_request
    def _mark_seen():
        ep = request.endpoint
        if ep not in WATCH or request.method != "GET":
            return
        u = A.current_user()
        if not u or u["role"] not in REVIEW:
            return
        kind, arg = WATCH[ep]
        rid = (request.view_args or {}).get(arg)
        if not rid:
            return
        tbl = TABLES[kind]
        try:
            ensure()
            db().execute(f"UPDATE {tbl} SET seen_at=? WHERE id=? AND owner_id<>? AND status IN ('SUBMITTED','APPROVED')"
                         " AND (seen_at IS NULL OR (submitted_at IS NOT NULL AND seen_at < submitted_at))",
                         (now(), rid, u["id"]))
            db().commit()
        except Exception:                                    # noqa: BLE001 - never stops the page
            pass

    def waiting(kind, r):
        """Sent and still waiting: a sent result is final at once (approved by itself, no reviewer yet, not released);
        an exam paper is SUBMITTED."""
        try:
            if kind == "sheet":
                return (r["status"] == "SUBMITTED" or (r["status"] == "APPROVED" and not r["reviewed_by"])) \
                    and not r["released_at"]
            return r["status"] == "SUBMITTED"
        except (KeyError, IndexError):
            return False

    def can(kind, r):
        return waiting(kind, r) and not seen(r)

    def cancel(u, kind, rid):
        """-> (ok, message)"""
        if kind not in TABLES:
            return False, "Unknown item."
        tbl = TABLES[kind]
        ensure()
        try:
            r = db().execute(f"SELECT * FROM {tbl} WHERE id=?", (int(rid),)).fetchone()
        except Exception:                                    # noqa: BLE001
            r = None
        if not r or r["owner_id"] != u["id"]:
            return False, "That is not yours to cancel."
        name = f"{r['course_code'] if kind == 'sheet' else r['code']} {LABEL[kind]}"
        if not waiting(kind, r):
            if kind == "sheet" and r["status"] == "APPROVED" and r["released_at"]:
                return False, f"{name} is already released to the students: use Correct and resend."
            return False, (f"{name} is already approved: ask the HOD to return it to you." if r["status"] == "APPROVED"
                           else f"{name} is not waiting for the HOD (it is {r['status'].lower()}).")
        if seen(r):
            when = (r["seen_at"] or "")[:16]
            return False, f"The HOD has already opened {name} ({when}): ask the HOD to return it to you."
        sub = r["submitted_at"] or ""
        if kind == "sheet":
            db().execute("UPDATE sheets SET status='DRAFT', submitted_at=NULL, reviewed_at=NULL, reviewed_by=NULL,"
                         " seen_at=NULL, updated_at=? WHERE id=?", (now(), r["id"]))
            if sub:                                          # the earlier result this one replaced counts again
                db().execute("UPDATE sheets SET status='APPROVED', note='', updated_at=? WHERE status='REPLACED'"
                             " AND note=? AND owner_id=? AND session=? AND semester=? AND level=?"
                             " AND REPLACE(UPPER(course_code),' ','')=?",
                             (now(), f"Replaced by the result sent on {sub[:16]}", r["owner_id"], r["session"],
                              r["semester"], r["level"], (r["course_code"] or "").upper().replace(" ", "")))
            keep = getattr(A, "keep_student_results", None)
            if keep:
                try:
                    keep(r["session"], r["semester"])
                except Exception:                            # noqa: BLE001
                    pass
        else:
            db().execute(f"UPDATE {tbl} SET status='DRAFT', submitted_at=NULL, seen_at=NULL, updated_at=? WHERE id=?",
                         (now(), r["id"]))
        log("cancel sending", r["id"] if kind == "sheet" else None, name)
        db().commit()
        return True, f"↩ {name}: sending cancelled. It is a Draft again; change it and send it when ready."

    A.unsend_cancel, A.unsend_seen, A.unsend_can = cancel, seen, can

    @app.route("/unsend/<kind>/<int:rid>", methods=["POST"])
    @A.login_required
    def unsend(kind, rid):
        ok, msg = cancel(A.current_user(), kind, rid)
        flash(msg, "ok" if ok else "error")
        if kind == "sheet":
            return redirect(request.form.get("next") or url_for("sheet_view", sheet_id=rid))
        return redirect(request.form.get("next") or url_for("exam_edit" if kind == "theory" else "cbt_edit", pid=rid))

    @app.context_processor
    def _unsend_ctx():
        def can_unsend(row, kind=None):
            try:
                k = kind or ("sheet" if "course_code" in row.keys() else "theory")
                return can(k, row) and row["owner_id"] == (A.current_user() or {})["id"]
            except Exception:                                # noqa: BLE001
                return False

        def seen_when(row):
            try:
                return (row["seen_at"] or "")[:16] if seen(row) else ""
            except Exception:                                # noqa: BLE001
                return ""
        return {"can_unsend": can_unsend, "seen_when": seen_when, "now_dt": datetime.now}
