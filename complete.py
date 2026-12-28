"""v4.7 — results sent BEFORE the 'complete results only' rule (v4.6) with totals only.

Automatically, every time the app starts (and whenever the HOD opens Received results):
1. the missing CA / TEST / CBT / PBT are looked for where the lecturer already gave them — the file he uploaded
   (read again) and his other copies of the same course this semester (saved work / drafts). A student's scores are
   filled only when they add up to the total he sent, so a total and grade never change.
2. a result that is still missing scores is marked '⚠ Totals only' for the HOD, and the lecturer is told once
   (🔔) to complete it — '✏ Correct and resend' opens a copy with his totals; sending it replaces the old one."""
import os


def register(A):
    from flask import url_for

    db, now = A.db, A.now

    def num(v):
        try:
            return None if v in (None, "") else float(str(v).strip())
        except ValueError:
            return None

    def ncode(c):
        return "".join((c or "").upper().split())

    def from_original(s):
        """{matric: {ca, test, cbt, pbt}} from the lecturer's own uploaded file."""
        p = s["orig_path"]
        if not p or not os.path.exists(p):
            return {}
        from werkzeug.datastructures import FileStorage
        try:
            with open(p, "rb") as fh:
                rows, _ = A.read_file(FileStorage(stream=fh, filename=s["orig_name"] or os.path.basename(p)))
            _, headers, start = A.find_header(rows)
            m = A.guess_mapping(headers)
        except Exception:                                   # noqa: BLE001 - a file that can't be read gives nothing
            return {}
        if "pbt" not in m and "exam" in m:
            m["pbt"] = m["exam"]
        if "matric" not in m or not any(k in m for k in ("ca", "test", "cbt", "pbt")):
            return {}
        out = {}
        for r in rows[start:]:
            def cell(k):
                i = m.get(k)
                return None if i is None or i >= len(r) else r[i]
            mat = "".join(str(cell("matric") or "").upper().split())
            if mat:
                out[mat] = {k: num(cell(k)) for k in ("ca", "test", "cbt", "pbt")}
        return out

    def from_copies(s):
        """{matric: parts} from the lecturer's other copies of this course in the same semester."""
        out = {}
        for o in db().execute("SELECT id FROM sheets WHERE owner_id=? AND id<>? AND session=? AND semester=?"
                              " AND REPLACE(UPPER(course_code),' ','')=? ORDER BY id DESC",
                              (s["owner_id"], s["id"], s["session"], s["semester"], ncode(s["course_code"]))):
            for r in db().execute("SELECT matric, ca, test, cbt, pbt FROM scores WHERE sheet_id=?", (o["id"],)):
                out.setdefault(r["matric"].upper(), {k: r[k] for k in ("ca", "test", "cbt", "pbt")})
        return out

    def complete(s):
        """Fill what can be filled -> students still missing scores."""
        miss = A.missing_parts(s, A.sheet_scores(s["id"]))
        if not miss:
            return []
        sources = [from_original(s), from_copies(s)]
        filled = 0
        for r in A.sheet_scores(s["id"]):
            m = r["matric"].upper()
            if m not in {x for x, _ in miss}:
                continue
            for src in sources:
                p = src.get(m)
                if not p:
                    continue
                parts = {k: (r[k] if r[k] is not None else p.get(k)) for k in ("ca", "test", "cbt", "pbt")}
                if any(v is None for v in parts.values()) or r["total"] is None:
                    continue
                if abs(sum(parts.values()) - float(r["total"])) > 1.0:   # must add up to the total he sent
                    continue
                db().execute("UPDATE scores SET ca=?, test=?, cbt=?, pbt=? WHERE id=?",
                             (parts["ca"], parts["test"], parts["cbt"], parts["pbt"], r["id"]))
                filled += 1
                break
        if filled:
            A.log("sent result completed", s["id"], f"{filled} student(s) filled from the lecturer's own file / copies")
        return A.missing_parts(s, A.sheet_scores(s["id"]))

    def check_all():
        out = {}
        for s in db().execute("SELECT * FROM sheets WHERE status='APPROVED' ORDER BY id").fetchall():
            left = complete(s)
            out[s["id"]] = len(left)
            key = f"v47_asked_{s['id']}"
            if left and not db().execute("SELECT 1 FROM settings WHERE key=?", (key,)).fetchone():
                A.notify_staff(s["owner_id"], f"The HOD needs the COMPLETE result of {s['course_code']} {s['level']} "
                               f"({s['semester']} {s['session']}): {len(left)} student(s) have only a total. Open it and "
                               "press ✏ Correct and resend — fill CA, TEST, CBT and PBT and send it again.",
                               url_for("sheet_view", sheet_id=s["id"], tab="results"), "⚠")
                db().execute("INSERT OR REPLACE INTO settings(key, value) VALUES(?, ?)", (key, now()))
        # v5.0: lecturers whose results are with the HOD but who never added a signature are told once
        for o in db().execute("SELECT owner_id, COUNT(*) AS n FROM sheets WHERE status='APPROVED' GROUP BY owner_id"):
            key = f"v50_sig_{o['owner_id']}"
            if not A.lecturer_sig_file(o["owner_id"]) and \
                    not db().execute("SELECT 1 FROM settings WHERE key=?", (key,)).fetchone():
                A.notify_staff(o["owner_id"], f"Your signature is missing from {o['n']} result(s) the HOD has received."
                               " Add it now — it appears on all of them at once.", url_for("sign_first"), "✍")
                db().execute("INSERT OR REPLACE INTO settings(key, value) VALUES(?, ?)", (key, now()))
        db().commit()
        return out

    A.complete_check = check_all

    def v53_absent_everywhere():
        """v5.3 (once): the rule 'PBT empty = did not write the exam' is applied to the results already in the app
        too (also sent and desktop-restored ones): every box empty, grade ABS — and the students' copies follow."""
        if db().execute("SELECT 1 FROM settings WHERE key='v53_abs'").fetchone():
            return 0
        rows = db().execute(
            "SELECT sc.id, sc.matric, s.id AS sid, s.course_code, s.session, s.semester, s.status, s.released_at"
            " FROM scores sc JOIN sheets s ON s.id=sc.sheet_id WHERE sc.mode='direct' AND sc.pbt IS NULL"
            " AND sc.total_given IS NULL AND (sc.ca IS NOT NULL OR sc.test IS NOT NULL OR sc.cbt IS NOT NULL"
            " OR sc.total IS NOT NULL)").fetchall()
        for r in rows:
            db().execute("UPDATE scores SET ca=NULL, test=NULL, cbt=NULL, prac=NULL, pbt=NULL, total=NULL, grade='',"
                         " gp=NULL WHERE id=?", (r["id"],))
            db().execute("DELETE FROM student_results_saved WHERE UPPER(matric)=? AND session=? AND semester=?"
                         " AND REPLACE(UPPER(code),' ','')=? AND batch IS NULL",
                         (r["matric"].upper(), r["session"], r["semester"], ncode(r["course_code"])))
        if rows:
            A.log("v5.3 empty PBT = ABS", None, f"{len(rows)} student row(s) in {len({r['sid'] for r in rows})} result(s)")
        db().execute("INSERT OR REPLACE INTO settings(key, value) VALUES('v53_abs', ?)", (now(),))
        db().commit()
        return len(rows)

    A.v53_absent_everywhere = v53_absent_everywhere

    def parts_missing(sheet_id):
        """How many students of a sent result have only a total (for the ⚠ tag)."""
        s = db().execute("SELECT * FROM sheets WHERE id=?", (sheet_id,)).fetchone()
        return len(A.missing_parts(s, A.sheet_scores(sheet_id))) if s and s["status"] == "APPROVED" else 0

    A.app.add_template_global(parts_missing, "parts_missing")

    with A.app.test_request_context("/"):                   # once at start: fill + mark + tell the lecturers
        try:
            v53_absent_everywhere()
            check_all()
        except Exception as exc:                             # noqa: BLE001 - never stop the app from starting
            print("v4.7 complete check:", exc)
