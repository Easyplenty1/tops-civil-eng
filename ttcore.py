"""Time Table core (v3.1): generator + PDF/Word/Excel in the new TOPS design.

Grid: 5 days x 3 periods (8-10, 10-12, 12-2) by default; days and periods are editable per semester (v3.5). One grid per class (ND 1 / ND 2 / HND 1 / HND 2 Civil);
Full Time and Part Time take lectures together. Each period is 2 hours, so a course with
CH contact hours gets CH // 2 periods a week (at least 1). Clashes avoided while generating:
  - one lecturer cannot be in two classes in the same period;
  - one venue cannot hold two classes in the same period;
  - the same course is not put twice on the same day (when it can be avoided).
"""
import io
import re

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
PERIODS = ["8:00 – 10:00", "10:00 – 12:00", "12:00 – 2:00"]
SHORT_P = ["8–10", "10–12", "12–2"]
ALL_DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def short_label(label):
    """'8:00 – 10:00' -> '8–10';  '2:30 – 4:00' -> '2:30–4'."""
    s = re.sub(r":00\b", "", str(label or ""))
    return re.sub(r"\s*[–-]\s*", "–", s).strip()


def period_hours(label):
    """Length of a period from its label ('12:00 – 2:00' = 2 hours). 2 when it cannot be read."""
    m = re.match(r"\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*[–-]\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", str(label or ""), re.I)
    if not m:
        return 2
    a = int(m.group(1)) + int(m.group(2) or 0) / 60
    b = int(m.group(4)) + int(m.group(5) or 0) / 60
    if b <= a:
        b += 12
    h = b - a
    return h if 0.5 <= h <= 6 else 2


def layout(meta=None):
    """(days, periods, short labels) of a time table — editable per semester, the 5 x 3 grid by default."""
    meta = meta or {}
    days = meta.get("days_list") or DAYS
    periods = meta.get("periods_list") or PERIODS
    return days, periods, [short_label(p) for p in periods]


def periods_for(ch, hours=2):
    try:
        ch = int(ch or 0)
    except (TypeError, ValueError):
        ch = 0
    return max(1, int(round(ch / (hours or 2))) if ch else 1)


def short_name(name):
    """'Engr. Salaudeen Sikiru' -> 'Engr. Salaudeen S.'  (for small grid cells)."""
    parts = (name or "").split()
    if len(parts) >= 3:
        return f"{parts[0]} {parts[1]} {parts[2][0]}."
    return name or ""


def generate(courses, venues=None, keep=None, nd=5, np_=3, hours=2):
    """courses: [{cls, code, title, ch, lecturers:[names], venue}] (one per class+code).
    keep: existing placements {(day, period, cls): {...}} that must stay (locked).
    Returns (placements {(d, p, cls): course}, unplaced [course])."""
    grid = dict(keep or {})
    busy_l, busy_v = {}, {}
    for (d, p, cl), c in grid.items():
        for l in c.get("lecturers", []):
            busy_l.setdefault((d, p), set()).add(l)
        if c.get("venue"):
            busy_v.setdefault((d, p), set()).add(c["venue"])
    unplaced = []
    by_cls = {}
    for c in courses:
        by_cls.setdefault(c["cls"], []).append(c)
    # hardest first: classes with most periods, courses with most periods / most lecturers
    for cl in sorted(by_cls, key=lambda k: -sum(periods_for(c["ch"], hours) for c in by_cls[k])):
        todo = []
        for c in sorted(by_cls[cl], key=lambda c: (-periods_for(c["ch"], hours), -len(c.get("lecturers", [])), c["code"])):
            have = sum(1 for (d, p, k), x in grid.items() if k == cl and x["code"] == c["code"])
            todo += [c] * max(0, periods_for(c["ch"], hours) - have)
        day_ptr = 0
        for c in todo:
            placed = False
            for pass_ in (0, 1):                      # pass 0: not twice the same day; pass 1: allow it
                for k in range(nd):
                    d = (day_ptr + k) % nd
                    if pass_ == 0 and any(grid.get((d, p, cl), {}).get("code") == c["code"] for p in range(np_)):
                        continue
                    for p in range(np_):
                        if (d, p, cl) in grid:
                            continue
                        if set(c.get("lecturers", [])) & busy_l.get((d, p), set()):
                            continue
                        if c.get("venue") and c["venue"] in busy_v.get((d, p), set()):     # (dept courses have no venue yet)
                            continue
                        grid[(d, p, cl)] = c
                        for l in c.get("lecturers", []):
                            busy_l.setdefault((d, p), set()).add(l)
                        if c.get("venue"):
                            busy_v.setdefault((d, p), set()).add(c["venue"])
                        placed = True
                        day_ptr = (d + 1) % nd
                        break
                    if placed:
                        break
                if placed:
                    break
            if not placed:
                unplaced.append(c)
    return grid, unplaced


