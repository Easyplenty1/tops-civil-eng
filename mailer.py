"""3.0 (Nov): 📧 Email. The app stays on this PC (no web hosting): it sends through an email account such as Gmail,
whenever this PC has internet. Without internet the emails wait in a queue and go out by themselves later.

1. The Admin gives the app one email account to send from (📧 Email setup). For Gmail: an "App password".
2. Each staff member adds and confirms his own email in My Account (a code is sent to it).
3. Lecturers get a copy of their result (PDF, and Word / Excel if they like) with "📧 Email me", and automatically
   each time they send a result to the HOD (they can turn that off).
4. The Admin gets the backup of every department by email once a day (the work of everybody, kept outside this PC),
   at the first chance after the chosen hour (backupplaces.py).
   A backup too big for one email goes as the database alone, or in numbered parts.
Emails, settings and the queue are kept in the main database (the same for every department)."""
import json
import os
import random
import shutil
import smtplib
import ssl
import threading
import time
import zipfile
from datetime import datetime, timedelta
from email.message import EmailMessage

import depts

MAX_BYTES = 18 * 1024 * 1024              # Gmail allows about 25 MB per email; attachments grow by a third
SCHEMA = """
CREATE TABLE IF NOT EXISTS mail_queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dept TEXT, who TEXT, to_addr TEXT NOT NULL, subject TEXT NOT NULL, body TEXT NOT NULL DEFAULT '',
    files TEXT NOT NULL DEFAULT '[]', kind TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'wait',
    tries INTEGER NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '', created_at TEXT, sent_at TEXT
);
"""
WAKE = threading.Event()
EXTRA = []                 # 3.0 Nov: more daily jobs (each person's own backup), called by the worker
STATE = {"thread": None, "last_try": 0, "last_error": "", "online": None}


def gset(key, default=""):
    try:
        con = depts.raw(depts.MAIN)
        r = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        con.close()
        return r[0] if r and r[0] is not None else default
    except Exception:                                          # noqa: BLE001
        return default


def gput(key, value):
    con = depts.raw(depts.MAIN)
    con.execute("INSERT OR REPLACE INTO settings(key, value) VALUES(?, ?)", (key, value))
    con.commit()
    con.close()


def google_on():
    """3.0 Online: emails go through Gmail over the web (Google link), because the online server cannot use the
    normal email ports (Render's free plan blocks them)."""
    return bool(gset("mail_google_token"))


def sender():
    return (gset("mail_google_email") if google_on() else "") or gset("mail_user")


def configured():
    return google_on() or bool(gset("mail_user") and gset("mail_pass"))


def out_dir():
    d = os.path.join(depts.root(), "mail_out")
    os.makedirs(d, exist_ok=True)
    return d


def stamp():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def queue(to_addr, subject, body, files=(), kind="", who="", dept=None):
    """Put an email in the queue (files: [(name, bytes)] or [(name, path)]) -> its id. Sent as soon as possible."""
    con = depts.raw(depts.MAIN)
    cur = con.execute("INSERT INTO mail_queue(dept, who, to_addr, subject, body, kind, created_at) VALUES(?,?,?,?,?,?,?)",
                      (dept or depts.current(), who, to_addr, subject, body, kind, stamp()))
    mid = cur.lastrowid
    saved = []
    if files:
        d = os.path.join(out_dir(), str(mid))
        os.makedirs(d, exist_ok=True)
        for name, data in files:
            p = os.path.join(d, os.path.basename(name))
            if isinstance(data, (bytes, bytearray)):
                with open(p, "wb") as fh:
                    fh.write(data)
            else:
                shutil.copyfile(data, p)
            saved.append(p)
    con.execute("UPDATE mail_queue SET files=? WHERE id=?", (json.dumps(saved), mid))
    con.commit()
    con.close()
    WAKE.set()
    return mid


