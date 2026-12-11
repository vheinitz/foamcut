"""Test cut through a U-shaped test body, plus 1:1 paper templates (Inbox #15).

Why: on 2026-12-06 the machine seemed fine until a pupil came to cut ribs,
and an hour went into finding that Y and V did not move alike. The test body
makes that visible before a lesson: two (or three) foam plates stand across
the wire at chosen distances, joined by a base plate, and one program cuts
the same contour through all of them. Each plate then shows what the wire
did at its own place along the wire - a Y/V scale difference shows up as a
part that is taller at one plate than at the other, skew as a slanted edge.

The contour is a rectangle with a step: straight edges and right angles are
what a template can be checked against by eye. G-code and templates come
from the same `TestCut` and the same machine, so they always match.

Distances `d` are measured along the wire from the X/Y tower. What the wire
cuts there is the linear interpolation between the X/Y and the U/V contour
(the wire is straight). With `scale_uv` = 1 both towers get the same contour
(prismatic: every plate must come out identical); with `scale_uv` < 1 the U/V
contour is smaller (trapezoid: the plates differ, and the templates say how).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

from .machine import Machine
from .wing import WingPath, emit_gcode

Point = tuple[float, float]


@dataclass
class TestCut:
    width: float = 60.0         # mm, contour length along X (back to front)
    height: float = 30.0        # mm
    step_w: float = 20.0        # step cut out of the top front corner
    step_h: float = 10.0
    scale_uv: float = 1.0       # U/V contour = X/Y contour scaled by this (about its back bottom corner)
    block_x: float = 10.0       # back face of the plates, where the wire enters
    lead: float = 5.0           # straight cut from the back face to the contour
    table_y: float = 10.0       # plate bottom (base plate top) above wire zero
    margin: float = 5.0         # foam left around the contour
    thickness: float = 15.0     # plate thickness along the wire, for the cut list
    distances: list[float] = field(default_factory=lambda: [100.0, 200.0, 300.0])

    @property
    def name(self) -> str:
        kind = "prisma" if abs(self.scale_uv - 1.0) < 1e-9 else f"trapez{self.scale_uv:g}"
        return f"testschnitt_{kind}_{self.width:g}x{self.height:g}"

    # ---------------------------------------------------------------- shape --
    def contour_xy(self) -> list[Point]:
        """Nominal part outline at the X/Y tower: closed, counter-clockwise,
        starting and ending in the middle of the back edge (where the lead-in
        arrives)."""
        x0, y0 = self.block_x + self.lead, self.table_y + self.margin
        w, h, sw, sh = self.width, self.height, self.step_w, self.step_h
        ym = y0 + h / 2.0
        return [(x0, ym), (x0, y0), (x0 + w, y0), (x0 + w, y0 + h - sh), (x0 + w - sw, y0 + h - sh),
                (x0 + w - sw, y0 + h), (x0, y0 + h), (x0, ym)]

    def contour_uv(self) -> list[Point]:
        x0, y0 = self.block_x + self.lead, self.table_y + self.margin
        k = self.scale_uv
        return [(x0 + (x - x0) * k, y0 + (y - y0) * k) for x, y in self.contour_xy()]

    def check(self, machine: Machine) -> list[str]:
        errs = []
        if not (0 < self.step_w < self.width and 0 < self.step_h < self.height):
            errs.append("Stufe muss kleiner als das Rechteck sein")
        if not 0.2 <= self.scale_uv <= 1.0:
            errs.append("scale_uv zwischen 0.2 und 1")
        gap = machine.tower_gap_mm
        for d in self.distances:
            if not 0 <= d <= gap:
                errs.append(f"Abstand {d:g} mm liegt nicht zwischen den Tuermen (0..{gap:g})")
        if not self.distances:
            errs.append("mindestens ein Abstand")
        return errs


def offset_polygon(loop: list[Point], distance: float) -> list[Point]:
    """Offset a closed CCW polygon (loop[0] == loop[-1]) outward by `distance`,
    with true miter corners - a right angle stays a right angle. Collinear
    points (the start in the middle of an edge) are moved along their normal."""
    pts = loop[:-1]
    n = len(pts)

    def normal(a: Point, b: Point) -> Point:
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy)
        return (dy / length, -dx / length)                 # right of travel = outward for CCW

    out = []
    for i in range(n):
        p, a, b = pts[i], pts[i - 1], pts[(i + 1) % n]
        n1, n2 = normal(a, p), normal(p, b)
        dot = n1[0] * n2[0] + n1[1] * n2[1]
        bx, by = n1[0] + n2[0], n1[1] + n2[1]
        scale = distance / (1.0 + dot)                     # miter: |m| = d / cos(theta/2)
        out.append((p[0] + bx * scale, p[1] + by * scale))
    out.append(out[0])
    return out


def lerp(c1: list[Point], c2: list[Point], f: float) -> list[Point]:
    return [(a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f) for a, b in zip(c1, c2)]


# ---------------------------------------------------------------- program --
def build_path(tc: TestCut, machine: Machine) -> WingPath:
    gap = machine.tower_gap_mm
    k2 = machine.kerf_mm / 2.0
    t1 = offset_polygon(tc.contour_xy(), k2)               # wire path = part outline + half kerf
    t2 = offset_polygon(tc.contour_uv(), k2)
    s_a, s_b = min(tc.distances), max(tc.distances)
    if s_b - s_a < 1.0:                                    # one plate: feed refers to it and a tower
        s_a, s_b = 0.0, gap
    root, tip = lerp(t1, t2, s_a / gap), lerp(t1, t2, s_b / gap)
    ye = tc.table_y + tc.margin + tc.height / 2.0
    entry = (tc.block_x, ye)
    entry_2 = (tc.block_x, tc.table_y + tc.margin + tc.height * tc.scale_uv / 2.0)
    path = WingPath(root, tip, t1, t2, lerp([entry], [entry_2], s_a / gap)[0],
                    lerp([entry], [entry_2], s_b / gap)[0], entry, entry_2,
                    s_a, s_b, gap, (tc.block_x, tc.table_y, 0.0, 0.0),
                    root_tower=machine.wire_fixed_tower, table_y=tc.table_y)
    plate_len, plate_h = tc.lead + tc.width + tc.margin, tc.height + 2 * tc.margin
    path.min_block = (tc.block_x, tc.table_y, plate_len, plate_h, 0.0, tc.thickness)
    path.notes = [f"Testschnitt {tc.width:g} x {tc.height:g} mm mit Stufe {tc.step_w:g} x {tc.step_h:g}, "
                  + ("prismatisch (Y = V)" if abs(tc.scale_uv - 1) < 1e-9 else f"U/V-Kontur x{tc.scale_uv:g}")
                  + f", Kerf {machine.kerf_mm:g}, Platten bei d = "
                  + ", ".join(f"{d:g}" for d in tc.distances) + " mm ab X/Y-Turm"]
    return path


def gcode(tc: TestCut, machine: Machine) -> str:
    path = build_path(tc, machine)
    header = [f"; foamcut testschnitt: {tc.name}",
              f"; Vorschub {machine.cut_feed:g} mm/min, Schablonen: foamcut testcut --pdf"]
    return emit_gcode(path, machine.cut_feed, machine.wire_power, machine.warmup_s, header, machine)


def section(tc: TestCut, machine: Machine, d: float) -> tuple[list[Point], list[Point]]:
    """(part outline, wire path) the wire leaves at distance d from the X/Y tower."""
    f = d / machine.tower_gap_mm
    part = lerp(tc.contour_xy(), tc.contour_uv(), f)
    wire = lerp(offset_polygon(tc.contour_xy(), machine.kerf_mm / 2), offset_polygon(tc.contour_uv(), machine.kerf_mm / 2), f)
    return part, wire


# -------------------------------------------------------------- templates --
MM = 72.0 / 25.4


def template_pdf(tc: TestCut, machine: Machine, out: Path, stamp: str = "") -> Path:
    """A4 PDF: a cut list for the test body, then one 1:1 template per distance."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    pw, ph = A4
    c = canvas.Canvas(str(out), pagesize=A4)
    c.setTitle(f"foamcut {tc.name}")

    def text(x_mm, y_mm, s, size=10, bold=False):
        c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        c.drawString(x_mm * MM, y_mm * MM, s)

    def scale_check(y_mm):
        """100 mm line and a 50 mm square: measure them before trusting the page."""
        c.setLineWidth(0.6); c.setDash()
        c.line(20 * MM, y_mm * MM, 120 * MM, y_mm * MM)
        for x in (20, 120):
            c.line(x * MM, (y_mm - 2) * MM, x * MM, (y_mm + 2) * MM)
        text(20, y_mm + 3, "100 mm - nachmessen!", 8)
        c.rect(140 * MM, (y_mm - 2) * MM, 50 * MM, 50 * MM)
        text(141, y_mm + 49, "50 x 50 mm", 8)
        text(20, y_mm - 7, "In Originalgroesse drucken (100 %, NICHT 'an Seite anpassen').", 9, bold=True)

    # ---- page 1: cut list
    plate_len, plate_h = tc.lead + tc.width + tc.margin, tc.height + 2 * tc.margin
    if tc.scale_uv < 1:
        plate_len = max(plate_len, tc.lead + tc.width + tc.margin)
    span = max(tc.distances) - min(tc.distances)
    y = 275
    text(20, y, f"Testkoerper {tc.name}", 14, bold=True); y -= 8
    if stamp:
        text(20, y, stamp, 8); y -= 6
    lines = [
        f"Kontur: Rechteck {tc.width:g} x {tc.height:g} mm, Stufe oben vorn {tc.step_w:g} x {tc.step_h:g} mm, "
        + ("an beiden Tuermen gleich." if abs(tc.scale_uv - 1) < 1e-9 else f"am U/V-Turm x{tc.scale_uv:g}."),
        f"Abstaende d entlang des Drahts ab dem X/Y-Turm: " + ", ".join(f"{d:g}" for d in tc.distances) + " mm.",
        "",
        "Zuschnitt:",
        f"  {len(tc.distances)} Platten, je {plate_len:g} mm lang (in X) x {plate_h:g} mm hoch x {tc.thickness:g} mm dick",
        f"  1 Bodenplatte, {plate_len:g} mm (in X) x {span + tc.thickness:g} mm (entlang des Drahts)",
        "  Platten senkrecht auf die Bodenplatte, quer zum Draht, an den Abstaenden d (Plattenmitte).",
        "",
        "Aufstellen:",
        f"  Plattenrueckseite bei X = {tc.block_x:g} mm, Plattenunterkante (Tisch) bei Y = {tc.table_y:g} mm,",
        "  jeweils ab Arbeitsnull. Dort taucht der Draht ein.",
        "",
        "Pruefen:",
        "  Jede Platte gibt ein Teil (innen) und ein Restloch. Die Schablone mit ihrem d an das Teil legen.",
        "  Durchgezogene Linie = Soll-Teil. Gestrichelt = Drahtmitte (Kerf/2 weiter aussen).",
        "  Prismatisch: alle Teile gleich. Ist eins hoeher oder breiter als das andere, fahren Y/V bzw. X/U",
        "  verschieden weit. Schraege statt rechter Winkel: eine Achse verliert Schritte.",
        f"  Kerf in machine.json: {machine.kerf_mm:g} mm - Teil zu klein = Kerf groesser als eingestellt.",
    ]
    for s in lines:
        text(20, y, s, 9); y -= 5.2
    scale_check(60)
    c.showPage()

    # ---- one template per distance
    for d in tc.distances:
        part, wire = section(tc, machine, d)
        xs = [p[0] for p in wire]; ys = [p[1] for p in wire]
        # place the plate's back bottom corner (block_x, table_y) at a fixed spot on the page
        ox, oy = 30 - tc.block_x, 140 - tc.table_y

        def P(p):
            return ((p[0] + ox) * MM, (p[1] + oy) * MM)

        text(20, 275, f"Schablone d = {d:g} mm ab X/Y-Turm", 14, bold=True)
        text(20, 268, f"{tc.name}   Kerf {machine.kerf_mm:g} mm   Turmabstand {machine.tower_gap_mm:g} mm", 9)
        if stamp:
            text(20, 263, stamp, 8)
        w = max(p[0] for p in part) - min(p[0] for p in part)
        h = max(p[1] for p in part) - min(p[1] for p in part)
        text(20, 257, f"Soll-Teil: {w:.1f} mm lang (X) x {h:.1f} mm hoch", 10)
        # plate outline (thin) and reference lines
        c.setLineWidth(0.3); c.setDash(2, 2)
        c.rect(*P((tc.block_x, tc.table_y)), plate_len * MM, plate_h * MM)
        # wire path (dashed), part (solid)
        c.setLineWidth(0.4); c.setDash(3, 2)
        pth = c.beginPath(); pth.moveTo(*P(wire[0]))
        for q in wire[1:]:
            pth.lineTo(*P(q))
        c.drawPath(pth)
        c.setLineWidth(0.8); c.setDash()
        pth = c.beginPath(); pth.moveTo(*P(part[0]))
        for q in part[1:]:
            pth.lineTo(*P(q))
        pth.close(); c.drawPath(pth)
        # orientation
        text(30 + plate_len + 3, 140 + plate_h / 2, "vorne  (+X) ->", 9)
        text(30, 140 + plate_h + 3, "oben", 9)
        text(30, 140 - 5, f"Plattenrueckseite X={tc.block_x:g} / Unterkante Y={tc.table_y:g}", 8)
        text(20, 110, "Papier darf gewendet werden: die Stufe liegt am Teil oben vorn, die gerade Kante hinten.", 8)
        scale_check(60)
        c.showPage()
    c.save()
    return out
