"""Can a router reach every signal pin of every cell? Each pin of the
library's LEF (or of LEF files given) is tried on the routing grid, as
OpenROAD's detailed router does with M2 its lowest layer. Run where
KLayout's Python module is, from the repository's top folder:

    python3 tools/check_access.py [file.lef ...]

A pin is reached where one of these fits:

  on its M1  a V1 on the pin, or half a track to its side with a jog of
             M1: its M1 pad (along M1 or turned) and its M2 pad clear of the
             cell's other wires and cuts, and an M2 wire on from the pad,
             up or down, clear of the cell's M2;
  on its M2  a V2's M2 pad, or an M2 wire on from the pin any way, clear
             of the cell's other M2.

A cell's own M2 over a pin, or above and below it, leaves no such place:
the router then stops with "No access point" on every copy of the cell.
Says each pin that cannot be reached; exits 1 if any.
"""

import re
import sys
from pathlib import Path

import klayout.db as db

import rules as R

ROOT = Path(__file__).resolve().parent.parent
LEF = ROOT / "libs.ref/ptm22_sc/lef/ptm22_sc.lef"

M1 = next(m for m in R.METALS if m[0] == "M1")
M2 = next(m for m in R.METALS if m[0] == "M2")
V1 = next(c for c in R.CUTS if c[0] == "V1")
# The router tries a wire this far on from a via (three wire widths, and
# the wire's end past it) before it takes the via as a way in.
REACH = 3 * M2[3] + M2[3] // 2


def boxes(text):
    return [db.Box(*(round(float(v) * 1000) for v in r.split())) for r in re.findall(r"RECT ([-\d. ]+);", text)]


def by_layer(text):
    """The rectangles under each LAYER of a PORT or of OBS."""
    out = {}
    for layer, body in re.findall(r"LAYER (\w+) ;(.*?)(?=LAYER|\Z)", text, re.S):
        out.setdefault(layer, db.Region())
        out[layer] += db.Region(boxes(body))
    return {layer: region.merged() for layer, region in out.items()}


def macros(text):
    """Each cell of a LEF: its size (nm), its pins (use and shapes by
    layer) and its obstructions by layer."""
    for name, body in re.findall(r"^MACRO (\S+)\n(.*?)^END \1", text, re.S | re.M):
        w, h = (round(float(v) * 1000) for v in re.search(r"SIZE ([\d.]+) BY ([\d.]+)", body).groups())
        pins = {}
        for pin, inside in re.findall(r"PIN (\S+)\n(.*?)END \1", body, re.S):
            use = re.search(r"USE (\w+)", inside)
            pins[pin] = (use.group(1) if use else "SIGNAL", by_layer(inside))
        obs = re.search(r"\n\s*OBS\n(.*?)\n\s*END\n", body, re.S)
        yield name, (w, h), pins, by_layer(obs.group(1)) if obs else {}


def clear(shape, others, spacing):
    """Is a shape (a box or a region) the spacing away from the others?"""
    region = shape if isinstance(shape, db.Region) else db.Region(shape)
    return (region.sized(spacing) & others).is_empty()


def blocked(size, pins, obs):
    """The signal pins of a cell that no place on the grid reaches."""
    w, h = size
    none = db.Region()
    half, cut = M2[3] // 2, V1[3] // 2
    # A via's pad: the cut and its enclosure, never narrower than a wire.
    along, across = max(cut + V1[6], half), max(cut + V1[5], half)
    out = []
    for pin, (use, shapes) in pins.items():
        if use != "SIGNAL":
            continue
        own1, own2 = shapes.get("M1", none), shapes.get("M2", none)
        other1, other2 = none + obs.get("M1", none), none + obs.get("M2", none)
        for other, (_, theirs) in pins.items():
            if other != pin:
                other1 += theirs.get("M1", none)
                other2 += theirs.get("M2", none)
        other1, other2 = other1.merged() - own1, other2.merged() - own2
        cuts = obs.get("V1", none)

        def square(x, y):
            return db.Region(db.Box(x - half, y - half, x + half, y + half))

        def reached(x, y, dx, dy):
            """A via at (x + dx, y + dy), from the pin's grid point (x, y)."""
            vx, vy = x + dx, y + dy
            pad2 = db.Box(vx - across, vy - along, vx + across, vy + along)
            fits = clear(db.Region(pad2) - own2, other2, M2[4])
            if not (dx or dy) and (square(x, y) - own2).is_empty():
                # On the pin's own M2: a V2 here, or a wire on from here.
                sides = (db.Box(x, y - half, x + REACH, y + half), db.Box(x - REACH, y - half, x, y + half),
                         db.Box(x - half, y, x + half, y + REACH), db.Box(x - half, y - REACH, x + half, y))
                if fits or any(clear(db.Region(side) - own2, other2, M2[4]) for side in sides):
                    return True
            if not fits or (db.Region(db.Box(x - 1, y - 1, x + 1, y + 1)) & own1).is_empty():
                return False
            if not clear(db.Box(vx - cut, vy - cut, vx + cut, vy + cut), cuts, V1[4]):
                return False
            # The pad on M1, either way round, and the jog to it from the pin.
            jog = db.Region(db.Box(min(x, vx) - half, min(y, vy) - half, max(x, vx) + half, max(y, vy) + half))
            pads1 = (db.Box(vx - along, vy - across, vx + along, vy + across), db.Box(vx - across, vy - along, vx + across, vy + along))
            if not any(clear(jog + db.Region(pad) - own1, other1, M1[4]) for pad in pads1):
                return False
            ways = (db.Box(vx - half, vy, vx + half, vy + REACH), db.Box(vx - half, vy - REACH, vx + half, vy))
            return any(clear(db.Region(way) - own2, other2, M2[4]) for way in ways)

        # The router's places: on a track or half way between two, where
        # that is on the pin; and a via half a track off such a place, with
        # a jog of M1 to it along M1's own way.
        step = M1[2] // 2
        offsets = ((0, 0), (step, 0), (-step, 0))
        if not any(reached(x, y, dx, dy) for x in range(step, w, step) for y in range(step, h, step) for dx, dy in offsets):
            out.append(pin)
    return out


def main():
    files = [Path(f) for f in sys.argv[1:]] or [LEF]
    bad = cells = 0
    for path in files:
        for name, size, pins, obs in macros(path.read_text()):
            cells += 1
            pins_blocked = blocked(size, pins, obs)
            if pins_blocked:
                bad += 1
                print(f"{name:28} no way in to {', '.join(pins_blocked)}")
    print(f"{cells - bad} of {cells} cells have every pin within reach")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
