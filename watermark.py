"""Watermark on every PDF and Word document the app makes (3.0 Dec).

Default text: CIVIL ENGINEERING DEPARTMENT. The person who looks after the app (Admin) turns it on or off
and changes the text in Settings. The phone app gets the same choice when it updates.

It works for every export at once:
* PDF: every page made with ReportLab gets the faint diagonal text (Canvas.showPage).
* Word: every python-docx file gets the standard Word watermark in each section header (Document.save).
"""
import threading

DEFAULT_TEXT = "CIVIL ENGINEERING DEPARTMENT"
_last = {"on": True, "text": DEFAULT_TEXT}
_off = threading.local()                 # watermark_off() for a file that must stay clean (none today)
A = None


def config():
    """{'on': bool, 'text': str} for the department in use (the last one seen outside a page)."""
    try:
        from flask import has_request_context
        if A is not None and has_request_context():
            on = str(A.setting("wm_on") or "1") == "1"
            text = " ".join(str(A.setting("wm_text") or DEFAULT_TEXT).split())[:60] or DEFAULT_TEXT
            _last.update(on=on, text=text)
    except Exception:                                        # noqa: BLE001
        pass
    if getattr(_off, "v", False):
        return {"on": False, "text": _last["text"]}
    return dict(_last)


# ------------------------------------------------------------------ PDF ----
def _pdf_patch():
    try:
        from reportlab.pdfgen import canvas as rl_canvas
    except Exception:                                        # noqa: BLE001
        return
    if getattr(rl_canvas.Canvas, "_tops_wm", False):
        return
    orig = rl_canvas.Canvas.showPage

    def showPage(self, *a, **k):                             # noqa: N802
        try:
            c = config()
            if c["on"] and c["text"]:
                w, h = self._pagesize
                self.saveState()
                try:
                    self.setFillAlpha(0.10)
                except Exception:                            # noqa: BLE001
                    pass
                self.setFillColorRGB(0.55, 0.55, 0.55)
                from reportlab.pdfbase.pdfmetrics import stringWidth
                size = max(14, min(60, min(w, h) * 1.05 / max(1.0, stringWidth(c["text"], "Helvetica-Bold", 1))))
                self.setFont("Helvetica-Bold", size)
                self.translate(w / 2.0, h / 2.0)
                self.rotate(35 if h >= w else 25)
                self.drawCentredString(0, -size / 3.0, c["text"])
                self.restoreState()
        except Exception:                                    # noqa: BLE001
            pass
        return orig(self, *a, **k)

    rl_canvas.Canvas.showPage = showPage
    rl_canvas.Canvas._tops_wm = True


# ----------------------------------------------------------------- Word ----
_VML = (
    '<w:p xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    ' xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office"'
    ' xmlns:w10="urn:schemas-microsoft-com:office:word"><w:pPr><w:pStyle w:val="Header"/></w:pPr><w:r><w:rPr><w:noProof/></w:rPr>'
    '<w:pict><v:shapetype id="_x0000_t136" coordsize="21600,21600" o:spt="136" adj="10800"'
    ' path="m@7,l@8,m@5,21600l@6,21600e"><v:formulas><v:f eqn="sum #0 0 10800"/><v:f eqn="prod #0 2 1"/>'
    '<v:f eqn="sum 21600 0 @1"/><v:f eqn="sum 0 0 @2"/><v:f eqn="sum 21600 0 @3"/><v:f eqn="if @0 @3 0"/>'
    '<v:f eqn="if @0 21600 @1"/><v:f eqn="if @0 0 @2"/><v:f eqn="if @0 @4 21600"/><v:f eqn="mid @5 @6"/>'
    '<v:f eqn="mid @8 @5"/><v:f eqn="mid @7 @8"/><v:f eqn="mid @6 @7"/><v:f eqn="sum @6 0 @5"/></v:formulas>'
    '<v:path textpathok="t" o:connecttype="custom" o:connectlocs="@9,0;@10,10800;@11,21600;@12,10800"'
    ' o:connectangles="270,180,90,0"/><v:textpath on="t" fitshape="t"/><v:handles><v:h position="#0,bottomRight"'
    ' xrange="6629,14971"/></v:handles><o:lock v:ext="edit" text="t" shapetype="t"/></v:shapetype>'
    '<v:shape id="TOPSWatermark" o:spid="_x0000_s2049" type="#_x0000_t136"'
    ' style="position:absolute;margin-left:0;margin-top:0;width:{W}pt;height:{H}pt;rotation:315;z-index:-251654144;'
    'mso-position-horizontal:center;mso-position-horizontal-relative:margin;mso-position-vertical:center;'
    'mso-position-vertical-relative:margin" o:allowincell="f" fillcolor="#bfbfbf" stroked="f">'
    '<v:fill opacity=".35"/><v:textpath style="font-family:&quot;Arial&quot;;font-size:1pt" string="{T}"/>'
    '<w10:wrap anchorx="margin" anchory="margin"/></v:shape></w:pict></w:r></w:p>')


def _esc(t):
    return (t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"))


def add_to_docx(document, text):
    """Put the watermark in the header of every section of a python-docx Document."""
    from docx.oxml import parse_xml
    w = min(520, 18 * len(text) + 40)
    xml = _VML.replace("{T}", _esc(text)).replace("{W}", str(w)).replace("{H}", str(max(40, int(w / 8))))
    for sec in document.sections:
        for hdr in (sec.header, sec.first_page_header, sec.even_page_header):
            try:
                if hdr.is_linked_to_previous and hdr is not sec.header:
                    continue
                el = hdr._element
                if "TOPSWatermark" in el.xml:
                    continue
                el.append(parse_xml(xml))
            except Exception:                                # noqa: BLE001
                continue


def _docx_patch():
    try:
        from docx.document import Document as DocxDocument
    except Exception:                                        # noqa: BLE001
        return
    if getattr(DocxDocument, "_tops_wm", False):
        return
    orig = DocxDocument.save

    def save(self, path_or_stream):
        try:
            c = config()
            if c["on"] and c["text"]:
                add_to_docx(self, c["text"])
        except Exception:                                    # noqa: BLE001
            pass
        return orig(self, path_or_stream)

    DocxDocument.save = save
    DocxDocument._tops_wm = True


def register(app_module):
    global A
    A = app_module
    A.DEFAULT_SETTINGS.setdefault("wm_on", "1")
    A.DEFAULT_SETTINGS.setdefault("wm_text", DEFAULT_TEXT)
    A.watermark = config
    _pdf_patch()
    _docx_patch()
    return config


_pdf_patch()
_docx_patch()
