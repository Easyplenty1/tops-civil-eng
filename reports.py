"""REPORTS (v3.8) — from the approved results, the same rules as the Detail Result Sheet.

  Grand Result     every student of a set (ND / HND, Full Time / Part Time, entry session) across the four
                   semesters: each semester's TNU / TCP / GPA, the cumulative, carry-overs, classification and
                   the graduation check (Core / GNS / Electives units passed against the requirement).
  Honours List     the same students grouped UPPER CREDIT / LOWER CREDIT / PASS / RERUNNER (no Distinction).
  Senate Report    totals, pass rate, withdrawals, classification spread, carry-over statistics.
  Transcript       one student's full record, semester by semester, signed by H.O.D, Dean and Rector (dated).
  Carry-over       per class and semester: every carry-over with when it was failed and when it is due
  Register         ("resit due in"), students past the time limit to CONFIRM as WITHDRAWN, and FINALISE.
"""
import re
from datetime import datetime

from grading import class_of_gpa

SCHEMA = """
CREATE TABLE IF NOT EXISTS withdrawn (
    matric TEXT PRIMARY KEY, session TEXT NOT NULL, semester TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '',
    at TEXT NOT NULL, by_user INTEGER
);
CREATE TABLE IF NOT EXISTS bs_final (
    session TEXT NOT NULL, semester TEXT NOT NULL, level TEXT NOT NULL, mode TEXT NOT NULL,
    at TEXT NOT NULL, by_user INTEGER, students INTEGER, carry INTEGER,
    PRIMARY KEY (session, semester, level, mode)
);
"""
CLASS_ORDER = ["UPPER CREDIT", "LOWER CREDIT", "PASS", "RERUNNER", "BELOW PASS", "WITHDRAWN"]


def next_session(s):
    y = int(s[:4])
    return f"{y + 1}/{y + 2}"


def resit_due(level, semester, session):
    """The department's rule: re-sit with the class that has the same semester number."""
    m = re.match(r"^(HND|ND)\s+(I{1,2})$", level or "")
    if not m:
        return ""
    prog, n = m.group(1), len(m.group(2))
    try:
        nxt = next_session(session)
    except ValueError:
        return ""
    if n == 1:
        return f"{prog} II {semester} Semester, {nxt}"
    if semester == "First":
        return f"{prog} II Second Semester, {session}"
    return f"{prog} II Second Semester, {nxt} (RERUNNER)"


