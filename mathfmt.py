"""3.0 Nov: textbook maths on exam papers and marking guides.

A formula is written in LaTeX between $$ … $$ on its own line (the AI writes it that way), or as plain typing
(sqrt(80^2 + (-60)^2) = 100 km/h, V_C * 6 - 30 * 3 = 0 => V_C = 15 kN, theta = arctan(60/80) …) which is turned
into LaTeX here. It is drawn the same everywhere:
  * on screen and in the PDF: one vector drawing (ziamath, offline) with a real root sign, stacked fractions, boxes;
  * in Word: a real Word equation (editable);
  * in Excel: plain text.
Ordinary sentences keep the normal text look (subscripts / Greek letters by exammath).
"""
import functools
import re

import exammath as X

MARKS_RE = re.compile(r"\(\s*(\d+(?:\.\d+)?|\d*\s*½|\d+\s*1/2)\s*marks?\s*\)", re.I)
DISPLAY_RE = re.compile(r"^\s*(?:\$\$(.+?)\$\$|\\\[(.+?)\\\])\s*[.,;]?\s*$")
FUNCS = {"sin", "cos", "tan", "sec", "cot", "log", "ln", "exp", "max", "min", "sinh", "cosh", "tanh", "lim"}
GREEK = set(X.GREEK)
UNITS = {"mm", "cm", "km", "kN", "MN", "kPa", "MPa", "GPa", "Pa", "kg", "kW", "kJ", "rad", "hr", "hrs", "min", "sec",
         "mins", "Nm", "kNm", "litres", "liters", "tonnes", "m", "N", "s", "h", "g", "W", "J", "l"}
NOT_MATH_WORDS = {"marks", "mark"}


# --------------------------------------------------------------- plain -> LaTeX ----
def _balanced(s, i):
    """s[i] == '(' -> index after the matching ')' (or len(s))."""
    depth = 0
    for j in range(i, len(s)):
        if s[j] == "(":
            depth += 1
        elif s[j] == ")":
            depth -= 1
            if depth == 0:
                return j + 1
    return len(s)


def _funcs(s):
    """sqrt(x) -> \\sqrt{x};  arctan(x) / tan^-1(x) -> \\tan^{-1}(x);  |x| kept."""
    out, i = "", 0
    while i < len(s):
        m = re.match(r"(sqrt|√)\s*\(", s[i:])
        if m and (i == 0 or not s[i - 1].isalpha()):
            j = i + m.end() - 1
            k = _balanced(s, j)
            out += r"\sqrt{" + _funcs(s[j + 1:k - 1]) + "}"
            i = k
            continue
        m = re.match(r"√\s*([0-9.]+|[A-Za-z])", s[i:])
        if m:
            out += r"\sqrt{" + m.group(1) + "}"
            i += m.end()
            continue
        out += s[i]
        i += 1
    s = out
    s = re.sub(r"\barc(sin|cos|tan)\b", r"\1^{-1}", s)
    s = re.sub(r"\b(sin|cos|tan)\s*\^\s*\(?-\s*1\)?", r"\1^{-1}", s)
    s = re.sub(r"\b(sin|cos|tan)⁻¹", r"\1^{-1}", s)
    return s


def to_tex(s):
    """Plain typing (or LaTeX already) -> LaTeX for one formula line."""
    s = (s or "").strip().rstrip(".;,").strip()
    if not s:
        return ""
    if "\\" in s and re.search(r"\\(frac|dfrac|sqrt|boxed|text|left|times|Rightarrow|sum|theta|alpha|gamma|"
                               r"sigma|tau|phi|mu|delta|pi|cdot|circ)", s):
        return s                                          # LaTeX already
    s = s.replace("−", "-").replace("–", "-").replace("×", "*").replace("÷", "/").replace("⇒", "=>")
    s = s.replace("²", "^2").replace("³", "^3").replace("°", " degrees ").replace("≤", "<=").replace("≥", ">=")
    s = _funcs(s)
    s = re.sub(r"(?i)\bsum\s+(?=[A-Za-z])", r"\\sum ", s)
    s = re.sub(r"\s*=>\s*", r" \\Rightarrow ", s)
    s = re.sub(r"\s*->\s*", r" \\rightarrow ", s)
    s = re.sub(r"\s*<=\s*", r" \\le ", s)
    s = re.sub(r"\s*>=\s*", r" \\ge ", s)
    s = re.sub(r"\s*\+/-\s*|\s*\+-\s*", r" \\pm ", s)
    s = re.sub(r"(?<=[\d)])\s+x\s+(?=[\d(])", " * ", s)
    s = re.sub(r"\s*\*\s*", r" \\times ", s)
    s = re.sub(r"\b([FMRVHPN])([xyz])\b", r"\1_\2", s)
    s = re.sub(r"(\d)\s*(?:degrees?|deg)\b", r"\1^{\\circ}", s)
    # numbers over numbers: (60/80), 90/6 -> stacked fractions
    s = re.sub(r"(?<![\w.])(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)(?![\w.])", r"\\dfrac{\1}{\2}", s)
    # powers: x^2, x^-1, x^(n+1)
    s = re.sub(r"\^\s*\(([^()]*)\)", r"^{\1}", s)
    s = re.sub(r"\^\s*(-?\d+(?:\.\d+)?|[A-Za-z])", r"^{\1}", s)
    num = r"(\d+(?:\.\d+)?(?:\^\{[^{}]*\})?|\([^()]*\))"
    s = re.sub(num + r"\s*/\s*" + num, lambda m: "\\dfrac{" + m.group(1).strip("()") * 1 + "}{" +
               m.group(2).strip("()") + "}" if "(" in m.group(0) else m.group(0), s)
    # subscripts: V_A/B, F_AB, N_gamma, q_u
    s = re.sub(r"_([A-Z])/([A-Z])\b", r"_{\1/\2}", s)
    s = re.sub(r"_\(([^()]*)\)", r"_{\1}", s)
    s = re.sub(r"_([A-Za-z0-9]+)", lambda m: "_{" + ("\\" + m.group(1) if m.group(1) in GREEK else m.group(1)) + "}", s)
    # words: Greek names -> symbols, functions -> \sin, other words / units -> upright text
    out = []
    for tok in re.split(r"(\\[A-Za-z]+|\{|\}|[A-Za-z][A-Za-z/]*[A-Za-z]|[A-Za-z])", s):
        if not tok:
            continue
        if tok.startswith("\\") or tok in "{}":
            out.append(tok)
        elif re.fullmatch(r"[A-Za-z][A-Za-z/]*", tok):
            prev = "".join(out).rstrip()
            after_cmd = prev.endswith(("_{", "^{", "\\sqrt{"))
            if tok in GREEK:
                out.append("\\" + tok + " ")
            elif tok in FUNCS:
                out.append("\\" + tok + " ")
            elif tok in UNITS and re.search(r"\d\s+$", "".join(out)):
                out.append("\\ \\text{" + tok + "}")          # 82.2 m, 15 kN
            elif (len(tok) == 1 or tok.lower() not in SMALL_WORDS) and (len(tok) <= 2 or after_cmd or (
                    len(tok) <= 3 and tok[:1].isupper() and tok not in UNITS)):
                out.append(tok)                            # a symbol: V, F, AB, A/B, cN
            else:
                sp = "\\ " if prev and (prev[-1].isalnum() or prev[-1] in ")}|") else ""
                out.append(sp + "\\text{" + tok + "}")
        else:
            out.append(tok)
    s = "".join(out)
    s = re.sub(r"\(\s*-", "(-", s)
    s = re.sub(r"\s{2,}", " ", s).strip()
    return s


# ------------------------------------------------------------ lines -> items ----
def _marks_of(text):
    ms = MARKS_RE.findall(text)
    if not ms:
        return text, None
    t = MARKS_RE.sub("", text).strip()
    tot = 0.0
    for m in ms:
        m = m.replace(" ", "")
        tot += float(m.replace("½", ".5").replace("1/2", ".5")) if re.search(r"½|1/2", m) else float(m)
    v = f"{tot:g}".replace(".5", "½") if tot != int(tot) else f"{int(tot)}"
    return t.rstrip(" .,;"), v


SMALL_WORDS = {"of", "is", "and", "in", "at", "to", "by", "on", "or", "as", "be", "if", "it", "so", "an", "a"}


def _is_prose(tok):
    w = tok.strip(".,:;()")
    if w.lower() in SMALL_WORDS - {"a"}:
        return True
    return (len(w) >= 3 and w.isalpha() and (any(c.islower() for c in w) or len(w) > 4) and w.lower() not in FUNCS
            and w not in GREEK and w not in UNITS
            and w.lower() not in ("sum", "sqrt", "arctan", "arcsin", "arccos", "degrees", "deg"))


def _complex(s):
    return bool(re.search(r"sqrt|√|\\|\^|=>|⇒|\*|×|/|∑|(?i:\bsum\b)", s))


def _mathy(s):
    t = s.replace(" ", "")
    return bool(re.search(r"=|sqrt|√|\^|=>|⇒|\\frac|\\dfrac|\\sqrt|\\boxed", t))


def split_line(ln):
    """One line of a marking guide (or a typed formula) -> [(kind, text, marks)]; kind 't' text, 'eq' formula."""
    ln = ln.rstrip()
    if not ln.strip():
        return []
    m = DISPLAY_RE.match(ln)
    if m:
        tex = (m.group(1) or m.group(2)).strip()
        tex, mk = _marks_of(tex) if not re.search(r"\\text\{\s*\(\d", tex) else (tex, None)
        return [("eq", tex, mk)]
    if "$$" in ln:                                        # text $$formula$$ (marks)
        parts = re.split(r"\$\$(.+?)\$\$", ln)
        out = []
        for i, p in enumerate(parts):
            p2, mk = _marks_of(p)
            if i % 2:
                out.append(("eq", p.strip(), None))
            elif p2.strip(" .,;"):
                out.append(("t", p2.strip(), mk))
            elif mk and out:
                out[-1] = (out[-1][0], out[-1][1], mk)
        return out
    if "$" in ln:                                         # text with $inline$ maths: stays a text line
        t, mk = _marks_of(ln)
        return [("t", t, mk)]
    # plain typing: one or more sentences, each may end with its marks
    out = []
    for piece in re.split(r"(?<=marks\))|(?<=mark\))", ln, flags=re.I):
        piece = piece.strip()
        if not piece:
            continue
        text, mk = _marks_of(piece)
        out += _plain_piece(text, mk)
    return out


def _plain_piece(text, mk):
    if not text:
        return [("t", "", mk)] if mk else []
    if not _mathy(text):
        return [("t", text, mk)]
    # "label: formula" / "words formula" / "formula. Therefore …"
    head, body = "", text
    first_eq = min([i for i in (body.find("="), body.find("sqrt"), body.find("√")) if i >= 0] or [0])
    colon = body.rfind(":", 0, first_eq) if first_eq else -1
    if colon > 0 and not re.search(r"(?i)sum\s*\S*\s*$", body[:colon]):
        head, body = body[:colon + 1].strip(), body[colon + 1:].strip()
    else:
        toks = body.split(" ")
        idx, pos = 0, 0
        for k, tk in enumerate(toks):
            if pos + len(tk) >= first_eq:
                idx = k
                break
            pos += len(tk) + 1
        start = idx
        while start > 0 and not _is_prose(toks[start - 1]):
            start -= 1
        if start > 0:
            words = [t for t in toks[:start] if _is_prose(t)]
            if words:
                head, body = " ".join(toks[:start]).strip(), " ".join(toks[start:]).strip()
    tail = ""
    m = re.search(r"\.\s+(?=[A-Z][a-z]+\s+[a-z])", body)        # ". Therefore member …" starts a sentence
    if m:
        body, tail = body[:m.start()].strip(), body[m.end():].strip()
    inner = body[body.find("="):body.rfind("=")] if body.count("=") >= 2 else ""
    if any(_is_prose(t) and t.strip(".,:;()").lower() not in SMALL_WORDS for t in inner.split()):
        return [("t", text, mk)]                          # "a_A = 0 and acceleration of B is a_B = 0": a sentence
    if head and not tail and not _complex(body) and len(body) < 30:
        return [("t", text, mk)]                          # "… a_A = 0 and …": a sentence, not a formula line
    out = []
    if head:
        out.append(("t", head if head[-1] in ":.;,?" else head + ":", None))
    out.append(("eqp", to_tex(body), mk if not tail else None))
    if tail:
        out += _plain_piece(tail, mk)
    return out


def _box_last(tex):
    """'… = 36.87^{\\circ} \\ \\text{South of East}' -> the last result in a box (typed guides)."""
    if "\\boxed" in tex:
        return tex
    i = tex.rfind("=")
    if i < 0:
        return tex
    rhs = tex[i + 1:].strip()
    if not re.match(r"^[+\-]?\s*(\{-\})?\d", rhs):
        return tex
    return tex[:i + 1] + " \\boxed{" + rhs + "}"


def items(text):
    """A whole answer (marking guide) -> [(kind, text, marks)]; the final result of typed working is boxed."""
    out = []
    for ln in (text or "").split("\n"):
        out += split_line(ln)
    last = max([i for i, it in enumerate(out) if it[0] == "eqp"] or [-1])
    return [("eq", _box_last(t) if i == last else t, m) if k == "eqp" else (k, t, m)
            for i, (k, t, m) in enumerate(out)]


def formula_tex(ln):
    """A formula line of a question (typed or $$ … $$) -> LaTeX, or '' when it is not one."""
    m = DISPLAY_RE.match(ln or "")
    if m:
        return (m.group(1) or m.group(2)).strip()
    return to_tex(ln) if _mathy(ln or "") else ""


# --------------------------------------------------------------------- drawing ----
def _fix(tex):
    """Small fixes so the drawing looks like a textbook: unary minus, room inside boxes."""
    t = re.sub(r"(^|[(\[{=,]|\\le|\\ge|\\Rightarrow)\s*-", r"\1{-}", tex)
    t = re.sub(r"\\boxed\{", r"\\boxed{\\,", t)
    t = re.sub(r"\\text\{([^{}]*)\}", lambda m: "\\text{" + m.group(1) + "}", t)
    return t


def _boxfix(tex):
    """ziamath draws \\boxed tight: add a thin space at the end of each box too."""
    out, i = "", 0
    while i < len(tex):
        if tex.startswith("\\boxed{", i):
            j = i + 7
            depth = 1
            k = j
            while k < len(tex) and depth:
                depth += 1 if tex[k] == "{" else -1 if tex[k] == "}" else 0
                k += 1
            out += "\\boxed{" + _boxfix(tex[j:k - 1]) + "\\,}"
            i = k
            continue
        out += tex[i]
        i += 1
    return out


@functools.lru_cache(maxsize=2048)
def svg(tex, size=15.0):
    """LaTeX -> (svg text, width, height) or None when it cannot be drawn."""
    try:
        import ziamath as zm
        zm.config.svg2 = False
        m = zm.Latex(_boxfix(_fix(tex)), size=size)
        s = m.svg()
        w = float(re.search(r'width="([\d.]+)"', s).group(1))
        h = float(re.search(r'height="([\d.]+)"', s).group(1))
        return s, w, h
    except Exception:                                      # noqa: BLE001 - shown as text instead
        return None


def html(tex, size=20.0):
    """Inline SVG for the screen (same drawing as the PDF)."""
    from markupsafe import Markup, escape
    r = svg(tex, size)
    if not r:
        return Markup(f'<span class="xp-eqt">{escape(plain(tex))}</span>')
    k = 1.2 / size                                          # sized in em: follows the page's text size
    s = re.sub(r'\swidth="[\d.]+"\s+height="[\d.]+"', "", r[0], count=1)
    s = re.sub(r"^<svg ", f'<svg class="xp-svg" role="img" style="width:{r[1] * k:.2f}em" ', s)
    return Markup(s)


def drawing(tex, fs, max_w=None):
    """LaTeX -> reportlab Drawing (vector), scaled to fit max_w; None if it cannot be drawn."""
    r = svg(tex, round(fs * 1.3, 2))
    if not r:
        return None
    try:
        import io
        from svglib.svglib import svg2rlg
        d = svg2rlg(io.BytesIO(r[0].encode("utf-8")))
    except Exception:                                      # noqa: BLE001
        return None
    if d is None:
        return None
    if max_w and d.width > max_w:
        k = max_w / d.width
        d.width, d.height = d.width * k, d.height * k
        d.scale(k, k)
    return d


def plain(tex):
    """LaTeX -> readable plain text (Excel, or when a drawing fails)."""
    t = tex
    t = re.sub(r"\\boxed\{", "{", t)
    t = re.sub(r"\\d?frac\{([^{}]*)\}\{([^{}]*)\}", r"(\1)/(\2)", t)
    t = re.sub(r"\\sqrt\{([^{}]*)\}", r"√(\1)", t)
    t = re.sub(r"\\text\{([^{}]*)\}", r"\1", t)
    t = t.replace("\\left", "").replace("\\right", "").replace("\\,", " ").replace("\\ ", " ").replace("\\quad", "  ")
    t = t.replace("\\qquad", "    ").replace("\\!", "").replace("{-}", "-")
    return X.plain(X.runs(t, greek_words=False)).replace("  ", " ").strip()


def omml(tex, display=True):
    import notesdoc
    return notesdoc._omml(tex, display=display)
