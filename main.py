from __future__ import annotations

import html
import sys
import threading
import time
from types import SimpleNamespace
from typing import Callable, Optional

from PyQt6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QCursor,
    QFont,
    QFontMetricsF,
    QIcon,
    QKeyEvent,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PyQt6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSlider,
    QSystemTrayIcon,
    QWidget,
)

from audio_pulse import AudioLevelMonitor
from config import (
    APP_DIR,
    COVER_RADIUS_MAX,
    COVER_RADIUS_MIN,
    DEFAULT_COVER_RADIUS,
    DEFAULT_WIDTH,
    WIDTH_MAX,
    WIDTH_MIN,
    AppSettings,
    get_youtube_music_exe,
    read_taskbar_theme,
)
from launcher import youtube_music_open
from media_controller import MediaController, MediaState
from taskbar_host import TaskbarHost, TaskbarSlot
from win_taskbar import (
    acquire_single_instance_mutex,
    ask_running_player_to_show,
    get_default_youtube_music_shortcut,
    open_or_focus_app,
    take_show_request,
)

ANIM_INTERVAL_MS = 33
MIN_WIDTH = 44  # cover only: the width of one taskbar app button
MIN_TEXT_WIDTH = 56
COVER_SIZE = 28
COVER_X = (MIN_WIDTH - COVER_SIZE) // 2
BUTTON_W, BUTTON_H = 28, 32
FLYOUT_MARGIN = 12
EDGE = 6  # buttons to the window's right edge
GAP = 4

PLAY, PAUSE, PREVIOUS, NEXT, NOTE = "\ue768", "\ue769", "\ue892", "\ue893", "\uec4f"

# Windows 11 (Fluent) colors as #AARRGGBB, valid for QColor and for style sheets.
# The dark ones match pixels sampled from the real taskbar.
DARK = dict(
    text="#ffffffff", text2="#c5ffffff", disabled="#5dffffff",
    fill="#0fffffff", hover="#15ffffff", pressed="#0affffff",
    border="#07ffffff", border_top="#12ffffff",
    idle="#8bffffff", flyout="#ff2c2c2c", knob="#ff454545",
)
LIGHT = dict(
    text="#e4000000", text2="#9e000000", disabled="#5c000000",
    fill="#b3ffffff", hover="#0a000000", pressed="#06000000",
    border="#0f000000", border_top="#0f000000",
    idle="#72000000", flyout="#fff9f9f9", knob="#ffffffff",
)


