"""3.0 Nov: uploading the curriculum / course structure (Word, Excel or PDF) with a full, editable preview.

Nothing is saved on upload. The page shows every course found, class by class, in editable boxes, compared with
the curriculum already in the app: ➕ new, ✏ changed (old -> new), = same, ➖ in the app but not in the file. The user
corrects anything, ticks what to add / replace / remove, and only then ✔ Apply saves it. One curriculum per class:
a course is matched by code + class + semester and replaced, never doubled. Totals, the C / E / G line, notes,
summaries and graduation requirements in the file are taken note of (checked, and kept with the curriculum).
"""
import io
import json
import os
import re
import secrets

from allocation import _docx_blocks, _num, norm_class, norm_code, propagate_course, semester_of

HEAD_KEYS = {
    "sn": r"^s\.?\s*/?\s*n\.?$|^no\.?$|serial",
    "code": r"code",
    "title": r"title|^course$|course\s*name",
    "status": r"^s$|^st\.?$|status|^c\s*/\s*e$",
    "l": r"^l$|lecture",
    "t": r"^t$|tutorial",
    "p": r"^p$|practical",
    "cu": r"^c\.?\s*u\.?$|credit|unit",
    "ch": r"^c\.?\s*h\.?$|contact|hours?",
    "prereq": r"pre-?\s*req",
}
CODE_RE = re.compile(r"^\s*([A-Za-z0-9]{2,4})\s*[-.]?\s*(\d{3}[A-Za-z]?)\s*$")


def level_of(text):
    """'ND I- FIRST', 'ND11 FIRST', 'HND II –', 'ND 1 SECOND' -> 'ND 1' / 'ND 2' / 'HND 1' / 'HND 2' or ''."""
    t = (text or "").upper().replace("–", " ").replace("-", " ")
    m = re.search(r"\b(HND|ND)\s*(III|II|I|11|1|2|3)(?![0-9A-Z])", t)
    if not m:
        return ""
    n = {"I": 1, "1": 1, "II": 2, "11": 2, "2": 2, "III": 3, "3": 3}[m.group(2)]
    return f"{m.group(1)} {n}"


def clean_code(raw):
    """-> (code, warning). '1CT 102' -> ('ICT 102', 'typed with the number 1 instead of the letter I')"""
    s = " ".join(str(raw or "").split()).upper()
    m = re.match(r"^([A-Z0-9]{2,4})\s*[-.]?\s*(\d{3}[A-Z]?)$", s)
    if not m:
        return norm_code(s), ""
    pre, num = m.group(1), m.group(2)
    if any(ch.isdigit() for ch in pre):
        fixed = pre.replace("1", "I").replace("0", "O").replace("5", "S")
        if fixed.isalpha():
            return f"{fixed} {num}", f"“{s}” has a number in the letters: read as {fixed} {num}"
    return f"{pre} {num}", ""


def _cols(row):
    low = [" ".join(str(c or "").lower().split()) for c in row]
    if not (any(re.search(HEAD_KEYS["code"], c) for c in low) and any(re.search(HEAD_KEYS["title"], c) for c in low)):
        return None
    cols = {}
    for j, c in enumerate(low):
        for k, rx in HEAD_KEYS.items():
            if k not in cols and c and re.search(rx, c):
                if k == "title" and "code" in c:
                    continue
                cols[k] = j
                break
    return cols if "code" in cols and "title" in cols else None


def _cell(r, cols, k):
    j = cols.get(k)
    return " ".join(str(r[j] or "").split()) if j is not None and j < len(r) else ""


def _int(x):
    v = _num(x)
    return v


def parse_blocks(blocks):
    """[('p', text) | ('t', rows)] -> {'tables': [...], 'extras': [...]}"""
    tables, extras = [], []
    heads = []                                       # paragraphs since the last table
    cur_extra = None
    for kind, x in blocks:
        if kind == "p":
            heads.append(x)
            if re.match(r"^\s*note\b", x, re.I) and tables:
                tables[-1]["note"] = (tables[-1]["note"] + "\n" + x).strip()
                heads.pop()
            continue
        rows = x
        cols, hi = None, 0
        for i, r in enumerate(rows[:5]):
            cols = _cols(r)
            if cols:
                hi = i
                break
        if not cols:                                 # a summary / requirements table: kept as text
            title = next((h for h in reversed(heads) if h), "") or "Table"
            text = "\n".join(" | ".join(c for c in r if c) for r in rows if any(c for c in r))
            extras.append({"title": title, "text": text})
            heads = []
            continue
        heading = " ".join(heads[-3:])
        # paragraphs before the heading that are not headings of a class are notes / requirements
        lone = [h for h in heads if not (level_of(h) and semester_of(h))]
        if lone and tables:
            block = [h for h in lone if not re.search(r"POLYTECHNIC|SCHOOL OF|DEPARTMENT OF", h, re.I)]
            block = [h for h in block if not re.search(r"CURRICULUM\s*/\s*COURSE STRUCTURE|STATUS,\s*UNIT", h, re.I)]
            if block:
                extras.append({"title": block[0], "text": "\n".join(block[1:])})
        heads = []
        t = {"heading": heading, "level": level_of(heading), "semester": semester_of(heading), "rows": [],
             "total": None, "counts": "", "note": ""}
        for r in rows[hi + 1:]:
            cells = [" ".join(str(c or "").split()) for c in r]
            line = " ".join(cells)
            code = _cell(r, cols, "code")
            if not code and re.search(r"\bTOTAL\b", line, re.I):
                nums = {k: _int(_cell(r, cols, k)) for k in ("l", "t", "p", "cu", "ch")}
                t["total"] = nums
                continue
            if not code and re.search(r"\b[CEG]\w*\s*=\s*\d", line):
                t["counts"] = re.sub(r"(\b\w+\s*=\s*\d+)(?:\s+\1)+", r"\1", line).strip()
                continue
            if not CODE_RE.match(code):
                continue
            c, warn = clean_code(code)
            st = _cell(r, cols, "status").upper()
            t["rows"].append({"code": c, "raw": code, "title": _cell(r, cols, "title"),
                              "status": "G" if st in ("G", "GSE", "GS") else (st if st in ("C", "E") else ""),
                              "status_raw": st, "l": _int(_cell(r, cols, "l")), "t": _int(_cell(r, cols, "t")),
                              "p": _int(_cell(r, cols, "p")), "cu": _int(_cell(r, cols, "cu")),
                              "ch": _int(_cell(r, cols, "ch")), "prereq": _cell(r, cols, "prereq").strip(" -"),
                              "warn": [warn] if warn else []})
        if t["rows"]:
            tables.append(t)
    rest = [h for h in heads if not re.search(r"POLYTECHNIC|SCHOOL OF|DEPARTMENT OF", h, re.I)]
    if rest:
        extras.append({"title": rest[0], "text": "\n".join(rest[1:])})
    return {"tables": tables, "extras": [e for e in extras if (e["text"] or "").strip() or e["title"]]}


def read_file(filename, data):
    name = (filename or "").lower()
    if name.endswith(".docx"):
        return parse_blocks(_docx_blocks(data)), None
    if name.endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        blocks = []
        for ws in wb.worksheets:
            rows = [[("" if v is None else " ".join(str(v).split())) for v in row] for row in ws.iter_rows(values_only=True)]
            cur = []
            blocks.append(("p", ws.title))
            for r in rows:                             # one sheet can hold several tables, each under its heading
                filled = [c for c in r if c]
                if len(filled) == 1 and not _cols(r) and level_of(filled[0]):
                    if cur:
                        blocks.append(("t", cur))
                        cur = []
                    blocks.append(("p", filled[0]))
                    continue
                if _cols(r) and cur:
                    blocks.append(("t", cur))
                    cur = []
                if filled or cur:
                    cur.append(r)
            if cur:
                blocks.append(("t", cur))
        out = parse_blocks(blocks)
        for t in out["tables"]:                       # a sheet named "ND I First" is the heading too
            if not t["level"]:
                t["level"] = level_of(t["heading"])
        return out, None
    if name.endswith(".pdf"):
        import curcore
        texts = curcore.page_texts(data)
        try:
            info = curcore.parse(data, texts)          # the NBTE curriculum PDF
            tables = {}
            for c in info["courses"]:
                lv = level_of(c["cls"]) or c["cls"]
                t = tables.setdefault((lv, c["semester"]), {"heading": f"{c['cls']} {c['semester']} Semester",
                                                            "level": lv, "semester": c["semester"], "rows": [],
                                                            "total": None, "counts": "", "note": "", "cls": c["cls"]})
                code, warn = clean_code(c["code"])
                t["rows"].append({"code": code, "raw": c["code"], "title": re.sub(r"\s*\bELECTIVES?\b\s*$", "",
                                                                                 c["title"], flags=re.I).strip(),
                                  "status": "", "status_raw": "", "l": c["l"], "t": c["t"], "p": c["p"], "cu": c["cu"],
                                  "ch": c["ch"], "prereq": c.get("prereq") or "", "warn": [warn] if warn else []})
            return {"tables": list(tables.values()), "extras": []}, {"programme": info["programme"]}
        except ValueError:
            pass
        import pdfplumber
        blocks = []
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            for page in pdf.pages:
                text = page.extract_text() or ""
                tbls = page.extract_tables() or []
                lines = text.splitlines()
                for tb in tbls:
                    head = next((ln for ln in lines if level_of(ln) and semester_of(ln)), "")
                    if head:
                        blocks.append(("p", head))
                        lines = lines[lines.index(head) + 1:]
                    blocks.append(("t", [[c or "" for c in r] for r in tb]))
        return parse_blocks(blocks), None
    raise ValueError("use a Word (.docx), Excel (.xlsx) or PDF file")


def check(tables, existing_codes):
    """Warnings: totals, the C / E / G line, duplicate codes, prerequisites, units."""
    seen = {}
    for t in tables:
        for r in t["rows"]:
            seen.setdefault(r["code"], []).append((t, r))
    file_codes = set(seen)
    for code, uses in seen.items():
        titles = {u[1]["title"].lower() for u in uses}
        if len(uses) > 1 and len(titles) > 1:
            for t, r in uses:
                others = "; ".join(f"{u[0]['label']}: {u[1]['title']}" for u in uses if u[1] is not r)
                r["warn"].append(f"{code} is also in {others}")
    for t in tables:
        tw = []
        if t.get("total"):
            for k in ("l", "t", "p", "cu", "ch"):
                want = t["total"].get(k)
                got = sum(r[k] or 0 for r in t["rows"])
                if want is not None and want != got:
                    tw.append(f"the file's TOTAL {k.upper()} is {want}, the courses add up to {got}")
        if t.get("counts"):
            by = {}
            for r in t["rows"]:
                by[r["status"] or "?"] = by.get(r["status"] or "?", 0) + (r["cu"] or 0)
            for lab, n in re.findall(r"\b(C|E|GSE|G)\s*=\s*(\d+)", t["counts"]):
                k = "G" if lab in ("G", "GSE") else lab
                if by.get(k, 0) != int(n):
                    tw.append(f"“{lab} = {n}” but the {k} courses add up to {by.get(k, 0)} CU")
        t["warn"] = tw
        for r in t["rows"]:
            if r["cu"] == 0:
                r["warn"].append("CU is 0")
            for p in re.findall(r"[A-Za-z]{2,4}\s*\d{3}", r["prereq"] or ""):
                pc = norm_code(p)
                if pc == r["code"]:
                    r["warn"].append(f"prerequisite {pc} is the course itself")
                elif pc not in file_codes and pc not in existing_codes:
                    r["warn"].append(f"prerequisite {pc} is not a course in the file or the app")
    return tables


def register(A):
    from flask import abort, flash, redirect, render_template, request, url_for

    app, db, now = A.app, A.db, A.now
    from allocation import EDITORS, class_key

    def need():
        u = A.current_user()
        if not u or u["role"] not in EDITORS:
            abort(403)

    def folder():
        d = os.path.join(str(A.DATA_DIR), "cur_import")
        os.makedirs(d, exist_ok=True)
        return d

    def class_name(level, fallback=""):
        """'ND 1' -> the class name the app already uses ('ND 1 Civil'), else 'ND 1 Civil'."""
        if not level:
            return fallback
        for r in db().execute("SELECT DISTINCT cls FROM curriculum WHERE service=0 OR service IS NULL"):
            if r["cls"] and norm_class(r["cls"]).startswith(level + " ") or norm_class(r["cls"] or "") == level:
                return r["cls"]
        return f"{level} Civil"

    def classes():
        got = {r["cls"] for r in db().execute("SELECT DISTINCT cls FROM curriculum WHERE COALESCE(service,0)=0")
               if r["cls"]}
        got |= {f"{lv} Civil" for lv in ("ND 1", "ND 2", "HND 1", "HND 2")
                if not any(norm_class(c).startswith(lv + " ") for c in got)}
        return sorted(got, key=class_key)

    # --------------------------------------------------------------- upload ---
    @app.route("/allocation/curriculum/import", methods=["POST"])
    @A.login_required
    def cur_import():
        need()
        files = [x for x in request.files.getlist("file") if x and x.filename]
        if not files:
            flash("Choose the curriculum file(s): Word (.docx), Excel (.xlsx) or PDF.", "error")
            return redirect(url_for("curriculum"))
        token = secrets.token_hex(8)
        job = {"files": [], "tables": [], "extras": [], "nbte": []}
        for x in files:
            data = x.read()
            try:
                got, nb = read_file(x.filename, data)
            except Exception as exc:                       # noqa: BLE001
                flash(f"Could not read {x.filename}: {exc}", "error")
                continue
            if not got["tables"]:
                flash(f"{x.filename}: no course table was found (a table needs Course Code and Course Title columns).",
                      "error")
                continue
            if nb is not None:                          # the NBTE PDF is kept: its specification pages are used
                p = os.path.join(folder(), f"{token}_{len(job['nbte'])}.pdf")
                with open(p, "wb") as fh:
                    fh.write(data)
                job["nbte"].append({"filename": x.filename, "path": p})
            for t in got["tables"]:
                t["file"] = x.filename
                t["cls"] = t.get("cls") or class_name(t["level"])
            job["files"].append(x.filename)
            job["tables"] += got["tables"]
            job["extras"] += [dict(e, file=x.filename) for e in got["extras"]]
        if not job["tables"]:
            return redirect(url_for("curriculum"))
        with open(os.path.join(folder(), token + ".json"), "w", encoding="utf-8") as fh:
            json.dump(job, fh)
        return redirect(url_for("cur_import_view", token=token))

    def load(token):
        if not re.fullmatch(r"[0-9a-f]{16}", token or ""):
            abort(404)
        p = os.path.join(folder(), token + ".json")
        if not os.path.isfile(p):
            flash("This upload is no longer waiting (it was applied or cancelled). Upload the file again.", "warn")
            return None
        with open(p, encoding="utf-8") as fh:
            return json.load(fh)

    def existing():
        rows = [dict(r) for r in db().execute("SELECT * FROM curriculum")]
        return rows

    def compare(job):
        cur = existing()
        by_key = {(norm_code(r["code"]), r["cls"], r["semester"]): r for r in cur}
        codes = {norm_code(r["code"]) for r in cur}
        for t in job["tables"]:
            t["label"] = f"{t['cls'] or '?'} {t['semester'] or '?'} Semester"
        check(job["tables"], codes)
        seen = set()
        for t in job["tables"]:
            for r in t["rows"]:
                old = by_key.get((norm_code(r["code"]), t["cls"], t["semester"]))
                r["old"] = old
                seen.add((norm_code(r["code"]), t["cls"], t["semester"]))
                if not old:
                    r["state"] = "new"
                    r["prac"] = 1 if (r["p"] or 0) > 0 else 0
                    continue
                diff = []
                for k, lab in (("title", "Title"), ("status", "Status"), ("l", "L"), ("t", "T"), ("p", "P"),
                               ("cu", "CU"), ("ch", "CH"), ("prereq", "Prerequisite")):
                    a, b = old.get(k), r.get(k)
                    if k == "status" and not b:
                        continue
                    if (str(a if a is not None else "").strip().lower()) != (str(b if b is not None else "").strip().lower()):
                        diff.append(f"{lab}: {a if a not in (None, '') else '·'} → {b if b not in (None, '') else '·'}")
                r["diff"] = diff
                r["state"] = "changed" if diff else "same"
                r["prac"] = old["prac_manual"] if old.get("prac_manual") is not None else (1 if (r["p"] or 0) > 0 else 0)
        pairs = {(t["cls"], t["semester"]) for t in job["tables"]}
        missing = []
        for r in cur:
            if (r["cls"], r["semester"]) in pairs and (norm_code(r["code"]), r["cls"], r["semester"]) not in seen:
                used = db().execute("SELECT (SELECT COUNT(*) FROM allocations WHERE REPLACE(code,' ','')=?)"
                                    " + (SELECT COUNT(*) FROM sheets WHERE REPLACE(course_code,' ','')=?)",
                                    (r["code"].replace(" ", ""), r["code"].replace(" ", ""))).fetchone()[0]
                missing.append(dict(r, used=used))
        return missing

    @app.route("/allocation/curriculum/import/<token>", methods=["GET", "POST"])
    @A.login_required
    def cur_import_view(token):
        need()
        job = load(token)
        if job is None:
            return redirect(url_for("curriculum"))
        if request.method == "POST":
            f = request.form
            if f.get("act") == "cancel":
                os.remove(os.path.join(folder(), token + ".json"))
                for nb in job["nbte"]:
                    try:
                        os.remove(nb["path"])
                    except OSError:
                        pass
                flash("Cancelled: the curriculum was not changed.", "ok")
                return redirect(url_for("curriculum"))
            return apply(token, job, f)
        missing = compare(job)
        n = {"new": 0, "changed": 0, "same": 0}
        for t in job["tables"]:
            for r in t["rows"]:
                n[r["state"]] += 1
        return render_template("cur_import.html", job=job, token=token, missing=missing, n=n, classes=classes(),
                               warn_n=sum(len(r["warn"]) for t in job["tables"] for r in t["rows"])
                               + sum(len(t.get("warn") or []) for t in job["tables"]))

    def apply(token, job, f):
        con = db()
        doc_ids = []
        if job["nbte"] and hasattr(A, "cur_save_doc"):
            for nb in job["nbte"]:
                try:
                    with open(nb["path"], "rb") as fh:
                        doc_ids.append(A.cur_save_doc(nb["filename"], fh.read()))
                except (OSError, ValueError):
                    pass
        did = doc_ids[-1] if doc_ids else None
        added = replaced = removed = 0
        changed_where = {}
        n = int(f.get("n") or 0)
        src = ", ".join(job["files"])[:120]
        for k in range(min(n, 2000)):
            if not f.get(f"do_{k}"):
                continue
            code = norm_code(f.get(f"code_{k}"))
            title = " ".join((f.get(f"title_{k}") or "").split())
            cls = " ".join((f.get(f"cls_{k}") or "").split())
            sem = f.get(f"sem_{k}") if f.get(f"sem_{k}") in ("First", "Second") else ""
            if not (code and title and cls and sem):
                continue
            vals = {"l": _num(f.get(f"l_{k}")), "t": _num(f.get(f"t_{k}")), "p": _num(f.get(f"p_{k}")),
                    "cu": _num(f.get(f"cu_{k}")), "ch": _num(f.get(f"ch_{k}")),
                    "prereq": " ".join((f.get(f"pre_{k}") or "").split()),
                    "status": f.get(f"st_{k}") if f.get(f"st_{k}") in ("C", "E", "G") else ""}
            prac = 1 if f.get(f"prac_{k}") else 0
            manual = prac if prac != (1 if (vals["p"] or 0) > 0 else 0) else None
            old = con.execute("SELECT * FROM curriculum WHERE REPLACE(code,' ','')=? AND cls=? AND semester=?",
                              (code.replace(" ", ""), cls, sem)).fetchone()
            if not old and f.get(f"oid_{k}"):                   # the code / class was corrected in the preview
                old = con.execute("SELECT * FROM curriculum WHERE id=?", (f.get(f"oid_{k}"),)).fetchone()
            if old:
                for w, c in propagate_course(con, dict(old), {"code": code, "title": title, "cls": cls, "semester": sem,
                                                              "cu": vals["cu"]}).items():
                    changed_where[w] = changed_where.get(w, 0) + c
                clash = con.execute("SELECT id FROM curriculum WHERE code=? AND cls=? AND semester=? AND id<>?",
                                    (code, cls, sem, old["id"])).fetchone()
                if clash:
                    con.execute("DELETE FROM curriculum WHERE id=?", (clash["id"],))
                con.execute("UPDATE curriculum SET code=?, title=?, cls=?, semester=?, l=?, t=?, p=?, cu=?, ch=?, prereq=?,"
                            " status=COALESCE(NULLIF(?, ''), status), practical=?, prac_manual=?, source=?,"
                            " doc_id=COALESCE(?, doc_id) WHERE id=?",
                            (code, title, cls, sem, vals["l"], vals["t"], vals["p"], vals["cu"], vals["ch"],
                             vals["prereq"], vals["status"], prac, manual, src, did, old["id"]))
                replaced += 1
            else:
                con.execute("INSERT INTO curriculum(code, title, cls, semester, l, t, p, cu, ch, prereq, status, practical,"
                            " prac_manual, source, orig_code, orig_title, spec_code, doc_id)"
                            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (code, title, cls, sem, vals["l"], vals["t"], vals["p"], vals["cu"], vals["ch"], vals["prereq"],
                             vals["status"], prac, manual, src, code, title, code, did))
                added += 1
        if did:                                          # the NBTE specification pages serve every course of the PDF
            nb_files = {nb["filename"] for nb in job["nbte"]}
            for t in job["tables"]:
                if t.get("file") in nb_files:
                    for r in t["rows"]:
                        con.execute("UPDATE curriculum SET doc_id=? WHERE REPLACE(code,' ','')=? AND cls=? AND semester=?"
                                    " AND doc_id IS NULL", (did, r["code"].replace(" ", ""), t["cls"], t["semester"]))
        for x in f.getlist("rm"):
            if str(x).isdigit():
                con.execute("DELETE FROM curriculum WHERE id=?", (int(x),))
                removed += 1
        # notes / summaries / graduation requirements: kept with the curriculum
        extras = []
        for k in range(int(f.get("nx") or 0)):
            t, x = (f.get(f"xt_{k}") or "").strip(), (f.get(f"xx_{k}") or "").strip()
            if (t or x) and f.get(f"xk_{k}"):
                extras.append({"title": t, "text": x})
        notes = {}
        for k in range(int(f.get("nt") or 0)):
            key, x = f.get(f"nk_{k}") or "", (f.get(f"nn_{k}") or "").strip()
            if key and x:
                notes[key] = x
        if extras or notes:
            old = json.loads(A.setting("cur_extras") or "{}")
            old_notes = old.get("notes") or {}
            old_notes.update(notes)
            keep = [e for e in (old.get("extras") or []) if e["title"] not in {x["title"] for x in extras}]
            con.execute("INSERT OR REPLACE INTO settings(key, value) VALUES('cur_extras', ?)",
                        (json.dumps({"extras": keep + extras, "notes": old_notes, "from": src, "at": now()}),))
            from flask import g
            g._settings = None
        A.log("curriculum upload (checked)", None,
              f"{src}: {added} added, {replaced} replaced, {removed} removed")
        con.commit()
        try:
            os.remove(os.path.join(folder(), token + ".json"))
        except OSError:
            pass
        flash(f"✔ Curriculum updated from {src}: {added} course(s) added, {replaced} replaced, {removed} removed."
              + (" Changes also applied to: " + ", ".join(f"{w} ({c})" for w, c in changed_where.items())
                 + " (approved results are locked and kept as they are)." if changed_where else ""), "ok")
        return redirect(url_for("curriculum"))

    def extras():
        try:
            return json.loads(A.setting("cur_extras") or "{}")
        except ValueError:
            return {}

    app.add_template_global(extras, "cur_extras")
