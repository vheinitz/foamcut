"""Wing panel generator: root + tip airfoil -> one-pass XYUV G-code.

Geometry, in machine coordinates:
  X  along the chord, positive toward the front; the reference (0) is at
     the back, so the trailing edge points at the reference and the leading
     edge points forward.
  Y  up.
  s  span, from tower 1 (s = 0) to tower 2 (s = tower_gap). Not an axis:
     the wire is a straight line between the two carriages, so a point on
     the root profile and its partner on the tip profile define the line,
     and the carriage positions are that line extrapolated to s = 0 and
     s = tower_gap.

The spec is plain text, `key = value` per line, see TEMPLATE.
"""
from __future__ import annotations

import copy
import math
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path

from . import AXES
from . import airfoil as af
from . import geom
from . import mesh
from .machine import Machine

# (key, label, unit, default, help) - the one place parameters are described.
# kind: "num" numeric, "int" integer, "airfoil" file name, "bool" ja/nein
SPAR_HELP = ("'<Winkel> [innen] <b>x<h>'. Winkel in Grad um die Mitte des Querschnitts, im Uhrzeigersinn "
             "von oben: 0 = oben, 90 = vorn (Nase), 180 = unten, 270 = hinten. Die Nut sitzt dort, wo der "
             "Strahl die Kontur verlaesst, und steht senkrecht auf ihr. Mit 'innen' wird daraus ein "
             "geschlossenes Loch 1 mm unter der Haut (der Draht schneidet es am Stueck selbst nicht - es "
             "steht aber im STL und damit in den Rippen). b x h in mm, das Mass der Leiste. "
             "Beispiel: 0 6x4 oder 180 innen 8x5.")


FIELDS = [
    ("profil", "Profil", [
        ("root_airfoil", "Profil an der Wurzel", "", "clarky.dat",
         "Profil fuer die Rumpfseite - dreierlei moeglich: ein Dateiname aus airfoil/ (.dat, Selig oder "
         "Lednicer); eine vierstellige NACA-Nummer, '2412' oder 'naca2412'; oder die drei Zahlen selbst, "
         "'2 40 12' (Woelbung %, Woelbungsruecklage % der Tiefe, Dicke %) - so gehen auch Zwischenwerte, "
         "die keine Nummer trifft, etwa '2.5 40 11.5'. 0012 bzw. '0 0 12' ist symmetrisch. Die Hinterkante "
         "wird geschlossen gerechnet, der Draht kann keine offene schneiden.", "airfoil"),
        ("root_chord", "Wurzeltiefe", "mm", "100",
         "Profiltiefe (Sehnenlaenge) an der Wurzel, Nasenleiste bis Hinterkante.", "num"),
        ("tip_airfoil", "Profil am Ende", "", "",
         "Profil fuer das aeussere Ende: Datei, NACA-Nummer oder die drei Zahlen, wie an der Wurzel. "
         "Leer = gleiches Profil wie an der Wurzel.", "airfoil"),
        ("tip_chord", "Endtiefe", "mm", "80",
         "Profiltiefe am aeusseren Ende. Gleich der Wurzeltiefe = Rechteckfluegel.", "num"),
        ("panel", "Panellaenge", "mm", "400",
         "Laenge des Stuecks von Wurzel bis Ende (Halbspannweite bei einem Fluegel je Seite).", "num"),
        ("area", "Flaeche", "dm²", "",
         "Flaeche dieses Panels (bei zwei gleichen Haelften die halbe Fluegelflaeche). Leer = Tiefen wie "
         "eingegeben. Sonst werden Wurzel- und Endtiefe aus Flaeche, Panellaenge und Zuspitzung berechnet: "
         "Wurzeltiefe = 2*Flaeche / (Panel * (1 + Zuspitzung)).", "num"),
        ("taper", "Zuspitzung", "", "1",
         "Endtiefe / Wurzeltiefe fuer die Berechnung aus der Flaeche. 1 = Rechteck, 0.5..0.7 = Trapez.", "num"),
        ("sweep", "Pfeilung", "mm", "0",
         "Um so viel liegt die Nasenleiste am Ende weiter hinten als an der Wurzel. 0 = gerade Nasenleiste.", "num"),
        ("washout", "Schraenkung", "Grad", "0",
         "Verdrehung des Endprofils um seine Viertelsehne. Positiv = Nase am Ende nach unten.", "num"),
        ("dihedral", "V-Form", "Grad", "0",
         "Anstellung dieses Panels gegen die Waagerechte (je Seite). Der Draht kann die schraege "
         "Wurzelflaeche nicht schneiden (er laeuft zwischen den Tuermen fast waagerecht, die Flaeche steht "
         "fast senkrecht) - das Panel wird gerade geschnitten, der Winkel kommt in den Verbinder oder wird "
         "als Keil an der Wurzelkante geschliffen; die Masse dafuer stehen im Ergebnis.", "num"),
        ("mirror", "Spiegelverkehrt", "", "nein",
         "Die Wurzel liegt immer am Turm mit dem fest eingespannten Draht (Maschine: 'Draht fest an Turm'), "
         "das Ende zeigt zum Turm mit dem Gewicht. Fuer den gegenueberliegenden Fluegel 'ja' waehlen: "
         "das Profil wird kopfueber geschnitten, das fertige Teil um seine Sehnenachse gedreht ergibt "
         "das Spiegelbild. Bei Rechteckfluegeln ohne Schraenkung unnoetig.", "bool"),
    ]),
    ("ruder", "Ruder", [
        ("aileron", "Rudertiefe", "% der Tiefe", "0",
         "Tiefe des Ruders (Querruder/Klappe) ab Hinterkante in Prozent der Profiltiefe. 0 = kein "
         "Ruderschnitt. Sonst faehrt der Draht nach dem Profil im Kanal der Unterseite zur Scharnierlinie "
         "zurueck und schneidet von unten bis unter die Oberseite; die Oberseite bleibt als Scharnierhaut "
         "stehen. Der Schnitt laeuft ueber die ganze Blockbreite (Draht), das Ruder wird in Spannrichtung "
         "danach mit dem Messer abgelaengt.", "num"),
        ("hinge_skin", "Scharnierhaut", "mm", "1.5",
         "So viel Schaum bleibt an der Oberseite stehen (Folienscharnier).", "num"),
        ("hinge_v", "Kerbe unten", "mm", "0",
         "Breite der V-Kerbe an der Unterseite, damit das Ruder nach unten ausschlagen kann. "
         "0 = gerader Schlitz (nur Schnittbreite).", "num"),
    ]),
    ("rippen", "Rippen", [
        ("mode", "Was schneiden", "", "ganzes Teil",
         "Ganzes Teil: der Fluegel wird am Stueck geschnitten, Wurzel- und Endprofil an je einem Turm. "
         "Rippen: statt des Panels werden einzelne Rippen geschnitten - jede aus einem eigenen Stueck "
         "Styropor, die Software sagt vor jeder, wie gross es sein muss. Dabei fahren beide Tuerme "
         "gleich (die Rippe ist duenn, ihre Neigung bei Zuspitzung wird vernachlaessigt), aber jede Rippe "
         "bekommt die Tiefe und Schraenkung ihrer Stelle. Holmnuten behalten ihr Mass - eine Leiste wird "
         "ja nicht duenner, nur weil die Rippe kleiner ist.", "choice:ganzes Teil|Rippen"),
        ("ribs", "Anzahl Rippen", "", "8",
         "Wie viele Rippen ueber die Panellaenge, gleichmaessig verteilt, die erste an der Wurzel, die "
         "letzte am Ende.", "int"),
        ("rib_thick", "Rippendicke", "mm", "5",
         "Dicke der Rippe = Breite des Styroporstuecks in Spannrichtung.", "num"),
    ]),
    ("holm", "Holme", [
        ("holm1", "Holm 1", "", "",
         "Aussparung fuer eine Holzleiste: " + SPAR_HELP + " Das Haekchen schaltet den Holm ein und aus; "
         "der Wert bleibt stehen (in der Datei steht er dann mit 'aus' davor).", "opttext"),
        ("holm2", "Holm 2", "", "", "Zweiter Holm, gleiche Schreibweise. Leer oder Haekchen weg = keiner.", "opttext"),
        ("holm3", "Holm 3", "", "", "Dritter Holm. Leer oder Haekchen weg = keiner.", "opttext"),
        ("holm4", "Holm 4", "", "", "Vierter Holm. Leer oder Haekchen weg = keiner.", "opttext"),
        ("holm5", "Holm 5", "", "", "Fuenfter Holm. Leer oder Haekchen weg = keiner.", "opttext"),
        ("holm6", "Holm 6", "", "", "Sechster Holm. Leer oder Haekchen weg = keiner.", "opttext"),
    ]),
    ("lage", "Lage im Schneider", [
        ("root_gap", "Wurzelebene ab Turm", "mm", "150",
         "Abstand der Wurzelseite des Blocks vom Turm mit dem festen Draht, entlang des Drahts. "
         "Schiene und Aufbau geben vor, wie nah der Block an den Turm kann.", "num"),
        ("block_x", "Block Rueckseite X", "mm", "20",
         "Abstand der Blockrueckseite (Hinterkantenseite) vom Referenzpunkt nach vorn. Dort taucht der "
         "Draht ein. So gross, dass der geparkte heisse Draht den Block nicht anschmilzt. "
         "Die Nasenleiste zeigt nach vorn.", "num"),
        ("table_y", "Tischoberkante Y", "mm", "20",
         "Hoehe der Tischoberkante (= Blockunterkante) ueber dem Draht-Null. Das Profil liegt 'Rand' "
         "darueber; die Sehnenhoehe folgt daraus. Der Block-Schritt nennt den moeglichen Bereich "
         "(Verfahrweg) und wie weit der Tisch reichen darf.", "num"),
        ("lead", "Einlauf", "mm", "12",
         "Strecke im Schaum von der Blockrueckseite bis zur Hinterkante: der Draht schneidet sich gerade "
         "ein, bevor das Profil beginnt, und laeuft dort wieder aus. Verschiebt das Profil im Block, "
         "nicht den Block.", "num"),
    ]),
    ("schnitt", "Schnitt", [
        ("points", "Stuetzpunkte je Seite", "", "60",
         "Punkte je Profilseite (oben/unten). Mehr = glatter, mehr G-Code-Zeilen.", "int"),
        ("margin", "Rand", "mm", "10",
         "Mindestabstand des Profils zu Vorderseite, Ober-, Unterseite und Endseite des Blocks. "
         "Nicht zur Wurzelseite (dort liegt die Wurzel) und nicht zur Rueckseite (dort gilt der Einlauf). "
         "Daraus folgt der Mindestblock.", "num"),
    ]),
    ("block", "Block", [
        ("block_s", "Block Anfang ab Wurzel", "mm", "",
         "Abstand der wurzelseitigen Blockflaeche von der Wurzelebene, in Spannrichtung. "
         "0 oder leer = der Block beginnt an der Wurzel.", "num"),
        ("block_w", "Block Breite", "mm", "",
         "Ausdehnung des Blocks in Spannrichtung. Leer = Panel plus Rand.", "num"),
        ("block_len", "Block Laenge", "mm", "", "Leer = Mindestblock (Profil plus Rand).", "num"),
        ("block_h", "Block Hoehe", "mm", "", "Ab Tischoberkante (der Block liegt auf dem Tisch). Leer = Mindestblock.", "num"),
    ]),
]


