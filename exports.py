"""Official TOPS score-sheet layout, shared by every export:
Print/PDF page, PDF download, Excel and Word, plus the import templates.

    [logo]  The Oke-Ogun Polytechnic, Saki
            DEPARTMENT: CIVIL ENGINEERING
            PROGRAMME/LEVEL: HND I
            2024/2025 SCORE SHEET FOR COURSE CODE: CEC 314
            COURSE TITLE: TRANSPORTATION ENGINEERING

    S/N | Matric No. | Student Name |   CA (CA, TEST)   |  Exam (CBT, PBT)  | Total
    Lecturer's Sign/Date: ......     HOD's Sign/Date: ......
"""
import io
import re

DOTS_L = "\u2026" * 5 + ".."
DOTS_H = "\u2026" * 6


def pad(v):
    """05, 50, 100 — whole numbers zero-padded to two digits like the sample."""
    if v is None or v == "":
        return ""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    if f.is_integer():
        return f"{int(f):02d}"
    return f"{f:.1f}"


def sc(v):
    """v4.8: a score with one decimal, like the desktop app — 14.0, 7.5, 0.0."""
    if v is None or v == "":
        return ""
    try:
        return f"{float(v):.1f}"
    except (TypeError, ValueError):
        return str(v)


def whole(v):
    """v4.8: the Total as a whole number — 50, 8, 100."""
    if v is None or v == "":
        return ""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    return str(int(f)) if f.is_integer() else f"{f:g}"


def dept_line(dept):
    d = re.sub(r"^\s*department\s+of\s+", "", dept or "", flags=re.I).strip()
    return f"DEPARTMENT: {d.upper()}"


def level_line(s):
    """HND II FIRST SEMESTER  /  ND II FIRST SEMESTER (PART - TIME) — like the desktop app.
    HND has no mode tag unless it is part time."""
    out = s["level"].upper()
    if s["semester"]:
        out += f" {s['semester'].upper()} SEMESTER"
    mode = (s["programme"] or "").lower().replace("-", " ")
    is_hnd = out.startswith("HND")
    if "part" in mode:
        out += " (PART - TIME)"
    elif "full" in mode and not is_hnd:
        out += " (FULL - TIME)"
    return out


def _body(rows, ca_group, exam_group, blank=False, grade=False):
    body = []
    for i, r in enumerate(rows, start=1):
        if blank:
            body.append([str(i), r["matric"], r["name"]] + [""] * (len(ca_group) + len(exam_group) + 1 + grade))
            continue
        total = "No ATT" if r["no_att"] else (whole(r["total"]) if r["total"] is not None else "")   # v5.3: absent = empty
        line = [str(i), r["matric"], r["name"]] + [sc(r[k]) for _, k in ca_group] \
            + [sc(r[k]) for _, k in exam_group] + [total]
        if grade:                                   # Export by grade / matric
            line.append("No ATT" if r["no_att"] else ("ABS" if r["total"] is None else (r["grade"] or "")))
        body.append(line)
    return body


def layout(s, rows, cfg, inst, dept, blank=False, total_only=False, with_grade=False):
    """Everything a renderer needs. blank=True gives an empty template body.
    Rerun students (matric year older than the class) go into a RERUNNERS section
    at the bottom, numbered from 1 again."""
    from grading import rerun_set
    ca_group = [("CA", "ca"), ("TEST", "test")]
    if cfg and cfg.get("use_prac"):
        ca_group.append(("PRACT", "prac"))
    exam_group = [("CBT", "cbt"), ("PBT", "pbt")]
    ca_label = "CA"
    if cfg and cfg.get("course_type") == "PROJECT":   # v3.9: the assessors' columns in place of CA / Exam
        n = int(float(cfg.get("proj_n") or 2))
        ca_group = [(str(cfg.get(f"proj_lbl{i + 1}") or "")[:14], k)
                    for i, k in enumerate(("ca", "test", "cbt")[:n])] if n > 1 else []
        exam_group, ca_label = [], "Assessors"
    if total_only:                       # S/N | Matric No. | Student Name | Total
        ca_group, exam_group = [], []
    if blank:
        main, rer = rows, []
    else:
        rr = rerun_set((r["matric"] for r in rows), s["session"], s["level"])
        main = [r for r in rows if str(r["matric"]).strip().upper() not in rr]
        rer = [r for r in rows if str(r["matric"]).strip().upper() in rr]
    return {
        "title": inst,
        "lines": [dept_line(dept),
                  "PROGRAMME/LEVEL: " + level_line(s),
                  f"{s['session']} SCORE SHEET FOR COURSE CODE: {s['course_code'].upper()}",
                  f"COURSE TITLE: {(s['course_title'] or '').upper()}"],
        "ca_group": ca_group, "exam_group": exam_group, "ca_label": ca_label,
        "body": _body(main, ca_group, exam_group, blank, with_grade),
        "rerun_body": _body(rer, ca_group, exam_group, grade=with_grade),
        "ncols": 3 + len(ca_group) + len(exam_group) + 1 + (1 if with_grade else 0),
        "total_label": total_label(cfg) if not blank else "Total",
        "tail": [total_label(cfg) if not blank else "Total"] + (["Grade"] if with_grade else []),
    }


