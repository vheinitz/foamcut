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


def test_status_logs_state_changes_only(tmp_path):
    log = SessionLog(tmp_path, clock=_clock)
    st = {"state": "Run", "mpos": {"X": 1.0, "Y": 2.0}}
    log.status(st); log.status(st); log.status({"state": "Hold", "mpos": {"X": 1.5}, "pn": "V"})
    lines = log.path().read_text().splitlines()
    assert len(lines) == 2 and "= Run  MPos X1.000 Y2.000" in lines[0] and "Pn:V" in lines[1]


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
