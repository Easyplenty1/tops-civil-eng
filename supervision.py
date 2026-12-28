"""PROJECT SUPERVISION (v3.2 stage 4).

Session by session. Each entry is a GROUP of 1+ students (1 = individual project) with 1-2 supervisors
from the Lecturers list. HOD / Admin / Examiner import the department's Word document or build the
groups by hand, then Publish; lecturers see and print it, and see "My project students".
The HOD appoints the Project Coordinator here (used for topics in stage 5).
"""
import json
import os
import re

import projcore
from allocation import EDITORS

SCHEMA = """
CREATE TABLE IF NOT EXISTS proj_meta (
    session TEXT PRIMARY KEY, status TEXT NOT NULL DEFAULT 'DRAFT', hod_name TEXT NOT NULL DEFAULT '',
    notice TEXT NOT NULL DEFAULT '', coordinator_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    published_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS proj_groups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session TEXT NOT NULL, programme TEXT NOT NULL, mode TEXT NOT NULL DEFAULT 'Full Time',
    remark TEXT NOT NULL DEFAULT '', pos INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS proj_supervisors (
    group_id INTEGER NOT NULL REFERENCES proj_groups(id) ON DELETE CASCADE,
    staff_id INTEGER NOT NULL REFERENCES staff(id) ON DELETE CASCADE,
    PRIMARY KEY (group_id, staff_id)
);
CREATE TABLE IF NOT EXISTS proj_members (
    group_id INTEGER NOT NULL REFERENCES proj_groups(id) ON DELETE CASCADE,
    matric TEXT NOT NULL, pos INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (group_id, matric)
);
"""
DEFAULT_NOTICE = ("Supervisors are to meet their students at least once every two weeks and keep a record of each "
                  "meeting. Project topics are sent through the app to the Project Coordinator.")


