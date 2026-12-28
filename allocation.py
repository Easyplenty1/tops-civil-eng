"""COURSE ALLOCATION (v3.0 stage 2) — semester by semester.

HOD / Admin / Examiner build and edit it, then Publish; lecturers see and print it only
when published. Curriculum upload (every course with CH / CU for each level & semester),
lecturers list (upload or type, linked to app accounts), import of an existing allocation
document, copy from another semester, exports in the new TOPS design (PDF / Word / Excel).
"""
import io
import json
import re
from datetime import datetime

EDITORS = ("admin", "hod", "examiner")
CODE_RE = re.compile(r"\b([A-Z]{3})\s*-?\s*(\d{3})\b")
DESIGNATIONS = {"HOD", "EXAMINER", "COORDINATOR", "ADMIN"}
TITLE_RE = re.compile(r"^(Engr\.?|Mr\.?|Mrs\.?|Dr\.?|Prof\.?|Miss|Ms\.?|Arc\.?|Pharm\.?|Tech\.?)\s", re.I)
ROMAN = ["i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi", "xii", "xiii", "xiv", "xv",
         "xvi", "xvii", "xviii", "xix", "xx"]
CLASS_ORDER = {"ND 1": 0, "ND 2": 1, "HND 1": 2, "HND 2": 3}

SCHEMA = """
CREATE TABLE IF NOT EXISTS staff (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    designation TEXT NOT NULL DEFAULT '',
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    active INTEGER NOT NULL DEFAULT 1,
    pos INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS curriculum (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    cls TEXT NOT NULL DEFAULT '',          -- e.g. ND 1 Civil
    semester TEXT NOT NULL DEFAULT '',     -- First / Second
    ch INTEGER, cu INTEGER,
    source TEXT NOT NULL DEFAULT '',
    UNIQUE(code, cls, semester)
);
CREATE TABLE IF NOT EXISTS allocations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session TEXT NOT NULL, semester TEXT NOT NULL,
    staff_id INTEGER NOT NULL REFERENCES staff(id) ON DELETE CASCADE,
    code TEXT NOT NULL, title TEXT NOT NULL DEFAULT '', cls TEXT NOT NULL DEFAULT '',
    ch INTEGER, cu INTEGER, practical INTEGER NOT NULL DEFAULT 0,
    pos INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_alloc_ss ON allocations(session, semester);
CREATE TABLE IF NOT EXISTS alloc_meta (
    session TEXT NOT NULL, semester TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'DRAFT',
    ref TEXT NOT NULL DEFAULT '', notice TEXT NOT NULL DEFAULT '', hod_name TEXT NOT NULL DEFAULT '',
    published_at TEXT, updated_at TEXT,
    PRIMARY KEY (session, semester)
);
"""
DEFAULT_NOTICE = ("You are to teach both the theory and the practical aspects of every course allocated to you, "
                  "except where it is marked Practical (practical aspect only). Lecture periods are 8–10, 10–12 "
                  "and 12–2, Monday to Friday — see the Time Table. Thank you for your cooperation.")


# ================================================================ helpers ====
def norm_code(s):
    s = " ".join(str(s or "").upper().split())
    return CODE_RE.sub(lambda m: f"{m.group(1)} {m.group(2)}", s)


def norm_class(s):
    s = " ".join(str(s or "").split())
    s = re.sub(r"\b(HND|ND)\s*(I{1,2}|\d)\b", lambda m: f"{m.group(1).upper()} {'1' if m.group(2) in ('1', 'I') else '2'}"
               if m.group(2) in ("1", "2", "I", "II") else m.group(0), s, flags=re.I)
    s = re.sub(r"\bB\.?\s?Tec?h?\b\.?", "B.Tech", s)
    return s


def class_key(cl):
    m = re.match(r"^(HND|ND) (\d)", cl or "")
    base = f"{m.group(1)} {m.group(2)}" if m else ""
    own = 0 if re.search(r"civil", cl or "", re.I) else 1
    return (own, CLASS_ORDER.get(base, 9), cl or "")


def propagate_course(con, old, new):
    """v3.6: a corrected curriculum course (code / title / units) is changed at once everywhere it is
    used for that class and semester: Course Allocation, Time Table and every result sheet that is NOT
    approved yet (approved results are locked). Returns {where: rows changed}."""
    out = {}
    oc, nc = norm_code(old["code"]), norm_code(new["code"])
    if (oc, old["title"], old["cu"]) == (nc, new["title"], new["cu"]) and old["cls"] == new["cls"]:
        return out
    cl, sem = old["cls"], old["semester"]
    cur = con.execute("UPDATE allocations SET code=?, title=?, cu=COALESCE(?, cu), cls=?, semester=?"
                      " WHERE REPLACE(code,' ','')=? AND cls=? AND semester=?",
                      (nc, new["title"], new["cu"], new["cls"], new["semester"] or sem, oc.replace(" ", ""), cl, sem))
    out["allocation"] = cur.rowcount
    try:
        cur = con.execute("UPDATE OR IGNORE tt_slots SET code=?, title=? WHERE REPLACE(code,' ','')=? AND cls=? AND semester=?",
                          (nc, new["title"], oc.replace(" ", ""), cl, sem))
        out["time table"] = cur.rowcount
    except Exception:                                     # noqa: BLE001 - time table not set up
        pass
    lv = class_to_level(cl)
    if lv:
        cur = con.execute("UPDATE sheets SET course_code=?, course_title=?, units=COALESCE(?, units) WHERE"
                          " REPLACE(UPPER(course_code),' ','')=? AND level=? AND semester=? AND status<>'APPROVED'",
                          (nc, new["title"], new["cu"], oc.replace(" ", ""), lv, sem))
        out["result sheets"] = cur.rowcount
    return {k: v for k, v in out.items() if v}


STEP_CLASSES = ["ND 1 Civil", "ND 2 Civil", "HND 1 Civil", "HND 2 Civil"]
SERVICE = "SERVICE"                       # v4.2: the step that holds every service course to other departments
DEPARTMENTS = ["Mechanical Engineering", "Electrical/Electronic Engineering", "Computer Engineering",
               "Agricultural & Bio-Environmental Engineering", "Chemical Engineering", "Architectural Technology",
               "Building Technology", "Quantity Surveying", "Estate Management", "Surveying & Geo-informatics",
               "Urban & Regional Planning", "Science Laboratory Technology"]


TITLES = {"engr", "mr", "mrs", "dr", "prof", "miss", "ms", "arc", "pharm", "tech", "alhaji", "alhaja", "chief", "hod",
          "rev", "barr", "surv", "tpl", "qs", "comrade", "mallam", "sir", "madam", "pastor"}


def name_words(n):
    """'Engr. S. Salaudeen-Sikiru' -> (['salaudeen', 'sikiru'], ['s'])  (titles dropped)."""
    toks = [t for t in re.split(r"[^a-z]+", str(n or "").lower()) if t and t not in TITLES]
    return [t for t in toks if len(t) > 1], [t for t in toks if len(t) == 1]


def name_score(account, listed):
    """How surely an account's full name and a name on the allocation are the same person (0 = not).
    Every word must agree: whole words match, a single letter matches a word starting with it."""
    aw, ai = name_words(account)
    lw, li = name_words(listed)
    if not aw or not lw:
        return 0
    both = set(aw) & set(lw)
    if not both:
        return 0
    rest_a = [w for w in aw if w not in both]
    rest_l = [w for w in lw if w not in both]
    ini = 0
    for i in li:                                  # an initial on the list must stand for one of the account's words
        hit = next((w for w in rest_a if w.startswith(i)), None)
        if not hit:
            return 0
        rest_a.remove(hit)
        ini += 1
    for i in ai:
        hit = next((w for w in rest_l if w.startswith(i)), None)
        if not hit:
            return 0
        rest_l.remove(hit)
        ini += 1
    if rest_a and rest_l:                         # both have a different full word left: not the same person
        return 0
    if len(both) >= 2 or (len(both) == 1 and ini):
        return len(both) + 0.5 * ini - 0.1 * (len(rest_a) + len(rest_l))
    if len(both) == 1 and len(aw) == 1 == len(lw):
        return 1
    return 0


def is_service(row):
    """A course the department teaches to another department (not in the Civil Engineering curriculum)."""
    if row.get("service"):
        return True
    cl = str(row.get("cls") or "").strip()
    return bool(cl) and ckey(cl) not in STEP_CLASSES


def ckey(cl):
    """'ND 1' / 'ND I Civil' / 'nd 1 civil' -> 'ND 1 Civil' (one key for a class)."""
    c = norm_class(cl)
    if re.fullmatch(r"(HND|ND) \d", c):
        c += " Civil"
    return re.sub(r"\bcivil\b", "Civil", c, flags=re.I)


def short_cls(cl):
    return (cl or "").replace(" Civil", "").replace(" 1", " I").replace(" 2", " II")


def class_to_level(cl):
    """'ND 2 Civil' -> 'ND II' (for a result sheet)."""
    m = re.match(r"^(HND|ND) (\d)", norm_class(cl))
    return f"{m.group(1)} {'I' * int(m.group(2))}" if m else ""


def semester_of(text):
    t = (text or "").upper()
    if re.search(r"\bSECOND\b|\b2ND\b", t):
        return "Second"
    if re.search(r"\bFIRST\b|\b1ST\b", t):
        return "First"
    return ""


def short_name(name):
    """'Engr. Salaudeen Sikiru' -> 'Engr. S. Salaudeen' style is not reliable; keep full name."""
    return name


# ============================================================= parsers =======
def _docx_blocks(data):
    """Body of a .docx in order: ('p', text) and ('t', [[cell text]])."""
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    d = docx.Document(io.BytesIO(data))
    out = []
    for el in d.element.body.iterchildren():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "p":
            t = " ".join(Paragraph(el, d).text.split())
            if t:
                out.append(("p", t))
        elif tag == "tbl":
            rows = []
            for r in Table(el, d).rows:
                cells, prev = [], None
                for c in r.cells:
                    if prev is not None and c._tc is prev:
                        continue
                    prev = c._tc
                    cells.append(" ".join(c.text.split()))
                rows.append(cells)
            out.append(("t", rows))
    return out