def total_label(cfg):
    """'Total', or 'Total (+3)' when a bonus is added to every Total."""
    b = float((cfg or {}).get("adj_total") or 0)
    if not b:
        return "Total"
    n = f"{int(b)}" if b.is_integer() else f"{b:g}"
    return f"Total\n(+{n})" if b > 0 else f"Total\n({n})"   # two lines, like the official sheet


def sections(L):
    """(title, rows) for each table: the class list, then RERUNNERS if any."""
    out = [(None, L["body"])]
    if L.get("rerun_body"):
        out.append(("RERUNNERS", L["rerun_body"]))
    return out


def sign_text(sign, who):
    """Lecturer's / HOD's sign-date line text (names/dates filled in once signed)."""
    sign = sign or {}
    if who == "lec":
        d = sign.get("lec_date")
        return f"Lecturer’s Sign/Date: {d if d else DOTS_L}"
    d = sign.get("hod_date")
    return f"HOD’s Sign/Date: {d if d else DOTS_H}"


def sig_offset(sign, who, size_pt, img_w_pt):
    """v5.3: how far (points) from the start of the Sign/Date line the signature starts, so it stands exactly on
    top of the date."""
    try:
        from reportlab.pdfbase.pdfmetrics import stringWidth
        txt = sign_text(sign, who)
        lab = txt.split(": ", 1)[0] + ": "
        return max(0.0, stringWidth(lab, "Times-Bold", size_pt) + stringWidth(txt[len(lab):], "Times-Bold", size_pt) / 2
                   - img_w_pt / 2)
    except Exception:  # noqa: BLE001
        return 0.0


def _img_w_at(img, height_pt):
    from PIL import Image as _PI
    with _PI.open(img) as pi:
        return pi.size[0] * height_pt / max(pi.size[1], 1)


# ------------------------------------------------------------------ Excel --
def _xlsx_fill(ws, L, logo_path=None, sign=None, heading=True):
    from openpyxl.styles import Alignment, Border, Font, Side
    from openpyxl.utils import get_column_letter
    nc = L["ncols"]
    thin = Side(style="thin", color="000000")
    box = Border(top=thin, bottom=thin, left=thin, right=thin)
    tnr = "Times New Roman"
    row0 = 1
    if heading:
        if logo_path:
            try:
                from openpyxl.drawing.image import Image as XLImage
                img = XLImage(logo_path)
                img.width = img.height = 110          # logo 4x its old visible size
                ws.add_image(img, "A1")
            except Exception:      # noqa: BLE001 - logo is decoration only
                pass
        texts = [(L["title"], 16)] + [(t, 12) for t in L["lines"]]
        for i, (t, size) in enumerate(texts, start=1):
            ws.row_dimensions[i].height = 30 if i == 1 else 22
            ws.merge_cells(start_row=i, start_column=3, end_row=i, end_column=nc)
            c = ws.cell(row=i, column=3, value=t)
            c.font = Font(name=tnr, bold=True, size=size)
            c.alignment = Alignment(horizontal="left", vertical="center")
        ws.row_dimensions[6].height = 12
        row0 = 8
    for title, body in sections(L):
        if title:
            row0 += 1
            ws.merge_cells(start_row=row0, start_column=1, end_row=row0, end_column=nc)   # v4.8: centred
            c = ws.cell(row=row0, column=1, value=title)
            c.font = Font(name=tnr, bold=True, size=12)
            c.alignment = Alignment(horizontal="center", vertical="center")
            row0 += 1
        h1, h2 = row0, row0 + 1
        ntail = len(L.get("tail") or [L["total_label"]])
        heads = [(1, "S/N"), (2, "Matric No."), (3, "Student Name")] + \
            [(nc - ntail + 1 + k, lab) for k, lab in enumerate(L.get("tail") or [L["total_label"]])]
        for col, label in heads:
            ws.merge_cells(start_row=h1, start_column=col, end_row=h2, end_column=col)
            ws.cell(row=h1, column=col, value=label)
        c0 = 4
        for group, label in ((L["ca_group"], L.get("ca_label", "CA")), (L["exam_group"], "Exam")):
            if not group:
                continue
            ws.merge_cells(start_row=h1, start_column=c0, end_row=h1, end_column=c0 + len(group) - 1)
            ws.cell(row=h1, column=c0, value=label)
            for j, (sub, _) in enumerate(group):
                ws.cell(row=h2, column=c0 + j, value=sub)
            c0 += len(group)
        for r in (h1, h2):
            for col in range(1, nc + 1):
                c = ws.cell(row=r, column=col)
                c.font = Font(name=tnr, bold=True, size=11)
                c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                c.border = box
        ntail_ = len(L.get("tail") or [1])
        for i, row in enumerate(body, start=h2 + 1):
            for j, v in enumerate(row, start=1):
                c = ws.cell(row=i, column=j, value=v)        # text keeps the leading zero (05)
                c.font = Font(name=tnr, size=11, bold=4 <= j <= nc - ntail_ + 1)   # v4.9: score columns bold
                c.border = box
                c.alignment = Alignment(horizontal="left" if j == 3 else "center", vertical="center")
        row0 = h2 + len(body) + 1
    ntail = len(L.get("tail") or [1])
    widths = [6, 14, 34] + [8] * (nc - 3 - ntail) + [9 if nc - ntail > 3 else 10] + [8] * (ntail - 1)
    for j, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(j)].width = w
    if heading:
        end = row0 + 1
        sign = sign or {}
        if sign.get("lec_sig") or sign.get("hod_sig"):        # v3.7: the signature pictures above the Sign/Date line
            from openpyxl.drawing.image import Image as XLImage
            ws.row_dimensions[end].height = 46
            for who, col in (("lec", 1), ("hod", min(5, nc))):
                if sign.get(who + "_sig"):
                    try:
                        from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, OneCellAnchor
                        from openpyxl.drawing.xdr import XDRPositiveSize2D
                        im = XLImage(sign[who + "_sig"])
                        r = 46 / max(im.height, 1)
                        im.height, im.width = 46, int(im.width * r)
                        off_px = int(sig_offset(sign, who, 11, im.width * 0.75) / 0.75)   # v5.3: on top of the date
                        emu = 9525
                        im.anchor = OneCellAnchor(_from=AnchorMarker(col=col - 1, colOff=off_px * emu, row=end - 1,
                                                                     rowOff=0),
                                                  ext=XDRPositiveSize2D(im.width * emu, im.height * emu))
                        ws.add_image(im)
                    except Exception:  # noqa: BLE001
                        pass
            end += 1
        ws.cell(row=end, column=1, value=sign_text(sign, "lec")).font = Font(name=tnr, bold=True, size=11)
        ws.cell(row=end, column=min(5, nc), value=sign_text(sign, "hod")).font = Font(name=tnr, bold=True, size=11)
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToHeight = 0


def _sheet_title(name, used):
    t = re.sub(r"[\[\]\*\?/\\:]", " ", name or "Sheet").strip()[:31] or "Sheet"
    base, n = t, 2
    while t.lower() in used:
        suffix = f" ({n})"
        t = base[:31 - len(suffix)] + suffix
        n += 1
    used.add(t.lower())
    return t


def to_xlsx_many(items, logo_path=None, heading=True):
    """items: [(L, sign, sheet_name)] -> one workbook, one worksheet per course."""
    from openpyxl import Workbook
    wb = Workbook()
    used = set()
    for k, (L, sign, name) in enumerate(items):
        ws = wb.active if k == 0 else wb.create_sheet()
        ws.title = _sheet_title(name, used)
        _xlsx_fill(ws, L, logo_path, sign, heading)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def to_xlsx(L, logo_path=None, sign=None, heading=True):
    return to_xlsx_many([(L, sign, "Score Sheet")], logo_path, heading)


# ------------------------------------------------------------------- Word --
def _docx_new():
    import docx
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt
    d = docx.Document()
    sec = d.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.left_margin = sec.right_margin = Cm(1.8)
    sec.top_margin = sec.bottom_margin = Cm(1.5)
    st = d.styles["Normal"]
    st.font.name = "Times New Roman"
    st.element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman")
    st.font.size = Pt(11)
    st.paragraph_format.space_after = Pt(0)
    return d


def _docx_fill(d, L, logo_path=None, sign=None, heading=True):
    from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt
    sign = sign or {}

    def fix_widths(tbl, widths):
        tbl.autofit = False
        tblPr = tbl._tbl.tblPr
        lay = OxmlElement("w:tblLayout")
        lay.set(qn("w:type"), "fixed")
        tblPr.append(lay)
        grid = tbl._tbl.tblGrid
        for j, gc in enumerate(grid.findall(qn("w:gridCol"))):
            gc.set(qn("w:w"), str(int(widths[j].twips)))
        for row in tbl.rows:
            for j, c in enumerate(row.cells):
                if j < len(widths):
                    c.width = widths[j]

    def no_borders(tbl):
        tblPr = tbl._tbl.tblPr
        b = OxmlElement("w:tblBorders")
        for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
            e = OxmlElement(f"w:{edge}")
            e.set(qn("w:val"), "nil")
            b.append(e)
        tblPr.append(b)

    if heading:
        ht = d.add_table(rows=1, cols=2)
        no_borders(ht)
        fix_widths(ht, [Cm(3.3), Cm(14.1)])
        if logo_path:
            try:
                ht.rows[0].cells[0].paragraphs[0].add_run().add_picture(logo_path, width=Cm(2.7))
            except Exception:      # noqa: BLE001
                pass
        cell = ht.rows[0].cells[1]
        r = cell.paragraphs[0].add_run(L["title"])
        r.bold = True
        r.font.size = Pt(16)
        for t in L["lines"]:
            r = cell.add_paragraph().add_run(t)
            r.bold = True
            r.font.size = Pt(12)
        d.add_paragraph()

    nc = L["ncols"]

    def put(c, text, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER):
        c.text = ""
        para = c.paragraphs[0]
        para.alignment = align
        run = para.add_run(text)
        run.bold = bold
        run.font.size = Pt(11)
        c.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER

    for title, body in sections(L):
        if title:
            d.add_paragraph()
            ptitle = d.add_paragraph()
            ptitle.alignment = WD_ALIGN_PARAGRAPH.CENTER        # v4.8: RERUNNERS centred
            r = ptitle.add_run(title)
            r.bold = True
            r.font.size = Pt(12)
        t = d.add_table(rows=2, cols=nc)
        t.style = "Table Grid"
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        h0, h1 = t.rows[0].cells, t.rows[1].cells
        tail = L.get("tail") or [L["total_label"]]
        heads = [(0, "S/N"), (1, "Matric No."), (2, "Student Name")] + \
            [(nc - len(tail) + k, lab) for k, lab in enumerate(tail)]
        for col, label in heads:
            put(h0[col].merge(h1[col]), label)
        c0 = 3
        for group, label in ((L["ca_group"], L.get("ca_label", "CA")), (L["exam_group"], "Exam")):
            if not group:
                continue
            m = h0[c0].merge(h0[c0 + len(group) - 1]) if len(group) > 1 else h0[c0]
            put(m, label)
            for j, (sub, _) in enumerate(group):
                put(h1[c0 + j], sub)
            c0 += len(group)
        for row in body:
            cells = t.add_row().cells
            for j, v in enumerate(row):
                put(cells[j], v, bold=3 <= j <= nc - len(tail),      # v4.9: score columns in bold
                    align=WD_ALIGN_PARAGRAPH.LEFT if j == 2 else WD_ALIGN_PARAGRAPH.CENTER)
        extra = len(tail) - 1                       # Grade column
        tot_cm = 1.6 if nc - extra > 4 else 2.6
        name_cm = 17.4 - 1.1 - 2.4 - 1.45 * (nc - 4 - extra) - tot_cm - 1.45 * extra
        fix_widths(t, [Cm(1.1), Cm(2.4), Cm(name_cm)] + [Cm(1.45)] * (nc - 4 - extra) + [Cm(tot_cm)]
                   + [Cm(1.45)] * extra)
    if heading:
        d.add_paragraph()
        ft = d.add_table(rows=1, cols=2)
        no_borders(ft)
        fix_widths(ft, [Cm(8.0), Cm(9.4)])
        for j, who in enumerate(("lec", "hod")):
            c = ft.rows[0].cells[j]
            c.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.BOTTOM
            p = c.paragraphs[0]
            img = sign.get(who + "_sig")
            if img:
                try:
                    w_ = min(_img_w_at(img, 1.3 * 28.3465), 4.0 * 28.3465)          # v5.3: on top of the date
                    off_ = min(sig_offset(sign, who, 12, w_), max(0.0, 8.0 * 28.3465 - w_ - 6))
                    p.add_run().add_picture(img, width=Pt(w_))
                    p.paragraph_format.left_indent = Pt(off_)
                    p = c.add_paragraph()
                except Exception:  # noqa: BLE001
                    pass
            r = p.add_run(sign_text(sign, who))
            r.bold = True
            r.font.size = Pt(12)


