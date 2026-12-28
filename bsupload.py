"""BROADSHEET FROM MATRIC No. & TOTAL (v3.9.4) — another way to produce the Semester Detail Result Sheet.

On the Detail Result Sheet page the HOD / Admin / Examiner chooses the session, semester, class and mode,
then uploads the totals. Any of these is understood:
  * ONE Excel sheet laid out like a broadsheet:  Matric No | (Name) | CEC 101 | CEC 103 | ...  (a total
    under each course code; a blank cell = the student did not take that course, ABS = absent);
  * ONE Excel workbook with a worksheet per course (the worksheet named by its course code, e.g. "CEC 101"),
    each with Matric No | Total;
  * MANY files, one per course, named by the course code (e.g. CEC 101.xlsx), each with Matric No | Total
    (Excel, CSV, Word or PDF) — a blank total there = ABS.
Each course is kept as an approved result (filed in the folder "Broadsheet upload — ..."), so the Detail
Result Sheet, Summary, Course Statistics and the reports use it straight away. Uploading again replaces
what was uploaded before. A course whose lecturer's result is already approved is kept and not replaced.
"""
import io
import re

CODE_RE = re.compile(r"^\s*([A-Z]{3})\s*[-_]?\s*(\d{3})\b", re.I)
CODE_ANY = re.compile(r"\b([A-Z]{3})\s*[-_]?\s*(\d{3})\b", re.I)
ABS_RE = re.compile(r"^(ABS|AB|ABSENT)$", re.I)
MATRIC_LIKE = re.compile(r"\d{2}\s*[A-Z]{2,6}\s*\d{2,4}", re.I)


def ok_matric(mt):
    return len(mt) >= 5 and bool(re.search(r"\d", mt)) and bool(re.search(r"[A-Z/]", mt))


def pretty_code(a, b):
    return f"{a.upper()} {b}"


def norm_matric(m):
    return re.sub(r"\s+", "", str(m or "")).upper()


