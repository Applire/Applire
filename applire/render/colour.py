# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A company's colour, made safe to print and read."""

from __future__ import annotations

import colorsys


def _channels(colour: str) -> tuple[float, float, float]:
    return tuple(int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5))  # type: ignore[return-value]


def _hex(channels: tuple[float, float, float]) -> str:
    return "#" + "".join(f"{round(max(0, min(1, c)) * 255):02x}" for c in channels)


def luminance(colour: str) -> float:
    def linear(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = map(linear, _channels(colour))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def readable(colour: str, on: str = "#ffffff", ratio: float = 4.8) -> str:
    """The same hue, darkened just enough to be read as text on paper."""
    hue, light, saturation = colorsys.rgb_to_hls(*_channels(colour))
    while contrast(colour, on) < ratio and light > 0.02:
        light -= 0.01
        colour = _hex(colorsys.hls_to_rgb(hue, light, saturation))
    return colour


def ink_on(colour: str) -> str:
    return "#ffffff" if contrast(colour, "#ffffff") >= 3.6 else "#1d2025"


def tint(colour: str) -> str:
    """A trace of the colour for backgrounds."""
    hue, _, saturation = colorsys.rgb_to_hls(*_channels(colour))
    return _hex(colorsys.hls_to_rgb(hue, 0.955, min(saturation, 0.55)))
