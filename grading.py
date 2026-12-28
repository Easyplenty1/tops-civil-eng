"""Grading engine — TOPS / NBTE grading scale, round-up rule and GPA."""
import re

# (min score, grade, grade point, remark)
GRADE_SCALE = [
    (75, "A", 4.00, "Distinction"),
    (70, "AB", 3.50, "Very Good"),
    (65, "B", 3.25, "Good"),
    (60, "BC", 3.00, "Good"),
    (55, "C", 2.75, "Credit"),
    (50, "CD", 2.50, "Credit"),
    (45, "D", 2.25, "Pass"),
    (40, "E", 2.00, "Pass"),
    (0, "F", 0.00, "Fail"),
]


def to_num(value):
    """Turn a cell value into a float, or None when empty / not a number."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", ".")
    if text in ("", "-", "--", "ABS", "abs", "NA", "N/A"):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def round_up_rule(total):
    """TOPS rule: a whole-number total ending in 4 or 9 is raised by 1."""
    t = int(round(total))
    if t % 10 in (4, 9):
        t += 1
    return t


def compute_total(ca, test, cbt, pbt, apply_round_up=True):
    parts = [to_num(x) for x in (ca, test, cbt, pbt)]
    if all(p is None for p in parts):
        return None
    total = sum(p for p in parts if p is not None)
    total = int(round(total))
    if apply_round_up:
        total = round_up_rule(total)
    return max(0, min(100, total))


def grade_for(total):
    """Return (grade, grade_point, remark) for a total score."""
    if total is None:
        return ("", None, "Absent")
    for minimum, grade, gp, remark in GRADE_SCALE:
        if total >= minimum:
            return (grade, gp, remark)
    return ("F", 0.0, "Fail")


def gpa(rows):
    """rows: iterable of (units, grade_point). Returns (tnu, tcp, gpa)."""
    tnu = 0
    tcp = 0.0
    for units, gp in rows:
        if gp is None or not units:
            continue
        tnu += units
        tcp += units * gp
    return tnu, round(tcp, 2), (round(tcp / tnu, 2) if tnu else 0.0)


def class_of_gpa(value):
    """TOPS classes: Upper Credit, Lower Credit, Pass (no Distinction — as the department uses)."""
    if value >= 3.00:
        return "Upper Credit"
    if value >= 2.50:
        return "Lower Credit"
    if value >= 2.00:
        return "Pass"
    return "Fail / Probation"


# ------------------------------------------------------------------------
# Desktop formula (Result Computation System v2.0, Tab 2)
#   CA        = (PBT / PBT%) x CA%          [round-up]
#   TEST      = (PBT / PBT%) x TEST%        [round-up]  (or a separate TEST column)
#   CBT       = (PBT / PBT%) x CBT%         [round-up]
#   PRACTICAL = (PBT / PBT%) x PRACTICAL%   [round-up, optional]
#   PBT       = PBT exact raw value         [round-up]
#   TOTAL     = CA + TEST + CBT [+ PRACTICAL] + PBT   [round-up, capped]
#   ATT GATE  = gate only, never added to Total
# ------------------------------------------------------------------------
import math

DEFAULT_CFG = {
    "pbt_denom": 100.0, "ca_pct": 10.0, "test_pct": 10.0, "cbt_pct": 10.0,
    "use_prac": 0, "prac_pct": 0.0, "sep_test": 0, "total_cap": 85.0,
    "use_att": 0, "att_mode": "all", "att_fixed": 75.0, "gate_on": 0, "att_threshold": 70.0,
    # column limits (0 = no limit) and the Tab 3 "adjust marks for all students"
    "ca_max": 0.0, "test_max": 0.0, "cbt_max": 0.0, "prac_max": 0.0,
    "adj_ca": 0.0, "adj_test": 0.0, "adj_cbt": 0.0, "adj_prac": 0.0,
    "adj_total": 0.0,      # bonus added straight to every Total
    # v3.9 — PROJECT course type: the score comes from 1-3 assessors (or one total), no CA/TEST/CBT/PBT
    "course_type": "STANDARD", "proj_n": 2, "proj_lbl1": "Supervisor", "proj_lbl2": "Panel",
    "proj_lbl3": "Examiner", "proj_combine": "AVERAGE", "proj_w1": 50.0, "proj_w2": 50.0, "proj_w3": 0.0,
}


def project_total(row, cfg):
    """Total of a project row: the single total (proj_n = 1), or the average / weighted average of the
    assessors' scores held in ca / test / cbt. A blank assessor counts as 0. None when nothing is entered."""
    n = int(float(cfg.get("proj_n") or 2))
    if n <= 1:
        t = to_num(row.get("total_given"))
        if t is None:
            t = to_num(row.get("ca"))
        return None if t is None else max(0.0, min(100.0, t))
    vals = [to_num(row.get(k)) for k in ("ca", "test", "cbt")[:n]]
    if all(v is None for v in vals):
        return None
    vals = [v or 0.0 for v in vals]
    ws = [float(cfg.get(f"proj_w{i}") or 0) for i in range(1, n + 1)]
    if cfg.get("proj_combine") == "WEIGHTED" and sum(ws) > 0:
        t = sum(v * w for v, w in zip(vals, ws)) / sum(ws)
    else:
        t = sum(vals) / n
    return max(0.0, min(100.0, t))

ADJ_COLS = ("ca", "test", "cbt", "prac")


def limit_and_adjust(out, cfg, empty_as_zero=False):
    """Add the mark-for-all adjustment, then hold every column under its limit.
    empty_as_zero (3.0 Nov): a typed row whose student wrote the exam (PBT given) but whose CA / TEST / CBT box was
    left empty still gets the adjustment of that column (the empty box counts as 0).
    Returns True when any value changed."""
    changed = False
    for k in ADJ_COLS:
        v = out.get(k)
        if v is None and empty_as_zero and float(cfg.get("adj_" + k) or 0) and (k != "prac" or cfg.get("use_prac")):
            v = 0.0
        if v is None:
            continue
        new = v + float(cfg.get("adj_" + k) or 0)
        mx = float(cfg.get(k + "_max") or 0)
        if mx > 0:
            new = min(new, mx)
        new = max(0.0, new)
        if new != v:
            changed = True
        out[k] = int(new) if float(new).is_integer() else round(new, 2)
    return changed


def ru(value, apply=True):
    """Round half-up to a whole number, then the 4/9 round-up rule."""
    if value is None:
        return None
    v = int(math.floor(value + 0.5))
    if apply and v % 10 in (4, 9):
        v += 1
    return v


def compute_row(row, cfg, round_up=True):
    """row keys: mode ('formula'|'direct'), pbt_raw, test_raw, att, ca, test, cbt, pbt, total_given.
    Returns dict with ca, test, cbt, prac, pbt, total, grade, gp, no_att, att_used."""
    out = {"ca": None, "test": None, "cbt": None, "prac": None, "pbt": None,
           "total": None, "grade": "", "gp": None, "no_att": 0, "att_used": None}
    if cfg.get("course_type") == "PROJECT":
        n = int(float(cfg.get("proj_n") or 2))
        if n > 1:
            for k in ("ca", "test", "cbt")[:n]:
                out[k] = to_num(row.get(k))
        t = project_total(row, cfg)
        if t is not None:
            out["total"] = ru(int(t + 0.5), round_up)
            out["total"] = max(0, min(100, out["total"]))
        out["grade"], out["gp"], _ = grade_for(out["total"])
        return out
    if row.get("mode") == "direct" and to_num(row.get("pbt")) is None and to_num(row.get("total_given")) is None:
        pass                       # v5.3: PBT empty = did not write the exam: every box empty, no adjustment, ABS
    elif row.get("mode") == "direct":
        parts = [to_num(row.get(k)) for k in ("ca", "test", "cbt", "pbt")]
        out["ca"], out["test"], out["cbt"], out["pbt"] = parts
        if cfg.get("formula_fill") and out["pbt"] is not None:
            # 3.0 Nov: Tab 2 works for every way of giving results (not "My finished result"): a CA / TEST / CBT
            # (/ PRACT) box left empty is worked out from the PBT with the Tab 2 percentages; typed marks stay.
            f = out["pbt"] / max(float(cfg.get("pbt_denom") or 100), 1.0)
            for k in ("ca", "test", "cbt"):
                if out[k] is None and not (k == "test" and cfg.get("sep_test")):
                    out[k] = ru(f * float(cfg.get(k + "_pct") or 0), round_up)
            if cfg.get("use_prac"):
                out["prac"] = ru(f * float(cfg.get("prac_pct") or 0), round_up)
        changed = limit_and_adjust(out, cfg, empty_as_zero=out["pbt"] is not None)
        given = to_num(row.get("total_given"))
        if given is not None and not changed:
            out["total"] = int(round(given))
        elif any(out[k] is not None for k in ("ca", "test", "cbt", "pbt")):
            out["total"] = ru(sum(out[k] or 0 for k in ("ca", "test", "cbt", "prac", "pbt")), round_up)
    else:
        pbt_raw = to_num(row.get("pbt_raw"))
        if pbt_raw is not None:
            f = pbt_raw / max(float(cfg["pbt_denom"] or 100), 1.0)
            out["ca"] = ru(f * cfg["ca_pct"], round_up)
            if cfg["sep_test"]:
                t = to_num(row.get("test_raw"))
                out["test"] = ru(t, round_up) if t is not None else 0
            else:
                out["test"] = ru(f * cfg["test_pct"], round_up)
            out["cbt"] = ru(f * cfg["cbt_pct"], round_up)
            if cfg["use_prac"]:
                out["prac"] = ru(f * cfg["prac_pct"], round_up)
            out["pbt"] = ru(pbt_raw, round_up)
            for k in ("ca", "test", "cbt"):           # marks typed in Tab 3 replace the formula
                ov = to_num(row.get(k + "_ov"))
                if ov is not None:
                    out[k] = ov
            limit_and_adjust(out, cfg)
            s = out["ca"] + out["test"] + out["cbt"] + (out["prac"] or 0) + out["pbt"]
            out["total"] = ru(s, round_up)
    bonus = float(cfg.get("adj_total") or 0)
    if out["total"] is not None and bonus:
        out["total"] = ru(out["total"] + bonus, round_up)
    if out["total"] is not None:
        cap = float(cfg.get("total_cap") or 100)
        out["total"] = max(0, min(int(cap), out["total"], 100))
    # attendance gate
    if cfg["use_att"]:
        att = cfg["att_fixed"] if cfg["att_mode"] == "all" else to_num(row.get("att"))
        out["att_used"] = att
        if cfg["gate_on"] and att is not None and att < float(cfg["att_threshold"]):
            out["no_att"] = 1
    if out["no_att"]:
        out["grade"], out["gp"] = "No ATT", None
    else:
        out["grade"], out["gp"], _ = grade_for(out["total"])
    return out


