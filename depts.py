"""3.0 (Nov): 🏛 Departments.

Every department has its OWN database and its OWN data folder, so one department can never see or change another
department's students, courses, staff, results, materials, tests or files:

    <data folder>\\results.db                      the first department (Civil Engineering, key "main")
    <data folder>\\departments\\<key>\\results.db    every department added later, with its own signatures, logo,
                                                    uploads, materials, exam papers, backups ...

Each request works in ONE department: the one the person signed in to (staff and students are found in their own
department by username / matric number) or, before signing in, the default department chosen by the Admin.
All the existing code keeps working unchanged: db(), DATA_DIR, SIG_DIR, LOGO_PATH and DB_PATH simply point to the
department of the request.

* The Admin creates departments (🏛 Departments), chooses the default one, and switches between them (top bar).
  Each department has its own HOD, Examiner, lecturers, letterhead, logo and settings.
* Service courses: the HOD adds "a lecturer from another department" on the Lecturers list. That lecturer gets a
  guest place in this department: he switches to it from the top bar and sees only his allocated courses there.
  His results go to THIS department's HOD.
* Fingerprint / face settings, the certificate and the department list are the same for the whole app."""
import contextlib
import json
import os
import re
import sqlite3
import threading
import time

MAIN = "main"
SUBDIRS = ("signatures", os.path.join("signatures", "sent"), "uploads", "originals", "cbt_papers", "classroom",
           "curricula", "saved_broadsheets", "exam_papers", "live_snaps", "students", "auto_backups")
# settings that belong to the data of one department, never copied to a new one
NO_COPY = ("v47_asked_", "v50_sig_", "pk_", "department")
# pages a lecturer from another department (service course) may NOT open in this department
GUEST_BLOCK = ("allocation", "curriculum", "staff_page", "staff_quick", "timetable", "projects", "topics_page",
               "student_register", "students_page", "broadsheet", "detail_sheet", "reports", "accreditation",
               "semres_page", "check", "backups_page", "backup", "users", "settings_page", "settings_reset", "audit",
               "features_page", "pk_setup", "adverts_page", "departments", "dept_guest", "inbox", "charts_page",
               "storage_page", "results_release", "sessions_add", "desktop_restore", "auto_backups",
               "student_delete_files",
               # whole groups (names starting with these)
               "allocation_", "curriculum_", "timetable_", "tt_", "projects_", "topic_", "topics_", "register_",
               "students_", "broadsheet_", "detail_", "reports_", "accreditation_", "semres_", "backup_",
               "auto_backup_", "inbox_", "reuse_")

_STATE = {"root": None, "reg": None, "mtime": 0}
_LOCK = threading.Lock()


# ------------------------------------------------------------------ registry ---
def init(root):
    _STATE["root"] = root
    os.makedirs(os.path.join(root, "departments"), exist_ok=True)


def root():
    return _STATE["root"]


def _reg_path():
    return os.path.join(root(), "departments.json")


def registry():
    """{'default': key, 'list': [{key, short, active, created, pos}]} (read again when the file changes)."""
    p = _reg_path()
    m = os.path.getmtime(p) if os.path.exists(p) else 0
    if _STATE["reg"] is None or m != _STATE["mtime"]:
        data = {}
        if m:
            try:
                with open(p, encoding="utf-8") as fh:
                    data = json.load(fh)
            except (OSError, ValueError):
                data = {}
        lst = [d for d in data.get("list", []) if isinstance(d, dict) and d.get("key")]
        if not any(d["key"] == MAIN for d in lst):
            lst.insert(0, {"key": MAIN, "short": "", "active": True, "created": "", "pos": 0})
        data["list"] = lst
        if data.get("default") not in {d["key"] for d in lst}:
            data["default"] = MAIN
        _STATE["reg"], _STATE["mtime"] = data, m
    return _STATE["reg"]


def save_registry(data):
    with _LOCK:
        tmp = _reg_path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=1)
        os.replace(tmp, _reg_path())
        _STATE["reg"], _STATE["mtime"] = None, 0


def keys(active_only=False):
    return [d["key"] for d in registry()["list"] if d.get("active", True) or not active_only]


def entry(key):
    return next((d for d in registry()["list"] if d["key"] == key), None)


def default_key():
    return registry()["default"]


def dept_dir(key):
    return root() if key in (MAIN, None, "") else os.path.join(root(), "departments", key)


def db_path(key):
    return os.path.join(dept_dir(key), "results.db")


def raw(key):
    """A plain connection to a department's database (for the few places that look across departments)."""
    con = sqlite3.connect(db_path(key), timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA busy_timeout = 30000")
    return con


def setting_of(key, name, default=""):
    try:
        con = raw(key)
        r = con.execute("SELECT value FROM settings WHERE key=?", (name,)).fetchone()
        con.close()
        return r[0] if r and r[0] is not None else default
    except sqlite3.Error:
        return default


def name_of(key):
    return setting_of(key, "department") or ("Department" if key != MAIN else "Main department")


def short_of(key):
    e = entry(key) or {}
    return e.get("short") or "".join(w[0] for w in re.findall(r"[A-Za-z]+", name_of(key).replace("Department of", ""))
                                   )[:5].upper() or key.upper()


# ------------------------------------------------------- the department now ---
def current():
    """The department of this request (see the module text)."""
    try:
        from flask import g, has_app_context, has_request_context, session
        if has_app_context():
            f = g.get("dept_force")
            if f:
                return f
        if has_request_context():
            k = session.get("dept")
            if k and entry(k):
                return k
            return default_key()
    except RuntimeError:
        pass
    return MAIN


@contextlib.contextmanager
def use(key):
    """Work in another department for a moment (sign-in search, the Admin's overview)."""
    from flask import g
    saved = {n: g.pop(n) for n in ("db", "user", "_settings") if n in g}
    old = g.get("dept_force")
    g.dept_force = key
    try:
        yield
    finally:
        con = g.pop("db", None)
        if con is not None:
            try:
                con.commit()
            finally:
                con.close()
        for n in ("user", "_settings"):
            g.pop(n, None)
        if old:
            g.dept_force = old
        else:
            g.pop("dept_force", None)
        for n, v in saved.items():
            setattr(g, n, v)


class DeptPath(os.PathLike):
    """A folder / file of the department of the request: works with os.path, open(), sqlite3, shutil, f-strings."""

    def __init__(self, sub=""):
        self.sub = sub

    def __fspath__(self):
        b = dept_dir(current())
        return os.path.join(b, self.sub) if self.sub else b

    def __str__(self):
        return self.__fspath__()

    def __repr__(self):
        return f"DeptPath({self.__fspath__()!r})"

    def __format__(self, spec):
        return format(self.__fspath__(), spec)

    def __eq__(self, other):
        try:
            return os.fspath(self) == os.fspath(other)
        except TypeError:
            return False

    def __hash__(self):
        return hash(self.__fspath__())

    def __getattr__(self, name):
        """Everything text can do (endswith, startswith, replace ...) works on the path of the request."""
        if name.startswith("__"):
            raise AttributeError(name)
        return getattr(self.__fspath__(), name)

    def __contains__(self, item):
        return item in self.__fspath__()

    def __len__(self):
        return len(self.__fspath__())

    def __lt__(self, other):
        return self.__fspath__() < os.fspath(other)

    def __add__(self, other):
        return self.__fspath__() + other

    def __radd__(self, other):
        return other + self.__fspath__()


# ------------------------------------------------------------- schema / new ---
def _columns(con, t):
    return {r[1]: r for r in con.execute(f"PRAGMA table_info({t})")}


def sync_schema(key, defaults=None):
    """Make a department's database have every table, column and index the main one has (new app versions add
    them to the main database when they start)."""
    if key == MAIN:
        return
    src, dst = raw(MAIN), raw(key)
    try:
        have = {r[0] for r in dst.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for name, sql in src.execute("SELECT name, sql FROM sqlite_master WHERE type='table' AND sql IS NOT NULL"
                                     " AND name NOT LIKE 'sqlite_%'").fetchall():
            if name not in have:
                dst.execute(sql)
                continue
            mine = _columns(dst, name)
            for col, r in _columns(src, name).items():
                if col in mine:
                    continue
                decl = f'"{col}" {r[2] or ""}'
                if r[4] is not None:
                    decl += f" DEFAULT {r[4]}"
                    if r[3]:
                        decl += " NOT NULL"
                try:
                    dst.execute(f'ALTER TABLE "{name}" ADD COLUMN {decl}')
                except sqlite3.Error:
                    pass
        idx = {r[0] for r in dst.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        for name, sql in src.execute("SELECT name, sql FROM sqlite_master WHERE type IN ('index','trigger','view')"
                                     " AND sql IS NOT NULL").fetchall():
            if name not in idx:
                try:
                    dst.execute(sql)
                except sqlite3.Error:
                    pass
        for k, v in (defaults or {}).items():
            dst.execute("INSERT OR IGNORE INTO settings(key, value) VALUES(?, ?)", (k, v))
        dst.commit()
    finally:
        src.close()
        dst.close()
    for s in SUBDIRS:
        os.makedirs(os.path.join(dept_dir(key), s), exist_ok=True)


def sync_all(defaults=None):
    for k in keys():
        try:
            sync_schema(k, defaults)
        except Exception as exc:                              # noqa: BLE001 - never stop the app from starting
            print(f"  (department {k}: {exc})")


def new_key(short):
    base = re.sub(r"[^a-z0-9]+", "", (short or "").lower())[:12] or "dept"
    k, i = base, 2
    taken = set(keys()) | {MAIN}
    while k in taken or os.path.exists(dept_dir(k)):
        k, i = f"{base}{i}", i + 1
    return k


def create(name, short, logo_from=None, now_text="", defaults=None):
    """A new, empty department: own database (same tables as the main one), own folders, the main department's
    institution / faculty / grading settings, and the Admin accounts. -> its key."""
    key = new_key(short)
    folder = dept_dir(key)
    os.makedirs(folder, exist_ok=True)
    for s in SUBDIRS:
        os.makedirs(os.path.join(folder, s), exist_ok=True)
    src = raw(MAIN)
    dst = sqlite3.connect(db_path(key))
    try:
        dst.execute("PRAGMA journal_mode = WAL")
        for name_, sql in src.execute("SELECT name, sql FROM sqlite_master WHERE type='table' AND sql IS NOT NULL"
                                      " AND name NOT LIKE 'sqlite_%'").fetchall():
            dst.execute(sql)
        for sql, in src.execute("SELECT sql FROM sqlite_master WHERE type IN ('index','trigger','view')"
                                " AND sql IS NOT NULL").fetchall():
            try:
                dst.execute(sql)
            except sqlite3.Error:
                pass
        for k, v in src.execute("SELECT key, value FROM settings").fetchall():
            if not k.startswith(NO_COPY):
                dst.execute("INSERT OR REPLACE INTO settings(key, value) VALUES(?, ?)", (k, v))
        for k, v in (defaults or {}).items():
            dst.execute("INSERT OR IGNORE INTO settings(key, value) VALUES(?, ?)", (k, v))
        dst.execute("INSERT OR REPLACE INTO settings(key, value) VALUES('department', ?)", (name,))
        cols = set(_columns(dst, "users"))
        for u in src.execute("SELECT * FROM users WHERE role='admin' AND COALESCE(guest_of,'')=''").fetchall():
            add_guest_row(dst, u, MAIN, "admin", now_text, cols)
        dst.commit()
    finally:
        src.close()
        dst.close()
    if logo_from and os.path.exists(logo_from):
        import shutil
        shutil.copyfile(logo_from, os.path.join(folder, "logo.png"))
    reg = registry()
    reg["list"].append({"key": key, "short": (short or "").strip().upper()[:12], "active": True,
                        "created": now_text, "pos": len(reg["list"])})
    save_registry(reg)
    return key


def add_guest_row(con, u, home, role, now_text, cols=None):
    """A place for a person of another department (the Admin, or a lecturer of a service course) -> its id."""
    r = con.execute("SELECT id FROM users WHERE username=?", (u["username"],)).fetchone()
    if r:
        con.execute("UPDATE users SET full_name=?, password_hash=?, role=?, guest_of=?, status='active', must_change=0"
                    " WHERE id=?", (u["full_name"], u["password_hash"], role, home, r[0]))
        return r[0]
    return con.execute("INSERT INTO users(username, full_name, password_hash, role, must_change, created_at, status,"
                       " guest_of) VALUES(?,?,?,?,0,?,'active',?)",
                       (u["username"], u["full_name"], u["password_hash"], role, now_text, home)).lastrowid


# ------------------------------------------------------- looking across them ---
def find_staff(username):
    """The department where this username is a staff account (its own, not a guest place) -> key or None."""
    if not username:
        return None
    for k in keys():
        try:
            con = raw(k)
            r = con.execute("SELECT 1 FROM users WHERE username=? AND COALESCE(guest_of,'')=''", (username,)).fetchone()
            con.close()
        except sqlite3.Error:
            continue
        if r:
            return k
    return None


def find_students(matric):
    """Departments where this matric number / Form No. has a student account or is in the register."""
    m = "".join((matric or "").upper().split())
    out = []
    if not m:
        return out
    for k in keys():
        try:
            con = raw(k)
            r = con.execute("SELECT 1 FROM student_auth WHERE UPPER(matric)=?", (m,)).fetchone() or \
                con.execute("SELECT 1 FROM register WHERE UPPER(matric)=?", (m,)).fetchone()
            con.close()
        except sqlite3.Error:
            continue
        if r:
            out.append(k)
    return out


def find_value(table, col, value):
    """The first department whose table has that value (for example a passkey) -> key or None."""
    for k in keys():
        try:
            con = raw(k)
            r = con.execute(f"SELECT 1 FROM {table} WHERE {col}=?", (value,)).fetchone()
            con.close()
        except sqlite3.Error:
            continue
        if r:
            return k
    return None


def username_taken(username):
    for k in keys():
        try:
            con = raw(k)
            r = con.execute("SELECT 1 FROM users WHERE LOWER(username)=LOWER(?)", (username,)).fetchone()
            con.close()
        except sqlite3.Error:
            continue
        if r:
            return name_of(k)
    return None


def places_of(username, role, home):
    """Departments this person may switch to: the Admin -> every active one; anyone else -> his own and the ones
    where he has a guest place (a service course)."""
    out = []
    for d in registry()["list"]:
        k = d["key"]
        if not d.get("active", True) and k != home:
            continue
        if role == "admin" and home is not None:
            out.append(k)
            continue
        if k == home:
            out.append(k)
            continue
        try:
            con = raw(k)
            r = con.execute("SELECT 1 FROM users WHERE username=? AND guest_of=?", (username, home)).fetchone()
            con.close()
        except sqlite3.Error:
            r = None
        if r:
            out.append(k)
    return out


def counts(key):
    try:
        con = raw(key)
        c = {"staff": con.execute("SELECT COUNT(*) FROM users WHERE COALESCE(guest_of,'')=''").fetchone()[0],
             "students": con.execute("SELECT COUNT(*) FROM register").fetchone()[0],
             "results": con.execute("SELECT COUNT(*) FROM sheets").fetchone()[0],
             "guests": con.execute("SELECT COUNT(*) FROM users WHERE COALESCE(guest_of,'')<>'' AND role<>'admin'")
             .fetchone()[0]}
        hod = con.execute("SELECT full_name FROM users WHERE role='hod' AND COALESCE(guest_of,'')='' LIMIT 1").fetchone()
        c["hod"] = hod[0] if hod else ""
        con.close()
    except sqlite3.Error:
        c = {"staff": 0, "students": 0, "results": 0, "guests": 0, "hod": ""}
    return c


def stamp():
    return time.strftime("%Y-%m-%d %H:%M:%S")
