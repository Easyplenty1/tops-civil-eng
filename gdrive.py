"""3.0 Online: ☁ My Google Drive, Sign in with Google, and the online server page.

* Every lecturer, the HOD, the Examiner, the Admin and every student can link their OWN Gmail. The app then makes the
  folder "TOPS Civil Engineering" in their Google Drive and keeps there:
     Backups/        their own backups (Back up now, and one a day by itself); Restore puts the work back
     Attendance/     every attendance record when it is closed (PDF, Word and Excel)
     Tests/          the scores of every class test when it ends (PDF, Word and Excel)
     Results sent/   every result sheet when it is sent to the HOD (PDF, Word and Excel)
  Students: Backups/ (their details, passport, documents and released results).
* Once linked, "Sign in with Google" works on the sign in page.
* Admin: the online server page (the department data saved in the Admin's Google Drive), and bringing the whole
  department from the PC to the online app (the handover file).
Nothing is kept in any cloud storage or database: only Google Drive and the devices.
"""
import base64
import io
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import zipfile
from datetime import datetime
from urllib.parse import urlencode

import requests

import cloudsync as CS

SCHEMA = """
CREATE TABLE IF NOT EXISTS drive_links (
    who TEXT PRIMARY KEY, email TEXT NOT NULL DEFAULT '', refresh_token TEXT NOT NULL DEFAULT '',
    folder_id TEXT NOT NULL DEFAULT '', linked_at TEXT, last_backup TEXT, last_auto TEXT, note TEXT NOT NULL DEFAULT ''
);
"""
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
SCOPE_DRIVE = "openid email https://www.googleapis.com/auth/drive.file"
SCOPE_LOGIN = "openid email"
SCOPE_MAIL = "openid email https://www.googleapis.com/auth/gmail.send"
KEEP_BACKUPS = 30


def public_url(req=None):
    u = CS.env("TOPS_PUBLIC_URL") or CS.env("RENDER_EXTERNAL_URL")
    if not u and req is not None:
        u = req.host_url
    return u.rstrip("/")


def redirect_uri(req=None):
    return public_url(req) + "/oauth/google/callback"


def auth_link(state, scope, req=None, hint=""):
    cid, _ = CS.client()
    p = {"client_id": cid, "redirect_uri": redirect_uri(req), "response_type": "code", "scope": scope,
         "state": state, "include_granted_scopes": "true"}
    if scope in (SCOPE_DRIVE, SCOPE_MAIL):
        p.update(access_type="offline", prompt="consent")
    else:
        p.update(prompt="select_account")
    if hint:
        p["login_hint"] = hint
    return AUTH_URL + "?" + urlencode(p)


def exchange(code, req=None):
    """-> (email, refresh_token or "")."""
    cid, sec = CS.client()
    r = requests.post(CS.TOKEN_URL, data={"code": code, "client_id": cid, "client_secret": sec,
                                          "redirect_uri": redirect_uri(req), "grant_type": "authorization_code"},
                      timeout=30)
    if r.status_code != 200:
        raise CS.DriveError("Google did not accept the sign in: " + r.text[:200])
    j = r.json()
    email = ""
    try:
        part = j["id_token"].split(".")[1]
        email = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))).get("email", "")
    except Exception:                                        # noqa: BLE001
        pass
    return email.lower(), j.get("refresh_token", "")


def fix_paths(root):
    """Data brought from Windows (C:\\TOPS_Result_Data\\students\\...) or another folder: every saved file path in
    every database is pointed at the same file in this data folder."""
    tops = {n for n in os.listdir(root)}
    n = 0
    dbs = []
    for r, _d, fs in os.walk(root):
        if "auto_backups" in r or "handover" in r:
            continue
        dbs += [os.path.join(r, f) for f in fs if f.endswith(".db")]
    for p in dbs:
        con = sqlite3.connect(p)
        try:
            for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
                cols = [c[1] for c in con.execute(f"PRAGMA table_info('{t}')") if "TEXT" in (c[2] or "").upper()
                        or not c[2]]
                for c in cols:
                    rows = con.execute(f"SELECT rowid, \"{c}\" FROM \"{t}\" WHERE \"{c}\" LIKE '%\\%' "
                                       f"OR \"{c}\" LIKE '/%'").fetchall()
                    for rid, v in rows:
                        if not isinstance(v, str) or len(v) > 500 or "\n" in v:
                            continue
                        if not (re.match(r"^[A-Za-z]:\\", v) or v.startswith("/")) or os.path.exists(v):
                            continue
                        parts = re.split(r"[\\/]+", v)
                        k = next((i for i in range(len(parts) - 1) if parts[i] in tops), None)
                        if k is None:
                            continue
                        new = os.path.join(root, *parts[k:])
                        if os.path.exists(new):
                            con.execute(f"UPDATE \"{t}\" SET \"{c}\"=? WHERE rowid=?", (new, rid))
                            n += 1
            con.commit()
        except sqlite3.Error:
            pass
        finally:
            con.close()
    return n


