"""machine.json is shared: a long open GUI and the CLI both write it."""
import json

from foamcut.machine import Machine


def _write(path, **changes):
    """Change fields in the file behind the back of a loaded Machine."""
    data = json.loads(path.read_text())
    for key, value in changes.items():
        if isinstance(value, dict):
            data[key].update(value)
        else:
            data[key] = value
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def test_a_field_changed_on_disk_survives_a_save(tmp_path):
    path = Machine().save(tmp_path / "machine.json")
    gui = Machine.load(path)                      # the GUI, open since startup
    _write(path, kerf_mm=1.4)                     # the CLI, meanwhile
    gui.cut_feed = 700.0
    gui.save()
    after = json.loads(path.read_text())
    assert after["kerf_mm"] == 1.4                # not clobbered
    assert after["cut_feed"] == 700.0             # and the GUI's own edit is there


def test_what_i_changed_wins_over_the_file(tmp_path):
    path = Machine().save(tmp_path / "machine.json")
    mine = Machine.load(path)
    _write(path, kerf_mm=1.4)
    mine.kerf_mm = 2.0                            # both sides touched the same field
    mine.save()
    assert json.loads(path.read_text())["kerf_mm"] == 2.0


def test_the_merge_goes_down_into_the_nested_blocks(tmp_path):
    path = Machine().save(tmp_path / "machine.json")
    gui = Machine.load(path)
    _write(path, homing={"pulloff": 8.0}, steps_per_mm={"V": 2176.0})
    gui.homing.feed = 55.0
    gui.steps_per_mm["X"] = 400.0
    gui.save()
    after = json.loads(path.read_text())
    assert after["homing"]["pulloff"] == 8.0      # the CLI's, kept
    assert after["homing"]["feed"] == 55.0        # the GUI's, kept
    assert after["steps_per_mm"]["V"] == 2176.0
    assert after["steps_per_mm"]["X"] == 400.0


def test_the_pulloff_of_2026_11_25(tmp_path):
    """The regression this merge exists for: `foamcut homing set --pulloff 8`
    landed in the file, the GUI was still open, and on exit it wrote its own
    2 mm back. The setting never reached the board, for a month."""
    start = Machine()
    start.homing.pulloff = 2.0
    path = start.save(tmp_path / "machine.json")
    gui = Machine.load(path)                      # the GUI, open and holding 2 mm
    _write(path, homing={"pulloff": 8.0})         # foamcut homing set --pulloff 8
    gui.wire_power = 42                           # the GUI changes something else
    gui.save()
    assert json.loads(path.read_text())["homing"]["pulloff"] == 8.0


def test_memory_follows_the_file_so_the_next_save_does_not_resurrect(tmp_path):
    path = Machine().save(tmp_path / "machine.json")
    gui = Machine.load(path)
    _write(path, kerf_mm=1.4)
    gui.save()
    assert gui.kerf_mm == 1.4                     # adopted, not just written
    gui.save()                                    # a second save must not undo it
    assert json.loads(path.read_text())["kerf_mm"] == 1.4


def test_a_machine_that_was_never_loaded_still_writes_its_own_values(tmp_path):
    path = tmp_path / "machine.json"
    Machine().save(path)
    fresh = Machine()
    fresh.kerf_mm = 3.0
    fresh.save(path)                              # no base: nothing to merge against
    assert json.loads(path.read_text())["kerf_mm"] == 3.0


def test_an_unreadable_file_does_not_lose_the_edit(tmp_path):
    path = Machine().save(tmp_path / "machine.json")
    m = Machine.load(path)
    path.write_text("{ this is not json")
    m.kerf_mm = 1.2
    m.save()
    assert json.loads(path.read_text())["kerf_mm"] == 1.2
