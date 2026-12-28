"""3.0 Nov: 📋 the curriculum (week-by-week plan) of a course that is not in our uploaded NBTE curriculum, mostly the
SERVICE courses our lecturers teach to other departments. Three ways, best first:
  A. 📎 upload it: the other department's whole curriculum PDF (the course is found by its code), just its pages
     (PDF / Word), or photos / a scan of the pages (the AI reads them);
  C. 🔎 find it online with the AI (Gemini searches the internet, opens the official document and copies it; the
     app downloads the PDF itself when it can, so the copy is exact);
  B. ✍ an AI draft outline, last resort, marked "AI draft, not the official curriculum".
Whatever comes back is shown to be checked and edited; once saved it is used everywhere the curriculum is used
(✨ Questions with AI, 📘 Lecture notes, course objectives).
"""
import io
import json
import os
import re
import urllib.request

import aiq
import curcore
import qgen
import weektable as W

SCHEMA = """
CREATE TABLE IF NOT EXISTS cur_plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL, title TEXT NOT NULL DEFAULT '', dept TEXT NOT NULL DEFAULT '', cls TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
    rows TEXT NOT NULL DEFAULT '[]', status TEXT NOT NULL DEFAULT 'draft', file TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT '', created_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS cur_links (
    code TEXT PRIMARY KEY,                 -- course code without spaces, upper case
    spec TEXT NOT NULL DEFAULT '',         -- 3.0 Nov: the same course in the NBTE curriculum under this code
    details TEXT NOT NULL DEFAULT '{}',    -- 3.0 Nov: title, units, L T P, prerequisite from a course structure file
    by_user TEXT NOT NULL DEFAULT '', updated_at TEXT
);
"""
SOURCES = {"pdf": "📎 from the curriculum PDF you uploaded", "pages": "📎 from the pages you uploaded",
           "photos": "📷 read by the AI from your photos / scan", "web": "🔎 found online by the AI",
           "draft": "✍ AI draft, not the official curriculum", "typed": "✏ typed in the app"}
PICS = (".jpg", ".jpeg", ".png", ".webp")


def nk(code):
    return re.sub(r"\s+", "", (code or "").upper())


