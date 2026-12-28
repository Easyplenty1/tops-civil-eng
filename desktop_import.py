"""Restore a backup made by the DESKTOP app (Civil Engineering Result Manager).

The desktop file is  ResultApp_Backup_<DEPT>_<date>.json  (Admin -> Backup to File), an
automatic snapshot from  ...\\CivilEngResultManager\\auto_backups\\  or app_data.json.

What comes across
  work_saves         -> one saved result each (Load Saved Work), with its Tab 2 percentages,
                        max limits and bonuses (as the Tab 3 "adjust for all" values).
                        Every student's CA / TEST / CBT / PBT / Total / Grade is checked against
                        the desktop's final figures; private adjustments become per-student marks.
  folder / custom_folders -> Load Saved Work folders
  student_registers  -> Student Register (names already corrected on the web are kept)
  formula            -> the owner's Tab 2 starting values for new sheets
  sig_b64            -> the owner's signature (only when they have none yet)
  current_results    -> also imported when that course is not among the work saves
Skipped: tab4_saves (they are auto-snapshots of the same courses), attendance PINs, question bank.
"""
import base64
import json
import os
import re
from datetime import datetime

import heading as heading_mod
from grading import DEFAULT_CFG, compute_row, to_num

SEM_FIRST = re.compile(r"\bFIRST\b|\b1ST\b", re.I)
SEM_SECOND = re.compile(r"\bSECOND\b|\b2ND\b", re.I)
PT_RE = re.compile(r"PART\s*-?\s*TIME", re.I)
FT_RE = re.compile(r"FULL\s*-?\s*TIME", re.I)
LEVEL_RE = re.compile(r"\b(HND|ND)\s*(I{1,2}|[12])\b", re.I)


def is_desktop_backup(d):
    return isinstance(d, dict) and isinstance(d.get("work_saves"), list) and (
        "backup_version" in d or "tab4_saves" in d or "student_registers" in d)


def _n(v):
    x = to_num(v)
    return 0.0 if x is None else x


def _when(text):
    t = " ".join(str(text or "").split())
    for fmt in ("%d %b %Y %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%d %b %Y"):
        try:
            return datetime.strptime(t, fmt)
        except ValueError:
            pass
    return None


def course_of(w, heading=None):
    """Course information of one desktop work save."""
    lvl_text = " ".join(str(w.get("level") or "").split())
    sem_text = f"{w.get('semester') or ''} {lvl_text} {w.get('name') or ''}"
    matrics = [r.get("matric") for r in (w.get("results") or [])[:40]]
    info = {}
    if heading:
        info, _ = heading.detect([lvl_text, f"COURSE CODE: {w.get('code') or ''}"], matrics)
    m = LEVEL_RE.search(lvl_text) or LEVEL_RE.search(str(w.get("name") or ""))
    level = (f"{m.group(1).upper()} " + {"1": "I", "2": "II"}.get(m.group(2), m.group(2).upper())) if m \
        else (info.get("level") or lvl_text)
    if SEM_SECOND.search(sem_text):
        semester = "Second"
    elif SEM_FIRST.search(sem_text):
        semester = "First"
    else:
        semester = info.get("semester") or "First"
    if PT_RE.search(lvl_text):
        programme = "Part Time"
    elif FT_RE.search(lvl_text):
        programme = "Full Time"
    else:
        programme = info.get("programme") or ""
    c = w.get("course") or {}
    code = re.sub(r"^([A-Z]+)\s*-?\s*(\d)", r"\1 \2", " ".join(str(w.get("code") or "").upper().split()))
    return {"session": str(w.get("session") or "").strip(), "semester": semester, "level": level,
            "programme": programme, "course_code": code,
            "course_title": " ".join(str(w.get("title") or "").split()),
            "institution": str(c.get("inst") or "").strip(),
            "department": str(c.get("dept") or "").strip()}