def parse_allocation_docx(data):
    """The department's allocation document -> {semester, session, lecturers: [{name, designation, courses}]}."""
    blocks = _docx_blocks(data)
    head = " ".join(t for k, t in blocks if k == "p")
    info = {"semester": semester_of(head), "session": "", "lecturers": []}
    m = re.search(r"((?:19|20)\d{2})\s*/\s*((?:19|20)\d{2})", head)
    if m:
        info["session"] = f"{m.group(1)}/{m.group(2)}"
    cur = None
    for kind, rows in blocks:
        if kind != "t":
            continue
        for cells in rows:
            if all(set(x) <= set(". -") for x in cells):
                continue
            txt = " | ".join(cells)
            rm = re.search(r"(?:^|\|\s*)([ivx]+)\.\s*\S", txt)
            name_cell = next((x for x in cells if TITLE_RE.match(x)), None)
            if name_cell:
                desig = "HOD" if re.search(r"\bHOD\b", name_cell) else ""
                nm = re.sub(r"\s+HOD$", "", name_cell).strip()
                if cur and cur["name"] is None:
                    cur["name"], cur["designation"] = nm, desig or cur["designation"]
                elif not cur or cur["name"] != nm:
                    cur = {"name": nm, "designation": desig, "courses": []}
                    info["lecturers"].append(cur)
            elif rm and rm.group(1) == "i" and cur and cur["courses"]:
                cur = {"name": None, "designation": "", "courses": []}       # first row without a name
                info["lecturers"].append(cur)
            if not rm or not cur:
                continue
            cc = next((x for x in cells if re.match(r"^[ivx]+\.", x)), None)
            if not cc:
                continue
            rest = cells[cells.index(cc) + 1:]
            body = re.sub(r"^[ivx]+\.\s*", "", cc)
            prac = "(P)" in body.upper()
            body = re.sub(r"\(P\)", "", body, flags=re.I).strip()
            mm = re.match(r"([A-Z]{3}\s*\d{3}(?:\s*&\s*[A-Z]{3}\s*\d{3})?)\s*:?\s*(.*)", body)
            code, title = (mm.group(1), mm.group(2)) if mm else (body, "")
            nums = [int(x) for x in rest if re.fullmatch(r"\d+", x)]
            cls = next((x for x in rest if not re.fullmatch(r"\d+", x)), "")
            ch, cu = (nums[0], nums[1]) if len(nums) >= 2 else (None, nums[0] if nums else None)
            cur["courses"].append({"code": norm_code(code), "title": title.strip(" :"), "cls": norm_class(cls),
                                   "ch": ch, "cu": cu, "practical": 1 if prac else 0})
    info["lecturers"] = [l for l in info["lecturers"] if l["name"]]
    return info


def _num(x):
    x = str(x or "").strip()
    return int(float(x)) if re.fullmatch(r"\d+(\.0+)?", x) else None


def parse_curriculum(rows_by_block):
    """[(heading text, [[cells]])] -> course dicts. Finds the code, title, CH and CU columns;
    level and semester come from the heading above each table (e.g. 'ND I FIRST SEMESTER')."""
    out = []
    cls_cur, sem_cur = "", ""
    for heading, rows in rows_by_block:
        if heading:
            lm = re.search(r"\b(HND|ND)\s*(I{1,2}|[12])\b", heading, re.I)
            if lm:
                cls_cur = norm_class(f"{lm.group(1)} {lm.group(2)}") + " Civil"
            sem_cur = semester_of(heading) or sem_cur
        if not rows:
            continue
        hdr_i, cols = None, {}
        for i, r in enumerate(rows[:4]):
            low = [str(c).lower() for c in r]
            if any("code" in c for c in low) and any("title" in c or "course" in c for c in low):
                hdr_i = i
                for j, c in enumerate(low):
                    if "code" in c and "code" not in cols:
                        cols["code"] = j
                    elif ("title" in c or c.strip() == "course") and "title" not in cols:
                        cols["title"] = j
                    elif re.search(r"\bc\.?h\b|contact|total", c) and "ch" not in cols:
                        cols["ch"] = j
                    elif re.search(r"\bc\.?u\b|credit|unit", c) and "cu" not in cols:
                        cols["cu"] = j
                break
        for r in rows[(hdr_i + 1 if hdr_i is not None else 0):]:
            cells = [str(c or "").strip() for c in r]
            line = " ".join(cells)
            lm = re.search(r"\b(HND|ND)\s*(I{1,2}|[12])\b", line)
            if lm and not CODE_RE.search(line):
                cls_cur = norm_class(f"{lm.group(1)} {lm.group(2)}") + " Civil"
                sem_cur = semester_of(line) or sem_cur
                continue
            if semester_of(line) and not CODE_RE.search(line):
                sem_cur = semester_of(line)
                continue
            ci = cols.get("code")
            if ci is None:
                ci = next((j for j, c in enumerate(cells) if re.fullmatch(r"[A-Z]{3}\s*-?\s*\d{3}", c.strip().upper())), None)
            if ci is None or ci >= len(cells) or not CODE_RE.search(cells[ci].upper()):
                continue
            code = norm_code(CODE_RE.search(cells[ci].upper()).group(0))
            ti = cols.get("title")
            title = cells[ti] if ti is not None and ti < len(cells) else max(
                (c for j, c in enumerate(cells) if j != ci and not _num(c)), key=len, default="")
            nums = [(j, _num(c)) for j, c in enumerate(cells) if j != ci and _num(c) is not None]
            ch = _num(cells[cols["ch"]]) if "ch" in cols and cols["ch"] < len(cells) else (nums[-2][1] if len(nums) >= 2 else None)
            cu = _num(cells[cols["cu"]]) if "cu" in cols and cols["cu"] < len(cells) else (nums[-1][1] if nums else None)
            out.append({"code": code, "title": " ".join(title.split()), "cls": cls_cur, "semester": sem_cur,
                        "ch": ch, "cu": cu})
    return out


def curriculum_blocks(filename, data):
    name = (filename or "").lower()
    if name.endswith(".docx"):
        out, head = [], []
        for kind, x in _docx_blocks(data):
            if kind == "p":
                head.append(x)
            else:
                out.append((" ".join(head[-3:]), x))
                head = []
        return out
    if name.endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        return [(ws.title, [[("" if v is None else str(v)) for v in row] for row in ws.iter_rows(values_only=True)])
                for ws in wb.worksheets]
    if name.endswith(".csv"):
        import csv
        return [("", list(csv.reader(io.StringIO(data.decode("utf-8-sig", "replace")))))]
    if name.endswith(".pdf"):
        import pdfplumber
        out = []
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            for page in pdf.pages:
                text = page.extract_text() or ""
                tables = page.extract_tables() or []
                if tables:
                    for t in tables:
                        out.append((text[:300], [[c or "" for c in r] for r in t]))
                else:
                    out.append(("", [[ln] for ln in text.splitlines()]))
        return out
    raise ValueError("use a Word (.docx), Excel (.xlsx), CSV or PDF file")


def names_from(filename, data):
    """Lecturers' names from a list (one per line / row; titles such as Engr., Mr., Mrs. kept)."""
    name = (filename or "").lower()
    lines = []
    if name.endswith(".docx"):
        for kind, x in _docx_blocks(data):
            if kind == "p":
                lines.append(x)
            else:
                lines += [c for r in x for c in r]
    elif name.endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        for ws in wb.worksheets:
            for row in ws.iter_rows(values_only=True):
                cells = [" ".join(str(v).split()) for v in row if v is not None and str(v).strip()]
                des = next((c for c in cells if c.upper() in DESIGNATIONS), "")
                lines += [c + (" " + des.upper() if des and TITLE_RE.match(c) else "") for c in cells]
    else:
        lines = data.decode("utf-8-sig", "replace").splitlines()
    out = []
    for ln in lines:
        for part in re.split(r"[;\t]|,(?=\s*(?:Engr|Mr|Mrs|Dr|Prof|Miss|Ms)\b)", ln):
            p = " ".join(part.split()).strip(" ,.-")
            p = re.sub(r"^\d+[.)]\s*", "", p)
            if TITLE_RE.match(p) and 4 < len(p) < 80 and p not in out:
                out.append(p)
    return out


# ============================================================== exports ======
def _groups(items):
    """allocations -> [(staff row, [courses])] in list order."""
    out, idx = [], {}
    for a in items:
        if a["staff_id"] not in idx:
            idx[a["staff_id"]] = len(out)
            out.append((a, []))
        out[idx[a["staff_id"]]][1].append(a)
    return out


def by_class(items, prac_codes=None):
    """{class: [(code, title, ch, cu, [theory lecturers], [practical lecturers])]} without projects."""
    acc = {}
    for a in items:
        if "&" in a["code"] or re.search(r"\bproject", a["title"] or "", re.I):
            continue
        for cl in re.split(r"\s*&\s*", a["cls"] or "—"):
            cl = norm_class(cl)
            if re.fullmatch(r"(HND|ND) \d", cl):
                cl += " Civil"
            e = acc.setdefault(cl, {}).setdefault(a["code"], {"title": a["title"], "ch": a["ch"], "cu": a["cu"],
                                                               "th": [], "pr": []})
            (e["pr"] if a["practical"] else e["th"]).append(a["staff_name"])
    if prac_codes is not None:          # v3.9.4: a practical course with no practical lecturer -> the same lecturer
        for cl, v in acc.items():
            for code, e in v.items():
                if not e["pr"] and e["th"] and (code, ckey(cl)) in prac_codes:
                    e["pr"] = ["(same lecturer)"]
    return {cl: sorted(v.items()) for cl, v in sorted(acc.items(), key=lambda kv: class_key(kv[0]))}


def projects_line(items):
    p = sorted({a["code"] for a in items if "&" in a["code"] or re.search(r"\bproject", a["title"] or "", re.I)})
    return p


