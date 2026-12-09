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


@dataclass
class DownConductor:
    """A down conductor position on the roof edge, with its test joint (metres).

    direction is the unit vector pointing out of the building: square to the
    wall on a straight edge, along the corner bisector at a corner.
    """

    tag: str
    point: Point
    test_joint: Point
    direction: Point = (0.0, 0.0)


def _unit(v: Point) -> Point:
    d = math.hypot(*v) or 1.0
    return (v[0] / d, v[1] / d)


def _outward_normals(perimeter: list[Point]) -> list[Point]:
    """Outward unit normal of each edge i (perimeter[i] -> perimeter[i+1])."""
    n = len(perimeter)
    area2 = sum(
        perimeter[i][0] * perimeter[(i + 1) % n][1] - perimeter[(i + 1) % n][0] * perimeter[i][1]
        for i in range(n)
    )
    sign = 1.0 if area2 > 0 else -1.0  # counter-clockwise outline -> right-hand normal
    normals = []
    for i in range(n):
        a, b = perimeter[i], perimeter[(i + 1) % n]
        normals.append(_unit((sign * (b[1] - a[1]), -sign * (b[0] - a[0]))))
    return normals


def perimeter_points(perimeter: list[Point], max_spacing: float) -> list[Point]:
    """Points around a closed outline: every corner, plus evenly spaced points
    on each edge so that no gap along the edge exceeds max_spacing."""
    return [p for p, _ in _perimeter_points_with_dirs(perimeter, max_spacing)]


def _perimeter_points_with_dirs(perimeter: list[Point], max_spacing: float) -> list[tuple[Point, Point]]:
    if max_spacing <= 0:
        raise ValueError("max_spacing must be positive")
    normals = _outward_normals(perimeter)
    out: list[tuple[Point, Point]] = []
    n = len(perimeter)
    for i in range(n):
        a, b = perimeter[i], perimeter[(i + 1) % n]
        edge = math.dist(a, b)
        segs = max(1, math.ceil(round(edge / max_spacing, 9)))
        for k in range(segs):
            t = k / segs
            p = (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
            if k == 0:  # corner: bisect the two edge normals
                prev = normals[i - 1]
                d = _unit((prev[0] + normals[i][0], prev[1] + normals[i][1]))
            else:
                d = normals[i]
            out.append((p, d))
    return out


def down_conductors(
    perimeter: list[Point], max_spacing: float, tj_offset: float = 0.8
) -> list[DownConductor]:
    """Down conductors at every corner and along each edge at no more than
    max_spacing, each with a test joint offset outward from the building."""
    out: list[DownConductor] = []
    for i, (p, d) in enumerate(_perimeter_points_with_dirs(perimeter, max_spacing), start=1):
        tj = (p[0] + tj_offset * d[0], p[1] + tj_offset * d[1])
        out.append(DownConductor(tag=f"DC{i}", point=p, test_joint=tj, direction=d))
    return out


def max_gap(perimeter: list[Point], points: list[Point]) -> float:
    """Largest distance along the outline between consecutive points."""
    # walk the outline, measuring arc length to each point
    edges = []
    n = len(perimeter)
    total = 0.0
    for i in range(n):
        a, b = perimeter[i], perimeter[(i + 1) % n]
        edges.append((a, b, total))
        total += math.dist(a, b)

    def pos(p: Point) -> float:
        for a, b, start in edges:
            ab = math.dist(a, b)
            if abs(math.dist(a, p) + math.dist(p, b) - ab) < 1e-6:
                return start + math.dist(a, p)
        raise ValueError("point not on outline")

    s = sorted(pos(p) for p in points)
    gaps = [b - a for a, b in zip(s, s[1:])] + [total - s[-1] + s[0]]
    return max(gaps)


def offset_rect(perimeter: list[Point], d: float) -> list[Point]:
    """Axis-aligned rectangle grown outward by d on every side."""
    xs, ys = [p[0] for p in perimeter], [p[1] for p in perimeter]
    x0, x1, y0, y1 = min(xs) - d, max(xs) + d, min(ys) - d, max(ys) + d
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def nearest_on_rect_edge(p: Point, rect: list[Point]) -> Point:
    """Closest point on the boundary of an axis-aligned rectangle."""
    xs, ys = [q[0] for q in rect], [q[1] for q in rect]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    cx, cy = min(max(p[0], x0), x1), min(max(p[1], y0), y1)
    if (cx, cy) != p:  # outside: clamped point is on the edge
        return (cx, cy)
    # inside: move to the nearest side
    d = {"l": p[0] - x0, "r": x1 - p[0], "b": p[1] - y0, "t": y1 - p[1]}
    side = min(d, key=d.get)
    return {"l": (x0, p[1]), "r": (x1, p[1]), "b": (p[0], y0), "t": (p[0], y1)}[side]

