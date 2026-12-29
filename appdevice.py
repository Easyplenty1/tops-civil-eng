"""3.0 Online: fingerprint / face sign in inside the TOPS phone app.

The website's own fingerprint sign in (passkeys) does not work inside an app window on Android. In the phone app:
after a password sign in the app offers "Use fingerprint or face next time?". Yes keeps a private sign in key in the
app on that phone (the server keeps only its fingerprint, a hash). Next time the 🫆 on the sign in page asks the
phone for the fingerprint, face or PIN, and the key signs the person in. Removing the phone in My account stops it.
"""
import hashlib
import secrets

SCHEMA = """
CREATE TABLE IF NOT EXISTS app_devices (
    id INTEGER PRIMARY KEY AUTOINCREMENT, token_hash TEXT UNIQUE NOT NULL, who TEXT NOT NULL,
    device TEXT NOT NULL DEFAULT '', created_at TEXT, last_used TEXT
);
"""


def h(t):
    return hashlib.sha256(t.encode()).hexdigest()


def in_app(req):
    return "TOPSApp/" in (req.headers.get("User-Agent") or "")


def register(A):
    from flask import jsonify, request, session

    app, db, now = A.app, A.db, A.now
    app.add_template_global(lambda: in_app(request), "in_phone_app")

    def ensure():
        db().executescript(SCHEMA)

    def who_now():
        u = A.current_user()
        if u:
            return "u:%d" % u["id"], u["full_name"] or u["username"]
        s = A.current_student() if hasattr(A, "current_student") else None
        if s:
            return "s:" + s["matric"], s["name"] or s["matric"]
        return None, None

    def device_name():
        ua = request.headers.get("User-Agent") or ""
        try:
            part = ua.split("(", 1)[1].split(")", 1)[0].split(";")
            model = [p.strip() for p in part if p.strip() and not p.strip().startswith(("Linux", "Android", "wv", "U"))]
            return ("Phone app: " + (model[0] if model else "Android"))[:60]
        except IndexError:
            return "Phone app"

    @app.route("/app/device/register", methods=["POST"])
    def app_device_register():
        who, name = who_now()
        if not who or not in_app(request):
            return jsonify({"ok": False, "error": "Sign in first, in the TOPS phone app."})
        ensure()
        t = A.current_dept() + "." + secrets.token_urlsafe(32)
        db().execute("INSERT INTO app_devices(token_hash, who, device, created_at) VALUES(?,?,?,?)",
                     (h(t), who, device_name(), now()))
        if who.startswith("u:"):
            A.log("fingerprint / face in the phone app added", None, device_name())
        db().commit()
        return jsonify({"ok": True, "token": t, "name": name})

    @app.route("/app/device/login", methods=["POST"])
    def app_device_login():
        t = request.form.get("token") or ""
        dept = t.split(".", 1)[0] if "." in t else ""
        if not dept or dept not in A.dept_keys():
            return jsonify({"ok": False, "forget": True, "error": "This phone is not linked any more. Sign in with your password."})
        with A.use_dept(dept):
            ensure()
            r = db().execute("SELECT * FROM app_devices WHERE token_hash=?", (h(t),)).fetchone()
            if not r:
                return jsonify({"ok": False, "forget": True,
                                "error": "This phone was removed from your account. Sign in with your password."})
            who = r["who"]
            if who.startswith("u:"):
                u = db().execute("SELECT * FROM users WHERE id=? AND COALESCE(status,'active') NOT IN ('pending','removed')",
                                 (int(who[2:]),)).fetchone()
                if not u:
                    return jsonify({"ok": False, "forget": True, "error": "This account is not active."})
                resp = A.staff_sign_in(u, request.form.get("next", ""), "login (phone fingerprint / face)")
            else:
                if not db().execute("SELECT 1 FROM student_auth WHERE matric=?", (who[2:],)).fetchone():
                    return jsonify({"ok": False, "forget": True, "error": "This student account no longer exists."})
                resp = A.student_sign_in(who[2:])
            db().execute("UPDATE app_devices SET last_used=? WHERE id=?", (now(), r["id"]))
            db().commit()
        return jsonify({"ok": True, "go": resp.location})

    @app.route("/app/device/remove", methods=["POST"])
    def app_device_remove():
        who, _n = who_now()
        if not who:
            return jsonify({"ok": False})
        ensure()
        db().execute("DELETE FROM app_devices WHERE id=? AND who=?", (int(request.form.get("id") or 0), who))
        db().commit()
        from flask import flash, redirect
        flash("That phone can no longer sign in with fingerprint / face.", "ok")
        return redirect(request.referrer or "/")

    def my_devices():
        who, _n = who_now()
        if not who:
            return []
        try:
            ensure()
            return db().execute("SELECT * FROM app_devices WHERE who=? ORDER BY id DESC", (who,)).fetchall()
        except Exception:                                    # noqa: BLE001
            return []
    app.add_template_global(my_devices, "app_devices")
