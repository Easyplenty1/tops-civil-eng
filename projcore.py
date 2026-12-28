"""Project Supervision core (v3.2): read the department's supervision document and print the new design.

Every supervision entry is a GROUP of one or more students (one student = an individual project),
so ND and HND can each be group or individual. Students always appear with their full names
(from the Student Register / saved results).
"""
import io
import re

MATRIC = r"\d{2}\s*[A-Z]{2,5}\s*\d{2,4}"
M_RE = re.compile(MATRIC, re.I)
RANGE_RE = re.compile(rf"({MATRIC})\s*(?:TO|-|–|—)\s*({MATRIC})", re.I)
TITLE_RE = re.compile(r"^(Engr|Mr|Mrs|Dr|Prof|Miss|Ms|Arc)\b", re.I)


def norm_m(s):
    return re.sub(r"\s+", "", s or "").upper()


def expand(text):
    """'24NCE001 TO 24NCE006' -> the 6 matrics; '24HCE001, 24HCE009. 24HCE021' -> 3 matrics."""
    out = []
    text = text or ""
    for a, b in RANGE_RE.findall(text):
        a, b = norm_m(a), norm_m(b)
        pa, pb = re.match(r"(\d{2}[A-Z]+)(\d+)$", a), re.match(r"(\d{2}[A-Z]+)(\d+)$", b)
        if pa and pb and pa.group(1) == pb.group(1) and int(pa.group(2)) <= int(pb.group(2)) <= int(pa.group(2)) + 400:
            w = len(pa.group(2))
            out += [f"{pa.group(1)}{i:0{w}d}" for i in range(int(pa.group(2)), int(pb.group(2)) + 1)]
    rest = RANGE_RE.sub(" ", text)
    out += [norm_m(m) for m in M_RE.findall(rest)]
    seen, uniq = set(), []
    for m in out:
        if m not in seen:
            seen.add(m)
            uniq.append(m)
    return uniq


TITLES = {"engr", "tech", "mr", "mrs", "dr", "prof", "miss", "ms", "arc", "pharm", "barr"}


def name_tokens(name):
    """'Engr. Tech. Hassan I. A' -> ({'i', 'a'}, {'hassan'}): (initials, full words), titles removed."""
    words = [w for w in re.split(r"[^a-z]+", (name or "").lower()) if w and w not in TITLES]
    return {w for w in words if len(w) == 1}, {w for w in words if len(w) > 1}


def same_person(a, b):
    """Two spellings of one person: same surname/words and initials that agree."""
    ia, wa = name_tokens(a)
    ib, wb = name_tokens(b)
    if not wa or not wb or not (wa & wb):
        return False
    common = wa & wb
    ra, rb = wa - common, wb - common            # remaining full words must agree with the other's initials
    fa = ia | {w[0] for w in ra}
    fb = ib | {w[0] for w in rb}
    if ra and rb:
        return False
    return fa <= fb or fb <= fa


def clean_name(n):
    n = re.sub(r"^(Engr|Mrs|Miss|Mr|Ms|Dr|Prof)\b\s*[,.]?\s*", lambda m: m.group(1) + ". ", n.strip())
    n = re.sub(r"\.(?=[A-Za-z])", ". ", n)
    return " ".join(n.split())


def unify(groups):
    """Give every spelling of the same supervisor one name (the first, cleaned)."""
    canon = []
    for g in groups:
        out = []
        for s in g["supervisors"]:
            hit = next((c for c in canon if same_person(c, s)), None)
            if not hit:
                hit = clean_name(s)
                canon.append(hit)
            out.append(hit)
        g["supervisors"] = out
    return groups


def programme_of(matrics, heading=""):
    h = (heading or "").upper()
    if re.search(r"\bHND\b", h):
        return "HND"
    if re.search(r"\bND\b", h):
        return "ND"
    hnd = sum(1 for m in matrics if re.match(r"\d{2}H", m))
    return "HND" if hnd > len(matrics) / 2 else "ND"


def mode_of(m):
    return "Part Time" if re.match(r"\d{2}(P|HP)", m) else "Full Time"


