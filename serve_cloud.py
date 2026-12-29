"""3.0 Online: how the app starts on the online server (Render).

    python serve_cloud.py

1. Not set up yet (no TOPS_DRIVE_TOKEN): a small setup page. The Admin types the setup code, signs in with the
   Gmail that will keep the department's data, and gets the Drive key to put in Render as TOPS_DRIVE_TOKEN.
2. Set up: the department data is copied back from the Admin's Google Drive, the app starts, and every change is
   saved to that Drive again (within about 20 seconds, and once more before the server sleeps).
Nothing is kept anywhere else: the server's own disk is only a working copy.
"""
import os
import secrets
import signal
import sys

os.environ["TOPS_CLOUD"] = "1"
os.environ.setdefault("TOPS_DATA_DIR", "/tmp/tops_data")
os.makedirs(os.environ["TOPS_DATA_DIR"], exist_ok=True)
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import cloudsync as CS  # noqa: E402

PORT = int(os.environ.get("PORT", "10000"))


def serve(app):
    from waitress import serve as wserve
    wserve(app, host="0.0.0.0", port=PORT, threads=16, channel_timeout=120, url_scheme="https")


def setup_app():
    from flask import Flask, redirect, request, session
    import gdrive

    app = Flask(__name__)
    app.secret_key = os.environ.get("TOPS_SECRET") or secrets.token_hex(32)
    style = ("<style>body{font-family:system-ui,Arial;max-width:560px;margin:2rem auto;padding:0 1rem;color:#173}"
             "h1{color:#1d7a46}.b{background:#1d7a46;color:#fff;border:0;padding:.7rem 1.1rem;border-radius:8px;"
             "font-size:1rem;text-decoration:none;display:inline-block}input{padding:.6rem;font-size:1rem;width:100%;"
             "box-sizing:border-box;margin:.4rem 0 .8rem}textarea{width:100%;height:7rem;font-family:monospace}</style>")

    def page(body):
        return f"<!doctype html><meta name=viewport content='width=device-width,initial-scale=1'><title>TOPS setup</title>{style}{body}"

    @app.route("/", methods=["GET", "POST"])
    def home():
        if not CS.configured():
            return page("<h1>TOPS Civil Engineering</h1><p>Almost ready. The Google sign in key "
                        "(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET) is not set on the server yet.</p>")
        msg = ""
        if request.method == "POST":
            if request.form.get("code", "").strip() == os.environ.get("TOPS_SETUP_CODE", "\0"):
                session["ok"] = 1
                st = secrets.token_urlsafe(16)
                session["st"] = st
                return redirect(gdrive.auth_link(st, gdrive.SCOPE_DRIVE, request))
            msg = "<p style='color:#a00'>That setup code is not right.</p>"
        return page("<h1>TOPS Civil Engineering: first setup</h1><p>The department's data will be kept only in the "
                    "Google Drive of the person who looks after the app. Type the setup code, then sign in with that "
                    "Gmail and allow it.</p>" + msg +
                    "<form method=post><label>Setup code</label><input name=code type=password autofocus>"
                    "<button class=b>Continue with Google</button></form>")

    @app.route("/oauth/google/callback")
    def cb():
        if not session.get("ok") or request.args.get("state") != session.get("st") or not request.args.get("code"):
            return redirect("/")
        email, rt = gdrive.exchange(request.args["code"], request)
        if not rt:
            return page("<p>Google did not give lasting access. <a href='/'>Try again</a> and allow it.</p>")
        CS.Drive(rt).path(CS.SERVER_FOLDER)
        return page(f"<h1>✔ Linked: {email}</h1><p>The folder “TOPS Civil Engineering” is now in that Google Drive. "
                    "Put this key in Render as <b>TOPS_DRIVE_TOKEN</b> (Environment), then save. The app starts by itself.</p>"
                    f"<textarea readonly onclick='this.select()'>{rt}</textarea>")

    @app.route("/ping")
    def ping():
        return {"ok": True, "setup": True}

    return app


def main():
    token = CS.env("TOPS_DRIVE_TOKEN")
    if not token:
        print("  TOPS online: setup mode (no TOPS_DRIVE_TOKEN yet)", flush=True)
        serve(setup_app())
        return
    CS.SERVER = CS.ServerData(token, os.environ["TOPS_DATA_DIR"])
    for i in range(5):
        try:
            n = CS.SERVER.restore()
            print(f"  TOPS online: {n} file(s) back from Google Drive", flush=True)
            break
        except Exception as exc:                             # noqa: BLE001
            print("  Google Drive did not answer yet:", exc, flush=True)
            import time
            time.sleep(5 * (i + 1))
    else:
        print("  ⚠ Could not reach Google Drive: the app will not start, so nothing is lost.", flush=True)
        sys.exit(1)

    import faulthandler
    faulthandler.dump_traceback_later(150, repeat=False)     # if the start ever hangs, the log shows where
    print("  starting the app…", flush=True)
    import app as A                                          # the full app, on the data that came back
    import handover
    from werkzeug.middleware.proxy_fix import ProxyFix
    print("  app loaded", flush=True)
    A.app.config.update(SESSION_COOKIE_SECURE=True, SESSION_COOKIE_SAMESITE="Lax", PREFERRED_URL_SCHEME="https")
    A.app.wsgi_app = ProxyFix(A.app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    def after_start():
        try:
            import gdrive
            gdrive.lock_default_passwords(A)
            CS.SERVER.push()                                 # a fresh start: its first data goes to Drive at once
            print("  first save to Google Drive done", flush=True)
        except Exception as exc:                             # noqa: BLE001
            print("  after start:", exc, flush=True)
        CS.SERVER.loop(make_zip=handover.make_zip)
    import threading
    threading.Thread(target=after_start, daemon=True).start()

    def bye(*_a):
        print("  Saving to Google Drive before stopping…", flush=True)
        try:
            CS.SERVER.push()
        finally:
            os._exit(0)
    signal.signal(signal.SIGTERM, bye)
    signal.signal(signal.SIGINT, bye)
    faulthandler.cancel_dump_traceback_later()
    print(f"  serving on port {PORT}", flush=True)
    serve(A.app)


if __name__ == "__main__":
    main()
