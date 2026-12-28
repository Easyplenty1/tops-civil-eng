"""3.0 Nov: 📥 RESULTS COLLATION, a folder of its own in Load Saved Work (HOD, Examiner, Admin).

Session by session (each year apart), semester by semester, level by level: every course of the Course Allocation
with the result the lecturer SENT (sent results are final: no receiving / approval step; when he sends again, the
new one replaces the earlier copy, which is counted here), who sent it and when (date and time), late or not.
Then who has NOT sent: each lecturer with the courses expected from him (draft started or nothing yet), with ⏰ Remind.
The HOD (and the Admin) comment on a result right here. Export: each course alone (PDF / Word / Excel), or a level /
the whole semester at once (one file, each course separately, a ZIP, or all three formats together), and the
collation report itself (PDF / Word / Excel).
"""
import io
import re


def register(A):
    from flask import redirect, render_template, request, send_file, url_for
    from allocation import class_to_level

    app, db = A.app, A.db

    def norm(c):
        return (c or "").upper().replace(" ", "")

    def sessions():
        rows = db().execute("SELECT DISTINCT session, semester FROM allocations UNION SELECT DISTINCT session, semester"
                            " FROM sheets WHERE status IN ('APPROVED','REPLACED')").fetchall()
        return sorted({r["session"] for r in rows if r["session"]}, reverse=True) or [A.setting("session") or ""]

    def collate(ses, sem):
        sent = [dict(r) for r in db().execute(
            "SELECT s.*, u.full_name AS owner_name, (SELECT COUNT(*) FROM scores WHERE sheet_id=s.id) AS n,"
            " (SELECT COUNT(*) FROM result_comments c WHERE c.sheet_id=s.id) AS n_com FROM sheets s"
            " JOIN users u ON u.id=s.owner_id WHERE s.status='APPROVED' AND s.session=? AND s.semester=?"
            " ORDER BY s.level, s.course_code", (ses, sem))]
        repl = {}
        for r in db().execute("SELECT level, COALESCE(programme,'') AS p, course_code, updated_at FROM sheets"
                              " WHERE status='REPLACED' AND session=? AND semester=?", (ses, sem)):
            k = (r["level"], r["p"], norm(r["course_code"]))
            repl.setdefault(k, []).append(r["updated_at"] or "")
        for s in sent:
            olds = repl.get((s["level"], s["programme"] or "", norm(s["course_code"])), [])
            s["replaced"] = len(olds)
            s["when"] = (s["submitted_at"] or s["updated_at"] or "")[:16]
        try:
            alloc = [dict(r) for r in db().execute(
                "SELECT a.code, a.title, a.cls, a.practical, st.name AS staff, st.user_id FROM allocations a"
                " JOIN staff st ON st.id=a.staff_id WHERE a.session=? AND a.semester=? ORDER BY a.cls, a.code",
                (ses, sem))]
        except Exception:                                      # noqa: BLE001
            alloc = []
        drafts = {}
        for d in db().execute("SELECT owner_id, course_code, updated_at FROM sheets WHERE status IN ('DRAFT','RETURNED')"
                              " AND session=? AND semester=? ORDER BY updated_at", (ses, sem)):
            drafts[(d["owner_id"], norm(d["course_code"]))] = d["updated_at"]
        due = getattr(A, "due_of", lambda *_: "")(ses, sem)
        today = A.now()[:10]
        levels, used, seen = {}, set(), set()
        for a in alloc:
            lv = class_to_level(a["cls"]) or a["cls"]
            k = (lv, norm(a["code"]))
            if k in seen:                                     # a practical half of the same course
                continue
            seen.add(k)
            got = [s for s in sent if norm(s["course_code"]) == norm(a["code"]) and (s["level"] == lv or not lv)]
            used |= {s["id"] for s in got}
            dr = drafts.get((a["user_id"], norm(a["code"])))
            late = bool(due) and ((got and min(s["when"][:10] for s in got) > due) or (not got and today > due))
            levels.setdefault(lv, {"level": lv, "rows": [], "other": []})["rows"].append(
                {"code": a["code"], "title": a["title"], "cls": a["cls"], "staff": a["staff"], "user_id": a["user_id"],
                 "sheets": got, "draft": dr, "late": late})
        for s in sent:
            if s["id"] not in used:
                levels.setdefault(s["level"], {"level": s["level"], "rows": [], "other": []})["other"].append(s)
        order = {lv: i for i, lv in enumerate(A.LEVELS)}
        groups = sorted(levels.values(), key=lambda g: order.get(g["level"], 99))
        missing = {}
        for g in groups:
            for r in g["rows"]:
                if not r["sheets"]:
                    missing.setdefault((r["staff"], r["user_id"]), []).append(dict(r, level=g["level"]))
        missing = [{"staff": k[0], "user_id": k[1], "courses": v} for k, v in sorted(missing.items(), key=lambda x: x[0][0] or "")]
        total = sum(len(g["rows"]) for g in groups)
        got = sum(1 for g in groups for r in g["rows"] if r["sheets"])
        return {"groups": groups, "missing": missing, "total": total, "received": got, "due": due, "today": today,
                "late": sum(1 for g in groups for r in g["rows"] if r["late"]),
                "other": sum(len(g["other"]) for g in groups),
                "unreleased": sum(1 for s in sent if not s["released_at"])}

    @app.route("/saved/collation")
    @A.roles_required("hod", "admin", "examiner")
    def collation():
        ss = sessions()
        ses = request.args.get("session") if request.args.get("session") in ss else ss[0]
        sem = request.args.get("semester") if request.args.get("semester") in ("First", "Second") else "First"
        if not request.args.get("semester"):
            have = {r["semester"] for r in db().execute("SELECT DISTINCT semester FROM allocations WHERE session=?"
                                                        " UNION SELECT DISTINCT semester FROM sheets WHERE session=?"
                                                        " AND status='APPROVED'", (ses, ses))}
            sem = "Second" if have == {"Second"} else sem
        c = collate(ses, sem)
        lv = request.args.get("level") or ""
        return render_template("collation.html", ses=ses, sem=sem, sessions=ss, c=c, lv=lv, levels=A.LEVELS,
                               back=request.full_path.rstrip("?"))

    # --------------------------------------------------- the collation report ---
    @app.route("/saved/collation/report.<fmt>")
    @A.roles_required("hod", "admin", "examiner")
    def collation_report(fmt):
        if fmt not in ("pdf", "docx", "xlsx"):
            return redirect(url_for("collation"))
        ses, sem = request.args.get("session") or "", request.args.get("semester") or "First"
        c = collate(ses, sem)
        title = f"RESULTS COLLATION: {sem.upper()} SEMESTER {ses}"
        summary = (f"{c['received']} of {c['total']} allocated course(s) sent · {c['total'] - c['received']} not sent"
                   + (f" · {c['late']} late (due {c['due']})" if c["due"] else "") + f" · printed {A.now()[:16]}")
        head = ["S/N", "Course", "Title", "Lecturer", "Sent (date & time)", "Students", "Note"]
        tables = []
        for g in c["groups"]:
            rows = []
            for i, r in enumerate(g["rows"], 1):
                if r["sheets"]:
                    for s in r["sheets"]:
                        rows.append([i, r["code"], r["title"] or "", s["owner_name"], s["when"], s["n"],
                                     "; ".join(x for x in ("late" if r["late"] else "",
                                                           f"sent again ({s['replaced']} earlier replaced)" if s["replaced"] else "",
                                                           "released" if s["released_at"] else "") if x)])
                else:
                    rows.append([i, r["code"], r["title"] or "", r["staff"] or "", "NOT SENT", "",
                                 ("draft started" if r["draft"] else "nothing yet") + ("; late" if r["late"] else "")])
            for s in g["other"]:
                rows.append(["", s["course_code"], (s["course_title"] or "") + " (not in the allocation)", s["owner_name"],
                             s["when"], s["n"], ""])
            tables.append((g["level"], rows))
        miss = [[i, m["staff"] or "(no name)", ", ".join(f"{x['code']} ({x['level']})" for x in m["courses"])]
                for i, m in enumerate(c["missing"], 1)]
        base = re.sub(r"[^A-Za-z0-9]+", "_", f"Results_collation_{sem}_{ses}").strip("_")
        A.log("collation report", None, f"{sem} {ses} ({fmt})")
        db().commit()
        return table_file(fmt, base, title, summary, head, tables, miss,
                          "NOT SENT YET: lecturers and the courses expected from them")

    def table_file(fmt, base, title, summary, head, tables, miss, miss_title):
        """The collation report (results or exams) in PDF / Word / Excel."""
        inst = A.setting("institution") or ""
        dept = A.setting("department") or ""
        dline = dept.upper() if dept.upper().startswith("DEPARTMENT") else (f"DEPARTMENT OF {dept.upper()}" if dept else "")
        if fmt == "xlsx":
            from openpyxl import Workbook
            from openpyxl.styles import Font
            wb = Workbook()
            ws = wb.active
            ws.title = "Collation"
            for t in (inst.upper(), dline, title, summary):
                ws.append([t])
                ws.cell(ws.max_row, 1).font = Font(bold=True)
            for lv, rows in tables:
                ws.append([])
                ws.append([lv])
                ws.cell(ws.max_row, 1).font = Font(bold=True, size=12)
                ws.append(head)
                for cell in ws[ws.max_row]:
                    cell.font = Font(bold=True)
                for r in rows:
                    ws.append(r)
            ws.append([])
            ws.append([miss_title])
            ws.cell(ws.max_row, 1).font = Font(bold=True, size=12)
            ws.append(["S/N", "Lecturer", "Expected"])
            for r in miss:
                ws.append(r)
            for col, wd in zip("ABCDEFG", (6, 12, 38, 28, 18, 10, 34)):
                ws.column_dimensions[col].width = wd
            buf = io.BytesIO()
            wb.save(buf)
            buf.seek(0)
            return send_file(buf, as_attachment=True, download_name=base + ".xlsx", mimetype=A.MIME["xlsx"])
        if fmt == "docx":
            import docx
            from docx.enum.section import WD_ORIENT
            from docx.shared import Pt
            d = docx.Document()
            sec = d.sections[0]
            sec.orientation = WD_ORIENT.LANDSCAPE
            sec.page_width, sec.page_height = sec.page_height, sec.page_width
            for t, size in ((inst.upper(), 14), (dline, 11), (title, 12)):
                p = d.add_paragraph()
                p.alignment = 1
                r = p.add_run(t)
                r.bold, r.font.size = True, Pt(size)
            d.add_paragraph(summary).alignment = 1
            for lv, rows in tables:
                d.add_heading(lv, level=2)
                t = d.add_table(rows=1, cols=len(head))
                t.style = "Table Grid"
                for i, h in enumerate(head):
                    t.rows[0].cells[i].text = h
                    t.rows[0].cells[i].paragraphs[0].runs[0].bold = True
                for r in rows:
                    cells = t.add_row().cells
                    for i, v in enumerate(r):
                        cells[i].text = str(v)
            d.add_heading(miss_title[:1] + miss_title[1:].lower(), level=2)
            t = d.add_table(rows=1, cols=3)
            t.style = "Table Grid"
            for i, h in enumerate(("S/N", "Lecturer", "Courses expected")):
                t.rows[0].cells[i].text = h
            for r in miss:
                cells = t.add_row().cells
                for i, v in enumerate(r):
                    cells[i].text = str(v)
            if not miss:
                d.add_paragraph("Every allocated course has been sent.")
            buf = io.BytesIO()
            d.save(buf)
            buf.seek(0)
            return send_file(buf, as_attachment=True, download_name=base + ".docx", mimetype=A.MIME["docx"])
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
        buf = io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=30, rightMargin=30, topMargin=28, bottomMargin=28,
                                title=title)
        sm = ParagraphStyle("s", fontName="Times-Roman", fontSize=9.5, leading=11.5)
        hs = lambda size, al=1: ParagraphStyle("h", fontName="Times-Bold", fontSize=size, leading=size * 1.25,  # noqa: E731
                                               alignment=al)
        story = []
        logo = A.logo_file()
        if logo:
            story.append(Image(logo, width=50, height=50, kind="proportional"))
        story += [Paragraph(inst.upper(), hs(14)), Paragraph(dline, hs(11)), Spacer(1, 4), Paragraph(title, hs(12)),
                  Paragraph(summary, ParagraphStyle("c", fontName="Times-Roman", fontSize=10, alignment=1)),
                  Spacer(1, 8)]
        W = landscape(A4)[0] - 60
        if len(head) == 7:
            cw = [28, 58, W * .27, W * .2, 92, 48]
            cw.append(W - sum(cw))
        else:                                             # exam collation: S/N, course, title, lecturer, theory, CBT
            cw = [28, 58, W * .26, W * .18]
            rest_w = (W - sum(cw)) / (len(head) - 4)
            cw += [rest_w] * (len(head) - 4)
        for lv, rows in tables:
            data = [head] + [[Paragraph(str(v), sm) if k >= 2 else v for k, v in enumerate(r)] for r in rows]
            t = Table(data, colWidths=cw, repeatRows=1)
            sty = [("GRID", (0, 0), (-1, -1), .4, colors.grey), ("FONTNAME", (0, 0), (-1, 0), "Times-Bold"),
                   ("FONTNAME", (0, 1), (-1, -1), "Times-Roman"), ("FONTSIZE", (0, 0), (-1, -1), 9.5),
                   ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8f3ec")), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]
            for i, r in enumerate(rows, 1):
                if "NOT SENT" in str(r[4]) or "NOT SENT" in str(r[-1]):
                    sty.append(("TEXTCOLOR", (4, i), (4, i), colors.HexColor("#b91c1c")))
            t.setStyle(TableStyle(sty))
            story += [Paragraph(lv, hs(11.5, 0)), Spacer(1, 3), t, Spacer(1, 10)]
        story.append(Paragraph(miss_title, hs(11.5, 0)))
        story.append(Spacer(1, 3))
        if miss:
            t = Table([["S/N", "Lecturer", "Courses expected"]] + [[r[0], Paragraph(r[1], sm), Paragraph(r[2], sm)]
                                                                   for r in miss], colWidths=[28, W * .3, W * .7 - 28])
            t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), .4, colors.grey), ("FONTNAME", (0, 0), (-1, 0), "Times-Bold"),
                                   ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#fdecea")),
                                   ("FONTSIZE", (0, 0), (-1, -1), 9.5)]))
            story.append(t)
        else:
            story.append(Paragraph("Every allocated course has been sent.", sm))
        doc.build(story)
        buf.seek(0)
        return send_file(buf, as_attachment=True, download_name=base + ".pdf", mimetype="application/pdf")

    A.collation_table_file = table_file
    A.res_collate, A.res_sessions = collate, sessions             # 3.0 Dec: the phone's offline view
