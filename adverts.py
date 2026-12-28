"""📢 Adverts (v5.6) — managed by the Admin only.

Places: the sign-in page (sliding ticker), staff pages (sliding strip under the top bar, ✕ hides it for the day),
the student portal (a card with WhatsApp / Call buttons) and one short line in the "Powered by" box.
Never on Exam Questions, CBT, result sheets, broadsheets or anything printed.
"""
import random
import re

SCHEMA = """
CREATE TABLE IF NOT EXISTS adverts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL, places TEXT NOT NULL DEFAULT 'login,staff,student',
    active INTEGER NOT NULL DEFAULT 1, start_on TEXT NOT NULL DEFAULT '', end_on TEXT NOT NULL DEFAULT '',
    pos INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
);
"""
PLACES = {"login": "Sign-in page", "staff": "Staff pages", "student": "Student portal"}
DEFAULT_PHONE = "07015583317"
DEFAULT_MENU = "🌐 Need an app? Contact Easyplenty"
DEFAULTS = [
    "💻 Need a website? Contact Easyplenty",
    "🏫 Need a school portal or result app? Contact Easyplenty",
    "🖥 Need a CBT exam app? Contact Easyplenty",
    "🛒 Need a supermarket or shop app? Contact Easyplenty",
    "📱 Need a mobile app for your business? Contact Easyplenty",
]
# pages where people concentrate: no advert strip there
QUIET = ("exam", "cbt", "sheet", "broadsheet", "detail", "semres", "collate", "accreditation", "mat_teach")


def wa_number(phone):
    d = re.sub(r"\D", "", phone or "")
    if d.startswith("0"):
        d = "234" + d[1:]
    return d


def register(A):
    from datetime import date

    from flask import abort, flash, redirect, render_template, request, url_for

    app, db, now, log = A.app, A.db, A.now, A.log
    con = A.connect()
    con.executescript(SCHEMA)
    if not con.execute("SELECT 1 FROM settings WHERE key='ads_seeded'").fetchone():
        for i, t in enumerate(DEFAULTS):
            con.execute("INSERT INTO adverts(text, places, pos, created_at) VALUES(?,?,?,?)",
                        (t, "login,staff,student", i, now()))
        for k, v in (("ads_seeded", "1"), ("ads_on", "1"), ("ads_phone", DEFAULT_PHONE), ("ads_menu", DEFAULT_MENU)):
            con.execute("INSERT OR IGNORE INTO settings(key, value) VALUES(?,?)", (k, v))
    con.commit()
    con.close()

    def live(place):
        if A.setting("ads_on") != "1":
            return []
        today = date.today().isoformat()
        return [dict(r) for r in db().execute(
            "SELECT * FROM adverts WHERE active=1 AND (','||places||',') LIKE ? AND (start_on='' OR start_on<=?)"
            " AND (end_on='' OR end_on>=?) ORDER BY pos, id", (f"%,{place},%", today, today))]

    def ads_for(place):
        """Template helper: the adverts of a place ([] on quiet pages)."""
        ep = request.endpoint or ""
        if place == "staff" and any(ep.startswith(q) for q in QUIET):
            return []
        return live(place)

    def one_for(place):
        rows = live(place)
        return random.choice(rows) if rows else None

    def phone():
        return A.setting("ads_phone") or DEFAULT_PHONE

    app.add_template_global(ads_for, "ads_for")
    app.add_template_global(one_for, "ad_one")
    app.add_template_global(lambda: phone(), "ad_phone")
    app.add_template_global(lambda: wa_number(phone()), "ad_wa")
    app.add_template_global(lambda: (A.setting("ads_menu") or "") if A.setting("ads_on") == "1" else "", "ad_menu")

    def need_admin():
        u = A.current_user()
        if not u or u["role"] != "admin":
            abort(403)

    @app.route("/adverts", methods=["GET", "POST"])
    @A.login_required
    def adverts_page():
        need_admin()
        if request.method == "POST":
            f = request.form
            act = f.get("action")

            def put(k, v):
                db().execute("INSERT OR REPLACE INTO settings(key, value) VALUES(?,?)", (k, v))

            if act == "settings":
                put("ads_on", "1" if f.get("ads_on") else "0")
                put("ads_phone", (f.get("ads_phone") or "").strip() or DEFAULT_PHONE)
                put("ads_menu", (f.get("ads_menu") or "").strip()[:60])
                flash("Advert settings saved.", "ok")
            elif act == "add":
                t = " ".join((f.get("text") or "").split())[:160]
                if not t:
                    flash("Type the advert first.", "error")
                    return redirect(url_for("adverts_page"))
                places = ",".join(p for p in PLACES if f.get(f"p_{p}")) or "login,staff,student"
                pos = (db().execute("SELECT MAX(pos) FROM adverts").fetchone()[0] or 0) + 1
                db().execute("INSERT INTO adverts(text, places, start_on, end_on, pos, created_at) VALUES(?,?,?,?,?,?)",
                             (t, places, f.get("start_on") or "", f.get("end_on") or "", pos, now()))
                flash("Advert added.", "ok")
            elif act == "save":
                for r in db().execute("SELECT id FROM adverts").fetchall():
                    i = r["id"]
                    if f.get(f"del_{i}"):
                        db().execute("DELETE FROM adverts WHERE id=?", (i,))
                        continue
                    t = " ".join((f.get(f"text_{i}") or "").split())[:160]
                    if not t:
                        continue
                    places = ",".join(p for p in PLACES if f.get(f"p_{p}_{i}"))
                    db().execute("UPDATE adverts SET text=?, places=?, active=?, start_on=?, end_on=? WHERE id=?",
                                 (t, places, 1 if f.get(f"on_{i}") else 0, f.get(f"start_{i}") or "",
                                  f.get(f"end_{i}") or "", i))
                flash("Adverts saved.", "ok")
            from flask import g
            g.pop("_settings", None)
            log("adverts " + (act or ""))
            db().commit()
            return redirect(url_for("adverts_page"))
        rows = [dict(r) for r in db().execute("SELECT * FROM adverts ORDER BY pos, id")]
        for r in rows:
            r["pl"] = set((r["places"] or "").split(","))
        return render_template("adverts.html", rows=rows, PLACES=PLACES, ads_on=A.setting("ads_on") == "1",
                               phone=phone(), menu=A.setting("ads_menu"), today=date.today().isoformat())