def clashes(grid):
    """[(day, period, kind, what, [classes])] for the same lecturer / venue in two classes at once."""
    out = []
    for d, p in sorted({(k[0], k[1]) for k in grid}):
        if True:
            cells = [(cl, c) for (dd, pp, cl), c in grid.items() if dd == d and pp == p]
            seen_l, seen_v = {}, {}
            for cl, c in cells:
                for l in c.get("lecturers", []):
                    seen_l.setdefault(l, []).append((cl, c["code"]))
                if c.get("venue"):
                    seen_v.setdefault(c["venue"], []).append((cl, c["code"]))
            # the SAME course for several classes together (a combined lecture) is not a clash
            out += [(d, p, "Lecturer", l, [x[0] for x in v]) for l, v in seen_l.items()
                    if len(v) > 1 and len({x[1] for x in v}) > 1]
            out += [(d, p, "Venue", n, [x[0] for x in v]) for n, v in seen_v.items()
                    if len(v) > 1 and len({x[1] for x in v}) > 1]
    return out


# ================================================================ PDF ========
def build_pdf(meta, classes, grid, courses, inst, dept, logo, school="SCHOOL OF ENGINEERING"):
    """classes: ordered class names; grid {(d,p,cls): course}; courses: [{cls, code, title, ch, lecturers, practical}]."""
    DAYS, PERIODS, SHORT_P = layout(meta)
    NP = len(PERIODS)
    HRS = period_hours(PERIODS[0]) if PERIODS else 2
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import (BaseDocTemplate, Frame, Image, PageBreak, PageTemplate, Paragraph, Spacer, Table,
                                    TableStyle)
    G, GL, GOLD, INK = (colors.HexColor(x) for x in ("#1B6B3A", "#E8F3EC", "#C8971A", "#1D2A22"))
    PAL = ["#E7F0FB", "#FDF0E6", "#EDE7FB", "#E6F6F3", "#FBEAF0", "#F3F7E3", "#FFF6DB", "#EAF2F8", "#F7ECE6", "#EEF7EE"]
    esc = lambda s: str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    PG = landscape(A4)

    def st(n, **k):
        return ParagraphStyle(n, fontName=k.pop("f", "Times-Roman"), fontSize=k.pop("s", 10), leading=k.pop("l", 12),
                              textColor=k.pop("c", INK), **k)
    W = PG[0] - 2.6 * cm
    title = f"LECTURE TIME TABLE — {meta['semester'].upper()} SEMESTER, {meta['session']} SESSION"
    color_of = {}
    for i, code in enumerate(sorted({c["code"] for c in courses})):
        color_of[code] = colors.HexColor(PAL[i % len(PAL)])

    def footer(c, d):
        c.saveState()
        c.setFont("Times-Italic", 8.5)
        c.setFillColor(colors.HexColor("#666666"))
        c.drawString(1.3 * cm, .8 * cm, f"{dept} — Time Table, {meta['semester']} Semester {meta['session']}"
                                         "  ·  Full Time and Part Time take lectures together")
        c.drawRightString(PG[0] - 1.3 * cm, .8 * cm, f"Page {d.page}")
        if meta.get("status") != "PUBLISHED":
            c.setFont("Helvetica-Bold", 70)
            c.setFillColor(colors.Color(.75, .1, .1, alpha=.07))
            c.translate(PG[0] / 2, PG[1] / 2)
            c.rotate(25)
            c.drawCentredString(0, 0, "DRAFT")
        c.restoreState()
    buf = io.BytesIO()
    doc = BaseDocTemplate(buf, pagesize=PG, leftMargin=1.3 * cm, rightMargin=1.3 * cm, topMargin=1.0 * cm,
                          bottomMargin=1.3 * cm, title=title)
    doc.addPageTemplates([PageTemplate(frames=[Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height)],
                                       onPage=footer)])

    def heading(sub=None):
        lg = ""
        if logo:
            try:
                lg = Image(logo, width=1.6 * cm, height=1.6 * cm, kind="proportional")
            except Exception:                            # noqa: BLE001
                lg = ""
        h = Table([[lg, [Paragraph(esc(inst.upper()), st("t", f="Times-Bold", s=15, l=18)),
                         Paragraph(f"{school} · {esc(dept.upper())}", st("h", f="Times-Bold", s=11, l=14))],
                    Paragraph(f"<b>{esc(sub or 'ALL CLASSES')}</b>", st("sub", f="Times-Bold", s=12, l=14, alignment=2,
                                                                       c=G))]],
                  colWidths=[2.3 * cm, W - 2.3 * cm - 7 * cm, 7 * cm])
        h.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        band = Table([[Paragraph(f"<font color='white'><b>{title}</b></font>",
                                 st("w", f="Times-Bold", s=12.5, l=15, alignment=1))]], colWidths=[W])
        band.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), G), ("TOPPADDING", (0, 0), (-1, -1), 5),
                                  ("BOTTOMPADDING", (0, 0), (-1, -1), 6), ("LINEBELOW", (0, 0), (-1, -1), 2.5, GOLD)]))
        return [h, Spacer(1, 2), band, Spacer(1, 5)]

    def cell(c, small=False):
        if not c:
            return Paragraph("<font color='#9aa5a0'>—</font>", st("e", alignment=1))
        lec = ", ".join(short_name(x) for x in c.get("lecturers", []))
        ven = c.get("venue") or ""
        if c.get("kind") == "general":
            lec = "General course"
        if small:                                       # master grid: one compact line under the code
            return Paragraph(f"<b><font size=9.5>{esc(c['code'])}</font></b>"
                             f"<br/><font size=6.8>{esc(ven) or '……'} · {esc(lec)}</font>", st("cm", s=7, l=8.6, alignment=1))
        s = 9.5
        return Paragraph(f"<b><font size={s + 2}>{esc(c['code'])}</font></b>"
                         + (f"<br/><font size={s - 1.5} color='#555555'>{esc(c['title'][:38])}</font>" if not small else "")
                         + (f"<br/><font size={s - 1}><b>{esc(ven)}</b></font>" if ven else
                            f"<br/><font size={s - 1.5} color='#999999'>venue: ……………</font>")
                         + (f"<br/><font size={s - 1.5}>{esc(lec)}</font>" if lec else ""),
                         st("cc", s=s, l=s + 2.2, alignment=1))
    story = []
    # ---- page 1: master grid (every class) -----------------------------------
    story += heading("MASTER — ALL CLASSES")
    hdr = [Paragraph("<b>Day</b>", st("h1", alignment=1)), Paragraph("<b>Period</b>", st("h2", alignment=1))] + \
          [Paragraph(f"<b>{esc(cl.upper())}</b>", st("h3", alignment=1)) for cl in classes]
    rows = [hdr]
    sty = [("GRID", (0, 0), (-1, -1), .5, colors.HexColor("#9DB3A6")), ("BACKGROUND", (0, 0), (-1, 0), GL),
           ("LINEBELOW", (0, 0), (-1, 0), 1.2, G), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
           ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5)]
    for d, day in enumerate(DAYS):
        for p in range(NP):
            r = [Paragraph(f"<b>{day.upper()}</b>", st("dy", f="Times-Bold", s=9, alignment=1)) if p == 0 else "",
                 Paragraph(SHORT_P[p], st("pp", s=9, alignment=1))]
            for cl in classes:
                c = grid.get((d, p, cl))
                r.append(cell(c, small=True))
                if c:
                    sty.append(("BACKGROUND", (len(r) - 1, len(rows)), (len(r) - 1, len(rows)), color_of.get(c["code"], GL)))
            rows.append(r)
        sty.append(("SPAN", (0, len(rows) - NP), (0, len(rows) - 1)))
        sty.append(("LINEBELOW", (0, len(rows) - 1), (-1, len(rows) - 1), 1.1, G))
    cw = (W - 4.2 * cm) / max(1, len(classes))
    t = Table(rows, colWidths=[2.7 * cm, 1.5 * cm] + [cw] * len(classes), repeatRows=1,
              rowHeights=[0.62 * cm] + [min(0.86, 15.2 / max(1, len(rows) - 1)) * cm] * (len(rows) - 1))
    t.setStyle(TableStyle(sty))
    story.append(t)
    hod = meta.get("hod_name") or "……………………"
    story += [Spacer(1, 4), Table([[Paragraph(f"Each period is {HRS:g} hours. Venue “……” = still to be fixed. Full names of "
                                              "lecturers are on each class page.", st("n9", s=8, c=colors.HexColor("#555555"))),
                                    Paragraph(f"……………………………… <b>{esc(hod)}</b>, Head of Department",
                                              st("sg0", s=9, alignment=2))]], colWidths=[W * .55, W * .45])]
    # ---- one page per class --------------------------------------------------
    for cl in classes:
        story.append(PageBreak())
        story += heading(cl.upper())
        rows = [[Paragraph("<b>DAY</b>", st("x", alignment=1))] +
                [Paragraph(f"<b>{PERIODS[p]}</b>", st("x2", alignment=1)) for p in range(NP)]]
        sty = [("GRID", (0, 0), (-1, -1), .6, colors.HexColor("#9DB3A6")), ("BACKGROUND", (0, 0), (-1, 0), GL),
               ("LINEBELOW", (0, 0), (-1, 0), 1.2, G), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
               ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]
        for d, day in enumerate(DAYS):
            r = [Paragraph(f"<b>{day.upper()}</b>", st("dd", f="Times-Bold", s=11, alignment=1))]
            for p in range(NP):
                c = grid.get((d, p, cl))
                r.append(cell(c))
                if c:
                    sty.append(("BACKGROUND", (p + 1, len(rows)), (p + 1, len(rows)), color_of.get(c["code"], GL)))
            rows.append(r)
        t = Table(rows, colWidths=[3.0 * cm] + [(W - 3.0 * cm) / max(1, NP)] * NP,
                  rowHeights=[0.7 * cm] + [min(1.6, 8.6 / max(1, len(DAYS))) * cm] * len(DAYS))
        t.setStyle(TableStyle(sty))
        story += [t, Spacer(1, 8)]
        key = [[Paragraph(f"<b>{h}</b>", st("k", s=8.5)) for h in ("Code", "Course Title", "CH", "Periods / week",
                                                                    "Lecturer(s)")]]
        for c in sorted([c for c in courses if c["cls"] == cl], key=lambda c: c["code"]):
            n = sum(1 for (dd, pp, k), x in grid.items() if k == cl and x["code"] == c["code"])
            key.append([Paragraph(f"<b>{esc(c['code'])}</b>", st("k1", s=8.5)), Paragraph(esc(c["title"]), st("k2", s=8.5)),
                        str(c["ch"] or "—"), f"{n} × {HRS:g} h", Paragraph(esc(", ".join(c.get("lecturers", []))), st("k3", s=8.5))])
        kt = Table(key, colWidths=[2.2 * cm, 8.5 * cm, 1.2 * cm, 2.6 * cm, W - 14.5 * cm])
        kt.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), .4, colors.HexColor("#B9C7BF")),
                                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F6F8F7")),
                                ("ALIGN", (2, 1), (3, -1), "CENTER"), ("TOPPADDING", (0, 0), (-1, -1), 1.5),
                                ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5)]))
        story.append(kt)
    doc.build(story)
    buf.seek(0)
    return buf