def register(A):
    from flask import abort, flash, redirect, render_template, request, send_file, url_for
    import detailsheet as DS
    import detailpdf as D
    import reportpdf
    import stage3

    app, db, now, log = A.app, A.db, A.now, A.log
    con = A.connect()
    con.executescript(SCHEMA)
    con.commit()
    con.close()

    def is_editor():
        u = A.current_user()
        return bool(u) and u["role"] in ("admin", "hod", "examiner")

    def sessions():
        return sorted({r[0] for r in db().execute("SELECT DISTINCT session FROM sheets")}, reverse=True)

    def sets():
        out = set()
        for s in sessions():
            out.add(s)
            try:
                y = int(s[:4])
                out.add(f"{y - 1}/{y}")
            except ValueError:
                pass
        return sorted(out, reverse=True)

    def info_for(prog, mode, title, line, ab=""):
        dept = A.setting("department") or "Department of Civil Engineering"
        short = re.sub(r"(?i)^department\s+of\s+", "", dept).strip()
        cfg = A.detail_cfg
        return {"inst": (A.setting("institution") or "").upper(),
                "school": re.sub(r"(?i)^school\s+of\s+", "", A.setting("faculty") or "Engineering").strip(),
                "dept": short, "programme": f"{prog}({short})" + (" — PART TIME" if mode == "Part Time" else ""),
                "printed": datetime.now().strftime("%d/%m/%Y %I:%M %p"), "logo": A.logo_file(), "ab": ab,
                "sig": {"hod": cfg("sig_hod"), "dean": cfg("sig_dean"), "rector": cfg("sig_rector")}}

    # ------------------------------------------------------------ grand ------
    def classify(cgpa, codes, remark, final_done):
        if remark == "WITHDRAWN":
            return "WITHDRAWN"
        if codes:
            return "RERUNNER" if final_done else "CARRY-OVER"
        c = class_of_gpa(cgpa).upper()
        return "BELOW PASS" if c.startswith("FAIL") else c

    def prog_curriculum(prog):
        from flask import g
        key = "_cur_" + prog
        if getattr(g, key, None) is None:
            from allocation import class_to_level
            cur = {}
            for r in db().execute("SELECT * FROM curriculum"):
                if class_to_level(r["cls"]).startswith(prog + " "):
                    cur.setdefault(DS.nk(r["code"]), dict(r))
            setattr(g, key, cur)
        return getattr(g, key)

    def passed_units(rows, prog):
        """Units passed by status (C / G / E) — the LAST attempt of each course passed."""
        cur = prog_curriculum(prog)
        last = {}
        for r in sorted(rows, key=lambda r: DS.skey(r["session"], r["semester"])):
            last[r["code"]] = r
        out = {"C": 0, "G": 0, "E": 0}
        for code, r in last.items():
            if r["absent"] or r["grade"] in ("F", ""):
                continue
            row = cur.get(code)
            out[A.detail_status_of(row, code)] += (row or {}).get("cu") if row and row.get("cu") is not None else (r["units"] or 0)
        return out

    def grand(prog, mode, entry):
        y = int(entry[:4])
        s1, s2 = entry, f"{y + 1}/{y + 2}"
        plan = [(s1, "First", f"{prog} I"), (s1, "Second", f"{prog} I"), (s2, "First", f"{prog} II"),
                (s2, "Second", f"{prog} II")]
        sems, studs = [], {}
        for ses, sem, lv in plan:
            d = A.detail_build(ses, sem, lv, mode, "class")
            sems.append({"session": ses, "semester": sem, "level": lv, "ready": not d["remaining"],
                         "remaining": len(d["remaining"]), "n": len(d["students"]), "summary": d["summary"],
                         "stats": d["stats"]})
            for s in d["students"]:
                st = studs.setdefault(s["matric"], {"matric": s["matric"], "name": s["name"], "per": {}})
                st["name"] = st["name"] or s["name"]
                st["per"][len(sems) - 1] = s
        grad, calc, typed = A.detail_grad_req(prog)
        all_rows = {}
        for r in A.detail_approved_rows():
            if r["matric"] in studs:
                all_rows.setdefault(r["matric"], []).append(r)
        wd = {r["matric"]: dict(r) for r in db().execute("SELECT * FROM withdrawn")}
        final_done = sems[3]["ready"] and sems[3]["n"] > 0
        out = []
        for m in sorted(studs):
            st = studs[m]
            last = st["per"][max(st["per"])]
            cg = last["cum"]
            pu = passed_units(all_rows.get(m, []), prog)
            short = [f"{lab} {grad[k] - pu[k]}" for k, lab in (("C", "Core"), ("G", "GNS"), ("E", "Elective"))
                     if grad.get(k) and pu[k] < grad[k]]
            remark = "WITHDRAWN" if m in wd else last["remark"]
            cls = classify(cg[2], last["codes"], remark, final_done and 3 in st["per"])
            out.append({"matric": m, "name": st["name"], "per": st["per"], "cum": cg, "codes": last["codes"],
                        "remark": remark, "cls": cls, "units": pu, "short": short,
                        "eligible": not short and not last["codes"] and remark != "WITHDRAWN"})
        return {"prog": prog, "mode": mode, "entry": entry, "sems": sems, "students": out, "grad": grad,
                "final_done": final_done}

    def grand_doc(g, kind):
        info = info_for(g["prog"], g["mode"], "", "")
        line = f"{g['entry'][:4]} SET — {g['prog']} {g['mode'].upper()}"
        if kind == "honours":
            blocks = []
            for c in CLASS_ORDER + ["CARRY-OVER"]:
                lst = sorted([s for s in g["students"] if s["cls"] == c], key=lambda s: -s["cum"][2])
                if not lst:
                    continue
                blocks.append({"heading": f"{c} ({len(lst)})", "head": [["S/No", "MATRIC NO", "FULL NAMES", "TNU", "TCP",
                                                                          "CGPA", "OUTSTANDING / REMARK"]],
                               "widths": [5, 12, 32, 6, 8, 7, 30], "left": {1, 2, 6},
                               "rows": [[i, s["matric"], s["name"], s["cum"][0], D._num(s["cum"][1], 1), f"{s['cum'][2]:.2f}",
                                         ";".join(s["codes"]) or ("Eligible to graduate" if s["eligible"] else
                                                                   ("Short: " + ", ".join(s["short"]) if s["short"] else ""))]
                                        for i, s in enumerate(lst, 1)]})
            counts = [(c.title(), sum(1 for s in g["students"] if s["cls"] == c)) for c in CLASS_ORDER + ["CARRY-OVER"]]
            blocks.append({"heading": "SUMMARY", "kv": [x for x in counts if x[1]] + [("TOTAL", len(g["students"]))]})
            return {"info": info, "title": "HONOURS / CLASSIFICATION LIST.", "line": line, "orient": "portrait",
                    "blocks": blocks, "sheet": "Honours list"}
        if kind == "senate":
            n = len(g["students"])
            pc = lambda k: f"{k} ({round(100 * k / n) if n else 0}%)"
            clean = sum(1 for s in g["students"] if not s["codes"] and s["remark"] != "WITHDRAWN")
            wdn = sum(1 for s in g["students"] if s["remark"] == "WITHDRAWN")
            kv = [("Students", n), ("No carry-over", pc(clean)), ("With carry-over(s)", pc(sum(1 for s in g["students"] if s["codes"]))),
                  ("Withdrawn", pc(wdn)), ("Eligible to graduate" if g["final_done"] else "On course so far",
                                           pc(sum(1 for s in g["students"] if s["eligible"])))]
            dist = [[c.title(), sum(1 for s in g["students"] if s["cls"] == c),
                     f"{round(100 * sum(1 for s in g['students'] if s['cls'] == c) / n) if n else 0}%"]
                    for c in CLASS_ORDER + ["CARRY-OVER"]]
            semrows = []
            for i, se in enumerate(g["sems"]):
                gp = [s["per"][i]["pres"][2] for s in g["students"] if i in s["per"] and s["per"][i]["pres"][0]]
                sm = se["summary"]
                semrows.append([f"{se['level']} {se['semester']}", se["session"], se["n"], sm.get("PASS", 0), sm.get("FAIL", 0),
                                sm.get("WARNING", 0), sm.get("WITHDRAWN", 0),
                                f"{sum(gp) / len(gp):.2f}" if gp else "—", "complete" if se["ready"] else f"{se['remaining']} course(s) pending"])
            fails = {}
            for se in g["sems"]:
                for c in se["stats"]:
                    fails[(c["code"], c["title"], se["level"] + " " + se["semester"])] = (c["fail"], c["abs"], c["reg"], c["rate"])
            worst = sorted(fails.items(), key=lambda kv: -kv[1][0])[:12]
            blocks = [{"heading": "OVERVIEW", "kv": kv, "width": 300},
                      {"heading": "CLASSIFICATION", "head": [["Class", "Students", "%"]], "widths": [20, 8, 8], "left": {0},
                       "rows": dist, "scale": .55},
                      {"heading": "SEMESTER BY SEMESTER", "head": [["Semester", "Session", "Students", "Pass", "Fail",
                                                                     "Warned", "Withdrawn", "Average GPA", "Status"]],
                       "widths": [14, 10, 8, 7, 7, 7, 8, 9, 18], "left": {0, 8}, "rows": semrows},
                      {"heading": "COURSES WITH THE MOST FAILURES", "head": [["Course", "Title", "Semester", "Failed",
                                                                               "Absent", "Registered", "Pass rate"]],
                       "widths": [8, 30, 14, 7, 7, 9, 8], "left": {1, 2},
                       "rows": [[k[0], k[1], k[2], v[0], v[1], v[2], f"{v[3]}%"] for k, v in worst if v[0]]}]
            return {"info": info, "title": "SENATE / ACADEMIC BOARD REPORT.", "line": line, "orient": "portrait",
                    "blocks": blocks, "sheet": "Senate report"}
        head0 = ["S/No", "MATRIC NO", "FULL NAMES"]
        head1 = ["", "", ""]
        spans = [(0, 0, 0, 1), (1, 0, 1, 1), (2, 0, 2, 1)]
        for i, se in enumerate(g["sems"]):
            c = 3 + 3 * i
            head0 += [f"{se['level']} {se['semester'][:3].upper()} {se['session']}", "", ""]
            head1 += ["TNU", "TCP", "GPA"]
            spans.append((c, 0, c + 2, 0))
        c = 3 + 12
        head0 += ["CUMULATIVE", "", "", "CARRY-OVERS", "CLASSIFICATION", "GRADUATION"]
        head1 += ["TNU", "TCP", "CGPA", "", "", ""]
        spans += [(c, 0, c + 2, 0), (c + 3, 0, c + 3, 1), (c + 4, 0, c + 4, 1), (c + 5, 0, c + 5, 1)]
        rows = []
        for i, s in enumerate(g["students"], 1):
            r = [i, s["matric"], s["name"]]
            for k in range(4):
                p = s["per"].get(k)
                r += [p["pres"][0], D._num(p["pres"][1], 1), D._gpa(p["pres"])] if p else ["", "", ""]
            r += [s["cum"][0], D._num(s["cum"][1], 1), f"{s['cum'][2]:.2f}", "\n".join(D._wrap(";".join(s["codes"]))),
                  s["cls"], "ELIGIBLE" if s["eligible"] else ("Short: " + ", ".join(s["short"]) if s["short"] else "—")]
            rows.append(r)
        return {"info": info, "title": "GRAND RESULT — ALL SEMESTERS.", "line": line, "orient": "official",
                "sheet": "Grand result",
                "blocks": [{"head": [head0, head1], "spans": spans, "widths": [3, 9, 20] + [3.5, 4.5, 4] * 5 + [12, 10, 12],
                            "left": {1, 2, 18}, "rows": rows, "size": 7.4},
                           {"text": f"<b>GRADUATION REQ.</b> Core {g['grad'].get('C', '')} · GNS {g['grad'].get('G', '')} · "
                                    f"Electives {g['grad'].get('E', '')} units.  Semesters: " + "; ".join(
                                        f"{se['level']} {se['semester']} {se['session']} — "
                                        + ("complete" if se["ready"] else f"{se['remaining']} course(s) not yet approved")
                                        for se in g["sems"]), "size": 8}]}

    # ---------------------------------------------------------- transcript ---
    def transcript(matric):
        m = matric.strip().upper()
        rows = [r for r in A.detail_approved_rows() if r["matric"] == m]
        if not rows:
            return None
        reg = db().execute("SELECT * FROM register WHERE upper(matric)=?", (m,)).fetchone()
        name = (reg["name"] if reg and reg["name"] else "") or next((r["name"] for r in rows if r["name"]), "")
        prog, mode, entry = stage3.parse_matric(m)
        groups = {}
        for r in rows:                                   # one block per semester (a resit with a lower class included)
            groups.setdefault((DS.skey(r["session"], r["semester"]), r["session"], r["semester"]), []).append(r)
        terms, ct, cp = [], 0, 0.0
        last = {}
        for key in sorted(groups):
            _k, ses, sem = key
            lst = sorted(groups[key], key=lambda r: r["code"])
            lvls = [r["level"] for r in lst]
            lv = max(set(lvls), key=lambda v: (lvls.count(v), v))
            tnu = sum(r["units"] for r in lst if not r["absent"] and r["gp"] is not None)
            tcp = sum(r["units"] * (r["gp"] or 0) for r in lst if not r["absent"] and r["gp"] is not None)
            ct, cp = ct + tnu, cp + tcp
            for r in lst:
                last[r["code"]] = r["absent"] or r["grade"] == "F"
            terms.append({"session": ses, "semester": sem, "level": lv, "rows": lst, "tnu": tnu, "tcp": tcp,
                          "gpa": D.half_up(tcp / tnu, 2) if tnu else 0.0, "ctnu": ct, "ctcp": cp,
                          "cgpa": D.half_up(cp / ct, 2) if ct else 0.0})
        out = [c for c, f in last.items() if f]
        cg = terms[-1]["cgpa"]
        return {"matric": m, "name": name, "prog": prog or (rows[0]["level"].split()[0]), "mode": (reg["mode"] if reg and reg["mode"] else mode),
                "entry": entry, "terms": terms, "cgpa": cg, "outstanding": out,
                "cls": ("RERUNNER" if out else class_of_gpa(cg).upper())}

    def transcript_doc(t):
        info = info_for(t["prog"], t["mode"] or "Full Time", "", "")
        blocks = [{"kv": [("Name", t["name"]), ("Matric No", t["matric"]), ("Programme", f"{t['prog']} ({info['dept']})"),
                          ("Mode", t["mode"] or ""), ("Year of entry", t["entry"] or "")], "width": 420, "keyw": 100}]
        for te in t["terms"]:
            rows = [[r["code"][:3] + " " + r["code"][3:], r["title"], r["units"],
                     "" if r["absent"] else f"{r['total']:g}", "ABS" if r["absent"] else r["grade"],
                     "" if r["absent"] or r["gp"] is None else f"{r['gp']:.2f}",
                     "" if r["absent"] or r["gp"] is None else D._num(r["units"] * r["gp"], 2)] for r in te["rows"]]
            blocks.append({"heading": f"{te['session']} — {te['level']} {te['semester'].upper()} SEMESTER", "center": False,
                           "head": [["Code", "Course Title", "Units", "Score", "Grade", "Grade Point", "Credit Point"]],
                           "widths": [8, 34, 6, 6, 6, 8, 8], "left": {1}, "rows": rows,
                           "size": 8})
            blocks.append({"text": f"<b>Semester:</b> TNU {te['tnu']} · TCP {D._num(te['tcp'], 1)} · GPA {te['gpa']:.2f}"
                                   f"&nbsp;&nbsp;&nbsp;&nbsp;<b>Cumulative:</b> TNU {te['ctnu']} · TCP {D._num(te['ctcp'], 1)} · "
                                   f"CGPA {te['cgpa']:.2f}", "size": 8.5})
        blocks.append({"text": f"<b>FINAL CGPA: {t['cgpa']:.2f} — {t['cls']}</b>" +
                               (f"<br/>Outstanding carry-over(s): {';'.join(t['outstanding'])}" if t["outstanding"] else ""),
                       "size": 10})
        return {"info": info, "transcript": True, "sig_dates": True, "orient": "portrait", "blocks": blocks,
                "title": "TRANSCRIPT", "sheet": "Transcript"}

    # -------------------------------------------------- carry-over register --
    def carry_register(session, semester, level, mode):
        d = A.detail_build(session, semester, level, mode, "class")
        rows = A.detail_approved_rows()
        by = {}
        for r in rows:
            by.setdefault(r["matric"], []).append(r)
        here = DS.skey(session, semester)
        wd = {r["matric"]: dict(r) for r in db().execute("SELECT * FROM withdrawn")}
        out = []
        for s in d["students"]:
            if not s["codes"]:
                continue
            items = []
            for code in s["codes"]:
                att = sorted([r for r in by.get(s["matric"], []) if r["code"] == code and DS.skey(r["session"], r["semester"]) <= here],
                             key=lambda r: DS.skey(r["session"], r["semester"]))
                first = next((r for r in att if r["absent"] or r["grade"] == "F"), att[0] if att else None)
                years = here[0] - DS.skey(first["session"], first["semester"])[0] if first else 0
                items.append({"code": DS.pretty(code), "failed": f"{first['level']} {first['semester']} {first['session']}" if first else "",
                              "due": resit_due(level, semester, session) if not first else
                              resit_due(first["level"], first["semester"], first["session"]),
                              "attempts": len(att), "years": years, "over": years > d["limit"]})
            out.append({"matric": s["matric"], "name": s["name"], "cgpa": s["cum"][2], "remark": s["remark"],
                        "courses": items, "over": any(i["over"] for i in items), "withdrawn": wd.get(s["matric"])})
        fin = db().execute("SELECT f.*, u.full_name FROM bs_final f LEFT JOIN users u ON u.id=f.by_user WHERE session=?"
                           " AND semester=? AND level=? AND mode=?", (session, semester, level, mode)).fetchone()
        return d, out, fin

    # --------------------------------------------------------------- pages ---
    def args():
        a = request.values
        return {"view": a.get("view") or "grand", "prog": a.get("prog") if a.get("prog") in ("ND", "HND") else "ND",
                "mode": a.get("mode") if a.get("mode") in ("Full Time", "Part Time") else "Full Time",
                "entry": a.get("entry") or "", "matric": (a.get("matric") or "").strip().upper(),
                "session": a.get("session") or "", "semester": a.get("semester") if a.get("semester") in ("First", "Second") else "First",
                "level": a.get("level") if a.get("level") in A.LEVELS else "ND I"}

    @app.route("/reports", methods=["GET", "POST"])
    @A.login_required
    def reports():
        q = args()
        st = sets()
        ses = sessions()
        q["entry"] = q["entry"] or (st[1] if len(st) > 1 else (st[0] if st else ""))
        q["session"] = q["session"] or (ses[0] if ses else "")
        if request.method == "POST":
            if not is_editor():
                abort(403)
            f = request.form
            act = f.get("action")
            u = A.current_user()
            if act == "grad":                            # v3.9: graduation requirements, editable here too
                for prog in ("ND", "HND"):
                    for k in ("C", "G", "E"):
                        v = (f.get(f"g_{prog}_{k}") or "").strip()
                        db().execute("INSERT INTO settings(key, value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET"
                                     " value=excluded.value", (f"grad_{prog}_{k}", v if v.isdigit() else ""))
                flash("Graduation requirements saved.", "ok")
            elif act == "withdraw":
                db().execute("INSERT OR REPLACE INTO withdrawn VALUES(?,?,?,?,?,?)",
                             (f.get("matric"), q["session"], q["semester"], f.get("reason") or "carry-over time limit",
                              now(), u["id"]))
                flash(f"{f.get('matric')} confirmed WITHDRAWN. The record stays in the system.", "warn")
            elif act == "unwithdraw":
                db().execute("DELETE FROM withdrawn WHERE matric=?", (f.get("matric"),))
                flash(f"{f.get('matric')} is no longer marked withdrawn.", "ok")
            elif act == "finalise":
                d, reg, _ = carry_register(q["session"], q["semester"], q["level"], q["mode"])
                if d["remaining"]:
                    flash("All the courses must be approved before the semester is finalised.", "error")
                else:
                    db().execute("INSERT OR REPLACE INTO bs_final VALUES(?,?,?,?,?,?,?,?)",
                                 (q["session"], q["semester"], q["level"], q["mode"], now(), u["id"], len(d["students"]),
                                  sum(len(r["courses"]) for r in reg)))
                    flash(f"✅ {q['level']} {q['semester']} Semester {q['session']} ({q['mode']}) finalised — "
                          f"{len(d['students'])} students promoted, {sum(len(r['courses']) for r in reg)} carry-over(s) recorded.", "ok")
            log("reports " + (act or ""), detail=f"{q['level']} {q['semester']} {q['session']} {f.get('matric') or ''}")
            db().commit()
            return redirect(url_for("reports", **{k: v for k, v in q.items() if v}))
        ctx = {"q": q, "sets": st, "sessions": ses, "levels": A.LEVELS, "editor": is_editor(), "g": None,
               "grads": {p: A.detail_grad_req(p) for p in ("ND", "HND")}}
        if q["view"] in ("grand", "honours", "senate") and q["entry"]:
            ctx["g"] = grand(q["prog"], q["mode"], q["entry"])
        elif q["view"] == "transcript" and q["matric"]:
            ctx["t"] = transcript(q["matric"])
        elif q["view"] == "register" and q["session"]:
            ctx["d"], ctx["reg"], ctx["fin"] = carry_register(q["session"], q["semester"], q["level"], q["mode"])
        return render_template("reports.html", **ctx)

    @app.route("/reports/export.<fmt>")
    @A.login_required
    def reports_export(fmt):
        if fmt not in ("pdf", "docx", "xlsx"):
            abort(404)
        q = args()
        kind = request.args.get("kind", "grand")
        if kind in ("grand", "honours", "senate"):
            g = grand(q["prog"], q["mode"], q["entry"])
            if not g["students"]:
                flash("No approved results for that set yet.", "warn")
                return redirect(url_for("reports", **q))
            doc = grand_doc(g, kind)
            name = f"{kind.title()}_{q['prog']}_{'FT' if q['mode'] == 'Full Time' else 'PT'}_{q['entry'][2:4]}set"
        elif kind == "transcript":
            t = transcript(q["matric"])
            if not t:
                flash("No approved results for that matric number.", "warn")
                return redirect(url_for("reports", view="transcript"))
            doc = transcript_doc(t)
            name = f"Transcript_{t['matric']}"
        elif kind == "register":
            d, reg, fin = carry_register(q["session"], q["semester"], q["level"], q["mode"])
            info = A.detail_doc_info(d)
            rows = []
            for i, r in enumerate(reg, 1):
                for j, it in enumerate(r["courses"]):
                    rows.append([i if j == 0 else "", r["matric"] if j == 0 else "", r["name"] if j == 0 else "",
                                 it["code"], it["failed"], it["due"], it["attempts"],
                                 ("LIMIT EXCEEDED" if it["over"] else f"{it['years']} yr") +
                                 (" · WITHDRAWN" if r["withdrawn"] and j == 0 else "")])
            doc = {"info": info, "title": "CARRY-OVER REGISTER.", "line": info["line"], "orient": "landscape",
                   "sheet": "Carry-over register",
                   "blocks": [{"head": [["S/No", "MATRIC NO", "FULL NAMES", "COURSE", "FAILED IN", "RESIT DUE IN",
                                         "Attempts", "Time used"]], "widths": [4, 10, 24, 8, 16, 24, 6, 12],
                               "left": {1, 2, 4, 5, 7}, "rows": rows}]}
            name = f"Carry_over_register_{q['level'].replace(' ', '')}_{q['semester']}_{q['session'].replace('/', '-')}"
        else:
            abort(404)
        log("report export", detail=f"{kind} {fmt}")
        db().commit()
        out = reportpdf.build(fmt, doc)
        if fmt == "pdf" and kind == "transcript" and getattr(A, "verify_stamp", None):   # v3.7 QR verification
            out = A.verify_stamp(out, "student", f"{t['matric'].upper()}|")
        return send_file(out, as_attachment=True, mimetype=A.MIME[fmt], download_name=f"{name}.{fmt}")
