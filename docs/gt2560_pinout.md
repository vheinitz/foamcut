# GT2560 pinout for a 4 axis XYUV hot wire cutter

**The GT2560 is not RAMPS pin compatible.** A RAMPS sketch flashed onto a
GT2560 toggles pins that are not connected to the drivers, so nothing moves and
nothing complains. The simplest correct Arduino sketch is
`gt2560_motortest/`; the full self test is `firmware/hwtest/`. Every number
below comes from the Geeetech Rev.A schematic
by way of Marlin's `pins_GT2560_REV_A.h`, and both firmwares in this repo are
checked against each other by `host/tests/test_pinmap.py`.

| | RAMPS 1.4 | GT2560 Rev.A |
|---|---|---|
| X STEP | D54 (A0) | **D25** |
| X DIR  | D55 (A1) | **D23** |
| X EN   | D38      | **D27** |

## Axis assignment

The machine has two independent towers. Their four axes map onto the board's
five driver slots like this.

**The extruder slots get counted both ways - say which, or say the pins.**
This document and the code use Marlin's names, counting from zero, because
every pin number here comes from
`Marlin/src/pins/mega/pins_GT2560_REV_A.h`:

| counted from zero (here, and in the code) | counted from one |
|---|---|
| `E0` - first extruder slot, D43/D45/D41 | `E1` |
| `E1` - second extruder slot, D49/D47/D48 | `E2` |

V sits in the **second** extruder slot: `E0` holds nothing since its motor
connector broke off. On 2026-11-25 the two ways of counting looked for an
afternoon like a wrong pin map, which is why the pins are repeated above.


| axis | tower | slot | STEP | DIR | EN | MIN limit (the switch) | MAX limit (mirrors MIN) |
|------|-------|------|------|-----|----|--------------------|------------------|
| X | left, horizontal  | X  | D25 / PA3 | D23 / PA1 | D27 / PA5 | D22 / PA0, **X-MIN** connector | D22 / PA0 |
| Y | left, vertical    | Y  | D31 / PC6 | D33 / PC4 | D29 / PA7 | D24 / PA2, **X-MAX** connector | D24 / PA2 |
| U | right, horizontal | Z  | D37 / PC0 | D39 / PG2 | D35 / PC2 | D26 / PA4, **Y-MIN** connector | D26 / PA4 |
| V | right, vertical   | E1 (board `E2`) | D49 / PL0 | D47 / PL2 | D48 / PL1 | D28 / PA6, **Y-MAX** connector | D28 / PA6 |

The four switches (normally closed, between S and GND, all at the negative end
of their axis) were wired to the X and Y connector pairs on 2026-09-18 and the
pin map follows that: every limit input sits on PORTA.

**Why MAX mirrors MIN (2026-10-25).** There is one switch per axis, so the MAX
inputs have nothing to read - but grbl reads them regardless:
`limits_get_state()` returns `limit_state_max | limit_state_min` whenever
`$5=0`, with or without `LIMITS_TWO_SWITCHES_ON_AXES`. Whatever MAX points at
is therefore part of the safety chain, and the pins this map used to call
"free" are not: **D38 is the SD card detect and D40 is EN1 of the LCD
encoder**, so a card or a display makes that axis report a limit that homing
can never clear (`ALARM:8`). Even genuinely unwired header pins only hang on a
20..50 kOhm internal pull-up, a few centimetres from four stepper cables.
Mirroring MIN removes the question: both halves read the one switch, their OR
is that switch. It only works because `INVERT_MAX_LIMIT_PIN_MASK` is set for
all four axes next to the MIN mask - with one mask missing, that half would
read the switch inverted and every axis would look permanently hit.

**EXP1 pins 1/2 are D18/D19 = TX1/RX1 (UART1).** That is where an ESP32
running ESP3D talks to grbl when the firmware is built with `SERIAL=esp`,
see `docs/esp32.md`.

**V moved from E0 to E1 on 2026-10-25** - on the board, from the slot printed
`E1` to the one printed `E2`. While the soldered microstep jumpers
were being unsoldered the E0 motor connector tore off the board; driver (a
TMC2209) and motor went into the E1 slot. The limit switch did not move - it
hangs on the Y-MAX connector, which belongs to the axis, not to the slot.
Changed: six `#define`s in `cpu_map_gt2560.h`, one row in the hwtest slot
table, this table. The E0 slot is dead now, so there is no spare left - a
fifth driver would need the connector repaired first.

That it cost six lines is the point of keeping the pin map in one file: a
driver that dies can be moved to a free slot instead of waiting for a
delivery.

## Outputs

| function | pin | notes |
|---|---|---|
| hot wire PWM, `M3 S…` | D3 / PE5 | HEATER_1 MOSFET, OC3C |
| hot wire hard enable, `M3`/`M5` | D2 / PE4 | HEATER_0 MOSFET, for a contactor |
| board fan, `M8`/`M9` | D7 / PH4 | FAN output |
| spindle direction (unused) | D5 / PE3 | |
| probe | D69 / PK7 | |

### Why the hot wire is on D3 and not on the bed MOSFET

The bed output (D4 / PG5) is the beefiest MOSFET on the board and the obvious
choice, but D4 is OC0B — **timer 0, which grbl uses for the step pulse reset
interrupt**. Taking it over for PWM breaks step generation. The heater outputs
D2 and D3 are on timer 3, which grbl leaves alone, so D3 gets the wire.

That MOSFET is sized for a hotend, roughly 40 W at 12 V. **A metre of 26 AWG
nichrome wants far more than that.** For anything beyond a short wire, use D3
as the gate signal for an external MOSFET or an adjustable DC-DC converter and
keep the wire current off the board entirely. The GT2560 in the reference
project died from exactly this class of thermal abuse.

## Two things the GT2560 cannot do

**No pin change interrupt on any endstop input.** The endstop pins live on
PORTA and PORTC, and on the ATmega2560 only PORTB, PE0, PORTJ and PORTK have
pin change interrupts. grbl's hard limit ISR therefore cannot be wired up.
grbl-Mega-5X's fallback is `ENABLE_RAMPS_HW_LIMITS`, which polls the switches
inside the stepper interrupt; it is left off in `config.h` and costs some
maximum step rate when you turn it on. Homing (`$H`) polls the switches
directly and works either way.

**Only three endstop connector pairs for four axes.** With one switch per axis
the X and Y pairs (MIN and MAX each) cover all four; the Z pair, EXP2 pin 7
(D38, SD detect) and EXP2 pin 5 (D40) stay free for optional far-end switches.
All limit inputs are internally pulled up, so an unwired input reads "not
triggered".

## Control inputs (reset / feed hold / cycle start / door)

grbl wants these four on one pin change capable port that carries no other
inputs. On a GT2560 that leaves only PORTK, and A8..A10 there are the thermistor
dividers, so the map uses **A11..A14** and the probe uses A15. None of these are
on a connector — you would have to solder to the MCU pads. Left unwired the
internal pull-ups keep all four inactive, which is the intended default.

## GT2560 V3 / V4

Different board, different pins — the V3 swaps X and Z and moves the endstops.
`firmware/hwtest` handles it (`pio run -e v3`); the grbl `cpu_map_gt2560.h` is
Rev.A only. Check `Marlin/Marlin/src/pins/mega/pins_GT2560_V3.h` and adapt if
that is what you have.
