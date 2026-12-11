"""Golden files: the G-code of fixed reference programs, compared byte for byte.

Inbox #15 (2026-12-07): after every software change, before a lesson, the
programs the children cut must come out exactly as before. A change here is
not automatically wrong - but it must be looked at, not discovered at the
machine. After checking a deliberate change, refresh with

    FOAMCUT_UPDATE_GOLDEN=1 python3 -m pytest tests/test_golden.py

and commit the new files together with the change that caused them.
"""
import os
from pathlib import Path

import pytest

from foamcut.machine import Machine
from foamcut.wing import TEMPLATE, WingSpec, generate

ROOT = Path(__file__).resolve().parents[2]
GOLDEN = Path(__file__).parent / "golden"
UPDATE = os.environ.get("FOAMCUT_UPDATE_GOLDEN") == "1"


def _machine() -> Machine:
    """This machine as of 2026-12-06, frozen so the files do not follow machine.json."""
    m = Machine()
    m.steps_per_mm = {"X": 200.0, "Y": 1600.0, "U": 200.0, "V": 1600.0}
    m.max_rate = {a: 600.0 for a in "XYUV"}
    m.travel_mm = {"X": 218.0, "Y": 120.0, "U": 218.0, "V": 127.0}
    m.tower_gap_mm, m.tower_gap_measured, m.wire_fixed_tower = 615.0, True, 2
    m.kerf_mm, m.cut_feed, m.wire_power, m.warmup_s = 1.0, 150.0, 6, 3.0
    return m


def _rib(chord):
    s = WingSpec.parse(TEMPLATE)
    for k, v in dict(root_airfoil="clarky.dat", tip_airfoil="", root_chord=chord, tip_chord=chord,
                     mode="Rippen", ribs=8, rib_thick=5, panel=100, block_x=10, table_y=10,
                     lead=5, margin=3, points=160).items():
        setattr(s, k, v)
    return s


def _trapezoid():
    s = WingSpec.parse(TEMPLATE)
    for k, v in dict(root_airfoil="clarky.dat", tip_airfoil="", root_chord=120, tip_chord=80,
                     panel=200, block_x=10, table_y=10, lead=5, margin=3, points=60).items():
        setattr(s, k, v)
    return s


CASES = {
    "rippe_50": lambda: _rib(50),
    "rippe_120": lambda: _rib(120),
    "rippe_140": lambda: _rib(140),
    "trapez_120_80": _trapezoid,
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_reference_program_is_unchanged(name):
    code, _ = generate(CASES[name](), _machine(), ROOT / "airfoil")
    path = GOLDEN / f"{name}.nc"
    if UPDATE or not path.exists():
        path.write_text(code)
        if not UPDATE:
            pytest.fail(f"{path.name} neu angelegt - pruefen und einchecken")
    assert code == path.read_text(), (
        f"{name}: erzeugter G-Code weicht von tests/golden/{name}.nc ab. Absicht? "
        "Dann pruefen und mit FOAMCUT_UPDATE_GOLDEN=1 neu schreiben.")