def cfg_of(w):
    """Tab 2 settings + bonuses of one desktop work save, in the web app's keys."""
    c = w.get("cfg") or {}
    fs = w.get("full_state") or {}
    fo, at, bo = fs.get("formula") or {}, fs.get("attendance") or {}, fs.get("bonuses") or {}
    ex = fs.get("export_settings") or {}

    def pick(*vals):
        for v in vals:
            if to_num(v) is not None:
                return to_num(v)
        return 0.0
    use_prac = bool(c.get("use_practical") or fo.get("use_practical"))
    cfg = dict(DEFAULT_CFG)
    cfg.update(
        pbt_denom=pick(c.get("pbt_pct_denom"), fo.get("exam_pct"), 100) or 100.0,
        ca_pct=pick(c.get("ca_pct"), fo.get("ca_pct")),
        test_pct=pick(c.get("test_pct"), fo.get("test_pct")),
        cbt_pct=pick(c.get("cbt_pct"), fo.get("cbt_pct")),
        use_prac=1 if use_prac else 0,
        prac_pct=pick(c.get("practical_pct"), fo.get("practical_pct")),
        ca_max=pick(c.get("ca_max")), test_max=pick(c.get("test_max")), cbt_max=pick(c.get("cbt_max")),
        adj_ca=pick(c.get("ca_bonus"), bo.get("ca")), adj_test=pick(c.get("test_bonus"), bo.get("test")),
        adj_cbt=pick(c.get("cbt_bonus"), bo.get("cbt")), adj_prac=pick(c.get("prac_bonus"), bo.get("practical")),
        adj_total=pick(c.get("tot_bonus"), ex.get("total_bonus")),
        att_threshold=pick(c.get("att_threshold"), at.get("att_threshold"), 70),
        formula_fill=1,                  # 3.0 Nov: checked the same way the sheet will work it out
    )
    totals = [_n(r.get("total")) for r in (w.get("results") or [])]
    cfg["total_cap"] = 100.0 if totals and max(totals) > 85 else 85.0
    return cfg


def _want(r):
    return (_n(r.get("ca")), _n(r.get("test")), _n(r.get("cbt")), _n(r.get("pbt")),
            _n(r.get("total")), str(r.get("grade") or "").strip().upper())


def _got(o):
    return tuple(float(o[k] or 0) for k in ("ca", "test", "cbt", "pbt", "total")) + (o["grade"],)


def rows_of(w, cfg, round_up=True):
    """Web score rows that reproduce the desktop's final marks. Returns (rows, exact, total)."""
    out, exact = [], 0
    for r in w.get("results") or []:
        matric = " ".join(str(r.get("matric") or "").split()).upper().replace(" ", "")
        if not matric:
            continue
        name = " ".join(str(r.get("name") or "").split()).upper()
        pbt_raw = to_num(r.get("pbt_raw"))
        fin = {k: to_num(r.get(k)) for k in ("ca", "test", "cbt", "pbt")}
        base = {k: (None if fin[k] is None else round(fin[k] - cfg["adj_" + k], 2)) for k in ("ca", "test", "cbt")}
        base0 = {k: round((fin[k] or 0) - cfg["adj_" + k], 2) for k in ("ca", "test", "cbt")}
        cands = []
        if pbt_raw is not None:
            cands.append({"mode": "formula", "pbt_raw": pbt_raw})
            cands.append({"mode": "formula", "pbt_raw": pbt_raw,
                          **{k + "_ov": base[k] for k in ("ca", "test", "cbt")}})
        cands.append({"mode": "direct", **base, "pbt": fin["pbt"]})
        cands.append({"mode": "direct", **base0, "pbt": fin["pbt"]})
        want, pick = _want(r), None
        for c in cands:
            if _got(compute_row(c, cfg, round_up)) == want:
                pick = c
                exact += 1
                break
        pick = pick or cands[-2]
        out.append({"matric": matric, "name": name, **pick})
    return out, exact, len(out)


