"""Curriculum reader (v3.4): NBTE curriculum PDF -> course table + course-specification pages.

The starting point is found automatically (never a fixed page): the first page whose text has a
'Curriculum Table' heading AND real course rows (code, title, L T P CU CH). The contents page,
which only names it, is skipped. Course specifications are found page by page from their
'Course Code:' and 'Course Specification: Theoretical / Practical Content' headings.
"""
import io
import re

CODE = re.compile(r"^\s*([A-Z]{3})\s?(\d{3})\s+(.*)$")
YEAR_RE = re.compile(r"\bYEAR\s+(ONE|TWO|THREE|I{1,3}|1|2|3)\b", re.I)
SEM_RE = re.compile(r"\bSEMESTER\s+(ONE|TWO|I{1,2}|1|2)\b|\b(FIRST|SECOND)\s+SEMESTER\b", re.I)
SPEC_RE = re.compile(r"Course\s+Specification\s*:\s*(Theoretical|Practical)", re.I)
WORDN = {"ONE": 1, "TWO": 2, "THREE": 3, "I": 1, "II": 2, "III": 3, "1": 1, "2": 2, "3": 3, "FIRST": 1, "SECOND": 2}


def page_texts_slow(data, only=None):
    """Every page (or the pages in `only`, 0-based) in layout mode: the columns of the course table stay apart."""
    import pdfplumber
    out = {}
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for k, p in enumerate(pdf.pages):
            if only is not None and k not in only:
                continue
            try:
                out[k] = p.extract_text(layout=True) or ""
            except Exception:                              # noqa: BLE001
                out[k] = p.extract_text() or ""
    return [out[k] for k in sorted(out)] if only is None else out


_CACHE = {}


def page_texts(data):
    """3.0 Dec speed: a curriculum PDF of 170 to 230 pages is read in about half a second (it took 8 to 20).
    All pages are read with the quick reader; only the course table pages (a few) are read again in layout mode,
    which keeps its columns apart. The reading is kept, so checking and saving the same file reads it once."""
    import hashlib
    key = hashlib.sha1(data).hexdigest()
    if key in _CACHE:
        return list(_CACHE[key])
    try:
        import pypdfium2
        pdf = pypdfium2.PdfDocument(data)
        texts = []
        for i in range(len(pdf)):
            pg = pdf[i]
            tp = pg.get_textpage()
            texts.append((tp.get_text_range() or "").replace("\r\n", "\n").replace("\r", "\n"))
            tp.close()
            pg.close()
        pdf.close()
        start = find_table_start(texts)
        if start is None:
            raise ValueError("no table found by the quick reader")
        pages, k = set(), start
        while k < len(texts) and k < start + 25:
            if k > start and (SPEC_RE.search(texts[k]) or re.search(r"Course\s+Code\s*:", texts[k], re.I)):
                break
            pages.add(k)
            k += 1
        for k, t in page_texts_slow(data, pages).items():
            texts[k] = t
    except Exception:                                      # noqa: BLE001 - pypdfium2 missing, odd file: the old way
        texts = page_texts_slow(data)
    if len(_CACHE) > 6:
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[key] = list(texts)
    return texts


def programme_of(texts):
    head = " ".join(texts[:6]).upper()
    if re.search(r"HIGHER\s+NATIONAL\s+DIPLOMA|\bHND\b", head):
        return "HND"
    return "ND"


def parse_row(line):
    """'CEC 101  Structural Mechanics  1 10  2 2  ‘O’ Level Physics' -> dict or None."""
    m = CODE.match(line)
    if not m:
        return None
    code = f"{m.group(1)} {m.group(2)}"
    rest = m.group(3)
    toks = rest.split()
    title, i = [], 0
    while i < len(toks) and not re.fullmatch(r"\d{1,3}", toks[i]):
        title.append(toks[i])
        i += 1
    digits = []
    while i < len(toks) and len(digits) < 5 and re.fullmatch(r"\d{1,3}", toks[i]):
        tk = toks[i]
        need = 5 - len(digits)
        if len(tk) > 1 and len(tk) <= need:              # '03' = T 0, P 3 (columns run together)
            digits += [int(c) for c in tk]
        else:
            digits.append(int(tk))
        i += 1
    if len(digits) < 4 or not title:
        return None
    if len(digits) == 4:                                 # an empty column (e.g. no T)
        digits.insert(1, 0)
    L, T, P, CU, CH = digits[:5]
    return {"code": code, "title": " ".join(title).strip(" -"), "l": L, "t": T, "p": P, "cu": CU, "ch": CH,
            "prereq": " ".join(toks[i:]).strip()}


def find_table_start(texts):
    for k, t in enumerate(texts):
        heads = re.findall(r"curriculum\s+table.*", t, re.I)
        if heads and not all(re.search(r"\.{6,}|…{3,}", h) for h in heads):      # contents page: dot leaders
            if sum(1 for ln in t.splitlines() if parse_row(ln)) >= 3:
                return k
    for k, t in enumerate(texts):                        # no heading: the first page with many course rows
        if sum(1 for ln in t.splitlines() if parse_row(ln)) >= 6:
            return k
    return None


