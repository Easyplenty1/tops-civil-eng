"""SEMESTER RESULT (v4.7) — one student's result, as PDF, Word or Excel.

Student details are NOT in a table: CAPITAL and very bold lines (MATRIC NO, NAME, PROGRAMME, LEVEL).
together=True : one paper per student with every semester one after the other (SEMESTER RESULT)
together=False: one paper per student per semester (e.g. FIRST SEMESTER RESULT — 2023/2024)

students = [{"matric", "name", "programme", "terms": [
    {"session", "semester", "level", "rows": [{"code", "title", "units", "score", "grade", "gp", "other"}],
     "tnu", "tcp", "gpa", "ctnu", "ctcp", "cgpa", "remark"}]}]
info = {"inst", "school", "dept", "logo", "printed"}
"""
import io
import re


def _esc(s):
    return str(s if s is not None else "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _n(v, d=1):
    if v is None or v == "":
        return ""
    v = float(v)
    return f"{v:.{d}f}" if d else (str(int(v)) if v == int(v) else f"{v:g}")


def pages(students, together, title=None):
    """[(student, [terms], title, show_level)] — one entry per paper."""
    out = []
    for s in students:
        if together:
            out.append((s, s["terms"], title or "SEMESTER RESULT", None))
        else:
            for t in s["terms"]:
                out.append((s, [t], f"{t['semester'].upper()} SEMESTER RESULT — {t['session']}", t))
    return out


def details(s, one):
    lv = one["level"] if one else ", ".join(dict.fromkeys(t["level"] for t in s["terms"] if t.get("level")))
    rows = [("MATRIC NO", s["matric"]), ("NAME", s["name"]), ("PROGRAMME", s.get("programme") or "")]
    if lv:
        rows.append(("LEVEL", lv))
    if one:
        rows.append(("SESSION / SEMESTER", f"{one['session']} · {one['semester']} SEMESTER"))
    return [(k, str(v).upper()) for k, v in rows if v]


def table_rows(t):
    out = []
    for i, r in enumerate(t["rows"], 1):
        out.append([str(i), r["code"], (r["title"] or "") + (" *" if r.get("other") else ""),
                    _n(r["units"], 0), "ABS" if r["score"] is None and r["grade"] == "ABS" else _n(r["score"], 0),
                    r["grade"] or "", _n(r["gp"], 2)])
    return out


def summary(t):
    return (f"THIS SEMESTER:  TNU {_n(t['tnu'], 0)}   TCP {_n(t['tcp'])}   GPA {_n(t['gpa'], 2)}",
            f"CUMULATIVE:  TNU {_n(t['ctnu'], 0)}   TCP {_n(t['ctcp'])}   CGPA {_n(t['cgpa'], 2)}")


HEAD = ["S/N", "CODE", "COURSE TITLE", "UNITS", "SCORE", "GRADE", "GP"]


# ======================================================================= PDF ==
def build_pdf(info, students, together=True, class_of=None, title=None):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import (HRFlowable, Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate,
                                    Spacer, Table, TableStyle)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=36, rightMargin=36, topMargin=30, bottomMargin=34,
                            title="Semester Result")
    W = A4[0] - 72

    def P(t, size=9, bold=False, align=0, lead=None):
        return Paragraph(t, ParagraphStyle("p", fontName="Helvetica-Bold" if bold else "Helvetica", fontSize=size,
                                           leading=lead or size * 1.25, alignment=align))

    def foot(c, d):
        c.saveState()
        c.setFont("Helvetica", 7.5)
        c.drawRightString(A4[0] - 36, 18, f"Printed: {info.get('printed', '')}")
        c.restoreState()

    story = []
    for k, (s, terms, title, one) in enumerate(pages(students, together, title)):
        if k:
            story.append(PageBreak())
        lg = ""
        if info.get("logo"):
            try:
                lg = Image(info["logo"], width=58, height=58, kind="proportional")
            except Exception:                                  # noqa: BLE001
                lg = ""
        lines = [P(f"<b>{_esc(info['inst'])}</b>", 15, True, 1, 18),
                 P(f"<b>SCHOOL OF {_esc(info['school']).upper()}</b>", 10, True, 1),
                 P(f"<b>DEPARTMENT OF {_esc(info['dept']).upper()}</b>", 10, True, 1),
                 Spacer(1, 3), P(f"<b>{_esc(title)}</b>", 13, True, 1, 16)]
        ht = Table([[lg, lines, ""]], colWidths=[66, W - 132, 66])
        ht.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        story += [ht, HRFlowable(width="100%", thickness=2.4, color=colors.black, spaceBefore=4, spaceAfter=8)]
        for lab, val in details(s, one):
            story.append(P(f"<b>{_esc(lab)}:&nbsp;&nbsp;{_esc(val)}</b>", 12, True, 0, 17))
        story.append(Spacer(1, 8))
        for t in terms:
            blk = []
            if together:
                blk.append(P(f"<b>{_esc((t.get('level') or '').upper())} — {t['semester'].upper()} SEMESTER "
                             f"{t['session']}</b>", 10.5, True, 0, 14))
            data = [HEAD] + table_rows(t)
            tb = Table(data, colWidths=[W * x for x in (.06, .12, .46, .08, .09, .09, .10)], repeatRows=1)
            st = [("GRID", (0, 0), (-1, -1), .6, colors.black), ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8.6),
                  ("FONT", (0, 1), (-1, -1), "Helvetica", 8.6), ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                  ("ALIGN", (2, 1), (2, -1), "LEFT"), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8EEE9")),
                  ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]
            for i, r in enumerate(t["rows"], 1):
                if r["grade"] in ("F", "ABS"):
                    st.append(("TEXTCOLOR", (5, i), (5, i), colors.HexColor("#B42318")))
            tb.setStyle(TableStyle(st))
            a, b = summary(t)
            sm = Table([[P(f"<b>{a}</b>", 9, True), P(f"<b>{b}</b>", 9, True, 2)]], colWidths=[W / 2, W / 2])
            sm.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
            blk += [tb, Spacer(1, 3), sm]
            if t.get("remark"):
                blk.append(P(f"<b>REMARK: {_esc(t['remark'].upper())}</b>", 9, True))
            if any(r.get("other") for r in t["rows"]):
                blk.append(P("* other course (carry-over) taken this semester", 7.5))
            story += [KeepTogether(blk), Spacer(1, 10)]
        last = terms[-1] if terms else None
        if last and last.get("cgpa") is not None and class_of:
            story.append(P(f"<b>CGPA: {_n(last['cgpa'], 2)}&nbsp;&nbsp;&nbsp;CLASS: {_esc(class_of(last['cgpa']).upper())}"
                           f"</b>", 11, True))
        story.append(Spacer(1, 34))
        sig = Table([[P("……………………………………<br/><b>H.O.D's Signature</b>", 8.5, False, 1),
                      P("……………………………………<br/><b>Examination Officer</b>", 8.5, False, 1),
                      P("……………………………………<br/><b>Date</b>", 8.5, False, 1)]], colWidths=[W / 3] * 3)
        story.append(sig)
    doc.build(story, onFirstPage=foot, onLaterPages=foot)
    buf.seek(0)
    return buf


