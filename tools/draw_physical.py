"""The physical cells drawn: the well tap, fills, decaps and the antenna
diode. lclayout places transistors and routes their nets; these cells have
none to place, or only capacitors tied to the rails, so they are drawn here
from the rules, to match the cells lclayout makes: the same rails, n-well,
outline and labels. Run where KLayout's Python module is, from the repository's top folder:

    python3 tools/draw_physical.py

Each goes to build/layout/<cell>/ (GDS and LEF), is kept only DRC clean
(ptm22's deck) and LVS clean (tools/check_lvs.py), and is entered in
build/layout/summary.json, from where collect_layouts.py takes it.

- **tapvpwrvgnd_1**, two sites: an n+ tap in the n-well and a p+ tap in the
  substrate, each contacted to its rail. A row needs one at least every so
  often; the cells themselves have none.
- **fill_1, 2, 4, 8**: rails and n-well only, to close the gaps in a row.
- **decap_4, 8**: NMOS with their gates at VDD and PMOS with theirs at VSS,
  one gate per column, the fingers of the netlist. The NMOS gates are
  joined by a poly bar contacted at the left, to VDD; the PMOS gates by one
  contacted at the right, to VSS; the bars pass under the other rail's strap.
- **diode_2**, four sites: n+ diffusion in the substrate, its area the
  netlist's, contacted to the pin DIODE.
"""

import json
import re
import sys
from pathlib import Path

import klayout.db as db

import check_drc
import check_lvs
import rules as R

ROOT = Path(__file__).resolve().parent.parent
LIB = "ptm22_sc"
BUILD = ROOT / "build/layout"

H = R.CELL_HEIGHT
SITE = R.SITE_WIDTH
CPP = R.CPP
RAIL = R.RAIL_WIDTH // 2  # a rail's half width: rails are centred on the cell's edges
RULE = {rid: value for rid, _, value, _ in R.BASE_RULES}
CONT = RULE["CO.1"]
M1 = R.METAL_GDS["M1"]
_, _, _, M1_WIDTH, _, _, _ = R.METALS[0]
_, _, _, _, _, M1_SIDE, M1_END, _ = R.CUTS[0]  # M1 over a contact: its sides, its ends
LAYER = {name: (gds, dt) for name, gds, dt, _ in R.BASE}
WELL_BOTTOM = H // 2  # as lclayout draws it: the n-well is the cell's upper half
# Where diffusion sits, as lclayout puts it: a contact half a gate pitch
# from the cell's edge, the diffusion round it.
EDGE = CPP // 2 - CONT // 2 - RULE["CO.4"]
N_BOTTOM = 116  # NMOS diffusion's bottom, and the PMOS's top from the cell's top
P_TOP = H - N_BOTTOM
PAD = CONT + 2 * RULE["CO.5"]  # poly round a gate contact


