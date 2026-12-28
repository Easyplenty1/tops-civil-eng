"""2.0 Personal edition: the same app for ONE person (the Admin) on ONE PC.

* Only the Admin signs in. No other staff accounts, no students, no lecturer sign-up.
* Nothing is shared: the app answers only on this PC (http://localhost:5000), not on Wi-Fi, phones or hotspots.
* A result is made final by the Admin himself ("✔ Make it final"); no HOD, Examiner or Coordinator.
* The pages that need other people are hidden and closed. Everything else, the AI included, works as in 3.0.
* Its own data folder (C:\\TOPS_Personal_Data), so it never mixes with the department app (3.0).
Switched on by the file personal_edition.txt next to the app (the 2.0 build kit puts it there).
"""
from flask import flash, redirect, request, session, url_for

# pages that need other people (closed in the Personal edition)
CLOSED = {
    "register", "connect_page", "network_page", "users", "staff_quick", "comments_page", "comment_edit",
    "comment_delete", "complaint_list", "complaint_view", "class_hub", "my_classes", "my_class_course", "live_hub",
    "projects", "projects_allocate", "projects_export", "projects_import", "projects_import_confirm", "projects_meta",
    "projects_respond", "projects_save", "reuse_projects", "topics_page", "topics_export", "topic_send",
    "topic_bank_save", "topic_bank_upload", "students_page", "students_export", "check", "departments",
    "dept_switch", "dept_guest", "features_page", "adverts_page", "collation", "collation_report", "inbox",
    "inbox_due", "inbox_remind", "exam_collation", "exam_collation_cbt", "exam_collation_due",
    "exam_collation_export", "exam_collation_report", "own_backup_email", "hod_backup_email", "results_release",
    "notes_page", "pk_setup", "pk_trust", "pk_ca", "pk_reg_begin", "pk_reg_finish", "pk_login_begin",
    "pk_login_finish", "pk_remove", "pk_later", "local_control", "semres_send",
    "req_new", "req_view", "req_file", "wa_people", "wa_numbers", "prac_tell", "ai_keys", "phone_page", "phone_draft",
}
CLOSED_PREFIX = ("stu_", "live_", "asg_", "student_home", "student_logout", "student_forgot", "student_profile",
                 "student_password", "student_passport", "student_doc", "student_delete_files")
OPEN_ALWAYS = {"static", "login", "logout", "logo", "ping", "idle_out", "forgot", "First"}

# wording on the screens: no HOD to send to, no students to release to
WORDS = [
    ("return confirm('Send this result to the HOD? It is final once sent and the students will see it. If you sent"
     " this course before, this one replaces it.')",
     "return confirm('Make this result final? If you made this course final before, this one replaces it.')"),
    ("📤 Send to HOD", "✔ Make it final"),
    ("Sending gives the HOD, Examiner and Admin your result, signed with your signature. It is final — no approval"
     " is needed. The students see it when the HOD or Admin releases it.",
     "Making it final signs it with your signature and puts it in the Broadsheet, Reports and Success Failure Rate."),
    ("🔒 The students will see it when the HOD or Admin releases it.", ""),
    (" The students will see it when the HOD or Admin releases it.", ""),
    ("Sent to the HOD. It is final.", "✔ Final."),
    ("<b>Sent to the HOD</b>", "<b>Made final</b>"),
    ("Sent to the HOD", "Final"),
    ("Sent to HOD", "Final"),
    ("is needed to send to the HOD", "is needed to make it final"),
    ("The HOD needs the complete result", "A final result must be complete"),
    ("Not sent: the HOD must get everything —", "Not final yet: a final result needs everything:"),
    ("press <b>✏ Correct and resend</b>", "press <b>✏ Correct it</b>"),
    ("Correct and resend", "Correct it"),
    ("a copy opens for you; when you send it, it replaces this one", "a copy opens for you; when you make it final, it replaces this one"),
    ("It is final. It is final.", "It is final."),
]


def register(A):
    import persist

    app = A.app
    on = persist.is_personal(A.BASE_DIR)
    A.PERSONAL = on
    app.add_template_global(on, "personal")
    if not on:
        return

    def closed(ep):
        return ep and ep not in OPEN_ALWAYS and (ep in CLOSED or ep.startswith(CLOSED_PREFIX))

    @app.before_request
    def _personal_only():
        ep = request.endpoint or ""
        if session.get("student") or session.get("stu_id"):          # no students in the Personal edition
            session.clear()
            return redirect(url_for("login"))
        if closed(ep):
            if session.get("uid"):
                flash("That part needs other people, so it is not in TOPS Result Web Personal.", "warn")
                return redirect(url_for("dashboard"))
            return redirect(url_for("login"))
        u = A.current_user() if session.get("uid") else None
        if u is not None and u["role"] != "admin":                     # just one login: the Admin
            session.clear()
            flash("TOPS Result Web Personal has just one login: the Admin.", "error")
            return redirect(url_for("login"))
        return None

    @app.after_request
    def _personal_words(resp):
        try:
            if resp.mimetype == "text/html" and not resp.direct_passthrough:
                t = resp.get_data(as_text=True)
                if "HOD" in t or "resend" in t:
                    for a, b in WORDS:
                        t = t.replace(a, b)
                    resp.set_data(t)
        except Exception:                                               # noqa: BLE001
            pass
        return resp
