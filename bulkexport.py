"""v3.8 — 📦 Export all: the HOD, the Examiner or the Admin exports every sent result of a semester at once, class by
class, in curriculum order — one file (each course on its own page) or a ZIP. A contents page lists every curriculum
course: ✅ included (with the lecturer) or ⏳ not sent yet. Each result carries the lecturer's and the HOD's signatures
(no grade), and on PDF its own QR code. Results not in the curriculum come last as "Other results" (can be left out).
"""
import io
import re
import zipfile


def register(A):
    from flask import abort, flash, redirect, request, send_file, url_for

    import exports as X
    from allocation import class_to_level

    app, db = A.app, A.db

    def norm(c):
        return (c or "").upper().replace(" ", "")

    def plan(ses, sem, levels, with_other):
        """[{level, rows: [{code, title, sheets:[...], in_cur}], other: [sheets]}] in curriculum order."""
        sent = [dict(r) for r in db().execute(
            "SELECT s.*, u.full_name AS owner_name, u.username AS owner_username, r.full_name AS reviewer_name,"
            " r.role AS reviewer_role FROM sheets s JOIN users u ON u.id=s.owner_id LEFT JOIN users r ON r.id=s.reviewed_by"
            " WHERE s.status='APPROVED' AND s.session=? AND s.semester=? ORDER BY s.programme, s.id", (ses, sem))]
        try:
            cur = [dict(r) for r in db().execute("SELECT * FROM curriculum WHERE semester=? ORDER BY id", (sem,))]
        except Exception:                                         # noqa: BLE001
            cur = []
        out = []
        for lv in levels:
            mine = [s for s in sent if s["level"] == lv]
            rows, used, seen = [], set(), set()
            for c in cur:
                if class_to_level(c["cls"]) != lv or norm(c["code"]) in seen:
                    continue
                seen.add(norm(c["code"]))
                got = [s for s in mine if norm(s["course_code"]) == norm(c["code"])]
                used |= {s["id"] for s in got}
                rows.append({"code": c["code"], "title": c["title"], "sheets": got, "in_cur": True})
            other = [s for s in mine if s["id"] not in used]
            if not cur:                                           # no curriculum yet: every sent result by code
                rows = [{"code": s["course_code"], "title": s["course_title"], "sheets": [s], "in_cur": False}
                        for s in sorted(other, key=lambda s: norm(s["course_code"]))]
                other = []
            if rows or other:
                out.append({"level": lv, "rows": rows, "other": other if with_other else []})
        return out

    def contents_pdf(title, groups, inst, dept):
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
        buf = io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=40, rightMargin=40, topMargin=40, bottomMargin=40)
        st = getSampleStyleSheet()
        small = ParagraphStyle("s", fontName="Times-Roman", fontSize=10, leading=12)
        story = []
        logo = A.logo_file()
        if logo:
            from reportlab.platypus import Image
            story.append(Image(logo, width=62, height=62, kind="proportional"))
        story += [Paragraph(f"<b>{inst}</b>", ParagraphStyle("h", fontName="Times-Bold", fontSize=15, leading=19,
                                                              alignment=1, spaceBefore=4)),
                  Paragraph(dept, ParagraphStyle("d", fontName="Times-Bold", fontSize=11, leading=14, alignment=1)),
                  Spacer(1, 8), Paragraph(f"<b>{title}</b>", ParagraphStyle("t", fontName="Times-Bold", fontSize=12,
                                                                              leading=15, alignment=1)), Spacer(1, 10)]
        for g in groups:
            data = [["S/N", "Course", "Title", "Lecturer", "Status"]]
            for i, r in enumerate(g["rows"], 1):
                data.append([i, r["code"], Paragraph(r["title"] or "", small),
                             Paragraph(", ".join(s["owner_name"] for s in r["sheets"]) or "", small),
                             ("Included" + (f" ({len(r['sheets'])})" if len(r["sheets"]) > 1 else ""))
                             if r["sheets"] else "NOT SENT YET"])
            for s in g["other"]:
                data.append(["", s["course_code"], Paragraph((s["course_title"] or "") + " (other result)", small),
                             Paragraph(s["owner_name"], small), "Included"])
            t = Table(data, colWidths=[30, 62, 200, 130, 85], repeatRows=1)
            sty = [("GRID", (0, 0), (-1, -1), .4, colors.grey), ("FONTNAME", (0, 0), (-1, 0), "Times-Bold"),
                   ("FONTSIZE", (0, 0), (-1, -1), 10), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8f3ec")),
                   ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]
            for i, r in enumerate(g["rows"], 1):
                if not r["sheets"]:
                    sty.append(("TEXTCOLOR", (4, i), (4, i), colors.HexColor("#b91c1c")))
            t.setStyle(TableStyle(sty))
            n_in = sum(1 for r in g["rows"] if r["sheets"])
            story += [Paragraph(f"<b>{g['level']}</b> — {n_in} of {len(g['rows'])} course(s) included"
                                + (f", {len(g['other'])} other" if g["other"] else ""), st["Heading3"]), t, Spacer(1, 12)]
        doc.build(story)
        buf.seek(0)
        return buf

    def one_pdf(s):
        L = X.layout(s, A.sheet_scores(s["id"]), A.sheet_cfg(s), *A.sheet_inst(s))
        buf = X.to_pdf(L, A.logo_file(), A.sign_info(s))
        stamp = getattr(A, "verify_stamp", None)
        return stamp(buf, "sheet", s["id"]) if stamp else buf

    @app.route("/inbox/export/nopbt")
    @A.roles_required("hod", "admin", "examiner")
    def inbox_export_nopbt():
        """3.0 Nov: students with no PBT in the sent results of a semester (all levels or one)."""
        f = request.args
        ses, sem = f.get("session") or "", f.get("semester") or "First"
        cls = f.get("cls") or ""
        fmt = f.get("fmt") if f.get("fmt") in ("pdf", "docx", "xlsx") else "pdf"
        levels = [cls] if cls in A.LEVELS else list(A.LEVELS)
        groups = plan(ses, sem, levels, True)
        sheets = [s for g in groups for r in g["rows"] for s in r["sheets"]] + [s for g in groups for s in g["other"]]
        back = request.values.get("back") if (request.values.get("back") or "").startswith("/") else url_for("collation")
        if not sheets:
            flash(f"No sent result for {cls or 'any class'} · {sem} semester {ses} yet.", "warn")
            return redirect(back)
        base = re.sub(r"[^A-Za-z0-9]+", "_", f"Absent_students_{cls or 'All_classes'}_{sem}_{ses}").strip("_")
        return A.nopbt_export(sheets, fmt, f.get("layout") or "list", True, base) or redirect(back)

    @app.route("/inbox/export")
    @A.roles_required("hod", "admin", "examiner")
    def inbox_export_all():
        f = request.args
        ses, sem = f.get("session") or "", f.get("semester") or "First"
        cls = f.get("cls") or ""
        fmt = f.get("fmt") if f.get("fmt") in ("pdf", "docx", "xlsx", "all") else "pdf"
        mode = f.get("mode") or "one"                           # one | list | part
        three = fmt == "all"                                    # 3.0 Nov: PDF + Word + Excel together (a ZIP)
        if three:
            fmt, mode = "pdf", "zip"
        levels = [cls] if cls in A.LEVELS else list(A.LEVELS)
        groups = plan(ses, sem, levels, bool(f.get("other")))
        sheets = [s for g in groups for r in g["rows"] for s in r["sheets"]] + [s for g in groups for s in g["other"]]
        if not sheets:
            if mode == "list":
                from flask import jsonify
                return jsonify({"error": f"No sent result for {cls or 'any class'} · {sem} semester {ses} yet."})
            flash(f"No sent result for {cls or 'any class'} · {sem} semester {ses} yet.", "warn")
            return redirect((request.values.get("back") if (request.values.get("back") or "").startswith("/") else url_for("inbox", session=ses, semester=sem)))
        inst, dept = A.setting("institution") or "", A.setting("department") or ""
        title = (f"{'ALL CLASSES' if not cls else cls} · {sem.upper()} SEMESTER {ses} — RESULTS "
                 f"({len(sheets)} course result{'s' if len(sheets) != 1 else ''})")
        dline = dept.upper() if dept.upper().startswith("DEPARTMENT") else (f"DEPARTMENT OF {dept.upper()}" if dept else "")
        contents = contents_pdf(title, groups, inst, dline)
        base = re.sub(r"[^A-Za-z0-9]+", "_", f"Results_{cls or 'All_classes'}_{sem}_{ses}").strip("_")
        if mode in ("one", "list", "zip"):
            A.log("export all results", None, f"{cls or 'all'} {sem} {ses}: {len(sheets)} ({fmt}, "
                                              f"{ {'one': 'all in one', 'list': 'each course separately', 'zip': 'ZIP'}[mode] })")
            db().commit()
        logo = A.logo_file()

        def item(s):
            L = X.layout(s, A.sheet_scores(s["id"]), A.sheet_cfg(s), *A.sheet_inst(s))
            return L, A.sign_info(s), f"{s['course_code']} {s['level']}"

        def fname(k, s):
            nm = f"{k:02d} {s['course_code']} {s['level']}" + (f" {s['programme']}" if s["programme"] else "")
            return re.sub(r"[^A-Za-z0-9 .-]+", "_", nm).strip() + "." + fmt

        names = {}
        for k, s in enumerate(sheets, 1):
            nm = fname(k, s)
            while nm in names.values():
                nm = nm.replace("." + fmt, f" (2).{fmt}")
            names[s["id"]] = nm
        if mode == "list":                                        # v3.8: separate files (folder / Downloads)
            from flask import jsonify
            args = {k: v for k, v in request.args.items() if k not in ("mode", "part")}
            files = [{"name": "00 Contents.pdf", "url": url_for("inbox_export_all", mode="part", part="contents", **args)}]
            files += [{"name": names[s["id"]], "url": url_for("inbox_export_all", mode="part", part=s["id"], **args)}
                      for s in sheets]
            return jsonify({"folder": re.sub(r"[^A-Za-z0-9 -]+", "-", f"{cls or 'All classes'} {sem} {ses}"),
                            "files": files})
        if mode == "zip":                                         # everything in one ZIP
            zb = io.BytesIO()
            with zipfile.ZipFile(zb, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr("00 Contents.pdf", contents.getvalue())
                for fm in (("pdf", "docx", "xlsx") if three else (fmt,)):
                    sub = {"pdf": "PDF/", "docx": "Word/", "xlsx": "Excel/"}[fm] if three else ""
                    for s in sheets:
                        if fm == "pdf":
                            data = one_pdf(s)
                        else:
                            L, sg, _n = item(s)
                            data = (X.to_docx if fm == "docx" else X.to_xlsx)(L, logo, sg)
                        z.writestr(sub + names[s["id"]][:-len(fmt)] + fm, data.getvalue())
            zb.seek(0)
            return send_file(zb, as_attachment=True, download_name=f"{base}.zip", mimetype="application/zip")
        if mode == "part":
            part = request.args.get("part") or ""
            if part == "contents":
                return send_file(contents, as_attachment=True, download_name="00 Contents.pdf",
                                 mimetype="application/pdf")
            s = next((x for x in sheets if str(x["id"]) == part), None)
            if not s:
                abort(404)
            if fmt == "pdf":
                data = one_pdf(s)
            else:
                L, sg, _n = item(s)
                data = (X.to_docx if fmt == "docx" else X.to_xlsx)(L, logo, sg)
            return send_file(data, as_attachment=True, download_name=names[s["id"]], mimetype=A.MIME[fmt])
        if fmt == "pdf":
            from pypdf import PdfReader, PdfWriter
            w = PdfWriter()
            for part in [contents] + [one_pdf(s) for s in sheets]:
                part.seek(0)
                for p in PdfReader(part).pages:
                    w.add_page(p)
            out = io.BytesIO()
            w.write(out)
            out.seek(0)
            return send_file(out, as_attachment=True, download_name=f"{base}.pdf", mimetype="application/pdf")
        items = [item(s) for s in sheets]
        buf = (X.to_docx_many if fmt == "docx" else X.to_xlsx_many)(items, logo, True)
        if fmt == "xlsx":                                         # a Contents sheet first
            from openpyxl import load_workbook
            from openpyxl.styles import Font
            wb = load_workbook(buf)
            ws = wb.create_sheet("Contents", 0)
            ws.append([title])
            ws["A1"].font = Font(bold=True, size=12)
            for g in groups:
                ws.append([])
                ws.append([g["level"]])
                ws.cell(ws.max_row, 1).font = Font(bold=True)
                ws.append(["S/N", "Course", "Title", "Lecturer", "Status"])
                for i, r in enumerate(g["rows"], 1):
                    ws.append([i, r["code"], r["title"], ", ".join(s["owner_name"] for s in r["sheets"]),
                               "Included" if r["sheets"] else "NOT SENT YET"])
                for s in g["other"]:
                    ws.append(["", s["course_code"], (s["course_title"] or "") + " (other result)", s["owner_name"],
                               "Included"])
            for col, wd in zip("ABCDE", (6, 12, 40, 28, 16)):
                ws.column_dimensions[col].width = wd
            buf = io.BytesIO()
            wb.save(buf)
            buf.seek(0)
        else:                                                     # Word: the contents list on the first page
            from docx import Document
            from docx.enum.text import WD_BREAK
            d = Document(buf)
            body = d.element.body
            first = body[0]
            items_xml = []
            p = d.add_paragraph()
            p.add_run(title).bold = True
            items_xml.append(p._p)
            for g in groups:
                gp = d.add_paragraph()
                gp.add_run(g["level"]).bold = True
                items_xml.append(gp._p)
                t = d.add_table(rows=1, cols=5)
                t.style = "Table Grid"
                for c, h in zip(t.rows[0].cells, ("S/N", "Course", "Title", "Lecturer", "Status")):
                    c.text = h
                for i, r in enumerate(g["rows"], 1):
                    cells = t.add_row().cells
                    for c, v in zip(cells, (str(i), r["code"], r["title"] or "",
                                            ", ".join(s["owner_name"] for s in r["sheets"]),
                                            "Included" if r["sheets"] else "NOT SENT YET")):
                        c.text = v
                for s in g["other"]:
                    cells = t.add_row().cells
                    for c, v in zip(cells, ("", s["course_code"], (s["course_title"] or "") + " (other result)",
                                            s["owner_name"], "Included")):
                        c.text = v
                items_xml.append(t._tbl)
            br = d.add_paragraph()
            br.add_run().add_break(WD_BREAK.PAGE)
            items_xml.append(br._p)
            for el in items_xml:
                first.addprevious(el)
            buf = io.BytesIO()
            d.save(buf)
            buf.seek(0)
        mime = A.MIME[fmt]
        return send_file(buf, as_attachment=True, download_name=f"{base}.{fmt}", mimetype=mime)
