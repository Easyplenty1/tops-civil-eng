"""v3.9 — ✍ make a test from an uploaded material, OFFLINE (no internet, no AI).

1. read_pages(path) reads the text of each page: PDF pages, PowerPoint slides, or Word sections (by heading).
2. generate(text, n_obj, n_gap) picks the important sentences of the chosen pages and turns them into
   * fill-in-the-gap questions — a key word / number / term is taken out of a sentence, the answer is that word;
   * objective questions — the same, with 3 wrong options of the same kind taken from the material
     (numbers with numbers, terms with terms), or "Which of these is …" from a definition.
The lecturer always checks the questions in the editor before the test starts.
"""
import os
import random
import re

STOP = set("""a about above after again against all also am an and any are as at be because been before being below
between both but by can cannot could did do does doing down during each either else etc even ever every few for from
further had has have having he her here hers him his how however i if in into is it its itself just less like may
me might more most much must my no nor not now of off often on once one only or other our out over own per same
shall she should since so some such than that the their them then there these they this those through thus to too
two three four under until up upon us used using very was we were what when where whether which while who whom
why will with within without would yet you your also therefore hence fig figure table page chapter section example
shown given above below following called known usually generally mainly mostly various different important
use uses called namely e.g i.e viz etc unit units along across towards toward onto among amongst""".split())
# words that are not names of things (verbs, adverbs…): never an answer or an option
VERBISH = set("""provided required governed indicate indicates indicated distributes transmits carries causes deals overtake overtaking intending moving stopped
deals deal depends depend controls control reduced taken take takes commonly normally usually limited counteract
introduce introduced gradually safely drain stand clear make makes made keep kept give gives gave allow allows
allowed occur occurs consider considered obtain obtained ensure ensures adopted adopt apply applied increase
increases decrease decreases determine determined based include includes including minimum maximum total
certain particular possible necessary suitable large small high low good proper upwards downwards forward backward""".split())

_U = ["mm", "cm", "m", "km", "kg", "g", "t", "kn", "n", "mpa", "kpa", "pa", "kn/m2", "kn/m²", "n/mm2", "n/mm²", "%",
      "percent", "per cent", "km/h", "km/hr", "kmph", "m/s", "s", "sec", "seconds", "min", "minutes", "h", "hrs", "hours",
      "years", "days", "degrees", "°", "m2", "m²", "m3", "m³", "mm2", "litres", "l", "veh/h", "vph", "pcu", "pcu/h",
      "vehicles", "kn/m3", "kn/m³", "mpa", "tonnes"]
UNITS = "(?:" + "|".join(re.escape(u) for u in sorted(set(_U), key=len, reverse=True)) + ")"
NUM_RE = re.compile(r"(?<![\w.])(\d+(?:[.,]\d+)?(?:\s?(?:-|to|–)\s?\d+(?:[.,]\d+)?)?\s?" + UNITS + r")(?![\w])", re.I)
RATIO_RE = re.compile(r"(?<![\w.])(1\s?(?:in|:)\s?\d+(?:[.,]\d+)?)(?![\w])", re.I)
DEF_RE = re.compile(r"^\s*(?:the\s+|an?\s+)?([A-Za-z][A-Za-z\- ]{2,40}?)\s+(?:is|are|refers to|is defined as|means|"
                    r"is known as|is called)\s+(.{15,220})$", re.I)


# ----------------------------------------------------------------------------------- reading the file ---
def read_pages(path):
    """-> [(label, text)] — one item per PDF page / PowerPoint slide / Word section."""
    ext = os.path.splitext(path)[1].lower()
    out = []
    if ext == ".pdf":
        import pdfplumber
        with pdfplumber.open(path) as pdf:
            for i, p in enumerate(pdf.pages, 1):
                out.append((f"Page {i}", p.extract_text() or ""))
    elif ext == ".pptx":
        from pptx import Presentation
        for i, sl in enumerate(Presentation(path).slides, 1):
            parts = []
            for sh in sl.shapes:
                if getattr(sh, "has_text_frame", False) and sh.has_text_frame:
                    parts += [p.text for p in sh.text_frame.paragraphs if p.text.strip()]
            out.append((f"Slide {i}", "\n".join(parts)))
    elif ext == ".docx":
        from docx import Document
        cur_label, cur = "Start", []
        n = 0
        for p in Document(path).paragraphs:
            t = p.text.strip()
            if not t:
                continue
            if (p.style.name or "").lower().startswith(("heading", "title")):
                if cur:
                    out.append((cur_label, "\n".join(cur)))
                n += 1
                cur_label, cur = f"Section {n}: {t[:60]}", [t]
            else:
                cur.append(t)
        if cur:
            out.append((cur_label, "\n".join(cur)))
    elif ext == ".txt":
        with open(path, encoding="utf-8", errors="ignore") as f:
            chunks = re.split(r"\n\s*\n", f.read())
        out = [(f"Part {i}", c) for i, c in enumerate(chunks, 1) if c.strip()]
    return out


def can_read(fname):
    return os.path.splitext(fname or "")[1].lower() in (".pdf", ".pptx", ".docx", ".txt")


# ----------------------------------------------------------------------------------- sentences & terms ---
def sentences(text):
    text = re.sub(r"-\n(\w)", r"\1", text or "")                 # words broken over lines
    text = re.sub(r"[ \t]+", " ", text)
    lines, buf = [], []
    for ln in text.split("\n"):                                 # join wrapped lines; keep bullets apart
        s = ln.strip()
        if not s or (s.isupper() and len(s.split()) <= 9 and not s.endswith(".")):     # a blank line or a HEADING
            if buf:
                lines.append(" ".join(buf))
                buf = []
            continue
        if re.match(r"^([•\-\*▪●]|\(?[a-z0-9ivx]{1,3}[\).])\s+", s, re.I) and buf:
            lines.append(" ".join(buf))
            buf = []
        buf.append(re.sub(r"^([•\-\*▪●])\s*", "", s))
    if buf:
        lines.append(" ".join(buf))
    out = []
    for block in lines:
        for s in re.split(r"(?<=[.!?;])\s+(?=[A-Z(])", block):
            s = s.strip(" •-*")
            w = s.split()
            if re.match(r"(example|solution|given|soln)\b", s, re.I):      # worked examples are not theory text
                continue
            if 7 <= len(w) <= 45 and not s.endswith("?") and sum(c.isalpha() for c in s) > len(s) * 0.55:
                out.append(s if s[-1] in ".!;:" else s + ".")
    seen, uniq = set(), []
    for s in out:
        k = s.lower()
        if k not in seen:
            seen.add(k)
            uniq.append(s.rstrip(";:") + ("" if s.endswith(".") else "."))
    return uniq


