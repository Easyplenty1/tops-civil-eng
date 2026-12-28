"""Exam Questions — 📁 Saved work (v5.1).

Every saved paper, theory and CBT, in a folder tree of its own:

    📁 Saved work
       ├── 📝 Theory      (theory papers; make your own folders inside)
       └── 🖥 CBT         (CBT papers; make your own folders inside)

Each user has his own tree. A lecturer sees his own papers; the HOD, Examiner and Admin see every paper.
Files: preview, edit (the normal editor), rename, move, copy, download, delete (copies only).
Folders: new, rename, move, copy (with everything inside), delete (what was inside goes up one level).

A COPY is a real paper of its own (copy_of = the paper it came from): it opens in the same editor, but it is a
personal working file — it is never listed for the HOD / Examiner, never submitted and never collated.
"""
import json
import os
import re
import shutil

SCHEMA = """
CREATE TABLE IF NOT EXISTS exam_folders (
    id INTEGER PRIMARY KEY AUTOINCREMENT, owner_id INTEGER NOT NULL, parent_id INTEGER,
    name TEXT NOT NULL, kind TEXT NOT NULL, sys INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS exam_file_place (
    user_id INTEGER NOT NULL, kind TEXT NOT NULL, paper_id INTEGER NOT NULL, folder_id INTEGER,
    name TEXT NOT NULL DEFAULT '', PRIMARY KEY(user_id, kind, paper_id)
);
"""
KINDS = {"theory": ("exam_papers", "📝 Theory"), "cbt": ("cbt_papers", "🖥 CBT")}


def _allow_copies(con, table):
    """Old tables had UNIQUE(session, semester, code, cls): rebuild them so copies can exist; the rule now holds
    only for the real papers (copy_of IS NULL)."""
    cols = [r[1] for r in con.execute(f"PRAGMA table_info({table})")]
    sql = con.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()[0]
    if re.search(r",\s*UNIQUE\s*\(\s*session\s*,\s*semester\s*,\s*code\s*,\s*cls\s*\)", sql):
        new_sql = re.sub(r",\s*UNIQUE\s*\(\s*session\s*,\s*semester\s*,\s*code\s*,\s*cls\s*\)", "", sql)
        new_sql = re.sub(r"(?i)^CREATE TABLE\s+(IF NOT EXISTS\s+)?\"?" + table + "\"?", f"CREATE TABLE {table}_v51",
                         new_sql)
        con.execute("PRAGMA foreign_keys=OFF")
        con.execute(f"DROP TABLE IF EXISTS {table}_v51")
        con.execute(new_sql)
        cl = ", ".join(cols)
        con.execute(f"INSERT INTO {table}_v51({cl}) SELECT {cl} FROM {table}")
        con.execute(f"DROP TABLE {table}")
        con.execute(f"ALTER TABLE {table}_v51 RENAME TO {table}")
        cols = [r[1] for r in con.execute(f"PRAGMA table_info({table})")]
    if "copy_of" not in cols:
        con.execute(f"ALTER TABLE {table} ADD COLUMN copy_of INTEGER")
    con.execute(f"CREATE UNIQUE INDEX IF NOT EXISTS {table}_real ON {table}(session, semester, code, cls)"
                " WHERE copy_of IS NULL")
    con.commit()


