"""Keeps the player available: starts it with Windows, after a crash and when YouTube Music opens."""
from __future__ import annotations

import subprocess
import sys
import time

from config import APP_DIR, enable_startup, get_youtube_music_exe
from win_taskbar import acquire_single_instance_mutex, find_app_main_window, user32

PLAYER = [sys.executable, str(APP_DIR / "main.py")]
POLL_SECONDS = 1.0
CRASH_PAUSE_SECONDS = 10.0


def youtube_music_open() -> bool:
    """True with its window on screen or minimized, False when closed or hidden in the tray."""
    exe = get_youtube_music_exe()
    window = find_app_main_window(exe) if exe else None
    return bool(window and user32.IsWindowVisible(window[0]))


def wait_for_youtube_music() -> None:
    """Return when its window opens. One that was already open does not count."""
    was_open = youtube_music_open()
    while True:
        time.sleep(POLL_SECONDS)
        is_open = youtube_music_open()
        if is_open and not was_open:
            return
        was_open = is_open


def main() -> None:
    mutex = acquire_single_instance_mutex("Global\\TaskbarMediaPlayer_Launcher")
    if mutex is None:  # already watching, so someone is asking for the player itself
        subprocess.Popen(PLAYER)
        return
    enable_startup()
    while True:
        started = time.monotonic()
        if subprocess.call(PLAYER) == 0:  # closed by the user
            wait_for_youtube_music()
        elif time.monotonic() - started < CRASH_PAUSE_SECONDS:
            time.sleep(CRASH_PAUSE_SECONDS)


if __name__ == "__main__":
    main()
