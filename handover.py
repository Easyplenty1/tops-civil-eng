"""3.0 Dec: 🔁 the whole department handed over between the PC and the phone that works as the PC (and back).
One master at a time: every database (a safe copy taken while the app runs) and every file goes across."""
import os
import shutil
import sqlite3
import time
import zipfile

SKIP_DIRS = {"auto_backups", "handover", "__pycache__"}


def make_zip(data_dir, out_path):
    """Every database (a safe copy made while the app runs) and every file of the department -> a zip."""
    tmp = out_path + ".part"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=5) as z:
        for root, dirs, files in os.walk(data_dir):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for f in files:
                p = os.path.join(root, f)
                rel = os.path.relpath(p, data_dir).replace(os.sep, "/")
                if f.endswith(("-wal", "-shm", "-journal", ".part")):
                    continue
                if f.endswith(".db"):
                    copy = p + ".hand"
                    src = sqlite3.connect(p)
                    dst = sqlite3.connect(copy)
                    src.backup(dst)
                    dst.close()
                    src.close()
                    z.write(copy, rel)
                    os.remove(copy)
                else:
                    z.write(p, rel)
        z.writestr("TOPS_HANDOVER.txt", "TOPS Result Web department handover " + time.strftime("%Y-%m-%d %H:%M:%S"))
    os.replace(tmp, out_path)
    return out_path


def restore_zip(data_dir, zip_path):
    """Put a handover zip in place: databases are written into the live ones (safe while the app runs), files are
    copied over. A copy of what was here before is kept first in auto_backups."""
    with zipfile.ZipFile(zip_path) as z:
        if "TOPS_HANDOVER.txt" not in z.namelist():
            return "That is not a TOPS department handover file."
        keep = os.path.join(data_dir, "auto_backups")
        os.makedirs(keep, exist_ok=True)
        if any(n.endswith(".db") for n in os.listdir(data_dir) if os.path.isfile(os.path.join(data_dir, n))):
            make_zip(data_dir, os.path.join(keep, time.strftime("before_handover_%Y%m%d_%H%M%S.zip")))
        tmpdir = os.path.join(data_dir, "handover", "in")
        shutil.rmtree(tmpdir, ignore_errors=True)
        os.makedirs(tmpdir)
        z.extractall(tmpdir)
    for root, dirs, files in os.walk(tmpdir):
        for f in files:
            if f == "TOPS_HANDOVER.txt":
                continue
            src = os.path.join(root, f)
            rel = os.path.relpath(src, tmpdir)
            dst = os.path.join(data_dir, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if f.endswith(".db") and os.path.exists(dst):
                a = sqlite3.connect(src)
                b = sqlite3.connect(dst)
                a.backup(b)
                b.close()
                a.close()
            else:
                shutil.copyfile(src, dst)
    shutil.rmtree(tmpdir, ignore_errors=True)
    return ""