def to_docx_many(items, logo_path=None, heading=True):
    """items: [(L, sign, name)] -> one Word file, each course starting on a new page."""
    from docx.enum.text import WD_BREAK
    d = _docx_new()
    for k, (L, sign, _name) in enumerate(items):
        if k:
            d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        _docx_fill(d, L, logo_path, sign, heading)
    buf = io.BytesIO()
    d.save(buf)
    buf.seek(0)
    return buf


def to_docx(L, logo_path=None, sign=None, heading=True):
    return to_docx_many([(L, sign, "")], logo_path, heading)


# -------------------------------------------------------------------- PDF --
def _pdf_story(L, logo_path=None, sign=None, heading=True):
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import Image, Paragraph, Spacer, Table, TableStyle
    sign = sign or {}
    big = ParagraphStyle("big", fontName="Times-Bold", fontSize=16, leading=19)
    hdr = ParagraphStyle("hdr", fontName="Times-Bold", fontSize=12, leading=14.5)
    cellL = ParagraphStyle("cl", fontName="Times-Roman", fontSize=10, leading=11.5, alignment=TA_LEFT)
    story = []
    if heading:
        text = [Paragraph(L["title"], big)] + [Paragraph(t, hdr) for t in L["lines"]]
        logo = ""
        if logo_path:
            try:
                logo = Image(logo_path, width=2.4 * cm, height=2.4 * cm)
            except Exception:      # noqa: BLE001
                logo = ""
        head = Table([[logo, text]], colWidths=[3.0 * cm, 14.7 * cm])
        head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                                  ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                  ("TOPPADDING", (0, 0), (0, 0), 0), ("VALIGN", (1, 0), (1, 0), "MIDDLE")]))
        story += [head, Spacer(1, 0.45 * cm)]

    nc = L["ncols"]
    n_ca, n_ex = len(L["ca_group"]), len(L["exam_group"])
    r0 = (["S/N", "Matric No.", "Student Name"] + ([L.get("ca_label", "CA")] + [""] * (n_ca - 1) if n_ca else [])
          + (["Exam"] + [""] * (n_ex - 1) if n_ex else []) + list(L.get("tail") or [L["total_label"]]))
    extra = len(L.get("tail") or [1]) - 1          # Grade column (Export by grade)
    r1 = ["", "", ""] + [s for s, _ in L["ca_group"]] + [s for s, _ in L["exam_group"]] + [""] * (1 + extra)
    if L.get("ca_label") == "Assessors" and n_ca:     # v3.9 project: wider assessor columns, names wrap
        from reportlab.lib.enums import TA_CENTER
        sub = ParagraphStyle("sub", fontName="Times-Bold", fontSize=9, leading=10, alignment=TA_CENTER)
        r1 = ["", "", ""] + [Paragraph(s_, sub) for s_, _ in L["ca_group"]] + [""] * (1 + extra)
        aw = 2.3 if n_ca <= 2 else 2.0
        widths = [1.2 * cm, 2.75 * cm, (17.1 - 1.2 - 2.75 - 1.95 - aw * n_ca - 1.5 * extra) * cm] + [aw * cm] * n_ca \
            + [1.95 * cm] + [1.5 * cm] * extra
    elif n_ca + n_ex:
        widths = [1.2 * cm, 2.75 * cm, (7.1 - 1.5 * extra) * cm] + [1.35 * cm] * (n_ca + n_ex) + [1.95 * cm] \
            + [1.5 * cm] * extra
    else:
        widths = [1.4 * cm, 3.4 * cm, (9.5 - 2.0 * extra) * cm, 3.0 * cm] + [2.0 * cm] * extra
    stl = [
        ("GRID", (0, 0), (-1, -1), 0.6, colors.black),
        ("FONT", (0, 0), (-1, 1), "Times-Bold", 10.5),
        ("FONT", (0, 2), (-1, -1), "Times-Roman", 10),
        ("FONT", (3, 2), (nc - 1 - extra, -1), "Times-Bold", 10),     # v4.9: CA, TEST, CBT, PBT and Total in bold
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 1.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
        ("SPAN", (0, 0), (0, 1)), ("SPAN", (1, 0), (1, 1)), ("SPAN", (2, 0), (2, 1)),
        ("SPAN", (nc - 1, 0), (nc - 1, 1)),
    ]
    if extra:
        stl.append(("SPAN", (nc - 2, 0), (nc - 2, 1)))
    if n_ca:
        stl.append(("SPAN", (3, 0), (3 + n_ca - 1, 0)))
    if n_ex:
        stl.append(("SPAN", (3 + n_ca, 0), (3 + n_ca + n_ex - 1, 0)))
    for title, body in sections(L):
        if title:
            story += [Spacer(1, 0.3 * cm), Paragraph(title, ParagraphStyle("sec", parent=hdr, alignment=1)),
                      Spacer(1, 0.15 * cm)]                    # v4.8: RERUNNERS centred
        data = [r0, r1] + [[*row[:2], Paragraph(row[2], cellL), *row[3:]] for row in body]
        tbl = Table(data, colWidths=widths, repeatRows=0)   # column titles once, not on every page
        tbl.setStyle(TableStyle(stl))
        story.append(tbl)
    if heading:
        story.append(Spacer(1, 0.6 * cm))

        def sig_cell(who):
            parts = []
            img = sign.get(who + "_sig")
            if img:
                try:                                     # v5.3: the signature stands exactly on top of the date
                    from PIL import Image as _PI
                    from reportlab.pdfbase.pdfmetrics import stringWidth
                    with _PI.open(img) as pi:
                        iw, ih = pi.size
                    sc_ = min(4.0 * cm / iw, 1.35 * cm / ih)
                    w, h = iw * sc_, ih * sc_
                    txt = sign_text(sign, who)
                    lab = txt.split(": ", 1)[0] + ": "
                    datew = stringWidth(txt[len(lab):], "Times-Bold", 11.5)
                    off = max(0.0, stringWidth(lab, "Times-Bold", 11.5) + datew / 2 - w / 2)
                    t_ = Table([["", Image(img, width=w, height=h)]], colWidths=[off + 0.01, w + 2], hAlign="LEFT")
                    t_.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                            ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                                            ("VALIGN", (0, 0), (-1, -1), "BOTTOM")]))
                    parts.append(t_)
                except Exception:  # noqa: BLE001
                    pass
            parts.append(Paragraph(sign_text(sign, who), ParagraphStyle(
                "s", fontName="Times-Bold", fontSize=11.5, leading=14)))
            return parts

        foot = Table([[sig_cell("lec"), sig_cell("hod")]], colWidths=[7.4 * cm, 10.2 * cm])
        foot.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
                                  ("LEFTPADDING", (0, 0), (-1, -1), 6)]))
        story.append(foot)
    return story


