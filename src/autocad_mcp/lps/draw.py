"""Turn LPS geometry into backend drawing calls (works headless and live)."""

from __future__ import annotations

import math

from autocad_mcp.backends.base import AutoCADBackend, CommandResult
from autocad_mcp.lps import standards
from autocad_mcp.lps.geometry import (
    down_conductors,
    nearest_on_rect_edge,
    offset_rect,
    rect_mesh,
)

# Drawing units per metre
UNIT_SCALE = {"mm": 1000.0, "cm": 100.0, "m": 1.0}


def _label_at(anchor, direction, gap: float, text: str, h: float):
    """Top-left insert for a label beside anchor, on the side facing away from
    the building (metres). Keeps labels off the symbols they name."""
    w = len(text) * h * 0.75
    dx, dy = direction
    if dx < -0.3:
        x = anchor[0] - gap - w
    elif dx > 0.3:
        x = anchor[0] + gap
    else:
        x = anchor[0] - w / 2
    if dy > 0.3:
        y = anchor[1] + gap + h
    elif dy < -0.3:
        y = anchor[1] - gap
    else:
        y = anchor[1] + h / 2
    return x, y


async def setup_layers(backend: AutoCADBackend) -> CommandResult:
    created = []
    for name, (color, linetype, _desc) in standards.LAYERS.items():
        r = await backend.layer_create(name, color, linetype)
        if not r.ok:
            return r
        created.append(name)
    return CommandResult(ok=True, payload={"layers": created})


async def draw_rect_mesh(backend: AutoCADBackend, data: dict) -> CommandResult:
    """data: {width_m, length_m, level, x?, y?, units?, label?}

    x and y are the roof's lower-left corner in drawing units.
    """
    units = data.get("units", "mm")
    if units not in UNIT_SCALE:
        return CommandResult(ok=False, error=f"units must be one of {sorted(UNIT_SCALE)}")
    k = UNIT_SCALE[units]
    lvl, values = standards.level(data.get("level", "II"))
    width, length = float(data["width_m"]), float(data["length_m"])
    ox, oy = float(data.get("x", 0)) / k, float(data.get("y", 0)) / k

    mesh = rect_mesh(ox, oy, width, length, values["mesh_m"])

    r = await setup_layers(backend)
    if not r.ok:
        return r

    def s(p):
        return [p[0] * k, p[1] * k]

    r = await backend.create_polyline([s(p) for p in mesh.perimeter], closed=True, layer="LPS-ROOF")
    if not r.ok:
        return r
    r = await backend.create_polyline([s(p) for p in mesh.perimeter], closed=True, layer="LPS-AIR")
    if not r.ok:
        return r
    for a, b in mesh.lines:
        (x1, y1), (x2, y2) = s(a), s(b)
        r = await backend.create_line(x1, y1, x2, y2, layer="LPS-AIR")
        if not r.ok:
            return r

    summary = {
        "level": lvl,
        "max_mesh_m": values["mesh_m"],
        "cell_m": [round(mesh.cell_x, 3), round(mesh.cell_y, 3)],
        "perimeter_conductor_m": round(mesh.perimeter_length, 2),
        "mesh_conductor_m": round(mesh.inner_length, 2),
        "total_conductor_m": round(mesh.total_length, 2),
        "units": units,
    }
    if data.get("label", True):
        text = (
            f"AIR-TERMINATION MESH - LPL {lvl}\\P"
            f"Max mesh {values['mesh_m']:g} x {values['mesh_m']:g} m, "
            f"actual {mesh.cell_x:.2f} x {mesh.cell_y:.2f} m\\P"
            f"Conductor length approx. {mesh.total_length:.1f} m"
        )
        h = 0.35 * k
        r = await backend.create_mtext(
            ox * k, (oy - 2.5) * k, max(width, 8.0) * k, text, height=h, layer="LPS-NOTES"
        )
        if not r.ok:
            return r
    return CommandResult(ok=True, payload=summary)


