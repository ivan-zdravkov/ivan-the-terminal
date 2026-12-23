"""Keep a game running on the host between Moonlight streams: started outside Apollo's process tree, so a quit
from the client can't close it; paused when the stream ends (minimized, idle priority: Eden-based builds pause
emulation on their own when in the background); brought back onto the stream's display and focused when a stream
starts, so play resumes where it stopped.

Nothing here may block Apollo: window calls into the game are asynchronous (a hung game would otherwise hang
every command and Apollo with it), the slow part of `up` runs in a detached worker, and a game that stays hung is
closed and started again. Every step is logged to <user>/log/itt-stay.log. Windows only; the pure parts are
testable anywhere."""
import ctypes
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path, PureWindowsPath
from xml.sax.saxutils import escape

TASK_FOLDER = "ivan-the-terminal"
IDLE, NORMAL = 0x40, 0x20  # priority classes
SW_MINIMIZE, SW_RESTORE = 6, 9
WS_CAPTION = 0x00C00000
SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_FRAMECHANGED, SWP_ASYNC = 0x1, 0x2, 0x4, 0x20, 0x4000
NO_WINDOW, DETACHED, NEW_GROUP, BREAKAWAY = 0x08000000, 0x00000008, 0x00000200, 0x01000000
LOCK_STALE = 180  # s: a worker lock older than this is from a worker that died


def task_name(folder):
    return f"{TASK_FOLDER}\\stay {re.sub(r'[^A-Za-z0-9 ._-]', '', PureWindowsPath(folder).name).strip()}"


def task_xml(exe, args, cwd):
    """A Task Scheduler task that starts the game in the logged-on user's session, at normal priority, with no
    run-time limit (tasks default to below-normal priority and a 72 h limit)."""
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>Started by ivan-the-terminal emulators stay, outside Apollo</Description></RegistrationInfo>
  <Principals><Principal id="Author"><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>4</Priority>
  </Settings>
  <Actions Context="Author"><Exec>
    <Command>{escape(str(exe))}</Command>
    <Arguments>{escape(args)}</Arguments>
    <WorkingDirectory>{escape(str(cwd))}</WorkingDirectory>
  </Exec></Actions>
</Task>
"""


def inside(path, folder):
    """True when `path` (a process image) is under `folder`, case-insensitively as Windows compares paths."""
    p, f = os.path.normcase(os.path.abspath(path)), os.path.normcase(os.path.abspath(folder))
    return p.startswith(f.rstrip("\\/") + os.sep)


def log(user, msg):
    f = Path(user) / "log" / "itt-stay.log"
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        if f.is_file() and f.stat().st_size > 1 << 20:
            f.replace(f.with_suffix(".old.log"))
        with f.open("a", encoding="utf-8") as out:
            out.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} [{os.getpid()}] {msg}\n")
    except OSError:
        pass


def take_lock(user, now=None):
    """One worker per game at a time (Apollo runs `up` as the command and again as the resume command).
    Returns the lock path, or None when a live worker holds it."""
    lock = Path(user) / "itt-stay.lock"
    now = now or time.time()
    try:
        if lock.is_file() and now - lock.stat().st_mtime > LOCK_STALE:
            lock.unlink()
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return None
    os.write(fd, str(os.getpid()).encode())
    os.close(fd)
    return lock


def launch(exe, args, cwd):
    """(Re)register the task and run it; returns at once."""
    with tempfile.NamedTemporaryFile("w", suffix=".xml", encoding="utf-16", delete=False) as f:
        f.write(task_xml(exe, args, cwd))
    try:
        for cmd in (["schtasks", "/create", "/tn", task_name(cwd), "/xml", f.name, "/f"],
                    ["schtasks", "/run", "/tn", task_name(cwd)]):
            out = subprocess.run(cmd, capture_output=True, text=True, errors="replace", creationflags=NO_WINDOW)
            if out.returncode:
                raise OSError(f"{' '.join(cmd[:2])} failed: {(out.stderr or out.stdout).strip()}")
    finally:
        os.unlink(f.name)


def spawn(argv):
    """Start `argv` detached, with no console, outside Apollo's job when it allows that; returns at once."""
    for flags in (NO_WINDOW | NEW_GROUP | BREAKAWAY, NO_WINDOW | NEW_GROUP):
        try:
            return subprocess.Popen(argv, creationflags=flags, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
        except OSError:
            continue
    raise OSError(f"could not start {argv[0]}")


# ---------- Windows: windows and processes ----------
_API = None


def _api():
    global _API
    if _API:
        return _API
    from ctypes import wintypes as w
    u, k = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    enum = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    sig = [(u.EnumWindows, w.BOOL, [enum, w.LPARAM]),
           (u.GetWindowThreadProcessId, w.DWORD, [w.HWND, ctypes.POINTER(w.DWORD)]),
           (u.IsWindowVisible, w.BOOL, [w.HWND]), (u.IsIconic, w.BOOL, [w.HWND]),
           (u.IsHungAppWindow, w.BOOL, [w.HWND]),
           (u.GetWindow, w.HWND, [w.HWND, ctypes.c_uint]),
           (u.InternalGetWindowText, ctypes.c_int, [w.HWND, w.LPWSTR, ctypes.c_int]),  # never messages the window
           (u.ShowWindowAsync, w.BOOL, [w.HWND, ctypes.c_int]),
           (u.GetWindowLongW, ctypes.c_long, [w.HWND, ctypes.c_int]),
           (u.GetWindowRect, w.BOOL, [w.HWND, ctypes.POINTER(w.RECT)]),
           (u.SetWindowPos, w.BOOL, [w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                     ctypes.c_uint]),
           (u.MonitorFromPoint, w.HMONITOR, [w.POINT, w.DWORD]), (u.MonitorFromWindow, w.HMONITOR, [w.HWND, w.DWORD]),
           (u.GetMonitorInfoW, w.BOOL, [w.HMONITOR, ctypes.c_void_p]),
           (u.SetForegroundWindow, w.BOOL, [w.HWND]), (u.GetForegroundWindow, w.HWND, []),
           (u.keybd_event, None, [w.BYTE, w.BYTE, w.DWORD, ctypes.c_void_p]),
           (u.SetProcessDpiAwarenessContext, w.BOOL, [ctypes.c_void_p]),
           (k.OpenProcess, w.HANDLE, [w.DWORD, w.BOOL, w.DWORD]), (k.CloseHandle, w.BOOL, [w.HANDLE]),
           (k.QueryFullProcessImageNameW, w.BOOL, [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]),
           (k.K32EnumProcesses, w.BOOL, [ctypes.POINTER(w.DWORD), w.DWORD, ctypes.POINTER(w.DWORD)]),
           (k.TerminateProcess, w.BOOL, [w.HANDLE, ctypes.c_uint]),
           (k.SetPriorityClass, w.BOOL, [w.HANDLE, w.DWORD])]
    for f, res, args in sig:
        f.restype, f.argtypes = res, args
    u.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # per-monitor v2: real pixels, not scaled ones
    _API = u, k, w, enum
    return _API


def image(pid):
    _, k, w, _ = _api()
    h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    buf, n = ctypes.create_unicode_buffer(32768), w.DWORD(32768)
    path = buf.value if h and k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)) else ""
    if h:
        k.CloseHandle(h)
    return path


