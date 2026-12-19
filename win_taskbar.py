from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import os
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

user32 = ctypes.windll.user32
shell32 = ctypes.windll.shell32
kernel32 = ctypes.windll.kernel32

GWL_STYLE = -16
GWL_EXSTYLE = -20
WS_CAPTION = 0x00C00000
WS_SYSMENU = 0x00080000
WS_THICKFRAME = 0x00040000
WS_MINIMIZEBOX = 0x00020000
WS_EX_TOOLWINDOW = 0x00000080

GW_OWNER = 4

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010

SW_SHOWNORMAL = 1
SW_RESTORE = 9

ASFW_ANY = 0xFFFFFFFF

WM_LBUTTONDOWN = 0x0201
SMTO_ABORTIFHUNG = 0x0002

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


ABM_GETSTATE = 0x00000004
ABS_AUTOHIDE = 0x00000001

MONITOR_DEFAULTTOPRIMARY = 1

DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
STARTF_USESHOWWINDOW = 0x00000001


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class POINT(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_long),
        ("y", ctypes.c_long),
    ]


class WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = [
        ("length", wt.UINT),
        ("flags", wt.UINT),
        ("showCmd", wt.UINT),
        ("ptMinPosition", POINT),
        ("ptMaxPosition", POINT),
        ("rcNormalPosition", RECT),
    ]


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", wt.DWORD),
    ]


class APPBARDATA(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("hWnd", wt.HWND),
        ("uCallbackMessage", wt.UINT),
        ("uEdge", wt.UINT),
        ("rc", RECT),
        ("lParam", ctypes.c_ssize_t),
    ]


WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

# Configure pointer-safe Win32 signatures
user32.GetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowPos.argtypes = [
    wt.HWND,
    wt.HWND,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wt.UINT,
]
user32.SetWindowPos.restype = wt.BOOL
user32.FindWindowW.argtypes = [wt.LPCWSTR, wt.LPCWSTR]
user32.FindWindowW.restype = wt.HWND
user32.FindWindowExW.argtypes = [wt.HWND, wt.HWND, wt.LPCWSTR, wt.LPCWSTR]
user32.FindWindowExW.restype = wt.HWND
user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(RECT)]
user32.GetWindowRect.restype = wt.BOOL
user32.GetWindowPlacement.argtypes = [wt.HWND, ctypes.POINTER(WINDOWPLACEMENT)]
user32.GetWindowPlacement.restype = wt.BOOL
user32.GetDpiForWindow.argtypes = [wt.HWND]
user32.GetDpiForWindow.restype = wt.UINT
user32.MonitorFromWindow.argtypes = [wt.HWND, wt.DWORD]
user32.MonitorFromWindow.restype = wt.HMONITOR
user32.GetMonitorInfoW.argtypes = [wt.HMONITOR, ctypes.POINTER(MONITORINFO)]
user32.GetMonitorInfoW.restype = wt.BOOL
user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = wt.HWND
user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.GetWindowTextLengthW.argtypes = [wt.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.IsWindowVisible.restype = wt.BOOL
user32.IsIconic.argtypes = [wt.HWND]
user32.IsIconic.restype = wt.BOOL
user32.GetWindow.argtypes = [wt.HWND, wt.UINT]
user32.GetWindow.restype = wt.HWND
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.GetWindowThreadProcessId.restype = wt.DWORD
user32.EnumWindows.argtypes = [WNDENUMPROC, wt.LPARAM]
user32.EnumWindows.restype = wt.BOOL
user32.ShowWindowAsync.argtypes = [wt.HWND, ctypes.c_int]
user32.ShowWindowAsync.restype = wt.BOOL
user32.SetFocus.argtypes = [wt.HWND]
user32.SetFocus.restype = wt.HWND
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.SetForegroundWindow.restype = wt.BOOL
user32.AllowSetForegroundWindow.argtypes = [wt.DWORD]
user32.AllowSetForegroundWindow.restype = wt.BOOL
user32.IsHungAppWindow.argtypes = [wt.HWND]
user32.IsHungAppWindow.restype = wt.BOOL
user32.SendMessageTimeoutW.argtypes = [
    wt.HWND,
    wt.UINT,
    wt.WPARAM,
    wt.LPARAM,
    wt.UINT,
    wt.UINT,
    ctypes.c_void_p,
]
user32.SendMessageTimeoutW.restype = ctypes.c_ssize_t

kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.CloseHandle.argtypes = [wt.HANDLE]
kernel32.CloseHandle.restype = wt.BOOL
kernel32.QueryFullProcessImageNameW.argtypes = [
    wt.HANDLE,
    wt.DWORD,
    wt.LPWSTR,
    ctypes.POINTER(wt.DWORD),
]
kernel32.QueryFullProcessImageNameW.restype = wt.BOOL
kernel32.K32EnumProcesses.argtypes = [ctypes.POINTER(wt.DWORD), wt.DWORD, ctypes.POINTER(wt.DWORD)]
kernel32.K32EnumProcesses.restype = wt.BOOL
kernel32.GetProcessTimes.argtypes = [wt.HANDLE] + [ctypes.POINTER(wt.FILETIME)] * 4
kernel32.GetProcessTimes.restype = wt.BOOL


@dataclass
class TaskbarGeometry:
    visible: bool
    tray_rect: RECT
    notify_rect: RECT
    monitor_rect: RECT
    scale: float
    is_autohide: bool


def _is_taskbar_autohide() -> bool:
    abd = APPBARDATA()
    abd.cbSize = ctypes.sizeof(APPBARDATA)
    state = shell32.SHAppBarMessage(ABM_GETSTATE, ctypes.byref(abd))
    return bool(state & ABS_AUTOHIDE)


def _is_fullscreen_app_active(monitor_rect: RECT, tray_hwnd: int) -> bool:
    fg = user32.GetForegroundWindow()
    if not fg or fg == tray_hwnd:
        return False
    buf = ctypes.create_unicode_buffer(128)
    user32.GetClassNameW(fg, buf, 128)
    cls = buf.value
    if cls in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "NotifyIconOverflowWindow"):
        return False
    fg_rect = RECT()
    if not user32.GetWindowRect(fg, ctypes.byref(fg_rect)):
        return False
    return (
        fg_rect.left <= monitor_rect.left
        and fg_rect.top <= monitor_rect.top
        and fg_rect.right >= monitor_rect.right
        and fg_rect.bottom >= monitor_rect.bottom
    )


