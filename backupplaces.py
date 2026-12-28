"""3.0 Nov: backups kept in two places besides the PC itself, so a disk failure on the host PC loses nothing.

1. PC (as before): automatic backups in <data>\\auto_backups (every 15 minutes when something changed, at sign-out).
2. Second place: every automatic backup is also copied to a folder the Admin chooses on ANOTHER disk: a flash drive,
   a D: drive, an external disk or a shared folder on another PC (\\\\OTHER-PC\\Backups). Works without internet.
   The newest 20 of each department are kept there. If the drive is not plugged in, the copy is made when it is back.
3. Gmail: one full backup a day by email, at the first chance after the chosen hour (13:00 by default). Without
   internet it waits and goes out by itself later; if a whole day was missed it goes at once. An older backup that
   is still waiting is replaced by the newer one, so only the latest goes out.
The Backup pages show when each copy was last made, with a warning when one is more than 2 days old.
"""
import glob
import os
import shutil
import threading
from datetime import datetime, timedelta

import mailer

KEEP = 20
STALE_DAYS = 2
_LOCK = threading.Lock()
SUB = "TOPS_Result_Backups"


def mirror_root():
    return (mailer.gset("backup_mirror") or "").strip()


def _dest(key):
    return os.path.join(mirror_root(), SUB, key or "main")


def copy_one(key, path):
    """Copy one backup zip to the second place -> True when copied."""
    root = mirror_root()
    if not root or not path or not os.path.isfile(path):
        return False
    with _LOCK:
        try:
            d = _dest(key)
            os.makedirs(d, exist_ok=True)
            target = os.path.join(d, os.path.basename(path))
            if not os.path.exists(target) or os.path.getsize(target) != os.path.getsize(path):
                tmp = target + ".part"
                shutil.copy2(path, tmp)
                os.replace(tmp, target)
            olds = sorted(glob.glob(os.path.join(d, "auto_*.zip")), reverse=True)
            for p in olds[KEEP:]:
                try:
                    os.remove(p)
                except OSError:
                    pass
            mailer.gput("mirror_last", datetime.now().strftime("%Y-%m-%d %H:%M"))
            mailer.gput("mirror_err", "")
            return True
        except Exception as exc:                               # noqa: BLE001 - a missing drive never stops the app
            mailer.gput("mirror_err", f"{datetime.now():%d/%m/%Y %H:%M}: {exc}"[:300])
            return False


def catch_up(A):
    """Copy the newest backup of every department if the second place does not have it yet (drive plugged back)."""
    if not mirror_root() or not getattr(A, "AUTO", None):
        return 0
    n = 0
    for k in A.dept_keys():
        try:
            b = A.AUTO._for(k)
            files = b.list()
            if files and copy_one(k, b.path_of(files[0]["name"])):
                n += 1
        except Exception:                                      # noqa: BLE001
            pass
    return n


def test_folder(path):
    """-> '' when the app can write there, else the reason."""
    path = (path or "").strip()
    if not path:
        return "Type the folder first."
    if not os.path.isabs(path) and not path.startswith("\\\\"):
        return "Type the full folder, for example E:\\ or D:\\TOPS Backups or \\\\OTHER-PC\\Backups."
    try:
        d = os.path.join(path, SUB)
        os.makedirs(d, exist_ok=True)
        t = os.path.join(d, "_test.txt")
        with open(t, "w") as fh:
            fh.write("TOPS Result Web can write here.")
        os.remove(t)
        return ""
    except Exception as exc:                                   # noqa: BLE001
        return f"The app cannot write to that folder ({exc}). Is the flash drive / disk plugged in?"


def same_disk(path, data_dir):
    """True when the second place is on the same disk as the app's data (it would not survive a disk failure)."""
    try:
        if os.name == "nt":
            a, b = os.path.splitdrive(os.path.abspath(path))[0].upper(), os.path.splitdrive(os.path.abspath(data_dir))[0].upper()
            return bool(a) and a == b
        return os.stat(path).st_dev == os.stat(data_dir).st_dev
    except OSError:
        return False


