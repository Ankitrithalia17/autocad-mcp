"""Bill of materials for an LPS layout (rectangular roof).

Quantities come from the same geometry the drawing tools use, so the BOM
always matches the drawing made with the same inputs.
"""

from __future__ import annotations

import csv
import math
from pathlib import Path

from autocad_mcp.lps import standards
from autocad_mcp.lps.geometry import down_conductors, nearest_on_rect_edge, offset_rect, rect_mesh

HEADERS = ["No.", "Item", "Unit", "Qty", "Allowance %", "Qty to order"]


def _row(item: str, unit: str, qty: float, allowance: float = 0.0) -> dict:
    if unit == "m":
        qty = round(qty, 1)
        order = math.ceil(qty * (1 + allowance / 100))
    else:
        qty = int(math.ceil(qty))
        order = qty
        allowance = 0.0
    return {"Item": item, "Unit": unit, "Qty": qty, "Allowance %": allowance, "Qty to order": order}


def compute_bom(data: dict) -> tuple[list[dict], dict]:
    """data: {width_m, length_m, level, height_m?, earthing?, spacing_m?,
    ring_offset_m?, rod_length_m?, pit_offset_m?, clip_spacing_m?, allowance_pct?,
    tj_height_m?, burial_m?}

    earthing: "ring" (default), "rods" or "none". Returns (rows, summary).
    """
    lvl, values = standards.level(data.get("level", "II"))
    width, length = float(data["width_m"]), float(data["length_m"])
    if width <= 0 or length <= 0:
        raise ValueError("width_m and length_m must be positive")
    height = data.get("height_m")
    height = float(height) if height is not None else None
    spacing = float(data.get("spacing_m", values["down_spacing_m"]))
    clip = float(data.get("clip_spacing_m", 1.0))
    allow = float(data.get("allowance_pct", 5.0))
    # vertical run per earth connection: test joint height above ground + burial depth
    drop = float(data.get("tj_height_m", 1.0)) + float(data.get("burial_m", 0.5))
    earthing = str(data.get("earthing", "ring")).lower()
    earthing = {"b": "ring", "type b": "ring", "a": "rods", "type a": "rods"}.get(earthing, earthing)
    if earthing not in ("ring", "rods", "none"):
        raise ValueError('earthing must be "ring", "rods" or "none"')

    mesh = rect_mesh(0, 0, width, length, values["mesh_m"])
    nx = round(width / mesh.cell_x)
    ny = round(length / mesh.cell_y)
    perimeter = mesh.perimeter
    dcs = down_conductors(perimeter, spacing)
    n_dc = len(dcs)

    rows: list[dict] = []
    rows.append(_row("Air-termination conductor (roof mesh and perimeter)", "m", mesh.total_length, allow))
    rows.append(_row(f"Conductor clips on roof (every {clip:g} m)", "nos", mesh.total_length / clip))
    crosses = (nx - 1) * (ny - 1)
    tees = 2 * (nx - 1) + 2 * (ny - 1)
    if crosses:
        rows.append(_row("Cross connectors (mesh intersections)", "nos", crosses))
    if tees:
        rows.append(_row("T connectors (mesh to perimeter)", "nos", tees))

    if height is not None:
        rows.append(_row(f"Down conductor ({n_dc} runs x {height:g} m)", "m", n_dc * height, allow))
        rows.append(_row(f"Down conductor clips (every {clip:g} m)", "nos", n_dc * (math.floor(height / clip) + 1)))
    rows.append(_row("Roof-edge connectors (mesh to down conductor)", "nos", n_dc))
    rows.append(_row("Test joints", "nos", n_dc))

    summary: dict = {"level": lvl, "down_conductors": n_dc, "earthing": earthing}
    if earthing == "ring":
        d = float(data.get("ring_offset_m", 1.0))
        ring = offset_rect(perimeter, d)
        ring_len = 2 * (width + length + 4 * d)
        links = sum(math.dist(dc.test_joint, nearest_on_rect_edge(dc.test_joint, ring)) for dc in dcs)
        rows.append(_row(f"Ring earth electrode (type B, {d:g} m from wall)", "m", ring_len, allow))
        rows.append(_row("Earth connections (test joint to ring)", "m", links + n_dc * drop, allow))
        rows.append(_row("Ring connectors (connection to ring)", "nos", n_dc))
    elif earthing == "rods":
        rod = float(data.get("rod_length_m", 3.0))
        po = float(data.get("pit_offset_m", 1.5))
        rows.append(_row(f"Earth rods (type A, {rod:g} m each)", "nos", n_dc))
        rows.append(_row("Earth pits with cover (600 x 600 mm)", "nos", n_dc))
        rows.append(_row("Earth connections (test joint to rod)", "m", n_dc * (po + drop), allow))
        rows.append(_row("Rod-to-conductor clamps", "nos", n_dc))
        summary["rod_total_m"] = round(rod * n_dc, 2)

    for i, r in enumerate(rows, start=1):
        r["No."] = i
    summary["lines"] = len(rows)
    return rows, summary


def write_bom(rows: list[dict], path: str, title: str = "LPS bill of materials") -> str:
    """Write the BOM to .xlsx (needs openpyxl) or .csv. Returns the path written."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.suffix.lower() == ".xlsx":
        try:
            from openpyxl import Workbook
            from openpyxl.styles import Font
        except ImportError:
            p = p.with_suffix(".csv")
        else:
            wb = Workbook()
            ws = wb.active
            ws.title = "BOM"
            ws.append([title])
            ws["A1"].font = Font(bold=True, size=13)
            ws.append([])
            ws.append(HEADERS)
            for c in ws[3]:
                c.font = Font(bold=True)
            for r in rows:
                ws.append([r[h] for h in HEADERS])
            ws.append([])
            ws.append(["Quantities are estimates from the layout; check against the final design."])
            for col, w in zip("ABCDEF", (6, 52, 8, 10, 12, 14)):
                ws.column_dimensions[col].width = w
            wb.save(p)
            return str(p)
    with p.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=HEADERS)
        w.writeheader()
        for r in rows:
            w.writerow({h: r[h] for h in HEADERS})
    return str(p)