def get_taskbar_geometry() -> TaskbarGeometry | None:
    tray_hwnd = user32.FindWindowW("Shell_TrayWnd", None)
    if not tray_hwnd:
        return None

    tray_rect = RECT()
    if not user32.GetWindowRect(tray_hwnd, ctypes.byref(tray_rect)):
        return None

    mon = user32.MonitorFromWindow(tray_hwnd, MONITOR_DEFAULTTOPRIMARY)
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    if not user32.GetMonitorInfoW(mon, ctypes.byref(mi)):
        return None
    mon_rect = mi.rcMonitor

    notify_hwnd = user32.FindWindowExW(tray_hwnd, None, "TrayNotifyWnd", None)
    notify_rect = RECT()
    if not notify_hwnd or not user32.GetWindowRect(notify_hwnd, ctypes.byref(notify_rect)):
        notify_rect.left = tray_rect.right - 180
        notify_rect.top = tray_rect.top
        notify_rect.right = tray_rect.right
        notify_rect.bottom = tray_rect.bottom

    try:
        dpi = user32.GetDpiForWindow(tray_hwnd)
        scale = (dpi / 96.0) if dpi else 1.0
    except Exception:
        scale = 1.0

    is_autohide = _is_taskbar_autohide()
    tray_visible = bool(user32.IsWindowVisible(tray_hwnd))

    # Check if taskbar is actually on-screen (not slid off bottom in auto-hide mode)
    visible_height = min(tray_rect.bottom, mon_rect.bottom) - tray_rect.top
    if not tray_visible or visible_height < int(24 * scale):
        visible = False
    elif not is_autohide and _is_fullscreen_app_active(mon_rect, tray_hwnd):
        visible = False
    else:
        visible = True

    return TaskbarGeometry(
        visible=visible,
        tray_rect=tray_rect,
        notify_rect=notify_rect,
        monitor_rect=mon_rect,
        scale=scale,
        is_autohide=is_autohide,
    )


def acquire_single_instance_mutex(name: str = "Global\\TaskbarMediaPlayer_SingleInstance") -> int | None:
    ERROR_ALREADY_EXISTS = 183
    handle = kernel32.CreateMutexW(None, False, name)
    if not handle:
        return None
    if ctypes.GetLastError() == ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return None
    return handle


