"""3.0 Nov: read a week-by-week course plan straight from a table in a Word, Excel or PDF file (no AI), and match a
course to the NBTE curriculum by code and title.

A week table is any table with a "Week" column and a column for what is taught: the NBTE layout (Week | General
Objective | Specific Learning Outcomes | Teacher's Activities | Resources) or a simple Week | Topic table.
Rows that continue the week above (merged cells, a page break) are joined to it.
"""
import difflib
import io
import re

_WEEK = re.compile(r"^\s*(?:wk|week|weeks)\b", re.I)


def _cell(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return "\n".join(" ".join(x.split()) for x in str(v).replace("\r", "\n").split("\n") if x.strip())


def _cols(header):
    """{'week', 'go', 'out', 'act', 'res', 'topic'} -> column index, from a header row."""
    m = {}
    for j, h in enumerate(header):
        t = " ".join(str(h or "").lower().split())
        if not t:
            continue
        if "week" not in m and _WEEK.match(t):
            m["week"] = j
        elif "act" not in m and "activit" in t:
            m["act"] = j
        elif "res" not in m and ("resource" in t or "material" in t):
            m["res"] = j
        elif "out" not in m and ("specific" in t or "learning outcome" in t or "outcome" in t):
            m["out"] = j
        elif "go" not in m and ("general objective" in t or t.startswith("objective") or "general" in t):
            m["go"] = j
        elif "topic" not in m and any(w in t for w in ("topic", "content", "subject", "lesson", "title", "description",
                                                      "what is taught", "theme")):
            m["topic"] = j
    return m


def rows_from_table(table, kind="Theory"):
    """One table (list of rows of cell values) -> plan rows. [] when it is not a week table."""
    table = [[_cell(c) for c in r] for r in table if r is not None]
    head_i, cols = None, {}
    for i, r in enumerate(table[:12]):
        c = _cols(r)
        if "week" in c and len(c) >= 2:
            head_i, cols = i, c
            break
    if head_i is None:
        return []
    if "practical" in " ".join(table[head_i]).lower():
        kind = "Practical"
    text_col = cols.get("out", cols.get("topic", cols.get("go")))
    out, cur = [], None

    def get(r, k):
        j = cols.get(k)
        return r[j] if j is not None and j < len(r) else ""
    for r in table[head_i + 1:]:
        if not any(x.strip() for x in r):
            continue
        joined = " ".join(r).strip()
        if re.fullmatch(r"(?i)practical(s)?\b.*", joined) and len(joined) < 60:   # a "PRACTICAL" heading row
            kind, cur = "Practical", None
            continue
        if _cols(r).get("week") is not None and len(_cols(r)) >= 2:             # header repeated on a new page
            continue
        wk = get(r, "week").replace("–", "-").replace("\n", " ").strip()
        m = re.match(r"(\d{1,2})(?:\s*(?:-|to|&|,)\s*(\d{1,2}))?", wk)
        body = get(r, "out") if "out" in cols else (get(r, "topic") or get(r, "go"))
        lines = [x for x in body.split("\n") if x.strip()]
        if m:
            w = int(m.group(1))
            wtxt = f"{m.group(1)} - {m.group(2)}" if m.group(2) else m.group(1)
            go_txt = get(r, "go") if "go" in cols and text_col != cols.get("go") else (get(r, "topic") if "topic" in cols and "out" in cols else "")
            gm = re.match(r"^\s*(\d{1,2}\.0)\s*[:.-]?\s*(.*)$", go_txt.replace("\n", " "), re.S)
            cur = {"kind": kind, "go": gm.group(1) if gm else "", "go_title": (gm.group(2) if gm else go_txt.replace("\n", " ")).strip(),
                   "week": wtxt, "w": w, "outcomes": lines, "head": "",
                   "activities": get(r, "act").replace("\n", " "), "resources": get(r, "res").replace("\n", " ")}
            out.append(cur)
        elif cur is not None:                       # continues the week above
            cur["outcomes"] += lines
            for k, key in (("act", "activities"), ("res", "resources")):
                extra = get(r, k).replace("\n", " ")
                if extra:
                    cur[key] = (cur[key] + " " + extra).strip()
            if not cur["go_title"] and "go" in cols:
                cur["go_title"] = get(r, "go").replace("\n", " ")
    for r in out:
        if not r["outcomes"] and r["go_title"]:
            r["outcomes"] = [r["go_title"]]
    return [r for r in out if r["outcomes"]]


def tables_of(filename, data):
    """All the tables of a Word, Excel or PDF file -> [rows]."""
    name = (filename or "").lower()
    if name.endswith(".docx"):
        import docx
        d = docx.Document(io.BytesIO(data))
        out = []
        for t in d.tables:
            rows = []
            for tr in t.rows:
                cells, last = [], None
                for c in tr.cells:
                    k = id(c._tc)
                    cells.append("" if k == last else c.text)
                    last = k
                rows.append(cells)
            out.append(rows)
        return out
    if name.endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        return [[list(r) for r in ws.iter_rows(values_only=True)] for ws in wb.worksheets]
    if name.endswith(".xls"):
        import xlrd
        book = xlrd.open_workbook(file_contents=data)
        return [[w.row_values(i) for i in range(w.nrows)] for w in book.sheets()]
    if name.endswith(".pdf"):
        import pdfplumber
        out, cur = [], None
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            for page in pdf.pages:
                for t in page.extract_tables() or []:
                    if any("week" in " ".join(str(c or "") for c in r).lower() for r in t[:3]) or cur is None:
                        cur = list(t)
                        out.append(cur)
                    else:                           # a table that goes on to the next page
                        cur.extend(t)
        return out
    return []


def read_week_rows(filename, data):
    """-> plan rows found in the file's week tables (Theory then Practical, in week order)."""
    rows = []
    for t in tables_of(filename, data):
        rows += rows_from_table(t)
    rows.sort(key=lambda r: (r["kind"] == "Practical", r["w"]))
    return rows


def weeks_of(rows, kind="Theory"):
    got = set()
    for r in rows:
        if r.get("kind", "Theory") != kind:
            continue
        nums = [int(x) for x in re.findall(r"\d+", r.get("week") or "")]
        if len(nums) >= 2 and nums[1] >= nums[0]:
            got.update(range(nums[0], nums[1] + 1))
        elif nums:
            got.add(nums[0])
    return got


def missing_weeks(rows, total=15):
    got = weeks_of(rows)
    top = max([total] + list(got))
    return [w for w in range(1, top + 1) if w not in got]


# --------------------------------------------------------------------- matching to the NBTE curriculum ---
_ROMAN = {"i": "1", "ii": "2", "iii": "3", "iv": "4"}
_STOP = {"and", "of", "the", "in", "to", "for", "&", "a", "an", "with", "its"}


def norm_title(t):
    words = re.findall(r"[a-z0-9]+", (t or "").lower())
    return [_ROMAN.get(w, w) for w in words if w not in _STOP]


def _same_word(x, y):
    if x == y:
        return True
    if x.isdigit() or y.isdigit() or min(len(x), len(y)) < 4:
        return False
    return difflib.SequenceMatcher(None, x, y).ratio() >= 0.8      # survey / surveying, practice / practical


def title_score(a, b):
    """Word by word: how many words of each title are found in the other (spelling slips allowed), averaged.
    'Technical Drawing' / 'Technical Report Writing' = 0.42, 'Survey Practice' / 'Surveying Practice' = 1.0."""
    wa, wb = norm_title(a), norm_title(b)
    if not wa or not wb:
        return 0.0
    ia = sum(1 for x in wa if any(_same_word(x, y) for y in wb)) / len(wa)
    ib = sum(1 for y in wb if any(_same_word(x, y) for x in wa)) / len(wb)
    return (ia + ib) / 2


def code_parts(code):
    m = re.match(r"^\s*([A-Za-z]{2,4})\s*[-.]?\s*(\d{3})", code or "")
    return (m.group(1).upper(), m.group(2)) if m else ("", "")


def suggest(code, title, nbte, limit=3):
    """nbte: [{'code', 'title', ...}] -> the most likely same courses, best first, each with 'score' and 'why'."""
    pre, num = code_parts(code)
    out = []
    for c in nbte:
        if re.sub(r"\s+", "", c["code"]).upper() == re.sub(r"\s+", "", code or "").upper():
            continue
        ts = title_score(title, c.get("title") or "")
        cp, cn = code_parts(c["code"])
        score, why = ts, "similar title"
        if num and cn == num and ts >= 0.5:
            score, why = max(score, 0.6) + 0.2, "same number, similar title"
        elif num and cn == num and pre == cp:
            score, why = max(score, 0.5), "same code written differently"
        if score >= 0.6:
            out.append(dict(c, score=round(min(score, 1.0), 2), why=why))
    out.sort(key=lambda x: -x["score"])
    return out[:limit]


def course_details(code, title, structure):
    """structure: currimport.read_file(...)[0] -> this course's row from a course structure file, or None."""
    best, best_s = None, 0.0
    nk = re.sub(r"\s+", "", code or "").upper()
    for t in (structure or {}).get("tables") or []:
        for r in t.get("rows") or []:
            if re.sub(r"\s+", "", r.get("code") or "").upper() == nk:
                return dict(r, level=t.get("level") or "", semester=t.get("semester") or "")
            s = title_score(title, r.get("title") or "")
            if s > best_s:
                best, best_s = dict(r, level=t.get("level") or "", semester=t.get("semester") or ""), s
    return best if best_s >= 0.85 else None
