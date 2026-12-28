"""Exam question papers and marking guides in the department's format (v4.4).

Heading (as the department's sample): logo on the left; centred — INSTITUTION, School, DEPARTMENT,
"FIRST SEMESTER EXAMINATION FOR 2026/2027 SESSION"; then two columns "Course: … | Code: …" and
"Level: … | COURSE UNITS: …", and a thick rule.
Question paper: Instruction + Time Allowed, QUESTION 1 … with (a)(b) and (i)(ii)(iii) and the marks on the right —
never more than two A4 pages (the font is made smaller until it fits).
Marking guide: "MARKING GUIDE AND SOLUTIONS", Q1 (a)(i) … (2 marks) and the answer under each part.
"""
import io
import json
import re

WORDS = {1: "ONE", 2: "TWO", 3: "THREE", 4: "FOUR", 5: "FIVE", 6: "SIX", 7: "SEVEN", 8: "EIGHT", 9: "NINE", 10: "TEN"}
ROMAN = ["i", "ii", "iii", "iv", "v", "vi", "vii", "viii"]
# rules by course units — editable in Settings ("Exam paper rules")
DEFAULT_RULES = {"1": {"printed": 5, "answer": 4, "time": "1½ Hours"},
                 "2": {"printed": 6, "answer": 4, "time": "2 Hours"},
                 "3": {"printed": 7, "answer": 5, "time": "3 Hours"},
                 "4": {"printed": 7, "answer": 5, "time": "3 Hours"},
                 "total": 60, "q1_compulsory": True, "weights": "2,2,1"}

Q_RE = re.compile(r"^\s*(?:Q(?:UESTION|UES|N)?\.?\s*(\d{1,2})(?!\d)\s*[.):\-]?|(\d{1,2})\s*[.):](?![\d]))\s*(.*)$",
                  re.I)
P_RE = re.compile(r"^\s*(?:\(\s*([a-hA-H])\s*\)|([a-h])\s*[).](?=\s|\(|$))\s*(.*)$")
S_RE = re.compile(r"^\s*(?:\(\s*(i{1,3}|iv|vi{0,3}|ix|x)\s*\)|(i{1,3}|iv|vi{0,3}|ix|x)\s*[).](?=\s|$))\s*(.*)$", re.I)
M_RE = re.compile(r"\s*[\[(]\s*(\d{1,2}(?:\.5)?)\s*(?:marks?|mks?|m)?\s*[\])]\s*\.?\s*$", re.I)
ONLY_MARKS = re.compile(r"^\s*[\[(]?\s*(?:total\s*[:=]?\s*)?(\d{1,2}(?:\.5)?)\s*(?:marks?|mks?)\s*[\])]?\s*\.?\s*$", re.I)
HEAD_RE = re.compile(r"^\s*(section\s+[a-z0-9]+\b|part\s+[a-z0-9]+\s*[:\-–—]|\d+\s+[A-Za-z][\w'’ ]*\bquestions?\b|"
                     r"[A-Za-z][\w'’ ]*\bquestions? on\b|formula\b|\\\[|\$\$)", re.I)
CALC_KW = re.compile(r"\b(calculate|compute|determine|find|evaluate|estimate|design|obtain|work out|check|solve|"
                     r"analy[sz]e|proportion|size)\b", re.I)
THEORY_KW = re.compile(r"\b(define|explain|state|list|discuss|describe|differentiate|distinguish|mention|outline|"
                       r"enumerate|what is|what are|why|name|write short notes?|highlight|sketch|draw|identify)\b", re.I)


def _p(m):
    return (m.group(1) or m.group(2)).lower(), m.group(3)


def _tidy(t, lead=r"[\s.:;,)\-–—]+"):
    """Remove the full stops / hyphens / brackets that are not needed: '. Explain' -> 'Explain'."""
    t = re.sub("^" + lead, "", t or "")
    t = re.sub(r"(?<!\.)\.\.(?!\.)", ".", t)                 # 'design..' -> 'design.'
    t = re.sub(r"\s+([.,;:?])", r"\1", t)                   # 'soil .' -> 'soil.'
    t = re.sub(r"\s*[\-–—]\s*$", "", t)                      # a hyphen left at the end
    return t.strip()


def rules(raw):
    try:
        r = json.loads(raw) if raw else {}
    except ValueError:
        r = {}
    out = json.loads(json.dumps(DEFAULT_RULES))
    for k, v in r.items():
        if isinstance(v, dict) and k in out:
            out[k].update(v)
        else:
            out[k] = v
    return out