def processes(folder):
    """{pid: image} of every process running from `folder` (the launcher and the emulator it starts)."""
    _, k, w, _ = _api()
    pids, got = (w.DWORD * 8192)(), w.DWORD()
    k.K32EnumProcesses(pids, ctypes.sizeof(pids), ctypes.byref(got))
    found = {}
    for pid in pids[:got.value // ctypes.sizeof(w.DWORD)]:
        img = image(pid) if pid else ""
        if img and inside(img, folder):
            found[pid] = img
    return found


def windows(folder):
    """[(hwnd, pid)] of the visible top-level windows whose process runs from `folder`."""
    u, _, w, enum = _api()
    found, images = [], {}

    def each(hwnd, _):
        pid = w.DWORD()
        u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if u.IsWindowVisible(hwnd) and not u.GetWindow(hwnd, 4) \
                and u.InternalGetWindowText(hwnd, ctypes.create_unicode_buffer(2), 2):
            if pid.value not in images:
                images[pid.value] = image(pid.value)
            if images[pid.value] and inside(images[pid.value], folder):
                found.append((hwnd, pid.value))
        return True

    u.EnumWindows(enum(each), 0)
    return found


def describe(wins):
    u, _, w, _ = _api()
    out = []
    for hwnd, pid in wins:
        r = w.RECT()
        u.GetWindowRect(hwnd, ctypes.byref(r))
        out.append(f"{Path(image(pid)).name}:{pid} hwnd={hwnd} rect={r.left},{r.top},{r.right},{r.bottom}"
                   f"{' minimized' if u.IsIconic(hwnd) else ''}{' HUNG' if u.IsHungAppWindow(hwnd) else ''}")
    return "; ".join(out) or "no windows"


def hung(wins):
    u, _, _, _ = _api()
    return [h for h, _ in wins if u.IsHungAppWindow(h)]


def set_priority(pid, cls):
    _, k, _, _ = _api()
    h = k.OpenProcess(0x0200, False, pid)  # PROCESS_SET_INFORMATION
    if h:
        k.SetPriorityClass(h, cls)
        k.CloseHandle(h)


def kill(folder):
    _, k, _, _ = _api()
    procs = processes(folder)
    for pid in procs:
        h = k.OpenProcess(0x0001, False, pid)  # PROCESS_TERMINATE
        if h:
            k.TerminateProcess(h, 1)
            k.CloseHandle(h)
    return procs


def pause(folder):
    """Minimize the game (Eden pauses itself in the background) and drop it to idle priority. Asynchronous: a hung
    game is left alone rather than blocking the caller."""
    u, _, _, _ = _api()
    wins = windows(folder)
    for hwnd, pid in wins:
        if not u.IsHungAppWindow(hwnd):
            u.ShowWindowAsync(hwnd, SW_MINIMIZE)
        set_priority(pid, IDLE)
    return wins


def primary_rect():
    u, _, w, _ = _api()

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", w.DWORD), ("rcMonitor", w.RECT), ("rcWork", w.RECT), ("dwFlags", w.DWORD)]

    mi = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
    u.GetMonitorInfoW(u.MonitorFromPoint(w.POINT(0, 0), 1), ctypes.byref(mi))  # MONITOR_DEFAULTTOPRIMARY
    r = mi.rcMonitor
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def resume(folder):
    """Normal priority, restore, put the window on the primary display (the stream's virtual display: the one it
    was on is gone after a quit), focus it so Eden carries on. Returns the windows; skips hung ones."""
    u, _, w, _ = _api()
    wins = [(h, p) for h, p in windows(folder) if not u.IsHungAppWindow(h)]
    x, y, cx, cy = primary_rect()
    for hwnd, pid in wins:
        set_priority(pid, NORMAL)
        if u.IsIconic(hwnd):
            u.ShowWindowAsync(hwnd, SW_RESTORE)
            for _ in range(20):
                if not u.IsIconic(hwnd):
                    break
                time.sleep(0.05)
        r = w.RECT()
        u.GetWindowRect(hwnd, ctypes.byref(r))
        if not u.GetWindowLongW(hwnd, -16) & WS_CAPTION:  # GWL_STYLE: borderless = fullscreen, fill the display
            if (r.left, r.top, r.right - r.left, r.bottom - r.top) != (x, y, cx, cy):
                u.SetWindowPos(hwnd, None, x, y, cx, cy, SWP_NOZORDER | SWP_FRAMECHANGED | SWP_ASYNC)
        elif u.MonitorFromWindow(hwnd, 2) != u.MonitorFromPoint(w.POINT(0, 0), 1):
            u.SetWindowPos(hwnd, None, x, y, 0, 0, SWP_NOSIZE | SWP_NOZORDER | SWP_ASYNC)
        for _ in range(5):  # Windows only hands focus to a process that just had input: tap Alt first
            u.keybd_event(0x12, 0, 0, None)
            u.keybd_event(0x12, 0, 2, None)
            u.SetWindowPos(hwnd, None, 0, 0, 0, 0, SWP_NOSIZE | SWP_NOMOVE | SWP_ASYNC)  # HWND_TOP
            u.SetForegroundWindow(hwnd)
            if u.GetForegroundWindow() == hwnd:
                break
            time.sleep(0.1)
    return wins


def work(user, exe, args, boot=90, settle=15):
    """What `up` does, in a detached worker: resume the running game; close it when it stays hung; start it when
    it isn't running, then focus it once its window appears (a task-started window has no focus, and Eden pauses
    itself in the background)."""
    folder = Path(user).parent
    if processes(folder):
        for _ in range(settle * 2):
            wins = windows(folder)
            if wins and not hung(wins):
                log(user, f"resume: {describe(wins)}")
                resume(folder)
                log(user, f"resumed: {describe(windows(folder))}")
                return "resumed"
            time.sleep(0.5)
        log(user, f"still hung or windowless after {settle} s ({describe(windows(folder))}): closing it")
        log(user, f"killed {sorted(Path(i).name for i in kill(folder).values())}")
        time.sleep(1)
    launch(exe, args, folder)
    log(user, f"started {Path(exe).name} {args}")
    for _ in range(boot * 2):
        wins = windows(folder)
        if wins and not hung(wins):
            time.sleep(1)
            resume(folder)
            log(user, f"focused after start: {describe(windows(folder))}")
            return "started"
        time.sleep(0.5)
    log(user, f"no responsive window {boot} s after the start: {describe(windows(folder))}")
    return "started, no window"


KEPT = re.compile(r'\bstay up --user "([^"]+)"')


def others(apps, uuid="", name=""):
    """The user folders of the always-on games in Apollo's apps.json `apps` to close before the app being launched
    (matched by Apollo's APOLLO_APP_UUID, else its name) starts: every kept game but its own. None when nothing
    should close: the app is unknown, or it starts nothing (the Desktop stream)."""
    app = next((a for a in apps if uuid and a.get("uuid", "").upper() == uuid.upper()), None) \
        or next((a for a in apps if name and a.get("name") == name), None)
    if not app or not (app.get("cmd") or app.get("detached")):
        return None
    own = set(KEPT.findall(app.get("cmd", "")))
    return sorted({u for a in apps for u in KEPT.findall(a.get("cmd", ""))} - own)


def worker_argv(script, user, command):
    """The detached worker's command line: pythonw (no console) running this skill's `stay work`."""
    py = Path(sys.executable)
    pyw = py.with_name("pythonw.exe")
    return [str(pyw if pyw.is_file() else py), "-I", str(script), "stay", "work", "--user", str(user), "--",
            *command]
