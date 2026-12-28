"""3.0 Nov: the main PC serves phones and other PCs from the moment it is switched on, at an address that does not
change.

1. Start at switch-on: a Windows start-up task runs the app as soon as Windows starts, before anybody signs in
   (made by the installer, or from the Network page). The task looks again every 5 minutes and starts the app
   again if it ever stopped. "Stop the server" keeps it stopped until the PC is switched on again.
2. A name instead of a number: the app announces itself on every network it is on (like a printer does), so
   http://tops.local works on any hotspot or router, whatever number the PC got (iPhones, Windows and Mac PCs, most
   Android phones from Android 12). It also answers on port 80 when that port is free, so no ":5000" is needed.
3. The main PC as the hotspot: Windows always gives the PC of its own Mobile hotspot the same address,
   192.168.137.1. When the hotspot is turned on here, the app switches it on at start and every 2 minutes if it went
   off, with a fixed name and password, and stops Windows turning it off when no phone is connected.
4. /connect: the current addresses with QR codes for phones (no sign-in needed).
Everything Windows-only is skipped quietly on other systems.
"""
import base64
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime

import mailer

HOTSPOT_IP = "192.168.137.1"
TASK = "TOPS CIVIL ENGINEERING APP"   # the installer uses the same name
DEFAULT_NAME = "tops"
DEFAULT_SSID = "TOPS-CIVIL"
STATE = {"started": "", "mode": "", "mdns": "", "mdns_ips": [], "port80": False, "hotspot": "", "hotspot_at": "",
         "task": None, "task_at": 0.0}
_LOCK = threading.Lock()
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def is_windows():
    return os.name == "nt"


def local_name():
    n = "".join(ch for ch in (mailer.gset("net_name") or DEFAULT_NAME).lower() if ch.isalnum() or ch == "-")
    return n.strip("-")[:30] or DEFAULT_NAME


def port_suffix(port):
    return "" if STATE["port80"] else f":{port}"


# ---------------------------------------------------------------------------------------- the addresses ---
def lan_ips():
    """Every IPv4 address of this PC on a network (Wi-Fi, LAN, its own hotspot)."""
    out = []
    try:
        import ifaddr
        for ad in ifaddr.get_adapters():
            for ip in ad.ips:
                if isinstance(ip.ip, str) and not ip.ip.startswith(("127.", "169.254.")):
                    out.append(ip.ip)
    except Exception:                                          # noqa: BLE001
        pass
    if not out:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("10.255.255.255", 1))
            out.append(s.getsockname()[0])
            s.close()
        except OSError:
            pass
    seen, res = set(), []
    for ip in out:
        if ip not in seen:
            seen.add(ip)
            res.append(ip)
    res.sort(key=lambda ip: (ip != HOTSPOT_IP, ip))         # the fixed hotspot address first
    return res


# ------------------------------------------------------------------------------- 2. the name tops.local ---
class _Mdns:
    zc = None
    info = None
    key = None


def _mdns_register(port):
    ips = [ip for ip in lan_ips()]
    name = local_name()
    key = (tuple(ips), name, port)
    if key == _Mdns.key:
        return
    from zeroconf import IPVersion, ServiceInfo, Zeroconf
    with _LOCK:
        try:
            if _Mdns.zc is not None:
                try:
                    if _Mdns.info is not None:
                        _Mdns.zc.unregister_service(_Mdns.info)
                except Exception:                              # noqa: BLE001
                    pass
                _Mdns.zc.close()
                _Mdns.zc = None
            if not ips:
                STATE["mdns"] = "waiting for a network"
                _Mdns.key = key
                return
            zc = Zeroconf(ip_version=IPVersion.V4Only)
            info = ServiceInfo("_http._tcp.local.", f"TOPS Civil Engineering App ({name})._http._tcp.local.",
                               addresses=[socket.inet_aton(ip) for ip in ips], port=port,
                               server=f"{name}.local.", properties={"path": "/"})
            zc.register_service(info, allow_name_change=True)
            _Mdns.zc, _Mdns.info, _Mdns.key = zc, info, key
            STATE["mdns"] = f"{name}.local"
            STATE["mdns_ips"] = ips
        except Exception as exc:                               # noqa: BLE001 - the numbers still work
            STATE["mdns"] = f"not working: {exc}"[:200]
            _Mdns.key = key


