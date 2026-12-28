"""RESET and STORAGE (v4.0).

Settings -> Reset (Admin only): clear the parts you tick — results, course allocation, time tables, projects,
curriculum, students, saved broadsheets, staff accounts, activity log — or everything. Type RESET to confirm.
A full backup is made automatically just before, so a reset can be undone from Backup & Restore.
The Easyplenty administrator account and the institution settings are always kept.

Settings -> Storage & files: every place the app keeps files, with its size, and a Delete for each file
or a whole area — automatic backups, curriculum PDFs, signatures, the logo, student passports and documents,
saved broadsheets and the temporary files left by uploads.
"""
import glob
import os
import shutil

GROUPS = [  # key, label, tables, folders inside the data folder
    ("results", "Results — result sheets, scores, folders, comments, approvals (results already released stay on the students' dashboards)",
     ["scores", "sheet_folders", "folders", "result_comments", "comment_reads", "bs_skip", "bs_final", "withdrawn",
      "sheets"], ["uploads"]),
    ("allocation", "Course allocation and the lecturers list", ["allocations", "alloc_meta", "staff"], []),
    ("timetable", "Time tables and venues", ["tt_slots", "tt_meta", "tt_venues"], []),
    ("projects", "Project supervision, allocation and topics",
     ["proj_members", "proj_supervisors", "proj_assign", "proj_rejects", "proj_groups", "proj_meta", "proj_topics",
      "topic_bank"], []),
    ("curriculum", "Curriculum and the NBTE PDFs", ["curriculum", "cur_docs"], ["curricula"]),
    ("students", "Students — register, portal accounts, details, passports, documents, changes, their released results",
     ["student_changes", "student_docs", "student_profile", "student_auth", "register", "student_results_saved",
      "result_release"],
     ["students"]),
    ("saved_bs", "Saved broadsheets", ["saved_broadsheets"], ["saved_broadsheets"]),
    ("staff", "Staff accounts (every account except Easyplenty) and their signatures", [], []),
    ("log", "Activity log", ["audit"], []),
]


def human(n):
    for u in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return f"{n:.0f} {u}" if u == "bytes" else f"{n:.1f} {u}"
        n /= 1024


def folder_size(p):
    if os.path.isfile(p):
        return os.path.getsize(p)
    return sum(os.path.getsize(os.path.join(r, f)) for r, _d, fs in os.walk(p) for f in fs if os.path.exists(os.path.join(r, f)))


