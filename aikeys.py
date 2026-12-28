"""3.0 Dec: 🔑 MY OWN AI KEY.

Every staff member may add his own AI key (a free Google Gemini key is enough) in My account. The app uses his own
key first, so nobody shares the department's daily limit; the department's key is the backup when the HOD leaves
"Department key as backup" on. Keys are kept locked (encrypted) and are never shown to anybody, not even the HOD:
the HOD sees only who has a working key. The phone app gets the person's own key to talk to the AI directly.
"""
import os
from datetime import datetime

import aiq

COLS = [("ai_provider", "TEXT NOT NULL DEFAULT ''"), ("ai_key_enc", "TEXT NOT NULL DEFAULT ''"),
        ("ai_model", "TEXT NOT NULL DEFAULT ''"), ("ai_ok_at", "TEXT NOT NULL DEFAULT ''"),
        ("ai_error", "TEXT NOT NULL DEFAULT ''")]


def _fernet(root):
    from cryptography.fernet import Fernet
    p = os.path.join(root, "ai_keys.key")
    if not os.path.exists(p):
        with open(p, "wb") as fh:
            fh.write(Fernet.generate_key())
    with open(p, "rb") as fh:
        return Fernet(fh.read().strip())


def register(A):
    from flask import abort, flash, g, redirect, render_template, request, url_for

    app, db, now = A.app, A.db, A.now
    con = A.connect()
    have = {r[1] for r in con.execute("PRAGMA table_info(users)")}
    for name, decl in COLS:
        if name not in have:
            con.execute(f"ALTER TABLE users ADD COLUMN {name} {decl}")
    con.commit()
    con.close()

    def lock(key):
        return _fernet(A.ROOT_DIR).encrypt(key.encode()).decode() if key else ""

    def unlock(enc):
        if not enc:
            return ""
        try:
            return _fernet(A.ROOT_DIR).decrypt(enc.encode()).decode()
        except Exception:                                  # noqa: BLE001 - key file replaced
            return ""

    def own_of(u):
        """(provider, key, model) of a user's own key, or None."""
        if not u or "ai_key_enc" not in u.keys() or not u["ai_key_enc"] or u["ai_provider"] not in aiq.PROVIDERS:
            return None
        k = unlock(u["ai_key_enc"])
        if not k:
            return None
        return u["ai_provider"], k, (u["ai_model"] or aiq.FALLBACK_MODEL[u["ai_provider"]])

    def own_now():
        if getattr(g, "_ai_own", "unset") == "unset":
            try:
                g._ai_own = own_of(A.current_user())
            except Exception:                              # noqa: BLE001 - outside a request
                return None
        return g._ai_own

    aiq._OWN = own_now
    A.ai_own_of = own_of

    def test_key(p, k):
        """-> (model, None) when it works, else (None, why)."""
        try:
            ms = aiq.list_models(p, timeout=20, key=k)
        except aiq.AIError as exc:
            return None, str(exc)
        last = None
        for m in (ms[:3] or [aiq.FALLBACK_MODEL[p]]):
            try:
                aiq._call(p, 'Reply with the JSON {"ok": true}', True, timeout=40, key=k, model=m)
                return m, None
            except aiq.AIError as exc:
                last = exc
                if "key was refused" in str(exc):
                    break
        return None, str(last) if last else "no model answered"

    A.ai_test_key = test_key

    def save_own(u, p, k):
        """3.0 Dec: also from the phone app. Empty key: remove. -> (model or None, why)."""
        if not k:
            db().execute("UPDATE users SET ai_provider='', ai_key_enc='', ai_model='', ai_ok_at='', ai_error=''"
                         " WHERE id=?", (u["id"],))
            return "", None
        p = p if p in aiq.PROVIDERS else "gemini"
        model, why = test_key(p, k)
        db().execute("UPDATE users SET ai_provider=?, ai_key_enc=?, ai_model=?, ai_ok_at=?, ai_error=? WHERE id=?",
                     (p, lock(k), model or "", now() if model else "", "" if model else (why or "")[:300], u["id"]))
        A.log("own AI key", None, f"{aiq.PROVIDERS[p]}: {'works' if model else 'not working'} (phone)")
        return model, why

    A.ai_save_own = save_own

    @app.route("/account/ai-key", methods=["POST"])
    @A.login_required
    def my_ai_key():
        u = A.current_user()
        f = request.form
        act = f.get("act")
        if act == "remove":
            db().execute("UPDATE users SET ai_provider='', ai_key_enc='', ai_model='', ai_ok_at='', ai_error=''"
                         " WHERE id=?", (u["id"],))
            db().commit()
            flash("Your own AI key was removed.", "ok")
            return redirect(url_for("account") + "#aikey")
        p = f.get("provider") if f.get("provider") in aiq.PROVIDERS else "gemini"
        k = " ".join((f.get("key") or "").split())
        if not k and act == "test":
            own = own_of(u)
            if own:
                p, k = own[0], own[1]
        if not k:
            flash("Paste your AI key first.", "warn")
            return redirect(url_for("account") + "#aikey")
        model, why = test_key(p, k)
        db().execute("UPDATE users SET ai_provider=?, ai_key_enc=?, ai_model=?, ai_ok_at=?, ai_error=? WHERE id=?",
                     (p, lock(k), model or "", now() if model else "", "" if model else (why or "")[:300], u["id"]))
        A.log("own AI key", None, f"{aiq.PROVIDERS[p]}: {'works' if model else 'not working'}")
        db().commit()
        if model:
            flash(f"✔ Your {aiq.PROVIDERS[p]} key works (model {model}). The AI now uses your own key first.", "ok")
        else:
            flash(f"Your key was saved but it did not work yet: {why}. Check it and press Test again.", "error")
        return redirect(url_for("account") + "#aikey")

    def my_key_info():
        u = A.current_user()
        if not u or "ai_key_enc" not in u.keys():
            return None
        k = unlock(u["ai_key_enc"]) if u["ai_key_enc"] else ""
        return {"has": bool(k), "provider": u["ai_provider"] or "gemini", "name": aiq.PROVIDERS.get(u["ai_provider"], ""),
                "masked": (k[:4] + "…" + k[-4:]) if len(k) > 10 else "", "ok_at": u["ai_ok_at"], "error": u["ai_error"],
                "model": u["ai_model"], "backup": aiq.dept_backup() and aiq.ready(), "providers": aiq.PROVIDERS}

    app.add_template_global(my_key_info, "my_ai_key")

    @app.route("/ai-keys", methods=["GET", "POST"])
    @A.roles_required("admin", "hod", "examiner")
    def ai_keys():
        u = A.current_user()
        if request.method == "POST":
            if u["role"] not in ("admin", "hod"):
                abort(403)
            aiq.gput("ai_dept_backup", "1" if request.form.get("backup") else "0")
            A.log("AI department key as backup", None, "on" if request.form.get("backup") else "off")
            db().commit()
            flash("Saved.", "ok")
            return redirect(url_for("ai_keys"))
        rows = []
        for r in db().execute("SELECT id, full_name, role, ai_provider, ai_key_enc, ai_ok_at, ai_error FROM users"
                              " WHERE COALESCE(status,'active')='active' ORDER BY full_name"):
            rows.append({"name": r["full_name"], "role": r["role"], "has": bool(r["ai_key_enc"]),
                         "provider": aiq.PROVIDERS.get(r["ai_provider"], ""), "ok_at": r["ai_ok_at"],
                         "error": r["ai_error"]})
        return render_template("ai_keys.html", rows=rows, backup=aiq.dept_backup(), dept_ready=aiq.ready(),
                               can_switch=u["role"] in ("admin", "hod"),
                               n_ok=sum(1 for r in rows if r["ok_at"]), when=datetime.now().strftime("%d/%m/%Y"))