def plan_for(units, rl):
    u = str(max(1, min(4, int(units or 2))))
    p = rl[u]
    total = int(rl.get("total") or 60)
    return {"printed": int(p["printed"]), "answer": int(p["answer"]), "time": p["time"],
            "each": total // max(1, int(p["answer"])), "total": total}


def instruction(answer, q1=True):
    if q1:
        return f"Answer Question ONE (compulsory) and any other {WORDS.get(answer - 1, answer - 1)} questions."
    return f"Answer any {WORDS.get(answer, answer)} questions."


# ------------------------------------------------------------------ parsing --
def _marks(text):
    m = M_RE.search(text or "")
    if m:
        return text[:m.start()].rstrip(), float(m.group(1))
    return text, None


_LEAD = re.compile(r"^\s*(?:(?:Q(?:uestion)?\s*)?\d{1,2}\s*[.):]?\s*)?(?:\(\s*(?:[a-h]|i{1,3}|iv|vi{0,3}|v)\s*\)\s*"
                   r"[.:\-]?\s*)?", re.I)
_INLINE = re.compile(r"(?<=\S)[ \t]*(?<![(\w])(?=\(\s*(?:[a-h]|i{1,3}|iv|vi{0,3}|v)\s*\)\s*[.:\-]?\s*[A-Za-z])")


def _split_inline(line):
    """'4. (a) Define CBR. (b) State three uses.' -> '4. (a) Define CBR.' / '(b) State three uses.'
    The question number and the first label at the start of the line are left in place."""
    m = _LEAD.match(line)
    head, rest = line[:m.end()], line[m.end():]
    return head + _INLINE.sub("\n", rest)


def parse(text):
    """Typed or extracted text -> [{n, text, marks, pre, parts:[{label, text, marks, subs:[{label, text, marks}]}]}].
    pre = the lines the lecturer wrote before a question (a heading, 'Use … to answer the following questions',
    a formula, 'where: …'). Questions are numbered 1, 2, 3 … in order (a section that starts again at 1 goes on
    counting)."""
    qs, cur_q, cur_p, cur_s = [], None, None, None
    pre, closed = [], False
    text = (text or "").replace("\r", "").replace("\t", "    ")
    text = "\n".join(_split_inline(x) for x in text.split("\n"))     # "(a) … (b) …" on one line
    for raw in text.split("\n"):
        line = raw.rstrip()
        if not line.strip():
            continue
        if re.match(r"^\s*(instructions?\b|time allowed\b|all questions carry)", line, re.I):
            continue
        if ONLY_MARKS.match(line):                       # '10marks' on its own line: the end of a question
            closed = True
            continue
        m = Q_RE.match(line)
        if m:
            n = int(m.group(1) or m.group(2))
            if n <= 30 and (not qs or n == qs[-1]["n"] + 1 or n == 1 or m.group(1) or pre or closed):
                body, mk = _marks(_tidy(m.group(3) or ""))
                cur_q = {"n": n, "text": body, "marks": mk, "parts": [], "pre": "\n".join(pre)}
                qs.append(cur_q)
                pre, closed = [], False
                cur_p = cur_s = None
                rest = cur_q["text"]
                if P_RE.match(rest) or S_RE.match(rest):     # "1. (a) …" / "1. (i) …" on one line
                    cur_q["text"], cur_q["marks"] = "", None
                    line = _tidy(m.group(3) or "")             # keep the part's own '(6 marks)'
                else:
                    continue
        tgt0 = cur_s or cur_p or cur_q
        mid = (tgt0 is not None and tgt0.get("marks") is None and not closed and not pre
               and re.match(r"^\s*(\$\$|\\\[)", line))         # 3.0 Nov: a formula inside a part stays there
        if (closed or pre or HEAD_RE.match(line)) and not mid and not P_RE.match(line) and not S_RE.match(line):
            pre.append(_tidy(line, r"[\s.;,)]+") if not line.strip().startswith(("\\", "$")) else line.strip())
            closed = False
            continue
        if cur_q is None:
            cur_q = {"n": 1, "text": "", "marks": None, "parts": [], "pre": "\n".join(pre)}
            pre = []
            qs.append(cur_q)
        pm = P_RE.match(line)
        if pm:
            lab, body = _p(pm)
            body = _tidy(body)
            cur_p = {"label": lab, "text": "", "marks": None, "subs": []}
            cur_q["parts"].append(cur_p)
            cur_s = None
            sm = S_RE.match(body)
            if sm:
                sl, b2 = _p(sm)
                b2, mk = _marks(_tidy(b2))
                cur_s = {"label": sl, "text": b2, "marks": mk}
                cur_p["subs"].append(cur_s)
            else:
                cur_p["text"], cur_p["marks"] = _marks(body)
            continue
        sm = S_RE.match(line)
        if sm and cur_q is not None:
            if cur_p is None:
                cur_p = {"label": "", "text": "", "marks": None, "subs": []}
                cur_q["parts"].append(cur_p)
            sl, b2 = _p(sm)
            b2, mk = _marks(_tidy(b2))
            cur_s = {"label": sl, "text": b2, "marks": mk}
            cur_p["subs"].append(cur_s)
            continue
        body, mk = _marks(_tidy(line, r"[\s.;,)]+") if not line.strip().startswith(("\\", "$")) else line.strip())
        tgt = cur_s or cur_p or cur_q
        tgt["text"] = (tgt["text"] + "\n" + body).strip() if tgt["text"] else body
        if mk is not None:
            tgt["marks"] = mk
    if pre and qs:                                       # lines after the last question
        qs[-1]["text"] = (qs[-1]["text"] + "\n" + "\n".join(pre)).strip()
    for i, q in enumerate(qs, 1):
        q["n"] = i
        for p in q["parts"]:
            if p["label"] and p["label"].isupper():
                p["label"] = p["label"].lower()
    return qs


def question_range_words(qs):
    """'… the following questions' in a heading -> '… Questions 5 to 10' (worked out from where the heading is)."""
    for i, q in enumerate(qs):
        if not q.get("pre"):
            continue
        j = i
        while j + 1 < len(qs) and not qs[j + 1].get("pre"):
            j += 1
        a, b = q["n"], qs[j]["n"]
        words = f"Questions {a} to {b}" if b > a else f"Question {a}"
        q["pre"] = re.sub(r"(?i)\b(?:the\s+)?(?:following|below|these|next)\s+questions?(?:\s+below)?", words, q["pre"])
    return qs


def is_calc(text, ctx=""):
    """A calculation (more marks) or theory?"""
    t = text or ""
    num = lambda x: bool(re.search(r"\d+(?:\.\d+)?\s*(?:k?N|m|mm|kg|%|°|kN/m|m²|m³|MPa|N/mm)", x or ""))  # noqa: E731
    if CALC_KW.search(t) and (num(t) or num(ctx)):
        return True
    if THEORY_KW.search(t):
        return False
    return num(ctx) and bool(CALC_KW.search(ctx or "")) or (num(t) and "=" in t)


def leaves(q):
    out = []
    for p in q["parts"]:
        if p["subs"]:
            out += [(p, s) for s in p["subs"]]
        else:
            out.append((p, None))
    return out or [(None, None)]


def _share(total, weights):
    """Largest-remainder split of whole marks."""
    tw = sum(weights) or 1
    raw = [total * w / tw for w in weights]
    base = [int(x) for x in raw]
    left = int(round(total - sum(base)))
    order = sorted(range(len(raw)), key=lambda i: -(raw[i] - base[i]))
    for i in order[:left]:
        base[i] += 1
    return base


def allocate(qs, each, weights="2,2,1"):
    """Put the department's marks on every part. Marks the lecturer gave are kept when they add up to the
    question's marks; otherwise the marks are shared. Returns notes for the lecturer."""
    notes = []
    wpat = [float(x) for x in str(weights).split(",") if x.strip()] or [1]
    for q in qs:
        lv = leaves(q)
        given = [(s or p or q).get("marks") for p, s in lv] if lv[0] != (None, None) else [q.get("marks")]
        if all(g is not None for g in given) and abs(sum(given) - each) < 1e-6:
            q["marks"] = each
            continue
        if any(g is not None for g in given):
            notes.append(f"Question {q['n']}: the marks given add up to {sum(g or 0 for g in given):g}, not {each} — "
                         "shared again by the department's rule.")
        q["marks"] = each
        if lv == [(None, None)]:
            continue
        parts = q["parts"]
        ctx = (q.get("text") or "") + "\n" + (q.get("pre") or "")
        kinds = [is_calc(p["text"] + " " + " ".join(x["text"] for x in p["subs"]), ctx) for p in parts]
        # theory and calculation in one question: the calculation carries the bigger marks
        pw = [2 if k else 1 for k in kinds] if len(set(kinds)) > 1 else [1] * len(parts)
        pm = _share(each, pw)
        for p, m in zip(parts, pm):
            if p["subs"]:
                n = len(p["subs"])
                sk = [is_calc(x["text"], ctx + "\n" + p["text"]) for x in p["subs"]]
                w = ([2 if k else 1 for k in sk] if len(set(sk)) > 1 else
                     [wpat[i] if i < len(wpat) else wpat[-1] for i in range(n)])
                for s, sm in zip(p["subs"], _share(m, w)):
                    s["marks"] = sm
                p["marks"] = None
            else:
                p["marks"] = m
    return notes


def guide_keys(qs):
    """['1|a|i', ...] — one answer box per part, in order."""
    out = []
    for q in qs:
        lv = leaves(q)
        for p, s in lv:
            out.append(f"{q['n']}|{(p or {}).get('label', '')}|{(s or {}).get('label', '')}")
    return out


def key_label(k):
    n, a, i = k.split("|")
    return f"Q{n}" + (f" ({a})" if a else "") + (f"({i})" if i else "")


def key_marks(qs, k):
    n, a, i = k.split("|")
    for q in qs:
        if str(q["n"]) != n:
            continue
        for p, s in leaves(q):
            if (p or {}).get("label", "") == a and (s or {}).get("label", "") == i:
                return (s or p or q).get("marks")
    return None


def mk(v):
    if v is None:
        return ""
    v = float(v)
    s = f"{v:g}"
    return f"({s} mark{'s' if v != 1 else ''})"


# ---------------------------------------------------------------- documents --
def _esc(t):
    return (str(t or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")).replace("\n", "<br/>")


_FONTS = {}


def _fonts():
    """Times-like font that also has Greek letters, ², ³, ½ … (Liberation Serif, shipped in static/fonts/serif)."""
    if _FONTS:
        return _FONTS
    import os
    from reportlab.lib.fonts import addMapping
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "fonts", "serif")
    try:
        import sys
        if getattr(sys, "_MEIPASS", None) and not os.path.isdir(d):
            d = os.path.join(sys._MEIPASS, "static", "fonts", "serif")
        names = {"r": "Regular", "b": "Bold", "i": "Italic", "bi": "BoldItalic"}
        for k, n in names.items():
            pdfmetrics.registerFont(TTFont(f"ExSerif-{n}", os.path.join(d, f"LiberationSerif-{n}.ttf")))
        addMapping("ExSerif-Regular", 0, 0, "ExSerif-Regular")
        addMapping("ExSerif-Regular", 1, 0, "ExSerif-Bold")
        addMapping("ExSerif-Regular", 0, 1, "ExSerif-Italic")
        addMapping("ExSerif-Regular", 1, 1, "ExSerif-BoldItalic")
        _FONTS.update(r="ExSerif-Regular", b="ExSerif-Bold", i="ExSerif-Italic", bi="ExSerif-BoldItalic")
    except Exception:                                          # noqa: BLE001
        _FONTS.update(r="Times-Roman", b="Times-Bold", i="Times-Italic", bi="Times-BoldItalic")
    return _FONTS


def _pdf(info, body_fn, fs, logo):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import HRFlowable, Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=11 * mm,
                            bottomMargin=11 * mm, title=info.get("title", "Exam"))
    F = _fonts()
    st = lambda size, bold=False, align=0, italic=False: ParagraphStyle(  # noqa: E731
        "x", fontName=F["bi"] if bold and italic else F["b"] if bold else F["i"] if italic else F["r"],
        fontSize=size, leading=size * 1.25, alignment=align)
    head = [Paragraph(f"<b>{_esc(info['inst'].upper())}</b>", st(13, True, 1)),
            Paragraph(f"<b>{_esc(info['school'])}</b>", st(10.5, True, 1)),
            Paragraph(f"<b>{_esc(info['dept'].upper())}</b>", st(10.5, True, 1)),
            Paragraph(f"<b>{_esc(info['exam_line'])}</b>", st(10.5, True, 1))]
    W = A4[0] - 32 * mm
    lg = ""
    if logo:
        try:
            lg = Image(logo, width=22 * mm, height=22 * mm)
        except Exception:                                      # noqa: BLE001
            lg = ""
    ht = Table([[lg, head, ""]], colWidths=[26 * mm, W - 52 * mm, 26 * mm])
    ht.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    two = Table([[Paragraph(f"<b>Course: {_esc(info['title_c'].upper())}</b>", st(10, True)),
                  Paragraph(f"<b>Code: {_esc(info['code'])}</b>", st(10, True))],
                 [Paragraph(f"<b>Level: {_esc(info['level'].upper())}</b>", st(10, True)),
                  Paragraph(f"<b>COURSE UNITS: {_esc(info['units'])}</b>", st(10, True))]],
                colWidths=[W * 0.6, W * 0.4])
    two.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0),
                             ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
    story = [ht, Spacer(1, 3), two, HRFlowable(width="100%", thickness=2.2, color="#000000", spaceBefore=2, spaceAfter=4)]
    story += body_fn(st, fs, W)
    doc.build(story)
    buf.seek(0)
    return buf


# ------------------------------------------------- layout shared by PDF / Word / HTML / Excel (v4.9) --
def lmap_of(qs):
    import exammath as X
    txt = "\n".join((q.get("pre") or "") for q in qs)
    return X.legend_map(X.legend_of(txt))


def q_lines(qs):
    """[(kind, label, text, marks, depth)] — kind 'pre' (heading/notes before a question) or 'q'."""
    out = []
    for q in qs:
        if q.get("pre"):
            out.append(("pre", "", q["pre"], None, 0))
        lab = f"{q['n']}."
        first = True
        if q["text"]:
            out.append(("q", lab, q["text"], q["marks"] if not q["parts"] else None, 0))
            first = False
        inner = bool(q["text"])           # "Calculate the: (a) … (b) …" — the parts sit inside the question text
        for p in q["parts"]:
            if inner:
                if p["subs"]:
                    if p["label"] or p["text"]:
                        out.append(("in", f"({p['label']})" if p["label"] else "", p["text"], None, 3))
                    for sb in p["subs"]:
                        out.append(("in", f"({sb['label']})", sb["text"], sb["marks"], 4))
                else:
                    out.append(("in", f"({p['label']})" if p["label"] else "", p["text"], p["marks"], 3))
                continue
            pl = ((lab + " ") if first else "") + (f"({p['label']})" if p["label"] else "")
            first = False
            if p["subs"]:
                if p["text"]:
                    out.append(("q", pl, p["text"], None, 1))
                    pl = ""
                for sb in p["subs"]:
                    out.append(("q", (pl + " " if pl else "") + f"({sb['label']})", sb["text"], sb["marks"], 2))
                    pl = ""
            else:
                out.append(("q", pl, p["text"], p["marks"], 1))
        out.append(("gap", "", "", None, 0))
    return out


def g_lines(qs, answers):
    """Marking guide: QUESTION 1 / (a) / (i) … (2 marks) + answer — no repeated 'Q1 (a)'."""
    out = []
    for q in qs:
        n = q["n"]
        if not q["parts"]:
            out.append(("head", f"QUESTION {n}", q["marks"], None))
            out.append(("ans", "", None, (answers or {}).get(f"{n}||")))
            continue
        out.append(("head", f"QUESTION {n}", None, None))
        for p in q["parts"]:
            if p["subs"]:
                if p["label"]:
                    out.append(("part", f"({p['label']})", None, None))
                for sb in p["subs"]:
                    out.append(("sub", f"({sb['label']})", sb["marks"], None))
                    out.append(("ans", "", None, (answers or {}).get(f"{n}|{p['label']}|{sb['label']}")))
            else:
                out.append(("part", f"({p['label']})", p["marks"], None))
                out.append(("ans", "", None, (answers or {}).get(f"{n}|{p['label']}|")))
    return out


DOTS = "………………………………………………………………………………………………"


def _eq_flow(tex, fs, W, base, marks=None):
    """A formula drawn like a textbook (centred), with its marks on the right when given."""
    import mathfmt as MF
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph, Table, TableStyle
    mw = fs * 6.2 if marks else 0
    d = MF.drawing(tex, fs, (W - mw) * 0.98)
    cell = d if d is not None else Paragraph(_esc(MF.plain(tex)), ParagraphStyle("f", parent=base, alignment=1))
    t = Table([[cell, Paragraph(f"<i>{_esc(marks_text(marks))}</i>", ParagraphStyle("m", parent=base, alignment=2))
                if marks else ""]], colWidths=[W - mw, mw] if marks else [W, 0.1])
    t.setStyle(TableStyle([("ALIGN", (0, 0), (0, 0), "CENTER"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                           ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                           ("TOPPADDING", (0, 0), (-1, -1), fs * 0.12), ("BOTTOMPADDING", (0, 0), (-1, -1), fs * 0.12)]))
    return t


def marks_text(v):
    """'2' -> '(2 marks)', '1' -> '(1 mark)', '1½' -> '(1½ marks)'."""
    if v in (None, ""):
        return ""
    return f"({v} mark{'' if str(v) == '1' else 's'})"


def _flow(bl, st, fs, W, figs, indent=0):
    """exammath blocks -> reportlab flowables."""
    import exammath as X
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Image, Paragraph, Table, TableStyle
    out = []
    base = st(fs)
    for kind, v in bl:
        if kind == "p":
            out.append(Paragraph(X.rl(v, fs), ParagraphStyle("p", parent=base, leftIndent=indent)))
        elif kind == "formula":
            out.append(Paragraph(X.rl(v, fs), ParagraphStyle("f", parent=base, alignment=1, spaceBefore=1, spaceAfter=2)))
        elif kind == "eq":
            out.append(_eq_flow(v, fs, W - indent, base))
        elif kind == "data":
            for row in v:
                out.append(Paragraph(";&nbsp;&nbsp;&nbsp;&nbsp;".join(X.rl(it, fs) for it in row),
                                     ParagraphStyle("d", parent=base, leftIndent=indent + fs * 1.4)))
        elif kind == "legend":
            cells, row = [], []
            for a, b in v:
                row.append(Paragraph(X.rl(a, fs) + " &nbsp;=&nbsp; " + X.rl(b, fs), base))
                if len(row) == 2:
                    cells.append(row)
                    row = []
            if row:
                cells.append(row + [""])
            t = Table(cells, colWidths=[(W - indent - fs * 2) / 2] * 2)
            t.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0),
                                   ("BOTTOMPADDING", (0, 0), (-1, -1), 0.5), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
            t.hAlign = "RIGHT"
            out.append(t)
        elif kind == "fig":
            path = (figs or {}).get(v) or (figs or {}).get(str(v))
            if path:
                try:
                    from reportlab.lib.utils import ImageReader
                    iw, ih = ImageReader(path).getSize()
                    mw, mh = W * 0.62, fs * 16
                    k = min(mw / iw, mh / ih, 1.6)
                    im = Image(path, width=iw * k, height=ih * k)
                    im.hAlign = "CENTER"
                    out.append(im)
                    out.append(Paragraph(f"<i>Figure {v}</i>", ParagraphStyle("c", parent=st(fs - 1.5), alignment=1)))
                except Exception:                              # noqa: BLE001
                    out.append(Paragraph(f"[Figure {v}]", base))
            else:
                out.append(Paragraph(f"[Figure {v} — not uploaded]", base))
    return out or [Paragraph("", base)]


def _q_body(paper, qs):
    import exammath as X
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import KeepTogether, Paragraph, Spacer, Table, TableStyle

    def fn(st, fs, W):
        figs = paper.get("figs") or {}
        lm = lmap_of(qs)
        ins = _esc(paper["instruction"].rstrip())
        if not re.search(r"(?i)equal marks", ins):
            ins += "<br/>All questions carry equal marks."
        first, _, second = ins.partition("<br/>")
        out = [Paragraph(f"<b><i>Instruction: {first}</i></b>", st(fs, True, 0, True)),
               Table([[Paragraph(f"<b><i>{second}</i></b>", st(fs, True, 0, True)),
                       Paragraph(f"<b><i>Time Allowed: {_esc(paper['time'])}</i></b>", st(fs, True, 2, True))]],
                     colWidths=[W * 0.65, W * 0.35], style=[("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
                                                            ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                                            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                                            ("TOPPADDING", (0, 0), (-1, -1), 0)]),
               Spacer(1, fs * 0.5)]
        rows, block = [], []
        cw = [fs * 3.6, W - fs * 3.6 - fs * 6.4, fs * 6.4]

        def flush():
            if rows:
                t = Table(list(rows), colWidths=cw)
                t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 1),
                                       ("RIGHTPADDING", (0, 0), (-1, -1), 1), ("TOPPADDING", (0, 0), (-1, -1), 0.6),
                                       ("BOTTOMPADDING", (0, 0), (-1, -1), 0.6)]))
                block.append(t)
                rows.clear()

        for kind, lab, text, marks, depth in q_lines(qs):
            if kind == "pre":
                flush()
                bl = X.blocks(text, lm, pre=True)
                fl = []
                for k2, (bk, bv) in enumerate(bl):
                    if k2 == 0 and bk == "p" and len(X.plain(bv)) <= 90 and not X.plain(bv).rstrip().endswith("."):
                        fl.append(Paragraph("<b>" + X.rl(bv, fs) + "</b>", st(fs, True)))   # the lecturer's heading
                    else:
                        fl += _flow([(bk, bv)], st, fs, W, figs)
                out += [KeepTogether(fl), Spacer(1, fs * 0.3)]
                continue
            if kind == "gap":
                flush()
                out += [KeepTogether(list(block)), Spacer(1, fs * 0.45)]
                block.clear()
                continue
            if kind == "in":
                gap = fs * (1.4 if depth == 3 else 3.2)
                fl = _flow(X.blocks(text, lm), st, fs, cw[1], figs)
                lab_p = Paragraph(_esc(lab), st(fs))
                inner_t = Table([[lab_p, fl]], colWidths=[fs * 2.2, cw[1] - gap - fs * 2.2])
                inner_t.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0),
                                             ("BOTTOMPADDING", (0, 0), (-1, -1), 0), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
                wrap = Table([["", inner_t]], colWidths=[gap, cw[1] - gap])
                wrap.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                          ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
                rows.append(["", wrap, Paragraph(f"<b>{mk(marks)}</b>", st(fs, True, 2))])
                continue
            ind = 0 if depth < 2 else fs * 1.2
            lb = "<b>" + _esc(lab) + "</b>"
            # (a) (b) line up under "1. (a)"; (i) (ii) a little further in
            cell_l = Paragraph(lb, ParagraphStyle("l", parent=st(fs, True), alignment=2 if "(" in lab else 0))
            rows.append([cell_l, _flow(X.blocks(text, lm), st, fs, cw[1], figs, ind),
                         Paragraph(f"<b>{mk(marks)}</b>", st(fs, True, 2))])
        flush()
        if block:
            out.append(KeepTogether(list(block)))
        return out
    return fn


def _g_body(paper, qs, answers):
    import exammath as X
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph, Spacer, Table, TableStyle

    def fn(st, fs, W):
        out = [Paragraph("<b><i>MARKING GUIDE AND SOLUTIONS</i></b>", st(fs + 0.5, True, 1, True)), Spacer(1, 4)]
        for kind, lab, marks, ans in g_lines(qs, answers):
            if kind == "head":
                out.append(Spacer(1, 3))
                if marks is not None:
                    t = Table([[Paragraph(f"<b>{lab}</b>", st(fs, True)), Paragraph(f"<b>{mk(marks)}</b>", st(fs, True, 2))]],
                              colWidths=[W * 0.7, W * 0.3])
                    t.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0)]))
                    out.append(t)
                else:
                    out.append(Paragraph(f"<b>{lab}</b>", st(fs, True)))
            elif kind in ("part", "sub"):
                ind = 10 if kind == "part" else 24
                t = Table([[Paragraph(f"<b>{lab}</b>", ParagraphStyle("k", parent=st(fs, True), leftIndent=ind)),
                            Paragraph(f"<b>{mk(marks)}</b>" if marks is not None else "", st(fs, True, 2))]],
                          colWidths=[W * 0.7, W * 0.3])
                t.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 1),
                                       ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
                out.append(t)
            else:
                import mathfmt as MF
                if not ans:
                    out.append(Paragraph(DOTS, ParagraphStyle("a", parent=st(fs - 0.2), leftIndent=36)))
                    continue
                for k, txt, m in MF.items(ans):
                    if k == "eq":
                        t = _eq_flow(txt, fs - 0.2, W - 36, st(fs - 0.2), m)
                        t.hAlign = "RIGHT"
                        out.append(t)
                        continue
                    para = Paragraph(X.rl(X.runs(txt), fs) or "&nbsp;", st(fs - 0.2))
                    t = Table([[para, Paragraph(f"<i>{_esc(marks_text(m))}</i>", st(fs - 0.2, False, 2)) if m else ""]],
                              colWidths=[W - 36 - fs * 6.2, fs * 6.2])
                    t.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                           ("TOPPADDING", (0, 0), (-1, -1), 0.3), ("BOTTOMPADDING", (0, 0), (-1, -1), 0.3),
                                           ("VALIGN", (0, 0), (-1, -1), "TOP")]))
                    t.hAlign = "RIGHT"
                    out.append(t)
        return out
    return fn


def html_questions(paper, qs, fig_url=None):
    """The question paper body as HTML for the preview (same layout as the PDF)."""
    import exammath as X
    from markupsafe import Markup, escape
    lm = lmap_of(qs)

    def flow(bl, depth=0):
        h = []
        for kind, v in bl:
            if kind == "p":
                h.append(f"<div>{X.html(v)}</div>")
            elif kind == "formula":
                h.append(f'<div class="xp-f">{X.html(v)}</div>')
            elif kind == "eq":
                import mathfmt as MF
                h.append(f'<div class="xp-f">{MF.html(v)}</div>')
            elif kind == "data":
                h += [f'<div class="xp-d">{";&nbsp;&nbsp;&nbsp; ".join(X.html(it) for it in row)}</div>' for row in v]
            elif kind == "legend":
                h.append('<div class="xp-leg">' + "".join(f"<span>{X.html(a)} = {X.html(b)}</span>" for a, b in v) +
                         "</div>")
            elif kind == "fig":
                u = fig_url(v) if fig_url else None
                h.append(f'<div class="xp-fig">{f"<img src={chr(34)}{u}{chr(34)} alt=>" if u else ""}'
                         f'<i>Figure {v}</i></div>')
        return "".join(h)

    out = []
    for kind, lab, text, marks, depth in q_lines(qs):
        if kind == "pre":
            bl = X.blocks(text, lm, pre=True)
            first = ""
            if bl and bl[0][0] == "p" and len(X.plain(bl[0][1])) <= 90 and not X.plain(bl[0][1]).rstrip().endswith("."):
                first = f"<div><b>{X.html(bl[0][1])}</b></div>"
                bl = bl[1:]
            out.append(f'<div class="xp-pre">{first}{flow(bl)}</div>')
        elif kind == "gap":
            out.append('<div class="xp-gap"></div>')
        elif kind == "in":
            out.append(f'<div class="xp-row in d{depth}"><span class="l"></span><span class="t"><span class="il">'
                       f'{escape(lab)}</span>{flow(X.blocks(text, lm))}</span><span class="m">{mk(marks)}</span></div>')
        else:
            out.append(f'<div class="xp-row d{depth}"><span class="l">{escape(lab)}</span>'
                       f'<span class="t">{flow(X.blocks(text, lm))}</span><span class="m">{mk(marks)}</span></div>')
    return Markup("".join(out))


def html_guide(qs, answers):
    import exammath as X
    from markupsafe import Markup, escape
    out = []
    for kind, lab, marks, ans in g_lines(qs, answers):
        if kind == "ans":
            if not ans:
                out.append(f'<div class="xp-ga empty">{DOTS}</div>')
                continue
            import mathfmt as MF
            rows = []
            for k, txt, m in MF.items(ans):
                body = MF.html(txt) if k == "eq" else X.html(X.runs(txt))
                rows.append(f'<div class="xp-gl {"eq" if k == "eq" else ""}"><span class="t">{body}</span>'
                            f'<span class="m">{escape(marks_text(m))}</span></div>')
            out.append(f'<div class="xp-ga">{"".join(rows)}</div>')
        else:
            out.append(f'<div class="xp-gk g-{kind}"><b>{escape(lab)}</b><b>{mk(marks)}</b></div>')
    return Markup("".join(out))


def page_count(buf):
    from pypdf import PdfReader
    buf.seek(0)
    n = len(PdfReader(buf).pages)
    buf.seek(0)
    return n


def paper_pdf(info, paper, qs, logo, limit=2):
    """The question paper, never more than `limit` A4 pages: the font is reduced step by step until it fits."""
    fs = 11.5
    while True:
        buf = _pdf(info, _q_body(paper, qs), fs, logo)
        n = page_count(buf)
        if n <= limit or fs <= 6.5:
            return buf, fs, n
        fs = round(fs - 0.5, 1)


def guide_pdf(info, paper, qs, answers, logo):
    return _pdf(info, _g_body(paper, qs, answers), 10.5, logo)


def _docx_head(doc, info, logo):
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Mm, Pt

    t = doc.add_table(rows=1, cols=3)
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    widths = [Mm(26), Mm(126), Mm(26)]
    for c, w in zip(t.rows[0].cells, widths):
        c.width = w
    if logo:
        try:
            t.rows[0].cells[0].paragraphs[0].add_run().add_picture(logo, width=Mm(22))
        except Exception:                                      # noqa: BLE001
            pass
    cell = t.rows[0].cells[1]
    lines = [(info["inst"].upper(), 13), (info["school"], 10.5), (info["dept"].upper(), 10.5), (info["exam_line"], 10.5)]
    for i, (txt, size) in enumerate(lines):
        p = cell.paragraphs[0] if i == 0 else cell.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_after = Pt(0)
        r = p.add_run(txt)
        r.bold = True
        r.font.size = Pt(size)
        r.font.name = "Times New Roman"
    two = doc.add_table(rows=2, cols=2)
    vals = [[f"Course: {info['title_c'].upper()}", f"Code: {info['code']}"],
            [f"Level: {info['level'].upper()}", f"COURSE UNITS: {info['units']}"]]
    for ri, row in enumerate(vals):
        for ci, txt in enumerate(row):
            p = two.rows[ri].cells[ci].paragraphs[0]
            p.paragraph_format.space_after = Pt(0)
            r = p.add_run(txt)
            r.bold = True
            r.font.size = Pt(10)
            r.font.name = "Times New Roman"
    p = doc.add_paragraph()
    pPr = p._p.get_or_add_pPr()
    bd = OxmlElement("w:pBdr")
    b = OxmlElement("w:bottom")
    for k, v in (("w:val", "single"), ("w:sz", "18"), ("w:space", "1"), ("w:color", "000000")):
        b.set(qn(k), v)
    bd.append(b)
    pPr.append(bd)
    p.paragraph_format.space_after = Pt(3)


def _docx_doc():
    import docx
    from docx.shared import Mm
    d = docx.Document()
    sec = d.sections[0]
    sec.page_height, sec.page_width = Mm(297), Mm(210)
    sec.left_margin = sec.right_margin = Mm(16)
    sec.top_margin = sec.bottom_margin = Mm(11)
    st = d.styles["Normal"]
    st.font.name = "Times New Roman"
    return d


def _para(doc, parts, size, align=None, indent=None):
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Mm, Pt
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(1)
    if indent:
        p.paragraph_format.left_indent = Mm(indent)
    if align == "right":
        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    elif align == "center":
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for txt, bold, italic in parts:
        r = p.add_run(txt)
        r.bold, r.italic = bold, italic
        r.font.size = Pt(size)
        r.font.name = "Times New Roman"
    return p


def _add_tab(p, mm_pos):
    from docx.enum.text import WD_TAB_ALIGNMENT
    from docx.shared import Mm
    p.paragraph_format.tab_stops.add_tab_stop(Mm(mm_pos), WD_TAB_ALIGNMENT.RIGHT)


def _para_runs(doc, label, rs, marks, fs, indent=0, align=None, bold_all=False):
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Mm, Pt
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(1)
    if indent:
        p.paragraph_format.left_indent = Mm(indent)
    if align == "center":
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER

    def add(t, bold=False, italic=False, sub=False, sup=False):
        r = p.add_run(t)
        r.bold, r.italic = bold, italic
        if sub:
            r.font.subscript = True
        elif sup:
            r.font.superscript = True
        r.font.size = Pt(fs)
        r.font.name = "Times New Roman"
    if label:
        add(label + "\t", True)
    for t, st in rs:
        add(t, bold_all, st == "i", st == "sub", st == "sup")
    if marks is not None:
        add("\t" + mk(marks), True)
    _add_tab(p, 178)
    if label:
        p.paragraph_format.tab_stops.add_tab_stop(Mm(indent + 11))
    return p


def _docx_eq(doc, tex, marks, fs, indent=0):
    """A real Word equation, centred, with its marks on the right."""
    import mathfmt as MF
    from docx.enum.text import WD_TAB_ALIGNMENT
    from docx.shared import Mm, Pt
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(1)
    p.paragraph_format.space_before = Pt(1)
    if indent:
        p.paragraph_format.left_indent = Mm(indent)
    p.paragraph_format.tab_stops.add_tab_stop(Mm((178 + indent) / 2), WD_TAB_ALIGNMENT.CENTER)
    p.paragraph_format.tab_stops.add_tab_stop(Mm(178), WD_TAB_ALIGNMENT.RIGHT)
    r = p.add_run("\t")
    r.font.size = Pt(fs)
    try:
        p._p.append(MF.omml(tex, display=False))
    except Exception:                                          # noqa: BLE001 - the text when Word maths fails
        r2 = p.add_run(MF.plain(tex))
        r2.font.size = Pt(fs)
        r2.font.name = "Times New Roman"
    if marks:
        r3 = p.add_run("\t" + marks_text(marks))
        r3.italic = True
        r3.font.size = Pt(fs)
        r3.font.name = "Times New Roman"
    return p


def _docx_flow(doc, bl, fs, figs, indent, label="", marks=None):
    """Blocks -> Word paragraphs; the label and the marks go on the first line."""
    import exammath as X
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Mm, Pt
    first = True

    def lab():
        nonlocal first
        if first:
            first = False
            return label
        return ""
    for kind, v in bl:
        if kind == "p":
            _para_runs(doc, lab(), v, marks if first else None, fs, indent if not label else indent)
        elif kind == "formula":
            _para_runs(doc, lab(), v, None, fs, indent, "center")
        elif kind == "eq":
            _docx_eq(doc, v, None, fs, indent)
        elif kind == "data":
            for row in v:
                rs = []
                for k, it in enumerate(row):
                    if k:
                        rs.append((";     ", ""))
                    rs += it
                _para_runs(doc, lab(), rs, None, fs, indent + 6)
        elif kind == "legend":
            t = doc.add_table(rows=0, cols=2)
            for i in range(0, len(v), 2):
                cells = t.add_row().cells
                for j, (a, b) in enumerate(v[i:i + 2]):
                    para = cells[j].paragraphs[0]
                    para.paragraph_format.space_after = Pt(0)
                    for tt, stl in a + [(" = ", "")] + b:
                        r = para.add_run(tt)
                        r.italic = stl == "i"
                        if stl == "sub":
                            r.font.subscript = True
                        elif stl == "sup":
                            r.font.superscript = True
                        r.font.size = Pt(fs)
                        r.font.name = "Times New Roman"
        elif kind == "fig":
            path = (figs or {}).get(v) or (figs or {}).get(str(v))
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            if path:
                try:
                    from PIL import Image as PI
                    w, h = PI.open(path).size
                    wmm = min(110, 60 * w / max(h, 1))
                    p.add_run().add_picture(path, width=Mm(wmm))
                except Exception:                              # noqa: BLE001
                    p.add_run(f"[Figure {v}]")
            cap = doc.add_paragraph()
            cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
            r = cap.add_run(f"Figure {v}")
            r.italic = True
            r.font.size = Pt(fs - 1.5)
    if first and (label or marks is not None):
        _para_runs(doc, label, [], marks, fs, indent)


def paper_docx_into(doc, info, paper, qs, logo, fs):
    import exammath as X
    _docx_head(doc, info, logo)
    ins = paper["instruction"].rstrip()
    p = _para(doc, [(f"Instruction: {ins}", True, True), ("\t", False, False),
                    (f"Time Allowed: {paper['time']}", True, True)], fs)
    _add_tab(p, 178)
    if not re.search(r"(?i)equal marks", ins):
        _para(doc, [("All questions carry equal marks.", True, True)], fs)
    lm = lmap_of(qs)
    figs = paper.get("figs") or {}
    for kind, lab, text, marks, depth in q_lines(qs):
        if kind == "pre":
            bl = X.blocks(text, lm, pre=True)
            if bl and bl[0][0] == "p" and len(X.plain(bl[0][1])) <= 90 and not X.plain(bl[0][1]).rstrip().endswith("."):
                _para_runs(doc, "", bl[0][1], None, fs, bold_all=True)
                bl = bl[1:]
            _docx_flow(doc, bl, fs, figs, 0)
        elif kind == "gap":
            _para(doc, [("", False, False)], fs * 0.5)
        elif kind == "in":
            _docx_flow(doc, X.blocks(text, lm), fs, figs, 8 if depth == 3 else 16, lab, marks)
        else:
            _docx_flow(doc, X.blocks(text, lm), fs, figs, 0 if depth < 2 else 6, lab, marks)


def guide_docx_into(doc, info, paper, qs, answers, logo):
    import exammath as X
    _docx_head(doc, info, logo)
    _para(doc, [("MARKING GUIDE AND SOLUTIONS", True, True)], 11, "center")
    for kind, lab, marks, ans in g_lines(qs, answers):
        if kind == "head":
            p = _para(doc, [(lab, True, False)] + ([("\t" + mk(marks), True, False)] if marks is not None else []), 10.5)
            _add_tab(p, 178)
        elif kind in ("part", "sub"):
            p = _para(doc, [(lab, True, False)] + ([("\t" + mk(marks), True, False)] if marks is not None else []), 10.5,
                      indent=4 if kind == "part" else 9)
            _add_tab(p, 178)
        else:
            import mathfmt as MF
            if not ans:
                _para_runs(doc, "", X.runs(DOTS), None, 10.5, 14)
                continue
            for k, txt, m in MF.items(ans):
                if k == "eq":
                    _docx_eq(doc, txt, m, 10.5, 14)
                else:
                    p = _para_runs(doc, "", X.runs(txt), None, 10.5, 14)
                    if m:
                        r = p.add_run("\t" + marks_text(m))
                        r.italic = True
                        from docx.shared import Pt
                        r.font.size = Pt(10.5)
                        r.font.name = "Times New Roman"


def to_docx(fill):
    d = _docx_doc()
    fill(d)
    buf = io.BytesIO()
    d.save(buf)
    buf.seek(0)
    return buf


def page_break(doc):
    from docx.enum.text import WD_BREAK
    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)


