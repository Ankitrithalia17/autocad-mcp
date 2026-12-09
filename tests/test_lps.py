"""Tests for the LPS Draw add-on (headless ezdxf backend)."""

import math

import ezdxf
import pytest

from autocad_mcp.backends.ezdxf_backend import EzdxfBackend
from autocad_mcp.lps import draw, standards
from autocad_mcp.lps.geometry import down_conductors, max_gap, nearest_on_rect_edge, rect_mesh


def test_levels_and_aliases():
    assert standards.level("II") == ("II", standards.LPL["II"])
    assert standards.level(3)[0] == "III"
    assert standards.level("lpl iv")[0] == "IV"
    with pytest.raises(ValueError):
        standards.level("V")


@pytest.mark.parametrize("w,length,m,nx,ny", [(40, 25, 10, 4, 3), (20, 20, 10, 2, 2), (5, 5, 10, 1, 1), (31, 9, 15, 3, 1)])
def test_rect_mesh_cells_never_exceed_max(w, length, m, nx, ny):
    mesh = rect_mesh(0, 0, w, length, m)
    assert mesh.cell_x <= m + 1e-9 and mesh.cell_y <= m + 1e-9
    assert len(mesh.lines) == (nx - 1) + (ny - 1)
    assert math.isclose(mesh.perimeter_length, 2 * (w + length))
    assert math.isclose(mesh.inner_length, (nx - 1) * length + (ny - 1) * w)


def test_rect_mesh_rejects_bad_input():
    with pytest.raises(ValueError):
        rect_mesh(0, 0, 0, 10, 10)


async def test_draw_mesh_headless(tmp_path):
    b = EzdxfBackend()
    await b.initialize()
    r = await draw.draw_rect_mesh(b, {"width_m": 40, "length_m": 25, "level": "II"})
    assert r.ok, r.error
    assert r.payload["cell_m"] == [10.0, 8.333]
    assert r.payload["total_conductor_m"] == 130 + 3 * 25 + 2 * 40
    out = tmp_path / "mesh.dxf"
    assert (await b.drawing_save_as_dxf(str(out))).ok
    doc = ezdxf.readfile(out)
    layers = {layer.dxf.name for layer in doc.layers}
    assert set(standards.LAYERS) <= layers
    air_lines = [e for e in doc.modelspace() if e.dxf.layer == "LPS-AIR" and e.dxftype() == "LINE"]
    assert len(air_lines) == 5


@pytest.mark.parametrize("w,length,level,expected", [(40, 25, "II", 14), (20, 10, "IV", 4), (30, 18, "III", 8)])
def test_down_conductor_count_and_spacing(w, length, level, expected):
    perimeter = [(0, 0), (w, 0), (w, length), (0, length)]
    spacing = standards.LPL[level]["down_spacing_m"]
    dcs = down_conductors(perimeter, spacing)
    assert len(dcs) == expected
    pts = [dc.point for dc in dcs]
    assert max_gap(perimeter, pts) <= spacing + 1e-9
    for corner in perimeter:  # every corner has a down conductor
        assert any(math.dist(corner, p) < 1e-9 for p in pts)
    for dc in dcs:  # test joints sit outside the roof outline
        x, y = dc.test_joint
        assert not (0 <= x <= w and 0 <= y <= length)


async def test_draw_down_conductors_headless():
    b = EzdxfBackend()
    await b.initialize()
    r = await draw.draw_down_conductors(b, {"width_m": 40, "length_m": 25, "level": "II", "height_m": 12})
    assert r.ok, r.error
    assert r.payload["down_conductors"] == 14
    assert r.payload["down_conductor_length_m"] == 168.0
    ents = list(b._msp)
    assert sum(1 for e in ents if e.dxftype() == "CIRCLE" and e.dxf.layer == "LPS-DOWN") == 14
    assert sum(1 for e in ents if e.dxftype() == "LWPOLYLINE" and e.dxf.layer == "LPS-TEST") == 14


def test_nearest_on_rect_edge():
    rect = [(-1, -1), (11, -1), (11, 6), (-1, 6)]
    assert nearest_on_rect_edge((0, 3), rect) == (-1, 3)
    assert nearest_on_rect_edge((12, 3), rect) == (11, 3)
    assert nearest_on_rect_edge((5, -0.5), rect) == (5, -1)


async def test_earthing_ring_headless():
    b = EzdxfBackend()
    await b.initialize()
    r = await draw.draw_earthing(b, {"width_m": 40, "length_m": 25, "level": "II"})
    assert r.ok, r.error
    p = r.payload
    assert p["type"] == "ring" and p["test_joints_connected"] == 14
    assert p["ring_length_m"] == 2 * (40 + 25 + 4)
    assert 0 < p["connection_length_m"] < 14 * 1.0  # each link shorter than the 1 m offset
    earth = [e for e in b._msp if e.dxf.layer == "LPS-EARTH"]
    assert sum(1 for e in earth if e.dxftype() == "LWPOLYLINE") == 1
    assert sum(1 for e in earth if e.dxftype() == "LINE") == 14


async def test_earthing_rods_headless():
    b = EzdxfBackend()
    await b.initialize()
    r = await draw.draw_earthing(b, {"width_m": 20, "length_m": 10, "level": "IV", "type": "A", "rod_length_m": 2.5})
    assert r.ok, r.error
    p = r.payload
    assert p["type"] == "rods" and p["earth_pits"] == 4 and p["rod_total_m"] == 10.0
    assert math.isclose(p["connection_length_m"], 4 * 1.5)
    assert sum(1 for e in b._msp if e.dxftype() == "CIRCLE" and e.dxf.layer == "LPS-EARTH") == 4


async def test_earthing_rejects_bad_type():
    b = EzdxfBackend()
    await b.initialize()
    r = await draw.draw_earthing(b, {"width_m": 20, "length_m": 10, "type": "mesh"})
    assert not r.ok


def _bom_dict(rows):
    return {r["Item"]: r for r in rows}


def test_bom_ring_quantities():
    from autocad_mcp.lps.bom import compute_bom

    rows, summary = compute_bom({"width_m": 40, "length_m": 25, "level": "II", "height_m": 12})
    b = _bom_dict(rows)
    assert summary["down_conductors"] == 14
    assert b["Air-termination conductor (roof mesh and perimeter)"]["Qty"] == 285.0
    assert b["Air-termination conductor (roof mesh and perimeter)"]["Qty to order"] == 300  # +5%
    assert b["Cross connectors (mesh intersections)"]["Qty"] == 6  # (4-1) x (3-1)
    assert b["T connectors (mesh to perimeter)"]["Qty"] == 10  # 2x3 + 2x2
    assert b["Down conductor (14 runs x 12 m)"]["Qty"] == 168.0
    assert b["Test joints"]["Qty"] == 14
    assert b["Ring earth electrode (type B, 1 m from wall)"]["Qty"] == 138.0
    assert [r["No."] for r in rows] == list(range(1, len(rows) + 1))


def test_bom_rods_and_files(tmp_path):
    import openpyxl

    from autocad_mcp.lps.bom import compute_bom, write_bom

    rows, summary = compute_bom({"width_m": 20, "length_m": 10, "level": "IV", "earthing": "A"})
    b = _bom_dict(rows)
    assert summary["earthing"] == "rods" and summary["rod_total_m"] == 12.0
    assert b["Earth rods (type A, 3 m each)"]["Qty"] == 4
    assert b["Earth pits with cover (600 x 600 mm)"]["Qty"] == 4
    assert "Cross connectors (mesh intersections)" not in b  # 20 x 10 at LPL IV is one cell
    xlsx = write_bom(rows, str(tmp_path / "bom.xlsx"))
    ws = openpyxl.load_workbook(xlsx).active
    assert ws["A3"].value == "No." and ws["B4"].value == rows[0]["Item"]
    csv_path = write_bom(rows, str(tmp_path / "bom.csv"))
    assert open(csv_path, encoding="utf-8").read().startswith("No.,Item,Unit,Qty")


def test_bom_rejects_bad_earthing():
    from autocad_mcp.lps.bom import compute_bom

    with pytest.raises(ValueError):
        compute_bom({"width_m": 20, "length_m": 10, "earthing": "plate"})