def mdns_loop(port, every=30):
    while True:
        try:
            _mdns_register(port)
        except Exception as exc:                               # noqa: BLE001
            STATE["mdns"] = f"not working: {exc}"[:200]
        time.sleep(every)


def mdns_stop():
    with _LOCK:
        if _Mdns.zc is not None:
            try:
                _Mdns.zc.unregister_all_services()
                _Mdns.zc.close()
            except Exception:                                  # noqa: BLE001
                pass
        _Mdns.zc = _Mdns.info = _Mdns.key = None


# ------------------------------------------------------------------------------------------ port 80 ---
def serve_port80(app):
    """Answer on port 80 too (http://tops.local with no :5000) when nothing else uses it."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.bind(("0.0.0.0", 80))
        s.close()
    except OSError:
        STATE["port80"] = False
        return False

    def run():
        try:
            from waitress import serve
            STATE["port80"] = True
            serve(app, host="0.0.0.0", port=80, threads=8, channel_timeout=120)
        except Exception:                                      # noqa: BLE001
            STATE["port80"] = False
    threading.Thread(target=run, daemon=True).start()
    time.sleep(0.5)
    return STATE["port80"]


# ------------------------------------------------------------------------------- 3. Windows hotspot ---
def _ps_quote(v):
    return "'" + str(v).replace("'", "''") + "'"


def hotspot_script(action, ssid="", password=""):
    """PowerShell for Windows Mobile hotspot: action 'ensure' (configure + switch on if off), 'off' or 'state'."""
    head = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$m = [System.WindowsRuntimeSystemExtensions].GetMethods()
$asTaskG = ($m | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
$asTaskA = ($m | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' })[0]
Function AwaitOp($op, $type) { $t = $asTaskG.MakeGenericMethod($type).Invoke($null, @($op)); $t.Wait(-1) | Out-Null; $t.Result }
Function AwaitAct($op) { $t = $asTaskA.Invoke($null, @($op)); $t.Wait(-1) | Out-Null }
$null = [Windows.Networking.Connectivity.NetworkInformation, Windows.Networking.Connectivity, ContentType=WindowsRuntime]
$null = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager, Windows.Networking.NetworkOperators, ContentType=WindowsRuntime]
$R = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringOperationResult]
$cp = [Windows.Networking.Connectivity.NetworkInformation]::GetInternetConnectionProfile()
if ($cp -eq $null) { $cp = [Windows.Networking.Connectivity.NetworkInformation]::GetConnectionProfiles() | Where-Object { $_.NetworkAdapter -ne $null } | Select-Object -First 1 }
if ($cp -eq $null) { Write-Output 'NONET'; exit 0 }
$tm = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager]::CreateFromConnectionProfile($cp)
"""
    if action == "state":
        body = "Write-Output ('STATE ' + $tm.TetheringOperationalState)\n"
    elif action == "off":
        body = ("if ($tm.TetheringOperationalState -eq 1) { $r = AwaitOp ($tm.StopTetheringAsync()) $R;"
                " Write-Output ('OFF ' + $r.Status) } else { Write-Output 'OFF' }\n")
    else:
        body = f"""
try {{ New-Item -Path 'HKLM:\\SYSTEM\\CurrentControlSet\\Services\\icssvc\\Settings' -Force | Out-Null
       Set-ItemProperty -Path 'HKLM:\\SYSTEM\\CurrentControlSet\\Services\\icssvc\\Settings' -Name 'PeerlessTimeoutEnabled' -Value 0 -Type DWord }} catch {{ }}
$changed = $false
$cfg = $tm.GetCurrentAccessPointConfiguration()
if ($cfg.Ssid -ne {_ps_quote(ssid)} -or $cfg.Passphrase -ne {_ps_quote(password)}) {{
  $cfg.Ssid = {_ps_quote(ssid)}; $cfg.Passphrase = {_ps_quote(password)}
  AwaitAct ($tm.ConfigureAccessPointAsync($cfg)); $changed = $true }}
if ($tm.TetheringOperationalState -eq 1 -and -not $changed) {{ Write-Output 'ON'; exit 0 }}
if ($tm.TetheringOperationalState -eq 1) {{ AwaitOp ($tm.StopTetheringAsync()) $R | Out-Null }}
$r = AwaitOp ($tm.StartTetheringAsync()) $R
Write-Output ('STARTED ' + $r.Status + ' ' + $r.AdditionalErrorMessage)
"""
    return head + body


