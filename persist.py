"""Keeping everybody's work safe (v2.5).

1. One permanent data folder outside the app folder (C:\\TOPS_Result_Data on Windows),
   so every new version uses the same accounts, results, signatures and settings.
   On first start the newest data folder of an older version is copied in.
2. Each person's last Tab 2 settings (percentages, PBT %, Total maximum, attendance,
   max limits) become the starting values of their next new result sheet.
3. Automatic backups: at every sign-out and every 15 minutes while the app runs
   (only when something changed). The last 20 are kept in <data>\\auto_backups.
"""
import glob
import hashlib
import io
import json
import os
import sys
import shutil
import sqlite3
import threading
import time
import zipfile
from datetime import datetime

PERMANENT_WIN = r"C:\TOPS_Result_Data"
PERSONAL_WIN = r"C:\TOPS_Personal_Data"      # 2.0 Personal: one admin, its own data, never mixed with the department's
KEEP_AUTO = 20
EVERY_MIN = 15
AFTER_BACKUP = []        # 3.0 Nov: f(backup, zip_path) after each new backup (copy to the second place)
AFTER_TIMER = []         # 3.0 Nov: f() after each 15-minute round (catch up a drive that was unplugged)
CFG_DEFAULT_KEYS = ("pbt_denom", "ca_pct", "test_pct", "cbt_pct", "use_prac", "prac_pct", "sep_test",
                    "total_cap", "use_att", "att_mode", "att_fixed", "gate_on", "att_threshold",
                    "ca_max", "test_max", "cbt_max", "prac_max")


# ============================================================ data folder ===
def _writable(path):
    try:
        os.makedirs(path, exist_ok=True)
        probe = os.path.join(path, ".probe")
        with open(probe, "w") as f:
            f.write("ok")
        os.remove(probe)
        return True
    except OSError:
        return False


def _old_data_folders(base_dir):
    """data folders of this and older app versions, newest results.db first."""
    found = []
    pats = [os.path.join(base_dir, "data"),
            os.path.join(os.path.dirname(base_dir), "*", "data"),
            os.path.join(os.path.dirname(base_dir), "*", "*", "data"),
            os.path.join(os.path.dirname(os.path.dirname(base_dir)), "*", "*", "data")]   # unzipped twice
    for pat in pats:
        for d in glob.glob(pat):
            db = os.path.join(d, "results.db")
            if os.path.isfile(db) and d not in [x[1] for x in found]:
                t = max(os.path.getmtime(p) for p in (db, db + "-wal") if os.path.exists(p))
                found.append((t, d))
    return [d for _, d in sorted(found, reverse=True)]


def is_personal(base_dir=None):
    """2.0 Personal edition: a file personal_edition.txt next to the app (or inside the .exe), or TOPS_EDITION."""
    if (os.environ.get("TOPS_EDITION") or "").lower() == "personal":
        return True
    places = [base_dir or os.path.dirname(os.path.abspath(__file__)), os.path.dirname(os.path.abspath(__file__))]
    if getattr(sys, "_MEIPASS", None):
        places.append(sys._MEIPASS)
    return any(os.path.isfile(os.path.join(p, "personal_edition.txt")) for p in places if p)


def resolve_data_dir(base_dir):
    """Where all the data lives. Order: TOPS_DATA_DIR, data_folder.txt, C:\\TOPS_Result_Data
    (2.0 Personal: C:\\TOPS_Personal_Data)."""
    env = os.environ.get("TOPS_DATA_DIR")
    if env:
        os.makedirs(env, exist_ok=True)
        return env
    target = None
    txt = os.path.join(base_dir, "data_folder.txt")      # optional: one line, e.g. D:\TOPS_Result_Data
    if os.path.isfile(txt):
        with open(txt, encoding="utf-8-sig") as f:
            line = f.readline().strip().strip('"')
        if line and _writable(line):
            target = line
    personal = is_personal(base_dir)
    if target is None and os.name == "nt":
        perm = PERSONAL_WIN if personal else PERMANENT_WIN
        target = perm if _writable(perm) else os.path.join(
            os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), os.path.basename(perm))
    if target is None:                                   # Linux / Mac (development)
        target = os.path.join(base_dir, "data")
    os.makedirs(target, exist_ok=True)
    if not personal and not os.path.exists(os.path.join(target, "results.db")):
        for old in _old_data_folders(base_dir):
            if os.path.abspath(old) == os.path.abspath(target):
                continue
            shutil.copytree(old, target, dirs_exist_ok=True)
            with open(os.path.join(target, "copied_from.txt"), "w", encoding="utf-8") as f:
                f.write(f"Copied on {datetime.now():%Y-%m-%d %H:%M} from:\n{old}\n"
                        "(the old folder was left as it was)\n")
            print(f"  Your previous data was copied from {old}")
            break
    return target


