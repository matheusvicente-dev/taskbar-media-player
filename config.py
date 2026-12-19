from __future__ import annotations

import json
import os
import sys
import winreg
from dataclasses import asdict, dataclass
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
SETTINGS_PATH = APP_DIR / "settings.json"
RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE_NAME = "TaskbarMediaPlayer"

WIDTH_MIN, WIDTH_MAX, DEFAULT_WIDTH = 120, 360, 240
COVER_RADIUS_MIN, COVER_RADIUS_MAX, DEFAULT_COVER_RADIUS = 0, 14, 4
DESIGN_VERSION = 3


def _clamp_int(value: object, lo: int, hi: int, default: int) -> int:
    try:
        iv = int(round(float(value)))  # type: ignore[arg-type]
    except Exception:
        return default
    return max(lo, min(hi, iv))


@dataclass
class AppSettings:
    side: str = "right"  # "right" or "left"
    width: int = DEFAULT_WIDTH
    cover_radius: int = DEFAULT_COVER_RADIUS
    layout_locked: bool = False
    animated_waves: bool = True
    hide_when_no_media: bool = False
    start_with_windows: bool = True
    design_version: int = DESIGN_VERSION

    def __post_init__(self) -> None:
        self.clamp()

    def clamp(self) -> None:
        self.side = "left" if self.side == "left" else "right"
        self.width = _clamp_int(self.width, WIDTH_MIN, WIDTH_MAX, DEFAULT_WIDTH)
        self.cover_radius = _clamp_int(
            self.cover_radius, COVER_RADIUS_MIN, COVER_RADIUS_MAX, DEFAULT_COVER_RADIUS
        )
        self.layout_locked = bool(self.layout_locked)
        self.animated_waves = bool(self.animated_waves)
        self.hide_when_no_media = bool(self.hide_when_no_media)
        self.start_with_windows = bool(self.start_with_windows)

    @classmethod
    def load(cls) -> "AppSettings":
        if SETTINGS_PATH.exists():
            try:
                data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
                valid = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
                # Sizes from older designs make no sense in this one: back to the defaults, once
                if int(data.get("design_version", 1)) < DESIGN_VERSION:
                    valid.pop("width", None)
                    valid.pop("cover_radius", None)
                    valid["design_version"] = DESIGN_VERSION
                return cls(**valid)
            except Exception:
                pass
        return cls()

    def save(self) -> None:
        self.clamp()
        SETTINGS_PATH.write_text(
            json.dumps(asdict(self), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )


def get_launch_command() -> str:
    pythonw = APP_DIR / ".venv" / "Scripts" / "pythonw.exe"
    if not pythonw.exists():
        pythonw = Path(sys.executable).with_name("pythonw.exe")
    main_py = APP_DIR / "main.py"
    return f'"{pythonw}" "{main_py}"'


def set_startup_enabled(enabled: bool) -> bool:
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE
        ) as key:
            if enabled:
                winreg.SetValueEx(key, RUN_VALUE_NAME, 0, winreg.REG_SZ, get_launch_command())
            else:
                try:
                    winreg.DeleteValue(key, RUN_VALUE_NAME)
                except FileNotFoundError:
                    pass
        return True
    except Exception:
        return False


def _read_hkcu(path: str, name: str) -> object:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            return winreg.QueryValueEx(key, name)[0]
    except OSError:
        return None


def is_startup_enabled() -> bool:
    return bool(_read_hkcu(RUN_KEY_PATH, RUN_VALUE_NAME))


def read_taskbar_theme() -> tuple[bool, str]:
    """(is the taskbar light?, accent color of its running indicator)."""
    windows = r"Software\Microsoft\Windows\CurrentVersion"
    light = bool(_read_hkcu(windows + r"\Themes\Personalize", "SystemUsesLightTheme"))
    palette = _read_hkcu(windows + r"\Explorer\Accent", "AccentPalette")
    if not isinstance(palette, bytes) or len(palette) < 20:
        return light, "#005fb8" if light else "#60cdff"
    start = 16 if light else 4  # RGBA quads, lightest first
    return light, "#" + palette[start : start + 3].hex()


def get_youtube_music_exe() -> Path | None:
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    if not local_app_data:
        return None
    exe = Path(local_app_data) / "Programs" / "youtube-music" / "YouTube Music.exe"
    return exe if exe.exists() else None
