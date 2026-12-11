"""The GUI protocol on disk, one file per day under logs/.

The log box in the window is gone with the window: after "programm blieb
haengen beim richtungswechsel" (2026-12-06) there was nothing left to read.
So everything the box shows also lands here with a timestamp, plus two
things too noisy for the box but exactly what a post-mortem needs: every
program line as it is sent, and every change of grbl's state.
"""
from __future__ import annotations

import time
from pathlib import Path


class SessionLog:
    def __init__(self, folder: Path, clock=time.time):
        self.folder = Path(folder)
        self.clock = clock
        self._state = None
        self._broken = False

    def path(self) -> Path:
        return self.folder / time.strftime("gui-%Y-%m-%d.log", time.localtime(self.clock()))

    def write(self, text: str) -> None:
        if self._broken:
            return
        now = self.clock()
        stamp = time.strftime("%H:%M:%S", time.localtime(now)) + f".{int(now * 1000) % 1000:03d}"
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            with self.path().open("a", encoding="utf-8") as f:
                for line in str(text).splitlines() or [""]:
                    f.write(f"{stamp} {line}\n")
        except OSError:
            self._broken = True          # a full disk must not stop the machine

    def line_sent(self, i: int, n: int, line: str) -> None:
        self.write(f"  [{i}/{n}] {line}")

    # States in which the machine moves: there every report is logged, so a
    # run can be replayed against its G-code (`foamcut logcheck`). 2026-12-11,
    # Dev: "Erweitere logs wie erforderlich um das problem zu finden" - Y and
    # V cut different sizes although jogging was right; one report per state
    # change showed where grbl stopped, not the way it went.
    MOVING = ("Run", "Jog", "Home", "Hold")

    def status(self, st: dict) -> None:
        """Every report while moving, otherwise only state changes (the idle
        poll repeats the same state five times a second)."""
        state = st.get("state", "")
        if state != self._state or state.split(":")[0] in self.MOVING:
            self._state = state
            pos = " ".join(f"{a}{v:.3f}" for a, v in st.get("mpos", {}).items())
            pn = f" Pn:{st['pn']}" if st.get("pn") else ""
            fs = f" F{st['feed']:g}" if "feed" in st else ""
            self.write(f"= {state}  MPos {pos}{fs}{pn}")

    def settings(self, values: dict) -> None:
        self.write("$$ " + " ".join(f"${k}={v:g}" for k, v in sorted(values.items())))

    def offset(self, wco: dict) -> None:
        self.write("G54 " + " ".join(f"{a}{v:.3f}" for a, v in wco.items()))

    def program(self, name: str, lines: list[str]) -> Path | None:
        """Keep a copy of what was started: the file in the program page may
        be regenerated or overwritten before anyone looks at the log."""
        stamp = time.strftime("%Y-%m-%d_%H%M%S", time.localtime(self.clock()))
        safe = "".join(c if c.isalnum() or c in "._-" else "_" for c in Path(name or "programm").name)
        path = self.folder / "programs" / f"{stamp}_{safe}"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        except OSError:
            return None
        self.write(f"PROGRAMM {name}  {len(lines)} Zeilen  Kopie: {path}")
        return path
