"""TIME TABLE (v3.1 stage 3).

General courses (GNS and other school-wide courses) are fixed first by the school: they are entered
as GENERAL slots (locked). Generate then fills only the free periods with the department's courses
from the published / saved Course Allocation. Every slot can be edited; clashes are flagged.
HOD / Admin / Examiner edit and Publish; lecturers view, print and see "My time table".
"""
import io
import json
import re

import ttcore
from allocation import EDITORS, by_class, class_key, norm_class, norm_code

SCHEMA = """
CREATE TABLE IF NOT EXISTS tt_venues (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE, capacity INTEGER, note TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS tt_meta (
    session TEXT NOT NULL, semester TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'DRAFT',
    hod_name TEXT NOT NULL DEFAULT '', classes TEXT NOT NULL DEFAULT '', published_at TEXT, updated_at TEXT,
    PRIMARY KEY (session, semester)
);
CREATE TABLE IF NOT EXISTS tt_slots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session TEXT NOT NULL, semester TEXT NOT NULL, cls TEXT NOT NULL,
    day INTEGER NOT NULL, period INTEGER NOT NULL,
    code TEXT NOT NULL, title TEXT NOT NULL DEFAULT '', venue TEXT NOT NULL DEFAULT '',
    lecturers TEXT NOT NULL DEFAULT '[]', kind TEXT NOT NULL DEFAULT 'dept', locked INTEGER NOT NULL DEFAULT 0,
    UNIQUE(session, semester, cls, day, period)
);
"""
DEFAULT_CLASSES = ["ND 1 Civil", "ND 2 Civil", "HND 1 Civil", "HND 2 Civil"]


