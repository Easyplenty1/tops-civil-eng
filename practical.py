"""3.0 Dec: 🧪 PRACTICAL COVERAGE.

* The number of practicals of every course: the department's figure (typed by the HOD, Examiner or the person who
  looks after the app, or read from the department's Practical Coverage form), else counted by the app from the
  NBTE "Practical Content" pages (each week entry, Revision left out).
* What to cover: the practicals one by one (weeks and what is done), from the NBTE pages, or typed by the department.
* Each semester every lecturer of a course with practicals is told (bell + email) and asked to enter the number of
  practicals carried out. The HOD, Examiner and the person who looks after the app see who has entered, remind the
  rest (app, email, WhatsApp) and download the coverage in the department's form (Word, PDF, Excel).
"""
import io
import os
import re

from allocation import EDITORS, class_key, norm_code

SCHEMA = """
CREATE TABLE IF NOT EXISTS prac_plan (
    code TEXT PRIMARY KEY,              -- 'CEC 303'
    total INTEGER,                      -- NULL with nil=1: no practical (Nil)
    nil INTEGER NOT NULL DEFAULT 0,
    items TEXT NOT NULL DEFAULT '',     -- what to cover, one practical a line (empty: from the NBTE pages)
    set_by INTEGER, set_at TEXT
);
CREATE TABLE IF NOT EXISTS prac_done (
    session TEXT NOT NULL, semester TEXT NOT NULL, code TEXT NOT NULL,
    done INTEGER NOT NULL, total INTEGER, note TEXT NOT NULL DEFAULT '',
    user_id INTEGER, at TEXT NOT NULL,
    PRIMARY KEY (session, semester, code)
);
CREATE TABLE IF NOT EXISTS prac_told (
    session TEXT NOT NULL, semester TEXT NOT NULL, code TEXT NOT NULL, user_id INTEGER NOT NULL, at TEXT NOT NULL,
    PRIMARY KEY (session, semester, code, user_id)
);
"""

# The department's Practical Coverage form (HND, 2025/2026): the number of practicals of each course.
# None = Nil (no practical in the NBTE curriculum).
DEPT_TOTALS = {
    "SUG 306": 10, "CEC 301": 9, "CEC 303": 7, "CEC 307": 4, "CEC 315": 9,
    "CEC 302": 9, "CEC 304": 11, "CEC 306": 5, "CEC 308": 6, "CEC 312": None, "CEC 314": 6, "GIT 203": 7,
    "EED 326": None,
    "CEC 401": None, "CEC 405": 5, "CEC 407": 5, "CEC 409": 6, "CEC 413": 7, "CEC 415": None, "CEC 417": 9,
    "CEC 402": None, "CEC 406": None, "CEC 410": None, "CEC 416": None, "CEC 422": None, "CEC 424": 9,
    "EED 426": None,
}

WK = re.compile(r"^\s*(\d{1,2})(?:\s*[-–]\s*(\d{1,2}))?(?:\s+(.*))?$")
TEACH = re.compile(r"^(•||Supervise|Demonstrate|Explain|Guide|Show|Illustrate|Assess|Specify|Prepare the|Lead|"
                   r"Take students|Organi[sz]e|Arrange)", re.I)
ROMAN = {"1": "I", "2": "II", "3": "III"}


def items_from_text(pages_text):
    """The practicals written on NBTE 'Practical Content' pages -> [{'weeks', 'text'}] (Revision left out)."""
    lines = []
    for t in pages_text:
        lines += (t or "").splitlines()[1:]              # the first line is the page number
    out, last, cur = [], 0, None
    for ln in lines:
        s = ln.strip()
        if re.match(r"(References|Assessment|Competency)\b", s):
            break
        m = WK.match(ln)
        if m:
            a, b = int(m.group(1)), int(m.group(2) or m.group(1))
            rest = (m.group(3) or "").strip()
            if last < a <= b <= 20 and b - a < 8 and (not rest or rest[0].isalpha() or re.match(r"\d+\.\d", rest)):
                cur = {"weeks": str(a) if a == b else f"{a} to {b}", "text": rest, "done": False}
                out.append(cur)
                last = b
                continue
        if cur and not cur["done"] and s:
            if TEACH.match(s) or (len(cur["text"]) > 25 and s[:1].isupper() and cur["text"].endswith((".", ":"))):
                cur["done"] = True
            else:
                cur["text"] = (cur["text"] + " " + s).strip()
    res = []
    for o in out:
        t = re.split(r"\s[•]\s?", o["text"])[0].strip()
        if not re.match(r"revision\b", t, re.I):
            res.append({"weeks": o["weeks"], "text": t})
    return res


def level_of(cls):
    """'HND 1 Civil' -> 'HND I'."""
    m = re.match(r"^(HND|ND)\s*(\d)", cls or "")
    return f"{m.group(1)} {ROMAN.get(m.group(2), m.group(2))}" if m else (cls or "")


