"""3.0 (Nov): ✨ Questions and marking guides written by an online AI (Gemini, Claude or OpenAI).

The app stays on this PC; when a lecturer presses "✨ Make them with AI", it sends the TEXT of the chosen pages of
his material (or the topics he types) through this PC's internet to the AI service the Admin chose, and gets back
objective questions with 4 options, or theory questions with marks and a full marking guide. They go into Exam
Questions exactly like the questions the app makes offline, and the lecturer checks and edits everything.
Nothing about students (names, matric numbers, results) is ever sent.

* Admin, ✨ AI for questions: the keys (Gemini has a free allowance), which service is used first, the model
  (found by pressing Test), and who may NOT use it.
* If the first service fails (no internet, the free limit used up), the next one with a key is tried.
* Keys, the choice and the list are the same for every department (kept in the main database)."""
import json
import random
import re
import urllib.error
import urllib.request
from datetime import datetime

import depts

PROVIDERS = {"gemini": "Google Gemini", "claude": "Claude (Anthropic)", "openai": "OpenAI"}
FALLBACK_MODEL = {"gemini": "gemini-flash-latest", "claude": "claude-sonnet-5-5", "openai": "gpt-5-mini"}
MAX_TEXT = 60000                     # characters of notes sent at most (about 30 pages)
SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, dept TEXT, username TEXT, course TEXT, kind TEXT,
    provider TEXT, model TEXT, ok INTEGER, made INTEGER, error TEXT
);
"""


class AIError(Exception):
    pass


def gset(key, default=""):
    try:
        con = depts.raw(depts.MAIN)
        r = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        con.close()
        return r[0] if r and r[0] is not None else default
    except Exception:                                          # noqa: BLE001
        return default


def gput(key, value):
    con = depts.raw(depts.MAIN)
    con.execute("INSERT OR REPLACE INTO settings(key, value) VALUES(?, ?)", (key, value))
    con.commit()
    con.close()


def key_of(p):
    return gset(f"ai_key_{p}").strip()


def model_of(p):
    return gset(f"ai_model_{p}") or FALLBACK_MODEL[p]


def order():
    first = gset("ai_provider") or "gemini"
    return [p for p in [first] + [x for x in PROVIDERS if x != first] if key_of(p)]


def ready():
    return bool(order())


# 3.0 Dec: every staff member may add his OWN key (My account). It is used first; the department's key is the backup
# (when the HOD leaves "Department key as backup" on). aikeys.py sets _OWN to a function -> (provider, key, model).
_OWN = None


def own_key():
    try:
        return _OWN() if _OWN else None
    except Exception:                                          # noqa: BLE001
        return None


def dept_backup():
    return gset("ai_dept_backup") != "0"


def blocked():
    try:
        return set(json.loads(gset("ai_blocked") or "[]"))
    except ValueError:
        return set()


# ------------------------------------------------------------------- calling ---
def _http(url, body=None, headers=None, timeout=150):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if body is not None else "GET",
                                 headers={"content-type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        text = e.read().decode("utf-8", "ignore")[:600]
        if e.code == 429:
            raise AIError("the limit for now is used up (too many requests today or this minute). Try again later,"
                          " or let the Admin add another service.") from None
        if e.code in (401, 403) or "API_KEY_INVALID" in text or "invalid x-api-key" in text.lower():
            raise AIError("the key was refused. The Admin should check the key (✨ AI for questions).") from None
        if e.code == 404 or "not found" in text.lower():
            raise AIError("the model was not found. The Admin should press Test to choose a model.") from None
        if "credit" in text.lower() or "billing" in text.lower() or "quota" in text.lower():
            raise AIError("no credit / quota left on this key.") from None
        raise AIError(f"the service answered {e.code}: {text[:200]}") from None
    except TimeoutError:
        raise AIError(f"no answer within {timeout} seconds: the internet is too slow or blocked. Check that this PC"
                      " can open google.com, then try again.") from None
    except (urllib.error.URLError, OSError) as e:
        reason = getattr(e, "reason", e)
        if "timed out" in str(reason):
            raise AIError(f"no answer within {timeout} seconds: the internet is too slow or blocked. Check that this"
                          " PC can open google.com, then try again.") from None
        raise AIError(f"no connection to the AI service (no internet?): {reason}") from None


def _call(p, prompt, json_out=True, timeout=150, images=None, key=None, model=None):
    """images: [(mime, bytes)] sent with the prompt (scanned pages). key / model: a person's own key (3.0 Dec)."""
    import base64
    k, m = key or key_of(p), model or model_of(p)
    imgs = [(mt, base64.b64encode(b).decode()) for mt, b in (images or [])]
    if p == "gemini":
        cfg = {"temperature": 0.5}
        if "flash" in m and "think" not in m:                 # quick answers: no long "thinking" on Flash
            cfg["thinkingConfig"] = {"thinkingBudget": 0}
        if json_out:
            cfg["responseMimeType"] = "application/json"
        parts = [{"inline_data": {"mime_type": mt, "data": d}} for mt, d in imgs] + [{"text": prompt}]
        body = {"contents": [{"role": "user", "parts": parts}], "generationConfig": cfg}
        try:
            r = _http(f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent", body,
                      {"x-goog-api-key": k}, timeout)
        except AIError as exc:
            if "thinkingConfig" not in cfg or "answered 400" not in str(exc):
                raise
            cfg.pop("thinkingConfig")                     # a model that must think: ask again without it
            r = _http(f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent", body,
                      {"x-goog-api-key": k}, timeout)
        try:
            return "".join(x.get("text", "") for x in r["candidates"][0]["content"]["parts"])
        except (KeyError, IndexError):
            raise AIError("the AI gave no answer (the text may have been blocked).") from None
    if p == "claude":
        r = _http("https://api.anthropic.com/v1/messages",
                  {"model": m, "max_tokens": 16000, "messages": [{"role": "user", "content": [
                      {"type": "image", "source": {"type": "base64", "media_type": mt, "data": d}} for mt, d in imgs]
                      + [{"type": "text", "text": prompt}] if imgs else prompt}]},
                  {"x-api-key": k, "anthropic-version": "2023-06-01"}, timeout)
        return "".join(b.get("text", "") for b in r.get("content", []) if b.get("type") == "text")
    body = {"model": m, "messages": [{"role": "user", "content": [{"type": "text", "text": prompt}] + [
        {"type": "image_url", "image_url": {"url": f"data:{mt};base64,{d}"}} for mt, d in imgs] if imgs else prompt}]}
    if json_out:
        body["response_format"] = {"type": "json_object"}
    r = _http("https://api.openai.com/v1/chat/completions", body, {"Authorization": f"Bearer {k}"}, timeout)
    try:
        return r["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError):
        raise AIError("the AI gave no answer.") from None


def ask(prompt, json_out=True, images=None):
    """-> (text, provider). The person's own key first (3.0 Dec), then the department's services that have a key."""
    errors = []
    own = own_key()
    if own:
        p, k, m = own
        try:
            return _call(p, prompt, json_out, images=images, key=k, model=m), p
        except AIError as exc:
            errors.append(f"Your own key ({PROVIDERS.get(p, p)}): {exc}")
        if not dept_backup():
            raise AIError(" | ".join(errors))
    for p in order():
        try:
            return _call(p, prompt, json_out, images=images) if images else _call(p, prompt, json_out), p
        except AIError as exc:
            errors.append(f"{PROVIDERS[p]}: {exc}")
    if not errors:
        raise AIError("the Admin has not added an AI key yet (✨ AI for questions).")
    raise AIError(" | ".join(errors))


def list_models(p, timeout=20, key=None):
    """The models this key can use, best first -> [ids]."""
    k = key or key_of(p)
    if p == "gemini":
        r = _http("https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000", timeout=timeout, headers={"x-goog-api-key": k})
        ids = [x["name"].split("/", 1)[-1] for x in r.get("models", [])
               if "generateContent" in (x.get("supportedGenerationMethods") or [])]
        ids = [i for i in ids if i.startswith("gemini") and not re.search(r"image|tts|audio|live|embed|vision|robotics"
                                                                            r"|computer|native", i)]

        def score(i):                                     # a numbered, stable Flash first ("-latest" can be busy)
            v = [int(x) for x in re.findall(r"\d+", i)[:2]] or [0]
            return ("flash" in i and "lite" not in i, "preview" not in i and "exp" not in i, "latest" not in i, v)
        return sorted(ids, key=score, reverse=True)
    if p == "claude":
        r = _http("https://api.anthropic.com/v1/models?limit=100", timeout=timeout, headers={"x-api-key": k,
                                                                            "anthropic-version": "2023-06-01"})
        data = r.get("data", [])
        data.sort(key=lambda x: ("sonnet" in x["id"], x.get("created_at") or ""), reverse=True)
        return [x["id"] for x in data]
    r = _http("https://api.openai.com/v1/models", timeout=timeout, headers={"Authorization": f"Bearer {k}"})
    data = [x for x in r.get("data", []) if x["id"].startswith("gpt") and not re.search(
        r"audio|realtime|tts|image|transcribe|search|embed|instruct|codex|\d{4}-\d{2}-\d{2}", x["id"])]
    data.sort(key=lambda x: ("mini" in x["id"] and "nano" not in x["id"], x.get("created") or 0), reverse=True)
    return [x["id"] for x in data]


_TEX_ESC = re.compile(r"(?<!\\)\\(?=[ ,;!]|(?:text|dfrac|frac|tfrac|boxed|times|theta|tan|sqrt|sum|sin|cos|left|right|"
                      r"Rightarrow|rightarrow|uparrow|downarrow|circ|alpha|beta|gamma|delta|Delta|sigma|Sigma|tau|phi|"
                      r"mu|pi|rho|omega|Omega|lambda|quad|qquad|cdot|approx|le|ge|leq|geq|neq|infty|vec|bar|hat|int|"
                      r"log|ln|pm|mathrm|varepsilon|epsilon|eta|kappa|nu|psi|partial|propto|therefore|degree)(?![A-Za-z]))")


def parse_json(text):
    t = (text or "").strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    t = _TEX_ESC.sub(r"\\\\", t)                    # 3.0 Nov: "\frac" written with one backslash in JSON
    i, j = t.find("{"), t.rfind("}")
    if i < 0 or j < i:
        raise AIError("the AI's answer was not in the expected form. Try again.")
    try:
        return json.loads(t[i:j + 1])
    except ValueError:
        raise AIError("the AI's answer was cut or not in the expected form. Try again with fewer questions.") from None


# ---------------------------------------------------------------- questions ---
def _course_line(info):
    return (f"Course: {info.get('code', '')} {info.get('title', '')}. Level: {info.get('level', '')} "
            "(Nigerian polytechnic, National Diploma / Higher National Diploma, Civil Engineering Technology unless"
            " the course says otherwise).")


def _notes(text):
    t = (text or "").strip()
    return t[:MAX_TEXT] + ("\n[... the rest of the notes was not sent]" if len(t) > MAX_TEXT else "")


def make_cbt(text, n, info, extra=""):
    """-> [{q, opts (4), ans (0-3), fig}]"""
    areas = ", ".join(info.get("areas") or [])
    prompt = f"""You are an experienced examiner setting a computer-based objective (multiple choice) examination.
{_course_line(info)}
{('Areas to cover, spread evenly: ' + areas) if areas else ''}
Write exactly {n} multiple-choice questions based ONLY on the lecture notes below.
Rules:
- Each question has exactly 4 options; exactly one is correct; the 3 wrong options are plausible, of the same kind
  (numbers with numbers, terms with terms) and clearly wrong to someone who studied the notes.
- Mix recall, understanding and short calculations (give numbers; the correct option must be the exact result).
- No "all of the above" / "none of the above". No question repeated. British English. Plain text, no Markdown.
{('- The lecturer also asks: ' + extra.strip()) if extra.strip() else ''}
Answer ONLY with JSON in this form:
{{"questions": [{{"q": "question text", "options": ["...", "...", "...", "..."], "answer": 0}}]}}
where "answer" is the index (0-3) of the correct option.

LECTURE NOTES:
{_notes(text)}"""
    raw, p = ask(prompt)
    data = parse_json(raw)
    out, seen, rnd = [], set(), random.Random()
    for q in data.get("questions") or []:
        try:
            stem = " ".join(str(q.get("q") or "").split())
            opts = [" ".join(str(o).split()) for o in (q.get("options") or [])][:4]
            a = int(q.get("answer"))
        except (TypeError, ValueError, AttributeError):
            continue
        if len(stem) < 8 or len(opts) != 4 or len({o.lower() for o in opts}) != 4 or not 0 <= a <= 3 or stem in seen:
            continue
        seen.add(stem)
        right = opts[a]
        rnd.shuffle(opts)                                     # the right answer is not always A
        out.append({"q": stem, "opts": opts, "ans": opts.index(right), "fig": ""})
    if not out:
        raise AIError("no usable question came back. Try again.")
    return out[:n]


def read_scanned(images, labels):
    """Scanned pages (pictures) -> their text, read by the AI (formulas in LaTeX). -> [text per page]"""
    prompt = f"""These {len(images)} images are pages of a lecturer's handout ({', '.join(labels)}).
Write out ALL the text of each page exactly as it is, in reading order: headings, paragraphs, lists, tables (with |),
worked examples and formulas (in LaTeX between $$ and $$). Describe a drawing in one line in [brackets].
Do not add anything that is not on the page. Answer ONLY with JSON: {{"pages": ["text of page 1", "text of page 2"]}}
with exactly {len(images)} strings, in the same order as the images."""
    raw, _p = ask(prompt, images=images)
    data = parse_json(raw)
    pages = [str(x or "") for x in (data.get("pages") or [])]
    if not any(t.strip() for t in pages):
        raise AIError("no text could be read from the scanned pages.")
    return (pages + [""] * len(images))[:len(images)]


# ------------------------------------------------- 📋 curriculum of a course (service courses) ---
PLAN_JSON = """{"title": "course title", "programme": "programme / department", "rows": [
  {"kind": "Theory", "week": "1", "go": "1.0", "go_title": "General Objective", "outcomes": ["1.1 ...", "1.2 ..."],
   "activities": "teacher's activities", "resources": "resources"}]}"""


def _plan_rows(data):
    out = []
    for x in (data.get("rows") or []):
        if not isinstance(x, dict):
            continue
        wk = " ".join(str(x.get("week") or "").replace("–", "-").split())
        m = re.match(r"(\d{1,2})", wk)
        outs = [" ".join(str(o).split()) for o in (x.get("outcomes") or []) if str(o).strip()]
        if not (m and outs):
            continue
        out.append({"kind": "Practical" if str(x.get("kind") or "").lower().startswith("prac") else "Theory",
                    "go": " ".join(str(x.get("go") or "").split())[:8], "go_title": " ".join(str(x.get("go_title") or "").split()),
                    "week": wk, "w": int(m.group(1)), "outcomes": outs, "head": "",
                    "activities": " ".join(str(x.get("activities") or "").split()),
                    "resources": " ".join(str(x.get("resources") or "").split())})
    return out


def _plan_info(info):
    return (f"Course: {info.get('code', '')} {info.get('title', '')}. Taught to: {info.get('dept') or 'another department'}"
            f" ({info.get('cls', '')}), Nigerian polytechnic (NBTE curriculum)."
            + (f" {info['extra']}" if info.get("extra") else ""))


def match_course(info, nbte):
    """3.0 Nov: which course of the NBTE curriculum is this course (taught under another code or title)?"""
    lst = "\n".join(f"{c['code']}: {c.get('title') or ''} ({c.get('cls') or ''})" for c in nbte[:500])
    prompt = f"""A Nigerian polytechnic department teaches the course below, but its code or title is not the same as in
the NBTE curriculum. {_plan_info(info)}
Here is the list of the courses of the NBTE curriculum (code: title (class)):
{lst}
Which ONE of them is the same course? Compare the title and content, not only the code. If none is clearly the same,
answer with an empty code.
Answer ONLY with JSON: {{"code": "the NBTE code from the list, or empty", "reason": "one short sentence"}}"""
    raw, _p = ask(prompt)
    data = parse_json(raw)
    code = " ".join(str(data.get("code") or "").upper().split())
    ok = {re.sub(r"\s+", "", c["code"]).upper(): c["code"] for c in nbte}
    return ok.get(re.sub(r"\s+", "", code), ""), str(data.get("reason") or "")[:200]


def curriculum_rows(info, text="", images=None):
    """The course specification (text, or photos / scans of its pages) -> week-by-week rows, copied exactly."""
    prompt = f"""{'These images are' if images else 'The text below is'} the NBTE course specification of this course
(or of a whole curriculum that contains it). {_plan_info(info)}
Copy the course specification of {info.get('code', '')} EXACTLY as written, in order: for every week (or weeks, e.g.
"1 - 2") the General Objective it belongs to (number and title), the Specific Learning Outcomes (numbered, word for
word), the teacher's activities and the resources. Theory and Practical parts both, marked by "kind".
Do not invent or improve anything. If the course is not there, answer {{"rows": []}}.
Answer ONLY with JSON in this form:
{PLAN_JSON}
{('TEXT:' + chr(10) + _notes(text)) if text else ''}"""
    raw, _p = ask(prompt, images=images) if images else ask(prompt)
    data = parse_json(raw)
    return _plan_rows(data), data


def _gemini_web(prompt, timeout=200):
    """Gemini with Google Search + reading web pages / PDFs. -> (text, [urls])"""
    own = own_key()
    k, m = (own[1], own[2]) if own and own[0] == "gemini" else (key_of("gemini"), model_of("gemini"))
    if not k:
        raise AIError("finding the curriculum online needs a Google Gemini key (your own in My account, or the"
                      " department's).")
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "tools": [{"google_search": {}}, {"url_context": {}}], "generationConfig": {"temperature": 0.2}}
    r = _http(f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent", body,
              {"x-goog-api-key": k}, timeout)
    try:
        cand = r["candidates"][0]
        text = "".join(x.get("text", "") for x in cand["content"]["parts"])
    except (KeyError, IndexError):
        raise AIError("the AI gave no answer.") from None
    urls = [u.get("retrievedUrl") for u in (cand.get("urlContextMetadata") or {}).get("urlMetadata") or []
            if u.get("retrievedUrl")]
    urls += [c.get("web", {}).get("uri") for c in (cand.get("groundingMetadata") or {}).get("groundingChunks") or []
             if c.get("web", {}).get("uri")]
    return text, urls


