"""3.0 Dec: the three exports rule. Every list the app exports comes as PDF, Word and Excel (Excel only where it
cannot work is left out). This makes the PDF and the Word file of a plain table: heading lines, column names, rows."""
import io
import os


def _landscape(cols):
    return len(cols) > 8


def _w(c):
    """3.0 Online: room for long numbers and bank names (NELFUND list)."""
    c = c.upper()
    if c in ("ACCOUNT NAME", "BANK NAME", "BANK"):
        return 3
    if c in ("ACCOUNT NUMBER", "ACCOUNT NO", "NIN", "PHONE", "DATE SUBMITTED"):
        return 2.2
    return 1


def to_pdf(title_lines, cols, rows, logo=None, landscape=None):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.pagesizes import landscape as land
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape

    wide = _landscape(cols) if landscape is None else landscape
    size = land(A4) if wide else A4
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=size, leftMargin=1.2 * cm, rightMargin=1.2 * cm, topMargin=1.2 * cm,
                            bottomMargin=1.2 * cm, title=title_lines[-1] if title_lines else "Export")
    fs = 7 if len(cols) > 16 else (8 if len(cols) > 10 else 9.5)
    H = ParagraphStyle("h", fontName="Times-Bold", fontSize=12, leading=15, alignment=1)
    TH = ParagraphStyle("th", fontName="Helvetica-Bold", fontSize=fs, leading=fs + 2, alignment=1)
    TD = ParagraphStyle("td", fontName="Helvetica", fontSize=fs, leading=fs + 2)
    TC = ParagraphStyle("tc", parent=TD, alignment=1)
    head = [Paragraph(escape(t), H) for t in title_lines]
    story = []
    if logo and os.path.exists(logo):
        t = Table([[Image(logo, 1.8 * cm, 1.8 * cm), head]], colWidths=[2.2 * cm, None])
        t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
        story.append(t)
    else:
        story += head
    story.append(Spacer(1, 8))
    avail = size[0] - 2.4 * cm
    wide_cols = [i for i, c in enumerate(cols) if c.upper() in ("NAME", "FULL NAME", "REMARK", "REMARKS", "COURSE TITLE")]
    mid = [i for i, c in enumerate(cols) if "MATRIC" in c.upper()]
    weight = [4 if i in wide_cols else (2.2 if i in mid else _w(c)) for i, c in enumerate(cols)]
    unit = avail / sum(weight)
    widths = [unit * w for w in weight]
    data = [[Paragraph(escape(str(c)), TH) for c in cols]]
    for r in rows:
        data.append([Paragraph(escape("" if v is None else str(v)), TD if i in wide_cols else TC) for i, v in enumerate(r)])
    t = Table(data, colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black),
                           ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E7EFE9")),
                           ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    story.append(t)
    doc.build(story)
    buf.seek(0)
    return buf


def to_docx(title_lines, cols, rows, logo=None, landscape=None):
    import docx
    from docx.enum.section import WD_ORIENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Cm, Pt

    wide = _landscape(cols) if landscape is None else landscape
    d = docx.Document()
    sec = d.sections[0]
    if wide:
        sec.orientation = WD_ORIENT.LANDSCAPE
        sec.page_width, sec.page_height = Cm(29.7), Cm(21)
    else:
        sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.left_margin = sec.right_margin = sec.top_margin = sec.bottom_margin = Cm(1.3)
    fs = 7 if len(cols) > 16 else (8 if len(cols) > 10 else 10)
    if logo and os.path.exists(logo):
        p = d.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.add_run().add_picture(logo, width=Cm(1.8))
    for i, t in enumerate(title_lines):
        p = d.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run(t)
        r.bold, r.font.size = True, Pt(13 if i == 0 else 11)
        p.paragraph_format.space_after = Pt(2)
    t = d.add_table(rows=1 + len(rows), cols=len(cols))
    t.style = "Table Grid"
    for i, c in enumerate(cols):
        cell = t.rows[0].cells[i]
        cell.text = ""
        r = cell.paragraphs[0].add_run(str(c))
        r.bold, r.font.size = True, Pt(fs)
        cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
    for ri, row in enumerate(rows, 1):
        cells = t.rows[ri].cells
        for i, v in enumerate(row):
            cells[i].text = ""
            r = cells[i].paragraphs[0].add_run("" if v is None else str(v))
            r.font.size = Pt(fs)
    buf = io.BytesIO()
    d.save(buf)
    buf.seek(0)
    return buf
