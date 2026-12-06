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

    def status(self, st: dict) -> None:
        """Only state changes; the poll repeats the same state five times a second."""
        state = st.get("state", "")
        if state != self._state:
            self._state = state
            pos = " ".join(f"{a}{v:.3f}" for a, v in st.get("mpos", {}).items())
            pn = f" Pn:{st['pn']}" if st.get("pn") else ""
            self.write(f"= {state}  MPos {pos}{pn}")
