"""v3.7 — 📈 Charts for the HOD: pass rate and average per course, per lecturer and per level, the grade spread,
and this session against the session before. Built from the results that were sent (no extra typing)."""


def register(A):
    from flask import render_template, request

    app, db = A.app, A.db

    def stats(ses, sem):
        q = ("SELECT s.id, s.course_code, s.course_title, s.level, s.programme, s.semester, u.full_name AS lecturer"
             " FROM sheets s LEFT JOIN users u ON u.id=s.owner_id WHERE s.status='APPROVED' AND s.session=?")
        args = [ses]
        if sem:
            q += " AND s.semester=?"
            args.append(sem)
        courses = []
        for s in db().execute(q + " ORDER BY s.level, s.course_code", args).fetchall():
            sc = A.sheet_scores(s["id"])
            sat = [r for r in sc if r["total"] is not None and not r["no_att"]]
            passed = [r for r in sat if r["grade"] and r["grade"] != "F"]
            grades = {}
            for r in sat:
                grades[r["grade"] or "?"] = grades.get(r["grade"] or "?", 0) + 1
            courses.append({"id": s["id"], "code": s["course_code"], "title": s["course_title"], "level": s["level"],
                            "programme": s["programme"], "semester": s["semester"], "lecturer": s["lecturer"] or "",
                            "n": len(sat), "absent": len(sc) - len(sat), "passed": len(passed),
                            "rate": round(100 * len(passed) / len(sat), 1) if sat else 0.0,
                            "avg": round(sum(r["total"] for r in sat) / len(sat), 1) if sat else 0.0, "grades": grades})
        return courses

    def roll(courses, key):
        out = {}
        for c in courses:
            o = out.setdefault(c[key] or "—", {"name": c[key] or "—", "n": 0, "passed": 0, "sum": 0.0, "courses": 0})
            o["n"] += c["n"]
            o["passed"] += c["passed"]
            o["sum"] += c["avg"] * c["n"]
            o["courses"] += 1
        for o in out.values():
            o["rate"] = round(100 * o["passed"] / o["n"], 1) if o["n"] else 0.0
            o["avg"] = round(o["sum"] / o["n"], 1) if o["n"] else 0.0
        return sorted(out.values(), key=lambda o: -o["rate"])

    @app.route("/charts")
    @A.roles_required("hod", "admin", "examiner")
    def charts_page():
        sessions = [r[0] for r in db().execute("SELECT DISTINCT session FROM sheets WHERE status='APPROVED'"
                                               " ORDER BY session DESC")]
        ses = request.args.get("session") or (sessions[0] if sessions else (A.setting("session") or ""))
        sem = request.args.get("semester") or ""
        courses = stats(ses, sem)
        prev = ""
        try:
            y = int(ses[:4])
            prev = f"{y - 1}/{y}"
        except ValueError:
            pass
        before = {(c["code"].upper().replace(" ", ""), c["semester"]): c for c in stats(prev, sem)} if prev else {}
        for c in courses:
            b = before.get((c["code"].upper().replace(" ", ""), c["semester"]))
            c["prev"] = b["rate"] if b else None
        grades = {}
        for c in courses:
            for g, n in c["grades"].items():
                grades[g] = grades.get(g, 0) + n
        order = ["A", "AB", "B", "BC", "C", "CD", "D", "E", "F"]
        spread = [(g, grades.get(g, 0)) for g in order if g in grades] + [(g, n) for g, n in grades.items() if g not in order]
        total = sum(c["n"] for c in courses)
        passed = sum(c["passed"] for c in courses)
        return render_template("charts.html", ses=ses, sem=sem, sessions=sessions or [ses], courses=courses,
                               lecturers=roll(courses, "lecturer"), levels=roll(courses, "level"), spread=spread,
                               total=total, passed=passed, prev=prev,
                               rate=round(100 * passed / total, 1) if total else 0.0,
                               worst=sorted([c for c in courses if c["n"]], key=lambda c: c["rate"])[:5])