# ====================================================================== Word ==
def build_docx(info, students, together=True, class_of=None, title=None):
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor
    d = Document()
    sec = d.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.left_margin = sec.right_margin = Cm(1.4)
    sec.top_margin, sec.bottom_margin = Cm(1.1), Cm(1.2)
    st = d.styles["Normal"]
    st.font.name, st.font.size = "Arial", Pt(9)
    st.paragraph_format.space_after = Pt(0)

    def para(text, size=9, bold=False, align=None, after=0):
        p = d.add_paragraph()
        r = p.add_run(text)
        r.bold, r.font.size = bold, Pt(size)
        if align is not None:
            p.alignment = align
        p.paragraph_format.space_after = Pt(after)
        return p

    def rule():
        p = d.add_paragraph()
        pr = p._p.get_or_add_pPr()
        b = OxmlElement("w:pBdr")
        e = OxmlElement("w:bottom")
        for k, v in (("w:val", "single"), ("w:sz", "18"), ("w:space", "1"), ("w:color", "000000")):
            e.set(qn(k), v)
        b.append(e)
        pr.append(b)
        p.paragraph_format.space_after = Pt(6)

    first = True
    for s, terms, title, one in pages(students, together, title):
        if not first:
            d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        first = False
        ht = d.add_table(rows=1, cols=2)
        c0, c1 = ht.rows[0].cells
        c0.width, c1.width = Cm(2.4), Cm(15.8)
        if info.get("logo"):
            try:
                c0.paragraphs[0].add_run().add_picture(info["logo"], width=Cm(2.0))
            except Exception:                                  # noqa: BLE001
                pass
        for i, (txt, sz) in enumerate(((info["inst"], 15), (f"SCHOOL OF {info['school'].upper()}", 10),
                                       (f"DEPARTMENT OF {info['dept'].upper()}", 10), (title, 13))):
            p = c1.paragraphs[0] if i == 0 else c1.add_paragraph()
            r = p.add_run(txt)
            r.bold, r.font.size = True, Pt(sz)
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        rule()
        for lab, val in details(s, one):
            para(f"{lab}:  {val}", 12, True, after=2)
        para("", after=4)
        for t in terms:
            if together:
                para(f"{(t.get('level') or '').upper()} — {t['semester'].upper()} SEMESTER {t['session']}", 10.5, True,
                     after=2)
            tb = d.add_table(rows=1, cols=len(HEAD))
            tb.style = "Table Grid"
            for j, h in enumerate(HEAD):
                c = tb.rows[0].cells[j]
                r = c.paragraphs[0].add_run(h)
                r.bold, r.font.size = True, Pt(8.5)
                c.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
            for row, src in zip(table_rows(t), t["rows"]):
                cells = tb.add_row().cells
                for j, v in enumerate(row):
                    r = cells[j].paragraphs[0].add_run(v)
                    r.font.size = Pt(8.5)
                    if j == 5 and src["grade"] in ("F", "ABS"):
                        r.font.color.rgb = RGBColor(0xB4, 0x23, 0x18)
                    if j != 2:
                        cells[j].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
            for row in tb.rows:
                for j, w in enumerate((1.1, 2.2, 8.4, 1.4, 1.6, 1.6, 1.9)):
                    row.cells[j].width = Cm(w)
            a, b = summary(t)
            para(a + "        " + b, 9, True, after=1)
            if t.get("remark"):
                para(f"REMARK: {t['remark'].upper()}", 9, True)
            if any(r.get("other") for r in t["rows"]):
                para("* other course (carry-over) taken this semester", 7.5)
            para("", after=6)
        last = terms[-1] if terms else None
        if last and last.get("cgpa") is not None and class_of:
            para(f"CGPA: {_n(last['cgpa'], 2)}     CLASS: {class_of(last['cgpa']).upper()}", 11, True, after=18)
        sg = d.add_table(rows=2, cols=3)
        for j, lab in enumerate(("H.O.D's Signature", "Examination Officer", "Date")):
            sg.rows[0].cells[j].paragraphs[0].add_run("…………………………………")
            r = sg.rows[1].cells[j].paragraphs[0].add_run(lab)
            r.bold, r.font.size = True, Pt(8.5)
            for i in (0, 1):
                sg.rows[i].cells[j].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
    buf = io.BytesIO()
    d.save(buf)
    buf.seek(0)
    return buf


