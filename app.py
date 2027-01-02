"""
TOPS Result Web — result management system shared over LAN / WiFi.

One PC runs this program. Every phone, tablet and laptop on the same WiFi
or LAN opens the address shown in the console (e.g. http://192.168.0.5:5000)
in any browser. Everything works offline: no internet, no CDN.
"""
import csv
import io
import json
import re
import os
import secrets
import shutil
import socket
import sqlite3
import sys
import time
from datetime import datetime
from functools import wraps

if __name__ == "__main__":                 # 3.0 Nov: a quick look (no loading) for missing packages: start.bat installs
    import importlib.util as _iu         # them only when one is missing, so the app starts in about 2 seconds
    _need = ("flask", "waitress", "openpyxl", "PIL", "docx", "pptx", "pdfplumber", "pypdf", "reportlab", "segno",
             "cheroot", "cryptography", "webauthn", "svglib", "latex2mathml", "ziamath", "xlrd", "zeroconf",
             "pytesseract", "cv2", "numpy", "pypdfium2")
    _miss = [m for m in _need if _iu.find_spec(m) is None]
    if _miss:
        print("  Some packages the app needs are missing: " + ", ".join(_miss))
        sys.exit(77)

from flask import (Flask, abort, flash, g, jsonify, redirect, render_template, request,
                   send_file, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

import exports as X
from heading import detect as detect_heading
from grading import (DEFAULT_CFG, GRADE_SCALE, class_of_gpa, compute_row, gpa,
                     grade_for, is_rerun, rerun_set, to_num)

APP_NAME = "TOPS Result Web"
VERSION = "3.0"

# ---------------------------------------------------------------- paths ----
if getattr(sys, "frozen", False):          # running as a PyInstaller .exe
    BASE_DIR = os.path.dirname(sys.executable)
    RES_DIR = getattr(sys, "_MEIPASS", BASE_DIR)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    RES_DIR = BASE_DIR

import comments  # noqa: E402  (HOD <-> lecturer comments on a result)
import security  # noqa: E402  (v3.9.3 forgot password with a security question)
import persist  # noqa: E402  (permanent data folder, Tab 2 defaults, automatic backups)
import depts  # noqa: E402  (3.0 Nov: every department has its own database and folder)
ROOT_DIR = persist.resolve_data_dir(BASE_DIR)          # the data folder (the first department lives here)
PERSONAL = persist.is_personal(BASE_DIR)                # 2.0 Personal edition: one Admin, this PC only
if PERSONAL:
    APP_NAME, VERSION = "TOPS Result Web Personal", "2.0"
depts.init(ROOT_DIR)
DeptPath = depts.DeptPath
DATA_DIR = DeptPath("")                                # the folder of the department of the request
SIG_DIR = DeptPath("signatures")
DB_PATH = DeptPath("results.db")
LOGO_PATH = DeptPath("logo.png")
os.makedirs(os.path.join(ROOT_DIR, "signatures"), exist_ok=True)
current_dept, dept_dir, dept_keys, use_dept = depts.current, depts.dept_dir, depts.keys, depts.use


def _secret_key():
    path = os.path.join(ROOT_DIR, "secret.key")
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write(secrets.token_hex(32))
    with open(path) as f:
        return f.read().strip()


app = Flask(__name__,
            template_folder=os.path.join(RES_DIR, "templates"),
            static_folder=os.path.join(RES_DIR, "static"))
app.secret_key = _secret_key()
app.config["MAX_CONTENT_LENGTH"] = 80 * 1024 * 1024   # desktop backups can be ~20 MB
app.config["PERMANENT_SESSION_LIFETIME"] = 90 * 24 * 3600   # v3.9.3: stay signed in (until you log out)
def _asset_v():
    """3.0 Nov: style.css?v= changes whenever the app's styles change, so phones and PCs never keep an old one."""
    try:
        return f"{VERSION}.{int(os.path.getmtime(os.path.join(app.static_folder, 'style.css')))}"
    except OSError:
        return VERSION


app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 7 * 24 * 3600     # v3.9.2: browsers keep the style / fonts (style.css?v=)

ROLES = {
    "admin": "Administrator",
    "hod": "HOD",
    "examiner": "Examiner",
    "coordinator": "Project Coordinator",
    "lecturer": "Lecturer",
}
SINGLE_ROLES = ("admin", "hod", "examiner", "coordinator")      # v5.3: only one account of each
LECTURER_ROLES = ("lecturer", "coordinator")                    # the coordinator works as a lecturer too


def roles_can_give(me):
    """v5.3: the Admin gives every role (one Admin only); the HOD gives Lecturer, Examiner and Coordinator."""
    if me["role"] == "admin":
        return ("hod", "examiner", "coordinator", "lecturer")
    if me["role"] == "hod":
        return ("examiner", "coordinator", "lecturer")
    return ()
REVIEWERS = ("admin", "hod", "examiner")
STATUS_LABEL = {                       # v3.2: no approval step — a result is final once it is sent
    "DRAFT": "Draft",
    "SUBMITTED": "Sent to HOD",
    "APPROVED": "Sent to HOD",
    "RETURNED": "Draft",
    "REPLACED": "Replaced",
}
SEMESTERS = ["First", "Second"]
LEVELS = ["ND I", "ND II", "HND I", "HND II"]

# -------------------------------------------------------------- database ---
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL COLLATE NOCASE,
    full_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'lecturer',
    must_change INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sheets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL REFERENCES users(id),
    session TEXT NOT NULL,
    semester TEXT NOT NULL,
    level TEXT NOT NULL,
    programme TEXT NOT NULL DEFAULT '',
    course_code TEXT NOT NULL,
    course_title TEXT NOT NULL DEFAULT '',
    units INTEGER NOT NULL DEFAULT 2,
    max_ca REAL NOT NULL DEFAULT 10,
    max_test REAL NOT NULL DEFAULT 20,
    max_cbt REAL NOT NULL DEFAULT 20,
    max_pbt REAL NOT NULL DEFAULT 50,
    status TEXT NOT NULL DEFAULT 'DRAFT',
    note TEXT NOT NULL DEFAULT '',
    submitted_at TEXT,
    reviewed_by INTEGER REFERENCES users(id),
    reviewed_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS scores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sheet_id INTEGER NOT NULL REFERENCES sheets(id) ON DELETE CASCADE,
    pos INTEGER NOT NULL DEFAULT 0,
    matric TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    ca REAL, test REAL, cbt REAL, pbt REAL,
    total INTEGER,
    grade TEXT NOT NULL DEFAULT '',
    gp REAL,
    UNIQUE(sheet_id, matric)
);
CREATE INDEX IF NOT EXISTS ix_scores_matric ON scores(matric);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    user_id INTEGER,
    username TEXT,
    action TEXT NOT NULL,
    sheet_id INTEGER,
    detail TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

DEFAULT_SETTINGS = {
    "institution": "The Oke-Ogun Polytechnic, Saki",
    "faculty": "School of Engineering",
    "department": "Department of Civil Engineering",
    "round_up": "1",
    "public_check": "1",
    "allow_register": "1",
}


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def connect():
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA busy_timeout = 30000")
    # v3.9.2 speed: WAL is set once; NORMAL sync is safe with WAL and much faster on Windows disks
    con.execute("PRAGMA synchronous = NORMAL")
    con.execute("PRAGMA cache_size = -16000")
    con.execute("PRAGMA temp_store = MEMORY")
    return con


def db():
    if "db" not in g:
        g.db = connect()
    return g.db


@app.teardown_appcontext
def _close_db(_exc):
    con = g.pop("db", None)
    if con is not None:
        con.close()


MIGRATIONS = {
    "sheets": [("approval_seen", "INTEGER NOT NULL DEFAULT 1"),      # v3.6: lecturer told of the approval
               ("orig_name", "TEXT"), ("orig_path", "TEXT"), ("orig_fmt", "TEXT"), ("orig_at", "TEXT"),  # v4.4
               ("course_type", "TEXT NOT NULL DEFAULT 'STANDARD'"),     # v3.9: STANDARD | PROJECT
               ("proj_n", "INTEGER NOT NULL DEFAULT 2"), ("proj_lbl1", "TEXT NOT NULL DEFAULT 'Supervisor'"),
               ("proj_lbl2", "TEXT NOT NULL DEFAULT 'Panel'"), ("proj_lbl3", "TEXT NOT NULL DEFAULT 'Examiner'"),
               ("proj_combine", "TEXT NOT NULL DEFAULT 'AVERAGE'"), ("proj_w1", "REAL NOT NULL DEFAULT 50"),
               ("proj_w2", "REAL NOT NULL DEFAULT 50"), ("proj_w3", "REAL NOT NULL DEFAULT 0"),
               ("pbt_denom", "REAL NOT NULL DEFAULT 100"), ("ca_pct", "REAL NOT NULL DEFAULT 10"),
               ("test_pct", "REAL NOT NULL DEFAULT 10"), ("cbt_pct", "REAL NOT NULL DEFAULT 10"),
               ("use_prac", "INTEGER NOT NULL DEFAULT 0"), ("prac_pct", "REAL NOT NULL DEFAULT 0"),
               ("sep_test", "INTEGER NOT NULL DEFAULT 0"), ("total_cap", "REAL NOT NULL DEFAULT 85"),
               ("use_att", "INTEGER NOT NULL DEFAULT 0"), ("att_mode", "TEXT NOT NULL DEFAULT 'all'"),
               ("att_fixed", "REAL NOT NULL DEFAULT 75"), ("gate_on", "INTEGER NOT NULL DEFAULT 0"),
               ("att_threshold", "REAL NOT NULL DEFAULT 70"),
               ("institution", "TEXT NOT NULL DEFAULT ''"), ("department", "TEXT NOT NULL DEFAULT ''"),
               ("ca_max", "REAL NOT NULL DEFAULT 0"), ("test_max", "REAL NOT NULL DEFAULT 0"),
               ("cbt_max", "REAL NOT NULL DEFAULT 0"), ("prac_max", "REAL NOT NULL DEFAULT 0"),
               ("adj_ca", "REAL NOT NULL DEFAULT 0"), ("adj_test", "REAL NOT NULL DEFAULT 0"),
               ("adj_cbt", "REAL NOT NULL DEFAULT 0"), ("adj_prac", "REAL NOT NULL DEFAULT 0"),
               ("adj_total", "REAL NOT NULL DEFAULT 0"),
               ("released_at", "TEXT"), ("released_by", "TEXT")],             # v4.6: HOD / Admin release to students
    "users": [("status", "TEXT NOT NULL DEFAULT 'active'"),        # v5.3: 'pending' = waiting for approval
              ("guest_of", "TEXT NOT NULL DEFAULT ''"),              # 3.0 Nov: a place for a person of another dept
              ("email", "TEXT NOT NULL DEFAULT ''"), ("email_ok", "INTEGER NOT NULL DEFAULT 0"),   # 3.0 Nov: 📧
              ("mail_on_send", "INTEGER NOT NULL DEFAULT 1")],          # v5.3: 'pending' = waiting for approval
    "scores": [("mode", "TEXT NOT NULL DEFAULT 'direct'"), ("pbt_raw", "REAL"), ("test_raw", "REAL"),
               ("att", "REAL"), ("total_given", "REAL"), ("prac", "REAL"),
               ("no_att", "INTEGER NOT NULL DEFAULT 0"),
               ("ca_in", "REAL"), ("test_in", "REAL"), ("cbt_in", "REAL"), ("pbt_in", "REAL"),
               ("ca_ov", "REAL"), ("test_ov", "REAL"), ("cbt_ov", "REAL")],
}


