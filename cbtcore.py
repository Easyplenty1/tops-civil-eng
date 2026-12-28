"""CBT (objective) questions — read from PDF / Word / Excel / typed text, write the department's CBT Excel (v5.0).

The CBT Excel, exactly as the department's samples (CEC413_CBT_Exam.xlsx):
  row 1   COURSE TITLE      LEVEL (CODE)                     e.g. STRUCTURAL MECHANICS      ND 1 CIVIL ENGINEERING (CEC 101)
  then for every question five rows:
          A: "Q"  B: the question
          A: "A"  B: option text           (no (a) (b) (c) (d) — only the text)
          A: "A"  B: option text
          A: "A"  B: option text
          A: "A"  B: option text           C: TRUE on the correct option (wherever it is)
  column widths A 5, B 95, C 8; wrapped text. File name = the course code, e.g. "CEC 101.xlsx".
  v4.0: TRUE goes in column C (it was G). The CBT is given as this Excel file only — no Word / PDF, no answer key.
"""
import io
import re

OPT_RE = re.compile(r"\(\s*([a-dA-D])\s*\)\s*|(?:(?<=\s)|^)([a-dA-D])[.)]\s+")
Q_RE = re.compile(r"^\s*(?:Q(?:uestion)?\s*)?(\d{1,3})\s*[.):]\s*(.*)$", re.I)
ANS_RE = re.compile(r"^\s*(?:correct\s+)?(?:answer|ans|key)\s*[:.\-=]?\s*\(?\s*([a-dA-D])\s*\)?(?:[\s.:\-]|$)", re.I)
SKIP_RE = re.compile(r"(?i)^\s*(section\s+[a-z]\b|instruction|objective questions|.* objective questions\s*[—-]\s*page\s*\d+|"
                     r"page\s+\d+(\s+of\s+\d+)?\s*$|answer key\s*$|course\s*:|level\s*:|school of|department of|"
                     r"(first|second)\s+semester\s+examination|micheal adeniyi|the oke-ogun)")
BLANK_RE = re.compile(r"\.(?:\s?\.){2,}|_{3,}|…+")
BLANK = "..............."


def tidy(t):
    t = re.sub(r"\s+", " ", t or "").strip()
    t = BLANK_RE.sub(BLANK, t)
    t = re.sub(r"\s+([,;:?])", r"\1", t)
    return t.strip()


def split_options(line):
    """'(a) x (b) y' -> [('a', 'x'), ('b', 'y')]; '' when the line does not start with an option."""
    s = line.strip()
    ms = list(OPT_RE.finditer(s))
    if not ms or ms[0].start() != 0:
        return []
    out = []
    for i, m in enumerate(ms):
        end = ms[i + 1].start() if i + 1 < len(ms) else len(s)
        out.append(((m.group(1) or m.group(2)).lower(), s[m.end():end].strip()))
    # only keep a run of a, b, c, d in order (a stray "b." inside an option is not a new option)
    letters = [x[0] for x in out]
    if letters != sorted(letters) or len(set(letters)) != len(letters):
        merged = [out[0]]
        for lab, txt in out[1:]:
            if ord(lab) == ord(merged[-1][0]) + 1:
                merged.append((lab, txt))
            else:
                merged[-1] = (merged[-1][0], merged[-1][1] + f" {lab}. {txt}")
        out = merged
    return out


