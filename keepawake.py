"""3.0 Nov: the PC that runs the app keeps serving the other PCs and phones: it does not go to sleep, and the
app keeps running when the PC is locked or the screen turns off (Windows only; nothing happens on other systems).

1. While the app runs it tells Windows "keep the system working" (SetThreadExecutionState + a power request, the
   way video players and backup programs do). The SCREEN may still turn off and the PC may be locked: the app keeps
   answering. Closing the app gives normal sleep back.
2. Once: sleep / hibernate "Never" and closing the lid "Do nothing", plugged in AND on battery (3.0 Nov: the main
   PC must never sleep), and network connectivity kept on in standby. The screen still turns off as Windows decides.
Set TOPS_ALLOW_SLEEP=1 to leave Windows power settings alone.
"""
import os
import subprocess

_KEEP = []                                      # the power request handle must stay alive
STATE = {"awake": None, "power": []}             # 3.0 Nov: for the Server health box


def _quiet(cmd):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=15,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return r.returncode == 0
    except Exception:                                  # noqa: BLE001
        return False


def plugged_in_settings():
    """Windows Power Options so the PC keeps serving (plugged in and on battery): -> list of what was set."""
    done = []
    for cmd, what in ((["powercfg", "/change", "standby-timeout-ac", "0"], "sleep: never (plugged in)"),
                      (["powercfg", "/change", "hibernate-timeout-ac", "0"], "hibernate: never (plugged in)"),
                      (["powercfg", "/change", "standby-timeout-dc", "0"], "sleep: never (battery)"),
                      (["powercfg", "/change", "hibernate-timeout-dc", "0"], "hibernate: never (battery)"),
                      (["powercfg", "/setacvalueindex", "SCHEME_CURRENT", "SUB_BUTTONS", "LIDACTION", "0"],
                       "closing the lid: do nothing (plugged in)"),
                      (["powercfg", "/setdcvalueindex", "SCHEME_CURRENT", "SUB_BUTTONS", "LIDACTION", "0"],
                       "closing the lid: do nothing (battery)"),
                      (["powercfg", "/setacvalueindex", "SCHEME_CURRENT", "SUB_NONE", "CONNECTIVITYINSTANDBY", "1"],
                       "network kept on in standby (plugged in)")):
        if _quiet(cmd):
            done.append(what)
    _quiet(["powercfg", "/setactive", "SCHEME_CURRENT"])
    STATE["power"] = done
    return done


def start():
    """-> a line for the server window ('' when not on Windows)."""
    if os.name != "nt":
        return ""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.windll.kernel32
    ES_CONTINUOUS, ES_SYSTEM_REQUIRED, ES_AWAYMODE_REQUIRED = 0x80000000, 0x00000001, 0x00000040
    ok = bool(k32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_AWAYMODE_REQUIRED)
              or k32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED))
    try:                                           # also a power request: honoured when the screen is off / locked

        class REASON(ctypes.Structure):
            _fields_ = [("Version", wintypes.ULONG), ("Flags", wintypes.DWORD), ("Reason", wintypes.LPWSTR)]

        reason = REASON(0, 1, "TOPS Result Web is serving other PCs and phones")   # POWER_REQUEST_CONTEXT_SIMPLE_STRING
        k32.PowerCreateRequest.restype = wintypes.HANDLE
        k32.PowerCreateRequest.argtypes = [ctypes.POINTER(REASON)]
        h = k32.PowerCreateRequest(ctypes.byref(reason))
        if h and h != wintypes.HANDLE(-1).value:
            for kind in (1, 3):                    # PowerRequestSystemRequired, PowerRequestExecutionRequired
                k32.PowerSetRequest(wintypes.HANDLE(h), kind)
            _KEEP.append((reason, h))
            ok = True
    except Exception:                                  # noqa: BLE001
        pass
    if os.environ.get("TOPS_ALLOW_SLEEP") != "1":   # beside the server: never delays the start
        import threading

        def later():
            done = plugged_in_settings()
            if done:
                print(f"  ☕ Windows power options set: {', '.join(done)}.", flush=True)
        threading.Thread(target=later, daemon=True).start()
    STATE["awake"] = ok
    if not ok:
        return "  ⚠ Could not stop this PC from sleeping: set Sleep to Never in Windows Settings > Power."
    return ("  ☕ This PC will not sleep while the app is running (the screen may turn off and the PC may be locked:"
            " the other PCs and phones keep working).")