def words(s):
    return re.findall(r"[A-Za-z][A-Za-z\-]+", s)


def good_word(w):
    w = w.lower()
    return len(w) >= 3 and w not in STOP and w not in VERBISH and not w.endswith(("ly", "ed"))


def key_terms(sents):
    """Important words and two-word terms of the material, best first: {term: score}."""
    freq, df = {}, {}
    for s in sents:
        ws = [w.lower() for w in words(s)]
        seen = set()
        for i, w in enumerate(ws):
            if len(w) >= 4 and good_word(w):
                freq[w] = freq.get(w, 0) + 1
                seen.add(w)
            if i + 1 < len(ws):
                a, b = w, ws[i + 1]
                if good_word(a) and good_word(b) and len(b) >= 4 and not b.endswith("ing"):
                    t = f"{a} {b}"
                    freq[t] = freq.get(t, 0) + 1.6
                    seen.add(t)
        for t in seen:
            df[t] = df.get(t, 0) + 1
    score = {}
    for t, f in freq.items():
        if df.get(t, 0) < 1:
            continue
        sc = f * (1.4 if " " in t else 1.0) * (1 + min(len(t), 18) / 18)
        if " " not in t and len(t) < 5:
            sc *= 0.6
        score[t] = sc
    for t in list(score):                                       # a two-word term repeated -> its words weaker
        if " " in t and score[t] >= 3:
            for p in t.split():
                if p in score:
                    score[p] *= 0.7
    return score


def kind_of(ans):
    if NUM_RE.fullmatch(ans.strip()) or RATIO_RE.fullmatch(ans.strip()):
        return "num"
    return "term"


def unit_of(ans):
    m = re.search(UNITS + r"$", ans.strip(), re.I)
    return m.group(0).lower() if m else ""


# ----------------------------------------------------------------------------------- questions ---
def candidates(sents, score):
    """[(sentence, answer, kind, weight)] — what can be taken out of each sentence."""
    out = []
    for s in sents:
        for m in list(NUM_RE.finditer(s)) + list(RATIO_RE.finditer(s)):
            out.append((s, m.group(1), "num", 3.0 + (1 if len(s.split()) < 30 else 0)))
        low = s.lower()
        best = None
        for t, sc in score.items():
            if sc < 2.0 or len(t) < 4 or not all(good_word(w) for w in t.split()):
                continue
            m = re.search(r"(?<![A-Za-z])" + re.escape(t) + r"(?![A-Za-z])", low)
            if not m or m.start() < 3 and " " not in t and len(s.split()) < 10:
                continue
            if best is None or sc > best[1]:
                best = (s[m.start():m.end()], sc)
        if best:
            out.append((s, best[0], "term", 1.0 + min(best[1], 12) / 4))
        d = DEF_RE.match(s)
        if d and d.group(1).lower().strip() not in STOP and len(d.group(1).split()) <= 4 \
                and all(good_word(w) or w.lower() in ("of", "the") for w in d.group(1).split()):
            out.append((s, d.group(1).strip(), "def", 4.0))
    return out


def blank(s, ans):
    i = s.lower().find(ans.lower())
    return s[:i] + "________" + s[i + len(ans):]


def distractors(ans, kind, pool_terms, pool_nums, rnd):
    r = RATIO_RE.fullmatch(ans.strip())
    if kind == "num" and r:
        m = re.match(r"(1\s?(?:in|:)\s?)(\d+(?:[.,]\d+)?)", ans.strip(), re.I)
        same = [n for n in pool_nums if RATIO_RE.fullmatch(n) and n.lower() != ans.lower()]
        rnd.shuffle(same)
        out = same[:3]
        v = float(m.group(2).replace(",", "."))
        for f in (0.5, 1.5, 2, 0.75, 3):
            x = v * f
            txt = m.group(1) + (f"{x:.0f}" if abs(x - round(x)) < 1e-9 else f"{x:g}")
            if len(out) < 3 and txt.lower() != ans.lower() and txt not in out:
                out.append(txt)
        return out[:3]
    if kind == "num":
        u = unit_of(ans)
        same = [n for n in pool_nums if n.lower() != ans.lower() and unit_of(n) == u]
        rnd.shuffle(same)
        out = same[:3]
        try:                                                     # make up near numbers if the material has few
            v = float(re.match(r"[\d.,]+", ans.replace(",", ".")).group(0))
            unit = ans[len(re.match(r"[\d.,]+", ans).group(0)):]
            for f in (0.5, 2, 1.5, 0.75, 3, 1.25):
                if len(out) >= 3:
                    break
                x = v * f
                txt = (f"{x:.0f}" if x == int(x) or v == int(v) and f in (0.5, 2, 3) else f"{x:.2f}".rstrip("0").rstrip(".")) + unit
                if txt.lower() != ans.lower() and txt not in out:
                    out.append(txt)
        except (AttributeError, ValueError):
            pass
        return out[:3]
    nw = len(ans.split())
    ok = [t for t in pool_terms if t.lower() != ans.lower() and t.lower() not in ans.lower()
          and ans.lower() not in t.lower() and all(good_word(w) for w in t.split())]
    same = [t for t in ok if len(t.split()) == nw]
    rnd.shuffle(same)
    near = [t for t in ok if t not in same and abs(len(t.split()) - nw) <= 1]
    rnd.shuffle(near)
    same += near
    out = []
    for t in same:
        if len(out) == 3:
            break
        if all(t.split()[-1] != o.split()[-1] or nw == 1 for o in out):
            out.append(t)
    return out


