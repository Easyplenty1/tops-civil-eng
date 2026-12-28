"""3.0 (Nov): 👆 Sign in with fingerprint or face (staff and students).

Uses the browser's own passkeys (WebAuthn). The fingerprint / face never leaves the phone or PC: the device checks
it and then proves, with a key made for this app, that it is the same person who registered it. The app keeps only
that public key (table passkeys), never a fingerprint or a picture of a face.

* Windows: Windows Hello (fingerprint reader or face camera). Android: fingerprint / face unlock.
  iPhone: Face ID / Touch ID.
* Register once per device: My Account (staff) or 🔑 Password (students) -> 'Add this device'.
* Sign in: the sign-in page -> '👆 Sign in with fingerprint / face'. The password always still works.
* Browsers allow it only on a secure address with a name (never a bare IP address): the local name with the
  app's certificate installed once on each device (/trust), or the department's real domain (Admin: 👆 Fingerprint
  & face setup). A device registered on one address signs in on that address."""
import base64
import ipaddress
import json
import os
import re

SCHEMA = """
CREATE TABLE IF NOT EXISTS passkeys (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    matric TEXT,
    cred_id TEXT UNIQUE NOT NULL,
    pubkey BLOB NOT NULL,
    sign_count INTEGER DEFAULT 0,
    device TEXT,
    rp_id TEXT,
    created_at TEXT,
    last_used TEXT
);
CREATE INDEX IF NOT EXISTS ix_passkeys_user ON passkeys(user_id);
CREATE INDEX IF NOT EXISTS ix_passkeys_matric ON passkeys(matric);
"""


