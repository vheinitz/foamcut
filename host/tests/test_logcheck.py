"""foamcut logcheck: a run in the GUI log replayed against G-code and settings."""
from foamcut import logcheck

MACHINE = {"steps_per_mm": {"X": 200.0, "Y": 1600.0, "U": 200.0, "V": 1600.0},
           "invert_dir": {"X": False, "Y": True, "U": False, "V": True},
           "homing": {"offset_mm": {"X": 0.0, "Y": 0.0, "U": 0.0, "V": 0.0}}}
GCODE = ["G21", "G90", "G0 Y10 V10", "G1 X20 Y10 U20 V10 F100", "M2"]


def _log(status_lines, settings="$100=200 $101=1600 $102=200 $103=1600 $3=10"):
    head = [f"10:00:00.000 $$ {settings}",
            "10:00:01.000 Referenzfahrt fertig. Maschinenposition am Schalter: X-100.000  Y-100.000  U-100.000  V-100.000",
            "10:00:01.001 G54 X-100.000 Y-100.000 U-100.000 V-100.000",
            "10:00:02.000 > Start t.nc"]
    sent = [f"10:00:02.{i:03d}   [{i}/5] {l}" for i, l in enumerate(GCODE, start=1)]
    return "\n".join(head + sent + status_lines)


def test_clean_run_finds_nothing():
    text = _log(["10:00:03.000 = Run  MPos X-100.000 Y-95.000 U-100.000 V-95.000 F600",
                 "10:00:04.000 = Run  MPos X-90.000 Y-90.000 U-90.000 V-90.000 F100"])
    out = "\n".join(logcheck.check(logcheck.parse(text)[0], MACHINE, GCODE))
    assert "Board = machine.json" in out and "Programm: 5 Zeilen gegen Datei: gleich" in out
    assert "zwischen Schrittausgang und Draht" in out and "ABSEITS" not in out


def test_y_off_the_path_and_unequal_steps_are_reported():
    text = _log(["10:00:04.000 = Run  MPos X-90.000 Y-88.000 U-90.000 V-90.000 F100"],
                settings="$100=200 $101=1600 $102=200 $103=3200 $3=10")
    out = "\n".join(logcheck.check(logcheck.parse(text)[0], MACHINE, GCODE))
    assert "ABWEICHUNG $103" in out and "Tuerme verschieden" in out
    assert "ABSEITS" in out and "Y-V +2.000" in out and "Abweichung in der Kette" in out


def test_a_sent_line_that_differs_from_the_file_is_reported():
    text = _log([])
    other = GCODE[:3] + ["G1 X20 Y12 U20 V10 F100", "M2"]
    out = "\n".join(logcheck.check(logcheck.parse(text)[0], MACHINE, other))
    assert "1 ABWEICHUNGEN" in out and "Zeile 4" in out
