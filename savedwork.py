"""Load Saved Work (Stage 1) and role-based Backup & Restore.

Registered from app.py with  savedwork.register(app_module)  so it can reuse the
helpers there (db, current_user, get_sheet, exports ...).
"""
import io
import json
import os
import re
import zipfile
from datetime import datetime

from flask import abort, flash, redirect, render_template, request, send_file, url_for

SCHEMA = """
CREATE TABLE IF NOT EXISTS folders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(owner_id, name)
);
CREATE TABLE IF NOT EXISTS sheet_folders (
    folder_id INTEGER NOT NULL REFERENCES folders(id) ON DELETE CASCADE,
    sheet_id INTEGER NOT NULL REFERENCES sheets(id) ON DELETE CASCADE,
    PRIMARY KEY (folder_id, sheet_id)
);
"""

BACKUP_ROLES = {          # whose work each role backs up / restores
    "admin": None,                        # everybody
    "hod": ("lecturer", "coordinator", "examiner"),      # + their own
    "examiner": ("lecturer", "coordinator", "examiner"),  # + their own
    "lecturer": (),                       # own only
    "coordinator": (),                    # own only (works as a lecturer)
}
SHEET_FIELDS = ("session", "semester", "level", "programme", "course_code", "course_title",
                "units", "status", "note", "submitted_at", "reviewed_at", "created_at",
                "updated_at", "institution", "department",
                "pbt_denom", "ca_pct", "test_pct", "cbt_pct", "use_prac", "prac_pct", "sep_test",
                "total_cap", "use_att", "att_mode", "att_fixed", "gate_on", "att_threshold",
                "ca_max", "test_max", "cbt_max", "prac_max",
                "adj_ca", "adj_test", "adj_cbt", "adj_prac", "adj_total")
SCORE_FIELDS = ("pos", "matric", "name", "mode", "pbt_raw", "test_raw", "att", "total_given",
                "ca", "test", "cbt", "prac", "pbt", "total", "grade", "gp", "no_att",
                "ca_in", "test_in", "cbt_in", "pbt_in", "ca_ov", "test_ov", "cbt_ov")


MATRIC_RE = re.compile(r"\b\d{2}\s?[A-Z]{2,6}\s?\d{2,4}\b", re.I)


def matrics_in(text):
    """Every matric number found in pasted text (any separator)."""
    out = []
    for m in MATRIC_RE.findall(str(text or "")):
        v = re.sub(r"\s+", "", m).upper()
        if v not in out:
            out.append(v)
    return out


STF = {"draft": ("DRAFT", "RETURNED"), "sent": ("APPROVED", "SUBMITTED"), "replaced": ("REPLACED",)}


def register(A):
    app = A.app
    db, now, log = A.db, A.now, A.log
    current_user, is_reviewer = A.current_user, A.is_reviewer
    login_required = A.login_required
    X = A.X

    def nicedate(v):
        """'2026-10-20 10:13:30' -> '20 Oct 2026  10:13' (like the desktop)."""
        try:
            return datetime.strptime(str(v)[:16], "%Y-%m-%d %H:%M").strftime("%d %b %Y  %H:%M")
        except (TypeError, ValueError):
            return v or ""
    app.add_template_filter(nicedate, "nicedate")

    con = A.connect()
    con.executescript(SCHEMA)
    con.commit()
    con.close()

    # ------------------------------------------------------------ helpers --
    def visible_sheets(show, folder_id=None):
        u = current_user()
        q = ("SELECT s.*, u.full_name AS owner_name, u.username AS owner_username,"
             " (SELECT COUNT(*) FROM scores WHERE sheet_id=s.id) AS n"
             " FROM sheets s JOIN users u ON u.id=s.owner_id")
        where, args = [], []
        where.append("s.owner_id=?")                    # v4.8: everyone sees only his OWN saved work —
        args.append(u["id"])                            # other lecturers' results are in 📥 Received results
        st_ = request.args.get("st") or ""             # v5.4: Drafts / Sent to HOD / Replaced (from the dashboard)
        if st_ in STF:
            where.append("s.status IN (%s)" % ",".join("?" * len(STF[st_])))
            args.extend(STF[st_])
        if folder_id:
            where.append("s.id IN (SELECT sheet_id FROM sheet_folders WHERE folder_id=?)")
            args.append(folder_id)
        if where:
            q += " WHERE " + " AND ".join(where)
        q += " ORDER BY s.session DESC, s.level, s.semester, s.course_code"
        return db().execute(q, args).fetchall()

    def my_folders():
        return db().execute(
            "SELECT f.*, (SELECT COUNT(*) FROM sheet_folders WHERE folder_id=f.id) AS n"
            " FROM folders f WHERE owner_id=? ORDER BY name", (current_user()["id"],)).fetchall()

    def my_folder(fid):
        f = db().execute("SELECT * FROM folders WHERE id=? AND owner_id=?",
                         (fid, current_user()["id"])).fetchone()
        if not f:
            abort(404)
        return f

    def selected_ids():
        out = []
        for v in request.form.getlist("ids"):
            if v.isdigit() and int(v) not in out:     # a result shown in two folders counts once
                out.append(int(v))
        return out

    def load(ids):
        """Full sheet rows for ids, checking the user may see each one."""
        return [A.get_sheet(i) for i in ids]

    def items_for(sheets, keep=None, total_only=False):
        """keep(row) -> bool filters students (Export by grade / matric)."""
        items, used = [], []
        for s in sheets:
            rows = A.sheet_scores(s["id"])
            if keep is not None:
                rows = [r for r in rows if keep(r)]
                if not rows:
                    continue                    # course has nobody matching: leave it out
            L = X.layout(s, rows, A.sheet_cfg(s), *A.sheet_inst(s), total_only=total_only,
                         with_grade=keep is not None)          # Export by grade shows the Grade
            name = f"{s['course_code']} {s['level']}"
            items.append((L, A.sign_info(s) if keep is None else {}, name))   # no signatures on Export by grade
            used.append(s)
        return items, used

    def unique(name, used):
        base, ext = os.path.splitext(name)
        n, out = 2, name
        while out.lower() in used:
            out = f"{base} ({n}){ext}"
            n += 1
        used.add(out.lower())
        return out

    def zip_response(files, zipname):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for fname, data in files:
                z.writestr(fname, data.getvalue() if hasattr(data, "getvalue") else data)
        buf.seek(0)
        return send_file(buf, as_attachment=True, download_name=zipname, mimetype="application/zip")

    def export(sheets, fmt, combine, heading, zipname, keep=None, total_only=False):
        if fmt not in ("pdf", "docx", "xlsx"):
            abort(400)
        if not sheets:
            flash("Nothing to export — tick at least one saved result.", "warn")
            return None
        logo = A.logo_file()
        many = {"pdf": X.to_pdf_many, "docx": X.to_docx_many, "xlsx": X.to_xlsx_many}[fmt]
        items, sheets = items_for(sheets, keep, total_only)
        if not items:
            flash("No student matched — nothing to export.", "warn")
            return None
        log(f"export {len(sheets)} saved ({fmt}, {'combined' if combine else 'separate'})")
        db().commit()
        if len(sheets) == 1:
            return send_file(many(items, logo, heading), as_attachment=True,
                             download_name=A.export_name(sheets[0], fmt), mimetype=A.MIME[fmt])
        if combine:
            return send_file(many(items, logo, heading), as_attachment=True,
                             download_name=f"{zipname}.{fmt}", mimetype=A.MIME[fmt])
        used, files = set(), []
        for s, it in zip(sheets, items):
            files.append((unique(A.export_name(s, fmt), used), many([it], logo, heading)))
        return zip_response(files, f"{zipname}_{fmt.upper()}.zip")

    def matric_total(sheets, zipname):
        """One file per course named by the course code only, e.g. 'CEC 301.xlsx'."""
        if not sheets:
            flash("Nothing to export — tick at least one saved result.", "warn")
            return None
        used, files = set(), []
        def code_of(s):
            return " ".join(s["course_code"].upper().split())
        groups = {}
        for s in sheets:
            groups.setdefault(code_of(s), []).append(s)
        for s in sheets:
            code = code_of(s)
            name = code
            same = groups[code]
            if len(same) > 1:     # same code twice: add only what tells them apart
                extra = []
                for k in ("programme", "level", "semester", "session"):
                    if len({(x[k] or "").upper() for x in same}) > 1:
                        extra.append((s[k] or "").upper().replace("/", "-"))
                name = " ".join([code] + [e for e in extra if e])
            fname = unique(re.sub(r'[\\/:*?"<>|]', " ", name) + ".xlsx", used)
            files.append((fname, X.matric_total_xlsx(A.sheet_scores(s["id"]))))
        log(f"matric & total export: {len(files)} course(s)")
        db().commit()
        if len(files) == 1:
            return send_file(files[0][1], as_attachment=True, download_name=files[0][0],
                             mimetype=A.MIME["xlsx"])
        return zip_response(files, f"{zipname}.zip")

    def nopbt_export(sheets, fmt, layout, heading, base):
        """3.0 Nov: STUDENTS ABSENT FROM THE EXAMINATION (no PBT), course by course, each course with a note naming
        the course and its lecturer. layout: course (a file per course) | one (one file, a page per course) |
        list (one list, course after course)."""
        groups = []
        for sh in sheets:
            rows = [r for r in A.sheet_scores(sh["id"]) if r["total"] is None and not r["no_att"]]
            if rows:
                groups.append((sh, rows))
        if not groups:
            flash("No student was absent (no PBT) in the chosen course(s).", "ok")
            return None
        groups.sort(key=lambda g: (A.LEVELS.index(g[0]["level"]) if g[0]["level"] in A.LEVELS else 99,
                                   g[0]["course_code"]))
        n_st = sum(len(g[1]) for g in groups)
        log(f"absent list: {n_st} student(s) in {len(groups)} course(s) ({layout}, {fmt})")
        db().commit()
        if layout == "course" and len(groups) > 1:
            used, files = set(), []
            for g in groups:
                nm = unique(re.sub(r'[\\/:*?"<>|]', " ", f"Absent {g[0]['course_code']} {g[0]['level']}") + "." + fmt, used)
                files.append((nm, absent_doc(fmt, [g], len(sheets), False)))
            return zip_response(files, f"{base}_{fmt.upper()}.zip")
        if layout == "course":
            name = f"Absent {groups[0][0]['course_code']} {groups[0][0]['level']}"
        else:
            name = base
        buf = absent_doc(fmt, groups, len(sheets), layout == "one")
        return send_file(buf, as_attachment=True, download_name=re.sub(r'[\\/:*?"<>|]', " ", name) + "." + fmt,
                         mimetype=A.MIME[fmt])

    A.nopbt_export = nopbt_export

    def absent_note(sh):
        title = f"{sh['course_code']} {sh['course_title'] or ''}".strip()
        sess = f"{sh['level'] or ''}{' ' + sh['programme'] if sh['programme'] else ''}, {sh['semester']} Semester {sh['session']}"
        return (f"The following students were absent from the examination of {title} ({sess}). "
                f"If you have a complaint, reach out to the lecturer, {sh['owner_name'] or 'of the course'}.")

    def absent_doc(fmt, groups, n_checked, page_each):
        """The absent list: heading, then for each course its note and a table S/N, Matric No., Name."""
        inst = (A.setting("institution") or "").upper()
        dept = (A.setting("department") or "").upper()
        dline = dept if dept.startswith("DEPARTMENT") else (f"DEPARTMENT OF {dept}" if dept else "")
        title = "STUDENTS ABSENT FROM THE EXAMINATION"
        n_st = sum(len(g[1]) for g in groups)
        summary = (f"{n_st} student(s) absent in {len(groups)} course(s)." if len(groups) > 1 else "")
        head = ["S/N", "Matric No.", "Name"]
        buf = io.BytesIO()
        if fmt == "xlsx":
            from openpyxl import Workbook
            from openpyxl.styles import Alignment, Font
            wb = Workbook()
            first = True

            def top(ws):
                for t in (inst, dline, title) + ((summary,) if summary and first else ()):
                    if t:
                        ws.append([t])
                        ws.cell(ws.max_row, 1).font = Font(bold=True)
            ws = wb.active
            ws.title = "Absent"
            top(ws)
            for k, (sh, rows) in enumerate(groups):
                if page_each and k:
                    first = False
                    ws = wb.create_sheet(re.sub(r"[\\/*?:\[\]]", " ", f"{sh['course_code']} {sh['level']}")[:31])
                    top(ws)
                elif page_each:
                    ws.title = re.sub(r"[\\/*?:\[\]]", " ", f"{sh['course_code']} {sh['level']}")[:31]
                ws.append([])
                ws.append([f"{sh['course_code']} {sh['course_title'] or ''}".strip()])
                ws.cell(ws.max_row, 1).font = Font(bold=True, size=12)
                ws.append([absent_note(sh)])
                ws.merge_cells(start_row=ws.max_row, start_column=1, end_row=ws.max_row, end_column=3)
                ws.cell(ws.max_row, 1).alignment = Alignment(wrap_text=True, vertical="top")
                ws.row_dimensions[ws.max_row].height = 48
                ws.append(head)
                for c in ws[ws.max_row]:
                    c.font = Font(bold=True)
                for i, r in enumerate(rows, 1):
                    ws.append([i, r["matric"], r["name"] or ""])
            for w in wb.worksheets:
                for col, wd in zip("ABC", (8, 18, 48)):
                    w.column_dimensions[col].width = wd
            wb.save(buf)
        elif fmt == "docx":
            import docx
            from docx.enum.text import WD_BREAK
            from docx.shared import Pt
            d = docx.Document()

            def centred(t, size, bold=True):
                p = d.add_paragraph()
                p.alignment = 1
                r = p.add_run(t)
                r.bold, r.font.size = bold, Pt(size)
            logo = A.logo_file()

            def top():
                if logo:
                    try:
                        p = d.add_paragraph()
                        p.alignment = 1
                        p.add_run().add_picture(logo, width=docx.shared.Cm(1.8))
                    except Exception:                      # noqa: BLE001
                        pass
                for t, size in ((inst, 14), (dline, 11), (title, 12)):
                    if t:
                        centred(t, size)
            top()
            if summary:
                centred(summary, 10, False)
            for k, (sh, rows) in enumerate(groups):
                if page_each and k:
                    d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
                    top()
                h = d.add_paragraph()
                hr = h.add_run(f"{sh['course_code']} {sh['course_title'] or ''}".strip())
                hr.bold, hr.font.size = True, Pt(12)
                d.add_paragraph(absent_note(sh))
                t = d.add_table(rows=1, cols=3)
                t.style = "Table Grid"
                for i, hh in enumerate(head):
                    t.rows[0].cells[i].text = hh
                    t.rows[0].cells[i].paragraphs[0].runs[0].bold = True
                for i, r in enumerate(rows, 1):
                    cells = t.add_row().cells
                    for j, v in enumerate((i, r["matric"], r["name"] or "")):
                        cells[j].text = str(v)
                for row in t.rows:
                    for j, wd in enumerate((1.2, 3.5, 10.5)):
                        row.cells[j].width = docx.shared.Cm(wd)
            d.save(buf)
        else:
            from reportlab.lib import colors
            from reportlab.lib.pagesizes import A4
            from reportlab.lib.styles import ParagraphStyle
            from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
            doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=40, rightMargin=40, topMargin=32, bottomMargin=32,
                                    title=title)
            hs = lambda size: ParagraphStyle("h", fontName="Times-Bold", fontSize=size, leading=size * 1.25, alignment=1)  # noqa: E731
            sm = ParagraphStyle("s", fontName="Times-Roman", fontSize=10.5, leading=13)
            note = ParagraphStyle("n", fontName="Times-Roman", fontSize=11, leading=14, spaceAfter=6)
            ch = ParagraphStyle("c", fontName="Times-Bold", fontSize=12, leading=15, spaceBefore=10, spaceAfter=3)
            esc = lambda v: str(v).replace("&", "&amp;").replace("<", "&lt;")  # noqa: E731
            logo = A.logo_file()

            def top():
                out = [Image(logo, width=48, height=48, kind="proportional")] if logo else []
                return out + [Paragraph(esc(inst), hs(14)), Paragraph(esc(dline), hs(11)), Spacer(1, 4),
                              Paragraph(title, hs(12.5)), Spacer(1, 4)]
            story = top()
            if summary:
                story += [Paragraph(summary, ParagraphStyle("c2", fontName="Times-Roman", fontSize=10, alignment=1)),
                          Spacer(1, 6)]
            W = A4[0] - 80
            for k, (sh, rows) in enumerate(groups):
                if page_each and k:
                    story += [PageBreak()] + top()
                story += [Paragraph(esc(f"{sh['course_code']} {sh['course_title'] or ''}".strip()), ch),
                          Paragraph(esc(absent_note(sh)), note)]
                data = [[Paragraph(f"<b>{h}</b>", sm) for h in head]] + \
                       [[Paragraph(str(i), sm), Paragraph(esc(r["matric"]), sm), Paragraph(esc(r["name"] or ""), sm)]
                        for i, r in enumerate(rows, 1)]
                tb = Table(data, colWidths=[34, 110, W - 144], repeatRows=1)
                tb.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black),
                                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8f1ec")),
                                        ("VALIGN", (0, 0), (-1, -1), "TOP")]))
                story += [tb, Spacer(1, 6)]
            doc.build(story)
        buf.seek(0)
        return buf

    # -------------------------------------------------------- the page -----
    @app.route("/saved")
    @login_required
    def saved_work():
        u = current_user()
        show = "mine"                                   # v4.8: no "All lecturers" view
        folder_id = request.args.get("folder", type=int)
        folder = my_folder(folder_id) if folder_id else None
        rows = visible_sheets(show, folder_id)
        by_all = show == "all" and is_reviewer(u)
        # folders of the viewer and of each result's owner (desktop-style folder rows)
        fold = {}
        ids = [r["id"] for r in rows]
        if ids:
            q = ("SELECT sf.sheet_id, f.id, f.name FROM sheet_folders sf JOIN folders f ON f.id=sf.folder_id"
                 " JOIN sheets s ON s.id=sf.sheet_id WHERE (f.owner_id=? OR f.owner_id=s.owner_id)"
                 " AND sf.sheet_id IN (%s)" % ",".join("?" * len(ids)))
            for r in db().execute(q, (u["id"], *ids)):
                fold.setdefault(r["sheet_id"], {})[r["name"]] = r["id"]
        in_folders = {k: sorted(v) for k, v in fold.items()}

        def sub(items):
            """lecturer sub-rows (HOD / Examiner / Admin viewing everybody)."""
            items = sorted(items, key=lambda r: r["updated_at"] or "", reverse=True)
            if not by_all:
                return [{"owner": None, "rows": items}]
            out = {}
            for r in items:
                out.setdefault((r["owner_name"], r["owner_username"]), []).append(r)
            return [{"owner": k[0], "username": k[1], "rows": v} for k, v in sorted(out.items())]
        groups = []
        fnames = {}
        for r in rows:
            for name in in_folders.get(r["id"], []):
                fnames.setdefault(name, []).append(r)
        for name in sorted(fnames, key=str.lower):
            groups.append({"kind": "folder", "title": name, "rows": fnames[name], "subs": sub(fnames[name])})
        loose = {}
        for r in rows:
            if r["id"] not in in_folders:
                loose.setdefault(r["session"] or "No session", []).append(r)
        for sess in sorted(loose, reverse=True):
            groups.append({"kind": "session", "title": f"{sess} SESSION", "rows": loose[sess],
                           "subs": sub(loose[sess])})
        return render_template("saved.html", groups=groups, show=show, total=len(rows), by_all=by_all, st=request.args.get("st") or "",
                               folders=my_folders(), folder=folder, in_folders=in_folders,
                               back=request.args.get("from", type=int))

    @app.route("/saved/action", methods=["POST"])
    @login_required
    def saved_action():
        f = request.form
        u = current_user()
        action = f.get("action", "")
        show = f.get("show", "mine")
        folder_id = f.get("folder", type=int) or None
        back = url_for("saved_work", show=show, folder=folder_id)
        heading = bool(f.get("heading"))
        combine = f.get("combine") == "one"
        total_only = bool(f.get("total_only"))
        ids = selected_ids()
        stamp = datetime.now().strftime("%Y%m%d_%H%M")

        if action == "restore":
            if not ids:
                flash("Select the saved result you want to open (or double-click it).", "warn")
                return redirect(back)
            if len(ids) > 1:
                flash("Several were selected — opened the first one.", "warn")
            return redirect(url_for("sheet_view", sheet_id=load(ids[:1])[0]["id"], tab="results"))

        if action == "delete":
            done, skipped = 0, []
            for s in load(ids):
                if s["owner_id"] == u["id"] and s["status"] == "DRAFT":     # own drafts only (v2.9)
                    db().execute("DELETE FROM sheets WHERE id=?", (s["id"],))
                    path = A.upload_path(s["id"])
                    if os.path.exists(path):
                        os.remove(path)
                    log("delete sheet", s["id"], f"{s['course_code']} {s['level']} {s['session']}")
                    done += 1
                else:
                    skipped.append(s["course_code"])
            db().commit()
            if done:
                flash(f"Deleted {done} saved result(s).", "ok")
            if skipped:
                flash("Not deleted — only your own DRAFT results can be deleted"
                      " (submitted, returned or approved results stay): " + ", ".join(skipped), "warn")
            if not ids:
                flash("Select the saved results you want to delete.", "warn")
            return redirect(back)

        if action.startswith("export_sel_") or action.startswith("export_all_"):
            fmt = action.rsplit("_", 1)[1]
            sheets = load(ids) if action.startswith("export_sel_") else visible_sheets(show, folder_id)
            r = export(sheets, fmt, combine, heading, f"Score_sheets_{stamp}", total_only=total_only)
            return r or redirect(back)

        if action in ("mt_sel", "mt_all", "mt_folder"):
            if action == "mt_sel":
                sheets = load(ids)
                name = f"Matric_Total_{stamp}"
            elif action == "mt_all":
                sheets = visible_sheets(show, folder_id)
                name = f"Matric_Total_ALL_{stamp}"
            else:
                fid = f.get("mt_folder", type=int)
                if not fid:
                    flash("Pick a folder first.", "warn")
                    return redirect(back)
                fo = my_folder(fid)
                sheets = visible_sheets("all" if is_reviewer(u) else "mine", fid)
                name = f"Matric_Total_{re.sub(r'[^A-Za-z0-9]+', '_', fo['name'])}"
            r = matric_total(sheets, name)
            return r or redirect(back)

        if action.startswith("filter_"):           # Export by grade / matric
            fmt = action.rsplit("_", 1)[1]
            ORDER = ["A", "AB", "B", "BC", "C", "CD", "D", "E", "F", "ABS", "No ATT"]
            grades = [g for g in ORDER if g in set(f.getlist("f_grade"))]   # 3.0 Nov: several grades at once
            grade = "_".join(g.replace(" ", "") for g in grades)
            wanted = set(matrics_in(f.get("f_matrics", "")))
            if not grades and not wanted:
                flash("Choose a grade or type the matric numbers to export.", "warn")
                return redirect(back)
            sheets = load(ids) if f.get("f_scope") == "ticked" else visible_sheets(show, folder_id)
            if f.get("f_scope") == "ticked" and not ids:
                flash("Select the courses to look in (or choose 'all results in this list').", "warn")
                return redirect(back)

            def keep(r):
                if wanted and r["matric"].upper() not in wanted:
                    return False
                if not grades:
                    return True
                for g in grades:
                    if g == "ABS" and r["total"] is None and not r["no_att"]:
                        return True
                    if g == "No ATT" and r["no_att"]:
                        return True
                    if g not in ("ABS", "No ATT") and r["grade"] == g:
                        return True
                return False
            tag = "_".join(x for x in (f"grade_{grade}" if grade else "", "matrics" if wanted else "") if x)
            r = export(sheets, fmt, combine, heading, f"Students_{re.sub(r'[^A-Za-z0-9]+', '', tag)}_{stamp}",
                       keep=keep, total_only=total_only)
            return r or redirect(back)

        if action.startswith("nopbt_"):           # 3.0 Nov: students with no PBT (absent), course by course or one list
            fmt = action.rsplit("_", 1)[1]
            if fmt not in ("pdf", "docx", "xlsx"):
                abort(400)
            scope = f.get("np_scope") or "ticked"
            if scope == "ticked" and not ids:
                flash("Select the courses first (tick them), or choose 'All in list'.", "warn")
                return redirect(back)
            sheets = load(ids) if scope == "ticked" else visible_sheets(show, folder_id)
            return nopbt_export(sheets, fmt, f.get("np_layout") or "course", heading, f"Absent_students_{stamp}") or redirect(back)

        # ---------------- folders ----------------
        if action == "new_folder":
            name = " ".join(f.get("folder_name", "").split())[:80]
            if not name:
                flash("Type a name for the new folder.", "warn")
            elif db().execute("SELECT 1 FROM folders WHERE owner_id=? AND name=?", (u["id"], name)).fetchone():
                flash(f"You already have a folder called '{name}'.", "warn")
            else:
                cur = db().execute("INSERT INTO folders(owner_id, name, created_at) VALUES(?,?,?)",
                                   (u["id"], name, now()))
                for s in load(ids):
                    db().execute("INSERT OR IGNORE INTO sheet_folders VALUES(?,?)", (cur.lastrowid, s["id"]))
                db().commit()
                flash(f"Folder '{name}' created" + (f" with {len(ids)} result(s)." if ids else "."), "ok")
            return redirect(back)

        if action == "rename_folder":
            fo = my_folder(f.get("target", type=int) or folder_id or 0)
            name = " ".join(f.get("folder_name", "").split())[:80]
            if not name:
                flash("Type the new folder name.", "warn")
            elif db().execute("SELECT 1 FROM folders WHERE owner_id=? AND name=? AND id<>?",
                              (u["id"], name, fo["id"])).fetchone():
                flash(f"You already have a folder called '{name}'.", "warn")
            else:
                db().execute("UPDATE folders SET name=? WHERE id=?", (name, fo["id"]))
                db().commit()
                flash(f"Folder renamed to '{name}'.", "ok")
            return redirect(back)

        if action == "delete_folder":
            fo = my_folder(f.get("target", type=int) or folder_id or 0)
            db().execute("DELETE FROM folders WHERE id=?", (fo["id"],))
            db().commit()
            flash(f"Folder '{fo['name']}' removed. The results inside it are still saved.", "ok")
            return redirect(url_for("saved_work", show=show))

        if action in ("move", "copy"):
            fo = my_folder(f.get("target", type=int) or 0)
            if not ids:
                flash("Select the results to move or copy.", "warn")
                return redirect(back)
            for s in load(ids):
                if action == "move":
                    db().execute("DELETE FROM sheet_folders WHERE sheet_id=? AND folder_id IN"
                                 " (SELECT id FROM folders WHERE owner_id=?)", (s["id"], u["id"]))
                db().execute("INSERT OR IGNORE INTO sheet_folders VALUES(?,?)", (fo["id"], s["id"]))
            db().commit()
            flash(f"{'Moved' if action == 'move' else 'Copied'} {len(ids)} result(s) to '{fo['name']}'.", "ok")
            return redirect(back)

        if action == "remove_from_folder":
            fo = my_folder(folder_id or 0)
            for i in ids:
                db().execute("DELETE FROM sheet_folders WHERE folder_id=? AND sheet_id=?", (fo["id"], i))
            db().commit()
            flash(f"Removed {len(ids)} result(s) from '{fo['name']}' (still saved).", "ok")
            return redirect(back)

        if action.startswith("export_folder_"):
            fmt = action.rsplit("_", 1)[1]
            fid = f.get("target", type=int) or folder_id
            if not fid:
                flash("Pick the folder to export.", "warn")
                return redirect(back)
            fo = my_folder(fid)
            sheets = visible_sheets("all" if is_reviewer(u) else "mine", fid)
            r = export(sheets, fmt, combine, heading, re.sub(r"[^A-Za-z0-9]+", "_", fo["name"]),
                       total_only=total_only)
            return r or redirect(back)

        abort(400)

    # ------------------------------------------------- backup / restore ----
    def scope_owner_ids(u):
        roles = BACKUP_ROLES.get(u["role"], ())
        if roles is None:
            return [r["id"] for r in db().execute("SELECT id FROM users")]
        ids = {u["id"]}
        if roles:
            q = "SELECT id FROM users WHERE role IN (%s)" % ",".join("?" * len(roles))
            ids |= {r["id"] for r in db().execute(q, roles)}
        return sorted(ids)

    def may_own(u, username, role):
        """Can user u restore work belonging to (username, role)?"""
        roles = BACKUP_ROLES.get(u["role"], ())
        if roles is None:
            return True
        if username.lower() == u["username"].lower():
            return True
        existing = db().execute("SELECT role FROM users WHERE username=?", (username,)).fetchone()
        return (existing["role"] if existing else role) in roles

    @app.route("/backups")
    @login_required
    def backups_page():
        u = current_user()
        owners = scope_owner_ids(u)
        q = "SELECT u.full_name, u.username, u.role, (SELECT COUNT(*) FROM sheets WHERE owner_id=u.id) AS n" \
            " FROM users u WHERE u.id IN (%s) ORDER BY u.role, u.full_name" % ",".join("?" * len(owners))
        people = db().execute(q, owners).fetchall()
        return render_template("backups.html", people=people,
                               total=sum(p["n"] for p in people),
                               owners=A.desktop_owner_choices(u) if hasattr(A, "desktop_owner_choices") else [])

    def build_backup(u, owners, full=True):
        """-> (zip bytes, number of sheets, number of accounts, data json text without the time). 3.0 Nov: also used
        for the daily email of each person's own backup (owners = [his id])."""
        ph = ",".join("?" * len(owners))
        users = db().execute(f"SELECT * FROM users WHERE id IN ({ph})", owners).fetchall()
        uname = {r["id"]: r["username"] for r in db().execute("SELECT id, username FROM users")}
        data = {
            "app": A.APP_NAME, "version": A.VERSION, "kind": "tops-backup",
            "created": now(), "made_by": u["username"], "made_by_role": u["role"],
            "users": [{"username": r["username"], "full_name": r["full_name"], "role": r["role"],
                       "password_hash": r["password_hash"]} for r in users],
            "sheets": [], "folders": [],
        }
        for s in db().execute(f"SELECT * FROM sheets s WHERE owner_id IN ({ph})" + A.sheet_scope(u) + " ORDER BY id",
                              owners):
            rec = {k: s[k] for k in SHEET_FIELDS if k in s.keys()}
            rec["owner"] = uname.get(s["owner_id"])
            rec["reviewed_by"] = uname.get(s["reviewed_by"])
            rec["scores"] = [{k: r[k] for k in SCORE_FIELDS if k in r.keys()}
                             for r in A.sheet_scores(s["id"])]
            rec["folders"] = [r["name"] for r in db().execute(
                "SELECT f.name FROM sheet_folders sf JOIN folders f ON f.id=sf.folder_id"
                " WHERE sf.sheet_id=? AND f.owner_id=?", (s["id"], s["owner_id"]))]
            data["sheets"].append(rec)
        for fo in db().execute(f"SELECT * FROM folders WHERE owner_id IN ({ph})", owners):
            data["folders"].append({"owner": uname.get(fo["owner_id"]), "name": fo["name"]})
        data["tab2_defaults"] = {r["username"]: A.persist.get_cfg(db(), r["id"]) for r in users
                                 if A.persist.get_cfg(db(), r["id"])}
        if u["role"] == "admin" and full:
            data["settings"] = {r["key"]: r["value"] for r in db().execute("SELECT * FROM settings")}
        if u["role"] in ("admin", "hod", "examiner") and full:          # department student register
            try:
                data["register"] = [dict(r) for r in db().execute(
                    "SELECT matric, name, programme, mode, entry_session, source FROM register")]
            except Exception:                                  # noqa: BLE001
                pass
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("backup.json", json.dumps(data, indent=1))
            for r in users:
                p = os.path.join(A.SIG_DIR, f"{r['id']}.png")
                if os.path.exists(p):
                    z.write(p, f"signatures/{r['username']}.png")
            if u["role"] == "admin" and full and os.path.exists(A.LOGO_PATH):
                z.write(A.LOGO_PATH, "logo.png")
        same = dict(data, created="")
        return buf.getvalue(), len(data["sheets"]), len(users), json.dumps(same, sort_keys=True, default=str)

    def my_backup(u):
        """3.0 Nov: one person's OWN work only (for the daily email) -> (zip bytes, sheets, fingerprint, file name)."""
        z, n, _, txt = build_backup(u, [u["id"]], full=False)
        import hashlib
        return z, n, hashlib.sha1(txt.encode()).hexdigest(), f"TOPS_backup_{u['username']}_{datetime.now():%Y%m%d_%H%M}.zip"
    A.my_backup = my_backup

    @app.route("/backups/download")
    @login_required
    def backup_download():
        u = current_user()
        owners = scope_owner_ids(u)
        z, n_sheets, n_users, _ = build_backup(u, owners)
        log("backup", detail=f"{n_sheets} sheets, {n_users} accounts")
        db().commit()
        who = {"admin": "EVERYONE", "hod": "DEPARTMENT", "examiner": "DEPARTMENT"}.get(u["role"], u["username"])
        return send_file(io.BytesIO(z), as_attachment=True, mimetype="application/zip",
                         download_name=f"TOPS_backup_{who}_{datetime.now():%Y%m%d_%H%M}.zip")

    @app.route("/backups/restore", methods=["POST"])
    @login_required
    def backup_restore():
        u = current_user()
        file = request.files.get("file")
        if not file or not file.filename:
            flash("Choose a backup file (.zip) first.", "error")
            return redirect(url_for("backups_page"))
        try:
            z = zipfile.ZipFile(io.BytesIO(file.read()))
            data = json.loads(z.read("backup.json").decode("utf-8"))
            assert data.get("kind") == "tops-backup"
        except Exception:                              # noqa: BLE001
            flash("That is not a TOPS Result Web backup file.", "error")
            return redirect(url_for("backups_page"))
        con = db()
        added = replaced = skipped = new_users = 0
        roles_in = {x["username"].lower(): x for x in data.get("users", [])}
        lecturer_mode = BACKUP_ROLES.get(u["role"], ()) == ()

        def owner_for(username):
            nonlocal new_users
            if lecturer_mode:
                return u["id"]               # a lecturer's restore always comes back to them
            info = roles_in.get((username or "").lower(), {})
            if not username or not may_own(u, username, info.get("role", "lecturer")):
                return None
            row = con.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
            if row:
                return row["id"]
            role = info.get("role", "lecturer")
            if role == "admin" and u["role"] != "admin":
                return None
            cur = con.execute(
                "INSERT INTO users(username, full_name, password_hash, role, must_change, created_at)"
                " VALUES(?,?,?,?,0,?)",
                (username, info.get("full_name") or username,
                 info.get("password_hash") or A.generate_password_hash(os.urandom(8).hex()),
                 role, now()))
            new_users += 1
            return cur.lastrowid

        uid_of = {}
        for s in data.get("sheets", []):
            key_user = s.get("owner")
            if key_user not in uid_of:
                uid_of[key_user] = owner_for(key_user)
            owner_id = uid_of[key_user]
            if owner_id is None:
                skipped += 1
                continue
            rev = None
            if s.get("reviewed_by"):
                r = con.execute("SELECT id FROM users WHERE username=?", (s["reviewed_by"],)).fetchone()
                rev = r["id"] if r else None
            have = {d[0] for d in con.execute("SELECT * FROM sheets LIMIT 0").description}
            fields = [k for k in SHEET_FIELDS if k in s and k in have]
            same = A.find_same_sheet(owner_id, s)
            if same:
                con.execute("UPDATE sheets SET " + ", ".join(f"{k}=?" for k in fields) +
                            ", reviewed_by=? WHERE id=?", (*[s[k] for k in fields], rev, same))
                con.execute("DELETE FROM scores WHERE sheet_id=?", (same,))
                sid = same
                replaced += 1
            else:
                cur = con.execute(
                    "INSERT INTO sheets(owner_id, reviewed_by, " + ", ".join(fields) + ") VALUES(?,?," +
                    ",".join("?" * len(fields)) + ")", (owner_id, rev, *[s[k] for k in fields]))
                sid = cur.lastrowid
                added += 1
            score_cols = {d[0] for d in con.execute("SELECT * FROM scores LIMIT 0").description}
            for sc in s.get("scores", []):
                cols = [k for k in SCORE_FIELDS if k in sc and k in score_cols]
                con.execute("INSERT OR REPLACE INTO scores(sheet_id, " + ", ".join(cols) + ") VALUES(?," +
                            ",".join("?" * len(cols)) + ")", (sid, *[sc[k] for k in cols]))
            for fname in s.get("folders", []):
                con.execute("INSERT OR IGNORE INTO folders(owner_id, name, created_at) VALUES(?,?,?)",
                            (owner_id, fname, now()))
                fid = con.execute("SELECT id FROM folders WHERE owner_id=? AND name=?",
                                  (owner_id, fname)).fetchone()["id"]
                con.execute("INSERT OR IGNORE INTO sheet_folders VALUES(?,?)", (fid, sid))
        for fo in data.get("folders", []):              # empty folders too
            oid = uid_of.get(fo.get("owner")) if not lecturer_mode else u["id"]
            if oid:
                con.execute("INSERT OR IGNORE INTO folders(owner_id, name, created_at) VALUES(?,?,?)",
                            (oid, fo["name"], now()))
        for name in z.namelist():                       # signatures
            m = re.match(r"signatures/(.+)\.png$", name)
            if not m:
                continue
            uname = u["username"] if lecturer_mode else m.group(1)
            if lecturer_mode and m.group(1).lower() != data.get("made_by", "").lower():
                continue
            r = con.execute("SELECT id FROM users WHERE username=?", (uname,)).fetchone()
            if r and (lecturer_mode or may_own(u, uname, "lecturer")):
                with open(os.path.join(A.SIG_DIR, f"{r['id']}.png"), "wb") as out:
                    out.write(z.read(name))
        for uname_, cfg_ in (data.get("tab2_defaults") or {}).items():     # remembered Tab 2 settings
            if lecturer_mode and uname_.lower() != data.get("made_by", "").lower():
                continue
            oid = u["id"] if lecturer_mode else uid_of.get(uname_)
            if oid is None and not lecturer_mode:
                r = con.execute("SELECT id FROM users WHERE username=?", (uname_,)).fetchone()
                oid = r["id"] if r and may_own(u, uname_, "lecturer") else None
            if oid:
                A.persist.remember_cfg(con, oid, cfg_)
        reg_n = 0
        if u["role"] in ("admin", "hod", "examiner"):
            for r in data.get("register") or []:
                cur = con.execute(
                    "INSERT INTO register(matric, name, programme, mode, entry_session, source, updated_at)"
                    " VALUES(?,?,?,?,?,?,?) ON CONFLICT(matric) DO UPDATE SET name=excluded.name,"
                    " programme=excluded.programme, mode=excluded.mode, entry_session=excluded.entry_session",
                    (r["matric"], r["name"], r["programme"], r["mode"], r["entry_session"],
                     r.get("source", "backup"), now()))
                reg_n += cur.rowcount
        if u["role"] == "admin":
            for k, v in (data.get("settings") or {}).items():
                con.execute("INSERT OR REPLACE INTO settings(key, value) VALUES(?,?)", (k, v))
            if "logo.png" in z.namelist():
                with open(A.LOGO_PATH, "wb") as out:
                    out.write(z.read("logo.png"))
        log("restore", detail=f"{file.filename}: +{added} new, {replaced} replaced, {skipped} skipped")
        con.commit()
        msg = f"Restore finished: {added} result(s) added, {replaced} replaced (no duplicates)."
        if new_users:
            msg += f" {new_users} account(s) re-created."
        if reg_n:
            msg += f" Student register: {reg_n} student(s) restored."
        if skipped:
            msg += f" {skipped} skipped (outside what your role may restore)."
        flash(msg, "warn" if skipped else "ok")
        return redirect(url_for("backups_page"))

    # ------------------------------------------------- Stage 2 tools -------
    def matrics_from_request():
        text = request.form.get("matrics", "")
        file = request.files.get("file")
        found = matrics_in(text)
        if file and file.filename:
            try:
                rows = A.read_table(file)
                for row in rows:
                    for v in matrics_in(" ".join(str(c) for c in row)):
                        if v not in found:
                            found.append(v)
            except Exception as exc:             # noqa: BLE001
                flash(f"Could not read {file.filename}: {exc}", "error")
        return found

    def rows_for_matrics(matrics):
        """Every saved row of these students in this user's saved results."""
        u = current_user()
        if not matrics:
            return []
        ph = ",".join("?" * len(matrics))
        return db().execute(
            "SELECT sc.*, s.id AS sid, s.course_code, s.course_title, s.level, s.session, s.semester,"
            " s.programme, s.status, s.owner_id FROM scores sc JOIN sheets s ON s.id=sc.sheet_id"
            f" WHERE s.owner_id=? AND UPPER(REPLACE(sc.matric,' ','')) IN ({ph})"
            " ORDER BY sc.matric, s.session DESC, s.course_code", (u["id"], *matrics)).fetchall()

    def editable(sheet_row):
        return sheet_row["status"] in ("DRAFT", "RETURNED")

    @app.route("/saved/adjust", methods=["GET", "POST"])
    @login_required
    def saved_adjust():
        """Adjust Saved Marks: change CA / TEST / CBT of chosen students straight inside
        their saved results, course by course, without opening each result."""
        f = request.form
        matrics = matrics_from_request() if request.method == "POST" else matrics_in(request.args.get("m", ""))
        if f.get("action") == "clear":
            return redirect(url_for("saved_adjust"))
        if f.get("action") == "save":
            matrics = matrics_in(f.get("keep", ""))
            changes = {}                           # sid -> {matric: {col: value}}
            bad = 0
            for key in f:
                m = re.match(r"v_(\d+)_(ca|test|cbt)_(.+)$", key)
                if not m:
                    continue
                sid, col, matric = int(m.group(1)), m.group(2), m.group(3)
                new, old = f.get(key, "").strip(), f.get(f"o_{sid}_{col}_{matric}", "").strip()
                if new == old or new == "":
                    continue
                val = A.to_num(new)
                if val is None or val < 0:
                    bad += 1
                    continue
                changes.setdefault(sid, {}).setdefault(matric, {})[col] = val
            done, capped, locked = 0, 0, []
            for sid, per in changes.items():
                s = A.get_sheet(sid)
                if s["owner_id"] != current_user()["id"] or not editable(s):
                    locked.append(s["course_code"])
                    continue
                cfg = A.sheet_cfg(s)
                rows = [A.row_source(r) for r in A.sheet_scores(sid)]
                for src in rows:
                    want = per.get(src["matric"])
                    if not want:
                        continue
                    for col, val in want.items():
                        mx = float(cfg.get(col + "_max") or 0)
                        if mx and val > mx:
                            val, capped = mx, capped + 1
                        base = val - float(cfg.get("adj_" + col) or 0)   # adjust-for-all is added back on top
                        if src["mode"] == "direct":
                            src[col] = base
                            src["total_given"] = None      # marks changed: Total is added up again
                        else:
                            src[col + "_ov"] = base
                        done += 1
                A.save_rows(s, rows)
                log("adjust saved marks", sid, json.dumps(per))
            db().commit()
            msg = f"Saved {done} change(s); totals and grades recomputed."
            if capped:
                msg += f" {capped} value(s) were above the course limit and were held at the limit."
            if bad:
                msg += f" {bad} box(es) had an invalid number and were ignored."
            if done or not locked:
                flash(msg if done else "Nothing was changed.", "warn" if (capped or bad or not done) else "ok")
            if locked:
                flash("Not changed (submitted / approved): " + ", ".join(sorted(set(locked))), "warn")
            return redirect(url_for("saved_adjust", m=" ".join(matrics)))
        rows = rows_for_matrics(matrics)
        found = {r["matric"].upper().replace(" ", "") for r in rows}
        missing = [m for m in matrics if m not in found]
        limits = {}
        for r in rows:
            if r["sid"] not in limits:
                cfg = A.sheet_cfg(A.get_sheet(r["sid"]))
                limits[r["sid"]] = {k: cfg[k + "_max"] for k in ("ca", "test", "cbt")}
        return render_template("adjust_saved.html", matrics=matrics, rows=rows, missing=missing,
                               limits=limits, editable=editable)

    @app.route("/saved/edit-names", methods=["GET", "POST"])
    @login_required
    def saved_edit_names():
        """Edit Matric / Name: fix a wrong matric number or a misspelt name in saved results."""
        u = current_user()
        f = request.form
        term = (f.get("term") if request.method == "POST" else request.args.get("term", "")) or ""
        term = term.strip()
        if f.get("action") == "save":
            changed, clash, locked = 0, [], []
            everywhere = bool(f.get("everywhere"))
            for key in f:
                m = re.match(r"m_(\d+)$", key)
                if not m:
                    continue
                rid = int(m.group(1))
                r = db().execute("SELECT sc.*, s.owner_id, s.status, s.course_code FROM scores sc"
                                 " JOIN sheets s ON s.id=sc.sheet_id WHERE sc.id=?", (rid,)).fetchone()
                if not r or r["owner_id"] != u["id"]:
                    continue
                new_m = " ".join(f.get(f"m_{rid}", "").upper().split())
                new_n = " ".join(f.get(f"n_{rid}", "").upper().split())
                if not new_m or (new_m == r["matric"] and new_n == r["name"]):
                    continue
                if r["status"] not in ("DRAFT", "RETURNED"):
                    locked.append(r["course_code"])
                    continue
                if new_m != r["matric"] and db().execute(
                        "SELECT 1 FROM scores WHERE sheet_id=? AND matric=? AND id<>?",
                        (r["sheet_id"], new_m, rid)).fetchone():
                    clash.append(f"{new_m} in {r['course_code']}")
                    continue
                db().execute("UPDATE scores SET matric=?, name=? WHERE id=?", (new_m, new_n, rid))
                db().execute("UPDATE sheets SET updated_at=? WHERE id=?", (now(), r["sheet_id"]))
                changed += 1
                if everywhere and new_n != r["name"]:   # same student's name in all my other results
                    n2 = db().execute(
                        "UPDATE scores SET name=? WHERE matric=? AND id<>? AND sheet_id IN"
                        " (SELECT id FROM sheets WHERE owner_id=? AND status IN ('DRAFT','RETURNED'))",
                        (new_n, new_m, rid, u["id"])).rowcount
                    changed += n2
                log("edit matric/name", r["sheet_id"], f"{r['matric']} {r['name']} -> {new_m} {new_n}")
            db().commit()
            flash(f"Saved {changed} correction(s)." if changed else "Nothing was changed.", "ok" if changed else "warn")
            if clash:
                flash("Not changed — that matric number is already on the same sheet: " + "; ".join(clash), "error")
            if locked:
                flash("Not changed (submitted / approved): " + ", ".join(sorted(set(locked))), "warn")
            return redirect(url_for("saved_edit_names", term=term))
        rows = []
        if term:
            like = f"%{term.upper()}%"
            rows = db().execute(
                "SELECT sc.*, s.course_code, s.level, s.session, s.semester, s.status, s.programme"
                " FROM scores sc JOIN sheets s ON s.id=sc.sheet_id WHERE s.owner_id=?"
                " AND (UPPER(sc.matric) LIKE ? OR UPPER(sc.name) LIKE ?)"
                " ORDER BY sc.matric, s.session DESC, s.course_code LIMIT 400", (u["id"], like, like)).fetchall()
        return render_template("edit_names.html", term=term, rows=rows)
