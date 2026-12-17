from __future__ import annotations

import colorsys
import math
from dataclasses import dataclass
from typing import Optional

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QImage


RGB = tuple[int, int, int]


@dataclass(frozen=True)
class PastelPalette:
    """Matte-pastel color palette tuned for Samsung One UI Liquid Glass pills."""

    base: RGB
    wave1: RGB
    wave2: RGB
    accent: RGB


def _clamp(value: float, low: float, high: float) -> float:
    return low if value < low else (high if value > high else value)


def _hls_to_rgb_int(h: float, l: float, s: float) -> RGB:
    r, g, b = colorsys.hls_to_rgb(h % 1.0, _clamp(l, 0.0, 1.0), _clamp(s, 0.0, 1.0))
    return (
        int(round(_clamp(r * 255.0, 0.0, 255.0))),
        int(round(_clamp(g * 255.0, 0.0, 255.0))),
        int(round(_clamp(b * 255.0, 0.0, 255.0))),
    )


def _relative_luminance(rgb: RGB) -> float:
    r, g, b = rgb[0] / 255.0, rgb[1] / 255.0, rgb[2] / 255.0
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _hue_distance(h1: float, h2: float) -> float:
    diff = abs((h1 - h2) % 1.0)
    return min(diff, 1.0 - diff)


def _analogous_shift(hue: float) -> float:
    """Pick a harmonious ±26°..32° analogous hue shift depending on hue region."""
    h = hue % 1.0
    if 0.05 <= h < 0.24:
        # Orange/amber/yellow: shift warmer toward peach/coral/rose rather than muddy olive
        return (h - 27.0 / 360.0) % 1.0
    if 0.24 <= h < 0.48:
        # Green/sage: shift toward fresh mint/aqua
        return (h + 30.0 / 360.0) % 1.0
    if 0.48 <= h < 0.84:
        # Cyan/blue/indigo/purple: shift toward periwinkle/lavender/rose
        return (h + 28.0 / 360.0) % 1.0
    # Red/rose/magenta: shift warmly toward coral/peach
    return (h + 26.0 / 360.0) % 1.0


def _build_pastel_palette(
    primary_hue: float,
    secondary_hue: float,
    source_sat: float,
    source_light: float,
    monochrome: bool = False,
) -> PastelPalette:
    """Map primary & secondary hues into a harmonious matte-pastel One UI palette."""
    h1 = primary_hue % 1.0
    h2 = secondary_hue % 1.0

    # Keep saturation in a refined matte-pastel envelope (neither muddy gray nor neon)
    if monochrome:
        base_s = 0.28
        wave1_s = 0.36
        wave2_s = 0.34
        accent_s = 0.40
    else:
        sat_norm = _clamp((source_sat - 0.15) / 0.75, 0.0, 1.0)
        base_s = 0.30 + sat_norm * 0.18       # 0.30 .. 0.48
        wave1_s = 0.38 + sat_norm * 0.18      # 0.38 .. 0.56
        wave2_s = 0.36 + sat_norm * 0.17      # 0.36 .. 0.53
        accent_s = 0.40 + sat_norm * 0.16     # 0.40 .. 0.56

    # Slight lightness influence from album mood, keeping base firmly readable under white text
    light_bias = _clamp((source_light - 0.45) * 0.12, -0.04, 0.05)

    # Compensate perceived brightness for high-luminance hues (yellow/green/cyan)
    # so white typography stays crisp across every album cover.
    probe = _hls_to_rgb_int(h1, 0.38, base_s)
    probe_lum = _relative_luminance(probe)
    # Target base perceived luminance ~0.24..0.33 while staying inside L ~0.27..0.42
    lum_adjust = _clamp((0.29 - probe_lum) * 0.42, -0.08, 0.06)
    base_l = _clamp(0.35 + light_bias + lum_adjust, 0.27, 0.42)

    # Wave 1: lighter pastel version of primary hue (slight warm/cool nuance)
    wave1_h = (h1 + 0.012) % 1.0
    wave1_l = _clamp(0.62 + light_bias * 0.6 + lum_adjust * 0.35, 0.56, 0.70)

    # Wave 2: secondary dominant hue or harmonious analogous hue for depth
    probe2 = _hls_to_rgb_int(h2, 0.56, wave2_s)
    lum_adjust2 = _clamp((0.52 - _relative_luminance(probe2)) * 0.25, -0.05, 0.05)
    wave2_l = _clamp(0.56 + light_bias * 0.5 + lum_adjust2, 0.49, 0.65)

    # Accent: soft luminous pastel highlight for glass specular sheen / active glow
    # Blend slightly toward h2 if analogous so highlight bridges both waves
    if _hue_distance(h1, h2) <= 0.20:
        # Shortest-arc 30% blend from h1 toward h2
        delta = ((h2 - h1 + 0.5) % 1.0) - 0.5
        accent_h = (h1 + delta * 0.30) % 1.0
    else:
        accent_h = h1
    accent_l = _clamp(0.75 + light_bias * 0.4, 0.70, 0.81)

    return PastelPalette(
        base=_hls_to_rgb_int(h1, base_l, base_s),
        wave1=_hls_to_rgb_int(wave1_h, wave1_l, wave1_s),
        wave2=_hls_to_rgb_int(h2, wave2_l, wave2_s),
        accent=_hls_to_rgb_int(accent_h, accent_l, accent_s),
    )


