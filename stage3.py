"""Stage 3: Student Register (by level) and Success Failure Rate (Accreditation)."""
import re
from datetime import datetime

import json
import os

from flask import abort, flash, redirect, render_template, request, send_file, url_for

import broadsheet_pdf

from savedwork import matrics_in

SCHEMA = """
CREATE TABLE IF NOT EXISTS register (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    matric TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL DEFAULT '',
    programme TEXT NOT NULL DEFAULT '',      -- ND / HND
    mode TEXT NOT NULL DEFAULT '',           -- Full Time / Part Time
    entry_session TEXT NOT NULL DEFAULT '',  -- e.g. 2025/2026
    source TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
"""
LEVEL_TABS = ["ND I", "ND II", "HND I", "HND II"]
MATRIC_RE = re.compile(r"^\s*(\d{2})\s*([A-Z]{2,6})\s*\d{2,4}\s*$", re.I)


def parse_matric(matric):
    """25HCE001 -> ('HND', 'Full Time', '2025/2026');  24PCE010 -> ('ND', 'Part Time', '2024/2025')."""
    m = MATRIC_RE.match(str(matric or ""))
    if not m:
        return "", "", ""
    yy, letters = int(m.group(1)), m.group(2).upper()
    year = 2000 + yy
    if letters.startswith("H"):
        prog, pt = "HND", "P" in letters[1:3]
    else:
        prog, pt = "ND", letters.startswith("P")
    return prog, ("Part Time" if pt else "Full Time"), f"{year}/{year + 1}"


GOOD_MATRIC = re.compile(r"^\d{2}[A-Z]{3,4}\d{3}$")     # e.g. 23NCE016, 24HPCE003


def classify(rows, session):
    """Place every register row for a session (v2.8).
    Returns [(row, level, info)] where info = {key, prog, mode, entry, flag, sort, group}.
    key   = ND I / ND II / HND I / HND II, or "Rerunners" (past their final year).
    A badly written matric (no year can be read) takes the year, ND/HND and mode of the
    readable matric just ABOVE it in the register (the order names were imported / added),
    and is marked flag=True ("check matric")."""
    ordered = sorted(rows, key=lambda r: r["id"])
    out, prev = [], None
    pending = []                      # bad matrics before the first readable one
    for r in ordered:
        if (r["source"] or "").startswith("freshers:") and r["programme"] and r["entry_session"]:
            rec = {"prog": r["programme"], "mode": r["mode"], "entry": r["entry_session"], "flag": False,
                   "sort": r["matric"]}                # v4.6: set by the HOD / Examiner / Admin when uploaded
            out.append((r, rec))
            continue
        prog, mode, entry = parse_matric(r["matric"])
        good = bool(prog) and bool(GOOD_MATRIC.match(r["matric"] or ""))
        if not good and not prev and prog:          # badly written, nobody above: use what can be read
            rec = {"prog": prog, "mode": r["mode"] or mode, "entry": entry, "flag": True, "sort": r["matric"]}
            out.append((r, rec))
            continue
        if good:
            rec = {"prog": prog, "mode": r["mode"] or mode, "entry": entry, "flag": False, "sort": r["matric"]}
            prev = (rec, r["matric"])
            for pr in pending:                     # nothing above them: follow the first one below
                pr[1].update(prog=prog, entry=entry, mode=pr[0]["mode"] or rec["mode"], sort=r["matric"] + "~")
            pending = []
        elif prev:
            f, fm = prev
            rec = {"prog": f["prog"], "mode": r["mode"] or f["mode"], "entry": f["entry"], "flag": True,
                   "sort": fm + "~" + str(r["id"]).zfill(8)}
        else:
            rec = {"prog": r["programme"], "mode": r["mode"], "entry": r["entry_session"], "flag": True,
                   "sort": "~" + r["matric"]}
            pending.append((r, rec))
        out.append((r, rec))
    res = []
    for r, rec in out:
        lv = level_in(rec["prog"], rec["entry"], session)
        rec["key"] = lv if lv in LEVEL_TABS else "Rerunners"
        yr = (rec["entry"] or "")[:4]
        rec["group"] = f"{yr} SET — {rec['prog'] or '?'}" if yr else "SET NOT KNOWN"
        rec["year"] = yr
        res.append((r, lv if rec["key"] != "Rerunners" else rec["group"], rec))
    return res


def ordered_for(items, tab):
    """Display order: rerunners newest set first (ND before HND, Full Time before Part Time)."""
    if tab == "Rerunners":
        return sorted(items, key=lambda x: (-(int(x[2]["year"]) if x[2]["year"].isdigit() else 0),
                                            0 if x[2]["prog"] == "ND" else 1,
                                            {"Full Time": 0, "Part Time": 1}.get(x[2]["mode"], 2), x[2]["sort"]))
    return sorted(items, key=lambda x: x[2]["sort"])