def run_ps(script, timeout=60):
    """-> (ok, output). Windows PowerShell, no window."""
    if not is_windows():
        return False, "not Windows"
    enc = base64.b64encode(script.encode("utf-16-le")).decode()
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                            "-EncodedCommand", enc], capture_output=True, text=True, timeout=timeout,
                           creationflags=_NOWIN)
        out = (r.stdout or "").strip().splitlines()
        err = (r.stderr or "").strip()
        return r.returncode == 0, (out[-1] if out else err[:200])
    except Exception as exc:                                   # noqa: BLE001
        return False, str(exc)[:200]


def hotspot_settings():
    return {"on": mailer.gset("hs_on") == "1", "ssid": mailer.gset("hs_ssid") or DEFAULT_SSID,
            "password": mailer.gset("hs_pass") or ""}


def hotspot_message(out):
    o = (out or "").strip()
    if o == "ON" or o.startswith("STARTED Success"):
        return "on"
    if o.startswith("NONET"):
        return ("cannot start: Windows needs this PC to be connected to something first (a Wi-Fi, a cable or a"
                " modem), even without internet")
    if o.startswith("OFF"):
        return "off"
    return f"could not start ({o or 'no answer'})"


def hotspot_ensure(settings=None):
    """Switch the hotspot on (with its name and password) if it is off -> short status."""
    hs = settings or hotspot_settings()
    if not hs["on"] or not is_windows():
        return ""
    if len(hs["password"]) < 8:
        STATE["hotspot"] = "the password must have at least 8 letters or numbers"
        return STATE["hotspot"]
    ok, out = run_ps(hotspot_script("ensure", hs["ssid"], hs["password"]))
    STATE["hotspot"] = hotspot_message(out) if ok or out else "could not start"
    STATE["hotspot_at"] = datetime.now().strftime("%H:%M")
    return STATE["hotspot"]


def hotspot_off():
    ok, out = run_ps(hotspot_script("off"))
    STATE["hotspot"] = "off" if ok else f"could not stop ({out})"
    return STATE["hotspot"]


def hotspot_loop(get_settings=None, every=120):
    time.sleep(5)
    while True:
        try:
            hotspot_ensure(get_settings() if get_settings else None)
        except Exception as exc:                               # noqa: BLE001
            STATE["hotspot"] = f"could not start ({exc})"[:200]
        time.sleep(every)


# --------------------------------------------------------------------------- 1. start at switch-on ---
def task_xml(exe):
    """Windows Task Scheduler: start at switch-on as SYSTEM (before sign-in), look again every 5 minutes,
    restart after a failure, never stop it, also on battery."""
    exe = exe.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>Starts TOPS Civil Engineering App when this PC is switched on, before anybody signs in, so phones and other PCs can use it at once.</Description></RegistrationInfo>
  <Triggers>
    <BootTrigger><Enabled>true</Enabled><Delay>PT20S</Delay></BootTrigger>
    <TimeTrigger><StartBoundary>2026-01-01T00:00:00</StartBoundary><Enabled>true</Enabled>
      <Repetition><Interval>PT5M</Interval><StopAtDurationEnd>false</StopAtDurationEnd></Repetition></TimeTrigger>
  </Triggers>
  <Principals><Principal id="Author"><UserId>S-1-5-18</UserId><RunLevel>HighestAvailable</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings><StopOnIdleEnd>false</StopOnIdleEnd><RestartOnIdle>false</RestartOnIdle></IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>5</Priority>
    <RestartOnFailure><Interval>PT1M</Interval><Count>999</Count></RestartOnFailure>
  </Settings>
  <Actions Context="Author"><Exec><Command>"{exe}"</Command><Arguments>--service</Arguments></Exec></Actions>
