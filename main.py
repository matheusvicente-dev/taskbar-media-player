from __future__ import annotations

import math
import sys
import threading
import time
from typing import Optional

from PyQt6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QCursor,
    QFont,
    QFontDatabase,
    QFontMetricsF,
    QIcon,
    QImage,
    QKeyEvent,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PyQt6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QSlider,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from audio_pulse import AudioLevelMonitor
from config import (
    APP_DIR,
    BG_OPACITY_MAX,
    BG_OPACITY_MIN,
    COVER_RADIUS_MAX,
    COVER_RADIUS_MIN,
    DEFAULT_BG_OPACITY,
    DEFAULT_COVER_RADIUS,
    DEFAULT_PILL_RADIUS,
    DEFAULT_WIDTH,
    PILL_RADIUS_MAX,
    PILL_RADIUS_MIN,
    WIDTH_MAX,
    WIDTH_MIN,
    AppSettings,
    get_youtube_music_exe,
    is_startup_enabled,
    set_startup_enabled,
)
from media_controller import MediaController, MediaState
from theme_engine import (
    DEFAULT_PALETTE,
    PastelPalette,
    extract_pastel_palette,
    lerp_palette,
)
from win_taskbar import (
    TaskbarGeometry,
    acquire_single_instance_mutex,
    apply_noactivate_toolwindow,
    get_default_youtube_music_shortcut,
    get_taskbar_geometry,
    move_window_topmost_physical,
    open_or_focus_app,
)

PALETTE_TRANSITION_SECONDS = 0.45
ANIM_INTERVAL_MS = 30  # ~33 fps while visible & animating; 0 CPU when hidden/still
COVER_SIZE = 26


def _rgb(rgb: tuple[int, int, int], alpha: int = 255) -> QColor:
    return QColor(
        max(0, min(255, int(rgb[0]))),
        max(0, min(255, int(rgb[1]))),
        max(0, min(255, int(rgb[2]))),
        max(0, min(255, int(alpha))),
    )


def _blend_rgb(
    a: tuple[int, int, int], b: tuple[int, int, int], t: float
) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return (
        int(round(a[0] + (b[0] - a[0]) * t)),
        int(round(a[1] + (b[1] - a[1]) * t)),
        int(round(a[2] + (b[2] - a[2]) * t)),
    )


def _pick_ui_font_family() -> str:
    families = set(QFontDatabase.families())
    preferred = (
        "Inter",
        "Geist",
        "Plus Jakarta Sans",
        "DM Sans",
        "Segoe UI Variable Display",
        "Rubik",
        "Segoe UI Variable Text",
        "Segoe UI",
    )
    return next((f for f in preferred if f in families), "Segoe UI")


def _build_ui_fonts() -> tuple[QFont, QFont]:
    """Select the cleanest modern geometric sans font installed on the system."""
    families = set(QFontDatabase.families())
    chosen = _pick_ui_font_family()

    title_font = QFont()
    artist_font = QFont()

    # Use native optical Semibold face when available to avoid heavy faux-bold blur
    if chosen == "Segoe UI Variable Display" and "Segoe UI Variable Display Semibold" in families:
        title_font.setFamily("Segoe UI Variable Display Semibold")
        title_font.setWeight(QFont.Weight.Normal)
    else:
        title_font.setFamily(chosen)
        title_font.setWeight(QFont.Weight.DemiBold)

    title_font.setPointSizeF(8.6)
    title_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.12)
    title_font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)

    artist_font.setFamily(chosen)
    artist_font.setWeight(QFont.Weight.Normal)
    artist_font.setPointSizeF(7.4)
    artist_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.10)
    artist_font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)

    return title_font, artist_font


