"""Turn LPS geometry into backend drawing calls (works headless and live)."""

from __future__ import annotations

from autocad_mcp.backends.base import AutoCADBackend, CommandResult
from autocad_mcp.lps import standards
from autocad_mcp.lps.geometry import rect_mesh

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
            ox * k, (oy - 1.0) * k, max(width, 8.0) * k, text, height=h, layer="LPS-NOTES"
        )
        if not r.ok:
            return r
    return CommandResult(ok=True, payload=summary)
