"""REUSE ANOTHER SESSION (v4.8) — Course Allocation, Time Table and Project Allocation.

♻ Reuse: pick the session to copy from; the copy comes in as a DRAFT to check, then Publish.
  * The user decides: Replace what is there, or Only fill what is empty.
  * Course Allocation: both semesters (or this one) — every lecturer, course, class, practical and service course,
    with the notice, HOD name and reference. A lecturer no longer active is kept and flagged; a course whose
    lecturer was deleted is flagged "not allocated" — keep it as it is, or choose another lecturer.
  * Time Table: every class grid (days, periods, courses, venues); the lecturers come from the new allocation.
  * Project Allocation: the new students are shared like last session — the same supervisors and the same way
    (by results / matric, 1-1 …) — shown as a preview first.
Service courses and venues stay as they are (they belong to no session).
"""
import json
import re

from allocation import ckey, is_service, norm_code


def register(A):
    from flask import abort, flash, redirect, request, url_for

    app, db, now, log = A.app, A.db, A.now, A.log
    EDIT = ("admin", "hod", "examiner")

    def editor():
        u = A.current_user()
        if not u or u["role"] not in EDIT:
            abort(403)
        return u

    def key(kind, session, sem):
        return f"reuse|{kind}|{session}|{sem}"

    def report(kind, session, sem):
        r = db().execute("SELECT value FROM settings WHERE key=?", (key(kind, session, sem),)).fetchone()
        try:
            return json.loads(r[0]) if r else None
        except ValueError:
            return None

    def set_report(kind, session, sem, data):
        db().execute("INSERT OR REPLACE INTO settings(key, value) VALUES(?, ?)", (key(kind, session, sem), json.dumps(data)))

    def sources(kind, session):
        if kind == "alloc":
            q = "SELECT session, COUNT(*) AS n FROM allocations GROUP BY session"
        elif kind == "tt":
            q = "SELECT session, COUNT(*) AS n FROM tt_slots GROUP BY session"
        else:
            q = ("SELECT g.session, COUNT(*) AS n FROM proj_groups g JOIN proj_supervisors s ON s.group_id=g.id"
                 " GROUP BY g.session")
        return [dict(r) for r in db().execute(q) if r["session"] != session and r["n"]]

    def reuse_ctx(kind, session, sem=""):
        """For the templates: the box on the page."""
        u = A.current_user()
        if not u or u["role"] not in EDIT:
            return None
        src = sorted(sources(kind, session), key=lambda r: r["session"], reverse=True)
        if kind == "alloc":
            have = db().execute("SELECT COUNT(*) FROM allocations WHERE session=? AND semester=?", (session, sem)).fetchone()[0]
        elif kind == "tt":
            have = db().execute("SELECT COUNT(*) FROM tt_slots WHERE session=? AND semester=?", (session, sem)).fetchone()[0]
        else:
            have = db().execute("SELECT COUNT(*) FROM proj_groups WHERE session=?", (session,)).fetchone()[0]
        return {"kind": kind, "session": session, "sem": sem, "sources": src, "have": have,
                "report": report(kind, session, sem)}

    app.add_template_global(reuse_ctx, "reuse_ctx")

    def back(kind, session, sem):
        if kind == "alloc":
            return redirect(url_for("allocation", session=session, semester=sem))
        if kind == "tt":
            return redirect(url_for("timetable", session=session, semester=sem))
        return redirect(url_for("projects_allocate", session=session))

    def form():
        f = request.form
        target = A.clean_session(f.get("session"))
        src = A.clean_session(f.get("from"))
        sem = f.get("semester") if f.get("semester") in ("First", "Second") else "First"
        sems = ["First", "Second"] if f.get("both") else [sem]
        how = "fill" if f.get("how") == "fill" else "replace"
        return target, src, sem, sems, how

    # ------------------------------------------------- course allocation ---
    def check_alloc(session, sem, src):
        """Flags after a copy: lecturers no longer active, and curriculum courses with nobody."""
        items = [dict(r) for r in db().execute(
            "SELECT a.*, s.name AS staff_name, s.active FROM allocations a JOIN staff s ON s.id=a.staff_id"
            " WHERE a.session=? AND a.semester=?", (session, sem))]
        flags = []
        for a in items:
            if not a["active"]:
                flags.append({"code": a["code"], "cls": a["cls"], "who": a["staff_name"],
                              "why": f"{a['staff_name']} is no longer active on the Lecturers list"
                                     + (" (practical)" if a["practical"] else "")})
        have = set()
        for a in items:
            for c in re.split(r"\s*&\s*", a["code"] or ""):
                for cl in re.split(r"\s*&\s*", a["cls"] or "") or [""]:
                    if c.strip():
                        have.add((norm_code(c), ckey(cl)))
        for r in db().execute("SELECT * FROM curriculum WHERE semester=?", (sem,)):
            if r["code"].startswith("GNS"):
                continue
            k = (norm_code(r["code"]), ckey(r["cls"]))
            if k not in have:
                flags.append({"code": r["code"], "cls": r["cls"], "who": "",
                              "why": "not allocated — nobody had it in " + src + " (or its lecturer was deleted):"
                                     " choose a lecturer" + (" (service course)" if is_service(dict(r)) else "")})
        return flags

    @app.route("/reuse/allocation", methods=["POST"])
    @A.login_required
    def reuse_allocation():
        u = editor()
        target, src, sem, sems, how = form()
        if not (target and src) or target == src:
            flash("Choose the session to copy from.", "error")
            return back("alloc", target or "", sem)
        total = 0
        for sm in sems:
            rows = db().execute("SELECT * FROM allocations WHERE session=? AND semester=? ORDER BY pos, id",
                                (src, sm)).fetchall()
            if how == "replace":
                db().execute("DELETE FROM allocations WHERE session=? AND semester=?", (target, sm))
            have = {(norm_code(r["code"]), ckey(r["cls"]), r["practical"]) for r in db().execute(
                "SELECT code, cls, practical FROM allocations WHERE session=? AND semester=?", (target, sm))}
            n = 0
            for a in rows:
                if (norm_code(a["code"]), ckey(a["cls"]), a["practical"]) in have:
                    continue
                db().execute("INSERT INTO allocations(session, semester, staff_id, code, title, cls, ch, cu, practical, pos)"
                             " VALUES(?,?,?,?,?,?,?,?,?,?)", (target, sm, a["staff_id"], a["code"], a["title"], a["cls"],
                                                             a["ch"], a["cu"], a["practical"], a["pos"]))
                n += 1
            m = db().execute("SELECT * FROM alloc_meta WHERE session=? AND semester=?", (src, sm)).fetchone()
            cur = db().execute("SELECT * FROM alloc_meta WHERE session=? AND semester=?", (target, sm)).fetchone()
            ref = (m["ref"] if m else "").replace(src, target)
            if src[:4].isdigit() and target[:4].isdigit():
                ref = ref.replace(src.replace("/", "-"), target.replace("/", "-"))
            vals = (ref if how == "replace" or not cur else cur["ref"],
                    (m["notice"] if m else "") if how == "replace" or not cur else cur["notice"],
                    (m["hod_name"] if m else "") if how == "replace" or not cur else cur["hod_name"])
            db().execute("INSERT INTO alloc_meta(session, semester, status, ref, notice, hod_name, updated_at)"
                         " VALUES(?,?,'DRAFT',?,?,?,?) ON CONFLICT(session, semester) DO UPDATE SET status='DRAFT',"
                         " ref=excluded.ref, notice=excluded.notice, hod_name=excluded.hod_name,"
                         " updated_at=excluded.updated_at, published_at=NULL", (target, sm, *vals, now()))
            set_report("alloc", target, sm, {"from": src, "at": now(), "by": u["full_name"], "how": how, "n": n,
                                             "flags": check_alloc(target, sm, src)})
            total += n
        log("course allocation reused", detail=f"{src} -> {target} {', '.join(sems)} ({how}): {total}")
        db().commit()
        flash(f"♻ {total} allocation(s) copied from {src} into {target} ({' and '.join(sems)} semester"
              f"{'s' if len(sems) > 1 else ''}) as a DRAFT — check them, change what is different, then Publish.", "ok")
        return back("alloc", target, sem)

    # --------------------------------------------------------- time table ---
    @app.route("/reuse/timetable", methods=["POST"])
    @A.login_required
    def reuse_timetable():
        u = editor()
        target, src, sem, sems, how = form()
        if not (target and src) or target == src:
            flash("Choose the session to copy from.", "error")
            return back("tt", target or "", sem)
        total = 0
        for sm in sems:
            # lecturers of every course from the NEW session's allocation (if it is there)
            lec = {}
            for a in db().execute("SELECT a.code, a.cls, a.practical, s.name FROM allocations a JOIN staff s"
                                  " ON s.id=a.staff_id WHERE a.session=? AND a.semester=?", (target, sm)):
                for c in re.split(r"\s*&\s*", a["code"] or ""):
                    for cl in re.split(r"\s*&\s*", a["cls"] or ""):
                        lst = lec.setdefault((norm_code(c), ckey(cl)), [])
                        if a["name"] not in lst:
                            lst.append(a["name"])
            if how == "replace":
                db().execute("DELETE FROM tt_slots WHERE session=? AND semester=?", (target, sm))
            taken = {(r["cls"], r["day"], r["period"]) for r in db().execute(
                "SELECT cls, day, period FROM tt_slots WHERE session=? AND semester=?", (target, sm))}
            n, changed = 0, []
            for s in db().execute("SELECT * FROM tt_slots WHERE session=? AND semester=?", (src, sm)).fetchall():
                if (s["cls"], s["day"], s["period"]) in taken:
                    continue
                names = json.loads(s["lecturers"] or "[]")
                k = (norm_code(s["code"]), ckey(s["cls"]))
                if s["kind"] == "dept" and lec.get(k) and lec[k] != names:
                    changed.append(f"{s['code']} ({s['cls']}): {', '.join(names) or '—'} → {', '.join(lec[k])}")
                    names = lec[k]
                db().execute("INSERT INTO tt_slots(session, semester, cls, day, period, code, title, venue, lecturers,"
                             " kind, locked) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                             (target, sm, s["cls"], s["day"], s["period"], s["code"], s["title"], s["venue"],
                              json.dumps(names), s["kind"], s["locked"]))
                n += 1
            m = db().execute("SELECT * FROM tt_meta WHERE session=? AND semester=?", (src, sm)).fetchone()
            if m:
                md = dict(m)
                db().execute("INSERT INTO tt_meta(session, semester, status, hod_name, classes, updated_at, days, periods)"
                             " VALUES(?,?,'DRAFT',?,?,?,?,?) ON CONFLICT(session, semester) DO UPDATE SET status='DRAFT',"
                             " published_at=NULL, updated_at=excluded.updated_at" +
                             (", hod_name=excluded.hod_name, classes=excluded.classes, days=excluded.days,"
                              " periods=excluded.periods" if how == "replace" else ""),
                             (target, sm, md.get("hod_name", ""), md.get("classes", ""), now(), md.get("days") or "",
                              md.get("periods") or ""))
            flags = [{"code": "", "cls": "", "who": "", "why": "lecturer changed to match the new Course Allocation: " + c}
                     for c in sorted(set(changed))]
            if not lec:
                flags.insert(0, {"code": "", "cls": "", "who": "", "why": f"There is no Course Allocation for {sm}"
                                 f" semester {target} yet — the lecturers of {src} were kept. Reuse / publish the Course"
                                 " Allocation, then check the lecturers here."})
            set_report("tt", target, sm, {"from": src, "at": now(), "by": u["full_name"], "how": how, "n": n,
                                          "flags": flags})
            total += n
        log("time table reused", detail=f"{src} -> {target} {', '.join(sems)} ({how}): {total}")
        db().commit()
        flash(f"♻ {total} period(s) copied from {src} into {target} as a DRAFT — check, then Publish.", "ok")
        return back("tt", target, sem)

    @app.route("/reuse/done", methods=["POST"])
    @A.login_required
    def reuse_done():
        editor()
        f = request.form
        kind = f.get("kind") if f.get("kind") in ("alloc", "tt", "proj") else "alloc"
        session, sem = A.clean_session(f.get("session")) or "", f.get("semester") or ""
        db().execute("DELETE FROM settings WHERE key=?", (key(kind, session, sem),))
        db().commit()
        return back(kind, session, sem)

    # --------------------------------------------------- project allocation --
    @app.route("/reuse/projects", methods=["POST"])
    @A.login_required
    def reuse_projects():
        """Share the new students exactly like last session: the same supervisors, the same way — as a preview."""
        from werkzeug.datastructures import MultiDict
        editor()
        f = request.form
        target, src = A.clean_session(f.get("session")), A.clean_session(f.get("from"))
        prog = "ND" if f.get("programme") == "ND" else "HND"
        if not (target and src):
            flash("Choose the session to copy from.", "error")
            return back("proj", target or "", "")
        sup = [r for r in db().execute(
            "SELECT s.id, s.name, s.active, COUNT(*) AS n FROM proj_groups g JOIN proj_supervisors p ON p.group_id=g.id"
            " JOIN staff s ON s.id=p.staff_id WHERE g.session=? AND g.programme=? GROUP BY s.id ORDER BY MIN(g.pos)",
            (src, prog))]
        if not sup:
            flash(f"No {prog} supervisors in {src} to follow.", "warn")
            return back("proj", target, "")
        last = {}
        try:
            last = json.loads(A.setting(f"proj_last_plan_{prog}") or "{}")
        except ValueError:
            last = {}
        md = MultiDict([("session", target), ("source", last.get("source") or "results"),
                        ("level", "ND I" if prog == "ND" else "HND I"), ("semester", last.get("semester") or "Second"),
                        ("order", last.get("order") or "results"), ("batch", str(last.get("batch") or 1))]
                       + ([("reruns", "1")] if last.get("reruns", True) else [])
                       + ([("snake", "1")] if last.get("snake") else [])
                       + [("lecturers", str(s["id"])) for s in sup])
        plan = A.proj_build_plan(md)
        off = [s["name"] for s in sup if not s["active"]]
        plan["notes"] = list(plan.get("notes") or []) + [
            f"♻ Same as {src}: {len(sup)} supervisor(s) — " + ", ".join(s["name"] for s in sup) + "."] + (
            [f"⚠ No longer active: {', '.join(off)} — untick and press Preview again to give their students to another"
             " lecturer, or keep them."] if off else [])
        A.proj_save_plan(plan)
        log("project allocation reused", detail=f"{prog} {src} -> {target}")
        db().commit()
        flash(f"♻ {prog}: the new students are shared like {src} — check the preview, then press Start.", "ok")
        return redirect(url_for("projects_allocate", session=target))