def migrate(con):
    """Add new columns to databases created by earlier versions (keeps all data)."""
    for table, cols in MIGRATIONS.items():
        have = {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
        for name, decl in cols:
            if name not in have:
                con.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")


def init_db():
    con = connect()
    con.execute("PRAGMA journal_mode = WAL")   # many readers + one writer
    con.executescript(SCHEMA)
    migrate(con)
    # 3.0 Dec speed: the lists of results are looked up by session / semester / status and by lecturer
    for ix in ("CREATE INDEX IF NOT EXISTS ix_sheets_ss ON sheets(session, semester, status)",
               "CREATE INDEX IF NOT EXISTS ix_sheets_owner ON sheets(owner_id, status)",
               "CREATE INDEX IF NOT EXISTS ix_audit_sheet ON audit(sheet_id)"):
        try:
            con.execute(ix)
        except sqlite3.Error:
            pass
    try:
        con.execute("PRAGMA optimize")
    except sqlite3.Error:
        pass
    for k, v in DEFAULT_SETTINGS.items():
        con.execute("INSERT OR IGNORE INTO settings(key, value) VALUES(?, ?)", (k, v))
    if not con.execute("SELECT 1 FROM users LIMIT 1").fetchone():
        con.execute(
            "INSERT INTO users(username, full_name, password_hash, role, must_change, created_at)"
            " VALUES(?,?,?,?,0,?)",
            ("Easyplenty", "System Administrator", generate_password_hash("123"), "admin", now()))
        print("  First run: login with username 'Easyplenty' and password '123'")
    con.commit()
    con.close()


def setting(key):
    """A setting, read from the database once per page (v3.9.3 speed)."""
    cache = g.get("_settings")
    if cache is None:
        cache = {r["key"]: r["value"] for r in db().execute("SELECT key, value FROM settings")}
        g._settings = cache
    return cache[key] if key in cache else DEFAULT_SETTINGS.get(key, "")


def log(action, sheet_id=None, detail=""):
    u = current_user()
    db().execute(
        "INSERT INTO audit(at, user_id, username, action, sheet_id, detail) VALUES(?,?,?,?,?,?)",
        (now(), u["id"] if u else None, u["username"] if u else "", action, sheet_id, detail))


# ---------------------------------------------------------------- network --
_LAN = {"t": 0.0, "v": []}


def lan_addresses():
    """Every IPv4 address this PC can be reached on (WiFi, LAN, hotspot). 3.0 Dec: looked up at most every
    20 seconds (on some Windows PCs the lookup is slow)."""
    if time.time() - _LAN["t"] < 20:
        return list(_LAN["v"])
    _LAN["v"], _LAN["t"] = _lan_addresses(), time.time()
    return list(_LAN["v"])


def _lan_addresses():
    found = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))      # no packet is actually sent
        found.append(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.append(info[4][0])
    except OSError:
        pass
    seen, out = set(), []
    for ip in found:
        if ip not in seen and not ip.startswith("127.") and not ip.startswith("169.254."):
            seen.add(ip)
            out.append(ip)
    return out


PORT = int(os.environ.get("TOPS_PORT", "5050" if PERSONAL else "5000"))

# ------------------------------------------------------------ auth helpers -
def current_user():
    if "user" in g:
        return g.user
    uid = session.get("uid")
    g.user = None
    if uid:
        g.user = db().execute("SELECT * FROM users WHERE id=? AND COALESCE(status,'active') NOT IN"
                              " ('pending','removed')", (uid,)).fetchone()
        if g.user and session.get("uname") and g.user["username"] != session["uname"]:
            g.user = None                               # 3.0 Nov: never someone else's account of another department
    return g.user


def login_required(view):
    @wraps(view)
    def wrapped(*a, **kw):
        u = current_user()
        if not u:
            return redirect(url_for("login", next=request.path))
        if u["must_change"] and request.endpoint not in ("account", "logout"):
            flash("Please set a new password before continuing.", "warn")
            return redirect(url_for("account"))
        return view(*a, **kw)
    return wrapped


def roles_required(*roles):
    def deco(view):
        @wraps(view)
        @login_required
        def wrapped(*a, **kw):
            if current_user()["role"] not in roles:
                abort(403)
            return view(*a, **kw)
        return wrapped
    return deco


def is_reviewer(u=None):
    u = u or current_user()
    return bool(u) and u["role"] in REVIEWERS


def sheet_scope(u=None, alias="s"):
    """v5.2: SQL kept for 'other people's sheets'. Only the Admin sees another lecturer's DRAFT; the HOD and the
    Examiner see a result only once it has been sent to them (submitted, returned, approved)."""
    u = u or current_user()
    if u and u["role"] == "admin":
        return ""
    uid = int(u["id"]) if u else 0
    return f" AND ({alias}.owner_id={uid} OR {alias}.status<>'DRAFT')"


def sees_sheet(u, s):
    return s["owner_id"] == u["id"] or u["role"] == "admin" or (u["role"] in REVIEWERS and s["status"] != "DRAFT")


def has_signature(user_id):
    return os.path.exists(os.path.join(SIG_DIR, f"{user_id}.png"))


def clean_signature(path):
    """v5.1: make a signature show clearly — whatever was uploaded (a photo of a page, a scan, a drawing, a
    transparent PNG): flatten it on white, find the ink, cut away the empty paper around it and make the ink dark.
    A small signature in the middle of a big white photo used to print as an invisible speck. -> True if ink found."""
    try:
        from PIL import Image, ImageOps
        im = Image.open(path)
        im.load()
        rgba = im.convert("RGBA")
        flat = Image.new("RGB", rgba.size, (255, 255, 255))
        flat.paste(rgba, mask=rgba.split()[3])
        g = ImageOps.autocontrast(flat.convert("L"), cutoff=1)
        hist = g.histogram()
        total = sum(hist)
        acc, paper = 0, 255                              # the paper: the light level most of the picture has
        for v in range(255, -1, -1):
            acc += hist[v]
            if acc >= total * 0.5:
                paper = v
                break
        cut = max(40, paper - 60)                        # ink is clearly darker than the paper
        mask = g.point(lambda x: 255 if x < cut else 0)
        box = mask.getbbox()
        if not box:
            return False
        w, h = g.size
        pad = max(4, int(0.04 * max(box[2] - box[0], box[3] - box[1])))
        box = (max(0, box[0] - pad), max(0, box[1] - pad), min(w, box[2] + pad), min(h, box[3] + pad))
        ink = flat.crop(box)
        m = mask.crop(box)
        out = Image.new("RGB", ink.size, (255, 255, 255))
        dark = ink.point(lambda x: int(x * 0.55))        # deepen the pen colour
        out.paste(dark, mask=m)
        if out.width > 600:
            out = out.resize((600, max(1, int(out.height * 600 / out.width))))
        if out.height > 220:
            out = out.resize((max(1, int(out.width * 220 / out.height)), 220))
        out.save(path, "PNG")
        return True
    except Exception:                                    # noqa: BLE001 - leave the file as it is
        return True


def signature_everywhere(uid):
    """v5.2: a new / replaced signature goes on ALL the lecturer's results at once — also the copies kept with the
    results he already sent (and those of a second account with his name, from the desktop import)."""
    src = os.path.join(SIG_DIR, f"{uid}.png")
    if not os.path.exists(src):
        return 0
    row = db().execute("SELECT full_name FROM users WHERE id=?", (uid,)).fetchone()
    ids = {uid}
    if row and (row["full_name"] or "").strip():
        key = " ".join(re.sub(r"[^a-z ]", " ", row["full_name"].lower().replace("engr.", "").replace("engr", "")).split())
        for u in db().execute("SELECT id, full_name FROM users"):
            k2 = " ".join(re.sub(r"[^a-z ]", " ", (u["full_name"] or "").lower().replace("engr.", "").replace("engr", "")).split())
            if k2 == key:
                ids.add(u["id"])
    n = 0
    os.makedirs(os.path.join(SIG_DIR, "sent"), exist_ok=True)
    for i in ids:
        for s in db().execute("SELECT id FROM sheets WHERE owner_id=?", (i,)):
            kept = os.path.join(SIG_DIR, "sent", f"{s['id']}.png")
            if os.path.exists(kept):
                shutil.copy2(src, kept)
                n += 1
    return n


def _blank_image(path):
    """v5.0: a kept signature that is empty (no ink) does not count — the lecturer's real one is used instead."""
    try:
        from PIL import Image
        im = Image.open(path).convert("RGBA")
        base = Image.new("RGBA", im.size, (255, 255, 255, 255))
        im = Image.alpha_composite(base, im).convert("L")
        return im.getextrema()[0] > 200                  # nothing darker than light grey: no signature in it
    except Exception:                                    # noqa: BLE001
        return os.path.getsize(path) < 100


def lecturer_sig_file(owner_id):
    """v5.0: the lecturer's signature for his results — his own file, or (a result brought in from the desktop app
    under a second account with the same name) the signature of the account with the same name."""
    p = os.path.join(SIG_DIR, f"{owner_id}.png")
    if os.path.exists(p) and not _blank_image(p):
        return p
    row = db().execute("SELECT full_name, username, guest_of FROM users WHERE id=?", (owner_id,)).fetchone()
    if row and row["guest_of"]:                 # 3.0 Nov: a lecturer of another department: his own signature there
        try:
            con = depts.raw(row["guest_of"])
            h = con.execute("SELECT id FROM users WHERE username=? AND COALESCE(guest_of,'')=''",
                            (row["username"],)).fetchone()
            con.close()
            hp = os.path.join(depts.dept_dir(row["guest_of"]), "signatures", f"{h[0]}.png") if h else ""
            if hp and os.path.exists(hp) and not _blank_image(hp):
                return hp
        except Exception:                                   # noqa: BLE001
            pass
    if not row or not (row["full_name"] or "").strip():
        return None
    key = " ".join(re.sub(r"[^a-z ]", " ", row["full_name"].lower().replace("engr.", "").replace("engr", "")).split())
    for u in db().execute("SELECT id, full_name FROM users WHERE id<>?", (owner_id,)):
        k2 = " ".join(re.sub(r"[^a-z ]", " ", (u["full_name"] or "").lower().replace("engr.", "").replace("engr", "")).split())
        if k2 and k2 == key and os.path.exists(os.path.join(SIG_DIR, f"{u['id']}.png")) \
                and not _blank_image(os.path.join(SIG_DIR, f"{u['id']}.png")):
            return os.path.join(SIG_DIR, f"{u['id']}.png")
    return None


# ------------------------------------------- v5.2 who may use what (Admin) --
PERMS = {"bs": "Broadsheet & GPA", "detail": "Detail Result Sheet"}


def perm_list(key):
    """None = never set (everybody, as before); else the ids the Admin ticked."""
    v = setting(f"perm_{key}")
    if not v:
        return None
    try:
        return {int(x) for x in json.loads(v)}
    except (ValueError, TypeError):
        return None


def may_use(key, u=None):
    u = u or current_user()
    if not u:
        return False
    if u["role"] == "admin":
        return True
    ids = perm_list(key)
    return ids is None or u["id"] in ids


def _perm_of_path(p):
    if p in ("/broadsheet", "/broadsheet.xlsx"):
        return "bs"
    if p.startswith(("/broadsheet/detail", "/broadsheet/saved")):
        return "detail"
    return None


@app.before_request
def _perm_gate():
    key = _perm_of_path(request.path)
    if key and current_user() and not may_use(key):
        return render_template("error.html", code=403,
                               message=f"{PERMS[key]} is not open to your account."), 403


@app.before_request
def _csrf_protect():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    if request.method == "POST" and not request.path.startswith("/api/m/"):   # 3.0 Dec: the phone app uses a token
        token = request.form.get("csrf")
        if not token or token != session.get("csrf"):
            if request.path.startswith("/passkey/"):      # 3.0 Online: page open while the app restarted
                return jsonify({"ok": False, "stale": True,
                                "error": "The page was open too long. It is refreshing: press the fingerprint again."}), 200
            abort(400, "Your form expired. Go back, refresh the page and try again.")


_GZ_STATIC = {}


def _gzip_static(resp):
    """3.0 Dec speed: style.css (120 KB) and the scripts go out compressed (about 6 times smaller), kept ready
    in memory, so a phone on the WiFi gets the page faster."""
    path = os.path.join(app.static_folder, (request.view_args or {}).get("filename", ""))
    try:
        mt = os.path.getmtime(path)
    except OSError:
        return resp
    hit = _GZ_STATIC.get(path)
    if not hit or hit[0] != mt:
        import gzip
        with open(path, "rb") as fh:
            hit = (mt, gzip.compress(fh.read(), compresslevel=9))
        _GZ_STATIC[path] = hit
    resp.direct_passthrough = False
    resp.set_data(hit[1])
    resp.headers["Content-Encoding"] = "gzip"
    resp.headers["Content-Length"] = str(len(hit[1]))
    resp.headers["Vary"] = "Accept-Encoding"
    if request.args.get("v"):                            # style.css?v=: a new version gets a new address
        resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    return resp


@app.before_request
def _clock_start():
    g._t0 = time.perf_counter()


def _slow_log():
    return os.path.join(str(DATA_DIR), "slow_pages.log")


def _note_slow(resp):
    """3.0 Dec: any page that took more than 2 seconds is written down (Network & start-up page shows them),
    so a slow part can be found and made faster."""
    t0 = g.get("_t0")
    if t0 is None:
        return
    dt = time.perf_counter() - t0
    if dt < 2 or request.endpoint in (None, "static"):
        return
    try:
        u = current_user()
        SLOW_LOG = _slow_log()
        with open(SLOW_LOG, "a", encoding="utf-8") as fh:
            fh.write(f"{now()}\t{dt:.1f}\t{request.method} {request.path}\t{request.endpoint}\t{u['role'] if u else ''}\n")
        if os.path.getsize(SLOW_LOG) > 200_000:
            with open(SLOW_LOG, encoding="utf-8") as fh:
                keep = fh.readlines()[-500:]
            with open(SLOW_LOG, "w", encoding="utf-8") as fh:
                fh.writelines(keep)
    except Exception:                                  # noqa: BLE001
        pass


def slow_pages(n=40):
    try:
        with open(_slow_log(), encoding="utf-8") as fh:
            rows = [ln.rstrip("\n").split("\t") for ln in fh.readlines()[-n:]]
        return [r for r in reversed(rows) if len(r) >= 4]
    except OSError:
        return []


@app.after_request
def _compress(resp):
    """v3.9.3 speed: send pages gzip-compressed (about 5-8 times smaller over WiFi / LAN)."""
    _note_slow(resp)
    try:
        if request.endpoint == "static" and resp.status_code == 200 and "gzip" in request.headers.get("Accept-Encoding", "") \
                and resp.mimetype in ("text/css", "text/javascript", "application/javascript", "image/svg+xml"):
            return _gzip_static(resp)

        if (resp.direct_passthrough or resp.status_code != 200 or "gzip" not in request.headers.get("Accept-Encoding", "")
                or resp.headers.get("Content-Encoding") or resp.mimetype not in ("text/html", "application/json")):
            return resp
        data = resp.get_data()
        if len(data) < 1500:
            return resp
        import gzip
        resp.set_data(gzip.compress(data, compresslevel=5))
        resp.headers["Content-Encoding"] = "gzip"
        resp.headers["Content-Length"] = str(len(resp.get_data()))
        resp.headers["Vary"] = "Accept-Encoding"
    except Exception:                                  # noqa: BLE001 - never break a page for this
        pass
    return resp


# ------------------------------------------------ v5.2 the Admin is private --
_ADMIN_TEXT = [
    (re.compile(r"Admin\s*(?:→|->)\s*"), ""),
    (re.compile(r"\bHOD\s*/\s*Admin\s*/\s*Examiner\b"), "HOD / Examiner"),
    (re.compile(r"\bHOD\s*/\s*Examiner\s*/\s*Admin(?:istrator)?\b"), "HOD / Examiner"),
    (re.compile(r"\bHOD,\s*(?:the\s+)?Examiner,?\s+(and|or)\s+(?:the\s+)?Admin(?:istrator)?\b"), r"HOD \1 Examiner"),
    (re.compile(r"\bHOD\s*/\s*Admin(?:istrator)?\b"), "HOD"),
    (re.compile(r"\s*\((?:with|and|or) the Admin(?:istrator)?\)"), ""),
    (re.compile(r"\s*(?:,|/|\bor\b|\band\b)\s*(?:the\s+|an\s+)?Admin(?:istrator)?s?\b(?![\w-])"), ""),
    (re.compile(r"\b(?:the\s+|an\s+)?Admin(?:istrator)?s?\s*(?:,|/|\bor\b|\band\b)\s*"), ""),
]


def admin_hidden():
    """Everybody except an Admin: the Admin does not exist (names, roles and wording are taken out)."""
    u = current_user()
    return not (u and u["role"] == "admin")


def hide_admin_text(t):
    names = g.get("_admin_names")
    if names is None:
        names = []
        for r in db().execute("SELECT username, full_name FROM users WHERE role='admin'"):
            if len((r["full_name"] or "").strip()) >= 4:
                names.append((r["full_name"].strip(), "the Department"))
            names.append(("@" + r["username"], ""))
            names.append(("(" + r["username"] + ")", ""))
        g._admin_names = names
    for a, b in names:
        if a in t:
            t = t.replace(a, b)
    if "Admin" in t:
        for rx, rep in _ADMIN_TEXT:
            t = rx.sub(rep, t)
    return t


@app.after_request
def _hide_admin(resp):
    try:
        if resp.direct_passthrough or resp.headers.get("Content-Encoding") or \
                resp.mimetype not in ("text/html", "application/json") or not admin_hidden():
            return resp
        t = resp.get_data(as_text=True)
        t2 = hide_admin_text(t)
        if t2 != t:
            resp.set_data(t2)
    except Exception:                                  # noqa: BLE001 - never break a page for this
        pass
    return resp


@app.template_filter("sc")
def _fmt_score(v):
    """v4.8: a score with one decimal, like the desktop app — 14.0."""
    if v is None or v == "":
        return ""
    try:
        return f"{float(v):.1f}"
    except (TypeError, ValueError):
        return v


@app.template_filter("n")
def _fmt_num(v):
    """12.0 -> '12', 7.5 -> '7.5', None -> ''."""
    if v is None or v == "":
        return ""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return v
    return str(int(v)) if v.is_integer() else f"{v:.2f}".rstrip("0").rstrip(".")


@app.context_processor
def _inject():
    u = current_user()
    pending = 0
    if u and u["role"] in REVIEWERS:
        pending = db().execute("SELECT COUNT(*) FROM sheets WHERE status='SUBMITTED'").fetchone()[0]
    return {
        "me": u,
        "ROLES": ROLES,
        "STATUS_LABEL": STATUS_LABEL,
        "csrf": session.get("csrf", ""),
        "pending_count": pending,
        "unread_comments": comments.unread_count(db(), u) if u else 0,
        "new_approvals": db().execute("SELECT COUNT(*) FROM sheets WHERE owner_id=? AND status='APPROVED'"
                                      " AND approval_seen=0", (u["id"],)).fetchone()[0] if u else 0,
        "app_name": APP_NAME,
        "version": VERSION,
        "asset_v": _asset_v(),
        "inst": setting("institution"),
        "dept": setting("department"),
        "faculty": setting("faculty"),
        "has_logo": logo_file() is not None,
        "is_reviewer": is_reviewer(u) if u else False,
        "public_check": setting("public_check") == "1",
        "all_sessions": known_sessions() if u else [],
        "next_session": next_session() if u else "",
        "can_add_session": bool(u) and u["role"] in REVIEWERS,
        "may_use": may_use,
        "pending_accounts": db().execute("SELECT COUNT(*) FROM users WHERE status='pending'").fetchone()[0]
        if u and u["role"] in ("admin", "hod") else 0,
    }


# ------------------------------------------------------- v3.9.6 sessions ----
SESSION_RE = re.compile(r"^((?:19|20)\d{2})\s*/\s*((?:19|20)\d{2})$")


def clean_session(s):
    m = SESSION_RE.match(" ".join(str(s or "").split()))
    if not m or int(m.group(2)) != int(m.group(1)) + 1:
        return None
    return f"{m.group(1)}/{m.group(2)}"


def known_sessions():
    """Every session the app knows (results, allocations, time tables, projects, register) plus the sessions
    created with "+ New session" — newest first. Read once per page."""
    if getattr(g, "_sessions", None) is not None:
        return g._sessions
    out = set()
    for t, col in (("sheets", "session"), ("alloc_meta", "session"), ("tt_meta", "session"), ("proj_meta", "session"),
                   ("register", "entry_session")):
        try:
            out |= {r[0] for r in db().execute(f"SELECT DISTINCT {col} FROM {t}") if r[0]}
        except sqlite3.Error:
            pass
    out |= {x for x in (setting("sessions_extra") or "").split(",") if x}
    g._sessions = sorted({x for x in (clean_session(v) for v in out) if x}, reverse=True)
    return g._sessions


def next_session():
    ss = known_sessions()
    if ss:
        y = int(ss[0][:4]) + 1
    else:
        y = datetime.now().year if datetime.now().month >= 9 else datetime.now().year - 1
    return f"{y}/{y + 1}"


@app.route("/sessions/add", methods=["POST"])
@login_required
def sessions_add():
    u = current_user()
    if u["role"] not in REVIEWERS:
        return jsonify(ok=False, error="Only the HOD, Examiner or Admin can create a session."), 403
    s = clean_session(request.form.get("session"))
    if not s:
        return jsonify(ok=False, error="Type the session like 2026/2027 (the second year one after the first)."), 400
    extra = [x for x in (setting("sessions_extra") or "").split(",") if x]
    if s not in extra:
        extra.append(s)
        db().execute("INSERT OR REPLACE INTO settings(key, value) VALUES('sessions_extra', ?)", (",".join(sorted(extra)),))
        g.pop("_settings", None)
        log("new session", detail=s)
        db().commit()
    return jsonify(ok=True, session=s)


# ------------------------------------------------------------- sheet utils -
CFG_KEYS = list(DEFAULT_CFG.keys())


def sheet_cfg(sheet):
    cfg = dict(DEFAULT_CFG)
    for k in CFG_KEYS:
        if k in sheet.keys() and sheet[k] is not None:
            cfg[k] = sheet[k]
    # 3.0 Nov: the Tab 2 formula fills empty CA / TEST / CBT of typed rows too, except "My finished result"
    # (kept exactly as uploaded: its original file is kept in orig_path)
    cfg["formula_fill"] = 0 if ("orig_path" in sheet.keys() and sheet["orig_path"]) else 1
    return cfg


def get_sheet(sheet_id, for_edit=False):
    s = db().execute(
        "SELECT s.*, u.full_name AS owner_name, u.username AS owner_username,"
        " r.full_name AS reviewer_name, r.role AS reviewer_role FROM sheets s"
        " JOIN users u ON u.id = s.owner_id LEFT JOIN users r ON r.id = s.reviewed_by"
        " WHERE s.id=?", (sheet_id,)).fetchone()
    if not s:
        abort(404)
    u = current_user()
    own = s["owner_id"] == u["id"]
    if not own and not sees_sheet(u, s):
        abort(403)
    if for_edit:
        if not own:
            abort(403)
        if s["status"] not in ("DRAFT", "RETURNED"):
            flash("This sheet is locked while it is under review or approved.", "warn")
            return None
    return s


def sheet_scores(sheet_id):
    return db().execute(
        "SELECT * FROM scores WHERE sheet_id=? ORDER BY pos, matric", (sheet_id,)).fetchall()


def sheet_stats(rows, sheet=None):
    reruns = 0
    if sheet is not None:            # rerun students are counted separately
        rr = rerun_set((r["matric"] for r in rows), sheet["session"], sheet["level"])
        reruns = sum(1 for r in rows if str(r["matric"]).strip().upper() in rr)
        rows = [r for r in rows if str(r["matric"]).strip().upper() not in rr]
    graded = [r for r in rows if r["total"] is not None and not r["no_att"]]
    totals = [r["total"] for r in graded]
    passed = sum(1 for t in totals if t >= 40)
    no_att = sum(1 for r in rows if r["no_att"])
    return {
        "count": len(rows),
        "sat": len(totals),
        "passed": passed,
        "failed": len(totals) - passed,
        "no_att": no_att,
        "reruns": reruns,
        "rate": round(100.0 * passed / len(totals), 1) if totals else 0.0,
        "avg": round(sum(totals) / len(totals), 1) if totals else 0.0,
        "high": max(totals) if totals else 0,
        "low": min(totals) if totals else 0,
    }


def save_rows(sheet, rows):
    """Replace a sheet's students. rows: dicts with matric, name, mode, pbt_raw, test_raw,
    att, ca, test, cbt, pbt, total_given. Scores are recomputed with the sheet's formula."""
    cfg = sheet_cfg(sheet)
    rnd = setting("round_up") == "1"
    con = db()
    con.execute("DELETE FROM scores WHERE sheet_id=?", (sheet["id"],))
    seen, dupes = set(), 0
    for pos, r in enumerate(rows):
        matric = str(r.get("matric") or "").strip().upper()
        if not matric:
            continue
        if matric in seen:
            dupes += 1
            continue
        seen.add(matric)
        mode = "direct" if r.get("mode") == "direct" else "formula"
        src = {
            "mode": mode,
            "pbt_raw": to_num(r.get("pbt_raw")), "test_raw": to_num(r.get("test_raw")),
            "att": to_num(r.get("att")),
            "ca": to_num(r.get("ca")), "test": to_num(r.get("test")),
            "cbt": to_num(r.get("cbt")), "pbt": to_num(r.get("pbt")),
            "total_given": to_num(r.get("total_given")),
            "ca_ov": to_num(r.get("ca_ov")), "test_ov": to_num(r.get("test_ov")),
            "cbt_ov": to_num(r.get("cbt_ov")),
        }
        out = compute_row(src, cfg, rnd)
        con.execute(
            "INSERT INTO scores(sheet_id, pos, matric, name, mode, pbt_raw, test_raw, att,"
            " total_given, ca, test, cbt, prac, pbt, total, grade, gp, no_att,"
            " ca_in, test_in, cbt_in, pbt_in, ca_ov, test_ov, cbt_ov)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (sheet["id"], pos, matric, str(r.get("name") or "").strip().upper(), mode,
             src["pbt_raw"], src["test_raw"], src["att"],
             src["total_given"] if mode == "direct" else None,
             out["ca"], out["test"], out["cbt"], out["prac"], out["pbt"],
             out["total"], out["grade"], out["gp"], out["no_att"],
             *([src[k] for k in ("ca", "test", "cbt", "pbt")] if mode == "direct" else [None] * 4),
             *([src[k + "_ov"] for k in ("ca", "test", "cbt")] if mode == "formula" else [None] * 3)))
    con.execute("UPDATE sheets SET updated_at=? WHERE id=?", (now(), sheet["id"]))
    return len(seen), dupes


def typed_in(r, k):
    """The CA / TEST / CBT / PBT of a typed (direct) row as typed, before limits and adjustments. 3.0 Nov: a box left
    empty stays empty (the adjustment gives it its marks, so the adjusted mark must not be taken as typed); only very
    old rows saved before the typed values were kept fall back to the stored mark."""
    d = dict(r)
    if any(d.get(x + "_in") is not None for x in ("ca", "test", "cbt", "pbt")):
        return d.get(k + "_in")
    return d.get(k)


app.jinja_env.globals["typed_in"] = typed_in


def row_source(r):
    """What a stored score row was built from (used to recompute or merge)."""
    d = dict(r)
    if d["mode"] == "direct":
        def orig(k):   # the score as imported/typed, before limits and adjustments
            return typed_in(d, k)
        return {"matric": d["matric"], "name": d["name"], "mode": "direct", "att": d["att"],
                "ca": orig("ca"), "test": orig("test"), "cbt": orig("cbt"), "pbt": orig("pbt"),
                "total_given": d["total_given"]}
    return {"matric": d["matric"], "name": d["name"], "mode": "formula",
            "pbt_raw": d["pbt_raw"], "test_raw": d["test_raw"], "att": d["att"],
            "ca_ov": d.get("ca_ov"), "test_ov": d.get("test_ov"), "cbt_ov": d.get("cbt_ov")}


def recompute_sheet(sheet):
    save_rows(sheet, [row_source(r) for r in sheet_scores(sheet["id"])])


# ------------------------------------------------------------ file import --
HEADER_KEYS = {
    "matric": ("matric", "mat no", "matno", "mat. no", "reg", "registration", "admission",
               "matriculation", "form no", "form number", "form num", "application no"),
    "name": ("name", "names", "student", "students", "surname", "full name"),
    "ca": ("ca", "c.a", "c/a", "continuous", "assignment"),
    "test": ("test",),
    "cbt": ("cbt",),
    "pbt": ("pbt", "theory", "written", "pbt score", "exam score"),
    "exam": ("exam", "examination"),
    "score": ("score", "scores", "mark", "marks", "marks obtained", "obtained", "raw score", "raw scores",
              "exam mark", "exam marks", "result", "results"),         # 3.0 Nov: a PBT-only file says "Score"
    "att": ("att", "attendance", "att%", "att %", "attendance %", "percent", "attendance score"),
    "total": ("total", "total score"),
    "sn": ("s/n", "sn", "s.n", "s/no", "no", "no."),
}