def parse(data, texts=None):
    texts = texts if texts is not None else page_texts(data)
    prog = programme_of(texts)
    start = find_table_start(texts)
    if start is None:
        raise ValueError("no curriculum table was found in this file")
    courses, year, sem, k = [], 1, 1, start
    end = start
    last = None
    while k < len(texts):
        t = texts[k]
        if k > start and (SPEC_RE.search(t) or re.search(r"Course\s+Code\s*:", t, re.I)):
            break
        n_rows = 0
        for ln in t.splitlines():
            ym = YEAR_RE.search(ln)
            if ym and not CODE.match(ln):
                year = WORDN.get(ym.group(1).upper(), year)
            sm = SEM_RE.search(ln)
            if sm and not CODE.match(ln):
                sem = WORDN.get((sm.group(1) or sm.group(2)).upper(), sem)
            r = parse_row(ln)
            if r:
                r.update(cls=f"{prog} {year} Civil", semester="First" if sem == 1 else "Second", page=k + 1)
                courses.append(r)
                last = r
                n_rows += 1
            elif last and re.fullmatch(r"\s{6,}[A-Za-z][A-Za-z &,/()-]{2,40}\s*", ln) and "TOTAL" not in ln.upper():
                last["title"] = (last["title"] + " " + ln.strip()).strip()      # title wrapped onto next line
            elif "TOTAL" in ln.upper():
                last = None
        end = k
        k += 1
        if n_rows == 0 and k > start + 1:
            break
    specs = find_specs(texts, end + 1)
    for c in courses:
        sp = specs.get(c["code"]) or {}
        c["theory_pages"] = sp.get("Theoretical", [])
        c["practical_pages"] = sp.get("Practical", [])
        c["practical"] = 1 if (c["p"] or c["practical_pages"]) else 0
    extra = {code: v for code, v in specs.items() if code not in {c["code"] for c in courses}}
    return {"programme": prog, "table_page": start + 1, "table_end": end + 1, "courses": courses,
            "pages": len(texts), "spec_only": extra, "texts": texts}


def find_specs(texts, from_page=0):
    """{code: {'Theoretical': [page numbers], 'Practical': [...]}} — continuation pages follow the last heading."""
    out, cur_code, cur_kind = {}, None, None
    for k in range(from_page, len(texts)):
        t = texts[k]
        code = None
        for m in re.finditer(r"Course\s+Code\s*:", t, re.I):
            seg = t[m.end(): m.end() + 160]
            lm = re.search(r"\b([A-Z]{3})\b", seg)
            if lm:
                dm = re.search(r"(?<![\d-])(\d{3})(?![\d-])", seg[lm.end():])
                if dm:
                    code = f"{lm.group(1)} {dm.group(1)}"
                    break
        km = SPEC_RE.search(t)
        if code:
            cur_code = code
        if km:
            cur_kind = km.group(1).capitalize()
        if cur_code and cur_kind and (code or km or cur_code):
            lst = out.setdefault(cur_code, {}).setdefault(cur_kind, [])
            if k + 1 not in lst:
                lst.append(k + 1)
    return out


def extract_pages(data, pages, cover=None):
    """New PDF: optional cover (PDF bytes) + the original pages (1-based)."""
    from pypdf import PdfReader, PdfWriter
    src = PdfReader(io.BytesIO(data))
    w = PdfWriter()
    if cover:
        for p in PdfReader(io.BytesIO(cover)).pages:
            w.add_page(p)
    for n in pages:
        if 1 <= n <= len(src.pages):
            w.add_page(src.pages[n - 1])
    buf = io.BytesIO()
    w.write(buf)
    buf.seek(0)
    return buf


STOPW = {"in", "of", "and", "the", "for", "to", "a", "an", "&"}


def spec_title(text):
    """Course title written on a Course Specification page: 'Course: Engineers in Society Course Code: ...'.
    Returns the candidates (the Course: field and the heading above PROGRAMME:)."""
    t = " ".join((text or "").split())
    out = []
    m = re.search(r"\bCourse\s*(?:Title)?\s*:\s*(.+?)\s+Course\s+Code", t, re.I)
    if m:
        out.append(m.group(1))
    m = re.search(r"^(.{3,140}?)\s+PROGRAMME\s*:", t, re.I)
    if m:
        out.append(re.sub(r"^\d{1,3}\s+", "", m.group(1)))        # the page number printed above the heading
    m = re.search(r"Contact\s+Hours\s*:\s*([A-Z][A-Z ]{3,40}?)\s+\d", t)      # title run on after 'Contact Hours:'
    if m and out:
        out.append(out[0] + " " + m.group(1))
    return out


def words(s):
    w = re.findall(r"[a-z]+", (s or "").lower())
    return {x[:-1] if len(x) > 4 and x.endswith("s") else x for x in w if x not in STOPW}


def title_score(a, b):
    """0..1 — how alike two course titles are (word overlap, plural-insensitive, + spelling)."""
    wa, wb = words(a), words(b)
    if not wa or not wb:
        return 0.0
    GENERIC = {"engineering", "civil", "technology", "i", "ii", "iii", "iv", "introduction", "principle", "basic"}
    if not (wa & wb) - GENERIC:                         # only "Engineering" in common -> not the same course
        return 0.0
    cover = len(wa & wb) / len(wa)                      # share of the course's words found in the spec title
    jac = len(wa & wb) / len(wa | wb)
    import difflib
    seq = difflib.SequenceMatcher(None, " ".join(sorted(wa)), " ".join(sorted(wb))).ratio()
    return max(jac, seq * 0.9, cover * 0.95 if len(wa) >= 2 else 0)