def rows_from_pdf(path, code, data=None):
    """A PDF with text -> (rows, scanned). The course is found by its 'Course Code:' heading; a PDF of only its pages
    is read whole."""
    data = data if data is not None else open(path, "rb").read()
    texts = curcore.page_texts(data)
    words = sum(len((t or "").split()) for t in texts)
    if words < 30 * max(1, len(texts) // 2):
        return [], True
    specs = curcore.find_specs(texts)
    key = next((k for k in specs if nk(k) == nk(code)), None)
    if key:
        th = [p - 1 for p in specs[key].get("Theoretical") or []]
        pr = [p - 1 for p in specs[key].get("Practical") or []]
        return qgen.course_plan(path, th, pr), False
    if len(specs) > 1:                                    # a whole curriculum, but not this course
        return [], False
    return qgen.course_plan(path, list(range(len(texts)))), False


def pdf_images(path, limit=12):
    import pypdfium2 as pdfium
    from PIL import Image
    out = []
    doc = pdfium.PdfDocument(path)
    for i in range(min(len(doc), limit)):
        pg = doc[i]
        im = pg.render(scale=min(2.2, 1400 / (pg.get_width() or 595))).to_pil().convert("RGB")
        im.thumbnail((1600, 1600))
        b = io.BytesIO()
        im.save(b, "JPEG", quality=75)
        out.append(("image/jpeg", b.getvalue()))
    return out


def pic(data):
    from PIL import Image, ImageOps
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    im.thumbnail((1600, 1600))
    b = io.BytesIO()
    im.save(b, "JPEG", quality=75)
    return "image/jpeg", b.getvalue()


def download(url, timeout=60):
    """The app fetches the document itself (exact copy) -> bytes of a PDF, or None."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (TOPS Result Web)"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read(60 * 1024 * 1024)
        return data if data[:5] == b"%PDF-" else None
    except Exception:                                      # noqa: BLE001
        return None


def register(A):
    from flask import abort, flash, redirect, render_template, request, url_for

    app, db, now = A.app, A.db, A.now
    con = A.connect()
    con.executescript(SCHEMA)
    con.commit()
    con.close()

    def folder(code):
        d = os.path.join(str(A.DATA_DIR), "cur_plans", nk(code) or "x")
        os.makedirs(d, exist_ok=True)
        return d

    def saved(code, ok_only=True):
        r = db().execute("SELECT * FROM cur_plans WHERE REPLACE(UPPER(code), ' ', '')=?" +
                         (" AND status='ok'" if ok_only else "") + " ORDER BY id DESC", (nk(code),)).fetchone()
        return dict(r) if r else None

    # ---- the saved plan is used wherever the curriculum is used ----
    orig_plan, orig_obj = A.course_plan, A.course_objectives

    def link_of(code):
        """3.0 Nov: the NBTE code of the same course when it is taught under another code (saved link, or the
        curriculum's own NBTE code)."""
        try:
            r = db().execute("SELECT spec FROM cur_links WHERE code=?", (nk(code),)).fetchone()
            if r and r["spec"]:
                return r["spec"]
            r = db().execute("SELECT spec_code, orig_code FROM curriculum WHERE REPLACE(UPPER(code), ' ', '')=?"
                             " ORDER BY service", (nk(code),)).fetchone()
        except Exception:                                  # noqa: BLE001
            return ""
        if r:
            for k in (r["spec_code"], r["orig_code"]):
                if k and nk(k) != nk(code):
                    return k
        return ""

    def details_of(code):
        try:
            r = db().execute("SELECT details FROM cur_links WHERE code=?", (nk(code),)).fetchone()
            return json.loads(r["details"] or "{}") if r else {}
        except (Exception, ValueError):                    # noqa: BLE001
            return {}

    def put_link(code, spec=None, details=None):
        u = A.current_user()
        r = db().execute("SELECT * FROM cur_links WHERE code=?", (nk(code),)).fetchone()
        if r:
            db().execute("UPDATE cur_links SET spec=?, details=?, by_user=?, updated_at=? WHERE code=?",
                         (r["spec"] if spec is None else spec, r["details"] if details is None else json.dumps(details),
                          u["username"], now(), nk(code)))
        else:
            db().execute("INSERT INTO cur_links(code, spec, details, by_user, updated_at) VALUES(?,?,?,?,?)",
                         (nk(code), spec or "", json.dumps(details or {}), u["username"], now()))

    def course_plan(code):
        r = saved(code)
        if r:
            try:
                return json.loads(r["rows"] or "[]")
            except ValueError:
                pass
        got = orig_plan(code)
        if got:
            return got
        sp = link_of(code)
        return orig_plan(sp) if sp else []

    def course_objectives(code):
        got = orig_obj(code)
        if got:
            return got
        seen, out = set(), []
        for t in course_plan(code):
            if t.get("go") and t["go"] not in seen and t.get("kind") != "Practical":
                seen.add(t["go"])
                n = t["go"].split(".")[0]
                out.append((n, t.get("go_title") or ""))
        return out

    A.course_plan, A.course_objectives = course_plan, course_objectives

    def status(code):
        """'ok' saved · 'draft' to check · 'pdf' in the uploaded curriculum (also under its NBTE code) · '' nothing."""
        r = saved(code, ok_only=False)
        if r:
            return r["status"]
        if orig_plan(code):
            return "pdf"
        sp = link_of(code)
        return "pdf" if sp and orig_plan(sp) else ""

    def nbte_courses():
        """Every course of the uploaded NBTE curriculum: [{'code', 'title', 'cls'}] (cached for the request)."""
        from flask import g
        if getattr(g, "_nbte_list", None) is not None:
            return g._nbte_list
        out, seen = [], set()
        try:
            cur = {}
            for r in db().execute("SELECT code, title, cls, orig_code, orig_title, spec_code FROM curriculum"):
                for k in (r["spec_code"], r["orig_code"], r["code"]):
                    if k:
                        cur.setdefault(nk(k), (r["orig_title"] or r["title"] or "", r["cls"] or ""))
            for d in db().execute("SELECT * FROM cur_docs ORDER BY id DESC"):
                try:
                    sp = json.loads(d["specs"] or "{}")
                    st = json.loads(d["spec_titles"] or "{}") if "spec_titles" in d.keys() and d["spec_titles"] else {}
                except ValueError:
                    continue
                for k in sp:
                    if nk(k) in seen:
                        continue
                    seen.add(nk(k))
                    t, cls = cur.get(nk(k), ("", ""))
                    if not t and st.get(k):
                        t = st[k][0] if isinstance(st[k], list) else str(st[k])
                    out.append({"code": k, "title": t, "cls": cls or d["programme"]})
        except Exception:                                  # noqa: BLE001
            pass
        out.sort(key=lambda c: c["code"])
        g._nbte_list = out
        return out

    def suggestions(code, title):
        return W.suggest(code, title, nbte_courses())

    def my_plans():
        """3.0 Nov: the lecturer's own courses with the status of their week-by-week plan (Dashboard)."""
        out, seen = [], set()
        try:
            mine = A.live_my_courses()
        except Exception:                                  # noqa: BLE001
            return []
        for c in mine:
            if nk(c["code"]) in seen:
                continue
            seen.add(nk(c["code"]))
            st = status(c["code"])
            out.append({"code": c["code"], "title": c.get("title") or "", "status": st,
                        "as": link_of(c["code"]) if st == "pdf" and not orig_plan(c["code"]) else ""})
        return out

    app.add_template_global(my_plans, "my_course_plans")

    app.add_template_global(status, "cur_plan_status")
    app.add_template_global(lambda code: link_of(code) if status(code) == "pdf" and not orig_plan(code) else "",
                            "cur_plan_as")

    def course_info(code):
        r = db().execute("SELECT * FROM curriculum WHERE REPLACE(UPPER(code), ' ', '')=? ORDER BY service DESC",
                         (nk(code),)).fetchone()
        u = A.current_user()
        mine = [c for c in A.live_my_courses() if nk(c["code"]) == nk(code)]
        if not mine and u["role"] not in ("admin", "hod"):          # a lecturer: his own courses only
            abort(403)
        r = dict(r) if r else {}
        c = mine[0] if mine else {}
        info = {"code": r.get("code") or c.get("code") or code, "title": r.get("title") or c.get("title") or "",
                "dept": r.get("dept") or "", "cls": r.get("cls") or c.get("cls") or c.get("level") or "",
                "units": r.get("cu") or "", "service": bool(r.get("service"))}
        det = details_of(code)
        if det:
            info["title"] = info["title"] or det.get("title") or ""
            info["units"] = info["units"] or det.get("cu") or ""
            info["extra"] = (f"Hours per week: lecture {det.get('l') or 0}, tutorial {det.get('t') or 0},"
                             f" practical {det.get('p') or 0}; credit units {det.get('cu') or ''}"
                             + (f"; prerequisite {det['prereq']}" if det.get("prereq") else "") + ".")
        return info

    def store(info, rows, source, url="", note="", status_="draft", file=""):
        u = A.current_user()
        old = saved(info["code"], ok_only=False)
        if old:
            db().execute("UPDATE cur_plans SET title=?, dept=?, cls=?, source=?, url=?, note=?, rows=?, status=?, file=?,"
                         " created_by=?, updated_at=? WHERE id=?",
                         (info["title"], info["dept"], info["cls"], source, url, note, json.dumps(rows), status_,
                          file or old["file"], u["username"], now(), old["id"]))
            pid = old["id"]
        else:
            pid = db().execute("INSERT INTO cur_plans(code, title, dept, cls, source, url, note, rows, status, file,"
                               " created_by, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                               (info["code"], info["title"], info["dept"], info["cls"], source, url, note,
                                json.dumps(rows), status_, file, u["username"], now(), now())).lastrowid
        A.log("course plan " + source, None, f"{info['code']}: {len(rows)} row(s)")
        db().commit()
        return pid

    @app.route("/curriculum/plan/file")
    @A.login_required
    def cur_plan_file():
        from flask import send_file
        code = " ".join((request.values.get("code") or "").upper().split())
        course_info(code)
        name = os.path.basename(request.values.get("name") or "")
        p = os.path.join(folder(code), name)
        if not name or not os.path.isfile(p):
            abort(404)
        return send_file(p, as_attachment=False, download_name=name)

    # ------------------------------------------------------------- list ---
    @app.route("/curriculum/plans")
    @A.login_required
    def cur_plans():
        u = A.current_user()
        rows, seen = [], set()
        try:
            svc = db().execute("SELECT * FROM curriculum WHERE service=1 ORDER BY semester, cls, code").fetchall()
        except Exception:                                  # noqa: BLE001
            svc = []
        if u["role"] in ("admin", "hod"):
            for r in svc:
                if nk(r["code"]) in seen:
                    continue
                seen.add(nk(r["code"]))
                rows.append({"code": r["code"], "title": r["title"], "for": r["dept"] or r["cls"], "service": True})
        for c in A.live_my_courses():
            if nk(c["code"]) in seen:
                continue
            seen.add(nk(c["code"]))
            rows.append({"code": c["code"], "title": c.get("title") or "", "for": c.get("cls") or c.get("level") or "",
                         "service": False})
        for r in rows:
            r["status"] = status(r["code"])
            s = saved(r["code"], ok_only=False)
            r["source"] = SOURCES.get(s["source"], "") if s else ""
            r["as"] = link_of(r["code"]) if r["status"] == "pdf" and not orig_plan(r["code"]) else ""
            r["sugg"] = suggestions(r["code"], r["title"])[:1] if not r["status"] else []
        rows.sort(key=lambda r: (r["status"] in ("ok", "pdf"), not r["service"], r["code"]))
        return render_template("cur_plans.html", rows=rows, ai_ok=A.ai_allowed(), gem=bool(aiq.key_of("gemini")) or (aiq.own_key() or ("",))[0] == "gemini")

    # ---------------------------------------------------------- one course ---
    @app.route("/curriculum/plan", methods=["GET", "POST"])
    @A.login_required
    def cur_plan():
        code = " ".join((request.values.get("code") or "").upper().split())
        if not code:
            abort(404)
        info = course_info(code)
        back = url_for("cur_plan", code=info["code"])
        if request.method == "POST":
            f = request.form
            act = f.get("act")
            cur = saved(code, ok_only=False)
            if act in ("upload", "find", "draft"):
                try:
                    A.ai_check_allowed() if act != "upload" else None
                except A.AIError as exc:
                    flash(str(exc), "error")
                    return redirect(back)
            if act == "upload":
                files = [x for x in request.files.getlist("file") if x and x.filename]
                if not files:
                    flash("Choose the file(s): the curriculum or the course pages (PDF, Word or Excel) or photos of"
                          " the pages.", "error")
                    return redirect(back)
                d = folder(code)
                images, texts, kept, rows, source, details = [], [], [], [], "pages", None
                for x in files[:20]:
                    ext = os.path.splitext(x.filename)[1].lower()
                    data = x.read()
                    safe = re.sub(r"[^\w .()-]+", "_", os.path.basename(x.filename))[:80]
                    with open(os.path.join(d, safe), "wb") as fh:
                        fh.write(data)
                    kept.append(safe)
                    got = []
                    if ext == ".pdf":
                        try:
                            got, scanned = rows_from_pdf(os.path.join(d, safe), code, data)
                        except Exception:                  # noqa: BLE001
                            got, scanned = [], True
                        if got:
                            source = "pdf" if len(curcore.find_specs(curcore.page_texts(data))) > 1 else "pages"
                        elif scanned:
                            images += pdf_images(os.path.join(d, safe))
                            continue
                    if not got and ext in (".pdf", ".docx", ".xlsx", ".xlsm", ".xls"):
                        try:                               # 3.0 Nov: a week table, read straight (no AI)
                            got = W.read_week_rows(safe, data)
                        except Exception:                  # noqa: BLE001
                            got = []
                        if not got and details is None:    # a course list (course structure): the course details
                            try:
                                import currimport
                                structure, _m = currimport.read_file(safe, data)
                                details = W.course_details(info["code"], info["title"], structure)
                            except Exception:              # noqa: BLE001
                                details = None
                        if not got and not details:
                            if ext == ".docx":
                                import docx
                                doc = docx.Document(io.BytesIO(data))
                                parts = [p.text for p in doc.paragraphs if p.text.strip()]
                                for t in doc.tables:
                                    for row in t.rows:
                                        parts.append(" | ".join(c.text.strip() for c in row.cells))
                                texts.append("\n".join(parts))
                            elif ext == ".pdf":
                                texts.append(" ".join(curcore.page_texts(data)))
                            elif ext in (".xlsx", ".xlsm"):
                                from openpyxl import load_workbook
                                wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
                                texts.append("\n".join(" | ".join("" if v is None else str(v) for v in r)
                                                       for ws in wb.worksheets for r in ws.iter_rows(values_only=True)))
                    elif ext in PICS:
                        images.append(pic(data))
                    elif not got:
                        flash(f"{x.filename}: use PDF, Word (.docx), Excel or photos (JPG / PNG).", "warn")
                    rows += got
                if details:
                    put_link(code, details={k: details.get(k) for k in ("code", "title", "status", "l", "t", "p", "cu",
                                                                         "ch", "prereq", "level", "semester")})
                    db().commit()
                if not rows and (images or texts):
                    try:
                        A.ai_check_allowed()
                        for k in range(0, len(images), 5):            # 5 pictures per request
                            got, _d = aiq.curriculum_rows(info, images=images[k:k + 5])
                            rows += got
                        for t in texts:
                            got, _d = aiq.curriculum_rows(info, text=t)
                            rows += got
                        A.ai_log(code, "curriculum", True, len(rows))
                        source = "photos" if images else "pages"
                    except A.AIError as exc:
                        A.ai_log(code, "curriculum", False, 0, str(exc))
                        flash(f"✨ The AI could not read the pages: {exc}", "error")
                        return redirect(back)
                if not rows and details:
                    flash(f"This file is a course list (course structure): it has the details of {code} but no weekly"
                          f" topics. Saved: {details.get('title') or ''}, {details.get('cu') or '?'} units, lecture"
                          f" {details.get('l') or 0} / tutorial {details.get('t') or 0} / practical {details.get('p') or 0}"
                          " hours a week" + (f", prerequisite {details['prereq']}" if details.get("prereq") else "")
                          + ". For the weeks: upload the course specification pages, find it online, or let the AI write"
                          " a draft (it will use these hours).", "warn")
                    return redirect(back)
                if not rows:
                    flash(f"The week-by-week table of {code} was not found in the file(s). Check that they are the"
                          " course specification pages of this course (or the curriculum that has it).", "error")
                    return redirect(back)
                rows.sort(key=lambda r: (r["kind"] == "Practical", r["w"]))
                gaps = W.missing_weeks(rows) if any(r["kind"] != "Practical" for r in rows) else []
                filled = 0
                if gaps:                                   # 3.0 Nov: the AI fills only the weeks not in the file
                    try:
                        A.ai_check_allowed()
                        draft = aiq.draft_curriculum(dict(info, extra=(info.get("extra") or "") + " Weeks already in"
                                                          " the official document: " + "; ".join(
                                                              f"week {r['week']}: {r['go_title'] or r['outcomes'][0]}"
                                                              for r in rows[:20])), max(15, max(gaps)))
                        for r in draft:
                            if r["kind"] != "Practical" and r["w"] in gaps:
                                r["ai"] = True
                                rows.append(r)
                                filled += 1
                        rows.sort(key=lambda r: (r["kind"] == "Practical", r["w"]))
                        A.ai_log(code, "curriculum-fill", True, filled)
                    except A.AIError:
                        filled = -1
                store(info, rows, source, note=", ".join(kept), file=", ".join(kept))
                msg = f"📋 {len(rows) - max(filled, 0)} week row(s) of {code} read from the file."
                if filled > 0:
                    msg += f" ✨ The AI filled {filled} missing week(s): they are marked 'by AI', check them."
                elif gaps:
                    msg += (f" Week(s) {', '.join(map(str, gaps[:15]))} are not in the file: add them"
                            + (" (the AI is not available to fill them)." if filled == -1 else "."))
                flash(msg + " Correct anything wrong (it saves by itself), then press ✔ Save and use it.", "ok")
                return redirect(back)
            if act in ("link", "unlink"):
                spec = " ".join((f.get("spec") or "").upper().split())
                if act == "link":
                    if nk(spec) not in {nk(c["code"]) for c in nbte_courses()}:
                        flash("Choose a course from the NBTE curriculum.", "error")
                        return redirect(back)
                    put_link(code, spec=spec)
                    if A.current_user()["role"] in ("admin", "hod"):        # the curriculum knows it too
                        db().execute("UPDATE curriculum SET spec_code=? WHERE REPLACE(UPPER(code), ' ', '')=?",
                                     (spec, nk(code)))
                    A.log("course plan link", None, f"{code} = NBTE {spec}")
                    db().commit()
                    t = next((c["title"] for c in nbte_courses() if nk(c["code"]) == nk(spec)), "")
                    flash(f"✔ {code} is now linked to {spec} {t} of the NBTE curriculum: its week-by-week plan comes"
                          " from there.", "ok")
                else:
                    put_link(code, spec="")
                    db().commit()
                    flash(f"{code} is no longer linked to the NBTE curriculum.", "ok")
                return redirect(back)
            if act == "correct":
                new_title = " ".join((f.get("title") or "").split())
                new_code = " ".join((f.get("new_code") or "").upper().split())
                can_code = A.current_user()["role"] in ("admin", "hod")
                if new_code and nk(new_code) != nk(code) and not can_code:
                    flash("Only the HOD can change a course code. You can correct the title, or link the course to"
                          " the NBTE curriculum.", "error")
                    return redirect(back)
                if new_code and not re.match(r"^[A-Z]{2,4}\s?\d{3}[A-Z]?$", new_code):
                    flash("Type the code like CEC 221.", "error")
                    return redirect(back)
                target = new_code or code
                if new_code and nk(new_code) != nk(code):
                    for tbl in ("curriculum", "allocations"):
                        try:
                            db().execute(f"UPDATE {tbl} SET code=? WHERE REPLACE(UPPER(code), ' ', '')=?",
                                         (new_code, nk(code)))
                        except Exception:                  # noqa: BLE001
                            pass
                    db().execute("UPDATE cur_plans SET code=? WHERE REPLACE(UPPER(code), ' ', '')=?", (new_code, nk(code)))
                    db().execute("UPDATE OR REPLACE cur_links SET code=? WHERE code=?", (nk(new_code), nk(code)))
                if new_title:
                    for tbl in ("curriculum", "allocations"):
                        try:
                            db().execute(f"UPDATE {tbl} SET title=? WHERE REPLACE(UPPER(code), ' ', '')=?",
                                         (new_title, nk(target)))
                        except Exception:                  # noqa: BLE001
                            pass
                    db().execute("UPDATE cur_plans SET title=? WHERE REPLACE(UPPER(code), ' ', '')=?",
                                 (new_title, nk(target)))
                A.log("course corrected", None, f"{code} -> {target} {new_title}")
                db().commit()
                hit = [c for c in nbte_courses() if nk(c["code"]) == nk(target)]
                flash(f"✔ Saved: {target} {new_title}".rstrip() + (". It is in the NBTE curriculum." if hit else
                                                                     ". Saved in the curriculum and the allocation."), "ok")
                return redirect(url_for("cur_plan", code=target))
            if act == "ai_match":
                try:
                    A.ai_check_allowed()
                    spec, why = aiq.match_course(info, nbte_courses())
                    A.ai_log(code, "curriculum-match", True, 1 if spec else 0)
                except A.AIError as exc:
                    flash(f"✨ The AI could not compare: {exc}", "error")
                    return redirect(back)
                if not spec:
                    flash(f"✨ The AI found no course of the NBTE curriculum that is clearly the same as {code}. {why}"
                          " Upload its curriculum instead.", "warn")
                    return redirect(back)
                return redirect(url_for("cur_plan", code=code, ai=spec, why=why) + "#match")
            if act == "find":
                try:
                    rows, data, urls = aiq.find_curriculum(info)
                    A.ai_log(code, "curriculum-web", True, len(rows))
                except A.AIError as exc:
                    A.ai_log(code, "curriculum-web", False, 0, str(exc))
                    flash(f"🔎 The AI could not search for it: {exc}", "error")
                    return redirect(back)
                url = (data.get("url") or "").strip() or next((u for u in urls if u), "")
                note = " · ".join(x for x in (data.get("document") or "", (f"pages {data.get('pages')}"
                                                                            if data.get("pages") else "")) if x)
                exact = False
                if url:
                    pdf = download(url)                    # the app reads the document itself: an exact copy
                    if pdf:
                        p = os.path.join(folder(code), "found_online.pdf")
                        with open(p, "wb") as fh:
                            fh.write(pdf)
                        try:
                            got, _sc = rows_from_pdf(p, code, pdf)
                        except Exception:                  # noqa: BLE001
                            got = []
                        if got:
                            rows, exact = got, True
                if not rows:
                    flash(f"🔎 The AI could not find the official curriculum of {code} online. Upload it (ask the HOD"
                          " of the department for their NBTE curriculum, or take photos of the pages), or let the AI"
                          " write a draft.", "warn")
                    return redirect(back)
                store(info, rows, "web", url, note + (" · read from the PDF by the app" if exact else
                                                       " · copied by the AI"), file="found_online.pdf" if exact else "")
                flash(f"🔎 Found online: {len(rows)} week row(s). Open the source and check it before you save.", "ok")
                return redirect(back)
            if act == "draft":
                try:
                    weeks = max(5, min(20, int(f.get("weeks") or 15)))
                except ValueError:
                    weeks = 15
                try:
                    rows = aiq.draft_curriculum(info, weeks)
                    A.ai_log(code, "curriculum-draft", True, len(rows))
                except A.AIError as exc:
                    A.ai_log(code, "curriculum-draft", False, 0, str(exc))
                    flash(f"✨ The AI could not write the draft: {exc}", "error")
                    return redirect(back)
                if not rows:
                    flash("The AI gave no usable outline. Try again.", "error")
                    return redirect(back)
                store(info, rows, "draft", note="AI draft, not the official NBTE curriculum")
                flash(f"✍ AI draft of {code}: {len(rows)} week row(s). It is NOT the official curriculum: correct it,"
                      " then press ✔ Save and use it.", "warn")
                return redirect(back)
            if act in ("save", "add_row", "autosave") and cur:
                rows = []
                n = int(f.get("n") or 0)
                for i in range(min(n, 80)):
                    if f.get(f"del_{i}"):
                        continue
                    wk = " ".join((f.get(f"week_{i}") or "").split())
                    outs = [" ".join(x.split()) for x in (f.get(f"out_{i}") or "").split("\n") if x.strip()]
                    m = re.match(r"(\d{1,2})", wk)
                    if not (m and outs):
                        continue
                    rows.append({"kind": "Practical" if f.get(f"kind_{i}") == "Practical" else "Theory",
                                 "go": " ".join((f.get(f"go_{i}") or "").split())[:8],
                                 "go_title": " ".join((f.get(f"got_{i}") or "").split()), "week": wk,
                                 "w": int(m.group(1)), "outcomes": outs, "head": "",
                                 "activities": " ".join((f.get(f"act_{i}") or "").split()),
                                 "resources": " ".join((f.get(f"res_{i}") or "").split()),
                                 **({"ai": True} if f.get(f"ai_{i}") else {})})
                if act == "autosave":                      # 3.0 Nov: every correction is kept as it is typed
                    if rows:
                        rows.sort(key=lambda r: (r["kind"] == "Practical", r["w"]))
                        store(info, rows, cur["source"], cur["url"], cur["note"], cur["status"])
                    return {"ok": True, "saved": now()}
                if act == "add_row":
                    last = rows[-1] if rows else {}
                    nums = [int(x) for x in re.findall(r"\d+", last.get("week") or "")]
                    w = (max(nums) if nums else 0) + 1                  # after "2 - 3" comes week 4
                    rows.append({"kind": last.get("kind") or "Theory", "go": last.get("go") or "1.0",
                                 "go_title": last.get("go_title") or "", "week": str(w), "w": w,
                                 "outcomes": ["(type it)"], "head": "", "activities": "", "resources": ""})
                    store(info, rows, cur["source"], cur["url"], cur["note"], cur["status"])
                    return redirect(back + "#end")
                if not rows:
                    flash("Every row needs a week number and at least one learning outcome.", "error")
                    return redirect(back)
                rows.sort(key=lambda r: (r["kind"] == "Practical", r["w"]))
                store(info, rows, cur["source"], cur["url"], cur["note"], "ok")
                flash(f"✔ The curriculum of {code} is saved: ✨ Questions with AI and 📘 Lecture notes now use it.", "ok")
                return redirect(back)
            if act == "type" and not cur:
                store(info, [{"kind": "Theory", "go": "1.0", "go_title": "", "week": "1", "w": 1,
                              "outcomes": ["1.1 (type it)"], "head": "", "activities": "", "resources": ""}], "typed")
                return redirect(back)
            if act == "delete" and cur:
                db().execute("DELETE FROM cur_plans WHERE id=?", (cur["id"],))
                db().commit()
                flash(f"The saved curriculum of {code} was deleted.", "ok")
                return redirect(url_for("cur_plans"))
            abort(400)
        cur = saved(code, ok_only=False)
        rows = json.loads(cur["rows"]) if cur else []
        in_pdf = bool(orig_plan(code))
        link = link_of(code)
        linked_ok = bool(link and orig_plan(link))
        nb = nbte_courses()
        ai_pick = " ".join((request.args.get("ai") or "").upper().split())
        ai_pick = next((c for c in nb if nk(c["code"]) == nk(ai_pick)), None)
        return render_template("cur_plan.html", info=info, cur=cur, rows=rows, src=SOURCES, in_pdf=in_pdf,
                               link=link, linked_ok=linked_ok,
                               link_title=next((c["title"] for c in nb if nk(c["code"]) == nk(link)), "") if link else "",
                               sugg=[] if (in_pdf or linked_ok) else suggestions(info["code"], info["title"]),
                               nbte=nb, ai_pick=ai_pick, ai_why=request.args.get("why") or "",
                               details=details_of(code), can_code=A.current_user()["role"] in ("admin", "hod"),
                               ai_ok=A.ai_allowed(), gem=bool(aiq.key_of("gemini")) or (aiq.own_key() or ("",))[0] == "gemini")
