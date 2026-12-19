"""Open/focus logic against a fake app and a fake clock: no real window or process is touched."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import win_taskbar

EXE = Path("YouTube Music.exe")
HWND, PID = 10, 20


class FakeApp:
    """Times are seconds on the fake clock; None means never."""

    def __init__(self, started=None, window_at=None, visible_at=None, dies_at=None):
        self.now = 1000.0
        self.started, self.window_at, self.visible_at, self.dies_at = started, window_at, visible_at, dies_at
        self.iconic = self.hung = False
        self.tray_works = self.focus_works = True
        self.on_launch = lambda: None
        self.launches = self.tray_clicks = 0
        self.user32 = SimpleNamespace(
            IsWindowVisible=lambda hwnd: self._reached(self.visible_at),
            IsIconic=lambda hwnd: self.iconic,
            IsHungAppWindow=lambda hwnd: self.hung,
            ShowWindowAsync=lambda hwnd, cmd: setattr(self, "iconic", False),
            SetForegroundWindow=lambda hwnd: None,
        )

    def _reached(self, moment):
        return moment is not None and self.now >= moment

    def sleep(self, seconds):
        self.now += seconds

    def age(self, _exe):
        running = self._reached(self.started) and not self._reached(self.dies_at)
        return self.now - self.started if running else None

    def find(self, _exe):
        return (HWND, PID) if self.age(_exe) is not None and self._reached(self.window_at) else None

    def launch(self, _exe, shortcut_path=None):
        self.launches += 1
        self.on_launch()
        return True

    def click_tray(self, _hwnd, _pid):
        self.tray_clicks += 1
        if self.tray_works:
            self.visible_at = self.now
        return self.tray_works

    def open(self):
        with mock.patch.multiple(
            win_taskbar,
            user32=self.user32,
            time=SimpleNamespace(monotonic=lambda: self.now, sleep=self.sleep),
            find_app_main_window=self.find,
            launch_app_clean=self.launch,
            _app_age=self.age,
            _show_from_tray=self.click_tray,
            _is_foreground=lambda pid: self.focus_works,
        ):
            return win_taskbar.open_or_focus_app(EXE)


class OpenAppTest(unittest.TestCase):
    def check(self, app, result, launches=0, tray_clicks=0, within=0.1):
        start = app.now
        self.assertEqual(app.open(), result)
        self.assertEqual((app.launches, app.tray_clicks), (launches, tray_clicks))
        self.assertLessEqual(app.now - start, within)

    def test_visible_window_is_focused(self):
        self.check(FakeApp(started=0, window_at=0, visible_at=0), "focused")

    def test_minimized_window_is_restored(self):
        app = FakeApp(started=0, window_at=0, visible_at=0)
        app.iconic = True
        self.check(app, "restored_iconic")

    def test_refused_focus_is_reported(self):
        app = FakeApp(started=0, window_at=0, visible_at=0)
        app.focus_works = False
        self.check(app, "focus_denied", within=0.6)

    def test_hidden_window_is_shown_by_tray_click_only(self):
        self.check(FakeApp(started=0, window_at=0), "shown_from_tray", tray_clicks=1)

    def test_second_instance_when_tray_click_fails(self):
        app = FakeApp(started=0, window_at=0)
        app.tray_works = False
        app.on_launch = lambda: setattr(app, "visible_at", app.now + 1)
        self.check(app, "launched_second_instance", launches=1, tray_clicks=1, within=1.1)

    def test_hung_app_gets_no_second_instance(self):
        app = FakeApp(started=0, window_at=0)
        app.tray_works, app.hung = False, True
        self.check(app, "not_responding", tray_clicks=1)

    def test_click_during_startup_waits_for_hidden_window(self):
        app = FakeApp(started=999, window_at=999.5, visible_at=1004)
        self.check(app, "waited_startup", within=4.2)

    def test_click_during_startup_waits_before_window_exists(self):
        app = FakeApp(started=999.9, window_at=1001, visible_at=1004)
        self.check(app, "waited_startup", within=4.2)

    def test_app_that_starts_hidden_is_shown_after_the_wait(self):
        self.check(FakeApp(started=999, window_at=1001), "shown_from_tray", tray_clicks=1, within=14.2)

    def test_cold_start_launches_once(self):
        app = FakeApp()
        app.on_launch = lambda: app.__dict__.update(
            started=app.now, window_at=app.now + 1, visible_at=app.now + 4
        )
        self.check(app, "launched_cold", launches=1, within=4.2)

    def test_start_that_dies_does_not_block_the_next_click(self):
        app = FakeApp()
        app.on_launch = lambda: app.__dict__.update(started=app.now, dies_at=app.now + 1)
        self.check(app, "failed", launches=1, within=1.2)

    def test_quitting_app_is_gone_before_the_new_start(self):
        app = FakeApp(started=0, dies_at=1001)

        def launch():
            self.assertIsNone(app.age(EXE))
            app.__dict__.update(started=app.now, window_at=app.now, visible_at=app.now + 3, dies_at=None)

        app.on_launch = launch
        self.check(app, "launched_cold", launches=1, within=4.3)

    def test_second_click_while_opening_does_nothing(self):
        app = FakeApp()
        second = []

        def launch():
            second.append(app.open())
            app.__dict__.update(started=app.now, window_at=app.now, visible_at=app.now + 1)

        app.on_launch = launch
        self.check(app, "launched_cold", launches=1, within=1.2)
        self.assertEqual(second, ["already_opening"])


class TrayClickConfigTest(unittest.TestCase):
    def test_only_a_readable_config_without_play_pause_allows_the_click(self):
        cases = (
            (json.dumps({"options": {"trayClickPlayPause": False}}), True),
            (json.dumps({"options": {}}), True),
            (json.dumps({"options": {"trayClickPlayPause": True}}), False),
            ("{broken", False),
            ("[]", False),
            (None, False),
        )
        for text, expected in cases:
            with self.subTest(text), tempfile.TemporaryDirectory() as appdata:
                if text is not None:
                    config = Path(appdata) / "YouTube Music" / "config.json"
                    config.parent.mkdir()
                    config.write_text(text, encoding="utf-8")
                with mock.patch.dict(os.environ, APPDATA=appdata):
                    self.assertIs(win_taskbar._tray_click_shows_window(), expected)


if __name__ == "__main__":
    unittest.main()