def parse_docx(data):
    """-> {session, groups: [{programme, mode, supervisors:[...], matrics:[...], remark}]}"""
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    d = docx.Document(io.BytesIO(data))
    info = {"session": "", "groups": []}
    heading = ""
    for el in d.element.body.iterchildren():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "p":
            t = " ".join(Paragraph(el, d).text.split())
            if t:
                heading = t if re.search(r"SUPERVIS|PROJECT|\bND\b|\bHND\b", t, re.I) else heading
                m = re.search(r"((?:19|20)\d{2})\s*/\s*((?:19|20)\d{2})", t)
                if m and not info["session"]:
                    info["session"] = f"{m.group(1)}/{m.group(2)}"
            continue
        if tag != "tbl":
            continue
        mode_hint = ""
        for r in Table(el, d).rows:
            cells, prev = [], None
            for c in r.cells:
                if prev is not None and c._tc is prev:
                    continue
                prev = c._tc
                cells.append(" ".join(c.text.split()))
            line = " ".join(cells).upper()
            if re.fullmatch(r"\s*(FULL|PART)[\s-]*TIME\s*", line):
                mode_hint = "Part Time" if "PART" in line else "Full Time"
                continue
            mats_cell = max(cells, key=lambda x: len(M_RE.findall(x)), default="")
            mats = expand(mats_cell)
            if not mats:
                continue
            sup_cell = next((x for x in cells if TITLE_RE.match(x)), "")
            sups = [clean_name(s.strip(" ,.")) for s in re.split(r"\s*&\s*|\s+and\s+|\s*/\s*", sup_cell) if s.strip(" ,.")]
            rest = [x for x in cells if x not in (mats_cell, sup_cell) and not re.fullmatch(r"\d+\.?", x)]
            prog = programme_of(mats, heading)
            individual = bool(re.search(r"INDIVIDUAL", heading.upper()))
            for chunk in ([[m] for m in mats] if individual else [mats]):   # individual: one project per student
                info["groups"].append({"programme": prog, "mode": mode_hint or mode_of(chunk[0]),
                                       "supervisors": sups, "matrics": chunk, "remark": " ".join(rest).strip(),
                                       "individual": individual})
    unify(info["groups"])
    return info


