# Vorflug-Check Schaumschneider — vor jeder Stunde, nach jeder neuen Version

Stand 2026-12-11, Auftrag Inbox #15: *„Ein fester, schneller Testablauf
(Ziel: ca. 5 Minuten), den Dev nach jeder Softwareänderung und vor jeder
Stunde mit Kindern laufen lässt.“* Anlass: am 6.12. ging eine Stunde mit
Fehlersuche verloren.

Ergebnis je Zeile ankreuzen. **Ein Kreuz bei ✗ = heute nicht mit Kindern schneiden.**

## 1. Software (am Rechner, ohne Maschine, ~1 min)

| | Prüfung | ✓ | ✗ |
|---|---|---|---|
| 1.1 | `make test` — alle Tests grün, auch `test_golden` (Rippe 50/120/140, Trapez) | ☐ | ☐ |
| 1.2 | Golden-File geändert? Nur ok, wenn die Änderung gewollt war und eingecheckt ist | ☐ | ☐ |

## 2. Maschine ohne Draht (~3 min)

| | Prüfung | ✓ | ✗ |
|---|---|---|---|
| 2.1 | GUI starten, Referenzfahrt läuft durch, alle vier Achsen am Schalter | ☐ | ☐ |
| 2.2 | Kein `Pn:` in der Statuszeile nach der Referenzfahrt | ☐ | ☐ |
| 2.3 | Lineal: Y und V je 10 mm hoch, Weg gleich (± 0,2 mm). Dann X und U ebenso | ☐ | ☐ |
| 2.4 | Y und V je 5× 10 mm hoch und runter: stehen beide wieder am Ausgangspunkt? | ☐ | ☐ |
| 2.5 | Das Programm der Stunde mit Häkchen **Trockenlauf (ohne Draht)** einmal ganz durchlaufen lassen, kein Endschalter-Stopp | ☐ | ☐ |

## 3. Testschnitt (~5 min, nach Softwareänderung oder Umbau an der Mechanik)

| | Prüfung | ✓ | ✗ |
|---|---|---|---|
| 3.1 | `./foamcut testcut --pdf` erzeugt Programm und Schablonen; PDF **in Originalgröße** drucken | ☐ | ☐ |
| 3.2 | 100-mm-Linie und 50-mm-Quadrat auf dem Ausdruck nachgemessen | ☐ | ☐ |
| 3.3 | U-Testkörper nach Zuschnittliste (Seite 1 des PDF) aufgestellt, Programm geschnitten | ☐ | ☐ |
| 3.4 | Jedes Teil passt auf seine Schablone (gleiches d), rechte Winkel, Stufe sauber | ☐ | ☐ |
| 3.5 | Prismatisch: alle Teile gleich hoch und gleich lang (Messschieber, ± 0,5 mm) | ☐ | ☐ |

Messwerte: d = ____ mm: ____ × ____ mm  d = ____ mm: ____ × ____ mm  d = ____ mm: ____ × ____ mm

## Was ein ✗ bedeutet

- **2.3/2.4 oder 3.5 an Y/V verschieden:** eine Achse setzt Schritte anders um —
  Treiberstrom (Vref) von Y und V vergleichen, Lineal-Test bei 100 und
  600 mm/min. Software ist geprüft (`test_wing`: Y = V im G-Code).
- **2.5 Endschalter-Stopp:** Log in `logs/gui-<Datum>.log` ansehen (Zeile, Zustand, `Pn`).
- **3.4 Teil überall gleichmäßig zu klein:** Kerf größer als in `machine.json`.

Datum ______  Softwarestand (Commit) ______  Ergebnis: ☐ fliegt ☐ bleibt am Boden
