"""3.0 (Nov): 📘 Lecture notes: from the marked-up text the AI writes to a web page, a PDF and a Word file.

The text:  "## Title", "### Sub-heading", paragraphs, "- " / "1. " lists, **bold**, | tables |,
maths in LaTeX: inline \\( ... \\), displayed \\[ ... \\] (shown with KaTeX, which comes inside the app),
and [[FIG n]] for the n-th diagram of the topic.
PDF: made by Microsoft Edge (or Chrome) on this PC in the background, so the maths looks exactly as on screen;
page numbers are stamped after. Word: the maths become real Word equations (editable), the diagrams pictures."""
import base64
import html
import io
import os
import re
import shutil
import subprocess
import tempfile

MATH_RE = re.compile(r"(\\\[.+?\\\]|\\\(.+?\\\))", re.S)
FIG_RE = re.compile(r"^\s*\[\[FIG (\d+)\]\]\s*$")


# ------------------------------------------------------------------- HTML ---
def _inline(text):
    """Escape, **bold**, keep the maths for KaTeX."""
    out = []
    for i, part in enumerate(MATH_RE.split(text)):
        if i % 2:
            out.append(html.escape(part, quote=False))
        else:
            t = html.escape(part, quote=False)
            t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
            t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<i>\1</i>", t)
            out.append(t)
    return "".join(out)


def blocks(text):
    """The text -> [(kind, data)] : h2, h3, p, ul, ol, table, math, fig, step, answer."""
    lines = (text or "").replace("\r", "").split("\n")
    out, para, i = [], [], 0

    def flush():
        if para:
            out.append(("p", " ".join(para)))
            para.clear()
    while i < len(lines):
        ln = lines[i].rstrip()
        s = ln.strip()
        if not s:
            flush()
            i += 1
            continue
        if s.startswith("\\[") and "\\]" not in s[2:]:              # displayed maths over several lines
            flush()
            buf = [s]
            i += 1
            while i < len(lines) and "\\]" not in lines[i]:
                buf.append(lines[i].strip())
                i += 1
            if i < len(lines):
                buf.append(lines[i].strip())
            out.append(("math", " ".join(buf)))
            i += 1
            continue
        if s.startswith("\\[") and s.endswith("\\]"):
            flush()
            out.append(("math", s))
        elif FIG_RE.match(s):
            flush()
            out.append(("fig", int(FIG_RE.match(s).group(1))))
        elif s.startswith("## "):
            flush()
            out.append(("h2", s[3:].strip()))
        elif s.startswith("### ") or s.startswith("#### "):
            flush()
            out.append(("h3", s.lstrip("#").strip()))
        elif re.match(r"^[-*•]\s+", s):
            flush()
            items = []
            while i < len(lines) and re.match(r"^\s*[-*•]\s+", lines[i]):
                items.append(re.sub(r"^\s*[-*•]\s+", "", lines[i]).strip())
                i += 1
            out.append(("ul", items))
            continue
        elif re.match(r"^\d{1,2}[.)]\s+", s):
            flush()
            items = []
            while i < len(lines) and (re.match(r"^\s*\d{1,2}[.)]\s+", lines[i]) or
                                      (lines[i].startswith("   ") and lines[i].strip() and items)):
                if re.match(r"^\s*\d{1,2}[.)]\s+", lines[i]):
                    items.append(re.sub(r"^\s*\d{1,2}[.)]\s+", "", lines[i]).strip())
                else:
                    items[-1] += "\n" + lines[i].strip()
                i += 1
            out.append(("ol", items))
            continue
        elif s.startswith("|") and s.count("|") >= 2:
            flush()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                r = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.match(r"^:?-{2,}:?$", c) for c in r if c):
                    rows.append(r)
                i += 1
            out.append(("table", rows))
            continue
        elif re.match(r"^(Step\s+\d+|Given)\s*[:.]", s, re.I):
            flush()
            out.append(("step", s))
        elif re.match(r"^(Answer|Final answer)\s*[:.]", s, re.I):
            flush()
            out.append(("answer", s))
        else:
            para.append(s)
        i += 1
    flush()
    return out