def fix_case(t, like):
    return t[:1].upper() + t[1:] if like[:1].isupper() else t


def generate(text, n_obj=10, n_gap=10, seed=None, marks=1.0):
    """-> (questions, info). questions use the live-test format."""
    rnd = random.Random(seed)
    sents = sentences(text)
    score = key_terms(sents)
    cand = candidates(sents, score)
    pool_nums = sorted({c[1] for c in cand if c[2] == "num"})
    defined = [c[1].lower() for c in cand if c[2] == "def"]
    answers = [c[1].lower() for c in cand if c[2] == "term"]
    ranked = [t for t, _s in sorted(score.items(), key=lambda kv: -kv[1]) if _s >= 2.5][:60]
    pool_terms = list(dict.fromkeys(defined + answers + ranked))
    cand.sort(key=lambda c: -c[3] + rnd.random() * 1.5)
    used_s, used_a, objs, gaps = set(), set(), [], []
    for s, ans, kind, _w in cand:
        if len(objs) >= n_obj and len(gaps) >= n_gap:
            break
        if s in used_s or ans.lower() in used_a:
            continue
        want_obj = len(objs) < n_obj and (len(gaps) >= n_gap or kind in ("num", "def") or rnd.random() < .5)
        if kind == "def":
            d = DEF_RE.match(s)
            if not d or not want_obj:
                continue
            opts = distractors(ans.lower(), "term", pool_terms, pool_nums, rnd)
            if len(opts) < 3:
                continue
            body = re.split(r",\s*(?:while|whereas|but|and so)\b|;", d.group(2))[0].rstrip(". ")
            q = f"Which of the following {'are' if ' are ' in s.lower()[:len(ans) + 6] else 'is'} {body}?"
            o = [fix_case(ans, "A")] + [fix_case(x, "A") for x in opts]
            rnd.shuffle(o)
            objs.append({"t": "obj", "q": q, "opts": o, "ans": o.index(fix_case(ans, "A")), "marks": marks})
        else:
            stem = blank(s, ans)
            if stem.count("________") != 1 or len(stem.replace("________", "").split()) < 5:
                continue
            if want_obj:
                opts = distractors(ans, "num" if kind == "num" else "term", pool_terms, pool_nums, rnd)
                if len(opts) >= 3:
                    o = [ans] + [fix_case(x, ans) for x in opts]
                    rnd.shuffle(o)
                    objs.append({"t": "obj", "q": stem, "opts": o, "ans": o.index(ans), "marks": marks})
                elif len(gaps) < n_gap:
                    gaps.append({"t": "gap", "q": stem, "ans": gap_answers(ans), "marks": marks})
                else:
                    continue
            elif len(gaps) < n_gap:
                gaps.append({"t": "gap", "q": stem, "ans": gap_answers(ans), "marks": marks})
            else:
                continue
        used_s.add(s)
        used_a.add(ans.lower())
    qs = objs + gaps
    info = {"sentences": len(sents), "objective": len(objs), "gap": len(gaps),
            "short": (len(objs) < n_obj) or (len(gaps) < n_gap)}
    return qs, info


def gap_answers(ans):
    """Accepted answers for a gap: the word, plus the number without a space before its unit."""
    a = ans.strip()
    alts = [a]
    m = None if RATIO_RE.fullmatch(a) else re.match(r"^([\d.,]+)\s*(\S.*)$", a)
    if m and m.group(2):
        num, unit = m.group(1), m.group(2)
        if unit.lower() in ("percent", "per cent", "%"):
            alts += [f"{num}%", f"{num} percent"]
        elif len(unit) <= 5:                                    # 3.75 m = 3.75m
            alts += [f"{num}{unit}", f"{num} {unit}"]
    return " / ".join(dict.fromkeys(alts))


# =========================================================================== v4.1 — areas, CBT, theory ===
def _stem(w):
    w = w.lower()
    w = w[:-1] if w.endswith("s") and not w.endswith("ss") else w
    return w[:6]


def _stems(text):
    return {_stem(w) for w in words(text) if len(w) >= 4 and w.lower() not in STOP and w.lower() not in VERBISH}


def _counts(text):
    out = {}
    for w in words(text):
        if len(w) >= 4 and w.lower() not in STOP:
            k = _stem(w)
            out[k] = out.get(k, 0) + 1
    return out


GO_RE = re.compile(r"(?:general\s+objectives?\s*[:.\-]?\s*)?(?<![\d.])(\d{1,2})\.0\s*[:.\-]?\s*([A-Za-z][^\n]{6,160})", re.I)


def objectives(text):
    """NBTE course specification text -> [(number, title)] of the General Objectives (1.0, 2.0 …)."""
    out = {}
    for m in GO_RE.finditer(text or ""):
        n, t = int(m.group(1)), " ".join(m.group(2).split())
        t = re.split(r"\s+(?:\d{1,2}\.\d{1,2}\s|week\b|specific\b)", t, flags=re.I)[0].strip(" .:-")
        if 1 <= n <= 20 and n not in out and len(t.split()) >= 2:
            out[n] = t
    return sorted(out.items())


HEAD_LINE = re.compile(r"^\s*(?:chapter\s+\w+\s*[:.\-]?\s*|unit\s+\w+\s*[:.\-]?\s*|\d{1,2}(?:\.\d{1,2})?\s+)?"
                       r"([A-Z][A-Za-z0-9 ,&/()\-]{3,70})\s*$")


def page_heading(text):
    for ln in (text or "").split("\n")[:4]:
        s = ln.strip()
        m = HEAD_LINE.match(s)
        if m and 1 <= len(s.split()) <= 9 and not s.endswith(".") and (s.isupper() or s.istitle()
                                                                         or re.match(r"^\d", s) or len(s.split()) <= 4):
            return m.group(1).strip().title() if s.isupper() else m.group(1).strip()
    return ""


def split_areas(pages, objs=None):
    """pages [(label, text)] -> [{name, idx:[page indexes], words}] — by the curriculum's General Objectives when
    given (each page goes to the objective it talks about most), else by the headings found in the material."""
    if not pages:
        return []
    if objs:
        stems = [(f"{n}.0 {t}", _stems(t)) for n, t in objs]
        areas = [{"name": nm, "idx": [], "words": 0} for nm, _s in stems]
        last = None
        for i, (_lb, t) in enumerate(pages):
            cnt = _counts(t)
            best, sc = None, 0.0
            for k, (_nm, st) in enumerate(stems):
                hit = [cnt.get(x, 0) for x in st]
                s = (sum(hit) + 2 * sum(1 for h in hit if h)) / max(len(st), 1)
                if s > sc:
                    best, sc = k, s
            if sc < 0.6:
                best = last
            if best is None:
                continue
            areas[best]["idx"].append(i)
            areas[best]["words"] += len(t.split())
            last = best
        return areas
    areas, cur = [], None
    for i, (lb, t) in enumerate(pages):
        h = page_heading(t) if not lb.startswith("Section") else lb.split(": ", 1)[-1]
        if h and (cur is None or h != cur["name"]):
            cur = {"name": h, "idx": [], "words": 0}
            areas.append(cur)
        if cur is None:
            cur = {"name": lb, "idx": [], "words": 0}
            areas.append(cur)
        cur["idx"].append(i)
        cur["words"] += len(t.split())
    if len(areas) == 1 and len(pages) >= 4:                        # no headings: equal parts of the material
        k = max(1, round(len(pages) / 5))
        areas = []
        for j in range(0, len(pages), k):
            idx = list(range(j, min(len(pages), j + k)))
            areas.append({"name": f"{pages[idx[0]][0]} – {pages[idx[-1]][0]}" if len(idx) > 1 else pages[idx[0]][0],
                          "idx": idx, "words": sum(len(pages[i][1].split()) for i in idx)})
    return areas


def share(total, weights):
    """Split total questions over areas by their size (every area with text gets at least 1 when possible)."""
    ws = [max(0, w) for w in weights]
    if not any(ws) or total <= 0:
        return [0] * len(ws)
    out = [0] * len(ws)
    live = [i for i, w in enumerate(ws) if w > 0]
    for i in live[:total]:
        out[i] = 1
    rest = total - sum(out)
    tw = sum(ws[i] for i in live)
    fr = sorted(((ws[i] / tw * rest, i) for i in live), reverse=True)
    for v, i in fr:
        out[i] += int(v)
    left = total - sum(out)
    for _v, i in sorted(((v - int(v), i) for v, i in fr), reverse=True)[:left]:
        out[i] += 1
    return out


def gen_cbt(pages, areas, total, seed=None):
    """-> (questions [{q, opts, ans}], per-area counts). Objective questions only, spread over the areas."""
    plan = share(total, [a["words"] for a in areas])
    qs, got, seen = [], [], set()
    for a, n in zip(areas, plan):
        text = "\n\n".join(pages[i][1] for i in a["idx"])
        made = []
        if n and text.strip():
            cand, _info = generate(text, n_obj=n, n_gap=0, seed=seed)
            for x in cand:
                if x["t"] == "obj" and x["q"] not in seen and len(x["opts"]) == 4:
                    seen.add(x["q"])
                    made.append({"q": x["q"], "opts": x["opts"], "ans": x["ans"]})
        qs += made
        got.append(len(made))
    return qs, got


# ---------------------------------------------------------------------------------------------- theory ---
LIST_RE = re.compile(r"^(?P<head>.{8,140}?)\b(?:such as|include|includes|including|are|namely|depends? on|consists? of)"
                     r"\s*:?\s*(?P<items>[^.;]{6,260})", re.I)
WHILE_RE = re.compile(r"^(?:an?\s+|the\s+)?(?P<a>[a-z][a-z\- ]{2,40}?)\s+(?:is|are)\s+(?P<ad>[^,]{8,160}),\s*"
                      r"(?:while|whereas)\s+(?:an?\s+|the\s+)?(?P<b>[a-z][a-z\- ]{2,40}?)\s+(?:is|are|has|have)\s+"
                      r"(?P<bd>.{6,160})$", re.I)
PURPOSE_RE = re.compile(r"^(?:an?\s+|the\s+)?(?P<t>[a-z][a-z\- ]{2,40}?)\s+(?:is|are)\s+(?:provided|used|required|"
                        r"constructed|introduced|adopted)\b(?P<rest>.{8,200})$", re.I)
NUMW = {2: "TWO", 3: "THREE", 4: "FOUR", 5: "FIVE", 6: "SIX"}


def split_items(s):
    s = re.sub(r"\s+(?:etc|and so on)\.?$", "", s.strip(" .:"), flags=re.I)
    parts = [p.strip(" .") for p in re.split(r",\s*|;\s*", s) if p.strip(" .")]
    if parts:                                                   # "…, B and C": split the last one at its first "and"
        last = re.split(r"\s+(?:and|or)\s+", parts[-1], maxsplit=1)
        parts = parts[:-1] + [x.strip(" .") for x in last if x.strip(" .")]
    parts = [re.sub(r"^(?:and|or)\s+", "", p) for p in parts]
    return [p for p in parts if 1 <= len(p.split()) <= 10]


def bullet_lists(text):
    """'The functions of kerbs are:' followed by bullet lines -> [(lead, [items])]."""
    out, lines = [], [ln.strip() for ln in (text or "").split("\n")]
    for i, ln in enumerate(lines):
        if ln.endswith(":") and 2 <= len(ln.split()) <= 16:
            items = []
            for nx in lines[i + 1:i + 12]:
                m = re.match(r"^([•\-\*▪●]|\(?[a-z0-9ivx]{1,3}[\).])\s+(.{3,160})$", nx, re.I)
                if not m:
                    if items:
                        break
                    continue
                items.append(m.group(2).strip(" .;"))
            if len(items) >= 3:
                out.append((ln.rstrip(":").strip(), items))
    return out


