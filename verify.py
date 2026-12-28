"""v3.7 — 🔳 QR verification. Every official printout (a sent result, a student's statement of result, a transcript)
carries a QR code and a short code. Scanning it — or typing the code at /v — opens a page that shows the REAL scores
kept in the app, so a changed or fake printout is caught at once."""
import io
import secrets

SCHEMA = """
CREATE TABLE IF NOT EXISTS verify_codes (
    code TEXT PRIMARY KEY, kind TEXT NOT NULL, ref TEXT NOT NULL, made_at TEXT NOT NULL,
    UNIQUE(kind, ref)
);
"""
ALPHA = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"            # no 0/O, 1/I


def overlay(pdf_buf, url, code):
    """Put the QR (bottom-right) and its code on every page of the PDF. Returns a new BytesIO."""
    import segno
    from pypdf import PdfReader, PdfWriter
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas
    qr = io.BytesIO()
    segno.make(url, error="m").save(qr, kind="png", scale=8, border=1)
    qr.seek(0)
    img = ImageReader(qr)
    pdf_buf.seek(0)
    reader = PdfReader(pdf_buf)
    out = PdfWriter()
    for page in reader.pages:
        w, h = float(page.mediabox.width), float(page.mediabox.height)
        lay = io.BytesIO()
        c = canvas.Canvas(lay, pagesize=(w, h))
        size = 46
        x, y = w - size - 14, 10
        c.drawImage(img, x, y + 8, size, size)
        c.setFont("Helvetica", 5.6)
        c.drawCentredString(x + size / 2, y + 2, f"Verify: {code}")
        c.save()
        lay.seek(0)
        page.merge_page(PdfReader(lay).pages[0])
        out.add_page(page)
    res = io.BytesIO()
    out.write(res)
    res.seek(0)
    return res


def register(A):
    from flask import abort, redirect, render_template, request, url_for

    app, db, now = A.app, A.db, A.now
    con = A.connect()
    con.executescript(SCHEMA)
    con.commit()
    con.close()

    def code_for(kind, ref):
        r = db().execute("SELECT code FROM verify_codes WHERE kind=? AND ref=?", (kind, ref)).fetchone()
        if r:
            return r["code"]
        while True:
            c = "".join(secrets.choice(ALPHA) for _ in range(8))
            if not db().execute("SELECT 1 FROM verify_codes WHERE code=?", (c,)).fetchone():
                break
        db().execute("INSERT INTO verify_codes(code, kind, ref, made_at) VALUES(?,?,?,?)", (c, kind, ref, now()))
        db().commit()
        return c

    def base_url():
        fixed = (A.setting("verify_base") or "").strip().rstrip("/")
        if fixed:
            return fixed if "://" in fixed else "http://" + fixed
        host = request.host.split(":")[0]
        if host in ("127.0.0.1", "localhost"):
            ips = A.lan_addresses()
            if ips:
                return f"http://{ips[0]}:{A.PORT}"
        return request.host_url.rstrip("/")

    def stamp(buf, kind, ref):
        """Add the QR to a PDF (when the feature is on). Any problem: the PDF goes out without it."""
        if not A.feature_on("verify"):
            return buf
        try:
            c = code_for(kind, str(ref))
            return overlay(buf, f"{base_url()}/v/{c}", c)
        except Exception as exc:                                  # noqa: BLE001
            print("verify stamp:", exc)
            buf.seek(0)
            return buf

    A.verify_stamp = stamp
    app.add_template_global(lambda s: A.sign_info(s), "sign_of")

    def sheet_data(sid):
        s = db().execute("SELECT s.*, u.full_name AS owner_name FROM sheets s LEFT JOIN users u ON u.id=s.owner_id"
                         " WHERE s.id=?", (sid,)).fetchone()
        if not s:
            return None
        cur = s
        if s["status"] == "REPLACED":                             # show the result that replaced it
            n = db().execute(
                "SELECT s.*, u.full_name AS owner_name FROM sheets s LEFT JOIN users u ON u.id=s.owner_id"
                " WHERE s.status='APPROVED' AND s.session=? AND s.semester=? AND s.level=?"
                " AND COALESCE(s.programme,'')=COALESCE(?,'') AND REPLACE(UPPER(s.course_code),' ','')=?"
                " ORDER BY s.id DESC", (s["session"], s["semester"], s["level"], s["programme"],
                                       (s["course_code"] or "").upper().replace(" ", ""))).fetchone()
            cur = n or s
        rows = [{"matric": r["matric"], "name": r["name"], "total": r["total"], "grade": r["grade"]}
                for r in A.sheet_scores(cur["id"])]
        return {"s": s, "cur": cur, "rows": rows}

    @app.route("/v/<code>/sig/<who>.png")
    def verify_sig(code, who):
        """The signature on a verified result (lecturer = lec, HOD = hod), so it can be compared with the paper."""
        import os
        from flask import send_file
        v = db().execute("SELECT * FROM verify_codes WHERE code=? AND kind='sheet'", (code.upper(),)).fetchone()
        d = sheet_data(int(v["ref"])) if v else None
        if not d or who not in ("lec", "hod"):
            abort(404)
        info = A.sign_info(d["cur"]) if "owner_name" in d["cur"].keys() else {}
        p = info.get(who + "_sig")
        if not p or not os.path.exists(p):
            abort(404)
        return send_file(p, mimetype="image/png", max_age=300)

    @app.route("/v", methods=["GET", "POST"])
    def verify_home():
        c = "".join(ch for ch in (request.values.get("code") or "").upper() if ch.isalnum())
        if c:
            return redirect(url_for("verify_page", code=c))
        return render_template("verify.html", item=None, code="", asked=False)

    @app.route("/v/<code>")
    def verify_page(code):
        code = code.upper()
        v = db().execute("SELECT * FROM verify_codes WHERE code=?", (code,)).fetchone()
        item = None
        if v and v["kind"] == "sheet":
            d = sheet_data(int(v["ref"]))
            if d and d["s"]["status"] in ("APPROVED", "REPLACED"):
                item = {"kind": "sheet", **d}
        elif v and v["kind"] == "student":
            matric, _, term = v["ref"].partition("|")
            terms, cg = A.student_my_results(matric)
            if term:
                terms = [t for t in terms if f"{t['session']}|{t['semester']}" == term]
            nm = db().execute("SELECT name FROM register WHERE UPPER(matric)=?", (matric,)).fetchone()
            item = {"kind": "student", "matric": matric, "name": nm["name"] if nm else "", "terms": terms,
                    "cgpa": cg, "cls": A.class_of_gpa(cg) if terms else "", "whole": not term}
        q = (request.args.get("m") or "").strip().upper()
        return render_template("verify.html", item=item, code=code, asked=True, q=q)
