"""3.0 Online: Google Drive is the only storage of the online app.

The online server (Render) has no lasting disk and no cloud database. Everything lives in Google Drive:

* The department data (every database and file) is kept in the Admin's Google Drive, in the folder
  "TOPS Civil Engineering / Server data (do not touch)". When the server wakes up it copies it back; after every
  change it is saved there again (within about 20 seconds), and once more just before the server sleeps.
* Once a day a full dated copy goes to "TOPS Civil Engineering / Daily backups" (the newest 14 are kept).
* Each lecturer and each student can link their own Gmail: their own backups, attendance and test records go to
  the folder "TOPS Civil Engineering" in their own Google Drive (see gdrive.py).

Only the scope drive.file is used: the app sees only the files it made itself, never anything else in the Drive.
"""
import hashlib
import io
import json
import os
import sqlite3
import threading
import time
import zipfile

try:
    import requests
except ImportError:                       # the phone app without it: Google Drive is only for the online app
    requests = None

TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/drive/v3"
UPLOAD = "https://www.googleapis.com/upload/drive/v3"
FOLDER = "application/vnd.google-apps.folder"
APP_FOLDER = "TOPS Civil Engineering"
SERVER_FOLDER = "Server data (do not touch)"
DAILY_FOLDER = "Daily backups"
SKIP_DIRS = {"auto_backups", "handover", "__pycache__", "backup_places"}
SKIP_ENDS = ("-wal", "-shm", "-journal", ".part", ".hand", ".tmp", "backup_tmp.db")
KEEP_DAILY = 14


def env(k, default=""):
    return (os.environ.get(k) or default).strip()


def client():
    return env("GOOGLE_CLIENT_ID"), env("GOOGLE_CLIENT_SECRET")


def configured():
    cid, sec = client()
    return bool(cid and sec)


def is_cloud():
    return env("TOPS_CLOUD") == "1"


class DriveError(Exception):
    pass


class Drive:
    """A small Google Drive client for one account (its refresh token)."""

    def __init__(self, refresh_token):
        self.rt = refresh_token
        self._tok, self._exp = None, 0
        self._lock = threading.Lock()

    def token(self):
        with self._lock:
            if self._tok and time.time() < self._exp - 60:
                return self._tok
            cid, sec = client()
            r = requests.post(TOKEN_URL, data={"client_id": cid, "client_secret": sec, "refresh_token": self.rt,
                                               "grant_type": "refresh_token"}, timeout=30)
            if r.status_code != 200:
                raise DriveError("Google did not accept the link (" + r.text[:200] + "). Link the Google Drive again.")
            j = r.json()
            self._tok, self._exp = j["access_token"], time.time() + int(j.get("expires_in", 3600))
            return self._tok

    def _h(self):
        return {"Authorization": "Bearer " + self.token()}

    def _req(self, method, url, **kw):
        for i in range(4):
            try:
                r = requests.request(method, url, headers={**self._h(), **kw.pop("headers", {})}, timeout=120, **kw)
            except requests.RequestException as exc:
                if i == 3:
                    raise DriveError(str(exc)) from exc
                time.sleep(2 * (i + 1))
                continue
            if r.status_code in (429, 500, 502, 503, 504) and i < 3:
                time.sleep(2 * (i + 1))
                continue
            if r.status_code >= 400:
                raise DriveError(f"Google Drive said {r.status_code}: {r.text[:300]}")
            return r
        raise DriveError("Google Drive did not answer")

    # ------------------------------------------------------------- folders ----
    def find(self, name, parent="root", folder=None):
        q = ["trashed=false", f"'{parent}' in parents", "name='" + name.replace("\\", "\\\\").replace("'", "\\'") + "'"]
        if folder is True:
            q.append(f"mimeType='{FOLDER}'")
        r = self._req("GET", API + "/files", params={"q": " and ".join(q), "fields": "files(id,name,md5Checksum)",
                                                    "pageSize": 10})
        f = r.json().get("files") or []
        return f[0] if f else None

    def folder(self, name, parent="root"):
        f = self.find(name, parent, folder=True)
        if f:
            return f["id"]
        r = self._req("POST", API + "/files", json={"name": name, "mimeType": FOLDER, "parents": [parent]},
                      params={"fields": "id"})
        return r.json()["id"]

    def path(self, *names):
        """The id of "TOPS Civil Engineering / a / b", made when missing."""
        fid = self.folder(APP_FOLDER)
        for n in names:
            fid = self.folder(n, fid)
        return fid

    def children(self, parent):
        out, page = [], None
        while True:
            p = {"q": f"'{parent}' in parents and trashed=false", "pageSize": 1000,
                 "fields": "nextPageToken,files(id,name,md5Checksum,mimeType,modifiedTime,size,webViewLink)",
                 "orderBy": "modifiedTime desc"}
            if page:
                p["pageToken"] = page
            j = self._req("GET", API + "/files", params=p).json()
            out += j.get("files") or []
            page = j.get("nextPageToken")
            if not page:
                return out

    # --------------------------------------------------------------- files ----
    def put(self, name, data, parent, file_id=None, mime="application/octet-stream"):
        """Upload bytes (new file, or a new content for file_id) -> {id, md5Checksum}."""
        meta = {"name": name} if file_id else {"name": name, "parents": [parent]}
        url = UPLOAD + "/files" + (f"/{file_id}" if file_id else "")
        method = "PATCH" if file_id else "POST"
        if len(data) <= 4 * 1024 * 1024:
            bnd = "tops" + hashlib.md5(os.urandom(8)).hexdigest()
            body = (f"--{bnd}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{json.dumps(meta)}\r\n"
                    f"--{bnd}\r\nContent-Type: {mime}\r\n\r\n").encode() + data + f"\r\n--{bnd}--".encode()
            r = self._req(method, url, params={"uploadType": "multipart", "fields": "id,md5Checksum,webViewLink"},
                          data=body, headers={"Content-Type": f"multipart/related; boundary={bnd}"})
            return r.json()
        r = self._req(method, url, params={"uploadType": "resumable", "fields": "id,md5Checksum,webViewLink"},
                      json=meta, headers={"X-Upload-Content-Type": mime})
        loc = r.headers["Location"]
        r = self._req("PUT", loc, data=data, headers={"Content-Type": mime})
        return r.json()

    def get(self, file_id):
        return self._req("GET", API + f"/files/{file_id}", params={"alt": "media"}).content

    def delete(self, file_id):
        try:
            self._req("DELETE", API + f"/files/{file_id}")
        except DriveError:
            pass

    def link_of(self, file_id):
        return f"https://drive.google.com/drive/folders/{file_id}"


# ======================================================= the department data ===
def db_snapshot(path):
    """A safe copy of a live database (while the app works) -> bytes."""
    tmp = path + ".hand"
    src = sqlite3.connect(path, timeout=30)
    dst = sqlite3.connect(tmp)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    with open(tmp, "rb") as f:
        data = f.read()
    os.remove(tmp)
    return data


def md5(b):
    return hashlib.md5(b).hexdigest()


class ServerData:
    """Keeps the data folder of the online server in the Admin's Google Drive."""

    def __init__(self, refresh_token, data_dir):
        self.drive = Drive(refresh_token)
        self.dir = data_dir
        self.remote = {}           # rel -> {"id", "md5"}
        self.sig = {}              # rel -> local signature last pushed
        self.ready = False         # True only after the data came back from Drive (never push over good data)
        self.folder = None
        self.lock = threading.Lock()
        self.last_push = 0
        self.last_change = 0
        self.last_error = ""
        self.pushed_at = ""
        self.daily_at = ""

    # ------------------------------------------------------------- wake up ----
    def restore(self):
        """Copy the department back from Drive. -> number of files."""
        self.folder = self.drive.path(SERVER_FOLDER)
        files = self.drive.children(self.folder)
        os.makedirs(self.dir, exist_ok=True)
        n = 0
        for f in files:
            rel = f["name"]
            if f.get("mimeType") == FOLDER or ".." in rel.split("/") or rel.startswith("/"):
                continue
            if rel in self.remote:                    # a second copy of the same name: keep only the newest
                self.drive.delete(f["id"])
                continue
            p = os.path.join(self.dir, *rel.split("/"))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            data = self.drive.get(f["id"])
            with open(p, "wb") as fh:
                fh.write(data)
            for ext in ("-wal", "-shm"):
                if os.path.exists(p + ext):
                    os.remove(p + ext)
            self.remote[rel] = {"id": f["id"], "md5": f.get("md5Checksum") or md5(data)}
            n += 1
        for rel in self.remote:
            self.sig[rel] = self._sig(rel)
        self.ready = True
        return n

    # ---------------------------------------------------------------- save ----
    def _sig(self, rel):
        p = os.path.join(self.dir, *rel.split("/"))
        s = []
        for q in (p, p + "-wal"):
            try:
                st = os.stat(q)
                s.append((st.st_size, st.st_mtime_ns))
            except OSError:
                s.append(None)
        return tuple(s)

    def local_files(self):
        out = []
        for root, dirs, files in os.walk(self.dir):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for f in files:
                if f.endswith(SKIP_ENDS):
                    continue
                out.append(os.path.relpath(os.path.join(root, f), self.dir).replace(os.sep, "/"))
        return out

    def changed(self):
        return [rel for rel in self.local_files() if self.sig.get(rel) != self._sig(rel)] + \
               [rel for rel in self.remote if not os.path.exists(os.path.join(self.dir, *rel.split("/")))]

    def push(self, force=False):
        """Save what changed to Drive. -> number of files sent."""
        if not self.ready:
            return 0
        with self.lock:
            sent = 0
            try:
                if self.folder is None:
                    self.folder = self.drive.path(SERVER_FOLDER)
                have = set(self.local_files())
                for rel in sorted(have):
                    sg = self._sig(rel)
                    if not force and self.sig.get(rel) == sg:
                        continue
                    p = os.path.join(self.dir, *rel.split("/"))
                    try:
                        data = db_snapshot(p) if rel.endswith(".db") else open(p, "rb").read()
                    except (OSError, sqlite3.Error):
                        continue
                    h = md5(data)
                    r = self.remote.get(rel)
                    if not r or r["md5"] != h:
                        j = self.drive.put(rel, data, self.folder, r["id"] if r else None)
                        self.remote[rel] = {"id": j["id"], "md5": j.get("md5Checksum") or h}
                        sent += 1
                    self.sig[rel] = sg
                for rel in [x for x in self.remote if x not in have]:
                    self.drive.delete(self.remote.pop(rel)["id"])
                    self.sig.pop(rel, None)
                self.last_push = time.time()
                self.pushed_at = time.strftime("%Y-%m-%d %H:%M:%S")
                self.last_error = ""
            except Exception as exc:                  # noqa: BLE001 - try again on the next round
                self.last_error = str(exc)[:300]
            return sent

    def adopt_late_saves(self):
        """During an update the old server saves its last changes AFTER this one has started. For the first minutes,
        take any newer file from Drive that this server has not changed itself."""
        if not self.ready or not self.folder:
            return 0
        n = 0
        with self.lock:
            for f in self.drive.children(self.folder):
                rel = f["name"]
                r = self.remote.get(rel)
                if f.get("mimeType") == FOLDER or ".." in rel.split("/") or not f.get("md5Checksum"):
                    continue
                if r and r["md5"] == f["md5Checksum"]:
                    continue
                if r and self.sig.get(rel) != self._sig(rel):
                    continue                                   # changed here too: keep ours
                p = os.path.join(self.dir, *rel.split("/"))
                os.makedirs(os.path.dirname(p), exist_ok=True)
                data = self.drive.get(f["id"])
                tmp = p + ".part"
                with open(tmp, "wb") as fh:
                    fh.write(data)
                if rel.endswith(".db"):
                    try:                                       # apply waiting changes, then nothing is left aside
                        con = sqlite3.connect(p, timeout=10)
                        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                        con.close()
                    except sqlite3.Error:
                        pass
                os.replace(tmp, p)
                self.remote[rel] = {"id": f["id"], "md5": f["md5Checksum"]}
                self.sig[rel] = self._sig(rel)
                n += 1
        return n

    def daily(self, make_zip):
        """One full dated copy a day in "Daily backups" (newest 14 kept)."""
        day = time.strftime("%Y-%m-%d")
        if not self.ready or self.daily_at == day:
            return
        try:
            fid = self.drive.path(DAILY_FOLDER)
            old = self.drive.children(fid)
            name = f"TOPS department {day}.zip"
            if not any(f["name"] == name for f in old):
                tmp = os.path.join(self.dir, "handover", "daily.zip")
                os.makedirs(os.path.dirname(tmp), exist_ok=True)
                make_zip(self.dir, tmp)
                with open(tmp, "rb") as fh:
                    self.drive.put(name, fh.read(), fid, mime="application/zip")
                os.remove(tmp)
                old = self.drive.children(fid)
            for f in sorted(old, key=lambda f: f["name"], reverse=True)[KEEP_DAILY:]:
                self.drive.delete(f["id"])
            self.daily_at = day
        except Exception as exc:                      # noqa: BLE001
            self.last_error = "Daily backup: " + str(exc)[:250]

    def loop(self, make_zip=None, every=10, quiet=20, most=90):
        """Watch the data folder: save to Drive 20 s after the last change (at most 90 s apart while busy)."""
        started = time.time()

        def run():
            while True:
                time.sleep(every)
                try:
                    if time.time() - started < 300:          # the first 5 minutes after an update
                        got = self.adopt_late_saves()
                        if got:
                            print(f"  took {got} newer file(s) saved by the old server", flush=True)
                    if self.changed():
                        if not self.last_change:
                            self.last_change = time.time()
                        first = self.last_change
                        if time.time() - first >= quiet or time.time() - self.last_push >= most:
                            self.push()
                            self.last_change = 0
                    if make_zip and time.strftime("%H") >= "02":
                        self.daily(make_zip)
                except Exception as exc:              # noqa: BLE001
                    self.last_error = str(exc)[:300]
        threading.Thread(target=run, daemon=True, name="drive-sync").start()


SERVER = None      # the ServerData of this server, when online


def state():
    s = SERVER
    if not s:
        return {"on": False}
    return {"on": True, "ready": s.ready, "pushed_at": s.pushed_at, "error": s.last_error,
            "waiting": len(s.changed()) if s.ready else 0, "files": len(s.remote), "daily": s.daily_at,
            "link": s.drive.link_of(s.folder) if s.folder else ""}


def zip_bytes(files):
    """{"name": bytes} -> zip bytes."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for k, v in files.items():
            z.writestr(k, v)
    return buf.getvalue()
