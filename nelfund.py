"""3.0 Online: NELFUND (Nigerian Education Loan Fund) information.

Students: a NELFUND tab on their dashboard. The name, matric number and level are filled in by the app; the student
gives the bank name, account number, account name, phone number and NIN. They can correct it until the list is locked.

HOD and Admin only: the NELFUND list, level by level (ND 1, ND 2, HND 1, HND 2 or all), who has and has not submitted,
and the export in PDF, Word and Excel (and WhatsApp, the same three files) with only the information they tick.
Every download is kept in the activity log.
"""
import io
import re

from datetime import datetime

SCHEMA = """
CREATE TABLE IF NOT EXISTS nelfund (
    matric TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', level TEXT NOT NULL DEFAULT '',
    bank TEXT NOT NULL DEFAULT '', acct_no TEXT NOT NULL DEFAULT '', acct_name TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '', nin TEXT NOT NULL DEFAULT '', submitted_at TEXT, updated_at TEXT
);
"""

BANKS = [
    "Access Bank", "Citibank Nigeria", "Ecobank Nigeria", "Fidelity Bank", "First Bank of Nigeria",
    "First City Monument Bank (FCMB)", "Globus Bank", "Guaranty Trust Bank (GTBank)", "Heritage Bank", "Jaiz Bank",
    "Keystone Bank", "Kuda Microfinance Bank", "Lotus Bank", "Moniepoint Microfinance Bank", "Opay (Paycom)",
    "Optimus Bank", "Palmpay", "Parallex Bank", "Polaris Bank", "Premium Trust Bank", "Providus Bank",
    "Signature Bank", "Stanbic IBTC Bank", "Standard Chartered Bank", "Sterling Bank", "SunTrust Bank", "Taj Bank",
    "Titan Trust Bank", "Union Bank of Nigeria", "United Bank for Africa (UBA)", "Unity Bank", "VFD Microfinance Bank",
    "Wema Bank (ALAT)", "Zenith Bank", "Other (write it)",
]
LEVELS = ["ND 1", "ND 2", "HND 1", "HND 2"]
# what can go into the file: key -> heading (S/N, Matric No and Name are always in)
COLS = [("level", "Level"), ("bank", "Bank name"), ("acct_no", "Account number"), ("acct_name", "Account name"),
        ("phone", "Phone"), ("nin", "NIN"), ("submitted_at", "Date submitted")]
QUICK = {"account": ["level", "bank", "acct_no", "acct_name"], "nin": ["level", "nin"], "all": [k for k, _ in COLS]}


def _year(ses):
    m = re.match(r"\s*(\d{4})", ses or "")
    return int(m.group(1)) if m else None


def level_of(matric, programme, entry_session, session_now):
    """ND or HND, and the year: from the register (programme and entry session), or from the matric number
    (ND/CE/24/0135 = ND, came in 2024)."""
    prog = (programme or "").upper().strip()
    if prog not in ("ND", "HND"):
        m = re.match(r"\s*(H?ND)\b", (matric or "").upper())
        prog = m.group(1) if m else ""
    start = _year(entry_session)
    if not start:
        m = re.search(r"/(\d{2})/", matric or "")
        start = 2000 + int(m.group(1)) if m else None
    now = _year(session_now) or datetime.now().year
    if not prog:
        return ""
    if not start:
        return prog + " 1"
    n = now - start + 1
    return f"{prog} {min(max(n, 1), 2)}"


