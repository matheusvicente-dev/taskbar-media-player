from __future__ import annotations

import array
import ctypes
from ctypes import (
    POINTER,
    Structure,
    WINFUNCTYPE,
    byref,
    c_float,
    c_long,
    c_longlong,
    c_ubyte,
    c_uint,
    c_ulong,
    c_ulonglong,
    c_ushort,
    c_void_p,
    c_wchar_p,
)
import math
import threading
from typing import Optional


# Windows COM / WASAPI constants
COINIT_MULTITHREADED = 0x0
CLSCTX_ALL = 0x17
E_RENDER = 0
E_MULTIMEDIA = 1
S_OK = 0
S_FALSE = 1

AUDCLNT_SHAREMODE_SHARED = 0
AUDCLNT_STREAMFLAGS_LOOPBACK = 0x00020000
AUDCLNT_BUFFERFLAGS_SILENT = 0x2
AUDCLNT_S_BUFFER_EMPTY = 0x08890001

WAVE_FORMAT_PCM = 0x0001
WAVE_FORMAT_IEEE_FLOAT = 0x0003
WAVE_FORMAT_EXTENSIBLE = 0xFFFE


class _GUID(Structure):
    _fields_ = [
        ("Data1", c_ulong),
        ("Data2", c_ushort),
        ("Data3", c_ushort),
        ("Data4", c_ubyte * 8),
    ]

    def as_bytes(self) -> bytes:
        return bytes(self)


def _make_guid(guid_str: str) -> _GUID:
    s = guid_str.strip("{}")
    parts = s.split("-")
    d1 = int(parts[0], 16)
    d2 = int(parts[1], 16)
    d3 = int(parts[2], 16)
    d4_hex = parts[3] + parts[4]
    d4 = (c_ubyte * 8)(*[int(d4_hex[i : i + 2], 16) for i in range(0, 16, 2)])
    return _GUID(d1, d2, d3, d4)


class _WAVEFORMATEX(Structure):
    _pack_ = 1
    _fields_ = [
        ("wFormatTag", c_ushort),
        ("nChannels", c_ushort),
        ("nSamplesPerSec", c_ulong),
        ("nAvgBytesPerSec", c_ulong),
        ("nBlockAlign", c_ushort),
        ("wBitsPerSample", c_ushort),
        ("cbSize", c_ushort),
    ]


class _WAVEFORMATEXTENSIBLE(Structure):
    _pack_ = 1
    _fields_ = [
        ("Format", _WAVEFORMATEX),
        ("wValidBitsPerSample", c_ushort),
        ("dwChannelMask", c_ulong),
        ("SubFormat", _GUID),
    ]