def find_curriculum(info):
    """Search the internet for the official NBTE curriculum that has this course and copy its specification."""
    prompt = f"""Find on the internet the OFFICIAL NBTE curriculum document (usually a PDF) of the Nigerian polytechnic
programme that contains this course, open it and read the course specification. {_plan_info(info)}
Search for the course code and title together with "NBTE curriculum" and the programme name.
Copy the course specification EXACTLY as written (do not invent anything). If you cannot open an official document
that really contains this course, answer with "found": false and an empty "rows".
Answer ONLY with JSON (no other text) in this form:
{{"found": true, "url": "the address of the document you read", "document": "its title",
  "pages": "the pages of the course in it", {PLAN_JSON[1:]}"""
    text, urls = _gemini_web(prompt)
    data = parse_json(text)
    return _plan_rows(data) if data.get("found") else [], data, urls


def draft_curriculum(info, weeks=15):
    """LAST RESORT: a week-by-week outline written by the AI (not the official curriculum)."""
    prompt = f"""No copy of the official NBTE curriculum of this course can be found. Write a DRAFT week-by-week
course outline for it, the way NBTE course specifications are written. {_plan_info(info)}
Units: {info.get('units') or ''}. {weeks} weeks. General Objectives numbered 1.0, 2.0 ...; Specific Learning Outcomes
numbered 1.1, 1.2 ... starting with action verbs (Define, Explain, Describe, Calculate ...), teacher's activities and
resources. Standard content for this course at this level in Nigeria.
Answer ONLY with JSON in this form:
{PLAN_JSON}"""
    raw, _p = ask(prompt)
    return _plan_rows(parse_json(raw))


