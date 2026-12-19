import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PyQt6.QtCore import QRect, QSize
from PyQt6.QtTest import QSignalSpy
from PyQt6.QtWidgets import QApplication

import config
import main
from config import AppSettings
from media_controller import MediaState

app = QApplication.instance() or QApplication([])

OLD_SETTINGS = {
    "side": "left",
    "width": 156,
    "height": 38,
    "pill_radius": 15,
    "cover_radius": 7,
    "offset_x": 10,
    "bg_opacity": 30,
    "layout_locked": True,
    "animated_waves": False,
    "hide_when_no_media": True,
    "start_with_windows": False,
    "design_version": 2,
}
SONG = MediaState(has_media=True, title="Valentine", artist="Laufey", is_playing=True)


class TempSettings(unittest.TestCase):
    """Keeps every test away from the real settings.json."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "settings.json"
        patch = mock.patch.object(config, "SETTINGS_PATH", self.path)
        patch.start()
        self.addCleanup(patch.stop)


class SettingsTest(TempSettings):
    def test_old_file_gets_new_sizes_once_and_keeps_preferences(self):
        self.path.write_text(json.dumps(OLD_SETTINGS), encoding="utf-8")
        s = AppSettings.load()
        self.assertEqual((s.width, s.cover_radius), (240, 4))
        self.assertEqual(
            (s.side, s.layout_locked, s.animated_waves, s.hide_when_no_media),
            ("left", True, False, True),
        )

        s.width, s.cover_radius = 300, 9
        s.save()
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(saved["design_version"], 3)
        self.assertFalse({"pill_radius", "bg_opacity", "height", "offset_x", "start_with_windows"} & set(saved))
        again = AppSettings.load()
        self.assertEqual((again.width, again.cover_radius), (300, 9))

    def test_shutdown_while_saving_keeps_the_old_file(self):
        AppSettings(width=300).save()
        with mock.patch("config.os.replace", side_effect=KeyboardInterrupt):
            self.assertRaises(KeyboardInterrupt, AppSettings(width=200).save)
        self.assertEqual(AppSettings.load().width, 300)

    def test_saves_while_another_program_has_the_file_open(self):
        AppSettings(width=300).save()
        with self.path.open(encoding="utf-8"):
            AppSettings(width=200).save()
        self.assertEqual(AppSettings.load().width, 200)

    def test_broken_file_falls_back_to_defaults(self):
        self.path.write_text("{", encoding="utf-8")
        self.assertEqual(AppSettings.load(), AppSettings())


class PlayerTest(TempSettings):
    def setUp(self):
        super().setUp()
        for name in ("MediaController", "AudioLevelMonitor", "QSystemTrayIcon", "TaskbarHost"):
            patch = mock.patch.object(main, name)
            patch.start()
            self.addCleanup(patch.stop)
        # Never the real ones: the user's own player may be running
        for name in ("youtube_music_open", "take_show_request"):
            patch = mock.patch.object(main, name, return_value=False)
            setattr(self, name, patch.start())
            self.addCleanup(patch.stop)
        self.player = main.TaskbarPlayerWindow(AppSettings())
        self.addCleanup(self.player.deleteLater)

    def test_shows_only_with_a_free_slot_and_respects_hide_without_music(self):
        self.assertTrue(self.player.isHidden())
        self.player._on_slot_changed(mock.sentinel.slot)
        self.assertFalse(self.player.isHidden())
        self.player._toggle_hide_idle(True)
        self.assertTrue(self.player.isHidden())
        self.player._apply_media_state(SONG)
        self.assertFalse(self.player.isHidden())
        self.player._on_slot_changed(None)
        self.assertTrue(self.player.isHidden())

    def menu_labels(self):
        menu = self.player._build_menu()  # kept: its actions die with it
        return [action.text() for action in menu.actions()]

    def test_closing_leaves_the_tray_icon_to_bring_it_back(self):
        self.player._on_slot_changed(mock.sentinel.slot)
        self.assertIn("Fechar", self.menu_labels())
        self.assertNotIn("Sair", self.menu_labels())
        self.player._close_to_tray()
        self.player._apply_media_state(SONG)  # a new song must not bring it back
        self.player._on_slot_changed(mock.sentinel.slot)
        self.assertTrue(self.player.isHidden())
        self.player._tray.hide.assert_not_called()
        self.assertIn("Mostrar player", self.menu_labels())
        self.assertIn("Sair", self.menu_labels())
        # QSystemTrayIcon is mocked, so this is the same object the player compares with
        self.player._on_tray_activated(main.QSystemTrayIcon.ActivationReason.Trigger)
        self.assertFalse(self.player.isHidden())
        self.assertFalse(self.player._reopen_timer.isActive())

    def test_closed_comes_back_with_youtube_music_or_when_started_again(self):
        self.player._on_slot_changed(mock.sentinel.slot)
        self.youtube_music_open.return_value = True
        self.player._close_to_tray()
        self.player._watch_reopen()  # already open when the player closed: does not count
        self.assertTrue(self.player.isHidden())
        self.youtube_music_open.return_value = False
        self.player._watch_reopen()
        self.assertTrue(self.player.isHidden())
        self.youtube_music_open.return_value = True
        self.player._watch_reopen()
        self.assertFalse(self.player.isHidden())

        self.player._close_to_tray()
        self.take_show_request.return_value = True
        self.player._watch_reopen()
        self.assertFalse(self.player.isHidden())

    def test_flyouts_stay_above_the_taskbar_and_inside_the_screen(self):
        screen = QApplication.primaryScreen().geometry()
        for x in (-500, 300, 5000):
            place = QRect(self.player._above_taskbar(QSize(340, 250), x), QSize(340, 250))
            self.assertTrue(screen.contains(place), x)
            self.assertLess(place.bottom(), screen.bottom() - self.player.height())

    def test_panel_holds_the_taskbar_until_another_window_is_active(self):
        host = self.player._host
        self.player.open_customizer()
        host.hold.assert_called_once_with()
        host.held.return_value = False  # Windows has not switched yet
        self.player._watch_flyouts()
        self.assertTrue(self.player._customizer.isVisible())
        host.held.return_value = True
        self.player._watch_flyouts()
        self.assertTrue(self.player._customizer.isVisible())
        host.release.assert_not_called()
        host.held.return_value = False
        self.player._watch_flyouts()
        self.assertFalse(self.player._customizer.isVisible())
        self.player._watch_flyouts()
        host.release.assert_called_once_with()
        self.assertFalse(self.player._flyout_timer.isActive())

    def test_no_animation_while_the_taskbar_is_hidden(self):
        self.player._on_slot_changed(mock.sentinel.slot)
        self.player._on_screen_changed(True)
        self.player._apply_media_state(SONG)
        self.assertTrue(self.player._anim_timer.isActive())
        self.player._on_screen_changed(False)
        self.assertFalse(self.player._anim_timer.isActive())

    def test_repeated_clicks_open_once_and_a_slow_start_says_so(self):
        release = threading.Event()
        self.addCleanup(release.set)
        with (
            mock.patch.object(main, "get_youtube_music_exe", return_value=Path("ytm.exe")),
            mock.patch.object(main, "APP_DIR", self.path.parent),
            mock.patch.object(main, "open_or_focus_app") as open_app,
        ):
            open_app.side_effect = lambda *_: release.wait(10) and "launched_cold"
            finished = QSignalSpy(self.player.open_finished)
            slow = QSignalSpy(self.player._opening_timer.timeout)
            self.player._open_youtube_music()
            self.player._open_youtube_music()
            self.assertTrue(slow.wait(5000))
            self.assertEqual(self.player._artist_label._text, "Abrindo YouTube Music…")
            self.player._open_youtube_music()
            release.set()
            self.assertTrue(finished.wait(5000))
            for thread in threading.enumerate():
                if thread.name == "OpenYouTubeMusic":
                    thread.join(5)
        self.assertEqual(open_app.call_count, 1)
        self.assertEqual(self.player._artist_label._text, "Nenhuma música tocando")

    def visible_at(self, width):
        self.player.resize(width, 48)
        self.player.grab()  # delivers the pending resize
        self.assertEqual(self.player.width(), width)
        parts = {
            "title": self.player._title_label,
            "artist": self.player._artist_label,
            "previous": self.player._prev_btn,
            "play": self.player._play_btn,
            "next": self.player._next_btn,
        }
        shown = {name for name, part in parts.items() if not part.isHidden()}
        for name in shown:
            self.assertTrue(self.player.rect().contains(parts[name].geometry()), name)
        return shown

    def test_parts_leave_in_order_as_it_narrows(self):
        self.player._apply_media_state(SONG)
        text = {"title", "artist"}
        full = text | {"previous", "play", "next"}
        self.assertEqual(self.visible_at(300), full)
        self.assertEqual(self.visible_at(194), full)
        self.assertEqual(self.visible_at(193), text | {"play"})
        self.assertEqual(self.visible_at(138), text | {"play"})
        self.assertEqual(self.visible_at(137), {"play"})
        self.assertEqual(self.visible_at(78), {"play"})
        self.assertEqual(self.visible_at(77), set())
        self.assertEqual(self.visible_at(main.MIN_WIDTH), set())
        self.assertEqual(self.visible_at(300), full)

    def test_no_media_leaves_the_room_to_the_text(self):
        self.player._apply_media_state(SONG)
        self.player._apply_media_state(MediaState())
        self.assertEqual(self.visible_at(240), {"title", "artist"})
        self.assertEqual(self.visible_at(44), set())

    def test_opening_message_survives_a_media_change_and_then_leaves(self):
        artist = self.player._artist_label
        self.player.set_opening(True)
        self.assertEqual(artist.accessibleName(), "Abrindo YouTube Music…")
        self.player._apply_media_state(SONG)
        self.assertEqual(artist.accessibleName(), "Abrindo YouTube Music…")
        self.player.set_opening(False)
        self.assertEqual(artist.accessibleName(), "Laufey")

    def test_song_title_is_not_html_in_the_tooltip(self):
        self.player._apply_media_state(MediaState(has_media=True, title=r"<img src='\\host\x'>"))
        self.assertNotIn("<img", self.player._info_btn.toolTip())

    def test_locked_layout_refuses_changes(self):
        self.player.settings.layout_locked = True
        self.player.apply_appearance(width=300)
        self.assertEqual(self.player.settings.width, 240)

    def test_indicator_width_follows_playback(self):
        self.player._audio_monitor.get_bands.return_value = (1.0, 0.5, 0.0)
        self.assertEqual(self.player._indicator_target(), 0.0)
        self.player._apply_media_state(SONG)
        self.assertEqual(self.player._indicator_target(), main.COVER_SIZE)
        self.player._audio_monitor.get_bands.return_value = (0.0, 0.0, 1.0)
        self.assertEqual(self.player._indicator_target(), 8.0)
        self.player.settings.animated_waves = False
        self.assertEqual(self.player._indicator_target(), 16.0)
        self.player._apply_media_state(MediaState(has_media=True, title="Valentine"))
        self.assertEqual(self.player._indicator_target(), 6.0)


if __name__ == "__main__":
    unittest.main()
