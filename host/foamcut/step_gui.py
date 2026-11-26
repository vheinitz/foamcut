"""Tk step pendant for the foamcut hwtest firmware.

Drives the bit-banged hwtest firmware step by step so microstepping, wiring
and driver current can be judged by eye. This tool talks to firmware/hwtest,
NOT to grbl - flash it with `make hwtest-flash`, go back with `make grbl-flash`.

    foamcut step                 Tk pendant
    foamcut step --text          text console instead of a window
"""
from __future__ import annotations

import sys
import time

from . import AXES
from .hwtest import Hwtest
from .link import open_link


def open_hwtest(port: str, baud: int) -> Hwtest:
    hw = Hwtest(open_link(port, baud))
    banner = hw.connect(timeout=5)
    if not hw.is_hwtest():
        raise RuntimeError("keine hwtest-Firmware - erst 'make hwtest-flash'")
    # Max-Endschalter sind nicht verdrahtet (D30/D32/D38/D40) und lesen als
    # 'ausgeloest'. Beim Fahren Endschalter deshalb komplett ignorieren.
    hw.command("guard 0")
    return hw


# ------------------------------------------------------------------ text ---
def text_console(hw: Hwtest) -> int:
    """Simple line console: type hwtest commands directly (j X 1600, all 1600, ...)."""
    print("foamcut step (text). Befehle: j <X|Y|U|V> <steps>, all <steps>, "
          "en 1|0, us <us>, es, st, map, quit")
    print("'all' faehrt vor, 1 s Pause, zurueck. Negative steps = rueckwaerts.")
    print("Endschalter sind beim Fahren deaktiviert (guard 0).")
    while True:
        try:
            line = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not line:
            continue
        if line in ("q", "quit", "exit"):
            break
        try:
            for out in hw.command(line):
                print("  " + out)
        except Exception as e:                      # pragma: no cover
            print("! " + str(e))
    try:
        hw.command("en 0")
    except Exception:
        pass
    return 0


# -------------------------------------------------------------------- Tk ---
class Pendant:
    def __init__(self, root, hw: Hwtest):
        self.root = root
        self.hw = hw
        self.stop = False
        self._build()

    def _send(self, line: str, timeout: float = 30.0):
        self.log("> " + line)
        try:
            for out in self.hw.command(line, timeout=timeout):
                self.log("  " + out)
        except Exception as e:
            self.log("! " + str(e))

    def log(self, text: str) -> None:
        self._log.configure(state="normal")
        self._log.insert("end", text + "\n")
        self._log.see("end")
        self._log.configure(state="disabled")

    def _build(self) -> None:
        import tkinter as tk
        from tkinter import ttk

        r = self.root
        r.title("foamcut step — hwtest")
        f = ttk.Frame(r, padding=8)
        f.pack(fill="both", expand=True)

        # ---- connection / power ----
        top = ttk.Frame(f); top.pack(fill="x")
        ttk.Label(top, text="hwtest-Firmware").pack(side="left")
        ttk.Button(top, text="Treiber an", command=lambda: self._send("en 1")).pack(side="left", padx=4)
        ttk.Button(top, text="Treiber aus", command=lambda: self._send("en 0")).pack(side="left", padx=4)
        ttk.Button(top, text="Endschalter", command=lambda: self._send("es")).pack(side="left", padx=4)
        ttk.Label(top, text="us:").pack(side="left", padx=(12, 0))
        self.us = tk.StringVar(value="200")
        ttk.Entry(top, textvariable=self.us, width=7).pack(side="left")
        ttk.Button(top, text="setzen", command=lambda: self._send(f"us {self.us.get()}")).pack(side="left", padx=2)
        ttk.Label(top, text="(halbe Periodendauer, 1600 Schritte = 1 Umdrehung bei 1/8)").pack(side="left", padx=6)

        # ---- steps ----
        row = ttk.Frame(f); row.pack(fill="x", pady=6)
        ttk.Label(row, text="Schritte:").pack(side="left")
        self.steps = tk.StringVar(value="1600")
        ttk.Entry(row, textvariable=self.steps, width=8).pack(side="left")
        ttk.Label(row, text="Wiederholen:").pack(side="left", padx=(12, 0))
        self.repeat = tk.StringVar(value="10")
        ttk.Entry(row, textvariable=self.repeat, width=5).pack(side="left")
        ttk.Label(row, text="Pause s:").pack(side="left", padx=(12, 0))
        self.pause = tk.StringVar(value="1")
        ttk.Entry(row, textvariable=self.pause, width=5).pack(side="left")

        # ---- axis buttons ----
        grid = ttk.Frame(f); grid.pack(fill="x", pady=6)
        ttk.Label(grid, text="Achse").grid(row=0, column=0, sticky="w", padx=4)
        ttk.Label(grid, text="zurueck (−)").grid(row=0, column=1, padx=4)
        ttk.Label(grid, text="vor (+)").grid(row=0, column=2, padx=4)
        ttk.Label(grid, text="bounce (hin+zurueck)").grid(row=0, column=3, padx=4)

        def steps_int():
            try:
                return int(self.steps.get())
            except ValueError:
                return 1600

        for i, axis in enumerate(AXES, start=1):
            ttk.Label(grid, text=axis).grid(row=i, column=0, sticky="w", padx=4)
            ttk.Button(grid, text=f"−{axis}", width=8,
                       command=lambda a=axis: self._send(f"j {a} {-steps_int()}")).grid(row=i, column=1, padx=4, pady=2)
            ttk.Button(grid, text=f"+{axis}", width=8,
                       command=lambda a=axis: self._send(f"j {a} {steps_int()}")).grid(row=i, column=2, padx=4, pady=2)
            ttk.Button(grid, text=f"{axis} bounce", width=14,
                       command=lambda a=axis: self._send(f"bounce {a} {steps_int()}")).grid(row=i, column=3, padx=4, pady=2)

        # ---- all axes ----
        allrow = ttk.Frame(f); allrow.pack(fill="x", pady=6)
        ttk.Button(allrow, text="ALLE bounce ×N", command=self._repeat_all).pack(side="left", padx=4)
        ttk.Button(allrow, text="Stop", command=self._stop).pack(side="left", padx=4)

        # ---- log ----
        self._log = tk.Text(f, height=12, state="disabled", font=("TkFixedFont", 9))
        self._log.pack(fill="both", expand=True, pady=(8, 0))

    def _stop(self) -> None:
        self.stop = True

    def _repeat_all(self) -> None:
        try:
            n = int(self.repeat.get())
        except ValueError:
            n = 10
        try:
            pause = float(self.pause.get())
        except ValueError:
            pause = 1.0
        steps = self.steps.get()
        self.stop = False
        for i in range(n):
            if self.stop:
                self.log("gestoppt")
                break
            self.log(f"--- Runde {i + 1}/{n} ---")
            self._send(f"all {steps}", timeout=120)
            self.root.update()
            time.sleep(pause)
        self._send("en 0")


def tk_main(port: str, baud: int) -> int:
    import tkinter as tk

    hw = open_hwtest(port, baud)
    root = tk.Tk()
    Pendant(root, hw)
    try:
        root.mainloop()
    finally:
        try:
            hw.link.close()
        except Exception:
            pass
    return 0


def main(args) -> int:
    if getattr(args, "text", False):
        hw = open_hwtest(args.port, args.baud)
        try:
            return text_console(hw)
        finally:
            hw.link.close()
    return tk_main(args.port, args.baud)