def field_catalogue(fields=None) -> dict[str, tuple]:
    return {key: (label, unit, default, help_, kind)
            for _, _, group in (fields or FIELDS) for key, label, unit, default, help_, kind in group}


def _template(fields=None, head: tuple[str, ...] = ("; Fluegel-Panel fuer den Schaumschneider. Alle Masse in mm.",
                                                    "; Zeilen mit ; sind Kommentare. Profildateien liegen in airfoil/.")) -> str:
    out = list(head) + [""]
    for section, title, group in (fields or FIELDS):
        out.append(f"[{section}]  ; {title}")
        for key, label, unit, default, help_, kind in group:
            u = f" [{unit}]" if unit else ""
            out.append(f"{key:<12} = {default:<12} ; {label}{u}: {help_}")
        out.append("")
    return "\n".join(out)


def to_text(values: dict[str, str], fields=None, head: str = "; foamcut wing") -> str:
    """Form values -> the .wing text format (the serialisation, and what parse() reads)."""
    out = [head, ""]
    for section, title, group in (fields or FIELDS):
        out.append(f"[{section}]")
        for key, label, unit, default, help_, kind in group:
            out.append(f"{key} = {values.get(key, '')}")
        out.append("")
    return "\n".join(out)


def from_text(text: str, fields=None) -> dict[str, str]:
    """.wing text -> raw form values (strings), unknown keys ignored."""
    values = {key: default for key, (_, _, default, _, _) in field_catalogue(fields).items()}
    legacy_te_x = None
    seen_block_x = False
    values_seen: set[str] = set()
    for raw in text.splitlines():
        line = raw.split(";", 1)[0].split("#", 1)[0].strip()
        if "=" in line and not line.startswith("["):
            key, _, value = line.partition("=")
            key, value = key.strip().lower(), value.strip()
            if key == "side" and value:
                key, value = "mirror", legacy_side_to_mirror(value)
            if key == "te_x" and value:
                legacy_te_x = value
                continue
            if key == "chord_y":
                continue                      # legacy; WingPage.load_spec converts it to table_y
            if key == "block_y":
                if value and "table_y" not in values_seen:
                    values["table_y"] = value
                continue
            if key == "block_x" and value:
                seen_block_x = True
            if key in values:
                values[key] = value
                if value:
                    values_seen.add(key)
    if legacy_te_x is not None and not seen_block_x:
        try:
            lead = float((values.get("lead") or "0").replace(",", "."))
            values["block_x"] = f"{float(legacy_te_x.replace(',', '.')) - lead:g}"
        except ValueError:
            values["block_x"] = legacy_te_x
    return values


TEMPLATE = _template()

_NUMERIC = {
    "root_chord", "tip_chord", "panel", "area", "taper", "sweep", "washout", "dihedral", "root_gap", "block_x", "te_x",
    "table_y", "chord_y", "lead", "block_s", "block_w", "block_len", "block_y", "block_h",
    "points", "margin", "aileron", "hinge_skin", "hinge_v", "ribs", "rib_thick",
}
_MACHINE_KEYS = {"kerf", "feed", "wire", "warmup"}     # accepted in old files, ignored
_REQUIRED = {"root_airfoil", "root_chord", "panel", "root_gap", "block_x"}

# The table may come no closer than this to the wire (Y, mm) ...
TABLE_CLEARANCE = 2.0
# ... and its rear edge no closer than this to the parked wire at X=0 (mm).
TABLE_REST_CLEARANCE = 5.0
_BOOL = {"ja": True, "nein": False, "yes": True, "no": False, "true": True, "false": False, "1": True, "0": False}


def chords_from_area(area_dm2: float, panel: float, taper: float) -> tuple[float, float]:
    """Trapezoid of the given area (dm²) over the panel length: root and tip chord (mm)."""
    c_root = 2.0 * area_dm2 * 1e4 / (panel * (1.0 + taper))
    return c_root, taper * c_root


def legacy_side_to_mirror(value: str) -> str:
    """Pre-2026-09 files said `side = links|rechts`; rechts meant root at tower 2,
    which is the fixed-wire tower on this machine, i.e. not mirrored."""
    v = value.strip().lower()
    if v in ("rechts", "right"):
        return "nein"
    if v in ("links", "left"):
        return "ja"
    raise WingError(f"side muss links oder rechts sein, nicht {value!r}")