def lock_default_passwords(A):
    """Online, anyone can reach the sign in page: an account still on the first password 123 must change it at once,
    and the very first Admin account of a new online app uses the setup code instead of 123."""
    if not CS.is_cloud():
        return
    from werkzeug.security import check_password_hash, generate_password_hash
    code = os.environ.get("TOPS_SETUP_CODE", "")
    for k in A.dept_keys():
        try:
            con = A.depts.raw(k)
            for u in con.execute("SELECT id, username, password_hash, role FROM users").fetchall():
                if check_password_hash(u[2], "123"):
                    if u[3] == "admin" and code:
                        con.execute("UPDATE users SET password_hash=?, must_change=1 WHERE id=?",
                                    (generate_password_hash(code), u[0]))
                    else:
                        con.execute("UPDATE users SET must_change=1 WHERE id=?", (u[0],))
            con.commit()
            con.close()
        except Exception as exc:                             # noqa: BLE001
            print("  password check:", exc, flush=True)


def register(A):
    from flask import (abort, flash, g, jsonify, redirect, render_template, request, send_file, session,
                       url_for)

    app, db, now = A.app, A.db, A.now
    on = CS.configured()

    def ensure():
        try:
            db().executescript(SCHEMA)
        except sqlite3.Error:
            pass

    for k in A.dept_keys():
        try:
            con = A.depts.raw(k)
            con.executescript(SCHEMA)
            con.commit()
            con.close()
        except Exception:                                    # noqa: BLE001
            pass

    app.add_template_global(lambda: on, "gdrive_on")
    app.add_template_global(CS.is_cloud, "is_online")

    def who_now():
        u = A.current_user()
        if u:
            return "u:%d" % u["id"], u
        s = A.current_student() if hasattr(A, "current_student") else None
        if s:
            return "s:" + s["matric"], s
        return None, None

    def link_of(who):
        ensure()
        return db().execute("SELECT * FROM drive_links WHERE who=?", (who,)).fetchone()

    def drive_of(row):
        return CS.Drive(row["refresh_token"])

    # ----------------------------------------------------------------- run as the person (exports) ----
    def cookies_now():
        return dict(request.cookies)

    def as_me(cookies, method, path, data=None):
        c = app.test_client()
        name = app.config.get("SESSION_COOKIE_NAME", "session")
        if cookies.get(name):
            c.set_cookie(name, cookies[name], domain="localhost")
        return c.open(path, method=method, data=data, base_url="https://localhost")

    def flashes_of(resp):
        """The messages a page made for the person (they are put on their own page)."""
        try:
            name = app.config.get("SESSION_COOKIE_NAME", "session")
            for h in resp.headers.getlist("Set-Cookie"):
                if h.startswith(name + "="):
                    val = h.split(";", 1)[0].split("=", 1)[1]
                    s = app.session_interface.get_signing_serializer(app).loads(val)
                    return s.get("_flashes") or []
        except Exception:                                    # noqa: BLE001
            pass
        return []

    # --------------------------------------------------------------------------- saving to Drive ----
    def save_files(row, sub, files):
        """files {name: bytes} -> into TOPS Civil Engineering/<sub> of this person's Drive."""
        d = drive_of(row)
        fid = d.path(sub)
        have = {f["name"]: f["id"] for f in d.children(fid)}
        for name, data in files.items():
            mime = {"pdf": "application/pdf", "zip": "application/zip",
                    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                    }.get(name.rsplit(".", 1)[-1].lower(), "application/octet-stream")
            d.put(name, data, fid, have.get(name), mime=mime)

    def three(cookies, paths):
        """{"name.ext": "/path"} -> {name: bytes} of the ones the app made."""
        out = {}
        for name, p in paths.items():
            r = as_me(cookies, "GET", p)
            if r.status_code == 200 and r.data:
                out[name] = r.data
        return out

    def later(fn):
        """Do it after the page has answered (the person does not wait for Google)."""
        dept = A.current_dept()

        def run():
            try:
                with app.app_context(), A.use_dept(dept):
                    fn()
            except Exception as exc:                         # noqa: BLE001
                print("  Google Drive save failed:", exc, flush=True)
        threading.Thread(target=run, daemon=True).start()

    def note_auto(who, what):
        con = A.connect()
        try:
            con.executescript(SCHEMA)
            con.execute("UPDATE drive_links SET last_auto=?, note=? WHERE who=?", (now(), what[:200], who))
            con.commit()
        finally:
            con.close()

    @app.after_request
    def _auto_to_drive(resp):
        """When attendance is closed, a test ends or a result is sent to the HOD: the records go to the person's
        own Google Drive (PDF, Word and Excel)."""
        try:
            if not on or request.method != "POST" or resp.status_code not in (200, 302, 303):
                return resp
            ep = request.endpoint or ""
            if ep not in ("live_att_close", "live_test_close", "sheet_submit"):
                return resp
            who, u = who_now()
            if not who or not who.startswith("u:"):
                return resp
            row = link_of(who)
            if not row or not row["refresh_token"]:
                return resp
            row = dict(row)
            ck = cookies_now()
            va = request.view_args or {}
            if ep == "live_att_close":
                a = db().execute("SELECT * FROM att_sessions WHERE id=?", (va.get("aid"),)).fetchone()
                if not a:
                    return resp
                q = urlencode({"code": a["code"], "session": a["session"], "semester": a["semester"],
                               "level": a["level"], "programme": a["programme"]})
                base = f"Attendance {a['code']} {a['level']} {a['semester']} {a['session'].replace('/', '-')}"
                paths = {f"{base}.{x}": f"/live/att/record?{q}&fmt={x}" for x in ("pdf", "docx", "xlsx")}
                sub, what = "Attendance", f"Attendance of {a['code']} saved"
            elif ep == "live_test_close":
                t = db().execute("SELECT * FROM live_tests WHERE id=?", (va.get("tid"),)).fetchone()
                if not t:
                    return resp
                base = f"{t['code']} {t['name']} {t['level']} {(t['closed_at'] or now())[:10]}"
                paths = {f"{base}.{x}": f"/live/test/{t['id']}/scores.{x}" for x in ("pdf", "docx", "xlsx")}
                sub, what = "Tests", f"Scores of {t['code']} {t['name']} saved"
            else:
                s = A.get_sheet(va.get("sheet_id"))
                if not s or s["status"] in ("DRAFT", "RETURNED"):
                    return resp
                base = f"{s['course_code']} {s['level']} {s['semester']} {s['session'].replace('/', '-')}"
                paths = {f"{base}.{x}": f"/sheet/{s['id']}/export.{x}" for x in ("pdf", "docx", "xlsx")}
                sub, what = "Results sent", f"Result of {s['course_code']} saved"

            def job():
                files = three(ck, paths)
                if files:
                    save_files(row, sub, files)
                    note_auto(who, what + " to Google Drive")
            later(job)
        except Exception:                                    # noqa: BLE001 - never spoil the page
            pass
        return resp

    # ------------------------------------------------------------------------------- backups ----
    def staff_backup(u):
        z, n, _fp, name = A.my_backup(u)
        return z, n, name

    def student_backup(s, ck):
        m = s["matric"]
        prof = {r["field"]: r["value"] for r in db().execute(
            "SELECT field, value FROM student_profile WHERE matric=?", (m,))}
        docs = [dict(r) for r in db().execute("SELECT * FROM student_docs WHERE matric=?", (m,))]
        files = {"student.json": json.dumps({"kind": "tops-student-backup", "matric": m, "name": s["name"],
                                             "made": now(), "profile": prof,
                                             "docs": [{k: d[k] for k in ("kind", "filename", "uploaded_at")}
                                                      for d in docs]}, indent=1).encode()}
        for d in docs:
            try:
                with open(d["path"], "rb") as fh:
                    files["docs/" + d["filename"]] = fh.read()
            except OSError:
                pass
        pp = os.path.join(str(A.DeptPath("students")), m, "passport.png")
        if os.path.exists(pp):
            with open(pp, "rb") as fh:
                files["passport.png"] = fh.read()
        for x in ("pdf", "docx", "xlsx"):
            r = as_me(ck, "GET", f"/student/results.{x}")
            if r.status_code == 200 and r.data and r.mimetype != "text/html":
                files[f"My results.{x}"] = r.data
        return CS.zip_bytes(files), f"TOPS_student_{m.replace('/', '-')}_{datetime.now():%Y%m%d_%H%M}.zip"

    def student_restore(s, data):
        z = zipfile.ZipFile(io.BytesIO(data))
        info = json.loads(z.read("student.json"))
        if info.get("matric") != s["matric"]:
            return "That backup belongs to another student."
        m = s["matric"]
        n = 0
        have = {r["field"] for r in db().execute("SELECT field FROM student_profile WHERE matric=? AND value<>''", (m,))}
        for k, v in (info.get("profile") or {}).items():
            if k not in have and v:
                db().execute("INSERT OR REPLACE INTO student_profile(matric, field, value, updated_at) VALUES(?,?,?,?)",
                             (m, k, v, now()))
                n += 1
        names = {r["filename"] for r in db().execute("SELECT filename FROM student_docs WHERE matric=?", (m,))}
        folder = os.path.join(str(A.DeptPath("students")), m)
        for d in info.get("docs") or []:
            fn = d["filename"]
            if fn in names or "docs/" + fn not in z.namelist():
                continue
            os.makedirs(os.path.join(folder, "docs"), exist_ok=True)
            p = os.path.join(folder, "docs", f"{datetime.now():%Y%m%d%H%M%S}_{fn}")
            with open(p, "wb") as fh:
                fh.write(z.read("docs/" + fn))
            db().execute("INSERT INTO student_docs(matric, kind, filename, path, size, uploaded_at) VALUES(?,?,?,?,?,?)",
                         (m, d.get("kind") or "Other", fn, p, os.path.getsize(p), d.get("uploaded_at") or now()))
            n += 1
        pp = os.path.join(folder, "passport.png")
        if "passport.png" in z.namelist() and not os.path.exists(pp):
            os.makedirs(folder, exist_ok=True)
            with open(pp, "wb") as fh:
                fh.write(z.read("passport.png"))
            n += 1
        db().commit()
        return f"✔ Restored: {n} item(s) put back." if n else "Nothing was missing: everything in that backup is already here."

    def keep_newest(d, fid, n=KEEP_BACKUPS):
        for f in sorted(d.children(fid), key=lambda f: f.get("modifiedTime", ""), reverse=True)[n:]:
            d.delete(f["id"])

    # ---------------------------------------------------------------------------------- pages ----
    def page_data(who):
        row = link_of(who)
        files, err, folder = [], "", ""
        if row and row["refresh_token"]:
            try:
                d = drive_of(row)
                folder = d.link_of(d.path())
                files = d.children(d.path("Backups"))[:KEEP_BACKUPS]
            except Exception as exc:                         # noqa: BLE001
                err = str(exc)
        return row, files, err, folder

    @app.route("/drive")
    @A.login_required
    def drive_page():
        who, u = who_now()
        row, files, err, folder = page_data(who)
        return render_template("drive.html", on=on, row=row, files=files, err=err, folder=folder,
                               cloud=CS.state() if u["role"] == "admin" else None, online=CS.is_cloud(),
                               url=public_url(request))

    @app.route("/s/drive")
    def stu_drive():
        s = A.current_student()
        if not s:
            return redirect(url_for("login"))
        row, files, err, folder = page_data("s:" + s["matric"])
        return render_template("stu_drive.html", on=on, row=row, files=files, err=err, folder=folder, s=s)

    @app.route("/drive/link")
    def drive_link():
        who, _x = who_now()
        if not who:
            return redirect(url_for("login"))
        if not on:
            flash("Google Drive works on the online app.", "warn")
            return redirect(url_for("drive_page"))
        st = secrets.token_urlsafe(16)
        session["g_state"] = {"s": st, "kind": "link", "who": who}
        return redirect(auth_link(st, SCOPE_DRIVE, request))

    @app.route("/email-setup/google")
    @A.login_required
    def mail_google_link():
        """Admin: send the app's emails with this Gmail through Google (no App password)."""
        admin_only()
        if not on:
            flash("Sending through Google works on the online app. On the PC use the App password.", "warn")
            return redirect(url_for("mail_setup"))
        st = secrets.token_urlsafe(16)
        session["g_state"] = {"s": st, "kind": "mail"}
        return redirect(auth_link(st, SCOPE_MAIL, request))

    @app.route("/oauth/google/start")
    def google_login_start():
        if not on:
            return redirect(url_for("login"))
        if request.args.get("app") == "1":
            session["from_app"] = 1                          # started from the phone app: come back to it after
        st = secrets.token_urlsafe(16)
        session["g_state"] = {"s": st, "kind": "login"}
        return redirect(auth_link(st, SCOPE_LOGIN, request))

    @app.route("/oauth/google/callback")
    def google_callback():
        from_app = session.get("from_app")
        resp = _google_callback()
        if from_app and getattr(resp, "status_code", 200) in (301, 302, 303):
            who, _x = who_now()
            if who:                                          # done in the phone's browser: back to the TOPS app
                return app_back(who, resp.headers.get("Location") or "/")
        return resp

    def _google_callback():
        want = session.pop("g_state", None) or {}
        if not want or request.args.get("state") != want.get("s"):
            flash("That Google sign in expired. Try again.", "warn")
            return redirect(url_for("login"))
        if request.args.get("error") or not request.args.get("code"):
            flash("Google sign in was cancelled.", "warn")
            return redirect(url_for("drive_page") if want.get("kind") == "link" else url_for("login"))
        try:
            email, rt = exchange(request.args["code"], request)
        except Exception as exc:                             # noqa: BLE001
            flash(str(exc), "error")
            return redirect(url_for("login"))
        ensure()
        if want.get("kind") == "mail":
            u = A.current_user()
            if not u or u["role"] != "admin":
                return redirect(url_for("login"))
            if not rt:
                flash("Google did not give lasting access. Press Send email with my Gmail again and allow it.", "error")
                return redirect(url_for("mail_setup"))
            import mailer
            mailer.gput("mail_google_token", rt)
            mailer.gput("mail_google_email", email)
            A.log("email through Google", None, email)
            db().commit()
            sent, err = mailer.send_waiting(50)
            flash(f"✔ Emails now go out from {email} through Google." + (f" {sent} waiting email(s) sent." if sent else "")
                  + (f" {err}" if err else ""), "ok" if not err else "warn")
            return redirect(url_for("mail_setup"))
        if want.get("kind") == "login":
            r = db().execute("SELECT who FROM drive_links WHERE LOWER(email)=? ORDER BY linked_at DESC", (email,)).fetchone()
            if not r:
                flash(f"No account here is linked to {email}. Sign in with your username (or matric number) and"
                      " password once, then link your Gmail on the Google Drive page.", "warn")
                return redirect(url_for("login"))
            fa = session.get("from_app")
            if r["who"].startswith("u:"):
                u = db().execute("SELECT * FROM users WHERE id=? AND COALESCE(status,'active') NOT IN ('pending','removed')",
                                 (int(r["who"][2:]),)).fetchone()
                if not u:
                    flash("That account is not active.", "error")
                    return redirect(url_for("login"))
                out = A.staff_sign_in(u, "", "Google sign in")
                if fa:
                    session["from_app"] = 1
                return out
            out = A.student_sign_in(r["who"][2:])
            if fa:
                session["from_app"] = 1
            return out
        who = want.get("who")
        now_who, _x = who_now()
        if not who or who != now_who:
            flash("Sign in to the app first, then link your Google Drive.", "warn")
            return redirect(url_for("login"))
        old = link_of(who)
        if not rt and old and old["email"] == email:
            rt = old["refresh_token"]
        if not rt:
            flash("Google did not give the app lasting access. Press Link my Google Drive again and allow it.", "error")
            return redirect(url_for("drive_page") if who.startswith("u:") else url_for("stu_drive"))
        try:
            fid = CS.Drive(rt).path()
        except Exception as exc:                             # noqa: BLE001
            flash(str(exc), "error")
            fid = ""
        db().execute("INSERT OR REPLACE INTO drive_links(who, email, refresh_token, folder_id, linked_at, last_backup,"
                     " last_auto, note) VALUES(?,?,?,?,?,?,?,?)",
                     (who, email, rt, fid, now(), old["last_backup"] if old else None, old["last_auto"] if old else None, ""))
        A.log("Google Drive linked", detail=email) if who.startswith("u:") else None
        db().commit()
        flash(f"✔ Your Google Drive ({email}) is linked. Your work is saved in the folder “TOPS Civil Engineering”."
              " You can now also sign in with Google.", "ok")
        return redirect(url_for("drive_page") if who.startswith("u:") else url_for("stu_drive"))

    def back(who):
        return redirect(url_for("drive_page") if who.startswith("u:") else url_for("stu_drive"))

    @app.route("/drive/backup", methods=["POST"])
    def drive_backup():
        who, x = who_now()
        if not who:
            return redirect(url_for("login"))
        row = link_of(who)
        if not row or not row["refresh_token"]:
            flash("Link your Google Drive first.", "warn")
            return back(who)
        try:
            if who.startswith("u:"):
                z, n, name = staff_backup(x)
                what = f"{n} result sheet(s)"
            else:
                z, name = student_backup(x, cookies_now())
                what = "your details, documents and results"
            d = drive_of(row)
            fid = d.path("Backups")
            d.put(name, z, fid, mime="application/zip")
            keep_newest(d, fid)
            db().execute("UPDATE drive_links SET last_backup=? WHERE who=?", (now(), who))
            db().commit()
            flash(f"✔ Backed up to your Google Drive: {what}.", "ok")
        except Exception as exc:                             # noqa: BLE001
            flash("⚠ The backup did not reach Google Drive: " + str(exc)[:200], "error")
        return back(who)

    @app.route("/drive/restore", methods=["POST"])
    def drive_restore():
        who, x = who_now()
        if not who:
            return redirect(url_for("login"))
        row = link_of(who)
        fid = request.form.get("file", "")
        if not row or not row["refresh_token"] or not re.match(r"^[A-Za-z0-9_-]{10,}$", fid):
            abort(400)
        try:
            data = drive_of(row).get(fid)
        except Exception as exc:                             # noqa: BLE001
            flash("⚠ Could not read that backup from Google Drive: " + str(exc)[:200], "error")
            return back(who)
        if who.startswith("s:"):
            try:
                flash(student_restore(x, data), "ok")
            except Exception:                                # noqa: BLE001
                flash("That is not a TOPS student backup.", "error")
            return back(who)
        r = as_me(cookies_now(), "POST", "/backups/restore",
                  data={"csrf": session.get("csrf", ""), "file": (io.BytesIO(data), "drive_backup.zip")})
        msgs = flashes_of(r)
        for cat, msg in msgs:
            flash(msg, cat)
        if not msgs:
            flash("Restore finished." if r.status_code in (200, 302) else "⚠ The restore did not work.", "ok")
        return back(who)

    @app.route("/drive/unlink", methods=["POST"])
    def drive_unlink():
        who, _x = who_now()
        if not who:
            return redirect(url_for("login"))
        row = link_of(who)
        if row:
            try:
                requests.post("https://oauth2.googleapis.com/revoke", params={"token": row["refresh_token"]}, timeout=15)
            except Exception:                                # noqa: BLE001
                pass
            db().execute("DELETE FROM drive_links WHERE who=?", (who,))
            db().commit()
        flash("Google Drive unlinked. What is already in your Drive stays there.", "ok")
        return back(who)

    # ------------------------------------------------------- daily own backup to each person's Drive ----
    def daily_all():
        day = datetime.now().strftime("%Y-%m-%d")
        for k in A.dept_keys():
            try:
                with app.app_context(), A.use_dept(k):
                    ensure()
                    for row in db().execute("SELECT * FROM drive_links WHERE who LIKE 'u:%'").fetchall():
                        if (row["last_backup"] or "")[:10] == day or not row["refresh_token"]:
                            continue
                        u = db().execute("SELECT * FROM users WHERE id=?", (int(row["who"][2:]),)).fetchone()
                        if not u:
                            continue
                        try:
                            z, _n, name = staff_backup(u)
                            d = drive_of(row)
                            fid = d.path("Backups")
                            d.put(name, z, fid, mime="application/zip")
                            keep_newest(d, fid)
                            db().execute("UPDATE drive_links SET last_backup=? WHERE who=?", (now(), row["who"]))
                            db().commit()
                        except Exception:                    # noqa: BLE001
                            pass
            except Exception:                                # noqa: BLE001
                pass

    def daily_loop():
        while True:
            time.sleep(600)
            if datetime.now().hour >= 18:
                try:
                    daily_all()
                except Exception:                            # noqa: BLE001
                    pass
    if on:
        threading.Thread(target=daily_loop, daemon=True, name="drive-daily").start()

    # ------------------------------------------------- the phone app: Google steps in the phone's browser ----
    # Google does not allow its sign in inside an app's own web window. The TOPS phone app therefore opens these
    # steps in the phone's browser with a one time handover (2 minutes, used once), and comes back the same way.
    HAND = {}

    def hand_new(who, nxt):
        for k in [k for k, v in HAND.items() if v["exp"] < time.time()]:
            HAND.pop(k, None)
        t = secrets.token_urlsafe(24)
        HAND[t] = {"who": who, "next": nxt, "exp": time.time() + 120, "dept": A.current_dept()}
        return t

    def sign_in_as(who, nxt):
        if who.startswith("u:"):
            u = db().execute("SELECT * FROM users WHERE id=? AND COALESCE(status,'active') NOT IN ('pending','removed')",
                             (int(who[2:]),)).fetchone()
            if not u:
                return None
            A.staff_sign_in(u, nxt, "phone app handover")
        else:
            A.student_sign_in(who[2:])
        return redirect(nxt)

    def app_back(who, nxt):
        t = hand_new(who, nxt if nxt.startswith("/") else "/")
        link = f"intent://open?t={t}#Intent;scheme=topsciv;package=ng.edu.tops.results;end"
        session.pop("from_app", None)
        return ("<!doctype html><meta name=viewport content='width=device-width,initial-scale=1'><title>Done</title>"
                "<style>body{font-family:system-ui,Arial;max-width:520px;margin:3rem auto;padding:0 1rem;text-align:center;color:#173}"
                "a{display:inline-block;background:#1d7a46;color:#fff;padding:.9rem 1.4rem;border-radius:10px;text-decoration:none;"
                "font-size:1.1rem}</style><h2>✔ Done</h2><p>Go back to the TOPS app.</p>"
                f"<p><a href='{link}'>Open the TOPS app</a></p><script>setTimeout(function(){{location.href='{link}'}},600)</script>")

    @app.route("/app/handoff/new")
    def app_handoff_new():
        """In the phone app: a Google step is needed -> open it in the phone's browser."""
        who, _x = who_now()
        nxt = request.args.get("next", "/drive/link")
        if not nxt.startswith("/") or nxt.startswith("//"):
            nxt = "/"
        if not who:
            return redirect(url_for("login"))
        t = hand_new(who, nxt)
        return redirect("topsciv://browser?u=" + requests.utils.quote(public_url(request) + "/app/handoff/" + t, safe=""))

    @app.route("/app/handoff/<t>")
    def app_handoff(t):
        h = HAND.pop(t, None)
        if not h or h["exp"] < time.time():
            flash("That link expired. Try again from the TOPS app.", "warn")
            return redirect(url_for("login"))
        with A.use_dept(h["dept"]):
            out = sign_in_as(h["who"], h["next"])
        if out is None:
            return redirect(url_for("login"))
        if request.args.get("in_app") != "1" and h["next"] in ("/drive/link", "/s/drive"):
            session["from_app"] = 1
        if h["next"] == "/s/drive" and h["who"].startswith("s:"):
            return redirect(url_for("drive_link"))
        return out

    @app.route("/app/version")
    def app_version():
        """What the phone app and the PC app check for updates (static/app/version.json)."""
        p = os.path.join(app.static_folder, "app", "version.json")
        try:
            with open(p, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            data = {}
        r = jsonify(data)
        r.headers["Cache-Control"] = "no-store"
        r.headers["Access-Control-Allow-Origin"] = "*"
        return r

    # ------------------------------------------------------------ the online server (Admin) ----
    def admin_only():
        u = A.current_user()
        if not u or u["role"] != "admin":
            abort(403)
        return u

    @app.route("/cloud/department.zip")
    @A.login_required
    def cloud_department_zip():
        """The whole department in one file (to move it from the PC to the online app, or back)."""
        admin_only()
        import handover
        out = os.path.join(str(A.ROOT_DIR), "handover", "out.zip")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        handover.make_zip(str(A.ROOT_DIR), out)
        A.log("whole department downloaded", None, "")
        db().commit()
        return send_file(out, as_attachment=True, mimetype="application/zip",
                         download_name=f"TOPS_department_{datetime.now():%Y%m%d_%H%M}.zip")

    @app.before_request
    def _big_department():
        if request.path == "/cloud/import":
            request.max_content_length = 2 * 1024 * 1024 * 1024

    @app.route("/cloud/import", methods=["POST"])
    @A.login_required
    def cloud_import():
        """Bring the whole department (the file made on the PC) into this app."""
        admin_only()
        import handover
        f = request.files.get("file")
        if not f or not f.filename:
            flash("Choose the department file (.zip) made on the PC first.", "warn")
            return redirect(url_for("drive_page"))
        inc = os.path.join(str(A.ROOT_DIR), "handover", "in.zip")
        os.makedirs(os.path.dirname(inc), exist_ok=True)
        f.save(inc)
        why = handover.restore_zip(str(A.ROOT_DIR), inc)
        try:
            os.remove(inc)
        except OSError:
            pass
        if why:
            flash(why, "error")
            return redirect(url_for("drive_page"))
        n = fix_paths(str(A.ROOT_DIR))
        lock_default_passwords(A)
        if CS.SERVER:
            threading.Thread(target=CS.SERVER.push, daemon=True).start()
        session.clear()
        flash("✔ The department from the PC is now in the online app" + (f" ({n} file links fixed)" if n else "")
              + ". Sign in again with your PC username and password.", "ok")
        return redirect(url_for("login"))

    @app.route("/cloud/save-now", methods=["POST"])
    @A.login_required
    def cloud_save_now():
        admin_only()
        if CS.SERVER:
            n = CS.SERVER.push(force=False)
            flash(f"✔ Saved to Google Drive ({n} file(s) sent)." if not CS.SERVER.last_error
                  else "⚠ " + CS.SERVER.last_error, "ok" if not CS.SERVER.last_error else "error")
        return redirect(url_for("drive_page"))

    @app.route("/cloud/state")
    def cloud_state():
        return jsonify(CS.state() if (A.current_user() and A.current_user()["role"] == "admin") else {"on": bool(CS.SERVER)})


def register_public(A):
    """Privacy and terms pages (Google asks for them before people can sign in with Google)."""
    from flask import render_template_string
    app = A.app
    page = ("<!doctype html><meta name=viewport content='width=device-width,initial-scale=1'><title>{{ t }}</title>"
            "<style>body{font-family:system-ui,Arial;max-width:720px;margin:2rem auto;padding:0 1rem;line-height:1.6;color:#173}"
            "h1{color:#1d7a46}</style><h1>{{ t }}</h1>{{ b|safe }}<p><a href='/login'>Back to the sign in page</a></p>")
    privacy = """<p>TOPS Civil Engineering App is used by the Department of Civil Engineering, The Oke-Ogun Polytechnic, Saki.</p>
<p><b>What Google access is used for.</b> When you link your Gmail, the app makes a folder called "TOPS Civil Engineering" in your
own Google Drive and saves only your own work there: your backups, attendance records, test scores and result sheets.
It uses the Google permission "drive.file", so it can see only the files it made itself and nothing else in your Drive.
Your email address is used to let you sign in with Google.</p>
<p><b>Where data is kept.</b> The department's records are kept in the Google Drive of the person who looks after the app,
and on the devices that use the app. No other cloud storage or database is used. Data is not sold or shared with anyone.</p>
<p><b>Removing access.</b> Press Unlink on the My Google Drive page, or remove "TOPS Civil Engineering App" at
myaccount.google.com/permissions. What is already in your Drive stays yours.</p>
<p>Questions: topscivilengapp@gmail.com</p>"""
    terms = """<p>TOPS Civil Engineering App is for staff and students of the Department of Civil Engineering, The Oke-Ogun Polytechnic, Saki.
Use it only with your own account, keep your password private, and use it only for department work.</p>
<p>The app is provided as it is. The department may change or stop it at any time. Questions: topscivilengapp@gmail.com</p>"""

    @app.route("/privacy")
    def privacy_page():
        return render_template_string(page, t="Privacy policy", b=privacy)

    @app.route("/terms")
    def terms_page():
        return render_template_string(page, t="Terms of use", b=terms)
