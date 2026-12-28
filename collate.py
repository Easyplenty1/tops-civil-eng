"""SUPPLEMENTARY students and COLLATE lecturer results (v3.9) — as in the desktop Result Manager.

Supplementary   On a result that is still a Draft / Returned: add late students from a file (Excel, CSV,
                Word, PDF — every matric number found) or typed "MATRIC  NAME" lines. New students are
                added (no score yet = ABS until scored), a blank or different name of an existing student
                is updated, nobody appears twice.
Collate         In Load Saved Work: choose all the lecturers' result files at once (Word / Excel / PDF score
                sheets). Each file becomes a saved result — course, session, semester, level and mode read
                from its heading (anything missing is taken from the boxes on the form), CA / TEST / CBT /
                PBT / Total kept exactly as given — and is filed into the folder you name. A course already
                saved for that session is replaced, never doubled; approved results are never touched.
"""
import re


def register(A):
    from flask import flash, redirect, request, url_for

    app, db, now, log = A.app, A.db, A.now, A.log

    def norm(m):
        return re.sub(r"\s+", "", str(m or "")).upper()

    def people_from(file=None, text=""):
        """[(matric, name)] from a file and / or typed lines."""
        out = []
        if file is not None and file.filename:
            rows, _lines = A.read_file(file)
            try:
                _, headers, start = A.find_header(rows)
                m = A.guess_mapping(headers)
                body = A.data_rows(rows, start, m["matric"])
                for r in body:
                    mt = r[m["matric"]] if m["matric"] < len(r) else ""
                    nm = r[m["name"]] if "name" in m and m["name"] < len(r) else ""
                    out.append((norm(mt), " ".join(str(nm or "").split())))
            except (ValueError, KeyError):
                for r in rows:                              # no heading: any cell that looks like a matric
                    cells = [str(c or "").strip() for c in r]
                    for j, c in enumerate(cells):
                        if re.fullmatch(r"\d{2}\s*[A-Za-z]{2,5}\s*\d{2,4}", c):
                            rest = [x for x in cells[j + 1:] if x and not re.fullmatch(r"[\d.]+", x)]
                            out.append((norm(c), rest[0] if rest else ""))
                            break
        for ln in (text or "").splitlines():
            mm = re.match(r"\s*(\d{2}\s*[A-Za-z]{2,5}\s*\d{2,4})[\s,;:-]*(.*)$", ln)
            if mm:
                out.append((norm(mm.group(1)), " ".join(mm.group(2).split())))
        seen, res = set(), []
        for mt, nm in out:
            if mt and any(ch.isdigit() for ch in mt) and mt not in seen:
                seen.add(mt)
                res.append((mt, nm))
        return res

    @app.route("/sheet/<int:sheet_id>/supplementary", methods=["POST"])
    @A.login_required
    def sheet_supplementary(sheet_id):
        s = A.get_sheet(sheet_id, for_edit=True)
        back = request.form.get("back") or "results"
        if s is None:
            return redirect(url_for("sheet_view", sheet_id=sheet_id))
        try:
            ppl = people_from(request.files.get("file"), request.form.get("text", ""))
        except Exception as exc:                            # noqa: BLE001
            flash(f"Could not read the file: {exc}", "error")
            return redirect(url_for("sheet_view", sheet_id=sheet_id, tab=back))
        if not ppl:
            flash("No matric numbers found — upload a list or type one student per line (MATRIC NAME).", "warn")
            return redirect(url_for("sheet_view", sheet_id=sheet_id, tab=back))
        rows = [A.row_source(r) for r in A.sheet_scores(sheet_id)]
        have = {r["matric"].upper(): r for r in rows}
        added = renamed = 0
        proj = (s["course_type"] or "") == "PROJECT"
        for mt, nm in ppl:
            cur = have.get(mt)
            if cur:
                if nm and nm.upper() != (cur.get("name") or "").upper():
                    cur["name"] = nm
                    renamed += 1
                continue
            new = ({"matric": mt, "name": nm, "mode": "direct"} if proj else
                   {"matric": mt, "name": nm, "mode": "formula", "pbt_raw": None})
            rows.append(new)
            have[mt] = new
            added += 1
        A.save_rows(s, rows)
        log("supplementary students", sheet_id, f"+{added} ~{renamed}")
        db().commit()
        flash(f"Supplementary: {added} student(s) added, {renamed} name(s) updated — the sheet now has "
              f"{len(rows)} student(s). New students show ABS until you enter their scores.", "ok")
        return redirect(url_for("sheet_view", sheet_id=sheet_id, tab=back))

    # ------------------------------------------------------------- collate ----
    @app.route("/saved/collate", methods=["POST"])
    @A.login_required
    def saved_collate():
        u = A.current_user()
        f = request.form
        files = [x for x in request.files.getlist("files") if x and x.filename
                 and re.search(r"\.(docx|xlsx|xlsm|xls|csv|pdf)$", x.filename, re.I)
                 and not re.search(r"(^|[\\/])~\$", x.filename)]     # a whole folder: result files only
        if not files:
            flash("Choose the lecturers' result files (you can select many at once).", "warn")
            return redirect(url_for("saved_work"))
        dflt = {"session": (f.get("session") or "").strip(), "semester": f.get("semester") or "",
                "level": (f.get("level") or "").strip(), "programme": f.get("programme") or ""}
        folder = " ".join((f.get("folder") or "").split())[:80]
        fid = None
        if folder:
            r = db().execute("SELECT id FROM folders WHERE owner_id=? AND name=?", (u["id"], folder)).fetchone()
            fid = r[0] if r else db().execute("INSERT INTO folders(owner_id, name, created_at) VALUES(?,?,?)",
                                              (u["id"], folder, now())).lastrowid
        filed, skipped = [], []
        for file in files:
            name = file.filename
            try:
                rows, lines = A.read_file(file)
                info, _src = A.heading_info(rows, lines)
                _, headers, start = A.find_header(rows)
                m = A.guess_mapping(headers)
                if "matric" not in m:
                    raise ValueError("no Matric No. column")
                body = A.data_rows(rows, start, m["matric"])
            except Exception as exc:                        # noqa: BLE001
                skipped.append(f"{name} — {exc}")
                continue
            v = {k: info.get(k) or dflt.get(k) or "" for k in ("session", "semester", "level", "programme")}
            v["course_code"] = info.get("course_code") or ""
            if not v["course_code"]:
                mm = re.search(r"([A-Z]{3})\s*_?(\d{3})", name.upper())
                v["course_code"] = f"{mm.group(1)} {mm.group(2)}" if mm else ""
            missing = [k.replace("_", " ") for k in ("course_code", "session", "semester", "level") if not v[k]]
            if missing:
                skipped.append(f"{name} — could not tell the {', '.join(missing)} (fill the boxes and collate it again)")
                continue
            if v["semester"] not in ("First", "Second"):
                v["semester"] = "Second" if re.search(r"2|SECOND", str(v["semester"]).upper()) else "First"
            same = A.find_same_sheet(u["id"], v)
            if same:
                old = A.get_sheet(same)
                if old["status"] in ("SUBMITTED", "APPROVED"):
                    skipped.append(f"{name} — {v['course_code']} is already {old['status'].lower()}; not replaced")
                    continue
                sid = same
                db().execute("UPDATE sheets SET course_title=COALESCE(NULLIF(?,''),course_title), units=?, updated_at=?"
                             " WHERE id=?", (info.get("course_title") or "", int(info.get("units") or old["units"] or 2),
                                             now(), sid))
            else:
                sid = db().execute(
                    "INSERT INTO sheets(owner_id, session, semester, level, programme, course_code, course_title, units,"
                    " institution, department, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (u["id"], v["session"], v["semester"], v["level"], v["programme"], v["course_code"],
                     info.get("course_title") or "", int(info.get("units") or 2), A.setting("institution"),
                     info.get("department") or A.setting("department"), now(), now())).lastrowid

            def cell(row, key):
                j = m.get(key)
                return row[j] if j is not None and j < len(row) else None
            recs = [{"matric": str(cell(r, "matric")).strip(), "name": cell(r, "name") or "", "mode": "direct",
                     "ca": cell(r, "ca"), "test": cell(r, "test"), "cbt": cell(r, "cbt"), "pbt": cell(r, "pbt"),
                     "total_given": cell(r, "total")} for r in body]
            tots = [A.to_num(x["total_given"]) for x in recs]
            if any(t is not None and t > 85 for t in tots):      # v4.0: totals are kept exactly as given
                db().execute("UPDATE sheets SET total_cap=100 WHERE id=?", (sid,))
            count, _d = A.save_rows(A.get_sheet(sid), recs)
            if fid:
                db().execute("INSERT OR IGNORE INTO sheet_folders VALUES(?,?)", (fid, sid))
            filed.append(f"{v['course_code']} ({count})")
        log("collate", detail=f"{len(filed)} filed, {len(skipped)} skipped" + (f" -> {folder}" if folder else ""))
        db().commit()
        if filed:
            flash(f"✅ Collated {len(filed)} result(s)" + (f" into folder “{folder}”" if folder else "") + ": "
                  + ", ".join(filed) + ".", "ok")
        if skipped:
            flash("Skipped: " + " · ".join(skipped[:12]) + (f" …and {len(skipped) - 12} more" if len(skipped) > 12 else ""),
                  "warn")
        return redirect(url_for("saved_work", folder=fid) if fid else url_for("saved_work"))