class WingError(ValueError):
    pass


@dataclass
class WingSpec:
    root_airfoil: str = ""
    root_chord: float = 0.0
    tip_airfoil: str = ""
    tip_chord: float | None = None
    panel: float = 0.0
    area: float | None = None           # dm²; given -> chords follow from panel and taper
    taper: float = 1.0
    sweep: float = 0.0
    washout: float = 0.0
    dihedral: float = 0.0               # per panel, degrees; informational - see FIELDS
    mirror: bool = False
    root_gap: float = 0.0
    block_x: float = 0.0
    table_y: float = 20.0
    lead: float = 12.0
    te_x: float | None = None           # pre-2026-09 files placed the trailing edge instead of the block
    chord_y: float | None = None        # ... and the chord height instead of the table; wins if given
    block_s: float | None = None
    block_w: float | None = None
    block_len: float | None = None
    block_y: float | None = None        # legacy input: the block bottom used to be free, now it is the table
    block_h: float | None = None
    points: int = 60
    mode: str = "ganzes Teil"
    ribs: int = 8
    rib_thick: float = 5.0
    holm1: str = ""
    holm2: str = ""
    holm3: str = ""
    holm4: str = ""
    holm5: str = ""
    holm6: str = ""
    spars: str = ""             # older files: all spars in one line, separated by ;
    margin: float = 10.0
    aileron: float = 0.0                # % of chord, 0 = no hinge cut
    hinge_skin: float = 1.5
    hinge_v: float = 0.0

    @classmethod
    def parse(cls, text: str) -> "WingSpec":
        spec = cls()
        seen = set()
        for n, raw in enumerate(text.splitlines(), start=1):
            line = raw.split(";", 1)[0].split("#", 1)[0].strip()
            if not line or line.startswith("["):
                continue
            if "=" not in line:
                raise WingError(f"Zeile {n}: erwartet 'name = wert': {raw.strip()!r}")
            key, _, value = line.partition("=")
            key, value = key.strip().lower(), value.strip()
            if key == "side":                       # old files: rechts = Wurzel an Turm 2
                key, value = "mirror", legacy_side_to_mirror(value)
            if key in _MACHINE_KEYS:                # old files: these live in machine.json now
                continue
            if not hasattr(spec, key):
                raise WingError(f"Zeile {n}: unbekannter Parameter {key!r}")
            if value == "":
                continue
            if key == "mirror":
                if value.lower() not in _BOOL:
                    raise WingError(f"Zeile {n}: mirror muss ja oder nein sein, nicht {value!r}")
                spec.mirror = _BOOL[value.lower()]
            elif key in _NUMERIC:
                try:
                    num = float(value.replace(",", "."))
                except ValueError:
                    raise WingError(f"Zeile {n}: {key} braucht eine Zahl, nicht {value!r}") from None
                setattr(spec, key, int(num) if key in ("points", "ribs") else num)
            else:
                setattr(spec, key, value)
            seen.add(key)
        if spec.te_x is not None and "block_x" not in seen:
            spec.block_x = spec.te_x - spec.lead      # same cut as the old file: block face lead behind the TE
            seen.add("block_x")
        if spec.block_y is not None and "table_y" not in seen and spec.chord_y is None:
            spec.table_y = spec.block_y           # old file: block bottom = table
            seen.add("table_y")
        if spec.chord_y is None and "table_y" not in seen:
            raise WingError("fehlt: table_y")
        missing = _REQUIRED - seen
        if missing:
            raise WingError("fehlt: " + ", ".join(sorted(missing)))
        if spec.area is not None:
            if spec.area <= 0 or spec.taper <= 0 or spec.panel <= 0:
                raise WingError("area, taper und panel muessen > 0 sein")
            spec.root_chord, spec.tip_chord = chords_from_area(spec.area, spec.panel, spec.taper)
        if spec.tip_chord is None:
            spec.tip_chord = spec.root_chord
        if not spec.tip_airfoil:
            spec.tip_airfoil = spec.root_airfoil
        if spec.points < 8:
            raise WingError("points: mindestens 8")
        if spec.ribs < 2:
            raise WingError("ribs: mindestens 2 (Wurzel und Ende)")
        if spec.rib_thick <= 0:
            raise WingError("rib_thick muss > 0 sein")
        for k in ("root_chord", "tip_chord", "panel"):
            if getattr(spec, k) <= 0:
                raise WingError(f"{k} muss > 0 sein")
        if spec.lead < 0 or spec.margin < 0:
            raise WingError("lead und margin duerfen nicht negativ sein")
        if not 0 <= spec.aileron < 100 or spec.hinge_skin < 0 or spec.hinge_v < 0:
            raise WingError("aileron 0..99 %, hinge_skin und hinge_v nicht negativ")
        return spec


# ------------------------------------------------------------ geometry ------
Point = tuple[float, float]


def _y_at(pts: list[Point], x: float) -> float:
    """Linear interpolation of y at x along a polyline (x need not be monotonic)."""
    for (xa, ya), (xb, yb) in zip(pts, pts[1:]):
        if (xa - x) * (xb - x) <= 0 and xa != xb:
            return ya + (yb - ya) * (x - xa) / (xb - xa)
    return min(pts, key=lambda q: abs(q[0] - x))[1]


AILERON_STEPS = 6        # points along the lower-surface channel to and from the hinge


@dataclass
class Spar:
    """One wooden spar. `deg` is the angle around the centre of the section,
    clockwise from straight up (0 up, 90 forward, 180 down, 270 back); the
    slot sits where that ray leaves the outline, square to it. `inner` makes
    it a closed hole a millimetre under the skin instead of an open slot.

    Older wing files gave the position along the chord instead (`dist`, `rel`,
    `where` = oben|unten|innen); those are still read.
    """
    w: float
    h: float
    deg: float | None = None
    inner: bool = False
    dist: float = 0.0           # legacy: from the leading edge
    rel: bool = False           # legacy: dist is a percentage of the chord
    where: str = ""             # legacy: oben | unten | innen

    def label(self) -> str:
        if self.deg is not None:
            return f"{self.deg:g}°{' innen' if self.inner else ''} {self.w:g}x{self.h:g}"
        return f"{self.dist:g}{'%' if self.rel else ' mm'} {self.where} {self.w:g}x{self.h:g}"

    def x(self, chord: float, te_x: float) -> float:
        """Legacy placement: centre of the slot in machine X (LE at te_x + chord)."""
        d = chord * self.dist / 100.0 if self.rel else self.dist
        return te_x + chord - d


_SPAR_RE = re.compile(r"^\s*([-+]?[\d.,]+)\s*(?:°|grad)?\s*(innen\s+)?([\d.,]+)\s*[xX*]\s*([\d.,]+)\s*$",
                      re.IGNORECASE)
_SPAR_OLD = re.compile(r"^\s*([-+]?[\d.,]+)\s*(%?)\s+(oben|unten|innen)\s+([\d.,]+)\s*[xX*]\s*([\d.,]+)\s*$",
                       re.IGNORECASE)


def parse_spars(text: str) -> list[Spar]:
    """'0 6x4; 180 innen 8x5' -> [Spar, ...]; lines switched off with 'aus' and
    empty ones are ignored. The old 'oben|unten' wing lines still work."""
    num = lambda t: float(t.replace(",", "."))
    out = []
    for part in (text or "").replace("\n", ";").split(";"):
        if not part.strip() or part.strip().lower().startswith(("aus", "off", "nein")):
            continue                      # switched off, the value is kept for later
        m = _SPAR_RE.match(part)
        if m:
            spar = Spar(num(m.group(3)), num(m.group(4)), deg=num(m.group(1)), inner=bool(m.group(2)))
        else:
            m = _SPAR_OLD.match(part)
            if not m:
                raise WingError(f"Holm {part.strip()!r}: erwartet " + SPAR_HELP.split(".")[0])
            spar = Spar(num(m.group(4)), num(m.group(5)), dist=num(m.group(1)), rel=m.group(2) == "%",
                        where=m.group(3).lower(), inner=m.group(3).lower() == "innen")
        if spar.w <= 0 or spar.h <= 0:
            raise WingError(f"Holm {part.strip()!r}: Breite und Hoehe muessen > 0 sein")
        out.append(spar)
    return out


