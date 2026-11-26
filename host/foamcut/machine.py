"""Persistent machine description: what `foamcut setup` measured.

grbl keeps steps/mm, direction bits and so on in its own EEPROM. What it
cannot keep for a machine without limit switches is the usable travel, because
its soft limits require homing. That number lives here and `foamcut run` enforces
it on the host instead.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import AXES

DEFAULT_PATH = Path("config/machine.json")
SETTINGS_FILE = Path("config/grbl_settings_foamcut.txt")


def _merge(base, mine, theirs):
    """Three-way merge of the plain structures json hands back.

    `base` is what this object read from the file, `mine` is what it holds now,
    `theirs` is what the file says today. A value this object did not touch
    keeps whatever is on disk. Without that, a GUI left open for an hour writes
    its hour old copy over everything that changed meanwhile - which is how a
    pull-off of 8 mm sat in the file for a month without ever reaching the
    board (2026-11-25).
    """
    if isinstance(mine, dict) and isinstance(theirs, dict):
        out = dict(theirs)
        for key, value in mine.items():
            was = base.get(key) if isinstance(base, dict) else None
            out[key] = _merge(was, value, theirs[key]) if key in theirs else value
        return out
    return mine if mine != base else theirs


def parse_settings_file(text: str) -> dict[int, float]:
    """`$n=v` lines of the commented settings file -> {n: v}."""
    out = {}
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if line.startswith("$") and "=" in line:
            k, _, v = line[1:].partition("=")
            try:
                out[int(k)] = float(v)
            except ValueError:
                continue
    return out


def standard_settings(machine: "Machine", settings_file: Path = SETTINGS_FILE) -> dict[int, float]:
    """Everything the board must have: the file's values, overridden by what
    was measured into machine.json ($3, $100.., $110.., $130..)."""
    out = parse_settings_file(settings_file.read_text()) if settings_file.exists() else {}
    out.update(machine.grbl_settings())
    return out


# Measured on this machine, see config/grbl_settings_foamcut.txt for the log.
DEFAULT_STEPS_PER_MM = {"X": 1600.0, "Y": 8704.0, "U": 1600.0, "V": 8704.0}

# Step rate ceiling of grbl-Mega-5X on the ATmega2560 with four axes.
# Measured 2026-09-13: 24 kHz fine, 30 kHz locks the MCU up mid-move (the
# stepper ISR overruns and the main loop never runs again). 20 kHz leaves
# margin; every max_rate is derived from it.
MAX_STEP_HZ = 20000.0


def rate_cap(steps_per_mm: float, max_step_hz: float = MAX_STEP_HZ) -> float:
    """Highest mm/min an axis may be given without exceeding the step budget."""
    return round(max_step_hz / steps_per_mm * 60.0, 1)


DEFAULT_MAX_RATE = {a: rate_cap(s) for a, s in DEFAULT_STEPS_PER_MM.items()}


@dataclass
class Homing:
    """Limit switch referencing, with a per-axis work origin offset.

    The switches cannot be mounted to the tenth of a millimetre on four axes,
    and the wire between the towers is not level when both are at their
    switches. So the *machine* origin is wherever grbl's homing puts it, and
    the *work* origin (what every G-code program uses) sits `offset_mm`
    further in the positive direction on each axis - the G54 offset in CNC
    terms. `length_mm` is the usable travel from the switch, typed in by hand.

    The offset counts from where homing ENDS, i.e. from the switch plus the
    pull-off - not from the switch. Changing the pull-off therefore moves the
    work origin unless the offsets move the other way; set_pulloff() does that.
    On 2026-11-26 the pull-off went 8 -> 2 mm with offsets taken at 8 mm, which
    put X, U and V's work origin behind their switches, outside grbl's space.
    """
    enabled: bool = False
    offset_mm: dict[str, float] = field(default_factory=lambda: {a: 0.0 for a in AXES})
    length_mm: dict[str, float] = field(default_factory=lambda: {a: 0.0 for a in AXES})
    pulloff: float = 3.0          # $27  back off the switch after triggering
    feed: float = 100.0           # $24  slow locate speed
    seek: float = 500.0           # $25  fast search speed (grbl clamps per axis)
    invert_switch: bool = False   # NC switches; documented only - the inversion lives in the firmware
    soft_limits: bool = True      # $20  grbl refuses moves outside the travel
    home_mpos: dict[str, float] | None = None   # MPos right after the last $H
    auto: bool = True             # run $H by itself when grbl reports "position unknown"

    DIR_MASK = 15                 # $23: all four switches at the negative (back/bottom) end

    def usable_travel(self, axis: str) -> float:
        """Work-coordinate range from the offset origin to the far end."""
        return max(0.0, self.length_mm[axis] - self.pulloff - self.offset_mm[axis])

    def set_pulloff(self, pulloff: float, skip=()) -> None:
        """Change the pull-off and keep every work origin where it physically is.

        `skip` names axes whose offset was just typed in fresh, so it already
        refers to the new pull-off.
        """
        shift = self.pulloff - pulloff
        for a in AXES:
            if a not in skip:
                self.offset_mm[a] = round(self.offset_mm[a] + shift, 3)
        self.pulloff = pulloff

    def origin_behind_switch(self) -> list[str]:
        """Axes whose work origin lies behind the switch: below grbl's -max_travel,
        so with soft limits every move to small work coordinates is an alarm."""
        return [a for a in AXES if self.offset_mm[a] < -self.pulloff]

    def work_origin(self, home_mpos: dict[str, float]) -> dict[str, float]:
        """G54 values: machine coordinates of the work origin."""
        return {a: home_mpos[a] + self.offset_mm[a] for a in AXES}

    def grbl_settings(self) -> dict[int, float]:
        if not self.enabled:
            return {20: 0.0, 22: 0.0}
        # $22 before $20: grbl refuses soft limits (error 10) while homing is off.
        # $5 stays 0 even for NC switches: the inversion is compiled in, for the
        # MIN and the MAX half alike (INVERT_<MIN|MAX>_LIMIT_PIN_MASK,
        # firmware/grbl5x), and both halves read the same pin. $5=1 would make
        # grbl-Mega-5X AND them instead of ORing them, which changes nothing
        # here but is one more thing to get wrong.
        out = {22: 1.0, 5: 0.0, 20: 1.0 if self.soft_limits else 0.0,
               23: float(self.DIR_MASK), 24: self.feed, 25: self.seek, 27: self.pulloff}
        for i, a in enumerate(AXES):
            out[130 + i] = self.length_mm[a]
        return out


@dataclass
class Machine:
    steps_per_mm: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_STEPS_PER_MM))
    max_rate: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_MAX_RATE))
    invert_dir: dict[str, bool] = field(default_factory=lambda: {a: False for a in AXES})
    travel_mm: dict[str, float] = field(default_factory=lambda: {a: 0.0 for a in AXES})
    tower_gap_mm: float = 800.0  # distance between the two wire attachment points
    tower_gap_measured: bool = False   # False = the 800 is a placeholder, warn
    # The wire is clamped at one tower and weight-tensioned over a pulley at the
    # other. Only the clamped end is a precise reference, so wing roots go there.
    wire_fixed_tower: int = 2          # 1 = X/Y, 2 = U/V
    homing: Homing = field(default_factory=Homing)
    jog_feed: float = 750.0     # horizontal jog; vertical is clamped to max_rate
    jog_feed_v: float = 0.0     # vertical jog; 0 = use the vertical max_rate
    # cut settings: one set for wings, shapes, batches and the free cut. They
    # belong to wire, foam and temperature, not to the part.
    cut_feed: float = 300.0     # mm/min, referred to the faster of the two cut planes
    wire_power: int = 0         # PWM 1..255; 0 = the slider in the GUI (S1 placeholder in files)
    warmup_s: float = 3.0       # wait after M3 before the first move
    # width of the melt channel; one value for wings, shapes and batches - it
    # belongs to wire, power and foam, not to the part (measure a test cut)
    kerf_mm: float = 1.0
    notes: str = ""

    # ------------------------------------------------------------ grbl -----
    def direction_mask(self) -> int:
        """$3 bit mask: bit 0 = X, 1 = Y, 2 = U, 3 = V."""
        return sum(1 << i for i, a in enumerate(AXES) if self.invert_dir[a])

    def grbl_settings(self) -> dict[int, float]:
        out = {3: float(self.direction_mask())}
        for i, a in enumerate(AXES):
            out[100 + i] = self.steps_per_mm[a]
            out[110 + i] = self.max_rate[a]
            out[130 + i] = self.travel_mm[a]
        out.update(self.homing.grbl_settings())     # $130.. become the switch lengths when homing
        return out

    def has_travel(self) -> bool:
        return all(self.travel_mm[a] > 0 for a in AXES)

    def apply_homing_travel(self) -> None:
        """With switches, the host-side travel follows from length and offset."""
        if self.homing.enabled:
            for a in AXES:
                self.travel_mm[a] = round(self.homing.usable_travel(a), 3)

    def clamp_rates(self) -> list[str]:
        """Pull every max_rate under the step budget. Returns what changed."""
        notes = []
        for a in AXES:
            cap = rate_cap(self.steps_per_mm[a])
            if self.max_rate[a] > cap:
                notes.append(f"{a}: max_rate {self.max_rate[a]:g} -> {cap:g} mm/min "
                             f"({MAX_STEP_HZ / 1000:g} kHz bei {self.steps_per_mm[a]:g} Schritten/mm)")
                self.max_rate[a] = cap
        return notes

    def slow_axes(self, feed: float) -> list[str]:
        """Axes whose max_rate is below `feed`. A cut segment running along
        such an axis is slowed down to that rate by grbl, whatever F says -
        the wire then dwells longer and melts a wider channel."""
        return [a for a in AXES if 0.0 < self.max_rate[a] < feed]

    # ----------------------------------------------------------- checks ----
    def check_extents(self, extents: dict[str, tuple[float, float]],
                      margin: float = 0.01) -> list[str]:
        """Which axes a program (in reference coordinates) would overrun."""
        problems = []
        for a in AXES:
            lo, hi = extents[a]
            tr = self.travel_mm[a]
            if tr <= 0:
                problems.append(f"{a}: Verfahrweg nicht vermessen (foamcut setup)")
            elif lo < -margin:
                problems.append(f"{a}: faehrt bis {lo:.3f} mm, unter den Referenzpunkt")
            elif hi > tr + margin:
                problems.append(f"{a}: faehrt bis {hi:.3f} mm, Verfahrweg ist {tr:.3f}")
        return problems

    # -------------------------------------------------------------- io -----
    def save(self, path: Path | None = None) -> Path:
        """Write to `path`, else to wherever this machine was loaded from.

        Only the fields this object actually changed are written; the rest keep
        the value the file has now. See `_merge` for why.
        """
        path = path or getattr(self, "_path", None) or DEFAULT_PATH
        self._path = path
        self.clamp_rates()
        self.apply_homing_travel()
        data = asdict(self)
        base = getattr(self, "_loaded", None)
        if base is not None and path.exists():
            try:
                theirs = json.loads(path.read_text())
            except (OSError, ValueError):     # unreadable or half written - ours stands
                theirs = None
            if isinstance(theirs, dict):
                data = _merge(base, data, theirs)
                self._adopt(data)             # keep memory and file in step
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
        self._loaded = json.loads(json.dumps(data))      # base for the next save
        return path

    def _adopt(self, data: dict) -> None:
        """Take over the values of a plain dict, as json hands it back."""
        for key, value in data.items():
            if key == "homing" and isinstance(value, dict):
                h = Homing()
                for hk, hv in value.items():
                    if hasattr(h, hk) and hk != "DIR_MASK":
                        setattr(h, hk, hv)
                self.homing = h
            elif hasattr(self, key):
                setattr(self, key, value)
        self.wire_fixed_tower = 1 if self.wire_fixed_tower == 1 else 2

    @classmethod
    def load(cls, path: Path = DEFAULT_PATH) -> "Machine":
        m = cls()
        m._adopt(json.loads(path.read_text()))
        m._path = path
        # The base for save()'s merge: the state as read, before clamping, so a
        # rate the step budget cannot carry still gets corrected in the file.
        m._loaded = json.loads(json.dumps(asdict(m)))
        m.clamp_rates()
        m.apply_homing_travel()
        return m

    @classmethod
    def load_or_none(cls, path: Path = DEFAULT_PATH) -> "Machine | None":
        return cls.load(path) if path.exists() else None
