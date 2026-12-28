"""3.0 Nov: Success Failure Rate from a SCANNED result sheet or PHOTOS of its pages (OCR on this PC, no internet).

Upload on Success Failure Rate, "From broadsheet(s) PDF" -> the reading runs in the background with a progress
bar (a few minutes for a 5-page sheet) -> the CHECK page shows everything read: red boxes to type, amber boxes to
glance at (each with a picture of that box from the sheet) -> Save -> the sheet joins the uploaded broadsheets and
the Success Failure Rate, the grade lists and the exports use it like a typed broadsheet PDF.
"""
import json
import os
import re
import secrets
import shutil
import threading
import time

import ocrsheet as O

_RUNNING = {}


def register(A):
    from flask import abort, flash, redirect, render_template, request, url_for

    app = A.app

    def jobs_root():
        d = os.path.join(A.DATA_DIR, "uploads", "ocr_jobs")
        os.makedirs(d, exist_ok=True)
        return d

    def job_dir(jid):
        if not re.fullmatch(r"[a-f0-9]{16}", jid or ""):
            abort(404)
        d = os.path.join(jobs_root(), jid)
        if not os.path.isdir(d):
            abort(404)
        return d

    def read_json(path, default=None):
        try:
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return default

    def write_json(path, data):
        tmp = path + ".part"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(tmp, path)

    def mine(st):
        u = A.current_user()
        if not u or (st.get("uid") != u["id"] and u["role"] != "admin"):
            abort(404)

    def clean_old():
        """Jobs older than 3 days go (their files are only the uploaded pages and the readings)."""
        now = time.time()
        for n in os.listdir(jobs_root()):
            p = os.path.join(jobs_root(), n)
            try:
                if now - os.path.getmtime(p) > 3 * 86400:
                    shutil.rmtree(p, ignore_errors=True)
            except OSError:
                pass

    def run(d, docs):
        stp = os.path.join(d, "job.json")
        st = read_json(stp, {})
        for k, files in enumerate(docs):
            label = files[0][0] if len(files) == 1 else f"{len(files)} photos"

            def prog(msg, i, n, k=k):
                st["msg"] = msg
                st["pct"] = int(100 * (k + min(i / max(n, 1), 1)) / len(docs))
                try:
                    write_json(stp, st)
                except OSError:
                    pass
            try:
                doc = O.read_document(files, prog)
                doc["file"] = label
                write_json(os.path.join(d, f"doc{k}.json"), doc)
                st["docs"][k]["state"] = "read"
            except Exception as exc:                          # noqa: BLE001 - shown on the page
                st["docs"][k]["state"] = "error"
                st["docs"][k]["error"] = str(exc)[:300]
            write_json(stp, st)
        st["state"], st["pct"], st["msg"] = "done", 100, "Finished"
        write_json(stp, st)
        _RUNNING.pop(os.path.basename(d), None)

    def start(docs, pm=None):
        clean_old()
        jid = secrets.token_hex(8)
        d = os.path.join(jobs_root(), jid)
        os.makedirs(d)
        u = A.current_user()
        st = {"uid": u["id"], "state": "running", "pct": 0, "msg": "Starting", "pm": pm or "",
              "docs": [{"file": f[0][0] if len(f) == 1 else f"{len(f)} photos ({f[0][0]} ...)", "state": "waiting"}
                       for f in docs], "started": A.now()}
        write_json(os.path.join(d, "job.json"), st)
        t = threading.Thread(target=run, args=(d, docs), daemon=True)
        _RUNNING[jid] = t
        t.start()
        A.log("success failure rate: OCR reading started", detail=", ".join(x["file"] for x in st["docs"]))
        A.db().commit()
        return jid

    A.sfr_ocr_start = start

    INSTALL = {"state": "", "msg": ""}

    def ocr_status():
        why = O.available()
        return {"ready": not why, "why": why, "install": dict(INSTALL), "page": O.TESSERACT_PAGE,
                "windows": os.name == "nt"}

    app.add_template_global(ocr_status, "ocr_status")

    def fetch_and_run():
        """Download the official Tesseract installer for Windows and open it on this PC."""
        import urllib.request
        try:
            INSTALL.update(state="downloading", msg="Downloading the OCR program (about 27 MB)...")
            d = os.path.join(A.ROOT_DIR, "downloads")
            os.makedirs(d, exist_ok=True)
            path = os.path.join(d, os.path.basename(O.TESSERACT_URL))
            if not os.path.isfile(path) or os.path.getsize(path) < 10_000_000:
                tmp = path + ".part"
                with urllib.request.urlopen(O.TESSERACT_URL, timeout=60) as r, open(tmp, "wb") as fh:
                    shutil.copyfileobj(r, fh, 1024 * 256)
                os.replace(tmp, path)
            try:
                import netserve
                service = netserve.STATE.get("mode") == "service"
            except Exception:                                  # noqa: BLE001
                service = False
            if service:                                        # started by Windows: no window can open from here
                INSTALL.update(state="opened", msg=f"Downloaded. On the main PC open {path} , answer Yes, then"
                               " press Next until Finish (keep the folder it offers). Then upload again.")
                return
            INSTALL.update(state="opened", msg="The setup window of the OCR program is open on the main PC: answer"
                           " Yes, then press Next until Finish (keep the folder it offers). Then upload again.")
            os.startfile(path)                                 # noqa: S606 - Windows: the installer's own window
        except Exception as exc:                              # noqa: BLE001
            INSTALL.update(state="error", msg=f"The download did not work ({exc}). Is there internet on the main PC?"
                           f" You can also download it yourself from {O.TESSERACT_PAGE} (the 64 bit installer).")

    @app.route("/accreditation/ocr-install", methods=["POST"])
    @A.roles_required("admin", "hod", "examiner")
    def sfr_ocr_install():
        if os.name != "nt":
            flash(f"Install Tesseract on this computer: {O.TESSERACT_PAGE}", "warn")
        elif INSTALL.get("state") != "downloading":
            threading.Thread(target=fetch_and_run, daemon=True).start()
            flash("Downloading the OCR program. When it finishes, its setup window opens on the main PC (the one"
                  " running the app): press Next until Finish. This page shows how far it is.", "ok")
        return redirect(url_for("accreditation", src="bs"))

    def titles_for(codes):
        out = {}
        try:
            for c in codes:
                r = A.db().execute("SELECT title FROM curriculum WHERE REPLACE(UPPER(code), ' ', '')=? AND title<>''"
                                   " LIMIT 1", (c,)).fetchone()
                if r:
                    out[c] = r["title"]
        except Exception:                                      # noqa: BLE001
            pass
        return out

    @app.route("/accreditation/ocr/<jid>")
    @A.roles_required("admin", "hod", "examiner")
    def sfr_ocr_job(jid):
        d = job_dir(jid)
        st = read_json(os.path.join(d, "job.json"), {})
        mine(st)
        if st.get("state") == "running" and jid not in _RUNNING:
            st["state"], st["msg"] = "stopped", "The reading stopped (the app was closed). Upload the pages again."
        if st.get("state") != "done":
            return render_template("sfr_ocr.html", jid=jid, st=st, doc=None, k=None)
        k = request.args.get("k")
        todo = [i for i, x in enumerate(st["docs"]) if x["state"] == "read"]
        if k is None:
            if not todo:
                if any(x["state"] == "saved" for x in st["docs"]) and \
                        not any(x["state"] == "error" for x in st["docs"]):
                    return redirect(url_for("accreditation", src="bs", pm=st.get("pm") or None))
                return render_template("sfr_ocr.html", jid=jid, st=st, doc=None, k=None)
            k = todo[0]
        k = int(k)
        doc = read_json(os.path.join(d, f"doc{k}.json"))
        if doc is None:
            abort(404)
        known = titles_for(doc["codes"])
        for c in doc["codes"]:
            lg = doc["legend"].setdefault(c, {"title": "", "status": "", "units": None})
            if known.get(c) and not lg.get("checked"):          # your curriculum is surer than a faint page 1
                lg["title"] = known[c]
        return render_template("sfr_ocr.html", jid=jid, st=st, doc=doc, k=k, grades=O.GRADES)

    @app.route("/accreditation/ocr/<jid>/state")
    @A.roles_required("admin", "hod", "examiner")
    def sfr_ocr_state(jid):
        d = job_dir(jid)
        st = read_json(os.path.join(d, "job.json"), {})
        mine(st)
        return {"state": st.get("state"), "pct": st.get("pct", 0), "msg": st.get("msg", "")}

    def cell_from(v):
        """What was typed in a box -> [score, grade, status] ('' = the student did not take it)."""
        t = " ".join((v or "").upper().replace(",", " ").split())
        if not t:
            return [None, "", "empty"], ""
        if t.startswith("ABS"):
            return [None, "ABS", "abs"], ""
        m = re.match(r"^(\d{1,3}(?:\.\d+)?)\s*([A-F]{1,2})?$", t)
        if not m:
            return [None, t, "red"], f"'{v}' is not a score"
        s = float(m.group(1))
        if s > 100:
            return [None, t, "red"], f"{v} is more than 100"
        s = int(s) if s.is_integer() else s
        g = O.grade_of(s)
        return [s, g, "ok"], ""

    @app.route("/accreditation/ocr/<jid>/<int:k>", methods=["POST"])
    @A.roles_required("admin", "hod", "examiner")
    def sfr_ocr_save(jid, k):
        d = job_dir(jid)
        stp = os.path.join(d, "job.json")
        st = read_json(stp, {})
        mine(st)
        dp = os.path.join(d, f"doc{k}.json")
        doc = read_json(dp)
        if doc is None:
            abort(404)
        f = request.form
        if f.get("action") == "skip":
            st["docs"][k]["state"] = "skipped"
            write_json(stp, st)
            flash(f"{st['docs'][k]['file']}: not used.", "ok")
            return redirect(url_for("sfr_ocr_job", jid=jid))
        for key in ("department", "session", "semester", "level", "programme"):
            doc["head"][key] = " ".join((f.get(f"h_{key}") or "").split())
        problems = []
        ren = {}
        for i, c in enumerate(list(doc["codes"])):             # course codes put right by the person
            v = re.sub(r"[^A-Z0-9]", "", (f.get(f"cd_{i}") or "").upper())
            if not re.fullmatch(r"[A-Z]{2,4}\d{3}", v):
                problems.append(f"course {i + 1}: type its code, e.g. CEC 402")
                continue
            if v != c:
                ren[c] = v
        if ren:
            doc["codes"] = [ren.get(c, c) for c in doc["codes"]]
            doc["legend"] = {ren.get(k, k): v for k, v in doc["legend"].items()}
            for s in doc["students"]:
                s["cells"] = {ren.get(k, k): v for k, v in s["cells"].items()}
        if len(set(doc["codes"])) != len(doc["codes"]):
            problems.append("two courses have the same code")
        for i, c in enumerate(doc["codes"]):
            lg = doc["legend"].setdefault(c, {"title": "", "status": "", "units": None})
            lg["title"] = " ".join((f.get(f"t_{i}") or "").split())
            lg["checked"] = True
            try:
                lg["units"] = int(f.get(f"u_{i}") or 0) or None
            except ValueError:
                pass
        for r, s in enumerate(doc["students"]):
            s["matric"] = re.sub(r"\s+", "", (f.get(f"m_{r}") or "").upper())
            s["name"] = " ".join((f.get(f"n_{r}") or "").split())
            s["remark"] = " ".join((f.get(f"rk_{r}") or "").split()).upper()
            s["matric_st"] = "ok" if s["matric"] else "red"
            for i, c in enumerate(doc["codes"]):
                old = s["cells"].get(c) or [None, "", "empty", ""]
                v, why = cell_from(f.get(f"c_{r}_{i}"))
                v.append(old[3] if len(old) > 3 else "")
                if why:
                    problems.append(f"{s['matric'] or 'row ' + str(r + 1)} {c}: {why}")
                s["cells"][c] = v
            others = []
            for m in re.finditer(r"([A-Za-z]{3})\s*(\d{3})\s+(\d{1,3}|ABS)\s*([A-Fa-f]{1,2})?", f.get(f"o_{r}") or ""):
                sc = None if m.group(3).upper() == "ABS" else int(m.group(3))
                others.append([m.group(1).upper() + m.group(2), sc, O.grade_of(sc) if sc is not None else "ABS"])
            s["other"] = others
            if not s["matric"]:
                problems.append(f"row {r + 1}: the matric number is empty")
        dels = {int(x) for x in f.getlist("del") if x.isdigit()}
        if dels:
            doc["students"] = [s for r, s in enumerate(doc["students"]) if r not in dels]
        seen = {}
        for s in doc["students"]:
            if s["matric"]:
                seen[s["matric"]] = seen.get(s["matric"], 0) + 1
        problems += [f"{m} is written for {n} students" for m, n in seen.items() if n > 1]
        if not (doc["head"].get("session") and doc["head"].get("level") and doc["head"].get("semester")):
            problems.append("type the session, semester and level at the top")
        write_json(dp, doc)
        if problems:
            flash("Not saved yet, please put these right (they are in red): " + "; ".join(problems[:12]) +
                  (f" and {len(problems) - 12} more" if len(problems) > 12 else ""), "error")
            return redirect(url_for("sfr_ocr_job", jid=jid, k=k))
        sheet = O.to_store(doc, doc.get("file") or st["docs"][k]["file"])
        store = A.sfr_bs_load() or {"sheets": []}
        store["sheets"] = [b for b in store.get("sheets", []) if b.get("head") != sheet["head"]] + [sheet]
        store["uploaded"] = A.now()
        with open(A.sfr_bs_path(), "w", encoding="utf-8") as fh:
            json.dump(store, fh)
        st["docs"][k]["state"] = "saved"
        write_json(stp, st)
        h = sheet["head"]
        A.log("success failure rate: OCR sheet saved",
              detail=f"{h['level']} {h['semester']} {h['session']}: {len(sheet['courses'])} courses, "
                     f"{sheet['students']} students")
        A.db().commit()
        flash(f"✔ Saved: {h['level']} {h['semester']} Semester {h['session']}, {len(sheet['courses'])} courses,"
              f" {sheet['students']} students. It is now in the Success Failure Rate below.", "ok")
        return redirect(url_for("sfr_ocr_job", jid=jid))
