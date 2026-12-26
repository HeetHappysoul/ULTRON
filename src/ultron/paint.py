"""Draws the bar and the glowing screen edge as plain arrays of pixels.

Nothing here touches Windows, so every frame can be tested. Pixels are blue, green, red
and alpha, with the colours already multiplied by alpha, which is what Windows expects.

The motion of the voice bars and the turning border light are adapted from Bol
(MIT licence, see THIRD_PARTY_NOTICES.md).
"""

import math
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

Array = NDArray[np.float32]

_STEPS = 512
_TEAL, _ICE, _VIOLET = (45, 226, 197), (86, 168, 255), (139, 108, 255)
_AMBER, _GOLD = (255, 170, 72), (255, 214, 120)
_RED, _ROSE = (255, 92, 92), (255, 128, 150)
_INK = (20, 17, 14)  # Blue, green, red.


def _loop(*stops: tuple[int, int, int]) -> Array:
    """A colour wheel that ends where it starts, as blue, green, red from 0 to 1."""
    points = np.array([*stops, stops[0]], dtype=np.float32)[:, ::-1] / 255
    where = np.linspace(0, len(stops), _STEPS, endpoint=False)
    low = where.astype(int)
    share = (where - low)[:, None]
    return (points[low] * (1 - share) + points[low + 1] * share).astype(np.float32)


COOL = _loop(_TEAL, _ICE, _VIOLET, _ICE)
WARM = _loop(_AMBER, _GOLD)
ALARM = _loop(_RED, _ROSE)


def _bytes(picture: Array) -> NDArray[np.uint8]:
    return (np.clip(picture, 0, 1) * 255 + 0.5).astype(np.uint8)


@dataclass(frozen=True)
class Mood:
    """How one state looks: colours, turning speed and brightness."""

    colours: Array
    turn: float  # Turns of the border light per second.
    base: float  # Brightness in silence.
    gain: float  # Extra brightness at full voice.


MOODS: dict[str, Mood] = {
    "listening": Mood(COOL, 0.20, 0.45, 0.55),
    "thinking": Mood(COOL, 0.42, 0.55, 0.0),
    "working": Mood(COOL, 0.42, 0.75, 0.0),
    "speaking": Mood(COOL, 0.25, 0.40, 0.45),
    "done": Mood(COOL, 0.08, 0.28, 0.0),
    "question": Mood(WARM, 0.14, 0.55, 0.0),
    "problem": Mood(ALARM, 0.06, 0.45, 0.0),
}

_BAR_SHAPE = (0.55, 0.82, 1.0, 0.82, 0.55)


class VoiceBars:
    """Five bars that rise fast and fall slowly, like a sound meter."""

    def __init__(self) -> None:
        self.heights = [0.3, 0.42, 0.5, 0.42, 0.3]

    def step(self, now: float, passed: float, kind: str, level: float) -> list[float]:
        """Move on by one frame and return five heights from 0 to about 1."""
        for index, shape in enumerate(_BAR_SHAPE):
            if kind in ("listening", "speaking"):
                loud = min(1.0, level)
                wobble = (math.sin(now * (6.1 + index * 1.9) + index * 2.3) + 1) / 2
                breath = (math.sin(now * 2.4 + index * 0.7) + 1) / 2
                target = (
                    0.2
                    + shape * loud * (0.5 + 0.5 * wobble)
                    + (1 - loud) * 0.1 * breath
                )
                rise, fall = 0.5, 0.16
            elif kind in ("thinking", "working"):
                target = 0.24 + 0.46 * (math.sin(now * 4 - index * 0.85) + 1) / 2
                rise = fall = 0.25
            else:
                target = 0.2 + shape * 0.22
                rise = fall = 0.2
            speed = rise if target > self.heights[index] else fall
            # The speeds were made for 60 frames a second.
            share = 1 - (1 - speed) ** min(6.0, passed * 60)
            self.heights[index] += (target - self.heights[index]) * share
        return self.heights


def _rounded(
    width: int, height: int, box: tuple[float, float, float, float], radius: float
) -> Array:
    """Distance of every pixel to a rounded box. Negative means inside."""
    left, top, right, bottom = box
    y, x = np.ogrid[:height, :width]
    dx = np.abs(x + 0.5 - (left + right) / 2) - (right - left) / 2 + radius
    dy = np.abs(y + 0.5 - (top + bottom) / 2) - (bottom - top) / 2 + radius
    outside = np.hypot(np.maximum(dx, 0), np.maximum(dy, 0))
    return (outside + np.minimum(np.maximum(dx, dy), 0) - radius).astype(np.float32)


@dataclass(frozen=True)
class Words:
    """A piece of text as coverage from 0 to 1, with its place inside the bar."""

    ink: Array
    x: int
    y: int
    strength: float
    shimmer: bool = False


class BarPicture:
    """One size of the bar, prepared once and then drawn quickly for every frame."""

    MARGIN = 30  # Room for the soft shadow and light, before scaling.

    def __init__(
        self, width: int, height: int, scale: float, words: list[Words], accent: Array
    ) -> None:
        """width and height are those of the visible bar, in real pixels."""
        self._scale = scale
        margin = self.margin = round(self.MARGIN * scale)
        full_w, full_h = width + 2 * margin, height + 2 * margin
        self.size = (full_w, full_h)
        box = (margin, margin, margin + width, margin + height)
        edge = _rounded(full_w, full_h, box, min(20 * scale, height / 2))
        inside = np.clip(0.5 - edge, 0, 1)

        drop = 7 * scale
        shade = _rounded(
            full_w, full_h, (box[0], box[1] + drop, box[2], box[3] + drop), 20 * scale
        )
        shadow = 0.30 * np.exp(-((np.maximum(shade, 0) / (11 * scale)) ** 2))
        self._icon = (margin + round(31 * scale), margin + height // 2)
        y, x = np.ogrid[:full_h, :full_w]
        far = np.hypot(x - self._icon[0], y - self._icon[1]) / (190 * scale)
        light = (0.17 * np.clip(1 - far, 0, 1) ** 2)[..., None]

        body = np.array(_INK, dtype=np.float32) / 255
        colour = body * (1 - light) + accent[_STEPS // 4] * light
        glass = 0.93 * inside
        self._still = np.zeros((full_h, full_w, 4), dtype=np.float32)
        self._still[..., :3] = colour * glass[..., None]
        self._still[..., 3] = glass + shadow * (1 - glass)
        disc = np.clip(
            19 * scale - np.hypot(x - self._icon[0], y - self._icon[1]) + 0.5, 0, 1
        )
        self._blend(self._still, slice(None), slice(None), disc * 0.06, 1.0)

        self._moving_words = []
        for piece in words:
            rows = slice(margin + piece.y, margin + piece.y + piece.ink.shape[0])
            columns = slice(margin + piece.x, margin + piece.x + piece.ink.shape[1])
            if piece.shimmer:
                self._moving_words.append((rows, columns, piece))
            else:
                self._blend(self._still, rows, columns, piece.ink * piece.strength, 1.0)

        line = np.clip(1.4 * scale / 2 + 0.5 - np.abs(edge + 0.7 * scale), 0, 1)
        glow = 0.42 * np.exp(-np.abs(edge) / (5.5 * scale))
        turn = np.arctan2(y - full_h / 2, (x - full_w / 2) * height / width) / (
            2 * math.pi
        )
        self._ring = np.flatnonzero(line + glow > 0.02)
        self._line, self._glow = line.ravel()[self._ring], glow.ravel()[self._ring]
        self._turn = turn.astype(np.float32).ravel()[self._ring]
        self._ring_still = self._still.reshape(-1, 4)[self._ring]
        self._ready = _bytes(self._still)

        reach = round(15 * scale)
        self._bars_at = (
            slice(self._icon[1] - reach, self._icon[1] + reach),
            slice(self._icon[0] - reach, self._icon[0] + reach),
        )
        self._bar_y, self._bar_x = (
            np.mgrid[-reach:reach, -reach:reach].astype(np.float32) + 0.5
        )
        spread = (self._bar_x - self._bar_y) / (4 * reach) + 0.5
        self._bar_steps = (np.clip(spread, 0, 0.999) * (_STEPS // 2)).astype(int)

    @staticmethod
    def _blend(
        picture: Array, rows: slice, columns: slice, cover: Array, shade: float
    ) -> None:
        part = picture[rows, columns]
        cover = cover[: part.shape[0], : part.shape[1], None]
        part *= 1 - cover
        part[..., :3] += cover * shade
        part[..., 3:] += cover

    def frame(
        self, now: float, mood: Mood, level: float, heights: list[float], left: float = 0.0
    ) -> NDArray[np.uint8]:
        """Draw one moment. left: share of the answer time that remains, for questions.

        Only the light, the bars and shining words move, so only they are drawn again.
        """
        picture = self._ready.copy()
        bright = min(1.0, mood.base + mood.gain * min(1.0, level))
        steps = ((self._turn - now * mood.turn) * _STEPS).astype(int) % _STEPS
        cover = np.clip((self._line + self._glow) * bright, 0, 1)[:, None]
        ring = self._ring_still * (1 - cover)
        ring[:, :3] += mood.colours[steps] * cover
        ring[:, 3:] += cover
        picture.reshape(-1, 4)[self._ring] = _bytes(ring)

        for rows, columns, piece in self._moving_words:
            across = np.linspace(0, 1, piece.ink.shape[1], dtype=np.float32)
            band = np.exp(-(((across - (now / 1.6 % 1.0) * 1.6 + 0.3) / 0.16) ** 2))
            strength = piece.strength * (0.62 + 0.38 * band)
            part = self._still[rows, columns].copy()
            self._blend(part, slice(None), slice(None), piece.ink * strength, 1.0)
            picture[rows, columns] = _bytes(part)
        self._draw_bars(picture, mood, heights)
        if left > 0:
            self._draw_time_left(picture, mood, left)
        return picture

    def _draw_bars(self, picture: NDArray[np.uint8], mood: Mood, heights: list[float]) -> None:
        scale = self._scale
        radius, gap = 1.6 * scale, 5.8 * scale
        cover = np.zeros_like(self._bar_x)
        for index, height in enumerate(heights):
            half = max(radius, height * 23.5 * scale / 2)
            dy = np.maximum(np.abs(self._bar_y) - (half - radius), 0)
            away = np.hypot(self._bar_x - (index - 2) * gap, dy) - radius
            cover = np.maximum(cover, np.clip(0.5 - away, 0, 1))
        cover = cover[..., None]
        part = self._still[self._bars_at] * (1 - cover)
        part[..., :3] += mood.colours[self._bar_steps] * cover
        part[..., 3:] += cover
        picture[self._bars_at] = _bytes(part)

    def _draw_time_left(self, picture: NDArray[np.uint8], mood: Mood, left: float) -> None:
        inset = self.margin + round(22 * self._scale)
        length = round((self.size[0] - 2 * inset) * min(1.0, left))
        bottom = self.size[1] - self.margin - round(4 * self._scale)
        rows = slice(bottom - max(1, round(1.5 * self._scale)), bottom)
        part = self._still[rows, inset : inset + length] * 0.4
        part[..., :3] += mood.colours[0] * 0.6
        part[..., 3] += 0.6
        picture[rows, inset : inset + length] = _bytes(part)


class EdgePicture:
    """The glow around the screen, as four thin strips.

    Only the strips are drawn. A window as large as the screen would cost far more.
    """

    THICK = 28  # Before scaling.

    def __init__(self, width: int, height: int, scale: float) -> None:
        thick = self.thick = round(self.THICK * scale)
        around = 2 * (width + height)
        side = height - 2 * thick
        self.places = {
            "top": (0, 0, width, thick),
            "right": (width - thick, thick, thick, side),
            "bottom": (0, height - thick, width, thick),
            "left": (0, thick, thick, side),
        }
        along_x = np.arange(width, dtype=np.float32)
        along_y = np.arange(side, dtype=np.float32) + thick
        depth = np.arange(thick, dtype=np.float32)[:, None]
        # In the corners the nearest of the two edges counts, so the strips join.
        near = np.minimum(depth, np.minimum(along_x, width - 1 - along_x))
        inward = np.broadcast_to(depth.T, (side, thick))
        fade = {
            "top": near,
            "bottom": near[::-1],
            "left": inward,
            "right": inward[:, ::-1],
        }
        self._position = {
            "top": along_x / around,
            "right": (width + along_y) / around,
            "bottom": (2 * width + height - along_x) / around,
            "left": (around - along_y) / around,
        }
        self._fade = {
            name: (
                0.62 * np.clip(1 - away / thick, 0, 1) ** 2.4
                + 0.38 * np.clip(1.6 * scale - away, 0, 1)
            ).astype(np.float32)
            for name, away in fade.items()
        }

    def frame(
        self, name: str, now: float, mood: Mood, strength: float
    ) -> NDArray[np.uint8]:
        """Draw one strip. Two soft lights travel around the screen, opposite each other."""
        where = self._position[name]
        travel = (np.cos(4 * math.pi * (where - now * mood.turn * 0.45)) + 1) / 2
        light = (strength * (0.6 + 0.4 * travel**2)).astype(np.float32)
        steps = ((where - now * mood.turn * 0.3) * _STEPS).astype(int) % _STEPS
        colours = mood.colours[steps]
        if name in ("top", "bottom"):
            cover = self._fade[name] * light[None, :]
            shades = colours[None, :, :]
        else:
            cover = self._fade[name] * light[:, None]
            shades = colours[:, None, :]
        picture = np.empty((*cover.shape, 4), dtype=np.float32)
        picture[..., :3] = shades * cover[..., None]
        picture[..., 3] = cover
        return _bytes(picture)