def ui_font(px: int, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    # Like the clock: Windows uses the "Small" cut of the font at 12 px, "Text" above that
    cut = "Small" if px <= 12 else "Text"
    font = QFont([f"Segoe UI Variable {cut}", "Segoe UI"])
    font.setPixelSize(px)
    font.setWeight(weight)
    font.setHintingPreference(QFont.HintingPreference.PreferVerticalHinting)
    return font


def icon_font(px: int) -> QFont:
    font = QFont(["Segoe Fluent Icons", "Segoe MDL2 Assets"])
    font.setPixelSize(px)
    return font


def flyout_css(t: SimpleNamespace) -> str:
    return f"""
        QLabel {{ color: {t.text}; }}
        QPushButton {{
            color: {t.text}; background: {t.fill};
            border: 1px solid {t.border_top}; border-radius: 4px; padding: 5px 11px;
        }}
        QPushButton:hover {{ background: {t.hover}; }}
        QPushButton:pressed {{ background: {t.pressed}; color: {t.text2}; }}
        QPushButton:focus {{ border-color: {t.text2}; }}
        QPushButton:disabled {{ color: {t.disabled}; }}
        QSlider {{ height: 22px; }}
        QSlider::groove:horizontal {{ height: 4px; border-radius: 2px; background: {t.idle}; }}
        QSlider::sub-page:horizontal {{ border-radius: 2px; background: {t.accent}; }}
        QSlider::handle:horizontal {{
            width: 16px; margin: -7px 0; border: 1px solid {t.disabled}; border-radius: 9px;
            background: qradialgradient(cx:.5, cy:.5, radius:.5, fx:.5, fy:.5,
                stop:.55 {t.accent}, stop:.65 {t.knob});
        }}
        QSlider::groove:horizontal:disabled, QSlider::sub-page:horizontal:disabled {{
            background: {t.disabled};
        }}
        QSlider::handle:horizontal:disabled {{ background: {t.knob}; }}
        QMenu {{
            color: {t.text}; background: {t.flyout};
            border: 1px solid {t.border_top}; border-radius: 8px; padding: 4px;
        }}
        QMenu::item {{ padding: 7px 16px 7px 12px; border-radius: 4px; }}
        QMenu::indicator {{ left: 8px; }}
        QMenu::item:selected {{ background: {t.hover}; }}
        QMenu::separator {{ height: 1px; margin: 4px 0; background: {t.border_top}; }}
    """


class MarqueeLabel(QWidget):
    """One line of text that fades out where it overflows, and scrolls only when advanced."""

    SPEED = 24.0
    PAUSE_SECONDS = 0.8
    LOOP_GAP = 28.0

    def __init__(self, color_role: str, parent: QWidget) -> None:
        super().__init__(parent)
        self._color_role = color_role
        self._text = ""
        self._text_width = 0.0
        self._offset = 0.0
        self._pause = self.PAUSE_SECONDS
        self.setFont(ui_font(12))
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def setText(self, text: str) -> None:
        if text != self._text:
            self._text = text
            self._text_width = QFontMetricsF(self.font()).horizontalAdvance(text)
            self.setAccessibleName(text)
            self.rewind()

    def overflows(self) -> bool:
        return self._text_width > self.width()

    def rewind(self) -> None:
        self._offset = 0.0
        self._pause = self.PAUSE_SECONDS
        self.update()

    def advance(self, dt: float) -> None:
        if not self.overflows():
            return
        if self._pause > 0.0:
            self._pause -= dt
            return
        self._offset += self.SPEED * dt
        if self._offset >= self._text_width + self.LOOP_GAP:
            self.rewind()
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        w = float(self.width())
        fm = QFontMetricsF(self.font())
        y = round((self.height() + fm.ascent() - fm.descent()) / 2)
        color = QColor(getattr(self.parentWidget().theme, self._color_role))
        if not self.overflows():
            p.setPen(color)
            p.drawText(QPointF(0.0, y), self._text)
            return

        clear = QColor(color)
        clear.setAlpha(0)
        fade = QLinearGradient(0.0, 0.0, w, 0.0)
        fade.setColorAt(0.0, clear if self._offset else color)
        fade.setColorAt(min(0.5, 8.0 / w), color)
        fade.setColorAt(max(0.5, 1.0 - 16.0 / w), color)
        fade.setColorAt(1.0, clear)
        p.setPen(QPen(QBrush(fade), 1.0))
        p.drawText(QPointF(-self._offset, y), self._text)
        if self._offset:
            p.drawText(QPointF(self._text_width + self.LOOP_GAP - self._offset, y), self._text)


class GlyphButton(QAbstractButton):
    """Transport button drawn like the tray's own icon buttons."""

    def __init__(
        self, glyph: str, name: str, on_click: Callable[[], None], parent: QWidget
    ) -> None:
        super().__init__(parent)
        self.resize(BUTTON_W, BUTTON_H)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.clicked.connect(lambda: on_click())
        self.set_glyph(glyph, name)

    def set_glyph(self, glyph: str, name: str) -> None:
        self._glyph = glyph
        self.setToolTip(name)
        self.setAccessibleName(name)
        self.update()

    def paintEvent(self, event) -> None:
        t = self.parentWidget().theme
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self.isDown() or self.underMouse():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t.pressed if self.isDown() else t.hover))
            p.drawRoundedRect(QRectF(self.rect()), 4.0, 4.0)
        p.setPen(QColor(t.text2 if self.isDown() else t.text))
        p.setFont(icon_font(16))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._glyph)