def register(A):
    from flask import abort, flash, redirect, render_template, request, send_file, url_for

    app, db, now, log = A.app, A.db, A.now, A.log
    con = A.connect()
    con.executescript(SCHEMA)
    # v5.3: the Project Coordinator is now an account role — the last coordinator appointed becomes it
    if not con.execute("SELECT 1 FROM users WHERE role='coordinator'").fetchone():
        r = con.execute("SELECT m.coordinator_id FROM proj_meta m JOIN users u ON u.id=m.coordinator_id"
                        " WHERE u.role='lecturer' ORDER BY m.session DESC LIMIT 1").fetchone()
        if r:
            con.execute("UPDATE users SET role='coordinator' WHERE id=?", (r[0],))
    con.commit()
    con.close()

    def is_editor():
        u = A.current_user()
        return bool(u) and u["role"] in EDITORS

    def need_editor():
        if not is_editor():
            abort(403)

    def default_session():
        r = db().execute("SELECT session FROM proj_meta ORDER BY session DESC LIMIT 1").fetchone() or \
            db().execute("SELECT session FROM alloc_meta ORDER BY session DESC LIMIT 1").fetchone()
        if r:
            return r[0]
        from datetime import datetime
        y = datetime.now().year if datetime.now().month >= 9 else datetime.now().year - 1
        return f"{y}/{y + 1}"

    def pick():
        return (request.values.get("session") or "").strip() or default_session()

    def meta_of(session):
        r = db().execute("SELECT m.*, u.full_name AS coord_name FROM proj_meta m LEFT JOIN users u"
                         " ON u.id=m.coordinator_id WHERE session=?", (session,)).fetchone()
        if r:
            m = dict(r)
        else:
            hod = db().execute("SELECT full_name FROM users WHERE role='hod' ORDER BY id LIMIT 1").fetchone()
            m = {"session": session, "status": "DRAFT", "hod_name": hod[0] if hod else "", "notice": DEFAULT_NOTICE,
                 "coordinator_id": None, "coord_name": None, "published_at": None, "new": True}
        cid = A.coordinator_id(session)                      # v5.3: the Project Coordinator account
        if cid and cid != m.get("coordinator_id"):
            m["coordinator_id"] = cid
            m["coord_name"] = db().execute("SELECT full_name FROM users WHERE id=?", (cid,)).fetchone()[0]
        return m

    def save_meta(m):
        db().execute("INSERT INTO proj_meta(session, status, hod_name, notice, coordinator_id, published_at, updated_at)"
                     " VALUES(?,?,?,?,?,?,?) ON CONFLICT(session) DO UPDATE SET status=excluded.status,"
                     " hod_name=excluded.hod_name, notice=excluded.notice, coordinator_id=excluded.coordinator_id,"
                     " published_at=excluded.published_at, updated_at=excluded.updated_at",
                     (m["session"], m.get("status", "DRAFT"), m.get("hod_name", ""), m.get("notice", ""),
                      m.get("coordinator_id"), m.get("published_at"), now()))

    def names_for(matrics):
        out = {}
        if not matrics:
            return out
        ms = list(matrics)
        for i in range(0, len(ms), 500):
            part = ms[i:i + 500]
            ph = ",".join("?" * len(part))
            for r in db().execute(f"SELECT matric, name FROM scores WHERE matric IN ({ph}) AND name<>''"
                                  " ORDER BY id", part):
                out[r["matric"]] = r["name"]
            try:
                for r in db().execute(f"SELECT matric, name FROM register WHERE matric IN ({ph}) AND name<>''", part):
                    out[r["matric"]] = r["name"]           # the Student Register wins
            except Exception:                              # noqa: BLE001
                pass
        return out

    def groups_of(session):
        gs = [dict(r) for r in db().execute("SELECT * FROM proj_groups WHERE session=? ORDER BY programme DESC,"
                                            " mode, pos, id", (session,))]
        sup = {}
        for r in db().execute("SELECT ps.group_id, s.id, s.name, s.user_id FROM proj_supervisors ps JOIN staff s"
                              " ON s.id=ps.staff_id JOIN proj_groups g ON g.id=ps.group_id WHERE g.session=?"
                              " ORDER BY s.pos, s.id", (session,)):
            sup.setdefault(r["group_id"], []).append(dict(r))
        mem = {}
        for r in db().execute("SELECT m.* FROM proj_members m JOIN proj_groups g ON g.id=m.group_id WHERE g.session=?"
                              " ORDER BY m.pos, m.matric", (session,)):
            mem.setdefault(r["group_id"], []).append(r["matric"])
        n = {"HND": 0, "ND": 0}
        for g in gs:
            g["sup"] = sup.get(g["id"], [])
            g["supervisors"] = [x["name"] for x in g["sup"]]
            g["matrics"] = mem.get(g["id"], [])
            n[g["programme"]] = n.get(g["programme"], 0) + 1
            g["no"] = n[g["programme"]]
            g["individual"] = len(g["matrics"]) == 1
        return gs

    def staff_list():
        return db().execute("SELECT * FROM staff WHERE active=1 ORDER BY pos, id").fetchall()

    def match_staff(name):
        for s in db().execute("SELECT id, name FROM staff ORDER BY active DESC, pos, id"):
            if projcore.same_person(s["name"], name):
                return s["id"]
        return None

    def import_path():
        os.makedirs(os.path.join(A.DATA_DIR, "uploads"), exist_ok=True)
        return os.path.join(A.DATA_DIR, "uploads", f"proj_import_{A.current_user()['id']}.json")

    def duplicates(gs):
        seen, dup = {}, {}
        for g in gs:
            for m in g["matrics"]:
                if m in seen:
                    dup.setdefault(m, [seen[m]]).append(g)
                else:
                    seen[m] = g
        return dup

    def pending_import():
        if not is_editor() or not os.path.exists(import_path()):
            return None
        try:
            with open(import_path(), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    A.default_proj_session = default_session
    app.add_template_global(lambda: bool(A.current_user()) and (A.current_user()["role"] in ("admin", "hod") or bool(
        A.current_user()["role"] == "coordinator" or
        db().execute("SELECT 1 FROM proj_meta WHERE coordinator_id=?", (A.current_user()["id"],)).fetchone())),
        "sees_topics")
    A.proj_groups_of = groups_of
    A.proj_meta_of = meta_of
    A.proj_names_for = names_for

    # ------------------------------------------------------------- page ------
    @app.route("/projects")
    @A.login_required
    def projects():
        u = A.current_user()
        session = pick()
        meta = meta_of(session)
        visible = is_editor() or meta["status"] == "PUBLISHED"
        allg = groups_of(session)
        gs = allg if visible else []
        names = names_for({m for g in gs for m in g["matrics"]})
        view = request.args.get("view") or ("summary" if visible else "mine")
        my = [r["id"] for r in db().execute("SELECT id FROM staff WHERE user_id=?", (u["id"],))]
        pst = A.proj_status_of(session) if hasattr(A, "proj_status_of") else {}
        # own students; before Publish only those allocated to him to accept / reject
        mine = [g for g in allg if any(x["id"] in my for x in g["sup"]) and (visible or g["id"] in pst)]
        names.update(names_for({m for g in mine for m in g["matrics"]}))
        summ = {}
        for g in gs:
            for sp in g["supervisors"] or ["(no supervisor yet)"]:
                v = summ.setdefault(sp, {"HND": [0, 0], "ND": [0, 0]})
                v[g["programme"]][0] += 1
                v[g["programme"]][1] += len(g["matrics"])
        sessions = sorted({r[0] for r in db().execute("SELECT session FROM proj_meta UNION SELECT session FROM alloc_meta")}
                          | {session}, reverse=True)
        users = db().execute("SELECT id, full_name, username, role FROM users"
                                        + ("" if A.current_user()["role"] == "admin" else " WHERE role<>'admin'") + " ORDER BY full_name").fetchall()
        tp = A.topics_of(session) if hasattr(A, "topics_of") else {}
        return render_template("projects.html", session=session, meta=meta, groups=gs, names=names, view=view, tp=tp,
                               retry=request.args.get("retry", type=int),
                               editor=is_editor(), visible=visible, mine=mine, summ=summ, sessions=sessions,
                               staff=staff_list(), dup=duplicates(gs), users=users, my_ids=my,
                               pending=pending_import(), pst=pst)

    @app.route("/projects/import", methods=["POST"])
    @A.login_required
    def projects_import():
        need_editor()
        file = request.files.get("file")
        if not file or not file.filename.lower().endswith(".docx"):
            flash("Choose the project supervision Word document (.docx).", "error")
            return redirect(url_for("projects"))
        try:
            info = projcore.parse_docx(file.read())
        except Exception as exc:                          # noqa: BLE001
            flash(f"Could not read that document: {exc}", "error")
            return redirect(url_for("projects"))
        if not info["groups"]:
            flash("No students / supervisors were found in that document.", "error")
            return redirect(url_for("projects"))
        info["session"] = request.form.get("session") or info["session"] or pick()
        info["file"] = file.filename
        names = sorted({s for g in info["groups"] for s in g["supervisors"]})
        info["map"] = {n: match_staff(n) for n in names}
        with open(import_path(), "w", encoding="utf-8") as f:
            json.dump(info, f)
        flash(f"Read {len(info['groups'])} project groups ({sum(len(g['matrics']) for g in info['groups'])} students)."
              " Now confirm who each supervisor is, then press Import.", "ok")
        return redirect(url_for("projects", session=info["session"], view="import"))

    @app.route("/projects/import/confirm", methods=["POST"])
    @A.login_required
    def projects_import_confirm():
        need_editor()
        if not os.path.exists(import_path()):
            flash("Nothing waiting to be imported.", "warn")
            return redirect(url_for("projects"))
        info = json.load(open(import_path(), encoding="utf-8"))
        session = info["session"]
        if request.form.get("action") == "cancel":
            os.remove(import_path())
            flash("Import cancelled.", "warn")
            return redirect(url_for("projects", session=session))
        f = request.form
        mp = {}
        for i, n in enumerate(sorted(info["map"])):
            v = f.get(f"map_{i}", "")
            if v == "new":
                mp[n] = db().execute(
                    "INSERT INTO staff(name, designation, pos, created_at) VALUES(?,?,?,?)",
                    (n, "", (db().execute("SELECT MAX(pos) FROM staff").fetchone()[0] or 0) + 1, now())).lastrowid
            elif v.isdigit():
                mp[n] = int(v)
        con = db()
        con.execute("DELETE FROM proj_groups WHERE session=?", (session,))
        for pos, g in enumerate(info["groups"]):
            gid = con.execute("INSERT INTO proj_groups(session, programme, mode, remark, pos) VALUES(?,?,?,?,?)",
                              (session, g["programme"], g["mode"], g.get("remark", ""), pos)).lastrowid
            for s in g["supervisors"]:
                if mp.get(s):
                    con.execute("INSERT OR IGNORE INTO proj_supervisors VALUES(?,?)", (gid, mp[s]))
            for j, m in enumerate(g["matrics"]):
                con.execute("INSERT OR IGNORE INTO proj_members(group_id, matric, pos) VALUES(?,?,?)", (gid, m, j))
        meta = meta_of(session)
        save_meta(meta)
        log("project supervision import", detail=f"{info.get('file')}: {len(info['groups'])} groups")
        con.commit()
        os.remove(import_path())
        flash(f"Imported {len(info['groups'])} project groups for {session}. Check, correct, then Publish.", "ok")
        return redirect(url_for("projects", session=session, view="edit"))

    @app.route("/projects/save", methods=["POST"])
    @A.login_required
    def projects_save():
        need_editor()
        session = pick()
        f = request.form
        con = db()
        for g in groups_of(session):
            k = str(g["id"])
            if f.get(f"del_{k}"):
                con.execute("DELETE FROM proj_groups WHERE id=?", (g["id"],))
                continue
            if f"m_{k}" not in f:
                continue
            mats = projcore.expand(f.get(f"m_{k}", ""))
            con.execute("UPDATE proj_groups SET mode=?, remark=?, programme=? WHERE id=?",
                        (f.get(f"mode_{k}", g["mode"]), " ".join(f.get(f"r_{k}", "").split()),
                         f.get(f"prog_{k}") if f.get(f"prog_{k}") in ("ND", "HND") else g["programme"], g["id"]))
            con.execute("DELETE FROM proj_supervisors WHERE group_id=?", (g["id"],))
            for sk in ("s1", "s2"):
                if (f.get(f"{sk}_{k}") or "").isdigit():
                    con.execute("INSERT OR IGNORE INTO proj_supervisors VALUES(?,?)", (g["id"], int(f.get(f"{sk}_{k}"))))
            con.execute("DELETE FROM proj_members WHERE group_id=?", (g["id"],))
            for j, m in enumerate(mats):
                con.execute("INSERT OR IGNORE INTO proj_members(group_id, matric, pos) VALUES(?,?,?)", (g["id"], m, j))
            if not mats:
                con.execute("DELETE FROM proj_groups WHERE id=?", (g["id"],))
        # new groups
        n_new = 0
        for i in range(8):
            mats = projcore.expand(f.get(f"nm_{i}", ""))
            if not mats:
                continue
            prog = f.get(f"nprog_{i}") or "ND"
            split = f.get(f"nind_{i}") == "1"
            for chunk in ([[m] for m in mats] if split else [mats]):
                pos = (con.execute("SELECT MAX(pos) FROM proj_groups WHERE session=?", (session,)).fetchone()[0] or 0) + 1
                gid = con.execute("INSERT INTO proj_groups(session, programme, mode, remark, pos) VALUES(?,?,?,?,?)",
                                  (session, prog, f.get(f"nmode_{i}") or projcore.mode_of(chunk[0]), "", pos)).lastrowid
                for sk in ("ns1", "ns2"):
                    if (f.get(f"{sk}_{i}") or "").isdigit():
                        con.execute("INSERT OR IGNORE INTO proj_supervisors VALUES(?,?)", (gid, int(f.get(f"{sk}_{i}"))))
                for j, m in enumerate(chunk):
                    con.execute("INSERT INTO proj_members(group_id, matric, pos) VALUES(?,?,?)", (gid, m, j))
                n_new += 1
        meta = meta_of(session)
        meta["hod_name"] = " ".join(f.get("hod_name", meta["hod_name"]).split())
        meta["notice"] = f.get("notice", meta["notice"]).strip()
        save_meta(meta)
        con.commit()
        dup = duplicates(groups_of(session))
        if dup:
            flash("Saved — but these students are in more than one group: " + ", ".join(sorted(dup)), "warn")
        else:
            flash("Saved." + (f" {n_new} new group(s) added." if n_new else ""), "ok")
        return redirect(url_for("projects", session=session, view="edit"))

    @app.route("/projects/meta", methods=["POST"])
    @A.login_required
    def projects_meta():
        need_editor()
        session = pick()
        m = meta_of(session)
        act = request.form.get("action")
        u = A.current_user()
        if act == "publish":
            if not groups_of(session):
                flash("Nothing to publish yet.", "error")
                return redirect(url_for("projects", session=session))
            m["status"], m["published_at"] = "PUBLISHED", now()
            flash("Published — every lecturer can now see the supervision list and their own project students.", "ok")
        elif act == "unpublish":
            m["status"] = "DRAFT"
            flash("Taken back to draft.", "warn")
        elif act == "coordinator":
            if u["role"] not in ("hod", "admin"):
                abort(403)                       # the HOD appoints the coordinator (Admin can too)
            v = request.form.get("coordinator_id", "")
            if v.isdigit() and db().execute("SELECT 1 FROM users WHERE id=? AND role IN ('lecturer','coordinator')",
                                            (int(v),)).fetchone():
                moved = A.give_role(int(v), "coordinator")        # v5.3: one Project Coordinator account
                m["coordinator_id"] = int(v)
                flash("Project Coordinator saved." + (f" {moved} is now a Lecturer (only one coordinator)." if moved else ""), "ok")
            else:
                for r in db().execute("SELECT id FROM users WHERE role='coordinator'").fetchall():
                    A.give_role(r[0], "lecturer")
                m["coordinator_id"] = None
                flash("Project Coordinator removed.", "ok")
        save_meta(m)
        log("projects " + (act or ""), detail=session)
        db().commit()
        return redirect(url_for("projects", session=session))

    @app.route("/projects/export.<fmt>")
    @A.login_required
    def projects_export(fmt):
        if fmt not in ("pdf", "docx", "xlsx"):
            abort(404)
        session = pick()
        meta = meta_of(session)
        if not is_editor() and meta["status"] != "PUBLISHED":
            abort(403)
        gs = groups_of(session)
        if not gs:
            flash("Nothing to print yet.", "warn")
            return redirect(url_for("projects", session=session))
        names = names_for({m for g in gs for m in g["matrics"]})
        meta["coordinator"] = meta.get("coord_name") or ""
        inst, dept = A.setting("institution"), A.setting("department")
        if fmt == "pdf":
            buf = projcore.build_pdf(meta, gs, names, inst, dept, A.logo_file())
        elif fmt == "docx":
            buf = projcore.build_docx(meta, gs, names, inst, dept, A.logo_file())
        else:
            buf = projcore.build_xlsx(meta, gs, names, inst, dept)
        return send_file(buf, as_attachment=True, mimetype=A.MIME[fmt],
                         download_name=f"Project_Supervision_{session.replace('/', '-')}.{fmt}")