def calc_line(s, answer=False):
    """3.0 Nov: worked-example lines look like the marking guide: fractions full size, the final answer boxed."""
    def disp(m):
        inner = m.group(0)[2:-2]
        return m.group(0)[:2] + ("\\displaystyle " if "\\displaystyle" not in inner else "") + inner + m.group(0)[-2:]
    s = re.sub(r"\\\(.+?\\\)", disp, s)
    if answer and "\\boxed" not in s:
        ms = list(MATH_RE.finditer(s))
        if ms:
            m = ms[-1]
            inner = m.group(0)[2:-2].replace("\\displaystyle ", "")
            i = inner.rfind("=")
            boxed = (inner[:i + 1] + "\\boxed{" + inner[i + 1:].strip() + "}") if i >= 0 else "\\boxed{" + inner + "}"
            s = s[:m.start()] + m.group(0)[:2] + "\\displaystyle " + boxed + m.group(0)[-2:] + s[m.end():]
        else:
            lab, _, val = s.partition(":")
            if val.strip():
                return lab + ": \x00" + val.strip() + "\x01"
    return s


def to_html(text, figs, fig_src):
    """figs: [{caption}] ; fig_src(n) -> the img src of diagram n."""
    h = []
    for kind, d in blocks(text):
        if kind == "h2":
            h.append(f"<h2>{_inline(d)}</h2>")
        elif kind == "h3":
            cls = ' class="ex"' if re.match(r"worked example", d, re.I) else ""
            h.append(f"<h3{cls}>{_inline(d)}</h3>")
        elif kind == "p":
            h.append(f"<p>{_inline(d)}</p>")
        elif kind in ("ul", "ol"):
            h.append(f"<{kind}>" + "".join(f"<li>{_inline(x).replace(chr(10), '<br>')}</li>" for x in d) + f"</{kind}>")
        elif kind == "table":
            body = "".join("<tr>" + "".join((f"<th>{_inline(c)}</th>" if r == 0 else f"<td>{_inline(c)}</td>")
                                            for c in row) + "</tr>" for r, row in enumerate(d))
            h.append(f'<table class="nt">{body}</table>')
        elif kind == "math":
            h.append(f'<div class="dm">{html.escape(d, quote=False)}</div>')
        elif kind == "step":
            h.append(f'<p class="step">{_inline(calc_line(d))}</p>')
        elif kind == "answer":
            a = _inline(calc_line(d, True)).replace("\x00", '<span class="boxed">').replace("\x01", "</span>")
            h.append(f'<p class="ans">{a}</p>')
        elif kind == "fig":
            n = d
            cap = (figs[n - 1].get("caption") if 0 < n <= len(figs) else "") or ""
            src = fig_src(n)
            if src:
                h.append(f'<figure><img src="{src}" alt=""><figcaption>Figure: {html.escape(cap)}</figcaption></figure>')
    return "\n".join(h)


def svg_data_uri(svg):
    return "data:image/svg+xml;base64," + base64.b64encode((svg or "").encode("utf-8")).decode()


# -------------------------------------------------------------------- PDF ---
def find_browser():
    """Microsoft Edge (always on Windows 10/11) or Chrome / Chromium -> path or None."""
    env = os.environ.get("TOPS_BROWSER")
    if env and os.path.exists(env):
        return env
    cands = []
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        if base:
            cands += [os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"),
                      os.path.join(base, "Google", "Chrome", "Application", "chrome.exe")]
    for c in cands:
        if os.path.exists(c):
            return c
    for n in ("msedge", "microsoft-edge", "google-chrome", "chromium", "chromium-browser", "chrome"):
        p = shutil.which(n)
        if p:
            return p
    return None


def html_to_pdf(page_html, timeout=180):
    """A full HTML page -> PDF bytes, printed by Edge / Chrome in the background (no window)."""
    br = find_browser()
    if not br:
        raise RuntimeError("Microsoft Edge or Google Chrome was not found on this PC.")
    tmp = tempfile.mkdtemp(prefix="tops_pdf_")
    try:
        src = os.path.join(tmp, "notes.html")
        out = os.path.join(tmp, "notes.pdf")
        with open(src, "w", encoding="utf-8") as fh:
            fh.write(page_html)
        url = "file:///" + src.replace("\\", "/").lstrip("/")
        base = [br, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
               "--disable-extensions", "--no-pdf-header-footer", "--allow-file-access-from-files",
               "--disable-background-networking", "--disable-component-update", "--disable-sync",
               "--disable-default-apps", "--disable-features=Translate,OptimizationHints,MediaRouter",
               "--metrics-recording-only", "--no-proxy-server",
               "--virtual-time-budget=20000", "--run-all-compositor-stages-before-draw", f"--print-to-pdf={out}", url]
        if os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() == 0:
            base.insert(1, "--no-sandbox")
        # its own profile first (so an Edge window that is open is not used), then the normal one
        tries = [([f"--user-data-dir={os.path.join(tmp, 'profile')}"], min(timeout, 75)), ([], timeout)]
        if os.environ.get("TOPS_PDF_PROFILE") == "0":
            tries = tries[1:]
        for extra, wait in tries:
            cmd = base[:1] + extra + base[1:]
            try:
                subprocess.run(cmd, capture_output=True, timeout=wait,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except subprocess.TimeoutExpired:
                pass
            if os.path.exists(out) and os.path.getsize(out) >= 500:
                break
        if not os.path.exists(out) or os.path.getsize(out) < 500:
            raise RuntimeError("the browser did not make the PDF.")
        with open(out, "rb") as fh:
            return fh.read()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def number_pages(pdf_bytes, footer=""):
    """Page x of y at the bottom of every page except the cover."""
    from pypdf import PdfReader, PdfWriter
    from reportlab.pdfgen import canvas
    r = PdfReader(io.BytesIO(pdf_bytes))
    w = PdfWriter()
    n = len(r.pages)
    for i, pg in enumerate(r.pages):
        if i:
            W, H = float(pg.mediabox.width), float(pg.mediabox.height)
            buf = io.BytesIO()
            c = canvas.Canvas(buf, pagesize=(W, H))
            c.setFont("Helvetica", 8.5)
            c.setFillGray(0.35)
            if footer:
                c.drawString(42, 22, footer[:110])
            c.drawRightString(W - 42, 22, f"Page {i + 1} of {n}")
            c.save()
            buf.seek(0)
            pg.merge_page(PdfReader(buf).pages[0])
        w.add_page(pg)
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


# ------------------------------------------------------------------- Word ---
M = "http://schemas.openxmlformats.org/officeDocument/2006/math"


def _omml(latex, display=False):
    """LaTeX -> an Office Math element (editable equation in Word)."""
    import latex2mathml.converter
    import xml.etree.ElementTree as ET
    from docx.oxml import parse_xml
    mml = latex2mathml.converter.convert(latex.strip())
    root = ET.fromstring(mml)

    def tag(e):
        return e.tag.split("}")[-1]

    def esc(t):
        return html.escape(t or "", quote=False)

    def run(t, plain=False):
        sty = '<m:rPr><m:sty m:val="p"/></m:rPr>' if plain else ""
        return f'<m:r>{sty}<m:t xml:space="preserve">{esc(t)}</m:t></m:r>'

    def kids(e):
        return "".join(conv(c) for c in e)

    def arg(e):
        return conv(e)

    def conv(e):
        t = tag(e)
        ch = list(e)
        if t in ("math", "mrow", "mstyle", "semantics", "mpadded", "mphantom"):
            return kids(e)
        if t == "mi":
            return run(e.text, plain=len(e.text or "") > 1)
        if t in ("mn", "mo", "mtext", "ms"):
            return run(e.text, plain=True)
        if t == "mspace":
            return run(" ", plain=True)
        if t == "mfrac" and len(ch) == 2:
            return f"<m:f><m:num>{arg(ch[0])}</m:num><m:den>{arg(ch[1])}</m:den></m:f>"
        if t == "msup" and len(ch) == 2:
            return f"<m:sSup><m:e>{arg(ch[0])}</m:e><m:sup>{arg(ch[1])}</m:sup></m:sSup>"
        if t == "msub" and len(ch) == 2:
            return f"<m:sSub><m:e>{arg(ch[0])}</m:e><m:sub>{arg(ch[1])}</m:sub></m:sSub>"
        if t == "msubsup" and len(ch) == 3:
            return (f"<m:sSubSup><m:e>{arg(ch[0])}</m:e><m:sub>{arg(ch[1])}</m:sub><m:sup>{arg(ch[2])}</m:sup>"
                    "</m:sSubSup>")
        if t == "msqrt":
            return f'<m:rad><m:radPr><m:degHide m:val="1"/></m:radPr><m:deg/><m:e>{kids(e)}</m:e></m:rad>'
        if t == "mroot" and len(ch) == 2:
            return f"<m:rad><m:deg>{arg(ch[1])}</m:deg><m:e>{arg(ch[0])}</m:e></m:rad>"
        if t in ("munderover", "munder", "mover") and ch:
            base = ch[0]
            op = (base.text or "").strip() if tag(base) == "mo" else ""
            if op in ("∑", "∫", "∏", "∬", "∮"):
                sub = f"<m:sub>{arg(ch[1])}</m:sub>" if len(ch) > 1 and t != "mover" else "<m:sub/>"
                sup = (f"<m:sup>{arg(ch[2] if t == 'munderover' else ch[1])}</m:sup>"
                       if (t == "munderover" and len(ch) > 2) or t == "mover" else "<m:sup/>")
                return f'<m:nary><m:naryPr><m:chr m:val="{op}"/></m:naryPr>{sub}{sup}<m:e/></m:nary>'
            if t == "mover" and len(ch) == 2:
                return f"<m:acc><m:accPr><m:chr m:val=\"{esc(ch[1].text or '¯')}\"/></m:accPr><m:e>{arg(ch[0])}</m:e></m:acc>"
            if t == "munder" and len(ch) == 2:
                return f"<m:limLow><m:e>{arg(ch[0])}</m:e><m:lim>{arg(ch[1])}</m:lim></m:limLow>"
            return kids(e)
        if t == "mtable":
            rows = "".join("<m:mr>" + "".join(f"<m:e>{kids(cell)}</m:e>" for cell in r) + "</m:mr>" for r in ch)
            return f"<m:m>{rows}</m:m>"
        if t == "menclose":                                   # \boxed{…}
            return f"<m:borderBox><m:e>{kids(e)}</m:e></m:borderBox>"
        if t == "mfenced":
            return f"<m:d><m:e>{kids(e)}</m:e></m:d>"
        return kids(e) if ch else run(e.text or "", plain=True)
    inner = conv(root)
    xml = f'<m:oMath xmlns:m="{M}">{inner}</m:oMath>'
    if display:
        xml = f'<m:oMathPara xmlns:m="{M}">{xml.replace(" xmlns:m=" + chr(34) + M + chr(34), "", 1)}</m:oMathPara>'
    return parse_xml(xml)


def _runs(par, text):
    """Text with **bold** and inline maths into a Word paragraph."""
    for i, part in enumerate(MATH_RE.split(text)):
        if not part:
            continue
        if i % 2:
            try:
                par._p.append(_omml(part[2:-2]))
            except Exception:                                  # noqa: BLE001 - keep the LaTeX if it cannot convert
                par.add_run(part)
            continue
        for j, bit in enumerate(re.split(r"\*\*(.+?)\*\*", part)):
            if bit:
                r = par.add_run(bit)
                r.bold = bool(j % 2)


def svg_png(svg, width_px=1400):
    """A diagram (SVG) -> PNG bytes, without any extra program (svglib -> PDF -> pdfium)."""
    from reportlab.graphics import renderPDF
    from svglib.svglib import svg2rlg
    import pypdfium2 as pdfium
    g = svg2rlg(io.StringIO(svg))
    if g is None:
        return None
    pdf = io.BytesIO()
    renderPDF.drawToFile(g, pdf)
    doc = pdfium.PdfDocument(pdf.getvalue())
    pg = doc[0]
    img = pg.render(scale=width_px / max(pg.get_width(), 1)).to_pil()
    out = io.BytesIO()
    img.convert("RGB").save(out, "PNG")
    return out.getvalue()


def to_docx(title_lines, topics, logo=None):
    """topics: [{"label", "text", "figs": [{caption, svg}]}] -> .docx bytes."""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Cm, Pt, RGBColor
    d = Document()
    for s in d.sections:
        s.left_margin = s.right_margin = Cm(2.2)
        s.top_margin = s.bottom_margin = Cm(2)
    st = d.styles["Normal"]
    st.font.name = "Calibri"
    st.font.size = Pt(11.5)
    if logo and os.path.exists(logo):
        p = d.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.add_run().add_picture(logo, width=Cm(2.8))
    for k, ln in enumerate(title_lines):
        p = d.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run(ln)
        r.bold = k < 3
        r.font.size = Pt(18 if k == 2 else 13 if k < 2 else 11.5)
    d.add_page_break()
    for t in topics:
        if t.get("label"):
            p = d.add_paragraph()
            r = p.add_run(t["label"])
            r.font.size = Pt(9.5)
            r.font.color.rgb = RGBColor(0x55, 0x6B, 0x5E)
        for kind, data in blocks(t["text"]):
            if kind == "h2":
                _runs(d.add_heading(level=1), data)
            elif kind == "h3":
                _runs(d.add_heading(level=2), data)
            elif kind in ("p", "step", "answer"):
                p = d.add_paragraph()
                if kind != "p":
                    data = calc_line(data, kind == "answer").replace("\x00", "").replace("\x01", "")
                _runs(p, data)
                if kind != "p":
                    p.paragraph_format.left_indent = Cm(0.6)
                if kind == "answer":
                    for r in p.runs:
                        r.bold = True
            elif kind in ("ul", "ol"):
                for x in data:
                    _runs(d.add_paragraph(style="List Bullet" if kind == "ul" else "List Number"),
                          x.replace("\n", " "))
            elif kind == "math":
                p = d.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                try:
                    p._p.append(_omml(data.strip()[2:-2], display=True))
                except Exception:                              # noqa: BLE001
                    p.add_run(data)
            elif kind == "table" and data:
                n = max(len(r) for r in data)
                tb = d.add_table(rows=len(data), cols=n)
                tb.style = "Table Grid"
                for i, row in enumerate(data):
                    for j in range(n):
                        cell = tb.cell(i, j)
                        cell.text = ""
                        _runs(cell.paragraphs[0], row[j] if j < len(row) else "")
                        if i == 0:
                            for r in cell.paragraphs[0].runs:
                                r.bold = True
            elif kind == "fig":
                figs = t.get("figs") or []
                if 0 < data <= len(figs) and figs[data - 1].get("svg"):
                    try:
                        png = svg_png(figs[data - 1]["svg"])
                    except Exception:                          # noqa: BLE001
                        png = None
                    if png:
                        p = d.add_paragraph()
                        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                        p.add_run().add_picture(io.BytesIO(png), width=Cm(14))
                        c = d.add_paragraph(f"Figure: {figs[data - 1].get('caption') or ''}")
                        c.alignment = WD_ALIGN_PARAGRAPH.CENTER
                        for r in c.runs:
                            r.italic = True
                            r.font.size = Pt(9.5)
        d.add_page_break()
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()