class CustomizerPopup(QWidget):
    """Small Windows 11 style flyout with the size settings."""

    closed = pyqtSignal()

    def __init__(self, player: "TaskbarPlayerWindow") -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus,  # the focus is what keeps the taskbar open
        )
        self._player = player
        self.setWindowTitle("Personalizar player")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFont(ui_font(14))
        self.setFixedWidth(340)

        grid = QGridLayout(self)
        grid.setContentsMargins(16, 14, 16, 16)
        grid.setVerticalSpacing(6)
        title = QLabel("Personalizar player")
        title.setFont(ui_font(14, QFont.Weight.DemiBold))
        grid.addWidget(title, 0, 0, 1, 2)

        self._rows: dict[str, tuple[QSlider, QLabel]] = {}
        for key, label, lo, hi in (
            ("width", "Largura", WIDTH_MIN, WIDTH_MAX),
            ("cover_radius", "Cantos da capa", COVER_RADIUS_MIN, COVER_RADIUS_MAX),
        ):
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(lo, hi)
            slider.setAccessibleName(label)
            slider.valueChanged.connect(lambda value, key=key: self._on_slider(key, value))
            readout = QLabel()
            row = grid.rowCount()
            grid.setRowMinimumHeight(row, 28)
            grid.addWidget(QLabel(label), row, 0, Qt.AlignmentFlag.AlignBottom)
            grid.addWidget(
                readout, row, 1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom
            )
            grid.addWidget(slider, row + 1, 0, 1, 2)
            self._rows[key] = (slider, readout)

        self._lock_btn = QPushButton()
        self._lock_btn.clicked.connect(
            lambda: player.set_layout_locked(not player.settings.layout_locked)
        )
        self._reset_btn = QPushButton("Restaurar padrão")
        self._reset_btn.clicked.connect(self._on_reset)
        close_btn = QPushButton("Fechar")
        close_btn.clicked.connect(self.close)
        footer = QHBoxLayout()
        footer.setContentsMargins(0, 10, 0, 0)
        for button in (self._lock_btn, self._reset_btn, close_btn):
            footer.addWidget(button)
        grid.addLayout(footer, grid.rowCount(), 0, 1, 2)
        self.sync()

    def sync(self) -> None:
        settings = self._player.settings
        self.setStyleSheet(flyout_css(self._player.theme))
        for key, (slider, readout) in self._rows.items():
            value = getattr(settings, key)
            slider.blockSignals(True)
            slider.setValue(value)
            slider.blockSignals(False)
            slider.setEnabled(not settings.layout_locked)
            readout.setText(f"{value} px")
        self._lock_btn.setText("Destravar" if settings.layout_locked else "Travar")
        self._reset_btn.setEnabled(not settings.layout_locked)

    def _on_slider(self, key: str, value: int) -> None:
        self._player.apply_appearance(**{key: value})
        self._rows[key][1].setText(f"{value} px")

    def _on_reset(self) -> None:
        self._player.apply_appearance(width=DEFAULT_WIDTH, cover_radius=DEFAULT_COVER_RADIUS)
        self.sync()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(QColor(self._player.theme.border_top))
        p.setBrush(QColor(self._player.theme.flyout))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)

    def closeEvent(self, event) -> None:
        self.closed.emit()
        super().closeEvent(event)


