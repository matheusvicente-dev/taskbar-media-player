"""Hosts a Qt window inside the Windows taskbar and keeps it on a stretch no icon uses.

The window becomes a real child of Shell_TrayWnd, so it slides, hides and stacks with the taskbar.
That also joins our UI thread's input queue to Explorer's: everything that can wait for Explorer
runs in the watcher thread, never in the UI thread.
"""
from __future__ import annotations

import os
import sys
import threading
import time
from _ctypes import COMError
from dataclasses import dataclass
from typing import Callable, Optional

from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from PyQt6.QtGui import QRegion, QWindow
from PyQt6.QtWidgets import QWidget

from win_taskbar import (
    GWL_STYLE,
    SWP_NOACTIVATE,
    SWP_NOMOVE,
    SWP_NOSIZE,
    TaskbarGeometry,
    get_taskbar_geometry,
    is_foreground,
    user32,
)

TASKBAR_CLASS = "Shell_TrayWnd"
HIDDEN_ICONS_CLASS = "TopLevelWindowForOverflowXamlIsland"
# XAML island with every icon. Its HWND is hidden while the taskbar is auto-hidden, and reading from
# it (not from Shell_TrayWnd) keeps UI Automation from calling back into our own embedded window.
ICONS_CLASS = "Windows.UI.Composition.DesktopWindowContentBridge"

GAP = 4  # logical px kept free on each side of the player
EDGE = 4  # logical px at the top that stay Explorer's, see TaskbarHost._place
POLL_SECONDS = 0.1
ICONS_SECONDS = 0.3
GROW_SECONDS = 0.5
UIA_TIMEOUT_MS = 1000

HWND_TOP = 0
GW_HWNDPREV = 3
WS_POPUP = 0x80000000
WS_CHILD = 0x40000000
SWP_ASYNCWINDOWPOS = 0x4000

UIA_BOUNDING_RECTANGLE = 30001
UIA_CONTROL_TYPE = 30003
UIA_CLASS_NAME = 30012
UIA_BUTTON = 50000
TREE_SCOPE_DESCENDANTS = 4


@dataclass(frozen=True)
class TaskbarSlot:
    """Physical pixels, relative to the taskbar's client area."""

    x: int
    y: int
    width: int
    height: int
    scale: float


@dataclass(frozen=True)
class _Icon:
    left: int
    right: int
    in_tray: bool


def pick_slot(
    busy: list[tuple[int, int]],
    left: int,
    right: int,
    want: int,
    minimum: int,
    gap: int,
    side: str,
) -> Optional[tuple[int, int]]:
    """Return (x, width) of a free stretch, width between minimum and want, or None if nothing fits.

    `right` is where the tray starts. The stretches are tried from `side` inwards; next to the tray
    the player leans on the tray, so app buttons opening on its left do not push it around.
    """
    stretches = []
    edge = left
    for start, end in sorted(busy) + [(right, right)]:
        stretches.append((edge + gap, min(start, right) - gap))
        edge = max(edge, end)
    if side == "right":
        stretches.reverse()
    for start, end in stretches:
        width = min(want, end - start)
        if width >= minimum:
            by_tray = end == right - gap and (side == "right" or start > left + gap)
            return (end - width if by_tray else start), width
    return None


def _fit(
    icons: list[_Icon], geom: TaskbarGeometry, side: str, width: int, minimum: int
) -> tuple[Optional[TaskbarSlot], list[tuple[int, int]]]:
    """Return the best slot for this taskbar state and the busy intervals it was picked from."""
    bar = geom.tray_rect
    tray = min([geom.notify_rect.left - bar.left] + [i.left for i in icons if i.in_tray])
    busy = [(i.left, i.right) for i in icons] + [(tray, bar.right - bar.left)]
    found = pick_slot(
        busy,
        0,
        tray,
        round(width * geom.scale),
        round(minimum * geom.scale),
        round(GAP * geom.scale),
        side,
    )
    if found is None:
        return None, busy
    return TaskbarSlot(found[0], 0, found[1], bar.bottom - bar.top, geom.scale), busy


def _collides(slot: TaskbarSlot, busy: list[tuple[int, int]]) -> bool:
    gap = round(GAP * slot.scale)
    return any(l < slot.x + slot.width + gap and r > slot.x - gap for l, r in busy)


