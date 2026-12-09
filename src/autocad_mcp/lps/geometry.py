"""Pure geometry for LPS layouts. No AutoCAD calls, so it is easy to test."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

Point = tuple[float, float]


@dataclass
class Mesh:
    """An air-termination mesh over a rectangular roof (units: metres)."""

    perimeter: list[Point]
    lines: list[tuple[Point, Point]] = field(default_factory=list)
    cell_x: float = 0.0
    cell_y: float = 0.0

    @property
    def perimeter_length(self) -> float:
        pts = self.perimeter + [self.perimeter[0]]
        return sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))

    @property
    def inner_length(self) -> float:
        return sum(math.dist(a, b) for a, b in self.lines)

    @property
    def total_length(self) -> float:
        return self.perimeter_length + self.inner_length


def rect_mesh(x: float, y: float, width: float, length: float, max_mesh: float) -> Mesh:
    """Mesh a width x length roof whose lower-left corner is (x, y).

    The roof is split into equal cells no larger than max_mesh in either
    direction, with conductors on the perimeter and on every cell boundary.
    """
    if width <= 0 or length <= 0:
        raise ValueError("width and length must be positive")
    if max_mesh <= 0:
        raise ValueError("max_mesh must be positive")

    nx = max(1, math.ceil(round(width / max_mesh, 9)))
    ny = max(1, math.ceil(round(length / max_mesh, 9)))
    cx, cy = width / nx, length / ny

    perimeter = [(x, y), (x + width, y), (x + width, y + length), (x, y + length)]
    lines: list[tuple[Point, Point]] = []
    for i in range(1, nx):
        xi = x + i * cx
        lines.append(((xi, y), (xi, y + length)))
    for j in range(1, ny):
        yj = y + j * cy
        lines.append(((x, yj), (x + width, yj)))
    return Mesh(perimeter=perimeter, lines=lines, cell_x=cx, cell_y=cy)
