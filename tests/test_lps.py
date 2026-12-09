"""Tests for the LPS Draw add-on (headless ezdxf backend)."""

import math

import ezdxf
import pytest

from autocad_mcp.backends.ezdxf_backend import EzdxfBackend
from autocad_mcp.lps import draw, standards
from autocad_mcp.lps.geometry import rect_mesh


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