async def draw_down_conductors(backend: AutoCADBackend, data: dict) -> CommandResult:
    """data: {width_m, length_m, level, height_m?, x?, y?, units?, labels?}

    Places down conductors at every roof corner and along each edge at no more
    than the typical spacing for the protection level, each with a test joint
    just outside the building. x, y = roof lower-left corner in drawing units.
    """
    units = data.get("units", "mm")
    if units not in UNIT_SCALE:
        return CommandResult(ok=False, error=f"units must be one of {sorted(UNIT_SCALE)}")
    k = UNIT_SCALE[units]
    lvl, values = standards.level(data.get("level", "II"))
    width, length = float(data["width_m"]), float(data["length_m"])
    if width <= 0 or length <= 0:
        return CommandResult(ok=False, error="width_m and length_m must be positive")
    ox, oy = float(data.get("x", 0)) / k, float(data.get("y", 0)) / k
    height = data.get("height_m")
    spacing = float(data.get("spacing_m", values["down_spacing_m"]))

    perimeter = [(ox, oy), (ox + width, oy), (ox + width, oy + length), (ox, oy + length)]
    dcs = down_conductors(perimeter, spacing)

    r = await setup_layers(backend)
    if not r.ok:
        return r

    sym = 0.3 * k  # down conductor symbol radius
    tjh = 0.25 * k  # test joint half-size
    txt = 0.3 * k
    for dc in dcs:
        px, py = dc.point[0] * k, dc.point[1] * k
        tx, ty = dc.test_joint[0] * k, dc.test_joint[1] * k
        for step in (
            backend.create_circle(px, py, sym, layer="LPS-DOWN"),
            backend.create_line(px, py, tx, ty, layer="LPS-DOWN"),
            backend.create_polyline(
                [[tx - tjh, ty - tjh], [tx + tjh, ty - tjh], [tx + tjh, ty + tjh], [tx - tjh, ty + tjh]],
                closed=True, layer="LPS-TEST",
            ),
        ):
            r = await step
            if not r.ok:
                return r
        if data.get("labels", True):
            label = f"{dc.tag}/TJ"
            side = (dc.direction[1], -dc.direction[0])  # beside the joint, not on the pit line
            lx, ly = _label_at(dc.test_joint, side, 0.4, label, 0.3)
            r = await backend.create_mtext(lx * k, ly * k, 3.0 * k, label, height=txt, layer="LPS-NOTES")
            if not r.ok:
                return r

    summary = {
        "level": lvl,
        "max_spacing_m": spacing,
        "down_conductors": len(dcs),
        "test_joints": len(dcs),
        "positions_m": [[dc.tag, round(dc.point[0], 3), round(dc.point[1], 3)] for dc in dcs],
        "units": units,
    }
    if height is not None:
        summary["height_m"] = float(height)
        summary["down_conductor_length_m"] = round(len(dcs) * float(height), 2)
    return CommandResult(ok=True, payload=summary)


EARTHING_NOTE = (
    "Check the minimum electrode length l1 for the protection level and soil "
    "resistivity against IEC 62305-3 (Figure 3) before issue."
)


async def draw_earthing(backend: AutoCADBackend, data: dict) -> CommandResult:
    """data: {width_m, length_m, level, type?, spacing_m?, ring_offset_m?,
    rod_length_m?, pit_offset_m?, x?, y?, units?, labels?}

    type "ring" (IEC type B, default): a ring electrode around the building at
    ring_offset_m (default 1 m) from the wall, joined to every test joint.
    type "rods" (IEC type A): an earth pit with a vertical rod of rod_length_m
    (default 3 m) outside each test joint, at pit_offset_m (default 1.5 m).
    Down conductor positions follow the same rules as down_conductors.
    """
    units = data.get("units", "mm")
    if units not in UNIT_SCALE:
        return CommandResult(ok=False, error=f"units must be one of {sorted(UNIT_SCALE)}")
    kind = str(data.get("type", "ring")).lower()
    if kind in ("b", "type b"):
        kind = "ring"
    if kind in ("a", "type a"):
        kind = "rods"
    if kind not in ("ring", "rods"):
        return CommandResult(ok=False, error='type must be "ring" (type B) or "rods" (type A)')
    k = UNIT_SCALE[units]
    lvl, values = standards.level(data.get("level", "II"))
    width, length = float(data["width_m"]), float(data["length_m"])
    if width <= 0 or length <= 0:
        return CommandResult(ok=False, error="width_m and length_m must be positive")
    ox, oy = float(data.get("x", 0)) / k, float(data.get("y", 0)) / k
    spacing = float(data.get("spacing_m", values["down_spacing_m"]))

    perimeter = [(ox, oy), (ox + width, oy), (ox + width, oy + length), (ox, oy + length)]
    dcs = down_conductors(perimeter, spacing)

    r = await setup_layers(backend)
    if not r.ok:
        return r

    def s(p):
        return [p[0] * k, p[1] * k]

    async def run(*steps):
        for step in steps:
            res = await step
            if not res.ok:
                return res
        return None

    summary: dict = {"level": lvl, "type": kind, "test_joints_connected": len(dcs), "units": units}
    links = 0.0
    if kind == "ring":
        d = float(data.get("ring_offset_m", 1.0))
        ring = offset_rect(perimeter, d)
        err = await run(backend.create_polyline([s(p) for p in ring], closed=True, layer="LPS-EARTH"))
        if err:
            return err
        for dc in dcs:
            q = nearest_on_rect_edge(dc.test_joint, ring)
            links += math.dist(dc.test_joint, q)
            (x1, y1), (x2, y2) = s(dc.test_joint), s(q)
            err = await run(backend.create_line(x1, y1, x2, y2, layer="LPS-EARTH"))
            if err:
                return err
        ring_len = 2 * (width + length + 4 * d)
        summary.update({
            "ring_offset_m": d,
            "ring_length_m": round(ring_len, 2),
            "connection_length_m": round(links, 2),
            "earth_conductor_total_m": round(ring_len + links, 2),
        })
        note_y = oy + length + d + 2.5
    else:
        rod = float(data.get("rod_length_m", 3.0))
        po = float(data.get("pit_offset_m", 1.5))
        half = 0.3  # 600 x 600 mm earth pit chamber
        for dc in dcs:
            pit = (dc.test_joint[0] + po * dc.direction[0], dc.test_joint[1] + po * dc.direction[1])
            links += math.dist(dc.test_joint, pit)
            px, py = s(pit)
            h = half * k
            err = await run(
                backend.create_line(*s(dc.test_joint), px, py, layer="LPS-EARTH"),
                backend.create_polyline(
                    [[px - h, py - h], [px + h, py - h], [px + h, py + h], [px - h, py + h]],
                    closed=True, layer="LPS-EARTH",
                ),
                backend.create_circle(px, py, 0.12 * k, layer="LPS-EARTH"),
                backend.create_line(px - h, py - h, px + h, py + h, layer="LPS-EARTH"),
                backend.create_line(px - h, py + h, px + h, py - h, layer="LPS-EARTH"),
            )
            if err:
                return err
            if data.get("labels", True):
                label = f"EP{dc.tag[2:]}"
                lx, ly = _label_at(pit, dc.direction, 0.45, label, 0.3)
                err = await run(backend.create_mtext(
                    lx * k, ly * k, 3.0 * k, label, height=0.3 * k, layer="LPS-NOTES"
                ))
                if err:
                    return err
        summary.update({
            "earth_pits": len(dcs),
            "rods": len(dcs),
            "rod_length_m": rod,
            "rod_total_m": round(rod * len(dcs), 2),
            "connection_length_m": round(links, 2),
        })
        note_y = oy + length + 0.8 + po + 2.5
    summary["note"] = EARTHING_NOTE
    if data.get("labels", True):
        title = "EARTH TERMINATION - TYPE B RING" if kind == "ring" else "EARTH TERMINATION - TYPE A RODS"
        err = await run(backend.create_mtext(
            ox * k, note_y * k, max(width, 8.0) * k, f"{title}\\P{EARTHING_NOTE}",
            height=0.35 * k, layer="LPS-NOTES",
        ))
        if err:
            return err
    return CommandResult(ok=True, payload=summary)