class TaskbarPlayerWindow(QWidget):
    media_updated = pyqtSignal(object)
    open_finished = pyqtSignal()

    def __init__(self, settings: AppSettings) -> None:
        super().__init__()
        self.settings = settings
        self.theme = SimpleNamespace()
        self._theme_source: Optional[tuple[bool, str]] = None
        self._hovered = False
        self._opening = False
        self._media = MediaState(has_media=False)
        self._thumb_bytes: Optional[bytes] = None
        self._cover_source = QPixmap()
        self._cover_scaled: Optional[QPixmap] = None
        self._indicator_w = 0.0
        self._last_anim_time = time.monotonic()
        self._menu: Optional[QMenu] = None
        self._customizer: Optional[CustomizerPopup] = None
        self._was_held = False
        self._has_slot = False
        self._on_screen = False
        self._closed = False  # only the tray icon is left
        self._youtube_was_open = False
        self.relaunch = False

        self._audio_monitor = AudioLevelMonitor()
        self._audio_monitor.start()

        self.setWindowTitle("Taskbar Media Player")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(ANIM_INTERVAL_MS)
        self._anim_timer.timeout.connect(self._on_anim_tick)

        # Debounced settings writer for smooth live slider dragging
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(120)
        self._save_timer.timeout.connect(self._flush_settings)

        # Opening usually takes a few ms: only a slow start deserves a message
        self._opening_timer = QTimer(self)
        self._opening_timer.setSingleShot(True)
        self._opening_timer.setInterval(200)
        self._opening_timer.timeout.connect(lambda: self.set_opening(True))
        self.open_finished.connect(self._on_open_finished)

        self._build_ui()
        self._tray = QSystemTrayIcon(self)
        self._tray.setToolTip("Player da Barra de Tarefas")
        self._tray.activated.connect(self._on_tray_activated)
        self._refresh_theme()
        self._tray.show()
        self._refresh_text()
        self.setMinimumWidth(MIN_WIDTH)
        self.resize(self.settings.width, 48)

        self.media_updated.connect(self._apply_media_state)
        self._controller = MediaController(lambda s: self.media_updated.emit(s))
        self._controller.start()

        self._flyout_timer = QTimer(self)
        self._flyout_timer.setInterval(100)
        self._flyout_timer.timeout.connect(self._watch_flyouts)

        self._theme_timer = QTimer(self)
        self._theme_timer.setInterval(2000)
        self._theme_timer.timeout.connect(self._refresh_theme)
        self._theme_timer.start()

        self._reopen_timer = QTimer(self)
        self._reopen_timer.setInterval(1000)
        self._reopen_timer.timeout.connect(self._watch_reopen)

        self._host = TaskbarHost(self, settings.side, settings.width, MIN_WIDTH)
        self._host.slot_changed.connect(self._on_slot_changed)
        self._host.on_screen_changed.connect(self._on_screen_changed)
        self._host.lost.connect(self._on_taskbar_lost)
        for button in (self._prev_btn, self._play_btn, self._next_btn):
            button.released.connect(self._host.release)
        self._host.start()

    def _build_ui(self) -> None:
        # Covers the whole window; paintEvent draws its looks, the rest sits on top of it.
        self._info_btn = QPushButton(self)
        self._info_btn.setStyleSheet("QPushButton { background: transparent; border: none; }")
        self._info_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._info_btn.setAccessibleName("Abrir YouTube Music")
        self._info_btn.pressed.connect(self.update)
        self._info_btn.released.connect(self.update)
        self._info_btn.clicked.connect(self._open_youtube_music)

        self._title_label = MarqueeLabel("text", self)
        self._artist_label = MarqueeLabel("text2", self)
        self._prev_btn = GlyphButton(
            PREVIOUS, "Música anterior", lambda: self._controller.skip_previous(), self
        )
        self._play_btn = GlyphButton(
            PLAY, "Reproduzir", lambda: self._controller.toggle_play_pause(), self
        )
        self._next_btn = GlyphButton(
            NEXT, "Próxima música", lambda: self._controller.skip_next(), self
        )

    def _arrange(self) -> None:
        """Fit the width: shrink the text, drop previous/next, drop the text, drop play."""
        w, mid = self.width(), self.height() // 2
        free = w - MIN_WIDTH - GAP - EDGE
        buttons = 3 if self._media.has_media else 0
        if buttons and free - 3 * BUTTON_W < MIN_TEXT_WIDTH:
            buttons = 1
        text_w = free - buttons * BUTTON_W
        show_text = text_w >= MIN_TEXT_WIDTH
        show_play = buttons > 0 and free + GAP >= BUTTON_W

        self._info_btn.setGeometry(self.rect())
        for label, y in ((self._title_label, mid - 16), (self._artist_label, mid)):
            label.setVisible(show_text)
            label.setGeometry(MIN_WIDTH, y, max(0, text_w), 16)
        for i, button in enumerate((self._next_btn, self._play_btn, self._prev_btn)):
            slot = i if buttons == 3 else 0
            button.move(w - EDGE - (slot + 1) * BUTTON_W, mid - BUTTON_H // 2)
            button.setVisible(show_play if button is self._play_btn else buttons == 3)
        self._cover_x = COVER_X if show_text or show_play else (w - COVER_SIZE) / 2
        self._sync_anim_timer()
        self.update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._arrange()

    def _refresh_theme(self) -> None:
        source = read_taskbar_theme()
        if source == self._theme_source:
            return
        self._theme_source = source
        light, accent = source
        self.theme = SimpleNamespace(**(LIGHT if light else DARK), accent=accent)

        icon = QPixmap(32, 32)
        icon.fill(Qt.GlobalColor.transparent)
        p = QPainter(icon)
        p.setFont(icon_font(32))
        p.setPen(QColor(self.theme.text))
        p.drawText(icon.rect(), Qt.AlignmentFlag.AlignCenter, NOTE)
        p.end()
        self._tray.setIcon(QIcon(icon))
        if self._customizer is not None:
            self._customizer.sync()
        self.update()

    def _build_menu(self) -> QMenu:
        menu = QMenu()
        # Without these the corners outside the border radius are painted black
        menu.setWindowFlags(
            menu.windowFlags()
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint
            | Qt.WindowType.WindowDoesNotAcceptFocus  # the taskbar must stay the active window
        )
        menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        menu.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        menu.setFont(ui_font(14))
        menu.setStyleSheet(flyout_css(self.theme))

        def add(label: str, slot: Callable, checked: Optional[bool] = None) -> None:
            action = QAction(label, menu)
            if checked is not None:
                action.setCheckable(True)
                action.setChecked(checked)
            action.triggered.connect(slot)
            menu.addAction(action)

        s = self.settings
        if self._closed:
            add("Mostrar player", self._reopen)
        add("Abrir YouTube Music", self._open_youtube_music)
        menu.addSeparator()
        add("Personalizar…", self.open_customizer)
        add("Travar ajustes", self.set_layout_locked, s.layout_locked)
        add(
            f"Mover para o lado {'esquerdo' if s.side == 'right' else 'direito'}",
            self._toggle_side,
        )
        menu.addSeparator()
        add("Animar com a música", self._toggle_animated_waves, s.animated_waves)
        add("Ocultar quando não houver música", self._toggle_hide_idle, s.hide_when_no_media)
        menu.addSeparator()
        if self._closed:
            add("Sair", self._quit)
        else:
            add("Fechar", self._close_to_tray)
        return menu

    # ------------------------------------------------------------------
    # Flyouts: menu and settings panel
    # ------------------------------------------------------------------

    def contextMenuEvent(self, event) -> None:
        self._show_menu(event.globalPos().x())

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Context:
            self._show_menu(QCursor.pos().x())
        elif reason == QSystemTrayIcon.ActivationReason.Trigger:
            self._reopen()

    def _show_menu(self, x: int) -> None:
        self._menu = self._build_menu()
        self._host.adopt(self._menu)
        self._menu.popup(self._above_taskbar(self._menu.sizeHint(), x))
        self._hold_taskbar()

    def open_customizer(self) -> None:
        if self._customizer is None:
            self._customizer = CustomizerPopup(self)
            self._customizer.closed.connect(self._flush_settings)
            self._host.adopt(self._customizer)
        panel = self._customizer
        panel.sync()
        panel.adjustSize()
        right = self.mapToGlobal(QPoint(self.width(), 0)).x()
        panel.move(self._above_taskbar(panel.size(), right - panel.width()))
        panel.show()
        panel.raise_()
        self._hold_taskbar()

    def _above_taskbar(self, size: QSize, x: int) -> QPoint:
        # From the screen edge, not from our own position: the taskbar may still be sliding
        screen = QApplication.primaryScreen().geometry()
        area = screen.adjusted(FLYOUT_MARGIN, 0, -FLYOUT_MARGIN, -self.height() - FLYOUT_MARGIN)
        return QPoint(
            max(area.left(), min(x, area.right() + 1 - size.width())),
            area.bottom() + 1 - size.height(),
        )

    def _hold_taskbar(self) -> None:
        """Call it after showing a flyout: Qt makes it the active window, whatever its flags say."""
        self._was_held = False
        self._host.hold()
        self._flyout_timer.start()

    def _watch_flyouts(self) -> None:
        """Like the native ones, close when another window becomes active; then let the taskbar go."""
        flyouts = [f for f in (self._menu, self._customizer) if f is not None and f.isVisible()]
        if not flyouts:
            self._flyout_timer.stop()
            self._host.release()
        elif self._host.held():
            self._was_held = True
        elif self._was_held:
            for flyout in flyouts:
                flyout.close()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        # The panel never has the focus, so its Esc arrives here
        if event.key() == Qt.Key.Key_Escape and self._customizer is not None:
            self._customizer.close()
            return
        super().keyPressEvent(event)

    def enterEvent(self, event) -> None:
        self._hovered = True
        self._sync_anim_timer()
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self._title_label.rewind()
        self._artist_label.rewind()
        self.update()
        super().leaveEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_anim_timer()

    def hideEvent(self, event) -> None:
        # Pause animation immediately while hidden so idle CPU stays at 0%
        self._anim_timer.stop()
        self._hovered = False
        super().hideEvent(event)

    # ------------------------------------------------------------------
    # Live appearance customization & lock protection
    # ------------------------------------------------------------------

    def _flush_settings(self) -> None:
        self._save_timer.stop()
        self.settings.save()

    def apply_appearance(self, **changes: int) -> None:
        """Apply width / cover_radius live. Does nothing while the layout is locked."""
        if self.settings.layout_locked:
            return
        for key, value in changes.items():
            setattr(self.settings, key, value)
        self.settings.clamp()
        if "width" in changes:
            self._host.configure(self.settings.side, self.settings.width)
        self.update()
        self._save_timer.start()

    def set_layout_locked(self, locked: bool) -> None:
        self.settings.layout_locked = bool(locked)
        self._flush_settings()
        if self._customizer is not None:
            self._customizer.sync()

    # ------------------------------------------------------------------
    # Animation: running indicator and hovered marquee
    # ------------------------------------------------------------------

    def _breathes(self) -> bool:
        return self.settings.animated_waves and self._media.has_media and self._media.is_playing

    def _indicator_target(self) -> float:
        """The taskbar's own widths, 16 px active and 6 px just running, unless it pulses."""
        if not self._media.has_media:
            return 0.0
        if not self._media.is_playing:
            return 6.0
        if not self._breathes():
            return 16.0
        bass, mid, _high = self._audio_monitor.get_bands()
        return 8.0 + (COVER_SIZE - 8.0) * max(bass, mid)

    def _needs_animation(self) -> bool:
        return (
            self._breathes()
            or self._indicator_w != self._indicator_target()
            or (
                self._hovered
                and (self._title_label.overflows() or self._artist_label.overflows())
            )
        )

    def _sync_anim_timer(self) -> None:
        if not (self._on_screen and self.isVisible() and self._needs_animation()):
            self._anim_timer.stop()
        elif not self._anim_timer.isActive():
            self._last_anim_time = time.monotonic()
            self._anim_timer.start()

    def _on_anim_tick(self) -> None:
        now = time.monotonic()
        dt = min(0.08, now - self._last_anim_time)
        self._last_anim_time = now

        target = self._indicator_target()
        width = self._indicator_w + (target - self._indicator_w) * min(1.0, 20.0 * dt)
        if abs(target - width) < 0.1:
            width = target
        if width != self._indicator_w:
            self._indicator_w = width
            self.update(QRect(0, self.height() - 9, MIN_WIDTH, 5))

        if self._hovered:
            self._title_label.advance(dt)
            self._artist_label.advance(dt)
        self._sync_anim_timer()

    # ------------------------------------------------------------------
    # Painting
    # ------------------------------------------------------------------

    def paintEvent(self, event) -> None:
        t = self.theme
        w, h = self.width(), self.height()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        # Windows sends clicks on fully transparent pixels to the window below
        p.fillRect(self.rect(), QColor(0, 0, 0, 1))

        if self._hovered:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t.pressed if self._info_btn.isDown() else t.fill))
            p.drawRoundedRect(QRectF(2, 4, w - 4, h - 8), 4, 4)
            edge = QLinearGradient(0, 4.5, 0, 6)
            edge.setColorAt(0, QColor(t.border_top))
            edge.setColorAt(1, QColor(t.border))
            p.setPen(QPen(QBrush(edge), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(2.5, 4.5, w - 5, h - 9), 3.5, 3.5)

        self._paint_cover(p)

        if self._indicator_w:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t.accent if self._media.is_playing else t.idle))
            x = self._cover_x + (COVER_SIZE - self._indicator_w) / 2
            p.drawRoundedRect(QRectF(x, h - 8, self._indicator_w, 3), 1.5, 1.5)

    def _paint_cover(self, p: QPainter) -> None:
        dpr = self.devicePixelRatioF()
        # On whole device pixels, or the cover gets blurry at 125%
        rect = QRectF(
            round(self._cover_x * dpr) / dpr,
            round((self.height() - COVER_SIZE) / 2 * dpr) / dpr,
            COVER_SIZE,
            COVER_SIZE,
        )
        path = QPainterPath()
        path.addRoundedRect(rect, self.settings.cover_radius, self.settings.cover_radius)
        if self._cover_source.isNull():
            p.fillPath(path, QColor(self.theme.hover))
            p.setFont(icon_font(16))
            p.setPen(QColor(self.theme.text))
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, NOTE)
            return

        if self._cover_scaled is None or self._cover_scaled.devicePixelRatio() != dpr:
            side = round(COVER_SIZE * dpr)
            scaled = self._cover_source.scaled(
                side,
                side,
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            scaled = scaled.copy(
                (scaled.width() - side) // 2, (scaled.height() - side) // 2, side, side
            )
            scaled.setDevicePixelRatio(dpr)
            self._cover_scaled = scaled
        p.save()
        p.setClipPath(path)
        p.drawPixmap(rect.topLeft(), self._cover_scaled)
        p.restore()

    # ------------------------------------------------------------------
    # Media state & taskbar syncing
    # ------------------------------------------------------------------

    def _apply_media_state(self, state: MediaState) -> None:
        self._media = state
        if state.thumbnail_bytes != self._thumb_bytes:
            self._thumb_bytes = state.thumbnail_bytes
            self._cover_source = QPixmap()
            self._cover_source.loadFromData(state.thumbnail_bytes or b"")
            self._cover_scaled = None
        if state.is_playing:
            self._play_btn.set_glyph(PAUSE, "Pausar")
        else:
            self._play_btn.set_glyph(PLAY, "Reproduzir")
        self._refresh_text()
        self._arrange()
        self._sync_visibility()

    def _refresh_text(self) -> None:
        title, artist = "YouTube Music", "Nenhuma música tocando"
        tip = "Clique para abrir o YouTube Music"
        if self._media.has_media:
            title = self._media.title or "Tocando agora"
            artist = self._media.artist or "YouTube Music"
            tip = f"{title}\n{artist}\n\n{tip}"
        self._title_label.setText(title)
        self._artist_label.setText("Abrindo YouTube Music…" if self._opening else artist)
        # Escaped: a song title comes from any web page, and tooltips render HTML
        self._info_btn.setToolTip(f"<p style='white-space:pre'>{html.escape(tip)}</p>")

    def set_opening(self, opening: bool) -> None:
        self._opening = opening
        self._refresh_text()
        self._sync_anim_timer()

    # ------------------------------------------------------------------
    # Place in the taskbar
    # ------------------------------------------------------------------

    def _on_slot_changed(self, slot: Optional[TaskbarSlot]) -> None:
        self._has_slot = slot is not None
        self._sync_visibility()

    def _on_screen_changed(self, on_screen: bool) -> None:
        self._on_screen = on_screen
        self._sync_anim_timer()

    def _sync_visibility(self) -> None:
        self.setVisible(
            self._has_slot
            and not self._closed
            and (self._media.has_media or not self.settings.hide_when_no_media)
        )

    def _on_taskbar_lost(self) -> None:
        # Explorer restarted and took our window with it: the launcher starts a new process
        self.relaunch = True
        self._quit()

    # ------------------------------------------------------------------
    # Actions & settings toggles
    # ------------------------------------------------------------------

    def _open_youtube_music(self) -> None:
        exe = get_youtube_music_exe()
        if exe is None:
            return
        shortcut = get_default_youtube_music_shortcut()

        def _worker() -> None:
            result = "error"
            try:
                result = open_or_focus_app(exe, shortcut)
            finally:
                if result != "already_opening":
                    self.open_finished.emit()
            try:
                (APP_DIR / "last_open_ytm.log").write_text(
                    f"ts={time.strftime('%H:%M:%S')} result={result}\n",
                    encoding="utf-8",
                )
            except OSError:
                pass

        if not self._opening and not self._opening_timer.isActive():
            self._opening_timer.start()
            threading.Thread(target=_worker, name="OpenYouTubeMusic", daemon=True).start()

    def _on_open_finished(self) -> None:
        self._opening_timer.stop()
        self.set_opening(False)

    def _toggle_side(self) -> None:
        self.settings.side = "left" if self.settings.side == "right" else "right"
        self._flush_settings()
        self._host.configure(self.settings.side, self.settings.width)

    def _toggle_animated_waves(self, checked: bool) -> None:
        self.settings.animated_waves = checked
        self._flush_settings()
        self._sync_anim_timer()

    def _toggle_hide_idle(self, checked: bool) -> None:
        self.settings.hide_when_no_media = checked
        self._flush_settings()
        self._sync_visibility()

    def _close_to_tray(self) -> None:
        if self._customizer is not None:
            self._customizer.close()
        self._closed = True
        self._youtube_was_open = youtube_music_open()
        take_show_request()  # one made while the player was open must not bring it back now
        self._reopen_timer.start()
        self._sync_visibility()

    def _reopen(self) -> None:
        self._closed = False
        self._reopen_timer.stop()
        self._sync_visibility()

    def _watch_reopen(self) -> None:
        """Come back when YouTube Music opens or the player is started again."""
        was_open, self._youtube_was_open = self._youtube_was_open, youtube_music_open()
        if take_show_request() or (self._youtube_was_open and not was_open):
            self._reopen()

    def _quit(self) -> None:
        if self._save_timer.isActive():
            self._flush_settings()
        if self._customizer is not None:
            self._customizer.close()
        self._flyout_timer.stop()
        self._reopen_timer.stop()
        self._anim_timer.stop()
        self._has_slot = False
        self._host.stop()  # Qt refuses to quit while a window is inside the taskbar
        self._audio_monitor.stop()
        self._controller.stop()
        self._tray.hide()
        QApplication.quit()


def main() -> int:
    mutex = acquire_single_instance_mutex()
    if mutex is None:
        ask_running_player_to_show()
        return 0

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    settings = AppSettings.load()
    settings.save()

    window = TaskbarPlayerWindow(settings)
    code = app.exec()
    return 1 if window.relaunch else code


if __name__ == "__main__":
    raise SystemExit(main())
