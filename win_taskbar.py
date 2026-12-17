from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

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
WS_EX_NOACTIVATE = 0x08000000
WS_EX_APPWINDOW = 0x00040000

GW_OWNER = 4

HWND_TOPMOST = -1
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040
SWP_NOOWNERZORDER = 0x0200

SW_SHOWNORMAL = 1
SW_SHOWMAXIMIZED = 3
SW_SHOW = 5
SW_RESTORE = 9

ASFW_ANY = 0xFFFFFFFF

RDW_INVALIDATE = 0x0001
RDW_ERASE = 0x0004
RDW_ALLCHILDREN = 0x0080
RDW_UPDATENOW = 0x0100
RDW_FRAME = 0x0400

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

SM_CXSCREEN = 0
SM_CYSCREEN = 1

ABM_GETSTATE = 0x00000004
ABS_AUTOHIDE = 0x00000001

MONITOR_DEFAULTTOPRIMARY = 1

DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_BREAKAWAY_FROM_JOB = 0x01000000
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
user32.IsZoomed.argtypes = [wt.HWND]
user32.IsZoomed.restype = wt.BOOL
user32.GetWindow.argtypes = [wt.HWND, wt.UINT]
user32.GetWindow.restype = wt.HWND
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.GetWindowThreadProcessId.restype = wt.DWORD
user32.EnumWindows.argtypes = [WNDENUMPROC, wt.LPARAM]
user32.EnumWindows.restype = wt.BOOL
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.ShowWindow.restype = wt.BOOL
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.SetForegroundWindow.restype = wt.BOOL
user32.BringWindowToTop.argtypes = [wt.HWND]
user32.BringWindowToTop.restype = wt.BOOL
user32.AllowSetForegroundWindow.argtypes = [wt.DWORD]
user32.AllowSetForegroundWindow.restype = wt.BOOL
user32.AttachThreadInput.argtypes = [wt.DWORD, wt.DWORD, wt.BOOL]
user32.AttachThreadInput.restype = wt.BOOL
user32.RedrawWindow.argtypes = [wt.HWND, ctypes.c_void_p, ctypes.c_void_p, wt.UINT]
user32.RedrawWindow.restype = wt.BOOL

kernel32.GetCurrentThreadId.argtypes = []
kernel32.GetCurrentThreadId.restype = wt.DWORD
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


@dataclass
class TaskbarGeometry:
    visible: bool
    tray_rect: RECT
    notify_rect: RECT
    monitor_rect: RECT
    scale: float
    is_autohide: bool


def apply_noactivate_toolwindow(hwnd: int) -> None:
    ex_style = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    ex_style |= WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
    ex_style &= ~WS_EX_APPWINDOW
    user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex_style)


def move_window_topmost_physical(hwnd: int, x: int, y: int, w: int, h: int) -> None:
    user32.SetWindowPos(
        hwnd,
        HWND_TOPMOST,
        int(x),
        int(y),
        int(w),
        int(h),
        SWP_NOACTIVATE | SWP_NOOWNERZORDER,
    )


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


# ------------------------------------------------------------------
# Clean Electron / YouTube Music window activation & launch helpers
# ------------------------------------------------------------------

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


