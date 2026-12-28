"""v3.7 — ⚙ Features: the Admin turns each feature on or off. When a feature is off its buttons and pages disappear
for everybody (staff and students); nothing saved is deleted, so turning it on again brings everything back."""
FEATURES = [
    ("notes", "🔔 Notifications", "The bell for staff and students: result sent, comments, tests, replies, reminders."),
    ("deadlines", "📅 Result deadlines & reminders", "Due date for results, In draft / Not started / Late in Received "
                                                    "results, and the Remind button."),
    ("verify", "🔳 QR verification on printouts", "A QR code on printed results and transcripts; scanning it shows "
                                                  "the real scores from the app."),
    ("complaints", "⚑ Student result complaints", "Students report a problem with a score; the lecturer and HOD reply."),
    ("materials", "📚 Course materials", "Lecturers upload notes, slides and past questions for their classes."),
    ("assign", "📝 Assignments", "Lecturers set assignments; students upload their work; marks can go into CA."),
    ("charts", "📈 Charts for the HOD", "Pass rate per course, lecturer and level, and session against session."),
    ("live", "📍 Live class (attendance & test)", "Live attendance with QR and live tests on phones."),
]
# endpoint name starts with -> feature
PREFIX = [("live_", "live"), ("stu_live", "live"), ("stu_att", "live"), ("stu_test", "live"),
          ("sheet_live_tests", "live"), ("notes_", "notes"), ("stu_notes", "notes"), ("note_go", "notes"),
          ("inbox_due", "deadlines"), ("inbox_remind", "deadlines"), ("verify_", "verify"),
          ("complaint", "complaints"), ("stu_complain", "complaints"), ("mat_", "materials"), ("stu_mat", "materials"),
          ("asg_", "assign"), ("stu_asg", "assign"), ("charts_", "charts")]


def register(A):
    from flask import abort, flash, redirect, render_template, request, url_for

    app, db = A.app, A.db

    def on(key):
        return A.setting("feat_" + key) != "0"            # on unless the Admin turned it off

    A.feature_on = on
    app.add_template_global(on, "feat")

    @app.before_request
    def feature_gate():
        ep = request.endpoint or ""
        for p, key in PREFIX:
            if ep.startswith(p) and not on(key):
                if ep.startswith(("stu_", "s_")):
                    flash("That is not available now.", "warn")
                    return redirect(url_for("student_home"))
                if ep.startswith("verify_"):
                    abort(404)
                flash("That feature is turned off.", "warn")
                return redirect(url_for("dashboard"))
        return None

    @app.route("/features", methods=["GET", "POST"])
    @A.login_required
    def features_page():
        u = A.current_user()
        if u["role"] != "admin":
            abort(403)
        if request.method == "POST":
            db().execute("INSERT OR REPLACE INTO settings(key, value) VALUES('verify_base', ?)",
                         ((request.form.get("verify_base") or "").strip()[:120],))
            try:                                         # v4.9: ⏱ sign out after N seconds without use (0 = never)
                idle_s = max(0, min(86400, int(float(request.form.get("idle_logout") or 0))))
            except ValueError:
                idle_s = 65
            db().execute("INSERT OR REPLACE INTO settings(key, value) VALUES('idle_logout', ?)", (str(idle_s),))
            for key, _t, _d in FEATURES:
                db().execute("INSERT OR REPLACE INTO settings(key, value) VALUES(?,?)",
                             ("feat_" + key, "1" if request.form.get(key) else "0"))
            from flask import g
            g.pop("_settings", None)
            A.log("features", None, ", ".join(k for k, _t, _d in FEATURES if request.form.get(k)) or "all off")
            db().commit()
            flash("Saved. Features that are off are hidden from everybody.", "ok")
            return redirect(url_for("features_page"))
        return render_template("features.html", items=[(k, t, d, on(k)) for k, t, d in FEATURES],
                               verify_base=A.setting("verify_base") or "", idle_s=A.idle_limit(),
                               lan=(A.lan_addresses() or ["<this PC>"])[0], port=A.PORT)