def build_pdf(meta, items, inst, dept, logo, school="SCHOOL OF ENGINEERING", prac=None):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import (BaseDocTemplate, Frame, Image, KeepTogether, PageTemplate, Paragraph, Spacer,
                                    Table, TableStyle)
    G, GL, GOLD, INK = (colors.HexColor(x) for x in ("#1B6B3A", "#E8F3EC", "#C8971A", "#1D2A22"))
    esc = lambda s: str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def st(n, **k):
        return ParagraphStyle(n, fontName=k.pop("f", "Times-Roman"), fontSize=k.pop("s", 10), leading=k.pop("l", 12.5),
                              textColor=k.pop("c", INK), **k)
    CELL, SM = st("c", s=9, l=10.5), st("sm", s=8.5, l=10.5, c=colors.HexColor("#555555"))
    W = A4[0] - 3.4 * cm
    title = f"COURSE ALLOCATION — {meta['semester'].upper()} SEMESTER, {meta['session']} SESSION"

    def footer(c, d):
        c.saveState()
        c.setFont("Times-Italic", 8.5)
        c.setFillColor(colors.HexColor("#666666"))
        c.drawString(1.7 * cm, 1.1 * cm, f"{dept} — Course Allocation, {meta['semester']} Semester {meta['session']}")
        c.drawRightString(A4[0] - 1.7 * cm, 1.1 * cm, f"Page {d.page}")
        c.setStrokeColor(G)
        c.setLineWidth(.6)
        c.line(1.7 * cm, 1.45 * cm, A4[0] - 1.7 * cm, 1.45 * cm)
        if meta.get("status") != "PUBLISHED":
            c.setFont("Helvetica-Bold", 60)
            c.setFillColor(colors.Color(.75, .1, .1, alpha=.08))
            c.translate(A4[0] / 2, A4[1] / 2)
            c.rotate(40)
            c.drawCentredString(0, 0, "DRAFT")
        c.restoreState()
    buf = io.BytesIO()
    doc = BaseDocTemplate(buf, pagesize=A4, leftMargin=1.7 * cm, rightMargin=1.7 * cm, topMargin=1.4 * cm,
                          bottomMargin=1.9 * cm, title=title)
    doc.addPageTemplates([PageTemplate(frames=[Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height)],
                                       onPage=footer)])
    s = []
    lg = ""
    if logo:
        try:
            lg = Image(logo, width=2.5 * cm, height=2.5 * cm, kind="proportional")
        except Exception:                                   # noqa: BLE001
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
    when = (meta.get("published_at") or "")[:10]
    when = datetime.strptime(when, "%Y-%m-%d").strftime("%d %B %Y") if when else "………………………"
    refrow = Table([[Paragraph(f"Ref: {esc(meta.get('ref') or '……………………')}", SM),
                     Paragraph(f"Date: {when}", st("r", s=8.5, l=10.5, alignment=2, c=colors.HexColor("#555555")))]],
                   colWidths=[W / 2] * 2)
    note = Table([[Paragraph(f"<b>TO ALL LECTURERS:</b> {esc(meta.get('notice') or DEFAULT_NOTICE)}", st("b"))]],
                 colWidths=[W])
    note.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FFF8E6")),
                              ("LINEBEFORE", (0, 0), (0, -1), 4, GOLD), ("LEFTPADDING", (0, 0), (-1, -1), 9),
                              ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    groups = _groups(items)
    tch = sum(a["ch"] or 0 for a in items)
    tcu = sum(a["cu"] or 0 for a in items)
    big = st("x", alignment=1)
    stats = Table([[Paragraph(f"<font size=15><b>{len(groups)}</b></font><br/>Lecturers", big),
                    Paragraph(f"<font size=15><b>{len(items)}</b></font><br/>Allocations", big),
                    Paragraph(f"<font size=15><b>{tch}</b></font><br/>Contact hours / week", big),
                    Paragraph(f"<font size=15><b>{tcu}</b></font><br/>Credit units", big)]], colWidths=[W / 4] * 4)
    stats.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), .6, G), ("INNERGRID", (0, 0), (-1, -1), .6, G),
                               ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    s += [head, Spacer(1, 4), band, Spacer(1, 6), refrow, Spacer(1, 4), note, Spacer(1, 8), stats, Spacer(1, 12),
          Paragraph("PART A — ALLOCATION BY LECTURER", st("pa", f="Times-Bold", s=12, l=15, c=G)), Spacer(1, 5)]
    cw = [0.8 * cm, 2.4 * cm, 7.6 * cm, 3.3 * cm, 1.7 * cm, 0.9 * cm, 0.9 * cm]
    tstyle = [("BACKGROUND", (0, 0), (-1, 0), GL), ("LINEABOVE", (0, 0), (-1, 0), 1.2, G),
              ("BACKGROUND", (0, 1), (-1, 1), colors.HexColor("#F6F8F7")),
              ("GRID", (0, 1), (-1, -1), .4, colors.HexColor("#B9C7BF")), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
              ("TOPPADDING", (0, 0), (-1, -1), 1.6), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.6)]
    for i, (first, courses) in enumerate(groups, 1):
        ch = sum(c["ch"] or 0 for c in courses)
        cu = sum(c["cu"] or 0 for c in courses)
        des = f" ({esc(first['designation'])})" if first["designation"] else ""
        rows = [[Paragraph(f"<b>{i}.&nbsp; {esc(first['staff_name'].upper())}{des}</b>",
                           st("n", f="Times-Bold", s=10.5, l=13)), "", "",
                 Paragraph(f"{len(courses)} course(s) · <b>{ch}</b> CH · <b>{cu}</b> CU",
                           st("nr", s=9, l=11, alignment=2)), "", "", ""],
                [Paragraph(f"<b>{h}</b>", st("hh", s=8.5, l=10, alignment=0 if j == 2 else 1))
                 for j, h in enumerate(["#", "Course Code", "Course Title", "Class", "Teach", "CH", "CU"])]]
        for j, c in enumerate(courses):
            rows.append([ROMAN[j] if j < len(ROMAN) else str(j + 1), Paragraph(f"<b>{esc(c['code'])}</b>", CELL),
                         Paragraph(esc(c["title"]) or "—", CELL), Paragraph(esc(c["cls"]), CELL),
                         Paragraph("<font color='#B45309'><b>Practical</b></font>" if c["practical"] else "T + P",
                                   st("a", s=8.5, l=10, alignment=1)),
                         str(c["ch"] if c["ch"] is not None else "—"), str(c["cu"] if c["cu"] is not None else "—")])
        t = Table(rows, colWidths=cw)
        t.setStyle(TableStyle(tstyle + [("SPAN", (0, 0), (2, 0)), ("SPAN", (3, 0), (6, 0)),
                                        ("ALIGN", (0, 1), (0, -1), "CENTER"), ("ALIGN", (5, 1), (6, -1), "CENTER")]))
        s.append(KeepTogether([t, Spacer(1, 6)]))
    s += [Spacer(1, 6), Paragraph("PART B — ALLOCATION BY CLASS (for the Time Table and students)",
                                  st("pb", f="Times-Bold", s=12, l=15, c=G)), Spacer(1, 5)]
    for cl, courses in by_class(items, prac).items():
        rows = [[Paragraph(f"<b>{esc(cl.upper())}</b>", st("cl", f="Times-Bold", s=10.5, l=13)), "", "", "", "", ""],
                [Paragraph(f"<b>{h}</b>", st("hh2", s=8.5, l=10))
                 for h in ("Course Code", "Course Title", "CH", "CU", "Lecturer(s)", "Practical by")]]
        for code, e in courses:
            rows.append([Paragraph(f"<b>{esc(code)}</b>", CELL), Paragraph(esc(e["title"]), CELL),
                         str(e["ch"] if e["ch"] is not None else "—"), str(e["cu"] if e["cu"] is not None else "—"),
                         Paragraph(esc(", ".join(e["th"])) or "—", CELL), Paragraph(esc(", ".join(e["pr"])) or "—", CELL)])
        t = Table(rows, colWidths=[2.4 * cm, 5.6 * cm, 0.95 * cm, 0.95 * cm, 3.9 * cm, 3.8 * cm])
        t.setStyle(TableStyle(tstyle + [("SPAN", (0, 0), (-1, 0)), ("ALIGN", (2, 1), (3, -1), "CENTER")]))
        s.append(KeepTogether([t, Spacer(1, 8)]))
    pj = projects_line(items)
    if pj:
        s.append(Paragraph(f"<b>PROJECTS — {esc(', '.join(pj))}:</b> supervised by the lecturers listed in Part A; "
                           "students and groups are in the Project Supervision list.", SM))
    hod = meta.get("hod_name") or ""
    sig = Table([[Paragraph("<b>KEY:</b> CH = contact hours per week · CU = credit units · <b>T + P</b> = theory and "
                            "practical · <b>Practical</b> = practical aspect only.", SM), ""],
                 ["", Paragraph(f"……………………………………………<br/><b>{esc(hod) or '……………………'}</b><br/>Head of Department"
                                f"<br/>Date: ……………………", st("sg", alignment=1))]], colWidths=[W * .55, W * .45])
    s += [Spacer(1, 18), sig]
    doc.build(s)
    buf.seek(0)
    return buf


def build_docx(meta, items, inst, dept, logo, school="SCHOOL OF ENGINEERING", prac=None):
    import docx
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor
    d = docx.Document()
    sec = d.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.left_margin = sec.right_margin = Cm(1.7)
    sec.top_margin, sec.bottom_margin = Cm(1.4), Cm(1.6)
    stl = d.styles["Normal"]
    stl.font.name, stl.font.size = "Times New Roman", Pt(10)

    def shade(cell, hexcolor):
        tcPr = cell._tc.get_or_add_tcPr()
        sh = OxmlElement("w:shd")
        sh.set(qn("w:val"), "clear")
        sh.set(qn("w:color"), "auto")
        sh.set(qn("w:fill"), hexcolor)
        tcPr.append(sh)

    def para(cell_or_doc, text, bold=False, size=10, color=None, align=None):
        p = cell_or_doc.add_paragraph() if not hasattr(cell_or_doc, "paragraphs") or cell_or_doc.paragraphs[0].text \
            else cell_or_doc.paragraphs[0]
        r = p.add_run(text)
        r.bold, r.font.size = bold, Pt(size)
        if color:
            r.font.color.rgb = RGBColor.from_string(color)
        if align:
            p.alignment = align
        p.paragraph_format.space_after = Pt(0)
        return p
    ht = d.add_table(rows=1, cols=2)
    ht.alignment = WD_TABLE_ALIGNMENT.CENTER
    if logo:
        try:
            ht.rows[0].cells[0].paragraphs[0].add_run().add_picture(logo, width=Cm(2.3))
        except Exception:                                    # noqa: BLE001
            pass
    c = ht.rows[0].cells[1]
    para(c, inst.upper(), True, 16)
    para(c, school, True, 12)
    para(c, dept.upper(), True, 12)
    ht.columns[0].width = Cm(2.8)
    band = d.add_table(rows=1, cols=1)
    shade(band.rows[0].cells[0], "1B6B3A")
    para(band.rows[0].cells[0], f"COURSE ALLOCATION — {meta['semester'].upper()} SEMESTER, {meta['session']} SESSION",
         True, 13, "FFFFFF", WD_ALIGN_PARAGRAPH.CENTER)
    p = d.add_paragraph()
    p.add_run(f"Ref: {meta.get('ref') or '……………'}").font.size = Pt(8.5)
    nt = d.add_table(rows=1, cols=1)
    shade(nt.rows[0].cells[0], "FFF8E6")
    pp = nt.rows[0].cells[0].paragraphs[0]
    r = pp.add_run("TO ALL LECTURERS: ")
    r.bold = True
    pp.add_run(meta.get("notice") or DEFAULT_NOTICE)
    groups = _groups(items)
    d.add_paragraph()
    para(d, "PART A — ALLOCATION BY LECTURER", True, 12, "1B6B3A")
    widths = [Cm(0.8), Cm(2.4), Cm(7.4), Cm(3.3), Cm(1.7), Cm(1.0), Cm(1.0)]
    for i, (first, courses) in enumerate(groups, 1):
        t = d.add_table(rows=2, cols=7)
        t.style = "Table Grid"
        top = t.rows[0].cells
        m1 = top[0].merge(top[2])
        m2 = top[3].merge(top[6])
        for cc in top:
            shade(cc, "E8F3EC")
        des = f" ({first['designation']})" if first["designation"] else ""
        para(m1, f"{i}.  {first['staff_name'].upper()}{des}", True, 10.5)
        para(m2, f"{len(courses)} course(s) · {sum(x['ch'] or 0 for x in courses)} CH · "
                 f"{sum(x['cu'] or 0 for x in courses)} CU", False, 9, align=WD_ALIGN_PARAGRAPH.RIGHT)
        for j, h in enumerate(["#", "Course Code", "Course Title", "Class", "Teach", "CH", "CU"]):
            para(t.rows[1].cells[j], h, True, 8.5)
        for j, cr in enumerate(courses):
            cells = t.add_row().cells
            vals = [ROMAN[j] if j < len(ROMAN) else str(j + 1), cr["code"], cr["title"], cr["cls"],
                    "Practical" if cr["practical"] else "T + P", str(cr["ch"] or "—"), str(cr["cu"] or "—")]
            for k, v in enumerate(vals):
                para(cells[k], v, k == 1, 9, "B45309" if (k == 4 and cr["practical"]) else None)
        for row in t.rows:
            for k, w in enumerate(widths):
                row.cells[k].width = w
        d.add_paragraph().paragraph_format.space_after = Pt(0)
    para(d, "PART B — ALLOCATION BY CLASS", True, 12, "1B6B3A")
    for cl, courses in by_class(items, prac).items():
        t = d.add_table(rows=2, cols=6)
        t.style = "Table Grid"
        m = t.rows[0].cells[0].merge(t.rows[0].cells[5])
        shade(m, "E8F3EC")
        para(m, cl.upper(), True, 10.5)
        for j, h in enumerate(("Course Code", "Course Title", "CH", "CU", "Lecturer(s)", "Practical by")):
            para(t.rows[1].cells[j], h, True, 8.5)
        for code, e in courses:
            cells = t.add_row().cells
            for k, v in enumerate([code, e["title"], str(e["ch"] or "—"), str(e["cu"] or "—"),
                                   ", ".join(e["th"]) or "—", ", ".join(e["pr"]) or "—"]):
                para(cells[k], v, k == 0, 9)
        d.add_paragraph().paragraph_format.space_after = Pt(0)
    pj = projects_line(items)
    if pj:
        para(d, f"PROJECTS — {', '.join(pj)}: supervised by the lecturers in Part A; see the Project Supervision list.",
             False, 8.5)
    para(d, "KEY: CH = contact hours per week · CU = credit units · T + P = theory and practical · "
            "Practical = practical aspect only.", False, 8.5)
    d.add_paragraph()
    para(d, "……………………………………………", align=WD_ALIGN_PARAGRAPH.RIGHT)
    para(d, meta.get("hod_name") or "……………………", True, align=WD_ALIGN_PARAGRAPH.RIGHT)
    para(d, "Head of Department", align=WD_ALIGN_PARAGRAPH.RIGHT)
    buf = io.BytesIO()
    d.save(buf)
    buf.seek(0)
    return buf


def build_xlsx(meta, items, inst, dept, prac=None):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    wb = Workbook()
    thin = Side(style="thin", color="B9C7BF")
    box = Border(top=thin, bottom=thin, left=thin, right=thin)
    green = PatternFill("solid", fgColor="1B6B3A")
    light = PatternFill("solid", fgColor="E8F3EC")
    title = f"COURSE ALLOCATION — {meta['semester'].upper()} SEMESTER, {meta['session']} SESSION"

    def head(ws, ncol):
        for i, (t, sz) in enumerate([(inst.upper(), 14), ("SCHOOL OF ENGINEERING", 11), (dept.upper(), 11)], 1):
            ws.cell(row=i, column=1, value=t).font = Font(name="Times New Roman", bold=True, size=sz)
        ws.merge_cells(start_row=5, start_column=1, end_row=5, end_column=ncol)
        c = ws.cell(row=5, column=1, value=title)
        c.font = Font(name="Times New Roman", bold=True, size=12, color="FFFFFF")
        c.fill = green
        c.alignment = Alignment(horizontal="center")
        return 7
    ws = wb.active
    ws.title = "By lecturer"
    r = head(ws, 7)
    for i, (first, courses) in enumerate(_groups(items), 1):
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=7)
        c = ws.cell(row=r, column=1, value=f"{i}. {first['staff_name'].upper()}"
                    + (f" ({first['designation']})" if first["designation"] else "")
                    + f"   — {len(courses)} course(s) · {sum(x['ch'] or 0 for x in courses)} CH · "
                      f"{sum(x['cu'] or 0 for x in courses)} CU")
        c.font = Font(name="Times New Roman", bold=True)
        c.fill = light
        r += 1
        for j, h in enumerate(["#", "Course Code", "Course Title", "Class", "Teach", "CH", "CU"], 1):
            x = ws.cell(row=r, column=j, value=h)
            x.font, x.border = Font(name="Times New Roman", bold=True, size=9), box
        r += 1
        for j, cr in enumerate(courses):
            for k, v in enumerate([ROMAN[j] if j < len(ROMAN) else j + 1, cr["code"], cr["title"], cr["cls"],
                                   "Practical" if cr["practical"] else "T + P", cr["ch"], cr["cu"]], 1):
                x = ws.cell(row=r, column=k, value=v)
                x.font, x.border = Font(name="Times New Roman", size=10, bold=k == 2), box
            r += 1
        r += 1
    for col, w in zip("ABCDEFG", [5, 13, 46, 18, 11, 6, 6]):
        ws.column_dimensions[col].width = w
    ws2 = wb.create_sheet("By class")
    r = head(ws2, 6)
    for cl, courses in by_class(items, prac).items():
        ws2.merge_cells(start_row=r, start_column=1, end_row=r, end_column=6)
        c = ws2.cell(row=r, column=1, value=cl.upper())
        c.font, c.fill = Font(name="Times New Roman", bold=True), light
        r += 1
        for j, h in enumerate(("Course Code", "Course Title", "CH", "CU", "Lecturer(s)", "Practical by"), 1):
            x = ws2.cell(row=r, column=j, value=h)
            x.font, x.border = Font(name="Times New Roman", bold=True, size=9), box
        r += 1
        for code, e in courses:
            for k, v in enumerate([code, e["title"], e["ch"], e["cu"], ", ".join(e["th"]), ", ".join(e["pr"])], 1):
                x = ws2.cell(row=r, column=k, value=v)
                x.font, x.border = Font(name="Times New Roman", size=10), box
                x.alignment = Alignment(wrap_text=True, vertical="center")
            r += 1
        r += 1
    for col, w in zip("ABCDEF", [12, 42, 6, 6, 34, 30]):
        ws2.column_dimensions[col].width = w
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


