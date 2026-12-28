"""PROJECT ALLOCATION FROM STUDENT RECORDS (v3.6).

The Project Coordinator (or HOD / Admin / Examiner) takes the students of the year before the
final year — from the results of HND I / ND I (Second Semester by default), from the Student
Register, or from a typed list — and shares them among the lecturers they tick:

  * failed students are included; a student who is ABS in BOTH semesters of that year is left out;
  * rerunners are included only when they have not passed a project before;
  * students are ordered by their results (best first, by that year's GPA), by matric or at random,
    then dealt like cards 1-1, 2-2 or 3-3 in "snake" order (1 -> n, then n -> 1 ...) so the good
    students do not all go to one lecturer.

The coordinator sees the totals first, then presses Start. Every student starts as an individual
project, waiting for the lecturer: the LECTURER accepts (and decides any groups) or rejects with a
reason; a rejected project goes to the coordinator, who gives it to another lecturer.
"""
import json
import os
import random
import re

import projcore
import stage3
from allocation import EDITORS

SCHEMA = """
CREATE TABLE IF NOT EXISTS proj_assign (
    group_id INTEGER PRIMARY KEY REFERENCES proj_groups(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'pending',          -- pending | accepted | rejected
    reason TEXT NOT NULL DEFAULT '', rejected_by INTEGER, decided_at TEXT, batch TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS proj_rejects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    group_id INTEGER, matrics TEXT NOT NULL DEFAULT '', staff_id INTEGER, staff_name TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT '', at TEXT NOT NULL, session TEXT NOT NULL DEFAULT '',
    reassigned_to TEXT NOT NULL DEFAULT ''
);
"""
PROJECT_RE = re.compile(r"\bproject\b", re.I)


def deal(students, lecturers, batch=1, snake=True):
    """students: ordered list; lecturers: list of ids. -> {lecturer: [students]}.
    Gives each lecturer `batch` students per round; the last, short round goes one by one so the
    numbers stay as even as possible. Snake: every other round runs from the last lecturer back."""
    out = {x: [] for x in lecturers}
    if not lecturers:
        return out
    n, i, rnd = len(lecturers), 0, 0
    batch = max(1, int(batch or 1))
    while i < len(students):
        order = lecturers if (not snake or rnd % 2 == 0) else list(reversed(lecturers))
        left = len(students) - i
        b = batch if left >= batch * n else 1
        for lec in order:
            take = students[i:i + b]
            out[lec] += take
            i += len(take)
            if i >= len(students):
                break
        rnd += 1
    return out


def prev_session(s):
    try:
        y = int(s[:4])
        return f"{y - 1}/{y}"
    except (TypeError, ValueError):
        return s