ROMAN = ["i", "ii", "iii", "iv", "v", "vi", "vii", "viii"]


def _fit(marks, total):
    """Whole marks that add up to total (keeping the AI's proportions)."""
    m = [max(1, int(round(float(x or 1)))) for x in marks] or [total]
    s = sum(m)
    if s != total:
        m = [max(1, int(x * total / s)) for x in m]
        i = 0
        while sum(m) < total:
            m[i % len(m)] += 1
            i += 1
        while sum(m) > total and max(m) > 1:
            m[m.index(max(m))] -= 1
    return m


def _lines(t):
    """Keep the AI's line breaks (a $$ formula $$ sits on its own line), tidy the spaces in each line."""
    return "\n".join(" ".join(ln.split()) for ln in str(t or "").split("\n") if ln.strip())


def make_theory(text, printed, each, info, extra="", style="simple", n_a=3, n_b=0, calc=True):
    """-> (body text, marking guide {"n|a|i": answer}, number of questions)"""
    areas = ", ".join(info.get("areas") or [])
    detail = ("Question 1 is compulsory: part (a) asks to define " + str(n_a) + " key terms as roman parts (i), (ii),"
              " (iii)...; part (b) is a short related question." if style == "detailed" or n_a else
              "Question 1 is compulsory and covers the whole course.")
    prompt = f"""You are an experienced examiner setting a written (theory) examination and its marking guide.
{_course_line(info)}
{('Areas to cover, one area per question where possible: ' + areas) if areas else ''}
Write exactly {printed} questions based ONLY on the lecture notes below. EVERY question carries exactly {each} marks.
- {detail}
- Each question has 2 to 4 parts (a), (b), (c)... A part may have roman sub-parts (i), (ii), (iii).
- Use command words: Define, State, List, Explain, Describe, Differentiate, Sketch, Calculate.
{'- Where the notes have worked examples or formulas, include at least one calculation part with NEW numbers.' if calc else '- No calculations.'}
- Marks of the parts (or of the sub-parts) of a question add up to exactly {each}.
- For every part / sub-part give the MARKING GUIDE answer: the model answer with the points the examiner looks for,
  each point or step on its own line (separate lines with \n), with its marks at the end of the line like "(1 mark)"
  or "(2 marks)"; the marks of the lines add up to the marks of that part.
- MATHEMATICS (in the questions and in the marking guide) is written in LaTeX between $$ and $$, each formula or
  calculation step ALONE on its own line, like a textbook:
  a short label line ("Magnitude:", "Taking moments about A:") then the formula line, e.g.
  $$|V_{{A/B}}| = \\sqrt{{80^{{2}} + (-60)^{{2}}}} = \\sqrt{{10000}} = \\boxed{{100\\ \\text{{km/h}}}}$$ (2 marks)
  Use \\dfrac{{a}}{{b}} for fractions, \\sqrt{{}}, ^{{}} and _{{}}, \\times, \\Rightarrow, \\theta, ^{{\\circ}}, units in
  \\text{{}}, and put every FINAL answer in \\boxed{{}}. Keep each formula line short (split long working into steps).
  In JSON every backslash is written twice (\\\\dfrac).
- British English. No Markdown.
{('- The lecturer also asks: ' + extra.strip()) if extra.strip() else ''}
Answer ONLY with JSON in this form:
{{"questions": [{{"parts": [
   {{"q": "part question", "marks": 5, "answer": "marking guide"}},
   {{"q": "part question with sub-parts", "subs": [{{"q": "sub-part", "marks": 2, "answer": "marking guide"}}]}}
]}}]}}

LECTURE NOTES:
{_notes(text)}"""
    raw, p = ask(prompt)
    data = parse_json(raw)
    lines, answers, n = [], {}, 0
    for q in (data.get("questions") or [])[:printed]:
        parts = [x for x in (q.get("parts") or []) if isinstance(x, dict) and (x.get("q") or x.get("subs"))][:8]
        if not parts:
            continue
        n += 1
        units = []                                            # (part index, sub index or None, marks)
        for pi, x in enumerate(parts):
            subs = [s for s in (x.get("subs") or []) if isinstance(s, dict) and s.get("q")][:8]
            x["subs"] = subs
            if subs:
                units += [(pi, si, s.get("marks")) for si, s in enumerate(subs)]
            else:
                units.append((pi, None, x.get("marks")))
        fitted = _fit([u[2] for u in units], each)
        got = {(u[0], u[1]): mk for u, mk in zip(units, fitted)}
        for pi, x in enumerate(parts):
            lab = "abcdefgh"[pi]
            head = f"{n}. ({lab}) " if pi == 0 else f"({lab}) "
            qtext = _lines(x.get("q"))
            if x["subs"]:
                lines.append(head + qtext)
                for si, sq in enumerate(x["subs"]):
                    mk = got[(pi, si)]
                    lines.append(f"({ROMAN[si]}) {_lines(sq.get('q'))} ({mk} mark{'s' if mk != 1 else ''})")
                    answers[f"{n}|{lab}|{ROMAN[si]}"] = str(sq.get("answer") or "").strip()
            else:
                mk = got[(pi, None)]
                lines.append(f"{head}{qtext} ({mk} mark{'s' if mk != 1 else ''})")
                answers[f"{n}|{lab}|"] = str(x.get("answer") or "").strip()
    if not n:
        raise AIError("no usable question came back. Try again.")
    return "\n".join(lines), answers, n