def _match(header):
    h = " ".join(str(header or "").strip().lower().replace("_", " ").split())
    if not h:
        return None
    for key, words in HEADER_KEYS.items():
        for w in words:
            if h == w or h.startswith(w + " ") or h.startswith(w + "(") or h.startswith(w + "."):
                return key
    if "matric" in h or ("reg" in h and ("no" in h or "num" in h)) or h in ("mat no", "mat. no", "mat no.", "mat number"):
        return "matric"
    if "name" in h:
        return "name"
    if "attend" in h:
        return "att"
    return None


def _clean(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return " ".join(str(v).split())


def _docx_rows(data):
    import docx
    d = docx.Document(io.BytesIO(data))
    rows = []
    for t in d.tables:
        for tr in t.rows:
            cells, last = [], None
            for c in tr.cells:            # merged cells repeat: keep position, blank repeats
                key = id(c._tc)
                cells.append("" if key == last else _clean(c.text))
                last = key
            rows.append(cells)
    if not rows:
        raise ValueError("No table was found in the Word document.")
    return rows


def _pdf_rows(data):
    import pdfplumber
    rows = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for page in pdf.pages:
            tables = page.extract_tables() or []
            if not tables:            # no ruled lines: fall back to text alignment
                tables = page.extract_tables({"vertical_strategy": "text",
                                              "horizontal_strategy": "text"}) or []
            for t in tables:
                for r in t:
                    rows.append([_clean(c) for c in r])
    if not rows or not any(_match(c) == "matric" for r in rows[:40] for c in r):
        rows = _pdf_text_rows(data) or rows
    if not rows:
        raise ValueError("No table could be read from the PDF (scanned PDFs cannot be read).")
    return rows


def _pdf_text_rows(data):
    """Fallback for PDFs without ruled tables: read text lines.
    Header line names the columns; each student line is  [S/N] MATRIC NAME... numbers..."""
    import re
    import pdfplumber
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        lines = [ln for page in pdf.pages for ln in (page.extract_text() or "").splitlines()]
    header, scores = None, []
    for ln in lines:
        if header is None and re.search(r"matric|reg\.?\s*no", ln, re.I):
            words = re.findall(r"[A-Za-z%/.]+", ln)
            scores = [w.upper() for w in words if _match(w) in ("ca", "test", "cbt", "pbt", "exam", "total", "score")]
            scores = [w for i, w in enumerate(scores)        # "MARKS OBTAINED" is one column, not two
                      if not (i and _match(w) == "score" and _match(scores[i - 1]) == "score")]
            header = ["S/N", "MATRIC NO", "NAME"] + scores
    if header is None:
        return []
    out = [header]
    pat = re.compile(r"^\s*(\d{1,4}\.?\s+)?([A-Za-z0-9/]*\d[A-Za-z0-9/]*)\s+([A-Za-z][A-Za-z .,'-]*?)((?:\s+\d+(?:\.\d+)?)*)\s*$")
    for ln in lines:
        m = pat.match(ln)
        if not m or not re.search(r"[A-Za-z]", m.group(2)):
            continue
        nums = m.group(4).split()
        out.append([(m.group(1) or "").strip(" ."), m.group(2), m.group(3).strip()] + nums[:len(scores)])
    return out if len(out) > 1 else []


def read_file(file_storage):
    """Any supported file -> (rows of cell strings, heading text lines above the table)."""
    filename = (file_storage.filename or "").lower()
    data = file_storage.read()
    lines = []
    if filename.endswith(".csv"):
        text = data.decode("utf-8-sig", errors="replace")
        raw = list(csv.reader(io.StringIO(text)))
    elif filename.endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        sheets = [wb.active] + [w for w in wb.worksheets if w is not wb.active]
        raw = []
        for w in sheets:               # 3.0 Nov: the scores may be on another worksheet
            rr = [list(r) for r in w.iter_rows(values_only=True)]
            if any(_match(_clean(c)) == "matric" for r in rr[:40] for c in r):
                raw = rr
                break
            raw = raw or rr
    elif filename.endswith(".xls"):    # 3.0 Nov: old Excel 97-2003 files
        try:
            import xlrd
        except ImportError:
            raise ValueError("This is an old Excel file (.xls). Open it in Excel and use Save As, Excel Workbook"
                             " (.xlsx), then upload the .xlsx.") from None
        book = xlrd.open_workbook(file_contents=data)
        raw = []
        for w in book.sheets():
            rr = [w.row_values(i) for i in range(w.nrows)]
            if any(_match(_clean(c)) == "matric" for r in rr[:40] for c in r):
                raw = rr
                break
            raw = raw or rr
    elif filename.endswith(".docx"):
        return _docx_rows(data), _docx_heading(data)
    elif filename.endswith(".pdf"):
        return _pdf_rows(data), _pdf_heading(data)
    elif filename.endswith(".doc"):
        raise ValueError("This is an old Word file (.doc). Open it in Word and use Save As, Word Document (.docx),"
                         " then upload the .docx.")
    else:
        raise ValueError("Unsupported file. Use Excel (.xlsx or .xls), CSV, Word (.docx) or PDF.")
    rows = [[_clean(c) for c in r] for r in raw]
    for r in raw:                                   # heading = rows above the header row
        if any(_match(_clean(c)) == "matric" for c in r):
            break
        for c in r:
            if c is not None and str(c).strip():
                lines += str(c).splitlines()
    return rows, lines


def read_table(file_storage):
    return read_file(file_storage)[0]


def _docx_heading(data):
    import docx
    d = docx.Document(io.BytesIO(data))
    lines = []
    body = d.element.body
    for child in body.iterchildren():
        tag = child.tag.split("}")[-1]
        if tag == "p":
            t = "".join(x.text or "" for x in child.iter() if x.tag.endswith("}t"))
            lines.append(t)
        elif tag == "tbl":
            tbl = docx.table.Table(child, d)
            for tr in tbl.rows:
                texts = [c.text for c in tr.cells]
                if any(_match(_clean(t)) == "matric" for t in texts):
                    return [x for x in lines if x.strip()]
                seen = set()
                for c in tr.cells:
                    if id(c._tc) in seen:
                        continue
                    seen.add(id(c._tc))
                    lines += [p.text for p in c.paragraphs]
    return [x for x in lines if x.strip()]


def _pdf_heading(data):
    import pdfplumber
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        text = pdf.pages[0].extract_text() or "" if pdf.pages else ""
    out = []
    for ln in text.splitlines():
        if re.search(r"matric|reg\.?\s*no", ln, re.I):
            break
        out.append(ln)
    return out


def heading_info(rows, lines):
    """Course information from the heading, matric numbers and course code."""
    matrics = []
    try:
        _, headers, start = find_header(rows)
        m = guess_mapping(headers)
        if "matric" in m:
            matrics = [r[m["matric"]] for r in data_rows(rows, start, m["matric"])]
    except ValueError:
        pass
    info, src = detect_heading(lines, matrics)
    code = info.get("course_code")
    if code:                                   # units/title from earlier sheets of this course
        prev = db().execute("SELECT units, course_title FROM sheets WHERE course_code=?"
                            " ORDER BY id DESC LIMIT 1", (code,)).fetchone()
        if prev:
            if "units" not in info:
                info["units"], src["units"] = prev["units"], "earlier sheet of " + code
            if "course_title" not in info and prev["course_title"]:
                info["course_title"], src["course_title"] = prev["course_title"], "earlier sheet of " + code
        elif "units" not in info and code in KNOWN_UNITS:
            info["units"], src["units"] = KNOWN_UNITS[code], "course list"
    return info, src


KNOWN_UNITS = {"CEC 315": 2, "CEC 411": 2, "CEC 413": 3}


def find_header(table):
    """Locate the header row (the one naming the matric column). Handles a second header
    row such as  CA | EXAM  over  CA | TEST | CBT | PBT. Returns (index, headers, data_start)."""
    for i, row in enumerate(table[:40]):
        if any(_match(c) == "matric" for c in row):
            headers = list(row)
            start = i + 1
            if i + 1 < len(table):
                sub = table[i + 1]
                hits = [j for j, c in enumerate(sub) if _match(c) in ("ca", "test", "cbt", "pbt", "exam", "total")]
                if len(hits) >= 2:
                    for j in hits:
                        while len(headers) <= j:
                            headers.append("")
                        headers[j] = sub[j]
                    start = i + 2
            # fill blanks left by merged header cells
            headers = [h if h else f"Column {chr(65 + j) if j < 26 else j + 1}" for j, h in enumerate(headers)]
            return i, headers, start
    raise ValueError("No header row with a 'Matric No' column was found in the first 40 rows.")


def guess_mapping(headers, body=None):
    m = {}
    for j, h in enumerate(headers):
        k = _match(h)
        if k and k not in m:
            m[k] = j
    if "pbt" not in m and "exam" in m:
        m["pbt"] = m["exam"]
    # 3.0 Nov: a file with only the PBT often calls it "Score", "Marks" or even "Total"
    if "pbt" not in m and "score" in m:
        m["pbt"] = m["score"]
    if "pbt" not in m and "total" in m and not any(k in m for k in ("ca", "test", "cbt")):
        m["pbt"] = m["total"]
    if "pbt" not in m and body:                      # last chance: the column that holds the scores
        used = {m.get(k) for k in ("matric", "name", "sn", "att")}
        best, best_n = None, 0
        for j in range(len(headers)):
            if j in used:
                continue
            vals = [to_num(r[j]) for r in body if j < len(r)]
            n = sum(1 for v in vals if v is not None and 0 <= v <= 100)
            if n > best_n and n >= max(1, len(body) // 3):
                best, best_n = j, n
        if best is not None:
            m["pbt"] = best
    return m


def data_rows(table, start, matric_col):
    out = []
    for row in table[start:]:
        if matric_col >= len(row):
            continue
        matric = str(row[matric_col] or "").strip()
        if not matric or not any(ch.isdigit() for ch in matric) or _match(matric):
            continue                       # skip junk / repeated header / signature rows
        out.append(row)
    return out


def upload_path(sheet_id):
    os.makedirs(os.path.join(DATA_DIR, "uploads"), exist_ok=True)
    return os.path.join(DATA_DIR, "uploads", f"sheet_{sheet_id}.json")


# ================================================================ routes ====
def relink():
    """v4.3: link names on the Lecturers list to accounts by FULL NAME (see allocation.auto_link)."""
    f = getattr(sys.modules[__name__], "auto_link", None)
    if f:
        try:
            f()
        except Exception:                                  # noqa: BLE001 - never stop a sign-in
            pass


def staff_sign_in(u, nxt="", how="login"):
    """Sign a staff member in (password or 👆 fingerprint / face) -> where to go next."""
    dept = depts.current()
    session.clear()
    session["dept"] = dept                      # 3.0 Nov: the department of this account
    session["home"] = (u["guest_of"] if "guest_of" in u.keys() else "") or dept
    session["uname"] = u["username"]
    session["uid"] = u["id"]
    session["csrf"] = secrets.token_hex(16)
    session.permanent = True
    g.pop("user", None)
    relink()                                    # v4.3: find this lecturer's allocated courses by full name
    log(how)
    db().commit()
    nxt = nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("dashboard")
    if not lecturer_sig_file(session["uid"]) and \
            db().execute("SELECT 1 FROM sheets WHERE owner_id=? LIMIT 1", (session["uid"],)).fetchone():
        return redirect(url_for("sign_first", back=nxt))   # v5.0: results but no signature -> sign first
    return redirect(nxt)


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user():
        return redirect(url_for("dashboard"))
    if session.get("student"):
        return redirect(url_for("student_home"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        u = db().execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if u and check_password_hash(u["password_hash"], password) and (u["status"] or "active") == "pending":
            flash("Your account is waiting for approval by the HOD. Try again once it is approved.", "warn")
            return render_template("login.html", allow_register=setting("allow_register") == "1")
        if u and check_password_hash(u["password_hash"], password):
            resp = staff_sign_in(u, request.args.get("next", ""))
            session["pk_ask"] = 1                       # 3.0 Nov: offer fingerprint / face if not set here
            return resp
        student = getattr(sys.modules[__name__], "student_try_login", None)    # v4.0: students sign in with the matric
        resp = student(username, password) if student else None
        if resp:
            return resp
        flash("Wrong username / matric number or password.", "error")
    return render_template("login.html", allow_register=setting("allow_register") == "1")


@app.route("/register", methods=["GET", "POST"])
def register():
    if setting("allow_register") != "1":
        flash("Self-registration is turned off. Ask the HOD or admin for an account.", "warn")
        return redirect(url_for("login"))
    if request.method == "POST":
        f = request.form
        username = f.get("username", "").strip()
        name = f.get("full_name", "").strip()
        pw = f.get("password", "")
        if len(username) < 3 or not username.replace("_", "").replace(".", "").isalnum():
            flash("Username: at least 3 letters/numbers, no spaces.", "error")
        elif not name:
            flash("Enter your full name.", "error")
        elif len(pw) < 4:
            flash("Password must be at least 4 characters.", "error")
        elif pw != f.get("confirm", ""):
            flash("The two passwords do not match.", "error")
        elif db().execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone() or \
                    depts.username_taken(username):
            flash("That username is taken (usernames are unique in the whole app, all departments).", "error")
        elif not all(read_security_question(f)) or len(read_security_question(f)[0]) < 5:
            flash("Choose a security question and type its answer — it lets you reset a forgotten password.", "error")
        else:
            cur = db().execute(
                "INSERT INTO users(username, full_name, password_hash, role, status, created_at)"
                " VALUES(?,?,?,'lecturer','pending',?)",
                (username, name, generate_password_hash(pw), now()))
            set_security_question(cur.lastrowid, *read_security_question(f))
            log("account request", detail=f"{username} — {name}")
            notify_event("staff_pending", name=name)
            db().commit()                               # v5.3: waits for the HOD (or Admin) to approve it
            flash(f"Thank you, {name} — your account has been sent to the HOD for approval. You can sign in once "
                  "it is approved.", "ok")
            return redirect(url_for("login"))
    return render_template("register.html")


@app.route("/logout")
def logout():
    if session.get("uid") and getattr(sys.modules[__name__], "AUTO", None):
        AUTO.later("logout")          # automatic backup at every sign-out
    session.clear()
    return redirect(url_for("login"))


@app.route("/")
@login_required
def dashboard():
    u = current_user()
    mine = db().execute(
        "SELECT s.*, (SELECT COUNT(*) FROM scores WHERE sheet_id=s.id) AS n"
        " FROM sheets s WHERE owner_id=? ORDER BY updated_at DESC", (u["id"],)).fetchall()
    counts = {k: 0 for k in STATUS_LABEL}
    for s in mine:
        counts[s["status"]] += 1
    overview = None
    if is_reviewer(u):
        overview = db().execute(
            "SELECT status, COUNT(*) AS n FROM sheets s WHERE 1=1" + sheet_scope(u) + " GROUP BY status").fetchall()
        overview = {r["status"]: r["n"] for r in overview}
    approved_new = db().execute(
        "SELECT s.*, r.full_name AS reviewer_name, r.role AS reviewer_role FROM sheets s LEFT JOIN users r"
        " ON r.id=s.reviewed_by WHERE s.owner_id=? AND s.status='APPROVED' AND s.approval_seen=0"
        " ORDER BY s.reviewed_at DESC", (u["id"],)).fetchall()
    return render_template("dashboard.html", sheets=mine, counts=counts, overview=overview, approved_new=approved_new,
                           ips=lan_addresses(), port=PORT,
                           need_sig=not has_signature(u["id"]))


# ------------------------------------------------------------ sheets -------
def course_values(f):
    vals = {
        "session": f.get("session", "").strip(),
        "semester": f.get("semester", "First"),
        "level": f.get("level", "").strip(),
        "programme": f.get("programme", "").strip(),
        "course_code": re.sub(r"^([A-Z]+)\s*-?\s*(\d)", r"\1 \2",
                              " ".join(f.get("course_code", "").upper().split())),
        "course_title": f.get("course_title", "").strip(),
        "units": int(to_num(f.get("units")) or 2),
        "institution": f.get("institution", "").strip() or setting("institution"),
        "department": f.get("department", "").strip() or setting("department"),
    }
    errors = []
    if not vals["session"]:
        errors.append("Session is required (e.g. 2025/2026).")
    if not vals["level"]:
        errors.append("Level / programme is required (e.g. HND II).")
    if not vals["course_code"]:
        errors.append("Course code is required.")
    return vals, errors


def find_same_sheet(owner_id, v):
    """The one saved result for this lecturer + course + level + semester + session + mode.
    Every change replaces it, so a course is never saved twice."""
    r = db().execute(
        "SELECT id FROM sheets WHERE owner_id=? AND session=? AND semester=? AND level=?"
        " AND UPPER(REPLACE(course_code,' ',''))=UPPER(REPLACE(?,' ',''))"
        " AND LOWER(COALESCE(programme,''))=LOWER(COALESCE(?,'')) AND status<>'REPLACED'"
        " ORDER BY CASE WHEN status IN ('DRAFT','RETURNED') THEN 0 ELSE 1 END, id DESC",   # v3.2: a correction first
        (owner_id, v["session"], v["semester"], v["level"], v["course_code"],
         v.get("programme") or "")).fetchone()
    return r["id"] if r else None


@app.route("/sheet/detect", methods=["POST"])
@login_required
def sheet_detect():
    """Read the course information from an uploaded file's heading (no sheet is created)."""
    file = request.files.get("file")
    if not file or not file.filename:
        return {"ok": False, "error": "No file"}, 400
    try:
        rows, lines = read_file(file)
        info, src = heading_info(rows, lines)
    except Exception as exc:                          # noqa: BLE001
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "info": info, "src": src}


@app.route("/sheet/new", methods=["GET", "POST"])
@login_required
def sheet_new():
    y = datetime.now().year if datetime.now().month >= 9 else datetime.now().year - 1
    vals = {"session": f"{y}/{y + 1}", "semester": "First", "level": "", "programme": "",
            "course_code": "", "course_title": "", "units": 2,
            "institution": setting("institution"), "department": setting("department")}
    for k in ("session", "semester", "level", "programme", "course_code", "course_title", "units"):
        if request.method == "GET" and request.args.get(k):          # from "My courses" (Course Allocation)
            vals[k] = request.args.get(k)
    if request.method == "POST":
        f = request.form.to_dict()
        file = request.files.get("file")
        auto = {}
        if file and file.filename:
            try:
                rows, lines = read_file(file)
                auto, _ = heading_info(rows, lines)
            except Exception:                         # noqa: BLE001 - reported at upload
                auto = {}
            file.stream.seek(0)
            for k, v in auto.items():                 # fill anything left blank
                if not str(f.get(k, "")).strip():
                    f[k] = str(v)
        vals, errors = course_values(f)
        same = None if errors else find_same_sheet(current_user()["id"], vals)
        if same:
            # never save a course twice: open the existing result and replace it
            s_old = get_sheet(same)
            corrected = s_old["status"] in ("SUBMITTED", "APPROVED")
            if corrected:
                # v3.2: already sent — open a correction copy; sending it replaces the sent one
                same = copy_sheet(s_old, current_user()["id"])
                log("correct sheet", same, f"correction of #{s_old['id']} {s_old['course_code']}")
                db().commit()
                flash(f"{vals['course_code']} was already sent to the HOD — a copy is open for correction. When you "
                      "send it, it replaces the one sent before.", "warn")
                s_old = get_sheet(same)
            db().execute("UPDATE sheets SET course_title=COALESCE(NULLIF(?,''),course_title), units=?,"
                         " institution=?, department=?, updated_at=? WHERE id=?",
                         (vals["course_title"], vals["units"], vals["institution"], vals["department"],
                          now(), same))
            db().commit()
            if not corrected:
                flash(f"{vals['course_code']} {vals['level']} {vals['semester']} {vals['session']} is already in"
                      " Load Saved Work — opened it instead of making a copy. Loading a new file replaces it.", "warn")
            if f.get("kind") == "finished" and file and file.filename:
                try:
                    import_finished(get_sheet(same), file)
                except Exception as exc:                   # noqa: BLE001
                    flash(f"Could not read {file.filename}: {exc}", "error")
                return redirect(url_for("sheet_view", sheet_id=same, tab="results"))
            if f.get("kind") == "type":
                fill_from_register(get_sheet(same), carry=bool(f.get("carry")))
                if not sheet_scores(same):
                    return redirect(url_for("sheet_view", sheet_id=same, tab="import", way="all") + "#type")
                return redirect(url_for("sheet_view", sheet_id=same, tab="results"))
            if f.get("kind") == "pbt":
                fill_from_register(get_sheet(same), carry=bool(f.get("carry")), row_mode="formula")
                return redirect(url_for("sheet_view", sheet_id=same, tab="import") + "#type")
            if file and file.filename:
                stage_upload(same, file)
                return redirect(url_for("sheet_view", sheet_id=same, tab="import") + "#mapping")
            return redirect(url_for("sheet_view", sheet_id=same, tab="import"))
        if not errors:
            cur = db().execute(
                "INSERT INTO sheets(owner_id, session, semester, level, programme, course_code,"
                " course_title, units, institution, department, created_at, updated_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (current_user()["id"], vals["session"], vals["semester"], vals["level"],
                 vals["programme"], vals["course_code"], vals["course_title"], vals["units"],
                 vals["institution"], vals["department"], now(), now()))
            persist.apply_cfg(db(), cur.lastrowid, current_user()["id"])   # last Tab 2 settings
            log("create sheet", cur.lastrowid, vals["course_code"])
            db().commit()
            kind = f.get("kind") or "raw"
            new = get_sheet(cur.lastrowid)
            if kind == "finished" and file and file.filename:      # v4.4: a finished result, kept as it came
                try:
                    a, _u, found = import_finished(new, file)
                    flash(f"✅ {vals['course_code']}: {a} students read from your {ORIG_FMT.get(file.filename.rsplit('.', 1)[-1].lower(), 'file')}"
                          f" ({found}). It now looks exactly like a result made in the app — check it, then Submit."
                          " Your original file is kept with it.", "ok")
                except Exception as exc:                   # noqa: BLE001
                    flash(f"Could not read {file.filename}: {exc}", "error")
                return redirect(url_for("sheet_view", sheet_id=cur.lastrowid, tab="results"))
            if kind == "type":                                     # v4.4: type the scores
                n_reg, n_carry = fill_from_register(new, carry=bool(f.get("carry")))
                flash(f"✅ {n_reg} student(s) of the class listed from the Student Register"
                      + (f" and {n_carry} carry-over student(s)" if n_carry else "")
                      + " — type CA / TEST / CBT / PBT; the TOTAL and GRADE work themselves out. Press Save as you go.",
                      "ok" if n_reg or n_carry else "warn")
                if not n_reg and not n_carry:                     # 3.0 Nov: open the typing table (empty rows)
                    flash("No students of this class are in the Student Register yet: type each matric number,"
                          " name and the CA / TEST / CBT / PBT in the empty rows below (＋ Add a student for more).",
                          "warn")
                    return redirect(url_for("sheet_view", sheet_id=cur.lastrowid, tab="import", way="all") + "#type")
                return redirect(url_for("sheet_view", sheet_id=cur.lastrowid, tab="results"))
            if kind == "pbt":                                      # v3.6: type the PBT only, in Tab 1
                n_reg, n_carry = fill_from_register(new, carry=bool(f.get("carry")), row_mode="formula")
                flash(f"✅ {n_reg} student(s) of the class listed from the Student Register"
                      + (f" and {n_carry} carry-over student(s)" if n_carry else "")
                      + " — type the PBT of each student below and press Save. The formula works out CA / TEST / CBT.",
                      "ok" if n_reg or n_carry else "warn")
                if not n_reg and not n_carry:
                    flash("No students of this class are in the Student Register yet — type each matric number and"
                          " name in the empty rows.", "warn")
                return redirect(url_for("sheet_view", sheet_id=cur.lastrowid, tab="import") + "#type")
            flash("Sheet created. Step 1: load your students and PBT scores.", "ok")
            if file and file.filename:
                stage_upload(cur.lastrowid, file)
                return redirect(url_for("sheet_view", sheet_id=cur.lastrowid, tab="import") + "#mapping")
            return redirect(url_for("sheet_view", sheet_id=cur.lastrowid, tab="import"))
        for e in errors:
            flash(e, "error")
    mine = []
    try:
        mine = allocation_courses_for(current_user())
    except Exception:                                   # noqa: BLE001 - allocation not set up yet
        mine = []
    return render_template("sheet_form.html", v=vals, sheet=None, my_courses=mine, cur_courses=curriculum_courses(),
                           semesters=SEMESTERS, levels=LEVELS)


def curriculum_courses():
    """v3.6: every curriculum course (ND / HND, level by level, semester by semester) for the course pickers."""
    try:
        import allocation as _al
        rows = db().execute("SELECT code, title, cls, semester, cu FROM curriculum ORDER BY cls, semester, code").fetchall()
        return [{"code": r["code"], "title": r["title"], "level": _al.class_to_level(r["cls"]), "semester": r["semester"],
                 "units": r["cu"]} for r in rows if _al.class_to_level(r["cls"])]
    except Exception:                                    # noqa: BLE001 - curriculum not set up yet
        return []


def allocation_courses_for(u):
    import allocation as _al
    return [{"code": a["code"], "title": a["title"], "level": _al.class_to_level(a["cls"]), "semester": a["semester"],
             "session": a["session"], "units": a["cu"], "cls": a["cls"]}
            for a in getattr(sys.modules[__name__], "alloc_my_courses", lambda _u: [])(u) if "&" not in a["code"]]


@app.route("/sheet/<int:sheet_id>/details", methods=["GET", "POST"])
@login_required
def sheet_details(sheet_id):
    s = get_sheet(sheet_id, for_edit=True)
    if s is None:
        return redirect(url_for("sheet_view", sheet_id=sheet_id))
    vals = dict(s)
    vals["institution"] = s["institution"] or setting("institution")
    vals["department"] = s["department"] or setting("department")
    if request.method == "POST":
        vals, errors = course_values(request.form)
        other = None if errors else find_same_sheet(s["owner_id"], vals)
        if other and other != sheet_id:
            errors.append("Another saved result already has this course, level, semester, session"
                          " and mode — open that one instead (a course is never saved twice).")
        if not errors:
            db().execute(
                "UPDATE sheets SET session=?, semester=?, level=?, programme=?, course_code=?,"
                " course_title=?, units=?, institution=?, department=?, updated_at=? WHERE id=?",
                (vals["session"], vals["semester"], vals["level"], vals["programme"],
                 vals["course_code"], vals["course_title"], vals["units"], vals["institution"],
                 vals["department"], now(), sheet_id))
            log("edit details", sheet_id)
            db().commit()
            flash("Course information saved.", "ok")
            return redirect(url_for("sheet_view", sheet_id=sheet_id, tab="formula"))
        for e in errors:
            flash(e, "error")
    return render_template("sheet_form.html", v=vals, sheet=s, cur_courses=curriculum_courses(),
                           semesters=SEMESTERS, levels=LEVELS)


@app.route("/sheet/<int:sheet_id>")
@login_required
def sheet_view(sheet_id):
    s = get_sheet(sheet_id)
    rows = sheet_scores(sheet_id)
    u = current_user()
    editable = s["owner_id"] == u["id"] and s["status"] in ("DRAFT", "RETURNED")
    is_owner = s["owner_id"] == u["id"]
    tab = request.args.get("tab") or ("import" if editable and not rows else "results")
    if not editable:
        tab = "results" if tab == "import" else tab
    if not is_owner:
        tab = "results"              # settings are private: reviewers preview the results only
    approval_new = is_owner and s["status"] == "APPROVED" and not s["approval_seen"]
    if approval_new:
        db().execute("UPDATE sheets SET approval_seen=1 WHERE id=?", (sheet_id,))
        db().commit()
    thread = comments.thread_view(db(), sheet_id, u["id"]) if comments.can_read(u, s) else []
    if thread:
        comments.mark_read(db(), u["id"], sheet_id)
        db().commit()
    pending = None
    path = upload_path(sheet_id)
    if editable and os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                pending = json.load(f)
        except (OSError, ValueError):
            pending = None
    cfg = sheet_cfg(s)
    max_pbt = max([r["pbt_raw"] if r["mode"] == "formula" else r["pbt"] for r in rows
                   if (r["pbt_raw"] if r["mode"] == "formula" else r["pbt"]) is not None] or [0])
    missing_test = sum(1 for r in rows if r["mode"] == "formula" and r["pbt_raw"] is not None
                       and r["test_raw"] is None) if cfg["sep_test"] else 0
    rr = rerun_set((r["matric"] for r in rows), s["session"], s["level"])
    reruns = {r["matric"] for r in rows if str(r["matric"]).strip().upper() in rr}
    way = request.args.get("way")
    if way not in ("pbt", "all"):        # v3.6 typing table in Tab 1: PBT only, or type everything
        way = "all" if rows and all(r["mode"] == "direct" for r in rows) else "pbt"
    typed_all = any(r["mode"] == "direct" and (r["ca"] is not None or r["cbt"] is not None) for r in rows)
    live_tests = (getattr(sys.modules[__name__], "live_tests_for_sheet", lambda _s: [])(s)
                  if editable and tab == "import" else [])
    return render_template("sheet.html", s=s, rows=rows, stats=sheet_stats(rows, s), cfg=cfg,
                           sign=sign_info(s) if tab == "results" else {}, dots_l=X.DOTS_L, dots_h=X.DOTS_H,
                           way=way, typed_all=typed_all, live_tests=live_tests,
                           reruns=reruns,
                           incomplete=missing_parts(s, rows) if editable and rows else [],
                           need_sig=s["owner_id"] == current_user()["id"] and not has_signature(s["owner_id"]),
                           missing_test=missing_test,
                           editable=editable, tab=tab, pending=pending, max_pbt=max_pbt,
                           is_owner=is_owner, thread=thread, can_post=comments.can_post(u, s), approval_new=approval_new,
                           cur_warn=(getattr(sys.modules[__name__], "cur_sheet_check", lambda _s: None)(s)
                                     if editable else None),
                           round_up=setting("round_up") == "1", scale=GRADE_SCALE,
                           has_direct=any(r["mode"] == "direct" for r in rows),
                           show_att_col=bool(cfg["use_att"]) and cfg["att_mode"] == "column",
                           owner_sig=has_signature(s["owner_id"]),
                           hod_has_sig=bool(db().execute(
                               "SELECT id FROM users WHERE role='hod'").fetchone() and has_signature(db().execute(
                                   "SELECT id FROM users WHERE role='hod' ORDER BY id LIMIT 1").fetchone()[0])))


# ---- Tab 1: Import data ----------------------------------------------------
@app.route("/sheet/<int:sheet_id>/type", methods=["POST"])
@login_required
def sheet_type(sheet_id):
    """v3.6: the typing table in Tab 1. way=pbt: the lecturer types the PBT (and the TEST when it is separate, and
    the attendance when it is per student) and the formula works out CA / TEST / CBT, like an imported file.
    way=all: he types CA / TEST / CBT / PBT himself and the TOTAL works itself out."""
    s = get_sheet(sheet_id, for_edit=True)
    if s is None:
        return redirect(url_for("sheet_view", sheet_id=sheet_id))
    f = request.form
    way = "all" if f.get("way") == "all" else "pbt"
    try:
        n = int(f.get("n", "0"))
    except ValueError:
        n = 0
    old = {str(r["matric"]).strip().upper(): row_source(r) for r in sheet_scores(sheet_id)}
    rows, removed = [], 0
    for i in range(min(n, 3000)):
        m = " ".join((f.get(f"matric_{i}") or "").split()).upper()
        if not m:
            continue
        if f.get(f"del_{i}"):
            removed += 1
            continue
        o = old.get(m, {})
        name = " ".join((f.get(f"name_{i}") or "").split()) or o.get("name") or ""
        att = f.get(f"att_{i}") if f"att_{i}" in f else o.get("att")
        if way == "pbt":
            r = {"matric": m, "name": name, "mode": "formula", "pbt_raw": f.get(f"pbt_{i}"), "att": att,
                 "test_raw": f.get(f"test_{i}") if f"test_{i}" in f else o.get("test_raw")}
            if o.get("mode") == "formula":                # keep what was typed in Tab 3
                for k in ("ca_ov", "test_ov", "cbt_ov"):
                    r[k] = o.get(k)
        else:
            vals = {k: f.get(f"{k}_{i}") for k in ("ca", "test", "cbt", "pbt")}
            r = {"matric": m, "name": name, "mode": "direct", "att": att, **vals}
            if o.get("mode") == "direct" and all(to_num(vals[k]) == to_num(o.get(k)) for k in vals):
                r["total_given"] = o.get("total_given")   # unchanged imported row keeps its total
        rows.append(r)
    count, dupes = save_rows(s, rows)
    log("type scores", sheet_id, f"{way}: {count} students")
    db().commit()
    typed = sum(1 for r in rows if to_num(r.get("pbt_raw") if way == "pbt" else r.get("pbt")) is not None)
    flash(f"Saved {count} students — {typed} with a PBT score"
          + (f", {count - typed} still empty (absent until you type it)" if count - typed else "") + "."
          + (f" {removed} removed." if removed else "")
          + (f" {dupes} duplicate matric number(s) skipped." if dupes else ""), "warn" if dupes else "ok")
    nxt = f.get("next")
    if nxt == "formula":
        return redirect(url_for("sheet_view", sheet_id=sheet_id, tab="formula"))
    return redirect(url_for("sheet_view", sheet_id=sheet_id, tab="import", way=way) + "#type")


@app.route("/sheet/<int:sheet_id>/upload", methods=["POST"])
@login_required
def sheet_upload(sheet_id):
    """Step 1: read the file and show the column-mapping boxes."""
    s = get_sheet(sheet_id, for_edit=True)
    if s is None:
        return redirect(url_for("sheet_view", sheet_id=sheet_id))
    file = request.files.get("file")
    if not file or not file.filename:
        flash("Choose an Excel, CSV or Word file first.", "error")
        return redirect(url_for("sheet_view", sheet_id=sheet_id, tab="import"))
    stage_upload(sheet_id, file)
    return redirect(url_for("sheet_view", sheet_id=sheet_id, tab="import") + "#mapping")


def stage_upload(sheet_id, file):
    """Read a student file and keep it until the column mapping is confirmed."""
    try:
        table = read_table(file)
        _, headers, start = find_header(table)
    except Exception as exc:                          # noqa: BLE001 - shown to the user
        flash(f"Could not read {file.filename}: {exc}", "error")
        return False
    guess = guess_mapping(headers)
    body = data_rows(table, start, guess.get("matric", 0))
    guess = guess_mapping(headers, body)
    for key in ("test", "att"):            # don't pre-select optional columns that are empty
        j = guess.get(key)
        if j is not None and not any(j < len(r) and to_num(r[j]) is not None for r in body):
            guess.pop(key)
    with open(upload_path(sheet_id), "w", encoding="utf-8") as f:
        json.dump({"filename": file.filename, "headers": headers, "rows": body,
                   "guess": guess}, f)
    flash(f"{file.filename}: {len(body)} student rows found. Check the column mapping, then load.", "ok")
    return True


@app.route("/sheet/<int:sheet_id>/load", methods=["POST"])
@login_required
def sheet_load(sheet_id):
    """Apply the column mapping and load students (formula mode: PBT raw scores)."""
    s = get_sheet(sheet_id, for_edit=True)
    if s is None:
        return redirect(url_for("sheet_view", sheet_id=sheet_id))
    path = upload_path(sheet_id)
    if not os.path.exists(path):
        flash("Upload a file first.", "error")
        return redirect(url_for("sheet_view", sheet_id=sheet_id, tab="import"))
    with open(path, encoding="utf-8") as f:
        up = json.load(f)
    f = request.form

    def col(name):
        v = f.get(name, "")
        return int(v) if v.lstrip("-").isdigit() and int(v) >= 0 else None

    if (s["course_type"] or "") == "PROJECT":        # v3.9: assessor columns, or one total column
        n = int(s["proj_n"] or 2)
        c_mat, c_name = col("c_matric"), col("c_name")
        cols = [col(f"c_a{i}") for i in range(1, 4)][:max(n, 1)] if n > 1 else [col("c_total")]
        if c_mat is None or all(c is None for c in cols):
            flash("Choose the Matric No. column and at least one score column.", "error")
            return redirect(url_for("sheet_view", sheet_id=sheet_id, tab="import") + "#mapping")

        def cl(row, j):
            return row[j] if j is not None and j < len(row) else None
        loaded = []
        for row in up["rows"]:
            m = str(cl(row, c_mat) or "").strip()
            if not m or not any(ch.isdigit() for ch in m):
                continue
            r = {"matric": m, "name": cl(row, c_name) or "", "mode": "direct"}
            if n > 1:
                for k, c in zip(("ca", "test", "cbt"), cols):
                    r[k] = cl(row, c)
            else:
                r["total_given"] = cl(row, cols[0])
            loaded.append(r)
        if f.get("mode") == "merge":
            existing = {r["matric"]: row_source(r) for r in sheet_scores(sheet_id)}
            for r in loaded:
                cur = existing.get(r["matric"].strip().upper())
                if cur:
                    for k in ("ca", "test", "cbt", "total_given"):
                        if to_num(r.get(k)) is not None:
                            cur[k] = r[k]
                    cur["name"] = r["name"] or cur["name"]
                else:
                    existing[r["matric"].strip().upper()] = r
            loaded = list(existing.values())
        count, dupes = save_rows(s, loaded)
        os.remove(path)
        log("load project scores", sheet_id, f"{up['filename']}: {count}")
        db().commit()
        flash(f"Loaded {count} students from {up['filename']}." + (f" {dupes} duplicate(s) skipped." if dupes else ""),
              "warn" if dupes else "ok")
        return redirect(url_for("sheet_view", sheet_id=sheet_id, tab="results"))
    c_mat, c_name, c_pbt = col("c_matric"), col("c_name"), col("c_pbt")
    sep_test = 1 if f.get("sep_test") else 0
    c_test = col("c_test") if sep_test else None
    c_att = col("c_att")
    if c_mat is None or c_pbt is None:
        flash("Choose the Matric No. column and the PBT score column (both required).", "error")
        return redirect(url_for("sheet_view", sheet_id=sheet_id, tab="import") + "#mapping")
    if sep_test and c_test is None:
        flash("You ticked 'separate TEST score column' — choose which column holds TEST.", "error")
        return redirect(url_for("sheet_view", sheet_id=sheet_id, tab="import") + "#mapping")

    def cell(row, j):
        return row[j] if j is not None and j < len(row) else None

    loaded = []
    for row in up["rows"]:
        m = str(cell(row, c_mat) or "").strip()
        if not m or not any(ch.isdigit() for ch in m):
            continue
        loaded.append({"matric": m, "name": cell(row, c_name) or "", "mode": "formula",
                       "pbt_raw": cell(row, c_pbt), "test_raw": cell(row, c_test),
                       "att": cell(row, c_att)})
    upd = {"sep_test": sep_test}
    if c_att is not None:
        upd.update(use_att=1, att_mode="column")
    db().execute("UPDATE sheets SET " + ", ".join(f"{k}=?" for k in upd) + " WHERE id=?",
                 (*upd.values(), sheet_id))
    s = get_sheet(sheet_id)
    if f.get("mode") == "merge":
        existing = {r["matric"]: row_source(r) for r in sheet_scores(sheet_id)}
        for r in loaded:
            key = r["matric"].strip().upper()
            cur = existing.get(key)
            if cur and cur["mode"] == "formula":
                for k in ("pbt_raw", "test_raw", "att"):
                    if to_num(r[k]) is not None:
                        cur[k] = r[k]
                if r["name"]:
                    cur["name"] = r["name"]
            else:
                existing[key] = r
        loaded = list(existing.values())
    count, dupes = save_rows(s, loaded)
    os.remove(path)
    log("load students", sheet_id, f"{up['filename']}: {count}")
    db().commit()
    flash(f"Loaded {count} students from {up['filename']}."
          + (f" {dupes} duplicate matric number(s) skipped." if dupes else "")
          + " Step 2: check the formula and percentages.", "warn" if dupes else "ok")
    return redirect(url_for("sheet_view", sheet_id=sheet_id, tab="formula"))


def load_pending(s):
    """3.0 Nov: Compute pressed while an uploaded file still waits in the column mapping: load it with the
    columns the app found. -> description, 'need_mapping', or None (nothing waiting)."""
    path = upload_path(s["id"])
    if not os.path.exists(path) or (s["course_type"] or "") == "PROJECT":
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            up = json.load(fh)
    except (OSError, ValueError):
        return None
    g = up.get("guess") or {}
    c_mat, c_pbt = g.get("matric"), g.get("pbt")
    if c_mat is None or c_pbt is None:
        return "need_mapping"
    c_name, c_att = g.get("name"), g.get("att")

    def cell(row, j):
        return row[j] if j is not None and j < len(row) else None
    loaded = []
    for row in up.get("rows") or []:
        m = str(cell(row, c_mat) or "").strip()
        if m and any(ch.isdigit() for ch in m):
            loaded.append({"matric": m, "name": cell(row, c_name) or "", "mode": "formula",
                           "pbt_raw": cell(row, c_pbt), "test_raw": None, "att": cell(row, c_att)})
    if not loaded:
        return "need_mapping"
    if c_att is not None:
        db().execute("UPDATE sheets SET use_att=1, att_mode='column' WHERE id=?", (s["id"],))
    count, _d = save_rows(get_sheet(s["id"]), loaded)
    os.remove(path)
    log("load students", s["id"], f"{up.get('filename')}: {count} (on Compute)")
    return f"{count} students from {up.get('filename')}"


@app.route("/sheet/<int:sheet_id>/cancel-upload", methods=["POST"])
@login_required
def sheet_cancel_upload(sheet_id):
    if get_sheet(sheet_id, for_edit=True) is not None:
        path = upload_path(sheet_id)
        if os.path.exists(path):
            os.remove(path)
    return redirect(url_for("sheet_view", sheet_id=sheet_id, tab="import"))


@app.route("/sheet/<int:sheet_id>/clear", methods=["POST"])
@login_required
def sheet_clear(sheet_id):
    s = get_sheet(sheet_id, for_edit=True)
    if s is not None:
        db().execute("DELETE FROM scores WHERE sheet_id=?", (sheet_id,))
        path = upload_path(sheet_id)
        if os.path.exists(path):
            os.remove(path)
        log("clear data", sheet_id)
        db().commit()
        flash("All students on this sheet were cleared.", "ok")
    return redirect(url_for("sheet_view", sheet_id=sheet_id, tab="import"))


@app.route("/sheet/<int:sheet_id>/import-sheet", methods=["POST"])
@login_required
def sheet_import_scoresheet(sheet_id):
    """Students who already have CA/TEST/CBT/PBT/Total on another score sheet."""
    s = get_sheet(sheet_id, for_edit=True)
    if s is None:
        return redirect(url_for("sheet_view", sheet_id=sheet_id))
    file = request.files.get("file")
    if not file or not file.filename:
        flash("Choose a PDF, Word or Excel score sheet.", "error")
        return redirect(url_for("sheet_view", sheet_id=sheet_id, tab="import"))
    try:
        added, updated, found = import_finished(s, file)
    except Exception as exc:                          # noqa: BLE001
        flash(f"Could not read {file.filename}: {exc}", "error")
        return redirect(url_for("sheet_view", sheet_id=sheet_id, tab="import"))
    flash(f"Score sheet {file.filename}: {added} added, {updated} updated. Columns found: {found}.", "ok")
    return redirect(url_for("sheet_view", sheet_id=sheet_id, tab="import"))


def import_finished(s, file):
    """v4.4: a FINISHED result (PDF, Word or Excel with CA / TEST / CBT / PBT / Total) becomes a result sheet
    exactly like one made in the app — the TOTAL is worked out from CA + TEST + CBT + PBT (a Total column is
    used only where the scores are not given). The original file is kept with the result."""
    sheet_id = s["id"]
    data = file.read()
    file.stream.seek(0)
    table = read_table(file)
    _, headers, start = find_header(table)
    m = guess_mapping(headers)
    if "matric" not in m:
        raise ValueError("No Matric No. column found.")
    body = data_rows(table, start, m["matric"])

    def cell(row, key):
        j = m.get(key)
        return row[j] if j is not None and j < len(row) else None

    existing = {r["matric"]: row_source(r) for r in sheet_scores(sheet_id)}
    order = list(existing.keys())
    added = updated = 0
    for row in body:
        key = str(cell(row, "matric")).strip().upper()
        if not key or not any(ch.isdigit() for ch in key):
            continue
        parts = {k: cell(row, k) for k in ("ca", "test", "cbt", "pbt")}
        has_parts = any(to_num(v) is not None for v in parts.values())
        rec = {"matric": key, "name": cell(row, "name") or (existing.get(key) or {}).get("name", ""),
               "mode": "direct", **parts, "total_given": None if has_parts else cell(row, "total"),
               "att": (existing.get(key) or {}).get("att")}
        if key in existing:
            updated += 1
        else:
            added += 1
            order.append(key)
        existing[key] = rec
    keep_original(sheet_id, file.filename, data)       # 3.0 Nov: first, so the result is kept exactly as uploaded
    s = db().execute("SELECT * FROM sheets WHERE id=?", (sheet_id,)).fetchone()
    save_rows(s, [existing[k] for k in order])
    found = ", ".join(k.upper() for k in ("ca", "test", "cbt", "pbt", "total") if k in m) or "none"
    log("import score sheet", sheet_id, f"{file.filename}: +{added} ~{updated}")
    db().commit()
    return added, updated, found


ORIG_FMT = {"pdf": "PDF", "docx": "Word", "doc": "Word", "xlsx": "Excel", "xlsm": "Excel", "xls": "Excel", "csv": "CSV"}


def keep_original(sheet_id, filename, data):
    """Keep the lecturer's own file (for future reference) and file the result in 'Results uploaded by lecturer'."""
    ext = (filename or "").rsplit(".", 1)[-1].lower()
    folder = os.path.join(DATA_DIR, "originals", str(sheet_id))
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9._ -]+", "_", os.path.basename(filename or "result"))[-120:]
    path = os.path.join(folder, safe)
    with open(path, "wb") as fh:
        fh.write(data)
    db().execute("UPDATE sheets SET orig_name=?, orig_path=?, orig_fmt=?, orig_at=? WHERE id=?",
                 (safe, path, ORIG_FMT.get(ext, ext.upper()), now(), sheet_id))
    owner = db().execute("SELECT owner_id FROM sheets WHERE id=?", (sheet_id,)).fetchone()[0]
    name = "Results uploaded by lecturer"
    r = db().execute("SELECT id FROM folders WHERE owner_id=? AND name=?", (owner, name)).fetchone()
    fid = r[0] if r else db().execute("INSERT INTO folders(owner_id, name, created_at) VALUES(?,?,?)",
                                      (owner, name, now())).lastrowid
    db().execute("INSERT OR IGNORE INTO sheet_folders VALUES(?,?)", (fid, sheet_id))


@app.route("/sheet/<int:sheet_id>/original")
@login_required
def sheet_original(sheet_id):
    """The lecturer's own uploaded file, in the format it came in (owner, HOD, Examiner, Admin)."""
    s = db().execute("SELECT * FROM sheets WHERE id=?", (sheet_id,)).fetchone()
    u = current_user()
    if not s or not s["orig_path"] or not os.path.exists(s["orig_path"]) or \
            not sees_sheet(u, s):
        abort(404)
    return send_file(s["orig_path"], as_attachment=True, download_name=s["orig_name"])


@app.route("/sheet/<int:sheet_id>/copy", methods=["POST"])
@roles_required("admin")
def sheet_copy(sheet_id):
    """v5.2: the Admin copies any lecturer's result (draft or not) into his own results, as a draft."""
    s = get_sheet(sheet_id)
    u = current_user()
    nid = copy_sheet(s, u["id"])
    log("copy sheet", nid, f"copy of #{sheet_id} {s['course_code']} by {s['owner_name']}")
    db().commit()
    flash(f"{s['course_code']} copied into your own results (as a draft) — {s['owner_name']}'s result is unchanged.", "ok")
    return redirect(url_for("sheet_view", sheet_id=nid))


def copy_sheet(s, owner_id):
    """A new DRAFT sheet with the same settings and scores (and the uploaded file)."""
    sheet_id = s["id"]
    cols = [r[1] for r in db().execute("PRAGMA table_info(sheets)") if r[1] != "id"]
    rec = {k: s[k] for k in s.keys()}
    rec.update(owner_id=owner_id, status="DRAFT", submitted_at=None, reviewed_by=None, reviewed_at=None, note="",
               created_at=now(), updated_at=now())
    if "approval_seen" in rec:
        rec["approval_seen"] = 1
    nid = db().execute(f"INSERT INTO sheets({', '.join(cols)}) VALUES({', '.join('?' * len(cols))})",
                       [rec.get(c) for c in cols]).lastrowid
    scols = [r[1] for r in db().execute("PRAGMA table_info(scores)") if r[1] not in ("id", "sheet_id")]
    db().execute(f"INSERT INTO scores(sheet_id, {', '.join(scols)}) SELECT ?, {', '.join(scols)} FROM scores"
                 " WHERE sheet_id=?", (nid, sheet_id))
    if os.path.exists(upload_path(sheet_id)):
        shutil.copyfile(upload_path(sheet_id), upload_path(nid))
    return nid


@app.route("/sheet/<int:sheet_id>/correct", methods=["POST"])
@login_required
def sheet_correct(sheet_id):
    """v3.2: the lecturer corrects a result he already sent — a draft copy; sending it replaces the old one."""
    s = get_sheet(sheet_id)
    u = current_user()
    if s["owner_id"] != u["id"] or s["status"] not in ("APPROVED", "SUBMITTED"):
        abort(403)
    nid = copy_sheet(s, u["id"])
    log("correct sheet", nid, f"correction of #{sheet_id} {s['course_code']}")
    db().commit()
    flash(f"A copy of {s['course_code']} is open for correction. The result already sent stays as it is until you send "
          "this one — then it replaces it automatically.", "ok")
    return redirect(url_for("sheet_view", sheet_id=nid, tab="results"))


def fill_from_register(s, carry=True, row_mode="direct"):
    """v4.4: 'Type the scores' — list the class from the Student Register (and, if wanted, the carry-over
    students who still owe this course), so the lecturer only types CA / TEST / CBT / PBT."""
    from allocation import class_to_level  # noqa: F401  (keeps the import order of the modules)
    n = LEVELS.index(s["level"]) % 2 + 1 if s["level"] in LEVELS else 1
    prog = (s["level"] or "ND").split()[0]
    try:
        y = int(str(s["session"])[:4]) - (n - 1)
        entry = f"{y}/{y + 1}"
    except ValueError:
        entry = ""
    mode = (s["programme"] or "").lower()
    rows = db().execute("SELECT matric, name, mode FROM register WHERE entry_session=? AND programme=?"
                        " ORDER BY matric", (entry, prog)).fetchall()
    out = {}
    for r in rows:
        if mode and r["mode"] and r["mode"].lower() != mode:
            continue
        out[r["matric"].upper()] = {"matric": r["matric"].upper(), "name": r["name"], "mode": row_mode}
    n_reg = len(out)
    n_carry = 0
    if carry:
        code = re.sub(r"\s+", "", s["course_code"] or "").upper()
        last = {}
        for r in db().execute("SELECT sc.matric, sc.name, sc.grade, sc.total, s.session, s.semester FROM scores sc"
                              " JOIN sheets s ON s.id=sc.sheet_id WHERE s.status='APPROVED' AND s.id<>?"
                              " AND REPLACE(UPPER(s.course_code),' ','')=? ORDER BY s.session, s.semester DESC",
                              (s["id"], code)):
            last[r["matric"].upper()] = r
        for mt, r in last.items():
            if (r["grade"] == "F" or r["total"] is None) and mt not in out:
                out[mt] = {"matric": mt, "name": r["name"], "mode": row_mode}
                n_carry += 1
    existing = {r["matric"]: row_source(r) for r in sheet_scores(s["id"])}
    for k, v in out.items():
        existing.setdefault(k, v)
    save_rows(s, list(existing.values()))
    db().commit()
    return n_reg, n_carry


@app.route("/sheet/<int:sheet_id>/template.<ext>")
@login_required
def sheet_template(sheet_id, ext):
    """Blank score sheet in the official layout. Fill the PBT column (and TEST if used),
    then import it in Step 1."""
    if ext not in ("xlsx", "docx"):
        abort(404)
    s = get_sheet(sheet_id)
    rows = sheet_scores(sheet_id)
    if not rows:
        rows = [{"matric": "", "name": ""} for _ in range(30)]
    L = X.layout(s, rows, sheet_cfg(s), *sheet_inst(s), blank=True)
    buf = (X.to_xlsx if ext == "xlsx" else X.to_docx)(L, logo_file(), {})
    return send_file(buf, as_attachment=True,
                     download_name=f"{s['course_code'].replace(' ', '')}_template.{ext}",
                     mimetype=MIME[ext])


# ---- Tab 2: Formula & percentages ------------------------------------------
@app.route("/sheet/<int:sheet_id>/project", methods=["POST"])
@login_required
def sheet_project(sheet_id):
    """v3.9: switch the course type, and set the project assessors (1 = single total, 2 or 3 assessors)."""
    s = get_sheet(sheet_id, for_edit=True)
    if s is None:
        return redirect(url_for("sheet_view", sheet_id=sheet_id))
    f = request.form
    new_type = "PROJECT" if f.get("course_type") == "PROJECT" else "STANDARD"
    upd = {"course_type": new_type}
    if new_type == "PROJECT":
        n = f.get("proj_n") if f.get("proj_n") in ("1", "2", "3") else str(s["proj_n"] or 2)
        upd.update(proj_n=int(n), proj_combine="WEIGHTED" if f.get("proj_combine") == "WEIGHTED" else "AVERAGE")
        for i, dflt in ((1, "Supervisor"), (2, "Panel"), (3, "Examiner")):
            upd[f"proj_lbl{i}"] = " ".join((f.get(f"proj_lbl{i}") or s[f"proj_lbl{i}"] or dflt).split())[:24]
            w = to_num(f.get(f"proj_w{i}"))
            upd[f"proj_w{i}"] = max(0.0, min(100.0, w)) if w is not None else (s[f"proj_w{i}"] or 0)
    old = [dict(r) for r in sheet_scores(sheet_id)]
    db().execute("UPDATE sheets SET " + ", ".join(f"{k}=?" for k in upd) + ", updated_at=? WHERE id=?",
                 (*upd.values(), now(), sheet_id))
    s2 = get_sheet(sheet_id)
    if new_type != (s["course_type"] or "STANDARD"):
        rows = []
        for r in old:                    # keep the students; carry each Total across as a starting point
            if new_type == "PROJECT":
                rows.append({"matric": r["matric"], "name": r["name"], "mode": "direct",
                             "total_given": r["total"] if r["total"] is not None else None})
            else:
                rows.append({"matric": r["matric"], "name": r["name"], "mode": "direct",
                             "total_given": r["total"]})
        save_rows(s2, rows)
        flash(("Course type is now PROJECT — enter the assessors' scores (or one total) in the Results Table."
               if new_type == "PROJECT" else "Course type is back to STANDARD (CA / TEST / CBT / PBT)."), "ok")
    else:
        recompute_sheet(s2)
        flash("Project settings saved — totals recomputed.", "ok")
    log("course type", sheet_id, json.dumps(upd))
    db().commit()
    return redirect(url_for("sheet_view", sheet_id=sheet_id, tab="formula" if new_type == "STANDARD" else "results"))


@app.route("/sheet/<int:sheet_id>/formula", methods=["POST"])
@login_required
def sheet_formula(sheet_id):
    s = get_sheet(sheet_id, for_edit=True)
    if s is None:
        return redirect(url_for("sheet_view", sheet_id=sheet_id))
    f = request.form

    def num(name, default, lo=0.0, hi=10000.0):
        v = to_num(f.get(name))
        return default if v is None else max(lo, min(hi, v))

    cfg = {
        "pbt_denom": num("pbt_denom", 100.0, 1.0),
        "ca_pct": num("ca_pct", 10.0, 0, 100), "test_pct": num("test_pct", 10.0, 0, 100),
        "cbt_pct": num("cbt_pct", 10.0, 0, 100),
        "use_prac": 1 if f.get("use_prac") else 0, "prac_pct": num("prac_pct", 0.0, 0, 100),
        "sep_test": 1 if f.get("sep_test") else 0,
        "total_cap": num("total_cap", 85.0, 1, 100),
        "use_att": 1 if f.get("use_att") else 0,
        "att_mode": "column" if f.get("att_mode") == "column" else "all",
        "att_fixed": num("att_fixed", 75.0, 0, 100),
        "gate_on": 1 if f.get("gate_on") else 0,
        "att_threshold": num("att_threshold", 70.0, 0, 100),
        "ca_max": num("ca_max", 0.0, 0, 100), "test_max": num("test_max", 0.0, 0, 100),
        "cbt_max": num("cbt_max", 0.0, 0, 100), "prac_max": num("prac_max", 0.0, 0, 100),
    }
    db().execute("UPDATE sheets SET " + ", ".join(f"{k}=?" for k in cfg) + ", updated_at=? WHERE id=?",
                 (*cfg.values(), now(), sheet_id))
    auto = None
    if not (request.headers.get("X-Autosave") or request.args.get("autosave")) and not sheet_scores(sheet_id):
        auto = load_pending(get_sheet(sheet_id))           # 3.0 Nov: the uploaded file was not loaded yet
        if auto == "need_mapping":
            db().commit()
            flash("Your file is not loaded yet: the app could not tell which column is the PBT. Choose the"
                  " Matric No. and PBT columns below, then press Load students.", "warn")
            return redirect(url_for("sheet_view", sheet_id=sheet_id, tab="import") + "#mapping")
    recompute_sheet(get_sheet(sheet_id))
    persist.remember_cfg(db(), s["owner_id"], cfg)       # next new sheet starts with these
    log("formula", sheet_id, json.dumps(cfg))
    db().commit()
    if request.headers.get("X-Autosave") or request.args.get("autosave"):
        return {"ok": True, "saved": now()}
    n = len(sheet_scores(sheet_id))
    flash((f"Your file was loaded ({auto}). " if isinstance(auto, str) and auto != "need_mapping" else "")
          + (f"Computed results for {n} students. Round-up rule applied." if n else
             "Formula saved, but this sheet has no students yet. In Step 1, upload your file (or type the"
             " students) and press Load students, then Compute again."), "ok" if n else "warn")
    return redirect(url_for("sheet_view", sheet_id=sheet_id, tab="results" if n else "import"))


# ---- Tab 3: Results table --------------------------------------------------
@app.route("/sheet/<int:sheet_id>/adjust", methods=["POST"])
@login_required
def sheet_adjust(sheet_id):
    """Add (or remove) marks for ALL students; column limits still apply."""
    s = get_sheet(sheet_id, for_edit=True)
    if s is None:
        return redirect(url_for("sheet_view", sheet_id=sheet_id, tab="results"))
    f = request.form
    if f.get("action") == "reset":
        adj = {"adj_ca": 0, "adj_test": 0, "adj_cbt": 0, "adj_prac": 0, "adj_total": 0}
    else:
        adj = {k: max(-100.0, min(100.0, to_num(f.get(k)) or 0.0))
               for k in ("adj_ca", "adj_test", "adj_cbt", "adj_prac", "adj_total")}
    db().execute("UPDATE sheets SET " + ", ".join(f"{k}=?" for k in adj) + " WHERE id=?",
                 (*adj.values(), sheet_id))
    recompute_sheet(get_sheet(sheet_id))
    log("adjust all", sheet_id, json.dumps(adj))
    db().commit()
    if any(adj.values()):
        parts = ", ".join(f"{'+' if v > 0 else ''}{v:g} {k[4:].upper()}" for k, v in adj.items() if v)
        flash(f"Adjustment applied to all students: {parts}. Column limits still apply.", "ok")
    else:
        flash("Adjustment reset to 0 for all students.", "ok")
    return redirect(url_for("sheet_view", sheet_id=sheet_id, tab="results"))



@app.route("/sheet/<int:sheet_id>/save", methods=["POST"])
@login_required
def sheet_save(sheet_id):
    s = get_sheet(sheet_id, for_edit=True)
    if s is None:
        return redirect(url_for("sheet_view", sheet_id=sheet_id))
    f = request.form
    try:
        n = int(f.get("n", "0"))
    except ValueError:
        n = 0
    rows = []
    for i in range(min(n, 3000)):
        if not f.get(f"matric_{i}"):
            continue
        r = {k: f.get(f"{k}_{i}") for k in ("matric", "name", "mode", "pbt_raw", "test_raw", "att",
                                             "ca", "test", "cbt", "pbt", "total_given")}
        if r.get("mode") != "direct":        # typed CA/TEST/CBT replace the formula for this student
            for k in ("ca", "test", "cbt"):
                r[k + "_ov"] = r.pop(k)
        elif any(to_num(r.get(k)) is not None for k in ("ca", "test", "cbt", "pbt")):
            r["total_given"] = None          # v4.4: the TOTAL comes from CA + TEST + CBT + PBT
        rows.append(r)
    count, dupes = save_rows(s, rows)
    log("save scores", sheet_id, f"{count} students")
    db().commit()
    if request.headers.get("X-Autosave") or request.args.get("autosave"):
        return {"ok": True, "saved": now(), "count": count}
    flash(f"Saved and recomputed {count} students."
          + (f" {dupes} duplicate matric number(s) skipped." if dupes else ""),
          "warn" if dupes else "ok")
    return redirect(url_for("sheet_view", sheet_id=sheet_id, tab="results"))


@app.route("/sheet/<int:sheet_id>/submit", methods=["POST"])
@login_required
def sheet_submit(sheet_id):
    s = get_sheet(sheet_id, for_edit=True)
    if s is None:
        return redirect(url_for("sheet_view", sheet_id=sheet_id))
    if not sheet_scores(sheet_id):
        flash("Load students and compute results before submitting.", "error")
    elif not has_signature(current_user()["id"]):
        flash("Upload your signature under My Account before submitting.", "error")
    elif missing_parts(s, sheet_scores(sheet_id)):
        miss = missing_parts(s, sheet_scores(sheet_id))
        flash(f"Not sent: the HOD must get everything — CA, TEST, CBT, PBT and Total for every student. "
              f"{len(miss)} student(s) still have empty boxes: "
              + "; ".join(f"{m} ({', '.join(c)})" for m, c in miss[:12]) + (" …" if len(miss) > 12 else "")
              + ". Fill them in Tab 1 (Type everything) or import the full score sheet, then send again."
              " A student who did not write the exam can stay empty (ABS).", "error")
    else:
        replaced = send_sheet(s)
        log("send to HOD", sheet_id, f"replaced {len(replaced)} earlier result(s)" if replaced else "")
        notify_event("sent", sheet=get_sheet(sheet_id))
        db().commit()
        rel = get_sheet(sheet_id)["released_at"]
        if PERSONAL:                                     # 2.0 Personal: no HOD, no students
            flash("✔ Final." + (" It replaced the result you made final before for this course." if replaced else "")
                  + " It is now in the Broadsheet, Reports and Success Failure Rate.", "ok")
        else:
            flash("Sent to the HOD. It is final."
                + (" It replaced the result you sent before for this course" + (" — the students see the correction."
                   if rel else ".") if replaced else "")
                + ("" if rel else " The students will see it when the HOD or Admin releases it."), "ok")
        from grading import is_matric
        forms = [r["matric"] for r in sheet_scores(sheet_id) if not is_matric(r["matric"])]
        if forms:                                        # v4.6: new students with only a Form No.
            flash(f"Note: {len(forms)} student(s) still have a Form No. instead of a Matric No. "
                  f"({', '.join(forms[:6])}{' …' if len(forms) > 6 else ''}). When the HOD changes them to matric numbers"
                  " (Student Register → 🔗 Change Form No. → Matric No.), this result follows by itself.", "warn")
    return redirect(url_for("sheet_view", sheet_id=sheet_id, tab="results"))


def notify_event(kind, **kw):
    """v3.7: tell the 🔔 notifications module (notify.py) that something happened."""
    f = getattr(sys.modules[__name__], "_notify_event", None)
    if f:
        f(kind, **kw)


def missing_parts(s, rows):
    """v4.6: a result goes to the HOD only complete — every student who wrote the exam has CA, TEST, CBT, PBT
    and a Total. A column set to 0 % is not needed; a student with nothing at all is ABS.
    -> [(matric, [empty columns])]"""
    cfg = sheet_cfg(s)
    if (cfg.get("course_type") or "") == "PROJECT":
        need = []
    else:
        need = [(lb, k) for lb, k, pct in (("CA", "ca", "ca_pct"), ("TEST", "test", "test_pct"),
                                          ("CBT", "cbt", "cbt_pct")) if float(cfg.get(pct) or 0) > 0]
        need.append(("PBT", "pbt"))                      # (PRACT is worked out from PBT; a typed row has none)
    out = []
    for r in rows:
        keys = r.keys()
        vals = {k: (r[k] if k in keys else None) for _, k in need}
        if r["total"] is None and all(v is None for v in vals.values()):
            continue                                     # ABS
        if "no_att" in keys and r["no_att"]:
            continue
        gap = [lb for lb, k in need if vals[k] is None]
        if r["total"] is None:
            gap.append("Total")
        if gap:
            out.append((r["matric"], gap))
    return out


def send_sheet(s):
    """v3.2: a sent result is final (no approval step). An earlier result of the same course, level, programme,
    semester and session is REPLACED; the students' copies follow the new one. Returns the replaced ids."""
    t = now()
    try:                                            # v3.7: keep the signature with the result as it is sent
        src = os.path.join(SIG_DIR, f"{s['owner_id']}.png")
        if os.path.exists(src):
            os.makedirs(os.path.join(SIG_DIR, "sent"), exist_ok=True)
            shutil.copyfile(src, os.path.join(SIG_DIR, "sent", f"{s['id']}.png"))
    except OSError:
        pass
    db().execute("UPDATE sheets SET status='APPROVED', submitted_at=?, reviewed_at=?, reviewed_by=NULL, note='',"
                 " approval_seen=1, updated_at=? WHERE id=?", (t, t, t, s["id"]))
    olds = [r["id"] for r in db().execute(
        "SELECT id FROM sheets WHERE id<>? AND status IN ('APPROVED','SUBMITTED') AND session=? AND semester=?"
        " AND level=? AND COALESCE(programme,'')=COALESCE(?,'') AND REPLACE(UPPER(course_code),' ','')=?",
        (s["id"], s["session"], s["semester"], s["level"], s["programme"],
         (s["course_code"] or "").upper().replace(" ", "")))]
    if olds and db().execute("SELECT 1 FROM sheets WHERE id IN (%s) AND released_at IS NOT NULL"
                             % ",".join("?" * len(olds)), olds).fetchone():
        db().execute("UPDATE sheets SET released_at=?, released_by='(correction of a released result)' WHERE id=?",
                     (t, s["id"]))                       # v4.6: a correction of a released result stays released
    new_m = {str(r["matric"]).strip().upper() for r in sheet_scores(s["id"])}
    for o in olds:
        gone = {str(r["matric"]).strip().upper() for r in sheet_scores(o)} - new_m
        db().execute("UPDATE sheets SET status='REPLACED', note=?, updated_at=? WHERE id=?",
                     (f"Replaced by the result sent on {t[:16]}", t, o))
        for m in gone:                                   # a student taken off the corrected list
            try:
                db().execute("DELETE FROM student_results_saved WHERE matric=? AND session=? AND semester=?"
                             " AND REPLACE(UPPER(code),' ','')=? AND batch IS NULL",
                             (m, s["session"], s["semester"], (s["course_code"] or "").upper().replace(" ", "")))
            except sqlite3.OperationalError:
                pass
    keep = getattr(sys.modules[__name__], "keep_student_results", None)
    if keep:
        keep(s["session"], s["semester"])
    return olds


@app.route("/sheet/<int:sheet_id>/pullback", methods=["POST"])
@login_required
def sheet_pullback(sheet_id):
    """The lecturer takes back a submitted result (not yet approved) to edit and resend it."""
    s = get_sheet(sheet_id)
    u = current_user()
    if s["owner_id"] != u["id"]:
        abort(403)
    if s["status"] != "SUBMITTED":
        flash("Only a result that is awaiting review can be pulled back.", "error")
    else:
        db().execute("UPDATE sheets SET status='RETURNED', reviewed_by=NULL, reviewed_at=NULL, note=?,"
                     " updated_at=? WHERE id=?", ("Pulled back by the lecturer to edit.", now(), sheet_id))
        comments.add(db(), sheet_id, u["id"], "Pulled back to edit — will resend.", "pullback")
        log("pull back", sheet_id)
        db().commit()
        flash("Pulled back. Make your changes, then press Re-submit for review.", "ok")
    return redirect(url_for("sheet_view", sheet_id=sheet_id, tab="results"))


@app.route("/approvals/seen", methods=["POST"])
@login_required
def approvals_seen():
    db().execute("UPDATE sheets SET approval_seen=1 WHERE owner_id=? AND status='APPROVED'", (current_user()["id"],))
    db().commit()
    return redirect(request.form.get("back") or url_for("dashboard"))


@app.route("/sheet/<int:sheet_id>/review", methods=["POST"])
@roles_required(*REVIEWERS)
def sheet_review(sheet_id):
    s = get_sheet(sheet_id)
    action = request.form.get("action")
    note = request.form.get("note", "").strip()
    if action in ("approve", "return"):                  # v3.2: no approval step any more
        flash("Results are final once the lecturer sends them — write a comment instead.", "warn")
        return redirect(url_for("sheet_view", sheet_id=sheet_id) + "#comments")
    if action == "approve":
        if s["status"] != "SUBMITTED":
            flash("Only submitted sheets can be approved.", "error")
        elif not has_signature(current_user()["id"]):
            flash("Upload your signature under My Account before approving.", "error")
        else:
            db().execute("UPDATE sheets SET status='APPROVED', reviewed_by=?, reviewed_at=?,"
                         " note=?, updated_at=?, approval_seen=0 WHERE id=?",
                         (current_user()["id"], now(), note, now(), sheet_id))
            log("approve", sheet_id, note)
            comments.add(db(), sheet_id, current_user()["id"], note or "Approved and signed.", "approve")
            db().commit()
            flash(f"{s['course_code']} approved. It now counts in broadsheets and student checks.", "ok")
    elif action == "return":
        if s["status"] not in ("SUBMITTED", "APPROVED"):
            flash("This sheet is not under review.", "error")
        elif not note:
            flash("Write a note telling the lecturer what to correct.", "error")
        else:
            db().execute("UPDATE sheets SET status='RETURNED', reviewed_by=?, reviewed_at=?,"
                         " note=?, updated_at=? WHERE id=?",
                         (current_user()["id"], now(), note, now(), sheet_id))
            log("return", sheet_id, note)
            comments.add(db(), sheet_id, current_user()["id"], note, "return")
            db().commit()
            flash(f"{s['course_code']} returned to {s['owner_name']} for correction.", "ok")
    return redirect(url_for("inbox") if action else url_for("sheet_view", sheet_id=sheet_id))


@app.route("/sheet/<int:sheet_id>/delete", methods=["POST"])
@login_required
def sheet_delete(sheet_id):
    s = get_sheet(sheet_id)
    u = current_user()
    if not (s["owner_id"] == u["id"] and s["status"] == "DRAFT"):     # own drafts only (v2.9)
        abort(403)
    db().execute("DELETE FROM sheets WHERE id=?", (sheet_id,))
    path = upload_path(sheet_id)
    if os.path.exists(path):
        os.remove(path)
    log("delete sheet", sheet_id, f"{s['course_code']} {s['level']} {s['session']}")
    db().commit()
    flash(f"{s['course_code']} sheet deleted.", "ok")
    return redirect(url_for("dashboard"))


def sheet_columns(s, cfg):
    """(label, key, header-mark) for score columns shown on prints and exports."""
    cols = [("CA", "ca", cfg["ca_pct"]),
            ("TEST", "test", None if cfg["sep_test"] else cfg["test_pct"]),
            ("CBT", "cbt", cfg["cbt_pct"])]
    if cfg["use_prac"]:
        cols.append(("PRACT", "prac", cfg["prac_pct"]))
    cols.append(("PBT", "pbt", None))
    return cols


@app.route("/sheet/<int:sheet_id>/print")
@login_required
def sheet_print(sheet_id):
    s = get_sheet(sheet_id)
    rows = sheet_scores(sheet_id)
    cfg = sheet_cfg(s)
    L = X.layout(s, rows, cfg, *sheet_inst(s))
    return render_template("sheet_print.html", s=s, rows=rows, stats=sheet_stats(rows, s), cfg=cfg,
                           L=L, sign=sign_info(s), dots_l=X.DOTS_L, dots_h=X.DOTS_H,
                           owner_sig=has_signature(s["owner_id"]),
                           reviewer_sig=bool(s["reviewed_by"]) and has_signature(s["reviewed_by"]))


def sheet_inst(s):
    """(institution, department) for this sheet, falling back to Settings."""
    return (s["institution"] or setting("institution"), s["department"] or setting("department"))


def sign_info(s):
    """Signatures on the Sign/Date lines (v2.5.1).
    Lecturer: their saved signature is ALWAYS printed; the date is the day it was submitted to the HOD.
    HOD: filled automatically when an HOD approves (date of approval). Approval by an Examiner or
    the Admin leaves the HOD line blank - only the HOD's own signature goes there."""
    info = {"lec_name": s["owner_name"]}
    today = datetime.now().strftime("%d/%m/%Y")
    kept = os.path.join(SIG_DIR, "sent", f"{s['id']}.png")      # v3.7: the signature kept when it was sent
    cur = lecturer_sig_file(s["owner_id"])
    if s["status"] in ("APPROVED", "REPLACED", "SUBMITTED") and os.path.exists(kept) and not _blank_image(kept):
        info["lec_sig"] = kept
        info["lec_date"] = today
    elif cur:                                       # v5.0: forced — the lecturer's (newest) signature on every result,
        info["lec_sig"] = cur                       # also those sent before he added it
        info["lec_date"] = today                    # before sending: today's date
    if s["status"] in ("SUBMITTED", "APPROVED", "RETURNED", "REPLACED") and s["submitted_at"]:
        # sent: the date becomes the day it was sent, and stays
        info["lec_date"] = datetime.strptime(s["submitted_at"][:10], "%Y-%m-%d").strftime("%d/%m/%Y")
    role = s["reviewer_role"] if "reviewer_role" in s.keys() else None
    if s["status"] == "APPROVED" and s["reviewed_by"] and role == "hod":
        info["hod_name"] = s["reviewer_name"]
        info["hod_id"] = s["reviewed_by"]
        info["hod_date"] = datetime.strptime(s["reviewed_at"][:10], "%Y-%m-%d").strftime("%d/%m/%Y")
        if has_signature(s["reviewed_by"]):
            info["hod_sig"] = os.path.join(SIG_DIR, f"{s['reviewed_by']}.png")
    u = current_user()
    if u and u["role"] in REVIEWERS and s["status"] != "DRAFT" and not info.get("hod_sig"):
        # v3.1: the HOD / Examiner / Admin export the full result with the HOD's signature, before or after approval
        hod = db().execute("SELECT id, full_name FROM users WHERE role='hod' AND COALESCE(status,'active')<>'pending'"
                           " ORDER BY id LIMIT 1").fetchone()
        if hod and has_signature(hod["id"]):
            info.update(hod_name=hod["full_name"], hod_id=hod["id"],
                        hod_sig=os.path.join(SIG_DIR, f"{hod['id']}.png"),
                        hod_date=info.get("hod_date") or (
                            datetime.strptime(s["reviewed_at"][:10], "%Y-%m-%d").strftime("%d/%m/%Y")
                            if s["status"] == "APPROVED" and s["reviewed_at"] else today))
    return info


def export_name(s, ext):
    return (f"{s['course_code'].replace(' ', '')}_{s['level'].replace(' ', '')}_"
            f"{s['session'].replace('/', '-')}.{ext}")


MIME = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
}