def set_year(session, level):
    """2025/2026, HND I -> '2025' (the year the class came in)."""
    try:
        y = int(session[:4])
    except (TypeError, ValueError):
        return ""
    n = {"I": 0, "II": 1, "III": 2}.get(level.split()[-1], 0) if level else 0
    return str(y - n)


def pct(done, total):
    if not total or done is None:
        return None
    return round(100.0 * done / total, 1)


def register(A):
    from flask import abort, flash, g, redirect, render_template, request, send_file, url_for

    app, db, now = A.app, A.db, A.now
    con = A.connect()
    con.executescript(SCHEMA)
    con.commit()
    con.close()

    def is_editor(u=None):
        u = u or A.current_user()
        return bool(u) and u["role"] in EDITORS

    # ------------------------------------------------------------ the numbers ---
    def cur_rows(semester=None):
        q = "SELECT * FROM curriculum WHERE COALESCE(service,0)=0"
        args = []
        if semester:
            q += " AND semester=?"
            args.append(semester)
        try:
            return [dict(r) for r in db().execute(q, args)]
        except Exception:                                    # noqa: BLE001 - no curriculum yet
            return []

    def plan_rows():
        if getattr(g, "_prac_plan", None) is None:
            g._prac_plan = {r["code"]: dict(r) for r in db().execute("SELECT * FROM prac_plan")}
        return g._prac_plan

    _AUTO = {}

    def auto_items(row):
        """What the NBTE practical pages of a course say (read with the quick reader, kept in memory)."""
        if not row or not getattr(A, "cur_pages", None):
            return [], []
        try:
            th, pr = A.cur_pages(row)
        except Exception:                                    # noqa: BLE001
            return [], []
        if not pr:
            return [], []
        try:
            d = A.cur_docs().get(row["doc_id"]) if row.get("doc_id") else None
            if not d or (row["spec_code"] or row["orig_code"] or row["code"]) not in d["spec_map"]:
                ds = [x for x in A.cur_docs().values() if (row["spec_code"] or row["orig_code"] or row["code"]) in x["spec_map"]]
                d = ds[0] if ds else d
            path = d["path"] if d else ""
            key = (path, tuple(pr))
            if key not in _AUTO:
                import pypdfium2
                pdf = pypdfium2.PdfDocument(path)
                texts = []
                for n in pr:
                    if 1 <= n <= len(pdf):
                        tp = pdf[n - 1].get_textpage()
                        texts.append((tp.get_text_range() or "").replace("\r\n", "\n"))
                pdf.close()
                _AUTO[key] = items_from_text(texts)
            return _AUTO[key], pr
        except Exception:                                    # noqa: BLE001 - file moved, pypdfium2 missing
            return [], pr

    def plan(code, row=None):
        """{'total': n or None, 'nil': bool, 'items': [...], 'from': 'dept' | 'form' | 'nbte' | '', 'pages': bool}"""
        code = norm_code(code)
        p = plan_rows().get(code)
        auto, pages = auto_items(row) if row else ([], [])
        typed = [{"weeks": "", "text": x.strip()} for x in (p["items"] if p else "").splitlines() if x.strip()]
        items = typed or auto
        if p:
            return {"total": None if p["nil"] else p["total"], "nil": bool(p["nil"]), "items": items, "from": "dept",
                    "pages": bool(pages)}
        if code in DEPT_TOTALS:
            t = DEPT_TOTALS[code]
            return {"total": t, "nil": t is None, "items": items, "from": "form", "pages": bool(pages)}
        if auto:
            return {"total": len(auto), "nil": False, "items": items, "from": "nbte", "pages": True}
        if row and not (row.get("p") or 0) and not row.get("practical"):
            return {"total": None, "nil": True, "items": [], "from": "nbte", "pages": False}
        return {"total": None, "nil": False, "items": items, "from": "", "pages": bool(pages)}

    def has_prac(row):
        return bool((row.get("p") or 0) > 0 or row.get("practical") or norm_code(row["code"]) in DEPT_TOTALS
                    or norm_code(row["code"]) in plan_rows())

    def lecturers(ses, sem):
        """{code: [(user_id, name, practical_only)]} from the Course Allocation."""
        out = {}
        try:
            for r in db().execute("SELECT a.code, a.practical, st.name, st.user_id FROM allocations a JOIN staff st"
                                  " ON st.id=a.staff_id WHERE a.session=? AND a.semester=?", (ses, sem)):
                out.setdefault(norm_code(r["code"]), []).append((r["user_id"], r["name"], bool(r["practical"])))
        except Exception:                                    # noqa: BLE001
            pass
        for k, v in out.items():
            v.sort(key=lambda x: not x[2])                   # the practical lecturer first
        return out

    def done_of(ses, sem):
        return {r["code"]: dict(r) for r in db().execute(
            "SELECT d.*, u.full_name AS by_name FROM prac_done d LEFT JOIN users u ON u.id=d.user_id"
            " WHERE d.session=? AND d.semester=?", (ses, sem))}

    def coverage(ses, sem_list, prog=""):
        """[{level, semester, cls, rows:[...], total, done, pct}] for the coverage page and the exports."""
        lect = {s: lecturers(ses, s) for s in sem_list}
        dn = {s: done_of(ses, s) for s in sem_list}
        groups = {}
        for s in sem_list:
            for r in cur_rows(s):
                if not has_prac(r) or (r["code"] or "").startswith("GNS"):
                    continue
                lv = level_of(r["cls"])
                if prog and not lv.startswith(prog + " "):
                    continue
                code = norm_code(r["code"])
                pl = plan(code, r)
                d = dn[s].get(code)
                ls = lect[s].get(code, [])
                g_ = groups.setdefault((r["cls"], s), {"level": lv, "cls": r["cls"], "semester": s, "rows": []})
                g_["rows"].append({"code": code, "title": r["title"], "cid": r["id"], "total": pl["total"],
                                   "nil": pl["nil"], "from": pl["from"], "done": d["done"] if d else None,
                                   "pct": pct(d["done"], pl["total"]) if d else None, "by": d["by_name"] if d else "",
                                   "at": d["at"] if d else "", "lect": ls,
                                   "status": (r.get("status") or "")})
        out = []
        for (cls, s), g_ in sorted(groups.items(), key=lambda x: (class_key(x[0][0]), x[0][1] != "First")):
            g_["rows"].sort(key=lambda x: x["code"])
            tot = sum(x["total"] or 0 for x in g_["rows"])
            dn_ = sum(x["done"] or 0 for x in g_["rows"] if x["total"])
            g_.update(total=tot, done=dn_, pct=pct(dn_, tot), set=set_year(ses, g_["level"]),
                      waiting=[x for x in g_["rows"] if x["total"] and x["done"] is None])
            out.append(g_)
        return out

    A.prac_coverage = coverage
    A.prac_plan = plan

    def sessions():
        ss = set()
        for t, c in (("allocations", "session"), ("prac_done", "session"), ("sheets", "session")):
            try:
                ss |= {r[0] for r in db().execute(f"SELECT DISTINCT {c} FROM {t}") if r[0]}
            except Exception:                                # noqa: BLE001
                pass
        try:
            ss |= set(A.known_sessions())
        except Exception:                                    # noqa: BLE001
            pass
        return sorted(ss, reverse=True)

    def pick():
        ss = sessions()
        ses = request.values.get("session") if request.values.get("session") in ss else (ss[0] if ss else "")
        sem = request.values.get("semester") if request.values.get("semester") in ("First", "Second") else ""
        if not sem:
            try:
                r = db().execute("SELECT semester FROM allocations WHERE session=? ORDER BY semester='Second' DESC"
                                 " LIMIT 1", (ses,)).fetchone()
                sem = r[0] if r else "First"
            except Exception:                                # noqa: BLE001
                sem = "First"
        return ses, sem

    # ------------------------------------------------------------ the lecturer ---
    def my_courses(u):
        """The practical courses of the lecturer's newest published allocation -> (session, semester, rows)."""
        try:
            mine = A.alloc_my_courses(u)
        except Exception:                                    # noqa: BLE001
            return "", "", []
        if not mine:
            return "", "", []
        ses, sem = mine[0]["session"], mine[0]["semester"]
        rows = {norm_code(r["code"]): r for r in cur_rows(sem)}
        dn = done_of(ses, sem)
        out, seen = [], set()
        for a in mine:
            if (a["session"], a["semester"]) != (ses, sem):
                continue
            code = norm_code(a["code"])
            if code in seen:
                continue
            seen.add(code)
            r = rows.get(code) or {"code": code, "title": a["title"], "p": None, "practical": a.get("practical"),
                                   "id": None, "doc_id": None, "spec_code": "", "orig_code": "", "cls": a["cls"]}
            if not has_prac(r) and not a.get("practical"):
                continue
            pl = plan(code, r if r.get("id") else None)
            if pl["nil"] or not pl["total"]:
                continue
            d = dn.get(code)
            out.append({"code": code, "title": r["title"] or a["title"], "total": pl["total"], "items": pl["items"],
                        "done": d["done"] if d else None, "pct": pct(d["done"], pl["total"]) if d else None,
                        "cid": r.get("id"), "cls": a["cls"]})
        return ses, sem, out

    def tell(uid, ses, sem, code, total, title="", force=False):
        """Bell + email to a lecturer: his course has practicals (once a semester unless force)."""
        if not uid:
            return False
        if not force and db().execute("SELECT 1 FROM prac_told WHERE session=? AND semester=? AND code=? AND user_id=?",
                                      (ses, sem, code, uid)).fetchone():
            return False
        link = url_for("prac_course", code=code, session=ses, semester=sem)
        text = (f"{code}{(' ' + title) if title else ''} has {total} practical(s) this semester ({sem} {ses})."
                " See what to cover and enter the number you carried out.")
        if getattr(A, "note_staff", None):
            A.note_staff(uid, text, link, "🧪")
        mail(uid, f"Practicals of {code} ({sem} semester {ses})",
             f"{text}\n\nOpen the app, then Practical coverage, to see the practicals one by one.")
        db().execute("INSERT OR REPLACE INTO prac_told(session, semester, code, user_id, at) VALUES(?,?,?,?,?)",
                     (ses, sem, code, uid, now()))
        return True

    def mail(uid, subject, body):
        try:
            import mailer
            u = db().execute("SELECT email, email_ok FROM users WHERE id=?", (uid,)).fetchone()
            if u and u["email"] and mailer.configured():
                mailer.queue(u["email"], subject, body, kind="practical", who=str(uid))
                return True
        except Exception:                                    # noqa: BLE001 - email is a bonus
            pass
        return False

    def prac_mine():
        """Dashboard card: the lecturer's practical courses this semester (the first look also tells him)."""
        u = A.current_user()
        if not u or getattr(g, "_prac_mine", None) is not None:
            return getattr(g, "_prac_mine", None)
        ses, sem, rows = my_courses(u)
        told = False
        for r in rows:
            told |= tell(u["id"], ses, sem, r["code"], r["total"], r["title"])
        if told:
            db().commit()
        g._prac_mine = {"ses": ses, "sem": sem, "rows": rows, "left": sum(1 for r in rows if r["done"] is None)} \
            if rows else None
        return g._prac_mine

    app.add_template_global(prac_mine, "prac_mine")

    def may_enter(u, ses, sem, code):
        if is_editor(u):
            return True
        try:
            return bool(db().execute("SELECT 1 FROM allocations a JOIN staff st ON st.id=a.staff_id WHERE st.user_id=?"
                                     " AND a.session=? AND a.semester=? AND REPLACE(a.code,' ','')=?",
                                     (u["id"], ses, sem, code.replace(" ", ""))).fetchone())
        except Exception:                                    # noqa: BLE001
            return False

    def enter_api(u, ses, sem, code, raw, note=""):
        """The phone app: the number of practicals carried out -> (ok, message)."""
        code = norm_code(code)
        if not code or not ses or sem not in ("First", "Second") or not may_enter(u, ses, sem, code):
            return False, f"{code}: you are not allocated this course."
        raw = str(raw if raw is not None else "").strip()
        if raw == "":
            db().execute("DELETE FROM prac_done WHERE session=? AND semester=? AND code=?", (ses, sem, code))
            return True, f"{code}: cleared."
        if not raw.isdigit():
            return False, f"{code}: type a number."
        row = next((r for r in cur_rows(sem) if norm_code(r["code"]) == code), None)
        total = plan(code, row)["total"]
        n = int(raw)
        if total and n > total:
            return False, f"{code} has {total} practical(s): the number cannot be more than {total}."
        db().execute("INSERT OR REPLACE INTO prac_done(session, semester, code, done, total, note, user_id, at)"
                     " VALUES(?,?,?,?,?,?,?,?)", (ses, sem, code, n, total, (note or "").strip()[:300], u["id"], now()))
        A.log("practicals carried out (phone)", None, f"{code} {sem} {ses}: {n} of {total}")
        return True, f"{code}: {n} of {total} practicals carried out ({pct(n, total)}%)." if total else f"{code}: {n}."

    A.prac_enter_api = enter_api
    A.prac_my_courses = my_courses

    @app.route("/practicals/course")
    @A.login_required
    def prac_course():
        u = A.current_user()
        code = norm_code(request.args.get("code"))
        ses, sem = request.args.get("session") or "", request.args.get("semester") or ""
        if not code or not may_enter(u, ses, sem, code):
            abort(403)
        row = next((r for r in cur_rows(sem) if norm_code(r["code"]) == code), None) or \
            next((r for r in cur_rows() if norm_code(r["code"]) == code), None)
        pl = plan(code, row)
        d = done_of(ses, sem).get(code)
        return render_template("prac_course.html", code=code, ses=ses, sem=sem, row=row, pl=pl, d=d,
                               pc=pct(d["done"], pl["total"]) if d else None, editor=is_editor(u))

    @app.route("/practicals/enter", methods=["POST"])
    @A.login_required
    def prac_enter():
        u = A.current_user()
        f = request.form
        code = norm_code(f.get("code"))
        ses, sem = f.get("session") or "", f.get("semester") or ""
        if not code or not ses or sem not in ("First", "Second") or not may_enter(u, ses, sem, code):
            abort(403)
        back = f.get("back") if (f.get("back") or "").startswith("/") else url_for("dashboard")
        raw = (f.get("done") or "").strip()
        if raw == "":
            db().execute("DELETE FROM prac_done WHERE session=? AND semester=? AND code=?", (ses, sem, code))
            db().commit()
            flash(f"{code}: the number of practicals carried out was cleared.", "ok")
            return redirect(back)
        if not raw.isdigit():
            flash("Type the number of practicals carried out, for example 6.", "error")
            return redirect(back)
        row = next((r for r in cur_rows(sem) if norm_code(r["code"]) == code), None)
        total = plan(code, row)["total"]
        n = int(raw)
        if total and n > total:
            flash(f"{code} has {total} practical(s): the number carried out cannot be more than {total}.", "error")
            return redirect(back)
        db().execute("INSERT OR REPLACE INTO prac_done(session, semester, code, done, total, note, user_id, at)"
                     " VALUES(?,?,?,?,?,?,?,?)", (ses, sem, code, n, total, (f.get("note") or "").strip()[:300],
                                                  u["id"], now()))
        A.log("practicals carried out", None, f"{code} {sem} {ses}: {n} of {total}")
        db().commit()
        p = pct(n, total)
        flash(f"✔ {code}: {n} of {total} practicals carried out ({p}%)." if total else f"✔ {code}: {n} saved.", "ok")
        return redirect(back)

    # ------------------------------------------------------------ HOD, Examiner ---
    @app.route("/practicals")
    @A.roles_required(*EDITORS)
    def prac_page():
        ses, sem = pick()
        prog = request.args.get("prog") if request.args.get("prog") in ("ND", "HND") else ""
        groups = coverage(ses, [sem], prog)
        waiting = [(x, g_) for g_ in groups for x in g_["waiting"]]
        return render_template("prac.html", ses=ses, sem=sem, prog=prog, sessions=sessions(), groups=groups,
                               waiting=waiting, has_cur=bool(cur_rows()))

    @app.route("/practicals/tell", methods=["POST"])
    @A.roles_required(*EDITORS)
    def prac_tell():
        """Tell every lecturer with a practical course this semester (bell + email), or remind the ones ticked."""
        f = request.form
        ses, sem = f.get("session") or "", f.get("semester") or "First"
        remind = f.get("what") == "remind"
        picked = set(f.getlist("code"))
        n = 0
        names = []
        for g_ in coverage(ses, [sem]):
            for x in g_["rows"]:
                if x["nil"] or not x["total"]:
                    continue
                if remind and (x["code"] not in picked or x["done"] is not None):
                    continue
                for uid, name, _po in x["lect"][:2]:
                    if not uid:
                        continue
                    if remind:
                        txt = (f"Reminder: please enter the number of practicals you carried out in {x['code']}"
                               f" ({x['total']} practicals, {sem} semester {ses}).")
                        if getattr(A, "note_staff", None):
                            A.note_staff(uid, txt, url_for("prac_course", code=x["code"], session=ses, semester=sem), "⏰")
                        mail(uid, f"Reminder: practicals of {x['code']}", txt + "\n\nOpen the app, then Practical coverage.")
                        n += 1
                        names.append(name)
                    elif tell(uid, ses, sem, x["code"], x["total"], x["title"], force=True):
                        n += 1
        A.log("practicals: tell lecturers" if not remind else "practicals: reminder", None, f"{sem} {ses}: {n}")
        db().commit()
        if n:
            flash(f"✔ {n} message(s) sent in the app (and by email to those who have an email address in the app)."
                  " Use 📲 WhatsApp to send it to the staff group too.", "ok")
        else:
            flash("Nobody to tell: no allocated lecturer has a practical course waiting.", "warn")
        return redirect(url_for("prac_page", session=ses, semester=sem, prog=f.get("prog") or None))

    @app.route("/practicals/plan", methods=["GET", "POST"])
    @A.roles_required(*EDITORS)
    def prac_plan_page():
        u = A.current_user()
        if request.method == "POST":
            f = request.form
            if request.files.get("form") and request.files["form"].filename:
                got = read_form(request.files["form"].read(), request.files["form"].filename)
                for code, total in got.items():
                    db().execute("INSERT INTO prac_plan(code, total, nil, set_by, set_at) VALUES(?,?,?,?,?)"
                                 " ON CONFLICT(code) DO UPDATE SET total=excluded.total, nil=excluded.nil,"
                                 " set_by=excluded.set_by, set_at=excluded.set_at",
                                 (code, total, 1 if total is None else 0, u["id"], now()))
                db().commit()
                flash(f"✔ {len(got)} course(s) read from the form." if got else
                      "No course codes with a number of practicals were found in that file.", "ok" if got else "warn")
                return redirect(url_for("prac_plan_page"))
            n = 0
            for k in range(int(f.get("n") or 0)):
                code = norm_code(f.get(f"c_{k}"))
                if not code:
                    continue
                raw = (f.get(f"t_{k}") or "").strip().lower()
                items = "\n".join(x.strip() for x in (f.get(f"i_{k}") or "").splitlines() if x.strip())
                if raw in ("", "auto") and not items:
                    db().execute("DELETE FROM prac_plan WHERE code=?", (code,))
                    continue
                if raw in ("nil", "0", "none", "-"):
                    total, nil = None, 1
                elif raw.isdigit():
                    total, nil = int(raw), 0
                else:
                    total, nil = (len(items.splitlines()) if items else None), 0
                db().execute("INSERT INTO prac_plan(code, total, nil, items, set_by, set_at) VALUES(?,?,?,?,?,?)"
                             " ON CONFLICT(code) DO UPDATE SET total=excluded.total, nil=excluded.nil, items=excluded.items,"
                             " set_by=excluded.set_by, set_at=excluded.set_at", (code, total, nil, items, u["id"], now()))
                n += 1
            A.log("practicals: numbers of practicals", None, f"{n} course(s)")
            db().commit()
            flash("✔ Saved.", "ok")
            return redirect(url_for("prac_plan_page"))
        rows = []
        for r in sorted(cur_rows(), key=lambda r: (class_key(r["cls"]), r["semester"] != "First", r["code"])):
            if (r["code"] or "").startswith("GNS") or not has_prac(r):
                continue
            pl = plan(r["code"], r)
            p = plan_rows().get(norm_code(r["code"]))
            auto, _pg = auto_items(r)
            rows.append({"r": r, "pl": pl, "typed": p, "auto_n": len(auto), "level": level_of(r["cls"])})
        return render_template("prac_plan.html", rows=rows)

    def read_form(data, filename):
        """The department's Practical Coverage form (Word or Excel) -> {code: total or None (Nil)}."""
        rows = []
        name = (filename or "").lower()
        try:
            if name.endswith(".docx"):
                import docx
                d = docx.Document(io.BytesIO(data))
                for t in d.tables:
                    for r in t.rows:
                        rows.append([c.text for c in r.cells])
            elif name.endswith((".xlsx", ".xlsm")):
                from openpyxl import load_workbook
                wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
                for ws in wb.worksheets:
                    for r in ws.iter_rows(values_only=True):
                        rows.append(["" if v is None else str(v) for v in r])
        except Exception:                                    # noqa: BLE001
            return {}
        out = {}
        cre = re.compile(r"^\s*([A-Z]{3})\s?(\d{3})\s*$")
        for r in rows:
            cells = [" ".join(str(c).split()) for c in r]
            ci = next((i for i, c in enumerate(cells) if cre.match(c.upper())), None)
            if ci is None:
                continue
            code = norm_code(cells[ci])
            val = next((c for c in cells[ci + 1:] if c), "")
            if re.fullmatch(r"\d{1,3}", val):
                out[code] = int(val)
            elif val.lower() in ("nil", "none", "-", "0"):
                out[code] = None
        return out

    # ------------------------------------------------------------ exports ---
    A.prac_read_form = read_form                           # 3.0 Dec: the form sent from the phone

    @app.route("/practicals/export.<fmt>")
    @A.roles_required(*EDITORS)
    def prac_export(fmt):
        if fmt not in ("docx", "pdf", "xlsx"):
            abort(404)
        ses, sem = pick()
        sems = ["First", "Second"] if request.args.get("both") == "1" else [sem]
        prog = request.args.get("prog") if request.args.get("prog") in ("ND", "HND") else ""
        groups = coverage(ses, sems, prog)
        if not groups:
            flash("Nothing to download yet: upload the curriculum first.", "warn")
            return redirect(url_for("prac_page", session=ses, semester=sem))
        inst, dept = A.setting("institution"), A.setting("department")
        buf = {"docx": to_docx, "pdf": to_pdf, "xlsx": to_xlsx}[fmt](groups, ses, inst, dept, A.logo_file())
        tag = f"{prog + '_' if prog else ''}{'' if len(sems) > 1 else sem + '_Semester_'}{ses.replace('/', '-')}"
        return send_file(buf, as_attachment=True, download_name=f"Practical_Coverage_{tag}.{fmt}", mimetype=A.MIME[fmt])

    A.prac_export_url = lambda **kw: url_for("prac_export", **kw)


