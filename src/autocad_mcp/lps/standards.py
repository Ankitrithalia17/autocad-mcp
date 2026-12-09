"""Protection-level values from IEC 62305-3.

Verify against your own copy of IEC 62305-3 before relying on them.
"""

from __future__ import annotations

# mesh_m:         maximum air-termination mesh size (m x m)
# sphere_m:       rolling sphere radius (m)
# down_spacing_m: typical spacing between down conductors (m)
LPL: dict[str, dict[str, float]] = {
    "I": {"mesh_m": 5, "sphere_m": 20, "down_spacing_m": 10},
    "II": {"mesh_m": 10, "sphere_m": 30, "down_spacing_m": 10},
    "III": {"mesh_m": 15, "sphere_m": 45, "down_spacing_m": 15},
    "IV": {"mesh_m": 20, "sphere_m": 60, "down_spacing_m": 20},
}

_ALIASES = {"1": "I", "2": "II", "3": "III", "4": "IV"}


def level(name: str | int) -> tuple[str, dict[str, float]]:
    """Return (canonical name, values) for a protection level such as 'II' or 2."""
    key = str(name).strip().upper().removeprefix("LPL").strip()
    key = _ALIASES.get(key, key)
    if key not in LPL:
        raise ValueError(f"Unknown protection level {name!r}; use I, II, III or IV")
    return key, LPL[key]


# Standard LPS layers: name -> (AutoCAD colour index, linetype, description)
LAYERS: dict[str, tuple[int, str, str]] = {
    "LPS-ROOF": (8, "CONTINUOUS", "Roof outline"),
    "LPS-AIR": (1, "CONTINUOUS", "Air-termination conductors and mesh"),
    "LPS-ROD": (6, "CONTINUOUS", "Air rods"),
    "LPS-DOWN": (3, "CONTINUOUS", "Down conductors"),
    "LPS-TEST": (4, "CONTINUOUS", "Test joints"),
    "LPS-EARTH": (2, "CONTINUOUS", "Earth electrodes and pits"),
    "LPS-NOTES": (7, "CONTINUOUS", "Notes and labels"),
}