NOT_DEF = re.compile(r"^(?:normally|usually|commonly|generally|often|limited|taken|about|approximately|provided|used|"
                     r"required|constructed|introduced|adopted|governed|mainly|also|very|more|less|the most|\d)", re.I)


def def_ok(d):
    return (len(d.group(1).split()) <= 4 and not NOT_DEF.match(d.group(2).strip())
            and all(good_word(w) or w.lower() in ("of", "the") for w in d.group(1).split()))


def theory_pool(text, seed=None):
    """Possible theory parts of one area: [{kind, q, ans, marks, key}] — the answer comes from the notes."""
    rnd = random.Random(seed)
    sents = sentences(text)
    pool, used = [], set()
    for lead, items in bullet_lists(text):
        n = min(len(items), 5)
        subj = re.sub(r"^(?:the\s+)?(?:following\s+are\s+(?:the\s+)?|these\s+are\s+(?:the\s+)?)", "", lead, flags=re.I)
        subj = re.sub(r"\s+(?:are|is|include|includes)\s*$", "", subj, flags=re.I)
        subj = re.sub(r"^(?:the|an?)\s+", "", subj, flags=re.I)
        q = f"State {NUMW.get(n, str(n))} {subj[0].lower() + subj[1:]}."
        pool.append({"kind": "list", "q": q, "ans": "; ".join(items[:max(n, len(items))]) + ".", "marks": n,
                     "key": subj.lower(), "t": subj.lower()})
    for s in sents:
        d = DEF_RE.match(s)
        if d and def_ok(d):
            term = re.sub(r"^(?:the|an?)\s+", "", d.group(1).strip(), flags=re.I)
            ans = re.split(r",\s*(?:while|whereas)\b", s)[0].rstrip(". ") + "."
            pool.append({"kind": "def", "q": f"Define {term.lower()}.", "term": term[0].upper() + term[1:], "ans": ans,
                         "marks": 2, "key": term.lower(), "t": term.lower()})
        w = WHILE_RE.match(s)
        if w:
            a, b = w.group("a").strip(), w.group("b").strip()
            pool.append({"kind": "diff", "t": a.lower(), "t2": b.lower(),
                         "q": f"Differentiate between {a.lower()} and {b.lower()}.",
                         "ans": f"{a[0].upper() + a[1:]}: {w.group('ad').strip()}. {b[0].upper() + b[1:]}: "
                                f"{w.group('bd').strip().rstrip('.')}.", "marks": 4, "key": a.lower() + "|" + b.lower()})
        p = PURPOSE_RE.match(s)
        if p and all(good_word(x) for x in p.group("t").split()):
            t = p.group("t").strip()
            art = "" if t.lower().endswith(("s", "age", "ing", "tion", "ment")) else "a "
            pool.append({"kind": "purpose", "t": t.lower(), "q": f"Explain the purpose of {art}{t.lower()}.", "ans": s,
                         "marks": 3, "key": t.lower() + "#p"})
        m = LIST_RE.match(s)
        if m:
            items = split_items(m.group("items"))
            head = m.group("head").strip(" ,")
            if 3 <= len(items) <= 7 and len(head.split()) >= 2:
                n = min(len(items), 4)
                verb = re.search(r"\b(depends? on|consists? of)\b", s, re.I)
                if verb and "depend" in verb.group(1).lower():
                    subj = re.sub(r"^(?:the\s+)?", "", head, flags=re.I)
                    q = f"State {NUMW.get(n, str(n))} factors on which {subj[0].lower() + subj[1:]} depends."
                else:
                    np = ""
                    for mm in re.finditer(r"\b(?:the|an?)\s+", head, flags=re.I):   # the first short noun phrase
                        cand = head[mm.end():].strip(" ,")
                        if 2 <= len(cand.split()) <= 7 and not re.search(
                                r"\b(is|are|was|were|deals?|that|which|has|have)\b", cand, re.I):
                            np = cand
                            break
                    if not np:
                        continue
                    q = f"State {NUMW.get(n, str(n))} {np[0].lower() + np[1:]}."
                pool.append({"kind": "list", "q": q, "ans": "; ".join(items) + ".", "marks": n,
                             "key": head.lower()})
    for exq, sol, lab in worked_examples(text):                  # v4.5: calculations from worked examples
        pool.append({"kind": "calc", "q": exq, "ans": sol, "marks": 8, "key": "ex|" + exq[:40], "t": "ex|" + exq[:40],
                     "label": lab})
    # "explain" for the strongest terms of the area (answer = the sentences about it)
    score = key_terms(sents)
    for t, sc in sorted(score.items(), key=lambda kv: -kv[1])[:8]:
        if " " not in t or sc < 3:
            continue
        about = [s for s in sents if t in s.lower()][:3]
        nxt = re.findall(re.escape(t) + r" ([a-z]+)", " ".join(sents).lower())
        if nxt and len(set(nxt)) == 1 and len(nxt) >= sum(s.lower().count(t) for s in sents):
            continue                                              # always followed by the same word: half a phrase
        prv = re.findall(r"([a-z]+) " + re.escape(t), " ".join(sents).lower())
        if prv and len(set(prv)) == 1 and len(prv) >= sum(s.lower().count(t) for s in sents) and prv[0] not in STOP:
            continue
        if len(about) >= 2:
            pool.append({"kind": "explain", "t": t, "q": f"Write short notes on {t}.", "ans": " ".join(about),
                         "marks": 4, "key": t + "#e"})
    out, seen = [], set()
    for x in pool:
        if x["key"] in seen or x["q"] in used:
            continue
        seen.add(x["key"])
        used.add(x["q"])
        out.append(x)
    rnd.shuffle(out)
    order = {"def": 0, "list": 1, "diff": 2, "purpose": 3, "explain": 4, "calc": 5}
    out.sort(key=lambda x: order[x["kind"]])
    return out


def gen_theory(pages, areas, printed, each, seed=None, style="simple", n_a=3, n_b=0, calc=True):
    """-> (body text in the department's format, marking-guide answers {"1|a|i": …}, [area names used per question],
    number of questions, [question numbers that had to stay simple]).
    style "detailed": every question like Question 1 — (a) Define the following terms: (i) (ii) (iii) … (n_a of them),
    then (b) — one part, or (n_b ≥ 2) "Answer the following:" with its own (i) (ii) … short questions.
    Question 1 (compulsory) takes definitions from across the material; every other question comes from a
    different area, in order, so the paper covers the material from start to end."""
    rnd = random.Random(seed)
    pools = [theory_pool("\n\n".join(pages[i][1] for i in a["idx"]), seed) for a in areas]
    lines, answers, used_areas = [], {}, []
    taken = set()

    terms = set()

    def one(t):                                                   # "horizontal curves" = "horizontal curve"
        return " ".join(w[:-1] if w.endswith("s") and not w.endswith("ss") and len(w) > 3 else w for w in t.split())

    def take(pool, kinds):
        for kind in kinds:
            for x in pool:
                ts = {one(t) for t in (x.get("t"), x.get("t2")) if t}
                if x["kind"] == kind and x["q"] not in taken and not (ts & terms):
                    taken.add(x["q"])
                    terms.update(ts)
                    return x
        return None

    short = []                                                     # (question, what was asked, what was found)
    calcs = []                                                     # questions that got a calculation part
    na = max(2, min(6, int(n_a or 3))) if style == "detailed" else 3       # the lecturer's choice: (i) … (vi)
    nb = max(0, min(6, int(n_b or 0))) if style == "detailed" else 0
    B_KINDS = ("list", "diff", "purpose", "explain")

    def part_b(first, n_q):
        """(b): a calculation from a worked example of the area (when asked), one short question, or
        'Answer the following:' with nb of them as (i) (ii) …"""
        if calc:
            for kk in ([first] if first is not None else []):
                c = take(pools[kk], ("calc",))
                if c:
                    calcs.append(n_q)
                    return [c]
        if nb < 2:
            b = take(pools[first], B_KINDS) if first is not None else None
            if not b:
                for kk in order:
                    b = take(pools[kk], B_KINDS)
                    if b:
                        break
            if not b:                                             # nothing else left: one more term to define
                for kk in ([first] if first is not None else []) + order:
                    b = take(pools[kk], ("def",))
                    if b:
                        break
            if not b:
                short.append((n_q, "(b)", 1, 0))
            return [b] if b else []
        got = []
        for kk in ([first] if first is not None else []) + [x for x in order if x != first]:
            while len(got) < nb:
                x = take(pools[kk], B_KINDS)
                if not x:
                    break
                got.append(x)
            if len(got) >= nb:
                break
        for kk in ([first] if first is not None else []) + [x for x in order if x != first]:
            while len(got) < nb:                                  # notes running out: define a term instead
                x = take(pools[kk], ("def",))
                if not x:
                    break
                got.append(x)
        if len(got) < nb:
            short.append((n_q, "(b)", nb, len(got)))
        if len(got) >= 2:
            return [{"q": "Answer the following:", "subs": [dict(x, term=x["q"]) for x in got]}]
        return got

    # Question 1: (a) define terms from different areas, (b) one more part
    defs = []
    for rnd_ in range(3):
        for k in range(len(pools)):
            d = take(pools[k], ("def",))
            if d:
                defs.append(d)
            if len(defs) == na:
                break
        if len(defs) == na:
            break
    order = [i for i, p in enumerate(pools) if p]
    qn = 0

    def part_marks(parts, total):
        base = [p["marks"] for p in parts]
        s = sum(base)
        if s <= 0:
            return [total // len(parts)] * len(parts)
        lo = 2 if total >= 2 * len(parts) else 1
        m = [max(lo, int(b * total / s)) for b in base]
        while sum(m) > total:                                     # too much: take from the biggest
            i = m.index(max(m))
            if m[i] <= lo:
                break
            m[i] -= 1
        i = 0
        while sum(m) < total:                                     # too little: give to the parts with most points
            order_ = sorted(range(len(m)), key=lambda j: -base[j])
            m[order_[i % len(m)]] += 1
            i += 1
        return m

    def emit(n, parts, area_name):
        """parts: [{q, ans, marks}] or {'subs': [...]} — writes the question and its marking-guide answers."""
        flat = [p for p in parts]
        calc_m = round(each * 2 / 3) if any(p.get("kind") == "calc" for p in flat) and len(flat) > 1 else 0
        if calc_m:                                                # theory parts share the rest; calculation gets more
            rest = [p for p in flat if p.get("kind") != "calc"]
            items = [(id(p), si) for p in rest for si in range(len(p["subs"]) if "subs" in p else 1)]
            base, left = (each - calc_m) // len(items), (each - calc_m) % len(items)
            got = {}
            for j, it in enumerate(items):
                got[it] = base + (1 if j < left else 0)
            ms, sub_m = [], {}
            for pi, p in enumerate(flat):
                if p.get("kind") == "calc":
                    ms.append(calc_m)
                elif "subs" in p:
                    sub_m[pi] = [got[(id(p), si)] for si in range(len(p["subs"]))]
                    ms.append(sum(sub_m[pi]))
                else:
                    ms.append(got[(id(p), 0)])
        elif any("subs" in p for p in flat):
            # roman parts: the same marks for every item; what is left goes to the longest (b) answers
            items = [(pi, si) for pi, p in enumerate(flat) for si in range(len(p["subs"]) if "subs" in p else 1)]
            base = each // len(items)
            left = each - base * len(items)
            got = {it: base for it in items}

            def weight(it):
                p = flat[it[0]]
                x = p["subs"][it[1]] if "subs" in p else p
                return (0 if x.get("kind") == "def" else 1, x.get("marks", 1))
            for it in sorted(items, key=weight, reverse=True)[:left]:
                got[it] += 1
            ms = [sum(got[(pi, si)] for si in range(len(p["subs"]) if "subs" in p else 1)) for pi, p in enumerate(flat)]
            sub_m = {pi: [got[(pi, si)] for si in range(len(p["subs"]))] for pi, p in enumerate(flat) if "subs" in p}
        else:
            ms = part_marks(flat, each)
            sub_m = {}
        for pi, (p, mk) in enumerate(zip(flat, ms)):
            lab = "abcdefgh"[pi]
            if "subs" in p:
                subm = sub_m[pi]
                lines.append(f"{n}. ({lab}) {p['q']}" if pi == 0 else f"({lab}) {p['q']}")
                for si, (s, sm) in enumerate(zip(p["subs"], subm)):
                    rn = ["i", "ii", "iii", "iv", "v", "vi"][si]
                    lines.append(f"({rn}) {s['term']} ({sm} mark{'s' if sm != 1 else ''})")
                    answers[f"{n}|{lab}|{rn}"] = s["ans"]
            else:
                lines.append((f"{n}. ({lab}) " if pi == 0 else f"({lab}) ") + f"{p['q']} ({mk} marks)")
                answers[f"{n}|{lab}|"] = p["ans"]
        used_areas.append(area_name)

    if len(defs) >= 2:
        qn = 1
        if len(defs) < na:
            short.append((1, "(a)", na, len(defs)))
        q1 = [{"q": "Define the following terms as used in this course:", "subs": defs}]
        q1 += part_b(order[0] if order else None, 1)
        emit(1, q1, "across the material")
    k_i = 0
    tries = 0
    simple_left = []

    def free_defs(pool):
        return [x for x in pool if x["kind"] == "def" and x["q"] not in taken and one(x.get("t") or "") not in terms]

    while qn < printed and tries < printed * max(1, len(order)) * 3 and order:
        k = order[k_i % len(order)]
        k_i += 1
        tries += 1
        if style == "detailed" and len(free_defs(pools[k])) >= 2:
            subs = []
            for _x in range(na):
                d = take(pools[k], ("def",))
                if d:
                    subs.append(d)
            if len(subs) < na:
                short.append((qn + 1, "(a)", na, len(subs)))
            bp = part_b(k, qn + 1)
            qn += 1
            emit(qn, [{"q": "Define the following terms:", "subs": subs}] + bp, areas[k]["name"])
            continue
        a = take(pools[k], ("list", "diff", "def", "purpose"))
        if not a:
            continue
        if style == "detailed":
            simple_left.append(qn + 1)
        b = None
        if calc:
            b = take(pools[k], ("calc",))
            if b:
                calcs.append(qn + 1)
        b = b or take(pools[k], ("purpose", "explain", "list", "diff", "def"))
        if not b:
            for kk in order:                                       # borrow a second part from the next area
                b = take(pools[kk], ("purpose", "explain", "list", "diff"))
                if b:
                    break
        if not b:
            for kk in order:                                       # or one more term to define
                b = take(pools[kk], ("def",))
                if b:
                    break
        if not b:                                                  # a question is never only (a)
            continue
        qn += 1
        emit(qn, [a, b], areas[k]["name"])
    _ = rnd
    gen_theory.short = short                                      # read by the caller for its message
    gen_theory.calcs = calcs
    return "\n".join(lines), answers, used_areas, qn, simple_left


# ================================================== v4.5: worked examples · answers from the notes ===
EX_START = re.compile(r"^\s*(?:worked\s+)?example\s*(\d+(?:\.\d+)*)?\s*[:.\-–]?\s*(.*)$", re.I)
SOL_START = re.compile(r"^\s*solution\s*[:.\-–]?\s*(.*)$", re.I)
CALC_RE = re.compile(r"\b(calculate|compute|determine|find|evaluate|estimate|design|obtain|work out|solve)\b", re.I)


def worked_examples(text):
    """'Example 4.2 …' followed by 'Solution …' in the notes -> [(question, worked solution)]."""
    out, cur, mode = [], None, None
    for ln in (text or "").split("\n"):
        s = ln.strip()
        m = EX_START.match(s)
        if m:
            if cur and cur["q"] and cur["s"]:
                out.append(cur)
            cur, mode = {"q": [m.group(2)] if m.group(2) else [], "s": [], "no": m.group(1) or ""}, "q"
            continue
        if cur is None:
            continue
        m = SOL_START.match(s)
        if m and mode == "q":
            mode = "s"
            if m.group(1):
                cur["s"].append(m.group(1))
            continue
        if s.isupper() and len(s.split()) <= 9 and not re.search(r"[=\d]", s):      # a new heading ends it
            if cur["q"] and cur["s"]:
                out.append(cur)
            cur, mode = None, None
            continue
        if s:
            cur[mode].append(s)
    if cur and cur["q"] and cur["s"]:
        out.append(cur)
    res = []
    for c in out:
        q = " ".join(" ".join(c["q"]).split())
        if len(q.split()) < 6 or len(q.split()) > 90:
            continue
        sol = "\n".join(c["s"]).strip()
        res.append((q if q.endswith((".", "?")) else q + ".", sol, f"Example {c['no']}".strip()))
    return res


def numbers_in(s):
    return {x.rstrip(".").replace(",", "") for x in re.findall(r"\d+(?:[.,]\d+)?", s or "")}


def _qwords(q):
    q = re.sub(r"\b(define|explain|state|list|discuss|describe|mention|outline|enumerate|write short notes? on|"
               r"differentiate between|distinguish between|what is|what are|the purpose of|briefly|with the aid of "
               r"a sketch|sketch|two|three|four|five|six|following|terms?|as used in this course|answer)\b", " ", q,
               flags=re.I)
    return {_stem(w) for w in words(q) if len(w) >= 3 and w.lower() not in STOP}


def answer_from_notes(question, text, examples=None):
    """The best answer the notes give for a question (or '' when the notes do not cover it)."""
    sents = sentences(text)
    qw = _qwords(question)
    if not qw:
        return ""
    if CALC_RE.search(question):                                      # a calculation: a worked example like it
        best, sc = None, 0.0
        for ex in (examples if examples is not None else worked_examples(text)):
            ew = _stems(ex[0])
            s = len(qw & ew) / max(len(qw), 1)
            if s > sc:
                best, sc = ex, s
        if not best or sc < 0.5:
            return ""
        if numbers_in(question) <= numbers_in(best[0]):              # the same problem: its worked solution
            return best[1]
        return (f"Same method as {best[2] or 'the worked example'} in the notes — work it with this question's values:\n"
                + best[1])
    m = re.search(r"\bdifferentiate between (.+?) and (.+?)[.?]?$", question, re.I) or \
        re.search(r"\bdistinguish between (.+?) and (.+?)[.?]?$", question, re.I)
    if m:
        parts = [answer_from_notes(f"define {m.group(1)}", text), answer_from_notes(f"define {m.group(2)}", text)]
        return " ".join(dict.fromkeys(p for p in parts if p))
    n = re.search(r"\b(state|list|mention|enumerate|outline|give)\b", question, re.I)
    if n:                                                             # a list in the notes about the same thing
        best, sc = None, 0.0
        for lead, items in bullet_lists(text):
            s = len(qw & _stems(lead)) / max(len(qw), 1)
            if s > sc:
                best, sc = "; ".join(items) + ".", s
        for s_ in sents:
            mm = LIST_RE.match(s_)
            if mm and len(split_items(mm.group("items"))) >= 3:
                s = len(qw & _stems(mm.group("head"))) / max(len(qw), 1)
                if s > sc:
                    best, sc = "; ".join(split_items(mm.group("items"))) + ".", s
        if best and sc >= 0.5:
            return best
    scored = []
    for i, s_ in enumerate(sents):
        sw = _stems(s_)
        hit = len(qw & sw) / max(len(qw), 1)
        if hit <= 0:
            continue
        d = DEF_RE.match(s_)
        bonus = 0.6 if d and _stems(d.group(1)) & qw and re.search(r"\bdefine|what is|what are\b", question, re.I) else 0
        bonus += 0.3 if d and _stems(d.group(1)) <= qw else 0
        scored.append((hit + bonus, i, s_))
    scored.sort(reverse=True)
    if not scored or scored[0][0] < 0.5:
        return ""
    want = 1 if re.search(r"\bdefine|what is|what are\b", question, re.I) else 3
    top = sorted([x for x in scored[:want] if x[0] >= 0.5], key=lambda x: x[1])
    return " ".join(x[2] for x in top)


# ------------------------------------------------- 3.0 Nov: the week plan of a course -----
WEEK_RE = re.compile(r"^\s*(\d{1,2})\s*(?:[-–—]|to)?\s*(\d{1,2})?\s*$")
SLO_RE = re.compile(r"^\s*(\d{1,2})\.(\d{1,2})\s*")


def course_plan(path, theory_pages, practical_pages=()):
    """NBTE course specification -> the topics in curriculum order, one per row of the tables:
    [{"kind": "Theory"|"Practical", "go": "1.0", "go_title": ..., "week": "1" or "1 - 2", "w": first week,
      "outcomes": ["1.1 Define airport.", ...], "activities": ..., "resources": ...}]"""
    import pdfplumber
    out = []
    try:
        pdf = pdfplumber.open(path)
    except Exception:                                        # noqa: BLE001
        return out
    with pdf:
        for kind, pages in (("Theory", sorted(set(theory_pages or []))), ("Practical", sorted(set(practical_pages or [])))):
            go, go_title, cur = "", "", None
            for n in pages:
                if not 0 <= n < len(pdf.pages):
                    continue
                try:
                    tables = pdf.pages[n].extract_tables()
                except Exception:                            # noqa: BLE001
                    tables = []
                for t in tables:
                    for row in t:
                        cells = [" ".join((c or "").split()) if c else "" for c in row] + ["", "", "", ""]
                        joined = " ".join(c for c in cells if c)
                        m = re.search(r"General\s+Objectives?\s*(\d{1,2})?\s*\.?\s*0?\s*[:.]?\s*(.*)", joined, re.I)
                        if m and joined.lower().startswith("general"):
                            go = f"{m.group(1)}.0" if m.group(1) else ""
                            go_title = m.group(2).strip(" .:")
                            cur = None
                            continue
                        if cells[0].upper().startswith("WEEK") or cells[1].lower().startswith("specific learning"):
                            continue
                        if re.match(r"^(PROGRAMME|Course|Assessment|Competency|Reference)", joined, re.I):
                            cur = None
                            continue
                        raw_lines = [ln.strip() for ln in (row[1] or "").split("\n") if ln.strip()] if len(row) > 1 else []
                        wk = WEEK_RE.match(cells[0] or "")
                        if wk and raw_lines:
                            a, b = int(wk.group(1)), int(wk.group(2) or wk.group(1))
                            if not 1 <= a <= 20:
                                continue
                            cur = {"kind": kind, "go": go, "go_title": go_title,
                                   "week": f"{a}" if a == b else f"{a} - {b}", "w": a, "outcomes": [],
                                   "head": "", "activities": cells[2], "resources": cells[3]}
                            out.append(cur)
                        elif cur is not None and raw_lines and not cells[0]:
                            cur["activities"] = (cur["activities"] + " " + cells[2]).strip()
                            cur["resources"] = (cur["resources"] + " " + cells[3]).strip()
                        else:
                            continue
                        for ln in raw_lines:                 # numbered outcomes; other lines continue the last one
                            if SLO_RE.match(ln) or not cur["outcomes"]:
                                if not SLO_RE.match(ln) and not cur["outcomes"] and kind == "Theory" and \
                                        len(raw_lines) > 1 and SLO_RE.match(raw_lines[min(1, len(raw_lines) - 1)]):
                                    cur["head"] = (cur["head"] + " " + ln).strip()
                                    continue
                                cur["outcomes"].append(ln)
                            else:
                                cur["outcomes"][-1] += " " + ln
    for x in out:
        x["outcomes"] = [" ".join(o.split()) for o in x["outcomes"] if len(o.split()) >= 2][:20]
    out = [x for x in out if x["outcomes"]]
    out.sort(key=lambda x: (x["kind"] != "Theory", x["w"]))  # the curriculum order: week by week (stable)
    return out