</Task>
"""


def _schtasks(*args):
    try:
        r = subprocess.run(["schtasks", *args], capture_output=True, text=True, timeout=30, creationflags=_NOWIN)
        return r.returncode == 0, ((r.stdout or "") + (r.stderr or "")).strip()
    except Exception as exc:                                   # noqa: BLE001
        return False, str(exc)


def install_task(exe, folder):
    """-> (ok, message). Needs administrator rights (the installer has them)."""
    if not is_windows():
        return False, "not Windows"
    path = os.path.join(folder, "tops_startup_task.xml")
    with open(path, "w", encoding="utf-16") as fh:
        fh.write(task_xml(exe))
    ok, out = _schtasks("/Create", "/TN", TASK, "/XML", path, "/F")
    STATE["task_at"] = 0.0
    return ok, out


def remove_task():
    return _schtasks("/Delete", "/TN", TASK, "/F")


def task_installed():
    """True / False, or None when it cannot be known (not Windows). Asked at most once a minute."""
    if not is_windows():
        return None
    if time.time() - STATE["task_at"] > 60:
        ok, _ = _schtasks("/Query", "/TN", TASK)
        STATE["task"], STATE["task_at"] = ok, time.time()
    return STATE["task"]


def boot_time():
    """When this PC was switched on (seconds since 1970)."""
    try:
        if is_windows():
            import ctypes
            ctypes.windll.kernel32.GetTickCount64.restype = ctypes.c_ulonglong
            return time.time() - ctypes.windll.kernel32.GetTickCount64() / 1000.0
        with open("/proc/uptime") as fh:
            return time.time() - float(fh.read().split()[0])
    except Exception:                                          # noqa: BLE001
        return 0.0


def _stop_file(root):
    return os.path.join(root, "server_stopped.txt")


def mark_stopped(root):
    """'Stop the server': stay stopped until the PC is switched on again (the 5-minute check must not restart it)."""
    try:
        with open(_stop_file(root), "w") as fh:
            fh.write(str(boot_time()))
    except OSError:
        pass


def stopped_this_boot(root):
    try:
        with open(_stop_file(root)) as fh:
            return abs(float(fh.read().strip() or 0) - boot_time()) < 300
    except (OSError, ValueError):
        return False


def clear_stopped(root):
    try:
        os.remove(_stop_file(root))
    except OSError:
        pass


# ------------------------------------------------------------- the crest by the clock talks to the server ---
def token_path(root):
    return os.path.join(root, "local_token.txt")


def ensure_token(root):
    p = token_path(root)
    try:
        with open(p) as fh:
            t = fh.read().strip()
        if len(t) >= 20:
            return t
    except OSError:
        pass
    t = secrets.token_hex(20)
    try:
        with open(p, "w") as fh:
            fh.write(t)
    except OSError:
        pass
    return t


def start(A, mode, port, extra80=True):
    """Called once when the server starts (launcher or app.py)."""
    STATE["started"] = datetime.now().strftime("%a %d %b %Y, %H:%M")
    STATE["mode"] = mode
    ensure_token(A.ROOT_DIR)
    clear_stopped(A.ROOT_DIR)
    if extra80 and os.environ.get("TOPS_NO_PORT80") != "1":
        threading.Thread(target=serve_port80, args=(A.app,), daemon=True).start()
    if os.environ.get("TOPS_NO_MDNS") != "1":
        threading.Thread(target=mdns_loop, args=(port,), daemon=True).start()
    if is_windows():
        threading.Thread(target=hotspot_loop, daemon=True).start()


# ----------------------------------------------------------------------------------------- web pages ---
def qr_svg(text):
    try:
        import io
        import segno
        buf = io.BytesIO()
        segno.make(text, error="m").save(buf, kind="svg", scale=5, border=1, dark="#124d29", xmldecl=False)
        return buf.getvalue().decode("utf-8")
    except Exception:                                          # noqa: BLE001
        return ""


def addresses(port):
    """[(label, url, note)] for the Connect page, best first."""
    suf = port_suffix(port)
    hs = hotspot_settings()
    ips = lan_ips()
    out = []
    if hs["on"] or HOTSPOT_IP in ips:
        out.append(("This PC's own hotspot", f"http://{HOTSPOT_IP}{suf}",
                    f"Join the Wi-Fi {hs['ssid']} first. This address never changes."))
    out.append(("By name, on any network", f"http://{local_name()}.local{suf}",
                "Works on iPhones, PCs and most new Android phones, whatever number the PC got."))
    for ip in ips:
        if ip != HOTSPOT_IP:
            out.append(("This PC's number right now", f"http://{ip}{suf}",
                        "Always works on this network; it may change on another hotspot."))
    return out


def register(A):
    from flask import abort, flash, jsonify, redirect, render_template, request, url_for

    app = A.app
    app.add_template_global(lambda: {"name": local_name(), "port80": STATE["port80"]}, "net_name")

    @app.route("/connect")
    def connect_page():
        """Public: the addresses of the app with QR codes, for phones."""
        rows = [{"label": a, "url": u, "note": n, "qr": qr_svg(u)} for a, u, n in addresses(A.PORT)]
        return render_template("connect.html", rows=rows, hs=hotspot_settings())

    @app.route("/network", methods=["GET", "POST"])
    @A.roles_required("admin")
    def network_page():
        if request.method == "POST":
            f = request.form
            act = f.get("action")
            if act == "name":
                n = "".join(ch for ch in (f.get("name") or "").lower() if ch.isalnum() or ch == "-").strip("-")[:30]
                mailer.gput("net_name", n or DEFAULT_NAME)
                flash(f"Saved. The app is now announced as http://{local_name()}.local (it takes up to a minute).", "ok")
            elif act in ("hs_save", "hs_now"):
                ssid = (f.get("ssid") or "").strip()[:32] or DEFAULT_SSID
                pw = (f.get("password") or "").strip()
                if f.get("on") and not 8 <= len(pw) <= 63:
                    flash("The hotspot password must have 8 to 63 letters or numbers.", "error")
                    return redirect(url_for("network_page") + "#hotspot")
                mailer.gput("hs_on", "1" if f.get("on") else "0")
                mailer.gput("hs_ssid", ssid)
                mailer.gput("hs_pass", pw)
                if f.get("on"):
                    st = hotspot_ensure() if is_windows() else "will start on the Windows PC"
                    flash(f"Saved. Hotspot {ssid}: {st}. Phones join {ssid} and open http://{HOTSPOT_IP}"
                          f"{port_suffix(A.PORT)}.", "ok" if st in ("on", "will start on the Windows PC") else "warn")
                else:
                    if is_windows() and act == "hs_save" and f.get("was_on"):
                        hotspot_off()
                    flash("Saved. The app does not switch the hotspot on.", "ok")
            elif act == "task":
                exe = sys.executable if getattr(sys, "frozen", False) else ""
                if not exe:
                    flash("This works in the installed app only (TOPS Civil Engineering App.exe).", "error")
                else:
                    ok, out = install_task(exe, A.ROOT_DIR)
                    flash("✓ The app now starts when this PC is switched on, before anybody signs in." if ok else
                          "Windows did not allow it: install the app again with \"Start the app automatically\""
                          f" ticked, or open the app as administrator once. ({out[:150]})", "ok" if ok else "error")
            return redirect(url_for("network_page"))
        try:
            import keepawake
            ka = dict(keepawake.STATE)
        except Exception:                                      # noqa: BLE001
            ka = {"awake": None, "power": []}
        rows = [{"label": a, "url": u, "note": n} for a, u, n in addresses(A.PORT)]
        return render_template("network.html", st=dict(STATE), ka=ka, task=task_installed(), hs=hotspot_settings(),
                               name=local_name(), rows=rows, windows=is_windows(), hotspot_ip=HOTSPOT_IP,
                               slow=A.slow_pages())

    @app.route("/__local/<act>")
    def local_control(act):
        """For the crest by the clock on this PC only (a token kept in the data folder)."""
        if request.remote_addr not in ("127.0.0.1", "::1") or \
                request.headers.get("X-Local-Token") != ensure_token(A.ROOT_DIR):
            abort(404)
        if act == "status":
            return jsonify(ok=True, version=A.VERSION, hotspot=hotspot_settings(), mode=STATE["mode"],
                           state=STATE["hotspot"])
        if act == "backup":
            A.AUTO.later("manual")
            return jsonify(ok=True)
        if act == "stop":
            mark_stopped(A.ROOT_DIR)
            try:
                A.AUTO.make("stop")
            except Exception:                                  # noqa: BLE001
                pass
            threading.Timer(1.0, lambda: os._exit(0)).start()
            return jsonify(ok=True)
        abort(404)