# ========================================================= Tab 2 defaults ===
SCHEMA = """
CREATE TABLE IF NOT EXISTS user_defaults (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    cfg TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def remember_cfg(con, user_id, cfg):
    keep = {k: cfg[k] for k in CFG_DEFAULT_KEYS if k in cfg}
    con.execute("INSERT INTO user_defaults(user_id, cfg, updated_at) VALUES(?,?,?)"
                " ON CONFLICT(user_id) DO UPDATE SET cfg=excluded.cfg, updated_at=excluded.updated_at",
                (user_id, json.dumps(keep), datetime.now().strftime("%Y-%m-%d %H:%M:%S")))


def get_cfg(con, user_id):
    r = con.execute("SELECT cfg FROM user_defaults WHERE user_id=?", (user_id,)).fetchone()
    try:
        return json.loads(r[0]) if r else {}
    except ValueError:
        return {}


def apply_cfg(con, sheet_id, user_id):
    """Give a brand-new sheet the owner's last Tab 2 settings."""
    cfg = get_cfg(con, user_id)
    have = {d[0] for d in con.execute("SELECT * FROM sheets LIMIT 0").description}
    keys = [k for k in CFG_DEFAULT_KEYS if k in cfg and k in have]
    if keys:
        con.execute("UPDATE sheets SET " + ", ".join(f"{k}=?" for k in keys) + " WHERE id=?",
                    (*[cfg[k] for k in keys], sheet_id))
    return bool(keys)


# ========================================================= auto backups =====
class AutoBackup:
    def __init__(self, data_dir, db_path, sig_dir, logo_path):
        self.folder = os.path.join(data_dir, "auto_backups")
        self.db_path, self.sig_dir, self.logo_path = db_path, sig_dir, logo_path
        self.lock = threading.Lock()
        self.state_file = os.path.join(self.folder, "last.txt")
        os.makedirs(self.folder, exist_ok=True)

    def _fingerprint(self, db_copy):
        h = hashlib.sha1()
        with open(db_copy, "rb") as f:
            h.update(f.read())
        for p in sorted(glob.glob(os.path.join(self.sig_dir, "*.png"))) + [self.logo_path]:
            if os.path.exists(p):
                h.update(p.encode())
                h.update(str(os.path.getsize(p)).encode() + str(int(os.path.getmtime(p))).encode())
        return h.hexdigest()

    def make(self, reason="auto", force=False):
        """Make a backup zip; returns its name, or None when nothing changed since the last one."""
        with self.lock:
            tmp = os.path.join(self.folder, "_tmp.db")
            src = sqlite3.connect(self.db_path, timeout=30)
            dst = sqlite3.connect(tmp)
            try:
                src.backup(dst)
            finally:
                dst.close()
                src.close()
            fp = self._fingerprint(tmp)
            last = open(self.state_file).read().strip() if os.path.exists(self.state_file) else ""
            if fp == last and not force:
                os.remove(tmp)
                return None
            name = f"auto_{datetime.now():%Y%m%d_%H%M%S}_{reason}.zip"
            with zipfile.ZipFile(os.path.join(self.folder, name), "w", zipfile.ZIP_DEFLATED) as z:
                z.write(tmp, "results.db")
                for p in glob.glob(os.path.join(self.sig_dir, "*.png")):
                    z.write(p, "signatures/" + os.path.basename(p))
                if os.path.exists(self.logo_path):
                    z.write(self.logo_path, "logo.png")
                z.writestr("about.txt", f"TOPS Result Web automatic backup\nMade: {datetime.now()}\n"
                                        f"Reason: {reason}\n")
            os.remove(tmp)
            with open(self.state_file, "w") as f:
                f.write(fp)
            self.prune()
        for h in AFTER_BACKUP:
            try:
                h(self, os.path.join(self.folder, name))
            except Exception as exc:                      # noqa: BLE001 - never stop a backup
                print(f"  (backup copy skipped: {exc})")
        return name

    def prune(self):
        files = self.list()
        for f in files[KEEP_AUTO:]:
            try:
                os.remove(os.path.join(self.folder, f["name"]))
            except OSError:
                pass

    def list(self):
        out = []
        for p in glob.glob(os.path.join(self.folder, "auto_*.zip")):
            n = os.path.basename(p)
            parts = n[:-4].split("_")
            try:
                when = datetime.strptime(parts[1] + parts[2], "%Y%m%d%H%M%S")
            except (IndexError, ValueError):
                when = datetime.fromtimestamp(os.path.getmtime(p))
            out.append({"name": n, "when": when, "reason": "_".join(parts[3:]) or "auto",
                        "size": os.path.getsize(p)})
        return sorted(out, key=lambda x: x["when"], reverse=True)

    def path_of(self, name):
        name = os.path.basename(name or "")
        p = os.path.join(self.folder, name)
        return p if name.startswith("auto_") and name.endswith(".zip") and os.path.isfile(p) else None

    def restore(self, name):
        """Put the whole app back exactly as it was in that automatic backup."""
        p = self.path_of(name)
        if not p:
            raise ValueError("backup not found")
        self.make("before_restore", force=True)          # the current state can be got back
        with self.lock:
            z = zipfile.ZipFile(p)
            tmp = os.path.join(self.folder, "_restore.db")
            with open(tmp, "wb") as f:
                f.write(z.read("results.db"))
            src = sqlite3.connect(tmp)
            dst = sqlite3.connect(self.db_path, timeout=60)
            try:
                src.backup(dst)
            finally:
                src.close()
                dst.close()
            os.remove(tmp)
            for old in glob.glob(os.path.join(self.sig_dir, "*.png")):
                os.remove(old)
            for n in z.namelist():
                if n.startswith("signatures/") and n.endswith(".png"):
                    with open(os.path.join(self.sig_dir, os.path.basename(n)), "wb") as f:
                        f.write(z.read(n))
            if "logo.png" in z.namelist():
                with open(self.logo_path, "wb") as f:
                    f.write(z.read("logo.png"))
            if os.path.exists(self.state_file):
                os.remove(self.state_file)

    def later(self, reason):
        threading.Thread(target=self._safe, args=(reason,), daemon=True).start()

    def _safe(self, reason):
        try:
            self.make(reason)
        except Exception as exc:                          # noqa: BLE001 - never stop the app
            print(f"  (automatic backup skipped: {exc})")

    def start_timer(self):
        def loop():
            while True:
                time.sleep(EVERY_MIN * 60)
                self._safe("timer")
        threading.Thread(target=loop, daemon=True).start()


class DeptBackups:
    """3.0 (Nov): each department is backed up on its own (its own database, signatures and logo, in its own
    auto_backups folder). Calls work on the department of the request; the 15-minute timer does every department."""

    def __init__(self, A):
        self.A = A
        self._c = {}

    def _for(self, key=None):
        key = key or self.A.current_dept()
        if key not in self._c:
            base = self.A.dept_dir(key)
            self._c[key] = AutoBackup(base, os.path.join(base, "results.db"), os.path.join(base, "signatures"),
                                      os.path.join(base, "logo.png"))
            self._c[key].key = key
        return self._c[key]

    @property
    def folder(self):
        return self._for().folder

    def make(self, reason="auto", force=False):
        return self._for().make(reason, force)

    def list(self):
        return self._for().list()

    def path_of(self, name):
        return self._for().path_of(name)

    def restore(self, name):
        return self._for().restore(name)

    def later(self, reason):
        b = self._for(self.A.current_dept())               # the department now, not when the thread runs
        threading.Thread(target=b._safe, args=(reason,), daemon=True).start()

    def start_timer(self):
        def loop():
            while True:
                time.sleep(EVERY_MIN * 60)
                for k in self.A.dept_keys():
                    self._for(k)._safe("timer")
                for h in AFTER_TIMER:
                    try:
                        h()
                    except Exception:                     # noqa: BLE001
                        pass
        threading.Thread(target=loop, daemon=True).start()


# ============================================================== routes =======
def register(A):
    from flask import flash, redirect, render_template, request, send_file, url_for

    app = A.app
    con = A.connect()
    con.executescript(SCHEMA)
    con.commit()
    con.close()
    ab = DeptBackups(A)
    A.AUTO = ab

    @app.route("/backups/auto")
    @A.roles_required("admin")
    def auto_backups():
        return render_template("auto_backups.html", files=ab.list(), folder=ab.folder,
                               data_dir=A.DATA_DIR, keep=KEEP_AUTO, every=EVERY_MIN)

    @app.route("/backups/auto/now", methods=["POST"])
    @A.roles_required("admin")
    def auto_backup_now():
        name = ab.make("manual", force=True)
        flash(f"Backup made: {name}", "ok")
        return redirect(url_for("auto_backups"))

    @app.route("/backups/auto/get/<name>")
    @A.roles_required("admin")
    def auto_backup_get(name):
        p = ab.path_of(name)
        if not p:
            flash("That backup is no longer there.", "error")
            return redirect(url_for("auto_backups"))
        return send_file(p, as_attachment=True, download_name=os.path.basename(p))

    @app.route("/backups/auto/restore", methods=["POST"])
    @A.roles_required("admin")
    def auto_backup_restore():
        name = request.form.get("name")
        try:
            con = A.g.pop("db", None)
            if con is not None:
                con.close()
            ab.restore(name)
        except Exception as exc:                          # noqa: BLE001
            flash(f"Could not restore: {exc}", "error")
            return redirect(url_for("auto_backups"))
        flash(f"Everything was put back as it was in {name}. (The state just before this restore was"
              " saved too, as a 'before_restore' backup.)", "ok")
        return redirect(url_for("auto_backups"))

    return ab
