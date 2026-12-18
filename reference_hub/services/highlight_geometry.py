"""Rectangle operations in PDF page coordinates for non-stacking highlights."""

from __future__ import annotations

from collections.abc import Iterable

Rect = tuple[float, float, float, float]
EPSILON = 1e-6


def subtract_rect(rect: Rect, cover: Rect) -> list[Rect]:
    """Return the parts of rect outside cover, without overlapping pieces."""
    x0, y0, x1, y1 = rect
    cx0, cy0, cx1, cy1 = cover
    left, top = max(x0, cx0), max(y0, cy0)
    right, bottom = min(x1, cx1), min(y1, cy1)
    if right - left <= EPSILON or bottom - top <= EPSILON:
        return [rect]
    pieces = [(x0, y0, x1, top), (x0, bottom, x1, y1),
              (x0, top, left, bottom), (right, top, x1, bottom)]
    return [part for part in pieces if part[2] - part[0] > EPSILON and part[3] - part[1] > EPSILON]


def uncovered_parts(rect: Rect, covers: Iterable[Rect]) -> list[Rect]:
    parts = [rect]
    for cover in covers:
        parts = [piece for part in parts for piece in subtract_rect(part, cover)]
        if not parts:
            break
    return parts


def visible_regions(layers: list[tuple[str, list[Rect]]]) -> list[tuple[str, Rect]]:
    """Resolve overlapping colors once, with the most recent layer on top."""
    covered: list[Rect] = []
    visible: list[tuple[str, Rect]] = []
    for color, rects in reversed(layers):
        for rect in rects:
            pieces = uncovered_parts(rect, covered)
            visible.extend((color, piece) for piece in pieces)
            covered.extend(pieces)
    return visible
