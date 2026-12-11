"""Test body cut and its templates (Inbox #15)."""
import math

import pytest

from foamcut import testcut as tcm
from foamcut.gcode import Program
from foamcut.machine import Machine


def _machine(kerf=1.0):
    m = Machine()
    m.tower_gap_mm, m.kerf_mm, m.cut_feed = 615.0, kerf, 150.0
    m.steps_per_mm = {"X": 200.0, "Y": 1600.0, "U": 200.0, "V": 1600.0}
    m.max_rate = {a: 600.0 for a in "XYUV"}
    return m


def _moves(code):
    import re
    pos, out = {}, []
    for line in code.splitlines():
        line = line.split(";")[0]
        if line.startswith(("G0", "G1")):
            pos.update({a: float(v) for a, v in re.findall(r"([XYUV])(-?[\d.]+)", line)})
            out.append(dict(pos))
    return out


def test_prismatic_cut_moves_both_towers_alike():
    code = tcm.gcode(tcm.TestCut(), _machine())
    for p in _moves(code):
        assert p.get("X") == p.get("U") and p.get("Y") == p.get("V")
    assert not Program.parse(code).errors


def test_offset_keeps_right_angles_and_moves_edges_by_half_kerf():
    tc = tcm.TestCut()
    part, wire = tcm.section(tc, _machine(kerf=2.0), 200.0)
    xs, ys = [p[0] for p in part], [p[1] for p in part]
    wx, wy = [p[0] for p in wire], [p[1] for p in wire]
    assert min(wx) == pytest.approx(min(xs) - 1.0) and max(wx) == pytest.approx(max(xs) + 1.0)
    assert min(wy) == pytest.approx(min(ys) - 1.0) and max(wy) == pytest.approx(max(ys) + 1.0)
    # the inner corner of the step: still axis-parallel edges around it
    for a, b in zip(wire, wire[1:]):
        assert a[0] == pytest.approx(b[0]) or a[1] == pytest.approx(b[1])


def test_trapezoid_sections_interpolate_between_the_towers():
    m = _machine(kerf=0.0)
    tc = tcm.TestCut(scale_uv=0.5)
    h = lambda d: (lambda pts: max(p[1] for p in pts) - min(p[1] for p in pts))(tcm.section(tc, m, d)[0])
    assert h(0.0) == pytest.approx(30.0)
    assert h(615.0) == pytest.approx(15.0)
    assert h(307.5) == pytest.approx(22.5)


def test_bad_parameters_are_refused():
    assert tcm.TestCut(distances=[700.0]).check(_machine())
    assert tcm.TestCut(step_w=80.0).check(_machine())
    assert not tcm.TestCut().check(_machine())


def test_template_pdf_has_a_cut_list_and_one_page_per_distance(tmp_path):
    pytest.importorskip("reportlab")
    out = tcm.template_pdf(tcm.TestCut(distances=[100.0, 250.0]), _machine(), tmp_path / "t.pdf")
    data = out.read_bytes()
    assert data.startswith(b"%PDF")
    assert b"/Count 3" in data                    # cut list + two templates