class _Settler:
    """Leaves at once when an icon reaches the player, but waits before taking room back."""

    def __init__(self) -> None:
        self.current: Optional[TaskbarSlot] = None
        self._key: Optional[tuple] = None
        self._candidate: Optional[TaskbarSlot] = None
        self._since = 0.0

    def update(
        self, slot: Optional[TaskbarSlot], busy: list[tuple[int, int]], key: tuple, now: float
    ) -> bool:
        """Return True when `current` changed. A new `key` (settings, taskbar size) applies at once."""
        if slot != self._candidate:
            self._candidate, self._since = slot, now
        urgent = key != self._key or (
            self.current is not None and _collides(self.current, busy)
        )
        if not urgent and (slot == self.current or now - self._since < GROW_SECONDS):
            return False
        changed = slot != self.current or self._key is None
        self.current, self._key = slot, key
        return changed


def _icon_reader() -> Callable[[int, int], list[_Icon]]:
    """Build the UI Automation client. Only for the watcher thread: the read waits for Explorer."""
    sys.coinit_flags = 0  # comtypes initialises COM when first imported; 0 = multithreaded
    import comtypes
    import comtypes.client

    comtypes.CoInitializeEx(0)  # again, for when another thread imported comtypes first
    api = comtypes.client.GetModule("UIAutomationCore.dll")
    uia = comtypes.CoCreateInstance(api.CUIAutomation8._reg_clsid_, interface=api.IUIAutomation2)
    uia.ConnectionTimeout = UIA_TIMEOUT_MS
    uia.TransactionTimeout = UIA_TIMEOUT_MS
    buttons = uia.CreatePropertyCondition(UIA_CONTROL_TYPE, UIA_BUTTON)
    batch = uia.CreateCacheRequest()
    batch.AutomationElementMode = api.AutomationElementMode_None  # only cached values, no live references
    batch.AddProperty(UIA_BOUNDING_RECTANGLE)
    batch.AddProperty(UIA_CLASS_NAME)

    def read(island: int, origin: int) -> list[_Icon]:
        found = uia.ElementFromHandle(island).FindAllBuildCache(
            TREE_SCOPE_DESCENDANTS, buttons, batch
        )
        icons = []
        for index in range(found.Length):
            element = found.GetElement(index)
            rect = element.CachedBoundingRectangle
            if rect.right > rect.left:
                in_tray = (element.CachedClassName or "").startswith("SystemTray.")
                icons.append(_Icon(rect.left - origin, rect.right - origin, in_tray))
        return icons

    return read


class TaskbarHost(QObject):
    """Embeds `window` in the taskbar, then sizes and moves it. Showing and hiding it is the owner's job."""

    slot_changed = pyqtSignal(object)  # TaskbarSlot, or None when there is no room
    on_screen_changed = pyqtSignal(bool)  # False while the taskbar is auto-hidden
    lost = pyqtSignal()  # our window died with explorer.exe (Explorer restarted)
    _slot_found = pyqtSignal(object)

    def __init__(self, window: QWidget, side: str, width: int, minimum: int) -> None:
        super().__init__(window)
        self._window = window
        self._wanted = (side, width)
        self._minimum = minimum
        self._hwnd = 0  # kept because winId() would create a new window once Explorer destroyed ours
        self._taskbar: Optional[QWindow] = None
        self._last_active = 0  # the window the user was in before touching the taskbar
        self._wake = threading.Event()
        self._stopped = threading.Event()
        self._retry = QTimer(self)
        self._retry.setSingleShot(True)
        self._retry.setInterval(500)
        self._retry.timeout.connect(self.start)
        self._slot_found.connect(self._place)

    def start(self) -> None:
        """Embed the window and begin watching. Window flags must not change after this."""
        taskbar = user32.FindWindowW(TASKBAR_CLASS, None)
        if not taskbar:  # Explorer is still starting
            self._retry.start()
            return
        self._hwnd = int(self._window.winId())
        # Already a child when it gets its parent: a popup would become the active window right there,
        # and from then on every click on the player would take the focus from the user's window.
        style = user32.GetWindowLongPtrW(self._hwnd, GWL_STYLE)
        user32.SetWindowLongPtrW(self._hwnd, GWL_STYLE, style & ~WS_POPUP | WS_CHILD)
        self._taskbar = QWindow.fromWinId(taskbar)
        self._window.windowHandle().setParent(self._taskbar)
        self._stopped = threading.Event()
        threading.Thread(
            target=self._watch,
            args=(self._hwnd, taskbar, self._stopped),
            name="taskbar-host",
            daemon=True,
        ).start()

    def stop(self) -> None:
        """Leave the taskbar. Call it before QApplication.quit(), which Qt refuses while embedded.

        Does not join the watcher, which may be waiting for Explorer.
        """
        self.release()
        self._retry.stop()
        self._stopped.set()
        self._wake.set()
        if self._taskbar is not None:
            self._window.hide()
            self._window.windowHandle().setParent(None)
            self._taskbar = None

    def held(self) -> bool:
        return self._taskbar is not None and user32.GetForegroundWindow() == int(
            self._taskbar.winId()
        )

    def adopt(self, flyout: QWidget) -> None:
        """Make the taskbar own this window, so the focus goes back to it when the window closes.

        Otherwise Windows picks the window behind, and refuses when we ask for the focus again.
        """
        flyout.winId()
        flyout.windowHandle().setTransientParent(self._taskbar)

    def hold(self) -> None:
        """Keep an auto-hidden taskbar on screen. It only stays while it is the active window itself."""
        if self._taskbar is not None:
            user32.SetForegroundWindow(int(self._taskbar.winId()))
            user32.SetFocus(self._hwnd)  # so the keyboard reaches our menu

    def release(self) -> None:
        """Give the focus back. A click on the player leaves Windows with no active window at all."""
        if self.held() or not user32.GetForegroundWindow():
            user32.SetForegroundWindow(self._last_active)

    def configure(self, side: str, width: int) -> None:
        self._wanted = (side, width)
        self._wake.set()

    def _place(self, slot: Optional[TaskbarSlot]) -> None:
        if self._taskbar is None:
            return
        if slot is not None:
            # Qt must know the size first, or show() puts the old one back. At fractional scales its
            # next paint may round this to whole logical pixels: 1 px off, well inside GAP.
            ratio = self._window.devicePixelRatioF()
            x, y, width, height = (
                round(v / ratio) for v in (slot.x, slot.y, slot.width, slot.height)
            )
            self._window.setGeometry(x, y, width, height)
            # An auto-hidden taskbar leaves its top 2 px on screen to notice the mouse. Covering them
            # would keep the taskbar from opening when the mouse is over the player.
            self._window.setMask(QRegion(0, EDGE, width, height - EDGE))
            user32.SetWindowPos(
                self._hwnd,
                HWND_TOP,
                slot.x,
                slot.y,
                slot.width,
                slot.height,
                SWP_NOACTIVATE,
            )
        self.slot_changed.emit(slot)

    def _watch(self, hwnd: int, taskbar: int, stopped: threading.Event) -> None:
        read: Optional[Callable[[int, int], list[_Icon]]] = None
        icons: list[_Icon] = []
        geom: Optional[TaskbarGeometry] = None
        next_read = 0.0
        on_screen: Optional[bool] = None
        settler = _Settler()

        while not stopped.is_set():
            if not user32.IsWindow(hwnd):
                self.lost.emit()
                return

            now = time.monotonic()
            active = user32.GetForegroundWindow()
            shell = (None, taskbar, user32.FindWindowW(HIDDEN_ICONS_CLASS, None))
            if active not in shell and not is_foreground(os.getpid()):
                self._last_active = active
            island = user32.FindWindowExW(taskbar, None, ICONS_CLASS, None)
            seen = get_taskbar_geometry() if island and user32.IsWindowVisible(island) else None
            if on_screen != (seen is not None and seen.visible):
                on_screen = not on_screen
                self.on_screen_changed.emit(on_screen)
            if seen is None or not seen.visible:
                next_read = 0.0  # icons may change while hidden: read as soon as it comes back
            else:
                if geom is not None and seen.notify_rect.left != geom.notify_rect.left:
                    next_read = 0.0
                geom = seen
                if user32.GetWindow(hwnd, GW_HWNDPREV):
                    keep = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_ASYNCWINDOWPOS
                    user32.SetWindowPos(hwnd, HWND_TOP, 0, 0, 0, 0, keep)
                if now >= next_read:
                    fresh: list[_Icon] = []
                    try:
                        read = read or _icon_reader()
                        fresh = read(island, geom.tray_rect.left)
                    except (COMError, OSError, ValueError):
                        pass  # Explorer is busy or restarting: keep the last icons and retry
                    if fresh and fresh != icons:
                        icons = fresh  # next_read stays due: keep reading while they move
                    else:
                        next_read = now + ICONS_SECONDS

            if geom is not None and icons:
                wanted = self._wanted
                slot, busy = _fit(icons, geom, *wanted, self._minimum)
                bar_height = geom.tray_rect.bottom - geom.tray_rect.top
                if settler.update(slot, busy, (wanted, geom.scale, bar_height), now):
                    self._slot_found.emit(slot)

            self._wake.wait(POLL_SECONDS)
            self._wake.clear()