def _message(row):
    msg = EmailMessage()
    name = gset("mail_name") or "TOPS Result Web"
    msg["From"] = f"{name} <{sender()}>"
    msg["To"] = row["to_addr"]
    msg["Subject"] = row["subject"]
    msg.set_content(row["body"] or "")
    for p in json.loads(row["files"] or "[]"):
        if not os.path.exists(p):
            continue
        with open(p, "rb") as fh:
            data = fh.read()
        ext = os.path.splitext(p)[1].lower()
        mt = {".pdf": ("application", "pdf"), ".xlsx": ("application", "vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
              ".docx": ("application", "vnd.openxmlformats-officedocument.wordprocessingml.document"),
              ".zip": ("application", "zip")}.get(ext, ("application", "octet-stream"))
        msg.add_attachment(data, maintype=mt[0], subtype=mt[1], filename=os.path.basename(p))
    return msg


def _smtp():
    host = gset("mail_host") or "smtp.gmail.com"
    port = int(gset("mail_port") or 587)
    ctx = ssl.create_default_context()
    if port == 465:
        s = smtplib.SMTP_SSL(host, port, timeout=40, context=ctx)
    else:
        s = smtplib.SMTP(host, port, timeout=40)
        s.ehlo()
        s.starttls(context=ctx)
        s.ehlo()
    s.login(gset("mail_user"), gset("mail_pass").replace(" ", ""))
    return s


SEND_LOCK = threading.Lock()


def send_waiting(limit=20):
    """Send what is waiting -> (sent, error text). Called by the worker and by 'Send now' (never both at once, so
    nothing goes twice)."""
    with SEND_LOCK:
        return _send_waiting(limit)


class _GmailApi:
    """Sends like an SMTP connection, but through the Gmail web API (port 443, open on every host)."""

    def __init__(self):
        import cloudsync
        self.d = cloudsync.Drive(gset("mail_google_token"))
        self.d.token()                                         # fails here if the link is no longer valid

    def send_message(self, msg):
        import requests
        r = requests.post("https://gmail.googleapis.com/upload/gmail/v1/users/me/messages/send",
                          params={"uploadType": "media"}, data=msg.as_bytes(), timeout=120,
                          headers={"Authorization": "Bearer " + self.d.token(), "Content-Type": "message/rfc822"})
        if r.status_code == 400 and "Invalid To" in r.text:
            raise smtplib.SMTPRecipientsRefused({})
        if r.status_code >= 400:
            raise OSError(f"Gmail said {r.status_code}: {r.text[:200]}")

    def quit(self):
        pass


def _connect():
    if google_on():
        try:
            return _GmailApi()
        except Exception as exc:                               # noqa: BLE001
            raise smtplib.SMTPAuthenticationError(401, str(exc)) from exc
    return _smtp()


def _send_waiting(limit):
    if not configured():
        return 0, "The Admin has not set up the email account yet."
    con = depts.raw(depts.MAIN)
    rows = con.execute("SELECT * FROM mail_queue WHERE status='wait' ORDER BY id LIMIT ?", (limit,)).fetchall()
    if not rows:
        con.close()
        return 0, ""
    sent, err = 0, ""
    STATE["last_try"] = time.time()
    try:
        s = _connect()
    except smtplib.SMTPAuthenticationError:
        err = ("Google no longer accepts the email link. On the Email page press Send email with my Gmail again."
               if google_on() else
               "The email account refused the password. For Gmail use an App password (Google Account, Security,"
               " 2-Step Verification, App passwords).")
        STATE["online"] = True
    except (OSError, smtplib.SMTPException) as exc:
        err = f"No connection to the email server (no internet?): {exc}"
        STATE["online"] = False
    else:
        STATE["online"] = True
        for r in rows:
            try:
                s.send_message(_message(r))
                con.execute("UPDATE mail_queue SET status='sent', sent_at=?, error='' WHERE id=?", (stamp(), r["id"]))
                shutil.rmtree(os.path.join(out_dir(), str(r["id"])), ignore_errors=True)
                sent += 1
            except smtplib.SMTPRecipientsRefused:
                con.execute("UPDATE mail_queue SET status='failed', error='This address was refused.' WHERE id=?",
                            (r["id"],))
            except (OSError, smtplib.SMTPException) as exc:
                err = str(exc)
                con.execute("UPDATE mail_queue SET tries=tries+1, error=? WHERE id=?", (str(exc)[:300], r["id"]))
                break
        try:
            s.quit()
        except Exception:                                      # noqa: BLE001
            pass
    if err:
        con.execute("UPDATE mail_queue SET tries=tries+1, error=? WHERE status='wait' AND id IN (%s)"
                    % ",".join(str(r["id"]) for r in rows), (err[:300],))
    con.commit()
    con.close()
    STATE["last_error"] = err
    return sent, err


# ------------------------------------------------------------- daily backups ---
def backup_targets():
    to = [a.strip() for a in (gset("mail_backup_to") or "").replace(";", ",").split(",") if "@" in a]
    if to:
        return to
    try:
        con = depts.raw(depts.MAIN)
        to = [r[0] for r in con.execute("SELECT email FROM users WHERE role='admin' AND email_ok=1 AND email<>''"
                                        " AND COALESCE(guest_of,'')=''")]
        con.close()
    except Exception:                                          # noqa: BLE001
        to = []
    return to


def queue_backups(auto, reason="email"):
    """Make a fresh backup of every department and put it in the queue for the Admin -> number of emails."""
    to = backup_targets()
    if not to:
        return 0
    try:                    # 3.0 Nov: an older backup still waiting (no internet) is replaced by this newer one
        con = depts.raw(depts.MAIN)
        con.execute("UPDATE mail_queue SET status='replaced' WHERE kind='backup' AND status='wait'")
        con.commit()
        con.close()
    except Exception:                                          # noqa: BLE001
        pass
    n = 0
    for k in depts.keys():
        n += _queue_dept_backup(auto, k, to, reason, "backup")
    gput("mail_backup_last", datetime.now().strftime("%Y-%m-%d"))
    return n


def _queue_dept_backup(auto, k, to, reason, kind):
    """One department's fresh backup -> queued emails to the addresses in to (number of emails)."""
    day = datetime.now().strftime("%d/%m/%Y")
    try:
        b = auto._for(k)
        name = b.make(reason, force=True)
        path = b.path_of(name) if name else None
    except Exception as exc:                                   # noqa: BLE001
        print(f"  (email backup of {k}: {exc})")
        return 0
    if not path:
        return 0
    dname = depts.name_of(k)
    parts = []
    if os.path.getsize(path) <= MAX_BYTES:
        parts = [(os.path.basename(path), path)]
    else:                                                      # too big: the database alone, compressed
        dbz = os.path.join(os.path.dirname(path), name.replace(".zip", "_database_only.zip"))
        with zipfile.ZipFile(path) as zin, zipfile.ZipFile(dbz, "w", zipfile.ZIP_DEFLATED) as zout:
            zout.writestr("results.db", zin.read("results.db"))
        if os.path.getsize(dbz) <= MAX_BYTES:
            parts = [(os.path.basename(dbz), dbz)]
        else:                                                  # still too big: numbered parts (7-Zip joins them)
            with open(dbz, "rb") as fh:
                i = 1
                while True:
                    chunk = fh.read(MAX_BYTES)
                    if not chunk:
                        break
                    parts.append((f"{os.path.basename(dbz)}.{i:03d}", chunk))
                    i += 1
    total, n = len(parts), 0
    for i, part in enumerate(parts, 1):
        subj = f"Backup: {dname} ({day})" + (f", part {i} of {total}" if total > 1 else "")
        body = (f"Automatic backup of {dname}, made {stamp()}.\n\nKeep this email. To put the data back: in the app,"
                " Backup & Restore, upload this file.\n"
                + ("\nThis backup is in parts: save all of them in one folder and open the .001 file with 7-Zip"
                   " to join them.\n" if total > 1 else ""))
        for addr in to:
            queue(addr, subj, body, [part], kind=kind, who="(automatic)", dept=k)
            n += 1
    return n


# ---- 3.0 Nov: the HOD gets the backup of HIS department in his own email (settings kept per department) ----
def hod_key(name, k):
    return f"hodbk_{name}|{k}"


def hod_targets(k):
    to = [a.strip() for a in (gset(hod_key("to", k)) or "").replace(";", ",").split(",") if "@" in a]
    if to:
        return to
    try:
        con = depts.raw(k)
        to = [r[0] for r in con.execute("SELECT email FROM users WHERE role='hod' AND email_ok=1 AND email<>''"
                                        " AND COALESCE(guest_of,'')=''")]
        con.close()
    except Exception:                                          # noqa: BLE001
        to = []
    return to


def queue_hod_backup(auto, k, reason="email"):
    to = hod_targets(k)
    if not to:
        return 0
    try:
        con = depts.raw(depts.MAIN)
        con.execute("UPDATE mail_queue SET status='replaced' WHERE kind='hodbackup' AND status='wait' AND dept=?", (k,))
        con.commit()
        con.close()
    except Exception:                                          # noqa: BLE001
        pass
    n = _queue_dept_backup(auto, k, to, reason, "hodbackup")
    gput(hod_key("last", k), datetime.now().strftime("%Y-%m-%d"))
    return n


def _due(last, hour, now=None):
    now = now or datetime.now()
    if last == now.strftime("%Y-%m-%d"):
        return False
    if now.hour >= hour:
        return True
    return bool(last) and last < (now - timedelta(days=1)).strftime("%Y-%m-%d")


def hod_backup_due(k, now=None):
    try:
        hour = int(gset(hod_key("hour", k), "13") or 13)
    except ValueError:
        hour = 13
    return _due(gset(hod_key("last", k)), hour, now)


def backup_due(now=None):
    """3.0 Nov: one Gmail backup a day, at the first chance after the chosen hour (13:00 by default), so it goes even
    when the PC is switched off in the evening; if a whole day was missed, at once."""
    now = now or datetime.now()
    last = gset("mail_backup_last")
    today = now.strftime("%Y-%m-%d")
    if last == today:
        return False
    try:
        hour = int(gset("mail_backup_hour", "13") or 13)
    except ValueError:
        hour = 13
    if now.hour >= hour:
        return True
    return bool(last) and last < (now - timedelta(days=1)).strftime("%Y-%m-%d")


def worker(auto):
    """Every minute (or at once when something is queued): send what waits; once a day after 5 pm, the backups."""
    while True:
        WAKE.wait(60)
        WAKE.clear()
        try:
            if configured():
                if gset("mail_backup", "1") == "1" and backup_due() and backup_targets():
                    queue_backups(auto)
                for k in depts.keys():             # 3.0 Nov: each HOD's own daily backup
                    if gset(hod_key("on", k)) == "1" and hod_backup_due(k) and hod_targets(k):
                        queue_hod_backup(auto, k)
                for job in EXTRA:
                    try:
                        job()
                    except Exception as exc:                   # noqa: BLE001
                        STATE["last_error"] = str(exc)
                send_waiting()
        except Exception as exc:                               # noqa: BLE001 - never stop
            STATE["last_error"] = str(exc)


def start(auto):
    if os.environ.get("TOPS_MAIL_WORKER") == "0":          # tests send by hand
        return
    if STATE["thread"] is None:
        t = threading.Thread(target=worker, args=(auto,), daemon=True, name="mail")
        t.start()
        STATE["thread"] = t


# ===================================================================== pages ===
def register(A):
    from flask import abort, flash, redirect, render_template, request, session, url_for

    app, db = A.app, A.db
    con = A.connect()
    con.executescript(SCHEMA)
    con.commit()
    con.close()

    def me_mail():
        u = A.current_user()
        return (u["email"] or "") if u and u["email_ok"] else ""

    app.add_template_global(me_mail, "my_email")
    app.add_template_global(configured, "mail_ready")

    def sheet_bytes(s, ext):
        X = A.X
        L = X.layout(s, A.sheet_scores(s["id"]), A.sheet_cfg(s), *A.sheet_inst(s))
        maker = {"xlsx": X.to_xlsx, "docx": X.to_docx, "pdf": X.to_pdf}[ext]
        buf = maker(L, A.logo_file(), A.sign_info(s))
        if ext == "pdf" and s["status"] == "APPROVED" and getattr(A, "verify_stamp", None):
            buf = A.verify_stamp(buf, "sheet", s["id"])
        return buf.getvalue() if hasattr(buf, "getvalue") else buf.read()

    def mail_sheet(s, to, exts, why):
        files = [(A.export_name(s, e), sheet_bytes(s, e)) for e in exts]
        body = (f"{s['course_code']} {s['course_title'] or ''}\n{s['level']} {s['programme'] or ''}, {s['semester']}"
                f" Semester {s['session']}\n{depts.name_of(depts.current())}\n\n{why}\n\nSent by TOPS Result Web.")
        return queue(to, f"Result: {s['course_code']} {s['level']} ({s['semester']} {s['session']})", body, files,
                     kind="result", who=A.current_user()["username"] if A.current_user() else "")

    # every result sent to the HOD: a copy to the lecturer (if he wants it)
    orig_send = A.send_sheet

    def send_sheet(s):
        out = orig_send(s)
        try:
            o = db().execute("SELECT email, email_ok, mail_on_send FROM users WHERE id=?", (s["owner_id"],)).fetchone()
            if o and o["email_ok"] and o["email"] and o["mail_on_send"]:
                fresh = db().execute(
                    "SELECT s.*, u.full_name AS owner_name, u.username AS owner_username,"
                    " r.full_name AS reviewer_name, r.role AS reviewer_role FROM sheets s"
                    " JOIN users u ON u.id = s.owner_id LEFT JOIN users r ON r.id = s.reviewed_by WHERE s.id=?",
                    (s["id"],)).fetchone()
                mail_sheet(fresh, o["email"], ["pdf"], "A copy of the result you sent to the HOD.")
        except Exception as exc:                               # noqa: BLE001 - sending a result never fails for this
            print(f"  (email copy not queued: {exc})")
        return out

    A.send_sheet = send_sheet
    A.mail_sheet = mail_sheet
    A.sheet_bytes = sheet_bytes

    @app.route("/sheet/<int:sheet_id>/email", methods=["POST"])
    @A.login_required
    def sheet_email(sheet_id):
        s = A.get_sheet(sheet_id)
        if s is None:
            abort(404)
        to = me_mail()
        if not to:
            flash("Add and confirm your email first (My Account, 📧 My email).", "warn")
            return redirect(url_for("account") + "#email")
        exts = [e for e in ("pdf", "docx", "xlsx") if request.form.get(e)] or ["pdf"]
        mail_sheet(s, to, exts, "The copy you asked for.")
        A.log("result emailed", sheet_id, ", ".join(exts))
        db().commit()
        flash(f"📧 {', '.join(e.upper() for e in exts)} of {s['course_code']} is on its way to {to}"
              + ("." if STATE.get("online") is not False else ": no internet now, it waits and goes out by itself"
                                                               " when the internet comes back."), "ok")
        return redirect(request.referrer or url_for("sheet_view", sheet_id=sheet_id))

    # ------------------------------------------------------------ my email ---
    @app.route("/account/email", methods=["POST"])
    @A.login_required
    def account_email():
        u = A.current_user()
        f = request.form
        act = f.get("act")
        if act == "code":
            addr = (f.get("email") or "").strip().lower()
            if not configured():
                flash("Email sending is not set up in the app yet: ask the person who looks after the app to set up 📧 Email.", "error")
            elif "@" not in addr or "." not in addr.split("@")[-1] or " " in addr:
                flash("Type a correct email address, e.g. name@gmail.com.", "error")
            else:
                code = f"{random.SystemRandom().randint(0, 999999):06d}"
                session["mail_code"] = {"email": addr, "code": code, "t": int(time.time())}
                queue(addr, "Your code for TOPS Result Web",
                      f"Hello {u['full_name']},\n\nYour code is: {code}\n\nType it in My Account to confirm this email."
                      " It works for 30 minutes.\nIf you did not ask for it, ignore this email.", kind="code",
                      who=u["username"])
                sent, err = send_waiting(5)
                flash(f"📧 A 6-digit code was sent to {addr}. Type it below." if not err else
                      f"The code is waiting to be sent to {addr} ({err}). It goes out when this PC has internet.",
                      "ok" if not err else "warn")
        elif act == "confirm":
            c = session.get("mail_code") or {}
            if not c or int(time.time()) - c.get("t", 0) > 1800:
                flash("The code has expired. Ask for a new one.", "error")
            elif (f.get("code") or "").strip() != c["code"]:
                flash("Wrong code. Look at the newest email from TOPS Result Web.", "error")
            else:
                db().execute("UPDATE users SET email=?, email_ok=1 WHERE id=?", (c["email"], u["id"]))
                session.pop("mail_code", None)
                A.log("email confirmed", None, c["email"])
                flash(f"✔ {c['email']} is confirmed. Your copies will go there.", "ok")
        elif act == "prefs":
            db().execute("UPDATE users SET mail_on_send=? WHERE id=?", (1 if f.get("mail_on_send") else 0, u["id"]))
            flash("Saved.", "ok")
        elif act == "remove":
            db().execute("UPDATE users SET email='', email_ok=0 WHERE id=?", (u["id"],))
            flash("Email removed.", "ok")
        db().commit()
        return redirect(url_for("account") + "#email")

    # --------------------------------------------------------- Admin setup ---
    @app.route("/email-setup", methods=["GET", "POST"])
    @A.roles_required("admin")
    def mail_setup():
        if request.method == "POST":
            f = request.form
            act = f.get("act")
            if act == "save":
                gput("mail_host", (f.get("host") or "smtp.gmail.com").strip())
                gput("mail_port", str(int(f.get("port") or 587)))
                gput("mail_user", (f.get("user") or "").strip())
                gput("mail_name", (f.get("name") or "TOPS Result Web").strip())
                if (f.get("password") or "").strip():
                    gput("mail_pass", f.get("password").strip())
                gput("mail_backup", "1" if f.get("backup") else "0")
                gput("mail_backup_to", (f.get("backup_to") or "").strip())
                flash("Saved.", "ok")
            elif act == "test":
                to = (f.get("to") or gset("mail_user")).strip()
                queue(to, "Test from TOPS Result Web", "If you can read this, the app can send email.", kind="test",
                      who=A.current_user()["username"])
                sent, err = send_waiting(5)
                flash(f"✔ Test email sent to {to}." if sent and not err else f"Not sent: {err}",
                      "ok" if sent and not err else "error")
            elif act == "backup_now":
                n = queue_backups(A.AUTO, "email_now")
                sent, err = send_waiting(50) if n else (0, "")
                flash(f"📦 {n} backup email(s) made" + (f", {sent} sent." if not err else f": waiting ({err})")
                      if n else "Add the Admin's email first (below, or in My Account).", "ok" if n else "error")
            elif act == "send":
                sent, err = send_waiting(50)
                flash(f"{sent} email(s) sent." if not err else f"{sent} sent. {err}", "ok" if not err else "warn")
            elif act == "google_off":
                gput("mail_google_token", "")
                gput("mail_google_email", "")
                flash("Email through Google is off.", "ok")
            elif act in ("retry", "delete"):
                c = depts.raw(depts.MAIN)
                mid = int(f.get("id") or 0)
                if act == "retry":
                    c.execute("UPDATE mail_queue SET status='wait', tries=0, error='' WHERE id=?", (mid,))
                else:
                    c.execute("DELETE FROM mail_queue WHERE id=? AND status<>'sent'", (mid,))
                    shutil.rmtree(os.path.join(out_dir(), str(mid)), ignore_errors=True)
                c.commit()
                c.close()
                WAKE.set()
            A.log("email setup", None, act or "")
            db().commit()
            return redirect(url_for("mail_setup"))
        c = depts.raw(depts.MAIN)
        rows = [dict(r) for r in c.execute("SELECT * FROM mail_queue ORDER BY id DESC LIMIT 40")]
        waiting = c.execute("SELECT COUNT(*) FROM mail_queue WHERE status='wait'").fetchone()[0]
        c.close()
        for r in rows:
            r["dept_name"] = depts.short_of(r["dept"]) if r["dept"] and depts.entry(r["dept"]) else ""
        cfg = {k: gset("mail_" + k) for k in ("host", "port", "user", "name", "backup_to", "backup_last")}
        cfg["host"] = cfg["host"] or "smtp.gmail.com"
        cfg["port"] = cfg["port"] or "587"
        cfg["backup"] = gset("mail_backup", "1") == "1"
        cfg["has_pass"] = bool(gset("mail_pass"))
        cfg["google"] = gset("mail_google_email") if google_on() else ""
        return render_template("mail_setup.html", cfg=cfg, rows=rows, waiting=waiting, state=STATE,
                               targets=backup_targets())

    start(A.AUTO)