def register(A):
    from flask import abort, flash, redirect, render_template, request, send_file, url_for

    app, db, now = A.app, A.db, A.now

    def ensure():
        db().executescript(SCHEMA)

    def put(key, val):
        db().execute("INSERT OR REPLACE INTO settings(key, value) VALUES(?, ?)", (key, val))
        if hasattr(__import__("flask").g, "_settings"):
            __import__("flask").g._settings = None

    def lead():
        u = A.current_user()
        return u if u and u["role"] in ("hod", "admin") else None

    def student_row(matric):
        r = db().execute("SELECT * FROM register WHERE UPPER(matric)=?", (matric.upper(),)).fetchone()
        return r

    def info_for(s):
        r = student_row(s["matric"])
        name = (r["name"] if r and r["name"] else s["name"]) or ""
        lv = level_of(s["matric"], r["programme"] if r else "", r["entry_session"] if r else "", A.setting("session"))
        return name, lv

    app.add_template_global(lambda: True, "nelfund_on")

    # ------------------------------------------------------------------------------------------ students ----
    @app.route("/s/nelfund", methods=["GET", "POST"])
    def stu_nelfund():
        s = A.current_student()
        if not s:
            return redirect(url_for("login"))
        ensure()
        m = s["matric"].upper()
        name, lv = info_for(s)
        mine = db().execute("SELECT * FROM nelfund WHERE matric=?", (m,)).fetchone()
        locked = A.setting("nelfund_locked") == "1"
        if request.method == "POST":
            if locked:
                flash("The list is locked. See the HOD for a correction.", "error")
                return redirect(url_for("stu_nelfund"))
            f = request.form
            bank = (f.get("bank") or "").strip()
            if bank == "Other (write it)":
                bank = (f.get("bank_other") or "").strip()
            acct = re.sub(r"\D", "", f.get("acct_no") or "")
            aname = re.sub(r"\s+", " ", (f.get("acct_name") or "").strip()).upper()
            phone = re.sub(r"[^\d+]", "", f.get("phone") or "")
            nin = re.sub(r"\D", "", f.get("nin") or "")
            bad = []
            if not bank:
                bad.append("choose your bank")
            if len(acct) != 10:
                bad.append("the account number must be 10 digits")
            if len(aname) < 3:
                bad.append("write the account name as the bank writes it")
            if re.fullmatch(r"\+?234\d{10}", phone):
                phone = "0" + phone[-10:]                      # one form: 08031234567
            if not re.fullmatch(r"0\d{10}", phone):
                bad.append("the phone number is not right (e.g. 08031234567)")
            if len(nin) != 11:
                bad.append("the NIN must be 11 digits")
            if bad:
                flash("Please correct: " + "; ".join(bad) + ".", "error")
                return render_template("stu_nelfund.html", s=s, name=name, lv=lv, mine=dict(f), banks=BANKS,
                                       locked=locked, again=True)
            t = now()
            db().execute("INSERT INTO nelfund(matric, name, level, bank, acct_no, acct_name, phone, nin, submitted_at,"
                         " updated_at) VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(matric) DO UPDATE SET name=excluded.name,"
                         " level=excluded.level, bank=excluded.bank, acct_no=excluded.acct_no,"
                         " acct_name=excluded.acct_name, phone=excluded.phone, nin=excluded.nin,"
                         " updated_at=excluded.updated_at", (m, name, lv, bank, acct, aname, phone, nin, t, t))
            db().commit()
            flash("✔ Your NELFUND information is submitted. You can still correct it until the list is locked.", "ok")
            return redirect(url_for("stu_nelfund"))
        return render_template("stu_nelfund.html", s=s, name=name, lv=lv, mine=dict(mine) if mine else {},
                               banks=BANKS, locked=locked, again=False)

    # ------------------------------------------------------------------------------------- HOD / Admin ----
    def roster():
        """Every student on the register with his level (for 'not yet submitted')."""
        ses_now = A.setting("session")
        out = []
        for r in db().execute("SELECT matric, name, programme, entry_session FROM register ORDER BY matric"):
            out.append({"matric": r["matric"].upper(), "name": r["name"],
                        "level": level_of(r["matric"], r["programme"], r["entry_session"], ses_now)})
        return out

    def chosen(u):
        if request.args.get("quick") in QUICK:
            cols = QUICK[request.args["quick"]]
        elif "cols" in request.args:
            cols = [c for c in request.args.get("cols", "").split(",") if c in dict(COLS)]
        else:
            saved = A.setting(f"nelfund_cols_{u['id']}")
            cols = saved.split(",") if saved else QUICK["account"]
        return [c for c, _h in COLS if c in cols]

    def rows_for(level):
        ensure()
        q = "SELECT * FROM nelfund" + (" WHERE level=?" if level in LEVELS else "") + " ORDER BY level, matric"
        return [dict(r) for r in db().execute(q, (level,) if level in LEVELS else ())]

    @app.route("/nelfund", methods=["GET", "POST"])
    @A.login_required
    def nelfund_list():
        u = lead()
        if not u:
            abort(403)
        ensure()
        if request.method == "POST":
            act = request.form.get("act")
            if act in ("lock", "unlock"):
                put("nelfund_locked", "1" if act == "lock" else "0")
                A.log("NELFUND list " + ("locked" if act == "lock" else "opened for corrections"), None, "")
                db().commit()
                flash("🔒 The NELFUND list is locked: students can no longer change it." if act == "lock"
                      else "🔓 Students can correct their NELFUND information again.", "ok")
            elif act == "cols":
                cols = [c for c, _h in COLS if request.form.get("c_" + c)]
                put(f"nelfund_cols_{u['id']}", ",".join(cols))
                db().commit()
            return redirect(url_for("nelfund_list", level=request.form.get("level") or "ND 1"))
        level = request.args.get("level") or "ND 1"
        cols = chosen(u)
        allr = rows_for("all")
        counts = {lv: sum(1 for r in allr if r["level"] == lv) for lv in LEVELS}
        rows = [r for r in allr if level == "all" or r["level"] == level]
        done = {r["matric"] for r in allr}
        missing = [r for r in roster() if (level == "all" or r["level"] == level) and r["matric"] not in done]
        return render_template("nelfund_list.html", level=level, levels=LEVELS, counts=counts, total=len(allr),
                               rows=rows, missing=missing, cols=cols, allcols=COLS, heads=dict(COLS),
                               locked=A.setting("nelfund_locked") == "1", colstr=",".join(cols),
                               ses=A.setting("session") or "")

    @app.route("/nelfund/export.<fmt>")
    @A.login_required
    def nelfund_export(fmt):
        u = lead()
        if not u or fmt not in ("pdf", "docx", "xlsx"):
            abort(403 if not u else 404)
        level = request.args.get("level") or "all"
        cols = chosen(u)
        rows = rows_for(level)
        head = ["S/N", "Matric No", "Name"] + [dict(COLS)[c] for c in cols]
        data = [[i, r["matric"], r["name"]] + [(r[c] or "")[:10] if c == "submitted_at" else r[c] for c in cols]
                for i, r in enumerate(rows, 1)]
        what = "ALL LEVELS" if level not in LEVELS else level
        titles = [A.setting("institution").upper(), (A.setting("department") or "Department of Civil Engineering").upper(),
                  f"NELFUND STUDENT INFORMATION: {what}", f"{A.setting('session') or ''}   ({len(rows)} student(s))"]
        name = f"NELFUND {what} {datetime.now():%Y-%m-%d}"
        A.log(f"NELFUND list downloaded ({fmt.upper()}, {what})", None, ", ".join(head[3:]))
        db().commit()
        import tables3
        if fmt == "pdf":
            buf = tables3.to_pdf(titles, head, data, A.logo_file(), landscape=len(head) > 6)
            return send_file(buf, as_attachment=True, download_name=name + ".pdf", mimetype="application/pdf")
        if fmt == "docx":
            buf = tables3.to_docx(titles, head, data, A.logo_file(), landscape=len(head) > 6)
            return send_file(buf, as_attachment=True, download_name=name + ".docx")
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        wb = Workbook()
        ws = wb.active
        ws.title = what[:30]
        for i, t in enumerate(titles, 1):
            ws.cell(row=i, column=1, value=t).font = Font(bold=True, size=13 if i == 1 else 11)
            ws.merge_cells(start_row=i, start_column=1, end_row=i, end_column=len(head))
            ws.cell(row=i, column=1).alignment = Alignment(horizontal="center")
        r0 = len(titles) + 2
        for j, h in enumerate(head, 1):
            c = ws.cell(row=r0, column=j, value=h)
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="1D7A46")
        for i, row in enumerate(data, r0 + 1):
            for j, v in enumerate(row, 1):
                c = ws.cell(row=i, column=j, value=v)
                if head[j - 1] in ("Account number", "NIN", "Phone"):
                    c.number_format = "@"                 # keep the leading 0
        for j, h in enumerate(head, 1):
            ws.column_dimensions[ws.cell(row=r0, column=j).column_letter].width = max(8, min(38, max(
                [len(str(h))] + [len(str(r[j - 1])) for r in data]) + 2))
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        return send_file(buf, as_attachment=True, download_name=name + ".xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
