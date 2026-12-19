import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import launcher


class Stop(Exception):
    """Ends the launcher's endless loop."""


class LauncherTest(unittest.TestCase):
    def setUp(self):
        self.sleep = self.patch("time.sleep")
        self.enable_startup = self.patch("enable_startup")
        self.mutex = self.patch("acquire_single_instance_mutex", return_value=1)
        self.call = self.patch("subprocess.call")

    def patch(self, name, **kwargs):
        patcher = mock.patch(f"launcher.{name}", **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def test_waits_for_a_new_window_not_one_already_open(self):
        is_open = self.patch("youtube_music_open", side_effect=[True, True, False, False, True, Stop])
        launcher.wait_for_youtube_music()
        self.assertEqual(is_open.call_count, 5)

    def test_closed_by_the_user_comes_back_with_youtube_music(self):
        wait = self.patch("wait_for_youtube_music")
        self.call.side_effect = [0, Stop]
        self.assertRaises(Stop, launcher.main)
        wait.assert_called_once_with()
        self.enable_startup.assert_called_once_with()

    def test_crash_restarts_without_waiting_for_youtube_music(self):
        wait = self.patch("wait_for_youtube_music")
        self.patch("time.monotonic", side_effect=[0, 60, 100, 101, 200])
        self.call.side_effect = [1, 1, Stop]
        self.assertRaises(Stop, launcher.main)
        wait.assert_not_called()
        self.sleep.assert_called_once_with(launcher.CRASH_PAUSE_SECONDS)  # only the quick crash

    def test_second_launcher_only_opens_the_player(self):
        self.mutex.return_value = None
        popen = self.patch("subprocess.Popen")
        launcher.main()
        popen.assert_called_once_with(launcher.PLAYER)
        self.call.assert_not_called()


if __name__ == "__main__":
    unittest.main()
