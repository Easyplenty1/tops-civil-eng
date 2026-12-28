"""SEMESTER DETAIL RESULT SHEET — PDF, Word and Excel in the official TOPS layout (v3.7).

Page 1: logo + institution, SCHOOL / DEPARTMENT / PROGRAMME / SEMESTER DETAIL RESULT SHEET. /
        "2023/2024, FIRST SEMESTER ND 1", AB PAPER NO:, then the course table (S/No, CODE, COURSE
        TITLE, Status, Units), the SUMMARY (pass / fail / warned / total) with GRADUATION REQ., and
        the SCORE GRADING table.
Pages 2+: S/No | MATRIC NOS & FULL NAMES | one column per course ('CEC 101 2/C', score over grade) |
          OTHER COURSES | PREVIOUS | PRESENT | CUMMULATIVE (TNU TCP GPA) | REMARKS.
Last: H.O.D's / Dean's / Rector's signatures. Every page: AB PAPER NO:, Page x of y, Printed: ...
"""
import io
import re

PAGE = (1006.3, 595.3)            # the official sheet size (landscape, wider than A4)


def _esc(s):
    return str(s if s is not None else "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _code2(code):
    m = re.match(r"^([A-Z]+)\s*(\d+)$", str(code).replace(" ", ""))
    return (m.group(1), m.group(2)) if m else (str(code), "")


def half_up(v, dec):
    """62.25 -> 62.3 (the official sheet rounds halves up)."""
    from decimal import ROUND_HALF_UP, Decimal
    return float(Decimal(str(round(v or 0, 6))).quantize(Decimal(1).scaleb(-dec), rounding=ROUND_HALF_UP))


def _num(v, dec):
    if dec == 0:
        return str(int(v or 0))
    return f"{half_up(v, dec):.{dec}f}"


def _gpa(t):
    return "0" if not t[0] else f"{t[2]:.2f}"


def _cell(st, c):
    r = st["cells"].get(c["key"])
    if not r:
        return "", ""
    if r["no_att"] or r["total"] is None:
        return "", ""                    # absent: blank on the official sheet (still owed — see REMARKS)
    t = r["total"]
    return (str(int(t)) if float(t).is_integer() else f"{t:g}"), r["grade"]


def _remark(st):
    if st["remark"] == "PASS":
        return "PASS", ""
    return st["remark"], ";".join(st["codes"])


def summary_items(d):
    """The SUMMARY box as on the official sheet (rows that are 0 are left out, except Pass / Fail)."""
    s = d["summary"]
    if d.get("final"):
        items = [(k, s.get(k, 0)) for k in ("DISTINCTION", "UPPER CREDIT", "LOWER CREDIT", "PASS", "RERUNNER", "FAIL")
                 if s.get(k) or k in ("UPPER CREDIT", "LOWER CREDIT", "PASS")]
    else:
        items = [("No on Pass List", s["PASS"]), ("No on Fail List", s["FAIL"])]
        if s.get("WARNING"):
            items.append(("No WARNED:", s["WARNING"]))
        if s.get("WITHDRAWN"):
            items.append(("No WITHDRAWN:", s["WITHDRAWN"]))
    return items + [("TOTAL", s["TOTAL"])]


def _other(o):
    """'CEC101 72AB' — code, then the score and grade together, as on the official sheet."""
    sc = o["score"]
    sc = str(int(sc)) if float(sc).is_integer() else f"{sc:g}"
    return f"{o['code'].replace(' ', '')} {sc}{o['grade']}"


def _wrap(txt, per=3):
    parts = [p for p in txt.split(";") if p]
    return [";".join(parts[i:i + per]) for i in range(0, len(parts), per)]


def _scale_rows(scale, dec=False):
    out, top = [], 100
    for mn, g, pt, _r in scale:
        out.append((g, f"{mn:.2f}% - {top:.2f}%" if dec else f"{mn}% - {top}%", f"{pt:.2f}"))
        top = mn - 1
    return out


# ===================================================================== PDF ===
def build_pdf(d, info):
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfgen import canvas as rl_canvas
    from reportlab.platypus import (Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
                                    KeepTogether)
    K = colors.black

    class Numbered(rl_canvas.Canvas):                    # "Page x of y" needs the total first
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._pages = []

        def showPage(self):
            self._pages.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            n = len(self._pages)
            for st in self._pages:
                self.__dict__.update(st)
                self.setFont("Helvetica-Bold", 8.5)
                self.drawString(72, 20, f"AB PAPER NO: {info.get('ab') or ''}")
                self.setFont("Times-Bold", 9.5)
                self.drawString(548, 18, f"Page {self._pageNumber} of {n}  Printed: {info['printed']}")
                super().showPage()
            super().save()

    def P(txt, size=8, bold=False, align=0, lead=None, font=None):
        return Paragraph(txt, ParagraphStyle("x", fontName=font or ("Times-Bold" if bold else "Times-Roman"),
                                             fontSize=size, leading=lead or size + 1.2, alignment=align))
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=PAGE, leftMargin=16, rightMargin=16, topMargin=18, bottomMargin=36,
                            title="Rep_ABDetail")
    W = PAGE[0] - 32
    story = []
    # ---------------- page 1 --------------------------------------------------
    logo = ""
    if info.get("logo"):
        try:
            logo = Image(info["logo"], width=74, height=74, kind="proportional")
        except Exception:                                    # noqa: BLE001
            logo = ""
    head_txt = [P(f"<b>{_esc(info['inst'])}</b>", 15.5, font="Helvetica-Bold", lead=19), Spacer(1, 8)] + [
        P(f"<b>{t}</b>", 11.2, bold=True, lead=12.6) for t in (
            f"SCHOOL: {_esc(info['school'])}", f"DEPARTMENT: {_esc(info['dept'])}",
            f"PROGRAMME: {_esc(info['programme'])}", _esc(info["title"]), _esc(info["line"]))]
    h = Table([["", logo, head_txt]], colWidths=[140, 100, W - 240])
    h.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    story += [h, Spacer(1, 10), P("<b>AB PAPER NO:</b>", 8.5, font="Helvetica-Bold", align=0),
              ]
    story[-1].hAlign = "RIGHT"
    ab = Table([["", P(f"<b>AB PAPER NO: {_esc(info.get('ab') or '')}</b>", 8.5, font="Helvetica-Bold")]],
               colWidths=[W - 260, 260])
    story[-1] = ab
    story.append(Spacer(1, 54))
    # course table
    ct = [[P("<b>S/No</b>", 8.2, True), P("<b>CODE</b>", 9.5, True, 1),
           P("<b>C&nbsp;O&nbsp;U&nbsp;R&nbsp;S&nbsp;E&nbsp;&nbsp;&nbsp;T&nbsp;I&nbsp;T&nbsp;L&nbsp;E</b>", 9.5, True, 1),
           P("<b>Status</b>", 8.6, True, 1), P("<b>Units</b>", 8.6, True, 1)]]
    for i, c in enumerate(d.get("cover") or d["cols"], 1):
        ct.append([P(str(i), 8.5, align=1), P(c["code"].replace(" ", ""), 8.5, align=1), P(_esc(c["title"]).upper(), 7.2),
                   P(c["status"], 8.5, align=1), P(str(c["units"]), 8.5, align=1)])
    from reportlab.pdfbase.pdfmetrics import stringWidth
    tw = max([stringWidth(str(c["title"]).upper(), "Times-Roman", 7.2) for c in (d.get("cover") or d["cols"])] + [100])
    tw = max(150, min(215, tw + 8))                    # the title column widens with the titles, as on the official sheet
    ctab = Table(ct, colWidths=[30, 44, tw, 36, 34])
    ctab.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), .6, K), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                              ("TOPPADDING", (0, 0), (-1, -1), 1.2), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5)]))
    s = d["summary"]
    srows = [[P(lab, 7.8), P(str(v), 8.5, align=1)] if lab != "TOTAL" else
             [P("<b>TOTAL</b>", 9, True), P(f"<b>{v}</b>", 9, True, 1)] for lab, v in summary_items(d)]
    stab = Table(srows, colWidths=[160, 32], rowHeights=17)
    stab.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), .6, K), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    g = d["grad"] or {}
    summ_block = [P("<b>S U M M A R Y</b>", 10.5, True, 1), Spacer(1, 4), stab, Spacer(1, 120),
                  P(f"<b>GRADUATION REQ:</b><br/><b>CORE:&nbsp;&nbsp;&nbsp;&nbsp; {g.get('C', '')}</b><br/>"
                    f"<b>GNS:&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp; {g.get('G', '')}</b><br/><b>ELECTIVES: {g.get('E', '')}</b>", 10, True, lead=12)]
    gr = [[P("<b>GRADE</b>", 8, True, 1), P("<b>RANGE</b>", 9.5, True, 1), P("<b>Points</b>", 8, True, 1)]] + \
         [[P(a, 8.5, align=1), P(b, 7.6, align=1), P(c, 8.5, align=1)] for a, b, c in _scale_rows(info["scale"], info.get("final"))]
    rw = 92 if info.get("final") else 64              # 75.00% - 100.00% on the graduation sheet
    gtab = Table(gr, colWidths=[46, rw, 36], rowHeights=17)
    gtab.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), .6, K), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    grade_block = [P("<u><b>SCORE GRADING</b></u>", 8.8, True, 1), Spacer(1, 6), gtab]
    row = Table([[ctab, "", summ_block, "", grade_block]], colWidths=[tw + 144, 22, 196, 40, rw + 82])
    row.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    row.hAlign = "LEFT"
    story += [row, PageBreak()]
    # ---------------- students ------------------------------------------------
    nc = len(d["cols"])
    fixed = 24 + 140 + 72 + 9 * 26.5
    rem_w = 118
    cw = max(19, min(27, (W - fixed - rem_w) / max(1, nc)))
    rem_w = W - fixed - cw * nc
    head0 = [P("<b>S/No</b>", 8.5, True), P("<b>MATRIC NOS &amp;<br/>FULL NAMES</b>", 8.3, True, 1)] + \
            [P(f"<b>{a}<br/>{b}<br/>{c['units']}/{c['status']}</b>", 7.8, True, 1, lead=8.6)
             for c in d["cols"] for a, b in [_code2(c["code"])]] + \
            [P("<b>OTHER<br/>COURSES</b>", 7.8, True, 1)] + \
            sum([[P(f"<b>{t}</b>", sz, True, 1), "", ""] for t, sz in (("P R E V I O U S", 8), ("P R E S E N T", 8),
                                                                        ("C&nbsp;U&nbsp;M&nbsp;M&nbsp;U&nbsp;L&nbsp;A&nbsp;T&nbsp;I&nbsp;V&nbsp;E", 6.4))], []) + \
            [P("<b>REMARKS</b>", 8, True)]
    head1 = ["", ""] + [""] * nc + [""] + [P(f"<b>{t}</b>", 7.6, True, 1) for t in ("TNU", "TCP", "GPA") * 3] + [""]
    data = [head0, head1]
    for i, st in enumerate(d["students"], 1):
        r = [P(str(i), 8.2, align=1),
             P(f"{_esc(st['matric'])}{' ⚠' if st['flag'] else ''}<br/>{_esc(st['name'])}", 7.4, lead=8.4)]
        for c in d["cols"]:
            sc, gd = _cell(st, c)
            r.append(P(f"{sc}<br/>{gd}", 7.8, align=1, lead=8.8) if sc else "")
        r.append(P("<br/>".join(_esc(_other(o)) for o in st["other"]),
                   6.6, lead=7.6) if st["other"] else "")
        for t in (st["prev"], st["pres"], st["cum"]):
            r += [P(_num(t[0], 0), 7.8, align=1), P(_num(t[1], 1), 7.8, align=1), P(_gpa(t), 7.8, align=1)]
        rm, codes = _remark(st)
        r.append(P(_esc(rm) + ("<br/>" + "<br/>".join(_wrap(codes)) if codes else ""), 7.2, lead=8.2))
        data.append(r)
    widths = [24, 140] + [cw] * nc + [72] + [26.5] * 9 + [rem_w]
    t = Table(data, colWidths=widths, repeatRows=2)
    oc = 2 + nc
    sty = [("GRID", (0, 0), (-1, -1), .5, K), ("VALIGN", (0, 0), (-1, 1), "MIDDLE"), ("VALIGN", (0, 2), (-1, -1), "TOP"),
           ("SPAN", (0, 0), (0, 1)), ("SPAN", (1, 0), (1, 1)), ("SPAN", (oc, 0), (oc, 1)), ("SPAN", (-1, 0), (-1, 1)),
           ("LEFTPADDING", (0, 0), (-1, -1), 1.6), ("RIGHTPADDING", (0, 0), (-1, -1), 1.6),
           ("TOPPADDING", (0, 0), (-1, -1), 1.6), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.4)]
    for j in range(nc):
        sty.append(("SPAN", (2 + j, 0), (2 + j, 1)))
    for k in range(3):
        a = oc + 1 + 3 * k
        sty.append(("SPAN", (a, 0), (a + 2, 0)))
    t.setStyle(TableStyle(sty))
    story.append(t)
    names = info.get("sig") or {}
    sig = Table([[P("……………………………………" + (f"<br/><b>{_esc(names[k])}</b>" if names.get(k) else "") +
                    f"<br/><i><b>{lab}</b></i>", 9, font="Helvetica-BoldOblique", align=1)
                  for k, lab in (("hod", "H.O.D's Signature"), ("dean", "Dean's Signature"),
                                 ("rector", "Rector's Signature"))] + [""]],
                colWidths=[180, 190, 190, W - 560])
    sig.hAlign = "LEFT"
    story += [Spacer(1, 34), KeepTogether([sig])]
    doc.build(story, canvasmaker=Numbered)
    buf.seek(0)
    return buf


# ==================================================================== Word ===
def build_docx(d, info):
    import docx
    from docx.enum.section import WD_ORIENT
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt
    doc = docx.Document()
    sec = doc.sections[0]
    sec.orientation = WD_ORIENT.LANDSCAPE
    sec.page_width, sec.page_height = Cm(35.5), Cm(21.0)
    sec.left_margin = sec.right_margin = Cm(0.6)
    sec.top_margin, sec.bottom_margin = Cm(0.7), Cm(1.1)
    st = doc.styles["Normal"]
    st.font.name, st.font.size = "Times New Roman", Pt(8)
    st.paragraph_format.space_after = Pt(0)

    def put(cell, text, bold=False, size=8, align=None, font=None):
        cell.text = ""
        p = cell.paragraphs[0]
        for i, ln in enumerate(str(text).split("\n")):
            run = p.add_run(ln)
            run.bold, run.font.size = bold, Pt(size)
            if font:
                run.font.name = font
            if i < len(str(text).split("\n")) - 1:
                run.add_break()
        if align == "c":
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER

    def widths(table, cms):
        table.autofit = False
        tbl = table._tbl
        grid = tbl.tblGrid
        for i, gc in enumerate(grid.findall(qn("w:gridCol"))):
            if i < len(cms):
                gc.set(qn("w:w"), str(int(cms[i] * 567)))
        for row in table.rows:
            for i, c in enumerate(row.cells):
                if i < len(cms):
                    c.width = Cm(cms[i])

    def repeat_header(row):
        tr = row._tr.get_or_add_trPr()
        el = OxmlElement("w:tblHeader")
        el.set(qn("w:val"), "true")
        tr.append(el)
    # footer
    fp = sec.footer.paragraphs[0]
    fp.text = ""
    r = fp.add_run(f"AB PAPER NO: {info.get('ab') or ''}" + " " * 110 + "Page ")
    r.bold, r.font.size = True, Pt(8.5)
    for code in ("PAGE", None, "NUMPAGES"):
        if code is None:
            rr = fp.add_run(" of ")
            rr.bold = True
            continue
        rr = fp.add_run()
        rr.bold = True
        for t, v in (("begin", None), (None, code), ("end", None)):
            if t:
                e = OxmlElement("w:fldChar")
                e.set(qn("w:fldCharType"), t)
            else:
                e = OxmlElement("w:instrText")
                e.text = v
            rr._r.append(e)
    rr = fp.add_run(f"  Printed: {info['printed']}")
    rr.bold, rr.font.size = True, Pt(8.5)
    # page 1
    ht = doc.add_table(rows=1, cols=2)
    if info.get("logo"):
        try:
            ht.rows[0].cells[0].paragraphs[0].add_run().add_picture(info["logo"], width=Cm(2.5))
            ht.rows[0].cells[0].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.RIGHT
        except Exception:                                    # noqa: BLE001
            pass
    c1 = ht.rows[0].cells[1]
    put(c1, info["inst"], True, 15, font="Arial")
    for ln in (f"SCHOOL: {info['school']}", f"DEPARTMENT: {info['dept']}", f"PROGRAMME: {info['programme']}",
               info["title"], info["line"]):
        p = c1.add_paragraph()
        rr = p.add_run(ln)
        rr.bold, rr.font.size = True, Pt(11)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    rr = p.add_run(f"AB PAPER NO: {info.get('ab') or ''}          ")
    rr.bold, rr.font.size = True, Pt(8.5)
    doc.add_paragraph()
    outer = doc.add_table(rows=1, cols=3)
    a, b, c = outer.rows[0].cells
    ct = a.add_table(rows=1, cols=5)
    ct.style = "Table Grid"
    for j, hh in enumerate(("S/No", "CODE", "COURSE TITLE", "Status", "Units")):
        put(ct.rows[0].cells[j], hh, True, 9, "c")
    for i, col in enumerate(d.get("cover") or d["cols"], 1):
        cells = ct.add_row().cells
        for j, v in enumerate((i, col["code"].replace(" ", ""), col["title"].upper(), col["status"], col["units"])):
            put(cells[j], v, size=8, align=None if j == 2 else "c")
    widths(ct, [0.95, 1.75, 5.2, 1.25, 1.15])
    widths(outer, [10.6, 8.6, 6.6])
    s = d["summary"]
    put(b, "S U M M A R Y", True, 10.5, "c")
    stt = b.add_table(rows=0, cols=2)
    stt.style = "Table Grid"
    for lab, v in summary_items(d):
        cells = stt.add_row().cells
        put(cells[0], lab, lab == "TOTAL", 8)
        put(cells[1], v, lab == "TOTAL", 8.5, "c")
    g = d["grad"] or {}
    b.add_paragraph()
    for ln in ("GRADUATION REQ:", f"CORE:      {g.get('C', '')}", f"GNS:        {g.get('G', '')}", f"ELECTIVES: {g.get('E', '')}"):
        rr = b.add_paragraph().add_run(ln)
        rr.bold, rr.font.size = True, Pt(10)
    put(c, "SCORE GRADING", True, 9, "c")
    c.paragraphs[0].runs[0].underline = True
    gt = c.add_table(rows=1, cols=3)
    gt.style = "Table Grid"
    for j, hh in enumerate(("GRADE", "RANGE", "Points")):
        put(gt.rows[0].cells[j], hh, True, 8.5, "c")
    for row in _scale_rows(info["scale"], info.get("final")):
        cells = gt.add_row().cells
        for j, v in enumerate(row):
            put(cells[j], v, size=8, align="c")
    doc.add_page_break()
    # students
    nc = len(d["cols"])
    t = doc.add_table(rows=2, cols=2 + nc + 1 + 9 + 1)
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    h0, h1 = t.rows[0].cells, t.rows[1].cells
    put(h0[0], "S/No", True, 8)
    put(h0[1], "MATRIC NOS &\nFULL NAMES", True, 8, "c")
    for j, col in enumerate(d["cols"]):
        a_, b_ = _code2(col["code"])
        put(h0[2 + j], f"{a_}\n{b_}\n{col['units']}/{col['status']}", True, 7.5, "c")
    oc = 2 + nc
    put(h0[oc], "OTHER\nCOURSES", True, 7.5, "c")
    for k, lab in enumerate(("PREVIOUS", "PRESENT", "CUMMULATIVE")):
        x = oc + 1 + 3 * k
        m = h0[x].merge(h0[x + 2])
        put(m, lab, True, 8, "c")
        for q, sub in enumerate(("TNU", "TCP", "GPA")):
            put(h1[x + q], sub, True, 7.5, "c")
    put(h0[-1], "REMARKS", True, 8)
    for j in list(range(0, oc + 1)) + [len(h0) - 1]:
        h0[j].merge(h1[j])
    repeat_header(t.rows[0])
    repeat_header(t.rows[1])
    for i, s_ in enumerate(d["students"], 1):
        cells = t.add_row().cells
        put(cells[0], i, size=8, align="c")
        put(cells[1], f"{s_['matric']}\n{s_['name']}", size=7.5)
        for j, col in enumerate(d["cols"]):
            sc, gd = _cell(s_, col)
            put(cells[2 + j], f"{sc}\n{gd}" if sc else "", size=7.5, align="c")
        put(cells[oc], "\n".join(_other(o) for o in s_["other"]), size=6.5)
        for k, tt in enumerate((s_["prev"], s_["pres"], s_["cum"])):
            x = oc + 1 + 3 * k
            put(cells[x], _num(tt[0], 0), size=7.5, align="c")
            put(cells[x + 1], _num(tt[1], 1), size=7.5, align="c")
            put(cells[x + 2], _gpa(tt), size=7.5, align="c")
        rm, codes = _remark(s_)
        put(cells[-1], rm + ("\n" + "\n".join(_wrap(codes)) if codes else ""), size=7)
    pt = [24, 140] + [max(19, min(27, (958 - 24 - 140 - 72 - 9 * 26.5 - 118) / max(1, nc)))] * nc + [72] + [26.5] * 9
    pt.append(max(90, 958 - sum(pt)))
    widths(t, [x * 34.2 / sum(pt) for x in pt])
    doc.add_paragraph()
    doc.add_paragraph()
    sg = doc.add_table(rows=1, cols=3)
    for j, lab in enumerate(("H.O.D's Signature", "Dean's Signature", "Rector's Signature")):
        nm = (info.get("sig") or {}).get(("hod", "dean", "rector")[j]) or ""
        put(sg.rows[0].cells[j], "……………………………………\n" + (nm + "\n" if nm else "") + lab, True, 9, "c")
        for rr in sg.rows[0].cells[j].paragraphs[0].runs:
            rr.italic = True
    buf = io.BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf


# =================================================================== Excel ===
def build_xlsx(d, info):
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as XImage
    from openpyxl.styles import Alignment, Border, Font, Side
    from openpyxl.utils import get_column_letter as L
    wb = Workbook()
    thin = Side(style="thin")
    box = Border(top=thin, bottom=thin, left=thin, right=thin)
    TB = lambda sz=10, b=True: Font(name="Times New Roman", size=sz, bold=b)
    mid = Alignment(horizontal="center", vertical="center", wrap_text=True)
    top = Alignment(horizontal="left", vertical="top", wrap_text=True)
    # ---- sheet 1: page 1 ----
    ws = wb.active
    ws.title = "Page 1"
    if info.get("logo"):
        try:
            im = XImage(info["logo"])
            im.width = im.height = 90
            ws.add_image(im, "B1")
        except Exception:                                    # noqa: BLE001
            pass
    ws["D1"] = info["inst"]
    ws["D1"].font = Font(name="Arial", size=15, bold=True)
    for i, ln in enumerate((f"SCHOOL: {info['school']}", f"DEPARTMENT: {info['dept']}", f"PROGRAMME: {info['programme']}",
                            info["title"], info["line"]), start=2):
        ws.cell(row=i, column=4, value=ln).font = TB(11)
    ws.cell(row=8, column=12, value=f"AB PAPER NO: {info.get('ab') or ''}").font = Font(name="Arial", size=9, bold=True)
    r0 = 10
    for j, hh in enumerate(("S/No", "CODE", "COURSE TITLE", "Status", "Units"), start=1):
        c = ws.cell(row=r0, column=j, value=hh)
        c.font, c.border, c.alignment = TB(10), box, mid
    for i, col in enumerate(d.get("cover") or d["cols"], 1):
        for j, v in enumerate((i, col["code"].replace(" ", ""), col["title"].upper(), col["status"], col["units"]), start=1):
            c = ws.cell(row=r0 + i, column=j, value=v)
            c.font, c.border = TB(9, False), box
            c.alignment = top if j == 3 else mid
    s = d["summary"]
    ws.cell(row=r0 - 1, column=7, value="S U M M A R Y").font = TB(11)
    items = summary_items(d)
    for i, (lab, v) in enumerate(items):
        a = ws.cell(row=r0 + i, column=7, value=lab)
        b = ws.cell(row=r0 + i, column=8, value=v)
        for c in (a, b):
            c.border, c.font = box, TB(9, lab == "TOTAL")
        b.alignment = mid
    g = d["grad"] or {}
    for i, ln in enumerate(("GRADUATION REQ:", f"CORE: {g.get('C', '')}", f"GNS: {g.get('G', '')}",
                            f"ELECTIVES: {g.get('E', '')}")):
        ws.cell(row=r0 + 12 + i, column=7, value=ln).font = TB(10)
    ws.cell(row=r0 - 1, column=10, value="SCORE GRADING").font = Font(name="Times New Roman", bold=True, underline="single")
    for j, hh in enumerate(("GRADE", "RANGE", "Points"), start=10):
        c = ws.cell(row=r0, column=j, value=hh)
        c.font, c.border, c.alignment = TB(9), box, mid
    for i, row in enumerate(_scale_rows(info["scale"], info.get("final")), 1):
        for j, v in enumerate(row, start=10):
            c = ws.cell(row=r0 + i, column=j, value=v)
            c.font, c.border, c.alignment = TB(9, False), box, mid
    for col, w in zip("ABCDEFGHIJKL", (6, 10, 40, 8, 7, 3, 22, 7, 3, 9, 13, 8)):
        ws.column_dimensions[col].width = w
    ws.page_setup.orientation = "landscape"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = ws.page_setup.fitToHeight = 1
    # ---- sheet 2: students (two rows per student: score / grade) ----
    w2 = wb.create_sheet("Detail Result Sheet")
    nc = len(d["cols"])
    oc = 3 + nc
    heads = ["S/No", "MATRIC NOS & FULL NAMES"] + [f"{c['code']}\n{c['units']}/{c['status']}" for c in d["cols"]] + \
            ["OTHER COURSES"]
    w2.cell(row=1, column=1, value=f"{info['inst']} — {info['programme']} — {info['title']} {info['line']}").font = TB(11)
    for j, hh in enumerate(heads, start=1):
        w2.merge_cells(start_row=3, start_column=j, end_row=4, end_column=j)
        c = w2.cell(row=3, column=j, value=hh)
        c.font, c.alignment = TB(9), mid
    for k, lab in enumerate(("PREVIOUS", "PRESENT", "CUMMULATIVE")):
        x = oc + 1 + 3 * k
        w2.merge_cells(start_row=3, start_column=x, end_row=3, end_column=x + 2)
        w2.cell(row=3, column=x, value=lab).font = TB(9)
        w2.cell(row=3, column=x).alignment = mid
        for q, sub in enumerate(("TNU", "TCP", "GPA")):
            c = w2.cell(row=4, column=x + q, value=sub)
            c.font, c.alignment = TB(8.5), mid
    rc = oc + 10
    w2.merge_cells(start_row=3, start_column=rc, end_row=4, end_column=rc)
    w2.cell(row=3, column=rc, value="REMARKS").font = TB(9)
    r = 5
    for i, s_ in enumerate(d["students"], 1):
        w2.merge_cells(start_row=r, start_column=1, end_row=r + 1, end_column=1)
        w2.cell(row=r, column=1, value=i).alignment = mid
        w2.cell(row=r, column=2, value=s_["matric"])
        w2.cell(row=r + 1, column=2, value=s_["name"])
        for j, col in enumerate(d["cols"]):
            sc, gd = _cell(s_, col)
            a = w2.cell(row=r, column=3 + j, value=(float(sc) if sc and sc[0].isdigit() else sc) or None)
            b = w2.cell(row=r + 1, column=3 + j, value=gd or None)
            a.alignment = b.alignment = mid
        w2.merge_cells(start_row=r, start_column=oc, end_row=r + 1, end_column=oc)
        w2.cell(row=r, column=oc, value="\n".join(_other(o) for o in s_["other"]) or None).alignment = top
        for k, tt in enumerate((s_["prev"], s_["pres"], s_["cum"])):
            x = oc + 1 + 3 * k
            for q, v in enumerate((tt[0], half_up(tt[1], 1), half_up(tt[2], 2))):
                w2.merge_cells(start_row=r, start_column=x + q, end_row=r + 1, end_column=x + q)
                c = w2.cell(row=r, column=x + q, value=v)
                c.alignment = mid
                if q == 1:
                    c.number_format = "0.0"
                elif q == 2:
                    c.number_format = "0.00"
        rm, codes = _remark(s_)
        w2.merge_cells(start_row=r, start_column=rc, end_row=r + 1, end_column=rc)
        w2.cell(row=r, column=rc, value=rm + ("\n" + "\n".join(_wrap(codes)) if codes else "")).alignment = top
        r += 2
    for row in w2.iter_rows(min_row=3, max_row=r - 1, max_col=rc):
        for c in row:
            c.border = box
            if c.row > 4:
                c.font = Font(name="Times New Roman", size=9)
    w2.column_dimensions["A"].width = 5
    w2.column_dimensions["B"].width = 30
    for j in range(nc):
        w2.column_dimensions[L(3 + j)].width = 6.5
    w2.column_dimensions[L(oc)].width = 15
    for j in range(9):
        w2.column_dimensions[L(oc + 1 + j)].width = 6
    w2.column_dimensions[L(rc)].width = 26
    w2.freeze_panes = "C5"
    w2.page_setup.orientation = "landscape"
    w2.page_setup.fitToWidth = 1
    w2.sheet_properties.pageSetUpPr.fitToPage = True
    w2.page_setup.fitToHeight = 0
    w2.print_title_rows = "3:4"
    last = r + 2
    for j, lab in enumerate(("H.O.D's Signature", "Dean's Signature", "Rector's Signature")):
        w2.cell(row=last, column=2 + j * 6, value="……………………………")
        nm = (info.get("sig") or {}).get(("hod", "dean", "rector")[j]) or ""
        if nm:
            w2.cell(row=last + 1, column=2 + j * 6, value=nm).font = Font(name="Times New Roman", size=9, bold=True)
        w2.cell(row=last + 2, column=2 + j * 6, value=lab).font = Font(name="Arial", size=9, bold=True, italic=True)
    w2.oddFooter.left.text = f"AB PAPER NO: {info.get('ab') or ''}"
    w2.oddFooter.right.text = f"Page &P of &N  Printed: {info['printed']}"
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf
