"""Draws the bar and the dark screen edge as plain arrays of pixels.

Nothing here touches Windows, so every frame can be tested. Pixels are blue, green, red
and alpha, with the colours already multiplied by alpha, which is what Windows expects.
Everything is black and white on purpose: the words and the voice are what matters.
"""

import math
from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

Array = NDArray[np.float32]

_BLACK = 0.02  # Not quite zero, so the bar still has a shape on a black screen.


def _bytes(picture: Array) -> NDArray[np.uint8]:
    return (np.clip(picture, 0, 1) * 255 + 0.5).astype(np.uint8)


def _rounded(
    width: int,
    height: int,
    box: tuple[float, float, float, float],
    radius: float,
    origin: tuple[int, int] = (0, 0),
) -> Array:
    """Distance of every pixel to a rounded box. Negative means inside."""
    left, top, right, bottom = box
    x = np.arange(width, dtype=np.float32)[None, :] + origin[0] + 0.5
    y = np.arange(height, dtype=np.float32)[:, None] + origin[1] + 0.5
    dx = np.abs(x - (left + right) / 2) - (right - left) / 2 + radius
    dy = np.abs(y - (top + bottom) / 2) - (bottom - top) / 2 + radius
    outside = np.hypot(np.maximum(dx, 0), np.maximum(dy, 0))
    return (outside + np.minimum(np.maximum(dx, dy), 0) - radius).astype(np.float32)


class VoiceTrail:
    """The last moments of the voice, newest on the right, like a sound recorder."""

    COUNT = 24
    _EVERY_S = 0.055

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        """Start from silence."""
        self.levels: deque[float] = deque([0.0] * (self.COUNT + 1), self.COUNT + 1)
        self.shift = 0.0  # How far the line has moved towards the next step, 0 to 1.
        self._loudest = 0.0

    def step(self, passed: float, level: float) -> None:
        """Move on by one frame."""
        self._loudest = max(self._loudest, min(1.0, level))
        self.shift += passed / self._EVERY_S
        while self.shift >= 1:
            self.shift -= 1
            self.levels.append(self._loudest)
            self._loudest = 0.0


@dataclass(frozen=True)
class Words:
    """A piece of text as coverage from 0 to 1, with its place inside the bar."""

    ink: Array
    x: int
    y: int
    strength: float


@dataclass(frozen=True)
class Spot:
    """Where something moving is drawn inside the bar: its middle and its size."""

    x: int
    y: int
    width: int
    height: int


class BarPicture:
    """One size of the bar, prepared once and then drawn quickly for every frame."""

    MARGIN = 22  # Room for the soft shadow, before scaling.
    RADIUS = 21

    def __init__(
        self,
        width: int,
        height: int,
        scale: float,
        words: list[Words],
        *,
        trail: Spot | None = None,
        dots: Spot | None = None,
    ) -> None:
        """width and height are those of the visible bar, in real pixels."""
        self._scale = scale
        margin = self.margin = round(self.MARGIN * scale)
        full_w, full_h = width + 2 * margin, height + 2 * margin
        self.size = (full_w, full_h)
        box = (margin, margin, margin + width, margin + height)
        radius = min(self.RADIUS * scale, height / 2)
        edge = _rounded(full_w, full_h, box, radius)
        inside = np.clip(0.5 - edge, 0, 1)
        drop = 4 * scale
        shade = _rounded(
            full_w, full_h, (box[0], box[1] + drop, box[2], box[3] + drop), radius
        )
        shadow = 0.28 * np.exp(-((np.maximum(shade, 0) / (8 * scale)) ** 2))

        still = self._still = np.zeros((full_h, full_w, 4), dtype=np.float32)
        still[..., :3] = (_BLACK * inside)[..., None]
        still[..., 3] = inside + shadow * (1 - inside)
        line = np.clip(scale / 2 + 0.5 - np.abs(edge + scale / 2), 0, 1)
        self._add_white(
            still, line * 0.13
        )  # A hair of light, seen only on dark screens.
        for piece in words:
            rows = slice(margin + piece.y, margin + piece.y + piece.ink.shape[0])
            columns = slice(margin + piece.x, margin + piece.x + piece.ink.shape[1])
            self._add_white(still[rows, columns], piece.ink * piece.strength)
        self._ready = _bytes(still)
        self._trail = self._area(trail)
        self._dots = self._area(dots)

    def _area(self, spot: Spot | None) -> tuple[slice, slice, Array, Array] | None:
        if spot is None:
            return None
        left = self.margin + spot.x - spot.width // 2
        top = self.margin + spot.y - spot.height // 2
        across = np.arange(spot.width, dtype=np.float32)[None, :] + 0.5
        down = np.arange(spot.height, dtype=np.float32)[:, None] + 0.5 - spot.height / 2
        return (
            slice(top, top + spot.height),
            slice(left, left + spot.width),
            across,
            down,
        )

    @staticmethod
    def _add_white(part: Array, cover: Array) -> None:
        part *= 1 - cover[..., None]
        part += cover[..., None]

    def _draw(
        self, picture: NDArray[np.uint8], rows: slice, columns: slice, cover: Array
    ) -> None:
        part = self._still[rows, columns].copy()
        self._add_white(part, cover)
        picture[rows, columns] = _bytes(part)

    def frame(
        self, now: float, trail: VoiceTrail, left: float = 0.0
    ) -> NDArray[np.uint8]:
        """Draw one moment. left: share of the answer time that remains, for questions."""
        picture = self._ready.copy()
        if self._trail is not None:
            rows, columns, across, down = self._trail
            self._draw(picture, rows, columns, self._voice(trail, across, down))
        if self._dots is not None:
            rows, columns, across, down = self._dots
            self._draw(picture, rows, columns, self._waiting(now, across, down))
        if left > 0:
            inset = self.margin + round(self.RADIUS * self._scale)
            length = round((self.size[0] - 2 * inset) * min(1.0, left))
            bottom = self.size[1] - self.margin - round(3 * self._scale)
            rows = slice(bottom - max(1, round(self._scale)), bottom)
            cover = np.full((rows.stop - rows.start, length), 0.4, dtype=np.float32)
            self._draw(picture, rows, slice(inset, inset + length), cover)
        return picture

    def _voice(self, trail: VoiceTrail, across: Array, down: Array) -> Array:
        """Thin upright lines that travel left, older ones fainter."""
        gap = across.shape[1] / trail.COUNT
        half = 1.0 * self._scale  # Half the width of one line.
        place = across / gap + trail.shift
        index = np.clip(place.astype(int), 0, trail.COUNT)
        levels = np.array(trail.levels, dtype=np.float32)
        tall = half + (down.shape[0] / 2 - half - 1) * np.sqrt(levels)[index]
        beside = np.abs(place - place.astype(int) - 0.5) * gap
        away = np.hypot(beside, np.maximum(np.abs(down) - (tall - half), 0)) - half
        share = across / across.shape[1]
        fade = np.clip(share * 3.5, 0, 1) * np.clip((1 - share) * 14, 0, 1)
        return np.clip(0.5 - away, 0, 1) * fade * (0.45 + 0.55 * share)

    def _waiting(self, now: float, across: Array, down: Array) -> Array:
        """Three small dots that light up one after another."""
        gap = across.shape[1] / 3
        index = np.minimum(across / gap, 2).astype(int)
        away = np.hypot(across - (index + 0.5) * gap, down) - 1.9 * self._scale
        light = 0.28 + 0.67 * np.maximum(np.sin(now * 5.5 - index * 0.9), 0) ** 2
        return np.clip(0.5 - away, 0, 1) * light


class EdgePicture:
    """A black frame with soft shade inside it, like the screen being held.

    It is drawn once as four strips. Only their strength changes afterwards, which costs
    almost nothing. One window as large as the screen would cost far more.
    """

    FRAME, SHADE, CORNER = 5, 84, 16  # Before scaling.

    def __init__(self, width: int, height: int, scale: float) -> None:
        thick = round((self.FRAME + self.SHADE) * scale)
        side = height - 2 * thick
        self.places = {
            "top": (0, 0, width, thick),
            "right": (width - thick, thick, thick, side),
            "bottom": (0, height - thick, width, thick),
            "left": (0, thick, thick, side),
        }
        inset = self.FRAME * scale
        box = (inset, inset, width - inset, height - inset)
        self.pictures = {
            name: self._strip(place, box, scale) for name, place in self.places.items()
        }

    def _strip(
        self,
        place: tuple[int, int, int, int],
        box: tuple[float, float, float, float],
        scale: float,
    ) -> NDArray[np.uint8]:
        x, y, width, height = place
        edge = _rounded(width, height, box, self.CORNER * scale, (x, y))
        frame = np.clip(edge + 0.5, 0, 1)
        across = np.arange(width, dtype=np.float32) + x + 0.5
        down = np.arange(height, dtype=np.float32) + y + 0.5
        # Each side shades by itself. Using only the nearest side left creases in corners.
        light_x = self._light(across - box[0], scale) * self._light(box[2] - across, scale)
        light_y = self._light(down - box[1], scale) * self._light(box[3] - down, scale)
        dark = 1 - (1 - frame) * light_y[:, None] * light_x[None, :]
        # Without this thin light line, a dark app would hide the frame completely.
        line = 0.34 * np.clip(scale / 2 + 0.5 - np.abs(edge + scale / 2), 0, 1)
        picture = np.zeros((height, width, 4), dtype=np.float32)
        picture[..., 3] = dark
        BarPicture._add_white(picture, line)
        return _bytes(picture)

    def _light(self, depth: Array, scale: float) -> Array:
        """How much of the screen shines through, this far from one side."""
        near = np.clip(1 - depth / (self.SHADE * scale), 0, 1)
        return (1 - 0.46 * near**2.6).astype(np.float32)

    @staticmethod
    def breath(now: float) -> float:
        """Slowly breathe between 82% and 100%, so it is clear that work is going on."""
        return 0.91 + 0.09 * math.cos(now * 2.6)


def number_tags(
    marks: Sequence[tuple[int, int, int]], inks: Mapping[int, Array], scale: float
) -> tuple[NDArray[np.uint8], int, int]:
    """Small black tags with white numbers. Returns the picture and where it goes."""
    pad_x, pad_y = round(5 * scale), round(1 * scale)
    height = max(ink.shape[0] for ink in inks.values()) + 2 * pad_y
    left = min(x for _n, x, _y in marks)
    top = min(y for _n, _x, y in marks)
    right = max(x + inks[n].shape[1] + 2 * pad_x for n, x, _y in marks)
    bottom = max(y for _n, _x, y in marks) + height
    picture = np.zeros((bottom - top, right - left, 4), dtype=np.uint8)
    drawn: dict[int, NDArray[np.uint8]] = {}
    for number, x, y in marks:
        if number not in drawn:
            ink = inks[number]
            width = ink.shape[1] + 2 * pad_x
            edge = _rounded(width, height, (0, 0, width, height), 5 * scale, (0, 0))
            tag = np.zeros((height, width, 4), dtype=np.float32)
            tag[..., 3] = 0.94 * np.clip(0.5 - edge, 0, 1)
            line = 0.5 * np.clip(scale / 2 + 0.5 - np.abs(edge + scale / 2), 0, 1)
            BarPicture._add_white(tag, line)
            text = np.zeros((height, width), dtype=np.float32)
            text[pad_y : pad_y + ink.shape[0], pad_x : pad_x + ink.shape[1]] = ink
            BarPicture._add_white(tag, text)
            drawn[number] = _bytes(tag)
        tag = drawn[number]
        spot = picture[y - top : y - top + height, x - left : x - left + tag.shape[1]]
        # Later tags cover earlier ones, except in their see-through corners.
        spot[:] = np.where(tag[..., 3:] >= spot[..., 3:], tag, spot)
    return picture, left, top
