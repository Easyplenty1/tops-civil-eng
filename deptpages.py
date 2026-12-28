"""3.0 (Nov): 🏛 Departments: the Admin's page, the department switcher, finding the right department at sign-in,
and the limits for a lecturer of another department (service course). See depts.py."""
import os
import shutil
import time

import depts


def register(A):
    from flask import abort, flash, g, jsonify, redirect, render_template, request, session, url_for

    app, db = A.app, A.db

    # ------------------------------------------------- settings of the whole app ---
    def gsetting(key, default=""):
        """A setting that is the same for every department (fingerprint / face, the certificate)."""
        cache = g.get("_gsettings")
        if cache is None:
            try:
                con = depts.raw(depts.MAIN)
                cache = {r[0]: r[1] for r in con.execute("SELECT key, value FROM settings")}
                con.close()
            except Exception:                                  # noqa: BLE001
                cache = {}
            g._gsettings = cache
        return cache.get(key, A.DEFAULT_SETTINGS.get(key, default))

    def set_gsetting(key, value):
        con = depts.raw(depts.MAIN)
        con.execute("INSERT OR REPLACE INTO settings(key, value) VALUES(?, ?)", (key, value))
        con.commit()
        con.close()
        g.pop("_gsettings", None)

    A.gsetting, A.set_gsetting = gsetting, set_gsetting

    # ------------------------------------------------- the right department first ---
    def norm(m):
        return "".join((m or "").upper().split())

    def route_request():
        """Before signing in: work in the department of the person (by username / matric number / passkey)."""
        ep = request.endpoint or ""
        f = request.form
        k = None
        if ep == "login" and request.method == "POST":
            un = (f.get("username") or "").strip()
            k = depts.find_staff(un)
            if not k:
                places = depts.find_students(un)
                if len(places) > 1:                          # the same number in two departments: the password says
                    from werkzeug.security import check_password_hash
                    for p in places:
                        con = depts.raw(p)
                        r = con.execute("SELECT password_hash FROM student_auth WHERE UPPER(matric)=?",
                                        (norm(un),)).fetchone()
                        con.close()
                        if r and check_password_hash(r[0], f.get("password") or ""):
                            k = p
                            break
                k = k or (places[0] if places else None)
        elif ep == "forgot":
            un = (f.get("username") or request.args.get("username") or "").strip()
            k = depts.find_staff(un) or next(iter(depts.find_students(un)), None)
        elif ep == "student_forgot" and request.method == "POST":
            k = next(iter(depts.find_students(f.get("matric"))), None)
        elif ep == "register" and request.method == "POST":
            k = f.get("dept") if f.get("dept") in depts.keys(active_only=True) else None
        elif ep == "pk_login_finish":
            import json
            try:
                d = json.loads(f.get("data") or "{}")
            except ValueError:
                d = {}
            cid = str(d.get("rawId") or d.get("id") or "")
            k = depts.find_value("passkeys", "cred_id", cid) if cid else None
        if k:
            e = depts.entry(k) or {}
            if not e.get("active", True):
                flash(f"{depts.name_of(k)} is closed for now. Ask the Admin.", "error")
                return redirect(url_for("login"))
            g.dept_force = k
        return None

    def keep_in_place():
        """Signed in: stay in the right department; check that a place in another department is still allowed."""
        if not (session.get("uid") or session.get("student")):
            return None
        if "dept" not in session:                             # signed in before departments existed
            session["dept"] = depts.MAIN
        if session.get("uid") and session.get("uname") and session.get("home") and \
                session["dept"] != session["home"]:
            now = int(time.time())
            if now - session.get("home_ok", 0) > 60:
                try:
                    con = depts.raw(session["home"])
                    r = con.execute("SELECT role FROM users WHERE username=? AND COALESCE(guest_of,'')=''"
                                    " AND COALESCE(status,'active')='active'", (session["uname"],)).fetchone()
                    con.close()
                except Exception:                              # noqa: BLE001
                    r = None
                if not r:
                    session.clear()
                    flash("Your account is no longer active. Sign in again.", "warn")
                    return redirect(url_for("login"))
                session["home_ok"] = now
        u = A.current_user()
        if u and u["guest_of"] and u["role"] != "admin":
            ep = request.endpoint or ""
            if ep in depts.GUEST_BLOCK or ep.startswith(tuple(p for p in depts.GUEST_BLOCK if p.endswith("_"))):
                flash(f"In {depts.name_of(depts.current())} you work on your allocated course(s) only.", "warn")
                return redirect(url_for("dashboard"))
        return None

    @app.before_request
    def dept_first():
        if request.endpoint in (None, "static"):
            return None
        return route_request() or keep_in_place()

    # run before every other check of the app (they read the database)
    funcs = app.before_request_funcs.setdefault(None, [])
    funcs.remove(dept_first)
    funcs.insert(0, dept_first)

    # ----------------------------------------------------------- the top bar ---
    def my_places():
        if not session.get("uid"):
            return []
        u = A.current_user()
        if not u:
            return []
        if "dlist" not in session:
            home = session.get("home") or depts.current()
            role = u["role"]
            if u["guest_of"] and role == "admin":
                try:
                    con = depts.raw(home)
                    r = con.execute("SELECT role FROM users WHERE username=?", (u["username"],)).fetchone()
                    con.close()
                    role = r[0] if r else "lecturer"
                except Exception:                              # noqa: BLE001
                    role = "lecturer"
            session["dlist"] = depts.places_of(u["username"], role, home)
        return [{"key": k, "short": depts.short_of(k), "name": depts.name_of(k), "home": k == session.get("home"),
                 "on": k == depts.current()} for k in session["dlist"] if depts.entry(k)]

    @app.context_processor
    def _dept_ctx():
        u = A.current_user() if session.get("uid") else None
        many = len(depts.keys()) > 1
        return {"dept_places": my_places() if u and many else [], "dept_many": many,
                "dept_short": depts.short_of(depts.current()) if many else "",
                "is_guest": bool(u and u["guest_of"] and u["role"] != "admin"),
                "reg_depts": [{"key": k, "name": depts.name_of(k)} for k in depts.keys(active_only=True)]
                if many and request.endpoint == "register" else []}

    @app.route("/dept/switch", methods=["POST"])
    @A.login_required
    def dept_switch():
        u = A.current_user()
        to = request.form.get("to") or ""
        session.pop("dlist", None)
        if to not in [p["key"] for p in my_places()]:
            abort(403)
        home = session.get("home") or depts.current()
        with depts.use(to):
            r = db().execute("SELECT * FROM users WHERE username=?", (u["username"],)).fetchone()
            if (not r or (r["status"] or "active") != "active") and to != home:
                if u["role"] == "admin":                       # the Admin has a place in every department
                    src = depts.raw(home)
                    hu = src.execute("SELECT * FROM users WHERE username=?", (u["username"],)).fetchone()
                    src.close()
                    depts.add_guest_row(db(), hu, home, "admin", A.now())
                    db().commit()
                    r = db().execute("SELECT * FROM users WHERE username=?", (u["username"],)).fetchone()
                else:
                    abort(403)
            uid = r["id"]
            A.log("switched department", None, f"to {depts.name_of(to)}")
        session["dept"], session["uid"] = to, uid
        session.pop("home_ok", None)
        g.pop("user", None)
        flash(f"🏛 You are now in {depts.name_of(to)}.", "ok")
        return redirect(url_for("dashboard"))

    # ----------------------------------------------------- 🏛 the Admin's page ---
    @app.route("/departments", methods=["GET", "POST"])
    @A.roles_required("admin")
    def departments():
        if request.method == "POST":
            f = request.form
            act = f.get("act")
            k = f.get("key") or ""
            reg = depts.registry()
            e = depts.entry(k)
            if act == "create":
                name = " ".join((f.get("name") or "").split())
                short = " ".join((f.get("short") or "").split()).upper()
                if len(name) < 4 or not short:
                    flash("Type the department's full name (e.g. Department of Electrical Engineering) and a short"
                          " name (e.g. EEE).", "error")
                    return redirect(url_for("departments"))
                if any(depts.name_of(x).lower() == name.lower() for x in depts.keys()):
                    flash(f"{name} is already there.", "error")
                    return redirect(url_for("departments"))
                logo = request.files.get("logo")
                tmp = None
                if logo and logo.filename:
                    tmp = os.path.join(A.ROOT_DIR, "departments", f"_logo_{int(time.time())}.png")
                    try:
                        A.save_image(logo, tmp, max_w=400, trim=True)
                    except ValueError as exc:
                        flash(str(exc), "error")
                        tmp = None
                new = depts.create(name, short, logo_from=tmp, now_text=A.now(), defaults=A.DEFAULT_SETTINGS)
                if tmp and os.path.exists(tmp):
                    os.remove(tmp)
                if f.get("institution"):
                    con = depts.raw(new)
                    con.execute("INSERT OR REPLACE INTO settings(key, value) VALUES('institution', ?)",
                                (f.get("institution").strip(),))
                    con.commit()
                    con.close()
                A.log("department created", None, f"{name} ({short})")
                flash(f"🏛 {name} created, with its own students, courses, staff, results and files. Open it, then"
                      " add its HOD, Examiner and lecturers in Staff accounts, and its letterhead and logo in"
                      " Settings.", "ok")
            elif not e:
                abort(404)
            elif act == "default":
                reg["default"] = k
                depts.save_registry(reg)
                flash(f"✔ {depts.name_of(k)} is now the default department: the sign-in page shows it.", "ok")
            elif act == "rename":
                name = " ".join((f.get("name") or "").split())
                short = " ".join((f.get("short") or "").split()).upper()[:12]
                if len(name) >= 4:
                    con = depts.raw(k)
                    con.execute("INSERT OR REPLACE INTO settings(key, value) VALUES('department', ?)", (name,))
                    con.commit()
                    con.close()
                for d in reg["list"]:
                    if d["key"] == k and short:
                        d["short"] = short
                depts.save_registry(reg)
                flash(f"✔ Saved: {name or depts.name_of(k)}.", "ok")
            elif act == "active":
                if k == depts.MAIN or k == reg["default"]:
                    flash("The main and the default department cannot be closed.", "error")
                else:
                    for d in reg["list"]:
                        if d["key"] == k:
                            d["active"] = not d.get("active", True)
                    depts.save_registry(reg)
                    flash(f"{depts.name_of(k)} is now {'open' if depts.entry(k).get('active', True) else 'closed: its staff and students cannot sign in'}.",
                          "ok")
            elif act == "delete":
                c = depts.counts(k)
                if k == depts.MAIN or k == reg["default"] or c["staff"] > 1 or c["students"] or c["results"]:
                    flash("Only an empty department can be deleted (no staff besides the Admin, no students, no"
                          " results). Close it instead.", "error")
                else:
                    name = depts.name_of(k)
                    reg["list"] = [d for d in reg["list"] if d["key"] != k]
                    depts.save_registry(reg)
                    trash = os.path.join(A.ROOT_DIR, "departments", f"_deleted_{k}_{time.strftime('%Y%m%d%H%M%S')}")
                    try:
                        shutil.move(depts.dept_dir(k), trash)
                    except OSError:
                        pass
                    if session.get("dept") == k:
                        session["dept"] = session.get("home") or depts.MAIN
                    flash(f"🗑 {name} deleted (its folder was kept as {os.path.basename(trash)}).", "ok")
            db().commit()
            return redirect(url_for("departments"))
        reg = depts.registry()
        rows = []
        for d in reg["list"]:
            k = d["key"]
            rows.append(dict(d, name=depts.name_of(k), short=depts.short_of(k), default=k == reg["default"],
                             here=k == depts.current(), folder=depts.dept_dir(k), **depts.counts(k)))
        return render_template("departments.html", rows=rows, inst=A.setting("institution"))

    # ------------------------------------------- lecturers of other departments ---
    def other_lecturers():
        here = depts.current()
        out = []
        for k in depts.keys(active_only=True):
            if k == here:
                continue
            try:
                con = depts.raw(k)
                for r in con.execute("SELECT username, full_name, role FROM users WHERE COALESCE(guest_of,'')=''"
                                     " AND role<>'admin' AND COALESCE(status,'active')='active' ORDER BY full_name"):
                    out.append({"dept": k, "short": depts.short_of(k), "username": r[0], "full_name": r[1]})
                con.close()
            except Exception:                                  # noqa: BLE001
                continue
        return out

    def guests_here():
        return [dict(r, dept_name=depts.name_of(r["guest_of"])) for r in db().execute(
            "SELECT id, username, full_name, guest_of, status FROM users WHERE COALESCE(guest_of,'')<>''"
            " AND role<>'admin' ORDER BY full_name")]

    app.add_template_global(other_lecturers, "dept_other_lecturers")
    app.add_template_global(guests_here, "dept_guests")

    @app.route("/departments/guest", methods=["POST"])
    @A.login_required
    def dept_guest():
        u = A.current_user()
        if u["role"] not in ("admin", "hod", "examiner") or (u["guest_of"] and u["role"] != "admin"):
            abort(403)
        f = request.form
        if f.get("act") == "remove":
            r = db().execute("SELECT * FROM users WHERE id=? AND COALESCE(guest_of,'')<>'' AND role<>'admin'",
                             (int(f.get("id") or 0),)).fetchone()
            if r:
                db().execute("UPDATE users SET status='removed' WHERE id=?", (r["id"],))
                db().execute("UPDATE staff SET user_id=NULL, link_manual=0 WHERE user_id=?", (r["id"],))
                A.log("service lecturer removed", None, r["full_name"])
                flash(f"{r['full_name']} can no longer open this department. Results he already sent stay.", "ok")
        else:
            k, _, un = (f.get("who") or "").partition("|")
            if k not in depts.keys(active_only=True) or k == depts.current():
                abort(400)
            con = depts.raw(k)
            src = con.execute("SELECT * FROM users WHERE username=? AND COALESCE(guest_of,'')=''", (un,)).fetchone()
            con.close()
            if not src:
                abort(404)
            gid = depts.add_guest_row(db(), src, k, "lecturer", A.now())
            st = db().execute("SELECT id FROM staff WHERE LOWER(name)=LOWER(?)", (src["full_name"],)).fetchone()
            if st:
                db().execute("UPDATE staff SET user_id=?, link_manual=1, active=1 WHERE id=?", (gid, st["id"]))
            else:
                pos = (db().execute("SELECT COALESCE(MAX(pos), 0) FROM staff").fetchone()[0] or 0) + 1
                db().execute("INSERT INTO staff(name, designation, user_id, active, pos, created_at, link_manual)"
                             " VALUES(?,?,?,1,?,?,1)", (src["full_name"], f"({depts.short_of(k)})", gid, pos, A.now()))
            A.log("service lecturer added", None, f"{src['full_name']} of {depts.name_of(k)}")
            flash(f"👥 {src['full_name']} ({depts.name_of(k)}) is on your Lecturers list. Allocate his course(s);"
                  " he opens this department from the top bar and sees only those courses. His results come to"
                  " you.", "ok")
        db().commit()
        return redirect(request.form.get("back") or url_for("staff_page"))