def is_matric(m):
    """v4.6: 24HCE001 is a matric number; 2025/ND/0123 (a Form No.) is not."""
    return bool(re.match(r"^\d{2}[A-Z]{1,8}\d{1,6}$", "".join(str(m or "").upper().split())))


def set_year(session, level):
    """v4.6: the set of a class from the heading of its result: 2025/2026 HND II -> 24 (matric numbers 24…)."""
    s = re.match(r"\s*(\d{4})", str(session or ""))
    if not s:
        return None
    lv = str(level or "").upper()
    year_of_study = 3 if re.search(r"\bIII\b|\b3\b", lv) else 2 if re.search(r"\bII\b|\b2\b", lv) else 1
    return (int(s.group(1)) - (year_of_study - 1)) % 100


def rerun_set(matrics, session=None, level=None):
    """RERUN = a student whose matric year is BELOW the main set of the class.
    v4.6: the main set is the set of the heading (session + level: 2025/2026 HND II -> 24). When no student carries
    that year (e.g. a service course taken by another set) it is the year most students have — so a whole course
    can never be all rerunners. -> set of upper-case matric numbers."""
    years = {}
    for m in matrics:                                    # only real matric numbers (24HCE001) — never a Form No.
        y = re.match(r"\s*(\d{2})[A-Za-z]", str(m or ""))
        if y:
            years[str(m).strip().upper()] = int(y.group(1))
    if not years:
        return set()
    main = set_year(session, level) if session else None
    if main is None or main not in years.values():
        count = {}
        for y in years.values():
            count[y] = count.get(y, 0) + 1
        main = max(count, key=lambda y: (count[y], y))   # the year most students have (a tie: the newer year)
    return {m for m, y in years.items() if y < main}


def is_rerun(matric, session, level):
    """A student is a rerun when the matric year is older than this class's entry year.
    e.g. HND I 2025/2026 expects 25xxx; HND II 2025/2026 expects 24xxx."""
    m = re.match(r"\s*(\d{2})", str(matric or ""))
    s = re.match(r"\s*(\d{4})", str(session or ""))
    if not m or not s:
        return False
    lv = str(level or "").upper()
    year_of_study = 3 if re.search(r"\bIII\b|\b3\b", lv) else 2 if re.search(r"\bII\b|\b2\b", lv) else 1
    expected = (int(s.group(1)) - (year_of_study - 1)) % 100
    return int(m.group(1)) < expected
