"""The GUI protocol on disk (foamcut.logfile)."""
from foamcut.logfile import SessionLog


def _clock():
    return 1764998400.25                  # fixed instant, any day will do


def test_lines_are_stamped_and_appended(tmp_path):
    log = SessionLog(tmp_path / "logs", clock=_clock)
    log.write("> $H")
    log.write("< ok\n< more")
    text = log.path().read_text().splitlines()
    assert len(text) == 3 and text[0].endswith(" > $H") and text[2].endswith(" < more")
    assert text[0][8:12] == ".250"


def test_idle_is_logged_on_change_only_but_every_report_while_moving(tmp_path):
    log = SessionLog(tmp_path, clock=_clock)
    idle = {"state": "Idle", "mpos": {"X": 0.0}}
    log.status(idle); log.status(idle)
    log.status({"state": "Run", "mpos": {"X": 1.0, "Y": 2.0}, "feed": 150.0})
    log.status({"state": "Run", "mpos": {"X": 1.5, "Y": 2.0}, "feed": 150.0})
    log.status({"state": "Hold:0", "mpos": {"X": 1.5}, "pn": "V"})
    lines = log.path().read_text().splitlines()
    assert len(lines) == 4
    assert "= Run  MPos X1.000 Y2.000 F150" in lines[1] and "Pn:V" in lines[3]


def test_settings_offset_and_a_copy_of_the_program(tmp_path):
    log = SessionLog(tmp_path, clock=_clock)
    log.settings({101: 1600.0, 100: 200.0})
    log.offset({"X": -218.0, "Y": -120.0})
    copy = log.program("rippe 1.nc", ["G21", "G0 Y5 V5"])
    text = log.path().read_text()
    assert "$$ $100=200 $101=1600" in text and "G54 X-218.000 Y-120.000" in text
    assert copy.read_text() == "G21\nG0 Y5 V5\n" and str(copy) in text


def test_program_lines_carry_their_number(tmp_path):
    log = SessionLog(tmp_path, clock=_clock)
    log.line_sent(7, 120, "G1 Y5 F300")
    assert "[7/120] G1 Y5 F300" in log.path().read_text()


def test_an_unwritable_folder_does_not_raise(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    log = SessionLog(blocker / "logs")    # a file where the folder should be
    log.write("egal")
    log.write("immer noch egal")