# ======================================================================= files ===
def _by_level(groups):
    out = {}
    for g in groups:
        out.setdefault(g["level"], []).append(g)
    return out


HEAD = ["S/N", "COURSE TITLE", "COURSE CODE", "TOTAL NO. OF PRACTICALS", "NO. OF PRACTICALS CARRIED OUT",
        "PRACTICAL COVERAGE (%)"]


def _cells(g):
    rows = []
    for i, x in enumerate(g["rows"], 1):
        rows.append([f"{i}.", x["title"] + (" (Elective)" if x.get("status") == "E" else ""), x["code"].replace(" ", ""),
                     "Nil" if x["nil"] or not x["total"] else str(x["total"]),
                     "" if x["done"] is None else str(x["done"]),
                     "" if x["pct"] is None else f"{x['pct']:g}"])
    rows.append(["", "TOTAL", "", str(g["total"]), str(g["done"]) if any(x["done"] is not None for x in g["rows"]) else "",
                 "" if g["pct"] is None or not any(x["done"] is not None for x in g["rows"]) else f"{g['pct']:g}"])
    return rows


def _caption(g, ses):
    return f"{g['level']} {g['semester'].upper()} SEMESTER {ses} SESSION ({g['set']} SET)"


def to_docx(groups, ses, inst, dept, logo):
    import docx
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt

    d = docx.Document()
    sec = d.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.left_margin = sec.right_margin = Cm(2.2)
    sec.top_margin = sec.bottom_margin = Cm(1.8)
    st = d.styles["Normal"]
    st.font.name, st.font.size = "Times New Roman", Pt(12)

    def para(text, bold=False, size=12, align=None, after=4):
        p = d.add_paragraph()
        r = p.add_run(text)
        r.bold, r.font.size = bold, Pt(size)
        p.paragraph_format.space_after = Pt(after)
        if align:
            p.alignment = align
        return p

    def shade(cell):
        tc = cell._tc.get_or_add_tcPr()
        s = OxmlElement("w:shd")
        s.set(qn("w:val"), "clear")
        s.set(qn("w:fill"), "E7EFE9")
        tc.append(s)

    first = True
    dept_name = re.sub(r"^Department of\s+", "", dept or "", flags=re.I).upper()
    for level, gs in _by_level(groups).items():
        if not first:
            d.add_page_break()
        first = False
        h = d.add_table(rows=1, cols=2)
        h.alignment = WD_TABLE_ALIGNMENT.CENTER
        h.columns[0].width, h.columns[1].width = Cm(2.6), Cm(14)
        c0, c1 = h.rows[0].cells
        c0.width, c1.width = Cm(2.6), Cm(14)
        if logo and os.path.exists(logo):
            c0.paragraphs[0].add_run().add_picture(logo, width=Cm(2.2))
        lines = [(inst or "").upper(), f"DEPARTMENT: {dept_name}", f"PROGRAMME: {level}", "PRACTICAL COVERAGE"]
        c1.paragraphs[0].text = ""
        for i, t in enumerate(lines):
            p = c1.paragraphs[0] if i == 0 else c1.add_paragraph()
            r = p.add_run(t)
            r.bold, r.font.size = True, Pt(14 if i == 0 else 12)
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_after = Pt(2)
        para("")
        para(f"SESSION: {ses}", bold=True)
        for j, g in enumerate(gs):
            para(f"SEMESTER: {g['semester'].upper()}" if j == 0 else f"SEMESTER: {g['semester'].upper()}, {ses}, {level}",
                 bold=True, after=6)
            rows = _cells(g)
            t = d.add_table(rows=1 + len(rows), cols=6)
            t.style = "Table Grid"
            t.alignment = WD_TABLE_ALIGNMENT.CENTER
            widths = [Cm(1.1), Cm(5.3), Cm(2.1), Cm(2.7), Cm(2.8), Cm(2.6)]
            for i, txt in enumerate(HEAD):
                c = t.rows[0].cells[i]
                c.text = ""
                r = c.paragraphs[0].add_run(txt)
                r.bold, r.font.size = True, Pt(8.5)
                c.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
                shade(c)
            for ri, row in enumerate(rows, 1):
                for i, txt in enumerate(row):
                    c = t.rows[ri].cells[i]
                    c.text = ""
                    r = c.paragraphs[0].add_run(txt)
                    r.font.size = Pt(11)
                    r.bold = row[1] == "TOTAL" and i in (1, 3, 4, 5)
                    if i != 1:
                        c.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
            t.autofit = False
            grid = t._tbl.tblGrid
            for i, gc in enumerate(grid.findall(qn("w:gridCol"))):
                gc.set(qn("w:w"), str(int(widths[i].twips)))
            for row in t.rows:
                for i, w in enumerate(widths):
                    row.cells[i].width = w
            para("", after=2)
            para(_caption(g, ses), align=WD_ALIGN_PARAGRAPH.CENTER, size=11, after=6)
            para("OVERALL SUCCESS RATE = ________ %", bold=True, after=14)
    buf = io.BytesIO()
    d.save(buf)
    buf.seek(0)
    return buf


