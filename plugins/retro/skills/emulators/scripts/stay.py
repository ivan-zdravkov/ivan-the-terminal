"""Keep a game running on the host between Moonlight streams: started outside Apollo's process tree, so a quit
from the client can't close it; paused when the stream ends (minimized, idle priority: Eden-based builds pause
emulation on their own when in the background); brought back onto the stream's display and focused when a stream
starts, so play resumes where it stopped. Windows only; the pure parts are testable anywhere."""
import ctypes
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path, PureWindowsPath
from xml.sax.saxutils import escape

TASK_FOLDER = "ivan-the-terminal"
IDLE, NORMAL = 0x40, 0x20  # priority classes
SW_MINIMIZE, SW_RESTORE = 6, 9
WS_CAPTION = 0x00C00000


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


def launch(exe, args, cwd):
    """(Re)register the task and run it; returns at once."""
    with tempfile.NamedTemporaryFile("w", suffix=".xml", encoding="utf-16", delete=False) as f:
        f.write(task_xml(exe, args, cwd))
    try:
        for cmd in (["schtasks", "/create", "/tn", task_name(cwd), "/xml", f.name, "/f"],
                    ["schtasks", "/run", "/tn", task_name(cwd)]):
            out = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
            if out.returncode:
                raise OSError(f"{' '.join(cmd[:2])} failed: {(out.stderr or out.stdout).strip()}")
    finally:
        os.unlink(f.name)


# ---------- Windows: windows and processes ----------
_API = None


def _api():
    global _API
    if _API:
        return _API
    from ctypes import wintypes as w
    u, k = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    w.WNDENUMPROC = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    sig = [(u.EnumWindows, w.BOOL, [w.WNDENUMPROC, w.LPARAM]),
           (u.GetWindowThreadProcessId, w.DWORD, [w.HWND, ctypes.POINTER(w.DWORD)]),
           (u.IsWindowVisible, w.BOOL, [w.HWND]), (u.IsIconic, w.BOOL, [w.HWND]),
           (u.GetWindow, w.HWND, [w.HWND, ctypes.c_uint]), (u.GetWindowTextLengthW, ctypes.c_int, [w.HWND]),
           (u.ShowWindow, w.BOOL, [w.HWND, ctypes.c_int]), (u.GetWindowLongW, ctypes.c_long, [w.HWND, ctypes.c_int]),
           (u.GetWindowRect, w.BOOL, [w.HWND, ctypes.POINTER(w.RECT)]),
           (u.SetWindowPos, w.BOOL, [w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                     ctypes.c_uint]),
           (u.MonitorFromPoint, w.HMONITOR, [w.POINT, w.DWORD]), (u.MonitorFromWindow, w.HMONITOR, [w.HWND, w.DWORD]),
           (u.GetMonitorInfoW, w.BOOL, [w.HMONITOR, ctypes.c_void_p]),
           (u.SetForegroundWindow, w.BOOL, [w.HWND]), (u.GetForegroundWindow, w.HWND, []),
           (u.BringWindowToTop, w.BOOL, [w.HWND]),
           (u.keybd_event, None, [w.BYTE, w.BYTE, w.DWORD, ctypes.c_void_p]),
           (k.OpenProcess, w.HANDLE, [w.DWORD, w.BOOL, w.DWORD]), (k.CloseHandle, w.BOOL, [w.HANDLE]),
           (k.QueryFullProcessImageNameW, w.BOOL, [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]),
           (k.SetPriorityClass, w.BOOL, [w.HANDLE, w.DWORD])]
    for f, res, args in sig:
        f.restype, f.argtypes = res, args
    u.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # per-monitor v2: real pixels, not scaled ones
    _API = u, k, w
    return _API


def windows(folder):
    """[(hwnd, pid)] of the visible top-level windows whose process runs from `folder`."""
    u, k, w = _api()
    found, images = [], {}

    def image(pid):
        if pid not in images:
            h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            buf, n = ctypes.create_unicode_buffer(32768), w.DWORD(32768)
            images[pid] = buf.value if h and k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)) else ""
            if h:
                k.CloseHandle(h)
        return images[pid]

    def each(hwnd, _):
        pid = w.DWORD()
        u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if u.IsWindowVisible(hwnd) and not u.GetWindow(hwnd, 4) and u.GetWindowTextLengthW(hwnd) \
                and inside(image(pid.value) or "?", folder):
            found.append((hwnd, pid.value))
        return True

    u.EnumWindows(w.WNDENUMPROC(each), 0)
    return found


def set_priority(pid, cls):
    u, k, w = _api()
    h = k.OpenProcess(0x0200, False, pid)  # PROCESS_SET_INFORMATION
    if h:
        k.SetPriorityClass(h, cls)
        k.CloseHandle(h)


def pause(folder):
    """Minimize the game (Eden pauses itself in the background) and drop it to idle priority."""
    u, _, _ = _api()
    wins = windows(folder)
    for hwnd, pid in wins:
        u.ShowWindow(hwnd, SW_MINIMIZE)
        set_priority(pid, IDLE)
    return wins


def primary_rect():
    u, _, w = _api()

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", w.DWORD), ("rcMonitor", w.RECT), ("rcWork", w.RECT), ("dwFlags", w.DWORD)]

    mi = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
    u.GetMonitorInfoW(u.MonitorFromPoint(w.POINT(0, 0), 1), ctypes.byref(mi))  # MONITOR_DEFAULTTOPRIMARY
    r = mi.rcMonitor
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def resume(folder):
    """Normal priority, restore, put the window on the primary display (the stream's virtual display: the one it
    was on is gone after a quit), focus it so Eden carries on."""
    u, _, w = _api()
    wins = windows(folder)
    x, y, cx, cy = primary_rect()
    for hwnd, pid in wins:
        set_priority(pid, NORMAL)
        if u.IsIconic(hwnd):
            u.ShowWindow(hwnd, SW_RESTORE)
        r = w.RECT()
        u.GetWindowRect(hwnd, ctypes.byref(r))
        if not u.GetWindowLongW(hwnd, -16) & WS_CAPTION:  # GWL_STYLE: borderless = fullscreen, fill the display
            if (r.left, r.top, r.right - r.left, r.bottom - r.top) != (x, y, cx, cy):
                u.SetWindowPos(hwnd, None, x, y, cx, cy, 0x0004 | 0x0020)  # NOZORDER | FRAMECHANGED
        elif u.MonitorFromWindow(hwnd, 2) != u.MonitorFromPoint(w.POINT(0, 0), 1):
            u.SetWindowPos(hwnd, None, x, y, 0, 0, 0x0001 | 0x0004)  # NOSIZE | NOZORDER
        for _ in range(5):  # Windows only hands focus to a process that just had input: tap Alt first
            u.keybd_event(0x12, 0, 0, None)
            u.keybd_event(0x12, 0, 2, None)
            u.BringWindowToTop(hwnd)
            u.SetForegroundWindow(hwnd)
            if u.GetForegroundWindow() == hwnd:
                break
            time.sleep(0.1)
    return wins