def register(A):
    from flask import abort, flash, redirect, render_template, request, send_file, url_for

    app, db, now, log = A.app, A.db, A.now, A.log
    con = A.connect()
    con.executescript(SCHEMA)
    for t in ("exam_papers", "cbt_papers"):
        _allow_copies(con, t)
    con.close()
    dirs = {"theory": A.DeptPath("exam_papers"), "cbt": A.DeptPath("cbt_papers")}
    is_editor, level_text = A.exam_is_editor, A.exam_level_text

    # ------------------------------------------------------------ folders ----
    def tree_of(u):
        """The user's folders {id: row}; the root, Theory and CBT are made the first time."""
        rows = {r["id"]: dict(r) for r in db().execute("SELECT * FROM exam_folders WHERE owner_id=?", (u["id"],))}
        root = next((r for r in rows.values() if r["kind"] == "root"), None)
        changed = False
        if not root:
            rid = db().execute("INSERT INTO exam_folders(owner_id, parent_id, name, kind, sys, created_at)"
                               " VALUES(?,?,?,?,1,?)", (u["id"], None, "Saved work", "root", now())).lastrowid
            root = {"id": rid}
            changed = True
        for k, (_t, label) in KINDS.items():
            if not any(r["kind"] == k and r["sys"] for r in rows.values()):
                db().execute("INSERT INTO exam_folders(owner_id, parent_id, name, kind, sys, created_at)"
                             " VALUES(?,?,?,?,1,?)", (u["id"], root["id"], label.split(" ", 1)[1], k, now()))
                changed = True
        if changed:
            db().commit()
            rows = {r["id"]: dict(r) for r in db().execute("SELECT * FROM exam_folders WHERE owner_id=?", (u["id"],))}
        return rows

    def top(rows, kind):
        return next(r for r in rows.values() if r["kind"] == kind and r["sys"])

    def children(rows, fid):
        return sorted((r for r in rows.values() if r["parent_id"] == fid), key=lambda r: (not r["sys"], r["kind"] != "theory", r["name"].lower()))

    def descendants(rows, fid):
        out, todo = set(), [fid]
        while todo:
            x = todo.pop()
            for r in rows.values():
                if r["parent_id"] == x and r["id"] not in out:
                    out.add(r["id"])
                    todo.append(r["id"])
        return out

    def path_of(rows, fid):
        out = []
        while fid in rows:
            out.insert(0, rows[fid])
            fid = rows[fid]["parent_id"]
        return out

    def folder_label(rows, fid):
        return " › ".join(r["name"] for r in path_of(rows, fid)[1:])

    def flat(rows, kind):
        """[(folder, depth)] of one kind, in tree order — for the 'move / copy to' lists."""
        out = []

        def walk(fid, d):
            out.append((rows[fid], d))
            for c in children(rows, fid):
                walk(c["id"], d + 1)
        walk(top(rows, kind)["id"], 0)
        return out

    # -------------------------------------------------------------- files ----
    def papers_of(u, kind):
        """Papers this user sees: his own; the HOD / Examiner / Admin see every real paper (copies stay personal)."""
        t = KINDS[kind][0]
        q = f"SELECT p.*, us.full_name AS owner_name FROM {t} p JOIN users us ON us.id=p.owner_id"
        if u["role"] == "admin":
            rows = db().execute(q).fetchall()
        elif is_editor(u):
            rows = db().execute(q + " WHERE p.copy_of IS NULL OR p.owner_id=?", (u["id"],)).fetchall()
        else:
            rows = db().execute(q + " WHERE p.owner_id=?", (u["id"],)).fetchall()
        return [dict(r) for r in rows]

    def default_name(p):
        return f"{p['code']} — {p['session']} {p['semester']} Semester" + (" (copy)" if p.get("copy_of") else "")

    def placed(u, kind, rows):
        """{paper_id: (folder_id, name)}; a paper never filed sits in Theory / CBT."""
        home = top(rows, kind)["id"]
        pl = {r["paper_id"]: (r["folder_id"] if r["folder_id"] in rows else home, r["name"])
              for r in db().execute("SELECT * FROM exam_file_place WHERE user_id=? AND kind=?", (u["id"], kind))}
        return home, pl

    def put(u, kind, pid, folder_id, name=None):
        old = db().execute("SELECT name FROM exam_file_place WHERE user_id=? AND kind=? AND paper_id=?",
                           (u["id"], kind, pid)).fetchone()
        db().execute("INSERT OR REPLACE INTO exam_file_place(user_id, kind, paper_id, folder_id, name)"
                     " VALUES(?,?,?,?,?)", (u["id"], kind, pid, folder_id,
                                            name if name is not None else (old["name"] if old else "")))

    def paper(u, kind, pid):
        p = next((x for x in papers_of(u, kind) if x["id"] == pid), None)
        if not p:
            abort(404)
        return p

    def count_q(kind, p):
        if kind == "cbt":
            try:
                return len(json.loads(p["questions"] or "[]"))
            except ValueError:
                return 0
        return len(re.findall(r"(?m)^\s*(?:Q(?:uestion)?\s*)?\d{1,2}\s*[.):]", p.get("body") or ""))

    def copy_paper(u, kind, p):
        """A new paper of its own (copy_of = the source) with the drawings and the original upload."""
        t = KINDS[kind][0]
        cols = [r[1] for r in db().execute(f"PRAGMA table_info({t})") if r[1] != "id"]
        src = dict(db().execute(f"SELECT * FROM {t} WHERE id=?", (p["id"],)).fetchone())
        src.update(owner_id=u["id"], status="DRAFT", comment="", submitted_at=None, reviewed_by=None,
                   reviewed_at=None, created_at=now(), updated_at=now(), copy_of=src.get("copy_of") or p["id"])
        if "undo" in src:
            src["undo"] = None
        nid = db().execute(f"INSERT INTO {t}({', '.join(cols)}) VALUES({', '.join('?' * len(cols))})",
                           [src.get(c) for c in cols]).lastrowid
        a, b = os.path.join(dirs[kind], str(p["id"])), os.path.join(dirs[kind], str(nid))
        if os.path.isdir(a):
            shutil.copytree(a, b, ignore=shutil.ignore_patterns("pending"), dirs_exist_ok=True)
            if src.get("orig_path") and os.path.basename(src["orig_path"]):
                np_ = os.path.join(b, os.path.basename(src["orig_path"]))
                db().execute(f"UPDATE {t} SET orig_path=? WHERE id=?", (np_ if os.path.exists(np_) else None, nid))
        return nid

    def delete_copy(u, kind, p):
        t = KINDS[kind][0]
        db().execute(f"DELETE FROM {t} WHERE id=? AND copy_of IS NOT NULL", (p["id"],))
        db().execute("DELETE FROM exam_file_place WHERE kind=? AND paper_id=?", (kind, p["id"]))
        shutil.rmtree(os.path.join(dirs[kind], str(p["id"])), ignore_errors=True)

    def clean_name(s):
        return " ".join((s or "").replace("/", "-").replace("\\", "-").split())[:120]

    # -------------------------------------------------------------- pages ----
    @app.route("/exams/files")
    @A.login_required
    def exam_files():
        u = A.current_user()
        kind = request.args.get("kind") if request.args.get("kind") in KINDS else "theory"
        rows = tree_of(u)
        fid = int(request.args.get("f") or 0) if (request.args.get("f") or "").isdigit() else 0
        if fid not in rows or rows[fid]["kind"] != kind:
            fid = top(rows, kind)["id"]
        home, pl = placed(u, kind, rows)
        allp = papers_of(u, kind)
        qtxt = (request.args.get("q") or "").strip().lower()
        files = []
        for p in allp:
            f_id, nm = pl.get(p["id"], (home, ""))
            p["fname"] = nm or default_name(p)
            p["folder_id"] = f_id
            p["nq"] = count_q(kind, p)
            if qtxt:
                hay = f"{p['fname']} {p['code']} {p['title']} {p['session']} {p['cls']} {p['owner_name']}".lower()
                if qtxt not in hay:
                    continue
                p["where"] = folder_label(rows, f_id)
                files.append(p)
            elif f_id == fid:
                files.append(p)
        files.sort(key=lambda p: (p["fname"].lower(), p["session"]))
        counts = {}
        for k in KINDS:
            h2, pl2 = (home, pl) if k == kind else placed(u, k, rows)
            for p in (allp if k == kind else papers_of(u, k)):
                for r in path_of(rows, pl2.get(p["id"], (h2, ""))[0]):
                    counts[r["id"]] = counts.get(r["id"], 0) + 1
        totals = {}
        return render_template("exam_files.html", kind=kind, kinds=KINDS, rows=rows, fid=fid, cur=rows[fid],
                               crumbs=path_of(rows, fid), subs=children(rows, fid), files=files, counts=counts,
                               flat=flat(rows, kind), level_text=level_text, totals=totals, qtxt=qtxt,
                               tree=lambda f: children(rows, f), top_id=top(rows, kind)["id"], me=u)

    @app.route("/exams/files/preview/<kind>/<int:pid>")
    @A.login_required
    def exam_file_preview(kind, pid):
        if kind not in KINDS:
            abort(404)
        u = A.current_user()
        p = paper(u, kind, pid)
        rows = tree_of(u)
        home, pl = placed(u, kind, rows)
        f_id, nm = pl.get(pid, (home, ""))
        ctx = dict(kind=kind, p=p, fname=nm or default_name(p), folder=f_id, level_text=level_text)
        if kind == "theory":
            import examcore as E
            qs, notes, plan, ans = A.exam_build(p)
            return render_template("exam_file_preview.html", qs=qs, pl=plan, ans=ans, E=E, info=A.exam_info_of(p),
                                   notes=notes, fig_url=lambda n: url_for("exam_fig", pid=pid, n=n), **ctx)
        try:
            qs = json.loads(p["questions"] or "[]")
        except ValueError:
            qs = []
        import cbtcore as C
        return render_template("exam_file_preview.html", qs=qs, title_line=C.title_line(
            p["title"], level_text(p["cls"]), p["code"]), **ctx)

    @app.route("/exams/files/action", methods=["POST"])
    @A.login_required
    def exam_files_action():
        u = A.current_user()
        f = request.form
        kind = f.get("kind") if f.get("kind") in KINDS else "theory"
        rows = tree_of(u)
        here = int(f.get("here") or 0) if (f.get("here") or "").isdigit() else top(rows, kind)["id"]
        back = url_for("exam_files", kind=kind, f=here)
        act = f.get("act") or ""
        target = int(f.get("target") or 0) if (f.get("target") or "").isdigit() else 0
        file_ids = [int(x) for x in f.getlist("file") if x.isdigit()]
        fold_ids = [int(x) for x in f.getlist("folder") if x.isdigit() and int(x) in rows]
        home, pl = placed(u, kind, rows)

        def ok_target():
            if target not in rows or rows[target]["kind"] != kind:
                flash("Choose the folder to put them in.", "error")
                return False
            return True

        if act == "new_folder":
            name = clean_name(f.get("name"))
            if not name:
                flash("Type a name for the new folder.", "error")
                return redirect(back)
            parent = here if here in rows and rows[here]["kind"] == kind else top(rows, kind)["id"]
            if any(r["name"].lower() == name.lower() for r in children(rows, parent)):
                flash(f"There is already a folder named “{name}” here.", "warn")
                return redirect(back)
            nid = db().execute("INSERT INTO exam_folders(owner_id, parent_id, name, kind, sys, created_at)"
                               " VALUES(?,?,?,?,0,?)", (u["id"], parent, name, kind, now())).lastrowid
            db().commit()
            flash(f"📁 Folder “{name}” made.", "ok")
            return redirect(url_for("exam_files", kind=kind, f=nid))

        if act == "rename_folder":
            fid = int(f.get("id") or 0) if (f.get("id") or "").isdigit() else 0
            name = clean_name(f.get("name"))
            if fid not in rows or rows[fid]["kind"] == "root" or not name:
                flash("Type the new folder name.", "error")
                return redirect(back)
            if any(r["name"].lower() == name.lower() and r["id"] != fid for r in children(rows, rows[fid]["parent_id"])):
                flash(f"There is already a folder named “{name}” there.", "warn")
                return redirect(back)
            db().execute("UPDATE exam_folders SET name=? WHERE id=?", (name, fid))
            db().commit()
            flash(f"Folder renamed to “{name}”.", "ok")
            return redirect(back)

        if act == "rename_file":
            pid = int(f.get("id") or 0) if (f.get("id") or "").isdigit() else 0
            p = paper(u, kind, pid)
            name = clean_name(f.get("name"))
            put(u, kind, pid, pl.get(pid, (home, ""))[0], name)
            db().commit()
            flash(f"Renamed to “{name or default_name(p)}”.", "ok")
            return redirect(back)

        if not file_ids and not fold_ids:
            flash("Tick the files or folders first.", "warn")
            return redirect(back)

        if act == "move":
            if not ok_target():
                return redirect(back)
            moved = 0
            for pid in file_ids:
                paper(u, kind, pid)
                put(u, kind, pid, target)
                moved += 1
            for fid in fold_ids:
                r = rows[fid]
                if r["sys"] or r["kind"] != kind:
                    flash(f"“{r['name']}” is a main folder — it stays where it is.", "warn")
                    continue
                if target == fid or target in descendants(rows, fid):
                    flash(f"“{r['name']}” cannot go inside itself.", "warn")
                    continue
                db().execute("UPDATE exam_folders SET parent_id=? WHERE id=?", (target, fid))
                moved += 1
            db().commit()
            if moved:
                flash(f"Moved {moved} item{'s' if moved != 1 else ''} to “{folder_label(rows, target)}”.", "ok")
            log("saved work moved", detail=f"{kind} {moved} item(s)")
            return redirect(url_for("exam_files", kind=kind, f=target))

        if act == "copy":
            if not ok_target():
                return redirect(back)
            made = 0
            for pid in file_ids:
                p = paper(u, kind, pid)
                nid = copy_paper(u, kind, p)
                put(u, kind, nid, target, (pl.get(pid, (0, ""))[1] or default_name(p).replace(" (copy)", "")) + " (copy)")
                made += 1

            def copy_tree(fid, into):
                nonlocal made
                r = rows[fid]
                name = r["name"] + (" (copy)" if into == r["parent_id"] else "")
                nid = db().execute("INSERT INTO exam_folders(owner_id, parent_id, name, kind, sys, created_at)"
                                   " VALUES(?,?,?,?,0,?)", (u["id"], into, name, kind, now())).lastrowid
                for p in papers_of(u, kind):
                    f_id, nm = pl.get(p["id"], (home, ""))
                    if f_id == fid:
                        c = copy_paper(u, kind, p)
                        put(u, kind, c, nid, nm or default_name(p))
                        made += 1
                for ch in children(rows, fid):
                    copy_tree(ch["id"], nid)
                return nid

            for fid in fold_ids:
                if rows[fid]["kind"] != kind:
                    continue
                if target == fid or target in descendants(rows, fid):
                    flash(f"“{rows[fid]['name']}” cannot be copied inside itself.", "warn")
                    continue
                copy_tree(fid, target)
            db().commit()
            flash(f"Copied — {made} file{'s' if made != 1 else ''} now in “{folder_label(rows, target)}”. "
                  "Copies are your own working files: change them freely.", "ok")
            log("saved work copied", detail=f"{kind} {made} file(s)")
            return redirect(url_for("exam_files", kind=kind, f=target))

        if act == "delete":
            gone, kept = 0, 0
            for pid in file_ids:
                p = paper(u, kind, pid)
                if p.get("copy_of") and (p["owner_id"] == u["id"] or u["role"] == "admin"):
                    delete_copy(u, kind, p)
                    gone += 1
                else:
                    kept += 1
            for fid in fold_ids:
                r = rows[fid]
                if r["sys"]:
                    flash(f"“{r['name']}” is a main folder — it cannot be deleted.", "warn")
                    continue
                db().execute("UPDATE exam_folders SET parent_id=? WHERE parent_id=?", (r["parent_id"], fid))
                db().execute("UPDATE exam_file_place SET folder_id=? WHERE user_id=? AND folder_id=?",
                             (r["parent_id"], u["id"], fid))
                db().execute("DELETE FROM exam_folders WHERE id=?", (fid,))
                gone += 1
            db().commit()
            if gone:
                flash(f"Deleted {gone} item{'s' if gone != 1 else ''}. What was inside a deleted folder moved up "
                      "one level — no paper is lost.", "ok")
            if kept:
                flash(f"{kept} file{'s' if kept != 1 else ''} not deleted: only copies can be deleted here — the "
                      "real paper of a course stays (move it into any folder instead).", "warn")
            log("saved work deleted", detail=f"{kind} {gone} item(s)")
            return redirect(back)

        flash("Choose what to do.", "warn")
        return redirect(back)

    @app.route("/exams/files/download/<kind>/<int:pid>")
    @A.login_required
    def exam_file_download(kind, pid):
        """Download under the name the file has in Saved work."""
        if kind not in KINDS:
            abort(404)
        u = A.current_user()
        p = paper(u, kind, pid)
        fmt = request.args.get("fmt") or ("xlsx" if kind == "cbt" else "pdf")
        if kind == "cbt":
            return redirect(url_for("cbt_export", pid=pid, fmt="xlsx"))
        what = request.args.get("what") if request.args.get("what") in ("paper", "guide") else "paper"
        return redirect(url_for("exam_export", pid=pid, what=what, fmt=fmt if fmt in ("pdf", "docx", "xlsx") else "pdf"))
