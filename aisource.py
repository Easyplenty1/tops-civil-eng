"""3.0 Nov: a file as the source of ✨ AI questions: one of the lecturer's materials, or a file uploaded just for this
(PDF, Word, PowerPoint, text, or a photo / scanned copy). The lecturer ticks the parts (headings) or the pages to use.
Scanned pages (pictures only) are read by the AI first, a few pages at a time, and the text is kept for next time.

Kept in <data>/ai_sources/<token>/ : the uploaded file and source.json (labels, text of each page, parts).
token: "m<material id>" or "u<random>" (an upload; only its owner can use it).
"""
import json
import os
import re
import secrets
import shutil
import time

import qgen

EXTS = (".pdf", ".docx", ".pptx", ".txt", ".jpg", ".jpeg", ".png")
PICS = (".jpg", ".jpeg", ".png")
OCR_BATCH = 5                     # scanned pages read by the AI in one go
MAX_SCANNED = 80


def root(A):
    d = os.path.join(str(A.DATA_DIR), "ai_sources")
    os.makedirs(d, exist_ok=True)
    return d


def _dir(A, token):
    if not re.fullmatch(r"[mu][A-Za-z0-9]{1,40}", token or ""):
        return None
    return os.path.join(root(A), token)


def _save(d, src):
    keep = {k: v for k, v in src.items() if k not in ("path",)}
    with open(os.path.join(d, "source.json"), "w", encoding="utf-8") as fh:
        json.dump(keep, fh)


def _sections(labels, texts, scanned):
    if scanned or not any(t.strip() for t in texts):
        k = 5
        return [{"name": f"{labels[j]} to {labels[min(j + k, len(labels)) - 1]}" if min(j + k, len(labels)) - 1 > j
                 else labels[j], "idx": list(range(j, min(j + k, len(labels))))} for j in range(0, len(labels), k)]
    areas = qgen.split_areas(list(zip(labels, texts)))
    return [{"name": a["name"], "idx": a["idx"]} for a in areas if a["idx"]]


def _read(path):
    """-> (labels, texts, scanned)"""
    ext = os.path.splitext(path)[1].lower()
    if ext in PICS:
        return ["Picture 1"], [""], True
    pages = qgen.read_pages(path) if qgen.can_read(path) else []
    labels, texts = [lb for lb, _t in pages], [t for _lb, t in pages]
    if ext == ".pdf" and sum(len(t.split()) for t in texts) < 40 * max(1, len(texts) // 10 + 1):
        if not labels:
            import pypdfium2 as pdfium
            labels = [f"Page {i}" for i in range(1, len(pdfium.PdfDocument(path)) + 1)]
            texts = [""] * len(labels)
        return labels, texts, True
    return labels, texts, False


def build(A, token, path, name, owner_id):
    d = _dir(A, token)
    os.makedirs(d, exist_ok=True)
    labels, texts, scanned = _read(path)
    src = {"token": token, "name": name, "file": os.path.basename(path) if path.startswith(d) else "",
           "src_path": path, "owner_id": owner_id, "labels": labels, "texts": texts, "scanned": scanned, "ocr": {},
           "sections": _sections(labels, texts, scanned), "mtime": os.path.getmtime(path)}
    _save(d, src)
    src["path"] = path
    return src


def from_material(A, m):
    token = f"m{m['id']}"
    d = _dir(A, token)
    path = A.mat_file(m["stored"])
    try:
        with open(os.path.join(d, "source.json"), encoding="utf-8") as fh:
            src = json.load(fh)
        if src.get("mtime") == os.path.getmtime(path):
            src["path"] = path
            return src
    except (OSError, ValueError):
        pass
    return build(A, token, path, m["title"] or m["fname"], m["owner_id"])


def from_upload(A, filename, data, owner_id):
    ext = os.path.splitext(filename or "")[1].lower()
    if ext not in EXTS:
        raise ValueError("Upload a PDF, Word (.docx), PowerPoint (.pptx), text file or a photo (JPG / PNG).")
    _cleanup(A)
    token = "u" + secrets.token_hex(8)
    d = _dir(A, token)
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, "file" + ext)
    with open(path, "wb") as fh:
        fh.write(data)
    name = re.sub(r"[^\w .()-]+", "_", os.path.basename(filename))[:80]
    try:
        return build(A, token, path, name, owner_id)
    except Exception as exc:                                  # noqa: BLE001
        shutil.rmtree(d, ignore_errors=True)
        raise ValueError(f"Could not read {name}: {exc}") from None


def load(A, token, owner_id=None):
    d = _dir(A, token)
    if not d or not os.path.isfile(os.path.join(d, "source.json")):
        return None
    with open(os.path.join(d, "source.json"), encoding="utf-8") as fh:
        src = json.load(fh)
    u = A.current_user() if owner_id is None else None
    oid = owner_id if owner_id is not None else (u["id"] if u else None)
    if src.get("owner_id") != oid and not (u and u["role"] == "admin"):
        return None
    src["path"] = src.get("src_path") or os.path.join(d, src.get("file") or "")
    return src


def save_ocr(A, src):
    _save(_dir(A, src["token"]), src)


def _cleanup(A, days=30):
    """Uploads older than a month are removed (materials are kept: they are in Materials)."""
    r = root(A)
    for n in os.listdir(r):
        p = os.path.join(r, n)
        try:
            if n.startswith("u") and time.time() - os.path.getmtime(p) > days * 86400:
                shutil.rmtree(p, ignore_errors=True)
        except OSError:
            pass


def pick(src, secs, pfrom, pto):
    """Ticked parts (indexes into sections) and a page range -> sorted page indexes."""
    n = len(src["labels"])
    try:
        a = int(pfrom) if str(pfrom or "").strip() != "" else 0
        b = int(pto) if str(pto or "").strip() != "" else n - 1
    except ValueError:
        a, b = 0, n - 1
    a, b = max(0, min(a, b)), min(n - 1, max(a, b))
    chosen = set()
    tick = [int(x) for x in secs if str(x).isdigit()]
    for i, sc in enumerate(src["sections"]):
        if not tick or i in tick:
            chosen.update(sc["idx"])
    out = sorted(i for i in chosen if a <= i <= b)
    if src.get("scanned"):
        out = out[:MAX_SCANNED]
    return out


def text_of(src, i):
    return (src.get("ocr") or {}).get(str(i)) if src.get("scanned") else src["texts"][i]


def missing(src, idxs):
    if not src.get("scanned"):
        return []
    return [i for i in idxs if str(i) not in (src.get("ocr") or {})]


def notes_text(src, idxs):
    return "\n\n".join(f"[{src['labels'][i]}]\n{text_of(src, i)}" for i in idxs if (text_of(src, i) or "").strip())


def page_image(src, i):
    """-> (mime, bytes) of one scanned page, small enough to send."""
    import io
    from PIL import Image
    path = src["path"]
    ext = os.path.splitext(path)[1].lower()
    if ext in PICS:
        im = Image.open(path)
    else:
        import pypdfium2 as pdfium
        pg = pdfium.PdfDocument(path)[i]
        w = pg.get_width() or 595
        im = pg.render(scale=min(2.2, 1400 / w)).to_pil()
    im = im.convert("RGB")
    im.thumbnail((1600, 1600))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=72)
    return "image/jpeg", buf.getvalue()


def ui(src):
    """What the page shows to tick."""
    return {"ok": True, "token": src["token"], "name": src["name"], "labels": src["labels"], "scanned": src["scanned"],
            "words": sum(len((t or "").split()) for t in src["texts"]),
            "sections": [{"name": sc["name"], "first": src["labels"][sc["idx"][0]],
                          "last": src["labels"][sc["idx"][-1]], "n": len(sc["idx"])} for sc in src["sections"]]}