def cell(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return " ".join(str(v).split())


def tables_of(filename, data, read_file):
    """[(table name, rows of strings)] — every worksheet of an Excel workbook, else the one table."""
    name = (filename or "").lower()
    if name.endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        out = []
        for ws in wb.worksheets:
            rows = [[cell(c) for c in r] for r in ws.iter_rows(values_only=True)]
            if any(any(c for c in r) for r in rows):
                out.append((ws.title, rows))
        return out

    class F:                                       # read_file() wants a file-like upload
        def __init__(self):
            self.filename = filename

        def read(self):
            return data
    rows, lines = read_file(F())
    return [("\n".join(lines[:6]), [[cell(c) for c in r] for r in rows])]


def read_table(rows, hint):
    """One table -> {course code: {matric: total | 'ABS'}}, {matric: name}, layout, problem.
    hint = worksheet name / heading / file name, used for the course code of a Matric | Total table."""
    hdr_i = None
    for i, r in enumerate(rows[:25]):
        low = [c.lower() for c in r]
        if any(re.search(r"matric|reg\.?\s*no|registration|admission", c) for c in low):
            hdr_i = i
            break
    if hdr_i is None:                               # no heading row: the first row with a matric number
        for i, r in enumerate(rows[:25]):
            if any(MATRIC_LIKE.fullmatch(c.replace(" ", "")) for c in r if c):
                hdr_i = i - 1
                break
    if hdr_i is None:
        return {}, {}, "", "no Matric No. column was found"
    head = rows[hdr_i] if hdr_i >= 0 else []
    low = [c.lower() for c in head]
    mi = next((j for j, c in enumerate(low) if re.search(r"matric|reg\.?\s*no|registration|admission", c)), None)
    ni = next((j for j, c in enumerate(low) if re.search(r"\bname", c)), None)
    code_cols = {}
    for j, c in enumerate(head):
        m = CODE_RE.match(c or "")
        if m and j != mi:
            code_cols[j] = pretty_code(m.group(1), m.group(2))
    body = rows[hdr_i + 1:]
    if mi is None:                                  # headless: the column holding matric numbers
        for r in body[:5]:
            mi = next((j for j, c in enumerate(r) if MATRIC_LIKE.fullmatch(c.replace(" ", ""))), None)
            if mi is not None:
                break
    if mi is None:
        return {}, {}, "", "no Matric No. column was found"
    names, out = {}, {}
    if code_cols:                                   # broadsheet layout: a column per course
        layout = "broadsheet"
        for r in body:
            mt = norm_matric(r[mi] if mi < len(r) else "")
            if not ok_matric(mt):
                continue
            if ni is not None and ni < len(r) and r[ni]:
                names[mt] = r[ni]
            for j, code in code_cols.items():
                v = r[j].strip() if j < len(r) and r[j] else ""
                if not v or v in ("-", "—", "–"):
                    continue                        # not taken
                out.setdefault(code, {})[mt] = "ABS" if ABS_RE.match(v) else v
        return out, names, layout, ""
    layout = "course"
    ti = next((j for j, c in enumerate(low) if re.search(r"\btotal|\bscore|\bmark|\bexam", c)), None)
    if ti is None:                                  # Matric | Total with no word: the last numeric column
        for j in range(len(head) - 1, -1, -1):
            if j in (mi, ni):
                continue
            vals = [r[j] for r in body[:30] if j < len(r) and r[j]]
            if vals and sum(1 for v in vals if re.fullmatch(r"\d+(\.\d+)?|ABS|AB", v, re.I)) >= len(vals) * .7:
                ti = j
                break
    if ti is None:
        return {}, {}, "", "no Total column was found"
    m = CODE_ANY.search(hint or "")
    if not m:
        return {}, {}, "", "the course code was not found (name the file or worksheet by its course code, e.g. CEC 101)"
    code = pretty_code(m.group(1), m.group(2))
    for r in body:
        mt = norm_matric(r[mi] if mi < len(r) else "")
        if not ok_matric(mt):
            continue
        if ni is not None and ni < len(r) and r[ni]:
            names[mt] = r[ni]
        v = r[ti].strip() if ti < len(r) and r[ti] else ""
        out.setdefault(code, {})[mt] = v if v and not ABS_RE.match(v) else "ABS"
    return out, names, layout, ""


def register(A):
    from flask import abort, flash, redirect, request, send_file, url_for

    from allocation import class_to_level

    app, db, now, log = A.app, A.db, A.now, A.log
    con = A.connect()
    if "source" not in {r[1] for r in con.execute("PRAGMA table_info(sheets)")}:
        con.execute("ALTER TABLE sheets ADD COLUMN source TEXT NOT NULL DEFAULT ''")
    con.commit()
    con.close()

    def is_editor():
        u = A.current_user()
        return bool(u) and u["role"] in ("admin", "hod", "examiner")

    def courses_of(level, semester):
        rows = [dict(r) for r in db().execute("SELECT * FROM curriculum WHERE semester=?", (semester,))]
        cls = sorted({r["cls"] for r in rows if class_to_level(r["cls"]) == level},
                     key=lambda c: (0 if "Civil" in c else 1, c))
        return [r for r in rows if cls and r["cls"] == cls[0]]

    def nk(c):
        return re.sub(r"\s+", "", str(c or "")).upper()

    def back(sel):
        return redirect(url_for("detail_sheet", **sel))

    @app.route("/broadsheet/detail/upload", methods=["POST"])
    @A.login_required
    def detail_upload():
        if not is_editor():
            abort(403)
        u = A.current_user()
        f = request.form
        sel = {"session": " ".join((f.get("session") or "").split()), "semester": f.get("semester"),
               "level": f.get("level"), "mode": f.get("mode"), "who": f.get("who") or "class"}
        if not re.fullmatch(r"(19|20)\d{2}/(19|20)\d{2}", sel["session"] or ""):
            flash("Type the session first, e.g. 2023/2024.", "error")
            return back(sel)
        if sel["semester"] not in ("First", "Second") or sel["level"] not in A.LEVELS or \
                sel["mode"] not in ("Full Time", "Part Time"):
            flash("Choose the semester, class and mode.", "error")
            return back(sel)
        files = [x for x in request.files.getlist("files") if x and x.filename
                 and re.search(r"\.(xlsx|xlsm|csv|docx|pdf)$", x.filename, re.I)
                 and not re.search(r"(^|[\\/])~\$", x.filename)]
        if not files:
            flash("Choose the Excel file (or the files / folder) with Matric No and Total.", "warn")
            return back(sel)
        data, names, problems = {}, {}, []
        for file in files:
            base = re.sub(r"^.*[\\/]", "", file.filename)
            try:
                tables = tables_of(base, file.read(), A.read_file)
            except Exception as exc:                        # noqa: BLE001
                problems.append(f"{base} — {exc}")
                continue
            for tname, rows in tables:
                hint = tname if CODE_ANY.search(tname or "") else base
                got, nm, _layout, why = read_table(rows, hint)
                if why:
                    if len(tables) == 1 or CODE_ANY.search(tname or ""):
                        problems.append(f"{base}{' / ' + tname if len(tables) > 1 else ''} — {why}")
                    continue
                names.update(nm)
                for code, recs in got.items():
                    data.setdefault(code, {}).update(recs)
        if not data:
            flash("Nothing could be read. " + " · ".join(problems[:6]), "error")
            return back(sel)
        cur = {nk(r["code"]): r for r in courses_of(sel["level"], sel["semester"])}
        reg = {r["matric"].upper(): r["name"] for r in db().execute("SELECT matric, name FROM register")}
        folder = f"Broadsheet upload — {sel['level']} {'FT' if sel['mode'] == 'Full Time' else 'PT'} " \
                 f"{sel['semester']} {sel['session']}"
        r = db().execute("SELECT id FROM folders WHERE owner_id=? AND name=?", (u["id"], folder)).fetchone()
        fid = r[0] if r else db().execute("INSERT INTO folders(owner_id, name, created_at) VALUES(?,?,?)",
                                          (u["id"], folder, now())).lastrowid
        done, kept = [], []
        for code in sorted(data):
            same = [dict(s) for s in db().execute(
                "SELECT * FROM sheets WHERE session=? AND semester=? AND level=? AND REPLACE(UPPER(course_code),' ','')=?",
                (sel["session"], sel["semester"], sel["level"], nk(code)))
                if not s["programme"] or s["programme"].lower() == sel["mode"].lower()]
            lect = [s for s in same if s["source"] != "bsupload" and s["status"] == "APPROVED"]
            if lect:
                kept.append(code)
                continue
            mine = next((s for s in same if s["source"] == "bsupload"), None)
            c = cur.get(nk(code)) or {}
            title, units = c.get("title") or "", c.get("cu") or 2
            if mine:
                sid = mine["id"]
                db().execute("UPDATE sheets SET course_title=?, units=?, status='APPROVED', reviewed_by=?, reviewed_at=?,"
                             " updated_at=?, approval_seen=1, total_cap=100 WHERE id=?", (title or mine["course_title"], units, u["id"],
                                                                         now(), now(), sid))
            else:
                sid = db().execute(
                    "INSERT INTO sheets(owner_id, session, semester, level, programme, course_code, course_title, units,"
                    " institution, department, created_at, updated_at, status, submitted_at, reviewed_by, reviewed_at,"
                    " note, approval_seen, source, total_cap) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,'APPROVED',?,?,?,?,1,'bsupload',100)",
                    (u["id"], sel["session"], sel["semester"], sel["level"], sel["mode"], code, title, units,
                     A.setting("institution"), A.setting("department"), now(), now(), now(), u["id"], now(),
                     "Uploaded for the broadsheet (Matric No & Total).")).lastrowid
            recs = [{"matric": mt, "name": names.get(mt) or reg.get(mt, ""), "mode": "direct",
                     "total_given": None if v == "ABS" else v} for mt, v in data[code].items()]
            n, _d = A.save_rows(A.get_sheet(sid), recs)
            db().execute("INSERT OR IGNORE INTO sheet_folders VALUES(?,?)", (fid, sid))
            done.append(f"{code} ({n})")
        log("broadsheet upload", detail=f"{sel['level']} {sel['mode']} {sel['semester']} {sel['session']}: "
                                        f"{len(done)} course(s)")
        db().commit()
        if done:
            flash(f"✅ {len(done)} course(s) read and approved for {sel['level']} {sel['mode']} {sel['semester']} "
                  f"Semester {sel['session']}: " + ", ".join(done) + f". Kept in Load Saved Work › “{folder}”.", "ok")
        if kept:
            flash("Kept the lecturer's approved result for: " + ", ".join(kept) + " (not replaced).", "warn")
        extra = sorted(set(nk(c) for c in data) - set(cur))
        if cur and extra:
            flash("Not in the curriculum for this class and semester (shown under the other courses): "
                  + ", ".join(extra), "warn")
        if problems:
            flash("Not read: " + " · ".join(problems[:8]), "warn")
        return back(sel)

    @app.route("/broadsheet/detail/template.xlsx")
    @A.login_required
    def detail_template():
        """A ready Excel to fill: Matric No | Name | one column per course of the class and semester."""
        if not is_editor():
            abort(403)
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        a = request.args
        level = a.get("level") if a.get("level") in A.LEVELS else "ND I"
        sem = a.get("semester") if a.get("semester") in ("First", "Second") else "First"
        mode = a.get("mode") if a.get("mode") in ("Full Time", "Part Time") else "Full Time"
        session = a.get("session") or ""
        codes = sorted((r["code"] for r in courses_of(level, sem)), key=nk)
        studs = []
        try:
            entry = A.detail_set_of(level, session) if hasattr(A, "detail_set_of") else ""
        except Exception:                                   # noqa: BLE001
            entry = ""
        if entry:
            prog = level.split()[0]
            studs = db().execute("SELECT matric, name FROM register WHERE entry_session=? AND programme=?"
                                 " AND (mode='' OR mode=?) ORDER BY matric", (entry, prog, mode)).fetchall()
        wb = Workbook()
        ws = wb.active
        ws.title = f"{level} {sem[:3]}"[:31]
        head = ["Matric No", "Name"] + codes
        ws.append(head)
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="1B6B3A")
            c.alignment = Alignment(horizontal="center")
        for s in studs:
            ws.append([s["matric"], s["name"]])
        ws.column_dimensions["A"].width = 16
        ws.column_dimensions["B"].width = 32
        for i in range(len(codes)):
            ws.column_dimensions[ws.cell(row=1, column=3 + i).column_letter].width = 10
        ws.freeze_panes = "C2"
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        name = f"{level.replace(' ', '')}_{'FT' if mode == 'Full Time' else 'PT'}_{sem}_{session.replace('/', '-')}_Matric_Total.xlsx"
        return send_file(buf, as_attachment=True, download_name=name, mimetype=A.MIME["xlsx"])