def spar_list(spec: "WingSpec") -> list[Spar]:
    """Every filled-in spar line of a spec, empty ones ignored."""
    return parse_spars("; ".join(t for t in ([getattr(spec, f"holm{k}", "") for k in range(1, 7)]
                                             + [spec.spars]) if t and t.strip()))


def apply_spars(loop: list[Point], chord: float, te_x: float, spars: list[Spar],
                notches: bool = True, holes: bool = True,
                kerf: float = 0.0) -> tuple[list[Point], list[list[Point]], list[int]]:
    """Cut the spar slots into one section. Returns the outer walk (still
    starting where it did), the closed hole loops and the walk indices of the
    slot corners - the loft needs them to pair both sides up."""
    outer = loop[:-1] if len(loop) > 1 and math.dist(loop[0], loop[-1]) < 1e-9 else list(loop)
    start = outer[0]
    cw = geom.signed_area(outer) < 0              # airfoil loops run clockwise; the slot code wants CCW
    if cw:
        outer = list(reversed(outer))
    hole_loops: list[list[Point]] = []
    keys: list[int] = []
    for spar in sorted(spars, key=lambda sp: -(sp.deg if sp.deg is not None else sp.x(chord, te_x))):
        try:
            if spar.inner:
                if not holes:
                    continue
                if spar.deg is None:              # legacy: centred between the two surfaces at x
                    x = spar.x(chord, te_x)
                    x1, x2 = x - spar.w / 2, x + spar.w / 2
                    yc = (min(geom.surface_y(outer, x1, False), geom.surface_y(outer, x2, False))
                          + max(geom.surface_y(outer, x1, True), geom.surface_y(outer, x2, True))) / 2
                    loop_h = geom.rect(x1 + kerf / 2, yc - spar.h / 2 + kerf / 2,
                                       x2 - kerf / 2, yc + spar.h / 2 - kerf / 2)
                else:
                    loop_h = geom.hole_ray(outer, spar.deg, max(spar.w - kerf, 0.2),
                                           max(spar.h - kerf, 0.2))
                if any(not geom.inside(q, outer) for q in loop_h):
                    raise ValueError("Loch passt nicht in den Querschnitt")
                hole_loops.append(loop_h)
            else:
                if not notches:
                    continue
                # the wire melts `kerf` more than it travels: a w wide slot
                # needs a path that is kerf narrower
                w = max(spar.w - kerf, 0.2)
                if spar.deg is None:              # legacy: from the upper or lower surface at x
                    outer, _ = geom.notch_normal(outer, spar.x(chord, te_x), w, spar.h, spar.where == "oben")
                else:
                    outer, _ = geom.notch_ray(outer, spar.deg, w, spar.h)
        except ValueError as e:
            raise WingError(f"Holm {spar.label()} (Querschnitt {chord:g} mm tief): {e}") from None
    if cw:
        outer = list(reversed(outer))
    if spars and outer[0] != start:               # a slot rotates the loop - start where we did
        k = min(range(len(outer)), key=lambda i: math.dist(outer[i], start))
        outer = outer[k:] + outer[:k]
    for i, q in enumerate(outer):
        if all(abs(q[0] - r[0]) > 1e-9 or abs(q[1] - r[1]) > 1e-9 for r in loop):
            keys.append(i)                        # a point a slot added
    return outer + [outer[0]], hole_loops, keys


def _profile_mm(loop_dat: list[Point], chord: float, te_x: float, chord_y: float,
                twist_deg: float, kerf: float, aileron: tuple[float, float, float] | None = None) -> list[Point]:
    """Airfoil loop (chord 1, x from LE) -> machine XY at the given chord.

    `aileron` = (percent of chord, skin mm, v-notch width mm) appends the hinge
    cut: back along the already cut lower channel to the hinge line, up to
    `skin` below the upper surface, down again and back to the trailing edge.
    """
    # local frame: x from LE toward TE, y up, in mm - standard orientation
    local = [(x * chord, y * chord) for x, y in loop_dat]
    local = af.offset_loop(local, kerf / 2.0)
    if aileron and aileron[0] > 0:
        pct, skin, v = aileron
        n = (len(local) + 1) // 2
        upper, lower = local[:n], local[n - 1:]              # TE->LE, LE->TE
        x_h = chord * (1.0 - pct / 100.0)
        x_te = local[-1][0]
        x1, x2 = min(x_h + v / 2.0, x_te), x_h - v / 2.0     # x1 nearer the TE
        apex = (x_h, _y_at(upper, x_h) - kerf - skin)         # true skin = wire path - kerf/2 each side
        fwd = [(x, _y_at(lower, x)) for x in _linspace(x_te, x1, AILERON_STEPS)[1:]]
        back = [(x, _y_at(lower, x)) for x in _linspace(x2, x_te, AILERON_STEPS)]
        local = local + fwd + [apex] + back
    if twist_deg:
        px, py = 0.25 * chord, 0.0                     # rotate about quarter chord
        c, s = math.cos(math.radians(twist_deg)), math.sin(math.radians(twist_deg))
        # nose-down for positive twist: LE (dx < 0 here, since x runs LE->TE... ) handled below
        rot = []
        for x, y in local:
            dx, dy = x - px, y - py
            # LE is at dx = -px (negative); nose down => LE dy decreases => rotate by +twist
            rot.append((px + dx * c - dy * s, py + dx * s + dy * c))
        local = rot
    # machine X grows toward the LE (front): TE at te_x, LE at te_x + chord
    return [(te_x + chord - x, chord_y + y) for x, y in local]


def _linspace(a: float, b: float, n: int) -> list[float]:
    return [a + (b - a) * i / (n - 1) for i in range(n)]


@dataclass
class WingPath:
    root: list[Point]
    tip: list[Point]
    tower1: list[Point]
    tower2: list[Point]
    entry_root: Point
    entry_tip: Point
    entry_t1: Point
    entry_t2: Point
    s_root: float
    s_tip: float
    tower_gap: float
    block: tuple[float, float, float, float]        # x, y, len, h
    block_s: tuple[float, float] = (0.0, 0.0)       # span range of the block (s values)
    min_block: tuple = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)   # x, y, len, h, start (from root), width
    chord_y: float = 0.0                            # derived chord height
    table_y: float = 0.0                            # table top = block bottom
    table_range: tuple = (0.0, 0.0)                 # lowest / highest table the travel allows
    table_max: tuple = (0.0, 0.0, 0.0, 0.0)         # s_lo, s_hi, x_lo, x_hi the table may occupy
    root_tower: int = 2                             # tower the root plane is nearer to
    mirrored: bool = False
    faces: list = field(default_factory=list)       # [(s, profile points)] at both block faces
    notes: list[str] = field(default_factory=list)
    boards: list = field(default_factory=list)      # slices: one WingPath-bearing Board per foam board
    programs: list = field(default_factory=list)    # [(name, gcode)] when a job is several programs (one per board)

    def section(self, s: float) -> list[Point]:
        """The profile the wire cuts in the plane at span position s."""
        f = (s - self.s_root) / (self.s_tip - self.s_root)
        return [(r[0] + (t[0] - r[0]) * f, r[1] + (t[1] - r[1]) * f)
                for r, t in zip(self.root, self.tip)]

    def extents(self) -> dict[str, tuple[float, float]]:
        pts1 = self.tower1 + [self.entry_t1, (0.0, 0.0)]
        pts2 = self.tower2 + [self.entry_t2, (0.0, 0.0)]
        return {
            "X": (min(p[0] for p in pts1), max(p[0] for p in pts1)),
            "Y": (min(p[1] for p in pts1), max(p[1] for p in pts1)),
            "U": (min(p[0] for p in pts2), max(p[0] for p in pts2)),
            "V": (min(p[1] for p in pts2), max(p[1] for p in pts2)),
        }


