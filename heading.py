"""Read the course information from the heading of an uploaded score sheet.

Handles the TOPS heading, e.g.

    The Oke-Ogun Polytechnic, Saki
    DEPARTMENT: CIVIL ENGINEERING
    PROGRAMME/LEVEL: ND II FIRST SEMESTER (PART - TIME)
    2024/2025 SCORE SHEET FOR COURSE CODE: CEC 314
    COURSE TITLE: TRANSPORTATION ENGINEERING

plus common variations (labels on their own, "SESSION:", "UNITS: 2", ...).
Anything the heading leaves out is worked out from the matric numbers
(NCE / PCE / HCE / HPCE) and the NBTE course code (CEC 314 -> HND I,
first semester), so every box gets filled.
"""
import re

LEVEL_RE = re.compile(r"\b(HND|ND|NCE|N\.D|H\.N\.D)(?:\s*-\s*[FP]T)?\s*\.?\s*(I{1,3}|[123])\b", re.I)
SESSION_RE = re.compile(r"\b((?:19|20)\d{2})\s*[/\-]\s*((?:19|20)?\d{2})\b")
CODE_RE = re.compile(r"\b([A-Z]{2,4})\s*[-.]?\s*(\d{3})\b")
SEM_RE = re.compile(r"\b(FIRST|1ST|SECOND|2ND)\s*SEMESTER\b", re.I)
PT_RE = re.compile(r"PART\s*[-–]?\s*TIME", re.I)
FT_RE = re.compile(r"FULL\s*[-–]?\s*TIME", re.I)
UNITS_RE = re.compile(r"(?:\b(?:CREDIT\s*)?UNITS?\s*[:=]?\s*(\d{1,2})\b)|(?:\b(\d{1,2})\s*(?:CREDIT\s*)?UNITS?\b)", re.I)
MATRIC_RE = re.compile(r"^\s*\d{2}\s*([A-Z]{2,6})\s*\d{2,4}\s*$", re.I)


def _roman(n):
    return {"1": "I", "2": "II", "3": "III"}.get(n, n.upper())


def _level(prog, num):
    prog = prog.upper().replace(".", "")
    if prog == "NCE":
        prog = "ND"
    return f"{prog} {_roman(num)}"


def _after_label(line, *labels):
    """Text after 'LABEL:' (or after the label words) on the same line."""
    for lab in labels:
        m = re.search(lab + r"\s*[:\-–]?\s*(.+)$", line, re.I)
        if m and m.group(1).strip(" :.-"):
            return m.group(1).strip(" :.-")
    return None


def mode_from_matrics(matrics):
    """NCE = ND full time, PCE = ND part time, HCE = HND full time, HPCE = HND part time."""
    ft = pt = 0
    progs = {"ND": 0, "HND": 0}
    for m in matrics:
        mm = MATRIC_RE.match(str(m or ""))
        if not mm:
            continue
        letters = mm.group(1).upper()
        if letters.startswith("H"):
            progs["HND"] += 1
            pt += "P" in letters[1:3]
            ft += "P" not in letters[1:3]
        elif letters.startswith(("N", "P")):
            progs["ND"] += 1
            pt += letters.startswith("P")
            ft += letters.startswith("N")
    mode = "Part Time" if pt > ft else ("Full Time" if ft else "")
    prog = max(progs, key=progs.get) if any(progs.values()) else ""
    return mode, prog


def from_course_code(code):
    """NBTE numbering: first digit = year (1 ND I, 2 ND II, 3 HND I, 4 HND II),
    second digit = semester (1 first, 2 second)."""
    m = re.search(r"(\d)(\d)\d", code or "")
    if not m:
        return None, None
    lvl = {"1": "ND I", "2": "ND II", "3": "HND I", "4": "HND II"}.get(m.group(1))
    sem = {"1": "First", "2": "Second"}.get(m.group(2))
    return lvl, sem


