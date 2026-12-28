"""Shared builder for the v3.8 reports — Summary Result Sheet, Grand Result, Honours List, Senate Report,
Course Statistics, Transcript — in the same TOPS heading as the Detail Result Sheet, as PDF, Word or Excel.

doc = {
  "info": {inst, school, dept, programme, logo, printed, ab, sig: {"hod": name, "dean": name, "rector": name}},
  "title": "SEMESTER SUMMARY RESULT SHEET.", "line": "2024/2025, FIRST SEMESTER ND 2",
  "orient": "portrait" | "landscape" | "official",
  "blocks": [ {"heading": "PASS LIST", "head": [[...], [...]], "spans": [(c0, r0, c1, r1)], "rows": [[...]],
               "widths": [relative...], "left": {col indexes left-aligned}, "shade": {row index: hex}},
              {"kv": [(label, value)], "heading": "SUMMARY", "width": 220},
              {"text": "..."} , {"pagebreak": True} ],
  "signatures": True, "sig_dates": False, "transcript": False }
"""
import io

PAGES = {"official": (1006.3, 595.3)}


def _esc(s):
    return str(s if s is not None else "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _size(orient):
    from reportlab.lib.pagesizes import A4, landscape
    return PAGES.get(orient) or (landscape(A4) if orient == "landscape" else A4)


# ===================================================================== PDF ===
def build_pdf(doc):
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfgen import canvas as rl_canvas
    from reportlab.platypus import Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    info = doc["info"]
    PG = _size(doc.get("orient", "portrait"))
    K = colors.black

    class Numbered(rl_canvas.Canvas):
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
                self.drawString(40, 20, f"AB PAPER NO: {info.get('ab') or ''}")
                self.setFont("Times-Bold", 9)
                self.drawRightString(PG[0] - 40, 20, f"Page {self._pageNumber} of {n}  Printed: {info['printed']}")
                super().showPage()
            super().save()

    def P(txt, size=8.5, bold=False, align=0, font=None, lead=None, color=None):
        st = ParagraphStyle("x", fontName=font or ("Times-Bold" if bold else "Times-Roman"), fontSize=size,
                            leading=lead or size + 1.6, alignment=align)
        if color:
            st.textColor = colors.HexColor(color)
        return Paragraph(txt, st)
    buf = io.BytesIO()
    d = SimpleDocTemplate(buf, pagesize=PG, leftMargin=26, rightMargin=26, topMargin=20, bottomMargin=36,
                          title=doc.get("title", "Report"))
    W = PG[0] - 52
    story = []
    # heading: logo | institution + lines | AB paper  (transcript: logo on both sides)
    def logo():
        if info.get("logo"):
            try:
                return Image(info["logo"], width=62, height=62, kind="proportional")
            except Exception:                                # noqa: BLE001
                return ""
        return ""
    lines = [P(f"<b>{_esc(info['inst'])}</b>", 14.5, font="Helvetica-Bold", align=1, lead=18)]
    if doc.get("transcript"):
        lines += [P(f"<b>SCHOOL OF {_esc(info['school']).upper()} — DEPARTMENT OF {_esc(info['dept']).upper()}</b>", 9.5,
                    True, 1), Spacer(1, 6), P("<b>TRANSCRIPT</b>", 17, True, 1, lead=20)]
        gold = Table([[""]], colWidths=[180], rowHeights=[3])
        gold.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#C8971A"))]))
        lines += [gold]
        head = Table([[logo(), lines, logo()]], colWidths=[80, W - 160, 80])
    else:
        lines += [Spacer(1, 4)] + [P(f"<b>{_esc(t)}</b>", 10.5, True, lead=12.4) for t in (
            f"SCHOOL: {info['school']}", f"DEPARTMENT: {info['dept']}", f"PROGRAMME: {info['programme']}",
            doc.get("title", ""), doc.get("line", "")) if t]
        ab = P(f"<b>AB PAPER NO: {_esc(info.get('ab') or '')}</b>", 8.5, font="Helvetica-Bold", align=2)
        head = Table([[logo(), lines, ab]], colWidths=[80, W - 210, 130])
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("ALIGN", (0, 0), (0, 0), "LEFT"),
                              ("ALIGN", (1, 0), (1, 0), "CENTER"),
                              ("ALIGN", (-1, 0), (-1, 0), "RIGHT"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    story += [head, Spacer(1, 10)]
    for b in doc["blocks"]:
        if b.get("pagebreak"):
            story.append(PageBreak())
            continue
        if b.get("text") is not None:
            story += [P(b["text"], b.get("size", 9), b.get("bold", False), b.get("align", 0)), Spacer(1, 4)]
            continue
        if b.get("kv") is not None:
            kw = b.get("keyw")
            rows = [[P(_esc(k), 8.6, k.upper() == "TOTAL" or bool(kw)),
                     P(f"<b>{_esc(v)}</b>" if k.upper() == "TOTAL" else _esc(v), 8.8, align=0 if kw else 1)]
                    for k, v in b["kv"]]
            w = b.get("width", 230)
            t = Table(rows, colWidths=[kw, w - kw] if kw else [w - 50, 50], rowHeights=16)
            t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), .6, K), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
            t.hAlign = b.get("halign", "LEFT")
            items = ([P(f"<b>{_esc(b['heading'])}</b>", 10, True, 1 if b.get("halign") == "CENTER" else 0)] if b.get("heading") else []) + [t]
            story += [KeepTogether(items), Spacer(1, 8)]
            continue
        rel = b["widths"]
        tw = W * b.get("scale", 1.0)
        widths = [tw * x / sum(rel) for x in rel]
        left = b.get("left", set())
        fs = b.get("size", 8)
        data = []
        for hr in b.get("head", []):
            data.append([P(f"<b>{_esc(c)}</b>".replace("\n", "<br/>"), fs, True, 1) if c != "" else "" for c in hr])
        nh = len(data)
        for r in b["rows"]:
            data.append([P(_esc(c).replace("\n", "<br/>"), fs, False, 0 if j in left else 1) if c not in ("", None) else ""
                         for j, c in enumerate(r)])
        if not b["rows"]:
            data.append([P("<i>none</i>", fs, align=1)] + [""] * (len(rel) - 1))
        t = Table(data, colWidths=widths, repeatRows=nh)
        sty = [("GRID", (0, 0), (-1, -1), .5, K), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
               ("BACKGROUND", (0, 0), (-1, nh - 1), colors.HexColor("#EEF3F0")),
               ("TOPPADDING", (0, 0), (-1, -1), 1.4), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.8),
               ("LEFTPADDING", (0, 0), (-1, -1), 2.2), ("RIGHTPADDING", (0, 0), (-1, -1), 2.2)]
        if not b["rows"]:
            sty.append(("SPAN", (0, nh), (-1, nh)))
        for (c0, r0, c1, r1) in b.get("spans", []):
            sty.append(("SPAN", (c0, r0), (c1, r1)))
        for ri, col in (b.get("shade") or {}).items():
            sty.append(("BACKGROUND", (0, nh + ri), (-1, nh + ri), colors.HexColor(col)))
        for ri in b.get("bold_rows", []):
            sty.append(("FONTNAME", (0, nh + ri), (-1, nh + ri), "Times-Bold"))
        t.setStyle(TableStyle(sty))
        t.hAlign = "LEFT"
        if b.get("heading"):
            story.append(P(f"<b>{_esc(b['heading'])}</b>", 10.5, True, 1 if b.get("center", True) else 0))
            story.append(Spacer(1, 3))
        story += [t, Spacer(1, 9)]
    if doc.get("signatures", True):
        sig = info.get("sig") or {}
        cells = []
        for key, lab in (("hod", "H.O.D's Signature"), ("dean", "Dean's Signature"), ("rector", "Rector's Signature")):
            name = sig.get(key) or ""
            txt = "……………………………………" + (f"<br/><b>{_esc(name)}</b>" if name else "") + f"<br/><i><b>{lab}</b></i>"
            if doc.get("sig_dates"):
                txt += "<br/>Date: ……………………"
            cells.append(P(txt, 8.8, font="Helvetica-BoldOblique" if not name else "Helvetica", align=1, lead=11))
        st = Table([cells], colWidths=[W / 3] * 3)
        story += [Spacer(1, 26), KeepTogether([st])]
    d.build(story, canvasmaker=Numbered)
    buf.seek(0)
    return buf


# ==================================================================== Word ===
def build_docx(doc):
    import docx
    from docx.enum.section import WD_ORIENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor
    info = doc["info"]
    D = docx.Document()
    sec = D.sections[0]
    orient = doc.get("orient", "portrait")
    if orient == "portrait":
        sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    else:
        sec.orientation = WD_ORIENT.LANDSCAPE
        sec.page_width, sec.page_height = (Cm(35.5), Cm(21)) if orient == "official" else (Cm(29.7), Cm(21))
    sec.left_margin = sec.right_margin = Cm(1.0)
    sec.top_margin, sec.bottom_margin = Cm(0.9), Cm(1.2)
    usable = (sec.page_width - sec.left_margin - sec.right_margin) / 360000
    st = D.styles["Normal"]
    st.font.name, st.font.size = "Times New Roman", Pt(8.5)
    st.paragraph_format.space_after = Pt(0)

    def put(cell, text, bold=False, size=8.5, center=True):
        cell.text = ""
        p = cell.paragraphs[0]
        lines = str(text if text is not None else "").split("\n")
        for i, ln in enumerate(lines):
            r = p.add_run(ln)
            r.bold, r.font.size = bold, Pt(size)
            if i < len(lines) - 1:
                r.add_break()
        if center:
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER

    def widths(t, cms):
        t.autofit = False
        for i, gc in enumerate(t._tbl.tblGrid.findall(qn("w:gridCol"))):
            if i < len(cms):
                gc.set(qn("w:w"), str(int(cms[i] * 567)))
        for row in t.rows:
            for i, c in enumerate(row.cells):
                if i < len(cms):
                    c.width = Cm(cms[i])

    def header_row(row):
        tr = row._tr.get_or_add_trPr()
        e = OxmlElement("w:tblHeader")
        e.set(qn("w:val"), "true")
        tr.append(e)
    fp = sec.footer.paragraphs[0]
    r = fp.add_run(f"AB PAPER NO: {info.get('ab') or ''}        Printed: {info['printed']}")
    r.bold, r.font.size = True, Pt(8)
    # heading
    ht = D.add_table(rows=1, cols=3)
    if info.get("logo"):
        for ci in ((0, 2) if doc.get("transcript") else (0,)):
            try:
                ht.rows[0].cells[ci].paragraphs[0].add_run().add_picture(info["logo"], width=Cm(2.0))
            except Exception:                                # noqa: BLE001
                pass
    c = ht.rows[0].cells[1]
    put(c, info["inst"], True, 14)
    if doc.get("transcript"):
        for ln, sz in ((f"SCHOOL OF {info['school'].upper()} — DEPARTMENT OF {info['dept'].upper()}", 9.5), ("TRANSCRIPT", 16)):
            p = c.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            rr = p.add_run(ln)
            rr.bold, rr.font.size = True, Pt(sz)
            if ln == "TRANSCRIPT":
                rr.underline = True
                rr.font.color.rgb = RGBColor(0x1B, 0x6B, 0x3A)
    else:
        for ln in (f"SCHOOL: {info['school']}", f"DEPARTMENT: {info['dept']}", f"PROGRAMME: {info['programme']}",
                   doc.get("title", ""), doc.get("line", "")):
            if ln:
                rr = c.add_paragraph().add_run(ln)
                rr.bold, rr.font.size = True, Pt(10)
        put(ht.rows[0].cells[2], f"AB PAPER NO: {info.get('ab') or ''}", True, 8)
    widths(ht, [2.6, usable - 6.2, 3.6])
    D.add_paragraph()
    for b in doc["blocks"]:
        if b.get("pagebreak"):
            D.add_page_break()
            continue
        if b.get("text") is not None:
            rr = D.add_paragraph().add_run(b["text"].replace("<b>", "").replace("</b>", "").replace("<br/>", "\n"))
            rr.bold = b.get("bold", False)
            continue
        if b.get("kv") is not None:
            if b.get("heading"):
                rr = D.add_paragraph().add_run(b["heading"])
                rr.bold = True
            t = D.add_table(rows=0, cols=2)
            t.style = "Table Grid"
            for k, v in b["kv"]:
                cells = t.add_row().cells
                put(cells[0], k, k.upper() == "TOTAL", 8.5, False)
                put(cells[1], v, k.upper() == "TOTAL", 8.5)
            widths(t, [3.2, 8.4] if b.get("keyw") else [5.2, 1.6])
            D.add_paragraph()
            continue
        if b.get("heading"):
            p = D.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            rr = p.add_run(b["heading"])
            rr.bold, rr.font.size = True, Pt(10.5)
        nh = len(b.get("head", []))
        ncol = len(b["widths"])
        t = D.add_table(rows=nh, cols=ncol)
        t.style = "Table Grid"
        fs = b.get("size", 8)
        for i, hr in enumerate(b.get("head", [])):
            for j, v in enumerate(hr):
                if v != "":
                    put(t.rows[i].cells[j], v, True, fs)
            header_row(t.rows[i])
        for (c0, r0, c1, r1) in b.get("spans", []):
            if r1 < nh:
                a = t.rows[r0].cells[c0]
                txt = a.text
                m = a.merge(t.rows[r1].cells[c1])
                put(m, txt, True, fs)
        left = b.get("left", set())
        for r in b["rows"]:
            cells = t.add_row().cells
            for j, v in enumerate(r):
                put(cells[j], "" if v is None else v, False, fs, j not in left)
        rel = b["widths"]
        widths(t, [usable * b.get("scale", 1.0) * x / sum(rel) for x in rel])
        D.add_paragraph()
    if doc.get("signatures", True):
        sig = info.get("sig") or {}
        D.add_paragraph()
        t = D.add_table(rows=1, cols=3)
        for j, (key, lab) in enumerate((("hod", "H.O.D's Signature"), ("dean", "Dean's Signature"),
                                        ("rector", "Rector's Signature"))):
            put(t.rows[0].cells[j], "……………………………………\n" + (sig.get(key) + "\n" if sig.get(key) else "") + lab
                + ("\nDate: ……………………" if doc.get("sig_dates") else ""), True, 9)
    buf = io.BytesIO()
    D.save(buf)
    buf.seek(0)
    return buf


# =================================================================== Excel ===
def build_xlsx(doc):
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as XImage
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter as L
    info = doc["info"]
    wb = Workbook()
    ws = wb.active
    ws.title = (doc.get("sheet") or "Report")[:30]
    thin = Side(style="thin")
    box = Border(top=thin, bottom=thin, left=thin, right=thin)
    F = lambda b=False, s=10: Font(name="Times New Roman", bold=b, size=s)
    mid = Alignment(horizontal="center", vertical="center", wrap_text=True)
    lft = Alignment(horizontal="left", vertical="center", wrap_text=True)
    if info.get("logo"):
        try:
            im = XImage(info["logo"])
            im.width = im.height = 70
            ws.add_image(im, "A1")
        except Exception:                                    # noqa: BLE001
            pass
    head = [info["inst"]] + ([f"SCHOOL OF {info['school'].upper()} — DEPARTMENT OF {info['dept'].upper()}", "TRANSCRIPT"]
                             if doc.get("transcript") else
                             [f"SCHOOL: {info['school']}", f"DEPARTMENT: {info['dept']}", f"PROGRAMME: {info['programme']}",
                              doc.get("title", ""), doc.get("line", "")])
    for i, t in enumerate([h for h in head if h], start=1):
        ws.cell(row=i, column=3, value=t).font = F(True, 14 if i == 1 else 10.5)
    if not doc.get("transcript"):
        ws.cell(row=1, column=10, value=f"AB PAPER NO: {info.get('ab') or ''}").font = F(True, 9)
    r = 8
    maxc = 1
    for b in doc["blocks"]:
        if b.get("pagebreak"):
            r += 1
            continue
        if b.get("text") is not None:
            ws.cell(row=r, column=1, value=b["text"].replace("<b>", "").replace("</b>", "").replace("<br/>", " ")).font = F(b.get("bold", False))
            r += 1
            continue
        if b.get("heading"):
            ws.cell(row=r, column=1, value=b["heading"]).font = F(True, 11)
            r += 1
        if b.get("kv") is not None:
            for k, v in b["kv"]:
                a, c = ws.cell(row=r, column=2, value=k), ws.cell(row=r, column=3, value=v)
                a.border = c.border = box
                a.font = c.font = F(k.upper() == "TOTAL")
                r += 1
            r += 1
            continue
        r0 = r
        for hr in b.get("head", []):
            for j, v in enumerate(hr, start=1):
                cc = ws.cell(row=r, column=j, value=v if v != "" else None)
                cc.font, cc.alignment, cc.border = F(True, 9), mid, box
                cc.fill = PatternFill("solid", fgColor="EEF3F0")
            r += 1
        for (c0, a0, c1, a1) in b.get("spans", []):
            if a1 < len(b.get("head", [])):
                ws.merge_cells(start_row=r0 + a0, start_column=c0 + 1, end_row=r0 + a1, end_column=c1 + 1)
        left = b.get("left", set())
        for row in b["rows"]:
            for j, v in enumerate(row, start=1):
                vv = v
                if isinstance(v, str):
                    try:
                        vv = float(v) if v.strip() and v.replace(".", "", 1).isdigit() else v
                    except ValueError:
                        vv = v
                cc = ws.cell(row=r, column=j, value=vv if vv != "" else None)
                cc.font, cc.border = F(False, 9), box
                cc.alignment = lft if (j - 1) in left else mid
            r += 1
        maxc = max(maxc, len(b["widths"]))
        for j, w in enumerate(b["widths"], start=1):
            cur = ws.column_dimensions[L(j)].width or 0
            ws.column_dimensions[L(j)].width = max(cur, min(48, w * 1.6))
        r += 1
    if doc.get("signatures", True):
        sig = info.get("sig") or {}
        r += 1
        for j, (key, lab) in enumerate((("hod", "H.O.D's Signature"), ("dean", "Dean's Signature"),
                                        ("rector", "Rector's Signature"))):
            col = 2 + j * 3
            ws.cell(row=r, column=col, value="……………………………")
            if sig.get(key):
                ws.cell(row=r + 1, column=col, value=sig[key]).font = F(True, 9)
            ws.cell(row=r + 2, column=col, value=lab).font = Font(name="Arial", size=9, bold=True, italic=True)
    ws.page_setup.orientation = "portrait" if doc.get("orient", "portrait") == "portrait" else "landscape"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.oddFooter.left.text = f"AB PAPER NO: {info.get('ab') or ''}"
    ws.oddFooter.right.text = f"Page &P of &N  Printed: {info['printed']}"
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def build(fmt, doc):
    return {"pdf": build_pdf, "docx": build_docx, "xlsx": build_xlsx}[fmt](doc)