def to_pdf_many(items, logo_path=None, heading=True):
    """items: [(L, sign, name)] -> one PDF, each course starting on a new page."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import cm
    from reportlab.platypus import PageBreak, SimpleDocTemplate
    buf = io.BytesIO()
    first = items[0][0] if items else {"lines": ["", "", ""], "title": ""}
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=1.6 * cm, rightMargin=1.6 * cm,
                            topMargin=1.4 * cm, bottomMargin=1.4 * cm,
                            title=first["lines"][2] if len(items) == 1 else "Score sheets",
                            author=first["title"])
    story = []
    for k, (L, sign, _name) in enumerate(items):
        if k:
            story.append(PageBreak())
        story += _pdf_story(L, logo_path, sign, heading)
    doc.build(story)
    buf.seek(0)
    return buf


def to_pdf(L, logo_path=None, sign=None, heading=True):
    return to_pdf_many([(L, sign, "")], logo_path, heading)


# -------------------------------------------------------- Matric & Total --
def matric_total_xlsx(rows):
    """Portal upload file: column A Matric No, column B Total — no heading, nothing else."""
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.append(["Matric No", "Total"])
    for c in ws[1]:
        c.font = Font(bold=True)
    for r in rows:
        if r["no_att"]:
            total = "No ATT"
        elif r["total"] is None:
            total = None                         # absent: the Total cell is left completely empty
        else:
            total = int(r["total"])
        ws.append([r["matric"], total])
    ws.column_dimensions["A"].width = 16
    ws.column_dimensions["B"].width = 10
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


# ------------------------------------------------ simple reports (lists) --
def report(fmt, title, lines, sections, logo_path=None, landscape=False):
    """Register / accreditation style report with the TOPS heading.
    sections: [{"pre": [text], "headers": [...], "rows": [[...]], "widths": [cm...],
                "left": {col indexes left-aligned}, "post": [text]}]"""
    return {"pdf": _report_pdf, "docx": _report_docx, "xlsx": _report_xlsx}[fmt](
        title, lines, sections, logo_path)


def _report_pdf(title, lines, sections, logo_path):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import (Image, Paragraph, SimpleDocTemplate, Spacer, Table,
                                    TableStyle)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=1.6 * cm, rightMargin=1.6 * cm,
                            topMargin=1.4 * cm, bottomMargin=1.4 * cm, title=lines[-1] if lines else title)
    big = ParagraphStyle("big", fontName="Times-Bold", fontSize=16, leading=19)
    hdr = ParagraphStyle("hdr", fontName="Times-Bold", fontSize=12, leading=14.5)
    cell = ParagraphStyle("c", fontName="Times-Roman", fontSize=10, leading=11.5)
    cellb = ParagraphStyle("cb", fontName="Times-Bold", fontSize=10, leading=11.5, alignment=1)
    logo = ""
    if logo_path:
        try:
            logo = Image(logo_path, width=2.4 * cm, height=2.4 * cm)
        except Exception:      # noqa: BLE001
            logo = ""
    head = Table([[logo, [Paragraph(title, big)] + [Paragraph(t, hdr) for t in lines]]],
                 colWidths=[3.0 * cm, 14.7 * cm])
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    from reportlab.platypus import PageBreak
    story = [head, Spacer(1, 0.4 * cm)]
    for k, sec in enumerate(sections):
        if k and sec.get("new_page"):
            story.append(PageBreak())
        for t in sec.get("pre", []):
            story.append(Paragraph(t, hdr))
        if sec.get("pre"):
            story.append(Spacer(1, 0.15 * cm))
        left = sec.get("left", set())
        data = [[Paragraph(h, cellb) for h in sec["headers"]]]

        def para(v, st):
            try:
                return Paragraph(str(v), st)
            except ValueError:                               # 3.0 Nov: a stray < or & (e.g. read by OCR)
                from xml.sax.saxutils import escape
                return Paragraph(escape(str(v)), st)
        for row in sec["rows"]:
            data.append([para(v, cell) if j in left else str(v) for j, v in enumerate(row)])
        tbl = Table(data, colWidths=[w * cm for w in sec["widths"]], repeatRows=0)
        tbl.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.6, colors.black),
                                 ("FONT", (0, 1), (-1, -1), "Times-Roman", 10),
                                 ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                                 ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                 ("TOPPADDING", (0, 0), (-1, -1), 1.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5)]))
        story.append(tbl)
        for t in sec.get("post", []):
            story += [Spacer(1, 0.2 * cm), Paragraph(t, hdr)]
        story.append(Spacer(1, 0.5 * cm))
    doc.build(story)
    buf.seek(0)
    return buf


def _report_docx(title, lines, sections, logo_path):
    from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt
    d = _docx_new()

    def widths_fixed(tbl, ws):
        tbl.autofit = False
        lay = OxmlElement("w:tblLayout")
        lay.set(qn("w:type"), "fixed")
        tbl._tbl.tblPr.append(lay)
        for j, gc in enumerate(tbl._tbl.tblGrid.findall(qn("w:gridCol"))):
            gc.set(qn("w:w"), str(int(Cm(ws[j]).twips)))
        for row in tbl.rows:
            for j, c in enumerate(row.cells):
                c.width = Cm(ws[j])

    ht = d.add_table(rows=1, cols=2)
    b = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        e = OxmlElement(f"w:{edge}")
        e.set(qn("w:val"), "nil")
        b.append(e)
    ht._tbl.tblPr.append(b)
    widths_fixed(ht, [3.3, 14.1])
    if logo_path:
        try:
            ht.rows[0].cells[0].paragraphs[0].add_run().add_picture(logo_path, width=Cm(2.7))
        except Exception:      # noqa: BLE001
            pass
    c = ht.rows[0].cells[1]
    r = c.paragraphs[0].add_run(title)
    r.bold, r.font.size = True, Pt(16)
    for t in lines:
        r = c.add_paragraph().add_run(t)
        r.bold, r.font.size = True, Pt(12)
    from docx.enum.text import WD_BREAK
    for k, sec in enumerate(sections):
        if k and sec.get("new_page"):
            d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        else:
            d.add_paragraph()
        for t in sec.get("pre", []):
            r = d.add_paragraph().add_run(t)
            r.bold, r.font.size = True, Pt(12)
        left = sec.get("left", set())
        t = d.add_table(rows=1, cols=len(sec["headers"]))
        t.style = "Table Grid"
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        for j, h in enumerate(sec["headers"]):
            cl = t.rows[0].cells[j]
            cl.text = ""
            p = cl.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            rr = p.add_run(h)
            rr.bold, rr.font.size = True, Pt(10.5)
            cl.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
        for row in sec["rows"]:
            cells = t.add_row().cells
            for j, v in enumerate(row):
                cells[j].text = ""
                p = cells[j].paragraphs[0]
                p.alignment = WD_ALIGN_PARAGRAPH.LEFT if j in left else WD_ALIGN_PARAGRAPH.CENTER
                p.add_run(str(v)).font.size = Pt(10.5)
        widths_fixed(t, sec["widths"])
        for tx in sec.get("post", []):
            p = d.add_paragraph()
            p.paragraph_format.space_before = Pt(6)
            r = p.add_run(tx)
            r.bold, r.font.size = True, Pt(12)
    buf = io.BytesIO()
    d.save(buf)
    buf.seek(0)
    return buf


def _report_xlsx(title, lines, sections, logo_path):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, Side
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    ws = wb.active
    ws.title = "Report"
    nc = max(len(s["headers"]) for s in sections) if sections else 3
    thin = Side(style="thin", color="000000")
    box = Border(top=thin, bottom=thin, left=thin, right=thin)
    tnr = "Times New Roman"
    if logo_path:
        try:
            from openpyxl.drawing.image import Image as XLImage
            img = XLImage(logo_path)
            img.width = img.height = 100
            ws.add_image(img, "A1")
        except Exception:      # noqa: BLE001
            pass
    for i, (t, size) in enumerate([(title, 16)] + [(x, 12) for x in lines], start=1):
        ws.row_dimensions[i].height = 26 if i == 1 else 20
        c = ws.cell(row=i, column=min(3, nc), value=t)
        c.font = Font(name=tnr, bold=True, size=size)
    row = len(lines) + 3
    for sec in sections:
        for t in sec.get("pre", []):
            ws.cell(row=row, column=1, value=t).font = Font(name=tnr, bold=True, size=12)
            row += 1
        left = sec.get("left", set())
        for j, h in enumerate(sec["headers"], start=1):
            c = ws.cell(row=row, column=j, value=h)
            c.font, c.border = Font(name=tnr, bold=True, size=11), box
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        row += 1
        for r in sec["rows"]:
            for j, v in enumerate(r, start=1):
                c = ws.cell(row=row, column=j, value=v)
                c.font, c.border = Font(name=tnr, size=11), box
                c.alignment = Alignment(horizontal="left" if (j - 1) in left else "center", vertical="center")
            row += 1
        for t in sec.get("post", []):
            ws.cell(row=row, column=1, value=t).font = Font(name=tnr, bold=True, size=12)
            row += 1
        row += 1
        for j, w in enumerate(sec["widths"], start=1):
            ws.column_dimensions[get_column_letter(j)].width = max(ws.column_dimensions[get_column_letter(j)].width or 0, w * 4.6)
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf
