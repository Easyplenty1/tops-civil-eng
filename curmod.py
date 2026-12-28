"""CURRICULUM (v3.4): upload the NBTE curriculum, edit it, re-export it, and give every lecturer the
original Course Specification pages of their own courses (Practical-only lecturers: practical pages only).
"""
import difflib
import io
import json
import os
import re

import curcore
from allocation import EDITORS, class_key, norm_class, norm_code

EXTRA_COLS = [("l", "INTEGER"), ("t", "INTEGER"), ("p", "INTEGER"), ("prereq", "TEXT NOT NULL DEFAULT ''"),
              ("spec_code", "TEXT NOT NULL DEFAULT ''"), ("doc_id", "INTEGER"), ("practical", "INTEGER NOT NULL DEFAULT 0"),
              ("orig_code", "TEXT NOT NULL DEFAULT ''"), ("orig_title", "TEXT NOT NULL DEFAULT ''"),
              ("elective", "INTEGER NOT NULL DEFAULT 0"), ("prac_manual", "INTEGER"),   # v3.5: ticked by hand
              ("status", "TEXT NOT NULL DEFAULT ''"),           # v3.7: C core / E elective / G general studies
              ("service", "INTEGER NOT NULL DEFAULT 0"), ("dept", "TEXT NOT NULL DEFAULT ''")]   # v4.2 service courses
SCHEMA = """
CREATE TABLE IF NOT EXISTS cur_docs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    programme TEXT NOT NULL, filename TEXT NOT NULL, path TEXT NOT NULL, pages INTEGER,
    table_page INTEGER, specs TEXT NOT NULL DEFAULT '{}', uploaded_at TEXT NOT NULL
);
"""


def register(A):
    from flask import abort, flash, redirect, render_template, request, send_file, url_for

    app, db, now, log = A.app, A.db, A.now, A.log
    con = A.connect()
    con.executescript(SCHEMA)
    if "spec_titles" not in {r[1] for r in con.execute("PRAGMA table_info(cur_docs)")}:
        con.execute("ALTER TABLE cur_docs ADD COLUMN spec_titles TEXT NOT NULL DEFAULT ''")   # v3.6
    have = {r[1] for r in con.execute("PRAGMA table_info(curriculum)")}
    for name, decl in EXTRA_COLS:
        if name not in have:
            con.execute(f"ALTER TABLE curriculum ADD COLUMN {name} {decl}")
    con.commit()
    folder = A.DeptPath("curricula")
    os.makedirs(folder, exist_ok=True)

    def prune_docs(c):
        """v3.9.6: keep ONE upload of each programme (the newest ND and the newest HND); older uploads and
        their PDF files are removed and their courses point at the newest one."""
        keep, gone = {}, 0
        for did, prog, path in c.execute("SELECT id, programme, path FROM cur_docs ORDER BY id DESC").fetchall():
            if prog not in keep:
                keep[prog] = did
                continue
            c.execute("UPDATE curriculum SET doc_id=? WHERE doc_id=?", (keep[prog], did))
            c.execute("DELETE FROM cur_docs WHERE id=?", (did,))
            try:
                if path and os.path.abspath(path).startswith(os.path.abspath(folder)) and os.path.exists(path):
                    os.remove(path)
            except OSError:
                pass
            gone += 1
        c.commit()
        return gone

    prune_docs(con)
    con.close()

    def is_editor():
        u = A.current_user()
        return bool(u) and u["role"] in EDITORS

    def docs():
        """v3.9.4: read once per request (it was re-read for every course on the page)."""
        from flask import g
        if getattr(g, "_cur_docs", None) is None:
            g._cur_docs = {r["id"]: dict(r, spec_map=json.loads(r["specs"] or "{}"))
                           for r in db().execute("SELECT * FROM cur_docs ORDER BY id DESC")}
        return g._cur_docs

    def pages_of(row, part):
        """(theory pages, practical pages) of a curriculum row from its document."""
        d = docs().get(row["doc_id"]) if row["doc_id"] else None
        if not d:
            return [], []
        key = row["spec_code"] or row["orig_code"] or row["code"]
        sp = d["spec_map"].get(key, {})
        return sp.get("Theoretical", []), sp.get("Practical", [])

    def doc_for(row):
        """The document holding the row's specification: its own, else any document that has that code."""
        key = row["spec_code"] or row["orig_code"] or row["code"]
        ds = docs()
        own = ds.get(row["doc_id"]) if row["doc_id"] else None
        if own and key in own["spec_map"]:
            return own
        prog = "HND" if str(row["cls"]).startswith("HND") else "ND"
        hits = [d for d in ds.values() if key in d["spec_map"]]
        return next((d for d in hits if d["programme"] == prog), hits[0] if hits else own)

    def pages_any(row, part=""):
        d = doc_for(row)
        if not d:
            return [], []
        sp = d["spec_map"].get(row["spec_code"] or row["orig_code"] or row["code"], {})
        return sp.get("Theoretical", []), sp.get("Practical", [])

    def titles_from(texts, spec_map):
        out = {}
        for code, kinds in spec_map.items():
            pgs = [p for v in kinds.values() for p in v]
            pg = min(pgs) if pgs else 0
            out[code] = curcore.spec_title(texts[pg - 1]) if 0 < pg <= len(texts) else []
        return out

    def spec_titles(d):
        """{spec code: [title candidates]} of a document. v3.9.4: worked out once when the PDF is uploaded;
        an older upload is read once and kept — and a file that cannot be read is remembered as such,
        so the Curriculum page never reads a PDF again."""
        if d.get("spec_titles"):
            try:
                return json.loads(d["spec_titles"])
            except ValueError:
                pass
        try:
            with open(d["path"], "rb") as fh:
                out = titles_from(curcore.page_texts(fh.read()), d["spec_map"])
        except Exception:                                  # noqa: BLE001 - file missing / unreadable
            out = {}
        d["spec_titles"] = json.dumps(out)
        db().execute("UPDATE cur_docs SET spec_titles=? WHERE id=?", (d["spec_titles"], d["id"]))
        db().commit()
        return out

    def latest_docs():
        """The newest upload of each programme (ND, HND) — older uploads are kept only as files."""
        out = {}
        for d in docs().values():                        # newest first
            out.setdefault(d["programme"], d)
        return list(out.values())

    def prepare_old_uploads():
        """v3.9.4: titles of uploads made before this version are worked out in the background when the app
        starts, so the Curriculum page never waits for a PDF to be read."""
        import threading

        def work():
            try:
                c = A.connect()
                c.row_factory = __import__("sqlite3").Row
                seen = set()
                for d in c.execute("SELECT * FROM cur_docs ORDER BY id DESC").fetchall():
                    if d["programme"] in seen:
                        continue
                    seen.add(d["programme"])
                    if d["spec_titles"]:
                        continue
                    try:
                        with open(d["path"], "rb") as fh:
                            out = titles_from(curcore.page_texts(fh.read()), json.loads(d["specs"] or "{}"))
                    except Exception:                    # noqa: BLE001 - file missing / unreadable
                        out = {}
                    c.execute("UPDATE cur_docs SET spec_titles=? WHERE id=?", (json.dumps(out), d["id"]))
                    c.commit()
                c.close()
            except Exception:                            # noqa: BLE001 - never stop the app
                pass
        threading.Thread(target=work, daemon=True).start()

    def suggestions(rows):
        """v3.6: {curriculum id: (spec code, score, spec title)} for courses with no content pages —
        the specification whose printed title matches the course title (e.g. CEC 211 Civil Engineering
        Construction III -> pages printed under CEC 213). v3.9.4: only uploads whose titles are ready."""
        pool = []
        for d in latest_docs():
            if not d.get("spec_titles"):
                continue                                  # still being prepared in the background
            try:
                titles = json.loads(d["spec_titles"])
            except ValueError:
                continue
            for code, cands in titles.items():
                pool.append((d["programme"], code, cands))
        out = {}
        for r in rows:
            if (r["code"] or "").startswith("GNS"):
                continue
            th, pr = pages_any(r)
            if th or pr:
                continue
            prog = "HND" if str(r["cls"]).startswith("HND") else "ND"
            best = None
            for own in (True, False):                     # the course's own programme (ND / HND) first
                for pg, code, cands in pool:
                    if (pg == prog) != own:
                        continue
                    sc = max([curcore.title_score(r["title"], c) for c in cands] or [0])
                    if sc >= 0.62 and (not best or sc > best[1]):
                        best = (code, round(sc, 2), cands[-1] if cands else "")
                if best:
                    break
            if best:
                out[r["id"]] = best
        return out

    A.cur_suggestions = suggestions
    prepare_old_uploads()

    def match(code, cls="", title=""):
        """The curriculum row for an allocated course: same code (+class), else same title in the class."""
        code = norm_code(code)
        rows = db().execute("SELECT * FROM curriculum").fetchall()
        same = [r for r in rows if r["code"] == code]
        if same:
            return next((r for r in same if r["cls"] == norm_class(cls)), same[0])
        t = re.sub(r"[^a-z ]", " ", (title or "").lower())
        best, score = None, 0.0
        for r in rows:
            if cls and r["cls"] != norm_class(cls):
                continue
            s = difflib.SequenceMatcher(None, t, re.sub(r"[^a-z ]", " ", (r["title"] or "").lower())).ratio()
            if s > score:
                best, score = r, s
        return best if score >= 0.86 else None

    A.cur_match = match
    A.cur_pages = pages_any

    def import_pdf(filename, data):
        texts = curcore.page_texts(data)                   # v3.9.4: the PDF is read once, not three times
        info = curcore.parse(data, texts)
        path = os.path.join(folder, f"{info['programme']}_{now().replace(':', '').replace(' ', '_')}.pdf")
        with open(path, "wb") as f:
            f.write(data)
        allspecs = curcore.find_specs(texts, info["table_end"])
        did = db().execute("INSERT INTO cur_docs(programme, filename, path, pages, table_page, specs, uploaded_at,"
                           " spec_titles) VALUES(?,?,?,?,?,?,?,?)",
                           (info["programme"], filename, path, info["pages"], info["table_page"], json.dumps(allspecs),
                            now(), json.dumps(titles_from(texts, allspecs)))).lastrowid
        from flask import g
        prune_docs(db())
        g._cur_docs = None
        n_new = n_upd = 0
        for c in info["courses"]:
            title = re.sub(r"\s*\bELECTIVES?\b\s*$", "", c["title"], flags=re.I).strip()
            vals = (c["l"], c["t"], c["p"], c["ch"], c["cu"], c["prereq"], did, c["practical"])
            r = db().execute("SELECT id FROM curriculum WHERE orig_code=? AND cls=? AND semester=?",
                             (c["code"], c["cls"], c["semester"])).fetchone()
            if r:          # uploaded before: keep the department's own code and title, refresh the NBTE figures
                db().execute("UPDATE curriculum SET l=?, t=?, p=?, ch=?, cu=?, prereq=?, doc_id=?, practical=COALESCE(prac_manual, ?),"
                             " orig_title=? WHERE id=?", (*vals, title, r["id"]))
                n_upd += 1
                continue
            r = db().execute("SELECT id FROM curriculum WHERE code=? AND cls=? AND semester=?",
                             (c["code"], c["cls"], c["semester"])).fetchone()
            if r:
                db().execute("UPDATE curriculum SET title=?, l=?, t=?, p=?, ch=?, cu=?, prereq=?, doc_id=?, practical=COALESCE(prac_manual, ?),"
                             " orig_code=?, orig_title=?, spec_code=CASE WHEN spec_code='' THEN ? ELSE spec_code END,"
                             " source=? WHERE id=?", (title, *vals, c["code"], title, c["code"], filename, r["id"]))
                n_upd += 1
            else:
                db().execute("INSERT INTO curriculum(code, title, cls, semester, l, t, p, ch, cu, prereq, doc_id, practical,"
                             " orig_code, orig_title, spec_code, source) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                             (c["code"], title, c["cls"], c["semester"], *vals, c["code"], title, c["code"], filename))
                n_new += 1
        log("curriculum upload", detail=f"{filename}: table page {info['table_page']}, {len(info['courses'])} courses")
        db().commit()
        no_spec = [c["code"] for c in info["courses"] if not (c["theory_pages"] or c["practical_pages"])
                   and not c["code"].startswith("GNS")]
        return info, n_new, n_upd, no_spec

    A.cur_import_pdf = import_pdf

    def save_doc(filename, data):
        """3.0 Nov: keep an NBTE curriculum PDF (its course specification pages) without touching the courses:
        the courses are saved by the checked upload (currimport). -> cur_docs id"""
        texts = curcore.page_texts(data)
        info = curcore.parse(data, texts)
        path = os.path.join(folder, f"{info['programme']}_{now().replace(':', '').replace(' ', '_')}.pdf")
        with open(path, "wb") as fh:
            fh.write(data)
        allspecs = curcore.find_specs(texts, info["table_end"])
        did = db().execute("INSERT INTO cur_docs(programme, filename, path, pages, table_page, specs, uploaded_at,"
                           " spec_titles) VALUES(?,?,?,?,?,?,?,?)",
                           (info["programme"], filename, path, info["pages"], info["table_page"], json.dumps(allspecs),
                            now(), json.dumps(titles_from(texts, allspecs)))).lastrowid
        from flask import g
        prune_docs(db())
        g._cur_docs = None
        return did

    A.cur_save_doc = save_doc

    def spec_choices():
        out = {}
        for d in latest_docs():
            for code, kinds in d["spec_map"].items():
                out.setdefault(code, sum(len(v) for v in kinds.values()))
        return dict(sorted(out.items()))

    A.cur_spec_choices = spec_choices
    A.cur_docs = docs

    # ------------------------------------------------------- downloads -------
    def cover_pdf(row, lecturer, practical_only, th, pr, docname):
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.units import cm
        from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
        G, GOLD = colors.HexColor("#1B6B3A"), colors.HexColor("#C8971A")
        esc = lambda s: str(s or "").replace("&", "&amp;").replace("<", "&lt;")
        st = lambda n, **k: ParagraphStyle(n, fontName=k.pop("f", "Times-Roman"), fontSize=k.pop("s", 11),
                                           leading=k.pop("l", 14), **k)
        buf = io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=1.6 * cm)
        W = A4[0] - 4 * cm
        lg = ""
        try:
            lg = Image(A.logo_file(), width=2.4 * cm, height=2.4 * cm, kind="proportional")
        except Exception:                                  # noqa: BLE001
            pass
        head = Table([[lg, [Paragraph(esc(A.setting("institution").upper()), st("t", f="Times-Bold", s=16, l=19)),
                            Paragraph("SCHOOL OF ENGINEERING", st("h", f="Times-Bold", s=12)),
                            Paragraph(esc(A.setting("department").upper()), st("h2", f="Times-Bold", s=12))]]],
                     colWidths=[3 * cm, W - 3 * cm])
        band = Table([[Paragraph("<font color='white'><b>COURSE CONTENT — NBTE COURSE SPECIFICATION</b></font>",
                                 st("w", f="Times-Bold", s=13, alignment=1))]], colWidths=[W])
        band.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), G), ("LINEBELOW", (0, 0), (-1, -1), 2.5, GOLD),
                                  ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
        prac = (row["p"] or 0) > 0 or bool(pr)
        badge = ("PRACTICAL ASPECT ONLY — this file has the Practical Content" if practical_only else
                 (f"PRACTICAL: YES — {row['p'] or '…'} hour(s) a week" if prac else "THEORY ONLY — no practical"))
        rows = [["Course code", row["code"] + (f"   (NBTE: {row['orig_code']})" if row["orig_code"] and row["orig_code"] != row["code"] else "")],
                ["Course title", row["title"]], ["Class / semester", f"{row['cls']} · {row['semester']} Semester"],
                ["L – T – P", f"{row['l'] if row['l'] is not None else '—'} – {row['t'] if row['t'] is not None else '—'} – {row['p'] if row['p'] is not None else '—'}"],
                ["Credit units / contact hours", f"{row['cu'] if row['cu'] is not None else '—'} CU · {row['ch'] if row['ch'] is not None else '—'} CH"],
                ["Pre-requisite", row["prereq"] or "—"], ["Lecturer", lecturer or "—"],
                ["Pages in this file", (f"Theory: {len(th)}  " if th else "") + (f"Practical: {len(pr)}" if pr else "")],
                ["Source", docname]]
        t = Table([[Paragraph(f"<b>{esc(a)}</b>", st("a", s=10.5)), Paragraph(esc(b), st("b", s=11))] for a, b in rows],
                  colWidths=[5.2 * cm, W - 5.2 * cm])
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), .5, colors.HexColor("#B9C7BF")),
                               ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#E8F3EC")),
                               ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
        bcol = "#B45309" if (prac or practical_only) else "#1D5FA8"
        bd = Table([[Paragraph(f"<font color='white'><b>{badge}</b></font>", st("bd", f="Times-Bold", s=13, alignment=1))]],
                   colWidths=[W])
        bd.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(bcol)), ("TOPPADDING", (0, 0), (-1, -1), 8),
                                ("BOTTOMPADDING", (0, 0), (-1, -1), 9)]))
        doc.build([head, Spacer(1, 6), band, Spacer(1, 18), Paragraph(f"<b>{esc(row['code'])} — {esc(row['title'])}</b>",
                                                                       st("ct", f="Times-Bold", s=17, l=21, alignment=1)),
                   Spacer(1, 14), bd, Spacer(1, 16), t, Spacer(1, 16),
                   Paragraph("The pages that follow are the original NBTE Course Specification pages for this course.",
                             st("n", s=10, textColor=colors.HexColor("#555555")))])
        return buf.getvalue()

    def allowed(u, row):
        """Editors: any course. Lecturers: their own allocated courses -> (ok, practical_only)."""
        if is_editor():
            return True, False
        mine = db().execute("SELECT a.code, a.cls, a.title, a.practical FROM allocations a JOIN staff s ON s.id=a.staff_id"
                            " WHERE s.user_id=?", (u["id"],)).fetchall()
        hits = [a for a in mine if (m := match(a["code"], a["cls"], a["title"])) and m["id"] == row["id"]]
        if not hits:
            return False, False
        return True, all(a["practical"] for a in hits)

    @app.route("/curriculum/content/<int:cid>.pdf")
    @A.login_required
    def course_content(cid):
        u = A.current_user()
        row = db().execute("SELECT * FROM curriculum WHERE id=?", (cid,)).fetchone()
        if not row:
            abort(404)
        if row["code"].startswith("GNS"):
            flash("GNS course content comes from the General Studies Department.", "warn")
            return redirect(request.referrer or url_for("allocation"))
        ok, prac_only = allowed(u, row)
        if not ok:
            abort(403)
        if is_editor() and request.args.get("part") == "practical":
            prac_only = True
        th, pr = pages_any(row)
        d = doc_for(row)
        if not d or not (th or pr):
            flash(f"No course specification pages were found for {row['code']} — the HOD can link it on the "
                  "Curriculum page.", "warn")
            return redirect(request.referrer or url_for("allocation", view="mine"))
        pages = pr if prac_only and pr else th + [p for p in pr if p not in th]
        if prac_only and not pr:
            flash(f"{row['code']} has no separate Practical Content in the curriculum — the whole specification is given.",
                  "warn")
        with open(d["path"], "rb") as f:
            data = f.read()
        staff = db().execute("SELECT name FROM staff WHERE user_id=?", (u["id"],)).fetchone()
        cover = cover_pdf(row, staff["name"] if staff else u["full_name"], prac_only and bool(pr),
                          [] if prac_only and pr else th, pr, d["filename"])
        buf = curcore.extract_pages(data, pages, cover)
        log("course content", detail=f"{row['code']} ({'practical' if prac_only else 'all'})")
        db().commit()
        return send_file(buf, as_attachment=True, mimetype="application/pdf",
                         download_name=f"{row['code'].replace(' ', '')}_Course_Content"
                                       f"{'_PRACTICAL' if prac_only and pr else ''}.pdf")

    @app.route("/curriculum/doc/<int:did>.pdf")
    @A.login_required
    def curriculum_doc(did):
        if not is_editor():
            abort(403)
        d = docs().get(did)
        if not d:
            abort(404)
        return send_file(d["path"], as_attachment=True, download_name=d["filename"], mimetype="application/pdf")

    @app.route("/curriculum/export.<fmt>")
    @A.login_required
    def curriculum_export(fmt):
        prog = request.args.get("prog", "")
        rows = [dict(r) for r in db().execute("SELECT * FROM curriculum")]
        if prog in ("ND", "HND"):
            rows = [r for r in rows if r["cls"].startswith(prog + " ")]
        rows.sort(key=lambda r: (class_key(r["cls"]), r["semester"] != "First", r["code"]))
        groups = {}
        for r in rows:
            groups.setdefault((r["cls"], r["semester"] or "—"), []).append(r)
        sections = []
        for (cl, sm), rs in groups.items():
            tot = [sum((r[k] or 0) for r in rs) for k in ("l", "t", "p", "cu", "ch")]
            sections.append({"pre": [f"{cl.upper()} — {sm.upper()} SEMESTER"],
                             "headers": ["S/N", "Course Code", "Course Title", "L", "T", "P", "CU", "CH", "Pre-requisite"],
                             "rows": [[i, r["code"], r["title"] + (" (P)" if r["practical"] else ""), r["l"] if r["l"] is not None else "",
                                       r["t"] if r["t"] is not None else "", r["p"] if r["p"] is not None else "",
                                       r["cu"] if r["cu"] is not None else "", r["ch"] if r["ch"] is not None else "",
                                       r["prereq"] or ""] for i, r in enumerate(rs, 1)] +
                                     [["", "", "TOTAL", *tot, ""]],
                             "widths": [0.9, 2.0, 6.6, 0.8, 0.8, 0.8, 0.9, 0.9, 3.5], "left": {2, 8}})
        if not sections:
            flash("The curriculum is empty — upload it first.", "warn")
            return redirect(url_for("curriculum"))
        X = A.X
        buf = X.report(fmt, A.setting("institution"), [X.dept_line(A.setting("department")),
                                                       f"{'NATIONAL DIPLOMA' if prog == 'ND' else 'HIGHER NATIONAL DIPLOMA' if prog == 'HND' else 'ND & HND'}"
                                                       " — CURRICULUM TABLE  ((P) = has practical)"],
                       sections, A.logo_file())
        return send_file(buf, as_attachment=True, mimetype=A.MIME[fmt],
                         download_name=f"Curriculum_{prog or 'ND_HND'}.{fmt}")

    # ================================================= v3.6.2: keep everything matching the curriculum ===
    from allocation import class_to_level

    def nk(code):
        return norm_code(code or "").replace(" ", "")

    def cur_rows():
        return [dict(r) for r in db().execute("SELECT * FROM curriculum")]

    def lookup(rows, code, semester, cls=None, level=None):
        """(exact row or None, suggestion or None) for a course used somewhere."""
        pool = [r for r in rows if r["semester"] in (semester, "") and
                ((cls and r["cls"] == cls) or (level and class_to_level(r["cls"]) == level))]
        if level:                                       # result sheets: the department's own class first
            pool.sort(key=lambda r: 0 if "Civil" in r["cls"] else 1)
        exact = next((r for r in pool if nk(r["code"]) == nk(code)), None)
        return exact, pool

    def suggest_for(pool, code, title):
        """The curriculum course most likely meant: same / similar title, helped by a near code (CEC 315 ~ CEC 317)."""
        def num(c):
            d = re.sub(r"\D", "", nk(c))
            return int(d) if d else -99
        best, sc = None, 0.0
        for r in pool:
            s_ = curcore.title_score(title, r["title"]) if title else 0.0
            if nk(r["code"])[:3] == nk(code)[:3] and abs(num(r["code"]) - num(code)) <= 2 and (s_ >= 0.3 or not title):
                s_ += 0.3
            if s_ > sc:
                best, sc = r, s_
        return best if sc >= 0.62 else None

    def same_title(a, b):
        return " ".join((a or "").lower().split()) == " ".join((b or "").lower().split())

    def sheet_check(s):
        """For a result sheet: None if it matches the curriculum, else {msg, row (suggestion)}."""
        rows = cur_rows()
        if not rows:
            return None
        exact, pool = lookup(rows, s["course_code"], s["semester"], level=s["level"])
        if not pool:
            return None                                  # no curriculum for this level / semester yet
        if exact:
            if s["course_title"] and not same_title(exact["title"], s["course_title"]):
                return {"kind": "title", "row": exact,
                        "msg": f"The curriculum calls {exact['code']} “{exact['title']}”, this sheet says “{s['course_title']}”."}
            return None
        sug = suggest_for(pool, s["course_code"], s["course_title"])
        return {"kind": "code", "row": sug,
                "msg": f"{s['course_code']} is not in the curriculum for {s['level']} {s['semester']} Semester."
                       + (f" Did you mean {sug['code']} — {sug['title']}?" if sug else "")}

    A.cur_sheet_check = sheet_check

    def issues():
        rows = cur_rows()
        if not rows:
            return []
        out = []
        seen = set()
        for a in db().execute("SELECT a.*, s.name AS staff_name FROM allocations a JOIN staff s ON s.id=a.staff_id"
                              " ORDER BY a.session DESC, a.semester, a.cls, a.code"):
            if "&" in a["code"] or (a["session"], a["semester"], a["cls"], nk(a["code"])) in seen:
                continue
            seen.add((a["session"], a["semester"], a["cls"], nk(a["code"])))
            exact, pool = lookup(rows, a["code"], a["semester"], cls=a["cls"])
            if not pool:
                continue
            if exact and same_title(exact["title"], a["title"]):
                continue
            sug = exact or suggest_for(pool, a["code"], a["title"])
            out.append({"kind": "allocation", "id": a["id"], "where": f"Course Allocation {a['semester']} {a['session']}",
                        "cls": a["cls"], "code": a["code"], "title": a["title"], "who": a["staff_name"],
                        "problem": "title differs" if exact else "code not in curriculum", "fix": sug})
        try:
            tt = db().execute("SELECT * FROM tt_slots WHERE kind='dept' ORDER BY session DESC, semester, cls, code").fetchall()
        except Exception:                                # noqa: BLE001
            tt = []
        seen = set()
        for t in tt:
            key = (t["session"], t["semester"], t["cls"], nk(t["code"]))
            if key in seen:
                continue
            seen.add(key)
            exact, pool = lookup(rows, t["code"], t["semester"], cls=t["cls"])
            if not pool or (exact and (not t["title"] or same_title(exact["title"], t["title"]))):
                continue
            sug = exact or suggest_for(pool, t["code"], t["title"])
            out.append({"kind": "timetable", "id": t["id"], "where": f"Time Table {t['semester']} {t['session']}",
                        "cls": t["cls"], "code": t["code"], "title": t["title"], "who": "",
                        "problem": "title differs" if exact else "code not in curriculum", "fix": sug})
        for s in db().execute("SELECT s.*, u.full_name FROM sheets s JOIN users u ON u.id=s.owner_id"
                              " WHERE s.status<>'APPROVED'" + A.sheet_scope() + " ORDER BY s.session DESC, s.level, s.course_code"):
            c = sheet_check(s)
            if c:
                out.append({"kind": "sheet", "id": s["id"], "where": f"Result {s['status'].title()} {s['semester']} {s['session']}",
                            "cls": s["level"], "code": s["course_code"], "title": s["course_title"], "who": s["full_name"],
                            "problem": "title differs" if c["kind"] == "title" else "code not in curriculum", "fix": c["row"]})
        return out

    def apply_fix(kind, oid, cid):
        r = db().execute("SELECT * FROM curriculum WHERE id=?", (cid,)).fetchone()
        if not r:
            return False
        if kind == "allocation":
            a = db().execute("SELECT * FROM allocations WHERE id=?", (oid,)).fetchone()
            if not a:
                return False
            db().execute("UPDATE allocations SET code=?, title=? WHERE session=? AND semester=? AND cls=?"
                         " AND REPLACE(code,' ','')=?", (r["code"], r["title"], a["session"], a["semester"], a["cls"], nk(a["code"])))
        elif kind == "timetable":
            t = db().execute("SELECT * FROM tt_slots WHERE id=?", (oid,)).fetchone()
            if not t:
                return False
            db().execute("UPDATE OR IGNORE tt_slots SET code=?, title=? WHERE session=? AND semester=? AND cls=?"
                         " AND REPLACE(code,' ','')=?", (r["code"], r["title"], t["session"], t["semester"], t["cls"], nk(t["code"])))
        elif kind == "sheet":
            db().execute("UPDATE sheets SET course_code=?, course_title=?, units=COALESCE(?, units) WHERE id=?"
                         " AND status<>'APPROVED'", (r["code"], r["title"], r["cu"], oid))
        else:
            return False
        return True

    @app.route("/curriculum/check", methods=["GET", "POST"])
    @A.login_required
    def curriculum_check():
        if not is_editor():
            abort(403)
        if request.method == "POST":
            picks = request.form.getlist("fix")
            n = 0
            for p in picks:
                kind, oid, cid = (p.split(":") + ["", "", ""])[:3]
                if oid.isdigit() and cid.isdigit() and apply_fix(kind, int(oid), int(cid)):
                    n += 1
            log("curriculum check fix", detail=f"{n} fixed")
            db().commit()
            flash(f"✅ {n} item(s) now match the curriculum." if n else "Tick what to fix first.", "ok" if n else "warn")
            return redirect(url_for("curriculum_check"))
        return render_template("cur_check.html", items=issues())

    @app.route("/sheet/<int:sheet_id>/fixcourse", methods=["POST"])
    @A.login_required
    def sheet_fixcourse(sheet_id):
        s = A.get_sheet(sheet_id)
        u = A.current_user()
        if s["owner_id"] != u["id"] or s["status"] not in ("DRAFT", "RETURNED"):
            abort(403)
        cid = request.form.get("cid", type=int)
        if cid and apply_fix("sheet", sheet_id, cid):
            r = db().execute("SELECT code, title FROM curriculum WHERE id=?", (cid,)).fetchone()
            log("course corrected from curriculum", sheet_id, f"{s['course_code']} -> {r['code']}")
            db().commit()
            flash(f"Course set to {r['code']} — {r['title']} (from the curriculum).", "ok")
        return redirect(url_for("sheet_view", sheet_id=sheet_id))