def register(A):
    from flask import abort, flash, redirect, render_template, request, send_file, url_for

    app, db, now, log = A.app, A.db, A.now, A.log
    con = A.connect()
    con.executescript(SCHEMA)
    cols = {r[1] for r in con.execute("PRAGMA table_info(tt_meta)")}
    for c in ("days", "periods"):                       # v3.5: editable days and periods
        if c not in cols:
            con.execute(f"ALTER TABLE tt_meta ADD COLUMN {c} TEXT NOT NULL DEFAULT ''")
    con.commit()
    con.close()

    app.add_template_filter(lambda xs: ", ".join(ttcore.short_name(x) for x in (xs or [])), "shortnames")

    def is_editor():
        u = A.current_user()
        return bool(u) and u["role"] in EDITORS

    def need_editor():
        if not is_editor():
            abort(403)

    def pick():
        a = request.values
        r = db().execute("SELECT session FROM tt_meta ORDER BY session DESC LIMIT 1").fetchone() or \
            db().execute("SELECT session FROM alloc_meta ORDER BY session DESC LIMIT 1").fetchone()
        if r:
            dflt = r[0]
        else:
            from datetime import datetime
            y = datetime.now().year if datetime.now().month >= 9 else datetime.now().year - 1
            dflt = f"{y}/{y + 1}"
        session = (a.get("session") or "").strip() or dflt
        sem = a.get("semester") if a.get("semester") in ("First", "Second") else None
        if not sem:
            r = db().execute("SELECT semester FROM tt_meta WHERE session=? ORDER BY updated_at DESC LIMIT 1",
                             (session,)).fetchone() or db().execute(
                "SELECT semester FROM alloc_meta WHERE session=? ORDER BY updated_at DESC LIMIT 1", (session,)).fetchone()
            sem = r[0] if r else "First"
        return session, sem

    def alloc_items(session, sem):
        return [dict(r) for r in db().execute(
            "SELECT a.*, s.name AS staff_name, s.designation, s.user_id FROM allocations a JOIN staff s"
            " ON s.id=a.staff_id WHERE a.session=? AND a.semester=? ORDER BY s.pos, s.id, a.pos", (session, sem))]

    def courses_for(session, sem):
        """Department courses per class from the Course Allocation (projects left out)."""
        out = []
        for cl, rows in by_class(alloc_items(session, sem)).items():
            for code, e in rows:
                out.append({"cls": cl, "code": code, "title": e["title"], "ch": e["ch"],
                            "lecturers": e["th"] + [x for x in e["pr"] if x not in e["th"]], "venue": ""})
        return out

    def service_classes(session, sem):
        """v4.2: the other departments' classes we teach this semester (service courses) get a grid too."""
        from allocation import is_service
        return sorted({c["cls"] for c in courses_for(session, sem) if is_service({"cls": c["cls"]})}, key=class_key)

    def meta_of(session, sem):
        r = db().execute("SELECT * FROM tt_meta WHERE session=? AND semester=?", (session, sem)).fetchone()
        if r:
            m = dict(r)
            m["classes_list"] = [c for c in m["classes"].split("|") if c] or DEFAULT_CLASSES
            m["classes_list"] = m["classes_list"] + [c for c in service_classes(session, sem) if c not in m["classes_list"]]
            m["days_list"] = [c for c in (m.get("days") or "").split("|") if c] or list(ttcore.DAYS)
            m["periods_list"] = [c for c in (m.get("periods") or "").split("|") if c] or list(ttcore.PERIODS)
            return m
        am = db().execute("SELECT hod_name FROM alloc_meta WHERE session=? AND semester=?", (session, sem)).fetchone()
        civil = [c for c in {c["cls"] for c in courses_for(session, sem)} if re.search(r"civil", c, re.I)]
        cl = sorted(set(DEFAULT_CLASSES) | set(civil), key=class_key) + service_classes(session, sem)
        return {"session": session, "semester": sem, "status": "DRAFT", "hod_name": am["hod_name"] if am else "",
                "classes": "|".join(cl), "classes_list": cl, "published_at": None, "new": True,
                "days_list": list(ttcore.DAYS), "periods_list": list(ttcore.PERIODS)}

    def save_meta(m):
        db().execute("INSERT INTO tt_meta(session, semester, status, hod_name, classes, published_at, updated_at,"
                     " days, periods) VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(session, semester) DO UPDATE SET"
                     " status=excluded.status, hod_name=excluded.hod_name, classes=excluded.classes,"
                     " published_at=excluded.published_at, updated_at=excluded.updated_at, days=excluded.days,"
                     " periods=excluded.periods",
                     (m["session"], m["semester"], m.get("status", "DRAFT"), m.get("hod_name", ""),
                      "|".join(m.get("classes_list") or DEFAULT_CLASSES), m.get("published_at"), now(),
                      "|".join(m.get("days_list") or ttcore.DAYS), "|".join(m.get("periods_list") or ttcore.PERIODS)))

    def dims(meta):
        days, periods, short = ttcore.layout(meta)
        return days, periods, short, ttcore.period_hours(periods[0]) if periods else 2

    def slots_of(session, sem):
        grid = {}
        for r in db().execute("SELECT * FROM tt_slots WHERE session=? AND semester=?", (session, sem)):
            d = dict(r)
            d["lecturers"] = json.loads(d["lecturers"] or "[]")
            grid[(d["day"], d["period"], d["cls"])] = d
        return grid

    def put(session, sem, cl, d, p, c, kind="dept", locked=0):
        db().execute("INSERT INTO tt_slots(session, semester, cls, day, period, code, title, venue, lecturers, kind, locked)"
                     " VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(session, semester, cls, day, period) DO UPDATE SET"
                     " code=excluded.code, title=excluded.title, venue=excluded.venue, lecturers=excluded.lecturers,"
                     " kind=excluded.kind, locked=excluded.locked",
                     (session, sem, cl, d, p, c["code"], c.get("title", ""), c.get("venue", ""),
                      json.dumps(c.get("lecturers", [])), kind, locked))

    def venues():
        return db().execute("SELECT * FROM tt_venues ORDER BY active DESC, name").fetchall()

    # ------------------------------------------------------------- page ------
    A.tt = {"courses_for": courses_for, "meta_of": meta_of, "save_meta": save_meta, "put": put,
            "slots_of": slots_of, "dims": dims}               # 3.0 Dec: the time table made on the phone

    @app.route("/timetable")
    @A.login_required
    def timetable():
        u = A.current_user()
        session, sem = pick()
        meta = meta_of(session, sem)
        days, periods, short, hrs = dims(meta)
        visible = is_editor() or meta["status"] == "PUBLISHED"
        grid = slots_of(session, sem) if visible else {}
        classes = meta["classes_list"]
        view = request.args.get("view") or ("master" if visible else "mine")
        clash = ttcore.clashes(grid)
        clash_cells = {(d, p, c) for d, p, _k, _w, cls in clash for c in cls}
        names = [r["name"] for r in db().execute("SELECT name FROM staff WHERE user_id=?", (u["id"],))]
        mine = sorted([(k, s) for k, s in grid.items() if set(s["lecturers"]) & set(names)])
        courses = courses_for(session, sem)
        need = {}
        for c in courses:
            have = sum(1 for (d, p, cl), s in grid.items() if cl == c["cls"] and s["code"] == c["code"])
            need[(c["cls"], c["code"])] = (ttcore.periods_for(c["ch"], hrs), have)
        sessions = sorted({r[0] for r in db().execute("SELECT session FROM tt_meta UNION SELECT session FROM alloc_meta")}
                          | {session}, reverse=True)
        return render_template("timetable.html", session=session, sem=sem, meta=meta, grid=grid, classes=classes,
                               view=view, editor=is_editor(), visible=visible, clash=clash, clash_cells=clash_cells,
                               days=days, periods=periods, short=short, hrs=hrs, all_days=ttcore.ALL_DAYS, mine=mine,
                               my_names=names, courses=courses, need=need, venues=venues(), sessions=sessions,
                               short_name=ttcore.short_name,
                               alloc_n=len(alloc_items(session, sem)))

    @app.route("/timetable/generate", methods=["POST"])
    @A.login_required
    def timetable_generate():
        need_editor()
        session, sem = pick()
        meta = meta_of(session, sem)
        courses = [c for c in courses_for(session, sem) if c["cls"] in meta["classes_list"]]
        if not courses:
            flash("No department courses for these classes in the Course Allocation of this semester yet.", "error")
            return redirect(url_for("timetable", session=session, semester=sem))
        if request.form.get("mode") == "fresh":          # keep only general + locked slots
            db().execute("DELETE FROM tt_slots WHERE session=? AND semester=? AND kind='dept' AND locked=0",
                         (session, sem))
        keep = slots_of(session, sem)
        days, periods, short, hrs = dims(meta)
        grid, unplaced = ttcore.generate(courses, keep=keep, nd=len(days), np_=len(periods), hours=hrs)
        n = 0
        for (d, p, cl), c in grid.items():
            if (d, p, cl) not in keep:
                put(session, sem, cl, d, p, c)
                n += 1
        save_meta(meta)
        log("timetable generate", detail=f"{session} {sem}: {n} periods placed, {len(unplaced)} not placed")
        db().commit()
        msg = f"{n} lecture period(s) placed in the free periods (general and locked slots were kept)."
        if unplaced:
            full, other = {}, {}
            for c in unplaced:
                free = sum(1 for d in range(len(days)) for p in range(len(periods)) if (d, p, c["cls"]) not in grid)
                tgt = full if free == 0 else other
                key = f"{c['code']} ({c['cls']})"
                tgt[key] = tgt.get(key, 0) + 1
            if full:
                msg += " Not placed because the class has NO free period left this week: " + \
                       ", ".join(f"{k} ×{v}" for k, v in full.items()) + "."
            if other:
                msg += " Not placed because every free period clashes with the lecturer's other classes: " + \
                       ", ".join(f"{k} ×{v}" for k, v in other.items()) + "."
            msg += " Place them by hand, or reduce / move another period."
        flash(msg, "warn" if unplaced else "ok")
        return redirect(url_for("timetable", session=session, semester=sem))

    @app.route("/timetable/save", methods=["POST"])
    @A.login_required
    def timetable_save():
        """Save one class grid (5 x 3 cells)."""
        need_editor()
        session, sem = pick()
        cl = request.form.get("cls", "")
        f = request.form
        by_code = {c["code"]: c for c in courses_for(session, sem) if c["cls"] == cl}
        days, periods, short, hrs = dims(meta_of(session, sem))
        for d in range(len(days)):
            for p in range(len(periods)):
                k = f"{d}_{p}"
                choice = f.get(f"c_{k}", "")
                venue = " ".join(f.get(f"v_{k}", "").split())
                locked = 1 if f.get(f"l_{k}") else 0
                if not choice:
                    db().execute("DELETE FROM tt_slots WHERE session=? AND semester=? AND cls=? AND day=? AND period=?",
                                 (session, sem, cl, d, p))
                elif choice == "GEN":
                    code = norm_code(f.get(f"g_{k}", ""))
                    if not code:
                        continue
                    put(session, sem, cl, d, p, {"code": code, "title": " ".join(f.get(f"gt_{k}", "").split()),
                                                 "venue": venue, "lecturers": []}, "general", 1)
                else:
                    c = dict(by_code.get(choice) or {"code": choice, "title": "", "lecturers": []})
                    c["venue"] = venue
                    put(session, sem, cl, d, p, c, "dept", locked)
        save_meta(meta_of(session, sem))
        db().commit()
        clash = [x for x in ttcore.clashes(slots_of(session, sem)) if cl in x[4]]
        if clash:
            flash("Saved, but there are clashes: " + "; ".join(
                f"{days[d]} {short[p]} — {k.lower()} {w} in {', '.join(c)}" for d, p, k, w, c in clash), "warn")
        else:
            flash(f"{cl} saved — no clashes.", "ok")
        return redirect(url_for("timetable", session=session, semester=sem, view="class:" + cl))

    @app.route("/timetable/general", methods=["POST"])
    @A.login_required
    def timetable_general():
        """Add a general course (GNS ...) period for one or more classes — fixed first, locked."""
        need_editor()
        session, sem = pick()
        f = request.form
        days, periods, short, hrs = dims(meta_of(session, sem))
        code = norm_code(f.get("code", ""))
        classes = f.getlist("classes")
        try:
            d, p = int(f.get("day")), int(f.get("period"))
        except (TypeError, ValueError):
            d = p = -1
        if not code or not classes or not (0 <= d < len(days) and 0 <= p < len(periods)):
            flash("Give the course code, the day, the period and tick at least one class.", "error")
        else:
            for cl in classes:
                put(session, sem, cl, d, p, {"code": code, "title": " ".join(f.get("title", "").split()),
                                             "venue": " ".join(f.get("venue", "").split()), "lecturers": []}, "general", 1)
            save_meta(meta_of(session, sem))
            db().commit()
            flash(f"{code} fixed on {days[d]} {short[p]} for {', '.join(classes)}.", "ok")
        return redirect(url_for("timetable", session=session, semester=sem, view="general"))

    @app.route("/timetable/meta", methods=["POST"])
    @A.login_required
    def timetable_meta():
        need_editor()
        session, sem = pick()
        m = meta_of(session, sem)
        f = request.form
        act = f.get("action")
        if act == "publish":
            if not slots_of(session, sem):
                flash("Nothing to publish yet.", "error")
                return redirect(url_for("timetable", session=session, semester=sem))
            m["status"], m["published_at"] = "PUBLISHED", now()
            flash("Published — every lecturer can now see and print the time table.", "ok")
        elif act == "unpublish":
            m["status"] = "DRAFT"
            flash("Taken back to draft.", "warn")
        elif act == "grid":                               # v3.5: days and periods of the week
            new_days = [d for d in ttcore.ALL_DAYS if f.get("day_" + d)]
            labels = []
            for i in range(12):
                a, b = (f.get(f"ps_{i}") or "").strip(), (f.get(f"pe_{i}") or "").strip()
                if a and b:
                    labels.append(f"{a} – {b}")
            if not new_days or not labels:
                flash("Keep at least one day and one period.", "error")
                return redirect(url_for("timetable", session=session, semester=sem))
            old_days, old_p = m["days_list"], m["periods_list"]
            # move every slot to its day / period in the new layout (matched by name, else dropped)
            dmap = {i: new_days.index(d) for i, d in enumerate(old_days) if d in new_days}
            pmap = {i: labels.index(x) for i, x in enumerate(old_p) if x in labels}
            for i, x in enumerate(old_p):                 # a period whose time was changed keeps its place
                if i not in pmap and i < len(labels) and labels[i] not in old_p:
                    pmap[i] = i
            rows = db().execute("SELECT id, day, period FROM tt_slots WHERE session=? AND semester=?",
                                (session, sem)).fetchall()
            gone = 0
            db().execute("UPDATE tt_slots SET day=day+1000 WHERE session=? AND semester=?", (session, sem))
            for r in rows:
                if r["day"] in dmap and r["period"] in pmap:
                    db().execute("UPDATE tt_slots SET day=?, period=? WHERE id=?",
                                 (dmap[r["day"]], pmap[r["period"]], r["id"]))
                else:
                    db().execute("DELETE FROM tt_slots WHERE id=?", (r["id"],))
                    gone += 1
            m["days_list"], m["periods_list"] = new_days, labels
            flash(f"Week saved: {len(new_days)} day(s) × {len(labels)} period(s)."
                  + (f" {gone} period(s) on a removed day / period were taken off." if gone else ""),
                  "warn" if gone else "ok")
        elif act == "clear":
            db().execute("DELETE FROM tt_slots WHERE session=? AND semester=?" +
                         ("" if f.get("all") else " AND kind='dept'"), (session, sem))
            flash("Cleared." if f.get("all") else "Department periods cleared (general courses kept).", "warn")
        else:
            cl = [c.strip() for c in f.get("classes", "").splitlines() if c.strip()]
            m["classes_list"] = [norm_class(c) for c in cl] or m["classes_list"]
            m["hod_name"] = " ".join(f.get("hod_name", m["hod_name"]).split())
            flash("Settings saved.", "ok")
        save_meta(m)
        log("timetable " + (act or "settings"), detail=f"{session} {sem}")
        db().commit()
        return redirect(url_for("timetable", session=session, semester=sem))

    @app.route("/timetable/venues", methods=["GET", "POST"])
    @A.login_required
    def tt_venues():
        need_editor()
        if request.method == "POST":
            f = request.form
            for r in venues():
                k = str(r["id"])
                if f.get(f"del_{k}"):
                    db().execute("DELETE FROM tt_venues WHERE id=?", (r["id"],))
                elif f"name_{k}" in f:
                    try:
                        db().execute("UPDATE tt_venues SET name=?, capacity=?, note=?, active=? WHERE id=?",
                                     (" ".join(f.get(f"name_{k}").split()), int(f.get(f"cap_{k}") or 0) or None,
                                      f.get(f"note_{k}", "").strip(), 1 if f.get(f"act_{k}") else 0, r["id"]))
                    except Exception:                    # noqa: BLE001
                        flash("Two venues cannot have the same name.", "warn")
            lines = (f.get("new") or "").splitlines()
            up = request.files.get("file")
            if up and up.filename:                         # v3.9: upload a list (Excel / CSV / Word / PDF)
                try:
                    rows = A.read_table(up)
                except Exception as exc:                   # noqa: BLE001
                    rows = []
                    flash(f"Could not read {up.filename}: {exc}", "error")
                head_i = {}
                for r in rows:
                    cells = [" ".join(str(c or "").split()) for c in r]
                    low = [c.lower() for c in cells]
                    if not head_i and any(re.search(r"venue|room|hall|name|class", c) for c in low):
                        for j, c in enumerate(low):
                            if re.search(r"venue|room|hall|name", c) and "name" not in head_i:
                                head_i["name"] = j
                            elif re.search(r"cap|seat|size|no\.? of", c):
                                head_i["cap"] = j
                        continue
                    if not any(cells):
                        continue
                    if head_i:
                        nm = cells[head_i.get("name", 0)] if head_i.get("name", 0) < len(cells) else ""
                        cp = cells[head_i["cap"]] if "cap" in head_i and head_i["cap"] < len(cells) else ""
                    else:
                        txt = [c for c in cells if c and not re.fullmatch(r"\d{1,3}\.?", c)]
                        nums = [c for c in cells if re.fullmatch(r"\d{2,5}", c)]
                        nm, cp = (txt[0] if txt else ""), (nums[-1] if nums else "")
                    if nm and not re.fullmatch(r"s/?n|\d+", nm, re.I):
                        digits = re.sub(r"\D", "", cp)
                        lines.append(f"{nm}, {digits}" if digits else nm)
            for line in lines:
                m = re.match(r"\s*(.+?)\s*(?:[,;:-]\s*(\d+))?\s*$", line)
                if m and m.group(1):
                    db().execute("INSERT OR IGNORE INTO tt_venues(name, capacity) VALUES(?,?)",
                                 (" ".join(m.group(1).split()), int(m.group(2)) if m.group(2) else None))
            db().commit()
            flash(f"Venues saved — {db().execute('SELECT COUNT(*) FROM tt_venues').fetchone()[0]} venue(s) on the list.", "ok")
            return redirect(url_for("tt_venues"))
        return render_template("tt_venues.html", rows=venues())

    @app.route("/timetable/export.<fmt>")
    @A.login_required
    def timetable_export(fmt):
        if fmt not in ("pdf", "docx", "xlsx"):
            abort(404)
        session, sem = pick()
        meta = meta_of(session, sem)
        if not is_editor() and meta["status"] != "PUBLISHED":
            abort(403)
        grid = slots_of(session, sem)
        if not grid:
            flash("Nothing to print yet.", "warn")
            return redirect(url_for("timetable", session=session, semester=sem))
        classes = meta["classes_list"]
        courses = [c for c in courses_for(session, sem) if c["cls"] in classes]
        seen = {(c["cls"], c["code"]) for c in courses}
        for (d, p, cl), s in grid.items():                # general courses in the key too
            if (cl, s["code"]) not in seen:
                courses.append({"cls": cl, "code": s["code"], "title": s["title"] or "General course",
                                "ch": None, "lecturers": s["lecturers"] or ["(General)"]})
                seen.add((cl, s["code"]))
        inst, dept = A.setting("institution"), A.setting("department")
        if fmt == "pdf":
            buf = ttcore.build_pdf(meta, classes, grid, courses, inst, dept, A.logo_file())
        elif fmt == "docx":
            buf = ttcore.build_docx(meta, classes, grid, courses, inst, dept, A.logo_file())
        else:
            buf = ttcore.build_xlsx(meta, classes, grid, courses, inst, dept)
        return send_file(buf, as_attachment=True, mimetype=A.MIME[fmt],
                         download_name=f"Time_Table_{sem}_Semester_{session.replace('/', '-')}.{fmt}")