def register(A):
    from flask import abort, flash, redirect, render_template, request, url_for

    app, db, now, log = A.app, A.db, A.now, A.log
    D = A.DATA_DIR

    def admin_only():
        u = A.current_user()
        if not u or u["role"] != "admin":
            abort(403)
        return u

    def has_table(t):
        return bool(db().execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone())

    @app.route("/settings/reset", methods=["POST"])
    @A.login_required
    def settings_reset():
        u = admin_only()
        f = request.form
        picked = [g for g in GROUPS if f.get("all") or f.get("g_" + g[0])]
        if not picked:
            flash("Tick what you want to clear.", "warn")
            return redirect(url_for("settings_page") + "#reset")
        if (f.get("confirm") or "").strip() != "RESET":
            flash("Type RESET (in capitals) in the box to confirm.", "error")
            return redirect(url_for("settings_page") + "#reset")
        try:
            name = A.AUTO.make("before_reset", force=True)
        except Exception as exc:                            # noqa: BLE001
            flash(f"The backup before the reset could not be made ({exc}) — nothing was cleared.", "error")
            return redirect(url_for("settings_page") + "#reset")
        con = db()
        cleared = []
        for key, label, tables, folders in picked:
            for t in tables:
                if has_table(t):
                    con.execute(f"DELETE FROM {t}")
            for fo in folders:
                p = os.path.join(D, fo)
                shutil.rmtree(p, ignore_errors=True)
                os.makedirs(p, exist_ok=True)
            if key == "staff":
                keep = {r[0] for r in con.execute("SELECT id FROM users WHERE username='Easyplenty' OR id=?", (u["id"],))}
                for r in con.execute("SELECT id FROM users").fetchall():
                    if r[0] not in keep:
                        sig = os.path.join(A.SIG_DIR, f"{r[0]}.png")
                        if os.path.exists(sig):
                            os.remove(sig)
                        con.execute("DELETE FROM users WHERE id=?", (r[0],))
            cleared.append(label.split(" — ")[0].split(" (")[0])
        for t in [t for g in picked for t in g[2]]:
            try:
                con.execute("DELETE FROM sqlite_sequence WHERE name=?", (t,))
            except Exception:                               # noqa: BLE001 - no sequence table yet
                pass
        log("RESET", detail="; ".join(cleared) + f" (backup {name})")
        con.commit()
        flash(f"🧹 Cleared: {', '.join(cleared)}. A backup was made just before ({name}) — restore it from Backup & "
              "Restore → Automatic backups if this was a mistake.", "ok")
        return redirect(url_for("settings_page") + "#reset")

    # ------------------------------------------------------------- storage ----
    def areas():
        out = []

        def files(pattern, base):
            res = []
            for p in sorted(glob.glob(os.path.join(D, pattern))):
                if os.path.isfile(p):
                    res.append({"rel": os.path.relpath(p, D).replace("\\", "/"), "name": os.path.relpath(p, os.path.join(D, base)),
                                "size": os.path.getsize(p)})
            return res
        out.append({"key": "auto_backups", "title": "Automatic backups", "ic": "💾",
                    "note": "kept automatically (the newest 20); delete old ones you do not need",
                    "files": sorted(files("auto_backups/*.zip", "auto_backups"), key=lambda x: x["name"], reverse=True)})
        cur = files("curricula/*.pdf", "curricula")
        used = {r[0] for r in db().execute("SELECT path FROM cur_docs")} if has_table("cur_docs") else set()
        for x in cur:
            x["note"] = "in use" if any(os.path.abspath(u) == os.path.abspath(os.path.join(D, x["rel"])) for u in used) else "not used"
        out.append({"key": "curricula", "title": "Curriculum PDFs", "ic": "📚",
                    "note": "the NBTE files behind the course-content downloads", "files": cur})
        names = {str(r["id"]): r["full_name"] for r in db().execute("SELECT id, full_name FROM users")}
        sig = files("signatures/*.png", "signatures")
        for x in sig:
            x["note"] = names.get(os.path.splitext(x["name"])[0], "account deleted")
        out.append({"key": "signatures", "title": "Signatures", "ic": "✍",
                    "note": "deleting one means that person must upload it again before signing", "files": sig})
        st = []
        for p in sorted(glob.glob(os.path.join(D, "students", "*"))):
            if os.path.isdir(p):
                st.append({"rel": os.path.relpath(p, D).replace("\\", "/"), "name": os.path.basename(p),
                           "size": folder_size(p), "note": f"{sum(len(fs) for _r, _d, fs in os.walk(p))} file(s)"})
        out.append({"key": "students", "title": "Student passports and documents", "ic": "🎓",
                    "note": "one folder per student", "files": st})
        out.append({"key": "saved_broadsheets", "title": "Saved broadsheets", "ic": "📜",
                    "note": "also listed (and deleted) on the Detail Result Sheet page",
                    "files": files("saved_broadsheets/*/*.*", "saved_broadsheets")})
        out.append({"key": "uploads", "title": "Temporary files from uploads", "ic": "🗃",
                    "note": "previews left behind by imports — safe to delete", "files": files("uploads/*", "uploads")})
        logo = files("logo.png", "")
        out.append({"key": "logo", "title": "Logo", "ic": "🏛", "note": "used on every printout", "files": logo})
        for a in out:
            a["total"] = sum(x["size"] for x in a["files"])
        return out

    def remove(rel):
        """Delete one stored file / student folder (only inside the data folder), keeping the database tidy."""
        p = os.path.abspath(os.path.join(D, rel))
        if not p.startswith(os.path.abspath(D) + os.sep) or not os.path.exists(p):
            return False
        top = rel.replace("\\", "/").split("/")[0]
        if top not in ("auto_backups", "curricula", "signatures", "students", "saved_broadsheets", "uploads", "logo.png"):
            return False
        if os.path.isdir(p):
            shutil.rmtree(p, ignore_errors=True)
        else:
            os.remove(p)
        if top == "curricula" and has_table("cur_docs"):
            for r in db().execute("SELECT id, path FROM cur_docs").fetchall():
                if os.path.abspath(r["path"]) == p:
                    db().execute("UPDATE curriculum SET doc_id=NULL WHERE doc_id=?", (r["id"],))
                    db().execute("DELETE FROM cur_docs WHERE id=?", (r["id"],))
        if top == "students" and has_table("student_docs"):
            db().execute("DELETE FROM student_docs WHERE matric=?", (os.path.basename(p),))
        if top == "saved_broadsheets" and has_table("saved_broadsheets"):
            sid = os.path.basename(os.path.dirname(p))
            if sid.isdigit() and not os.listdir(os.path.dirname(p)):
                db().execute("DELETE FROM saved_broadsheets WHERE id=?", (int(sid),))
                shutil.rmtree(os.path.dirname(p), ignore_errors=True)
        return True

    @app.route("/settings/storage", methods=["GET", "POST"])
    @A.login_required
    def storage_page():
        u = admin_only()
        if request.method == "POST":
            f = request.form
            n = 0
            if f.get("area"):
                a = next((x for x in areas() if x["key"] == f.get("area")), None)
                for x in (a or {}).get("files", []):
                    if f.get("area") == "curricula" and x.get("note") == "in use" and not f.get("force"):
                        continue
                    n += remove(x["rel"])
            else:
                for rel in f.getlist("rel"):
                    n += remove(rel)
            log("storage delete", detail=f"{n} item(s) by {u['username']}")
            db().commit()
            flash(f"🗑 {n} item(s) deleted." if n else "Nothing was deleted.", "ok" if n else "warn")
            return redirect(url_for("storage_page"))
        ar = areas()
        db_size = os.path.getsize(A.DB_PATH) if os.path.exists(A.DB_PATH) else 0
        return render_template("storage.html", areas=ar, human=human, data_dir=D, db_size=db_size,
                               total=sum(a["total"] for a in ar) + db_size, groups=GROUPS)

    app.add_template_global(GROUPS, "RESET_GROUPS")
