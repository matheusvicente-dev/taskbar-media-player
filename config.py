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

WIDTH_MIN, WIDTH_MAX, DEFAULT_WIDTH = 156, 300, 190
PILL_RADIUS_MIN, PILL_RADIUS_MAX, DEFAULT_PILL_RADIUS = 4, 19, 13
COVER_RADIUS_MIN, COVER_RADIUS_MAX, DEFAULT_COVER_RADIUS = 0, 13, 7
BG_OPACITY_MIN, BG_OPACITY_MAX, DEFAULT_BG_OPACITY = 30, 200, 76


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
    height: int = 38
    pill_radius: int = DEFAULT_PILL_RADIUS
    cover_radius: int = DEFAULT_COVER_RADIUS
    offset_x: int = 10
    bg_opacity: int = DEFAULT_BG_OPACITY  # 30..200 (translucent Liquid Glass default)
    layout_locked: bool = False
    animated_waves: bool = True
    hide_when_no_media: bool = False
    start_with_windows: bool = True
    design_version: int = 2

    def __post_init__(self) -> None:
        self.clamp()

    def clamp(self) -> None:
        self.side = "left" if self.side == "left" else "right"
        self.width = _clamp_int(self.width, WIDTH_MIN, WIDTH_MAX, DEFAULT_WIDTH)
        self.height = _clamp_int(self.height, 30, 48, 38)
        self.pill_radius = _clamp_int(
            self.pill_radius, PILL_RADIUS_MIN, PILL_RADIUS_MAX, DEFAULT_PILL_RADIUS
        )
        self.cover_radius = _clamp_int(
            self.cover_radius, COVER_RADIUS_MIN, COVER_RADIUS_MAX, DEFAULT_COVER_RADIUS
        )
        self.offset_x = _clamp_int(self.offset_x, 0, 120, 10)
        self.bg_opacity = _clamp_int(
            self.bg_opacity, BG_OPACITY_MIN, BG_OPACITY_MAX, DEFAULT_BG_OPACITY
        )
        self.layout_locked = bool(self.layout_locked)
        self.animated_waves = bool(self.animated_waves)
        self.hide_when_no_media = bool(self.hide_when_no_media)
        self.start_with_windows = bool(self.start_with_windows)
        self.design_version = _clamp_int(self.design_version, 1, 99, 2)

    @classmethod
    def load(cls) -> "AppSettings":
        if SETTINGS_PATH.exists():
            try:
                data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
                valid = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
                prev_version = int(data.get("design_version", 1))
                # Migrate legacy v1 wide widths (296/236) and opaque defaults once;
                # never overwrite user customizations once design_version >= 2.
                if prev_version < 2:
                    if valid.get("width") in (296, 236):
                        valid["width"] = DEFAULT_WIDTH
                    if valid.get("bg_opacity") in (140, 145, 162):
                        valid["bg_opacity"] = DEFAULT_BG_OPACITY
                    valid["design_version"] = 2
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


def is_startup_enabled() -> bool:
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ
        ) as key:
            val, _ = winreg.QueryValueEx(key, RUN_VALUE_NAME)
            return bool(val)
    except FileNotFoundError:
        return False
    except Exception:
        return False


def get_youtube_music_exe() -> Path | None:
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    if not local_app_data:
        return None
    exe = Path(local_app_data) / "Programs" / "youtube-music" / "YouTube Music.exe"
    return exe if exe.exists() else None