def parse(text):
    """Text of a paper -> [{"n", "q", "opts": [a, b, c, d], "ans": 0-3 or None}] (the answer-key page is ignored)."""
    qs, cur, last_opt, closed = [], None, None, False
    notes = []
    for raw in (text or "").replace("\r", "").split("\n"):
        line = raw.strip()
        if not line:
            continue
        if re.match(r"(?i)^answer key\b", line):
            break                                           # the last page: answer key — not used
        if SKIP_RE.match(line):
            continue
        am = ANS_RE.match(line)
        if am and cur is not None:
            cur["ans"] = "abcd".index(am.group(1).lower())
            last_opt = None
            closed = True
            continue
        opts = split_options(line)
        if opts and cur is not None:
            for lab, txt in opts:
                i = "abcd".index(lab)
                while len(cur["opts"]) < i:
                    cur["opts"].append("")
                if len(cur["opts"]) == i:
                    cur["opts"].append(txt)
                else:
                    cur["opts"][i] = txt
                last_opt = i
            continue
        qm = Q_RE.match(line)
        if qm and (cur is None or cur["opts"] or cur.get("ans") is not None) and int(qm.group(1)) <= 999:
            cur = {"n": int(qm.group(1)), "q": qm.group(2), "opts": [], "ans": None}
            qs.append(cur)
            last_opt, closed = None, False
            continue
        if cur is None or closed:
            notes.append(line)                              # e.g. a section note — the CBT file has no place for it
            continue
        if last_opt is not None:                            # an option that runs onto the next line
            cur["opts"][last_opt] += " " + line
        else:
            cur["q"] += " " + line
    for q in qs:
        q["q"] = tidy(q["q"])
        q["opts"] = [tidy(o) for o in q["opts"]]
    parse.notes = notes
    return qs


def answer_key(text):
    """The 'ANSWER KEY' page (1. b 2. d …) -> {1: 1, 2: 3, …} — used only to cross-check."""
    m = re.search(r"(?is)answer key(.*)$", text or "")
    if not m:
        return {}
    return {int(n): "abcd".index(a.lower()) for n, a in re.findall(r"(\d{1,3})\s*[.)]\s*([a-dA-D])\b", m.group(1))}


def problems(qs):
    """What the lecturer must fix: no answer, not 4 options, empty option, repeated question / options."""
    out, seen = [], {}
    for i, q in enumerate(qs, 1):
        if len(q["opts"]) != 4:
            out.append(f"Question {i}: {len(q['opts'])} option(s) — it must have 4 (a–d).")
        if any(not o for o in q["opts"]):
            out.append(f"Question {i}: an option is empty.")
        if q.get("ans") is None:
            out.append(f"Question {i}: no correct answer marked.")
        if len({o.lower() for o in q["opts"]}) < len(q["opts"]):
            out.append(f"Question {i}: two options are the same.")
        k = q["q"].lower()
        if k in seen:
            out.append(f"Question {i} repeats question {seen[k]}.")
        seen.setdefault(k, i)
    return out


def text_of(filename, data):
    """Words of an uploaded PDF / Word / Excel / text file."""
    name = (filename or "").lower()
    if name.endswith(".pdf"):
        import pdfplumber
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            return "\n".join((p.extract_text() or "") for p in pdf.pages)
    if name.endswith(".docx"):
        import docx
        d = docx.Document(io.BytesIO(data))
        lines = []
        for child in d.element.body.iterchildren():
            tag = child.tag.split("}")[-1]
            if tag == "p":
                lines.append("".join(x.text or "" for x in child.iter() if x.tag.endswith("}t")))
            elif tag == "tbl":
                tbl = __import__("docx.table", fromlist=["Table"]).Table(child, d)
                for tr in tbl.rows:
                    lines.append("  ".join(c.text.strip() for c in tr.cells if c.text.strip()))
        return "\n".join(lines)
    return data.decode("utf-8", "ignore")


def from_excel(data):
    """Read an Excel paper: the department's CBT layout (Q / A / A / A / A with TRUE) or a table with
    columns like Question | A | B | C | D | Answer."""
    from openpyxl import load_workbook
    ws = load_workbook(io.BytesIO(data), data_only=True).active
    rows = [[c for c in r] for r in ws.iter_rows(values_only=True)]
    title = str(rows[0][0] or "") if rows else ""
    if any(str(r[0] or "").strip().upper() == "Q" for r in rows if r):
        qs, cur = [], None
        for r in rows:
            tag = str(r[0] or "").strip().upper()
            if tag == "Q":
                cur = {"n": len(qs) + 1, "q": tidy(str(r[1] or "")), "opts": [], "ans": None}
                qs.append(cur)
            elif tag == "A" and cur is not None:
                t = re.sub(r"^\s*(?:\(\s*[a-dA-D]\s*\)|[a-dA-D]\s*[.)])\s*", "", str(r[1] or "")).strip()
                if any(v is True or str(v).strip().upper() in ("TRUE", "YES", "✓", "CORRECT", "X")
                       for v in r[2:] if v not in (None, "")):
                    cur["ans"] = len(cur["opts"])
                cur["opts"].append(tidy(t))
        return title, qs
    head = [str(x or "").strip().lower() for x in rows[0]] if rows else []

    def col(*names):
        return next((i for i, h in enumerate(head) for n in names if h == n or h.startswith(n + " ")), None)
    qi = col("question", "questions", "q")
    ai = col("answer", "correct", "key", "correct answer")
    letters = [col("a", "option a", "(a)", "a)"), col("b", "option b", "(b)", "b)"),
               col("c", "option c", "(c)", "c)"), col("d", "option d", "(d)", "d)")]
    qs = []
    for r in rows[1:]:
        if qi is None or qi >= len(r) or not r[qi]:
            continue
        opts = [tidy(str(r[i] or "")) if i is not None and i < len(r) else "" for i in letters]
        a = str(r[ai] or "").strip().lower() if ai is not None and ai < len(r) else ""
        m = re.match(r"\(?([a-d])\)?", a)
        ans = "abcd".index(m.group(1)) if m else next((j for j, o in enumerate(opts) if o and o.lower() == a), None)
        qs.append({"n": len(qs) + 1, "q": tidy(str(r[qi])), "opts": opts, "ans": ans})
    if not qs:                                          # not a table: read it like typed text
        qs = parse("\n".join(" ".join(str(c) for c in r if c not in (None, "")) for r in rows))
    return title, qs


def read_upload(filename, data):
    """-> (questions, title line found in the file or '')."""
    if (filename or "").lower().endswith((".xlsx", ".xlsm")):
        return from_excel(data)[1], ""
    t = text_of(filename, data)
    qs = parse(t)
    key = answer_key(t)
    for q in qs:                                            # an answer missing in the text: take it from the key
        if q.get("ans") is None and q["n"] in key:
            q["ans"] = key[q["n"]]
    return qs, t


def title_line(course_title, level, code):
    return f"{(course_title or '').upper()}      {(level or '').upper()} ({code})"


def to_xlsx(title, qs, figs=None):
    """The department's CBT Excel (see the module notes). figs {question number: png path} sit in column D."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.cell(1, 1, title).font = Font(bold=True)
    wrap = Alignment(wrap_text=True, vertical="top")
    r = 2
    for i, q in enumerate(qs, 1):
        ws.cell(r, 1, "Q")
        c = ws.cell(r, 2, q["q"])
        c.alignment = wrap
        if figs and figs.get(i):
            try:
                from openpyxl.drawing.image import Image as XI
                im = XI(figs[i])
                k = min(1.0, 220 / max(im.width, 1), 140 / max(im.height, 1))
                im.width, im.height = im.width * k, im.height * k
                ws.add_image(im, f"D{r}")
            except Exception:                                  # noqa: BLE001
                pass
        r += 1
        for j, o in enumerate(q["opts"][:4]):
            ws.cell(r, 1, "A")
            c = ws.cell(r, 2, o)                            # only the option text — no (a) (b) (c) (d)
            c.alignment = wrap
            if q.get("ans") == j:
                ws.cell(r, 3, True)                    # v4.0: TRUE in column C
            r += 1
    ws.column_dimensions["A"].width = 5
    ws.column_dimensions["B"].width = 95
    ws.column_dimensions["C"].width = 8
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf
