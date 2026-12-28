"""3.0 Nov: read a SCANNED detail result sheet (a PDF of pictures, or phone photos of the pages) with OCR, on this
PC, with no internet and no AI (Tesseract OCR, built into the installer).

How it reads a page:
1. Straighten it: turn a photo the right way up, flatten a photo taken at an angle (the table's outline), and take
   out the small tilt of a scan.
2. Find the table: its vertical lines give the columns; inside each column the horizontal lines give the rows, so a
   page that is a little curved (a book scan) still reads row by row.
3. Read box by box: the score (top) and the grade (bottom) of every course box, the matric number and name, the
   other courses and the remark. The course codes come from the heading of each column.
4. Check itself: every score must agree with its grade (70 to 74 is AB and so on). When they disagree the box is
   read again in other ways; a score that still disagrees is put right only when the grade leaves one choice, and
   then it is marked "fixed" (amber) for a glance; a box it cannot be sure of is marked red with a picture of it, so
   the person types the right value. Nothing is guessed silently.
Page 1 gives the session, semester, level, programme, the course list (code, title, status, units) and the
summary (Distinction, Upper Credit, ...), which is compared with the remarks it read.
"""
import io
import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

GRADES = [(75, "A"), (70, "AB"), (65, "B"), (60, "BC"), (55, "C"), (50, "CD"), (45, "D"), (40, "E"), (0, "F")]
GRADE_SET = {g for _, g in GRADES}
CODE_RE = re.compile(r"([A-Z]{3})\s*(\d{3})")
MATRIC_RE = re.compile(r"^\d{2}[A-Z]{2,5}\d{2,4}$")
REMARKS = ["DISTINCTION", "UPPER CREDIT", "LOWER CREDIT", "PASS", "RERUNNER", "PROBATION", "WITHDRAWAL",
           "AWAITING RESULT", "INCOMPLETE"]
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


# ------------------------------------------------------------------------------------------ Tesseract ---
def tesseract_path():
    """Where tesseract.exe is: beside the app (the installer puts it there), Program Files, or on the PATH."""
    cands = [os.environ.get("TOPS_TESSERACT", "")]
    here = [os.path.dirname(sys.executable), os.path.dirname(os.path.abspath(__file__)),
            getattr(sys, "_MEIPASS", "")]
    for h in here:
        if h:
            cands += [os.path.join(h, "Tesseract-OCR", "tesseract.exe"), os.path.join(h, "tesseract", "tesseract.exe")]
    cands += [r"C:\Program Files\Tesseract-OCR\tesseract.exe", r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"]
    if os.name == "nt":                                        # installed "for me only", or put somewhere else
        for env in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432"):
            if os.environ.get(env):
                cands += [os.path.join(os.environ[env], "Programs", "Tesseract-OCR", "tesseract.exe"),
                          os.path.join(os.environ[env], "Tesseract-OCR", "tesseract.exe")]
        try:
            import glob
            cands += glob.glob(r"C:\Users\*\AppData\Local\Programs\Tesseract-OCR\tesseract.exe")
            cands += glob.glob(r"C:\Users\*\AppData\Local\Tesseract-OCR\tesseract.exe")
        except Exception:                                      # noqa: BLE001
            pass
        try:
            import winreg
            for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                for key in (r"SOFTWARE\Tesseract-OCR", r"SOFTWARE\WOW6432Node\Tesseract-OCR"):
                    try:
                        with winreg.OpenKey(root, key) as k:
                            cands.append(os.path.join(winreg.QueryValueEx(k, "InstallDir")[0], "tesseract.exe"))
                    except OSError:
                        pass
        except ImportError:
            pass
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return shutil.which("tesseract") or ""


TESSERACT_URL = ("https://github.com/tesseract-ocr/tesseract/releases/download/5.5.3/"
                 "tesseract-ocr-w64-setup-5.5.3.20260724.exe")
TESSERACT_PAGE = "https://github.com/UB-Mannheim/tesseract/wiki"


def available():
    """'' when OCR can be used, else the reason (shown on the page)."""
    try:
        import cv2  # noqa: F401
        import numpy  # noqa: F401
        import pytesseract  # noqa: F401
    except ImportError as exc:
        return (f"a part of the OCR is missing on this PC ({exc.name}). Close the app and start it again with"
                " start.bat (it installs it, internet needed once), or install the newest version of the app.")
    if not tesseract_path():
        return ("the OCR program (Tesseract) is not on this PC yet. Press \"Install the OCR program now\" on this"
                " page (once).")
    return ""


def _tess():
    import pytesseract
    pytesseract.pytesseract.tesseract_cmd = tesseract_path()
    p = tesseract_path()
    if p and os.name == "nt":                                  # the language files are beside tesseract.exe
        td = os.path.join(os.path.dirname(p), "tessdata")
        if os.path.isdir(td):
            os.environ.setdefault("TESSDATA_PREFIX", td)
    return pytesseract


def ocr(img, wl=None, psm=7):
    cfg = f"--psm {psm}" + (f" -c tessedit_char_whitelist={wl}" if wl else "")
    try:
        return _tess().image_to_string(img, config=cfg).strip()
    except Exception:                                          # noqa: BLE001 - one box never stops the reading
        return ""


# ------------------------------------------------------------------------------------------- the pages ---
def pdf_has_text(data):
    try:
        import pdfplumber
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            return any((p.extract_text() or "").strip() for p in pdf.pages[:2])
    except Exception:                                          # noqa: BLE001
        return False


def load_pages(files):
    """[(filename, bytes)] -> [(label, grey image)] in order: every page of a PDF, every photo."""
    import cv2
    import numpy as np
    from PIL import Image, ImageOps
    out = []
    for name, data in files:
        low = name.lower()
        if low.endswith(".pdf"):
            import pypdfium2
            pdf = pypdfium2.PdfDocument(data)
            for i in range(len(pdf)):
                pg = pdf[i]
                w = pg.get_width()
                scale = max(2.0, min(4.2, 3500 / max(w, 1)))     # about 3500 pixels wide
                pil = pg.render(scale=scale).to_pil().convert("L")
                out.append((f"{name} page {i + 1}", np.array(pil)))
            pdf.close()
        else:
            pil = Image.open(io.BytesIO(data))
            pil = ImageOps.exif_transpose(pil).convert("L")         # a phone photo the right way up
            arr = np.array(pil)
            if max(arr.shape) < 2600:                               # small photos are enlarged for the OCR
                f = 3200 / max(arr.shape)
                arr = cv2.resize(arr, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC)
            out.append((name, arr))
    return out


def _bin(img):
    import cv2
    return cv2.adaptiveThreshold(~img, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY, 25, -8)


def _masks(img):
    import cv2
    H, W = img.shape
    bw = _bin(img)
    hor = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (25, 1)))
    ver = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(H // 30, 20))))
    return hor, ver


def _skew(img):
    import cv2
    import numpy as np
    H, W = img.shape
    hor = cv2.morphologyEx(_bin(img), cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (W // 30, 1)))
    L = cv2.HoughLinesP(hor, 1, np.pi / 1800, 200, minLineLength=W // 6, maxLineGap=20)
    if L is None:
        return 0.0
    a = [np.degrees(np.arctan2(y2 - y1, x2 - x1)) for x1, y1, x2, y2 in L.reshape(-1, 4) if x2 != x1]
    a = [x for x in a if abs(x) < 10]
    return float(np.median(a)) if a else 0.0


def _flatten(img):
    """A photo taken at an angle: find the table's outline (four corners) and make it a flat rectangle."""
    import cv2
    import numpy as np
    H, W = img.shape
    hor, ver = _masks(img)
    grid = cv2.dilate(cv2.max(hor, ver), np.ones((5, 5), np.uint8))
    cnts, _ = cv2.findContours(grid, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cnts:
        return img
    c = max(cnts, key=cv2.contourArea)
    if cv2.contourArea(c) < 0.25 * H * W:
        return img
    ap = cv2.approxPolyDP(c, 0.02 * cv2.arcLength(c, True), True)
    if len(ap) != 4:
        return img
    p = ap.reshape(4, 2).astype("float32")
    s, d = p.sum(1), np.diff(p, axis=1).ravel()
    tl, br, tr, bl = p[np.argmin(s)], p[np.argmax(s)], p[np.argmin(d)], p[np.argmax(d)]
    w = int(max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl)))
    h = int(max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr)))
    if w < W * 0.5 or h < H * 0.3:
        return img
    # leave it alone when it is already a straight rectangle (a scan): the tilt step handles that
    if max(abs(tl[1] - tr[1]), abs(bl[1] - br[1]), abs(tl[0] - bl[0]), abs(tr[0] - br[0])) < 25:
        return img
    m = 40
    M = cv2.getPerspectiveTransform(np.float32([tl, tr, br, bl]),
                                    np.float32([[m, m], [w + m, m], [w + m, h + m], [m, h + m]]))
    return cv2.warpPerspective(img, M, (w + 2 * m, h + 2 * m), flags=cv2.INTER_CUBIC, borderValue=255)


def _read_score(im):
    """How well a page reads this way up: words the OCR is sure of."""
    import cv2
    h, w = im.shape
    part = im[: h // 3, w // 8: w * 7 // 8]
    f = min(1.0, 1800 / max(part.shape[1], 1))
    part = cv2.resize(part, None, fx=f, fy=f)
    try:
        d = _tess().image_to_data(part, config="--psm 6", output_type=_tess().Output.DICT)
    except Exception:                                          # noqa: BLE001
        return 0
    return sum(1 for t, c in zip(d["text"], d["conf"]) if len(t.strip()) >= 3 and float(c) > 70)


def _upright(img):
    """A photo the wrong way: a portrait photo of a landscape sheet, or one upside down. The way the words read
    best wins."""
    import cv2
    H, W = img.shape
    if H > W * 1.1:
        tries = [cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE), cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)]
    else:
        tries = [img, cv2.rotate(img, cv2.ROTATE_180)]
    scores = [_read_score(t) for t in tries]
    return tries[scores.index(max(scores))]


def straighten(img):
    import cv2
    img = _upright(img)
    img = _flatten(img)
    a = _skew(img)
    if abs(a) > 0.05:
        H, W = img.shape
        M = cv2.getRotationMatrix2D((W / 2, H / 2), a, 1.0)
        img = cv2.warpAffine(img, M, (W, H), flags=cv2.INTER_CUBIC, borderValue=255)
    return img


# ----------------------------------------------------------------------------------- lines and boxes ---
def _groups(prof, thr, gap):
    import numpy as np
    idx = np.where(prof > thr)[0]
    out = []
    for i in idx:
        if not out or i - out[-1][-1] > gap:
            out.append([int(i)])
        else:
            out[-1].append(int(i))
    return [int(sum(o) / len(o)) for o in out]


class Page:
    def __init__(self, img):
        import cv2
        import numpy as np
        self.img = img
        self.H, self.W = img.shape
        self.hor, self.ver = _masks(img)
        self.xs = _groups(self.ver.sum(0) / 255, self.H * 0.12, 25)
        clean = img.copy()
        clean[cv2.dilate(cv2.max(self.hor, self.ver), np.ones((3, 3), np.uint8)) > 0] = 255
        self.clean = clean
        self._text = None

    def text(self):
        if self._text is None:
            self._text = ocr(self.img, None, 3)
        return self._text

    def rows_in(self, x0, x1, y_from=0, y_to=None):
        """The horizontal lines inside one column (works on a slightly curved page)."""
        w = x1 - x0
        prof = self.hor[y_from:y_to, x0 + 3:x1 - 3].sum(1) / 255
        return [y + y_from for y in _groups(prof, w * 0.5, 10)]

    def box(self, x0, x1, y0, y1, pad=(4, 5)):
        return self.clean[max(y0 + pad[0], 0):max(y1 - pad[0] + 1, y0 + pad[0] + 1),
                          max(x0 + pad[1], 0):max(x1 - pad[1] + 1, x0 + pad[1] + 1)]