def loft(spec, root: list[Point], tip: list[Point], machine: Machine, mirrored: bool = False) -> WingPath:
    """Place two contours (machine X, y relative to their reference line) between
    the towers and wrap them: table, chord height, block, entry, carriage paths.

    `spec` supplies the placement: block_x, lead, table_y (or legacy chord_y),
    margin, root_gap, panel and the block_* overrides. Wings and free shapes
    share this; what differs is how the contours are made.
    """
    gap = machine.tower_gap_mm
    root_tower = machine.wire_fixed_tower
    # Longer than the machine? Not an error: the part may be meant as a body
    # (STL) that is later cut as slices. Say so and carry on - the numbers are
    # still right, only this machine cannot run them in one piece.
    too_long = spec.root_gap + spec.panel > gap + 1e-9
    if root_tower == 1:
        s_root, s_tip = spec.root_gap, spec.root_gap + spec.panel
    else:
        s_root, s_tip = gap - spec.root_gap, gap - spec.root_gap - spec.panel

    def extrapolate(pr: Point, pt: Point, s: float) -> Point:
        f = (s - s_root) / (s_tip - s_root)
        return (pr[0] + (pt[0] - pr[0]) * f, pr[1] + (pt[1] - pr[1]) * f)

    # where the foam is along the span, and what the wire cuts at its two faces
    toward_tip = 1.0 if s_tip > s_root else -1.0
    start = spec.block_s or 0.0
    width = spec.block_w if spec.block_w is not None else max(spec.panel + spec.margin - start, 0.0)
    s_a = s_root + toward_tip * start
    s_b = s_a + toward_tip * width
    faces_rel = [[extrapolate(pr, pt, sv) for pr, pt in zip(root, tip)] for sv in (s_a, s_b)]
    min_rel = min(q[1] for f in faces_rel for q in f)      # lowest cut point relative to the chord
    m = spec.margin
    if spec.chord_y is not None:                           # legacy file: chord given, table follows
        chord_y, table_y = spec.chord_y, spec.chord_y + min_rel - m
    else:
        table_y = spec.table_y
        chord_y = table_y + m - min_rel                    # profile sits `margin` above the table
    lift = lambda pts: [(x, y + chord_y) for x, y in pts]
    root, tip = lift(root), lift(tip)
    tower1 = [extrapolate(pr, pt, 0.0) for pr, pt in zip(root, tip)]
    tower2 = [extrapolate(pr, pt, gap) for pr, pt in zip(root, tip)]

    entry_root = entry_tip = (spec.block_x, chord_y)
    entry_t1 = extrapolate(entry_root, entry_tip, 0.0)
    entry_t2 = extrapolate(entry_root, entry_tip, gap)

    path = WingPath(root, tip, tower1, tower2, entry_root, entry_tip, entry_t1, entry_t2,
                    s_root, s_tip, gap, (0.0, 0.0, 0.0, 0.0), root_tower=root_tower, mirrored=mirrored,
                    chord_y=chord_y, table_y=table_y)
    path.block_s = (s_a, s_b)
    path.faces = [(s_a, lift(faces_rel[0])), (s_b, lift(faces_rel[1]))]

    # smallest block that holds the cut with the margins: back face at block_x
    # (the wire enters there), bottom on the table, everything else profile plus margin
    fpts = path.faces[0][1] + path.faces[1][1]
    xmax = max(q[0] for q in fpts) + m
    ymin, ymax = min(q[1] for q in fpts) - m, max(q[1] for q in fpts) + m
    path.min_block = (spec.block_x, ymin, xmax - spec.block_x, ymax - ymin, start, width)
    bx = spec.block_x
    bl = spec.block_len if spec.block_len is not None else xmax - bx
    by = table_y                                            # the block lies on the table
    bh = spec.block_h if spec.block_h is not None else ymax - ymin
    path.block = (bx, by, bl, bh)

    # table: how low/high the travel allows it, and how far it may reach before
    # the wire (extrapolated beyond the block) would dip into it
    carriage = tower1 + tower2 + [entry_t1, entry_t2]
    off_min = min(q[1] for q in carriage) - chord_y
    off_max = max(q[1] for q in carriage) - chord_y
    t_lo = min_rel - m - off_min                            # carriages just reach Y=0
    t_hi = (min(machine.travel_mm["Y"], machine.travel_mm["V"]) - (m - min_rel + off_max)
            if machine.has_travel() else float("inf"))
    path.table_range = (t_lo, t_hi)
    limit = table_y + TABLE_CLEARANCE

    def clear(sv: float) -> bool:
        return min(q[1] for q in path.section(sv)) >= limit

    s_lo, s_hi = min(s_a, s_b), max(s_a, s_b)
    while s_lo - 1.0 >= 0.0 and clear(s_lo - 1.0):
        s_lo -= 1.0
    while s_hi + 1.0 <= gap and clear(s_hi + 1.0):
        s_hi += 1.0
    path.table_max = (max(s_lo, 0.0), min(s_hi, gap), TABLE_REST_CLEARANCE, xmax)

    if too_long:
        path.notes.append(f"ZU LANG FUER DIE MASCHINE: Wurzelabstand + Laenge = {spec.root_gap + spec.panel:g} mm, "
                          f"Turmabstand nur {gap:g} mm. Als Koerper (STL) und fuer Rippen aus Scheiben "
                          f"trotzdem brauchbar - am Stueck schneiden laesst es sich nicht.")
    path.notes.append(f"Wurzel an Turm {root_tower} (Draht fest, s={s_root:g}), Ende bei s={s_tip:g}, "
                      f"Turmabstand {gap:g}" + (", SPIEGELVERKEHRT (Profil kopfueber)" if mirrored else ""))
    path.notes.append(f"Mindestblock: {xmax - bx:.0f} x {ymax - ymin:.0f} x "
                      f"{width:.0f} mm (Laenge x Hoehe x Breite), Rueckseite X={bx:g}, "
                      f"Unterkante Y={ymin:.1f}, ab Wurzelebene {start:g}")
    hi_txt = f"{t_hi:.1f}" if t_hi != float("inf") else "?"
    path.notes.append(f"Tisch: Oberkante Y={table_y:.1f} (moeglich {t_lo:.1f} bis {hi_txt}), Sehne Y={chord_y:.1f}; "
                      f"maximal s={path.table_max[0]:.0f}..{path.table_max[1]:.0f} "
                      f"(Breite {path.table_max[1] - path.table_max[0]:.0f} mm), X ab {TABLE_REST_CLEARANCE:g} nach vorn")
    if table_y < t_lo - 1e-6:
        path.notes.append(f"Tisch zu niedrig: Schlitten muessten unter Y=0 ({t_lo:.1f} ist das Minimum)")
    if table_y > t_hi + 1e-6:
        path.notes.append(f"Tisch zu hoch: Schlitten ueber dem Verfahrweg ({t_hi:.1f} ist das Maximum)")
    if not machine.tower_gap_measured:
        path.notes.append("TURMABSTAND NICHT GEMESSEN - 800 ist ein Platzhalter. Abstand der "
                          "Drahtaufhaengungen messen und eintragen; er skaliert den Schnitt.")
    if start > 0 or spec.block_w is not None:
        desc = []
        for s, pts in path.faces:
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            desc.append(f"{max(xs) - min(xs):.1f} x {max(ys) - min(ys):.1f}")
        path.notes.append(f"Block bei s={min(s_a, s_b):g}..{max(s_a, s_b):g}: Profil dort "
                          f"{desc[0]} mm / {desc[1]} mm (Tiefe x Dicke)")
    if min(s_a, s_b) < 0 or max(s_a, s_b) > gap:
        path.notes.append("Block liegt ausserhalb der Tuerme!")
    for label, pts in (("wurzelseitige Blockflaeche", path.faces[0][1]),
                       ("endseitige Blockflaeche", path.faces[1][1])):
        # points behind the block face are travel in the air (contours, slices
        # leave and return there), not foam that would need a bigger block
        inside = [p for p in pts if p[0] >= bx - 1e-6]
        ys = [p[1] for p in inside]
        xs = [p[0] for p in inside]
        if inside and (min(ys) < by - 1e-6 or max(ys) > by + bh + 1e-6 or max(xs) > bx + bl + 1e-6):
            path.notes.append(f"Profil ragt aus dem Block ({label})")
    return path