# Soft muted lavender/slate pastel fallback when no album cover is available
DEFAULT_PALETTE = PastelPalette(
    base=_hls_to_rgb_int(0.69, 0.36, 0.30),    # muted pastel lavender-slate
    wave1=_hls_to_rgb_int(0.68, 0.63, 0.40),   # airy periwinkle pastel wave
    wave2=_hls_to_rgb_int(0.77, 0.57, 0.38),   # soft lilac-mauve pastel wave
    accent=_hls_to_rgb_int(0.71, 0.76, 0.44),  # luminous lavender glass highlight
)


def extract_pastel_palette(image_bytes: Optional[bytes]) -> PastelPalette:
    """Extract a matte-pastel One UI palette from raw album art bytes using PyQt6 QImage."""
    if not image_bytes:
        return DEFAULT_PALETTE

    img = QImage.fromData(image_bytes)
    if img.isNull() or img.width() <= 0 or img.height() <= 0:
        return DEFAULT_PALETTE

    sample_size = 24
    scaled = img.scaled(
        sample_size,
        sample_size,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    ).convertToFormat(QImage.Format.Format_RGBA8888)

    width = scaled.width()
    height = scaled.height()
    bpl = scaled.bytesPerLine()
    ptr = scaled.constBits()
    if ptr is None:
        return DEFAULT_PALETTE

    buf = ptr.asstring(bpl * height)

    num_bins = 24
    bin_weight = [0.0] * num_bins
    bin_cos = [0.0] * num_bins
    bin_sin = [0.0] * num_bins
    bin_sat = [0.0] * num_bins
    bin_light = [0.0] * num_bins

    opaque_count = 0
    colorful_count = 0
    sum_r = 0.0
    sum_g = 0.0
    sum_b = 0.0
    sum_l = 0.0

    cx = (width - 1) * 0.5
    cy = (height - 1) * 0.5
    max_dist = math.hypot(cx, cy) or 1.0

    for y in range(height):
        row_off = y * bpl
        for x in range(width):
            off = row_off + x * 4
            a = buf[off + 3]
            if a < 128:
                continue

            r = buf[off]
            g = buf[off + 1]
            b = buf[off + 2]
            opaque_count += 1
            sum_r += r
            sum_g += g
            sum_b += b

            rf = r / 255.0
            gf = g / 255.0
            bf = b / 255.0
            h, l, s = colorsys.rgb_to_hls(rf, gf, bf)
            sum_l += l

            chroma = max(rf, gf, bf) - min(rf, gf, bf)
            # Ignore near-black, near-white, and near-gray extremes when gathering hue clusters
            if l < 0.08 or l > 0.94 or chroma < 0.09 or s < 0.12:
                continue

            colorful_count += 1
            # Mild center preference so dark/white album borders don't overpower cover art
            dist_ratio = math.hypot(x - cx, y - cy) / max_dist
            center_weight = 1.18 - 0.28 * dist_ratio
            midtone_weight = 1.0 - abs(l - 0.5) * 0.65
            w = (0.25 + 1.85 * chroma) * midtone_weight * center_weight

            idx = int(h * num_bins) % num_bins
            angle = h * math.tau
            bin_weight[idx] += w
            bin_cos[idx] += w * math.cos(angle)
            bin_sin[idx] += w * math.sin(angle)
            bin_sat[idx] += w * s
            bin_light[idx] += w * l

    if opaque_count == 0:
        return DEFAULT_PALETTE

    avg_l = sum_l / opaque_count

    # Graceful monochrome / dark / minimalist cover handling
    if colorful_count < max(6, int(opaque_count * 0.03)) or sum(bin_weight) <= 1e-6:
        avg_r = sum_r / opaque_count
        avg_g = sum_g / opaque_count
        avg_b = sum_b / opaque_count
        # Detect subtle warm vs cool temperature in monochrome artwork
        warmth = avg_r - avg_b
        if warmth > 5.0:
            # Refined warm dusty rose-sand pastel
            primary_h = 0.055 if avg_g >= avg_b else 0.965
            secondary_h = (primary_h - 0.075) % 1.0
        elif warmth < -5.0:
            # Refined cool misty periwinkle-slate pastel
            primary_h = 0.61
            secondary_h = 0.69
        else:
            # Neutral monochrome -> refined cool lavender-slate tint (never flat black/gray)
            primary_h = 0.66 if avg_l < 0.55 else 0.59
            secondary_h = (primary_h + 0.08) % 1.0
        return _build_pastel_palette(
            primary_hue=primary_h,
            secondary_hue=secondary_h,
            source_sat=0.25,
            source_light=avg_l,
            monochrome=True,
        )

    # Smooth circular hue histogram so hues spanning bin edges combine naturally
    smoothed = [
        0.25 * bin_weight[(i - 1) % num_bins]
        + bin_weight[i]
        + 0.25 * bin_weight[(i + 1) % num_bins]
        for i in range(num_bins)
    ]

    primary_idx = max(range(num_bins), key=lambda i: smoothed[i])

    def _cluster_stats(center_idx: int) -> tuple[float, float, float]:
        indices = (
            (center_idx - 1) % num_bins,
            center_idx,
            (center_idx + 1) % num_bins,
        )
        tw = sum(bin_weight[i] for i in indices)
        if tw <= 1e-6:
            return ((center_idx + 0.5) / num_bins, 0.45, avg_l)
        c_sum = sum(bin_cos[i] for i in indices)
        s_sum = sum(bin_sin[i] for i in indices)
        mean_h = (math.atan2(s_sum, c_sum) / math.tau) % 1.0
        mean_s = sum(bin_sat[i] for i in indices) / tw
        mean_l = sum(bin_light[i] for i in indices) / tw
        return (mean_h, mean_s, mean_l)

    primary_h, primary_s, primary_l = _cluster_stats(primary_idx)
    primary_score = smoothed[primary_idx]

    # Search for a strong secondary dominant hue cluster separated by at least ~30°
    best_secondary_idx: Optional[int] = None
    best_secondary_score = 0.0
    min_sep = 28.0 / 360.0
    for i in range(num_bins):
        bin_h = (i + 0.5) / num_bins
        if _hue_distance(primary_h, bin_h) < min_sep:
            continue
        if smoothed[i] > best_secondary_score:
            best_secondary_score = smoothed[i]
            best_secondary_idx = i

    if best_secondary_idx is not None and best_secondary_score >= primary_score * 0.22:
        sec_h, _, _ = _cluster_stats(best_secondary_idx)
        # Ensure clean visual separation from primary hue
        if _hue_distance(primary_h, sec_h) >= (22.0 / 360.0):
            secondary_h = sec_h
        else:
            secondary_h = _analogous_shift(primary_h)
    else:
        secondary_h = _analogous_shift(primary_h)

    return _build_pastel_palette(
        primary_hue=primary_h,
        secondary_hue=secondary_h,
        source_sat=primary_s,
        source_light=primary_l,
        monochrome=False,
    )


def _lerp_rgb(a: RGB, b: RGB, t: float) -> RGB:
    return (
        int(round(_clamp(a[0] + (b[0] - a[0]) * t, 0.0, 255.0))),
        int(round(_clamp(a[1] + (b[1] - a[1]) * t, 0.0, 255.0))),
        int(round(_clamp(a[2] + (b[2] - a[2]) * t, 0.0, 255.0))),
    )


def lerp_palette(a: PastelPalette, b: PastelPalette, t: float) -> PastelPalette:
    """Smoothly interpolate between two PastelPalette instances with clamped t in [0.0, 1.0]."""
    tc = _clamp(float(t), 0.0, 1.0)
    if tc <= 0.0:
        return a
    if tc >= 1.0:
        return b
    return PastelPalette(
        base=_lerp_rgb(a.base, b.base, tc),
        wave1=_lerp_rgb(a.wave1, b.wave1, tc),
        wave2=_lerp_rgb(a.wave2, b.wave2, tc),
        accent=_lerp_rgb(a.accent, b.accent, tc),
    )
