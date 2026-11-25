"""Referencing with limit switches: $H, then the work origin from the offsets.

    home_mpos = machine position right after $H  (grbl's convention, whatever it is)
    G54       = home_mpos + offset_mm            (work origin, per axis)

So work coordinates start at 0 on the offset origin and grow forward / up,
exactly like the manual `foamcut ref` did - the switches just make it repeatable.
"""
from __future__ import annotations

from . import AXES
from .grbl import Grbl, GrblAlarm
from .machine import Homing


CLEAR_MM = 5.0        # back off this far first when a switch is already pressed

# grbl's single axis homing parser switches on the literal letters X Y Z A B C
# (system.c), not on the AXIS_n_NAME this build renames axes 3 and 4 to. So U
# is Z on the wire and V is A, however the status report spells them.
HOME_LETTER = {"X": "X", "Y": "Y", "U": "Z", "V": "A"}


def clear_switches(g: Grbl) -> list[str]:
    """Move every axis whose switch is pressed 5 mm away from it (all switches
    sit at the negative end). grbl would otherwise start $H on a pressed switch,
    pull off its 1..3 mm and give up (ALARM:8) if the switch is still open."""
    pressed = [a for a in AXES if a in g.status().get("pn", "")]
    if not pressed:
        return []
    g.command("$X")
    g.command("$20=0")                                  # jogging must be allowed in unknown position
    try:
        g.command("$J=G91 " + " ".join(f"{a}{CLEAR_MM:g}" for a in pressed) + " F100")
        g.wait_idle(timeout=60)
    finally:
        g.command("$20=1")
    still = [a for a in AXES if a in g.status().get("pn", "")]
    if still:
        raise RuntimeError(f"Endschalter {' '.join(still)} bleibt nach {CLEAR_MM:g} mm Wegfahren gedrueckt - "
                           "Schalter/Kabel pruefen")
    return pressed


def home_axes(g: Grbl, homing: Homing, timeout: float = 300.0) -> None:
    """Home one axis at a time, so a failure can name the axis.

    `$H` homes every axis of a cycle in one mask, and grbl checks them
    together: `if (!approach && (limits_get_state() & cycle_mask))` raises
    ALARM:8 (limits.c). With all four towers in one mask, one switch that does
    not clear aborts the whole run and grbl never says which one it was - on
    2026-11-25 that cost a month of guessing. One axis per command costs three
    more seek phases and buys the name.
    """
    for axis, letter in HOME_LETTER.items():
        try:
            g.command(f"$H{letter}", timeout=timeout)
        except GrblAlarm as e:        # a GrblError (homing off, bad state) is
                                      # not about this axis - let it through
            hint = ""
            if "ALARM:8" in str(e):
                hint = (f" - der Schalter war nach {homing.pulloff:g} mm Freifahren noch"
                        " gedrueckt. Schalter, Kabel, oder die Achse faehrt nicht so weit,"
                        " wie ihr befohlen wird (Schritte/mm pruefen)")
            raise RuntimeError(f"Referenzfahrt Achse {axis}: {e}{hint}") from e


def reference(g: Grbl, homing: Homing, timeout: float = 300.0) -> dict[str, float]:
    """Run the homing cycle and set G54. Returns the machine position at home."""
    clear_switches(g)
    home_axes(g, homing, timeout=timeout)
    mpos = g.status()["mpos"]
    origin = homing.work_origin(mpos)
    g.command("G10 L2 P1 " + " ".join(f"{a}{origin[a]:.3f}" for a in AXES))
    g.command("G54")
    homing.home_mpos = dict(mpos)
    return mpos


def offset_from_current(g: Grbl, homing: Homing, axis: str) -> float:
    """Offset that would make the current position this axis' work origin.

    Used in the calibration dialog: home, jog the axis to where zero should
    be (e.g. until the wire is level), press "= aktuelle Position".
    """
    if not homing.home_mpos:
        raise RuntimeError("erst Referenzfahrt, dann Offset uebernehmen")
    return round(g.status()["mpos"][axis] - homing.home_mpos[axis], 3)