def _age(stamp):
    try:
        return datetime.now() - datetime.strptime(stamp[:16], "%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return None


def status(A):
    """What the Backup pages show about the three places."""
    pc_last = None
    try:
        for k in A.dept_keys():
            fs = A.AUTO._for(k).list()
            if fs and (pc_last is None or fs[0]["when"] > pc_last):
                pc_last = fs[0]["when"]
    except Exception:                                          # noqa: BLE001
        pass
    root = mirror_root()
    m_last = mailer.gset("mirror_last")
    g_on = mailer.gset("mail_backup", "1") == "1" and mailer.configured() and bool(mailer.backup_targets())
    g_last, g_wait = "", 0
    try:
        con = mailer.depts.raw(mailer.depts.MAIN)
        r = con.execute("SELECT MAX(sent_at) FROM mail_queue WHERE kind='backup' AND status='sent'").fetchone()
        g_last = r[0] or ""
        g_wait = con.execute("SELECT COUNT(*) FROM mail_queue WHERE kind='backup' AND status='wait'").fetchone()[0]
        con.close()
    except Exception:                                          # noqa: BLE001
        pass
    stale = timedelta(days=STALE_DAYS)

    def old(st):
        a = _age(st) if st else None
        return a is None or a > stale

    def pretty(st):
        try:
            return datetime.strptime(st[:16], "%Y-%m-%d %H:%M").strftime("%a %d %b %Y, %H:%M")
        except (TypeError, ValueError):
            return st or ""
    return {
        "pc_last": pc_last.strftime("%a %d %b %Y, %H:%M") if pc_last else "",
        "mirror": root, "mirror_last": pretty(m_last), "mirror_err": mailer.gset("mirror_err"),
        "mirror_old": bool(root) and old(m_last),
        "mirror_same_disk": bool(root) and same_disk(root, mailer.depts.root()),
        "gmail_on": g_on, "gmail_pref": mailer.gset("mail_backup", "1") == "1", "gmail_to": ", ".join(mailer.backup_targets()), "gmail_to_set": mailer.gset("mail_backup_to"), "gmail_last": pretty(g_last),
        "gmail_wait": g_wait, "gmail_old": g_on and old(g_last),
        "gmail_hour": int(mailer.gset("mail_backup_hour", "13") or 13),
        "mail_ready": mailer.configured(),
    }


def hod_status(A):
    """3.0 Nov: the HOD's view: this department's PC backups and its daily email to the HOD."""
    k = mailer.depts.current()
    pc_last = ""
    try:
        fs = A.AUTO._for(k).list()
        if fs:
            pc_last = fs[0]["when"].strftime("%a %d %b %Y, %H:%M")
    except Exception:                                          # noqa: BLE001
        pass
    last, wait = "", 0
    try:
        con = mailer.depts.raw(mailer.depts.MAIN)
        last = con.execute("SELECT MAX(sent_at) FROM mail_queue WHERE kind='hodbackup' AND status='sent' AND dept=?",
                           (k,)).fetchone()[0] or ""
        wait = con.execute("SELECT COUNT(*) FROM mail_queue WHERE kind='hodbackup' AND status='wait' AND dept=?",
                           (k,)).fetchone()[0]
        con.close()
    except Exception:                                          # noqa: BLE001
        pass
    on = mailer.gset(mailer.hod_key("on", k)) == "1"
    to = mailer.hod_targets(k)
    try:
        hour = int(mailer.gset(mailer.hod_key("hour", k), "13") or 13)
    except ValueError:
        hour = 13

    def pretty(st):
        try:
            return datetime.strptime(st[:16], "%Y-%m-%d %H:%M").strftime("%a %d %b %Y, %H:%M")
        except (TypeError, ValueError):
            return st or ""
    a = _age(last) if last else None
    return {"pc_last": pc_last, "on": on, "to": ", ".join(to), "to_set": mailer.gset(mailer.hod_key("to", k)),
            "hour": hour, "last": pretty(last), "wait": wait, "ready": mailer.configured(),
            "old": on and (a is None or a > timedelta(days=STALE_DAYS)), "dept": mailer.depts.name_of(k)}


# ---- 3.0 Nov: every Lecturer, Examiner and Project Coordinator: HIS OWN work to HIS own email ----------------------
OWN_ROLES = ("lecturer", "examiner", "coordinator")


def own_key(name, k, uid):
    return f"ubk_{name}|{k}|{uid}"


def own_targets(k, u):
    to = [a.strip() for a in (mailer.gset(own_key("to", k, u["id"])) or "").replace(";", ",").split(",") if "@" in a]
    if to:
        return to
    try:
        if u["email_ok"] and u["email"]:
            return [u["email"]]
    except (IndexError, KeyError):
        pass
    return []


def own_hour(k, uid):
    try:
        return max(0, min(23, int(mailer.gset(own_key("hour", k, uid), "13") or 13)))
    except ValueError:
        return 13


def queue_own(A, k, u, force=False):
    """Email one person his own backup -> 'sent' (queued), 'same' (nothing changed since the last one) or ''."""
    to = own_targets(k, u)
    if not to:
        return ""
    z, n, fp, fname = A.my_backup(u)
    today = datetime.now().strftime("%Y-%m-%d")
    mailer.gput(own_key("last", k, u["id"]), today)
    if not force and fp == mailer.gset(own_key("hash", k, u["id"])):
        return "same"
    try:
        con = mailer.depts.raw(mailer.depts.MAIN)
        con.execute("UPDATE mail_queue SET status='replaced' WHERE kind='mybackup' AND status='wait' AND dept=? AND who=?",
                    (k, u["username"]))
        con.commit()
        con.close()
    except Exception:                                          # noqa: BLE001
        pass
    day = datetime.now().strftime("%d/%m/%Y")
    body = (f"Hello {u['full_name']},\n\nThis is the backup of your own work in TOPS Result Web ({n} result sheet(s),"
            f" your folders, your Tab 2 settings and your signature), made {mailer.stamp()}.\n\nKeep this email. To put"
            " your work back: in the app, Backup & Restore, Restore backup, and choose this file.\n\nYou get this email"
            " only on a day your work changed.\n")
    for addr in to:
        mailer.queue(addr, f"Backup of my results: {u['full_name']} ({day})", body, [(fname, z)], kind="mybackup",
                     who=u["username"], dept=k)
    mailer.gput(own_key("hash", k, u["id"]), fp)
    return "sent"


def own_job(A):
    """Called by the mail worker every minute: each person whose email backup is on and is due today."""
    if not mailer.configured():
        return 0
    con = mailer.depts.raw(mailer.depts.MAIN)
    rows = con.execute("SELECT key FROM settings WHERE key LIKE 'ubk_on|%' AND value='1'").fetchall()
    con.close()
    n = 0
    for (key,) in rows:
        try:
            _, k, uid = key.split("|")
            uid = int(uid)
        except ValueError:
            continue
        if k not in mailer.depts.keys():
            continue
        if not mailer._due(mailer.gset(own_key("last", k, uid)), own_hour(k, uid)):
            continue
        with A.app.app_context():
            with mailer.depts.use(k):
                u = A.db().execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
                if not u or u["role"] not in OWN_ROLES:
                    continue
                if queue_own(A, k, u) == "sent":
                    n += 1
    return n


def own_status(A):
    u = A.current_user()
    k = mailer.depts.current()
    if not u:
        return {}
    last, wait = "", 0
    try:
        con = mailer.depts.raw(mailer.depts.MAIN)
        last = con.execute("SELECT MAX(sent_at) FROM mail_queue WHERE kind='mybackup' AND status='sent' AND dept=? AND who=?",
                           (k, u["username"])).fetchone()[0] or ""
        wait = con.execute("SELECT COUNT(*) FROM mail_queue WHERE kind='mybackup' AND status='wait' AND dept=? AND who=?",
                           (k, u["username"])).fetchone()[0]
        con.close()
    except Exception:                                          # noqa: BLE001
        pass
    try:
        last = datetime.strptime(last[:16], "%Y-%m-%d %H:%M").strftime("%a %d %b %Y, %H:%M") if last else ""
    except ValueError:
        pass
    return {"on": mailer.gset(own_key("on", k, u["id"])) == "1", "to": ", ".join(own_targets(k, u)),
            "to_set": mailer.gset(own_key("to", k, u["id"])), "hour": own_hour(k, u["id"]), "last": last,
            "wait": wait, "ready": mailer.configured()}


def own_overview(A):
    """For the person who looks after the app: who has the email backup on, and when it last went."""
    k = mailer.depts.current()
    out = []
    try:
        con = mailer.depts.raw(mailer.depts.MAIN)
        sent = dict(con.execute("SELECT who, MAX(sent_at) FROM mail_queue WHERE kind='mybackup' AND status='sent' AND dept=?"
                                " GROUP BY who", (k,)).fetchall())
        con.close()
        for u in A.db().execute("SELECT * FROM users WHERE role IN ('lecturer','examiner','coordinator')"
                                " ORDER BY role, full_name"):
            out.append({"name": u["full_name"], "role": u["role"], "on": mailer.gset(own_key("on", k, u["id"])) == "1",
                        "to": ", ".join(own_targets(k, u)), "last": (sent.get(u["username"]) or "")[:16]})
    except Exception:                                          # noqa: BLE001
        pass
    return out


def register(A):
    from flask import flash, redirect, request, url_for
    import persist

    app = A.app
    persist.AFTER_BACKUP.append(lambda b, path: copy_one(getattr(b, "key", None), path))
    persist.AFTER_TIMER.append(lambda: catch_up(A))
    app.add_template_global(lambda: status(A), "backup_places")

    app.add_template_global(lambda: hod_status(A), "hod_backup")

    app.add_template_global(lambda: own_status(A), "own_backup")
    app.add_template_global(lambda: own_overview(A), "own_backup_overview")
    mailer.EXTRA.append(lambda: own_job(A))

    @app.route("/backups/my-own-email", methods=["POST"])
    @A.roles_required(*OWN_ROLES)
    def own_backup_email():
        """3.0 Nov: a Lecturer / Examiner / Project Coordinator: his own backup to his own email."""
        f = request.form
        u = A.current_user()
        k = mailer.depts.current()
        act = f.get("action") or "save"
        if act == "save":
            to = (f.get("to") or "").strip()
            if to and not all("@" in a for a in to.replace(";", ",").split(",") if a.strip()):
                flash("Type a correct email address, for example yourname@gmail.com.", "error")
                return redirect(url_for("backups_page") + "#ownbackup")
            mailer.gput(own_key("on", k, u["id"]), "1" if f.get("on") else "0")
            mailer.gput(own_key("to", k, u["id"]), to)
            try:
                h = max(0, min(23, int(f.get("hour") or 13)))
            except ValueError:
                h = 13
            mailer.gput(own_key("hour", k, u["id"]), str(h))
            if f.get("on") and not own_targets(k, u):
                flash("Saved, but there is no email address yet: type your Gmail address (or confirm your email in"
                      " My account).", "warn")
            elif f.get("on"):
                flash(f"Saved. Your backup will be emailed to {', '.join(own_targets(k, u))} from {h:02d}:00 on every"
                      " day your work changed.", "ok")
            else:
                flash("Saved. The backup email is off.", "ok")
        elif act == "now":
            if not mailer.configured():
                flash("Email sending is not set up in the app yet, so nothing can be emailed. Ask the person who"
                      " looks after the app to set up 📧 Email.", "error")
            elif not own_targets(k, u):
                flash("Type your Gmail address first and press Save.", "error")
            else:
                queue_own(A, k, u, force=True)
                mailer.WAKE.set()
                flash("Your backup is in the queue. It goes now if the host PC has internet, otherwise as soon as it"
                      " has.", "ok")
        return redirect(url_for("backups_page") + "#ownbackup")

    @app.route("/backups/my-email", methods=["POST"])
    @A.roles_required("hod", "admin")
    def hod_backup_email():
        """3.0 Nov: the HOD's daily backup of his department to his own email."""
        f = request.form
        k = mailer.depts.current()
        act = f.get("action") or "save"
        if act == "save":
            to = (f.get("to") or "").strip()
            if to and not all("@" in a for a in to.replace(";", ",").split(",") if a.strip()):
                flash("Type a correct email address, for example yourname@gmail.com.", "error")
                return redirect(url_for("backups_page") + "#mybackup")
            mailer.gput(mailer.hod_key("on", k), "1" if f.get("on") else "0")
            mailer.gput(mailer.hod_key("to", k), to)
            try:
                h = max(0, min(23, int(f.get("hour") or 13)))
            except ValueError:
                h = 13
            mailer.gput(mailer.hod_key("hour", k), str(h))
            if f.get("on") and not mailer.hod_targets(k):
                flash("Saved, but there is no email address yet: type your Gmail address (or confirm your email in"
                      " My account).", "warn")
            elif f.get("on"):
                flash(f"Saved. The backup of {mailer.depts.name_of(k)} will be emailed to {', '.join(mailer.hod_targets(k))}"
                      f" every day from {h:02d}:00.", "ok")
            else:
                flash("Saved. The daily backup email is off.", "ok")
        elif act == "now":
            if not mailer.configured():
                flash("Email sending is not set up in the app yet, so nothing can be emailed. Ask the person who"
                      " looks after the app to set up 📧 Email.", "error")
            elif not mailer.hod_targets(k):
                flash("Type your Gmail address first and press Save.", "error")
            else:
                n = mailer.queue_hod_backup(A.AUTO, k, "manual")
                mailer.WAKE.set()
                flash(f"Backup of {mailer.depts.name_of(k)} put in the queue ({n} email(s)). It goes now if this PC"
                      " has internet, otherwise as soon as it has.", "ok")
        return redirect(url_for("backups_page") + "#mybackup")

    @app.route("/backups/places", methods=["POST"])
    @A.roles_required("admin")
    def backup_places():
        f = request.form
        act = f.get("action") or "save"
        if act == "save":
            path = (f.get("mirror") or "").strip()
            if path:
                why = test_folder(path)
                if why:
                    flash(why, "error")
                    return redirect(url_for("auto_backups") + "#places")
            mailer.gput("backup_mirror", path)
            mailer.gput("mail_backup", "1" if f.get("gmail") else "0")
            mailer.gput("mail_backup_to", (f.get("gmail_to") or "").strip())
            try:
                h = max(0, min(23, int(f.get("hour") or 13)))
            except ValueError:
                h = 13
            mailer.gput("mail_backup_hour", str(h))
            if path:
                A.AUTO.make("manual", force=True)
                catch_up(A)
                if same_disk(path, mailer.depts.root()):
                    flash("Saved. But that folder is on the same disk as the app's data: if this disk fails, both"
                          " copies are lost. Choose a flash drive, another disk or another PC.", "warn")
                else:
                    flash(f"Saved. A copy of the backup is now in {os.path.join(path, SUB)}, and every new"
                          " automatic backup will be copied there.", "ok")
            else:
                flash("Saved.", "ok")
        elif act == "test":
            why = test_folder(f.get("mirror"))
            flash(why or "✓ The app can write to that folder.", "error" if why else "ok")
        elif act == "gmail_now":
            if not mailer.configured() or not mailer.backup_targets():
                flash("Set up the email first (📧 Email setup) and type the Gmail address.", "error")
            else:
                n = mailer.queue_backups(A.AUTO, "manual")
                mailer.WAKE.set()
                flash(f"{n} backup email(s) put in the queue. They go out now if this PC has internet,"
                      " otherwise as soon as it has.", "ok")
        return redirect(url_for("auto_backups") + "#places")