def plan(data, heading=None, round_up=True):
    """Everything the restore will do, without touching the database."""
    saves = list(data.get("work_saves") or [])
    cur = data.get("current_results") or []
    cc = data.get("course") or {}
    if cur and cc.get("code"):
        key = (str(cc.get("code")).replace(" ", "").upper(), str(cc.get("session") or ""))
        if not any((str(w.get("code") or "").replace(" ", "").upper(), str(w.get("session") or "")) == key
                   for w in saves):
            f = data.get("formula") or {}
            saves.append({"code": cc.get("code"), "title": cc.get("title"), "level": cc.get("prog"),
                          "session": cc.get("session"), "results": cur, "saved_at": data.get("backup_date"),
                          "cfg": {**f, "ca_bonus": f.get("ca_bonus"), "test_bonus": f.get("test_bonus"),
                                  "cbt_bonus": f.get("cbt_bonus"), "tot_bonus": f.get("tot_bonus")},
                          "course": {"inst": (data.get("department") or {}).get("inst"),
                                     "dept": (data.get("department") or {}).get("dept")},
                          "name": "Tab 3 (work in progress)"})
    items = []
    for i, w in enumerate(saves):
        info = course_of(w, heading)
        cfg = cfg_of(w)
        rows, exact, n = rows_of(w, cfg, round_up)
        when = _when(w.get("saved_at")) or _when(str(w.get("saved_at") or "")[:16].replace("T", " "))
        items.append({"i": i, "info": info, "cfg": cfg, "rows": rows, "exact": exact, "n": n,
                      "when": when, "saved_at": " ".join(str(w.get("saved_at") or "").split()),
                      "folder": w.get("folder") or "", "status": w.get("sub_status") or "",
                      "submitter": w.get("submitter_name") or w.get("submitter") or "",
                      "sig": w.get("sig_b64") or "", "name": w.get("name") or ""})
    # oldest first, so when one course was saved twice the NEWEST copy is the one kept
    items.sort(key=lambda x: x["when"] or datetime.min)
    keys = {}
    for it in items:
        v = it["info"]
        k = (v["session"], v["semester"], v["level"], v["course_code"].replace(" ", ""), v["programme"].lower())
        if k in keys:
            keys[k]["superseded_by"] = it
        keys[k] = it
    reg = []
    for title, people in (data.get("student_registers") or {}).items():
        for p in people or []:
            m = " ".join(str(p.get("matric") or "").split()).replace(" ", "").upper()
            if m:
                reg.append({"matric": m, "name": " ".join(str(p.get("name") or "").split()).upper(),
                            "mode": {"PART TIME": "Part Time", "FULL TIME": "Full Time"}.get(
                                str(p.get("mode") or "").strip().upper(), "")})
    for kind in ("ND", "HND"):
        for p in (data.get("student_registry") or {}).get(kind) or []:
            if isinstance(p, dict) and p.get("matric"):
                reg.append({"matric": str(p["matric"]).replace(" ", "").upper(),
                            "name": " ".join(str(p.get("name") or "").split()).upper(), "mode": ""})
    for m, nm in (data.get("master_students") or {}).items():
        if isinstance(nm, str):
            reg.append({"matric": str(m).replace(" ", "").upper(), "name": " ".join(nm.split()).upper(), "mode": ""})
    f = data.get("formula") or {}
    defaults = {k: to_num(f.get(k)) for k in ("ca_pct", "test_pct", "cbt_pct", "ca_max", "test_max", "cbt_max")
                if to_num(f.get(k)) is not None}
    folders = [x for x in (data.get("custom_folders") or []) if isinstance(x, str) and x.strip()]
    return {"items": items, "register": reg, "defaults": defaults, "folders": folders,
            "date": str(data.get("backup_date") or "")[:19].replace("T", " "),
            "dept": data.get("department") or {}, "tab4": len(data.get("tab4_saves") or []),
            "submitters": sorted({it["submitter"] for it in items if it["submitter"]})}