# Set by a second player started while one is already running, maybe closed to the tray
_show_event = kernel32.CreateEventW(None, False, False, "Global\\TaskbarMediaPlayer_Show")


def ask_running_player_to_show() -> None:
    kernel32.SetEvent(_show_event)


def take_show_request() -> bool:
    """True once for each request."""
    return kernel32.WaitForSingleObject(_show_event, 0) == 0


# ------------------------------------------------------------------
# Clean Electron / YouTube Music window activation & launch helpers
# ------------------------------------------------------------------

# A hidden window younger than this is still starting, not sitting in the tray
STARTUP_WAIT_S = 15.0

# From Electron's notify_icon_host.cc; message and icon id checked against Electron 45
_TRAY_HOST_CLASS = "Electron_NotifyIconHostWindow"
_TRAY_ICON_MESSAGE = 0x8001
_TRAY_ICON_ID = 3

_open_lock = threading.Lock()

_DIRTY_ENV_PREFIXES = (
    "QT_",
    "QML_",
    "PYQT",
    "PYTHON",
    "VIRTUAL_ENV",
    "ELECTRON_",
    "CHROMIUM_",
    "CHROME_",
    "AGY_",
    "ANTIGRAVITY_",
    "VSCODE_",
    "NODE_",
    "UV_",
    "OPENGL_",
    "ANGLE_",
    "GPU_",
    "MESA_",
    "FPS_",
)
_DIRTY_ENV_EXACT = frozenset({"UV", "NO_COLOR", "TCL_LIBRARY", "TK_LIBRARY"})
_DIRTY_PATH_TOKENS = (
    "pyqt6",
    "qt6\\bin",
    "qt6/bin",
    "taskbar-media-player\\.venv",
    "taskbar-media-player/.venv",
    "\\uv\\cache\\",
    "/uv/cache/",
    "antigravity",
)


def build_clean_launch_env(base_env: Optional[dict[str, str]] = None) -> dict[str, str]:
    """Return a sanitized environment free of PyQt6/Qt6 DLL paths and IDE/Python/Chromium overrides."""
    src = os.environ if base_env is None else base_env
    clean: dict[str, str] = {}
    for k, v in src.items():
        ku = k.upper()
        if ku in _DIRTY_ENV_EXACT or any(ku.startswith(p) for p in _DIRTY_ENV_PREFIXES):
            continue
        if ku == "PATH":
            parts = [
                p for p in v.split(os.pathsep)
                if p and not any(tok in p.lower() for tok in _DIRTY_PATH_TOKENS)
            ]
            clean[k] = os.pathsep.join(parts)
        else:
            clean[k] = v
    return clean


def _get_process_image_path(pid: int) -> str:
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wt.DWORD(len(buf))
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return buf.value
        return ""
    finally:
        kernel32.CloseHandle(handle)


def _is_app_process(pid: int, exe_path: Path) -> bool:
    return Path(_get_process_image_path(pid)).name.lower() == exe_path.name.lower()


def _process_age(pid: int) -> float:
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return 0.0
    try:
        created, unused = wt.FILETIME(), wt.FILETIME()
        if not kernel32.GetProcessTimes(
            handle, ctypes.byref(created), ctypes.byref(unused), ctypes.byref(unused), ctypes.byref(unused)
        ):
            return 0.0
        # FILETIME counts 100 ns units since 1601
        created_ts = ((created.dwHighDateTime << 32) + created.dwLowDateTime) / 1e7 - 11644473600
        return max(0.0, time.time() - created_ts)
    finally:
        kernel32.CloseHandle(handle)