# COM Class & Interface IDs
CLSID_MMDeviceEnumerator = _make_guid("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
IID_IMMDeviceEnumerator = _make_guid("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
IID_IAudioClient = _make_guid("{1CB9AD4C-DBFA-4C32-B178-C2F568A703B2}")
IID_IAudioCaptureClient = _make_guid("{C8ADBD64-E71E-48A0-A4DE-185C395CD317}")
IID_IAudioMeterInformation = _make_guid("{C02216F6-8C67-4B5B-9D00-D008E73E0064}")

SUBTYPE_IEEE_FLOAT_BYTES = _make_guid("{00000003-0000-0010-8000-00AA00389B71}").as_bytes()
SUBTYPE_PCM_BYTES = _make_guid("{00000001-0000-0010-8000-00AA00389B71}").as_bytes()

# COM method prototypes (c_long return type avoids implicit OSError on HRESULT < 0)
_ReleaseProto = WINFUNCTYPE(c_ulong, c_void_p)
_GetDefaultAudioEndpointProto = WINFUNCTYPE(c_long, c_void_p, c_uint, c_uint, POINTER(c_void_p))
_ActivateProto = WINFUNCTYPE(c_long, c_void_p, POINTER(_GUID), c_ulong, c_void_p, POINTER(c_void_p))
_GetIdProto = WINFUNCTYPE(c_long, c_void_p, POINTER(c_wchar_p))

# IAudioClient vtable methods
_AudioClientInitProto = WINFUNCTYPE(
    c_long, c_void_p, c_uint, c_ulong, c_longlong, c_longlong, c_void_p, c_void_p
)
_GetMixFormatProto = WINFUNCTYPE(c_long, c_void_p, POINTER(c_void_p))
_AudioClientNoArgProto = WINFUNCTYPE(c_long, c_void_p)
_GetServiceProto = WINFUNCTYPE(c_long, c_void_p, POINTER(_GUID), POINTER(c_void_p))

# IAudioCaptureClient vtable methods
_GetBufferProto = WINFUNCTYPE(
    c_long,
    c_void_p,
    POINTER(c_void_p),
    POINTER(c_uint),
    POINTER(c_ulong),
    POINTER(c_ulonglong),
    POINTER(c_ulonglong),
)
_ReleaseBufferProto = WINFUNCTYPE(c_long, c_void_p, c_uint)
_GetNextPacketSizeProto = WINFUNCTYPE(c_long, c_void_p, POINTER(c_uint))

# IAudioMeterInformation vtable methods
_GetPeakValueProto = WINFUNCTYPE(c_long, c_void_p, POINTER(c_float))
_GetMeteringChannelCountProto = WINFUNCTYPE(c_long, c_void_p, POINTER(c_uint))
_GetChannelsPeakValuesProto = WINFUNCTYPE(c_long, c_void_p, c_uint, POINTER(c_float))


def _setup_ole32() -> ctypes.WinDLL:
    ole32 = ctypes.windll.ole32
    ole32.CoInitializeEx.argtypes = [c_void_p, c_ulong]
    ole32.CoInitializeEx.restype = c_long
    ole32.CoUninitialize.argtypes = []
    ole32.CoUninitialize.restype = None
    ole32.CoCreateInstance.argtypes = [
        POINTER(_GUID),
        c_void_p,
        c_ulong,
        POINTER(_GUID),
        POINTER(c_void_p),
    ]
    ole32.CoCreateInstance.restype = c_long
    ole32.CoTaskMemFree.argtypes = [c_void_p]
    ole32.CoTaskMemFree.restype = None
    return ole32


def _get_vtable(ptr: c_void_p):
    return ctypes.cast(ptr, POINTER(POINTER(c_void_p))).contents


def _com_release(ptr: Optional[c_void_p]) -> None:
    if ptr is None or not ptr.value:
        return
    try:
        vt = _get_vtable(ptr)
        _ReleaseProto(vt[2])(ptr)
    except Exception:
        pass


def _clamp01(value: float) -> float:
    if value != value or value <= 0.0:
        return 0.0
    return 1.0 if value >= 1.0 else value


class _ThreeBandAnalyzer:
    """
    Lightweight Cytomic TPT State-Variable Filter 3-band audio crossover (pure Python, <1% CPU).

    Downsamples interleaved audio to ~16 kHz via C-speed boxcar averaging (simultaneous
    mono downmix + anti-aliasing), then splits the spectrum continuously with zero
    frequency gaps using two 2nd-order Butterworth TPT SVF crossovers + DC blocker:
      - Bass: ~35..220 Hz   (kicks, sub-bass, basslines)
      - Mid:  ~220..1800 Hz (vocals, snares, guitars, keys)
      - High: ~1800..8000 Hz (hi-hats, cymbals, percussion air)
    """

    _DC_CUTOFF_HZ = 32.0
    _BASS_MID_HZ = 220.0
    _MID_HIGH_HZ = 1800.0
    _BUTTERWORTH_K = math.sqrt(2.0)

    def __init__(self, sample_rate: int, channels: int) -> None:
        self.sample_rate = max(8000, int(sample_rate))
        self.channels = max(1, int(channels))

        # Decimate to ~16 kHz (Nyquist ~8 kHz) via C-speed boxcar averaging
        self._decim = max(1, int(round(self.sample_rate / 16000.0)))
        self._fs = self.sample_rate / self._decim
        self._step = self._decim * self.channels
        self._inv_step = 1.0 / self._step

        # 1-pole DC blocker coefficient (32 Hz high-pass)
        self._dc_alpha = math.exp(-math.tau * self._DC_CUTOFF_HZ / self._fs)
        self._dc_prev_x = 0.0
        self._dc_prev_y = 0.0

        # Cytomic TPT SVF coefficients for Mid/High split (1800 Hz) and Bass/Mid split (220 Hz)
        self._hi_a1, self._hi_a2, self._hi_a3 = self._svf_coeffs(self._MID_HIGH_HZ, self._fs)
        self._lo_a1, self._lo_a2, self._lo_a3 = self._svf_coeffs(self._BASS_MID_HZ, self._fs)

        # Continuous filter states across packets (zero boundary artifacts)
        self._hi_ic1 = 0.0
        self._hi_ic2 = 0.0
        self._lo_ic1 = 0.0
        self._lo_ic2 = 0.0

        # Remainder samples from packet boundaries not divisible by _step
        self._rem = array.array("f")

        # Accumulators for the current poll tick
        self._sq_bass = 0.0
        self._sq_mid = 0.0
        self._sq_high = 0.0
        self._sq_total = 0.0
        self._count = 0

    @classmethod
    def _svf_coeffs(cls, fc: float, fs: float) -> tuple[float, float, float]:
        fc_safe = min(fc, fs * 0.44)
        g = math.tan(math.pi * fc_safe / fs)
        k = cls._BUTTERWORTH_K
        a1 = 1.0 / (1.0 + g * (g + k))
        a2 = g * a1
        a3 = g * a2
        return (a1, a2, a3)

    def clear(self) -> None:
        self._dc_prev_x = 0.0
        self._dc_prev_y = 0.0
        self._hi_ic1 = 0.0
        self._hi_ic2 = 0.0
        self._lo_ic1 = 0.0
        self._lo_ic2 = 0.0
        if self._rem:
            self._rem = array.array("f")
        self._sq_bass = 0.0
        self._sq_mid = 0.0
        self._sq_high = 0.0
        self._sq_total = 0.0
        self._count = 0

    def push_samples(self, samples: array.array) -> None:
        if not samples:
            return
        if self._rem:
            buf = self._rem
            buf.extend(samples)
        else:
            buf = samples

        step = self._step
        n_blocks = len(buf) // step
        rem_start = n_blocks * step
        if rem_start < len(buf):
            self._rem = array.array("f", buf[rem_start:])
        else:
            self._rem = array.array("f")

        if n_blocks <= 0:
            return

        # Local bindings keep the tight inner DSP loop blazing fast in CPython
        inv_step = self._inv_step
        dc_a = self._dc_alpha
        dc_px = self._dc_prev_x
        dc_py = self._dc_prev_y

        k = self._BUTTERWORTH_K
        hi_a1, hi_a2, hi_a3 = self._hi_a1, self._hi_a2, self._hi_a3
        lo_a1, lo_a2, lo_a3 = self._lo_a1, self._lo_a2, self._lo_a3
        hi_ic1, hi_ic2 = self._hi_ic1, self._hi_ic2
        lo_ic1, lo_ic2 = self._lo_ic1, self._lo_ic2

        sq_b = self._sq_bass
        sq_m = self._sq_mid
        sq_h = self._sq_high
        sq_t = self._sq_total

        pos = 0
        if step == 6:
            # Fast path for standard 48kHz stereo (zero temporary slice allocations)
            for _ in range(n_blocks):
                x_raw = (
                    buf[pos]
                    + buf[pos + 1]
                    + buf[pos + 2]
                    + buf[pos + 3]
                    + buf[pos + 4]
                    + buf[pos + 5]
                ) * inv_step
                pos += 6

                x = x_raw - dc_px + dc_a * dc_py
                dc_px = x_raw
                dc_py = x
                sq_t += x * x

                v3 = x - hi_ic2
                v1 = hi_a1 * hi_ic1 + hi_a2 * v3
                v2 = hi_ic2 + hi_a2 * hi_ic1 + hi_a3 * v3
                hi_ic1 = 2.0 * v1 - hi_ic1
                hi_ic2 = 2.0 * v2 - hi_ic2
                high = x - k * v1 - v2
                low_mid = v2

                u3 = low_mid - lo_ic2
                u1 = lo_a1 * lo_ic1 + lo_a2 * u3
                u2 = lo_ic2 + lo_a2 * lo_ic1 + lo_a3 * u3
                lo_ic1 = 2.0 * u1 - lo_ic1
                lo_ic2 = 2.0 * u2 - lo_ic2
                bass = u2
                mid = low_mid - k * u1 - u2

                sq_b += bass * bass
                sq_m += mid * mid
                sq_h += high * high
        else:
            for _ in range(n_blocks):
                nxt = pos + step
                x_raw = sum(buf[pos:nxt]) * inv_step
                pos = nxt

                # 1-pole DC blocker (~32 Hz HPF)
                x = x_raw - dc_px + dc_a * dc_py
                dc_px = x_raw
                dc_py = x
                sq_t += x * x

                # Stage 1 (1800 Hz): split High vs Low+Mid
                v3 = x - hi_ic2
                v1 = hi_a1 * hi_ic1 + hi_a2 * v3
                v2 = hi_ic2 + hi_a2 * hi_ic1 + hi_a3 * v3
                hi_ic1 = 2.0 * v1 - hi_ic1
                hi_ic2 = 2.0 * v2 - hi_ic2
                high = x - k * v1 - v2
                low_mid = v2

                # Stage 2 (220 Hz): split Mid vs Bass
                u3 = low_mid - lo_ic2
                u1 = lo_a1 * lo_ic1 + lo_a2 * u3
                u2 = lo_ic2 + lo_a2 * lo_ic1 + lo_a3 * u3
                lo_ic1 = 2.0 * u1 - lo_ic1
                lo_ic2 = 2.0 * u2 - lo_ic2
                bass = u2
                mid = low_mid - k * u1 - u2

                sq_b += bass * bass
                sq_m += mid * mid
                sq_h += high * high

        self._dc_prev_x = dc_px
        self._dc_prev_y = dc_py
        self._hi_ic1 = hi_ic1
        self._hi_ic2 = hi_ic2
        self._lo_ic1 = lo_ic1
        self._lo_ic2 = lo_ic2

        self._sq_bass = sq_b
        self._sq_mid = sq_m
        self._sq_high = sq_h
        self._sq_total = sq_t
        self._count += n_blocks

    def analyze(self) -> tuple[float, float, float, float]:
        """Return RMS `(bass, mid, high, total_rms)` for samples pushed since last call."""
        n = self._count
        if n <= 0:
            return (0.0, 0.0, 0.0, 0.0)

        inv_n = 1.0 / n
        rms = math.sqrt(self._sq_total * inv_n)
        if rms < 0.0012:
            self._sq_bass = 0.0
            self._sq_mid = 0.0
            self._sq_high = 0.0
            self._sq_total = 0.0
            self._count = 0
            return (0.0, 0.0, 0.0, rms)

        bass = math.sqrt(self._sq_bass * inv_n)
        mid = math.sqrt(self._sq_mid * inv_n)
        high = math.sqrt(self._sq_high * inv_n)

        self._sq_bass = 0.0
        self._sq_mid = 0.0
        self._sq_high = 0.0
        self._sq_total = 0.0
        self._count = 0
        return (bass, mid, high, rms)


class _WasapiAudioSource:
    """
    Crash-proof Windows WASAPI Loopback capture with automatic IAudioMeterInformation fallback.

    Primary path: IMMDevice -> Activate(IAudioClient) -> Initialize(LOOPBACK) -> IAudioCaptureClient.
    Fallback path: IMMDevice -> Activate(IAudioMeterInformation) -> GetPeakValue / GetChannelsPeakValues.
    """

    def __init__(self, ole32: ctypes.WinDLL) -> None:
        self._ole32 = ole32
        self._enumerator: Optional[c_void_p] = None
        self._device: Optional[c_void_p] = None
        self._device_id: str = ""

        # Loopback COM interfaces
        self._audio_client: Optional[c_void_p] = None
        self._capture_client: Optional[c_void_p] = None
        self._sample_rate: int = 48000
        self._channels: int = 2
        self._sample_fmt: str = "float32"  # "float32" | "int16" | "int32"
        self._block_align: int = 8
        self._analyzer: Optional[_ThreeBandAnalyzer] = None

        # Meter fallback COM interface
        self._meter: Optional[c_void_p] = None
        self._meter_channels: int = 0

    @property
    def mode(self) -> str:
        if self._capture_client is not None and self._capture_client.value:
            return "loopback"
        if self._meter is not None and self._meter.value:
            return "meter"
        return "none"

    def _release_endpoint(self) -> None:
        if self._audio_client is not None and self._audio_client.value:
            try:
                vt = _get_vtable(self._audio_client)
                _AudioClientNoArgProto(vt[11])(self._audio_client)  # Stop()
            except Exception:
                pass
        _com_release(self._capture_client)
        _com_release(self._audio_client)
        _com_release(self._meter)
        _com_release(self._device)
        self._capture_client = None
        self._audio_client = None
        self._meter = None
        self._device = None
        self._device_id = ""
        self._analyzer = None
        self._meter_channels = 0

    def close(self) -> None:
        self._release_endpoint()
        _com_release(self._enumerator)
        self._enumerator = None

    def _ensure_enumerator(self) -> bool:
        if self._enumerator is not None and self._enumerator.value:
            return True
        enum_ptr = c_void_p()
        hr = self._ole32.CoCreateInstance(
            byref(CLSID_MMDeviceEnumerator),
            None,
            CLSCTX_ALL,
            byref(IID_IMMDeviceEnumerator),
            byref(enum_ptr),
        )
        if hr < 0 or not enum_ptr.value:
            return False
        self._enumerator = enum_ptr
        return True

    def _get_device_id(self, dev_ptr: c_void_p) -> str:
        str_ptr = c_wchar_p()
        vt = _get_vtable(dev_ptr)
        hr = _GetIdProto(vt[5])(dev_ptr, byref(str_ptr))
        if hr < 0 or not str_ptr.value:
            return ""
        try:
            return str(str_ptr.value)
        finally:
            self._ole32.CoTaskMemFree(ctypes.cast(str_ptr, c_void_p))

    def _parse_mix_format(self, fmt_ptr: c_void_p) -> Optional[tuple[int, int, str, int]]:
        wfx = ctypes.cast(fmt_ptr, POINTER(_WAVEFORMATEX)).contents
        tag = int(wfx.wFormatTag)
        channels = int(wfx.nChannels)
        sr = int(wfx.nSamplesPerSec)
        bits = int(wfx.wBitsPerSample)
        block_align = int(wfx.nBlockAlign)

        if channels <= 0 or sr < 8000 or block_align <= 0:
            return None

        is_float = False
        is_pcm = False
        if tag == WAVE_FORMAT_IEEE_FLOAT:
            is_float = True
        elif tag == WAVE_FORMAT_PCM:
            is_pcm = True
        elif tag == WAVE_FORMAT_EXTENSIBLE and wfx.cbSize >= 22:
            wfxe = ctypes.cast(fmt_ptr, POINTER(_WAVEFORMATEXTENSIBLE)).contents
            sub = wfxe.SubFormat.as_bytes()
            if sub == SUBTYPE_IEEE_FLOAT_BYTES:
                is_float = True
            elif sub == SUBTYPE_PCM_BYTES:
                is_pcm = True

        if is_float and bits == 32:
            return (sr, channels, "float32", block_align)
        if is_pcm and bits == 16:
            return (sr, channels, "int16", block_align)
        if is_pcm and bits == 32:
            return (sr, channels, "int32", block_align)
        return None

    def _init_loopback(self, dev_ptr: c_void_p) -> bool:
        client_ptr = c_void_p()
        dev_vt = _get_vtable(dev_ptr)
        hr = _ActivateProto(dev_vt[3])(
            dev_ptr,
            byref(IID_IAudioClient),
            CLSCTX_ALL,
            None,
            byref(client_ptr),
        )
        if hr < 0 or not client_ptr.value:
            return False

        fmt_ptr = c_void_p()
        capture_ptr = c_void_p()
        try:
            client_vt = _get_vtable(client_ptr)
            hr = _GetMixFormatProto(client_vt[8])(client_ptr, byref(fmt_ptr))
            if hr < 0 or not fmt_ptr.value:
                _com_release(client_ptr)
                return False

            parsed = self._parse_mix_format(fmt_ptr)
            if parsed is None:
                _com_release(client_ptr)
                return False

            sr, channels, sample_fmt, block_align = parsed

            # 100ms shared-mode loopback buffer (1_000_000 * 100ns)
            hr = _AudioClientInitProto(client_vt[3])(
                client_ptr,
                AUDCLNT_SHAREMODE_SHARED,
                AUDCLNT_STREAMFLAGS_LOOPBACK,
                1_000_000,
                0,
                fmt_ptr,
                None,
            )
            if hr < 0:
                _com_release(client_ptr)
                return False

            hr = _GetServiceProto(client_vt[14])(
                client_ptr,
                byref(IID_IAudioCaptureClient),
                byref(capture_ptr),
            )
            if hr < 0 or not capture_ptr.value:
                _com_release(client_ptr)
                return False

            hr = _AudioClientNoArgProto(client_vt[10])(client_ptr)  # Start()
            if hr < 0:
                _com_release(capture_ptr)
                _com_release(client_ptr)
                return False

            self._audio_client = client_ptr
            self._capture_client = capture_ptr
            self._sample_rate = sr
            self._channels = channels
            self._sample_fmt = sample_fmt
            self._block_align = block_align
            self._analyzer = _ThreeBandAnalyzer(sr, channels)
            return True
        finally:
            if fmt_ptr.value:
                self._ole32.CoTaskMemFree(fmt_ptr)

    def _init_meter(self, dev_ptr: c_void_p) -> bool:
        meter_ptr = c_void_p()
        dev_vt = _get_vtable(dev_ptr)
        hr = _ActivateProto(dev_vt[3])(
            dev_ptr,
            byref(IID_IAudioMeterInformation),
            CLSCTX_ALL,
            None,
            byref(meter_ptr),
        )
        if hr < 0 or not meter_ptr.value:
            return False

        ch_count = c_uint(0)
        try:
            m_vt = _get_vtable(meter_ptr)
            hr = _GetMeteringChannelCountProto(m_vt[4])(meter_ptr, byref(ch_count))
            if hr < 0:
                ch_count.value = 0
        except Exception:
            ch_count.value = 0

        self._meter = meter_ptr
        self._meter_channels = min(8, int(ch_count.value))
        return True

    def refresh_endpoint(self, force: bool = False) -> bool:
        """Acquire or re-acquire the default multimedia audio render endpoint."""
        if not self._ensure_enumerator():
            return False
        assert self._enumerator is not None

        dev_ptr = c_void_p()
        vt = _get_vtable(self._enumerator)
        hr = _GetDefaultAudioEndpointProto(vt[4])(
            self._enumerator,
            E_RENDER,
            E_MULTIMEDIA,
            byref(dev_ptr),
        )
        if hr < 0 or not dev_ptr.value:
            self._release_endpoint()
            return False

        new_id = self._get_device_id(dev_ptr)
        if (
            not force
            and self.mode != "none"
            and new_id
            and new_id == self._device_id
        ):
            _com_release(dev_ptr)
            return True

        self._release_endpoint()
        if self._init_loopback(dev_ptr):
            self._device = dev_ptr
            self._device_id = new_id
            return True

        if self._init_meter(dev_ptr):
            self._device = dev_ptr
            self._device_id = new_id
            return True

        _com_release(dev_ptr)
        return False

    def _decode_packet(self, data_ptr: c_void_p, num_frames: int) -> array.array:
        byte_count = num_frames * self._block_align
        raw = ctypes.string_at(data_ptr, byte_count)
        if self._sample_fmt == "float32":
            arr = array.array("f")
            arr.frombytes(raw)
            return arr
        if self._sample_fmt == "int16":
            pcm = array.array("h")
            pcm.frombytes(raw)
            inv = 1.0 / 32768.0
            return array.array("f", (x * inv for x in pcm))
        # int32
        pcm32 = array.array("i")
        pcm32.frombytes(raw)
        inv32 = 1.0 / 2147483648.0
        return array.array("f", (x * inv32 for x in pcm32))

    def poll_loopback(self) -> tuple[str, tuple[float, float, float, float]]:
        """
        Drain queued WASAPI loopback packets and analyze 3 frequency bands.

        Returns `(status, (bass, mid, high, rms))` where status is:
          - `"ok"`: real audio frames decoded & analyzed
          - `"silent"`: no packets arrived or packet carried AUDCLNT_BUFFERFLAGS_SILENT
          - `"error"`: device invalidated / COM failure
        """
        if self._capture_client is None or not self._capture_client.value or self._analyzer is None:
            return ("error", (0.0, 0.0, 0.0, 0.0))

        cap_vt = _get_vtable(self._capture_client)
        get_next = _GetNextPacketSizeProto(cap_vt[5])
        get_buf = _GetBufferProto(cap_vt[3])
        rel_buf = _ReleaseBufferProto(cap_vt[4])

        pkt_frames = c_uint(0)
        got_audio = False
        got_any_packet = False

        # Drain up to 16 queued packets per poll (prevents unbounded loop)
        for _ in range(16):
            hr = get_next(self._capture_client, byref(pkt_frames))
            if hr < 0:
                self._release_endpoint()
                return ("error", (0.0, 0.0, 0.0, 0.0))
            if pkt_frames.value == 0:
                break

            data_ptr = c_void_p()
            num_frames = c_uint(0)
            flags = c_ulong(0)
            hr = get_buf(
                self._capture_client,
                byref(data_ptr),
                byref(num_frames),
                byref(flags),
                None,
                None,
            )
            if hr == AUDCLNT_S_BUFFER_EMPTY:
                break
            if hr < 0:
                self._release_endpoint()
                return ("error", (0.0, 0.0, 0.0, 0.0))

            got_any_packet = True
            n = int(num_frames.value)
            is_silent = bool(flags.value & AUDCLNT_BUFFERFLAGS_SILENT)
            try:
                if n > 0 and not is_silent and data_ptr.value:
                    samples = self._decode_packet(data_ptr, n)
                    self._analyzer.push_samples(samples)
                    got_audio = True
            finally:
                rel_buf(self._capture_client, n)

        if not got_audio:
            if not got_any_packet or True:
                self._analyzer.clear()
            return ("silent", (0.0, 0.0, 0.0, 0.0))

        return ("ok", self._analyzer.analyze())

    def poll_meter(self) -> Optional[tuple[float, float, float]]:
        """Fallback: read (peak, left_peak, right_peak) via IAudioMeterInformation."""
        if self._meter is None or not self._meter.value:
            return None

        vt = _get_vtable(self._meter)
        peak = c_float(0.0)
        hr = _GetPeakValueProto(vt[3])(self._meter, byref(peak))
        if hr < 0:
            self._release_endpoint()
            return None

        p = _clamp01(float(peak.value))
        left = p
        right = p
        if self._meter_channels >= 2:
            arr = (c_float * self._meter_channels)()
            hr2 = _GetChannelsPeakValuesProto(vt[5])(self._meter, self._meter_channels, arr)
            if hr2 >= 0:
                left = _clamp01(float(arr[0]))
                right = _clamp01(float(arr[1]))
        return (p, left, right)


class AudioLevelMonitor:
    """
    Real-time Windows WASAPI audio monitor for music-driven liquid waves.

    Captures live system playback via WASAPI Loopback (`IAudioClient` +
    `IAudioCaptureClient`) and extracts 3 musical frequency bands `(bass, mid, high)`
    using a lightweight 2nd-order Butterworth TPT SVF crossover (<1% CPU, zero heavy
    dependencies). Falls back gracefully to `IAudioMeterInformation` when loopback is
    unavailable, and settles cleanly to `(0.0, 0.0, 0.0)` / `0.0` during silence or errors.
    """

    _POLL_INTERVAL_S = 0.028
    _DEVICE_CHECK_TICKS = 55  # ~1.5s between default-device change checks

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._bands: tuple[float, float, float] = (0.0, 0.0, 0.0)
        self._level: float = 0.0
        self._capture_mode: str = "none"
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run,
                name="AudioLevelMonitor",
                daemon=True,
            )
            self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        thread: Optional[threading.Thread]
        with self._lock:
            thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=1.0)
        with self._lock:
            self._thread = None
            self._bands = (0.0, 0.0, 0.0)
            self._level = 0.0
            self._capture_mode = "none"

    def get_bands(self) -> tuple[float, float, float]:
        """Return smoothed real-time `(bass, mid, high)` musical energy, each in `0.0..1.0`."""
        with self._lock:
            return self._bands

    def get_level(self) -> float:
        """Return overall smoothed real-time musical energy in `0.0..1.0`."""
        with self._lock:
            return self._level

    def _set_state(self, bass: float, mid: float, high: float, mode: str) -> None:
        b = _clamp01(bass)
        m = _clamp01(mid)
        h = _clamp01(high)
        overall = _clamp01(0.50 * b + 0.35 * m + 0.15 * h)
        with self._lock:
            self._bands = (b, m, h)
            self._level = overall
            self._capture_mode = mode

    def _run(self) -> None:
        ole32: Optional[ctypes.WinDLL] = None
        com_initialized = False
        source: Optional[_WasapiAudioSource] = None

        try:
            ole32 = _setup_ole32()
            hr = ole32.CoInitializeEx(None, COINIT_MULTITHREADED)
            if hr in (S_OK, S_FALSE):
                com_initialized = True
            source = _WasapiAudioSource(ole32)
            source.refresh_endpoint(force=True)
        except Exception:
            if source is not None:
                source.close()
            if com_initialized and ole32 is not None:
                try:
                    ole32.CoUninitialize()
                except Exception:
                    pass
            self._set_state(0.0, 0.0, 0.0, "none")
            return

        # Per-band dynamic state: [bass, mid, high]
        smoothed = [0.0, 0.0, 0.0]
        band_ceil = [0.11, 0.060, 0.025]
        band_floor = (0.016, 0.009, 0.0035)
        band_default = (0.11, 0.060, 0.025)
        slow_norm = [0.0, 0.0, 0.0]

        # Attack / decay tailored to each musical register at 25ms cadence
        attack_alpha = (0.74, 0.68, 0.78)
        decay_alpha = (0.20, 0.24, 0.32)

        # Meter-fallback envelope state
        meter_ceil = 0.32
        meter_slow = 0.0
        prev_peak = 0.0

        ticks = 0
        fail_backoff_ticks = 0

        try:
            while not self._stop_event.is_set():
                ticks += 1
                targets = (0.0, 0.0, 0.0)
                active_mode = source.mode

                try:
                    if fail_backoff_ticks > 0:
                        fail_backoff_ticks -= 1
                    else:
                        if source.mode == "none":
                            if not source.refresh_endpoint(force=True):
                                fail_backoff_ticks = 20
                        elif ticks % self._DEVICE_CHECK_TICKS == 0:
                            source.refresh_endpoint(force=False)

                        active_mode = source.mode
                        if active_mode == "loopback":
                            status, (raw_b, raw_m, raw_h, rms) = source.poll_loopback()
                            if status == "error":
                                fail_backoff_ticks = 20
                            elif status == "silent" or rms < 0.0018:
                                # Strict noise gate: relax AGC ceilings toward defaults, target 0
                                for i in range(3):
                                    band_ceil[i] += (band_default[i] - band_ceil[i]) * 0.015
                                    slow_norm[i] *= 0.85
                                targets = (0.0, 0.0, 0.0)
                            else:
                                # Loudness gate keeps whisper-quiet fade-outs proportional
                                loud_scale = min(1.0, (rms / 0.012) ** 0.45)
                                raw_bands = (raw_b, raw_m, raw_h)
                                out = [0.0, 0.0, 0.0]
                                for i in range(3):
                                    val = raw_bands[i]
                                    if val > band_ceil[i]:
                                        band_ceil[i] += (val - band_ceil[i]) * 0.38
                                    else:
                                        band_ceil[i] = max(band_floor[i], band_ceil[i] * 0.994)

                                    norm = min(1.0, val / band_ceil[i])
                                    onset = max(0.0, norm - slow_norm[i])
                                    slow_norm[i] += (norm - slow_norm[i]) * 0.11

                                    energy = 0.66 * (norm ** 1.28) + min(0.42, onset * 1.35)
                                    out[i] = _clamp01(loud_scale * energy)
                                targets = (out[0], out[1], out[2])

                        elif active_mode == "meter":
                            reading = source.poll_meter()
                            if reading is None:
                                fail_backoff_ticks = 20
                            else:
                                peak, left, right = reading
                                if peak < 0.0025:
                                    meter_ceil += (0.32 - meter_ceil) * 0.015
                                    meter_slow *= 0.86
                                    prev_peak = 0.0
                                    targets = (0.0, 0.0, 0.0)
                                else:
                                    if peak > meter_ceil:
                                        meter_ceil += (peak - meter_ceil) * 0.42
                                    else:
                                        meter_ceil = max(0.12, meter_ceil * 0.993)

                                    norm = min(1.0, peak / meter_ceil)
                                    onset = max(0.0, norm - meter_slow)
                                    meter_slow += (norm - meter_slow) * 0.10
                                    delta = max(0.0, peak - prev_peak)
                                    prev_peak = peak
                                    stereo_diff = abs(left - right) / max(meter_ceil, 0.12)

                                    t_bass = _clamp01(0.62 * (norm ** 1.25) + min(0.40, onset * 1.35))
                                    t_mid = _clamp01(0.68 * (norm ** 1.15) + 0.25 * (peak ** 0.75))
                                    t_high = _clamp01(
                                        0.38 * (norm ** 1.35)
                                        + min(0.45, (delta / max(meter_ceil, 0.12)) * 2.0)
                                        + min(0.25, stereo_diff * 0.9)
                                    )
                                    targets = (t_bass, t_mid, t_high)
                except Exception:
                    source.close()
                    fail_backoff_ticks = 24
                    targets = (0.0, 0.0, 0.0)
                    active_mode = "none"

                # Apply musical fast-attack / smooth-decay envelope per band
                for i in range(3):
                    t = targets[i]
                    if t > smoothed[i]:
                        smoothed[i] += (t - smoothed[i]) * attack_alpha[i]
                    else:
                        smoothed[i] += (t - smoothed[i]) * decay_alpha[i]
                    if t == 0.0 and smoothed[i] < 0.003:
                        smoothed[i] = 0.0

                self._set_state(smoothed[0], smoothed[1], smoothed[2], active_mode)
                self._stop_event.wait(self._POLL_INTERVAL_S)
        finally:
            try:
                source.close()
            except Exception:
                pass
            if com_initialized and ole32 is not None:
                try:
                    ole32.CoUninitialize()
                except Exception:
                    pass
            self._set_state(0.0, 0.0, 0.0, "none")