# ================================================================ routes ======
def register(A):
    from flask import abort, flash, redirect, render_template, request, url_for

    app, db, now, log = A.app, A.db, A.now, A.log
    current_user = A.current_user

    def owner_choices(u):
        if u["role"] in ("lecturer", "coordinator"):
            return []
        q = "SELECT id, full_name, username, role FROM users ORDER BY role, full_name"
        rows = db().execute(q).fetchall()
        if u["role"] == "admin":
            return rows
        return [r for r in rows if r["role"] in ("lecturer", "coordinator", "examiner") or r["id"] == u["id"]]

    A.desktop_owner_choices = owner_choices

    def read_upload():
        file = request.files.get("file")
        if not file or not file.filename:
            raise ValueError("Choose the desktop backup file (.json) first.")
        raw = file.read()
        if raw[:2] == b"PK":
            raise ValueError("That is a .zip file. For a web-app backup use “Restore backup” on the left;"
                             " the desktop backup is a .json file (desktop: Admin → Backup to File).")
        try:
            data = json.loads(raw.decode("utf-8-sig"))
        except (UnicodeDecodeError, ValueError):
            raise ValueError("That file could not be read as a desktop backup (.json).")
        if not is_desktop_backup(data):
            raise ValueError("That .json file is not a backup from the desktop Result Manager.")
        return file.filename, data

    @app.route("/backups/desktop", methods=["POST"])
    @A.login_required
    def desktop_restore():
        u = current_user()
        try:
            fname, data = read_upload()
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("backups_page"))
        con = db()
        # ----- whose account receives the results
        target = request.form.get("owner", "me")
        owner_id = u["id"]
        if target == "pick" and u["role"] not in ("lecturer", "coordinator"):
            try:
                oid = int(request.form.get("pick_user", ""))
            except ValueError:
                abort(400)
            if oid not in {r["id"] for r in owner_choices(u)}:
                abort(403)
            owner_id = oid
        elif target == "new" and u["role"] not in ("lecturer", "coordinator"):
            uname = re.sub(r"[^a-z0-9_.]", "", request.form.get("new_username", "").strip().lower())
            full = " ".join(request.form.get("new_name", "").split())
            pw = request.form.get("new_password", "")
            row = con.execute("SELECT id, role FROM users WHERE username=?", (uname,)).fetchone()
            if row:
                if row["id"] not in {r["id"] for r in owner_choices(u)}:
                    abort(403)
                owner_id = row["id"]
            else:
                if len(uname) < 3 or len(pw) < 4:
                    flash("For a new account give a username (3+ letters) and a password (6+ characters).", "error")
                    return redirect(url_for("backups_page"))
                cur = con.execute(
                    "INSERT INTO users(username, full_name, password_hash, role, must_change, created_at)"
                    " VALUES(?,?,?,'lecturer',1,?)",
                    (uname, full or uname, A.generate_password_hash(pw), now()))
                owner_id = cur.lastrowid
        owner = con.execute("SELECT * FROM users WHERE id=?", (owner_id,)).fetchone()

        P = plan(data, heading_mod, A.setting("round_up") == "1")
        report = []
        added = replaced = locked = 0
        have_cols = {d[0] for d in con.execute("SELECT * FROM sheets LIMIT 0").description}
        for it in P["items"]:
            v = dict(it["info"])
            v["institution"] = A.setting("institution") or v["institution"]     # same heading as web sheets
            v["department"] = A.setting("department") or v["department"]
            line = {"code": v["course_code"], "title": v["course_title"], "level": v["level"],
                    "programme": v["programme"], "semester": v["semester"], "session": v["session"],
                    "n": it["n"], "exact": it["exact"], "saved_at": it["saved_at"], "folder": it["folder"]}
            if it.get("superseded_by"):
                line["result"] = f"older copy — the newer one saved {it['superseded_by']['saved_at']} was kept"
                line["kind"] = "skip"
                report.append(line)
                continue
            if not v["session"] or not v["level"] or not v["course_code"]:
                line["result"] = "skipped: course code, level or session missing"
                line["kind"] = "skip"
                report.append(line)
                continue
            units = A.KNOWN_UNITS.get(v["course_code"])
            prev = con.execute("SELECT units FROM sheets WHERE course_code=? ORDER BY updated_at DESC LIMIT 1",
                               (v["course_code"],)).fetchone()
            v["units"] = prev["units"] if prev else (units or 2)
            stamp = (it["when"] or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")
            same = A.find_same_sheet(owner_id, v)
            if same:
                st = con.execute("SELECT status FROM sheets WHERE id=?", (same,)).fetchone()["status"]
                if st in ("SUBMITTED", "APPROVED"):
                    line["result"] = f"not replaced — the web copy is {A.STATUS_LABEL[st].lower()}"
                    line["kind"] = "skip"
                    locked += 1
                    report.append(line)
                    continue
                sid = same
                con.execute("UPDATE sheets SET course_title=COALESCE(NULLIF(?,''),course_title), institution=?,"
                            " department=?, updated_at=? WHERE id=?",
                            (v["course_title"], v["institution"], v["department"], now(), sid))
                replaced += 1
                line["result"], line["kind"] = "replaced the saved copy (no duplicate)", "rep"
            else:
                cur = con.execute(
                    "INSERT INTO sheets(owner_id, session, semester, level, programme, course_code, course_title,"
                    " units, institution, department, created_at, updated_at, note) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (owner_id, v["session"], v["semester"], v["level"], v["programme"], v["course_code"],
                     v["course_title"], v["units"], v["institution"], v["department"], stamp, now(),
                     f"Restored from desktop backup (saved {it['saved_at']}"
                     + (f", desktop status: {it['status']}" if it["status"] else "") + ")"))
                sid = cur.lastrowid
                added += 1
                line["result"], line["kind"] = "added", "add"
            cfg = {k: it["cfg"][k] for k in it["cfg"] if k in have_cols}
            con.execute("UPDATE sheets SET " + ", ".join(f"{k}=?" for k in cfg) + " WHERE id=?",
                        (*cfg.values(), sid))
            sheet = con.execute("SELECT * FROM sheets WHERE id=?", (sid,)).fetchone()
            A.save_rows(sheet, it["rows"])
            con.execute("UPDATE sheets SET updated_at=? WHERE id=?", (stamp, sid))
            if it["folder"]:
                con.execute("INSERT OR IGNORE INTO folders(owner_id, name, created_at) VALUES(?,?,?)",
                            (owner_id, it["folder"], now()))
                fid = con.execute("SELECT id FROM folders WHERE owner_id=? AND name=?",
                                  (owner_id, it["folder"])).fetchone()["id"]
                con.execute("INSERT OR IGNORE INTO sheet_folders VALUES(?,?)", (fid, sid))
            line["sheet_id"] = sid
            report.append(line)
        for fo in P["folders"]:
            con.execute("INSERT OR IGNORE INTO folders(owner_id, name, created_at) VALUES(?,?,?)",
                        (owner_id, fo, now()))
        # ----- Student Register (keep names already corrected on the web)
        reg_new = reg_upd = 0
        for p in P["register"]:
            prog, mode, entry = A.stage3.parse_matric(p["matric"])
            mode = p["mode"] or mode
            old = con.execute("SELECT name, mode FROM register WHERE matric=?", (p["matric"],)).fetchone()
            if old is None:
                con.execute("INSERT INTO register(matric, name, programme, mode, entry_session, source, updated_at)"
                            " VALUES(?,?,?,?,?,?,?)", (p["matric"], p["name"], prog, mode, entry, "desktop", now()))
                reg_new += 1
            elif (not old["name"] and p["name"]) or (not old["mode"] and mode):
                con.execute("UPDATE register SET name=CASE WHEN name='' THEN ? ELSE name END,"
                            " mode=CASE WHEN mode='' THEN ? ELSE mode END, updated_at=? WHERE matric=?",
                            (p["name"], mode, now(), p["matric"]))
                reg_upd += 1
        # ----- Tab 2 starting values
        if P["defaults"]:
            cfg = {**{k: DEFAULT_CFG[k] for k in A.persist.CFG_DEFAULT_KEYS if k in DEFAULT_CFG},
                   **A.persist.get_cfg(con, owner_id), **P["defaults"]}
            A.persist.remember_cfg(con, owner_id, cfg)
        # ----- signature (only if the owner has none)
        sig_done = False
        if not A.has_signature(owner_id):
            for it in reversed(P["items"]):
                if it["sig"]:
                    try:
                        png = base64.b64decode(it["sig"])
                        if png[:4] == b"\x89PNG":
                            with open(os.path.join(A.SIG_DIR, f"{owner_id}.png"), "wb") as fh:
                                fh.write(png)
                            sig_done = True
                            break
                    except ValueError:
                        pass
        log("desktop restore", detail=f"{fname}: +{added} new, {replaced} replaced, owner {owner['username']}")
        con.commit()
        flash(f"Desktop backup restored into {owner['full_name']}'s account: {added} result(s) added,"
              f" {replaced} replaced (no duplicates).", "ok")
        summary = {"file": fname, "date": P["date"], "owner": owner, "added": added, "replaced": replaced,
                   "locked": locked, "reg_new": reg_new, "reg_upd": reg_upd, "defaults": P["defaults"],
                   "sig": sig_done, "tab4": P["tab4"], "folders": P["folders"],
                   "students": sum(x["n"] for x in report if x["kind"] in ("add", "rep")),
                   "exact": sum(x["exact"] for x in report if x["kind"] in ("add", "rep"))}
        return render_template("desktop_result.html", report=report, s=summary)