@app.route("/sheet/<int:sheet_id>/export.<ext>")
@login_required
def sheet_export(sheet_id, ext):
    """Score sheet in the official TOPS layout: .pdf, .docx or .xlsx."""
    if ext not in MIME:
        abort(404)
    s = get_sheet(sheet_id)
    L = X.layout(s, sheet_scores(sheet_id), sheet_cfg(s), *sheet_inst(s))
    maker = {"xlsx": X.to_xlsx, "docx": X.to_docx, "pdf": X.to_pdf}[ext]
    buf = maker(L, logo_file(), sign_info(s))
    if ext == "pdf" and s["status"] == "APPROVED" and getattr(sys.modules[__name__], "verify_stamp", None):
        buf = verify_stamp(buf, "sheet", s["id"])           # v3.7 QR: anyone can check it is genuine
    log("export " + ext, sheet_id)
    db().commit()
    return send_file(buf, as_attachment=request.args.get("view") != "1",
                     download_name=export_name(s, ext), mimetype=MIME[ext])


@app.route("/sheet/<int:sheet_id>/matric-total.xlsx")
@login_required
def sheet_matric_total(sheet_id):
    """v4.4: Matric No + Total only (e.g. for the portal), from any result — typed, uploaded or made in the app."""
    s = get_sheet(sheet_id)
    if s is None:
        abort(404)
    buf = X.matric_total_xlsx(sheet_scores(sheet_id))
    name = re.sub(r"[^A-Za-z0-9]+", "_", f"{s['course_code']}_{s['level']}_{s['semester']}_{s['session']}").strip("_")
    return send_file(buf, as_attachment=True, download_name=f"{name}_Matric_Total.xlsx", mimetype=MIME["xlsx"])