def _app_age(exe_path: Path) -> Optional[float]:
    """Seconds since the app's oldest process started, or None when it is not running."""
    pids = (wt.DWORD * 8192)()
    size = wt.DWORD(0)
    kernel32.K32EnumProcesses(pids, ctypes.sizeof(pids), ctypes.byref(size))
    running = pids[: size.value // ctypes.sizeof(wt.DWORD)]
    return max((_process_age(pid) for pid in running if _is_app_process(pid, exe_path)), default=None)


def _wait_until(condition: Callable[[], bool], timeout: float, interval: float = 0.01) -> bool:
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() >= deadline:
            return False
        time.sleep(interval)
    return True


def _get_window_title(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def find_app_main_window(exe_path: Path) -> Optional[tuple[int, int]]:
    """Find the main top-level BrowserWindow (visible, minimized, or hidden in tray) for exe_path."""
    pid_cache: dict[int, bool] = {}
    candidates: list[tuple[int, int, int]] = []  # (score, hwnd, pid)

    cls_buf = ctypes.create_unicode_buffer(128)

    def _cb(hwnd: int, _lparam: int) -> bool:
        pid = wt.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        pid_int = int(pid.value)
        if pid_int <= 0:
            return True

        matched = pid_cache.get(pid_int)
        if matched is None:
            matched = _is_app_process(pid_int, exe_path)
            pid_cache[pid_int] = matched
        if not matched:
            return True

        # Skip owned/child-dialog popups
        if user32.GetWindow(hwnd, GW_OWNER):
            return True

        # Electron also owns a hidden, framed, full-size helper window (Chrome_WidgetWin_0)
        user32.GetClassNameW(hwnd, cls_buf, len(cls_buf))
        if cls_buf.value != "Chrome_WidgetWin_1":
            return True

        style = int(user32.GetWindowLongPtrW(hwnd, GWL_STYLE))
        ex_style = int(user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE))
        if ex_style & WS_EX_TOOLWINDOW:
            return True

        # Filter out Electron's invisible 0x0 IPC/singleton/message helper windows
        has_frame = bool(style & (WS_THICKFRAME | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX))
        if not has_frame:
            return True

        wp = WINDOWPLACEMENT()
        wp.length = ctypes.sizeof(WINDOWPLACEMENT)
        rect = RECT()
        if user32.GetWindowPlacement(hwnd, ctypes.byref(wp)):
            nr = wp.rcNormalPosition
            nw = nr.right - nr.left
            nh = nr.bottom - nr.top
        elif user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            nw = rect.right - rect.left
            nh = rect.bottom - rect.top
        else:
            nw, nh = 0, 0

        if nw < 250 or nh < 250:
            return True

        score = 0
        if user32.IsWindowVisible(hwnd):
            score += 20
        title = _get_window_title(hwnd)
        if title:
            score += 10
            if "youtube" in title.lower() or "music" in title.lower():
                score += 15
        candidates.append((score, int(hwnd), pid_int))
        return True

    enum_proc = WNDENUMPROC(_cb)
    user32.EnumWindows(enum_proc, 0)
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    _, best_hwnd, best_pid = candidates[0]
    return best_hwnd, best_pid


def is_foreground(pid: int) -> bool:
    owner = wt.DWORD(0)
    user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(owner))
    return owner.value == pid


def activate_app_window(hwnd: int, pid: int) -> bool:
    """Bring an ALREADY-VISIBLE (or taskbar-minimized) app window to the foreground; True once it is there.

    NEVER shows a tray-hidden Electron window (IsWindowVisible == False): in Electron,
    mainWindow.hide() suspends Chromium WebContents, so externally unhiding the Win32 HWND
    reveals a solid black #000 surface without running Electron's BrowserWindow::Show().
    """
    if not user32.IsWindowVisible(hwnd):
        return False
    if user32.IsIconic(hwnd):
        # Async: ShowWindow would block on an app that is not responding
        user32.ShowWindowAsync(hwnd, SW_RESTORE)
        _wait_until(lambda: not user32.IsIconic(hwnd), 1.0)
    user32.SetForegroundWindow(hwnd)
    return _wait_until(lambda: is_foreground(pid), 0.5)


def _tray_click_shows_window() -> bool:
    """False when the app plays/pauses on tray click, or when its config cannot tell."""
    try:
        config = Path(os.environ["APPDATA"]) / "YouTube Music" / "config.json"
        return not json.loads(config.read_text(encoding="utf-8"))["options"].get("trayClickPlayPause")
    except Exception:
        return False


def _show_from_tray(hwnd: int, pid: int) -> bool:
    """Click the app's tray icon, so Electron runs its own BrowserWindow::Show().

    The click is a toggle: only for a hidden window.
    """
    if not _tray_click_shows_window():
        return False
    host = None
    owner = wt.DWORD(0)
    while owner.value != pid:
        host = user32.FindWindowExW(None, host, _TRAY_HOST_CLASS, None)
        if not host:
            return False
        user32.GetWindowThreadProcessId(host, ctypes.byref(owner))

    user32.AllowSetForegroundWindow(int(pid))
    # Sent, not posted: a posted click could run after a second instance showed the window, and hide it
    return bool(
        user32.SendMessageTimeoutW(
            host, _TRAY_ICON_MESSAGE, _TRAY_ICON_ID, WM_LBUTTONDOWN, SMTO_ABORTIFHUNG, 2000, None
        )
    ) and _wait_until(lambda: bool(user32.IsWindowVisible(hwnd)), 1.0)


def get_default_youtube_music_shortcut() -> Optional[Path]:
    appdata = os.environ.get("APPDATA", "")
    if not appdata:
        return None
    lnk = Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "YouTube Music.lnk"
    return lnk if lnk.exists() else None


def launch_app_clean(exe_path: Path, shortcut_path: Optional[Path] = None) -> bool:
    """Launch app cleanly (sanitized env, detached, SW_SHOWNORMAL, foreground allowed).

    When Electron is already running hidden in the tray, this triggers Electron's own
    `second-instance` handler (`$.show(); $.focus()`), cleanly resuming Chromium WebContents.
    When not running, this cold-starts with zero PyQt6/Qt6/venv/IDE PATH or env pollution.
    """
    clean_env = build_clean_launch_env()
    if not exe_path.exists():
        return False

    user32.AllowSetForegroundWindow(ASFW_ANY)

    # 1. Preferred: fast, reliable detached direct launch with clean environment & SW_SHOWNORMAL
    try:
        si = subprocess.STARTUPINFO()
        si.dwFlags |= STARTF_USESHOWWINDOW
        si.wShowWindow = SW_SHOWNORMAL
        subprocess.Popen(
            [str(exe_path)],
            cwd=str(exe_path.parent),
            env=clean_env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,
            startupinfo=si,
        )
        return True
    except Exception:
        pass

    # 2. Fallback: delegate to Windows Explorer using Start Menu shortcut or exe
    target = shortcut_path if (shortcut_path is not None and shortcut_path.exists()) else exe_path
    try:
        subprocess.Popen(
            ["explorer.exe", str(target)],
            env=clean_env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )
        return True
    except Exception:
        return False


def open_or_focus_app(exe_path: Path, shortcut_path: Optional[Path] = None) -> str:
    """Open the app or bring it to the foreground, and wait until it is there (blocks: call from a worker).

    - Visible or minimized: bring to foreground via Win32.
    - Still starting: wait for the window that is coming, never start another process.
    - Hidden in the tray: click its tray icon; if that fails, launch a second instance.
    - Not running: cold-launch cleanly with sanitized environment.
    """
    if not _open_lock.acquire(blocking=False):
        return "already_opening"
    try:
        return _open_or_focus(exe_path, shortcut_path)
    finally:
        _open_lock.release()


def _open_or_focus(exe_path: Path, shortcut_path: Optional[Path]) -> str:
    def is_up() -> bool:
        window = find_app_main_window(exe_path)
        return bool(window and user32.IsWindowVisible(window[0]))

    result = "focused"
    found = find_app_main_window(exe_path)
    if not found or not user32.IsWindowVisible(found[0]):
        age = _app_age(exe_path)
        if not found and age is not None and age >= STARTUP_WAIT_S:
            # Quitting: a new process would hand over to the dying one and exit with it
            _wait_until(lambda: _app_age(exe_path) is None, 3.0, interval=0.1)
            age = None
        if age is None:
            if not launch_app_clean(exe_path, shortcut_path=shortcut_path):
                return "failed"
            age = 0.0
            result = "launched_cold"
        elif age < STARTUP_WAIT_S:
            result = "waited_startup"
        if age < STARTUP_WAIT_S:
            _wait_until(
                lambda: is_up() or _app_age(exe_path) is None,
                STARTUP_WAIT_S - age,
                interval=0.1,
            )
            found = find_app_main_window(exe_path)
            if not found:
                return "failed"

    hwnd, pid = found
    if not user32.IsWindowVisible(hwnd):
        if _show_from_tray(hwnd, pid):
            result = "shown_from_tray"
        elif user32.IsHungAppWindow(hwnd):
            return "not_responding"
        elif launch_app_clean(exe_path, shortcut_path=shortcut_path) and _wait_until(
            lambda: bool(user32.IsWindowVisible(hwnd)), 5.0
        ):
            result = "launched_second_instance"
        else:
            return "failed"
    elif user32.IsIconic(hwnd):
        result = "restored_iconic"
    return result if activate_app_window(hwnd, pid) else "focus_denied"
