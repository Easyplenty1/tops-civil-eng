"""Normal mathematics on exam papers (v4.9).

Whatever the lecturer typed — LaTeX (\\gamma, N_c, \\frac{1}{2}, x^{2}, \\[ … \\]) or plain (N_gamma, kN/m2, q_u) —
is printed as normal mathematics: subscripts, superscripts, Greek letters, ½, kN/m².

A piece of text becomes "runs": [(text, style)] with style "" / "sub" / "sup" / "i" (italic symbol).
A question's text becomes "blocks":
  ("p", runs)                 an ordinary line
  ("formula", runs)           a formula on its own line (centred)
  ("data", [[runs, …], …])    "B = 2.0 m; Df = 1.5 m; …" rows of values (symbols in italics)
  ("legend", [(runs, runs)])  "where: qu = ultimate bearing capacity …" in two columns
  ("fig", n)                  a drawing / figure
"""
import re

GREEK = {"alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "varepsilon": "ε", "zeta": "ζ",
         "eta": "η", "theta": "θ", "vartheta": "θ", "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ",
         "pi": "π", "rho": "ρ", "sigma": "σ", "tau": "τ", "phi": "φ", "varphi": "φ", "chi": "χ", "psi": "ψ",
         "omega": "ω", "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Sigma": "Σ", "Phi": "Φ",
         "Psi": "Ψ", "Omega": "Ω", "Pi": "Π"}
SYMBOLS = {"times": "×", "cdot": "·", "div": "÷", "pm": "±", "mp": "∓", "leq": "≤", "le": "≤", "geq": "≥", "ge": "≥",
           "neq": "≠", "ne": "≠", "approx": "≈", "infty": "∞", "circ": "°", "degree": "°", "partial": "∂",
           "sum": "Σ", "int": "∫", "rightarrow": "→", "to": "→", "Rightarrow": "⇒", "therefore": "∴", "prime": "′",
           "propto": "∝", "sqrt": "√", "angle": "∠", "perp": "⊥", "parallel": "∥", "%": "%", "ldots": "…",
           "cdots": "⋯", "quad": "  ", "qquad": "    ", ",": " ", ";": " ", ":": " ", "!": ""}
FRACS = {("1", "2"): "½", ("1", "3"): "⅓", ("2", "3"): "⅔", ("1", "4"): "¼", ("3", "4"): "¾", ("1", "8"): "⅛",
         ("1", "5"): "⅕"}
FIG_RE = re.compile(r"^\s*\[\s*(?:fig(?:ure)?|drawing|diagram)\s*[:\s]?\s*(\d{1,2})\s*\]\s*$", re.I)


# ----------------------------------------------------------------- LaTeX ----
def _brace(s, i):
    """s[i] == '{' -> (inside, index after the closing brace)."""
    depth, j = 0, i
    while j < len(s):
        if s[j] == "{":
            depth += 1
        elif s[j] == "}":
            depth -= 1
            if depth == 0:
                return s[i + 1:j], j + 1
        j += 1
    return s[i + 1:], len(s)


def _arg(s, i):
    while i < len(s) and s[i] == " ":
        i += 1
    if i < len(s) and s[i] == "{":
        return _brace(s, i)
    if i < len(s) and s[i] == "\\":
        m = re.match(r"\\([A-Za-z]+)", s[i:])
        if m:
            return "\\" + m.group(1), i + m.end()
    return (s[i], i + 1) if i < len(s) else ("", i)


def delatex(s):
    """LaTeX commands -> plain text that still keeps _{…} and ^{…} (turned into runs later)."""
    if "\\" not in s:
        return s
    s = re.sub(r"\\[\[\]()]", " ", s)                       # \[ \] \( \)
    s = re.sub(r"\\(left|right|big|Big|bigg|Bigg)\b\s*", "", s)
    out, i = [], 0
    while i < len(s):
        c = s[i]
        if c != "\\":
            out.append(c)
            i += 1
            continue
        m = re.match(r"\\([A-Za-z]+|[,;:!% ])", s[i:])
        if not m:
            i += 1
            continue
        cmd = m.group(1)
        i += m.end()
        if cmd in ("frac", "dfrac", "tfrac"):
            a, i = _arg(s, i)
            b, i = _arg(s, i)
            a, b = delatex(a).strip(), delatex(b).strip()
            if (a, b) in FRACS:
                out.append(FRACS[(a, b)])
            else:
                wrap = lambda t: f"({t})" if re.search(r"[+\-\s]", t) else t  # noqa: E731
                out.append(f"{wrap(a)}/{wrap(b)}")
        elif cmd == "sqrt":
            a, i = _arg(s, i)
            a = delatex(a)
            out.append("√" + (a if len(a) <= 1 else f"({a})"))
        elif cmd in ("text", "mathrm", "textrm", "mathit", "mathbf", "textbf", "operatorname", "mbox", "rm"):
            a, i = _arg(s, i)
            out.append(delatex(a))
        elif cmd in GREEK:
            out.append(GREEK[cmd])
        elif cmd in SYMBOLS:
            out.append(SYMBOLS[cmd])
        else:
            out.append(cmd)
    return "".join(out)


# --------------------------------------------------------------- runs -------
_UNIT2 = re.compile(r"(?<=[/\d\s(])(mm|cm|km|m|kN/m|N/m|N/mm|kN/mm)(\^?)([23])(?![\d.])")
_GREEK_WORD = re.compile(r"(?<![A-Za-z])(" + "|".join(sorted(GREEK, key=len, reverse=True)) + r")(?![A-Za-z])")


def clean(s):
    """Text -> text with Unicode units and Greek, keeping _{…}/^{…} marks for the runs."""
    s = delatex(s or "")
    s = s.replace("^\\circ", "°").replace("^{\\circ}", "°").replace("^{°}", "°").replace("^°", "°")
    s = _UNIT2.sub(lambda m: m.group(1) + ("²" if m.group(3) == "2" else "³"), s)
    s = re.sub(r"_(" + "|".join(sorted(GREEK, key=len, reverse=True)) + r")\b", lambda m: "_" + GREEK[m.group(1)], s)
    s = re.sub(r"[ \t]{2,}", " ", s)
    return s


def runs(s, greek_words=False):
    """'q_u = cN_c + ½γBN_γ, x^{2}' -> [('q',''),('u','sub'),(' = cN',''),('c','sub'), …]."""
    s = clean(s)
    if greek_words:
        s = _GREEK_WORD.sub(lambda m: GREEK[m.group(1)], s)
    out = []
    i, buf = 0, ""
    while i < len(s):
        c = s[i]
        if c in "_^" and i + 1 < len(s) and (i > 0 and s[i - 1] not in " \t"):
            style = "sub" if c == "_" else "sup"
            if s[i + 1] == "{":
                inner, j = _brace(s, i + 1)
            else:
                m = re.match(r"[A-Za-z0-9α-ωΑ-Ω]+|[+\-]?\d+(?:\.\d+)?", s[i + 1:])
                if not m:
                    buf += c
                    i += 1
                    continue
                inner, j = m.group(0), i + 1 + m.end()
                if not (inner.isdigit() or inner.lstrip("+-").replace(".", "").isdigit()
                        or (len(inner) <= 3 and inner.islower() and inner.isalpha())):
                    inner, j = inner[:1], i + 2                 # D_fN_q -> f, then N, then q
            if buf:
                out.append((buf, ""))
                buf = ""
            out.append((inner.replace("{", "").replace("}", ""), style))
            i = j
            continue
        buf += c
        i += 1
    if buf:
        out.append((buf, ""))
    return [(t.replace("{", "").replace("}", "") if st == "" else t, st) for t, st in out if t]


def plain(rs):
    """Runs -> plain Unicode text (for Excel / search): subscripts kept as they are, superscripts as ² ³."""
    sup = str.maketrans("0123456789+-n", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻ⁿ")
    sub = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")
    return "".join(t.translate(sup) if st == "sup" else t.translate(sub) if st == "sub" else t for t, st in rs)


def html(rs):
    from markupsafe import escape
    out = []
    for t, st in rs:
        e = str(escape(t))
        out.append(f"<sub>{e}</sub>" if st == "sub" else f"<sup>{e}</sup>" if st == "sup" else
                   f"<i>{e}</i>" if st == "i" else e)
    return "".join(out)


def rl(rs, fs=11):
    """Runs -> reportlab Paragraph markup (small raised / lowered letters, like Word)."""
    out = []
    small = round(fs * 0.68, 1)
    for t, st in rs:
        e = t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        out.append(f'<sub rise="{round(fs * 0.2, 1)}" size="{small}">{e}</sub>' if st == "sub" else
                   f'<super rise="{round(fs * 0.36, 1)}" size="{small}">{e}</super>' if st == "sup" else
                   f"<i>{e}</i>" if st == "i" else e)
    return "".join(out)


# ------------------------------------------------------------- blocks -------
_DATA = re.compile(r"^\(?\s*([A-Za-z\\][A-Za-z0-9 _{}\\']{0,40}?)\s*=\s*([-+]?\d[\d.,]*\s*[^;=()]*?)\s*\)?\s*[;,.]?\s*$")
_LEGEND = re.compile(r"^\(?\s*([^=]{1,24}?)\s*\)?\s*[=:–—-]\s*(.+)$")
_STOP = {"of", "the", "a", "an", "soil", "for", "in", "on", "at", "and", "to", "is"}


def _sym(name):
    """'N_c' / '\\gamma' / '(N_gamma' -> the symbol as runs, italic."""
    rs = runs(name.strip().strip("()"), greek_words=True)
    return [(t, "i" if st == "" else st) for t, st in rs]


def is_symbol(name):
    n = delatex(name).strip().strip("()").replace(" ", "")
    n = _GREEK_WORD.sub("γ", n)
    return bool(re.fullmatch(r"[A-Za-zα-ωΑ-Ω](?:_?\{?[A-Za-z0-9α-ωΑ-Ω]{0,4}\}?)?", n))


def legend_map(legend):
    """[(sym_text, meaning_text)] -> lookup of meaning words -> symbol text (to turn 'Cohesion = 20' into 'c = 20')."""
    out = []
    for sym, meaning in legend:
        words = {w for w in re.findall(r"[a-z]+", meaning.lower()) if w not in _STOP}
        out.append((words, sym))
    return out


def _name_to_sym(name, lmap):
    if is_symbol(name) or not lmap:
        return None
    words = {w for w in re.findall(r"[a-z]+", name.lower()) if w not in _STOP}
    if not words:
        return None
    best = [sym for ws, sym in lmap if words <= ws]
    return best[0] if len(best) == 1 else (min(best, key=lambda s: len(s)) if best else None)


def _item(name, value, lmap):
    sym = _name_to_sym(name, lmap)
    nm = _sym(sym) if sym else (_sym(name) if is_symbol(name) else runs(name))
    return nm + [(" = ", "")] + runs(value.strip().rstrip(";,"))


def _family(name):
    n = delatex(name).strip().strip("()")
    m = re.match(r"([A-Za-z])_", n)
    return m.group(1) if m else None


def blocks(text, lmap=None, pre=False):
    """Lines of one question / preamble -> blocks (see the module notes)."""
    out = []
    lines = (text or "").split("\n")
    i = 0
    in_where = False
    while i < len(lines):
        ln = lines[i].strip()
        i += 1
        if not ln or ln in ("\\[", "\\]", "$$"):
            continue
        fm = FIG_RE.match(ln)
        if fm:
            out.append(("fig", int(fm.group(1))))
            continue
        import mathfmt as MF                             # 3.0 Nov: $$ … $$ / typed formulas drawn like a textbook
        if MF.DISPLAY_RE.match(ln):
            out.append(("eq", MF.formula_tex(ln)))
            continue
        if re.match(r"(?i)^where\s*:?\s*$", ln):
            in_where = True
            out.append(("p", [("where:", "")]))
            continue
        # one or more "name = number unit" items on a line ("B = 2.0 m; Df = 1.5 m")
        items = [x for x in re.split(r";\s*|\s{3,}", ln) if x.strip()]
        datas = [_DATA.match(x.strip()) for x in items]
        if items and all(datas) and not in_where:
            rows = []
            for m in datas:
                rows.append((m.group(1), m.group(2)))
            while i < len(lines):                           # the following data lines join the same block
                nxt = lines[i].strip()
                its = [x for x in re.split(r";\s*|\s{3,}", nxt) if x.strip()]
                ds = [_DATA.match(x.strip()) for x in its]
                if not its or not all(ds):
                    break
                rows += [(m.group(1), m.group(2)) for m in ds]
                i += 1
            grid, row, prev = [], [], None
            for name, val in rows:
                fam = _family(name) or _family(_name_to_sym(name, lmap) or "")
                if row and (len(row) >= 4 or (fam and fam != prev and sum(1 for n, _ in rows if (
                        _family(n) or _family(_name_to_sym(n, lmap) or "")) == fam) >= 2)):
                    grid.append(row)
                    row = []
                row.append(_item(name, val, lmap))
                prev = fam
            if row:
                grid.append(row)
            out.append(("data", grid))
            continue
        if in_where:
            m = _LEGEND.match(ln)
            if m and len(m.group(1)) <= 24:
                leg = [(_sym(m.group(1)) if is_symbol(m.group(1)) else runs(m.group(1)), runs(m.group(2)))]
                while i < len(lines):
                    m2 = _LEGEND.match(lines[i].strip())
                    if not m2 or not lines[i].strip():
                        break
                    leg.append((_sym(m2.group(1)) if is_symbol(m2.group(1)) else runs(m2.group(1)), runs(m2.group(2))))
                    i += 1
                out.append(("legend", leg))
                in_where = False
                continue
            in_where = False
        if _looks_formula(ln) and (pre or MF._complex(ln.replace("/", ""))):
            out.append(("eq", MF.to_tex(ln)))
            continue
        out.append(("p", runs(ln)))
    return out


def _looks_formula(ln):
    """'q_u = cN_c + \\gamma D_f N_q + ½γBN_γ' — a formula line, not a sentence."""
    t = delatex(ln)
    if "=" not in t:
        return False
    words = [w for w in re.findall(r"[A-Za-z]{4,}", t) if w.lower() not in GREEK]
    return len(words) == 0 or ("\\" in ln and len(words) <= 1)


def legend_of(text):
    """'where:' lines of a preamble -> [(symbol text, meaning text)] — used to name the values in questions."""
    out, on = [], False
    for ln in (text or "").split("\n"):
        s = ln.strip()
        if re.match(r"(?i)^where\s*:?\s*$", s):
            on = True
            continue
        if on:
            m = _LEGEND.match(s)
            if not m:
                if s:
                    on = False
                continue
            if is_symbol(m.group(1)):
                out.append((delatex(m.group(1)).strip().strip("()"), delatex(m.group(2))))
    return out


def blocks_plain(bl):
    """Blocks -> plain text lines (Excel)."""
    out = []
    for kind, v in bl:
        if kind in ("p", "formula"):
            out.append(plain(v))
        elif kind == "eq":
            import mathfmt as MF
            out.append(MF.plain(v))
        elif kind == "data":
            out += [";   ".join(plain(it) for it in row) for row in v]
        elif kind == "legend":
            out += [f"{plain(a)} = {plain(b)}" for a, b in v]
        elif kind == "fig":
            out.append(f"[Figure {v}]")
    return out