def make_rounded_cover(
    pixmap: QPixmap, size: int = COVER_SIZE, radius: float = DEFAULT_COVER_RADIUS
) -> QPixmap:
    """Create a razor-sharp 2x-DPR album cover with live configurable corner radius (0..13px)."""
    if pixmap.isNull():
        return pixmap

    dpr = 2
    px_size = size * dpr
    r = max(0.0, min(float(size) / 2.0, float(radius)))

    scaled = pixmap.scaled(
        px_size,
        px_size,
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
    x = max(0, (scaled.width() - px_size) // 2)
    y = max(0, (scaled.height() - px_size) // 2)
    cropped = scaled.copy(x, y, px_size, px_size)

    out = QPixmap(px_size, px_size)
    out.setDevicePixelRatio(float(dpr))
    out.fill(Qt.GlobalColor.transparent)

    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    clip = QPainterPath()
    if r >= (float(size) / 2.0) - 0.1:
        clip.addEllipse(QRectF(0.0, 0.0, float(size), float(size)))
    elif r <= 0.05:
        clip.addRect(QRectF(0.0, 0.0, float(size), float(size)))
    else:
        clip.addRoundedRect(QRectF(0.0, 0.0, float(size), float(size)), r, r)
    p.setClipPath(clip)
    p.drawPixmap(
        QRectF(0.0, 0.0, float(size), float(size)),
        cropped,
        QRectF(0.0, 0.0, float(px_size), float(px_size)),
    )

    # Whisper-thin top glass specular rim inside cover (no harsh border)
    rim_grad = QLinearGradient(0.0, 0.0, 0.0, float(size))
    rim_grad.setColorAt(0.0, QColor(255, 255, 255, 50))
    rim_grad.setColorAt(0.35, QColor(255, 255, 255, 0))
    rim_grad.setColorAt(1.0, QColor(255, 255, 255, 0))
    p.setPen(QPen(QBrush(rim_grad), 0.85))
    p.setBrush(Qt.BrushStyle.NoBrush)
    inner_rect = QRectF(0.45, 0.45, float(size) - 0.9, float(size) - 0.9)
    if r >= (float(size) / 2.0) - 0.1:
        p.drawEllipse(inner_rect)
    elif r <= 0.05:
        p.drawRect(inner_rect)
    else:
        ir = max(0.0, r - 0.45)
        p.drawRoundedRect(inner_rect, ir, ir)
    p.end()
    return out


def make_default_music_icon(
    size: int = COVER_SIZE, radius: float = DEFAULT_COVER_RADIUS, tray: bool = False
) -> QPixmap:
    dpr = 1 if tray else 2
    px_size = size * dpr
    out = QPixmap(px_size, px_size)
    out.setDevicePixelRatio(float(dpr))
    out.fill(Qt.GlobalColor.transparent)

    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    grad = QLinearGradient(0.0, 0.0, float(size), float(size))
    grad.setColorAt(0.0, QColor(255, 255, 255, 48))
    grad.setColorAt(1.0, QColor(255, 255, 255, 20))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(grad)
    r = size / 2.0 if tray else max(0.0, min(float(size) / 2.0, float(radius)))
    if r >= (float(size) / 2.0) - 0.1:
        p.drawEllipse(QRectF(0.0, 0.0, float(size), float(size)))
    elif r <= 0.05:
        p.drawRect(QRectF(0.0, 0.0, float(size), float(size)))
    else:
        p.drawRoundedRect(QRectF(0.0, 0.0, float(size), float(size)), r, r)

    # Crisp musical note glyph
    p.setBrush(QColor(255, 255, 255, 236))
    s = size / 28.0
    p.drawEllipse(QRectF(8.0 * s, 16.5 * s, 5.2 * s, 4.2 * s))
    p.drawEllipse(QRectF(15.5 * s, 14.8 * s, 5.2 * s, 4.2 * s))
    p.drawRect(QRectF(12.2 * s, 8.2 * s, 1.7 * s, 10.0 * s))
    p.drawRect(QRectF(19.7 * s, 6.8 * s, 1.7 * s, 9.8 * s))
    bar = QPainterPath()
    bar.moveTo(12.2 * s, 8.2 * s)
    bar.lineTo(21.4 * s, 6.5 * s)
    bar.lineTo(21.4 * s, 9.0 * s)
    bar.lineTo(12.2 * s, 10.7 * s)
    bar.closeSubpath()
    p.fillPath(bar, QColor(255, 255, 255, 236))
    p.end()
    return out


class MarqueeLabel(QWidget):
    """Crisp, shadow-free label that smoothly loops overflowing text with silky alpha-faded edges."""

    scroll_needed_changed = pyqtSignal()

    def __init__(
        self,
        text: str,
        font: QFont,
        color: QColor,
        scroll_speed: float = 24.0,
        pause_seconds: float = 1.2,
        gap_px: float = 28.0,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._text = text
        self._font = font
        self._color = color
        self._scroll_speed = scroll_speed
        self._pause_seconds = pause_seconds
        self._gap_px = gap_px
        self._offset_px = 0.0
        self._pause_remaining = pause_seconds
        self._text_width = 0.0

        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        fm = QFontMetricsF(self._font)
        self.setFixedHeight(max(12, int(math.ceil(fm.height()))))
        self._remeasure()

    def _remeasure(self) -> None:
        fm = QFontMetricsF(self._font)
        self._text_width = float(fm.horizontalAdvance(self._text)) if self._text else 0.0

    def setText(self, text: str) -> None:
        if self._text != text:
            self._text = text
            self._offset_px = 0.0
            self._pause_remaining = self._pause_seconds
            self._remeasure()
            self.update()
            self.scroll_needed_changed.emit()

    def set_color(self, color: QColor) -> None:
        if self._color != color:
            self._color = color
            self.update()

    def needs_scroll(self) -> bool:
        return bool(self._text) and self._text_width > float(max(1, self.width())) + 1.0

    def reset_scroll(self) -> None:
        self._offset_px = 0.0
        self._pause_remaining = self._pause_seconds
        self.update()

    def advance(self, dt: float) -> bool:
        """Advance marquee by dt seconds. Returns True if a repaint was requested."""
        if not self.needs_scroll():
            if self._offset_px != 0.0:
                self._offset_px = 0.0
                self._pause_remaining = self._pause_seconds
                self.update()
                return True
            return False

        if self._pause_remaining > 0.0:
            self._pause_remaining = max(0.0, self._pause_remaining - dt)
            return False

        self._offset_px += self._scroll_speed * dt
        cycle = self._text_width + self._gap_px
        if self._offset_px >= cycle:
            self._offset_px = 0.0
            self._pause_remaining = self._pause_seconds
        self.update()
        return True

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if not self.needs_scroll():
            self._offset_px = 0.0
            self._pause_remaining = self._pause_seconds
        else:
            cycle = max(1.0, self._text_width + self._gap_px)
            self._offset_px = self._offset_px % cycle
        self.update()
        self.scroll_needed_changed.emit()

    def sizeHint(self) -> QSize:
        return QSize(max(28, int(math.ceil(self._text_width))), self.height())

    def minimumSizeHint(self) -> QSize:
        return QSize(24, self.height())

    def paintEvent(self, event) -> None:
        if not self._text:
            return

        w = self.width()
        h = self.height()
        if w <= 2 or h <= 2:
            return

        fm = QFontMetricsF(self._font)
        baseline_y = (float(h) + fm.ascent() - fm.descent()) * 0.5

        if not self.needs_scroll():
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
            p.setFont(self._font)
            p.setPen(self._color)
            p.drawText(QPointF(0.0, baseline_y), self._text)
            p.end()
            return

        # Render into an offscreen HiDPI image and apply a silky alpha edge fade mask
        dpr = max(1.0, float(self.devicePixelRatioF()))
        img = QImage(
            max(1, int(round(w * dpr))),
            max(1, int(round(h * dpr))),
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        img.setDevicePixelRatio(dpr)
        img.fill(Qt.GlobalColor.transparent)

        ip = QPainter(img)
        ip.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        ip.setFont(self._font)
        ip.setPen(self._color)

        x1 = -self._offset_px
        x2 = x1 + self._text_width + self._gap_px
        ip.drawText(QPointF(x1, baseline_y), self._text)
        if x2 < float(w) + 4.0:
            ip.drawText(QPointF(x2, baseline_y), self._text)

        # Alpha mask: crisp opaque start while paused at x=0, soft fade on left when scrolling & always on right
        ip.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        wf = float(w)
        left_fade = min(8.0, self._offset_px * 1.4) if self._offset_px > 0.2 else 0.0
        right_fade = min(11.0, wf * 0.22)

        mask = QLinearGradient(0.0, 0.0, wf, 0.0)
        if left_fade > 0.5:
            mask.setColorAt(0.0, QColor(255, 255, 255, 0))
            mask.setColorAt(min(0.45, left_fade / wf), QColor(255, 255, 255, 255))
        else:
            mask.setColorAt(0.0, QColor(255, 255, 255, 255))

        right_start = max(0.55, (wf - right_fade) / wf)
        mask.setColorAt(right_start, QColor(255, 255, 255, 255))
        mask.setColorAt(1.0, QColor(255, 255, 255, 0))
        ip.fillRect(QRectF(0.0, 0.0, wf, float(h)), mask)
        ip.end()

        p = QPainter(self)
        p.drawImage(0, 0, img)
        p.end()


def _rounded_triangle(
    p0: QPointF, p1: QPointF, p2: QPointF, corner_radius: float
) -> QPainterPath:
    """Build a smoothly rounded filled triangle path (Apple / One UI / Lucide style)."""
    pts = (p0, p1, p2)
    path = QPainterPath()
    for i in range(3):
        prev_pt = pts[(i - 1) % 3]
        curr_pt = pts[i]
        next_pt = pts[(i + 1) % 3]

        v1x, v1y = prev_pt.x() - curr_pt.x(), prev_pt.y() - curr_pt.y()
        v2x, v2y = next_pt.x() - curr_pt.x(), next_pt.y() - curr_pt.y()
        len1 = math.hypot(v1x, v1y) or 1.0
        len2 = math.hypot(v2x, v2y) or 1.0
        r = min(corner_radius, len1 * 0.34, len2 * 0.34)

        start = QPointF(curr_pt.x() + (v1x / len1) * r, curr_pt.y() + (v1y / len1) * r)
        end = QPointF(curr_pt.x() + (v2x / len2) * r, curr_pt.y() + (v2y / len2) * r)

        if i == 0:
            path.moveTo(start)
        else:
            path.lineTo(start)
        path.quadTo(curr_pt, end)
    path.closeSubpath()
    return path


class VectorMediaButton(QPushButton):
    """Sleek, shadow-free rounded vector transport control with larger glyphs and compact spacing."""

    def __init__(self, kind: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._kind = kind  # "prev", "play", "pause", "next"
        self._hovered = False
        self._pressed = False
        self._accent = DEFAULT_PALETTE.accent
        btn_w = 21 if kind in ("play", "pause") else 19
        self.setFixedSize(btn_w, 26)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet("border: none; background: transparent;")

    def set_kind(self, kind: str) -> None:
        if self._kind != kind:
            self._kind = kind
            self.update()

    def set_accent(self, accent: tuple[int, int, int]) -> None:
        if self._accent != accent:
            self._accent = accent
            if self._hovered or self._pressed:
                self.update()

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self._pressed = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressed = True
            self.update()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._pressed = False
        self.update()
        super().mouseReleaseEvent(event)

    def _draw_glyph(self, p: QPainter, cx: float, cy: float, color: QColor) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        if self._kind == "play":
            tri = _rounded_triangle(
                QPointF(cx - 4.4, cy - 6.9),
                QPointF(cx + 6.6, cy),
                QPointF(cx - 4.4, cy + 6.9),
                corner_radius=1.7,
            )
            p.fillPath(tri, color)
        elif self._kind == "pause":
            p.drawRoundedRect(QRectF(cx - 4.9, cy - 6.8, 3.6, 13.6), 1.7, 1.7)
            p.drawRoundedRect(QRectF(cx + 1.3, cy - 6.8, 3.6, 13.6), 1.7, 1.7)
        elif self._kind == "prev":
            p.drawRoundedRect(QRectF(cx - 6.1, cy - 5.7, 2.2, 11.4), 1.1, 1.1)
            tri = _rounded_triangle(
                QPointF(cx + 5.7, cy - 5.8),
                QPointF(cx - 3.3, cy),
                QPointF(cx + 5.7, cy + 5.8),
                corner_radius=1.4,
            )
            p.fillPath(tri, color)
        elif self._kind == "next":
            tri = _rounded_triangle(
                QPointF(cx - 5.7, cy - 5.8),
                QPointF(cx + 3.3, cy),
                QPointF(cx - 5.7, cy + 5.8),
                corner_radius=1.4,
            )
            p.fillPath(tri, color)
            p.drawRoundedRect(QRectF(cx + 3.9, cy - 5.7, 2.2, 11.4), 1.1, 1.1)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        cx, cy = w / 2.0, h / 2.0

        # Luminous hover/press rounded feedback — completely clean at rest
        if self._pressed or self._hovered:
            tint = _blend_rgb((255, 255, 255), self._accent, 0.24)
            alpha = 66 if self._pressed else 36
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_rgb(tint, alpha))
            p.drawRoundedRect(QRectF(0.5, 1.5, w - 1.0, h - 3.0), 8.0, 8.0)

        if self._pressed:
            p.translate(cx, cy)
            p.scale(0.91, 0.91)
            p.translate(-cx, -cy)

        # Pure, crisp shadow-free white icon
        fg_alpha = 255 if self._hovered else 240
        self._draw_glyph(p, cx, cy, QColor(255, 255, 255, fg_alpha))
        p.end()


class ClickableInfoArea(QWidget):
    clicked = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class LockableSlider(QSlider):
    """Horizontal slider that strictly blocks wheel, mouse, and keyboard input when disabled/locked."""

    def __init__(self, lo: int, hi: int, parent: Optional[QWidget] = None) -> None:
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setRange(lo, hi)
        self.setSingleStep(1)
        self.setPageStep(4)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))

    def setEnabled(self, enabled: bool) -> None:
        super().setEnabled(enabled)
        self.setCursor(
            QCursor(Qt.CursorShape.PointingHandCursor if enabled else Qt.CursorShape.ForbiddenCursor)
        )

    def wheelEvent(self, event) -> None:
        if not self.isEnabled():
            event.ignore()
            return
        super().wheelEvent(event)

    def mousePressEvent(self, event) -> None:
        if not self.isEnabled():
            event.ignore()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if not self.isEnabled():
            event.ignore()
            return
        super().mouseMoveEvent(event)

    def keyPressEvent(self, event) -> None:
        if not self.isEnabled():
            event.ignore()
            return
        super().keyPressEvent(event)


class CustomizerPopup(QWidget):
    """Sleek floating Fluent / Liquid Glass panel for live pill sizing, corner radii & lock protection."""

    closed = pyqtSignal()

    def __init__(self, player: "TaskbarPlayerWindow") -> None:
        super().__init__(None)
        self._player = player
        self._syncing = False
        self._drag_offset: Optional[QPoint] = None
        self._font_family = _pick_ui_font_family()

        self.setWindowTitle("Personalizar player")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedWidth(286)

        self._build_ui()
        self.sync_from_settings()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # Header row: title + live lock status badge
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 2)
        header.setSpacing(8)

        self._header_title = QLabel("Personalizar player", self)
        self._header_title.setStyleSheet(
            f'color: rgba(255, 255, 255, 245); font-family: "{self._font_family}", "Segoe UI"; '
            "font-size: 10pt; font-weight: 600; background: transparent;"
        )
        header.addWidget(self._header_title, 1)

        self._status_badge = QLabel("", self)
        self._status_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._status_badge.setFixedHeight(22)
        self._status_badge.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        header.addWidget(self._status_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addLayout(header)

        # Sliders
        self._width_slider, self._width_val = self._add_slider_row(
            root, "Largura da pílula", WIDTH_MIN, WIDTH_MAX
        )
        self._pill_r_slider, self._pill_r_val = self._add_slider_row(
            root, "Borda da pílula", PILL_RADIUS_MIN, PILL_RADIUS_MAX
        )
        self._cover_r_slider, self._cover_r_val = self._add_slider_row(
            root, "Borda da capa", COVER_RADIUS_MIN, COVER_RADIUS_MAX
        )
        self._opacity_slider, self._opacity_val = self._add_slider_row(
            root, "Transparência do vidro", BG_OPACITY_MIN, BG_OPACITY_MAX
        )

        self._width_slider.valueChanged.connect(self._on_width_changed)
        self._pill_r_slider.valueChanged.connect(self._on_pill_radius_changed)
        self._cover_r_slider.valueChanged.connect(self._on_cover_radius_changed)
        self._opacity_slider.valueChanged.connect(self._on_opacity_changed)

        # Subtle locked hint banner (visible only when locked)
        self._locked_banner = QLabel(
            "Ajustes travados contra alterações acidentais.", self
        )
        self._locked_banner.setWordWrap(False)
        self._locked_banner.setFixedHeight(26)
        self._locked_banner.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._locked_banner.setStyleSheet(
            f'color: rgba(255, 224, 178, 225); background: rgba(255, 183, 77, 24); '
            f'border: 1px solid rgba(255, 183, 77, 52); border-radius: 8px; padding: 0 8px; '
            f'font-family: "{self._font_family}", "Segoe UI"; font-size: 7.9pt;'
        )
        root.addWidget(self._locked_banner)

        # Primary Lock / Unlock action button
        self._lock_btn = QPushButton(self)
        self._lock_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self._lock_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._lock_btn.setFixedHeight(32)
        self._lock_btn.clicked.connect(self._on_toggle_lock)
        root.addWidget(self._lock_btn)

        # Secondary footer actions: Restore defaults + Close
        footer = QHBoxLayout()
        footer.setContentsMargins(0, 2, 0, 0)
        footer.setSpacing(8)

        self._reset_btn = QPushButton("Restaurar padrão", self)
        self._reset_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self._reset_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._reset_btn.setFixedHeight(29)
        self._reset_btn.clicked.connect(self._on_reset_defaults)
        footer.addWidget(self._reset_btn, 1)

        self._close_btn = QPushButton("Fechar", self)
        self._close_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self._close_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._close_btn.setFixedHeight(29)
        self._close_btn.clicked.connect(self.close)
        self._close_btn.setStyleSheet(
            f"""
            QPushButton {{
                background: rgba(255, 255, 255, 18);
                color: rgba(255, 255, 255, 232);
                border: 1px solid rgba(255, 255, 255, 28);
                border-radius: 8px;
                padding: 0 12px;
                font-family: "{self._font_family}", "Segoe UI";
                font-size: 8.5pt;
                font-weight: 500;
            }}
            QPushButton:hover {{
                background: rgba(255, 255, 255, 30);
            }}
            QPushButton:pressed {{
                background: rgba(255, 255, 255, 42);
            }}
            """
        )
        footer.addWidget(self._close_btn, 0)
        root.addLayout(footer)

    def _add_slider_row(
        self, parent_layout: QVBoxLayout, label_text: str, lo: int, hi: int
    ) -> tuple[LockableSlider, QLabel]:
        block = QVBoxLayout()
        block.setContentsMargins(0, 0, 0, 0)
        block.setSpacing(3)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(6)

        lbl = QLabel(label_text, self)
        lbl.setStyleSheet(
            f'color: rgba(240, 242, 248, 224); font-family: "{self._font_family}", "Segoe UI"; '
            "font-size: 8.5pt; background: transparent;"
        )
        val_lbl = QLabel("", self)
        val_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        val_lbl.setStyleSheet(
            f'color: rgba(255, 255, 255, 196); font-family: "{self._font_family}", "Segoe UI"; '
            "font-size: 8.3pt; font-weight: 600; background: transparent;"
        )

        top.addWidget(lbl, 1)
        top.addWidget(val_lbl, 0)
        block.addLayout(top)

        slider = LockableSlider(lo, hi, self)
        block.addWidget(slider)
        parent_layout.addLayout(block)
        return slider, val_lbl

    def _slider_stylesheet(self, accent: tuple[int, int, int]) -> str:
        ar, ag, ab = accent
        return f"""
            QSlider::groove:horizontal {{
                height: 4px;
                border-radius: 2px;
                background: rgba(255, 255, 255, 28);
            }}
            QSlider::sub-page:horizontal {{
                height: 4px;
                border-radius: 2px;
                background: rgba({ar}, {ag}, {ab}, 220);
            }}
            QSlider::handle:horizontal {{
                width: 14px;
                height: 14px;
                margin: -5px 0;
                border-radius: 7px;
                background: #ffffff;
                border: 1px solid rgba(0, 0, 0, 45);
            }}
            QSlider::handle:horizontal:hover {{
                background: #ffffff;
                border: 2px solid rgba({ar}, {ag}, {ab}, 235);
            }}
            QSlider::groove:horizontal:disabled {{
                background: rgba(255, 255, 255, 14);
            }}
            QSlider::sub-page:horizontal:disabled {{
                background: rgba(255, 255, 255, 38);
            }}
            QSlider::handle:horizontal:disabled {{
                background: rgba(185, 188, 198, 120);
                border: 1px solid rgba(255, 255, 255, 24);
            }}
        """

    def _update_readouts(self) -> None:
        s = self._player.settings
        self._width_val.setText(f"{s.width} px")
        self._pill_r_val.setText(f"{s.pill_radius} px")
        self._cover_r_val.setText(f"{s.cover_radius} px")
        pct = int(round((s.bg_opacity / 255.0) * 100.0))
        self._opacity_val.setText(f"{pct}%")

    def _apply_theme_and_lock_styles(self) -> None:
        s = self._player.settings
        locked = s.layout_locked
        accent = self._player._current_palette.accent
        ar, ag, ab = accent

        slider_css = self._slider_stylesheet(accent)
        for sl in (
            self._width_slider,
            self._pill_r_slider,
            self._cover_r_slider,
            self._opacity_slider,
        ):
            sl.setStyleSheet(slider_css)
            sl.setEnabled(not locked)

        self._reset_btn.setEnabled(not locked)
        self._reset_btn.setCursor(
            QCursor(Qt.CursorShape.ForbiddenCursor if locked else Qt.CursorShape.PointingHandCursor)
        )
        self._reset_btn.setStyleSheet(
            f"""
            QPushButton {{
                background: rgba(255, 255, 255, 16);
                color: rgba(255, 255, 255, 224);
                border: 1px solid rgba(255, 255, 255, 26);
                border-radius: 8px;
                padding: 0 10px;
                font-family: "{self._font_family}", "Segoe UI";
                font-size: 8.4pt;
                font-weight: 500;
            }}
            QPushButton:hover {{
                background: rgba(255, 255, 255, 28);
            }}
            QPushButton:pressed {{
                background: rgba(255, 255, 255, 38);
            }}
            QPushButton:disabled {{
                background: rgba(255, 255, 255, 7);
                color: rgba(255, 255, 255, 78);
                border: 1px solid rgba(255, 255, 255, 12);
            }}
            """
        )

        self._locked_banner.setVisible(locked)

        if locked:
            self._status_badge.setText("🔒 Travado")
            self._status_badge.setStyleSheet(
                f'color: rgba(255, 214, 153, 245); background: rgba(255, 167, 38, 38); '
                f'border: 1px solid rgba(255, 183, 77, 82); border-radius: 9px; '
                f'padding: 2px 8px; font-family: "{self._font_family}", "Segoe UI"; '
                "font-size: 7.8pt; font-weight: 600;"
            )
            self._lock_btn.setText("🔓 Destravar ajustes")
            self._lock_btn.setStyleSheet(
                f"""
                QPushButton {{
                    background: rgba(255, 183, 77, 46);
                    color: rgba(255, 238, 208, 250);
                    border: 1px solid rgba(255, 196, 108, 105);
                    border-radius: 9px;
                    font-family: "{self._font_family}", "Segoe UI";
                    font-size: 8.8pt;
                    font-weight: 600;
                }}
                QPushButton:hover {{
                    background: rgba(255, 183, 77, 66);
                }}
                QPushButton:pressed {{
                    background: rgba(255, 183, 77, 86);
                }}
                """
            )
        else:
            self._status_badge.setText("🔓 Destravado")
            self._status_badge.setStyleSheet(
                f'color: rgba(176, 244, 214, 245); background: rgba(52, 211, 153, 32); '
                f'border: 1px solid rgba(52, 211, 153, 74); border-radius: 9px; '
                f'padding: 2px 8px; font-family: "{self._font_family}", "Segoe UI"; '
                "font-size: 7.8pt; font-weight: 600;"
            )
            self._lock_btn.setText("🔒 Travar ajustes")
            self._lock_btn.setStyleSheet(
                f"""
                QPushButton {{
                    background: rgba({ar}, {ag}, {ab}, 56);
                    color: rgba(255, 255, 255, 248);
                    border: 1px solid rgba({ar}, {ag}, {ab}, 110);
                    border-radius: 9px;
                    font-family: "{self._font_family}", "Segoe UI";
                    font-size: 8.8pt;
                    font-weight: 600;
                }}
                QPushButton:hover {{
                    background: rgba({ar}, {ag}, {ab}, 78);
                }}
                QPushButton:pressed {{
                    background: rgba({ar}, {ag}, {ab}, 98);
                }}
                """
            )

        self.adjustSize()
        self.update()

    def sync_from_settings(self) -> None:
        self._syncing = True
        try:
            s = self._player.settings
            self._width_slider.setValue(s.width)
            self._pill_r_slider.setValue(s.pill_radius)
            self._cover_r_slider.setValue(s.cover_radius)
            self._opacity_slider.setValue(s.bg_opacity)
            self._update_readouts()
            self._apply_theme_and_lock_styles()
        finally:
            self._syncing = False

    def position_above_player(self) -> None:
        self.adjustSize()
        screen = QApplication.screenAt(self._player.frameGeometry().center()) or QApplication.primaryScreen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        p_geom = self._player.frameGeometry()

        x = p_geom.right() - self.width() + 1
        y = p_geom.top() - self.height() - 10
        if y < avail.top() + 8:
            y = max(avail.top() + 8, avail.bottom() - self.height() - 56)

        x = max(avail.left() + 8, min(x, avail.right() - self.width() - 8))
        y = max(avail.top() + 8, min(y, avail.bottom() - self.height() - 8))
        self.move(x, y)

    def _on_width_changed(self, value: int) -> None:
        if self._syncing:
            return
        if self._player.apply_appearance(width=value):
            self._update_readouts()
        else:
            self.sync_from_settings()

    def _on_pill_radius_changed(self, value: int) -> None:
        if self._syncing:
            return
        if self._player.apply_appearance(pill_radius=value):
            self._update_readouts()
        else:
            self.sync_from_settings()

    def _on_cover_radius_changed(self, value: int) -> None:
        if self._syncing:
            return
        if self._player.apply_appearance(cover_radius=value):
            self._update_readouts()
        else:
            self.sync_from_settings()

    def _on_opacity_changed(self, value: int) -> None:
        if self._syncing:
            return
        if self._player.apply_appearance(bg_opacity=value):
            self._update_readouts()
        else:
            self.sync_from_settings()

    def _on_toggle_lock(self) -> None:
        old_bottom = self.y() + self.height()
        was_visible = self.isVisible()
        self._player.set_layout_locked(not self._player.settings.layout_locked)
        self.sync_from_settings()
        if was_visible:
            # Keep bottom edge anchored cleanly above the pill when height changes
            new_y = max(8, old_bottom - self.height())
            self.move(self.x(), new_y)

    def _on_reset_defaults(self) -> None:
        if self._player.reset_appearance_defaults():
            self.sync_from_settings()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() <= 40:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_offset = None
        super().mouseReleaseEvent(event)

    def closeEvent(self, event) -> None:
        self.closed.emit()
        super().closeEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w, h = float(self.width()), float(self.height())
        r = 14.0
        pal = self._player._current_palette

        card_path = QPainterPath()
        card_path.addRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), r, r)

        p.save()
        p.setClipPath(card_path)

        # Dark Fluent / Liquid Glass card tinted subtly with active song's pastel palette
        base_top = _blend_rgb((24, 26, 35), pal.base, 0.22)
        base_bot = _blend_rgb((17, 19, 27), pal.base, 0.14)
        bg_grad = QLinearGradient(0.0, 0.0, 0.0, h)
        bg_grad.setColorAt(0.0, _rgb(base_top, 240))
        bg_grad.setColorAt(1.0, _rgb(base_bot, 244))
        p.fillPath(card_path, bg_grad)

        # Delicate Liquid Glass top sheen
        sheen = QLinearGradient(0.0, 0.0, 0.0, 56.0)
        sheen.setColorAt(0.0, QColor(255, 255, 255, 24))
        sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.fillRect(QRectF(0.0, 0.0, w, 56.0), sheen)

        p.restore()

        # Crisp subtle frosted border
        border_rgb = _blend_rgb((255, 255, 255), pal.accent, 0.28)
        border_grad = QLinearGradient(0.0, 0.0, 0.0, h)
        border_grad.setColorAt(0.0, _rgb(border_rgb, 62))
        border_grad.setColorAt(0.5, _rgb(border_rgb, 26))
        border_grad.setColorAt(1.0, _rgb(border_rgb, 34))
        p.setPen(QPen(QBrush(border_grad), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(card_path)
        p.end()


class TaskbarPlayerWindow(QWidget):
    media_updated = pyqtSignal(object)

    def __init__(self, settings: AppSettings) -> None:
        super().__init__()
        self.settings = settings
        self._hovered = False
        self._media = MediaState(has_media=False)
        self._raw_cover_pixmap: Optional[QPixmap] = None
        self._default_cover = make_default_music_icon(
            COVER_SIZE, float(self.settings.cover_radius)
        )
        self._last_thumb_bytes: Optional[bytes] = None
        self._style_applied = False
        self._menu_open = False
        self._customizer_open = False
        self._customizer: Optional[CustomizerPopup] = None
        self._last_visible_geom: Optional[TaskbarGeometry] = None
        self._last_open_ytm_ts: float = 0.0

        # Dynamic pastel palette & smooth 450ms transition state
        self._current_palette: PastelPalette = DEFAULT_PALETTE
        self._palette_from: PastelPalette = DEFAULT_PALETTE
        self._palette_to: PastelPalette = DEFAULT_PALETTE
        self._palette_progress: float = 1.0
        self._palette_start_time: float = 0.0

        # Real 3-band music-driven liquid wave state (bass, mid, high)
        self._audio_monitor = AudioLevelMonitor()
        self._audio_monitor.start()
        self._phase1: float = 0.4
        self._phase2: float = 2.1
        self._phase3: float = 4.3
        self._wave_envelope: float = 0.0
        self._bass: float = 0.0
        self._mid: float = 0.0
        self._high: float = 0.0
        self._last_anim_time: float = time.monotonic()

        self.setWindowTitle("Taskbar Media Player")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFixedSize(self.settings.width, self.settings.height)

        self._build_ui()
        self._setup_tray()
        self._apply_palette_to_children()

        # Debounced settings writer for smooth live slider dragging
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(120)
        self._save_timer.timeout.connect(self._flush_settings)

        self.media_updated.connect(self._apply_media_state)
        self._controller = MediaController(lambda s: self.media_updated.emit(s))
        self._controller.start()

        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(ANIM_INTERVAL_MS)
        self._anim_timer.timeout.connect(self._on_anim_tick)

        self._pos_timer = QTimer(self)
        self._pos_timer.setInterval(55)
        self._pos_timer.timeout.connect(self._sync_taskbar_position)
        self._pos_timer.start()

    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(6, 0, 6, 0)
        root.setSpacing(4)

        self._info_area = ClickableInfoArea(self)
        self._info_area.clicked.connect(self._open_youtube_music)
        info_layout = QHBoxLayout(self._info_area)
        info_layout.setContentsMargins(0, 0, 0, 0)
        info_layout.setSpacing(7)

        self._cover_label = QLabel(self._info_area)
        self._cover_label.setFixedSize(COVER_SIZE, COVER_SIZE)
        self._cover_label.setPixmap(self._default_cover)
        self._cover_label.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        info_layout.addWidget(self._cover_label, 0, Qt.AlignmentFlag.AlignVCenter)

        title_font, artist_font = _build_ui_fonts()

        text_box = QVBoxLayout()
        text_box.setContentsMargins(0, 0, 0, 0)
        text_box.setSpacing(0)

        self._title_label = MarqueeLabel(
            "YouTube Music",
            title_font,
            QColor(255, 255, 255, 250),
            scroll_speed=24.0,
            pause_seconds=1.2,
            gap_px=28.0,
            parent=self._info_area,
        )
        self._title_label.scroll_needed_changed.connect(self._sync_anim_timer)

        self._artist_label = MarqueeLabel(
            "Clique para abrir",
            artist_font,
            QColor(255, 255, 255, 208),
            scroll_speed=20.0,
            pause_seconds=1.2,
            gap_px=26.0,
            parent=self._info_area,
        )
        self._artist_label.scroll_needed_changed.connect(self._sync_anim_timer)

        text_box.addStretch(1)
        text_box.addWidget(self._title_label)
        text_box.addWidget(self._artist_label)
        text_box.addStretch(1)
        info_layout.addLayout(text_box, 1)

        root.addWidget(self._info_area, 1)

        # Larger, sleeker, closely grouped transport controls
        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 0, 0, 0)
        btn_row.setSpacing(0)

        self._prev_btn = VectorMediaButton("prev", self)
        self._prev_btn.setToolTip("Música anterior")
        self._prev_btn.clicked.connect(lambda: self._controller.skip_previous())

        self._play_btn = VectorMediaButton("play", self)
        self._play_btn.setToolTip("Reproduzir / Pausar")
        self._play_btn.clicked.connect(lambda: self._controller.toggle_play_pause())

        self._next_btn = VectorMediaButton("next", self)
        self._next_btn.setToolTip("Próxima música")
        self._next_btn.clicked.connect(lambda: self._controller.skip_next())

        btn_row.addWidget(self._prev_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        btn_row.addWidget(self._play_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        btn_row.addWidget(self._next_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addLayout(btn_row)

    def _setup_tray(self) -> None:
        self._tray = QSystemTrayIcon(QIcon(make_default_music_icon(32, tray=True)), self)
        self._tray.setToolTip("Player da Barra de Tarefas")
        self._tray.setContextMenu(self._build_menu())
        self._tray.show()

    def _build_menu(self) -> QMenu:
        menu = QMenu()
        menu.setStyleSheet(
            """
            QMenu {
                background-color: #1c1d24;
                color: #f3f4f8;
                border: 1px solid rgba(255, 255, 255, 30);
                border-radius: 10px;
                padding: 5px;
                font-family: "Segoe UI Variable Display", "Segoe UI Variable Text", "Segoe UI";
                font-size: 9pt;
            }
            QMenu::item {
                padding: 6px 18px 6px 12px;
                border-radius: 6px;
            }
            QMenu::item:selected {
                background-color: rgba(255, 255, 255, 24);
            }
            QMenu::item:disabled {
                color: rgba(243, 244, 248, 95);
            }
            QMenu::separator {
                height: 1px;
                background: rgba(255, 255, 255, 18);
                margin: 4px 8px;
            }
            """
        )

        open_ytm = QAction("Abrir YouTube Music", menu)
        open_ytm.triggered.connect(self._open_youtube_music)
        menu.addAction(open_ytm)
        menu.addSeparator()

        customize_label = (
            "Personalizar largura e bordas... (Travado)"
            if self.settings.layout_locked
            else "Personalizar largura e bordas..."
        )
        customize_act = QAction(customize_label, menu)
        customize_act.triggered.connect(self.open_customizer)
        menu.addAction(customize_act)

        lock_act = QAction("Travar ajustes de tamanho e bordas", menu)
        lock_act.setCheckable(True)
        lock_act.setChecked(self.settings.layout_locked)
        lock_act.triggered.connect(self.set_layout_locked)
        menu.addAction(lock_act)

        menu.addSeparator()

        side_label = (
            "Mover para o lado esquerdo"
            if self.settings.side == "right"
            else "Mover para o lado direito"
        )
        toggle_side = QAction(side_label, menu)
        toggle_side.triggered.connect(self._toggle_side)
        menu.addAction(toggle_side)

        opacity_label = (
            "Pastel fosco (mais opaco)"
            if self.settings.bg_opacity <= 110
            else "Liquid Glass (mais translúcido)"
        )
        toggle_opacity = QAction(opacity_label, menu)
        toggle_opacity.setEnabled(not self.settings.layout_locked)
        toggle_opacity.triggered.connect(self._toggle_opacity)
        menu.addAction(toggle_opacity)

        waves_act = QAction("Ondas animadas", menu)
        waves_act.setCheckable(True)
        waves_act.setChecked(self.settings.animated_waves)
        waves_act.triggered.connect(self._toggle_animated_waves)
        menu.addAction(waves_act)

        hide_idle = QAction("Ocultar quando não houver música", menu)
        hide_idle.setCheckable(True)
        hide_idle.setChecked(self.settings.hide_when_no_media)
        hide_idle.triggered.connect(self._toggle_hide_idle)
        menu.addAction(hide_idle)

        startup_act = QAction("Iniciar com o Windows", menu)
        startup_act.setCheckable(True)
        startup_act.setChecked(is_startup_enabled())
        startup_act.triggered.connect(self._toggle_startup)
        menu.addAction(startup_act)

        menu.addSeparator()
        quit_act = QAction("Sair do player da barra", menu)
        quit_act.triggered.connect(self._quit)
        menu.addAction(quit_act)
        return menu

    def _refresh_tray_menu(self) -> None:
        self._tray.setContextMenu(self._build_menu())

    def contextMenuEvent(self, event) -> None:
        self._menu_open = True
        menu = self._build_menu()
        menu.exec(event.globalPos())
        self._menu_open = False

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._style_applied:
            apply_noactivate_toolwindow(int(self.winId()))
            self._style_applied = True
        self._last_anim_time = time.monotonic()
        if self._palette_progress < 1.0:
            raw_t = min(
                1.0,
                (self._last_anim_time - self._palette_start_time) / PALETTE_TRANSITION_SECONDS,
            )
            if raw_t >= 1.0:
                self._palette_progress = 1.0
                self._current_palette = self._palette_to
                self._apply_palette_to_children()
        if self._wants_waves():
            b, m, hi = self._read_audio_bands()
            self._bass = max(self._bass, b)
            self._mid = max(self._mid, m)
            self._high = max(self._high, hi)
            self._wave_envelope = 1.0
        self._sync_anim_timer()
        self.update()

    def hideEvent(self, event) -> None:
        # Pause animation immediately while hidden so idle CPU stays at 0%
        if self._anim_timer.isActive():
            self._anim_timer.stop()
        super().hideEvent(event)

    # ------------------------------------------------------------------
    # Live appearance customization & lock protection
    # ------------------------------------------------------------------

    def _schedule_save(self) -> None:
        self._save_timer.start()

    def _flush_settings(self) -> None:
        if self._save_timer.isActive():
            self._save_timer.stop()
        self.settings.save()

    def _refresh_cover_pixmap(self) -> None:
        r = float(self.settings.cover_radius)
        self._default_cover = make_default_music_icon(COVER_SIZE, r)
        if self._raw_cover_pixmap is not None and not self._raw_cover_pixmap.isNull():
            self._cover_label.setPixmap(make_rounded_cover(self._raw_cover_pixmap, COVER_SIZE, r))
        else:
            self._cover_label.setPixmap(self._default_cover)

    def apply_appearance(
        self,
        *,
        width: Optional[int] = None,
        pill_radius: Optional[int] = None,
        cover_radius: Optional[int] = None,
        bg_opacity: Optional[int] = None,
        save_immediately: bool = False,
    ) -> bool:
        """Apply live layout/appearance updates. Refuses any mutation when layout_locked is True."""
        if self.settings.layout_locked:
            return False

        width_changed = False
        cover_changed = False

        if width is not None:
            clamped_w = max(WIDTH_MIN, min(WIDTH_MAX, int(width)))
            if clamped_w != self.settings.width:
                self.settings.width = clamped_w
                width_changed = True

        if pill_radius is not None:
            self.settings.pill_radius = max(
                PILL_RADIUS_MIN, min(PILL_RADIUS_MAX, int(pill_radius))
            )

        if cover_radius is not None:
            clamped_cr = max(COVER_RADIUS_MIN, min(COVER_RADIUS_MAX, int(cover_radius)))
            if clamped_cr != self.settings.cover_radius:
                self.settings.cover_radius = clamped_cr
                cover_changed = True

        if bg_opacity is not None:
            self.settings.bg_opacity = max(
                BG_OPACITY_MIN, min(BG_OPACITY_MAX, int(bg_opacity))
            )

        if width_changed:
            self.setFixedSize(self.settings.width, self.settings.height)
            if self.layout() is not None:
                self.layout().activate()
            self._sync_taskbar_position()
            self._sync_anim_timer()

        if cover_changed:
            self._refresh_cover_pixmap()

        self.update()
        if save_immediately:
            self._flush_settings()
        else:
            self._schedule_save()
        return True

    def reset_appearance_defaults(self) -> bool:
        """Restore default pill width, corner radii & glass opacity when unlocked."""
        if self.settings.layout_locked:
            return False
        changed = self.apply_appearance(
            width=DEFAULT_WIDTH,
            pill_radius=DEFAULT_PILL_RADIUS,
            cover_radius=DEFAULT_COVER_RADIUS,
            bg_opacity=DEFAULT_BG_OPACITY,
            save_immediately=True,
        )
        self._refresh_tray_menu()
        return changed

    def set_layout_locked(self, locked: bool) -> None:
        self.settings.layout_locked = bool(locked)
        self._flush_settings()
        self._refresh_tray_menu()
        if self._customizer is not None:
            self._customizer.sync_from_settings()

    def open_customizer(self) -> None:
        self._customizer_open = True
        self._sync_taskbar_position()

        if self._customizer is None:
            self._customizer = CustomizerPopup(self)
            self._customizer.closed.connect(self._on_customizer_closed)

        self._customizer.sync_from_settings()
        self._customizer.position_above_player()
        self._customizer.show()
        self._customizer.raise_()
        self._customizer.activateWindow()

    def _on_customizer_closed(self) -> None:
        self._flush_settings()
        self._customizer_open = False
        self._refresh_tray_menu()
        self._sync_taskbar_position()

    # ------------------------------------------------------------------
    # Dynamic palette, marquee & music-driven 3-band wave engine
    # ------------------------------------------------------------------

    def _read_audio_bands(self) -> tuple[float, float, float]:
        if hasattr(self._audio_monitor, "get_bands"):
            try:
                b, m, hi = self._audio_monitor.get_bands()
                return (
                    max(0.0, min(1.0, float(b))),
                    max(0.0, min(1.0, float(m))),
                    max(0.0, min(1.0, float(hi))),
                )
            except Exception:
                pass
        lvl = max(0.0, min(1.0, float(self._audio_monitor.get_level())))
        return (lvl, lvl * 0.78, lvl * 0.55)

    def _start_palette_transition(self, target: PastelPalette) -> None:
        if target == self._palette_to and self._palette_progress >= 1.0:
            return
        if not self.isVisible():
            self._palette_from = target
            self._palette_to = target
            self._current_palette = target
            self._palette_progress = 1.0
            self._apply_palette_to_children()
            return
        self._palette_from = self._current_palette
        self._palette_to = target
        self._palette_progress = 0.0
        self._palette_start_time = time.monotonic()
        self._sync_anim_timer()
        self.update()

    def _apply_palette_to_children(self) -> None:
        accent = self._current_palette.accent
        artist_rgb = _blend_rgb((255, 255, 255), accent, 0.16)
        self._artist_label.set_color(_rgb(artist_rgb, 210))
        self._prev_btn.set_accent(accent)
        self._play_btn.set_accent(accent)
        self._next_btn.set_accent(accent)
        if self._customizer is not None and self._customizer.isVisible():
            self._customizer._apply_theme_and_lock_styles()

    def _wants_waves(self) -> bool:
        return bool(
            self.settings.animated_waves
            and self._media.has_media
            and self._media.is_playing
        )

    def _needs_marquee(self) -> bool:
        return self._title_label.needs_scroll() or self._artist_label.needs_scroll()

    def _has_active_wave_energy(self) -> bool:
        return (
            self._wave_envelope > 0.005
            and max(self._bass, self._mid, self._high) > 0.004
        )

    def _needs_animation(self) -> bool:
        return (
            self._wants_waves()
            or self._has_active_wave_energy()
            or self._palette_progress < 1.0
            or self._needs_marquee()
        )

    def _sync_anim_timer(self) -> None:
        if self.isVisible() and self._needs_animation():
            if not self._anim_timer.isActive():
                self._last_anim_time = time.monotonic()
                self._anim_timer.start()
        else:
            if self._anim_timer.isActive():
                self._anim_timer.stop()

    @staticmethod
    def _track_band(current: float, target: float, scale: float) -> float:
        if target > current:
            k = min(1.0, 0.62 * scale)
        else:
            k = min(1.0, 0.20 * scale)
        nxt = current + (target - current) * k
        return 0.0 if (target == 0.0 and nxt < 0.004) else nxt

    def _on_anim_tick(self) -> None:
        now = time.monotonic()
        dt = max(0.005, min(0.08, now - self._last_anim_time))
        self._last_anim_time = now
        scale = dt / 0.030  # normalized to 30ms reference frame
        need_bg_repaint = False

        # 1. Smooth 450ms eased palette transition
        if self._palette_progress < 1.0:
            raw_t = min(1.0, (now - self._palette_start_time) / PALETTE_TRANSITION_SECONDS)
            eased_t = 1.0 - (1.0 - raw_t) ** 3
            self._palette_progress = raw_t
            self._current_palette = lerp_palette(self._palette_from, self._palette_to, eased_t)
            self._apply_palette_to_children()
            need_bg_repaint = True

        # 2. Marquee scrolling for overflowing title / artist
        self._title_label.advance(dt)
        self._artist_label.advance(dt)

        # 3. Tightly music-driven 3-band wave dynamics (bass, mid, high)
        wants = self._wants_waves()
        target_env = 1.0 if wants else 0.0
        env_rate = 0.22 if target_env > self._wave_envelope else 0.14
        prev_env = self._wave_envelope
        self._wave_envelope += (target_env - self._wave_envelope) * min(1.0, env_rate * scale)
        if target_env == 0.0 and self._wave_envelope < 0.005:
            self._wave_envelope = 0.0

        if wants or self._wave_envelope > 0.005:
            tb, tm, thi = self._read_audio_bands() if wants else (0.0, 0.0, 0.0)
            prev_bands = (self._bass, self._mid, self._high)

            self._bass = self._track_band(self._bass, tb, scale)
            self._mid = self._track_band(self._mid, tm, scale)
            self._high = self._track_band(self._high, thi, scale)

            peak_band = max(self._bass, self._mid, self._high)
            if peak_band > 0.004:
                self._phase1 = (self._phase1 + (0.008 + 0.145 * self._bass) * scale) % (math.tau * 100.0)
                self._phase2 = (self._phase2 + (0.010 + 0.165 * self._mid) * scale) % (math.tau * 100.0)
                self._phase3 = (self._phase3 + (0.012 + 0.210 * self._high) * scale) % (math.tau * 100.0)
                need_bg_repaint = True
            elif max(prev_bands) > 0.004 or abs(prev_env - self._wave_envelope) > 0.002:
                need_bg_repaint = True
        else:
            if self._bass > 0.0 or self._mid > 0.0 or self._high > 0.0:
                self._bass = self._mid = self._high = 0.0
                need_bg_repaint = True

        if need_bg_repaint:
            self.update()

        if not self._needs_animation():
            self._anim_timer.stop()

    # ------------------------------------------------------------------
    # Liquid Glass + Music-Driven 3-Band Organic Color Waves Painting
    # ------------------------------------------------------------------

    @staticmethod
    def _build_band_wave(
        w: float,
        h: float,
        band_energy: float,
        freq: float,
        phase: float,
        harmonic_phase: float,
        max_lift_ratio: float,
        max_amp_ratio: float,
    ) -> tuple[QPainterPath, QPainterPath]:
        """Build a silky C1 quadratic wave whose height & amplitude scale strictly with live band_energy."""
        steps = 26
        pts: list[QPointF] = []
        x_start = -6.0
        x_span = w + 12.0

        e = max(0.0, min(1.0, band_energy))
        base_y = h - 0.5 - (h * max_lift_ratio) * e
        amp = (h * max_amp_ratio) * e

        for i in range(steps + 1):
            t = i / steps
            x = x_start + t * x_span
            nx = x / max(1.0, w)

            primary = math.sin(nx * freq + phase)
            secondary = math.sin(nx * freq * 1.72 + harmonic_phase)
            lobe = (math.sin(nx * math.pi * 1.25 + phase * 0.55) ** 2) * 0.42
            y = base_y - amp * (0.64 * primary + 0.36 * secondary + lobe)
            pts.append(QPointF(x, min(h + 1.0, max(2.0, y))))

        crest = QPainterPath()
        crest.moveTo(pts[0])
        for i in range(1, len(pts) - 1):
            mid = QPointF(
                (pts[i].x() + pts[i + 1].x()) * 0.5,
                (pts[i].y() + pts[i + 1].y()) * 0.5,
            )
            crest.quadTo(pts[i], mid)
        crest.lineTo(pts[-1])

        fill = QPainterPath(crest)
        fill.lineTo(w + 6.0, h + 3.0)
        fill.lineTo(-6.0, h + 3.0)
        fill.closeSubpath()
        return fill, crest

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w = float(self.width())
        h = float(self.height())
        r = max(0.0, min(float(self.settings.pill_radius), h / 2.0))
        pal = self._current_palette

        pill_path = QPainterPath()
        pill_path.addRoundedRect(QRectF(0.0, 0.0, w, h), r, r)

        p.save()
        p.setClipPath(pill_path)

        # 1. Translucent Liquid Glass pastel base (wallpaper / TranslucentTB shines through)
        base_alpha = self.settings.bg_opacity
        alpha = min(215, base_alpha + 18) if self._hovered else base_alpha

        base_left = _blend_rgb(pal.base, pal.wave1, 0.16)
        base_right = _blend_rgb(pal.base, pal.wave2, 0.18)
        base_grad = QLinearGradient(0.0, 0.0, w, h)
        base_grad.setColorAt(0.0, _rgb(base_left, alpha))
        base_grad.setColorAt(0.55, _rgb(pal.base, alpha))
        base_grad.setColorAt(1.0, _rgb(base_right, min(225, alpha + 6)))
        p.fillPath(pill_path, base_grad)

        # 2. Delicate radial pastel glow radiating softly behind album art
        cover_glow = QRadialGradient(QPointF(19.0, h * 0.5), w * 0.42)
        cover_glow.setColorAt(0.0, _rgb(pal.wave1, 34))
        cover_glow.setColorAt(0.55, _rgb(pal.wave2, 12))
        cover_glow.setColorAt(1.0, _rgb(pal.wave2, 0))
        p.fillRect(QRectF(0.0, 0.0, w, h), cover_glow)

        # 3. Music-driven 3-band organic color waves (quiet -> calm & flat; beats -> bold jump)
        env = self._wave_envelope
        if env > 0.005:
            if self._bass > 0.008:
                b = self._bass
                w_bass, _ = self._build_band_wave(
                    w,
                    h,
                    band_energy=b,
                    freq=4.5,
                    phase=self._phase1,
                    harmonic_phase=-self._phase2 * 0.75,
                    max_lift_ratio=0.50,
                    max_amp_ratio=0.22,
                )
                gb = QLinearGradient(0.0, h * 0.10, 0.0, h)
                gb.setColorAt(0.0, _rgb(pal.wave1, int((48 + 132 * b) * env)))
                gb.setColorAt(0.65, _rgb(pal.wave1, int((24 + 68 * b) * env)))
                gb.setColorAt(1.0, _rgb(pal.wave1, int((10 + 26 * b) * env)))
                p.fillPath(w_bass, gb)

            if self._mid > 0.008:
                m = self._mid
                w_mid, _ = self._build_band_wave(
                    w,
                    h,
                    band_energy=m,
                    freq=6.8,
                    phase=-self._phase2,
                    harmonic_phase=self._phase1 * 1.12,
                    max_lift_ratio=0.44,
                    max_amp_ratio=0.20,
                )
                gm = QLinearGradient(0.0, h * 0.16, 0.0, h)
                gm.setColorAt(0.0, _rgb(pal.wave2, int((44 + 126 * m) * env)))
                gm.setColorAt(0.68, _rgb(pal.wave2, int((18 + 56 * m) * env)))
                gm.setColorAt(1.0, _rgb(pal.wave2, int((8 + 18 * m) * env)))
                p.fillPath(w_mid, gm)

            if self._high > 0.008:
                hi = self._high
                w_hi, w_hi_crest = self._build_band_wave(
                    w,
                    h,
                    band_energy=hi,
                    freq=9.2,
                    phase=self._phase3,
                    harmonic_phase=-self._phase1 * 0.68,
                    max_lift_ratio=0.38,
                    max_amp_ratio=0.17,
                )
                gh = QLinearGradient(0.0, h * 0.24, 0.0, h)
                gh.setColorAt(0.0, _rgb(pal.accent, int((34 + 104 * hi) * env)))
                gh.setColorAt(0.72, _rgb(pal.accent, int((12 + 36 * hi) * env)))
                gh.setColorAt(1.0, _rgb(pal.accent, 0))
                p.fillPath(w_hi, gh)

                crest_rgb = _blend_rgb(pal.accent, (255, 255, 255), 0.35)
                crest_pen = QPen(
                    _rgb(crest_rgb, int((28 + 102 * hi) * env)),
                    1.15,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                    Qt.PenJoinStyle.RoundJoin,
                )
                p.setPen(crest_pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(w_hi_crest)

        # 4. Liquid Glass curved dome reflection (top sheen + ultra-light bottom depth)
        dome_grad = QLinearGradient(0.0, 0.0, 0.0, h * 0.50)
        dome_grad.setColorAt(0.0, QColor(255, 255, 255, 42 if self._hovered else 32))
        dome_grad.setColorAt(0.45, QColor(255, 255, 255, 10))
        dome_grad.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.fillRect(QRectF(0.0, 0.0, w, h * 0.50), dome_grad)

        depth_grad = QLinearGradient(0.0, h * 0.72, 0.0, h)
        depth_grad.setColorAt(0.0, QColor(0, 0, 0, 0))
        depth_grad.setColorAt(1.0, QColor(0, 0, 0, 16))
        p.fillRect(QRectF(0.0, h * 0.72, w, h * 0.28), depth_grad)

        # 5. Subtle top specular reflection tinted with song's pastel accent (fades to 0 at sides — zero gray border!)
        inset = 0.65
        rim_path = QPainterPath()
        rim_r = max(1.0, r - inset)
        rim_path.addRoundedRect(
            QRectF(inset, inset, w - inset * 2.0, h - inset * 2.0),
            rim_r,
            rim_r,
        )
        sheen_rgb = _blend_rgb(pal.accent, (255, 255, 255), 0.38)
        rim_grad = QLinearGradient(0.0, 0.0, 0.0, h)
        rim_grad.setColorAt(0.0, _rgb(sheen_rgb, 56 if self._hovered else 42))
        rim_grad.setColorAt(0.26, _rgb(sheen_rgb, 14))
        rim_grad.setColorAt(0.46, _rgb(sheen_rgb, 0))
        rim_grad.setColorAt(0.84, _rgb(pal.accent, 0))
        rim_grad.setColorAt(1.0, _rgb(pal.accent, 14))
        p.setPen(QPen(QBrush(rim_grad), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(rim_path)

        p.restore()
        p.end()

    # ------------------------------------------------------------------
    # Media state & taskbar syncing
    # ------------------------------------------------------------------

    def _apply_media_state(self, state: MediaState) -> None:
        self._media = state
        if not state.has_media:
            self._title_label.setText("YouTube Music")
            self._artist_label.setText("Nenhuma música tocando")
            self._info_area.setToolTip("Clique para abrir o YouTube Music")
            self._play_btn.set_kind("play")
            if self._last_thumb_bytes is not None or self._raw_cover_pixmap is not None:
                self._raw_cover_pixmap = None
                self._last_thumb_bytes = None
                self._refresh_cover_pixmap()
                self._start_palette_transition(DEFAULT_PALETTE)
            self._sync_anim_timer()
            return

        self._title_label.setText(state.title or "Tocando agora")
        self._artist_label.setText(state.artist or "YouTube Music")
        tip = f"{state.title}\n{state.artist}" if state.artist else state.title
        self._info_area.setToolTip(f"{tip}\n\nClique para abrir o YouTube Music")
        self._play_btn.set_kind("pause" if state.is_playing else "play")

        if state.thumbnail_bytes and state.thumbnail_bytes != self._last_thumb_bytes:
            pm = QPixmap()
            if pm.loadFromData(state.thumbnail_bytes):
                self._raw_cover_pixmap = pm
                self._last_thumb_bytes = state.thumbnail_bytes
                self._refresh_cover_pixmap()
                target_pal = extract_pastel_palette(state.thumbnail_bytes)
                self._start_palette_transition(target_pal)
        elif not state.thumbnail_bytes and (
            self._last_thumb_bytes is not None or self._raw_cover_pixmap is not None
        ):
            self._raw_cover_pixmap = None
            self._last_thumb_bytes = None
            self._refresh_cover_pixmap()
            self._start_palette_transition(DEFAULT_PALETTE)

        self._sync_anim_timer()

    def _compute_anchor_rect(
        self, geom: TaskbarGeometry, preview_when_hidden: bool = False
    ) -> tuple[int, int, int, int]:
        scale = geom.scale
        phys_w = int(round(self.settings.width * scale))
        phys_h = int(round(self.settings.height * scale))
        margin = int(round(self.settings.offset_x * scale))

        if geom.visible:
            tray_h = max(phys_h, geom.tray_rect.bottom - geom.tray_rect.top)
            phys_y = geom.tray_rect.top + (tray_h - phys_h) // 2
        elif preview_when_hidden:
            fallback_tray_h = max(phys_h, int(round(48 * scale)))
            tray_top = geom.monitor_rect.bottom - fallback_tray_h
            phys_y = tray_top + (fallback_tray_h - phys_h) // 2
        else:
            tray_h = max(phys_h, geom.tray_rect.bottom - geom.tray_rect.top)
            phys_y = geom.tray_rect.top + (tray_h - phys_h) // 2

        mon_left = geom.monitor_rect.left
        mon_right = geom.monitor_rect.right
        if self.settings.side == "left":
            phys_x = geom.tray_rect.left + margin
        else:
            notify_left = geom.notify_rect.left
            if notify_left <= mon_left or notify_left > mon_right:
                notify_left = mon_right - int(round(220 * scale))
            phys_x = notify_left - phys_w - margin
            min_x = geom.tray_rect.left + margin
            if phys_x < min_x:
                phys_x = min_x

        # Keep safely inside monitor bounds
        phys_x = max(mon_left + margin, min(phys_x, mon_right - phys_w - margin))
        return phys_x, phys_y, phys_w, phys_h

    def _sync_taskbar_position(self) -> None:
        if self._menu_open:
            return
        geom = get_taskbar_geometry()
        if geom is not None and geom.visible:
            self._last_visible_geom = geom

        # While customizer popup is open, keep the pill pinned visibly in its normal taskbar spot
        # so the user can watch live width/corner changes even when Windows taskbar is auto-hidden!
        if self._customizer_open:
            ref_geom = geom if (geom is not None and geom.visible) else (self._last_visible_geom or geom)
            if ref_geom is not None:
                phys_x, phys_y, phys_w, phys_h = self._compute_anchor_rect(
                    ref_geom, preview_when_hidden=True
                )
                if not self.isVisible():
                    self.show()
                    apply_noactivate_toolwindow(int(self.winId()))
                move_window_topmost_physical(int(self.winId()), phys_x, phys_y, phys_w, phys_h)
            elif not self.isVisible():
                self.show()
            return

        should_show = (
            geom is not None
            and geom.visible
            and (self._media.has_media or not self.settings.hide_when_no_media)
        )

        if not should_show:
            if self.isVisible():
                self.hide()
            return

        assert geom is not None
        phys_x, phys_y, phys_w, phys_h = self._compute_anchor_rect(geom)

        if not self.isVisible():
            self.show()
            apply_noactivate_toolwindow(int(self.winId()))
            try:
                (APP_DIR / "last_geom.log").write_text(
                    f"visible={geom.visible} autohide={geom.is_autohide} scale={geom.scale}\n"
                    f"tray=({geom.tray_rect.left},{geom.tray_rect.top},{geom.tray_rect.right},{geom.tray_rect.bottom})\n"
                    f"notify=({geom.notify_rect.left},{geom.notify_rect.top},{geom.notify_rect.right},{geom.notify_rect.bottom})\n"
                    f"widget=({phys_x},{phys_y},{phys_w},{phys_h})\n",
                    encoding="utf-8",
                )
            except Exception:
                pass

        move_window_topmost_physical(int(self.winId()), phys_x, phys_y, phys_w, phys_h)

    # ------------------------------------------------------------------
    # Actions & settings toggles
    # ------------------------------------------------------------------

    def _open_youtube_music(self) -> None:
        now = time.monotonic()
        if now - self._last_open_ytm_ts < 0.35:
            return
        self._last_open_ytm_ts = now

        exe = get_youtube_music_exe()
        if exe is None:
            return
        shortcut = get_default_youtube_music_shortcut()

        def _worker() -> None:
            result = open_or_focus_app(exe, shortcut)
            try:
                (APP_DIR / "last_open_ytm.log").write_text(
                    f"ts={time.strftime('%H:%M:%S')} result={result}\n",
                    encoding="utf-8",
                )
            except Exception:
                pass

        threading.Thread(
            target=_worker,
            name="OpenYouTubeMusic",
            daemon=True,
        ).start()

    def _toggle_side(self) -> None:
        self.settings.side = "left" if self.settings.side == "right" else "right"
        self._flush_settings()
        self._refresh_tray_menu()
        self._sync_taskbar_position()

    def _toggle_opacity(self) -> None:
        if self.settings.layout_locked:
            return
        target_op = 142 if self.settings.bg_opacity <= 110 else DEFAULT_BG_OPACITY
        self.apply_appearance(bg_opacity=target_op, save_immediately=True)
        self._refresh_tray_menu()
        if self._customizer is not None:
            self._customizer.sync_from_settings()

    def _toggle_animated_waves(self, checked: bool) -> None:
        self.settings.animated_waves = checked
        self._flush_settings()
        self._refresh_tray_menu()
        self._sync_anim_timer()
        self.update()

    def _toggle_hide_idle(self, checked: bool) -> None:
        self.settings.hide_when_no_media = checked
        self._flush_settings()
        self._refresh_tray_menu()
        self._sync_taskbar_position()

    def _toggle_startup(self, checked: bool) -> None:
        self.settings.start_with_windows = checked
        set_startup_enabled(checked)
        self._flush_settings()
        self._refresh_tray_menu()

    def _quit(self) -> None:
        if self._save_timer.isActive():
            self._flush_settings()
        if self._customizer is not None:
            self._customizer.close()
        self._anim_timer.stop()
        self._pos_timer.stop()
        self._audio_monitor.stop()
        self._controller.stop()
        self._tray.hide()
        QApplication.quit()


def main() -> int:
    mutex = acquire_single_instance_mutex()
    if mutex is None:
        return 0

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    settings = AppSettings.load()
    settings.save()
    if settings.start_with_windows and not is_startup_enabled():
        set_startup_enabled(True)

    window = TaskbarPlayerWindow(settings)
    window._sync_taskbar_position()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