@app.route("/sheet/<int:sheet_id>/excel")
@login_required
def sheet_excel(sheet_id):
    return redirect(url_for("sheet_export", sheet_id=sheet_id, ext="xlsx"))


# ------------------------------------------------------------ review -------
@app.route("/inbox")
@roles_required(*REVIEWERS)
def inbox():
    """v3.2: received results, course by course from the Course Allocation (received / not yet sent),
    then 'Other results' — courses that are not in the allocation."""
    def norm(c):
        return (c or "").upper().replace(" ", "")
    pairs = db().execute("SELECT DISTINCT session, semester FROM allocations UNION SELECT DISTINCT session, semester"
                         " FROM sheets WHERE status='APPROVED'").fetchall()
    sessions = sorted({p["session"] for p in pairs}, reverse=True) or [setting("session") or ""]
    ses = request.args.get("session") or (sessions[0] if sessions else "")
    sems = sorted({p["semester"] for p in pairs if p["session"] == ses}, key=lambda x: x != "First") or ["First"]
    sem = request.args.get("semester") or (sems[-1] if sems else "First")
    sheets = [dict(r) for r in db().execute(
        "SELECT s.*, u.full_name AS owner_name, (SELECT COUNT(*) FROM scores WHERE sheet_id=s.id) AS n FROM sheets s"
        " JOIN users u ON u.id=s.owner_id WHERE s.status='APPROVED' AND s.session=? AND s.semester=?"
        " ORDER BY s.level, s.course_code", (ses, sem))]
    by_code = {}
    for s in sheets:
        by_code.setdefault(norm(s["course_code"]), []).append(s)
    rows, used = [], set()
    try:
        alloc = db().execute("SELECT a.code, a.title, a.cls, a.practical, st.name AS staff, st.user_id FROM allocations a"
                             " JOIN staff st ON st.id=a.staff_id WHERE a.session=? AND a.semester=? ORDER BY a.cls, a.code",
                             (ses, sem)).fetchall()
    except sqlite3.OperationalError:
        alloc = []
    due = getattr(sys.modules[__name__], "due_of", lambda *_: "")(ses, sem)
    today = datetime.now().strftime("%Y-%m-%d")
    drafts = {}                                     # v3.7: (owner, code) -> the newest draft
    for d in db().execute("SELECT id, owner_id, course_code, updated_at FROM sheets WHERE status IN ('DRAFT','RETURNED')"
                          " AND session=? AND semester=? ORDER BY updated_at", (ses, sem)):
        drafts[(d["owner_id"], norm(d["course_code"]))] = d
    for a in alloc:
        if a["practical"] and norm(a["code"]) in used:
            continue
        got = by_code.get(norm(a["code"]), [])
        used.add(norm(a["code"]))
        dr = drafts.get((a["user_id"], norm(a["code"])))
        state = "sent" if got else ("draft" if dr else "none")
        late = bool(due) and ((state == "sent" and min((s["submitted_at"] or "")[:10] for s in got) > due)
                              or (state != "sent" and today > due))
        rows.append({"code": a["code"], "title": a["title"], "cls": a["cls"], "staff": a["staff"], "sheets": got,
                     "user_id": a["user_id"], "state": state, "draft": dr, "late": late})
    other = [s for s in sheets if norm(s["course_code"]) not in used]
    received = sum(1 for r in rows if r["sheets"])
    show = request.args.get("show") or ""                # v5.4: opened from the dashboard counts
    replaced = []
    if show == "replaced":
        replaced = [dict(r) for r in db().execute(
            "SELECT s.*, u.full_name AS owner_name, (SELECT COUNT(*) FROM scores WHERE sheet_id=s.id) AS n FROM sheets s"
            " JOIN users u ON u.id=s.owner_id WHERE s.status='REPLACED' ORDER BY s.updated_at DESC")]
    return render_template("inbox.html", rows=rows, other=other, ses=ses, sem=sem, sessions=sessions,
                           received=received, total=len(rows), due=due, today=today, levels=LEVELS,
                           show=show, replaced=replaced,
                           https_port=os.environ.get("TOPS_HTTPS_PORT", "5443"),
                           in_draft=sum(1 for r in rows if r["state"] == "draft"),
                           unreleased=sum(1 for s in sheets if not s["released_at"]),
                           overdue=sum(1 for r in rows if r["late"] and r["state"] != "sent"))


