"""SEMESTER DETAIL RESULT SHEET (v3.7) — the official TOPS broadsheet.

One sheet = one class (ND I ... HND II), one semester, one session, one mode (Full Time / Part Time)
and one set (e.g. ND I 2023/2024 = the 2023 set). It is produced only when EVERY course of that
class and semester is approved; otherwise the remaining courses are listed.

Per student: the score and grade of each course (blank = not taken), OTHER COURSES (carry-overs
re-sat this semester with another class, e.g. "CEC101 72 AB"), PREVIOUS / PRESENT / CUMULATIVE
TNU, TCP and GPA, and the REMARK:
  PASS     no outstanding carry-over;
  FAIL     outstanding carry-over(s) (listed), cumulative GPA not below the warning GPA;
  WARNING  cumulative GPA below the warning GPA (2.00 by default — editable), with the carry-overs;
  WITHDRAWN a carry-over still not cleared after the time limit (2 years by default — editable).
A carry-over is a course whose LAST attempt is F; it is cleared when the course is later passed.
Rerunners (students of an older set re-sitting with this class) have their own sheet.
"""
import re
from datetime import datetime

SEM_I = {"First": 0, "Second": 1}
DEFAULTS = {"bs_warn_gpa": "2.00", "bs_warn_gpa_pt": "1.95", "bs_withdraw_gpa": "1.75", "bs_carry_years": "2", "bs_tnu_min": "20", "bs_tnu_max": "30"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS saved_broadsheets (
    id INTEGER PRIMARY KEY AUTOINCREMENT, session TEXT NOT NULL, semester TEXT NOT NULL, level TEXT NOT NULL,
    mode TEXT NOT NULL, who TEXT NOT NULL DEFAULT 'class', title TEXT NOT NULL DEFAULT '', students INTEGER NOT NULL DEFAULT 0,
    summary TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '', saved_by TEXT, saved_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bs_skip (
    session TEXT NOT NULL, semester TEXT NOT NULL, level TEXT NOT NULL, mode TEXT NOT NULL, code TEXT NOT NULL,
    PRIMARY KEY (session, semester, level, mode, code)
);
"""


from functools import lru_cache


@lru_cache(maxsize=4096)
def nk(code):
    return re.sub(r"\s+", "", str(code or "")).upper()


def pretty(code):
    m = re.match(r"^([A-Z]+)\s*(\d+)$", nk(code))
    return f"{m.group(1)} {m.group(2)}" if m else str(code or "")


@lru_cache(maxsize=1024)
def skey(session, semester):
    try:
        y = int(str(session)[:4])
    except ValueError:
        y = 0
    return (y, SEM_I.get(semester, 0))


def level_parts(level):
    """'HND II' -> ('HND', 2)."""
    m = re.match(r"^(HND|ND)\s+(I{1,3})$", (level or "").strip().upper())
    return (m.group(1), len(m.group(2))) if m else ("", 0)


def set_of(level, session):
    """Entry session of the regular students of a class: ND II 2024/2025 -> 2023/2024."""
    prog, n = level_parts(level)
    try:
        y = int(session[:4]) - (n - 1)
    except (ValueError, TypeError):
        return ""
    return f"{y}/{y + 1}"


def official_name(n):
    """'ADERIBIGBE WARIS ADETUNJI' / 'Aderibigbe, waris' -> 'ADERIBIGBE, Waris Adetunji' (as on the official sheet)."""
    n = " ".join(str(n or "").split())
    if not n:
        return ""
    if "," in n:
        a, b = n.split(",", 1)
    else:
        parts = n.split(" ", 1)
        if len(parts) < 2:
            return n.upper()
        a, b = parts
    b = " ".join(w[:1].upper() + w[1:].lower() if w else w for w in b.strip().split())
    b = re.sub(r"([-'])([a-z])", lambda m: m.group(1) + m.group(2).upper(), b)
    return f"{a.strip().upper()}, {b}" if b else a.strip().upper()


def wrap_codes(codes, per=3):
    return "\n".join(";".join(codes[i:i + per]) for i in range(0, len(codes), per))


def register(A):
    from flask import abort, flash, redirect, render_template, request, send_file, url_for
    import stage3
    import detailpdf
    import reportpdf
    from allocation import class_to_level

    app, db, now, log = A.app, A.db, A.now, A.log
    con = A.connect()
    con.executescript(SCHEMA)
    con.commit()
    con.close()

    def cfg(key):
        r = db().execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return r[0] if r and r[0] != "" else DEFAULTS.get(key, "")

    def set_cfg(key, value):
        db().execute("INSERT INTO settings(key, value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (key, str(value)))

    def is_editor():
        u = A.current_user()
        return bool(u) and u["role"] in ("admin", "hod", "examiner")

    # ------------------------------------------------------------ curriculum --
    def class_rows(level, semester):
        """Curriculum courses of the department's class (e.g. ND 1 Civil) for a semester."""
        rows = [dict(r) for r in db().execute("SELECT * FROM curriculum")]
        cls = sorted({r["cls"] for r in rows if class_to_level(r["cls"]) == level},
                     key=lambda c: (0 if "Civil" in c else 1, c))
        if not cls:
            return []
        return [r for r in rows if r["cls"] == cls[0] and r["semester"] == semester]

    def status_of(row, code):
        st = (row or {}).get("status") or ""
        if st in ("C", "E", "G"):
            return st
        return "G" if nk(code).startswith("GNS") else "C"

    def grad_req(prog):
        rows = [dict(r) for r in db().execute("SELECT * FROM curriculum")]
        cls = [r for r in rows if class_to_level(r["cls"]).startswith(prog + " ") and "Civil" in r["cls"]]
        calc = {"C": 0, "G": 0, "E": 0}
        for r in cls:
            calc[status_of(r, r["code"])] += r["cu"] or 0
        typed = {k: cfg(f"grad_{prog}_{k}") for k in ("C", "G", "E")}
        return {k: (int(typed[k]) if str(typed[k]).isdigit() else calc[k]) for k in calc}, calc, typed

    # --------------------------------------------------------------- results --
    def approved_rows():
        """Every approved score (one query, kept for the rest of this page):
        [{matric, name, session, semester, level, programme, code, units, total, grade, gp, absent}]"""
        from flask import g
        if getattr(g, "_approved_rows", None) is not None:
            return g._approved_rows
        out = []
        for r in db().execute(
                "SELECT sc.matric, sc.name, sc.total, sc.grade, sc.gp, sc.no_att, s.id AS sheet, s.session, s.semester,"
                " s.level, s.programme, s.course_code, s.course_title, s.units FROM scores sc JOIN sheets s"
                " ON s.id=sc.sheet_id WHERE s.status='APPROVED' ORDER BY s.id, sc.pos"):
            m = (r["matric"] or "").strip().upper()
            if not m:
                continue
            out.append({"matric": m, "name": r["name"] or "", "session": r["session"], "semester": r["semester"],
                        "level": r["level"], "programme": r["programme"] or "", "code": nk(r["course_code"]),
                        "title": r["course_title"], "units": r["units"] or 0, "sheet": r["sheet"],
                        "total": r["total"], "grade": r["grade"] or "", "gp": r["gp"],
                        "absent": r["total"] is None or bool(r["no_att"]), "no_att": bool(r["no_att"])})
        g._approved_rows = out
        return out

    def mode_match(prog_field, mode):
        return not prog_field or prog_field.lower() == mode.lower()

    def plan(session, semester, level, mode):
        """Columns and what is still missing."""
        skip = {r["code"] for r in db().execute("SELECT code FROM bs_skip WHERE session=? AND semester=? AND level=?"
                                                " AND mode=?", (session, semester, level, mode))}
        cur = {nk(r["code"]): r for r in class_rows(level, semester)}
        sheets = [dict(s) for s in db().execute(
            "SELECT s.*, u.full_name AS owner_name FROM sheets s JOIN users u ON u.id=s.owner_id"
            " WHERE s.session=? AND s.semester=? AND s.level=?" + A.sheet_scope(), (session, semester, level)) if mode_match(s["programme"], mode)]
        # v4.2: a course we teach to ANOTHER department (service course) is never a column of our class
        from allocation import is_service
        svc = {nk(r["code"]) for r in db().execute("SELECT code, cls, service FROM curriculum") if is_service(dict(r))}
        codes = list(cur) + sorted({nk(s["course_code"]) for s in sheets} - set(cur) - svc)
        cols, remaining, skipped = [], [], []
        for c in codes:
            if c in skip:
                skipped.append({"code": pretty(c), "key": c, "title": (cur.get(c) or {}).get("title", "")})
                continue
            row = cur.get(c)
            mine = [s for s in sheets if nk(s["course_code"]) == c]
            appr = [s for s in mine if s["status"] == "APPROVED"]
            # v3.9.4: totals uploaded for the broadsheet are used only where no lecturer's result is approved
            appr = [s for s in appr if s.get("source") != "bsupload"] or appr
            title = (row or {}).get("title") or (mine[0]["course_title"] if mine else "")
            units = (row or {}).get("cu")
            if units is None:
                units = appr[0]["units"] if appr else (mine[0]["units"] if mine else 0)
            col = {"code": pretty(c), "key": c, "title": title, "units": units or 0, "status": status_of(row, c),
                   "sheets": [s["id"] for s in appr]}
            if not appr:
                remaining.append({"code": pretty(c), "key": c, "title": title,
                                  "why": ("not started — no result sheet yet" if not mine else
                                          "; ".join(f"{s['owner_name']} — {A.STATUS_LABEL.get(s['status'], s['status'])}"
                                                    for s in mine))})
            cols.append(col)
        cols.sort(key=lambda c: c["key"])
        return cols, remaining, skipped

    def code_info():
        """{code key: (status, units, title)} from the curriculum (one read per page)."""
        from flask import g
        if getattr(g, "_code_info", None) is None:
            out = {}
            for r in db().execute("SELECT code, cls, status, cu, title FROM curriculum ORDER BY cls"):
                k = nk(r["code"])
                if k not in out or "Civil" in (r["cls"] or ""):
                    out[k] = (status_of(dict(r), r["code"]), r["cu"], r["title"])
            g._code_info = out
        return g._code_info

    def code_status(c):
        i = code_info().get(nk(c))
        return i[0] if i else status_of(None, c)

    def units_of(c):
        i = code_info().get(nk(c))
        if i and i[1] is not None:
            return i[1]
        r = next((x for x in approved_rows() if x["code"] == nk(c)), None)
        return (r or {}).get("units") or 0

    def cols_cache(session, semester, level, mode):
        from flask import g
        cache = g.setdefault("_cols_cache", {})
        key = (session, semester, level, mode)
        if key not in cache:
            cache[key] = [c["key"] for c in plan(session, semester, level, mode)[0]]
        return cache[key]

    def class_cols_of(m, mine, here, level, mode):
        """{semester key: [column course keys]} of the class the student sat with in each semester up to now."""
        out = {}
        by = {}
        for r in mine:
            k_ = skey(r["session"], r["semester"])
            if k_ <= here:
                by.setdefault((k_, r["session"], r["semester"]), []).append(r["level"])
        for (k_, ses, sem), lvls in by.items():
            lv = level if k_ == here else max(set(lvls), key=lvls.count)
            out[k_] = cols_cache(ses, sem, lv, mode)
        return out

    def cover_courses(cols, students):
        """Page 1 list: the class columns and every other course on the sheet, by code."""
        seen = {c["key"]: c for c in cols}
        for s_ in students:
            for o in s_["other"]:
                k = nk(o["code"])
                if k not in seen:
                    i = code_info().get(k)
                    seen[k] = {"code": pretty(k), "key": k, "title": (i[2] if i else o.get("title")) or "",
                               "status": code_status(k), "units": units_of(k)}
        return [seen[k] for k in sorted(seen)]

    def build(session, semester, level, mode, who="class"):
        cols, remaining, skipped = plan(session, semester, level, mode)
        prog, n = level_parts(level)
        entry = set_of(level, session)
        rows = approved_rows()
        reg = {r["matric"].upper(): dict(r) for r in db().execute("SELECT * FROM register")}
        col_sheets = {sid: c for c in cols for sid in c["sheets"]}
        here = skey(session, semester)
        names, members, flags = {}, set(), set()
        for r in rows:
            if r["sheet"] not in col_sheets:
                continue
            m = r["matric"]
            names[m] = names.get(m) or (reg.get(m) or {}).get("name") or r["name"]
            p, md, en = stage3.parse_matric(m)
            md = (reg.get(m) or {}).get("mode") or md or r["programme"]
            if not stage3.GOOD_MATRIC.match(m):
                flags.add(m)
            if md and md.lower() != mode.lower():
                continue
            if p and p != prog:
                continue
            if who == "class" and (not en or en == entry):
                members.add(m)
            elif who == "rerunners" and en and en < entry:
                members.add(m)
        weight = {c["key"]: c["units"] for c in cols}
        by_m = {}
        for r in rows:
            if r["matric"] in members:
                by_m.setdefault(r["matric"], []).append(r)
        # WARNING line: Full Time below 2.00, Part Time below 1.95 — as the official FT and PT sheets show (editable)
        warn = float((cfg("bs_warn_gpa_pt") if mode.lower() == "part time" else cfg("bs_warn_gpa")) or 2)
        withdraw = float(cfg("bs_withdraw_gpa") or 1.75)
        limit = int(float(cfg("bs_carry_years") or 2))
        final = n == 2 and semester == "Second"           # ND II / HND II second semester = graduation sheet
        students = []
        for m in sorted(members):
            mine = by_m.get(m, [])
            cells, other, prev, pres = {}, [], [], []
            seen = set()
            for r in sorted(mine, key=lambda r: (skey(r["session"], r["semester"]), r["sheet"])):
                k = skey(r["session"], r["semester"])
                if (k, r["code"]) in seen:
                    continue
                seen.add((k, r["code"]))
                if k == here and r["sheet"] in col_sheets:
                    cells[r["code"]] = r
                    pres.append((weight.get(r["code"], r["units"]), r))
                elif k == here:
                    other.append(r)
                    pres.append((r["units"], r))
                elif k < here:
                    prev.append((r["units"], r))

            def tot(lst):            # GPA rounded half up like the official sheet
                tnu = sum(u for u, r in lst if not r["absent"] and r["gp"] is not None)
                tcp = sum(u * (r["gp"] or 0) for u, r in lst if not r["absent"] and r["gp"] is not None)
                return tnu, round(tcp, 4), (detailpdf.half_up(tcp / tnu, 2) if tnu else 0.0)
            P, N = tot(prev), tot(pres)
            C = (P[0] + N[0], round(P[1] + N[1], 4),
                 detailpdf.half_up((P[1] + N[1]) / (P[0] + N[0]), 2) if P[0] + N[0] else 0.0)
            # v4.0 — outstanding courses exactly as the official sheet works them out:
            #   * a course whose LAST attempt is F (or ABS) is owed, whatever its status;
            #   * a CORE course of the student's own class columns that was NOT registered in that semester
            #     is owed too (an elective that was not registered is not);
            #   * either is cleared when the course is later passed.
            events = {}
            for r in sorted([r for r in mine if skey(r["session"], r["semester"]) <= here],
                            key=lambda r: (skey(r["session"], r["semester"]), r["sheet"])):
                events.setdefault(r["code"], []).append((skey(r["session"], r["semester"]),
                                                         "F" if (r["absent"] or r["grade"] == "F") else "P", r["sheet"]))
            for k_, cset in class_cols_of(m, mine, here, level, mode).items():
                took = {r["code"] for r in mine if skey(r["session"], r["semester"]) == k_}
                for j, c in enumerate(cset):
                    if c not in took and code_status(c) == "C":
                        events.setdefault(c, []).append((k_, "U", j))
            owed, first_f = {}, {}
            for c, ev in events.items():
                ev.sort(key=lambda e: (e[0], 0 if e[1] == "U" else 1))
                k_, kind, pos = ev[-1]
                if kind != "P":
                    owed[c] = (k_, kind, pos)
                    first_f[c] = next(e[0] for e in ev if e[1] != "P")
            outstanding = sorted(owed, key=lambda c: (0 if code_status(c) == "C" else 1, -owed[c][0][0], -owed[c][0][1],
                                                      0 if owed[c][1] == "F" else 1, owed[c][2], c))
            expired = [c for c in outstanding if here[0] - first_f.get(c, here)[0] > limit]
            cg = C[2] if C[0] else 0.0
            if final:                                         # GRADUATION DETAIL RESULT SHEET
                core = [c for c in outstanding if code_status(c) == "C"]
                if core:
                    remark = f"Core-{sum(units_of(c) for c in core)};"
                    cat = "RERUNNER"
                else:
                    cat = remark = A.class_of_gpa(cg).upper() if cg >= 2.0 else "FAIL"
                    outstanding = [] if cg >= 2.0 else outstanding
            elif expired:
                remark = cat = "WITHDRAWN"
            elif semester == "Second" and C[0] and cg < withdraw:
                remark = cat = "WITHDRAWN"
            elif semester == "First" and C[0] and cg < warn:
                remark = cat = "WARNING"
            elif outstanding:
                remark = cat = "FAIL"
            else:
                remark = cat = "PASS"
            reg_units = sum(weight.get(c, 0) for c in cells) + sum(r["units"] or 0 for r in other)
            students.append({"matric": m, "name": official_name(names.get(m, "")), "cells": cells, "reg_units": reg_units,
                             "other": [{"code": pretty(r["code"]), "score": r["total"], "grade": r["grade"],
                                        "title": r["title"]} for r in other
                                       if not r["absent"]],
                             "prev": P, "pres": N, "cum": C, "remark": remark, "cat": cat,
                             "codes": [c for c in outstanding], "flag": m in flags})
        lo, hi = int(float(cfg("bs_tnu_min") or 20)), int(float(cfg("bs_tnu_max") or 30))
        limits = [s_ for s_ in students if not (lo <= s_["reg_units"] <= hi)]
        stats = []
        for c in cols:                                   # course statistics (this class only)
            rs = [s_["cells"][c["key"]] for s_ in students if c["key"] in s_["cells"]]
            sc = [r["total"] for r in rs if not r["absent"]]
            stats.append({"code": c["code"], "title": c["title"], "units": c["units"], "reg": len(rs),
                          "sat": len(sc), "abs": len(rs) - len(sc), "hi": max(sc) if sc else None,
                          "lo": min(sc) if sc else None, "avg": round(sum(sc) / len(sc), 1) if sc else None,
                          "pass": sum(1 for x in sc if x >= 40), "fail": sum(1 for x in sc if x < 40),
                          "rate": round(100 * sum(1 for x in sc if x >= 40) / len(sc)) if sc else 0})
        summ = {"PASS": 0, "FAIL": 0, "WARNING": 0, "WITHDRAWN": 0}
        if final:
            summ = {"DISTINCTION": 0, "UPPER CREDIT": 0, "LOWER CREDIT": 0, "PASS": 0, "RERUNNER": 0, "FAIL": 0}
        for s in students:
            summ[s["cat"]] = summ.get(s["cat"], 0) + 1
        summ["TOTAL"] = len(students)
        grad, calc, typed = grad_req(prog) if prog else ({}, {}, {})
        return {"session": session, "semester": semester, "level": level, "mode": mode, "who": who,
                "prog": prog, "n": n, "entry": entry, "cols": cols, "remaining": remaining, "skipped": skipped,
                "students": students, "summary": summ, "grad": grad, "grad_calc": calc, "grad_typed": typed,
                "warn": warn, "withdraw": withdraw, "final": final, "cover": cover_courses(cols, students),
                "limit": limit, "stats": stats, "limits": limits, "tnu_lo": lo, "tnu_hi": hi}

    A.detail_build = build
    A.detail_approved_rows = approved_rows
    A.detail_grad_req = grad_req
    A.detail_status_of = status_of

    def doc_info(d):
        prog_name = {"ND": "ND", "HND": "HND"}.get(d["prog"], d["prog"])
        pt = "-PT" if d["mode"].lower() == "part time" else ""          # ND-PT(Civil Engineering), ND-PT 1
        dept = A.setting("department") or "Department of Civil Engineering"
        short = re.sub(r"(?i)^department\s+of\s+", "", dept).strip()
        school = re.sub(r"(?i)^school\s+of\s+", "", A.setting("faculty") or "Engineering").strip()
        return {"inst": (A.setting("institution") or "").upper(), "school": school, "dept": short,
                "programme": f"{prog_name}{pt}({short})",
                "title": ("GRADUATION" if d.get("final") else "SEMESTER") + " DETAIL RESULT SHEET." +
                         (" (RERUNNERS)" if d["who"] == "rerunners" else ""),
                "line": f"{d['session']}, {d['semester'].upper()} SEMESTER {d['prog']}{pt} {d['n']}",
                "final": d.get("final"),
                "printed": datetime.now().strftime("%d/%m/%Y %I:%M %p"), "logo": A.logo_file(),
                "scale": A.GRADE_SCALE, "ab": cfg(ab_key(d)),
                "sig": {"hod": cfg("sig_hod"), "dean": cfg("sig_dean"), "rector": cfg("sig_rector")}}

    def ab_key(d):
        return f"ab|{d['session']}|{d['semester']}|{d['level']}|{d['mode']}|{d['who']}"

    A.detail_doc_info = doc_info
    A.detail_set_of = set_of
    A.detail_cfg = cfg

    # ---------------------------------------------------------------- pages ---
    def pick():
        a = request.values
        ses = sorted({r[0] for r in db().execute("SELECT DISTINCT session FROM sheets")}, reverse=True)
        session = a.get("session") or (ses[0] if ses else "")
        semester = a.get("semester") if a.get("semester") in SEM_I else "First"
        level = a.get("level") if a.get("level") in A.LEVELS else "ND I"
        mode = a.get("mode") if a.get("mode") in ("Full Time", "Part Time") else "Full Time"
        who = "rerunners" if a.get("who") == "rerunners" else "class"
        return session, semester, level, mode, who, ses

    @app.route("/broadsheet/detail", methods=["GET", "POST"])
    @A.login_required
    def detail_sheet():
        session, semester, level, mode, who, ses = pick()
        if request.method == "POST":
            if not is_editor():
                abort(403)
            f = request.form
            act = f.get("action")
            if act == "skip":
                db().execute("INSERT OR IGNORE INTO bs_skip VALUES(?,?,?,?,?)", (session, semester, level, mode, f.get("code")))
                flash(f"{pretty(f.get('code'))} marked NOT OFFERED for this class this semester.", "warn")
            elif act == "unskip":
                db().execute("DELETE FROM bs_skip WHERE session=? AND semester=? AND level=? AND mode=? AND code=?",
                             (session, semester, level, mode, f.get("code")))
                flash(f"{pretty(f.get('code'))} is required again.", "ok")
            elif act == "ab":
                set_cfg(ab_key({"session": session, "semester": semester, "level": level, "mode": mode, "who": who}),
                        " ".join((f.get("ab") or "").split()).upper())
                flash("AB Paper No saved — it prints on every page.", "ok")
            elif act == "rules":
                try:
                    w = float(f.get("warn") or 2)
                    y = int(f.get("years") or 2)
                    set_cfg("bs_warn_gpa", f"{w:.2f}")
                    set_cfg("bs_carry_years", str(max(1, y)))
                    set_cfg("bs_withdraw_gpa", f"{float(f.get('withdraw') or 1.75):.2f}")
                    set_cfg("bs_warn_gpa_pt", f"{float(f.get('warn_pt') or 1.95):.2f}")
                    set_cfg("bs_tnu_min", str(int(float(f.get("tnu_min") or 20))))
                    set_cfg("bs_tnu_max", str(int(float(f.get("tnu_max") or 30))))
                    for k in ("hod", "dean", "rector"):
                        set_cfg(f"sig_{k}", " ".join((f.get(f"sig_{k}") or "").split()))
                    for prog in ("ND", "HND"):
                        for k in ("C", "G", "E"):
                            v = (f.get(f"g_{prog}_{k}") or "").strip()
                            set_cfg(f"grad_{prog}_{k}", v if v.isdigit() else "")
                    flash("Rules saved.", "ok")
                except ValueError:
                    flash("Give numbers for the warning GPA and the years.", "error")
            log("detail sheet " + (act or ""), detail=f"{level} {mode} {semester} {session}")
            db().commit()
            return redirect(url_for("detail_sheet", session=session, semester=semester, level=level, mode=mode, who=who))
        d = build(session, semester, level, mode, who) if session else None
        grads = {p: grad_req(p) for p in ("ND", "HND")}
        return render_template("detail_sheet.html", d=d, summ_items=detailpdf.summary_items(d) if d else [], sessions=ses, sel={"session": session, "semester": semester,
                               "level": level, "mode": mode, "who": who}, levels=A.LEVELS, editor=is_editor(),
                               grads=grads, warn=cfg("bs_warn_gpa"), years=cfg("bs_carry_years"), withdraw=cfg("bs_withdraw_gpa"), warn_pt=cfg("bs_warn_gpa_pt"),
                               tnu_min=cfg("bs_tnu_min"), tnu_max=cfg("bs_tnu_max"),
                               sig={k: cfg(f"sig_{k}") for k in ("hod", "dean", "rector")},
                               ab=cfg(ab_key({"session": session, "semester": semester, "level": level, "mode": mode,
                                              "who": who})))

    # ---------------------------------------------------- v4.0: saved broadsheets ----
    import os as _os
    import shutil as _sh
    SAVED_DIR = A.DeptPath("saved_broadsheets")
    _os.makedirs(SAVED_DIR, exist_ok=True)
    KINDS = (("detail", "Detail"), ("summary", "Summary"), ("stats", "Course statistics"))

    def render_kind(d, info, kind, fmt):
        if kind == "summary":
            return reportpdf.build(fmt, summary_doc(d, info))
        if kind == "stats":
            return reportpdf.build(fmt, stats_doc(d, info))
        return {"pdf": detailpdf.build_pdf, "docx": detailpdf.build_docx, "xlsx": detailpdf.build_xlsx}[fmt](d, info)

    def file_tag(d):
        return f"{d['prog']}{d['n']}_{'FT' if d['mode'] == 'Full Time' else 'PT'}_{'1st' if d['semester'] == 'First' else '2nd'}" \
               f"_{d['entry'][2:4]}set" + ("_RERUNNERS" if d["who"] == "rerunners" else "")

    def saved_list():
        out = []
        for r in db().execute("SELECT * FROM saved_broadsheets ORDER BY id DESC"):
            folder = _os.path.join(SAVED_DIR, str(r["id"]))
            files = sorted(_os.listdir(folder)) if _os.path.isdir(folder) else []
            out.append(dict(r, files=files, size=sum(_os.path.getsize(_os.path.join(folder, x)) for x in files)))
        return out

    @app.route("/broadsheet/detail/save", methods=["POST"])
    @A.login_required
    def detail_save():
        """Keep the sheet as it is now — Detail, Summary and Course Statistics, each in PDF, Word and Excel."""
        if not is_editor():
            abort(403)
        session, semester, level, mode, who, _ = pick()
        back = redirect(url_for("detail_sheet", session=session, semester=semester, level=level, mode=mode, who=who))
        d = build(session, semester, level, mode, who)
        if d["remaining"] or not d["students"]:
            flash("Only a ready sheet (every course approved, with students) can be saved.", "error")
            return back
        info = doc_info(d)
        u = A.current_user()
        title = f"{info['title'].rstrip('.')} — {level} {mode}, {semester} Semester {session}"
        sid = db().execute("INSERT INTO saved_broadsheets(session, semester, level, mode, who, title, students, summary, note,"
                           " saved_by, saved_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                           (session, semester, level, mode, who, title, len(d["students"]),
                            " · ".join(f"{k.replace('No ', '').rstrip(':')} {v}" for k, v in detailpdf.summary_items(d)),
                            " ".join((request.form.get("note") or "").split())[:200], u["full_name"], A.now())).lastrowid
        folder = _os.path.join(SAVED_DIR, str(sid))
        _os.makedirs(folder, exist_ok=True)
        tag = file_tag(d)
        try:
            for kind, _lab in KINDS:
                for fmt in ("pdf", "docx", "xlsx"):
                    buf = render_kind(d, info, kind, fmt)
                    name = tag + {"summary": "_SUMMARY", "stats": "_COURSE_STATISTICS"}.get(kind, "") + "." + fmt
                    with open(_os.path.join(folder, name), "wb") as fh:
                        fh.write(buf.read())
        except Exception as exc:                            # noqa: BLE001
            _sh.rmtree(folder, ignore_errors=True)
            db().execute("DELETE FROM saved_broadsheets WHERE id=?", (sid,))
            db().commit()
            flash(f"Could not save: {exc}", "error")
            return back
        log("broadsheet saved", detail=title)
        db().commit()
        flash(f"💾 Saved: {title} — Detail, Summary and Course Statistics in PDF, Word and Excel. Find it under "
              "“Saved broadsheets” below.", "ok")
        return back

    @app.route("/broadsheet/saved/<int:sid>/<path:name>")
    @A.login_required
    def detail_saved_file(sid, name):
        folder = _os.path.join(SAVED_DIR, str(sid))
        p = _os.path.join(folder, _os.path.basename(name))
        if not _os.path.isfile(p):
            abort(404)
        ext = p.rsplit(".", 1)[-1]
        return send_file(p, as_attachment=True, download_name=_os.path.basename(p), mimetype=A.MIME.get(ext))

    @app.route("/broadsheet/saved/<int:sid>/delete", methods=["POST"])
    @A.login_required
    def detail_saved_delete(sid):
        if not is_editor():
            abort(403)
        r = db().execute("SELECT title FROM saved_broadsheets WHERE id=?", (sid,)).fetchone()
        _sh.rmtree(_os.path.join(SAVED_DIR, str(sid)), ignore_errors=True)
        db().execute("DELETE FROM saved_broadsheets WHERE id=?", (sid,))
        log("saved broadsheet deleted", detail=r["title"] if r else str(sid))
        db().commit()
        flash("🗑 Saved broadsheet deleted." if r else "Already deleted.", "ok")
        return redirect(request.form.get("back") or url_for("detail_sheet"))

    app.add_template_global(saved_list, "saved_broadsheets")

    @app.route("/broadsheet/detail.<fmt>")
    @A.login_required
    def detail_export(fmt):
        if fmt not in ("pdf", "docx", "xlsx"):
            abort(404)
        session, semester, level, mode, who, _ = pick()
        d = build(session, semester, level, mode, who)
        if d["remaining"]:
            flash("Not all the courses are approved yet — the detail result sheet cannot be produced.", "error")
            return redirect(url_for("detail_sheet", session=session, semester=semester, level=level, mode=mode, who=who))
        if not d["students"]:
            flash("No students for this class, mode and set.", "warn")
            return redirect(url_for("detail_sheet", session=session, semester=semester, level=level, mode=mode, who=who))
        info = doc_info(d)
        kind = request.args.get("kind") or "detail"
        if kind == "summary":
            buf = reportpdf.build(fmt, summary_doc(d, info))
        elif kind == "stats":
            buf = reportpdf.build(fmt, stats_doc(d, info))
        else:
            buf = {"pdf": detailpdf.build_pdf, "docx": detailpdf.build_docx, "xlsx": detailpdf.build_xlsx}[fmt](d, info)
        log(f"{kind} sheet export", detail=f"{level} {mode} {semester} {session} {fmt}")
        db().commit()
        tag = f"{d['prog']}{d['n']}_{'FT' if mode == 'Full Time' else 'PT'}_{'1st' if semester == 'First' else '2nd'}" \
              f"_{d['entry'][2:4]}set" + ("_RERUNNERS" if who == "rerunners" else "") + \
              {"summary": "_SUMMARY", "stats": "_COURSE_STATISTICS"}.get(kind, "")
        return send_file(buf, as_attachment=True, mimetype=A.MIME[fmt], download_name=f"{tag}.{fmt}")


def summary_doc(d, info):
    """SEMESTER SUMMARY RESULT SHEET: PASS LIST and FAIL LIST with PREVIOUS / PRESENT / CUMMULATIVE."""
    import detailpdf as D
    head = [["S/No", "MATRIC NOS", "FULL NAMES", "PREVIOUS", "", "", "PRESENT", "", "", "CUMMULATIVE", "", ""],
            ["", "", "", "TNU", "TCP", "GPA", "TNU", "TCP", "GPA", "TNU", "TCP", "GPA"]]
    spans = [(0, 0, 0, 1), (1, 0, 1, 1), (2, 0, 2, 1), (3, 0, 5, 0), (6, 0, 8, 0), (9, 0, 11, 0)]

    def nums(s):
        out = []
        for t in (s["prev"], s["pres"], s["cum"]):
            out += [str(t[0]), D._num(t[1], 1), D._gpa(t)]
        return out
    good = ("PASS", "LOWER CREDIT", "UPPER CREDIT", "DISTINCTION")
    passed = [s for s in d["students"] if s.get("cat", s["remark"]) in good]
    failed = [s for s in d["students"] if s.get("cat", s["remark"]) not in good]
    if d.get("final"):
        ph = [h + (["CLASS"] if i == 0 else [""]) for i, h in enumerate(head)]
        pass_block = {"heading": "GRADUATING LIST", "head": ph, "spans": spans + [(12, 0, 12, 1)],
                      "widths": [4, 10, 22] + [5, 6, 5] * 3 + [12], "left": {1, 2},
                      "rows": [[i, s["matric"], s["name"]] + nums(s) + [s["remark"]] for i, s in enumerate(passed, 1)]}
    else:
        pass_block = {"heading": "PASS LIST", "head": head, "spans": spans, "widths": [4, 10, 26] + [5, 6, 5] * 3,
                      "left": {1, 2}, "rows": [[i, s["matric"], s["name"]] + nums(s) for i, s in enumerate(passed, 1)]}
    blocks = [pass_block,
              {"heading": "RERUNNER LIST" if d.get("final") else "FAIL LIST", "head": [h + (["REMARKS"] if i == 0 else [""]) for i, h in enumerate(head)],
               "spans": spans + [(12, 0, 12, 1)], "widths": [4, 10, 22] + [5, 6, 5] * 3 + [16],
               "left": {1, 2, 12},
               "rows": [[i, s["matric"], s["name"]] + nums(s) +
                        [s["remark"] + ("\n" + "\n".join(D._wrap(";".join(s["codes"]))) if s["codes"] else "")]
                        for i, s in enumerate(failed, 1)]},
              {"heading": "SUMMARY", "kv": [(k.rstrip(":"), v) for k, v in D.summary_items(d)], "width": 220}]
    return {"info": info, "title": ("GRADUATION" if d.get("final") else "SEMESTER") + " SUMMARY RESULT SHEET." +
                                   (" (RERUNNERS)" if d["who"] == "rerunners" else ""),
            "line": info["line"], "orient": "portrait", "blocks": blocks, "sheet": "Summary Result Sheet"}


def stats_doc(d, info):
    rows = [[i, c["code"], c["title"], c["units"], c["reg"], c["sat"], c["abs"],
             "" if c["hi"] is None else f"{c['hi']:g}", "" if c["lo"] is None else f"{c['lo']:g}",
             "" if c["avg"] is None else f"{c['avg']:.1f}", c["pass"], c["fail"], f"{c['rate']}%"]
            for i, c in enumerate(d["stats"], 1)]
    return {"info": info, "title": "COURSE STATISTICS.", "line": info["line"], "orient": "landscape",
            "sheet": "Course statistics",
            "blocks": [{"head": [["S/No", "CODE", "COURSE TITLE", "Units", "Registered", "Sat", "Absent", "Highest",
                                  "Lowest", "Average", "Passed", "Failed", "Pass rate"]],
                        "widths": [4, 8, 30, 5, 8, 5, 6, 7, 7, 7, 6, 6, 7], "left": {2}, "rows": rows}]}