def _get_window_title(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def find_app_main_window(exe_path: Path) -> Optional[tuple[int, int]]:
    """Find the main top-level BrowserWindow (visible, minimized, or hidden in tray) for exe_path."""
    target_full = str(exe_path.resolve()).lower()
    target_name = exe_path.name.lower()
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
            img = _get_process_image_path(pid_int).lower()
            matched = bool(img) and (img == target_full or Path(img).name.lower() == target_name)
            pid_cache[pid_int] = matched
        if not matched:
            return True

        # Skip owned/child-dialog popups
        if user32.GetWindow(hwnd, GW_OWNER):
            return True

        user32.GetClassNameW(hwnd, cls_buf, len(cls_buf))
        cls_name = cls_buf.value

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
        if cls_name == "Chrome_WidgetWin_1":
            score += 50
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


def activate_app_window(hwnd: int, pid: int) -> bool:
    """Bring an ALREADY-VISIBLE (or taskbar-minimized) app window to the foreground.

    NEVER calls ShowWindow(SW_SHOW) on a tray-hidden Electron window (IsWindowVisible == False):
    in Electron, mainWindow.hide() suspends Chromium WebContents, so externally unhiding the Win32
    HWND reveals a solid black #000 surface without running Electron's BrowserWindow::Show().
    """
    if not user32.IsWindowVisible(hwnd):
        return False

    was_iconic = bool(user32.IsIconic(hwnd))
    user32.AllowSetForegroundWindow(int(pid))
    user32.AllowSetForegroundWindow(ASFW_ANY)

    if was_iconic:
        user32.ShowWindow(hwnd, SW_RESTORE)

    # Reliably grant foreground focus even when called from a WS_EX_NOACTIVATE taskbar tool window
    fg_hwnd = user32.GetForegroundWindow()
    cur_tid = int(kernel32.GetCurrentThreadId())
    fg_tid = int(user32.GetWindowThreadProcessId(fg_hwnd, None)) if fg_hwnd else 0
    target_tid = int(user32.GetWindowThreadProcessId(hwnd, None))

    attached_fg = False
    attached_target = False
    try:
        if fg_tid and fg_tid != cur_tid:
            attached_fg = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
        if target_tid and target_tid != cur_tid:
            attached_target = bool(user32.AttachThreadInput(cur_tid, target_tid, True))
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached_target:
            user32.AttachThreadInput(cur_tid, target_tid, False)
        if attached_fg:
            user32.AttachThreadInput(cur_tid, fg_tid, False)

    redraw_flags = RDW_INVALIDATE | RDW_FRAME | RDW_ALLCHILDREN | RDW_UPDATENOW
    user32.RedrawWindow(hwnd, None, None, redraw_flags)
    return bool(user32.IsWindowVisible(hwnd))


def get_default_youtube_music_shortcut() -> Optional[Path]:
    appdata = os.environ.get("APPDATA", "")
    if not appdata:
        return None
    lnk = Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "YouTube Music.lnk"
    return lnk if lnk.exists() else None


def launch_app_clean(exe_path: Path, shortcut_path: Optional[Path] = None) -> bool:
    """Launch app cleanly (sanitized env, detached, SW_SHOWNORMAL, foreground allowed).

    When Electron is already running hidden in the tray, this immediately triggers Electron's
    own `second-instance` handler (`$.show(); $.focus()`), cleanly resuming Chromium WebContents.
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
    """Open or bring an Electron/desktop app to foreground cleanly across all 3 window states.

    - State 1 (already visible on screen or minimized to taskbar): bring to foreground via Win32.
    - State 2 (hidden in system tray, IsWindowVisible == False): NEVER call Win32 ShowWindow;
      trigger Electron's own `second-instance` handler via clean detached launch + ASFW_ANY.
    - State 3 (not running): cold-launch cleanly with sanitized environment.
    """
    found = find_app_main_window(exe_path)
    if found is not None:
        hwnd, pid = found
        if user32.IsWindowVisible(hwnd):
            was_iconic = bool(user32.IsIconic(hwnd))
            if activate_app_window(hwnd, pid):
                return "restored_iconic" if was_iconic else "focused"
        else:
            # Hidden in tray: grant foreground permission to existing Electron PID & trigger second-instance
            user32.AllowSetForegroundWindow(int(pid))
            user32.AllowSetForegroundWindow(ASFW_ANY)
            if launch_app_clean(exe_path, shortcut_path=shortcut_path):
                return "launched_second_instance"
            return "failed"

    if launch_app_clean(exe_path, shortcut_path=shortcut_path):
        return "launched_cold"
    return "failed"