# ============================================================ Word / Excel ===
def _cell_text(c, full=False):
    if not c:
        return ""
    lec = "General course" if c.get("kind") == "general" else ", ".join(
        (x if full else short_name(x)) for x in c.get("lecturers", []))
    parts = [c["code"]]
    if full and c.get("title"):
        parts.append(c["title"])
    parts.append(c.get("venue") or "venue: ……")
    if lec:
        parts.append(lec)
    return "\n".join(parts)


def build_docx(meta, classes, grid, courses, inst, dept, logo, school="SCHOOL OF ENGINEERING"):
    DAYS, PERIODS, SHORT_P = layout(meta)
    NP = len(PERIODS)
    HRS = period_hours(PERIODS[0]) if PERIODS else 2
    import docx
    from docx.enum.section import WD_ORIENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor
    d = docx.Document()
    s = d.sections[0]
    s.orientation = WD_ORIENT.LANDSCAPE
    s.page_width, s.page_height = Cm(29.7), Cm(21)
    s.left_margin = s.right_margin = Cm(1.3)
    s.top_margin = s.bottom_margin = Cm(1.0)
    d.styles["Normal"].font.name = "Times New Roman"
    d.styles["Normal"].font.size = Pt(9)

    def shade(cell, fill):
        pr = cell._tc.get_or_add_tcPr()
        sh = OxmlElement("w:shd")
        sh.set(qn("w:val"), "clear")
        sh.set(qn("w:color"), "auto")
        sh.set(qn("w:fill"), fill)
        pr.append(sh)

    def write(cell, text, bold=False, size=9, color=None, center=True):
        cell.text = ""
        lines = str(text).split("\n")
        p = cell.paragraphs[0]
        for i, ln in enumerate(lines):
            r = p.add_run(ln)
            r.bold = bold or (i == 0 and not center is False and len(lines) > 1)
            r.font.size = Pt(size + (1.5 if i == 0 and len(lines) > 1 else 0))
            if color:
                r.font.color.rgb = RGBColor.from_string(color)
            if i < len(lines) - 1:
                r.add_break()
        if center:
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER

    def heading(sub):
        t = d.add_table(rows=1, cols=2)
        c0 = t.rows[0].cells[0]
        if logo:
            try:
                c0.paragraphs[0].add_run().add_picture(logo, width=Cm(1.6))
            except Exception:                                # noqa: BLE001
                pass
        c1 = t.rows[0].cells[1]
        write(c1, f"{inst.upper()}\n{school} · {dept.upper()}", True, 11, center=False)
        band = d.add_table(rows=1, cols=1)
        shade(band.rows[0].cells[0], "1B6B3A")
        write(band.rows[0].cells[0], f"LECTURE TIME TABLE — {meta['semester'].upper()} SEMESTER, {meta['session']}"
                                     f" SESSION  ·  {sub}", True, 11.5, "FFFFFF")
        d.add_paragraph()
    heading("MASTER — ALL CLASSES")
    t = d.add_table(rows=1, cols=2 + len(classes))
    t.style = "Table Grid"
    for j, h in enumerate(["Day", "Period"] + [c.upper() for c in classes]):
        write(t.rows[0].cells[j], h, True)
        shade(t.rows[0].cells[j], "E8F3EC")
    for di, day in enumerate(DAYS):
        for p in range(NP):
            cells = t.add_row().cells
            write(cells[0], day.upper() if p == 0 else "", True)
            write(cells[1], SHORT_P[p])
            for j, cl in enumerate(classes):
                write(cells[2 + j], _cell_text(grid.get((di, p, cl))), size=8)
    for cl in classes:
        d.add_page_break()
        heading(cl.upper())
        t = d.add_table(rows=1, cols=1 + NP)
        t.style = "Table Grid"
        for j, h in enumerate(["DAY"] + PERIODS):
            write(t.rows[0].cells[j], h, True)
            shade(t.rows[0].cells[j], "E8F3EC")
        for di, day in enumerate(DAYS):
            cells = t.add_row().cells
            write(cells[0], day.upper(), True, 10)
            for p in range(NP):
                write(cells[p + 1], _cell_text(grid.get((di, p, cl)), True), size=9)
        d.add_paragraph()
        k = d.add_table(rows=1, cols=4)
        k.style = "Table Grid"
        for j, h in enumerate(["Code", "Course Title", "Periods / week", "Lecturer(s)"]):
            write(k.rows[0].cells[j], h, True, 8.5, center=False)
        for c in sorted([c for c in courses if c["cls"] == cl], key=lambda c: c["code"]):
            n = sum(1 for (dd, pp, kk), x in grid.items() if kk == cl and x["code"] == c["code"])
            cells = k.add_row().cells
            for j, v in enumerate([c["code"], c["title"], f"{n} × {HRS:g} h", ", ".join(c.get("lecturers", []))]):
                write(cells[j], v, j == 0, 8.5, center=False)
    d.add_paragraph()
    p = d.add_paragraph(f"…………………………………   {meta.get('hod_name') or ''}, Head of Department")
    p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    buf = io.BytesIO()
    d.save(buf)
    buf.seek(0)
    return buf


def build_xlsx(meta, classes, grid, courses, inst, dept):
    DAYS, PERIODS, SHORT_P = layout(meta)
    NP = len(PERIODS)
    HRS = period_hours(PERIODS[0]) if PERIODS else 2
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    wb = Workbook()
    thin = Side(style="thin", color="9DB3A6")
    box = Border(top=thin, bottom=thin, left=thin, right=thin)
    green = PatternFill("solid", fgColor="1B6B3A")
    light = PatternFill("solid", fgColor="E8F3EC")
    wrap = Alignment(wrap_text=True, horizontal="center", vertical="center")
    title = f"LECTURE TIME TABLE — {meta['semester'].upper()} SEMESTER, {meta['session']} SESSION"

    def head(ws, ncol, sub):
        ws.cell(row=1, column=1, value=inst.upper()).font = Font(name="Times New Roman", bold=True, size=13)
        ws.cell(row=2, column=1, value=dept.upper()).font = Font(name="Times New Roman", bold=True, size=11)
        ws.merge_cells(start_row=3, start_column=1, end_row=3, end_column=ncol)
        c = ws.cell(row=3, column=1, value=f"{title}  ·  {sub}")
        c.font, c.fill, c.alignment = Font(name="Times New Roman", bold=True, color="FFFFFF", size=12), green, \
            Alignment(horizontal="center")
        return 5
    ws = wb.active
    ws.title = "Master"
    r = head(ws, 2 + len(classes), "ALL CLASSES")
    for j, h in enumerate(["Day", "Period"] + [c.upper() for c in classes], 1):
        x = ws.cell(row=r, column=j, value=h)
        x.font, x.fill, x.border, x.alignment = Font(name="Times New Roman", bold=True), light, box, wrap
    for di, day in enumerate(DAYS):
        for p in range(NP):
            r += 1
            vals = [day if p == 0 else "", SHORT_P[p]] + [_cell_text(grid.get((di, p, cl))) for cl in classes]
            for j, v in enumerate(vals, 1):
                x = ws.cell(row=r, column=j, value=v)
                x.font, x.border, x.alignment = Font(name="Times New Roman", size=9, bold=j == 1), box, wrap
            ws.row_dimensions[r].height = 45
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 12, 9
    for j in range(len(classes)):
        ws.column_dimensions[chr(67 + j)].width = 30
    for cl in classes:
        title = re.sub(r"[\\/*?:\[\]]", "-", cl)[:30] or "Class"          # Excel does not allow / \ * ? : [ ]
        while title in wb.sheetnames:
            title = title[:27] + f"_{len(wb.sheetnames)}"
        w2 = wb.create_sheet(title)
        r = head(w2, 1 + NP, cl.upper())
        for j, h in enumerate(["DAY"] + PERIODS, 1):
            x = w2.cell(row=r, column=j, value=h)
            x.font, x.fill, x.border, x.alignment = Font(name="Times New Roman", bold=True), light, box, wrap
        for di, day in enumerate(DAYS):
            r += 1
            for j, v in enumerate([day.upper()] + [_cell_text(grid.get((di, p, cl)), True) for p in range(NP)], 1):
                x = w2.cell(row=r, column=j, value=v)
                x.font, x.border, x.alignment = Font(name="Times New Roman", size=10, bold=j == 1), box, wrap
            w2.row_dimensions[r].height = 70
        w2.column_dimensions["A"].width = 14
        for j in range(NP):
            w2.column_dimensions[chr(66 + j)].width = 38 if NP <= 3 else 28
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf
