# Vorschlag: Sensor-Kontrollpunkte je Achse

Stand 2026-12-11, **Vorschlag, nicht eingebaut**. Auftrag Inbox #15:
*„Pro Achse ein zusätzlicher Sensor an bekannter Position … erkennt
Skalierungsfehler und Schrittverlust ohne Messung von Hand. … Teileliste und
Anschlussplan als Vorschlag, nicht ohne Devs Entscheidung einbauen.“*

## Idee

Die Endschalter sagen nur, wo eine Achse *anfängt*. Ein zweiter Schaltpunkt
in der Mitte des Wegs sagt, ob sie *richtig weit* fährt: Referenzfahrt, dann
fährt grbl jede Achse mit `G38.2` (Antastzyklus) auf ihren Sensor zu und meldet
die Position, an der er schaltet (`[PRB:…]`). Weicht sie vom eingelernten
Wert ab, stimmt Maßstab oder Schrittzahl nicht. Das ist Stufe 2 des
Vorflug-Checks ohne Lineal, und es läuft in unter einer Minute.

## Bauteil: Gabellichtschranke, nicht Hall-Sensor

| | Gabellichtschranke | Hall-Sensor (A3144 + Magnet) |
|---|---|---|
| Wiederholgenauigkeit | ca. 0,02–0,05 mm | ca. 0,2–0,5 mm, temperaturabhängig |
| Auslöser | Blechfahne am Schlitten, taucht in den Schlitz | Magnet am Schlitten |
| Nähe zum Heißdraht | unkritisch | Magnet und Sensor unkritisch |

Empfehlung: **Gabellichtschranken-Modul mit Komparator** (Schlitzbreite ~5 mm,
5 V, digitaler Ausgang, z. B. Module mit TCST2103/ITR9608 und LM393), dazu je
eine Blechfahne (Alu, 1 mm, 10 × 20 mm), die erst bei halbem Weg in den Schlitz
taucht.

## Teileliste

| Anzahl | Teil | ca. Preis |
|---|---|---|
| 4 | Gabellichtschranken-Modul 5 V, digitaler Ausgang | 4 × 1,50 € |
| 4 | Fahne, Alublech 1 mm, 10 × 20 mm, mit Bohrung | Rest |
| 4 | Diode 1N4148 (Wired-OR auf einen Eingang) | 4 × 0,05 € |
| 1 | 3-adriges Kabel, je Achse ~1 m, Dupont-/JST-Stecker | 5 € |

## Anschluss

grbl hat **einen** Antasteingang; alle vier Sensoren teilen ihn. Das geht,
weil immer nur eine Achse antastet und die Fahnen der anderen dann außerhalb
ihres Schlitzes stehen (Positionen sind nach der Referenzfahrt bekannt).

- Versorgung: 5 V und GND vom Endschalter-Stecker.
- Signale: je Sensor-Ausgang über eine 1N4148 (Kathode zum Sensor) auf den
  Antasteingang, der intern hochgezogen ist: ein beliebiger Sensor zieht ihn
  auf LOW. Dafür muss jedes Modul **in Ruhe HIGH** liefern und **nur im
  Schaltpunkt LOW** — sonst zieht ein Sensor, der gerade nicht gemeint ist,
  den gemeinsamen Eingang dauerhaft herunter. Liefert ein Modul es umgekehrt,
  die Fahne als Lücke statt als Zunge ausführen (Strahl ist unterbrochen und
  wird im Schaltpunkt frei). `$6` (Antast-Invertierung) kann das nicht
  ersetzen: es dreht den ganzen Eingang, nicht die einzelnen Sensoren.
- **Eingang:** grbl erwartet den Antaster heute an **A15 (PK7)** — der ist auf
  dem GT2560 auf keinem Stecker, man müsste am Prozessor anlöten.
  Besser: in `cpu_map_gt2560.h` den Antasteingang auf **D30 (PC7)** legen, das
  ist der freie **Z-MIN-Stecker**. grbl fragt den Antaster im Schritt-Interrupt
  ab, ein Pin-Change-Interrupt ist nicht nötig, jeder Port geht.
  **Braucht Neubau und Flashen der Firmware — Devs Entscheidung.**

## Software dazu (noch nicht gebaut)

1. Einmal einlernen: nach der Referenzfahrt jede Achse antasten, Schaltpunkte
   in `machine.json` speichern.
2. Vorflug: Referenzfahrt, antasten, Abweichung je Achse ins Log; Ampel
   grün < 0,2 mm, gelb < 0,5 mm, sonst rot.
3. Nach einem Programm: antasten und mit vorher vergleichen = Schrittverlust
   während des Schnitts, ohne Lineal.

## Kamera mit ArUco-Markern — nicht empfohlen

Misst alle Achsen auf einmal, aber eine Webcam auf 30–40 cm Abstand löst etwa
0,2–0,5 mm auf, braucht Kalibrierung, Licht und Halterung, und der
Heißdraht-Rauch stört. Für das Ziel „Y und V fahren gleich weit“ ist die
Lichtschranke genauer, billiger und schneller.