class Drawing:
    def __init__(self, name, sites):
        self.name = name
        self.width = sites * SITE
        self.layout = db.Layout()
        self.layout.dbu = 1 / R.DBU_PER_UM
        self.cell = self.layout.create_cell(name)
        self.m1 = []  # M1 not in a rail: the LEF's obstructions
        self.pins = {}  # pin name: its M1 boxes

    def box(self, layer, x0, y0, x1, y1, dt=None):
        gds, base_dt = LAYER[layer] if layer in LAYER else (layer, 0)
        index = self.layout.layer(gds, base_dt if dt is None else dt)
        self.cell.shapes(index).insert(db.Box(x0, y0, x1, y1))

    def label(self, gds, dt, text, x, y):
        self.cell.shapes(self.layout.layer(gds, dt)).insert(db.Text(text, db.Trans(x, y)))

    def wire(self, x0, y0, x1, y1, pin=None):
        """M1; a pin's is also drawn as pin."""
        self.box(M1, x0, y0, x1, y1, R.DRAWING)
        if pin:
            self.box(M1, x0, y0, x1, y1, R.PIN)
            self.pins.setdefault(pin, []).append((x0, y0, x1, y1))
        else:
            self.m1.append((x0, y0, x1, y1))

    def frame(self, pdiff=None):
        """Rails, n-well and outline. The well reaches past the cell's sides
        where it must enclose PMOS diffusion, as lclayout's does: a
        neighbour's well joins it."""
        w = self.width
        self.wire(0, -RAIL, w, RAIL, pin="VSS")
        self.wire(0, H - RAIL, w, H + RAIL, pin="VDD")
        self.label(M1, R.LABEL, "VSS", w // 2, 0)
        self.label(M1, R.LABEL, "VDD", w // 2, H)
        self.box("NWELL", 0, WELL_BOTTOM, w, H)
        if pdiff:
            x0, y0, x1, y1 = pdiff
            e = RULE["NW.3"]
            self.box("NWELL", min(0, x0 - e), y0 - e, max(w, x1 + e), min(H, y1 + e))
        self.box(R.BOUNDARY[1], 0, 0, w, H, R.BOUNDARY[2])

    def contact(self, cx, cy):
        self.box("CONT", cx - CONT // 2, cy - CONT // 2, cx + CONT // 2, cy + CONT // 2)

    def strap(self, cx, cy, to):
        """M1 over a contact, run on to `to` (a rail's y)."""
        x0, x1 = cx - CONT // 2 - M1_SIDE, cx + CONT // 2 + M1_SIDE
        y0, y1 = cy - CONT // 2 - M1_END, cy + CONT // 2 + M1_END
        self.wire(x0, min(y0, to), x1, max(y1, to))

    def diffusion(self, implant, x0, y0, x1, y1):
        self.box("DIFF", x0, y0, x1, y1)
        self.box(implant, x0, y0, x1, y1)

    def write(self):
        out = BUILD / self.name
        out.mkdir(parents=True, exist_ok=True)
        gds = out / f"{self.name}.gds"
        self.layout.write(str(gds))
        (out / f"{self.name}.lef").write_text(self.lef())
        return gds

    def lef(self):
        um = lambda v: f"{v / R.DBU_PER_UM:.3f}"
        rect = lambda b: f"        RECT {' '.join(um(v) for v in b)} ;"
        kind = {"tapvpwrvgnd": "CORE WELLTAP", "diode": "CORE ANTENNACELL"}.get(self.name.split("__")[1].rsplit("_", 1)[0], "CORE SPACER")
        lines = [
            f"MACRO {self.name}",
            f" CLASS {kind} ;",
            f" FOREIGN {self.name} 0 0 ;",
            " ORIGIN 0 0 ;",
            f" SIZE {um(self.width)} BY {um(H)} ;",
            " SYMMETRY X Y ;",
            " SITE ptm22_site ;",
        ]
        for pin, boxes in self.pins.items():
            use = {"VDD": "POWER", "VSS": "GROUND"}.get(pin, "SIGNAL")
            lines += [f"  PIN {pin}", f"   DIRECTION {'INOUT' if use != 'SIGNAL' else 'INPUT'} ;", f"   USE {use} ;"]
            if use != "SIGNAL":
                lines.append("   SHAPE ABUTMENT ;")
            else:
                area = sum((x1 - x0) * (y1 - y0) for x0, y0, x1, y1 in self.diode_diff) / R.DBU_PER_UM**2
                lines.append(f"   ANTENNADIFFAREA {area:.4f} LAYER M1 ;")
            lines += ["    PORT", "      LAYER M1 ;", *(rect(b) for b in boxes), "    END", f"  END {pin}"]
        if self.m1:
            lines += [" OBS", "    LAYER M1 ;", *(rect(b) for b in self.m1), " END"]
        lines.append(f"END {self.name}")
        return "\n".join(lines) + "\n"


def fill(sites):
    d = Drawing(f"{LIB}__fill_{sites}", sites)
    d.frame()
    return d


def tap():
    """An n+ tap under VDD, a p+ tap over VSS, both in the cell's middle."""
    d = Drawing(f"{LIB}__tapvpwrvgnd_1", 2)
    d.frame()
    cx = d.width // 2
    half = RULE["DF.1"] // 2
    for implant, cy, rail in (("NIMP", P_TOP - 68, H), ("PIMP", N_BOTTOM + 60, 0)):
        d.diffusion(implant, cx - half, cy - half, cx + half, cy + half)
        d.contact(cx, cy)
        d.strap(cx, cy, rail)
    return d


def fingers(name, model):
    """A cell's fingers of one model in the netlist: how many, how wide (nm)."""
    text = (ROOT / f"libs.ref/{LIB}/spice/{LIB}.spice").read_text()
    body = re.search(rf"^\.subckt {name} .*?^\.ends", text, re.M | re.S).group(0)
    widths = {int(w) for w in re.findall(rf" {model} w=(\d+)n", body)}
    count = len(re.findall(rf" {model} ", body))
    assert len(widths) == 1, f"{name}: {model} fingers of several widths"
    return count, widths.pop()


def decap(x):
    name = f"{LIB}__decap_{x}"
    n_count, n_width = fingers(name, "ptm22_nfet")
    p_count, p_width = fingers(name, "ptm22_pfet")
    assert p_count >= n_count
    columns = p_count
    d = Drawing(name, (columns + 1) * CPP // SITE)
    gate_x = [CPP * (i + 1) for i in range(columns)]
    cont_x = [CPP // 2 + CPP * j for j in range(columns + 1)]
    half = CONT // 2 + RULE["CO.4"]

    # Diffusion: a contact column either side of each gate.
    n_box = (cont_x[0] - half, N_BOTTOM, cont_x[n_count] + half, N_BOTTOM + n_width)
    p_box = (cont_x[0] - half, P_TOP - p_width, cont_x[p_count] + half, P_TOP)
    d.diffusion("NIMP", *n_box)
    d.diffusion("PIMP", *p_box)
    d.frame(pdiff=p_box)
    n_cy = N_BOTTOM + n_width // 2
    p_cy = P_TOP - p_width // 2
    for cx in cont_x[: n_count + 1]:
        d.contact(cx, n_cy)
        d.strap(cx, n_cy, 0)
    for cx in cont_x[: p_count + 1]:
        d.contact(cx, p_cy)
        d.strap(cx, p_cy, H)

    gl = R.GATE_LENGTH // 2
    end = RULE["PO.3"]
    # The NMOS gates' bar, above their diffusion, contacted in the first
    # column and strapped up to VDD (over the PMOS contacts there, VDD too).
    bar = (N_BOTTOM + n_width + end, N_BOTTOM + n_width + end + PAD)
    for gx in gate_x[:n_count]:
        d.box("POLY", gx - gl, N_BOTTOM - end, gx + gl, bar[1])
    d.box("POLY", cont_x[0] - PAD // 2, bar[0], gate_x[n_count - 1] + gl, bar[1])
    cy = (bar[0] + bar[1]) // 2
    d.contact(cont_x[0], cy)
    d.strap(cont_x[0], cy, H)
    # The PMOS gates' bar, below theirs, contacted in the last column and
    # strapped down to VSS.
    bar = (P_TOP - p_width - end - PAD, P_TOP - p_width - end)
    for gx in gate_x[:p_count]:
        d.box("POLY", gx - gl, bar[0], gx + gl, P_TOP + end)
    d.box("POLY", gate_x[0] - gl, bar[0], cont_x[-1] + PAD // 2, bar[1])
    cy = (bar[0] + bar[1]) // 2
    d.contact(cont_x[-1], cy)
    d.strap(cont_x[-1], cy, 0)
    return d


def diode():
    """n+ diffusion of the netlist's area, two by two contacts, M1 as the pin."""
    name = f"{LIB}__diode_2"
    text = (ROOT / f"libs.ref/{LIB}/spice/{LIB}.spice").read_text()
    area = float(re.search(rf"^\.subckt {name} .*?area=([\d.e+-]+)", text, re.M | re.S).group(1)) * 1e18  # nm^2
    d = Drawing(name, 4)
    d.frame()
    width = 162
    height = round(area / width)
    assert width * height == round(area), f"{name}: area {area} is not {width} wide"
    x0 = (d.width - width) // 2
    y0 = N_BOTTOM - 46
    d.diffusion("NIMP", x0, y0, x0 + width, y0 + height)
    d.diode_diff = [(x0, y0, x0 + width, y0 + height)]
    cxs = (d.width // 2 - 32, d.width // 2 + 32)
    cys = (y0 + 50, y0 + height - 50)
    for cx in cxs:
        for cy in cys:
            d.contact(cx, cy)
    d.wire(cxs[0] - CONT // 2 - M1_END, cys[0] - CONT // 2 - M1_END, cxs[1] + CONT // 2 + M1_END, cys[1] + CONT // 2 + M1_END, pin="DIODE")
    d.label(M1, R.LABEL, "DIODE", d.width // 2, (cys[0] + cys[1]) // 2)
    return d


def tap_joined(d):
    """LVS sees no devices in a tap, so says nothing of it: that each tap's
    contact is on the M1 of its rail, and the n+ tap in the n-well, the p+
    out of it, is checked here."""
    ly, top = d.layout, d.cell
    region = lambda gds, dt=0: db.Region(top.begin_shapes_rec(ly.layer(gds, dt)))
    m1 = (region(M1, R.DRAWING) + region(M1, R.PIN)).merged()
    well, cont = region(*LAYER["NWELL"]), region(*LAYER["CONT"])
    for implant, rail_y, in_well in (("NIMP", H, True), ("PIMP", 0, False)):
        tap_diff = region(*LAYER["DIFF"]) & region(*LAYER[implant])
        if tap_diff.is_empty() or (tap_diff - well).is_empty() != in_well:
            return f"{implant} tap not {'in' if in_well else 'out of'} the n-well"
        rail = db.Region(db.Box(0, rail_y - 1, d.width, rail_y + 1))
        if m1.interacting(cont & tap_diff).interacting(rail).is_empty():
            return f"{implant} tap not on its rail"
    return ""


def main():
    drawings = [tap(), *(fill(n) for n in (1, 2, 4, 8)), decap(4), decap(8), diode()]
    summary_path = BUILD / "summary.json"
    summary = json.loads(summary_path.read_text()) if summary_path.exists() else {}
    bad = 0
    for d in drawings:
        gds = d.write()
        counts, problem = check_drc.drc(gds)
        lvs = check_lvs.lvs(gds)
        if d.name.endswith("tapvpwrvgnd_1") and tap_joined(d):
            lvs = tap_joined(d)
        if counts is None:
            status, why = "DRC did not run", " | ".join(problem)
        elif counts:
            status, why = "DRC", ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))
        elif lvs != "match":
            status, why = "LVS failed", lvs
        else:
            status, why = "ok (drawn)", ""
        bad += status != "ok (drawn)"
        summary[d.name] = {"status": status, "seconds": 0, "why": why}
        print(f"{d.name:28} {d.width:5} nm  {status:12} {why}")
    summary_path.write_text(json.dumps(summary, indent=1, sort_keys=True) + "\n")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
