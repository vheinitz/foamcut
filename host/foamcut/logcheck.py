"""Replay a program run from logs/gui-*.log against its G-code and settings.

2026-12-11, Dev: "Vergleiche logs der fahrt mit gcode und einstellungen um zu
finden warum anders faehrt als gedacht". The chain has four links and each
one can be checked from the log:

1. settings  - the $$ the board ran with vs. machine.json (steps/mm, $3)
2. program   - the lines sent vs. the G-code file (or the copy in logs/programs)
3. origin    - G54 vs. switch position + offset from machine.json
4. motion    - every status report during the run (MPos - G54 = WPos) vs.
               the path the sent lines describe

What the log can NOT show is what the motors physically did: grbl reports
the steps it put out, not the distance travelled. If all four links are
clean and the part still comes out wrong, the cause is between the step
pin and the foam (driver, motor, coupling, noise on the step/dir lines).
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

AXES = "XYUV"
_TS = r"^(\d\d:\d\d:\d\d\.\d{3}) "
_SENT = re.compile(_TS + r"\s+\[(\d+)/(\d+)\] (.*)$")
_STATUS = re.compile(_TS + r"= (\S+)\s+MPos ((?:[XYUV]-?[\d.]+ ?)+)(?: F([\d.]+))?(?: Pn:(\S+))?")
_SETTINGS = re.compile(_TS + r"\$\$ (.*)$")
_G54 = re.compile(_TS + r"G54 (.*)$")
_START = re.compile(_TS + r"(?:> Start |PROGRAMM )(\S+)(?:.*Kopie: (.*))?$")
_HOME = re.compile(_TS + r"Referenzfahrt fertig\. Maschinenposition am Schalter: (.*)$")
_WORDS = re.compile(r"([A-Z])(-?\d+(?:\.\d*)?)")


def _axes(text: str) -> dict[str, float]:
    return {a: float(v) for a, v in re.findall(r"([XYUV])(-?[\d.]+)", text)}


@dataclass
class Run:
    name: str = ""
    start: str = ""
    copy: str = ""
    settings: dict[int, float] = field(default_factory=dict)
    g54: dict[str, float] = field(default_factory=dict)
    g54_source: str = ""
    home: dict[str, float] = field(default_factory=dict)
    sent: list[tuple[int, str, str]] = field(default_factory=list)       # (index, line, time)
    status: list[tuple[str, str, dict, str]] = field(default_factory=list)  # (time, state, mpos, pn)
    events: list[str] = field(default_factory=list)


def parse(text: str) -> list[Run]:
    """Split a day log into program runs, each with the settings and origin
    that were in force when it started."""
    runs: list[Run] = []
    settings: dict[int, float] = {}
    g54: dict[str, float] = {}
    home: dict[str, float] = {}
    cur: Run | None = None
    for line in text.splitlines():
        if m := _SETTINGS.match(line):
            settings = {int(k): float(v) for k, v in re.findall(r"\$(\d+)=(-?[\d.]+)", m.group(2))}
        elif m := _G54.match(line):
            g54 = _axes(m.group(2))
        elif m := _HOME.match(line):
            home = _axes(m.group(2))
        elif m := _START.match(line):
            if cur and cur.name == m.group(2) and not cur.sent:
                cur.copy = cur.copy or (m.group(3) or "")
                continue
            cur = Run(name=m.group(2), start=m.group(1), copy=m.group(3) or "", settings=dict(settings),
                      g54=dict(g54), g54_source="Log ($#)" if g54 else "", home=dict(home))
            runs.append(cur)
        elif cur is None:
            continue
        elif m := _SENT.match(line):
            cur.sent.append((int(m.group(2)), m.group(4).strip(), m.group(1)))
        elif m := _STATUS.match(line):
            cur.status.append((m.group(1), m.group(2), _axes(m.group(3)), m.group(5) or ""))
        elif "ENDSCHALTER" in line or "abgebrochen" in line or "antwortet nicht" in line:
            cur.events.append(line)
    return runs


def program_path(lines: list[str]) -> list[tuple[dict[str, float], str]]:
    """Absolute XYUV after each motion line (G90 assumed - foamcut writes it)."""
    pos = {a: 0.0 for a in AXES}
    out = []
    for raw in lines:
        code = raw.split(";", 1)[0].strip().upper()
        words = dict(_WORDS.findall(code))
        if not any(a in words for a in AXES) or "G" not in words and not code.startswith(("X", "Y", "U", "V")):
            continue
        if words.get("G", "").lstrip("0") in ("4", "10", "92", "53", "28", "30"):
            continue
        for a in AXES:
            if a in words:
                pos[a] = float(words[a])
        out.append((dict(pos), code))
    return out


def _nearest(path: list[dict[str, float]], p: dict[str, float]) -> tuple[float, dict[str, float]]:
    """Closest point to p on the 4D polyline, and the per-axis difference."""
    best, diff = math.inf, {}
    for a, b in zip(path, path[1:]):
        d = [b[k] - a[k] for k in AXES]
        n2 = sum(x * x for x in d)
        t = 0.0 if n2 == 0 else max(0.0, min(1.0, sum((p[k] - a[k]) * d[i] for i, k in enumerate(AXES)) / n2))
        q = {k: a[k] + t * d[i] for i, k in enumerate(AXES)}
        dist = math.sqrt(sum((p[k] - q[k]) ** 2 for k in AXES))
        if dist < best:
            best, diff = dist, {k: p[k] - q[k] for k in AXES}
    return best, diff


def check(run: Run, machine: dict | None, gcode: list[str] | None, tol: float = 0.05) -> list[str]:
    out = [f"Lauf {run.name}, Start {run.start}, {len(run.sent)} Zeilen gesendet, "
           f"{len(run.status)} Statusmeldungen"]
    bad = 0

    # 1. settings
    if not run.settings:
        out.append("1 Settings: nicht im Log (Log von vor 2026-12-11) - nicht pruefbar")
    elif machine:
        want = {100 + i: machine["steps_per_mm"][a] for i, a in enumerate(AXES)}
        want[3] = sum(1 << i for i, a in enumerate(AXES) if machine.get("invert_dir", {}).get(a))
        diffs = [f"${k}: Board {run.settings.get(k)} / machine.json {v:g}" for k, v in want.items()
                 if run.settings.get(k) is None or abs(run.settings[k] - v) > 1e-6]
        out.append("1 Settings: " + ("ABWEICHUNG " + "; ".join(diffs) if diffs else
                   "Board = machine.json (" + ", ".join(f"${k}={run.settings[k]:g}" for k in (100, 101, 102, 103, 3)) + ")"))
        bad += bool(diffs)
        s = run.settings
        if s.get(101) != s.get(103) or s.get(100) != s.get(102):
            out.append(f"  ACHTUNG Schritte/mm der Tuerme verschieden: Y {s.get(101)} V {s.get(103)}, X {s.get(100)} U {s.get(102)}")
            bad += 1

    # 3. origin
    if not run.g54 and machine and run.home:
        h = machine.get("homing", {})
        off = h.get("offset_mm", {})
        run.g54 = {a: run.home[a] + off.get(a, 0.0) for a in AXES if a in run.home}
        run.g54_source = "berechnet: Schalterposition aus dem Log + offset_mm aus der HEUTIGEN machine.json"
    if run.g54:
        out.append("3 Arbeitsnull G54: " + " ".join(f"{a}{run.g54[a]:.3f}" for a in AXES if a in run.g54)
                   + f"  ({run.g54_source})")
        if run.home:
            d = {a: run.g54[a] - run.home[a] for a in AXES if a in run.g54 and a in run.home}
            out.append("  = Schalter + " + " ".join(f"{a}{v:+.3f}" for a, v in d.items()))
            if abs(d.get("Y", 0) - d.get("V", 0)) > tol:
                out.append(f"  Hinweis: Y und V haben verschiedenen Versatz ({d['Y'] - d['V']:+.3f} mm). Liegen die "
                           "Schalter gleich hoch, steht der Draht bei Y=V schief, und jede Hubbewegung ab der "
                           "Referenz ist fuer Y und V verschieden lang.")
    else:
        out.append("3 Arbeitsnull: unbekannt - Bewegungspruefung nicht moeglich")

    # 2. program
    if gcode is not None:
        diffs = []
        for i, line, _ in run.sent:
            want = gcode[i - 1].split(";", 1)[0].strip() if 0 < i <= len(gcode) else "<keine Zeile>"
            if want != line.split(";", 1)[0].strip():
                diffs.append(f"  Zeile {i}: gesendet '{line}', Datei '{want}'")
        out.append(f"2 Programm: {len(run.sent)} Zeilen gegen Datei: " + ("gleich" if not diffs else f"{len(diffs)} ABWEICHUNGEN"))
        out += diffs[:10]
        bad += bool(diffs)
    lines_for_path = gcode if gcode is not None else [l for _, l, _ in run.sent]
    path = program_path(lines_for_path)
    uneven = [c for p, c in path if abs(p["Y"] - p["V"]) > 1e-9 or abs(p["X"] - p["U"]) > 1e-9]
    out.append(f"  Programm: {len(path)} Bewegungen, davon {len(uneven)} mit Y != V oder X != U"
               + ("" if not uneven else f" (erste: {uneven[0]})"))

    # 4. motion
    if run.g54 and path:
        start = {a: 0.0 for a in AXES}
        if run.home:
            start = {a: run.home[a] - run.g54[a] for a in AXES}   # WPos at the switch
        pts = [start] + [p for p, _ in path]
        worst = {a: 0.0 for a in AXES}
        rows = []
        for t, state, mpos, pn in run.status:
            if not state.startswith(("Run", "Hold")) or any(a not in mpos for a in AXES):
                continue
            w = {a: mpos[a] - run.g54[a] for a in AXES}
            dist, diff = _nearest(pts, w)
            for a in AXES:
                worst[a] = max(worst[a], abs(diff.get(a, 0.0)))
            rows.append(f"  {t} {state:5s} WPos " + " ".join(f"{a}{w[a]:8.3f}" for a in AXES)
                        + f"   Y-V {w['Y'] - w['V']:+.3f} X-U {w['X'] - w['U']:+.3f}"
                        + (f"   ABSEITS {dist:.3f}" if dist > tol else "") + (f" Pn:{pn}" if pn else ""))
        out.append(f"4 Bewegung laut grbl: {len(rows)} Meldungen im Lauf, groesste Abweichung vom Programmweg je Achse: "
                   + " ".join(f"{a} {worst[a]:.3f}" for a in AXES) + " mm")
        if len(rows) < 10:
            out.append("  (wenige Meldungen - Log von vor 2026-12-11 hat nur Zustandswechsel)")
        out += rows if len(rows) <= 40 else rows[:20] + [f"  ... {len(rows) - 40} weitere ..."] + rows[-20:]
        bad += any(v > tol for v in worst.values())

    for e in run.events:
        out.append("  Ereignis: " + e)
    if run.sent:
        out.append(f"  zuletzt gesendet: [{run.sent[-1][0]}] {run.sent[-1][1]}")
    out.append("ERGEBNIS: " + ("Abweichung in der Kette G-Code -> grbl gefunden, siehe oben." if bad else
               "G-Code, Settings und grbl-Schrittzaehler stimmen ueberein. Faehrt die Maschine trotzdem "
               "anders, liegt es zwischen Schrittausgang und Draht: Treiber, Motor, Kupplung, Stoerungen "
               "auf Schritt-/Richtungsleitungen (Heissdraht an?), nicht an Software oder Firmware-Zaehlung."))
    return out


def main(log: Path, machine_path: Path | None, gcode_path: Path | None, which: int = -1) -> str:
    runs = parse(log.read_text(encoding="utf-8", errors="replace"))
    if not runs:
        return f"{log}: kein Programmlauf im Log"
    run = runs[which]
    machine = json.loads(machine_path.read_text()) if machine_path and machine_path.exists() else None
    gcode = None
    src = gcode_path or (Path(run.copy) if run.copy else None)
    if src and src.exists():
        gcode = src.read_text().splitlines()
    head = [f"{log}: {len(runs)} Laeufe, geprueft Nr. {len(runs) + which + 1 if which < 0 else which + 1}",
            f"G-Code: {src if gcode is not None else 'keine Datei - Pruefung nur gegen die gesendeten Zeilen'}"]
    return "\n".join(head + check(run, machine, gcode))