def b64u(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def unb64u(s):
    s = str(s or "")
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def is_ip(host):
    try:
        ipaddress.ip_address(host.strip("[]"))
        return True
    except ValueError:
        return False


def clean_name(n):
    n = (n or "").strip().lower()
    n = re.sub(r"^https?://", "", n).split("/")[0].split(":")[0]
    return n if re.fullmatch(r"[a-z0-9]([a-z0-9\-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9\-]{0,61}[a-z0-9])?)*", n) else ""


def have_webauthn():
    try:
        import webauthn  # noqa: F401
        return True
    except ImportError:
        return False


MISSING = ("Fingerprint / face sign-in needs the package 'webauthn'. Close the app and run install.bat once "
           "(internet needed), then start.bat.")


def register(A):
    from flask import abort, flash, jsonify, redirect, render_template, request, send_file, session, url_for
    import io
    import tlsserve

    app, db, now = A.app, A.db, A.now
    con = A.connect()
    con.executescript(SCHEMA)
    row = con.execute("SELECT value FROM settings WHERE key='pk_local_name'").fetchone()
    auto = con.execute("SELECT value FROM settings WHERE key='pk_auto'").fetchone()
    if auto and auto[0] == "1" and tlsserve.primary_ip():     # follow this PC's number: the name of today's number
        app.config["TOPS_LOCAL_NAME"] = tlsserve.sslip_name(tlsserve.primary_ip())
    else:
        app.config["TOPS_LOCAL_NAME"] = (row[0] if row and row[0] else tlsserve.default_local_name())
    con.close()
    LIVE = {"t": 0, "name": ""}
    A.pk_live = LIVE

    def set_setting(k, v):
        A.set_gsetting(k, v)                                  # the same for every department

    def auto_on():
        return A.gsetting("pk_auto") == "1"

    def local_name():
        if auto_on():
            import time
            if time.time() - LIVE["t"] > 20:                 # look at the number again every 20 seconds
                LIVE["t"], LIVE["name"] = time.time(), tlsserve.sslip_name(tlsserve.primary_ip())
            if LIVE["name"]:
                return LIVE["name"]
        return clean_name(A.gsetting("pk_local_name")) or tlsserve.default_local_name()

    def valid_names():
        return {n for n in (local_name(), domain(), "localhost", tlsserve.default_local_name(),
                            clean_name(A.gsetting("pk_local_name"))) if n}

    def follow_number():
        """The number changed (new router / hotspot): new address, certificate made again, everyone told."""
        if not auto_on():
            return
        n = local_name()
        if not n.endswith(".sslip.io"):
            return
        if A.gsetting("pk_last_addr") != n:
            try:
                tlsserve.refresh(A.ROOT_DIR, n)
            except Exception as exc:                          # noqa: BLE001
                tlsserve.STATE["error"] = f"certificate: {exc}"
            first = not A.gsetting("pk_last_addr")
            set_setting("pk_last_addr", n)
            if not first:
                set_setting("pk_addr_changed", now())
                A.log("app address changed", None, f"now {addr(n)}")
            db().commit()

    @app.before_request
    def pk_follow():
        if request.endpoint not in (None, "static"):
            follow_number()
        return None

    def changed_recently():
        t = A.gsetting("pk_addr_changed") or ""
        if not t:
            return ""
        from datetime import datetime, timedelta
        try:
            when = datetime.fromisoformat(t[:19])
        except ValueError:
            return ""
        return when.strftime("%d/%m/%Y") if datetime.now() - when < timedelta(days=14) else ""

    def domain():
        return clean_name(A.gsetting("pk_domain"))

    def port():
        return tlsserve.STATE.get("port") or tlsserve.HTTPS_PORT

    def addr(name):
        return f"https://{name}:{port()}" if name else ""

    def info():
        """For the pages: where fingerprint / face sign-in works."""
        host = (request.host or "").rsplit(":", 1)[0].strip("[]").lower()
        secure = request.scheme == "https" or host in ("localhost",)
        ok_here = secure and not is_ip(host) and A.gsetting("pk_off") != "1" and have_webauthn()
        me_pc = request.remote_addr in set(tlsserve.local_ips()) | {"::1"}
        return {"here": ok_here, "local": addr(local_name()), "domain": addr(domain()),
                "off": A.gsetting("pk_off") == "1", "host": host, "changed": changed_recently(),
                "valid": valid_names(),
                "self": f"http://localhost:{A.PORT}" if me_pc and not ok_here else ""}

    app.add_template_global(info, "pk_info")

    @app.before_request
    def pk_use_localhost():
        """On the server PC, 127.0.0.1 is the same as localhost, but browsers allow fingerprint / face only on the
        name 'localhost' (never on a number): open pages there."""
        h = request.host or ""
        for ip in ("127.0.0.1", "[::1]"):
            if request.method == "GET" and request.endpoint not in (None, "static", "ping") and \
                    (h == ip or h.startswith(ip + ":")):
                return redirect(request.url.replace(h, "localhost" + h[len(ip):], 1))
        return None

    def who():
        """('staff', user id) / ('student', matric) of the person signed in, or None."""
        u = A.current_user()
        if u:
            return "staff", u["id"]
        if session.get("student"):
            return "student", session["student"]
        return None

    def my_keys(w=None):
        w = w or who()
        if not w:
            return []
        col = "user_id" if w[0] == "staff" else "UPPER(matric)"
        val = w[1] if w[0] == "staff" else str(w[1]).upper()
        return [dict(r) for r in db().execute(f"SELECT * FROM passkeys WHERE {col}=? ORDER BY id", (val,))]

    app.add_template_global(my_keys, "pk_my_keys")

    def prompt():
        """After a password sign-in: is fingerprint / face missing for this address? -> what to offer, or None."""
        if not session.get("pk_ask") or A.gsetting("pk_off") == "1" or not who():
            return None
        i = info()
        if i["here"]:
            if any(k["rp_id"] == i["host"] for k in my_keys()) or request.cookies.get("pk_later") == i["host"]:
                return None
            return {"add": True}
        go = i["self"] or i["domain"] or i["local"]
        if not go or request.cookies.get("pk_later") == "elsewhere":
            return None
        return {"add": False, "go": go}

    app.add_template_global(prompt, "pk_prompt")

    @app.route("/passkey/later", methods=["POST"])
    def pk_later():
        """'Not now': do not ask again on this device for 7 days."""
        session.pop("pk_ask", None)
        i = info()
        resp = redirect(request.form.get("back") or request.referrer or url_for("login"))
        resp.set_cookie("pk_later", i["host"] if i["here"] else "elsewhere", max_age=7 * 86400, samesite="Lax")
        return resp

    def rp():
        """(rp id, origin) of this address, or an error for the person."""
        host = (request.host or "").rsplit(":", 1)[0].strip("[]").lower() if not request.host.startswith("[") \
            else request.host.split("]")[0].strip("[").lower()
        if A.gsetting("pk_off") == "1":
            return None, None, "Fingerprint / face sign-in is turned off by the Admin."
        if not have_webauthn():
            return None, None, MISSING
        if is_ip(host):
            go = addr(domain()) or addr(local_name())
            return None, None, ("Fingerprint / face sign-in does not work on a number address like this one. "
                                f"Open the app on its secure name: {go}")
        if request.scheme != "https" and host != "localhost":
            return None, None, f"Fingerprint / face sign-in needs the secure address: {addr(domain()) or addr(local_name())}"
        return host, request.host_url.rstrip("/"), ""

    def fail(msg, code=400):
        return jsonify({"ok": False, "error": msg, "go": addr(domain()) or addr(local_name())}), code

    # --------------------------------------------------------------- register a device ----
    @app.route("/passkey/register/begin", methods=["POST"])
    def pk_reg_begin():
        if not have_webauthn():
            return fail(MISSING)
        from webauthn import generate_registration_options, options_to_json
        from webauthn.helpers.structs import (AuthenticatorAttachment, AuthenticatorSelectionCriteria,
                                              PublicKeyCredentialDescriptor, ResidentKeyRequirement,
                                              UserVerificationRequirement)
        w = who()
        if not w:
            return fail("Sign in with your password first.", 401)
        rp_id, _origin, err = rp()
        if err:
            return fail(err)
        if w[0] == "staff":
            u = A.current_user()
            uname, disp = u["username"], u["full_name"] or u["username"]
        else:
            uname = disp = str(w[1])
            try:
                r = db().execute("SELECT name FROM register WHERE UPPER(matric)=?", (uname.upper(),)).fetchone()
                disp = f"{uname} {r['name']}" if r and r["name"] else uname
            except Exception:                                 # noqa: BLE001
                pass
        opts = generate_registration_options(
            rp_id=rp_id, rp_name=f"{A.setting('institution') or 'TOPS'} Result Web"[:60],
            user_id=f"{w[0][0]}:{w[1]}".encode(), user_name=uname, user_display_name=disp[:64],
            authenticator_selection=AuthenticatorSelectionCriteria(
                resident_key=ResidentKeyRequirement.REQUIRED,
                user_verification=UserVerificationRequirement.REQUIRED,
                authenticator_attachment=AuthenticatorAttachment.PLATFORM),
            exclude_credentials=[PublicKeyCredentialDescriptor(id=unb64u(k["cred_id"])) for k in my_keys(w)
                                 if k["rp_id"] == rp_id],
            timeout=90000)
        session["pk_chal"] = b64u(opts.challenge)
        session["pk_dev"] = (request.form.get("device") or "").strip()[:40]
        return app.response_class(options_to_json(opts), mimetype="application/json")

    @app.route("/passkey/register/finish", methods=["POST"])
    def pk_reg_finish():
        if not have_webauthn():
            return fail(MISSING)
        from webauthn import verify_registration_response
        w = who()
        chal = session.pop("pk_chal", None)
        if not w or not chal:
            return fail("The request expired. Press the button again.")
        rp_id, origin, err = rp()
        if err:
            return fail(err)
        try:
            v = verify_registration_response(credential=request.form.get("data") or "",
                                             expected_challenge=unb64u(chal), expected_rp_id=rp_id,
                                             expected_origin=origin, require_user_verification=True)
        except Exception as exc:                              # noqa: BLE001
            return fail(f"This device could not be registered ({exc}).")
        cid = b64u(v.credential_id)
        if db().execute("SELECT 1 FROM passkeys WHERE cred_id=?", (cid,)).fetchone():
            return fail("This device is already registered.")
        dev = session.pop("pk_dev", "") or guess_device()
        db().execute("INSERT INTO passkeys(user_id, matric, cred_id, pubkey, sign_count, device, rp_id, created_at)"
                     " VALUES(?,?,?,?,?,?,?,?)",
                     (w[1] if w[0] == "staff" else None, str(w[1]).upper() if w[0] == "student" else None, cid,
                      v.credential_public_key, v.sign_count, dev, rp_id, now()))
        session.pop("pk_ask", None)
        if w[0] == "staff":
            A.log("fingerprint / face device added", None, f"{dev} on {rp_id}")
        db().commit()
        return jsonify({"ok": True, "msg": f"👆 {dev} is registered. Next time press 'Sign in with fingerprint / face'"
                                           f" on {origin}."})

    def guess_device():
        ua = request.headers.get("User-Agent", "")
        for k, n in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android phone"), ("Windows", "Windows PC"),
                     ("Macintosh", "Mac")):
            if k in ua:
                return n
        return "This device"

    @app.route("/passkey/remove", methods=["POST"])
    def pk_remove():
        w = who()
        if not w:
            abort(403)
        kid = int(request.form.get("id") or 0)
        u = A.current_user()
        k = db().execute("SELECT * FROM passkeys WHERE id=?", (kid,)).fetchone()
        mine = k and ((w[0] == "staff" and k["user_id"] == w[1]) or
                      (w[0] == "student" and (k["matric"] or "").upper() == str(w[1]).upper()))
        if not k or not (mine or (u and u["role"] == "admin")):
            abort(404)
        db().execute("DELETE FROM passkeys WHERE id=?", (kid,))
        A.log("fingerprint / face device removed", None, f"{k['device']} ({k['user_id'] or k['matric']})") if u else None
        db().commit()
        flash(f"🗑 {k['device']} removed: it can no longer sign in with fingerprint / face.", "ok")
        return redirect(request.form.get("back") or request.referrer or url_for("login"))

    # --------------------------------------------------------------------------- sign in ----
    @app.route("/passkey/login/begin", methods=["POST"])
    def pk_login_begin():
        if not have_webauthn():
            return fail(MISSING)
        from webauthn import generate_authentication_options, options_to_json
        from webauthn.helpers.structs import UserVerificationRequirement
        rp_id, _origin, err = rp()
        if err:
            return fail(err)
        opts = generate_authentication_options(rp_id=rp_id, user_verification=UserVerificationRequirement.REQUIRED,
                                               timeout=90000)
        session["pk_chal"] = b64u(opts.challenge)
        return app.response_class(options_to_json(opts), mimetype="application/json")

    @app.route("/passkey/login/finish", methods=["POST"])
    def pk_login_finish():
        if not have_webauthn():
            return fail(MISSING)
        from webauthn import verify_authentication_response
        chal = session.pop("pk_chal", None)
        if not chal:
            return fail("The request expired. Press the button again.")
        rp_id, origin, err = rp()
        if err:
            return fail(err)
        try:
            data = json.loads(request.form.get("data") or "{}")
        except ValueError:
            return fail("Bad answer from the browser.")
        k = db().execute("SELECT * FROM passkeys WHERE cred_id=?", (str(data.get("rawId") or data.get("id") or ""),)) \
            .fetchone()
        if not k:
            return fail("This fingerprint / face is not registered on this app (or it was removed). Sign in with your"
                        " password, then add this device again in your account.")
        try:
            v = verify_authentication_response(credential=data, expected_challenge=unb64u(chal), expected_rp_id=rp_id,
                                               expected_origin=origin, credential_public_key=k["pubkey"],
                                               credential_current_sign_count=k["sign_count"] or 0,
                                               require_user_verification=True)
        except Exception as exc:                              # noqa: BLE001
            return fail(f"Fingerprint / face sign-in failed ({exc}). Use your password.")
        db().execute("UPDATE passkeys SET sign_count=?, last_used=? WHERE id=?", (v.new_sign_count, now(), k["id"]))
        nxt = request.form.get("next") or ""
        if k["user_id"]:
            u = db().execute("SELECT * FROM users WHERE id=?", (k["user_id"],)).fetchone()
            if not u:
                return fail("This account no longer exists.")
            if (u["status"] or "active") == "pending":
                return fail("Your account is waiting for approval by the HOD.")
            resp = A.staff_sign_in(u, nxt, "login (fingerprint / face)")
        else:
            m = (k["matric"] or "").upper()
            auth = db().execute("SELECT 1 FROM student_auth WHERE UPPER(matric)=?", (m,)).fetchone()
            if not auth:
                return fail("This student account no longer exists.")
            resp = A.student_sign_in(m)
        db().commit()
        return jsonify({"ok": True, "go": resp.location})

    # --------------------------------------------------------- install the certificate ----
    @app.route("/trust")
    def pk_trust():
        try:
            import segno
        except ImportError:                                   # no QR codes without segno; the page still works
            segno = None
        qr = []
        for label, url in (("Department address", addr(domain())), ("Local address", addr(local_name()))):
            if url and segno:
                buf = io.BytesIO()
                segno.make(url + "/login", error="m").save(buf, kind="svg", scale=4, border=2)
                qr.append({"label": label, "url": url, "svg": buf.getvalue().decode()})
        return render_template("pk_trust.html", qr=qr, local=addr(local_name()), domain=addr(domain()),
                               ca_name=f"TOPS Result Local CA ({tlsserve.pc_name()})")

    @app.route("/trust/tops-ca.crt")
    def pk_ca():
        return send_file(io.BytesIO(tlsserve.ca_der(A.ROOT_DIR)), mimetype="application/x-x509-ca-cert",
                         as_attachment=True, download_name="tops-ca.crt")

    # -------------------------------------------------------------------- Admin setup ----
    @app.route("/signin-setup", methods=["GET", "POST"])
    @A.login_required
    def pk_setup():
        u = A.current_user()
        if u["role"] != "admin":
            abort(403)
        if request.method == "POST":
            f = request.form
            act = f.get("act")
            if act == "local":
                typed = (f.get("local_name") or "").strip()
                t = re.sub(r"[\s_]+", "-", typed.lower()).strip("-")       # spaces / underscores -> hyphens
                t = re.sub(r"^https?://", "", t).split("/")[0].split(":")[0]
                if t and "." not in t:
                    t += ".local"                                    # "tops-result" -> "tops-result.local"
                n = clean_name(t)
                if not n:
                    flash(f"'{typed}' cannot be used. Use letters, numbers and hyphens only, for example"
                          f" {tlsserve.pc_name()}.local", "error")
                    return redirect(url_for("pk_setup", typed=typed))
                else:
                    set_setting("pk_local_name", n)
                    app.config["TOPS_LOCAL_NAME"] = n
                    tlsserve.refresh(A.ROOT_DIR, n)
                    flash(f"✔ Local address saved: {addr(n)}. The certificate now covers it (no restart needed).", "ok")
                    if n.endswith(".local") and n != tlsserve.default_local_name():
                        flash(f"Note: this PC is named {tlsserve.pc_name().upper()}, so phones find it as"
                              f" {tlsserve.default_local_name()}. For {n} to work, rename the PC to"
                              f" {n[:-6].upper()} (Settings, System, About, Rename this PC, then restart), or add"
                              " the name on the WiFi router.", "warn")
            elif act == "domain":
                n = clean_name(f.get("domain"))
                cf, kf, pf = request.files.get("cert"), request.files.get("key"), request.files.get("pfx")
                names = None
                try:
                    if pf and pf.filename:
                        names = tlsserve.save_domain_cert(A.ROOT_DIR, pf.read(), None, f.get("pfx_password") or "")
                    elif cf and cf.filename and kf and kf.filename:
                        names = tlsserve.save_domain_cert(A.ROOT_DIR, cf.read(), kf.read())
                except Exception as exc:                      # noqa: BLE001
                    flash(f"The certificate was not accepted: {exc}. Upload the certificate (fullchain.pem or .crt)"
                          " with its key (privkey.pem or .key), or one .pfx file with its password.", "error")
                    return redirect(url_for("pk_setup"))
                c, _k = tlsserve.domain_files(A.ROOT_DIR)
                names = names or (tlsserve.cert_names(c) if c else [])
                if not n and names:
                    n = names[0].lstrip("*.")
                if n and names and not tlsserve.name_matches(n, names):
                    flash(f"The certificate is for {', '.join(names)}, not {n}. Type the name it was made for.", "error")
                    return redirect(url_for("pk_setup"))
                set_setting("pk_domain", n)
                flash(f"✔ Department address saved: {addr(n)}." if n else "Department address removed.", "ok")
            elif act == "remove_domain":
                set_setting("pk_domain", "")
                for p in tlsserve.domain_files(A.ROOT_DIR):
                    if p:
                        os.remove(p)
                flash("Department address and its certificate removed.", "ok")
            elif act == "auto":
                on = f.get("auto") == "1"
                set_setting("pk_auto", "1" if on else "0")
                LIVE["t"] = 0
                if on:
                    ip = tlsserve.primary_ip()
                    if not ip:
                        flash("This PC is not on a WiFi / network now, so it has no number to follow. Connect it,"
                              " then turn this on again.", "error")
                        set_setting("pk_auto", "0")
                    else:
                        n = tlsserve.sslip_name(ip)
                        tlsserve.refresh(A.ROOT_DIR, n)
                        set_setting("pk_last_addr", n)
                        app.config["TOPS_LOCAL_NAME"] = n
                        flash(f"✔ The address now follows this PC's number: {addr(n)}. When the number changes"
                              " (another router or hotspot), the address changes with it and everyone is asked to"
                              " add their fingerprint / face again.", "ok")
                else:
                    app.config["TOPS_LOCAL_NAME"] = local_name()
                    flash(f"The address no longer follows the number: {addr(local_name())}.", "ok")
            elif act == "remove_old":
                ok = valid_names()
                old = [r["id"] for r in db().execute("SELECT id, rp_id FROM passkeys") if r["rp_id"] not in ok]
                for i in old:
                    db().execute("DELETE FROM passkeys WHERE id=?", (i,))
                flash(f"🗑 {len(old)} device(s) of old addresses removed." if old else "No devices of old addresses.",
                      "ok")
            elif act == "onoff":
                set_setting("pk_off", "0" if A.gsetting("pk_off") == "1" else "1")
            A.log("fingerprint / face setup", None, act or "")
            db().commit()
            return redirect(url_for("pk_setup"))
        c, _k = tlsserve.domain_files(A.ROOT_DIR)
        dom = None
        if c:
            exp = tlsserve.cert_expiry(c)
            from datetime import datetime, timezone
            days = (exp - datetime.now(timezone.utc)).days
            dom = {"names": tlsserve.cert_names(c), "expires": exp.strftime("%d/%m/%Y"), "days": days}
        keys = [dict(r) for r in db().execute(
            "SELECT p.*, u.full_name, u.username, u.role FROM passkeys p LEFT JOIN users u ON u.id=p.user_id"
            " ORDER BY p.user_id IS NULL, u.full_name, p.matric, p.id")]
        return render_template("pk_setup.html", local=request.args.get("typed") or (
            clean_name(A.gsetting("pk_local_name")) or tlsserve.default_local_name()), local_url=addr(local_name()), domain=domain(),
                               domain_url=addr(domain()), dom=dom, keys=keys, ips=tlsserve.local_ips(),
                               pc=tlsserve.pc_name(), port=port(), tls=tlsserve.STATE, off=A.gsetting("pk_off") == "1",
                               missing="" if have_webauthn() else MISSING, auto=auto_on(),
                               ip_now=tlsserve.primary_ip(), valid=valid_names(), changed=changed_recently(),
                               saved_local=clean_name(A.gsetting("pk_local_name")) or tlsserve.default_local_name())