# ================================================================ routes ======
def register(A):
    from flask import abort, flash, redirect, render_template, request, send_file, url_for

    app, db, now, log = A.app, A.db, A.now, A.log
    con = A.connect()
    con.executescript(SCHEMA)
    if "link_manual" not in {r[1] for r in con.execute("PRAGMA table_info(staff)")}:
        con.execute("ALTER TABLE staff ADD COLUMN link_manual INTEGER NOT NULL DEFAULT 0")   # v4.3: linked by hand
    con.commit()
    con.close()

    app.add_template_filter(lambda rows, k: sum((r[k] or 0) for r in rows), "tot")
    app.add_template_filter(class_to_level, "alloc_level")
    app.add_template_global(lambda cl: is_service({"cls": cl}), "is_service_cls")
    app.add_template_global(DEPARTMENTS, "SERVICE_DEPTS")

    def is_editor(u=None):
        u = u or A.current_user()
        return bool(u) and u["role"] in EDITORS

    def need_editor():
        if not is_editor():
            abort(403)

    def this_session():
        r = db().execute("SELECT session FROM alloc_meta ORDER BY session DESC LIMIT 1").fetchone() or \
            db().execute("SELECT session FROM sheets ORDER BY session DESC LIMIT 1").fetchone()
        if r:
            return r[0]
        y = datetime.now().year if datetime.now().month >= 9 else datetime.now().year - 1
        return f"{y}/{y + 1}"

    def pick():
        a = request.values
        session = (a.get("session") or "").strip() or this_session()
        sem = a.get("semester") if a.get("semester") in ("First", "Second") else None
        if not sem:
            r = db().execute("SELECT semester FROM alloc_meta WHERE session=? ORDER BY updated_at DESC LIMIT 1",
                             (session,)).fetchone()
            sem = r[0] if r else "First"
        return session, sem

    def meta_of(session, sem):
        r = db().execute("SELECT * FROM alloc_meta WHERE session=? AND semester=?", (session, sem)).fetchone()
        if r:
            return dict(r)
        hod = db().execute("SELECT name FROM staff WHERE designation='HOD' AND active=1").fetchone() or \
            db().execute("SELECT full_name AS name FROM users WHERE role='hod' ORDER BY id LIMIT 1").fetchone()
        return {"session": session, "semester": sem, "status": "DRAFT", "ref": "", "notice": DEFAULT_NOTICE,
                "hod_name": hod["name"] if hod else "", "published_at": None, "updated_at": None, "new": True}

    def save_meta(m):
        db().execute("INSERT INTO alloc_meta(session, semester, status, ref, notice, hod_name, published_at, updated_at)"
                     " VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(session, semester) DO UPDATE SET status=excluded.status,"
                     " ref=excluded.ref, notice=excluded.notice, hod_name=excluded.hod_name,"
                     " published_at=excluded.published_at, updated_at=excluded.updated_at",
                     (m["session"], m["semester"], m.get("status", "DRAFT"), m.get("ref", ""),
                      m.get("notice") or DEFAULT_NOTICE, m.get("hod_name", ""), m.get("published_at"), now()))

    def items_of(session, sem):
        return [dict(r) for r in db().execute(
            "SELECT a.*, s.name AS staff_name, s.designation, s.user_id FROM allocations a JOIN staff s"
            " ON s.id=a.staff_id WHERE a.session=? AND a.semester=? ORDER BY s.pos, s.id, a.pos, a.id",
            (session, sem))]

    def staff_rows():
        return db().execute("SELECT s.*, u.full_name AS user_name, u.username FROM staff s LEFT JOIN users u"
                            " ON u.id=s.user_id ORDER BY s.active DESC, s.pos, s.id").fetchall()

    def staff_id_for(name, designation=""):
        name = " ".join(name.split())
        r = db().execute("SELECT id FROM staff WHERE LOWER(name)=LOWER(?)", (name,)).fetchone()
        if r:
            if designation:
                db().execute("UPDATE staff SET designation=? WHERE id=?", (designation, r["id"]))
            return r["id"]
        pos = (db().execute("SELECT MAX(pos) FROM staff").fetchone()[0] or 0) + 1
        sid = db().execute("INSERT INTO staff(name, designation, user_id, pos, created_at) VALUES(?,?,?,?,?)",
                           (name, designation, None, pos, now())).lastrowid
        auto_link()
        return sid

    A.alloc_staff_id_for = staff_id_for

    def auto_link():
        """v4.3: link every name on the Lecturers list to the app account whose FULL NAME (My Account) is that person,
        so each lecturer sees their own allocated courses without the HOD linking them. A link the HOD set by hand
        is kept. When two accounts fit a name equally, nothing is guessed — the HOD / Examiner / Admin are asked.
        Returns the list of names that need a decision."""
        con = db()
        users = con.execute("SELECT id, full_name, role FROM users WHERE full_name<>''").fetchall()
        doubt = []
        for st in con.execute("SELECT id, name, user_id, link_manual FROM staff").fetchall():
            if st["link_manual"]:
                continue
            sc = sorted(((name_score(u["full_name"], st["name"]), u["id"]) for u in users), reverse=True)
            sc = [x for x in sc if x[0] > 0]
            best = sc[0] if sc else None
            if best and len(sc) > 1 and abs(sc[1][0] - best[0]) < 1e-9:
                doubt.append({"staff_id": st["id"], "name": st["name"],
                              "users": [u for x in sc if abs(x[0] - best[0]) < 1e-9 for u in users if u["id"] == x[1]]})
                if st["user_id"]:                     # never guess: no link until the HOD / Admin decides
                    con.execute("UPDATE staff SET user_id=NULL WHERE id=?", (st["id"],))
                continue
            uid = best[1] if best else None
            if uid != st["user_id"]:
                con.execute("UPDATE staff SET user_id=? WHERE id=?", (uid, st["id"]))
        return doubt

    A.auto_link = auto_link

    def link_doubts():
        u = A.current_user()
        if not u or u["role"] not in EDITORS:
            return []
        try:
            d = auto_link()
            db().commit()
            return d
        except Exception:                                  # noqa: BLE001 - never break a page
            return []

    app.add_template_global(link_doubts, "link_doubts")

    def my_staff_ids(u):
        return [r["id"] for r in db().execute("SELECT id FROM staff WHERE user_id=?", (u["id"],))]

    A.alloc_my_courses = lambda u: [dict(r) for r in db().execute(
        "SELECT a.*, m.session AS sess FROM allocations a JOIN alloc_meta m ON m.session=a.session"
        " AND m.semester=a.semester JOIN staff s ON s.id=a.staff_id"
        " WHERE s.user_id=? AND m.status='PUBLISHED' ORDER BY a.session DESC, a.semester DESC, a.pos",
        (u["id"],))]

    def sessions_known(cur):
        ss = {r[0] for r in db().execute("SELECT DISTINCT session FROM alloc_meta")}
        ss |= {r[0] for r in db().execute("SELECT DISTINCT session FROM sheets")}
        ss.add(cur)
        try:
            y = int(cur[:4])
            ss |= {f"{y + 1}/{y + 2}", f"{y - 1}/{y}"}
        except ValueError:
            pass
        return sorted(ss, reverse=True)

    # ------------------------------------------------- v3.9.4: step by step ----
    def prac_set():
        """{(code, class)} of the curriculum courses that have a practical."""
        return {(r["code"], ckey(r["cls"])) for r in db().execute("SELECT code, cls FROM curriculum WHERE practical=1")}

    def alloc_index(items):
        """{(code, class): {'th': [allocations], 'pr': [...], 'combined': [...]}}."""
        idx = {}
        for a in items:
            codes = [norm_code(x) for x in re.split(r"\s*&\s*", a["code"] or "") if x.strip()]
            clss = [ckey(x) for x in re.split(r"\s*&\s*", a["cls"] or "") if x.strip()] or [""]
            combined = len(codes) > 1 or len(clss) > 1
            for c in codes:
                for cl in clss:
                    e = idx.setdefault((c, cl), {"th": [], "pr": [], "combined": []})
                    e["combined" if combined else ("pr" if a["practical"] else "th")].append(a)
        return idx

    def step_plan(session, sem):
        """The semester's classes in order (ND I -> ND II -> HND I -> HND II, then any other class) with their
        curriculum courses and who teaches each one."""
        items = items_of(session, sem)
        idx = alloc_index(items)
        cur = [dict(r) for r in db().execute("SELECT * FROM curriculum WHERE semester=? ORDER BY code", (sem,))]
        by = {}
        for r in cur:
            r["cl"] = ckey(r["cls"])
            by.setdefault(SERVICE if is_service(r) else r["cl"], []).append(r)
        by.setdefault(SERVICE, [])                     # v4.2: always offered — add service courses before or after
        order = [c for c in STEP_CLASSES if c in by] + sorted((c for c in by if c not in STEP_CLASSES + [SERVICE]),
                                                            key=class_key) + [SERVICE]
        steps = []
        for cl in order:
            rows = []
            for r in sorted(by[cl], key=lambda x: (class_key(x["cls"]), x["code"])):
                e = idx.get((norm_code(r["code"]), r["cl"]), {"th": [], "pr": [], "combined": []})
                gns = r["code"].startswith("GNS")
                done = bool(e["th"] or e["combined"])
                rows.append(dict(r, th=e["th"], pr=e["pr"], combined=e["combined"], done=done, optional=gns,
                                 th_id=e["th"][0]["staff_id"] if e["th"] else None,
                                 pr_id=e["pr"][0]["staff_id"] if e["pr"] else None))
            need = [x for x in rows if not x["optional"]]
            steps.append({"cls": cl, "label": "🤝 Service courses" if cl == SERVICE else short_cls(cl), "rows": rows,
                          "n": len(need), "done": sum(1 for x in need if x["done"]), "main": cl in STEP_CLASSES,
                          "service": cl == SERVICE})
        for st in steps:
            st["complete"] = (st["n"] > 0 and st["done"] == st["n"]) or (st["service"] and not st["rows"])
        load = {}
        for a in items:
            l = load.setdefault(a["staff_id"], {"name": a["staff_name"], "n": 0, "ch": 0, "cu": 0})
            l["n"] += 1
            l["ch"] += a["ch"] or 0
            l["cu"] += a["cu"] or 0
        return steps, sorted(load.values(), key=lambda x: -x["ch"])

    def also_practical(u):
        """v3.9.4: courses of a lecturer that have a practical with no separate practical lecturer —
        the lecturer takes the practical too (published allocations)."""
        mine = [a for a in A.alloc_my_courses(u) if not a["practical"] and "&" not in a["code"]]
        if not mine:
            return []
        ps = prac_set()
        out = []
        for a in mine:
            if (norm_code(a["code"]), ckey(a["cls"])) not in ps:
                continue
            other = db().execute("SELECT COUNT(*) FROM allocations WHERE session=? AND semester=? AND practical=1"
                                 " AND REPLACE(code,' ','')=?", (a["session"], a["semester"],
                                                                 norm_code(a["code"]).replace(" ", ""))).fetchone()[0]
            if not other:
                out.append(a)
        return out

    A.alloc_also_practical = also_practical

    def also_prac_list():
        u = A.current_user()
        if not u:
            return []
        try:
            latest = db().execute("SELECT session, semester FROM alloc_meta WHERE status='PUBLISHED'"
                                  " ORDER BY session DESC, semester DESC LIMIT 1").fetchone()
            return [a for a in also_practical(u) if latest and (a["session"], a["semester"]) == tuple(latest)]
        except Exception:                                 # noqa: BLE001 - never break the dashboard
            return []

    app.add_template_global(also_prac_list, "also_prac_list")

    @app.route("/allocation/step", methods=["POST"])
    @A.login_required
    def allocation_step():
        need_editor()
        session, sem = pick()
        f = request.form
        cl = SERVICE if f.get("cls") == SERVICE else ckey(f.get("cls"))
        con = db()
        steps, _ = step_plan(session, sem)
        st = next((x for x in steps if x["cls"] == cl), None)
        if not st:
            flash("That class has no courses in the curriculum for this semester.", "error")
            return redirect(url_for("allocation", session=session, semester=sem, view="step"))

        def put(row, existing, sid, practical):
            if sid:
                if existing:
                    if existing[0]["staff_id"] != sid:
                        con.execute("UPDATE allocations SET staff_id=?, pos=? WHERE id=?",
                                    (sid, next_pos(sid), existing[0]["id"]))
                    return 0
                con.execute("INSERT INTO allocations(session, semester, staff_id, code, title, cls, ch, cu, practical, pos)"
                            " VALUES(?,?,?,?,?,?,?,?,?,?)", (session, sem, sid, row["code"], row["title"], row.get("cl") or cl,
                                                             row["ch"],
                                                             row["cu"], practical, next_pos(sid)))
                return 1
            for a in existing:
                con.execute("DELETE FROM allocations WHERE id=?", (a["id"],))
            return 0

        def next_pos(sid):
            return (con.execute("SELECT MAX(pos) FROM allocations WHERE session=? AND semester=? AND staff_id=?",
                                (session, sem, sid)).fetchone()[0] or 0) + 1
        n_set = 0
        for r in st["rows"]:                                  # 3.0 Nov: the P tick changes the course itself
            k = str(r["id"])
            if f"hpk_{k}" in f and isinstance(r["id"], int):
                hp = 1 if f.get(f"hp_{k}") else 0
                if hp != (1 if r["practical"] else 0):
                    con.execute("UPDATE curriculum SET practical=?, prac_manual=? WHERE id=?", (hp, hp, r["id"]))
                    r["practical"] = hp
                    log("practical changed in allocation", detail=f"{r['code']} {cl}: {'practical' if hp else 'theory only'}")
        for r in st["rows"]:
            k = str(r["id"])
            if f"th_{k}" not in f:
                continue
            th = int(f.get(f"th_{k}")) if (f.get(f"th_{k}") or "").isdigit() else None
            pr = int(f.get(f"pr_{k}")) if (f.get(f"pr_{k}") or "").isdigit() else None
            if pr and pr == th:
                pr = None                                     # the same lecturer does both: no separate line
            put(r, r["th"], th, 0)
            if r["practical"] or r["pr"]:
                put(r, r["pr"], (pr if th or pr else None) if r["practical"] else None, 1)
            n_set += 1 if th else 0
        save_meta(meta_of(session, sem))
        log("allocation step", detail=f"{session} {sem} {cl}: {n_set} course(s) with a lecturer")
        con.commit()
        steps, _ = step_plan(session, sem)
        st = next(x for x in steps if x["cls"] == cl)
        left = st["n"] - st["done"]
        if left:
            flash(f"{st['label']} saved — {left} course(s) still have no lecturer.", "warn")
        else:
            flash(f"✓ {st['label']} {sem} Semester is complete.", "ok")
        go = cl
        if f.get("go") == "next":
            i = [x["cls"] for x in steps].index(cl)
            nxt = next((x for x in steps[i + 1:] if not x["complete"]), None) or \
                next((x for x in steps if not x["complete"]), None)
            if nxt:
                go = nxt["cls"]
            else:
                flash(f"🎉 Every class of the {sem} Semester has its lecturers. Do we teach any course to another department"
                      " this semester? Add it under “🤝 Service courses”. Then check “By lecturer” and Publish.", "ok")
                go = SERVICE
        return redirect(url_for("allocation", session=session, semester=sem, view="step", cls=go))

    # ----------------------------------------------------------- page ---------
    @app.route("/allocation")
    @A.login_required
    def allocation():
        u = A.current_user()
        session, sem = pick()
        meta = meta_of(session, sem)
        items = items_of(session, sem)
        view = request.args.get("view") or ("step" if is_editor(u) else "mine")
        if view == "step" and not is_editor(u):
            view = "mine"
        steps, load, cur_step = [], [], None
        if view == "step":
            steps, load = step_plan(session, sem)
            want = SERVICE if request.args.get("cls") == SERVICE else ckey(request.args.get("cls") or "")
            cur_step = next((x for x in steps if x["cls"] == want), None) or \
                next((x for x in steps if not x["complete"]), None) or (steps[0] if steps else None)
        visible = is_editor(u) or meta["status"] == "PUBLISHED"
        cur = {f"{r['code']}|{r['cls']}": dict(r) for r in db().execute(
            "SELECT * FROM curriculum WHERE semester IN (?, '') ORDER BY cls, code", (sem,))}
        mine = [a for a in items if a["staff_id"] in my_staff_ids(u)] if visible else []
        ps = prac_set() if mine else set()
        for a in mine:
            if not a["practical"] and (norm_code(a["code"]), ckey(a["cls"])) in ps:
                a["also_prac"] = not any(b["practical"] and norm_code(b["code"]) == norm_code(a["code"]) for b in items)
            m = A.cur_match(a["code"], a["cls"], a["title"]) if hasattr(A, "cur_match") else None
            a["cid"] = m["id"] if m and not a["code"].startswith("GNS") and "&" not in a["code"] else None
            if m:                                   # v4.0: the curriculum figures shown on the card
                mk = m.keys()
                st = (m["status"] if "status" in mk else "") or ("G" if a["code"].startswith("GNS") else "C")
                a["cur"] = {"status": st, "l": m["l"] if "l" in mk else None, "t": m["t"] if "t" in mk else None,
                            "p": m["p"] if "p" in mk else None, "prereq": m["prereq"] if "prereq" in mk else ""}
        return render_template(
            "allocation.html", session=session, sem=sem, meta=meta, items=items if visible else [],
            groups=_groups(items) if visible else [], classes=by_class(items, prac_set()) if visible else {},
            steps=steps, load=load, step=cur_step, short_cls=short_cls,
            projects=projects_line(items) if visible else [], view=view, editor=is_editor(u), visible=visible,
            staff=staff_rows(), curriculum=list(cur.values()), mine=mine, sessions=sessions_known(session),
            n_curr=db().execute("SELECT COUNT(*) FROM curriculum").fetchone()[0], roman=ROMAN,
            classes_known=sorted({c["cls"] for c in cur.values()} | {a["cls"] for a in items}, key=class_key),
            others=db().execute("SELECT session, semester, status, (SELECT COUNT(*) FROM allocations a WHERE"
                                " a.session=m.session AND a.semester=m.semester) AS n FROM alloc_meta m"
                                " ORDER BY session DESC, semester DESC").fetchall())

    @app.route("/allocation/save", methods=["POST"])
    @A.login_required
    def allocation_save():
        need_editor()
        session, sem = pick()
        f = request.form
        meta = meta_of(session, sem)
        con = db()
        n_up = n_new = n_del = 0
        cur_msgs = []
        for a in items_of(session, sem):
            k = str(a["id"])
            if f.get(f"del_{k}"):
                con.execute("DELETE FROM allocations WHERE id=?", (a["id"],))
                n_del += 1
                continue
            if f"code_{k}" not in f:
                continue
            code = norm_code(f.get(f"code_{k}"))
            if not code:
                continue
            sid = int(f.get(f"staff_{k}") or a["staff_id"])
            title = " ".join(f.get(f"title_{k}", "").split())
            con.execute("UPDATE allocations SET staff_id=?, code=?, title=?, cls=?, ch=?, cu=?, practical=?, pos=?"
                        " WHERE id=?", (sid, code, title,
                                        norm_class(f.get(f"cls_{k}")), _num(f.get(f"ch_{k}")), _num(f.get(f"cu_{k}")),
                                        1 if f.get(f"prac_{k}") else 0, int(f.get(f"pos_{k}") or a["pos"]), a["id"]))
            n_up += 1
            # v3.6.2: a code / title corrected here is corrected in the curriculum too, and from there everywhere
            if (code != norm_code(a["code"]) or title != (a["title"] or "")) and code and title:
                cur = con.execute("SELECT * FROM curriculum WHERE REPLACE(code,' ','')=? AND cls=? AND semester=?",
                                  (norm_code(a["code"]).replace(" ", ""), a["cls"], sem)).fetchone()
                if cur:
                    twin = con.execute("SELECT id FROM curriculum WHERE REPLACE(code,' ','')=? AND cls=? AND semester=?"
                                       " AND id<>?", (code.replace(" ", ""), a["cls"], sem, cur["id"])).fetchone()
                    if twin:
                        con.execute("UPDATE allocations SET code=?, title=? WHERE id=?", (a["code"], a["title"], a["id"]))
                        cur_msgs.append(f"{code} already exists in the curriculum for {a['cls']} {sem} — {a['code']} was "
                                        f"NOT changed (two courses cannot share a code). Check it on the Curriculum page.")
                    else:
                        moved = propagate_course(con, dict(cur), {"code": code, "title": title, "cls": cur["cls"],
                                                                  "semester": cur["semester"], "cu": cur["cu"]})
                        con.execute("UPDATE curriculum SET code=?, title=? WHERE id=?", (code, title, cur["id"]))
                        cur_msgs.append(f"{a['code']} → {code} {title}: curriculum updated"
                                        + ("" if not moved else " and " + ", ".join(f"{w} ({n})" for w, n in moved.items())))
        for k in sorted({m.group(1) for m in (re.match(r"ncode_(\w+)$", x) for x in f) if m}):
            code = norm_code(f.get(f"ncode_{k}"))
            sid = f.get(f"nstaff_{k}")
            if not code or not sid:
                continue
            pos = (con.execute("SELECT MAX(pos) FROM allocations WHERE session=? AND semester=? AND staff_id=?",
                               (session, sem, int(sid))).fetchone()[0] or 0) + 1
            con.execute("INSERT INTO allocations(session, semester, staff_id, code, title, cls, ch, cu, practical, pos)"
                        " VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (session, sem, int(sid), code, " ".join(f.get(f"ntitle_{k}", "").split()),
                         norm_class(f.get(f"ncls_{k}")), _num(f.get(f"nch_{k}")), _num(f.get(f"ncu_{k}")),
                         1 if f.get(f"nprac_{k}") else 0, pos))
            n_new += 1
        meta.update(ref=" ".join(f.get("ref", meta["ref"]).split()), notice=f.get("notice", meta["notice"]).strip(),
                    hod_name=" ".join(f.get("hod_name", meta["hod_name"]).split()))
        save_meta(meta)
        log("allocation save", detail=f"{session} {sem}: {n_up} kept, {n_new} added, {n_del} removed")
        con.commit()
        flash(f"Saved: {n_new} added, {n_del} removed." + (" It is PUBLISHED — lecturers see the change now."
                                                              if meta["status"] == "PUBLISHED" else ""), "ok")
        for m in cur_msgs:
            flash("📚 " + m, "warn" if "NOT" in m else "ok")
        if cur_msgs:
            log("curriculum correction (from allocation)", detail="; ".join(cur_msgs)[:500])
            con.commit()
        return redirect(url_for("allocation", session=session, semester=sem, view="lecturer"))

    @app.route("/allocation/publish", methods=["POST"])
    @A.login_required
    def allocation_publish():
        need_editor()
        session, sem = pick()
        meta = meta_of(session, sem)
        if request.form.get("action") == "unpublish":
            meta["status"] = "DRAFT"
            flash("Taken back to draft — lecturers can no longer see or print it.", "warn")
        else:
            if not items_of(session, sem):
                flash("Nothing to publish yet.", "error")
                return redirect(url_for("allocation", session=session, semester=sem))
            meta["status"], meta["published_at"] = "PUBLISHED", now()
            flash("Published. Every lecturer can now see and print the allocation, and their own courses.", "ok")
        save_meta(meta)
        log("allocation " + meta["status"].lower(), detail=f"{session} {sem}")
        db().commit()
        return redirect(url_for("allocation", session=session, semester=sem))

    @app.route("/allocation/import", methods=["POST"])
    @A.login_required
    def allocation_import():
        need_editor()
        file = request.files.get("file")
        if not file or not file.filename.lower().endswith(".docx"):
            flash("Choose the allocation Word document (.docx).", "error")
            return redirect(url_for("allocation"))
        try:
            info = parse_allocation_docx(file.read())
        except Exception as exc:                          # noqa: BLE001
            flash(f"Could not read that document: {exc}", "error")
            return redirect(url_for("allocation"))
        session = request.form.get("session") or info["session"] or this_session()
        sem = request.form.get("semester") if request.form.get("semester") in ("First", "Second") else \
            (info["semester"] or "First")
        if not info["lecturers"]:
            flash("No lecturers / courses were found in that document.", "error")
            return redirect(url_for("allocation", session=session, semester=sem))
        con = db()
        con.execute("DELETE FROM allocations WHERE session=? AND semester=?", (session, sem))
        n = 0
        for l in info["lecturers"]:
            sid = staff_id_for(l["name"], l["designation"])
            for j, c in enumerate(l["courses"]):
                con.execute("INSERT INTO allocations(session, semester, staff_id, code, title, cls, ch, cu, practical, pos)"
                            " VALUES(?,?,?,?,?,?,?,?,?,?)", (session, sem, sid, c["code"], c["title"], c["cls"],
                                                             c["ch"], c["cu"], c["practical"], j))
                n += 1
                # teach the curriculum what it did not know
                if "&" not in c["code"]:
                    con.execute("INSERT OR IGNORE INTO curriculum(code, title, cls, semester, ch, cu, source)"
                                " VALUES(?,?,?,?,?,?,?)", (c["code"], c["title"], c["cls"], sem, c["ch"], c["cu"],
                                                           "allocation import"))
        meta = meta_of(session, sem)
        hod = next((l["name"] for l in info["lecturers"] if l["designation"] == "HOD"), None)
        if hod and not meta.get("hod_name"):
            meta["hod_name"] = hod
        save_meta(meta)
        log("allocation import", detail=f"{file.filename}: {len(info['lecturers'])} lecturers, {n} courses")
        con.commit()
        flash(f"Imported {len(info['lecturers'])} lecturers and {n} course allocations into {sem} semester {session}."
              " Check them below, correct anything, then Publish.", "ok")
        return redirect(url_for("allocation", session=session, semester=sem, view="lecturer"))

    @app.route("/allocation/copy", methods=["POST"])
    @A.login_required
    def allocation_copy():
        need_editor()
        session, sem = pick()
        src = request.form.get("from", "")
        try:
            ss, sm = src.split("|")
        except ValueError:
            flash("Choose the semester to copy from.", "error")
            return redirect(url_for("allocation", session=session, semester=sem))
        rows = items_of(ss, sm)
        con = db()
        con.execute("DELETE FROM allocations WHERE session=? AND semester=?", (session, sem))
        for a in rows:
            con.execute("INSERT INTO allocations(session, semester, staff_id, code, title, cls, ch, cu, practical, pos)"
                        " VALUES(?,?,?,?,?,?,?,?,?,?)", (session, sem, a["staff_id"], a["code"], a["title"], a["cls"],
                                                         a["ch"], a["cu"], a["practical"], a["pos"]))
        save_meta(meta_of(session, sem))
        con.commit()
        flash(f"Copied {len(rows)} allocations from {sm} semester {ss}. Change what is different, then Publish.", "ok")
        return redirect(url_for("allocation", session=session, semester=sem, view="lecturer"))

    @app.route("/allocation/export.<fmt>")
    @A.login_required
    def allocation_export(fmt):
        if fmt not in ("pdf", "docx", "xlsx"):
            abort(404)
        session, sem = pick()
        meta = meta_of(session, sem)
        if not is_editor() and meta["status"] != "PUBLISHED":
            abort(403)
        items = items_of(session, sem)
        if not items:
            flash("Nothing to export yet.", "warn")
            return redirect(url_for("allocation", session=session, semester=sem))
        inst, dept = A.setting("institution"), A.setting("department")
        if fmt == "pdf":
            buf = build_pdf(meta, items, inst, dept, A.logo_file(), prac=prac_set())
        elif fmt == "docx":
            buf = build_docx(meta, items, inst, dept, A.logo_file(), prac=prac_set())
        else:
            buf = build_xlsx(meta, items, inst, dept, prac=prac_set())
        name = f"Course_Allocation_{sem}_Semester_{session.replace('/', '-')}.{fmt}"
        return send_file(buf, as_attachment=True, download_name=name, mimetype=A.MIME[fmt])

    # ------------------------------------------------------- curriculum ------
    @app.route("/allocation/curriculum", methods=["GET", "POST"])
    @A.login_required
    def curriculum():
        need_editor()
        con = db()
        if request.method == "POST":
            f = request.form
            act = f.get("action")
            if act == "upload":                          # v3.6: ND and HND (or more files) in one upload
                files = [x for x in request.files.getlist("file") if x and x.filename]
                if not files:
                    flash("Choose the curriculum file(s) — you can pick the ND and the HND PDF together.", "error")
                    return redirect(url_for("curriculum"))
                cls_default = norm_class(f.get("cls") or "")
                sem_default = f.get("semester") if f.get("semester") in ("First", "Second") else ""
                for file in files:
                    data = file.read()
                    if file.filename.lower().endswith(".pdf") and hasattr(A, "cur_import_pdf"):
                        try:
                            info, n_new, n_upd, no_spec = A.cur_import_pdf(file.filename, data)
                            by = {}
                            for c in info["courses"]:
                                by[(c["cls"], c["semester"])] = by.get((c["cls"], c["semester"]), 0) + 1
                            parts = ", ".join(f"{k[0].replace(' Civil', '')} {k[1]} {v}" for k, v in
                                              sorted(by.items(), key=lambda kv: (class_key(kv[0][0]), kv[0][1] != "First")))
                            flash(f"{file.filename}: {info['programme']} — table found on page {info['table_page']}"
                                  f" (automatically), {len(info['courses'])} courses ({n_new} new, {n_upd} updated)"
                                  f" → {parts}."
                                  + (f" No specification pages for: {', '.join(no_spec)} — link them below." if no_spec else ""),
                                  "ok")
                            continue
                        except ValueError:
                            pass
                    try:
                        found = parse_curriculum(curriculum_blocks(file.filename, data))
                    except Exception as exc:              # noqa: BLE001
                        flash(f"Could not read {file.filename}: {exc}", "error")
                        continue
                    n = 0
                    for c in found:
                        cl = c["cls"] or cls_default
                        sm = c["semester"] or sem_default
                        con.execute("INSERT INTO curriculum(code, title, cls, semester, ch, cu, source) VALUES(?,?,?,?,?,?,?)"
                                    " ON CONFLICT(code, cls, semester) DO UPDATE SET title=excluded.title,"
                                    " ch=COALESCE(excluded.ch, ch), cu=COALESCE(excluded.cu, cu)",
                                    (c["code"], c["title"], cl, sm, c["ch"], c["cu"], file.filename))
                        n += 1
                    log("curriculum upload", detail=f"{file.filename}: {n} courses")
                    flash(f"{file.filename}: {n} course(s) read." if n else
                          f"{file.filename}: no courses were found — the file needs a table with Course Code and Course Title.",
                          "ok" if n else "error")
            elif act == "add_service":                   # v4.2: a course taught to another department
                code = norm_code(f.get("s_code"))
                dept = " ".join((f.get("s_dept") or "").split())[:60]
                lvl = f.get("s_level") if f.get("s_level") in ("ND 1", "ND 2", "HND 1", "HND 2") else ""
                sm = f.get("s_sem") if f.get("s_sem") in ("First", "Second") else ""
                if not (CODE_RE.search(code) and dept and lvl and sm):
                    flash("Give the course code, the department, the class and the semester of the service course.", "error")
                elif "civil" in dept.lower():
                    flash("That is our own department — add it to the curriculum table instead.", "warn")
                else:
                    cls_ = f"{lvl} {dept}"
                    con.execute("INSERT INTO curriculum(code, title, cls, semester, ch, cu, source, service, dept, practical,"
                                " status) VALUES(?,?,?,?,?,?,'service',1,?,?,'C') ON CONFLICT(code, cls, semester) DO UPDATE"
                                " SET title=excluded.title, ch=excluded.ch, cu=excluded.cu, service=1, dept=excluded.dept,"
                                " practical=excluded.practical",
                                (code, " ".join((f.get("s_title") or "").split()), cls_, sm, _num(f.get("s_ch")),
                                 _num(f.get("s_cu")), dept, 1 if f.get("s_prac") else 0))
                    log("service course added", detail=f"{code} for {cls_} {sm}")
                    flash(f"🤝 {code} added as a service course to {dept} ({lvl.replace(' 1', ' I').replace(' 2', ' II')}),"
                          f" {sm} Semester. It stays in the curriculum every session until you change or delete it, and"
                          " appears under “🤝 Service courses” in Course Allocation.", "ok")
            elif act == "add_local":                     # 3.0 Nov: a local content course (not in the NBTE curriculum)
                code = norm_code(f.get("lc_code"))
                title = " ".join((f.get("lc_title") or "").split())
                cls_ = norm_class(f.get("lc_cls"))
                sm = f.get("lc_sem") if f.get("lc_sem") in ("First", "Second") else ""
                st = f.get("lc_st") if f.get("lc_st") in ("C", "E", "G") else "C"
                if not (CODE_RE.search(code) and title and cls_ and sm):
                    flash("Give the code, title, class and semester of the local content course.", "error")
                elif con.execute("SELECT 1 FROM curriculum WHERE code=? AND cls=? AND semester=?", (code, cls_, sm)).fetchone():
                    flash(f"{code} is already in {cls_} {sm} Semester: change it in the table below.", "warn")
                else:
                    prac = 1 if f.get("lc_prac") else 0
                    con.execute("INSERT INTO curriculum(code, title, cls, semester, ch, cu, source, status, practical,"
                                " prac_manual, orig_code, orig_title) VALUES(?,?,?,?,?,?,'local content',?,?,?,?,?)",
                                (code, title, cls_, sm, _num(f.get("lc_ch")), _num(f.get("lc_cu")), st, prac, prac,
                                 code, title))
                    log("local content course added", detail=f"{code} {title} for {cls_} {sm}")
                    flash(f"➕ {code} {title} added to {cls_}, {sm} Semester, as a local content course. It can be"
                          " allocated now.", "ok")
                back = f.get("back") or ""
                con.commit()
                if back.startswith("/"):
                    return redirect(back)
            elif act == "del_service" and (f.get("sid") or "").isdigit():
                r = con.execute("SELECT * FROM curriculum WHERE id=?", (int(f["sid"]),)).fetchone()
                if r and is_service(dict(r)):
                    con.execute("DELETE FROM curriculum WHERE id=?", (r["id"],))
                    log("service course deleted", detail=f"{r['code']} {r['cls']} {r['semester']}")
                    flash(f"🗑 Service course {r['code']} ({r['cls']}) removed from the {r['semester']} Semester."
                          " Allocations already made are kept.", "ok")
            elif act == "save":
                changed = {}
                for r in con.execute("SELECT * FROM curriculum").fetchall():
                    k = str(r["id"])
                    if f.get(f"del_{k}"):
                        con.execute("DELETE FROM curriculum WHERE id=?", (r["id"],))
                    elif f"code_{k}" in f:
                        key = (norm_code(f.get(f"code_{k}")), norm_class(f.get(f"cls_{k}")), f.get(f"sem_{k}", ""))
                        clash = con.execute("SELECT id, source FROM curriculum WHERE code=? AND cls=? AND semester=?"
                                            " AND id<>?", (*key, r["id"])).fetchone()
                        if clash and clash["source"] in ("allocation import", "typed"):
                            con.execute("DELETE FROM curriculum WHERE id=?", (clash["id"],))   # merge the duplicate
                        elif clash:
                            flash(f"{key[0]} already exists in {key[1]} {key[2]} — not changed.", "warn")
                            continue
                        p_ = _num(f.get(f"p_{k}"))
                        # v3.5: the Practical tick box decides; a changed tick is remembered over re-uploads
                        ticked = 1 if f.get(f"prac_{k}") else 0
                        manual = r["prac_manual"] if "prac_manual" in r.keys() else None
                        if f"pk_{k}" not in f:                       # older page without the tick box
                            ticked, prac = r["practical"], 1 if (p_ or r["practical"]) else 0
                        elif ticked != (r["practical"] or 0):
                            prac = manual = ticked
                        elif p_ != r["p"] and manual is None:
                            prac = 1 if p_ else 0
                        else:
                            prac = ticked
                        new_c = {"code": key[0], "title": " ".join(f.get(f"title_{k}", "").split()), "cls": key[1],
                                 "semester": key[2], "cu": _num(f.get(f"cu_{k}"))}
                        for where, n in propagate_course(con, dict(r), new_c).items():
                            changed[where] = changed.get(where, 0) + n
                        con.execute("UPDATE curriculum SET code=?, title=?, cls=?, semester=?, ch=?, cu=?, l=?, t=?, p=?,"
                                    " prereq=?, spec_code=?, practical=?, prac_manual=? WHERE id=?",
                                    (*key[:1], " ".join(f.get(f"title_{k}", "").split()), key[1], key[2],
                                     _num(f.get(f"ch_{k}")), _num(f.get(f"cu_{k}")), _num(f.get(f"l_{k}")),
                                     _num(f.get(f"t_{k}")), p_, " ".join(f.get(f"pre_{k}", "").split()),
                                     norm_code(f.get(f"spec_{k}", "")).strip(), prac, manual, r["id"]))
                        if f.get(f"st_{k}") in ("C", "E", "G"):          # v3.7: course status
                            con.execute("UPDATE curriculum SET status=? WHERE id=?", (f.get(f"st_{k}"), r["id"]))
                if norm_code(f.get("new_code")):
                    con.execute("INSERT OR REPLACE INTO curriculum(code, title, cls, semester, ch, cu, source)"
                                " VALUES(?,?,?,?,?,?,'typed')", (norm_code(f.get("new_code")),
                                                                 " ".join(f.get("new_title", "").split()),
                                                                 norm_class(f.get("new_cls")), f.get("new_sem", ""),
                                                                 _num(f.get("new_ch")), _num(f.get("new_cu"))))
                flash("Curriculum saved." + (" Corrections applied at once to: " + ", ".join(
                    f"{w} ({n})" for w, n in changed.items()) + " — approved results are locked and kept as they are."
                    if changed else ""), "ok")
                if changed:
                    log("curriculum correction", detail="; ".join(f"{w} {n}" for w, n in changed.items()))
            con.commit()
            if (f.get("back") or "").startswith("/"):
                return redirect(f.get("back"))
            return redirect(url_for("curriculum", sem=f.get("sem_view") or request.args.get("sem") or None))
        # v3.9.4: one semester at a time — First Semester shows ND I, ND II, HND I and HND II together
        from flask import session as fs
        sem = request.args.get("sem") if request.args.get("sem") in ("First", "Second") else fs.get("cur_sem") or "First"
        fs["cur_sem"] = sem
        counts = {r[0]: r[1] for r in con.execute("SELECT semester, COUNT(*) FROM curriculum GROUP BY semester")}
        rows = [dict(r) for r in con.execute("SELECT * FROM curriculum WHERE semester=? OR semester=''"
                                             " ORDER BY cls, code", (sem,))]
        rows = sorted(rows, key=lambda r: (class_key(r["cls"]), r["semester"] == "", r["code"]))
        for r in rows:
            th, pr = A.cur_pages(r, "") if hasattr(A, "cur_pages") else ([], [])
            r["n_th"], r["n_pr"] = len(th), len(pr)
        sugg = A.cur_suggestions(rows) if hasattr(A, "cur_suggestions") else {}      # v3.6
        for r in rows:
            if r["id"] in sugg:
                r["suggest"], r["sugg_score"], r["sugg_title"] = sugg[r["id"]]
        all_cls = [x[0] for x in con.execute("SELECT DISTINCT cls FROM curriculum")]
        svc_levels = []                                   # v4.2: service courses by class, ND I ... HND II
        for lv, lab in (("ND 1", "ND I"), ("ND 2", "ND II"), ("HND 1", "HND I"), ("HND 2", "HND II")):
            svc_levels.append({"lv": lv, "label": lab, "rows": [r for r in rows if is_service(r) and r["semester"] == sem
                                                                and re.match(rf"^{lv}\b", norm_class(r["cls"]))]})
        svc_other = [r for r in rows if is_service(r) and r["semester"] == sem
                     and not re.match(r"^(HND|ND) [12]\b", norm_class(r["cls"]))]
        known_depts = sorted({r[0] for r in con.execute("SELECT DISTINCT dept FROM curriculum WHERE dept<>''")} | set(DEPARTMENTS))
        return render_template("alloc_curriculum.html", rows=rows, sem=sem, counts=counts, depts=known_depts,
                               svc_levels=svc_levels, svc_other=svc_other,
                               n_service=sum(1 for r in rows if is_service(r)),
                               n_all=sum(counts.values()),
                               classes=sorted({r["cls"] for r in rows}, key=class_key),
                               all_classes=sorted(set(all_cls), key=class_key),
                               docs=list(A.cur_docs().values()) if hasattr(A, "cur_docs") else [],
                               specs=A.cur_spec_choices() if hasattr(A, "cur_spec_choices") else {},
                               n_sugg=len(sugg))

    # ----------------------------------------------------------- staff -------
    @app.route("/allocation/staff", methods=["GET", "POST"])
    @A.login_required
    def staff_page():
        need_editor()
        con = db()
        if request.method == "POST":
            f = request.form
            act = f.get("action")
            if act == "upload":
                file = request.files.get("file")
                names = names_from(file.filename, file.read()) if file and file.filename else []
                for nm in names:
                    m = re.match(r"^(.*?)\s*[-,(]*\s*\b(HOD|Examiner|Coordinator)\)?$", nm, re.I)
                    if m and m.group(1):
                        staff_id_for(m.group(1), "HOD" if m.group(2).upper() == "HOD" else m.group(2).title())
                    else:
                        staff_id_for(nm)
                flash(f"{len(names)} name(s) read." if names else
                      "No names found — each name should start with a title such as Engr., Mr., Mrs. or Dr.",
                      "ok" if names else "error")
            elif act == "save" and f.get("delete_one", "").isdigit():      # v3.9.6: delete one lecturer
                sid = int(f.get("delete_one"))
                r = con.execute("SELECT name FROM staff WHERE id=?", (sid,)).fetchone()
                if r:
                    n = con.execute("DELETE FROM allocations WHERE staff_id=?", (sid,)).rowcount
                    try:
                        con.execute("DELETE FROM proj_supervisors WHERE staff_id=?", (sid,))
                    except Exception:                     # noqa: BLE001 - project tables not set up
                        pass
                    con.execute("DELETE FROM staff WHERE id=?", (sid,))
                    log("lecturer deleted", detail=f"{r['name']} ({n} allocation(s) removed)")
                    flash(f"🗑 {r['name']} deleted" + (f" — {n} allocation(s) removed; those courses are now free to "
                                                         "allocate again." if n else "."), "ok")
            elif act == "save":
                for r in con.execute("SELECT id FROM staff").fetchall():
                    k = str(r["id"])
                    if f.get(f"del_{k}"):
                        used = con.execute("SELECT COUNT(*) FROM allocations WHERE staff_id=?", (r["id"],)).fetchone()[0]
                        if used:
                            con.execute("UPDATE staff SET active=0 WHERE id=?", (r["id"],))
                        else:
                            con.execute("DELETE FROM staff WHERE id=?", (r["id"],))
                        continue
                    if f"name_{k}" in f:
                        old = con.execute("SELECT user_id, link_manual FROM staff WHERE id=?", (r["id"],)).fetchone()
                        sel = f.get(f"user_{k}") or ""
                        if sel == "auto":                     # back to automatic (from the full name)
                            uid, manual = old["user_id"], 0
                        else:
                            uid = int(sel) if sel.isdigit() else None
                            manual = 1 if (uid != old["user_id"] or old["link_manual"]) else 0
                        try:
                            con.execute("UPDATE staff SET name=?, designation=?, user_id=?, active=?, pos=?, link_manual=?"
                                        " WHERE id=?",
                                        (" ".join(f.get(f"name_{k}", "").split()), f.get(f"des_{k}", "").strip(), uid,
                                         1 if f.get(f"active_{k}") else 0, _num(f.get(f"pos_{k}")) or 0, manual, r["id"]))
                        except Exception:                 # noqa: BLE001 - duplicate name
                            flash("Two lecturers cannot have exactly the same name.", "warn")
                for line in (f.get("new_names") or "").splitlines():
                    if line.strip():
                        staff_id_for(line.strip())
                flash("Lecturers list saved.", "ok")
            elif act == "decide" and (f.get("staff_id") or "").isdigit():
                uid = f.get("user_id")
                con.execute("UPDATE staff SET user_id=?, link_manual=1 WHERE id=?",
                            (int(uid) if (uid or "").isdigit() else None, int(f["staff_id"])))
                flash("Thank you — that lecturer now sees their own courses.", "ok")
            auto_link()
            con.commit()
            return redirect(url_for("staff_page"))
        return render_template("alloc_staff.html", rows=staff_rows(),
                               users=con.execute("SELECT id, full_name, username, role FROM users"
                                        + ("" if A.current_user()["role"] == "admin" else " WHERE role<>'admin'") + " ORDER BY full_name").fetchall(),
                               used={r[0]: r[1] for r in con.execute("SELECT staff_id, COUNT(*) FROM allocations GROUP BY staff_id")})