# ------------------------------------------------------------ broadsheet ---
def build_broadsheet(session_, semester, level, programme):
    q = ("SELECT * FROM sheets WHERE status='APPROVED' AND session=? AND semester=? AND level=?")
    args = [session_, semester, level]
    if programme:
        q += " AND programme=?"
        args.append(programme)
    sheets = db().execute(q + " ORDER BY course_code", args).fetchall()
    courses = [{"id": s["id"], "code": s["course_code"], "title": s["course_title"],
                "units": s["units"]} for s in sheets]
    students = {}
    for s in sheets:
        for r in sheet_scores(s["id"]):
            st = students.setdefault(r["matric"], {"matric": r["matric"], "name": r["name"],
                                                   "cells": {}})
            if r["name"] and not st["name"]:
                st["name"] = r["name"]
            st["cells"][s["id"]] = r
    out = []
    for matric in sorted(students):
        st = students[matric]
        pairs, failed = [], []
        for c in courses:
            r = st["cells"].get(c["id"])
            if r is None:
                continue
            if r["no_att"]:
                failed.append(c["code"] + " (No ATT)")
                continue
            if r["total"] is None:
                failed.append(c["code"] + " (ABS)")
                continue
            pairs.append((c["units"], r["gp"]))
            if r["grade"] == "F":
                failed.append(c["code"])
        tnu, tcp, value = gpa(pairs)
        st.update(tnu=tnu, tcp=tcp, gpa=value, failed=failed,
                  remark=("Passed all" if not failed else "Carry over: " + ", ".join(failed)))
        out.append(st)
    summary = {
        "students": len(out),
        "clean": sum(1 for s in out if not s["failed"]),
        "avg_gpa": round(sum(s["gpa"] for s in out) / len(out), 2) if out else 0,
    }
    return courses, out, summary