def to_pdf(groups, ses, inst, dept, logo):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=1.6 * cm,
                            bottomMargin=1.6 * cm, title="Practical Coverage")
    H = ParagraphStyle("h", fontName="Times-Bold", fontSize=12, leading=15, alignment=1)
    H1 = ParagraphStyle("h1", parent=H, fontSize=14, leading=18)
    B = ParagraphStyle("b", fontName="Times-Bold", fontSize=11.5, leading=15)
    N = ParagraphStyle("n", fontName="Times-Roman", fontSize=10.5, leading=13)
    C = ParagraphStyle("c", parent=N, alignment=1)
    TH = ParagraphStyle("th", fontName="Times-Bold", fontSize=9, leading=11, alignment=1)
    dept_name = re.sub(r"^Department of\s+", "", dept or "", flags=re.I).upper()
    story = []
    for li, (level, gs) in enumerate(_by_level(groups).items()):
        if li:
            story.append(PageBreak())
        txt = [Paragraph(escape((inst or "").upper()), H1), Paragraph(f"DEPARTMENT: {escape(dept_name)}", H),
               Paragraph(f"PROGRAMME: {escape(level)}", H), Paragraph("PRACTICAL COVERAGE", H)]
        img = Image(logo, 2.2 * cm, 2.2 * cm) if logo and os.path.exists(logo) else ""
        ht = Table([[img, txt]], colWidths=[2.6 * cm, 14.4 * cm])
        ht.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
        story += [ht, Spacer(1, 10), Paragraph(f"SESSION: {escape(ses)}", B), Spacer(1, 4)]
        for j, g in enumerate(gs):
            story.append(Paragraph(f"SEMESTER: {g['semester'].upper()}" if j == 0 else
                                   f"SEMESTER: {g['semester'].upper()}, {escape(ses)}, {escape(level)}", B))
            story.append(Spacer(1, 4))
            data = [[Paragraph(h, TH) for h in HEAD]]
            for row in _cells(g):
                tot = row[1] == "TOTAL"
                data.append([Paragraph(escape(row[0]), C), Paragraph(("<b>%s</b>" if tot else "%s") % escape(row[1]), N),
                             Paragraph(escape(row[2]), C)] +
                            [Paragraph(("<b>%s</b>" if tot else "%s") % escape(v), C) for v in row[3:]])
            t = Table(data, colWidths=[1.1 * cm, 5.7 * cm, 2.2 * cm, 2.6 * cm, 2.7 * cm, 2.7 * cm], repeatRows=1)
            t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.6, colors.black),
                                   ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E7EFE9")),
                                   ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
            story += [t, Spacer(1, 6), Paragraph(escape(_caption(g, ses)), C), Spacer(1, 6),
                      Paragraph("OVERALL SUCCESS RATE = ________ %", B), Spacer(1, 16)]
    doc.build(story)
    buf.seek(0)
    return buf