def register_approve(A):
    """v3.9.2: HOD / Admin / Examiner approve every result in a folder of their choice in one click."""
    from flask import abort, flash, redirect, request, url_for

    app, db, now, log = A.app, A.db, A.now, A.log

    def all_folders():
        return db().execute(
            "SELECT f.id, f.name, u.full_name AS owner, (SELECT COUNT(*) FROM sheet_folders sf JOIN sheets s"
            " ON s.id=sf.sheet_id WHERE sf.folder_id=f.id AND s.status<>'APPROVED') AS waiting,"
            " (SELECT COUNT(*) FROM sheet_folders WHERE folder_id=f.id) AS n"
            " FROM folders f JOIN users u ON u.id=f.owner_id ORDER BY f.name").fetchall()
    A.all_folders = all_folders
    app.add_template_global(lambda: all_folders() if A.is_reviewer() else [], "approve_folders")

    @app.route("/saved/approve-all", methods=["POST"])
    @A.login_required
    def saved_approve_all():
        u = A.current_user()
        if not A.is_reviewer(u):
            abort(403)
        fid = request.form.get("folder_id", type=int)
        back = url_for("saved_work", folder=fid) if fid else url_for("saved_work")
        if not fid:
            flash("Choose the folder to approve.", "warn")
            return redirect(url_for("saved_work"))
        if not A.has_signature(u["id"]):
            flash("Upload your signature under My Account before approving.", "error")
            return redirect(back)
        sheets = db().execute("SELECT s.*, o.full_name AS owner_name FROM sheets s JOIN sheet_folders sf"
                              " ON sf.sheet_id=s.id JOIN users o ON o.id=s.owner_id WHERE sf.folder_id=?", (fid,)).fetchall()
        done, skipped = [], []
        for s in sheets:
            if s["status"] == "APPROVED":
                continue
            n = db().execute("SELECT COUNT(*) FROM scores WHERE sheet_id=?", (s["id"],)).fetchone()[0]
            if not n:
                skipped.append(f"{s['course_code']} (no students)")
                continue
            if s["status"] in ("DRAFT", "RETURNED") and s["owner_id"] != u["id"]:
                skipped.append(f"{s['course_code']} ({s['owner_name']} has not submitted it)")
                continue
            db().execute("UPDATE sheets SET status='APPROVED', submitted_at=COALESCE(submitted_at, ?), reviewed_by=?,"
                         " reviewed_at=?, note=?, updated_at=?, approval_seen=0 WHERE id=?",
                         (now(), u["id"], now(), "Approved with the folder.", now(), s["id"]))
            A.comments.add(db(), s["id"], u["id"], "Approved and signed (approve all in folder).", "approve")
            log("approve (folder)", s["id"], "")
            done.append(s["course_code"])
        db().commit()
        fo = db().execute("SELECT name FROM folders WHERE id=?", (fid,)).fetchone()
        if done:
            flash(f"✅ Approved {len(done)} result(s) in “{fo['name'] if fo else ''}”: {', '.join(done)}. "
                  "They now count in the Detail Result Sheet and reports.", "ok")
        elif not skipped:
            flash("Everything in that folder is already approved.", "ok")
        if skipped:
            flash("Not approved: " + "; ".join(skipped), "warn")
        return redirect(back)
