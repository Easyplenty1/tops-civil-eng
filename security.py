"""Forgot password with a security question (v3.9.3), or a code sent to the confirmed email (3.0 Nov).

Email (3.0 Nov): type the username OR the email address; if the account has a confirmed email (My Account,
📧 My email) and the app's email is set up, "Email me a code" sends a 6-digit code to it. The code works for
15 minutes and only once; 5 wrong codes cancel it (a new one can be asked for); one new code a minute at most.

Each user chooses a security question and answer (when creating the account, or under My Account).
On the sign-in page "Forgot password?": type the username -> the question is shown -> type the answer and
a new password -> the password is changed and the user is signed in straight away.
Answers are stored hashed and compared without caring about capitals or extra spaces.
Five wrong answers lock that username's reset for 15 minutes.
"""
import re
from datetime import datetime, timedelta

QUESTIONS = [
    "What is your name?",
    "What is your mother's maiden name?",
    "What was the name of your first school?",
    "In which town were you born?",
    "What is your favourite food?",
    "What is the name of your best childhood friend?",
    "What was your first phone number?",
]
SCHEMA = """
CREATE TABLE IF NOT EXISTS reset_tries (
    username TEXT PRIMARY KEY COLLATE NOCASE, n INTEGER NOT NULL DEFAULT 0, until TEXT
);
CREATE TABLE IF NOT EXISTS reset_codes (
    username TEXT PRIMARY KEY COLLATE NOCASE, code_hash TEXT NOT NULL, until TEXT NOT NULL,
    sent_at TEXT NOT NULL, n INTEGER NOT NULL DEFAULT 0
);
"""
CODE_MINUTES = 15


def mask_email(e):
    """hassanisiaka11@gmail.com -> ha***********@gmail.com"""
    e = e or ""
    if "@" not in e:
        return e
    a, b = e.split("@", 1)
    return (a[:2] + "*" * max(len(a) - 2, 1)) + "@" + b


def norm_answer(a):
    return " ".join(str(a or "").lower().split())


def loose_answer(a):
    """v3.0 (Nov): answers are compared loosely: capitals, spaces, full stops, commas, apostrophes, hyphens and
    Yoruba tone marks do not matter. "St. Mary's", "st marys" and "STMARYS" are the same; "Ṣakí" = "Saki"."""
    import unicodedata
    s = unicodedata.normalize("NFKD", str(a or "").lower())
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", "", s)


def answer_ok(stored, a):
    from werkzeug.security import check_password_hash
    if not stored:
        return False
    return any(check_password_hash(stored, x) for x in {loose_answer(a), norm_answer(a)})


def register(A):
    from flask import flash, g, redirect, render_template, request, session, url_for
    from werkzeug.security import check_password_hash, generate_password_hash
    import secrets

    app, db, log = A.app, A.db, A.log
    con = A.connect()
    con.executescript(SCHEMA)
    cols = {r[1] for r in con.execute("PRAGMA table_info(users)")}
    for c in ("sec_q", "sec_a"):
        if c not in cols:
            con.execute(f"ALTER TABLE users ADD COLUMN {c} TEXT NOT NULL DEFAULT ''")
    # v3.9.3: the administrator account is "Easyplenty" (password 123) — renamed once from "admin"
    done = con.execute("SELECT value FROM settings WHERE key='easyplenty_admin'").fetchone()
    if not done:
        has_e = con.execute("SELECT id FROM users WHERE username='Easyplenty'").fetchone()
        old = con.execute("SELECT id FROM users WHERE username='admin'").fetchone()
        if not has_e and old:
            con.execute("UPDATE users SET username='Easyplenty', password_hash=?, must_change=0 WHERE id=?",
                        (generate_password_hash("123"), old[0]))
            print("  The administrator account is now  Easyplenty  (password 123)")
        e = con.execute("SELECT id, sec_q FROM users WHERE username='Easyplenty'").fetchone()
        if e and not e[1]:
            con.execute("UPDATE users SET sec_q=?, sec_a=? WHERE id=?",
                        ("What is your name?", generate_password_hash(norm_answer("Aduke")), e[0]))
        con.execute("INSERT OR REPLACE INTO settings(key, value) VALUES('easyplenty_admin', '1')")
    con.commit()
    con.close()
    app.add_template_global(QUESTIONS, "SEC_QUESTIONS")

    def set_question(uid, q, a):
        db().execute("UPDATE users SET sec_q=?, sec_a=? WHERE id=?",
                     (" ".join(q.split())[:160], generate_password_hash(loose_answer(a)), uid))

    A.set_security_question = set_question

    def read_question(f):
        q = f.get("sec_q") or ""
        if q == "__own__":
            q = (f.get("sec_q_own") or "").strip()
        a = f.get("sec_a")                               # v3.0 (Nov): the field has a new name on every page,
        if a is None and f.get("sec_fx"):                # so the browser never fills in an old answer
            a = f.get("sec_a_" + "".join(ch for ch in f.get("sec_fx") if ch.isdigit()))
        return q, (a or "")

    A.read_security_question = read_question
    A.security_answer_ok = answer_ok

    def preset_answer(u):
        """The administrator's answer set by the app at install (What is your name? -> Aduke), never changed."""
        return bool(u and u["sec_a"]) and answer_ok(u["sec_a"], "Aduke")

    app.add_template_global(preset_answer, "sec_preset")

    def locked(username):
        r = db().execute("SELECT * FROM reset_tries WHERE username=?", (username,)).fetchone()
        if r and r["until"] and r["until"] > datetime.now().isoformat(timespec="seconds"):
            return r["until"][11:16]
        return None

    def fail(username):
        r = db().execute("SELECT n FROM reset_tries WHERE username=?", (username,)).fetchone()
        n = (r[0] if r else 0) + 1
        until = (datetime.now() + timedelta(minutes=15)).isoformat(timespec="seconds") if n >= 5 else None
        db().execute("INSERT INTO reset_tries(username, n, until) VALUES(?,?,?) ON CONFLICT(username)"
                     " DO UPDATE SET n=excluded.n, until=excluded.until", (username, 0 if until else n, until))
        db().commit()
        return 5 - n if not until else 0

    def mail_ready():
        try:
            import mailer
            return mailer.configured()
        except Exception:                                  # noqa: BLE001
            return False

    def has_email(u):
        return bool(u and u["email_ok"] and (u["email"] or "").strip())

    def sign_in(u, how):
        d = A.current_dept()
        session.clear()
        session["dept"] = session["home"] = d            # 3.0 Nov: the department of this account
        session["uname"] = u["username"]
        session["uid"] = u["id"]                         # signed in straight away
        session["csrf"] = secrets.token_hex(16)
        session.permanent = True
        g.pop("user", None)
        log(f"password reset ({how})")
        db().commit()
        flash(f"Welcome back, {u['full_name']}: your password has been changed.", "ok")
        return redirect(url_for("dashboard"))

    def new_pw_ok(new, conf):
        if len(new) < 4:
            flash("New password must be at least 4 characters.", "error")
            return False
        if new != conf:
            flash("The two new passwords do not match.", "error")
            return False
        return True

    def send_code(u):
        """-> True when a code was made and put in the email queue."""
        import random
        import mailer
        r = db().execute("SELECT sent_at FROM reset_codes WHERE username=?", (u["username"],)).fetchone()
        if r and r[0] > (datetime.now() - timedelta(seconds=60)).isoformat(timespec="seconds"):
            flash("A code was sent less than a minute ago. Check your email (also Spam), or wait a minute and ask"
                  " again.", "warn")
            return True
        code = f"{random.SystemRandom().randint(0, 999999):06d}"
        until = (datetime.now() + timedelta(minutes=CODE_MINUTES)).isoformat(timespec="seconds")
        db().execute("INSERT INTO reset_codes(username, code_hash, until, sent_at, n) VALUES(?,?,?,?,0)"
                     " ON CONFLICT(username) DO UPDATE SET code_hash=excluded.code_hash, until=excluded.until,"
                     " sent_at=excluded.sent_at, n=0",
                     (u["username"], generate_password_hash(code), until,
                      datetime.now().isoformat(timespec="seconds")))
        db().commit()
        mailer.queue(u["email"], f"Your password reset code: {code}",
                     f"Hello {u['full_name']},\n\nSomebody (probably you) asked to reset the password of"
                     f" {u['username']} in {A.APP_NAME}.\n\nYour code is: {code}\n\nType it on the"
                     f" \"Forgot password\" page. It works for {CODE_MINUTES} minutes and only once.\n\nIf you did"
                     " not ask for it, ignore this email: your password stays the same.\n",
                     kind="code", who=u["username"])
        try:
            _, err = mailer.send_waiting(5)
        except Exception as exc:                           # noqa: BLE001
            err = str(exc)
        log("password reset code sent", None, mask_email(u["email"]))
        db().commit()
        if err:
            flash(f"The code is waiting to be sent to {mask_email(u['email'])}: this PC has no internet now"
                  f" ({err[:80]}). It goes out by itself when it has.", "warn")
        else:
            flash(f"📧 A 6-digit code was sent to {mask_email(u['email'])}. Check your email (also Spam) and type"
                  " it below.", "ok")
        return True

    @app.route("/forgot", methods=["GET", "POST"])
    def forgot():
        f = request.form
        username = (f.get("username") or request.args.get("username") or "").strip()
        u = db().execute("SELECT * FROM users WHERE username=?", (username,)).fetchone() if username else None
        if not u and "@" in username:                     # 3.0 Nov: the confirmed email address works too
            u = db().execute("SELECT * FROM users WHERE lower(email)=lower(?) AND email_ok=1", (username,)).fetchone()
        step = "who"
        can_mail = has_email(u) and mail_ready()
        if request.method == "POST" and u and f.get("step") in ("how_mail", "code"):
            step = "code"
            if (u["status"] or "active") == "pending":
                flash("This account is still waiting for approval by the HOD.", "warn")
                step = "who"
            elif not can_mail:
                flash("This account has no confirmed email, or email sending is not set up in the app.", "error")
                step = "answer" if u["sec_q"] and u["sec_a"] else "who"
            elif f.get("step") == "how_mail" or f.get("resend"):
                send_code(u)
            else:
                r = db().execute("SELECT * FROM reset_codes WHERE username=?", (u["username"],)).fetchone()
                code = "".join(ch for ch in (f.get("code") or "") if ch.isdigit())
                if not r:
                    flash("Ask for a code first.", "error")
                elif r["until"] < datetime.now().isoformat(timespec="seconds"):
                    db().execute("DELETE FROM reset_codes WHERE username=?", (u["username"],))
                    db().commit()
                    flash(f"That code is older than {CODE_MINUTES} minutes. Press \"Send a new code\".", "error")
                elif not check_password_hash(r["code_hash"], code):
                    n = r["n"] + 1
                    if n >= 5:
                        db().execute("DELETE FROM reset_codes WHERE username=?", (u["username"],))
                        flash("5 wrong codes: that code is cancelled. Press \"Send a new code\".", "error")
                    else:
                        db().execute("UPDATE reset_codes SET n=? WHERE username=?", (n, u["username"]))
                        flash(f"That code is not correct. {5 - n} more tries.", "error")
                    db().commit()
                elif new_pw_ok(f.get("new", ""), f.get("confirm", "")):
                    db().execute("UPDATE users SET password_hash=?, must_change=0 WHERE id=?",
                                 (generate_password_hash(f.get("new", "")), u["id"]))
                    db().execute("DELETE FROM reset_codes WHERE username=?", (u["username"],))
                    db().execute("DELETE FROM reset_tries WHERE username=?", (u["username"],))
                    return sign_in(u, "email code")
            return render_template("forgot.html", step=step, u=u, username=u["username"],
                                   masked=mask_email(u["email"]), can_mail=can_mail, minutes=CODE_MINUTES)
        if request.method == "POST":
            if not u and username and getattr(A, "student_reset_request", None) and A.student_reset_request(username):
                flash("Your request has been sent. The HOD or Examiner will reset your password to 123, then sign in "
                      "with your matric number and 123, and choose a new one.", "ok")
                return redirect(url_for("login"))
            if not u:
                flash("No staff account or student with that username / matric number.", "error")
            elif (u["status"] or "active") == "pending":
                flash("This account is still waiting for approval by the HOD.", "warn")
            elif f.get("step") not in ("answer", "how_q") and can_mail:
                step = "how"                                   # 3.0 Nov: choose: email code or question
            elif not u["sec_q"] or not u["sec_a"]:
                flash("This account has no security question and no confirmed email yet: ask the HOD to reset your"
                      " password from Staff accounts.", "warn")
            elif locked(u["username"]):
                flash(f"Too many wrong answers: try again after {locked(u['username'])}.", "error")
            elif f.get("step") != "answer":
                step = "answer"
            else:
                step = "answer"
                new, conf = f.get("new", ""), f.get("confirm", "")
                ans = f.get("answer")
                if ans is None and f.get("ans_fx"):
                    ans = f.get("answer_" + "".join(ch for ch in f.get("ans_fx") if ch.isdigit()))
                if not answer_ok(u["sec_a"], ans):
                    left = fail(u["username"])
                    flash("That answer is not correct." + (f" {left} more tries." if left else
                                                            " Locked for 15 minutes."), "error")
                elif new_pw_ok(new, conf):
                    db().execute("UPDATE users SET password_hash=?, must_change=0 WHERE id=?",
                                 (generate_password_hash(new), u["id"]))
                    db().execute("DELETE FROM reset_tries WHERE username=?", (u["username"],))
                    db().execute("DELETE FROM reset_codes WHERE username=?", (u["username"],))
                    return sign_in(u, "security question")
        return render_template("forgot.html", step=step, u=u, username=(u["username"] if u else username),
                               masked=mask_email(u["email"]) if u else "", can_mail=can_mail, minutes=CODE_MINUTES)
