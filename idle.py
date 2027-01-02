"""v4.9 — ⏱ Automatic sign-out after no use.

Anyone signed in (staff or student) who does nothing — no click, typing, scrolling or touch — is signed out after
65 seconds (the Admin can change it on the 🎚 Features page; 0 = never). The last 5 seconds show a countdown with
'Stay signed in'. Unsaved typing is kept in the browser and put back after signing in again.
Pages that are left open on purpose stay signed in while open: the attendance code board, the live test monitor,
📖 Teach on the projector and a student writing a live test.
The server checks too: if the browser was closed or the computer slept, the next visit asks to sign in again."""
import time

DEFAULT = 65
WARN = 5
KEEP_OPEN = {"live_att", "live_test", "mat_teach", "stu_test"}


def register(A):
    from flask import flash, jsonify, redirect, request, session, url_for

    app = A.app

    def limit():
        v = A.setting("idle_logout")
        try:
            return max(0, int(float(v))) if v not in (None, "") else DEFAULT
        except ValueError:
            return DEFAULT

    A.idle_limit = limit

    @app.context_processor
    def _idle():
        return {"idle_secs": limit(), "idle_warn": WARN, "idle_keep": request.endpoint in KEEP_OPEN,
                "idle_on": bool(session.get("uid") or session.get("student"))}

    @app.before_request
    def idle_check():
        if request.endpoint in (None, "static") or not (session.get("uid") or session.get("student")):
            return None
        lim = limit()
        now = int(time.time())
        seen = session.get("seen")
        # the browser counts the seconds; the server only catches a closed browser / a sleeping computer
        ep = request.endpoint or ""
        busy = ep in KEEP_OPEN or ep.startswith(("stu_test", "live_", "mat_teach", "mat_page", "mat_at"))
        if lim and seen and now - seen > lim + 45 and not busy \
                and ep not in ("logout", "student_logout", "idle_out"):
            staff = bool(session.get("uid"))
            if staff and getattr(A, "AUTO", None):
                A.AUTO.later("logout")
            session.clear()
            # the phone app's window sends X-Requested-With: its package name on every page, so only a real
            # background request (fetch / XMLHttpRequest, or one that asks for JSON) gets the short JSON answer
            xrw = (request.headers.get("X-Requested-With") or "").lower()
            if xrw in ("xmlhttprequest", "fetch") or request.accept_mimetypes.best == "application/json" \
                    or request.path.startswith("/api/"):
                return jsonify({"signed_out": True}), 401
            flash("You were signed out because the app was not used for a while. Sign in again.", "warn")
            return redirect(url_for("login"))
        session["seen"] = now
        return None

    @app.route("/idle-out")
    def idle_out():
        """The countdown ended: sign out (with the usual backup) and go to the sign-in page."""
        if session.get("uid") and getattr(A, "AUTO", None):
            A.AUTO.later("logout")
        session.clear()
        flash(f"You were signed out after {limit()} seconds without use. Sign in again — you go back to the same page"
              " and anything you were typing is put back.", "warn")
        back = request.args.get("back") or ""
        return redirect(url_for("login", next=back) if back.startswith("/") and not back.startswith("//")
                        else url_for("login"))