def to_xlsx(items):
    """items: [(sheet title, info, rows [(label, text, marks)], heading_extra)] -> one workbook."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font
    wb = Workbook()
    wb.remove(wb.active)
    used = set()
    for title, info, rows, extra in items:
        t = re.sub(r"[\\/*?:\[\]]", "-", title)[:28] or "Paper"
        while t in used:
            t = t[:25] + f"_{len(used)}"
        used.add(t)
        ws = wb.create_sheet(t)
        for i, line in enumerate([info["inst"].upper(), info["school"], info["dept"].upper(), info["exam_line"]], 1):
            ws.cell(row=i, column=1, value=line).font = Font(bold=True, size=13 if i == 1 else 11)
            ws.merge_cells(start_row=i, start_column=1, end_row=i, end_column=3)
            ws.cell(row=i, column=1).alignment = Alignment(horizontal="center")
        ws.append([f"Course: {info['title_c'].upper()}", "", f"Code: {info['code']}"])
        ws.append([f"Level: {info['level'].upper()}", "", f"COURSE UNITS: {info['units']}"])
        for r in (5, 6):
            for c in (1, 3):
                ws.cell(row=r, column=c).font = Font(bold=True)
        for e in extra:
            ws.append([e, "", ""])
            ws.cell(row=ws.max_row, column=1).font = Font(bold=True, italic=True)
        ws.append(["", "", ""])
        for lab, text, marks in rows:
            ws.append([lab, text, mk(marks)])
            ws.cell(row=ws.max_row, column=1).font = Font(bold=True)
            ws.cell(row=ws.max_row, column=3).font = Font(bold=True)
            ws.cell(row=ws.max_row, column=2).alignment = Alignment(wrap_text=True, vertical="top")
        ws.column_dimensions["A"].width = 14
        ws.column_dimensions["B"].width = 80
        ws.column_dimensions["C"].width = 13
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def q_rows(qs):
    import exammath as X
    lm = lmap_of(qs)
    rows = []
    for kind, lab, text, marks, depth in q_lines(qs):
        if kind == "pre":
            rows.append(("", "\n".join(X.blocks_plain(X.blocks(text, lm, pre=True))), None))
        elif kind in ("q", "in"):
            rows.append((lab if kind == "q" else "", ("    " + lab + " " if kind == "in" else "") +
                         "\n".join(X.blocks_plain(X.blocks(text, lm))), marks))
    return rows


def g_rows(qs, answers):
    import exammath as X
    rows = []
    for kind, lab, marks, ans in g_lines(qs, answers):
        if kind == "ans":
            import mathfmt as MF
            rows.append(("", "\n".join((MF.plain(t) if k == "eq" else X.plain(X.runs(t))) + (
                "  " + marks_text(m) if m else "") for k, t, m in MF.items(ans or "")), None))
        else:
            rows.append(({"head": "", "part": "   ", "sub": "      "}[kind] + lab, "", marks))
    return rows


def text_of_upload(filename, data):
    """Words of an uploaded Word / PDF question paper (diagrams are not carried — the original is kept)."""
    name = (filename or "").lower()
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
                    seen, cells = set(), []
                    for c in tr.cells:
                        if id(c._tc) not in seen:
                            seen.add(id(c._tc))
                            cells.append(c.text.strip())
                    lines.append("  ".join(x for x in cells if x))
        return "\n".join(lines)
    if name.endswith(".pdf"):
        import pdfplumber
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            return "\n".join((p.extract_text() or "") for p in pdf.pages)
    return data.decode("utf-8", "ignore")


def upload_with_figs(filename, data, outdir):
    """Text of an uploaded Word / PDF paper WITH its drawings: every picture / diagram is saved in outdir as
    fig<n>.png and a line "[Figure n]" is put where it was in the paper."""
    import os
    os.makedirs(outdir, exist_ok=True)
    name = (filename or "").lower()
    n = 0

    def save_png(blob):
        nonlocal n
        from PIL import Image
        try:
            im = Image.open(io.BytesIO(blob))
            im.load()
        except Exception:                                      # noqa: BLE001 - e.g. a Word drawing (EMF) — skipped
            return None
        if im.width < 24 or im.height < 24:
            return None
        n += 1
        if im.mode not in ("RGB", "RGBA", "L"):
            im = im.convert("RGBA")
        im.save(os.path.join(outdir, f"fig{n}.png"))
        return n

    if name.endswith(".docx"):
        import docx
        d = docx.Document(io.BytesIO(data))
        rels = d.part.related_parts
        lines = []

        def pics(el):
            out = []
            for x in el.iter():
                tag = x.tag.split("}")[-1]
                if tag in ("blip", "imagedata"):
                    rid = next((v for k, v in x.attrib.items() if k.endswith("}embed") or k.endswith("}id")), None)
                    if rid and rid in rels:
                        k = save_png(rels[rid].blob)
                        if k:
                            out.append(f"[Figure {k}]")
            return out
        for child in d.element.body.iterchildren():
            tag = child.tag.split("}")[-1]
            if tag == "p":
                t = "".join(x.text or "" for x in child.iter() if x.tag.endswith("}t"))
                if t.strip():
                    lines.append(t)
                lines += pics(child)
            elif tag == "tbl":
                tbl = __import__("docx.table", fromlist=["Table"]).Table(child, d)
                for tr in tbl.rows:
                    seen, cells = set(), []
                    for c in tr.cells:
                        if id(c._tc) not in seen:
                            seen.add(id(c._tc))
                            cells.append(c.text.strip())
                    lines.append("  ".join(x for x in cells if x))
                lines += pics(child)
        return "\n".join(lines)
    if name.endswith(".pdf"):
        import pdfplumber
        out = []
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            for page in pdf.pages:
                boxes = [(im["x0"], im["top"], im["x1"], im["bottom"]) for im in page.images]
                vec = [(o["x0"], o["top"], o["x1"], o["bottom"]) for o in (page.curves + page.rects + page.lines)]
                clusters = []
                for b in vec:                                  # group the lines of one drawing together
                    b = list(b)
                    merged = True
                    while merged:
                        merged = False
                        for c in clusters:
                            if b[0] - 6 <= c[2] and c[0] - 6 <= b[2] and b[1] - 6 <= c[3] and c[1] - 6 <= b[3]:
                                b = [min(b[0], c[0]), min(b[1], c[1]), max(b[2], c[2]), max(b[3], c[3])]
                                clusters.remove(c)
                                merged = True
                                break
                    clusters.append(b)
                words = page.extract_words()
                for c in clusters:
                    w, h = c[2] - c[0], c[3] - c[1]
                    inside = sum(1 for x in words if x["x0"] >= c[0] - 2 and x["x1"] <= c[2] + 2 and x["top"] >= c[1] - 2
                                 and x["bottom"] <= c[3] + 2)
                    if w > 40 and h > 40 and inside <= 25 and w < page.width * 0.95:
                        boxes.append(tuple(c))
                figs = []
                for b in sorted(boxes, key=lambda b: b[1]):
                    if any(b[0] >= f[0] - 2 and b[2] <= f[2] + 2 and b[1] >= f[1] - 2 and b[3] <= f[3] + 2 for f in figs):
                        continue
                    figs.append(b)
                items = []
                for ln in page.extract_text_lines() if hasattr(page, "extract_text_lines") else []:
                    cy = (ln["top"] + ln["bottom"]) / 2
                    if any(f[1] <= cy <= f[3] and ln["x0"] >= f[0] - 4 and ln["x1"] <= f[2] + 4 for f in figs):
                        continue                                # labels inside a drawing stay in the drawing
                    items.append((ln["top"], ln["text"]))
                for f in figs:
                    try:
                        bb = (max(0, f[0] - 4), max(0, f[1] - 4), min(page.width, f[2] + 4), min(page.height, f[3] + 4))
                        buf = io.BytesIO()
                        page.crop(bb).to_image(resolution=170).original.save(buf, "PNG")
                        k = save_png(buf.getvalue())
                        if k:
                            items.append((f[1], f"[Figure {k}]"))
                    except Exception:                          # noqa: BLE001
                        continue
                if not items:
                    items = [(0, page.extract_text() or "")]
                out += [t for _y, t in sorted(items, key=lambda x: x[0])]
        return "\n".join(out)
    return data.decode("utf-8", "ignore")


def renumber_figs(text, folder):
    """After the heading lines are dropped: figures numbered 1, 2, 3 … in the order they appear; unused removed."""
    import os
    import exammath as X
    used = []
    for ln in text.split("\n"):
        m = X.FIG_RE.match(ln)
        if m and int(m.group(1)) not in used:
            used.append(int(m.group(1)))
    mp = {old: i for i, old in enumerate(used, 1)}
    tmp = {}
    for old, new in mp.items():
        src = os.path.join(folder, f"fig{old}.png")
        if os.path.exists(src):
            dst = os.path.join(folder, f"_tmp{new}.png")
            os.replace(src, dst)
            tmp[new] = dst
    for f in os.listdir(folder):
        if re.fullmatch(r"fig\d+\.png", f):
            os.remove(os.path.join(folder, f))
    for new, path in tmp.items():
        os.replace(path, os.path.join(folder, f"fig{new}.png"))
    return "\n".join(f"[Figure {mp[int(X.FIG_RE.match(ln).group(1))]}]" if X.FIG_RE.match(ln) else ln
                     for ln in text.split("\n"))


def figs_in(folder):
    import os
    out = {}
    if os.path.isdir(folder):
        for f in os.listdir(folder):
            m = re.fullmatch(r"fig(\d+)\.png", f)
            if m:
                out[int(m.group(1))] = os.path.join(folder, f)
    return out


def strip_heading(text):
    """Drop the heading lines of an uploaded paper (institution, course, level, instruction ...) — the app
    writes its own heading."""
    out, started = [], False
    for line in text.split("\n"):
        if not started:
            if Q_RE.match(line) and not re.search(r"(?i)semester|session|examination", line):
                started = True
            else:
                continue
        out.append(line)
    return "\n".join(out) if out else text


# ------------------------------------------------- question bank: reuse (v4.5) --
ROMAN = ["i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi", "xii"]
LETTERS = "abcdefgh"


def _m(v):
    if v is None:
        return ""
    v = float(v)
    return f" ({v:g} mark{'' if v == 1 else 's'})"


def tag_answers(qs, answers):
    """Attach the marking-guide answers to every question / part / sub-part, so they travel with them."""
    for q in qs:
        n = q["n"]
        q["_ans"] = answers.get(f"{n}||", "") if not q["parts"] else ""
        for p in q["parts"]:
            p["_ans"] = answers.get(f"{n}|{p['label']}|", "") if not p["subs"] else ""
            p["_stem"] = q["text"]
            for s in p["subs"]:
                s["_ans"] = answers.get(f"{n}|{p['label']}|{s['label']}", "")
                s["_stem"] = p["text"]
                s["_qstem"] = q["text"]
    return qs


def find(qs, key):
    """'3' -> question 3, '3|a' -> its part (a), '3|a|ii' -> its sub-part (ii) (part label may be '')."""
    bits = key.split("|")
    q = next((x for x in qs if str(x["n"]) == bits[0]), None)
    if q is None or len(bits) == 1:
        return q
    p = next((x for x in q["parts"] if x["label"] == bits[1]), None)
    if p is None or len(bits) == 2:
        return p
    return next((x for x in p["subs"] if x["label"] == bits[2]), None)


def item_keys(qs):
    """Every pickable item of a paper: [(key, kind, label, text)] — questions, parts and sub-parts."""
    out = []
    for q in qs:
        out.append((str(q["n"]), "q", f"Question {q['n']}", q["text"] or (q["parts"][0]["text"] if q["parts"] else "")))
        for p in q["parts"]:
            if p["label"]:
                out.append((f"{q['n']}|{p['label']}", "p", f"{q['n']}({p['label']})", p["text"]))
            for s in p["subs"]:
                out.append((f"{q['n']}|{p['label']}|{s['label']}", "s",
                            f"{q['n']}{'(' + p['label'] + ')' if p['label'] else ''}({s['label']})", s["text"]))
    return out


def _new_q():
    return {"n": 0, "text": "", "marks": None, "parts": [], "_ans": ""}


def _as_part(q):
    """A whole question with no parts, made into a part."""
    return {"label": "x", "text": q["text"], "marks": q["marks"], "subs": [], "_ans": q.get("_ans", "")}


def build_question(items):
    """items: [(kind, obj)] picked for ONE new question, in order. Whole questions, parts and sub-parts
    are put together; the labels are made again afterwards."""
    import copy
    q = _new_q()
    for kind, o in items:
        o = copy.deepcopy(o)
        empty = not q["text"] and not q["parts"]
        if kind == "q":
            if empty:
                q.update(text=o["text"], marks=o["marks"] if not o["parts"] else None, parts=o["parts"],
                         _ans=o.get("_ans", ""))
            else:
                if not q["parts"] and q["text"]:
                    q["parts"].append(_as_part(q))
                    q.update(text="", marks=None, _ans="")
                if o["parts"]:
                    if o["text"] and o["parts"][0]["text"] == "" and o["parts"][0]["subs"]:
                        o["parts"][0]["text"] = o["text"]
                    elif o["text"]:
                        o["parts"].insert(0, {"label": "x", "text": o["text"], "marks": None, "subs": [], "_ans": ""})
                    q["parts"] += o["parts"]
                else:
                    q["parts"].append(_as_part(o))
        elif kind == "p":
            if empty:
                q["text"] = o.get("_stem", "")
            elif not q["parts"] and q["text"] and (q.get("_ans") or q.get("marks") is not None or q.get("_whole")):
                q["parts"].append(_as_part(q))
                q.update(text="", marks=None, _ans="")
            if not o["label"]:
                o["label"] = "x"
            q["parts"].append(o)
        else:                                               # a sub-part
            last = q["parts"][-1] if q["parts"] else None
            if last is not None and last["subs"]:
                last["subs"].append(o)
            elif last is None and empty:
                q["text"] = o.get("_qstem", "")
                q["parts"].append({"label": "x" if o.get("_stem") else "", "text": o.get("_stem", ""), "marks": None,
                                   "subs": [o], "_ans": ""})
            else:
                q["parts"].append({"label": "x", "text": o.get("_stem", ""), "marks": None, "subs": [o], "_ans": ""})
        if kind == "q" and empty and not q["parts"]:
            q["_whole"] = True
    _relabel(q)
    return q


def _relabel(q):
    ps = q["parts"]
    if len(ps) == 1 and not q["text"] and ps[0]["text"]:      # one part alone -> the question itself
        p = ps[0]
        if p["subs"]:
            q["text"], p["label"], p["text"] = p["text"], "", ""
        else:
            q.update(text=p["text"], marks=p["marks"], _ans=p.get("_ans", ""), parts=[])
            return
    if not (len(ps) == 1 and ps[0]["label"] == "" and not ps[0]["text"]):
        for i, p in enumerate(ps):
            p["label"] = LETTERS[i] if i < len(LETTERS) else f"{LETTERS[-1]}{i}"
    for p in ps:
        for j, s in enumerate(p["subs"]):
            s["label"] = ROMAN[j] if j < len(ROMAN) else str(j + 1)
        if p["subs"]:
            p["_ans"] = ""


def to_text(qs):
    """Questions -> the typed form the app reads (numbers, (a), (i), marks)."""
    out = []
    for q in qs:
        n = q["n"]
        lines = []
        if q["text"]:
            lines.append(f"{n}. {q['text']}{_m(q['marks']) if not q['parts'] else ''}")
        for p in q["parts"]:
            if p["label"]:
                if p["subs"] and not p["text"]:
                    first = p["subs"][0]
                    lines.append(f"({p['label']}) ({first['label']}) {first['text']}{_m(first['marks'])}")
                    lines += [f"({s['label']}) {s['text']}{_m(s['marks'])}" for s in p["subs"][1:]]
                    continue
                lines.append(f"({p['label']}) {p['text']}{_m(p['marks']) if not p['subs'] else ''}")
            lines += [f"({s['label']}) {s['text']}{_m(s['marks'])}" for s in p["subs"]]
        if not lines:
            continue
        if not q["text"]:
            lines[0] = f"{n}. {lines[0]}"
        if q.get("pre"):
            out += q["pre"].split("\n")
        out += lines
    return "\n".join(out)


def answers_of(qs):
    a = {}
    for q in qs:
        n = q["n"]
        if not q["parts"] and q.get("_ans"):
            a[f"{n}||"] = q["_ans"]
        for p in q["parts"]:
            if not p["subs"] and p.get("_ans"):
                a[f"{n}|{p['label']}|"] = p["_ans"]
            for s in p["subs"]:
                if s.get("_ans"):
                    a[f"{n}|{p['label']}|{s['label']}"] = s["_ans"]
    return a


def finish(qs):
    """Number the questions 1, 2, 3 … -> (body text, answers)."""
    qs = [q for q in qs if q["text"] or q["parts"]]
    for i, q in enumerate(qs, 1):
        q["n"] = i
    return to_text(qs), answers_of(qs)


def reorder(qs, targets):
    """targets {old number: new number}. Moved questions go exactly where they are sent; the others fill
    the free places in their old order. (1 -> 6 and 2 -> 7 on a 7-question paper: 3 4 5 6 7 1 2)."""
    k = len(qs)
    slots = [None] * k
    moved = sorted(((t, q["n"], q) for q in qs for t in [targets.get(q["n"])] if t and t != q["n"]),
                   key=lambda x: (x[0], x[1]))
    for t, _n, q in moved:
        i = min(max(t, 1), k) - 1
        for j in list(range(i, k)) + list(range(0, i)):
            if slots[j] is None:
                slots[j] = q
                break
    rest = iter(q for q in qs if not (targets.get(q["n"]) and targets.get(q["n"]) != q["n"]))
    return [s if s is not None else next(rest) for s in slots]
