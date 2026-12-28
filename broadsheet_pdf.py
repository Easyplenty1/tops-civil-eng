"""Read a TOPS 'SEMESTER DETAIL RESULT SHEET' (broadsheet) PDF.

Page 1:  heading (session, semester, level, department) and the course legend
         S/No | CODE | COURSE TITLE | Status | Units
Pages 2+: S/No | MATRIC NOS & FULL NAMES | <one column per course: 'CEC\\n101\\n2/C'> |
          OTHER COURSES | PREVIOUS | PRESENT | CUMMULATIVE | REMARKS
          each course cell is 'score\\ngrade' (blank = not registered).
"""
import io
import re

CODE_RE = re.compile(r"^\s*([A-Z]{2,4})\s*[\n ]?\s*(\d{3})", re.I)
LEVEL_RE = re.compile(r"\b(HND|ND)(?:\s*-\s*[A-Z]{2})?\s*([123]|I{1,3})\b", re.I)


def _clean(v):
    return " ".join(str(v or "").split())


def _roman(n):
    return {"1": "I", "2": "II", "3": "III"}.get(n, n.upper())


def parse(data, filename=""):
    import pdfplumber
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        if not pdf.pages:
            raise ValueError("the PDF has no pages")
        text = pdf.pages[0].extract_text() or ""
        if not text.strip():
            raise ValueError("no text could be read (is it a scanned picture?)")
        head = {"department": "", "session": "", "semester": "", "level": "", "programme": ""}
        for ln in text.splitlines():
            u = ln.upper()
            if u.startswith("DEPARTMENT") and not head["department"]:
                head["department"] = ln.split(":", 1)[-1].strip()
            if u.startswith("PROGRAMME") and not head["programme"]:
                head["programme"] = ln.split(":", 1)[-1].strip()
            m = re.search(r"((?:19|20)\d{2})\s*/\s*((?:19|20)\d{2})", ln)
            if m and "SEMESTER" in u and not head["session"]:
                head["session"] = f"{m.group(1)}/{m.group(2)}"
                if re.search(r"\bFIRST\b|\b1ST\b", u):
                    head["semester"] = "First"
                elif re.search(r"\bSECOND\b|\b2ND\b", u):
                    head["semester"] = "Second"
                lm = LEVEL_RE.search(ln[m.end():]) or LEVEL_RE.search(ln)
                if lm:
                    head["level"] = f"{lm.group(1).upper()} {_roman(lm.group(2))}"

        legend = {}
        for t in pdf.pages[0].extract_tables() or []:
            if not t or not t[0]:
                continue
            hdr = [_clean(c).replace(" ", "").upper() for c in t[0]]
            if "CODE" in hdr and any("TITLE" in h for h in hdr):
                ci, ti = hdr.index("CODE"), next(i for i, h in enumerate(hdr) if "TITLE" in h)
                ui = next((i for i, h in enumerate(hdr) if h.startswith("UNIT")), None)
                for r in t[1:]:
                    code = _clean(r[ci]).replace(" ", "").upper() if ci < len(r) else ""
                    if not re.match(r"^[A-Z]{2,4}\d{3}$", code):
                        continue
                    legend[code] = {"title": _clean(r[ti]) if ti < len(r) else "",
                                    "units": _clean(r[ui]) if ui is not None and ui < len(r) else ""}

        cols = None                 # [(column index, code)]
        students = {}               # matric -> {code: score}
        for page in pdf.pages:
            for t in page.extract_tables() or []:
                if not t or not t[0]:
                    continue
                h0 = [str(c or "") for c in t[0]]
                if h0[0].strip().upper().startswith("S/NO") and any("MATRIC" in c.upper() for c in h0):
                    cols = []
                    for j, c in enumerate(h0):
                        if "OTHER" in c.upper():
                            break
                        m = CODE_RE.match(c)
                        if m:
                            cols.append((j, f"{m.group(1).upper()}{m.group(2)}"))
                    body = t[1:]
                elif cols:
                    body = t                 # continuation table without its own header
                else:
                    continue
                for r in body:
                    if not r or not str(r[0] or "").strip().isdigit():
                        continue
                    who = str(r[1] or "").split("\n")
                    matric = _clean(who[0]).replace(" ", "").upper()
                    if not matric:
                        continue
                    rec = students.setdefault(matric, {"name": _clean(" ".join(who[1:])), "scores": {}})
                    for j, code in cols:
                        cell = str(r[j] or "") if j < len(r) else ""
                        m = re.match(r"\s*(\d+(?:\.\d+)?)", cell)
                        g = re.search(r"\n\s*([A-F]{1,2})\s*$", cell)
                        if m:
                            rec["scores"][code] = float(m.group(1))
                            rec.setdefault("grades", {})[code] = g.group(1).upper() if g else ""
                        elif cell.strip().upper().startswith("ABS"):
                            rec["scores"][code] = None          # registered but absent
                            rec.setdefault("grades", {})[code] = "ABS"
        if not cols:
            raise ValueError("no student table with course columns was found")
    courses = []
    for _, code in cols:
        scores = [s["scores"][code] for s in students.values() if code in s["scores"]]
        info = legend.get(code, {})
        people = [[m, st["name"], st["scores"][code], st.get("grades", {}).get(code, "")]
                  for m, st in students.items() if code in st["scores"]]
        courses.append({"code": f"{code[:-3]} {code[-3:]}", "title": info.get("title", ""),
                        "units": info.get("units", ""), "scores": scores, "students": people})
    return {"file": filename, "head": head, "courses": courses, "students": len(students)}


def course_stats(course, pass_mark=40.0):
    sc = course["scores"]
    reg = len(sc)
    passes = sum(1 for s in sc if s is not None and s >= pass_mark)
    return reg, passes, reg - passes, (int(round(passes / reg * 100)) if reg else 0)


OTHER_RE = re.compile(r"([A-Z]{2,4})\s*(\d{3})\s+(\d+(?:\.\d+)?|ABS)\s*([A-F]{1,2})?", re.I)


def _num(v):
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return None


def parse_full(data, filename=""):
    """v4.7: everything a student's SEMESTER RESULT needs from a detail broadsheet —
    head, the course legend (title / units / status), and for every student: name, score + grade of every
    course, the OTHER COURSES (carry-overs, e.g. 'CEC101 72AB'), previous / present / cumulative
    TNU · TCP · GPA and the remark."""
    import pdfplumber
    base = parse(data, filename)
    head = dict(base["head"])
    prog = head.get("programme", "")
    head["mode"] = "Part Time" if re.search(r"-\s*PT|PART", prog, re.I) else "Full Time"
    head["prog"] = "HND" if re.match(r"\s*HND", prog, re.I) or head.get("level", "").startswith("HND") else "ND"
    legend, cols, others_at, sums, rem_at = {}, None, None, {}, None
    students = {}
    order = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for t in pdf.pages[0].extract_tables() or []:
            if not t or not t[0]:
                continue
            hdr = [_clean(c).replace(" ", "").upper() for c in t[0]]
            if "CODE" in hdr and any("TITLE" in h for h in hdr):
                ci, ti = hdr.index("CODE"), next(i for i, h in enumerate(hdr) if "TITLE" in h)
                ui = next((i for i, h in enumerate(hdr) if h.startswith("UNIT")), None)
                si = next((i for i, h in enumerate(hdr) if h.startswith("STATUS")), None)
                for r in t[1:]:
                    code = _clean(r[ci]).replace(" ", "").upper() if ci < len(r) else ""
                    if re.match(r"^[A-Z]{2,4}\d{3}$", code):
                        legend[code] = {"title": _clean(r[ti]) if ti < len(r) else "",
                                        "units": _num(r[ui]) if ui is not None and ui < len(r) else None,
                                        "status": _clean(r[si]) if si is not None and si < len(r) else ""}
        for page in pdf.pages:
            for t in page.extract_tables() or []:
                if not t or not t[0]:
                    continue
                h0 = [str(c or "") for c in t[0]]
                if h0[0].strip().upper().startswith("S/NO") and any("MATRIC" in c.upper() for c in h0):
                    cols, others_at, rem_at, sums = [], None, None, {}
                    for j, c in enumerate(h0):
                        u = c.upper().replace(" ", "").replace("\n", "")
                        if "OTHER" in u:
                            others_at = j
                        elif u.startswith("PREVIOUS"):
                            sums["prev"] = j
                        elif u.startswith("PRESENT"):
                            sums["pres"] = j
                        elif u.startswith("CUM"):
                            sums["cum"] = j
                        elif u.startswith("REMARK"):
                            rem_at = j
                        elif others_at is None:
                            m = CODE_RE.match(c)
                            if m:
                                um = re.search(r"(\d+(?:\.\d+)?)\s*/\s*([A-Z])", c)
                                code = f"{m.group(1).upper()}{m.group(2)}"
                                cols.append((j, code))
                                if um:
                                    legend.setdefault(code, {"title": "", "units": None, "status": ""})
                                    if legend[code]["units"] is None:
                                        legend[code]["units"] = float(um.group(1))
                                    legend[code]["status"] = legend[code]["status"] or um.group(2)
                    body = t[1:]
                elif cols:
                    body = t
                else:
                    continue
                for r in body:
                    if not r or not str(r[0] or "").strip().isdigit():
                        continue
                    who = str(r[1] or "").split("\n")
                    matric = _clean(who[0]).replace(" ", "").upper()
                    if not matric:
                        continue
                    if matric not in students:
                        order.append(matric)
                    st = students.setdefault(matric, {"matric": matric, "name": _clean(" ".join(who[1:])),
                                                      "courses": {}, "others": [], "sums": {}, "remark": ""})
                    for j, code in cols:
                        cell = str(r[j] or "") if j < len(r) else ""
                        m = re.match(r"\s*(\d+(?:\.\d+)?)", cell)
                        g = re.search(r"\n\s*([A-F]{1,2})\s*$", cell)
                        if m:
                            st["courses"][code] = (float(m.group(1)), g.group(1).upper() if g else "")
                        elif cell.strip().upper().startswith("ABS"):
                            st["courses"][code] = (None, "ABS")
                    if others_at is not None and others_at < len(r):
                        for om in OTHER_RE.finditer(str(r[others_at] or "")):
                            sc = None if om.group(3).upper() == "ABS" else float(om.group(3))
                            st["others"].append((f"{om.group(1).upper()}{om.group(2)}", sc,
                                                 (om.group(4) or ("ABS" if sc is None else "")).upper()))
                    for k, j in sums.items():
                        vals = [_num(r[x]) if x < len(r) else None for x in (j, j + 1, j + 2)]
                        if any(v is not None for v in vals):
                            st["sums"][k] = vals
                    if rem_at is not None and rem_at < len(r):
                        st["remark"] = _clean(r[rem_at])
    return {"file": filename, "head": head, "legend": legend, "students": [students[m] for m in order]}