# ================================================================= PDF =======
def build_pdf(meta, groups, names, inst, dept, logo, school="SCHOOL OF ENGINEERING"):
    """groups: [{programme, mode, supervisors, matrics, remark, individual, no}] (no = group number)."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import (BaseDocTemplate, Frame, Image, KeepTogether, PageBreak, PageTemplate, Paragraph,
                                    Spacer, Table, TableStyle)
    G, GL, GOLD, INK = (colors.HexColor(x) for x in ("#1B6B3A", "#E8F3EC", "#C8971A", "#1D2A22"))
    VI = colors.HexColor("#6D28D9")
    esc = lambda s: str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def st(n, **k):
        return ParagraphStyle(n, fontName=k.pop("f", "Times-Roman"), fontSize=k.pop("s", 10), leading=k.pop("l", 12),
                              textColor=k.pop("c", INK), **k)
    W = A4[0] - 3.4 * cm
    CELL = st("c", s=9.3, l=11)
    title = f"FINAL YEAR PROJECT SUPERVISION — {meta['session']} SESSION"

    def footer(c, d):
        c.saveState()
        c.setFont("Times-Italic", 8.5)
        c.setFillColor(colors.HexColor("#666666"))
        c.drawString(1.7 * cm, 1.1 * cm, f"{dept} — Project Supervision {meta['session']}")
        c.drawRightString(A4[0] - 1.7 * cm, 1.1 * cm, f"Page {d.page}")
        c.setStrokeColor(G)
        c.setLineWidth(.6)
        c.line(1.7 * cm, 1.45 * cm, A4[0] - 1.7 * cm, 1.45 * cm)
        if meta.get("status") != "PUBLISHED":
            c.setFont("Helvetica-Bold", 60)
            c.setFillColor(colors.Color(.75, .1, .1, alpha=.07))
            c.translate(A4[0] / 2, A4[1] / 2)
            c.rotate(40)
            c.drawCentredString(0, 0, "DRAFT")
        c.restoreState()
    buf = io.BytesIO()
    doc = BaseDocTemplate(buf, pagesize=A4, leftMargin=1.7 * cm, rightMargin=1.7 * cm, topMargin=1.3 * cm,
                          bottomMargin=1.9 * cm, title=title)
    doc.addPageTemplates([PageTemplate(frames=[Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height)],
                                       onPage=footer)])
    s = []
    lg = ""
    if logo:
        try:
            lg = Image(logo, width=2.4 * cm, height=2.4 * cm, kind="proportional")
        except Exception:                                 # noqa: BLE001
            lg = ""
    head = Table([[lg, [Paragraph(esc(inst.upper()), st("t", f="Times-Bold", s=16, l=19)),
                        Paragraph(school, st("h", f="Times-Bold", s=12, l=15)),
                        Paragraph(esc(dept.upper()), st("h2", f="Times-Bold", s=12, l=15))]]],
                 colWidths=[3.0 * cm, W - 3.0 * cm])
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    band = Table([[Paragraph(f"<font color='white'><b>{title}</b></font>",
                             st("w", f="Times-Bold", s=13, l=16, alignment=1))]], colWidths=[W])
    band.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), G), ("TOPPADDING", (0, 0), (-1, -1), 6),
                              ("BOTTOMPADDING", (0, 0), (-1, -1), 7), ("LINEBELOW", (0, 0), (-1, -1), 2.5, GOLD)]))
    s += [head, Spacer(1, 4), band, Spacer(1, 8)]
    if meta.get("notice"):
        note = Table([[Paragraph(esc(meta["notice"]), st("b"))]], colWidths=[W])
        note.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FFF8E6")),
                                  ("LINEBEFORE", (0, 0), (0, -1), 4, GOLD), ("LEFTPADDING", (0, 0), (-1, -1), 9),
                                  ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
        s += [note, Spacer(1, 8)]
    # ---- summary by supervisor
    sup_order, summ = [], {}
    for g in groups:
        for sp in g["supervisors"] or ["(no supervisor yet)"]:
            if sp not in summ:
                sup_order.append(sp)
                summ[sp] = {"HND": [0, 0], "ND": [0, 0]}
            summ[sp][g["programme"]][0] += 1
            summ[sp][g["programme"]][1] += len(g["matrics"])
    rows = [[Paragraph(f"<b>{h}</b>", st("sh", s=8.8, l=10.5, alignment=0 if i == 1 else 1)) for i, h in
             enumerate(["S/N", "Supervisor", "HND projects", "HND students", "ND groups", "ND students", "Total students"])]]
    for i, sp in enumerate(sup_order, 1):
        v = summ[sp]
        rows.append([str(i), Paragraph(esc(sp), CELL), str(v["HND"][0] or "—"), str(v["HND"][1] or "—"),
                     str(v["ND"][0] or "—"), str(v["ND"][1] or "—"), Paragraph(f"<b>{v['HND'][1] + v['ND'][1]}</b>", st("tb", alignment=1))])
    tot = [sum(summ[x][k][j] for x in sup_order) for k in ("HND", "ND") for j in (0, 1)]
    rows.append(["", Paragraph("<b>TOTAL</b>", CELL), *[Paragraph(f"<b>{x}</b>", st("tt", alignment=1)) for x in tot],
                 Paragraph(f"<b>{tot[1] + tot[3]}</b>", st("tt2", alignment=1))])
    t = Table(rows, colWidths=[0.9 * cm, 6.5 * cm, 2.0 * cm, 2.0 * cm, 1.9 * cm, 1.9 * cm, 2.4 * cm], repeatRows=1)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), .4, colors.HexColor("#B9C7BF")), ("BACKGROUND", (0, 0), (-1, 0), GL),
                           ("LINEABOVE", (0, 0), (-1, 0), 1.2, G), ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#F6F8F7")),
                           ("ALIGN", (0, 0), (0, -1), "CENTER"), ("ALIGN", (2, 0), (-1, -1), "CENTER"),
                           ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
    s += [Paragraph("SUMMARY — STUDENTS PER SUPERVISOR", st("ps", f="Times-Bold", s=12, l=15, c=G)), Spacer(1, 4), t]
    # ---- one part per programme
    part = 0
    for prog, label in (("HND", "HND II"), ("ND", "ND II")):
        pg = [g for g in groups if g["programme"] == prog]
        if not pg:
            continue
        part += 1
        ind = all(len(g["matrics"]) == 1 or g.get("individual") for g in pg)
        s += [PageBreak(), Paragraph(f"PART {'AB'[part - 1]} — {label} FINAL YEAR PROJECT "
                                     f"({'INDIVIDUAL PROJECTS' if ind else 'BY GROUP'})",
                                     st("pp", f="Times-Bold", s=12.5, l=15, c=G)), Spacer(1, 5)]
        if ind:            # one block per supervisor: every student has his / her own project
            by_sup = {}
            for g in pg:
                by_sup.setdefault(" & ".join(g["supervisors"]) or "(no supervisor yet)", []).extend(
                    [(m, g["mode"], g.get("remark", "")) for m in g["matrics"]])
            for i, (sp, studs) in enumerate(by_sup.items(), 1):
                rows = [[Paragraph(f"<b>{i}.&nbsp; SUPERVISOR: {esc(sp.upper())}</b>", st("n", f="Times-Bold", s=10.5, l=13)),
                         "", "", Paragraph(f"{len(studs)} student(s)", st("nr", s=9, alignment=2))],
                        [Paragraph(f"<b>{h}</b>", st("hh", s=8.5, l=10)) for h in ("S/N", "Matric No.", "Student's Full Name", "Remarks")]]
                for j, (m, md, rk) in enumerate(sorted(studs), 1):
                    nm = names.get(m)
                    rows.append([str(j), Paragraph(f"<b>{m}</b>", CELL),
                                 Paragraph(esc(nm) if nm else "<font color='#B42318'><i>name not in register</i></font>", CELL),
                                 Paragraph(("Part Time · " if md == "Part Time" else "") + esc(rk), st("rk", s=8.5))])
                tb = Table(rows, colWidths=[1.0 * cm, 2.9 * cm, 9.5 * cm, W - 13.4 * cm])
                tb.setStyle(TableStyle([("SPAN", (0, 0), (2, 0)), ("BACKGROUND", (0, 0), (-1, 0), GL),
                                        ("LINEABOVE", (0, 0), (-1, 0), 1.2, G), ("BACKGROUND", (0, 1), (-1, 1), colors.HexColor("#F6F8F7")),
                                        ("GRID", (0, 1), (-1, -1), .4, colors.HexColor("#B9C7BF")), ("ALIGN", (0, 1), (0, -1), "CENTER"),
                                        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 1.6),
                                        ("BOTTOMPADDING", (0, 0), (-1, -1), 1.6)]))
                s.append(KeepTogether([tb, Spacer(1, 7)]))
        else:              # groups, Full Time first then Part Time
            for md in ("Full Time", "Part Time"):
                mg = [g for g in pg if g["mode"] == md]
                if not mg:
                    continue
                s += [Paragraph(f"<b>{md.upper()}</b>", st("md", f="Times-Bold", s=11, l=14, c=VI)), Spacer(1, 3)]
                for g in mg:
                    sp = " & ".join(g["supervisors"]) or "(no supervisor yet)"
                    rows = [[Paragraph(f"<b>GROUP {g['no']}</b>", st("g", f="Times-Bold", s=9.5, l=12, c=colors.white, alignment=1)),
                             Paragraph(f"<b>Supervisor: {esc(sp)}</b>", st("gs", f="Times-Bold", s=10, l=12)), "",
                             Paragraph(f"{len(g['matrics'])} student(s)", st("gn", s=9, alignment=2))]]
                    for j, m in enumerate(g["matrics"], 1):
                        nm = names.get(m)
                        rows.append([str(j), Paragraph(f"<b>{m}</b>", CELL),
                                     Paragraph(esc(nm) if nm else "<font color='#B42318'><i>name not in register</i></font>", CELL),
                                     Paragraph(esc(g.get("remark", "")) if j == 1 else "", st("rk2", s=8.5))])
                    tb = Table(rows, colWidths=[2.2 * cm, 2.9 * cm, 9.0 * cm, W - 14.1 * cm])
                    tb.setStyle(TableStyle([("BACKGROUND", (0, 0), (0, 0), VI), ("BACKGROUND", (1, 0), (-1, 0), colors.HexColor("#F2ECFD")),
                                            ("SPAN", (1, 0), (2, 0)), ("LINEABOVE", (0, 0), (-1, 0), 1.2, VI),
                                            ("GRID", (0, 1), (-1, -1), .4, colors.HexColor("#C9BDEB")), ("ALIGN", (0, 0), (0, -1), "CENTER"),
                                            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 1.5),
                                            ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5)]))
                    s.append(KeepTogether([tb, Spacer(1, 6)]))
    hod = meta.get("hod_name") or "……………………"
    coord = meta.get("coordinator") or ""
    sig = [["", Paragraph(f"……………………………………<br/><b>{esc(hod)}</b><br/>Head of Department", st("sg", alignment=1))]]
    if coord:
        sig = [[Paragraph(f"……………………………………<br/><b>{esc(coord)}</b><br/>Project Coordinator", st("sc", alignment=1)),
                sig[0][1]]]
    s += [Spacer(1, 22), Table(sig, colWidths=[W / 2, W / 2])]
    doc.build(s)
    buf.seek(0)
    return buf


# ============================================================ Word / Excel ===
def _sections(groups):
    """[(title, [(header, [(matric, mode)], remark)])] — HND by supervisor (individual), ND by group."""
    out = []
    for prog, label in (("HND", "HND II"), ("ND", "ND II")):
        pg = [g for g in groups if g["programme"] == prog]
        if not pg:
            continue
        ind = all(len(g["matrics"]) == 1 or g.get("individual") for g in pg)
        blocks = []
        if ind:
            by = {}
            for g in pg:
                by.setdefault(" & ".join(g["supervisors"]) or "(no supervisor yet)", []).extend(
                    (m, g["mode"]) for m in g["matrics"])
            for i, (sp, st) in enumerate(by.items(), 1):
                blocks.append((f"{i}. SUPERVISOR: {sp.upper()} — {len(st)} student(s)", sorted(st), ""))
        else:
            for md in ("Full Time", "Part Time"):
                for g in [g for g in pg if g["mode"] == md]:
                    blocks.append((f"GROUP {g['no']} ({md}) — Supervisor: {' & '.join(g['supervisors']) or '—'}"
                                   f" — {len(g['matrics'])} student(s)", [(m, md) for m in g["matrics"]], g.get("remark", "")))
        out.append((f"{label} FINAL YEAR PROJECT ({'INDIVIDUAL PROJECTS' if ind else 'BY GROUP'})", blocks))
    return out


def build_docx(meta, groups, names, inst, dept, logo, school="SCHOOL OF ENGINEERING"):
    import docx
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor
    d = docx.Document()
    s = d.sections[0]
    s.page_width, s.page_height = Cm(21), Cm(29.7)
    s.left_margin = s.right_margin = Cm(1.7)
    d.styles["Normal"].font.name = "Times New Roman"
    d.styles["Normal"].font.size = Pt(10)

    def shade(cell, fill):
        pr = cell._tc.get_or_add_tcPr()
        sh = OxmlElement("w:shd")
        sh.set(qn("w:val"), "clear")
        sh.set(qn("w:color"), "auto")
        sh.set(qn("w:fill"), fill)
        pr.append(sh)

    def run(p, t, bold=False, size=10, color=None):
        r = p.add_run(t)
        r.bold, r.font.size = bold, Pt(size)
        if color:
            r.font.color.rgb = RGBColor.from_string(color)
        return r
    t = d.add_table(rows=1, cols=2)
    if logo:
        try:
            t.rows[0].cells[0].paragraphs[0].add_run().add_picture(logo, width=Cm(2.2))
        except Exception:                                   # noqa: BLE001
            pass
    p = t.rows[0].cells[1].paragraphs[0]
    run(p, inst.upper() + "\n", True, 15)
    run(p, school + "\n", True, 11.5)
    run(p, dept.upper(), True, 11.5)
    b = d.add_table(rows=1, cols=1)
    shade(b.rows[0].cells[0], "1B6B3A")
    pp = b.rows[0].cells[0].paragraphs[0]
    pp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run(pp, f"FINAL YEAR PROJECT SUPERVISION — {meta['session']} SESSION", True, 12.5, "FFFFFF")
    if meta.get("notice"):
        d.add_paragraph().add_run(meta["notice"]).italic = True
    for title, blocks in _sections(groups):
        h = d.add_paragraph()
        run(h, title, True, 12, "1B6B3A")
        for head, studs, remark in blocks:
            tb = d.add_table(rows=2, cols=4)
            tb.style = "Table Grid"
            m = tb.rows[0].cells[0].merge(tb.rows[0].cells[3])
            shade(m, "E8F3EC")
            run(m.paragraphs[0], head, True, 10)
            for j, x in enumerate(("S/N", "Matric No.", "Student's Full Name", "Remarks")):
                run(tb.rows[1].cells[j].paragraphs[0], x, True, 8.5)
            for i, (mt, md) in enumerate(studs, 1):
                c = tb.add_row().cells
                for j, v in enumerate([str(i), mt, names.get(mt) or "(name not in register)",
                                       (remark if i == 1 else "") or ("Part Time" if md == "Part Time" else "")]):
                    run(c[j].paragraphs[0], v, j == 1, 9.5)
            for row in tb.rows:
                for j, w in enumerate((Cm(1.1), Cm(2.8), Cm(9.5), Cm(4.0))):
                    row.cells[j].width = w
            d.add_paragraph()
    p = d.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    if meta.get("coordinator"):
        run(p, f"……………………………   {meta['coordinator']}, Project Coordinator\n")
    run(p, f"……………………………   {meta.get('hod_name') or ''}, Head of Department")
    buf = io.BytesIO()
    d.save(buf)
    buf.seek(0)
    return buf


def build_xlsx(meta, groups, names, inst, dept):
    from openpyxl import Workbook
    from openpyxl.styles import Border, Font, PatternFill, Side
    wb = Workbook()
    ws = wb.active
    ws.title = "Supervision"
    thin = Side(style="thin", color="B9C7BF")
    box = Border(top=thin, bottom=thin, left=thin, right=thin)
    ws.append([inst.upper()])
    ws.append([dept.upper()])
    ws.append([f"FINAL YEAR PROJECT SUPERVISION — {meta['session']} SESSION"])
    for r in (1, 2, 3):
        ws.cell(row=r, column=1).font = Font(name="Times New Roman", bold=True, size=12 if r < 3 else 11)
    ws.append([])
    ws.append(["Programme", "Group", "Mode", "Supervisor(s)", "Matric No.", "Student's Full Name", "Remarks"])
    for c in ws[5]:
        c.font, c.fill, c.border = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1B6B3A"), box
    for g in groups:
        for m in g["matrics"]:
            ws.append([g["programme"], g.get("no") if len(g["matrics"]) > 1 else "individual", g["mode"],
                       " & ".join(g["supervisors"]), m, names.get(m, ""), g.get("remark", "")])
            for c in ws[ws.max_row]:
                c.border = box
    for col, w in zip("ABCDEFG", [10, 10, 11, 34, 13, 38, 18]):
        ws.column_dimensions[col].width = w
    ws2 = wb.create_sheet("Summary")
    ws2.append(["Supervisor", "HND projects", "HND students", "ND groups", "ND students", "Total"])
    summ = {}
    for g in groups:
        for sp in g["supervisors"] or ["(none)"]:
            v = summ.setdefault(sp, [0, 0, 0, 0])
            k = 0 if g["programme"] == "HND" else 2
            v[k] += 1
            v[k + 1] += len(g["matrics"])
    for sp, v in summ.items():
        ws2.append([sp, *v, v[1] + v[3]])
    ws2.column_dimensions["A"].width = 34
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


# ============================================================ topics PDF ====
def build_topics_pdf(meta, groups, topics, names, inst, dept, logo, school="SCHOOL OF ENGINEERING", title=None):
    """topics: {group_id: {topic, sent_by, sent_at}}. Lists every project with its topic (or 'awaiting')."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import (BaseDocTemplate, Frame, Image, PageTemplate, Paragraph, Spacer, Table,
                                    TableStyle)
    G, GL, GOLD, INK = (colors.HexColor(x) for x in ("#1B6B3A", "#E8F3EC", "#C8971A", "#1D2A22"))
    esc = lambda s: str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    PG = landscape(A4)

    def st(n, **k):
        return ParagraphStyle(n, fontName=k.pop("f", "Times-Roman"), fontSize=k.pop("s", 9.5), leading=k.pop("l", 11.5),
                              textColor=k.pop("c", INK), **k)
    W = PG[0] - 2.6 * cm
    title = title or f"FINAL YEAR PROJECT TOPICS — {meta['session']} SESSION"

    def footer(c, d):
        c.saveState()
        c.setFont("Times-Italic", 8.5)
        c.setFillColor(colors.HexColor("#666666"))
        c.drawString(1.3 * cm, .8 * cm, f"{dept} — Project Topics {meta['session']} · a topic cannot be repeated "
                                         "within three years")
        c.drawRightString(PG[0] - 1.3 * cm, .8 * cm, f"Page {d.page}")
        c.restoreState()
    buf = io.BytesIO()
    doc = BaseDocTemplate(buf, pagesize=PG, leftMargin=1.3 * cm, rightMargin=1.3 * cm, topMargin=1.0 * cm,
                          bottomMargin=1.3 * cm, title=title)
    doc.addPageTemplates([PageTemplate(frames=[Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height)],
                                       onPage=footer)])
    lg = ""
    if logo:
        try:
            lg = Image(logo, width=1.8 * cm, height=1.8 * cm, kind="proportional")
        except Exception:                                    # noqa: BLE001
            lg = ""
    got = sum(1 for g in groups if g["id"] in topics)
    head = Table([[lg, [Paragraph(esc(inst.upper()), st("t", f="Times-Bold", s=15, l=18)),
                        Paragraph(f"{school} · {esc(dept.upper())}", st("h", f="Times-Bold", s=11, l=14))],
                   Paragraph(f"<b>{got}</b> of <b>{len(groups)}</b> projects have a topic", st("r", s=10, alignment=2, c=G))]],
                 colWidths=[2.2 * cm, W - 9.2 * cm, 7 * cm])
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    band = Table([[Paragraph(f"<font color='white'><b>{esc(title)}</b></font>", st("w", f="Times-Bold", s=12.5, l=15, alignment=1))]],
                 colWidths=[W])
    band.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), G), ("TOPPADDING", (0, 0), (-1, -1), 5),
                              ("BOTTOMPADDING", (0, 0), (-1, -1), 6), ("LINEBELOW", (0, 0), (-1, -1), 2.5, GOLD)]))
    s = [head, Spacer(1, 3), band, Spacer(1, 8)]
    for prog, label in (("HND", "HND II"), ("ND", "ND II")):
        pg = [g for g in groups if g["programme"] == prog]
        if not pg:
            continue
        s += [Paragraph(f"{label} — {sum(1 for g in pg if g['id'] in topics)} of {len(pg)} topics",
                        st("p", f="Times-Bold", s=12, l=15, c=G)), Spacer(1, 4)]
        rows = [[Paragraph(f"<b>{h}</b>", st("hh", s=8.8, l=10.5)) for h in
                 ("S/N", "Group", "Matric No.", "Student's Full Name", "Project Topic", "Supervisor", "Received")]]
        sty = [("GRID", (0, 0), (-1, -1), .4, colors.HexColor("#B9C7BF")), ("BACKGROUND", (0, 0), (-1, 0), GL),
               ("LINEABOVE", (0, 0), (-1, 0), 1.2, G), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
               ("TOPPADDING", (0, 0), (-1, -1), 1.8), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.8)]
        sn = 0
        for g in pg:
            t = topics.get(g["id"])
            first = len(rows)
            for j, m in enumerate(g["matrics"]):
                sn += 1
                rows.append([str(sn), Paragraph("Individual" if len(g["matrics"]) == 1 else f"Group {g['no']}", st("g", s=8.5)),
                             Paragraph(f"<b>{m}</b>", st("m")), Paragraph(esc(names.get(m, "")), st("n")),
                             Paragraph(f"<b>{esc(t['topic'])}</b>" if t else "<font color='#B45309'><i>awaiting topic</i></font>", st("tp")) if j == 0 else "",
                             Paragraph(esc(" & ".join(g["supervisors"])), st("sp", s=8.8)) if j == 0 else "",
                             Paragraph(esc((t or {}).get("sent_at", "")[:10]), st("d", s=8.5)) if j == 0 else ""])
            if len(g["matrics"]) > 1:
                for col in (1, 4, 5, 6):
                    sty.append(("SPAN", (col, first), (col, len(rows) - 1)))
            if not t:
                sty.append(("BACKGROUND", (4, first), (4, len(rows) - 1), colors.HexColor("#FFF8E6")))
        tb = Table(rows, colWidths=[0.9 * cm, 1.9 * cm, 2.4 * cm, 5.6 * cm, W - 17.2 * cm, 4.4 * cm, 2.0 * cm], repeatRows=1)
        tb.setStyle(TableStyle(sty))
        s += [tb, Spacer(1, 12)]
    coord = meta.get("coordinator") or "……………………"
    s += [Spacer(1, 10), Table([[Paragraph(f"……………………………………<br/><b>{esc(coord)}</b><br/>Project Coordinator", st("c1", alignment=1)),
                                 Paragraph(f"……………………………………<br/><b>{esc(meta.get('hod_name') or '……………………')}</b><br/>Head of Department",
                                           st("c2", alignment=1))]], colWidths=[W / 2, W / 2])]
    doc.build(s)
    buf.seek(0)
    return buf