def detect(lines, matrics=()):
    """lines: heading text lines above the table. matrics: matric numbers in the file.
    Returns (info, source) where source[field] says how each value was found."""
    info, src = {}, {}
    clean = [" ".join(str(x).split()) for x in lines if str(x or "").strip()]
    for line in clean:
        up = line.upper()
        if "institution" not in info and re.search(r"POLYTECHNIC|COLLEGE|UNIVERSITY|INSTITUTE", up) \
                and "DEPARTMENT" not in up and "SCORE SHEET" not in up:
            info["institution"] = line.strip(" ,.")
        if "department" not in info and "DEPARTMENT" in up:
            v = _after_label(line, r"DEPARTMENT\s*(?:OF)?")
            dm = re.search(r"(department\s+of\s+.+)$", line, re.I)
            if dm:                                     # copied as written in the file (3.0 Dec)
                info["department"] = dm.group(1).strip(" ,.:")
            elif v:
                info["department"] = ("DEPARTMENT OF " if v == v.upper() else "Department of ") + v
        if re.search(r"PROGRAMME|LEVEL|CLASS", up) or LEVEL_RE.search(line):
            lm = LEVEL_RE.search(line)
            if lm and "level" not in info:
                info["level"] = _level(lm.group(1), lm.group(2))
        if "session" not in info:
            sm = SESSION_RE.search(line)
            if sm:
                a, b = sm.group(1), sm.group(2)
                if len(b) == 2:
                    b = a[:2] + b
                info["session"] = f"{a}/{b}"
        if "course_code" not in info:
            v = _after_label(line, r"COURSE\s*CODE")
            cm = CODE_RE.search(v.upper()) if v else None
            if cm:
                info["course_code"] = f"{cm.group(1)} {cm.group(2)}"
        if "course_title" not in info:
            v = _after_label(line, r"COURSE\s*TITLE", r"\bTITLE")
            if v:
                v = re.split(r"\s{2,}|\s*\(?\d{1,2}\s*(?:CREDIT\s*)?UNITS?\b|\bUNITS?\b|\bCREDIT|\s+COURSE\s*(?:CODE|UNIT)", v, flags=re.I)[0].strip(" :.-(")
                if v:
                    info["course_title"] = " ".join(v.split())   # copied as written in the file (3.0 Dec)
        if "semester" not in info:
            sm = SEM_RE.search(line)
            if sm:
                info["semester"] = "First" if sm.group(1).upper() in ("FIRST", "1ST") else "Second"
        if "programme" not in info:
            if PT_RE.search(line) or re.search(r"\bH?ND\s*-\s*PT\b", line, re.I):
                info["programme"] = "Part Time"
            elif FT_RE.search(line) or re.search(r"\bH?ND\s*-\s*FT\b", line, re.I):
                info["programme"] = "Full Time"
        if "units" not in info and re.search(r"UNIT", up):
            um = UNITS_RE.search(line)
            if um:
                info["units"] = int(um.group(1) or um.group(2))
    for k in info:
        src[k] = "heading"

    # a course code anywhere in the heading (e.g. "CEC 314: TRANSPORTATION ...")
    if "course_code" not in info:
        for line in clean:
            if re.search(r"POLYTECHNIC|DEPARTMENT", line, re.I):
                continue
            cm = CODE_RE.search(line.upper())
            if cm and not SESSION_RE.search(cm.group(0)):
                info["course_code"], src["course_code"] = f"{cm.group(1)} {cm.group(2)}", "heading"
                break

    # "CEC 411 - Traffic Engineering" / "Course: CEC 411: TRAFFIC ENGINEERING"
    if "course_title" not in info and info.get("course_code"):
        code_pat = info["course_code"].replace(" ", r"\s*")
        for line in clean:
            m = re.search(code_pat + r"\s*[:\-–]\s*([A-Za-z][A-Za-z0-9 &,.()'/-]{2,})$", line, re.I)
            if m and not re.search(r"SCORE SHEET|SESSION", m.group(1), re.I):
                t = re.split(r"\s*\(?\d{1,2}\s*(?:CREDIT\s*)?UNITS?\b", m.group(1), flags=re.I)[0].strip()
                info["course_title"] = t
                src["course_title"] = "heading"
                break

    # fill gaps from the matric numbers and the course code
    mode, prog = mode_from_matrics(matrics)
    if "programme" not in info and mode:
        info["programme"], src["programme"] = mode, "matric numbers"
    lvl, sem = from_course_code(info.get("course_code"))
    if "level" not in info and lvl:
        if prog and not lvl.startswith(prog):
            lvl = None
        if lvl:
            info["level"], src["level"] = lvl, "course code"
    if "semester" not in info and sem:
        info["semester"], src["semester"] = sem, "course code"
    return info, src