def _prep(c, sc, thick):
    import cv2
    import numpy as np
    c = cv2.resize(c, None, fx=sc, fy=sc, interpolation=cv2.INTER_CUBIC)
    c = cv2.GaussianBlur(c, (3, 3), 0)
    _, c = cv2.threshold(c, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    if thick:
        c = cv2.erode(c, np.ones((2, 2), np.uint8))
    return cv2.copyMakeBorder(c, 25, 25, 25, 25, cv2.BORDER_CONSTANT, value=255)


def _ink(c):
    if c.size == 0 or c.std() < 18:
        return 0.0
    return float((c < 128).mean())


def grade_of(s):
    return next(g for m, g in GRADES if s >= m)


def grade_range(g):
    for i, (m, gg) in enumerate(GRADES):
        if gg == g:
            return m, (GRADES[i - 1][0] - 1 if i else 100)
    return None


def bands(c, min_h=6):
    """The lines of writing inside a box, top to bottom: [(y0, y1)]."""
    import cv2
    import numpy as np
    if c.size == 0:
        return []
    n = cv2.normalize(c, None, 0, 255, cv2.NORM_MINMAX)
    _, b = cv2.threshold(n, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    prof = (b > 0).sum(1)
    on = prof > max(2, 0.02 * c.shape[1])
    out, y = [], 0
    H = len(on)
    while y < H:
        if on[y]:
            y0 = y
            while y < H and on[y]:
                y += 1
            out.append([y0, y])
        y += 1
    merged = []
    for a in out:                                              # join pieces of one line split by a thin gap
        if merged and a[0] - merged[-1][1] <= 3:
            merged[-1][1] = a[1]
        else:
            merged.append(a)
    return [(max(a - 3, 0), min(b + 3, H)) for a, b in merged if b - a >= min_h]


def read_score_box(c):
    """-> (score or None, grade, status): status 'ok', 'fixed' (put right from its grade: glance at it),
    'red' (type it), 'abs' or 'empty'."""
    if _ink(c) < 0.006:
        return None, "", "empty"
    bs = bands(c)
    if len(bs) >= 2:
        top, bot = c[bs[0][0]:bs[0][1]], c[bs[1][0]:bs[1][1]]
    else:
        h = c.shape[0]
        top, bot = c[: h // 2 + 3], c[h // 2 - 3:]
    cands = []
    for sc, thick in ((3, False), (4, True), (2, False), (5, False)):
        s = re.sub(r"\D", "", ocr(_prep(top, sc, thick), "0123456789", 7))
        g = re.sub(r"[^A-F]", "", ocr(_prep(bot, sc, thick), "ABCDEFS", 7))
        cands.append((s, g))
        if s and g and len(s) <= 3 and int(s) <= 100 and g in GRADE_SET and grade_of(int(s)) == g and \
                (g != "F" or len(s) >= 2):                    # "2 F" is more often a lost digit than a 2
            return int(s), g, "ok"
        if not s and len(cands) == 1:                         # ABS written in the box?
            t = ocr(_prep(c, 3, False), "ABS", 7)
            if t.replace(" ", "").upper().startswith("ABS"):
                return None, "ABS", "abs"
    gs = [g for _s, g in cands if g in GRADE_SET]
    g = max(set(gs), key=gs.count) if gs else ""
    if g:
        lo, hi = grade_range(g)
        for s, _g in cands:                                   # the grade leaves one number that ends like the reading
            if len(s) >= 1:
                opts = [n for n in range(lo, hi + 1) if str(n).endswith(s[-1:])]
                if len(opts) == 1:
                    return opts[0], g, "fixed"
        return None, g, "red"
    s = next((s for s, _g in cands if s and len(s) <= 3 and int(s) <= 100), "")
    return (int(s) if s else None), (grade_of(int(s)) if s else ""), "red"


PREFIXES = ["CEC", "EED", "GNS", "GST", "MTH", "STA", "PHY", "CHM", "COM", "MEC", "EEC", "BLD", "QUS", "SUR",
            "ARC", "ICT", "AGE", "CHE", "MET", "ELT", "OTM", "BAM", "ACC", "SLT", "FST", "GIT", "WRE"]


def fix_prefix(p, known=()):
    """OCR letters -> the nearest course prefix (fewest letters different; the earlier, commoner one on a tie)."""
    p = p.upper().translate(str.maketrans("0158", "OISB"))
    pool = list(dict.fromkeys(list(known) + PREFIXES))
    if p in pool:
        return p
    if len(p) == 3:
        best = min(pool, key=lambda q: (sum(a != b for a, b in zip(p, q)), pool.index(q)))
        if sum(a != b for a, b in zip(p, best)) <= 1:
            return best
    return p


def read_code(c, known=()):
    """A course code in a box (CEC402); pale print is cleaned firmly; letters put right against known prefixes."""
    dig = str.maketrans("AIlOSBZGQD", "4110582600")
    for v in _matric_variants(c):
        t = ocr(v, "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789", 7).upper().replace(" ", "")
        if len(t) < 5:
            continue
        head, tail = t[:-3], t[-3:].translate(dig)
        if tail.isdigit() and len(head) >= 2:
            return fix_prefix(head[-3:], known) + tail
    return ""


def norm_matric(t):
    t = re.sub(r"[^A-Z0-9/]", "", (t or "").upper())
    m = re.match(r"^(.{2})(.*?)(.{3})$", t)
    if not m:
        return t
    a, b, c = m.groups()
    dig = str.maketrans("OIlSBZG", "0115826")
    let = str.maketrans("0158", "OISB")
    return a.translate(dig) + b.translate(let) + c.translate(dig)


def _matric_variants(c):
    """Small grey writing: the usual cleaning, then a firmer one (pale strokes kept) that suits poor scans."""
    import cv2
    import numpy as np
    yield _prep(c, 3, False)
    for sc, thr in ((3, 210), (4, 210), (2, 210), (3, 185)):
        im = cv2.resize(c, None, fx=sc, fy=sc, interpolation=cv2.INTER_LANCZOS4)
        im = cv2.normalize(im, None, 0, 255, cv2.NORM_MINMAX)
        _, im = cv2.threshold(im, thr, 255, cv2.THRESH_BINARY)
        yield cv2.copyMakeBorder(im, 30, 30, 30, 30, cv2.BORDER_CONSTANT, value=255)
    del np


def fit_remark(t):
    import difflib
    t = " ".join((t or "").upper().split())
    if not t:
        return ""
    m = difflib.get_close_matches(t, REMARKS, n=1, cutoff=0.6)
    if m:
        return m[0]
    m = difflib.get_close_matches(t[:14], [r[:14] for r in REMARKS], n=1, cutoff=0.6)
    if m:
        return next(r for r in REMARKS if r.startswith(m[0]))
    if re.search(r"CORE|[A-Z]{3}\s?\d{3}", t):
        return "OUTSTANDING COURSES"
    return t[:40]


def mend_matrics(rows):
    """Matric numbers: the class pattern (e.g. 24HCE + 3 digits) is the one most rows show; a number that does not
    fit it is made from the pattern and the last digits read, and marked 'fixed' (glance at it). A number that cannot
    be made, or that two students would share, is red."""
    pats = {}
    for r in rows:
        for t in [r["matric"]] + [norm_matric(x) for x in r.get("reads", [])]:
            m = re.match(r"^(\d{2}[A-Z]{2,5})(\d{2,4})$", t)
            if m:
                k = (m.group(1), len(m.group(2)))
                pats[k] = pats.get(k, 0) + 1
    if not pats:
        for r in rows:
            r["matric_st"] = "ok" if r["matric_ok"] else "red"
        return
    (pre, nd), _n = max(pats.items(), key=lambda kv: kv[1])
    for r in rows:
        m = re.match(rf"^{pre}(\d{{{nd}}})$", r["matric"])
        if m:
            r["matric_st"] = "ok"
            continue
        tails = []
        for t in [r["matric"]] + list(r.get("reads", [])):
            d = re.sub(r"\D", "", norm_matric(t))
            if len(d) >= nd:
                tails.append(d[-nd:])
        best = max(set(tails), key=tails.count) if tails else ""
        if best:
            r["matric"], r["matric_st"] = pre + best, "fixed"
        else:
            r["matric_st"] = "red"
    seen = {}
    for r in rows:
        seen.setdefault(r["matric"], []).append(r)
    for mt, rs in seen.items():
        if len(rs) > 1:
            for r in rs:
                if r["matric_st"] != "ok" or len([x for x in rs if x["matric_st"] == "ok"]) > 1:
                    r["matric_st"] = "red"


def png_b64(c):
    import base64
    import cv2
    ok, buf = cv2.imencode(".png", c)
    return base64.b64encode(buf.tobytes()).decode() if ok else ""


# ------------------------------------------------------------------------------------ page 1: legend ---
def read_head(text):
    head = {"department": "", "session": "", "semester": "", "level": "", "programme": ""}
    for ln in text.splitlines():
        u = ln.upper()
        if "DEPARTMENT" in u and ":" in ln and not head["department"]:
            head["department"] = ln.split(":", 1)[-1].strip()
        if "PROGRAMME" in u and ":" in ln and not head["programme"]:
            head["programme"] = ln.split(":", 1)[-1].strip()
        m = re.search(r"((?:19|20)\d{2})\s*/\s*((?:19|20)\d{2})", ln)
        if m and not head["session"]:
            head["session"] = f"{m.group(1)}/{m.group(2)}"
        if not head["semester"]:
            if re.search(r"\bFIRST\b|\b1ST\b", u):
                head["semester"] = "First"
            elif re.search(r"\bSECOND\b|\b2ND\b", u):
                head["semester"] = "Second"
        lm = re.search(r"\b(HND|ND)\s*[-]?\s*(III|II|I|[123])\b", u)
        if lm and "SEMESTER" in u and not head["level"]:
            n = {"1": "I", "2": "II", "3": "III"}.get(lm.group(2), lm.group(2))
            head["level"] = f"{lm.group(1)} {n}"
    return head


def read_summary(text):
    out = {}
    for k in ("DISTINCTION", "UPPER CREDIT", "LOWER CREDIT", "PASS", "RERUNNER", "PROBATION", "TOTAL"):
        m = re.search(rf"\b{k}\b[^0-9\n]{{0,6}}(\d{{1,4}})\b(?!\.)", text.upper())
        if m:
            out[k] = int(m.group(1))
    return out


def read_legend(pg):
    """The course list on page 1: {code: {title, status, units}} in order."""
    import pytesseract  # noqa: F401
    out = {}
    try:
        d = _tess().image_to_data(pg.img, config="--psm 3", output_type=_tess().Output.DICT)
    except Exception:                                          # noqa: BLE001
        return out
    words = [(t.strip(), x, y, w, h) for t, x, y, w, h in zip(d["text"], d["left"], d["top"], d["width"],
                                                               d["height"]) if t.strip()]
    hdr = {}
    for t, x, y, w, h in words:
        u = t.upper().strip("|:;")
        if u == "CODE" and "code" not in hdr:
            hdr["code"] = (x, y, w, h)
        elif u.startswith("STATUS") and "status" not in hdr:
            hdr["status"] = (x, y, w, h)
        elif u.startswith("UNIT") and "units" not in hdr:
            hdr["units"] = (x, y, w, h)
    if "code" not in hdr:
        return out
    cx, cy, _cw, ch = hdr["code"]
    xs = pg.xs
    # the column of "CODE": between the vertical lines around the word
    left = max([x for x in xs if x < cx] or [cx - 60])
    right = min([x for x in xs if x > cx + _cw] or [cx + _cw + 60])
    ys = [y for y in pg.rows_in(left, right) if y > cy + ch]
    rows = [(ys[k], ys[k + 1]) for k in range(len(ys) - 1) if 25 < ys[k + 1] - ys[k] < 200]
    after = sorted(x for x in xs if x > right + 20)               # TITLE | Status | Units, left to right
    t_r = after[0] if len(after) > 0 else right + 500
    s_r = after[1] if len(after) > 1 else None
    u_r = after[2] if len(after) > 2 else None
    for y0, y1 in rows:
        code = read_code(pg.box(left, right, y0, y1, (3, 4)))
        if not code:
            continue
        tv = list(_matric_variants(pg.box(right, t_r, y0, y1, (3, 4))))
        title = ocr(tv[1], None, 7)
        status, units = "", None
        if s_r:
            status = re.sub(r"[^CEGR]", "", ocr(_prep(pg.box(t_r, s_r, y0, y1, (3, 4)), 3, False), "CEGR", 7))[:1]
        if s_r and u_r:
            u = re.sub(r"\D", "", ocr(_prep(pg.box(s_r, u_r, y0, y1, (3, 4)), 3, False), "0123456789", 7))
            units = int(u) if u and int(u) <= 12 else None
        out[code] = {"title": re.sub(r"^[^A-Za-z]+|[^A-Za-z0-9)]+$", "", title).strip(), "status": status,
                     "units": units}
    return out


# ------------------------------------------------------------------------------ the student pages ---
def _col_kind(w, med):
    return "course" if 0.7 * med <= w <= 1.35 * med else ("wide" if w > 1.35 * med else "narrow")


def read_student_page(pg, codes_hint=(), workers=4, progress=None):
    """-> {"codes": [...], "rows": [...]} for one page with the student table, or None."""
    import numpy as np
    xs = pg.xs
    if len(xs) < 8:
        return None
    widths = [xs[i + 1] - xs[i] for i in range(len(xs) - 1)]
    med = float(np.median(widths))
    # the matric column: the widest column in the left third of the table
    left = [i for i in range(len(widths)) if xs[i] < pg.W * 0.45]
    if not left:
        return None
    mi = max(left, key=lambda i: widths[i])
    if widths[mi] < 2.5 * med:
        return None
    # the course columns: the run of similar columns right of the matric column, up to a wide one
    course_cols = []
    j = mi + 1
    cw = float(np.median([widths[k] for k in range(mi + 1, min(mi + 6, len(widths)))] or [med]))
    while j < len(widths) and 0.7 * cw <= widths[j] <= 1.35 * cw:
        course_cols.append(j)
        j += 1
    other_col = j if j < len(widths) and widths[j] > 1.35 * cw else None
    remark_col = len(widths) - 1 if widths[-1] > 2 * cw else None
    if len(course_cols) < 1:
        return None
    # the student rows from the matric column
    mx0, mx1 = xs[mi], xs[mi + 1]
    ys = pg.rows_in(mx0, mx1)
    cells = [(ys[k], ys[k + 1]) for k in range(len(ys) - 1) if ys[k + 1] - ys[k] > 35]
    if len(cells) < 2:
        return None
    # blank strips above the table (the dark edge of a scan) are not rows
    while cells and _ink(pg.box(mx0, mx1, cells[0][0], cells[0][1])) < 0.004:
        cells.pop(0)
    if len(cells) < 2:
        return None
    hts = sorted(y1 - y0 for y0, y1 in cells[1:])
    base = hts[0]
    small = [h for h in hts if h <= base * 1.6]
    row_h = small[len(small) // 2]                             # a normal row (some rows are two rows tall)
    hi = 0                                                     # the heading: the box that says MATRIC / NAMES
    for k in range(min(6, len(cells))):
        t = ocr(_prep(pg.box(mx0, mx1, cells[k][0], cells[k][1]), 2, False), None, 6).upper()
        if re.search(r"MA.R[I1]C|N.M.S|[FP]ULL", t):
            hi = k
            break
    head_top, head_bot = cells[hi][0], cells[hi][1]
    if hi > 0 and cells[hi - 1][1] - cells[hi - 1][0] < 0.6 * row_h:
        head_top = cells[hi - 1][0]                            # a heading split by a short line
    body = [c for c in cells[hi + 1:] if 0.6 * row_h <= c[1] - c[0] <= 2.7 * row_h]
    if not body:
        return None

    # course codes from the column headings: CEC / 402 / 4/C, one line each
    codes = []
    known = []
    for n, j in enumerate(course_cols):
        hb = pg.box(xs[j], xs[j + 1], head_top, head_bot, (3, 4))
        bs = bands(hb)
        code, units, status = "", None, ""
        if len(bs) >= 2:
            pre = ocr(_prep(hb[bs[0][0]:bs[0][1]], 3, False), "ABCDEFGHIJKLMNOPQRSTUVWXYZ", 7).upper()
            num = re.sub(r"\D", "", ocr(_prep(hb[bs[1][0]:bs[1][1]], 3, False), "0123456789", 7))
            if len(pre) >= 2 and len(num) == 3:
                code = fix_prefix(pre[:3], known) + num
            if len(bs) >= 3:
                us = ocr(_prep(hb[bs[2][0]:bs[2][1]], 3, False), "0123456789/CEGR", 7).upper()
                um = re.search(r"(\d)\s*/?\s*([CEGR])", us)
                if um:
                    units, status = int(um.group(1)), um.group(2)
        if not code:
            code = read_code(hb, known)
        if not status and len(bs) >= 3:
            us = ocr(_prep(hb[bs[2][0]:bs[2][1]], 3, False), "0123456789/CEGR", 7).upper()
            status = us[-1:] if us[-1:] in "CEGR" else ""
        codes.append({"code": code or f"COURSE{n + 1}", "units": units, "status": status, "read": bool(code)})
    # one letter wrong in a heading (CRC for CEC): the prefix most columns show puts it right
    pres = [c["code"][:3] for c in codes if c["read"]]
    if pres:
        top = max(set(pres), key=pres.count)
        for c in codes:
            p3 = c["code"][:3]
            if c["read"] and p3 != top and pres.count(top) >= 3 and pres.count(p3) == 1 and \
                    sum(a != b for a, b in zip(p3, top)) == 1:
                c["code"] = top + c["code"][3:]

    def row_cells(j, y0, y1):
        """The box of column j that belongs to the student row y0..y1 (its own lines, the page may curve)."""
        local = pg.rows_in(xs[j], xs[j + 1], max(y0 - row_h // 2, 0), y1 + row_h // 2)
        best = None
        for k in range(len(local) - 1):
            a, b = local[k], local[k + 1]
            if 0.6 * row_h <= b - a <= 2.7 * row_h:
                mid = (a + b) / 2
                if y0 - row_h * 0.35 <= mid <= y1 + row_h * 0.35:
                    if best is None or abs(mid - (y0 + y1) / 2) < abs((best[0] + best[1]) / 2 - (y0 + y1) / 2):
                        best = (a, b)
        return best or (y0, y1)

    jobs = []
    for r, (y0, y1) in enumerate(body):
        for n, j in enumerate(course_cols):
            jobs.append((r, n, j, y0, y1))

    def one(job):
        r, n, j, y0, y1 = job
        a, b = row_cells(j, y0, y1)
        c = pg.box(xs[j], xs[j + 1], a, b)
        s, g, st = read_score_box(c)
        pic = png_b64(pg.img[a:b, xs[j]:xs[j + 1]]) if st in ("red", "fixed") else ""
        return r, n, (s, g, st, pic)

    res = {}
    done = [0]
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for r, n, v in ex.map(one, jobs):
            res[(r, n)] = v
            done[0] += 1
            if progress and done[0] % 20 == 0:
                progress(done[0], len(jobs))

    rows = []
    for r, (y0, y1) in enumerate(body):
        mb = pg.box(mx0, mx1, y0, y1, (3, 4))
        bs = bands(mb)
        mtop = mb[bs[0][0]:bs[0][1]] if bs else mb[: mb.shape[0] // 2]
        mbot = mb[bs[1][0]:bs[1][1]] if len(bs) >= 2 else mb[mb.shape[0] // 2:]
        mt, reads = "", []
        for v in _matric_variants(mtop):
            t = ocr(v, "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/", 7)
            reads.append(t)
            mt = norm_matric(t)
            if MATRIC_RE.match(mt):
                break
        name = ocr(_prep(mbot, 3, False), None, 7)
        name = re.sub(r"[^A-Za-z ,.'-]", "", name).strip(" ,.-")
        cells = [list(res[(r, n)]) for n in range(len(course_cols))]
        if not MATRIC_RE.match(mt) and len(re.sub(r"\D", "", mt)) < 2 and \
                all(c[2] in ("empty", "red") for c in cells):
            continue                                           # not a student row (signatures under the table)
        other, remark = [], ""
        if other_col is not None:
            a, b = row_cells(other_col, y0, y1)
            t = ocr(_prep(pg.box(xs[other_col], xs[other_col + 1], a, b), 3, False), None, 6).upper()
            for m in re.finditer(r"([A-Z]{3})\s*(\d{3})\s+(\d{1,3}|ABS)\s*([A-F]{1,2})?", t):
                sc = None if m.group(3) == "ABS" else int(m.group(3))
                other.append([fix_prefix(m.group(1)) + m.group(2), sc, m.group(4) or ("ABS" if sc is None else "")])
        if remark_col is not None:
            a, b = row_cells(remark_col, y0, y1)
            rb = pg.box(xs[remark_col], xs[remark_col + 1], a, b)
            rbs = bands(rb)
            line = rb[rbs[0][0]:rbs[0][1]] if rbs else rb
            t = " ".join(ocr(_prep(line, 3, False), None, 7).upper().split())
            remark = fit_remark(t)
        rows.append({"matric": mt, "matric_ok": bool(MATRIC_RE.match(mt)), "name": name, "reads": reads,
                     "matric_pic": png_b64(pg.img[y0:y1, mx0:mx1]), "cells": cells, "other": other,
                     "remark": remark})
    return {"codes": codes, "rows": rows}


# ------------------------------------------------------------------------------------ the whole sheet ---
def read_document(files, progress=None):
    """[(filename, bytes)] -> everything read, with what must be checked."""
    pages = load_pages(files)
    if not pages:
        raise ValueError("no pages")
    head, legend, summary = {}, {}, {}
    codes, students, head_codes = [], [], []
    notes = []
    total = len(pages)
    for i, (label, img) in enumerate(pages):
        if progress:
            progress(f"Straightening {label}", i, total)
        pg = Page(straighten(img))
        t = pg.text()
        u = t.upper()
        if not head.get("session"):
            h = read_head(t)
            if h.get("session"):
                head = h
        if ("COURSE TITLE" in u or "SCORE GRADING" in u or "SUMMARY" in u) and "MATRIC" not in u:
            if progress:
                progress(f"Reading the course list on {label}", i, total)
            legend.update(read_legend(pg))
            summary.update(read_summary(t))
            continue

        def pp(done, n, i=i, label=label):
            if progress:
                progress(f"Reading {label}: box {done} of {n}", i + done / max(n, 1), total)
        got = read_student_page(pg, codes, progress=pp)
        if not got:
            notes.append(f"{label}: no student table was found on it")
            continue
        page_codes = [c["code"] for c in got["codes"]]
        if not codes:
            codes = page_codes
            head_codes = got["codes"]
        elif len(page_codes) == len(codes):
            page_codes = codes                                 # the same sheet: the first page's headings
        for r in got["rows"]:
            r["cells"] = {page_codes[n]: v for n, v in enumerate(r["cells"]) if n < len(page_codes)}
            students.append(r)
    if not students:
        raise ValueError("no student rows could be read. Is it a detail result sheet? Try clearer photos.")
    mend_matrics(students)
    # the course list of page 1 and the column headings: one code per course (the heading wins when they differ)
    fixed = {}
    for k, v in legend.items():                               # page 1 is often faint: keep what matches a heading
        if k in codes:
            fixed[k] = v
        else:
            same = [c for c in codes if c[-3:] == k[-3:] and c not in legend]
            if len(same) == 1:
                fixed[same[0]] = v
    for c in head_codes:
        f = fixed.setdefault(c["code"], {"title": "", "status": "", "units": None})
        f["status"] = f.get("status") or c["status"]
        f["units"] = f.get("units") or c["units"]
    legend = fixed
    for c in codes:
        legend.setdefault(c, {"title": "", "status": "", "units": None})
    counts = {"ok": 0, "fixed": 0, "red": 0}
    for s in students:
        for v in s["cells"].values():
            if v[2] in counts:
                counts[v[2]] += 1
        if s.get("matric_st") in ("fixed", "red"):
            counts[s["matric_st"]] += 1
    rem = {}
    for s in students:
        if s["remark"]:
            rem[s["remark"]] = rem.get(s["remark"], 0) + 1
    return {"head": head, "legend": legend, "codes": codes, "students": students, "summary": summary,
            "remarks": rem, "counts": counts, "notes": notes, "pages": total}


def _plain(t):
    return re.sub(r"[<>{}\[\]|]", "", str(t or "")).strip()


def to_store(doc, filename):
    """The checked reading -> the same shape the Success Failure Rate keeps for a typed broadsheet PDF."""
    courses = []
    for code in doc["codes"]:
        lg = doc["legend"].get(code, {})
        scores, people = [], []
        for s in doc["students"]:
            v = s["cells"].get(code)
            if not v or v[2] == "empty":
                continue
            sc = v[0]
            scores.append(sc)
            people.append([s["matric"], _plain(s["name"]), sc, v[1]])
        for s in doc["students"]:                             # carry-overs of this sheet's own courses
            for oc, sc, g in s.get("other", []):
                if oc == code:
                    scores.append(sc)
                    people.append([s["matric"], _plain(s["name"]), sc, g])
        courses.append({"code": f"{code[:-3]} {code[-3:]}", "title": _plain(lg.get("title", "")),
                        "units": str(lg.get("units") or ""), "scores": scores, "students": people})
    head = {k: doc["head"].get(k, "") for k in ("department", "session", "semester", "level", "programme")}
    return {"file": filename, "head": head, "courses": courses, "students": len(doc["students"]), "ocr": True}