def build_path(spec: WingSpec, machine: Machine, airfoil_dir: Path) -> WingPath:
    _, r_up, r_lo = _surfaces(spec.root_airfoil, airfoil_dir)
    _, t_up, t_lo = _surfaces(spec.tip_airfoil or spec.root_airfoil, airfoil_dir)
    loop_r = af.resample_loop(r_up, r_lo, spec.points)
    loop_t = af.resample_loop(t_up, t_lo, spec.points)

    # the rearmost trailing edge sits `lead` in front of the block face; the
    # wire enters at the face and cuts straight in along the chord line
    rear = min(0.0, spec.root_chord - spec.sweep - spec.tip_chord)     # < 0: the tip TE is further back
    te_x = spec.block_x + spec.lead - rear
    tip_te_x = te_x + spec.root_chord - spec.sweep - spec.tip_chord
    # build relative to the chord line (y = 0) first: the chord height follows
    # from the table below, which needs the profile's lowest point
    ail = (spec.aileron, spec.hinge_skin, spec.hinge_v) if spec.aileron > 0 else None
    root = _profile_mm(loop_r, spec.root_chord, te_x, 0.0, 0.0, machine.kerf_mm, ail)
    tip = _profile_mm(loop_t, spec.tip_chord, tip_te_x, 0.0, spec.washout, machine.kerf_mm, ail)
    spars = spar_list(spec)
    spar_notes: list[str] = []
    if spars:
        # the wire cuts the slots that open to the skin; a closed hole would
        # mean slitting the wing open, so it only goes into the STL
        root, _, keys_r = apply_spars(root, spec.root_chord, te_x, spars, holes=False, kerf=machine.kerf_mm)
        tip, _, keys_t = apply_spars(tip, spec.tip_chord, tip_te_x, spars, holes=False, kerf=machine.kerf_mm)
        if keys_r or keys_t:
            n = max(len(root), len(tip)) - 1
            kr = sorted({0} | set(keys_r)); kt = sorted({0} | set(keys_t))
            if len(kr) == len(kt):
                counts = geom.segment_counts(root[:-1], kr, n)
                root = geom.resample_keyed(root[:-1], kr, counts)
                tip = geom.resample_keyed(tip[:-1], kt, counts)
            else:
                raise WingError("Holmnut liegt an der Wurzel und am Ende verschieden - "
                                "Lage in % angeben oder Holm schmaler machen")
        cut = [sp for sp in spars if not sp.inner]
        inner = [sp for sp in spars if sp.inner]
        if cut:
            spar_notes.append("Holmnuten: " + ", ".join(sp.label() for sp in cut))
        if inner:
            spar_notes.append("Innenloecher (" + ", ".join(sp.label() for sp in inner)
                              + ") sind nur im STL - der Draht kaeme nicht hinein, ohne den Fluegel aufzuschlitzen")
    if spec.mirror:
        # upside down about the chord line; turning the cut piece over about its
        # chord axis then gives the mirror-image (opposite-hand) panel
        root = [(x, -y) for x, y in root]
        tip = [(x, -y) for x, y in tip]

    path = loft(spec, root, tip, machine, mirrored=spec.mirror)
    path.notes.extend(spar_notes)
    if ail:
        path.notes.append(f"Ruderschnitt: Scharnier bei {spec.aileron:g} % der Tiefe ab Hinterkante, "
                          f"Haut {spec.hinge_skin:g} mm, Kerbe {spec.hinge_v:g} mm - ueber die ganze Blockbreite")
    gap, s_root, s_tip = path.tower_gap, path.s_root, path.s_tip
    if spec.dihedral:
        # the root face would have to tilt `dihedral` from vertical about the
        # chord axis; the wire cannot do that, so say what to sand or build
        ys = [q[1] for q in root]
        t = max(ys) - min(ys)
        wedge = t * math.tan(math.radians(abs(spec.dihedral)))
        rise = spec.panel * math.sin(math.radians(abs(spec.dihedral)))
        path.notes.append(f"V-Form {spec.dihedral:g} deg: Wurzelflaeche um {wedge:.1f} mm keilfoermig schleifen "
                          f"(Dicke {t:.1f} mm) oder Winkel im Verbinder; das Ende steht dann {rise:.0f} mm hoeher "
                          "als die Wurzel. Der Schnitt selbst bleibt gerade.")

    c_r, c_t = spec.root_chord, spec.tip_chord
    if abs(c_r - c_t) > 1e-9:
        f_apex = c_r / (c_r - c_t)
        s_apex = s_root + (s_tip - s_root) * f_apex
        if 0 <= s_apex <= gap:
            path.notes.append(f"Drahtlinien kreuzen sich bei s={s_apex:.0f} (Profiltiefe 0, dahinter "
                              "gespiegelt) - dort darf kein Schaum liegen")

    return path


def _surfaces(name: str, airfoil_dir: Path):
    """Upper and lower surface of a profile: a NACA number is computed, a name
    is looked up in airfoil/."""
    try:
        return af.surfaces(name, airfoil_dir)
    except ValueError as e:
        raise WingError(str(e)) from None


# -------------------------------------------------------------- g-code ------
def _sections(spec: WingSpec, machine: Machine, airfoil_dir: Path):
    """Root and tip of the finished part (no kerf - this is the wing, not the
    wire path): outer loop and hole loops, in profile coordinates."""
    _, r_up, r_lo = _surfaces(spec.root_airfoil, airfoil_dir)
    _, t_up, t_lo = _surfaces(spec.tip_airfoil or spec.root_airfoil, airfoil_dir)
    loop_r = af.resample_loop(r_up, r_lo, spec.points)
    loop_t = af.resample_loop(t_up, t_lo, spec.points)
    te_x = 0.0
    tip_te_x = spec.root_chord - spec.sweep - spec.tip_chord
    ail = (spec.aileron, spec.hinge_skin, spec.hinge_v) if spec.aileron > 0 else None
    root = _profile_mm(loop_r, spec.root_chord, te_x, 0.0, 0.0, 0.0, ail)
    tip = _profile_mm(loop_t, spec.tip_chord, tip_te_x, 0.0, spec.washout, 0.0, ail)
    spars = spar_list(spec)
    root, holes_r, keys_r = apply_spars(root, spec.root_chord, te_x, spars)
    tip, holes_t, keys_t = apply_spars(tip, spec.tip_chord, tip_te_x, spars)
    if keys_r or keys_t:
        n = max(len(root), len(tip)) - 1
        kr = sorted({0} | set(keys_r)); kt = sorted({0} | set(keys_t))
        if len(kr) != len(kt):
            raise WingError("Holmnut liegt an der Wurzel und am Ende verschieden - Lage in % angeben")
        counts = geom.segment_counts(root[:-1], kr, n)
        root = geom.resample_keyed(root[:-1], kr, counts)
        tip = geom.resample_keyed(tip[:-1], kt, counts)
    return root, tip, holes_r, holes_t


def to_stl(spec: WingSpec, machine: Machine, airfoil_dir: Path) -> bytes:
    """The wing panel as a binary STL: x forward (chord), y up (thickness),
    z along the span from the root (0) to the tip (`panel`). Spar slots and
    holes are in it, so slicing the file gives ribs with the slots."""
    root, tip, holes_r, holes_t = _sections(spec, machine, airfoil_dir)
    tris = mesh.loft_body(root[:-1], tip[:-1], spec.panel, holes_r, holes_t)
    return mesh.to_stl(tris, f"foamcut wing {spec.root_airfoil} {spec.root_chord:g} -> "
                             f"{spec.tip_airfoil or spec.root_airfoil} {spec.tip_chord:g}, "
                             f"Panel {spec.panel:g} mm")


def stl_name(spec: WingSpec) -> str:
    return wing_name(spec)[:-3] + ".stl"


def cuts_ribs(spec: WingSpec) -> bool:
    return (spec.mode or "").strip().lower().startswith("rip")


def rib_paths(spec: WingSpec, machine: Machine, airfoil_dir: Path) -> list[WingPath]:
    """One path per rib. A rib is thin, so both towers cut the same outline -
    its slant at a tapered wing is ignored on purpose; what does follow the
    span is the chord, the twist and the sweep of its station. Spar slots keep
    their size: a wooden strip does not get thinner with the rib."""
    _, r_up, r_lo = _surfaces(spec.root_airfoil, airfoil_dir)
    _, t_up, t_lo = _surfaces(spec.tip_airfoil or spec.root_airfoil, airfoil_dir)
    loop_r = af.resample_loop(r_up, r_lo, spec.points)
    loop_t = af.resample_loop(t_up, t_lo, spec.points)
    spars = spar_list(spec)
    ail = (spec.aileron, spec.hinge_skin, spec.hinge_v) if spec.aileron > 0 else None
    n = max(2, int(spec.ribs))
    out: list[WingPath] = []
    for k in range(n):
        f = k / (n - 1)
        chord = spec.root_chord + (spec.tip_chord - spec.root_chord) * f
        # the two airfoils share their x stations, so they blend point for point
        loop = [(ax + (bx - ax) * f, ay + (by - ay) * f) for (ax, ay), (bx, by) in zip(loop_r, loop_t)]
        te_x = spec.block_x + spec.lead
        prof = _profile_mm(loop, chord, te_x, 0.0, spec.washout * f, machine.kerf_mm, ail)
        if spars:
            prof, _, _ = apply_spars(prof, chord, te_x, spars, holes=False, kerf=machine.kerf_mm)
        if spec.mirror:
            prof = [(x, -y) for x, y in prof]
        rib = copy.copy(spec)
        rib.panel = spec.rib_thick
        rib.block_s = rib.block_len = rib.block_h = None
        rib.block_w = spec.rib_thick          # the piece is exactly as thick as the rib
        path = loft(rib, prof, list(prof), machine, mirrored=spec.mirror)
        path.notes.insert(1, f"Rippe {k + 1} von {n} bei {spec.panel * f:.0f} mm ab der Wurzel, "
                             f"Tiefe {chord:.1f} mm" + (f", Schraenkung {spec.washout * f:.1f} deg"
                                                        if spec.washout else ""))
        out.append(path)
    return out


def rib_prompt(path: WingPath, k: int, n: int) -> str:
    bx, by, bl, bh, _, bw = path.min_block
    return (f"RIPPE {k} von {n} EINLEGEN: Styropor mind. {bl:.0f} x {bh:.0f} x {bw:.0f} mm "
            f"(Laenge x Hoehe x Dicke), Rueckseite X={bx:g}, Unterkante Y={by:.0f}")


def wing_name(spec: WingSpec) -> str:
    """File name for a generated program, e.g. clarky_100-80_400.nc / ..._sp.nc."""
    return (f"{spec.root_airfoil.rsplit('.', 1)[0]}_{spec.root_chord:g}-{spec.tip_chord:g}_{spec.panel:g}"
            + ("_sp" if spec.mirror else "") + ".nc")


@dataclass
class Model:
    """What the design page needs to drive one kind of cut (wing, shape)."""
    title: str
    key: str                    # UiState key and file suffix (.wing / .shape)
    fields: list
    parse: object               # text -> spec
    generate: object            # (spec, machine, airfoil_dir) -> (code, path)
    name: object                # spec -> file name
    to_text: object             # values -> text
    from_text: object           # text -> values
    template: str
    file_filter: str
    stl: object = None          # (spec, machine, airfoil_dir) -> bytes, if the model can export a body
    stl_name: object = None
    preview: object = None      # spec -> data for an ObjectView / MeshView (None: no "Objekt" tab)
    preview_kind: str = ""      # "loops" (2D outlines) or "mesh" (triangles)

    def values_from_file(self, text: str, machine: Machine, airfoil_dir: Path) -> dict[str, str]:
        return self.from_text(text)


def inverted(contour: list[Point], tower: list[Point]) -> bool:
    """True when the wire lines have crossed before this tower: the contour
    there is the point-reflected one (rear and front swapped). A signed area
    cannot tell - a point reflection keeps the orientation - so compare the
    rear->front vector of the block face with the tower's."""
    n = len(contour)
    if n < 3:
        return False
    k = max(range(n), key=lambda i: math.dist(contour[i], contour[0]))
    ax, ay = contour[k][0] - contour[0][0], contour[k][1] - contour[0][1]
    bx, by = tower[k][0] - tower[0][0], tower[k][1] - tower[0][1]
    return ax * bx + ay * by < 0


def job_line(block: tuple, block_x: float, table_y: float, root_tower: int, s_root: float,
             minutes: float, extents: dict) -> str:
    """One machine-readable comment for whoever holds the file without foamcut
    (the ESP32 program page): what block to cut from and where it goes."""
    ext = ",".join(f"{a}{lo:.0f}..{hi:.0f}" for a, (lo, hi) in extents.items())
    return (f"; foamcut-job block={block[0]:.0f}x{block[1]:.0f}x{block[2]:.0f} x={block_x:g} y={table_y:g} "
            f"root=T{root_tower} s={s_root:g} time={minutes:.1f}min travel={ext}")


def _w(p1: Point, p2: Point) -> str:
    return f"X{p1[0]:.3f} Y{p1[1]:.3f} U{p2[0]:.3f} V{p2[1]:.3f}"


def contour_moves(path: WingPath, feed: float,
                  machine: Machine | None = None) -> tuple[list[str], float, float, float]:
    """G93 (inverse time) moves from the entry point along the contour and
    back to the entry point; the feed applies to the faster of the two cut
    planes. Returns the lines, the minutes they take, the lowest feed any
    segment actually reaches, and the minutes the cut would take if no axis
    limit got in the way.

    A move is only as fast as its slowest axis: grbl scales the whole move
    down to whatever $110..$113 allow, silently. A segment that runs almost
    purely in Y - a spar slot goes straight into the skin - is therefore
    capped at the Y max_rate, which at 17408 steps/mm is 69 mm/min. At a
    400 mm/min cut feed the wire then dwells six times longer than planned and
    melts a visibly wider channel. So the segment time comes from the slowest
    axis, not from the contour length alone; otherwise both the inverse-time F
    and the cut time estimate are fiction.
    """
    out: list[str] = []
    total_min = 0.0
    ideal_min = 0.0
    slowest = feed
    prev_r, prev_t = path.entry_root, path.entry_tip
    prev_1, prev_2 = path.entry_t1, path.entry_t2
    contact = [(path.root[0], path.tip[0])] + list(zip(path.root, path.tip))[1:] \
        + [(path.entry_root, path.entry_tip)]
    towers = [(path.tower1[0], path.tower2[0])] + list(zip(path.tower1, path.tower2))[1:] \
        + [(path.entry_t1, path.entry_t2)]
    for (pr, pt), (p1, p2) in zip(contact, towers):
        seg = max(math.dist(prev_r, pr), math.dist(prev_t, pt))
        if seg < 1e-6:
            prev_r, prev_t = pr, pt
            continue
        minutes = seg / feed
        ideal_min += minutes
        if machine is not None:
            for a, d in (("X", abs(p1[0] - prev_1[0])), ("Y", abs(p1[1] - prev_1[1])),
                         ("U", abs(p2[0] - prev_2[0])), ("V", abs(p2[1] - prev_2[1]))):
                rate = machine.max_rate.get(a, 0.0)
                if rate > 0.0 and d > 0.0:
                    minutes = max(minutes, d / rate)
        total_min += minutes
        slowest = min(slowest, seg / minutes)
        out.append(f"G1 {_w(p1, p2)} F{1.0 / minutes:.4f}")
        prev_r, prev_t = pr, pt
        prev_1, prev_2 = p1, p2
    return out, total_min, slowest, ideal_min