def broadsheet_choices():
    rows = db().execute(
        "SELECT DISTINCT session, semester, level, programme FROM sheets WHERE status='APPROVED'"
        " ORDER BY session DESC, level, semester").fetchall()
    return {
        "sessions": sorted({r["session"] for r in rows}, reverse=True),
        "levels": sorted({r["level"] for r in rows}),
        "programmes": sorted({r["programme"] for r in rows if r["programme"]}),
    }


@app.route("/broadsheet")
@login_required
def broadsheet():
    ch = broadsheet_choices()
    a = request.args
    sel = {"session": a.get("session") or (ch["sessions"][0] if ch["sessions"] else ""),
           "semester": a.get("semester", "First"),
           "level": a.get("level") or (ch["levels"][0] if ch["levels"] else ""),
           "programme": a.get("programme", "")}
    courses, students, summary = build_broadsheet(
        sel["session"], sel["semester"], sel["level"], sel["programme"])
    return render_template("broadsheet.html", ch=ch, sel=sel, courses=courses,
                           students=students, summary=summary, semesters=SEMESTERS,
                           printing=a.get("print") == "1")


@app.route("/broadsheet.xlsx")
@login_required
def broadsheet_excel():
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, Side
    a = request.args
    sel = (a.get("session", ""), a.get("semester", "First"), a.get("level", ""),
           a.get("programme", ""))
    courses, students, _ = build_broadsheet(*sel)
    wb = Workbook()
    ws = wb.active
    ws.title = "Broadsheet"
    thin = Side(style="thin")
    box = Border(top=thin, bottom=thin, left=thin, right=thin)
    width = 3 + len(courses) * 2 + 4
    heads = [setting("institution").upper(), setting("department"),
             f"BROADSHEET — {sel[3] + ' ' if sel[3] else ''}{sel[2]}, "
             f"{sel[1]} Semester {sel[0]} Session"]
    for i, t in enumerate(heads, start=1):
        ws.merge_cells(start_row=i, start_column=1, end_row=i, end_column=width)
        c = ws.cell(row=i, column=1, value=t)
        c.font = Font(bold=True, size=13 if i == 1 else 11)
        c.alignment = Alignment(horizontal="center")
    r1, r2 = 5, 6
    for j, h in enumerate(["S/N", "MATRIC NO", "NAME"], start=1):
        ws.merge_cells(start_row=r1, start_column=j, end_row=r2, end_column=j)
        ws.cell(row=r1, column=j, value=h).font = Font(bold=True)
    col = 4
    for c in courses:
        ws.merge_cells(start_row=r1, start_column=col, end_row=r1, end_column=col + 1)
        ws.cell(row=r1, column=col, value=f"{c['code']} ({c['units']})").font = Font(bold=True)
        ws.cell(row=r2, column=col, value="SCORE").font = Font(bold=True)
        ws.cell(row=r2, column=col + 1, value="GRADE").font = Font(bold=True)
        col += 2
    for h in ("TNU", "TCP", "GPA", "REMARK"):
        ws.merge_cells(start_row=r1, start_column=col, end_row=r2, end_column=col)
        ws.cell(row=r1, column=col, value=h).font = Font(bold=True)
        col += 1
    for i, st in enumerate(students, start=1):
        r = r2 + i
        vals = [i, st["matric"], st["name"]]
        for c in courses:
            cell = st["cells"].get(c["id"])
            vals += [cell["total"] if cell else "", cell["grade"] if cell else ""]
        vals += [st["tnu"], st["tcp"], st["gpa"], st["remark"]]
        for j, v in enumerate(vals, start=1):
            ws.cell(row=r, column=j, value=v)
    for row in ws.iter_rows(min_row=r1, max_row=r2 + len(students), max_col=width):
        for c in row:
            c.border = box
            if c.column != 3 and c.column != width:
                c.alignment = Alignment(horizontal="center", vertical="center")
    ws.column_dimensions["A"].width = 5
    ws.column_dimensions["B"].width = 15
    ws.column_dimensions["C"].width = 32
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    name = f"Broadsheet_{sel[2].replace(' ', '')}_{sel[1]}_{sel[0].replace('/', '-')}.xlsx"
    return send_file(buf, as_attachment=True, download_name=name,
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.route("/broadsheet/export.<fmt>")
@login_required
def broadsheet_export(fmt):
    """3.0 Dec: the Broadsheet as PDF and Word too (three exports rule); Excel is /broadsheet.xlsx."""
    if fmt == "xlsx":
        return broadsheet_excel()
    if fmt not in ("pdf", "docx"):
        abort(404)
    import tables3
    a = request.args
    sel = (a.get("session", ""), a.get("semester", "First"), a.get("level", ""), a.get("programme", ""))
    courses, students, _ = build_broadsheet(*sel)
    cols = ["S/N", "MATRIC NO", "NAME"] + [f"{c['code']} ({c['units']})" for c in courses] + ["TNU", "TCP", "GPA", "REMARK"]
    rows = []
    for i, st in enumerate(students, 1):
        r = [i, st["matric"], st["name"]]
        for c in courses:
            cell = st["cells"].get(c["id"])
            r.append(f"{cell['total'] if cell['total'] is not None else 'ABS'} {cell['grade'] or ''}".strip() if cell else "")
        r += [st["tnu"], st["tcp"], st["gpa"], st["remark"]]
        rows.append(r)
    heads = [setting("institution").upper(), setting("department"),
             f"BROADSHEET: {sel[3] + ' ' if sel[3] else ''}{sel[2]}, {sel[1]} Semester {sel[0]} Session"]
    buf = (tables3.to_pdf if fmt == "pdf" else tables3.to_docx)(heads, cols, rows, logo_file(), landscape=True)
    name = f"Broadsheet_{sel[2].replace(' ', '')}_{sel[1]}_{sel[0].replace('/', '-')}.{fmt}"
    return send_file(buf, as_attachment=True, download_name=name, mimetype=MIME[fmt])


# ------------------------------------------------------- student checker ---
def student_results(matric):
    rows = db().execute(
        "SELECT sc.*, s.session, s.semester, s.level, s.programme, s.course_code, s.course_title,"
        " s.units FROM scores sc JOIN sheets s ON s.id=sc.sheet_id"
        " WHERE sc.matric=? AND s.status='APPROVED'"
        " ORDER BY s.session, CASE s.semester WHEN 'First' THEN 1 ELSE 2 END, s.course_code",
        (matric,)).fetchall()
    terms, all_pairs, name = [], [], ""
    for r in rows:
        name = name or r["name"]
        key = (r["session"], r["semester"], r["level"])
        if not terms or terms[-1]["key"] != key:
            terms.append({"key": key, "session": r["session"], "semester": r["semester"],
                          "level": r["level"], "rows": []})
        terms[-1]["rows"].append(r)
    for t in terms:
        pairs = [(r["units"], r["gp"]) for r in t["rows"] if r["gp"] is not None]
        all_pairs += pairs
        t["tnu"], t["tcp"], t["gpa"] = gpa(pairs)
        t["cum"] = gpa(all_pairs)
    cgpa = gpa(all_pairs)[2]
    return name, terms, cgpa


@app.route("/check", methods=["GET", "POST"])
def check():
    u = current_user()
    if not u:          # v4.0: no open result check — students sign in with their matric number to see their results
        flash("Students: sign in with your matric number to see your results (first password 123).", "warn")
        return redirect(url_for("login"))
    matric = (request.values.get("matric") or "").strip().upper()
    result = None
    if matric:
        name, terms, cgpa = student_results(matric)
        result = {"matric": matric, "name": name, "terms": terms, "cgpa": cgpa,
                  "cls": class_of_gpa(cgpa) if terms else ""}
        if not terms:
            flash(f"No approved results found for {matric}.", "warn")
            result = None
    return render_template("check.html", matric=matric, result=result)


# ------------------------------------------------------------ account ------
@app.route("/account", methods=["GET", "POST"])
@login_required
def account():
    u = current_user()
    if request.method == "POST":
        what = request.form.get("what")
        if what == "password":
            old, new = request.form.get("old", ""), request.form.get("new", "")
            if not check_password_hash(u["password_hash"], old):
                flash("Your current password is wrong.", "error")
            elif len(new) < 4:
                flash("New password must be at least 4 characters.", "error")
            elif new != request.form.get("confirm", ""):
                flash("The new passwords do not match.", "error")
            else:
                db().execute("UPDATE users SET password_hash=?, must_change=0 WHERE id=?",
                             (generate_password_hash(new), u["id"]))
                log("change password")
                db().commit()
                flash("Password changed.", "ok")
                return redirect(url_for("dashboard"))
        elif what == "security":
            q, a = read_security_question(request.form)
            if not check_password_hash(u["password_hash"], request.form.get("old", "")):
                flash("Your current password is wrong.", "error")
            elif len(q) < 5:
                flash("Choose a security question.", "error")
            elif not a and not u["sec_a"]:
                flash("Type the answer to your security question.", "error")
            elif not a and " ".join(q.split())[:160] != (u["sec_q"] or ""):
                flash("You chose a different question: type its answer too (the old answer belongs to the old "
                      "question).", "error")
            else:
                if a:
                    set_security_question(u["id"], q, a)
                else:                                   # new question wording, same answer
                    db().execute("UPDATE users SET sec_q=? WHERE id=?", (" ".join(q.split())[:160], u["id"]))
                log("security question")
                db().commit()
                flash("Security question saved. If you forget your password, use “Forgot password?” on the sign-in page.", "ok")
        elif what == "profile":
            name = request.form.get("full_name", "").strip()
            if name:
                db().execute("UPDATE users SET full_name=? WHERE id=?", (name, u["id"]))
                relink()
                db().commit()
                flash("Name updated.", "ok")
        elif what == "signature":
            f = request.files.get("signature")
            if not f or not f.filename:
                flash("Choose an image of your signature.", "error")
            else:
                try:
                    p_ = os.path.join(SIG_DIR, f"{u['id']}.png")
                    save_image(f, p_, max_w=2400)
                    if not clean_signature(p_):              # v5.1: no ink in the picture
                        os.remove(p_)
                        raise ValueError("No signature could be seen in that picture — sign with a dark pen on white "
                                         "paper and snap it close, or sign on the screen.")
                    signature_everywhere(u["id"])            # v5.2: on every result at once, sent ones too
                    log("upload signature")
                    db().commit()
                    flash("Signature saved — it is on all your results now, also those already sent "
                          "(screen, Print, PDF, Word, Excel).", "ok")
                except ValueError as exc:
                    flash(str(exc), "error")
        return redirect(url_for("account"))
    return render_template("account.html", sig=has_signature(u["id"]))


@app.route("/sign-first")
@login_required
def sign_first():
    u = current_user()
    if lecturer_sig_file(u["id"]):
        back = request.args.get("back") or ""
        return redirect(back if back.startswith("/") and not back.startswith("//") else url_for("dashboard"))
    n = db().execute("SELECT COUNT(*) FROM sheets WHERE owner_id=?", (u["id"],)).fetchone()[0]
    n_sent = db().execute("SELECT COUNT(*) FROM sheets WHERE owner_id=? AND status='APPROVED'", (u["id"],)).fetchone()[0]
    return render_template("sign_first.html", n=n, n_sent=n_sent)


app.add_template_global(lambda oid: bool(lecturer_sig_file(oid)), "lec_has_sig")


@app.route("/account/signature/quick", methods=["POST"])
@login_required
def signature_quick():
    """v4.9: add the signature straight from a result — a picture, or signed on the screen."""
    u = current_user()
    back = request.form.get("back") or url_for("dashboard")
    if not back.startswith("/"):
        back = url_for("dashboard")
    drawn = request.form.get("drawn") or ""
    try:
        if drawn.startswith("data:image/png;base64,"):
            import base64
            from werkzeug.datastructures import FileStorage
            raw = base64.b64decode(drawn.split(",", 1)[1])
            save_image(FileStorage(stream=io.BytesIO(raw), filename="signed.png"), os.path.join(SIG_DIR, f"{u['id']}.png"),
                       max_w=600, trim=True)
        else:
            f = request.files.get("signature")
            if not f or not f.filename:
                flash("Sign in the box, or choose a picture of your signature.", "error")
                return redirect(back)
            save_image(f, os.path.join(SIG_DIR, f"{u['id']}.png"), max_w=2400)
        if not clean_signature(os.path.join(SIG_DIR, f"{u['id']}.png")):     # v5.1
            os.remove(os.path.join(SIG_DIR, f"{u['id']}.png"))
            raise ValueError("No signature could be seen — sign again (dark pen on white paper, or on the screen).")
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(back)
    signature_everywhere(u["id"])                    # v5.2: on every result at once, sent ones too
    log("upload signature", detail="from a result")
    db().commit()
    flash("✍ Signature saved — it is on this result now, and on every result you saved before.", "ok")
    return redirect(back)


def save_image(file_storage, path, max_w=600, trim=False):
    """Store an uploaded PNG/JPG as PNG. Uses Pillow when available."""
    data = file_storage.read()
    try:
        from PIL import Image
        img = Image.open(io.BytesIO(data))
        img.load()
        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGBA")
        if trim:                                   # cut away empty margins around a logo
            from PIL import ImageChops
            base = Image.new("RGB", img.size, (255, 255, 255))
            base.paste(img.convert("RGBA"), mask=img.convert("RGBA").split()[3])
            bbox = ImageChops.difference(base, Image.new("RGB", img.size, (255, 255, 255))) \
                .convert("L").point(lambda x: 255 if x > 18 else 0).getbbox()
            if bbox:
                img = img.crop(bbox)
        if img.width > max_w:
            img = img.resize((max_w, int(img.height * max_w / img.width)))
        img.save(path, "PNG")
        return
    except ImportError:
        pass
    except Exception as exc:
        raise ValueError("That file is not a readable image (use PNG or JPG).") from exc
    if not data.startswith(b"\x89PNG"):
        raise ValueError("Please upload a PNG image.")
    with open(path, "wb") as f:
        f.write(data)


@app.route("/sheet/<int:sheet_id>/lecsig.png")
@login_required
def sheet_lec_sig(sheet_id):
    """v3.7: the lecturer's signature ON this result (the one kept when it was sent, else his current one)."""
    p = sign_info(get_sheet(sheet_id)).get("lec_sig")
    if not p or not os.path.exists(p):
        abort(404)
    return send_file(p, mimetype="image/png", max_age=0)


@app.route("/signature/<int:user_id>.png")
@login_required
def signature(user_id):
    path = os.path.join(SIG_DIR, f"{user_id}.png")
    if not os.path.exists(path):
        abort(404)
    return send_file(path, mimetype="image/png", max_age=0)          # v5.2: a replaced signature shows at once


def logo_file():
    """The uploaded logo, else the TOPS crest shipped with the app."""
    if os.path.exists(LOGO_PATH):
        return os.fspath(LOGO_PATH)
    if os.path.exists(os.path.join(ROOT_DIR, "logo.png")):          # 3.0 Nov: a department without its own logo
        return os.path.join(ROOT_DIR, "logo.png")
    default = os.path.join(app.static_folder, "default_logo.png")
    return default if os.path.exists(default) else None


@app.route("/logo.png")
def logo():
    path = logo_file()
    if not path:
        abort(404)
    if request.args.get("v"):                            # 3.0 Dec: logo.png?v= is kept by the browser
        return send_file(path, mimetype="image/png", max_age=31536000)
    return send_file(path, mimetype="image/png", max_age=0)          # each department has its own logo


@app.template_global()
def logo_v():
    p = logo_file()
    try:
        return int(os.path.getmtime(p)) if p else 0
    except OSError:
        return 0


# ------------------------------------------------------------ users --------
def give_role(uid, role):
    """v5.3: set a role; for a one-only role (HOD, Examiner, Coordinator) the person who had it becomes a Lecturer.
    Returns the name of that person (or '')."""
    moved = ""
    if role in SINGLE_ROLES:
        old = db().execute("SELECT id, full_name FROM users WHERE role=? AND id<>?", (role, uid)).fetchall()
        for o in old:
            db().execute("UPDATE users SET role='lecturer' WHERE id=?", (o["id"],))
            moved = o["full_name"]
    db().execute("UPDATE users SET role=?, status='active' WHERE id=?", (role, uid))
    try:                                         # the Project Coordinator of every session follows the account
        if role == "coordinator":
            db().execute("UPDATE proj_meta SET coordinator_id=?", (uid,))
        else:
            db().execute("UPDATE proj_meta SET coordinator_id=NULL WHERE coordinator_id=?", (uid,))
    except sqlite3.OperationalError:
        pass
    return moved


def coordinator_id(session=None):
    """v5.3: the Project Coordinator is the account with that role (older data: the one set for the session)."""
    r = db().execute("SELECT id FROM users WHERE role='coordinator' AND COALESCE(status,'active')<>'pending'"
                     " ORDER BY id LIMIT 1").fetchone()
    if r:
        return r[0]
    if session:
        try:
            r = db().execute("SELECT coordinator_id FROM proj_meta WHERE session=?", (session,)).fetchone()
            return r[0] if r else None
        except sqlite3.OperationalError:
            return None
    return None


@app.route("/users", methods=["GET", "POST"])
@roles_required("admin", "hod")
def users():
    me = current_user()
    if request.method == "POST":
        f = request.form
        action = f.get("action")
        if action == "access" and me["role"] == "admin":
            staff = [r["id"] for r in db().execute("SELECT id FROM users WHERE role<>'admin'")]
            for key, label in PERMS.items():
                ids = sorted(i for i in staff if f.get(f"{key}_{i}"))
                db().execute("INSERT OR REPLACE INTO settings(key, value) VALUES(?, ?)", (f"perm_{key}", json.dumps(ids)))
            g.pop("_settings", None)
            log("staff access", detail="; ".join(f"{PERMS[k]}: {len([i for i in staff if f.get(f'{k}_{i}')])} staff"
                                                for k in PERMS))
            db().commit()
            flash("Saved — only the ticked staff now see and use Broadsheet & GPA and Detail Result Sheet.", "ok")
            return redirect(url_for("users") + "#access")
        if action == "create":
            username = f.get("username", "").strip()
            role = f.get("role", "lecturer")
            if role not in roles_can_give(me):
                role = "lecturer"
            pw = f.get("password", "")
            if len(username) < 3 or len(pw) < 4 or not f.get("full_name", "").strip():
                flash("Username (3+), full name and password (4+) are required.", "error")
            elif db().execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone() or \
                        depts.username_taken(username):
                flash("That username is taken (usernames are unique in the whole app, all departments).", "error")
            else:
                nid = db().execute(
                    "INSERT INTO users(username, full_name, password_hash, role, must_change,"
                    " created_at) VALUES(?,?,?,'lecturer',1,?)",
                    (username, f.get("full_name").strip(), generate_password_hash(pw), now())).lastrowid
                moved = give_role(nid, role)
                relink()
                log("create user", detail=f"{username} ({role})")
                db().commit()
                flash(f"Account '{username}' created as {ROLES[role]}. They must change the password at first login."
                      + (f" {moved} was {ROLES[role]} before and is now a Lecturer (only one {ROLES[role]} is allowed)."
                         if moved else ""), "ok")
        else:
            uid = int(f.get("uid", "0"))
            target = db().execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
            if not target or target["guest_of"]:        # 3.0 Nov: people of other departments are not managed here
                abort(404)
            admins = db().execute("SELECT COUNT(*) FROM users WHERE role='admin'").fetchone()[0]
            if me["role"] != "admin" and target["role"] == "admin":
                flash("Only an administrator can change an administrator account.", "error")
            elif action == "reset":
                pw = f.get("password", "")
                if len(pw) < 4:
                    flash("New password must be at least 4 characters.", "error")
                else:
                    db().execute("UPDATE users SET password_hash=?, must_change=1 WHERE id=?",
                                 (generate_password_hash(pw), uid))
                    log("reset password", detail=target["username"])
                    db().commit()
                    flash(f"Password for '{target['username']}' reset. They will change it at login.", "ok")
            elif action in ("role", "approve"):
                role = f.get("role") or "lecturer"
                if role not in roles_can_give(me):
                    flash("You cannot give that role.", "error")
                elif target["role"] == "admin":
                    flash("The administrator account keeps its role.", "error")
                elif me["role"] != "admin" and target["role"] == "hod":
                    flash("Only the administrator can change the HOD account.", "error")
                elif action == "approve" and (target["status"] or "active") != "pending":
                    flash(f"'{target['username']}' is already approved.", "warn")
                else:
                    moved = give_role(uid, role)
                    log("approve account" if action == "approve" else "change role",
                        detail=f"{target['username']} -> {role}")
                    relink()
                    db().commit()
                    flash((f"{target['full_name']} approved as {ROLES[role]} — they can sign in now."
                           if action == "approve" else f"'{target['username']}' is now {ROLES[role]}.")
                          + (f" {moved} is now a Lecturer (only one {ROLES[role]} is allowed)." if moved else ""), "ok")
            elif action == "reject":
                if (target["status"] or "active") != "pending":
                    flash("Only an account waiting for approval can be rejected here.", "error")
                else:
                    db().execute("DELETE FROM users WHERE id=? AND status='pending'", (uid,))
                    log("reject account", detail=f"{target['username']} — {target['full_name']}")
                    db().commit()
                    flash(f"The account request of {target['full_name']} was rejected and removed.", "warn")
            elif action == "delete" and me["role"] == "admin":
                n = db().execute("SELECT COUNT(*) FROM sheets WHERE owner_id=?", (uid,)).fetchone()[0]
                if uid == me["id"]:
                    flash("You cannot delete your own account.", "error")
                elif target["role"] == "admin" and admins <= 1:
                    flash("You cannot remove the last administrator.", "error")
                elif n:
                    flash(f"'{target['username']}' owns {n} result sheet(s). Delete or keep them first.", "error")
                else:
                    db().execute("DELETE FROM users WHERE id=?", (uid,))
                    log("delete user", detail=target["username"])
                    db().commit()
                    flash(f"Account '{target['username']}' deleted.", "ok")
        return redirect(url_for("users"))
    rows = db().execute(
        "SELECT u.*, (SELECT COUNT(*) FROM sheets WHERE owner_id=u.id) AS n FROM users u"
        " WHERE COALESCE(u.status,'active')<>'pending' AND COALESCE(u.guest_of,'')=''"
        + ("" if me["role"] == "admin" else " AND u.role<>'admin'") +
        " ORDER BY CASE role WHEN 'admin' THEN 0 WHEN 'hod' THEN 1 WHEN 'examiner' THEN 2 WHEN 'coordinator' THEN 3"
        " ELSE 4 END, full_name").fetchall()
    pending = db().execute("SELECT * FROM users WHERE status='pending' ORDER BY created_at").fetchall()
    holders = {r["role"]: r["full_name"] for r in db().execute(
        "SELECT role, full_name FROM users WHERE role IN ('hod','examiner','coordinator') AND status<>'pending'")}
    return render_template("users.html", users=rows, PERMS=PERMS, pending=pending, holders=holders,
                           can_give=roles_can_give(me),
                           perm={k: perm_list(k) for k in PERMS})


# ------------------------------------------------------------ settings -----
@app.route("/settings", methods=["GET", "POST"])
@roles_required("admin", "hod")
def settings_page():
    if request.method == "POST":
        f = request.form
        for key in ("institution", "faculty", "department"):
            db().execute("UPDATE settings SET value=? WHERE key=?", (f.get(key, "").strip(), key))
        for key in ("round_up", "public_check", "allow_register"):
            db().execute("UPDATE settings SET value=? WHERE key=?",
                         ("1" if f.get(key) else "0", key))
        if current_user()["role"] == "admin" and f.get("wm_form"):      # watermark: the Admin only
            wm_text = " ".join(f.get("wm_text", "").split())[:60] or watermark.DEFAULT_TEXT
            for key, val in (("wm_on", "1" if f.get("wm_on") else "0"), ("wm_text", wm_text)):
                db().execute("INSERT OR REPLACE INTO settings(key, value) VALUES(?, ?)", (key, val))
        logo_file = request.files.get("logo")
        if logo_file and logo_file.filename:
            try:
                save_image(logo_file, LOGO_PATH, max_w=400, trim=True)
            except ValueError as exc:
                flash(str(exc), "error")
        if f.get("remove_logo") and os.path.exists(LOGO_PATH):
            os.remove(LOGO_PATH)
        log("settings")
        db().commit()
        flash("Settings saved.", "ok")
        return redirect(url_for("settings_page"))
    vals = {k: setting(k) for k in DEFAULT_SETTINGS}
    return render_template("settings.html", v=vals, ips=lan_addresses(), port=PORT,
                           db_path=DB_PATH)


@app.route("/backup")
@roles_required("admin", "hod")
def backup():
    """Consistent copy of the live database, safe while others are working."""
    dest_path = os.path.join(DATA_DIR, "backup_tmp.db")
    src = connect()
    dst = sqlite3.connect(dest_path)
    src.backup(dst)
    dst.close()
    src.close()
    with open(dest_path, "rb") as f:
        data = io.BytesIO(f.read())
    os.remove(dest_path)
    log("backup")
    db().commit()
    return send_file(data, as_attachment=True,
                     download_name=f"results_backup_{datetime.now():%Y%m%d_%H%M}.db",
                     mimetype="application/octet-stream")


@app.route("/audit")
@roles_required("admin", "hod")
def audit():
    if current_user()["role"] == "admin":
        rows = db().execute("SELECT * FROM audit ORDER BY id DESC LIMIT 400").fetchall()
    else:                                   # v5.2: the Admin's own activity is private
        rows = db().execute("SELECT * FROM audit WHERE user_id IS NULL OR user_id NOT IN"
                            " (SELECT id FROM users WHERE role='admin') ORDER BY id DESC LIMIT 400").fetchall()
    return render_template("audit.html", rows=rows)


@app.route("/ping")
def ping():
    return {"ok": True, "app": APP_NAME, "version": VERSION}


@app.errorhandler(403)
def _forbidden(_e):
    return render_template("error.html", code=403,
                           message="You do not have permission to open that page."), 403


@app.errorhandler(404)
def _not_found(_e):
    return render_template("error.html", code=404, message="That page was not found."), 404


@app.errorhandler(400)
def _bad(e):
    return render_template("error.html", code=400, message=getattr(e, "description", "Bad request")), 400


# ================================================================ startup ===
def banner():
    ips = [] if PERSONAL else lan_addresses()
    line = "=" * 62
    print(line)
    print(f"  {APP_NAME} v{VERSION} is running")
    print(line)
    print(f"  On this PC:            http://localhost:{PORT}")
    if ips:
        print("  On phones / other PCs (same WiFi or LAN):")
        for ip in ips:
            print(f"                         http://{ip}:{PORT}")
    elif PERSONAL:
        print("  Personal edition: only on this PC (nothing shared on Wi-Fi).")
    else:
        print("  No network found. Connect this PC to WiFi/LAN or turn on")
        print("  Mobile Hotspot, then restart this program.")
    print(f"  Data folder:           {DATA_DIR}")
    print("  Keep this window open. Close it to stop the server.")
    print(line)


init_db()

app.jinja_env.tests["search"] = lambda v, pat: bool(re.search(pat, str(v or "")))   # v3.6
import savedwork  # noqa: E402  (Load Saved Work + Backup & Restore)
security.register(sys.modules[__name__])
import watermark  # noqa: E402  (3.0 Dec: watermark on every PDF and Word export)
watermark.register(sys.modules[__name__])
savedwork.register(sys.modules[__name__])
import stage3  # noqa: E402  (Student Register + Success Failure Rate)
stage3.register(sys.modules[__name__])
AUTO = persist.register(sys.modules[__name__])
comments.register(sys.modules[__name__])
import allocation  # noqa: E402  (Course Allocation)
allocation.register(sys.modules[__name__])
import timetable  # noqa: E402  (Time Table)
timetable.register(sys.modules[__name__])
import supervision  # noqa: E402  (Project Supervision)
supervision.register(sys.modules[__name__])
import topics  # noqa: E402  (Project Topics)
topics.register(sys.modules[__name__])
import projalloc  # noqa: E402  (v3.6 project allocation from student records)
projalloc.register(sys.modules[__name__])
import detailsheet  # noqa: E402  (v3.7 official Semester Detail Result Sheet)
detailsheet.register(sys.modules[__name__])
import reports  # noqa: E402  (v3.8 Grand Result, Honours, Senate, Transcript, Carry-over register)
reports.register(sys.modules[__name__])
import collate  # noqa: E402  (v3.9 supplementary students + collate lecturer results)
collate.register(sys.modules[__name__])
collate.register_approve(sys.modules[__name__])
import curmod  # noqa: E402  (Curriculum: NBTE upload, course content, re-export)
curmod.register(sys.modules[__name__])
import desktop_import  # noqa: E402  (restore a backup of the old desktop app)
desktop_import.register(sys.modules[__name__])
import bsupload  # noqa: E402  (v3.9.4 broadsheet from Matric No & Total)
bsupload.register(sys.modules[__name__])
import students  # noqa: E402  (v4.0 student portal)
students.register(sys.modules[__name__])
import cleanup  # noqa: E402  (v4.0 reset + storage & files)
cleanup.register(sys.modules[__name__])
import drafts  # noqa: E402  (v4.1 unfinished work is never lost)
drafts.register(sys.modules[__name__])
import examq  # noqa: E402  (v4.4 exam questions — prepare, review, collate)
examq.register(sys.modules[__name__])
import semres  # noqa: E402  (v4.7 semester results from broadsheets)
semres.register(sys.modules[__name__])
import ocrsfr  # noqa: E402  (3.0 Nov: Success Failure Rate from scanned sheets and photos, OCR)
ocrsfr.register(sys.modules[__name__])
import reuse  # noqa: E402  (v4.8 reuse another session)
reuse.register(sys.modules[__name__])
import cbtq  # noqa: E402  (v5.0 CBT objective questions)
cbtq.register(sys.modules[__name__])
import examfiles  # noqa: E402  (v5.1 Saved work folders for theory + CBT)
examfiles.register(sys.modules[__name__])
import adverts  # noqa: E402  (v5.6 📢 Adverts, Admin only)
adverts.register(sys.modules[__name__])
import liveclass  # noqa: E402  (v3.3 📍 live attendance + ✍ live test)
liveclass.register(sys.modules[__name__])
import myclasses  # noqa: E402  (v4.6 👥 My classes — one list of students for each allocated course)
myclasses.register(sys.modules[__name__])
import idle  # noqa: E402  (v4.9 ⏱ automatic sign-out after no use)
idle.register(sys.modules[__name__])
import features  # noqa: E402  (v3.7 ⚙ the Admin turns features on / off)
features.register(sys.modules[__name__])
import notify  # noqa: E402  (v3.7 🔔 notifications + result deadlines)
notify.register(sys.modules[__name__])
import verify  # noqa: E402  (v3.7 🔳 QR verification of printouts)
verify.register(sys.modules[__name__])
import complaints  # noqa: E402  (v3.7 ⚑ student result complaints)
complaints.register(sys.modules[__name__])
import classroom  # noqa: E402  (v3.7 📚 course materials + 📝 assignments)
classroom.register(sys.modules[__name__])
import charts  # noqa: E402  (v3.7 📈 charts for the HOD)
charts.register(sys.modules[__name__])
import release  # noqa: E402  (v4.6 🔓 HOD / Admin release results to the students)
release.register(sys.modules[__name__])
import complete  # noqa: E402  (v4.7 results sent with totals only: filled from the lecturer's own file, or asked for)
complete.register(sys.modules[__name__])
import bulkexport  # noqa: E402  (v3.8 📦 export all results of a semester, in curriculum order)
bulkexport.register(sys.modules[__name__])
import deptpages  # noqa: E402  (3.0 Nov: 🏛 departments, each on its own)
deptpages.register(sys.modules[__name__])
import passkey  # noqa: E402  (3.0 Nov: 👆 fingerprint / face sign-in)
passkey.register(sys.modules[__name__])
import mailer  # noqa: E402  (3.0 Nov: 📧 copies of results and backups by email)
mailer.register(sys.modules[__name__])
import aiq  # noqa: E402  (3.0 Nov: ✨ questions and marking guides by an online AI)
aiq.register(sys.modules[__name__])
import drawai  # noqa: E402  (3.0 Nov: 🤖 AI in class: 🎨 draw it, 💬 ask)
drawai.register(sys.modules[__name__])
import notesai  # noqa: E402  (3.0 Nov: 📘 lecture notes with AI, from the curriculum)
notesai.register(sys.modules[__name__])
import aiqsets  # noqa: E402  (3.0 Nov: ✨ three theory sets / one objective set with AI)
aiqsets.register(sys.modules[__name__])
import svccur  # noqa: E402  (3.0 Nov: 📋 curriculum of service courses: upload, read photos, find online, AI draft)
svccur.register(sys.modules[__name__])
import collation  # noqa: E402  (3.0 Nov: 📥 Results collation folder in Load Saved Work)
collation.register(sys.modules[__name__])
import currimport  # noqa: E402  (3.0 Nov: curriculum upload in Word / Excel / PDF, checked and edited first)
currimport.register(sys.modules[__name__])
import examcollation  # noqa: E402  (3.0 Nov: 📝 Exam collation folder + question bank search)
examcollation.register(sys.modules[__name__])
import backupplaces  # noqa: E402  (3.0 Nov: backups also on another disk and in Gmail)
backupplaces.register(sys.modules[__name__])
import aikeys  # noqa: E402  (3.0 Dec: 🔑 every staff member's own AI key)
aikeys.register(sys.modules[__name__])
import practical  # noqa: E402  (3.0 Dec: 🧪 practical coverage)
practical.register(sys.modules[__name__])
import wa  # noqa: E402  (3.0 Dec: 📲 send to WhatsApp, requests to staff)
wa.register(sys.modules[__name__])
import unsend  # noqa: E402  (3.0 Dec: cancel sending while the HOD has not opened it)
unsend.register(sys.modules[__name__])
import mobile  # noqa: E402  (3.0 Dec: 📱 the phone app: offline work and the Outbox)
mobile.register(sys.modules[__name__])
import gdrive  # noqa: E402  (3.0 Online: each person's own Google Drive, Sign in with Google)
gdrive.register(sys.modules[__name__])
gdrive.register_public(sys.modules[__name__])
import appdevice  # noqa: E402  (3.0 Online: fingerprint / face inside the phone app)
appdevice.register(sys.modules[__name__])
import nelfund  # noqa: E402  (3.0 Online: NELFUND student information)
nelfund.register(sys.modules[__name__])
import personal  # noqa: E402  (2.0 Personal edition: one Admin, nothing shared)
personal.register(sys.modules[__name__])
import netserve  # noqa: E402  (3.0 Nov: start at switch-on, tops.local, the PC's own hotspot, QR addresses)
netserve.register(sys.modules[__name__])



def _v32_sent_is_final():
    """v3.2 (once): no approval step — results waiting for review become sent; returned ones go back to drafts;
    of two sent results of the same course / level / programme / semester / session, the newer one stays."""
    con = connect()
    if not con.execute("SELECT 1 FROM settings WHERE key='v32_sent_final'").fetchone():
        con.execute("UPDATE sheets SET status='APPROVED', reviewed_at=COALESCE(reviewed_at, submitted_at, updated_at),"
                    " approval_seen=1 WHERE status='SUBMITTED'")
        con.execute("UPDATE sheets SET status='DRAFT' WHERE status='RETURNED'")
        seen = set()
        for r in con.execute("SELECT id, session, semester, level, COALESCE(programme,'') AS p,"
                             " REPLACE(UPPER(course_code),' ','') AS c FROM sheets WHERE status='APPROVED'"
                             " ORDER BY COALESCE(submitted_at, reviewed_at, updated_at) DESC, id DESC").fetchall():
            k = (r["session"], r["semester"], r["level"], r["p"], r["c"])
            if k in seen:
                con.execute("UPDATE sheets SET status='REPLACED', note='Replaced by a newer result of this course'"
                            " WHERE id=?", (r["id"],))
            seen.add(k)
        con.execute("INSERT OR REPLACE INTO settings(key, value) VALUES('v32_sent_final', '1')")
        con.commit()
    con.close()


_v32_sent_is_final()


def _v51_clean_signatures():
    """v5.1: signatures already in the app (also those kept with sent results) are cleaned once so they show:
    the original is kept in signatures/original/."""
    keep = os.path.join(SIG_DIR, "original")
    for folder in (SIG_DIR, os.path.join(SIG_DIR, "sent")):
        if not os.path.isdir(folder):
            continue
        for fn in os.listdir(folder):
            p = os.path.join(folder, fn)
            if not fn.lower().endswith(".png") or not os.path.isfile(p):
                continue
            bak = os.path.join(keep, ("sent_" if folder.endswith("sent") else "") + fn)
            if os.path.exists(bak):
                continue                                 # done before
            try:
                os.makedirs(keep, exist_ok=True)
                shutil.copy2(p, bak)
                clean_signature(p)
            except OSError:
                pass


_v51_clean_signatures()
depts.sync_all(DEFAULT_SETTINGS)        # 3.0 Nov: every department gets the new tables / columns of this version


if __name__ == "__main__":
    __import__("threading").Thread(target=banner, daemon=True).start()   # finding this PC's numbers can be slow
    AUTO.later("start")
    AUTO.start_timer()
    import tlsserve  # noqa: E402  (v3.4: https for the camera on phones)
    if "--open" in sys.argv:                 # 3.0 Nov: open the browser the moment the server answers (no error page)
        import threading
        import time as _t

        def _open_when_ready():
            for _ in range(600):
                try:
                    with socket.create_connection(("127.0.0.1", PORT), timeout=0.3):
                        break
                except OSError:
                    _t.sleep(0.05)
            import webbrowser
            webbrowser.open(f"http://localhost:{PORT}")
        threading.Thread(target=_open_when_ready, daemon=True).start()
    HOST = "127.0.0.1" if PERSONAL else "0.0.0.0"    # 2.0 Personal: this PC only (no Wi-Fi, no phones)
    if not PERSONAL:
        threading_https = __import__("threading").Thread(target=tlsserve.start_https, args=(app, ROOT_DIR),
                                                         daemon=True)
        threading_https.start()              # the secure door gets ready beside the main one (never delays it)
        try:                                 # 3.0 Nov: no sleep while serving (locked / screen off keeps working)
            import keepawake
            _ka = keepawake.start()
            if _ka:
                print(_ka, flush=True)
        except Exception:                    # noqa: BLE001 - never stop the app for this
            pass
        try:                                 # 3.0 Nov: tops.local, port 80, the PC's own hotspot
            netserve.start(sys.modules[__name__], "user", PORT)
        except Exception:                    # noqa: BLE001
            pass
    try:
        from waitress import serve
        serve(app, host=HOST, port=PORT, threads=16, channel_timeout=120)
    except ImportError:
        print("  (waitress not installed — using Flask's built-in server)")
        app.run(host=HOST, port=PORT, threaded=True)