def register(A):
    from flask import abort, flash, redirect, render_template, request, url_for

    app, db, now, log = A.app, A.db, A.now, A.log
    con = A.connect()
    con.executescript(SCHEMA)
    con.commit()
    con.close()

    def coordinator_of(session):
        return A.coordinator_id(session)                    # v5.3: the Project Coordinator account

    def can_alloc(session, u=None):
        u = u or A.current_user()
        return bool(u) and (u["role"] in EDITORS or coordinator_of(session) == u["id"])

    def my_staff_ids(u):
        return [r["id"] for r in db().execute("SELECT id FROM staff WHERE user_id=?", (u["id"],))]

    def status_of(session):
        return {r["group_id"]: dict(r) for r in db().execute(
            "SELECT a.* FROM proj_assign a JOIN proj_groups g ON g.id=a.group_id WHERE g.session=?", (session,))}

    def rejected_count(session):
        return db().execute("SELECT COUNT(*) FROM proj_assign a JOIN proj_groups g ON g.id=a.group_id"
                            " WHERE g.session=? AND a.status='rejected'", (session,)).fetchone()[0]

    A.proj_status_of = status_of
    A.proj_can_alloc = can_alloc
    app.add_template_global(lambda s: can_alloc(s), "proj_can_alloc")
    app.add_template_global(rejected_count, "proj_rejected_count")

    def plan_path():
        os.makedirs(os.path.join(A.DATA_DIR, "uploads"), exist_ok=True)
        return os.path.join(A.DATA_DIR, "uploads", f"proj_alloc_{A.current_user()['id']}.json")

    # ----------------------------------------------------------- students ----
    def year_records(src_session, level):
        """{matric: {name, scored, rows, gpa, units}} over BOTH semesters of that level / session."""
        rec = {}
        for s in db().execute("SELECT id, units, semester FROM sheets WHERE session=? AND level=?", (src_session, level)):
            for r in db().execute("SELECT matric, name, total, gp, no_att FROM scores WHERE sheet_id=?", (s["id"],)):
                m = (r["matric"] or "").strip().upper()
                if not m:
                    continue
                d = rec.setdefault(m, {"name": "", "rows": 0, "scored": 0, "cp": 0.0, "units": 0,
                                       "sems": set(), "scored_sems": set()})
                d["name"] = d["name"] or r["name"]
                d["rows"] += 1
                d["sems"].add(s["semester"])
                if r["total"] is not None and not r["no_att"]:
                    d["scored"] += 1
                    d["scored_sems"].add(s["semester"])
                    d["cp"] += (s["units"] or 0) * (r["gp"] or 0)
                    d["units"] += s["units"] or 0
        for d in rec.values():
            d["gpa"] = round(d["cp"] / d["units"], 2) if d["units"] else 0.0
        return rec

    def passed_project(matrics):
        out = set()
        ms = list(matrics)
        for i in range(0, len(ms), 400):
            part = ms[i:i + 400]
            ph = ",".join("?" * len(part))
            for r in db().execute(f"SELECT sc.matric, s.course_title, s.course_code, sc.grade, sc.total FROM scores sc"
                                  f" JOIN sheets s ON s.id=sc.sheet_id WHERE sc.matric IN ({ph})", part):
                if PROJECT_RE.search(r["course_title"] or "") and r["total"] is not None and r["grade"] not in ("F", ""):
                    out.add(r["matric"])
        return out

    def build_plan(f):
        target = (f.get("session") or "").strip() or A.default_proj_session()
        src = f.get("source") or "results"
        level = f.get("level") if f.get("level") in ("HND I", "ND I") else "HND I"
        prog = level.split()[0]
        src_session = (f.get("src_session") or "").strip() or prev_session(target)
        sem = f.get("semester") if f.get("semester") in ("First", "Second", "Both") else "Second"
        rec = year_records(src_session, level)
        names = {}
        cands, notes = [], []
        if src == "results":
            sems = ("First", "Second") if sem == "Both" else (sem,)
            for m, d in rec.items():
                if d["sems"] & set(sems):
                    cands.append(m)
                    names[m] = d["name"]
            if not cands:
                notes.append(f"No {level} results of the {sem.lower()} semester{'s' if sem == 'Both' else ''}"
                             f" {src_session} were found.")
        elif src == "register":
            rows = db().execute("SELECT * FROM register").fetchall()
            for r, lv, info in stage3.classify(rows, src_session):
                if info["key"] == level:
                    cands.append(r["matric"].upper())
                    names[r["matric"].upper()] = r["name"]
            if not cands:
                notes.append(f"No {level} students of {src_session} in the Student Register.")
        else:
            cands = projcore.expand(f.get("list", ""))
        seen, ordered = set(), []
        for m in cands:
            if m not in seen:
                seen.add(m)
                ordered.append(m)
        cands = ordered
        # rerunners from the register (past their final year, same programme, project not passed)
        reruns = set()
        if f.get("reruns"):
            try:
                rows = db().execute("SELECT * FROM register").fetchall()
            except Exception:                              # noqa: BLE001
                rows = []
            for r, lv, info in stage3.classify(rows, target):
                if info["key"] == "Rerunners" and info["prog"] == prog and r["matric"].upper() not in seen:
                    cands.append(r["matric"].upper())
                    names[r["matric"].upper()] = r["name"]
                    seen.add(r["matric"].upper())
                    reruns.add(r["matric"].upper())
        for m in cands:
            p, _mode, entry = stage3.parse_matric(m)
            if p and stage3.level_in(p, entry, src_session) not in (level, ""):
                reruns.add(m)
        passed = passed_project(reruns)
        taken = {r[0] for r in db().execute("SELECT m.matric FROM proj_members m JOIN proj_groups g ON g.id=m.group_id"
                                            " WHERE g.session=?", (target,))}
        names.update({k: v for k, v in A.proj_names_for(set(cands)).items() if v})
        keep, absent, done, already = [], [], [], []
        for m in cands:
            d = rec.get(m)
            if m in taken:
                already.append(m)
            elif m in reruns and m in passed:
                done.append(m)
            elif d and d["rows"] and not d["scored"] and d["sems"] >= {"First", "Second"}:
                absent.append(m)                          # ABS in both semesters
            else:
                keep.append(m)
        how = f.get("order") if f.get("order") in ("results", "matric", "random") else "results"
        if how == "results":
            keep.sort(key=lambda m: (-(rec.get(m) or {}).get("gpa", 0), m))
        elif how == "matric":
            keep.sort()
        else:
            random.shuffle(keep)
        lecs = [int(x) for x in f.getlist("lecturers") if str(x).isdigit()]
        staff = {r["id"]: r["name"] for r in db().execute("SELECT id, name FROM staff")}
        lecs = [x for x in lecs if x in staff]
        batch = int(f.get("batch") or 1) if str(f.get("batch") or "1") in ("1", "2", "3") else 1
        dealt = deal(keep, lecs, batch, snake=(how != "matric") or bool(f.get("snake")))
        info = lambda m: {"m": m, "name": names.get(m, ""), "gpa": (rec.get(m) or {}).get("gpa") or 0.0,
                          "rerun": m in reruns, "nores": not rec.get(m) or not rec[m]["scored"]}
        return {"target": target, "source": src, "level": level, "programme": prog, "src_session": src_session,
                "semester": sem, "order": how, "batch": batch, "reruns": bool(f.get("reruns")),
                "list": f.get("list", ""), "lecturers": lecs, "notes": notes,
                "found": len(cands), "absent": [info(m) for m in absent], "done": [info(m) for m in done],
                "already": [info(m) for m in already], "keep": len(keep),
                "rerun_in": [info(m) for m in keep if m in reruns],
                "deal": [{"staff_id": s, "staff": staff[s], "students": [info(m) for m in dealt[s]]} for s in lecs]}

    def save_plan(plan):
        with open(plan_path(), "w", encoding="utf-8") as fh:
            json.dump(plan, fh)

    A.proj_build_plan = build_plan                      # v4.8: "♻ same as last session"
    A.proj_save_plan = save_plan

    # -------------------------------------------------------------- pages ----
    @app.route("/projects/allocate", methods=["GET", "POST"])
    @A.login_required
    def projects_allocate():
        f = request.values
        session = (f.get("session") or "").strip() or A.default_proj_session()
        if not can_alloc(session):
            abort(403)
        plan = None
        if request.method == "POST":
            act = f.get("action")
            if act == "cancel":
                if os.path.exists(plan_path()):
                    os.remove(plan_path())
                return redirect(url_for("projects_allocate", session=session))
            if act == "preview":
                plan = build_plan(request.form)
                if not plan["lecturers"]:
                    flash("Tick the lecturers who will supervise.", "error")
                elif not plan["keep"]:
                    flash("No students to share out.", "warn")
                with open(plan_path(), "w", encoding="utf-8") as fh:
                    json.dump(plan, fh)
                return redirect(url_for("projects_allocate", session=plan["target"]))
            if act == "start":
                if not os.path.exists(plan_path()):
                    flash("Press Preview first.", "warn")
                    return redirect(url_for("projects_allocate", session=session))
                plan = json.load(open(plan_path(), encoding="utf-8"))
                target = plan["target"]
                db().execute("INSERT OR REPLACE INTO settings(key, value) VALUES(?, ?)",   # v4.8: remembered for reuse
                             (f"proj_last_plan_{plan['programme']}", json.dumps(
                                 {k: plan.get(k) for k in ("source", "semester", "order", "batch", "reruns")})))
                if not can_alloc(target):
                    abort(403)
                taken = {r[0] for r in db().execute("SELECT m.matric FROM proj_members m JOIN proj_groups g"
                                                    " ON g.id=m.group_id WHERE g.session=?", (target,))}
                batch_id = now()
                n = 0
                c = db()
                pos = (c.execute("SELECT MAX(pos) FROM proj_groups WHERE session=?", (target,)).fetchone()[0] or 0)
                for d in plan["deal"]:
                    for st in d["students"]:
                        if st["m"] in taken:
                            continue
                        pos += 1
                        gid = c.execute("INSERT INTO proj_groups(session, programme, mode, remark, pos) VALUES(?,?,?,?,?)",
                                        (target, plan["programme"], projcore.mode_of(st["m"]),
                                         "rerunner" if st["rerun"] else "", pos)).lastrowid
                        c.execute("INSERT INTO proj_supervisors VALUES(?,?)", (gid, d["staff_id"]))
                        c.execute("INSERT INTO proj_members(group_id, matric, pos) VALUES(?,?,0)", (gid, st["m"]))
                        c.execute("INSERT INTO proj_assign(group_id, status, batch) VALUES(?, 'pending', ?)", (gid, batch_id))
                        n += 1
                meta = A.proj_meta_of(target)
                db().execute("INSERT OR IGNORE INTO proj_meta(session, status, hod_name, notice, updated_at)"
                             " VALUES(?,?,?,?,?)", (target, meta.get("status", "DRAFT"), meta.get("hod_name", ""),
                                                    meta.get("notice", ""), now()))
                log("project allocation", detail=f"{target}: {n} students to {len(plan['deal'])} lecturers "
                                                 f"({plan['batch']}-{plan['batch']}, {plan['order']})")
                c.commit()
                os.remove(plan_path())
                flash(f"✅ {n} student(s) shared among {len(plan['deal'])} lecturer(s). Each lecturer now sees them in "
                      "⭐ My project students, to accept (and group, if they wish) or reject.", "ok")
                return redirect(url_for("projects", session=target, view="summary"))
            if act == "reassign":
                gid = f.get("group_id", type=int)
                sid = f.get("staff_id", type=int)
                g = db().execute("SELECT * FROM proj_groups WHERE id=?", (gid,)).fetchone()
                if not g or not sid or not can_alloc(g["session"]):
                    flash("Choose the lecturer.", "error")
                else:
                    nm = db().execute("SELECT name FROM staff WHERE id=?", (sid,)).fetchone()
                    db().execute("DELETE FROM proj_supervisors WHERE group_id=?", (gid,))
                    db().execute("INSERT INTO proj_supervisors VALUES(?,?)", (gid, sid))
                    db().execute("INSERT INTO proj_assign(group_id, status) VALUES(?, 'pending') ON CONFLICT(group_id)"
                                 " DO UPDATE SET status='pending', decided_at=NULL", (gid,))
                    db().execute("UPDATE proj_rejects SET reassigned_to=? WHERE id=(SELECT MAX(id) FROM proj_rejects"
                                 " WHERE group_id=?)", (nm[0] if nm else "", gid))
                    log("project reassigned", detail=f"group {gid} -> {nm[0] if nm else sid}")
                    db().commit()
                    flash(f"Given to {nm[0] if nm else 'the lecturer'} — waiting for them to accept.", "ok")
                return redirect(url_for("projects_allocate", session=g["session"] if g else session, view="rejected"))
        if os.path.exists(plan_path()):
            try:
                plan = json.load(open(plan_path(), encoding="utf-8"))
                if plan.get("target") != session:
                    plan = None
            except (OSError, ValueError):
                plan = None
        gs = A.proj_groups_of(session)
        st = status_of(session)
        rejected = [g for g in gs if st.get(g["id"], {}).get("status") == "rejected"]
        names = A.proj_names_for({m for g in rejected for m in g["matrics"]})
        hist = db().execute("SELECT * FROM proj_rejects WHERE session=? ORDER BY id DESC", (session,)).fetchall()
        staff = db().execute("SELECT * FROM staff WHERE active=1 ORDER BY pos, id").fetchall()
        load = {}
        for g in gs:
            for sp in g["sup"]:
                load[sp["id"]] = load.get(sp["id"], 0) + len(g["matrics"])
        pend = sum(1 for g in gs if st.get(g["id"], {}).get("status") == "pending")
        sessions = sorted({r[0] for r in db().execute("SELECT session FROM sheets UNION SELECT session FROM proj_meta")}
                          | {session, prev_session(session)}, reverse=True)
        return render_template("proj_allocate.html", session=session, plan=plan, staff=staff, rejected=rejected,
                               names=names, hist=hist, load=load, pend=pend, sessions=sessions,
                               view=request.args.get("view") or ("rejected" if rejected and not plan else "new"),
                               src_default=prev_session(session))

    # ---------------------------------------------------- lecturer side -----
    @app.route("/projects/respond", methods=["POST"])
    @A.login_required
    def projects_respond():
        u = A.current_user()
        f = request.form
        mine = set(my_staff_ids(u))
        ids = [int(x) for x in f.getlist("gid") if str(x).isdigit()]
        act = f.get("action", "")
        if act.startswith("accept:") or act.startswith("reject:"):
            act, one = act.split(":")
            ids = [int(one)] if one.isdigit() else ids
        groups = []
        for gid in ids:
            g = db().execute("SELECT * FROM proj_groups WHERE id=?", (gid,)).fetchone()
            sup = {r[0] for r in db().execute("SELECT staff_id FROM proj_supervisors WHERE group_id=?", (gid,))}
            if not g or not (sup & mine):
                abort(403)
            groups.append(g)
        session = groups[0]["session"] if groups else (f.get("session") or A.default_proj_session())
        back = url_for("projects", session=session, view="mine")
        if not groups:
            flash("Tick the student(s) first.", "warn")
            return redirect(back)
        has_topic = {r[0] for r in db().execute("SELECT group_id FROM proj_topics")} if hasattr(A, "topics_of") else set()
        c = db()
        if act in ("accept", "accept_all"):
            for g in groups:
                c.execute("INSERT INTO proj_assign(group_id, status, decided_at) VALUES(?, 'accepted', ?)"
                          " ON CONFLICT(group_id) DO UPDATE SET status='accepted', decided_at=excluded.decided_at",
                          (g["id"], now()))
            flash(f"✅ Accepted {len(groups)} project(s).", "ok")
        elif act == "reject":
            reason = " ".join(f.get("reason", "").split())
            if len(reason) < 3:
                flash("Give the reason for rejecting.", "error")
                return redirect(back)
            me = c.execute("SELECT id, name FROM staff WHERE user_id=? ORDER BY id LIMIT 1", (u["id"],)).fetchone()
            for g in groups:
                if g["id"] in has_topic:
                    flash("A project that already has a topic cannot be rejected — tell the Coordinator.", "error")
                    return redirect(back)
                ms = [r[0] for r in c.execute("SELECT matric FROM proj_members WHERE group_id=? ORDER BY pos", (g["id"],))]
                c.execute("DELETE FROM proj_supervisors WHERE group_id=? AND staff_id IN (%s)" % ",".join("?" * len(mine)),
                          (g["id"], *mine))
                c.execute("INSERT INTO proj_assign(group_id, status, reason, rejected_by, decided_at)"
                          " VALUES(?, 'rejected', ?, ?, ?) ON CONFLICT(group_id) DO UPDATE SET status='rejected',"
                          " reason=excluded.reason, rejected_by=excluded.rejected_by, decided_at=excluded.decided_at",
                          (g["id"], reason, me["id"] if me else None, now()))
                c.execute("INSERT INTO proj_rejects(group_id, matrics, staff_id, staff_name, reason, at, session)"
                          " VALUES(?,?,?,?,?,?,?)", (g["id"], ", ".join(ms), me["id"] if me else None,
                                                     me["name"] if me else u["full_name"], reason, now(), g["session"]))
            log("project rejected", detail=f"{len(groups)} project(s): {reason[:100]}")
            flash(f"{len(groups)} project(s) sent back to the Project Coordinator.", "warn")
        elif act == "group":
            if len(groups) < 2:
                flash("Tick two or more students to put them in one group.", "warn")
                return redirect(back)
            if len({g["programme"] for g in groups}) > 1:
                flash("ND and HND students cannot be in one group.", "error")
                return redirect(back)
            if [g for g in groups[1:] if g["id"] in has_topic]:
                flash("Only the first ticked project may already have a topic.", "error")
                return redirect(back)
            keep = groups[0]["id"]
            ms = []
            for g in groups:
                ms += [r[0] for r in c.execute("SELECT matric FROM proj_members WHERE group_id=? ORDER BY pos", (g["id"],))]
            for g in groups[1:]:
                c.execute("DELETE FROM proj_groups WHERE id=?", (g["id"],))
            c.execute("DELETE FROM proj_members WHERE group_id=?", (keep,))
            for j, m in enumerate(ms):
                c.execute("INSERT OR IGNORE INTO proj_members(group_id, matric, pos) VALUES(?,?,?)", (keep, m, j))
            c.execute("INSERT INTO proj_assign(group_id, status, decided_at) VALUES(?, 'accepted', ?)"
                      " ON CONFLICT(group_id) DO UPDATE SET status='accepted', decided_at=excluded.decided_at",
                      (keep, now()))
            flash(f"👥 {len(ms)} students are now one group project.", "ok")
        elif act == "split":
            n = 0
            for g in groups:
                ms = [r[0] for r in c.execute("SELECT matric FROM proj_members WHERE group_id=? ORDER BY pos", (g["id"],))]
                if len(ms) < 2:
                    continue
                if g["id"] in has_topic:
                    flash("A group that already has a topic cannot be split — remove its topic first.", "error")
                    return redirect(back)
                sup = [r[0] for r in c.execute("SELECT staff_id FROM proj_supervisors WHERE group_id=?", (g["id"],))]
                for m in ms[1:]:
                    gid = c.execute("INSERT INTO proj_groups(session, programme, mode, remark, pos) VALUES(?,?,?,?,?)",
                                    (g["session"], g["programme"], projcore.mode_of(m), "", g["pos"])).lastrowid
                    for s in sup:
                        c.execute("INSERT INTO proj_supervisors VALUES(?,?)", (gid, s))
                    c.execute("INSERT INTO proj_members(group_id, matric, pos) VALUES(?,?,0)", (gid, m))
                    c.execute("INSERT INTO proj_assign(group_id, status, decided_at) VALUES(?, 'accepted', ?)", (gid, now()))
                    c.execute("DELETE FROM proj_members WHERE group_id=? AND matric=?", (g["id"], m))
                    n += 1
            flash(f"Split into individual projects ({n} new)." if n else "Nothing to split.", "ok" if n else "warn")
        else:
            abort(400)
        c.commit()
        return redirect(back)