# Approach and retreat moves (lift to entry height, forward to the block,
# lower at the end) run as G1 at this feed, never as G0.
# 2026-12-11, Dev: "Am Anfang faehrt der Draht zu der Einfahrhoehe mit
# groesserer Geschwindigkeit und diese Bewegung wird von der hinteren Achse
# nicht ausgefuehrt ... begrenze sie auf max 500". G0 runs every axis at its
# $11x max_rate (600 mm/min); with a 30 mm block margin the lift is long
# enough for one vertical axis to stall there, and every cut after it then
# sits too low on that tower. A G1 feed is the vector speed over all moving
# axes, so no single axis exceeds it.
TRAVEL_FEED = 500.0


def travel_feed(machine: Machine | None = None) -> float:
    if machine is None:
        return TRAVEL_FEED
    rates = [r for r in machine.max_rate.values() if r > 0]
    return min([TRAVEL_FEED] + rates)


def emit_gcode(path: WingPath, feed: float, wire: int, warmup: float, header: list[str],
               machine: Machine | None = None) -> str:
    """The one-pass program for a lofted path: heat, lift, approach, contour
    with inverse-time feed, exit, retreat over the table, lower."""
    s_wire = wire if wire > 0 else 1          # S1 = "use the GUI slider" (translate())
    tf = travel_feed(machine)
    out = list(header) + [
        "; " + path.notes[0],
        "G21 ; mm",
        "G90 ; absolut",
        "G94",
        f"M3 S{s_wire}" + (" ; Drahtleistung vom GUI-Schieber" if wire <= 0 else ""),
        f"G4 P{warmup:g} ; aufheizen",
        f"G1 Y{path.entry_t1[1]:.3f} V{path.entry_t2[1]:.3f} F{tf:g} ; erst heben (Tisch!), nicht G0",
        f"G1 X{path.entry_t1[0]:.3f} U{path.entry_t2[0]:.3f} F{tf:g} ; dann vor zur Blockrueckseite",
        "G93 ; inverse Zeit: F = 1/min je Segment",
    ]
    moves, total_min, slowest, ideal_min = contour_moves(path, feed, machine)
    out += moves
    out += [
        "G94",
        # Retreat at cut feed with the wire hot: if the block sits further back than
        # the spec says, the wire is still in foam here - a rapid would tear, a cold
        # wire would stick.
        f"G1 X0 U0 F{feed:g} ; zurueck ueber dem Tisch, Draht noch heiss, Schnittvorschub",
        "M5 ; Draht aus, erst bei X0/U0",
        f"G1 Y0 V0 F{tf:g} ; dann senken",
        "M2",
    ]
    path.notes.append(f"Schnittzeit ca. {total_min:.1f} min, {len(path.root)} Stuetzpunkte")
    if machine is not None and slowest < feed - 0.5:
        groups: dict[tuple[float, float], list[str]] = {}
        for a in machine.slow_axes(feed):
            groups.setdefault((machine.max_rate[a], machine.steps_per_mm[a]), []).append(a)
        where = "; ".join(f"{'/'.join(ax)} hoechstens {r:g} mm/min ({s:g} Schritte/mm)"
                          for (r, s), ax in sorted(groups.items()))
        path.notes.append(
            f"ZU LANGSAM: {total_min:.1f} statt {ideal_min:.1f} min, einzelne Stellen laufen mit nur "
            f"{slowest:.0f} statt {feed:g} mm/min"
            + (f" - {where}" if where else "") + ". Wo der Draht langsamer faehrt, schmilzt er"
            " breiter: der Schnittspalt weicht dort vom eingestellten Kerf ab.")
    mb = path.min_block
    out.insert(1, job_line((mb[2], mb[3], mb[5]), path.block[0], path.table_y, path.root_tower, path.s_root,
                           total_min, path.extents()))
    out.insert(2, "; " + path.notes[-1])
    return "\n".join(out) + "\n"


def generate(spec: WingSpec, machine: Machine, airfoil_dir: Path) -> tuple[str, WingPath]:
    if cuts_ribs(spec):
        return _generate_ribs(spec, machine, airfoil_dir)
    path = build_path(spec, machine, airfoil_dir)
    header = [
        f"; foamcut wing: {spec.root_airfoil} {spec.root_chord:g} -> "
        f"{spec.tip_airfoil or spec.root_airfoil} {spec.tip_chord:g}, Panel {spec.panel:g}"
        + (", spiegelverkehrt" if spec.mirror else "") + (f", Ruder {spec.aileron:g} %" if spec.aileron > 0 else ""),
        f"; Pfeilung {spec.sweep:g}, Schraenkung {spec.washout:g} deg, Kerf {machine.kerf_mm:g}, "
        f"Vorschub {machine.cut_feed:g} mm/min",
    ]
    return emit_gcode(path, machine.cut_feed, machine.wire_power, machine.warmup_s, header, machine), path


def _generate_ribs(spec: WingSpec, machine: Machine, airfoil_dir: Path) -> tuple[str, WingPath]:
    """One complete program per rib - each comes out of its own piece of foam,
    so the next one is only loaded once the user has put it in."""
    paths = rib_paths(spec, machine, airfoil_dir)
    n = len(paths)
    first = paths[0]
    stem = wing_name(spec)[:-3]
    total = 0.0
    for k, path in enumerate(paths, start=1):
        header = [f"; foamcut wing rib {k}/{n}: " + path.notes[1],
                  "; " + rib_prompt(path, k, n),
                  f"; Kerf {machine.kerf_mm:g}, Vorschub {machine.cut_feed:g} mm/min, "
                  f"beide Tuerme gleich (Rippe)"]
        code = emit_gcode(path, machine.cut_feed, machine.wire_power, machine.warmup_s, header, machine)
        total += contour_moves(path, machine.cut_feed, machine)[1]
        first.programs.append((f"{stem}_rippe{k}.nc", code))
        if k > 1:
            first.notes.append(path.notes[1] + f"; Styropor {path.min_block[2]:.0f} x {path.min_block[3]:.0f} x "
                                               f"{path.min_block[5]:.0f} mm")
    first.notes.insert(1, f"Rippenmodus: {n} Rippen, je {spec.rib_thick:g} mm dick, "
                          f"ein Programm je Rippe - die Software fragt vor jeder nach dem Styroporstueck")
    first.notes.append(f"Schnittzeit ca. {total:.1f} min fuer alle {n} Rippen")
    return first.programs[0][1], first


def _wing_values_from_file(self, text: str, machine: Machine, airfoil_dir: Path) -> dict[str, str]:
    """Form values from a .wing file; an old file with chord_y gets its table_y derived."""
    vals = from_text(text)
    try:
        spec = WingSpec.parse(text)
        if spec.chord_y is not None:
            vals["table_y"] = f"{build_path(spec, machine, airfoil_dir).table_y:.1f}"
    except (WingError, ValueError, OSError):
        pass
    return vals


WING_MODEL = Model("Flügel", "wing", FIELDS, WingSpec.parse, generate, wing_name, to_text, from_text,
                   TEMPLATE, "wing (*.wing);;alle (*)", stl=to_stl, stl_name=stl_name)
WING_MODEL.values_from_file = _wing_values_from_file.__get__(WING_MODEL)