# ------------------------------------------------------------ 🎨 drawings ---
SVG_BAD = {"script", "foreignobject", "iframe", "object", "embed", "image", "audio", "video", "use", "a", "set",
           "animate", "animatemotion", "animatetransform", "handler", "listener"}


def clean_svg(text):
    """Only drawing: no scripts, no links, no outside files -> safe SVG text."""
    import xml.etree.ElementTree as ET
    t = (text or "").strip()
    t = re.sub(r"^```(?:svg|xml|html)?\s*|\s*```$", "", t)
    i, j = t.lower().find("<svg"), t.lower().rfind("</svg>")
    if i < 0 or j < i:
        raise AIError("the AI did not send a drawing. Try again, or describe it more simply.")
    t = t[i:j + 6]
    t = re.sub(r"<!DOCTYPE[^>]*>|<!ENTITY[^>]*>", "", t, flags=re.I)
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    try:
        root = ET.fromstring(t)
    except ET.ParseError:
        raise AIError("the drawing came back broken. Try again.") from None

    def walk(el):
        for ch in list(el):
            tag = ch.tag.split("}")[-1].lower() if isinstance(ch.tag, str) else ""
            if tag in SVG_BAD or not tag:
                el.remove(ch)
                continue
            for k in list(ch.attrib):
                kl = k.split("}")[-1].lower()
                v = ch.attrib[k].strip().lower()
                if kl.startswith("on") or (kl == "href" and not v.startswith("#")) or "javascript:" in v or \
                        ("url(" in v and "url(#" not in v):
                    del ch.attrib[k]
            walk(ch)
    walk(root)
    for k in list(root.attrib):
        if k.lower().startswith("on"):
            del root.attrib[k]
    if "viewBox" not in root.attrib:
        w = re.sub(r"[^\d.]", "", root.attrib.get("width", "1200")) or "1200"
        h = re.sub(r"[^\d.]", "", root.attrib.get("height", "800")) or "800"
        root.set("viewBox", f"0 0 {w} {h}")
    root.attrib.pop("width", None)
    root.attrib.pop("height", None)
    out = ET.tostring(root, encoding="unicode")
    if len(out) < 80 or "<" not in out[5:]:
        raise AIError("the drawing came back empty. Try again.")
    return out


def make_diagram(desc, info, prev="", fix=""):
    """A teaching diagram as clean SVG (works on the free Gemini key)."""
    base = f"""You are a technical illustrator drawing a clear teaching diagram for a lecture shown on a projector.
{_course_line(info)}
Draw: {desc.strip()}
Rules:
- Output ONE complete SVG document only (start with <svg, end with </svg>), viewBox="0 0 1200 800",
  a white background rectangle, black or dark lines (stroke-width 3 to 5), at most 3 soft colours for fills.
- Engineering style: correct proportions, dimension lines with arrows where useful, every important part LABELLED
  (font-family Arial, font-size 26 to 34, never overlapping lines), a short title at the top (font-size 36).
- Use only basic SVG shapes, paths, text and markers. No scripts, no images, no external fonts or links.
- Greek letters and symbols as Unicode (θ, α, °, ≈). British English."""
    if prev and fix:
        prompt = base + f"""
This is the drawing made before:
{prev[:30000]}
Make these changes and send the whole new SVG: {fix.strip()}"""
    else:
        prompt = base
    raw, p = ask(prompt, json_out=False)
    return clean_svg(raw), p


def chat(question, history, info, page_text=""):
    """💬 The lecturer's question in class -> a clear answer in plain text."""
    turns = "\n".join(f"{'LECTURER' if r == 'user' else 'YOU'}: {t[:3000]}" for r, t in history[-12:])
    prompt = f"""You are a helpful teaching assistant to a lecturer during a live class.
{_course_line(info)}
Answer the lecturer's question clearly and correctly, at the level of the students, in British English.
- Plain text only (no Markdown symbols like ** or #). Use short paragraphs, numbered steps or "-" lists.
- For calculations: formula, values, each step, final answer with units. Write powers as x^2, roots as sqrt( ).
- If something is not certain, say so. Keep it short unless asked for more.
{('The page being taught now:' + chr(10) + page_text[:12000]) if page_text else ''}
{('Earlier in this chat:' + chr(10) + turns) if turns else ''}
LECTURER: {question}
YOU:"""
    raw, _p = ask(prompt, json_out=False)
    out = re.sub(r"\*\*(.+?)\*\*", r"\1", (raw or "").strip())
    out = re.sub(r"^#{1,6}\s*", "", out, flags=re.M)
    if not out:
        raise AIError("no answer came back. Try again.")
    return out[:20000]


DETAIL_WORDS = {"short": "about 700 to 1000", "standard": "about 1300 to 1900", "detailed": "about 2200 to 3200"}


def note_topic(info, topic, done_titles=(), detail="standard", n_ex=2, n_diag=1, n_q=5, fix="", before=""):
    """📘 The lecture notes of one topic of the curriculum (one week row) -> marked-up text (see notes.py)."""
    outs = "\n".join(topic.get("outcomes") or [])
    head = topic.get("head") or ""
    prompt = f"""You are an experienced Nigerian polytechnic lecturer writing LECTURE NOTES for your students.
{_course_line(info)}
This is {('Week ' + topic['week']) if topic.get('week') else 'one topic'} of the course ({topic.get('kind') or 'Theory'}).
General Objective {topic.get('go') or ''}: {topic.get('go_title') or ''}
{('Topic heading in the curriculum: ' + head) if head else ''}
Specific learning outcomes to cover fully, in this order:
{outs}
{('Teacher activities in the curriculum: ' + topic['activities']) if topic.get('activities') else ''}
{('Topics already written before this one (do not repeat them): ' + '; '.join(done_titles[-12:])) if done_titles else ''}
Write the notes for THIS topic only, {DETAIL_WORDS.get(detail, DETAIL_WORDS['standard'])} words, clear simple English
for ND/HND students, correct engineering, with Nigerian examples where natural.
FORMAT (follow exactly):
- First line: "## " and a clear title for the topic.
- "### " for sub-headings (one for each learning outcome where sensible).
- Plain paragraphs. Lists with "- " or "1. ". Bold with **text** only for key terms. Small tables with | pipes |.
- ALL mathematics in LaTeX: inline \\( ... \\), displayed on its own line \\[ ... \\]. Units with \\text{{}}.
- {n_ex} worked example(s) where the topic has calculations: "### Worked Example 1: <title>", a "Given:" line, then each
  step on its own line "Step 1: ...", "Step 2: ...", each step's working on the next line as displayed maths
  \\[ ... \\] (one short formula per line, \\dfrac{{a}}{{b}} for fractions, \\sqrt{{}}, \\times, units in \\text{{}}),
  and a final "Answer: \\( ... = \\boxed{{value\\ \\text{{unit}}}} \\)". Check every number.
- In "Answers to Exercises" write calculations the same way (displayed maths, final answer in \\boxed{{}}).
- {('Where a diagram helps (at most ' + str(n_diag) + '), put a line exactly: [DIAGRAM: what to draw, every label to show | caption]') if n_diag else 'No diagrams.'}
- End with "### Summary" (4 to 8 "- " points), then "### Exercises" ({n_q} numbered questions), then
  "### Answers to Exercises" (numbered, with the working for calculations).
- No preface, no notes to the teacher, no code blocks.
{('THE LECTURER ASKS FOR THESE CHANGES to the notes below: ' + fix + chr(10) + 'NOTES TO CHANGE:' + chr(10) + before[:30000]) if fix else ''}"""
    raw, p = ask(prompt, json_out=False)
    text = (raw or "").strip()
    text = re.sub(r"^```[a-z]*\s*|\s*```$", "", text).strip()
    if len(text) < 200 or "##" not in text:
        raise AIError("the notes came back too short. Try again.")
    if not text.startswith("## "):
        text = "## " + (topic.get("go_title") or "Topic") + "\n\n" + text
    return text


def image_provider():
    p = gset("ai_image_provider")
    return p if p in ("gemini", "openai") and key_of(p) else ""


def image_model():
    p = image_provider()
    return gset(f"ai_image_model_{p}") or {"gemini": "gemini-2.5-flash-image", "openai": "gpt-image-1"}.get(p, "")


def make_photo(desc, info):
    """A realistic picture (paid keys only) -> PNG bytes."""
    import base64
    p, m = image_provider(), image_model()
    if not p:
        raise AIError("realistic pictures need a paid image service; the Admin can add one in ✨ AI for questions.")
    prompt = (f"A clear, realistic, well-lit teaching photograph for a civil engineering lecture "
              f"({info.get('code', '')} {info.get('title', '')}): {desc.strip()}. No text in the picture.")
    if p == "gemini":
        r = _http(f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent",
                  {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
                   "generationConfig": {"responseModalities": ["TEXT", "IMAGE"]}}, {"x-goog-api-key": key_of(p)})
        for part in (r.get("candidates") or [{}])[0].get("content", {}).get("parts", []):
            d = part.get("inlineData") or part.get("inline_data")
            if d and d.get("data"):
                return base64.b64decode(d["data"])
        raise AIError("no picture came back (the free Gemini key cannot make pictures; it needs billing).")
    r = _http("https://api.openai.com/v1/images/generations", {"model": m, "prompt": prompt, "size": "1536x1024"},
              {"Authorization": f"Bearer {key_of(p)}"}, timeout=240)
    try:
        return base64.b64decode(r["data"][0]["b64_json"])
    except (KeyError, IndexError, TypeError):
        raise AIError("no picture came back.") from None


def list_image_models(p, timeout=20):
    k = key_of(p)
    if p == "gemini":
        r = _http("https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000", timeout=timeout, headers={"x-goog-api-key": k})
        return [x["name"].split("/", 1)[-1] for x in r.get("models", []) if "image" in x["name"]
                and "generateContent" in (x.get("supportedGenerationMethods") or [])]
    r = _http("https://api.openai.com/v1/models", timeout=timeout, headers={"Authorization": f"Bearer {k}"})
    return sorted([x["id"] for x in r.get("data", []) if x["id"].startswith(("gpt-image", "dall-e"))], reverse=True)


# ===================================================================== pages ===
def register(A):
    from flask import abort, flash, redirect, render_template, request, url_for

    app, db = A.app, A.db
    con = A.connect()
    con.executescript(SCHEMA)
    con.commit()
    con.close()
    A.AIError = AIError

    def allowed(u=None):
        u = u or A.current_user()
        if not u or u["username"] in blocked():
            return False
        return bool(own_key()) or (ready() and dept_backup())

    def check_allowed():
        u = A.current_user()
        if not u or u["username"] in blocked():
            raise AIError("✨ AI is turned off for your account. Ask the Admin.")
        if own_key():
            return
        if not ready():
            raise AIError("✨ AI is not set up yet: add your own AI key in My account (free from Google).")
        if not dept_backup():
            raise AIError("✨ Add your own AI key in My account (free from Google): the department key is not shared.")

    def log(course, kind, ok, made=0, error=""):
        u = A.current_user()
        c = depts.raw(depts.MAIN)
        c.execute("INSERT INTO ai_log(at, dept, username, course, kind, provider, model, ok, made, error)"
                  " VALUES(?,?,?,?,?,?,?,?,?,?)", (datetime.now().strftime("%Y-%m-%d %H:%M"), depts.current(),
                                                   u["username"] if u else "", course, kind,
                                                   ("own " + own_key()[0]) if own_key() else (order() or [""])[0],
                                                   own_key()[2] if own_key() else model_of((order() or ["gemini"])[0]),
                                                   1 if ok else 0, made,
                                                   (error or "")[:300]))
        c.commit()
        c.close()

    def ai_cbt(text, n, info, extra=""):
        try:
            qs = make_cbt(text, n, info, extra)
        except AIError as exc:
            log(info.get("code", ""), "cbt", False, 0, str(exc))
            raise
        log(info.get("code", ""), "cbt", True, len(qs))
        return qs

    def ai_theory(text, printed, each, info, extra="", **kw):
        try:
            out = make_theory(text, printed, each, info, extra, **kw)
        except AIError as exc:
            log(info.get("code", ""), "theory", False, 0, str(exc))
            raise
        log(info.get("code", ""), "theory", True, out[2])
        return out

    A.ai_cbt, A.ai_theory, A.ai_check_allowed, A.ai_log = ai_cbt, ai_theory, check_allowed, log
    app.add_template_global(allowed, "ai_allowed")
    A.ai_allowed = allowed
    app.add_template_global(lambda: PROVIDERS.get((order() or [""])[0], ""), "ai_name")

    # ✨ Questions with AI (three theory sets, one objective set): see aiqsets.py

    # ------------------------------------------------------------ Admin setup ---
    @app.route("/ai-setup", methods=["GET", "POST"])
    @A.roles_required("admin")
    def ai_setup():
        found = {}
        if request.method == "POST":
            f = request.form
            act = f.get("act")
            if act == "save":
                for p in PROVIDERS:
                    k = (f.get(f"key_{p}") or "").strip()
                    if k:
                        gput(f"ai_key_{p}", k)
                    if f.get(f"remove_{p}"):
                        gput(f"ai_key_{p}", "")
                    if f.get(f"model_{p}"):
                        gput(f"ai_model_{p}", f.get(f"model_{p}").strip())
                if f.get("provider") in PROVIDERS:
                    gput("ai_provider", f.get("provider"))
                if f.get("image_provider") is not None:
                    gput("ai_image_provider", f.get("image_provider") if f.get("image_provider") in ("gemini", "openai")
                         else "")
                    ip = gset("ai_image_provider")
                    if ip and f.get("image_model"):
                        gput(f"ai_image_model_{ip}", f.get("image_model").strip())
                flash("Saved.", "ok")
            elif act == "test":
                p = f.get("p")
                if p not in PROVIDERS or not key_of(p):
                    flash("Add the key first.", "error")
                else:
                    try:
                        ms = list_models(p, timeout=20)
                        if ms and (model_of(p) not in ms or (p == "gemini" and "latest" in model_of(p))):
                            gput(f"ai_model_{p}", ms[0])
                        gput(f"ai_models_{p}", json.dumps(ms[:40]))
                        try:
                            gput(f"ai_image_models_{p}", json.dumps(list_image_models(p, 15)[:20]) if p != "claude" else "[]")
                        except AIError:
                            pass
                        tried, txt, last = [], None, None
                        for m in [model_of(p)] + [x for x in ms[:6] if x != model_of(p)]:   # a slow one: the next
                            if len(tried) >= 3:
                                break
                            gput(f"ai_model_{p}", m)
                            tried.append(m)
                            try:
                                txt = _call(p, 'Reply with the JSON {"ok": true}', True, timeout=40)
                                break
                            except AIError as exc:
                                last = exc
                                if "key was refused" in str(exc):
                                    break
                        if txt is None:
                            gput(f"ai_model_{p}", tried[0])
                            raise last
                        flash(f"✔ {PROVIDERS[p]} works (model {model_of(p)}). Answer: {txt.strip()[:60]}"
                              + (f" ({', '.join(tried[:-1])} did not answer in time, so {tried[-1]} is used.)"
                                 if len(tried) > 1 else ""), "ok")
                    except AIError as exc:
                        flash(f"{PROVIDERS[p]}: {exc}", "error")
            elif act == "block":
                b = blocked()
                un = f.get("username") or ""
                if un in b:
                    b.discard(un)
                else:
                    b.add(un)
                gput("ai_blocked", json.dumps(sorted(b)))
            A.log("AI setup", None, act or "")
            db().commit()
            return redirect(url_for("ai_setup"))
        staff = []
        for k in depts.keys():
            try:
                c = depts.raw(k)
                for r in c.execute("SELECT username, full_name, role FROM users WHERE COALESCE(guest_of,'')=''"
                                   " AND COALESCE(status,'active')='active' ORDER BY full_name"):
                    staff.append({"username": r[0], "full_name": r[1], "role": r[2], "dept": depts.short_of(k)})
                c.close()
            except Exception:                                  # noqa: BLE001
                continue
        c = depts.raw(depts.MAIN)
        logs = [dict(r) for r in c.execute("SELECT * FROM ai_log ORDER BY id DESC LIMIT 30")]
        c.close()
        prov = []
        for p, name in PROVIDERS.items():
            try:
                ms = json.loads(gset(f"ai_models_{p}") or "[]")
            except ValueError:
                ms = []
            k = key_of(p)
            prov.append({"p": p, "name": name, "has": bool(k), "masked": (k[:4] + "…" + k[-4:]) if len(k) > 10 else "",
                         "model": model_of(p), "models": ms})
        try:
            imods = {p: json.loads(gset(f"ai_image_models_{p}") or "[]") for p in ("gemini", "openai")}
        except ValueError:
            imods = {}
        return render_template("ai_setup.html", prov=prov, first=gset("ai_provider") or "gemini", staff=staff,
                               blocked=blocked(), logs=logs, found=found, img_p=gset("ai_image_provider"),
                               img_m=image_model() if image_provider() else "", imods=imods)