def level_in(prog, entry_session, session):
    """Level of a student in a given session, e.g. HND entered 2024/2025 -> HND II in 2025/2026."""
    try:
        e, s = int(entry_session[:4]), int(session[:4])
    except (TypeError, ValueError):
        return ""
    y = s - e + 1
    if not prog or y < 1:
        return ""
    if y > 2:
        return f"{prog} graduated / beyond"
    return f"{prog} {'I' * y}"


def register(A):
    app = A.app
    db, now, log = A.db, A.now, A.log
    current_user, is_reviewer = A.current_user, A.is_reviewer
    login_required, roles_required = A.login_required, A.roles_required
    X = A.X

    con = A.connect()
    con.executescript(SCHEMA)
    con.commit()
    con.close()

    def this_session():
        r = db().execute("SELECT session FROM sheets ORDER BY session DESC LIMIT 1").fetchone()
        if r:
            return r["session"]
        y = datetime.now().year if datetime.now().month >= 9 else datetime.now().year - 1
        return f"{y}/{y + 1}"

    def upsert(matric, name, prog="", mode="", entry="", source="", overwrite_name=True):
        """Add or update one student. Returns 'added' / 'updated' / 'same'."""
        matric = " ".join(str(matric).upper().split()).replace(" ", "")
        name = " ".join(str(name or "").upper().split())
        p2, m2, e2 = parse_matric(matric)
        prog, mode, entry = prog or p2, mode or m2, entry or e2
        old = db().execute("SELECT * FROM register WHERE matric=?", (matric,)).fetchone()
        if not old:
            db().execute("INSERT INTO register(matric, name, programme, mode, entry_session, source, updated_at)"
                         " VALUES(?,?,?,?,?,?,?)", (matric, name, prog, mode, entry, source, now()))
            return "added"
        new_name = name if (name and (overwrite_name or not old["name"])) else old["name"]
        vals = (new_name, prog or old["programme"], mode or old["mode"], entry or old["entry_session"])
        if vals == (old["name"], old["programme"], old["mode"], old["entry_session"]):
            return "same"
        db().execute("UPDATE register SET name=?, programme=?, mode=?, entry_session=?, updated_at=? WHERE id=?",
                     (*vals, now(), old["id"]))
        return "updated"

    A.reg_upsert = upsert                                     # 3.0 Dec: the Student Register edited on the phone

    # ============================================================ register ==
    @app.route("/register-book")
    @login_required
    def student_register():
        a = request.args
        session = a.get("session") or this_session()
        tab = a.get("level", "HND I")
        mode = a.get("mode", "")
        term = (a.get("q") or "").strip().upper()
        if tab == "Others":
            tab = "Rerunners"
        rows = db().execute("SELECT * FROM register").fetchall()
        counts = {t: 0 for t in LEVEL_TABS + ["Rerunners"]}
        shown = []
        for r, lv, info in classify(rows, session):
            counts[info["key"]] += 1
            if info["key"] != tab and tab != "All":
                continue
            if mode and info["mode"] != mode:
                continue
            if term and term not in r["matric"] and term not in r["name"]:
                continue
            shown.append((r, lv, info))
        shown = ordered_for(shown, tab)
        sessions = sorted({r["entry_session"] for r in rows if r["entry_session"]} | {session, this_session()},
                          reverse=True)
        return render_template("register_book.html", rows=shown, counts=counts, session=session, tab=tab,
                               mode=mode, q=term, tabs=LEVEL_TABS + ["Rerunners", "All"], total=len(rows),
                               sessions=sessions, can_delete=is_reviewer())

    def back_to():
        a = request.form
        return url_for("student_register", session=a.get("session"), level=a.get("level"),
                       mode=a.get("mode") or None, q=a.get("q") or None)

    @app.route("/register-book/import", methods=["POST"])
    @login_required
    def register_import():
        file = request.files.get("file")
        if not file or not file.filename:
            flash("Choose a Word, Excel, CSV or PDF file with Matric No. and Name.", "error")
            return redirect(back_to())
        try:
            rows, lines = A.read_file(file)
        except Exception as exc:                  # noqa: BLE001
            flash(f"Could not read {file.filename}: {exc}", "error")
            return redirect(back_to())
        info, _ = A.detect_heading(lines)
        h_prog = "HND" if str(info.get("level", "")).startswith("HND") else ("ND" if info.get("level") else "")
        h_entry = ""
        if info.get("session") and info.get("level"):
            y = 2 if re.search(r"\bII\b", info["level"]) else 1
            try:
                st = int(info["session"][:4]) - (y - 1)
                h_entry = f"{st}/{st + 1}"
            except ValueError:
                h_entry = ""
        found = []
        try:
            _, headers, start = A.find_header(rows)
            m = A.guess_mapping(headers)
            for r in A.data_rows(rows, start, m.get("matric", 0)):
                mat = r[m["matric"]] if m.get("matric") is not None and m["matric"] < len(r) else ""
                nm = r[m["name"]] if m.get("name") is not None and m["name"] < len(r) else ""
                if matrics_in(mat):
                    found.append((matrics_in(mat)[0], nm))
        except ValueError:
            pass
        if not found:                               # no header: any row with a matric + text beside it
            for r in rows:
                for j, cval in enumerate(r):
                    ms = matrics_in(cval)
                    if ms:
                        name = next((str(x) for x in r[j + 1:] if re.search(r"[A-Za-z]{2}", str(x or ""))), "")
                        found.append((ms[0], name))
                        break
        stats = {"added": 0, "updated": 0, "same": 0}
        for mat, nm in found:
            p, md, e = parse_matric(mat)
            stats[upsert(mat, nm, p or h_prog, md or info.get("programme", ""), e or h_entry,
                         source=file.filename)] += 1
        log("register import", detail=f"{file.filename}: {stats}")
        db().commit()
        if not found:
            flash(f"No matric numbers were found in {file.filename}.", "warn")
        else:
            flash(f"{file.filename}: {stats['added']} added, {stats['updated']} updated, "
                  f"{stats['same']} already in the register.", "ok")
        return redirect(back_to())

    # ------------------------------------------------ v4.6 new freshers ---
    @app.route("/register-book/freshers", methods=["POST"])
    @login_required
    def register_freshers():
        """The HOD / Examiner / Admin upload a list of new students with just the session, level and mode —
        everybody then finds them: "Type the scores" lists them by session and level."""
        if not is_reviewer():
            abort(403)
        f = request.form
        ses = A.clean_session(f.get("fsession"))
        level = f.get("flevel") if f.get("flevel") in LEVEL_TABS else ""
        mode = f.get("fmode") if f.get("fmode") in ("Full Time", "Part Time") else ""
        file = request.files.get("file")
        if not (ses and level and mode):
            flash("Choose the session, level and Full Time / Part Time of the new students.", "error")
            return redirect(back_to())
        if not file or not file.filename:
            flash("Choose the Excel, Word, CSV or PDF list of the new students (Matric No. and Name).", "error")
            return redirect(back_to())
        try:
            rows, _lines = A.read_file(file)
        except Exception as exc:                  # noqa: BLE001
            flash(f"Could not read {file.filename}: {exc}", "error")
            return redirect(back_to())
        prog = level.split()[0]
        yr = 2 if level.endswith("II") else 1
        st = int(ses[:4]) - (yr - 1)
        entry = f"{st}/{st + 1}"
        found = []
        try:
            _, headers, start = A.find_header(rows)
            m = A.guess_mapping(headers)
            if m.get("matric") is not None:
                for r in rows[start:]:
                    cell = lambda i: "" if i is None or i >= len(r) or r[i] is None else str(r[i]).strip()  # noqa: E731
                    mat, nm = cell(m["matric"]), cell(m.get("name"))
                    mat = "".join(mat.upper().split())
                    if len(mat) >= 4 and re.search(r"\d", mat) and re.search(r"[A-Za-z]{2}", nm):
                        found.append((mat, nm))
        except ValueError:
            pass
        if not found:
            for r in rows:
                for j, cval in enumerate(r):
                    ms = matrics_in(cval)
                    if ms:
                        name = next((str(x) for x in r[j + 1:] if re.search(r"[A-Za-z]{2}", str(x or ""))), "")
                        found.append((ms[0], name))
                        break
        stats = {"added": 0, "updated": 0, "same": 0}
        for mat, nm in found:
            stats[upsert(mat, nm, prog, mode, entry, source=f"freshers: {file.filename}")] += 1
            db().execute("UPDATE register SET programme=?, mode=?, entry_session=?, source=? WHERE matric=?",
                         (prog, mode, entry, f"freshers: {file.filename}", "".join(mat.upper().split())))
        log("freshers uploaded", detail=f"{level} {mode} {ses} — {file.filename}: {stats}")
        db().commit()
        if not found:
            flash(f"No students were found in {file.filename} — it needs a Matric No. column and a Name column.",
                  "warn")
            return redirect(back_to())
        flash(f"🎓 {level} {mode} {ses}: {stats['added']} new student(s) added, {stats['updated']} updated, "
              f"{stats['same']} already there. Every lecturer now gets them in \"Type the scores\".", "ok")
        return redirect(url_for("student_register", session=ses, level=level, mode=mode))

    @app.route("/register-book/freshers-template.xlsx")
    @login_required
    def register_freshers_template():
        import io
        from openpyxl import Workbook
        from openpyxl.styles import Font
        wb = Workbook()
        ws = wb.active
        ws.title = "New students"
        ws.append(["S/N", "Matric No.", "Name"])
        for c in ws[1]:
            c.font = Font(bold=True)
        for i in range(1, 4):
            ws.append([i, "", ""])
        ws.column_dimensions["B"].width = 18
        ws.column_dimensions["C"].width = 40
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        return send_file(buf, as_attachment=True, download_name="New_students_template.xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    @app.route("/register-book/from-saved", methods=["POST"])
    @login_required
    def register_from_saved():
        u = current_user()
        q = ("SELECT sc.matric, sc.name, s.programme FROM scores sc JOIN sheets s ON s.id=sc.sheet_id")
        args = ()
        if not is_reviewer(u):
            q += " WHERE s.owner_id=?"
            args = (u["id"],)
        stats = {"added": 0, "updated": 0, "same": 0}
        seen = set()
        for r in db().execute(q + " ORDER BY s.updated_at DESC", args):
            if r["matric"] in seen or not matrics_in(r["matric"]):
                continue
            seen.add(r["matric"])
            stats[upsert(r["matric"], r["name"], source="saved results", overwrite_name=False)] += 1
        log("register from saved", detail=str(stats))
        db().commit()
        flash(f"From saved results: {stats['added']} new student(s) added, {stats['updated']} filled in, "
              f"{stats['same']} already there.", "ok")
        return redirect(back_to())

    @app.route("/register-book/save", methods=["POST"])
    @login_required
    def register_save():
        f = request.form
        changed, clash, deleted = 0, [], 0
        for key in f:
            m = re.match(r"rm_(\d+)$", key)
            if not m:
                continue
            rid = int(m.group(1))
            old = db().execute("SELECT * FROM register WHERE id=?", (rid,)).fetchone()
            if not old:
                continue
            if f.get(f"del_{rid}"):
                if is_reviewer():
                    db().execute("DELETE FROM register WHERE id=?", (rid,))
                    deleted += 1
                continue
            mat = "".join(f.get(key, "").upper().split())
            name = " ".join(f.get(f"rn_{rid}", "").upper().split())
            mode = f.get(f"rmode_{rid}", old["mode"])
            if not mat:
                continue
            if (mat, name, mode) == (old["matric"], old["name"], old["mode"]):
                continue
            if mat != old["matric"] and db().execute("SELECT 1 FROM register WHERE matric=? AND id<>?",
                                                     (mat, rid)).fetchone():
                clash.append(mat)
                continue
            p, _, e = parse_matric(mat)
            db().execute("UPDATE register SET matric=?, name=?, mode=?, programme=?, entry_session=?, updated_at=?"
                         " WHERE id=?", (mat, name, mode, p or old["programme"], e or old["entry_session"], now(), rid))
            changed += 1
        new_m = "".join(f.get("new_matric", "").upper().split())
        if new_m:
            if not matrics_in(new_m):
                flash(f"'{new_m}' does not look like a matric number.", "error")
            else:
                r = upsert(new_m, f.get("new_name", ""), source="typed")
                flash(f"{new_m} {'added' if r == 'added' else 'already in the register — updated'}.", "ok")
        log("register edit", detail=f"{changed} changed, {deleted} deleted")
        db().commit()
        if changed or deleted:
            flash(f"Saved {changed} change(s)" + (f", deleted {deleted}" if deleted else "") + ".", "ok")
        if clash:
            flash("Already in the register (not changed): " + ", ".join(clash), "error")
        return redirect(back_to())

    @app.route("/register-book/export.<fmt>")
    @login_required
    def register_export(fmt):
        if fmt not in ("pdf", "docx", "xlsx"):
            abort(404)
        a = request.args
        session = a.get("session") or this_session()
        tab = a.get("level", "HND I")
        mode = a.get("mode", "")
        if tab == "Others":
            tab = "Rerunners"
        rows = db().execute("SELECT * FROM register").fetchall()
        groups = {}
        items = [x for x in classify(rows, session)
                 if tab in ("All", x[2]["key"]) and not (mode and x[2]["mode"] != mode)]
        main = ordered_for([x for x in items if x[2]["key"] != "Rerunners"], "")
        rer = ordered_for([x for x in items if x[2]["key"] == "Rerunners"], "Rerunners")
        for r, lv, info in main + rer:
            label = lv if info["key"] != "Rerunners" else f"RERUNNERS — {info['group']}"
            groups.setdefault((label, info["mode"] or "Mode not stated"), []).append(r)
        order = {t: i for i, t in enumerate(LEVEL_TABS)}
        sections = []
        for (lv, md) in sorted(groups, key=lambda k: (order.get(k[0], 9), k[0] if k[0] in order else "",
                                                       0 if k[0] in order else list(groups).index(k), k[1])):
            people = groups[(lv, md)]
            tag = " (PART - TIME)" if md == "Part Time" else (" (FULL - TIME)" if md == "Full Time" else "")
            pre = f"PROGRAMME/LEVEL: {lv.upper()}{tag}" if lv in order else f"{lv.upper()}{tag}"
            sections.append({"pre": [pre],
                             "headers": ["S/N", "Matric No.", "Student Name"],
                             "rows": [[i, p["matric"], p["name"]] for i, p in enumerate(people, 1)],
                             "widths": [1.5, 4.0, 12.2], "left": {2}})
        if not sections:
            flash("Nobody to export for this selection.", "warn")
            return redirect(url_for("student_register", session=session, level=tab, mode=mode or None))
        dept = X.dept_line(A.setting("department"))
        buf = X.report(fmt, A.setting("institution"), [dept, f"{session} STUDENT REGISTER"], sections,
                       A.logo_file())
        name = f"Student_Register_{tab.replace(' ', '')}_{session.replace('/', '-')}.{fmt}"
        return send_file(buf, as_attachment=True, download_name=name, mimetype=A.MIME[fmt])

    # ====================================== Success Failure Rate (Accreditation)
    def accred_data(session, level, mode, approved_only):
        q = "SELECT * FROM sheets s WHERE session=? AND level=?" + A.sheet_scope()
        args = [session, level]
        if mode:
            q += " AND LOWER(COALESCE(programme,''))=LOWER(?)"
            args.append(mode)
        if approved_only:
            q += " AND status='APPROVED'"
        latest = {}
        for s in db().execute(q + " ORDER BY updated_at", args):   # one row per course (latest wins)
            key = (" ".join(s["course_code"].upper().split()), s["semester"])
            latest[key] = s
        groups = {}
        for (code, sem), s in sorted(latest.items(), key=lambda kv: kv[0][0]):
            rows = A.sheet_scores(s["id"])
            reg = len(rows)
            passes = sum(1 for r in rows if r["total"] is not None and not r["no_att"] and r["total"] >= 40)
            pct = int(round(passes / reg * 100)) if reg else 0
            groups.setdefault(sem, []).append({"code": code, "name": s["course_title"] or "", "reg": reg,
                                               "passes": passes, "fails": reg - passes, "pct": pct,
                                               "id": s["id"]})
        out = []
        for sem in [x for x in ("First", "Second") if x in groups] + [x for x in groups if x not in ("First", "Second")]:
            cs = groups[sem]
            overall = round(sum(c["pct"] for c in cs) / len(cs), 1) if cs else 0.0
            ordw = {"First": "1ST", "Second": "2ND"}.get(sem, sem.upper())
            out.append({"sem": sem.upper(), "desc": f"{level.upper()} {ordw} SEMESTER {session}, SESSION ({session[:4]} SET)",
                        "courses": cs, "overall": overall})
        return out

    def accred_choices():
        rows = db().execute("SELECT DISTINCT session, level, programme FROM sheets ORDER BY session DESC").fetchall()
        return (sorted({r["session"] for r in rows}, reverse=True),
                sorted({r["level"] for r in rows}),
                sorted({r["programme"] for r in rows if r["programme"]}))

    # ---- broadsheet(s) PDF source ------------------------------------------
    def bs_path():
        os.makedirs(os.path.join(A.DATA_DIR, "uploads"), exist_ok=True)
        return os.path.join(A.DATA_DIR, "uploads", f"broadsheets_{current_user()['id']}.json")

    def bs_load():
        try:
            with open(bs_path(), encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return None

    LEVEL_ORDER = {"ND I": 1, "ND II": 2, "ND III": 3, "HND I": 4, "HND II": 5, "HND III": 6}

    def bs_groups(store, pass_mark):
        """One section per uploaded broadsheet, ordered by level, session, semester."""
        out = []
        sheets = sorted(store["sheets"], key=lambda b: (LEVEL_ORDER.get(b["head"]["level"], 9),
                                                        b["head"]["session"],
                                                        0 if b["head"]["semester"] == "First" else 1))
        for b in sheets:
            h = b["head"]
            cs, pcts = [], []
            for c in b["courses"]:
                reg, passes, fails, pct = broadsheet_pdf.course_stats(c, pass_mark)
                pcts.append(pct)
                cs.append({"code": c["code"], "name": c["title"], "reg": reg, "passes": passes,
                           "fails": fails, "pct": pct, "id": None})
            overall = round(sum(pcts) / len(pcts), 1) if pcts else 0.0
            ordw = {"First": "1ST", "Second": "2ND"}.get(h["semester"], "")
            y = 2 if re.search(r"\bII\b", h["level"]) else (3 if re.search(r"\bIII\b", h["level"]) else 1)
            try:
                set_year = int(h["session"][:4]) - (y - 1)
            except ValueError:
                set_year = ""
            out.append({"sem": (h["semester"] or "").upper(), "file": b["file"],
                        "desc": f"{h['level']} {ordw} SEMESTER {h['session']}, SESSION ({set_year} SET)".replace("  ", " "),
                        "courses": cs, "overall": overall, "level": h["level"], "session": h["session"],
                        "department": h["department"]})
        return out

    A.sfr_bs_path, A.sfr_bs_load = bs_path, bs_load
    A.sfr_data, A.sfr_choices = accred_data, accred_choices      # 3.0 Dec: the phone's offline view               # 3.0 Nov: the OCR reading saves here too

    @app.route("/accreditation/upload", methods=["POST"])
    @roles_required("admin", "hod", "examiner")
    def accreditation_upload():
        files = [f for f in request.files.getlist("files") if f and f.filename]
        if not files:
            flash("Choose one or more broadsheet PDFs or photos (hold Ctrl or Shift to pick several).", "error")
            return redirect(url_for("accreditation", src="bs"))
        sheets, errors = [], []
        raw, scans, photos = [], [], []
        import ocrsheet
        for f in files:
            low = f.filename.lower()
            if low.endswith((".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff")):
                photos.append((f.filename, f.read()))           # 3.0 Nov: photos of the pages -> OCR
                continue
            if not low.endswith(".pdf"):
                errors.append(f"{f.filename}: not a PDF or a photo")
                continue
            try:
                data = f.read()
                if not ocrsheet.pdf_has_text(data):
                    scans.append((f.filename, data))           # 3.0 Nov: a scanned PDF -> OCR
                    continue
                raw.append((f.filename, data))
                b = broadsheet_pdf.parse(data, f.filename)
                if not b["courses"]:
                    raise ValueError("no course columns found")
                sheets.append(b)
            except Exception as exc:            # noqa: BLE001 - reported, others continue
                errors.append(f"{f.filename}: {exc}")
        ocr_docs = [[s] for s in scans] + ([sorted(photos, key=lambda x: x[0].lower())] if photos else [])
        if sheets:
            old = bs_load() or {}
            kept = [b for b in old.get("sheets", []) if b.get("ocr") and not any(
                b["head"] == n["head"] for n in sheets)]               # sheets read with OCR stay
            with open(bs_path(), "w", encoding="utf-8") as fh:
                json.dump({"sheets": kept + sheets, "uploaded": now()}, fh)
            if getattr(A, "semres_keep", None):            # v4.7: the same PDFs make the students' semester results
                try:
                    A.semres_keep(raw)
                except Exception:                          # noqa: BLE001
                    pass
            log("accreditation broadsheets", detail=", ".join(b["file"] for b in sheets))
            db().commit()
            flash(f"Read {len(sheets)} broadsheet(s): " + "; ".join(
                f"{b['head']['level']} {b['head']['semester']} {b['head']['session']} "
                f"({len(b['courses'])} courses, {b['students']} students)" for b in sheets), "ok")
        if errors:
            flash("Skipped: " + " | ".join(errors), "warn")
        if ocr_docs:                                               # 3.0 Nov: scanned pages are read with OCR
            why = ocrsheet.available()
            if why:
                flash(f"The scanned pages / photos could not be read: {why}", "error")
            else:
                jid = A.sfr_ocr_start(ocr_docs, request.form.get("pm"))
                return redirect(url_for("sfr_ocr_job", jid=jid))
        return redirect(url_for("accreditation", src="bs", pm=request.form.get("pm") or None))

    @app.route("/accreditation/clear", methods=["POST"])
    @roles_required("admin", "hod", "examiner")
    def accreditation_clear():
        if os.path.exists(bs_path()):
            os.remove(bs_path())
        flash("Uploaded broadsheets cleared.", "ok")
        return redirect(url_for("accreditation", src="bs"))

    def pass_mark():
        v = A.to_num(request.args.get("pm"))
        return v if v is not None and 0 < v <= 100 else 40.0

    @app.route("/accreditation")
    @roles_required("admin", "hod", "examiner")
    def accreditation():
        sessions, levels, modes = accred_choices()
        a = request.args
        src = "bs" if a.get("src") == "bs" else "saved"
        sel = {"session": a.get("session") or (sessions[0] if sessions else ""),
               "level": a.get("level") or (levels[0] if levels else ""),
               "mode": a.get("mode", ""), "approved": a.get("approved", "")}
        store = bs_load()
        pm = pass_mark()
        if src == "bs":
            groups = bs_groups(store, pm) if store else []
        else:
            groups = accred_data(sel["session"], sel["level"], sel["mode"], sel["approved"] == "1") \
                if sel["session"] and sel["level"] else []
        return render_template("accreditation.html", sessions=sessions, levels=levels, modes=modes,
                               sel=sel, groups=groups, src=src, store=store, pm=pm)

    @app.route("/accreditation/export.<fmt>")
    @roles_required("admin", "hod", "examiner")
    def accreditation_export(fmt):
        if fmt not in ("pdf", "docx", "xlsx"):
            abort(404)
        a = request.args
        session, level, mode = a.get("session", ""), a.get("level", ""), a.get("mode", "")
        dept_name = A.setting("department")
        if a.get("src") == "bs":
            store = bs_load()
            groups = bs_groups(store, pass_mark()) if store else []
            if groups:
                level = ", ".join(dict.fromkeys(g["level"] for g in groups))
                session = ", ".join(dict.fromkeys(g["session"] for g in groups))
                dept_name = groups[0]["department"] or dept_name
        else:
            groups = accred_data(session, level, mode, a.get("approved") == "1")
        if not groups:
            flash("Nothing to export for this selection.", "warn")
            return redirect(url_for("accreditation", **a))
        sections = []
        for g in groups:
            sections.append({
                "pre": [f"SEMESTER: {g['sem'].replace(' SEMESTER', '')}", g["desc"]],
                "headers": ["S/n", "Course code", "Course Name", "Registered Student",
                            "No. of Passes", "No. of Failures", "% Success"],
                "rows": [[i, c["code"], c["name"], c["reg"], c["passes"], c["fails"], c["pct"]]
                         for i, c in enumerate(g["courses"], 1)],
                "widths": [1.0, 1.9, 6.5, 2.5, 1.8, 1.9, 2.0], "left": {2},
                "post": [f"OVERALL SUCCESS RATE = {g['overall']:.2f}%"]})
        prog = level.upper() + (f" ({mode.upper()})" if mode else "")
        lines = [X.dept_line(dept_name), f"PROGRAMME: {prog}", "SUCCESS FAILURE RATE",
                 f"SESSION: {session}"]
        buf = X.report(fmt, A.setting("institution").upper(), lines, sections, A.logo_file())
        log("accreditation export", detail=f"{level} {session} {fmt}")
        db().commit()
        return send_file(buf, as_attachment=True, mimetype=A.MIME[fmt],
                         download_name="Success_Failure_Rate_" + re.sub(r"[^A-Za-z0-9-]+", "_",
                                                                      f"{level}_{session}".replace("/", "-")) + f".{fmt}")

    # ============================================================ All Grade ==
    GRADES = ["A", "AB", "B", "BC", "C", "CD", "D", "E", "F"]

    def grade_data(a):
        """Semesters -> courses -> students (matric, name, score, grade), from the
        saved results or the uploaded broadsheets, in the same order as the report."""
        out = []
        if a.get("src") == "bs":
            store = bs_load()
            if not store:
                return out
            groups = bs_groups(store, pass_mark())
            sheets = sorted(store["sheets"], key=lambda b: (LEVEL_ORDER.get(b["head"]["level"], 9),
                                                            b["head"]["session"],
                                                            0 if b["head"]["semester"] == "First" else 1))
            for g, b in zip(groups, sheets):
                courses = []
                for c in b["courses"]:
                    if "students" not in c:
                        raise ValueError("re-upload the broadsheets (they were read by an older version)")
                    people = []
                    for m, name, score, grade in c["students"]:
                        if not grade and score is not None:
                            grade = A.grade_for(int(round(score)))[0]
                        people.append((m, name, score, grade))
                    courses.append({"code": c["code"], "title": c["title"], "students": people})
                out.append({"desc": g["desc"], "sem": g["sem"], "courses": courses})
        else:
            for g in accred_data(a.get("session", ""), a.get("level", ""), a.get("mode", ""),
                                 a.get("approved") == "1"):
                courses = []
                for c in g["courses"]:
                    rows = A.sheet_scores(c["id"])
                    people = [(r["matric"], r["name"], r["total"],
                               "No ATT" if r["no_att"] else (r["grade"] or ("ABS" if r["total"] is None else "")))
                              for r in rows]
                    courses.append({"code": c["code"], "title": c["name"], "students": people})
                out.append({"desc": g["desc"], "sem": g["sem"], "courses": courses})
        return out

    def score_txt(v):
        if v is None:
            return "ABS"
        v = float(v)
        return f"{int(v):02d}" if v.is_integer() else f"{v:g}"

    def grade_list_section(sem, c, grade, people, new_page=False, with_course=True):
        rows = sorted(people, key=lambda p: p[0])
        label = f"STUDENTS WITH GRADE {grade} ({len(rows)})"
        if with_course:
            pre = [f"{c['code']} — {(c['title'] or '').upper()}".strip(" —"), sem["desc"], label]
        else:
            pre = [label]
        return {"pre": pre, "headers": ["S/N", "Matric No.", "Student Name", "Score", "Grade"],
                "rows": [[i, p[0], p[1], score_txt(p[2]), p[3]] for i, p in enumerate(rows, 1)],
                "widths": [1.3, 3.4, 9.0, 2.0, 2.0], "left": {2}, "new_page": new_page}

    def summary_section(sem, c, new_page):
        counts = {g: 0 for g in GRADES}
        other = 0
        for p in c["students"]:
            if p[3] in counts:
                counts[p[3]] += 1
            else:
                other += 1
        headers = GRADES + (["ABS / Other"] if other else []) + ["Total"]
        row = [counts[g] for g in GRADES] + ([other] if other else []) + [len(c["students"])]
        w = round(17.6 / len(headers), 2)
        return {"pre": [f"{c['code']} — {(c['title'] or '').upper()}".strip(" —"), sem["desc"],
                        "GRADE SUMMARY"],
                "headers": headers, "rows": [row], "widths": [w] * len(headers), "new_page": new_page}

    def course_sections(sem, c, grades, first):
        secs = [summary_section(sem, c, new_page=not first)]
        for g in grades:
            people = [p for p in c["students"] if p[3] == g]
            if people:                               # empty grades are left out
                secs.append(grade_list_section(sem, c, g, people, with_course=False))
        return secs

    @app.route("/accreditation/grades.<fmt>")
    @roles_required("admin", "hod", "examiner")
    def accreditation_grades(fmt):
        import io
        import zipfile
        if fmt not in ("pdf", "docx", "xlsx"):
            abort(404)
        a = request.args
        back = url_for("accreditation", **{k: v for k, v in a.items() if k in
                                            ("src", "pm", "session", "level", "mode", "approved")})
        try:
            sems = grade_data(a)
        except ValueError as exc:
            flash(str(exc).capitalize() + ".", "warn")
            return redirect(back)
        grade = a.get("grade", "ALL")
        grades = GRADES if grade == "ALL" else [grade]
        pick = a.get("course", "ALL")              # "ALL" or "<semester index>:<code>"
        chosen = []
        for si, sem in enumerate(sems):
            for c in sem["courses"]:
                if pick == "ALL" or pick == f"{si}:{c['code']}":
                    chosen.append((sem, c))
        if not chosen:
            flash("Nothing to generate — analyse saved results or upload broadsheets first.", "warn")
            return redirect(back)
        logo = A.logo_file()
        inst = A.setting("institution").upper()
        dept = X.dept_line(A.setting("department"))
        title_line = "ALL GRADE" if grade == "ALL" else (
            "STUDENTS WHO FAILED (GRADE F)" if grade == "F" else f"STUDENTS WITH GRADE {grade}")

        def build(sections, extra_line=None):
            lines = [dept, title_line] + ([extra_line] if extra_line else [])
            return X.report(fmt, inst, lines, sections, logo)

        def safe(n):
            return re.sub(r'[\\/:*?"<>|]+', " ", n).strip()

        def one_course_name(sem, c):
            dup = sum(1 for s2, c2 in chosen if c2["code"] == c["code"]) > 1
            return safe(c["code"] + (f" {sem['desc'].split(',')[0]}" if dup else ""))

        mode = a.get("output", "one")
        files = []
        if mode == "per_grade":
            for g in grades:
                secs = []
                for sem, c in chosen:
                    people = [p for p in c["students"] if p[3] == g]
                    if people:
                        secs.append(grade_list_section(sem, c, g, people, new_page=bool(secs)))
                if secs:
                    lines = [dept, "STUDENTS WHO FAILED (GRADE F)" if g == "F" else f"STUDENTS WITH GRADE {g}"]
                    files.append((f"Grade {g}.{fmt}", X.report(fmt, inst, lines, secs, logo)))
        elif mode == "per_course":
            for sem, c in chosen:
                secs = course_sections(sem, c, grades, True)
                if len(secs) > 1 or grade == "ALL":
                    files.append((f"{one_course_name(sem, c)}.{fmt}", build(secs)))
        else:
            secs = []
            for sem, c in chosen:
                secs += course_sections(sem, c, grades, not secs)
            files.append((None, build(secs)))
        if not files or (mode != "one" and all(f[1] is None for f in files)):
            flash(f"No student has grade {grade} in the chosen course(s).", "warn")
            return redirect(back)
        log("all grade export", detail=f"grade={grade} course={pick} output={mode} {fmt}")
        db().commit()
        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        base = "All_Grade" if grade == "ALL" else ("Failed_students" if grade == "F" else f"Grade_{grade}")
        if len(files) == 1:
            name = files[0][0] or f"{base}_{stamp}.{fmt}"
            if pick != "ALL" and mode == "one":
                name = f"{base}_{safe(chosen[0][1]['code']).replace(' ', '')}.{fmt}"
            return send_file(files[0][1], as_attachment=True, download_name=name, mimetype=A.MIME[fmt])
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for n, data in files:
                z.writestr(n, data.getvalue())
        buf.seek(0)
        return send_file(buf, as_attachment=True, mimetype="application/zip",
                         download_name=f"{base}_{'per_grade' if mode == 'per_grade' else 'per_course'}_{stamp}.zip")
