from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass
from typing import Callable, Optional

from winrt.windows.media.control import (
    GlobalSystemMediaTransportControlsSession as MediaSession,
    GlobalSystemMediaTransportControlsSessionManager as SessionManager,
    GlobalSystemMediaTransportControlsSessionPlaybackStatus as PlaybackStatus,
)
from winrt.windows.storage.streams import DataReader


@dataclass(frozen=True)
class MediaState:
    has_media: bool = False
    title: str = ""
    artist: str = ""
    is_playing: bool = False
    source_app_id: str = ""
    thumbnail_bytes: Optional[bytes] = None


class MediaController:
    """Background asyncio worker that talks to Windows SMTC (GlobalSystemMediaTransportControls)."""

    def __init__(self, on_state_changed: Callable[[MediaState], None]) -> None:
        self._on_state_changed = on_state_changed
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._manager: Optional[SessionManager] = None
        self._active_session: Optional[MediaSession] = None
        self._last_state: Optional[MediaState] = None
        self._thumb_cache_key: tuple[str, str] = ("", "")
        self._thumb_cache_bytes: Optional[bytes] = None
        self._wake_event: Optional[asyncio.Event] = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="SMTCWorker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._loop and self._wake_event:
            self._loop.call_soon_threadsafe(self._wake_event.set)
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.5)

    def toggle_play_pause(self) -> None:
        self._schedule(self._cmd_play_pause())

    def skip_next(self) -> None:
        self._schedule(self._cmd_next())

    def skip_previous(self) -> None:
        self._schedule(self._cmd_previous())

    def _schedule(self, coro) -> None:
        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(coro, self._loop)

    def _run_loop(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        try:
            loop.run_until_complete(self._main())
        finally:
            loop.close()

    async def _main(self) -> None:
        self._wake_event = asyncio.Event()
        while not self._stop_event.is_set():
            try:
                if self._manager is None:
                    self._manager = await SessionManager.request_async()
                state = await self._poll_once()
                if state != self._last_state:
                    self._last_state = state
                    self._on_state_changed(state)
            except Exception:
                self._manager = None
                self._active_session = None
            try:
                await asyncio.wait_for(self._wake_event.wait(), timeout=0.45)
                self._wake_event.clear()
            except asyncio.TimeoutError:
                pass

    def _select_session(self) -> Optional[MediaSession]:
        if self._manager is None:
            return None
        sessions = list(self._manager.get_sessions())
        if not sessions:
            return None

        def is_ytm(s: MediaSession) -> bool:
            app_id = (s.source_app_user_model_id or "").lower()
            return any(k in app_id for k in ("youtube", "music", "pear"))

        def is_playing(s: MediaSession) -> bool:
            try:
                info = s.get_playback_info()
                return info is not None and info.playback_status == PlaybackStatus.PLAYING
            except Exception:
                return False

        # 1. Prefer actively playing YouTube Music
        for s in sessions:
            if is_ytm(s) and is_playing(s):
                return s
        # 2. Any actively playing session
        for s in sessions:
            if is_playing(s):
                return s
        # 3. Paused YouTube Music
        for s in sessions:
            if is_ytm(s):
                return s
        # 4. Windows current session fallback
        return self._manager.get_current_session() or sessions[0]

    async def _poll_once(self) -> MediaState:
        session = self._select_session()
        self._active_session = session
        if session is None:
            return MediaState(has_media=False)

        app_id = session.source_app_user_model_id or ""
        is_playing = False
        try:
            pb = session.get_playback_info()
            if pb is not None:
                is_playing = pb.playback_status == PlaybackStatus.PLAYING
        except Exception:
            pass

        title = ""
        artist = ""
        thumb_bytes: Optional[bytes] = None
        try:
            props = await session.try_get_media_properties_async()
            if props is not None:
                title = (props.title or "").strip()
                artist = (props.artist or "").strip()
                if not artist:
                    artist = (props.album_artist or props.album_title or "").strip()

                cache_key = (title, artist)
                if cache_key == self._thumb_cache_key and self._thumb_cache_bytes is not None:
                    thumb_bytes = self._thumb_cache_bytes
                elif props.thumbnail is not None:
                    thumb_bytes = await self._read_thumbnail(props.thumbnail)
                    if thumb_bytes:
                        self._thumb_cache_key = cache_key
                        self._thumb_cache_bytes = thumb_bytes
        except Exception:
            pass

        if not title and not artist:
            return MediaState(has_media=False, source_app_id=app_id)

        return MediaState(
            has_media=True,
            title=title,
            artist=artist,
            is_playing=is_playing,
            source_app_id=app_id,
            thumbnail_bytes=thumb_bytes,
        )

    @staticmethod
    async def _read_thumbnail(thumb_ref) -> Optional[bytes]:
        try:
            stream = await thumb_ref.open_read_async()
            size = int(stream.size)
            if size <= 0 or size > 5 * 1024 * 1024:
                return None
            reader = DataReader(stream)
            await reader.load_async(size)
            buf = bytearray(size)
            reader.read_bytes(buf)
            reader.close()
            stream.close()
            return bytes(buf)
        except Exception:
            return None

    async def _cmd_play_pause(self) -> None:
        session = self._active_session or self._select_session()
        if session is not None:
            try:
                await session.try_toggle_play_pause_async()
            except Exception:
                pass
        if self._wake_event:
            await asyncio.sleep(0.08)
            self._wake_event.set()

    async def _cmd_next(self) -> None:
        session = self._active_session or self._select_session()
        if session is not None:
            try:
                await session.try_skip_next_async()
            except Exception:
                pass
        if self._wake_event:
            await asyncio.sleep(0.15)
            self._wake_event.set()

    async def _cmd_previous(self) -> None:
        session = self._active_session or self._select_session()
        if session is not None:
            try:
                await session.try_skip_previous_async()
            except Exception:
                pass
        if self._wake_event:
            await asyncio.sleep(0.15)
            self._wake_event.set()
