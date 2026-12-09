"""Turn LPS geometry into backend drawing calls (works headless and live)."""

from __future__ import annotations

from autocad_mcp.backends.base import AutoCADBackend, CommandResult
from autocad_mcp.lps import standards
from autocad_mcp.lps.geometry import down_conductors, rect_mesh

# Drawing units per metre
UNIT_SCALE = {"mm": 1000.0, "cm": 100.0, "m": 1.0}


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
            r = await backend.create_mtext(
                tx + 1.5 * tjh, ty + 1.5 * tjh, 3.0 * k, f"{dc.tag}/TJ", height=txt, layer="LPS-NOTES"
            )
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