# ===================================================================== Excel ==
def build_xlsx(info, students, together=True, class_of=None, title=None):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    wb = Workbook()
    wb.remove(wb.active)
    thin = Side(style="thin", color="000000")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    used = set()
    for s, terms, title, one in pages(students, together, title):
        base = re.sub(r"[\\/*?:\[\]]", "-", s["matric"] + ("" if together else f" {one['semester'][:3]} {one['session'][2:4]}"))[:31]
        name, i = base, 2
        while name in used:
            name = f"{base[:28]}-{i}"
            i += 1
        used.add(name)
        ws = wb.create_sheet(name)
        r = 1
        for txt, sz in ((info["inst"], 14), (f"SCHOOL OF {info['school'].upper()}", 10),
                        (f"DEPARTMENT OF {info['dept'].upper()}", 10), (title, 12)):
            ws.cell(r, 1, txt).font = Font(bold=True, size=sz)
            ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=7)
            ws.cell(r, 1).alignment = Alignment(horizontal="center")
            r += 1
        r += 1
        for lab, val in details(s, one):
            ws.cell(r, 1, f"{lab}:  {val}").font = Font(bold=True, size=12)
            ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=7)
            r += 1
        r += 1
        for t in terms:
            if together:
                ws.cell(r, 1, f"{(t.get('level') or '').upper()} — {t['semester'].upper()} SEMESTER {t['session']}"
                        ).font = Font(bold=True, size=10.5)
                r += 1
            for j, h in enumerate(HEAD, 1):
                c = ws.cell(r, j, h)
                c.font, c.border = Font(bold=True), box
                c.fill = PatternFill("solid", fgColor="E8EEE9")
                c.alignment = Alignment(horizontal="center")
            r += 1
            for row in table_rows(t):
                for j, v in enumerate(row, 1):
                    c = ws.cell(r, j, float(v) if j in (4, 5, 7) and re.fullmatch(r"\d+(\.\d+)?", v or "") else v)
                    c.border = box
                    if j != 3:
                        c.alignment = Alignment(horizontal="center")
                r += 1
            a, b = summary(t)
            ws.cell(r, 1, a).font = Font(bold=True)
            ws.cell(r + 1, 1, b).font = Font(bold=True)
            r += 2
            if t.get("remark"):
                ws.cell(r, 1, f"REMARK: {t['remark'].upper()}").font = Font(bold=True)
                r += 1
            r += 1
        last = terms[-1] if terms else None
        if last and last.get("cgpa") is not None and class_of:
            ws.cell(r, 1, f"CGPA: {_n(last['cgpa'], 2)}     CLASS: {class_of(last['cgpa']).upper()}").font = \
                Font(bold=True, size=11)
        for col, w in zip("ABCDEFG", (6, 11, 46, 8, 8, 8, 8)):
            ws.column_dimensions[col].width = w
        ws.page_setup.orientation = "portrait"
        ws.page_setup.fitToWidth = 1
    if not wb.sheetnames:
        wb.create_sheet("Empty")
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def build(fmt, info, students, together=True, class_of=None, title=None):
    """title: the heading of the together paper — "SEMESTER RESULT" (default) or "STATEMENT OF RESULT"."""
    return {"pdf": build_pdf, "docx": build_docx, "xlsx": build_xlsx}[fmt](info, students, together, class_of, title)