def to_xlsx(groups, ses, inst, dept, logo):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    wb = Workbook()
    wb.remove(wb.active)
    thin = Side(style="thin", color="000000")
    B = Border(left=thin, right=thin, top=thin, bottom=thin)
    for level, gs in _by_level(groups).items():
        ws = wb.create_sheet(level.replace(" ", "_"))
        for i, t in enumerate([(inst or "").upper(), f"DEPARTMENT: {(dept or '').upper()}", f"PROGRAMME: {level}",
                               "PRACTICAL COVERAGE", f"SESSION: {ses}"], 1):
            ws.cell(i, 1, t).font = Font(bold=True, size=13 if i == 1 else 11)
        r = 7
        for g in gs:
            ws.cell(r, 1, f"SEMESTER: {g['semester'].upper()}").font = Font(bold=True)
            r += 1
            for i, h in enumerate(HEAD, 1):
                c = ws.cell(r, i, h)
                c.font, c.border = Font(bold=True), B
                c.fill = PatternFill("solid", fgColor="E7EFE9")
                c.alignment = Alignment(wrap_text=True, horizontal="center", vertical="center")
            ws.row_dimensions[r].height = 42
            for row in _cells(g):
                r += 1
                for i, v in enumerate(row, 1):
                    val = int(v) if v.isdigit() and i in (4, 5) else (float(v) if i == 6 and v else v)
                    c = ws.cell(r, i, val)
                    c.border = B
                    c.font = Font(bold=row[1] == "TOTAL")
                    if i != 2:
                        c.alignment = Alignment(horizontal="center")
            r += 2
            ws.cell(r, 1, _caption(g, ses))
            r += 1
            ws.cell(r, 1, "OVERALL SUCCESS RATE = ________ %").font = Font(bold=True)
            r += 3
        for col, w in zip("ABCDEF", (6, 44, 13, 15, 16, 15)):
            ws.column_dimensions[col].width = w
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf
