"""The bank's wires, measured from its layout: each net's capacitance and
the resistance of its longest run, for the post-layout simulation
(sram_bank_ctl.py --pex). Run where KLayout is, from the repository's top
folder, after `sram_periph_layout.py bank ROWS COLS` has drawn the bank:

    python3 tools/sram_pex.py [rows cols]        (64 128 by default)

It flattens the bank, runs LVS on it against the flattened schematic, and
takes each layout net's name from LVS's cross-reference. For each net, on
poly (off the diffusion: the gates are the devices' own) and M1 to M5:

  - to the substrate, under what no other conductor covers: area / height;
  - to other nets' shapes on the layers just below and above, where they
    overlap: area / the gap between the layers;
  - to other nets' shapes beside it on its own layer, within 250 nm: the
    facing length x the thickness / the distance (a parallel plate);
  - the edges with nothing beside them: a fringe, Sakurai's term for a line
    over a plane, 1.4 (t / h) ^ 0.222 eps per edge.

The neighbours' caps are counted as to ground (a Miller factor of 1), and
the diffusion is left to the transistor models (their AD/AS). The
resistance is the longest straight run's: the sheet resistance times its
length over its width, on whichever metal that is longest. It writes
build/sram/pex_{rows}x{cols}.json: {net: {"c_ff", "r_ohm", "um"}}.
"""

import json
import math
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rules as R  # noqa: E402
import sram_layout as SL  # noqa: E402
import sram_periph_layout as PL  # noqa: E402

db = SL.db
OUT = PL.OUT / "bank"
EPS = 8.854e-3 * R.DIELECTRIC_K  # fF / um
DMAX = 250  # nm: neighbours further than this are left to the fringe
H_FIELD = 0.25  # um: poly over the field oxide, to the substrate
METALS = ["M1", "M2", "M3", "M4", "M5"]
RS = {name: rho * 10 / thick for name, _, _, _, _, thick, rho in R.METALS}  # ohm / square
GDS = {"POLY": [(5, 0)], "DIFF": [(2, 0)]}
GDS.update({m: [(SL.METAL[m], 0), (SL.METAL[m], 2)] for m in METALS})


def stack(name):
    h, t = R.STACK_UM[name]
    return h, t


BLOCKS = {"ptm22_sram__control": "XCTL", "ptm22_sram__rowdrv": "XRD", "ptm22_sram__colperiph": "XCP"}  # the schematic's instances


def bank_lvs(rows, cols):
    """The bank's LVS as its check runs it (the array flat at the top, the
    driver column, the column periphery and the control kept as cells);
    returns the layout and the LVS database, and whether they match."""
    name = f"ptm22_sram__bank_{rows}x{cols}"
    gds = OUT / f"{name}_lvs.gds"
    if not gds.exists():
        PL.bank_layout(rows, cols)
    ok = SL.lvs(gds, PL.bank_netlist(rows, cols)) == "match"
    return gds, gds.with_suffix(".lvsdb"), ok


def layer_ids(report):
    """The LVS database's names for poly and M1..M5, from its connections."""
    head = []
    with open(report) as f:
        for line in f:
            head.append(line)
            if line.startswith(" D(") or len(head) > 400:
                break
    orig = {}
    conn = {}
    for line in head:
        m = re.match(r"\s*L\((l\d+)(?: '(\d+)/(\d+)')?\)", line)
        if m and m.group(2):
            orig[(int(m.group(2)), int(m.group(3)))] = m.group(1)
        m = re.match(r"\s*C\((l\d+)((?: l\d+)*)\)", line)
        if m:
            conn[m.group(1)] = set(m.group(2).split())
    via = {v: orig.get((SL.VIA[v], 0)) for v in ("V1", "V2", "V3", "V4", "V5")}
    cont = orig[(6, 0)]
    ids = {"POLY": orig[(5, 0)]}
    for k, m in enumerate(METALS, start=1):
        below = cont if k == 1 else via[f"V{k - 1}"]
        above = via.get(f"V{k}")
        cands = [lid for lid, cs in conn.items() if below in cs and (above is None or above in cs) and lid not in (below, above)]
        cands = [c for c in cands if c not in via.values() and c != cont and c not in ids.values()]
        assert len(cands) >= 1, f"no layer for {m}"
        ids[m] = cands[0] if len(cands) == 1 else min(cands, key=lambda c: len(conn[c]))
    return ids


class Env:
    """The flat layout's shapes, fetched by window."""

    def __init__(self, gds):
        self.ly = db.Layout()
        self.ly.read(str(gds))
        self.top = self.ly.top_cell()
        self.top.flatten(-1, True)
        self.li = {n: [self.ly.find_layer(a, b) for a, b in specs if self.ly.find_layer(a, b) is not None] for n, specs in GDS.items()}

    def window(self, name, box):
        r = db.Region()
        for li in self.li.get(name, []):
            r.insert(self.top.begin_shapes_rec_touching(li, box))
        return r.merged()


def net_cap(env, shapes, dbu):
    """shapes: {layer: Region of the net's}. Returns (c_ff, r_ohm, um of wire)."""
    c, r_max, length = 0.0, 0.0, 0.0
    order = ["POLY"] + METALS
    for k, name in enumerate(order):
        reg = shapes.get(name)
        if reg is None or reg.is_empty():
            continue
        reg = reg.merged()  # the cells' pieces of one line, one polygon
        box = reg.bbox().enlarged(DMAX, DMAX)
        if name == "POLY":
            reg = reg - env.window("DIFF", box)  # the gates are the devices'
            if reg.is_empty():
                continue
            h, t = H_FIELD, stack("POLY")[1]
        else:
            h, t = stack(name)
        area = reg.area() * dbu * dbu
        perim = reg.perimeter() * dbu
        # Beside it.
        others = env.window(name, box).not_interacting(reg)
        coupled = 0.0
        if not others.is_empty():
            eps_pairs = reg.separation_check(others, DMAX, False, db.Region.Projection)
            for ep in eps_pairs.each():
                d = max(ep.distance() * dbu, 1e-3)
                ln = ep.first.length() * dbu
                c += EPS * t * ln / d
                coupled += ln
        c += max(perim - coupled, 0.0) * 1.4 * (t / h) ** 0.222 * EPS
        # Under and over it.
        covered = 0.0
        if k > 0:
            below = order[k - 1]
            hb, tb = (H_FIELD, stack("POLY")[1]) if below == "POLY" else stack(below)
            own = shapes.get(below, db.Region())
            ob = env.window(below, box)
            cover = (reg & ob).area() * dbu * dbu
            other = (reg & ob.not_interacting(own)).area() * dbu * dbu
            c += EPS * other / max(h - (hb + tb), 0.02)
            covered = cover
        c += EPS * max(area - covered, 0.0) / h
        if k + 1 < len(order):
            above = order[k + 1]
            ha, _ = stack(above)
            own = shapes.get(above, db.Region())
            oa = env.window(above, box).not_interacting(own)
            c += EPS * (reg & oa).area() * dbu * dbu / max(ha - (h + t), 0.02)
        if name != "POLY":
            for p in reg.each():
                bb = p.bbox()
                ln = max(bb.width(), bb.height()) * dbu
                wd = p.area() * dbu * dbu / ln if ln else 1
                length += ln
                r_max = max(r_max, RS[name] * ln / max(wd, 1e-3))
    return c, r_max, length


SKIP = re.compile(r"^(VDD|VDDA|VSS|Q\d+_\d+|QB\d+_\d+|RQ\d+|Q\d+|QB\d+|DBL\d+|DBLB\d+|\$.*)$")


def extract(rows, cols, wanted=None):
    """{net: {c_ff, r_ohm, um}}: the top's nets whole (through the blocks
    they reach), each block's own nets (not its pins') as "XCTL.WLEN"."""
    gds, report, ok = bank_lvs(rows, cols)
    assert ok, f"the bank's LVS did not match: {report}"
    ids = layer_ids(report)
    lvs = db.LayoutVsSchematic()
    lvs.read(str(report))
    regions = {n: lvs.layer_by_name(lid) for n, lid in ids.items()}
    env = Env(gds)
    dbu = env.ly.dbu
    xref = lvs.xref()
    top = f"ptm22_sram__bank_{rows}x{cols}"
    # Where each block sits in the top: its one instance's placement.
    ily = lvs.internal_layout()
    place = {}
    for inst in lvs.internal_top_cell().each_inst():
        place[ily.cell(inst.cell_index).name] = inst.cplx_trans
    out = {}
    for cp in xref.each_circuit_pair():
        lc = cp.first()
        if lc is None:
            continue
        if lc.name == top:
            prefix, trans = "", None
        else:
            base = re.sub(r"_\d+$", "", lc.name)
            if base not in BLOCKS or lc.name not in place:
                continue
            prefix, trans = BLOCKS[base] + ".", place[lc.name]
        for np_ in xref.each_net_pair(cp):
            a, b = np_.first(), np_.second()
            if a is None or b is None:
                continue
            if prefix and a.pin_count() > 0:
                continue  # a block's pin: the top's net has it, whole
            name = prefix + b.expanded_name()
            if SKIP.match(b.expanded_name()) or (wanted and not wanted(name)):
                continue
            shapes = {n: lvs.shapes_of_net(a, reg, True) for n, reg in regions.items()}
            if trans is not None:
                shapes = {n: s.transformed(trans) for n, s in shapes.items()}
            cf, rr, um = net_cap(env, shapes, dbu)
            out[name] = {"c_ff": round(cf, 3), "r_ohm": round(rr, 1), "um": round(um, 1)}
    return out


def main():
    args = [int(a) for a in sys.argv[1:3]]
    rows, cols = (args + [64, 128][len(args):])[:2]
    g = cols // 4 - 1  # the group under test in the simulation: the far one
    j = 4 * g  # its first column

    def wanted(n):
        m = re.match(r"^(BL|BLB)(\d+)$", n)
        if m:
            return int(m.group(2)) in (0, j)
        m = re.search(r"(\d+)$", n.split(".")[-1])
        if n.startswith("XCP."):  # the group under test's
            return bool(m) and int(m.group(1)) == g or n.endswith(f"_{g}")
        if n.startswith("XRD."):  # row 0's and the replica row's
            return bool(m) and int(m.group(1)) in (0, rows + 1)
        if re.match(r"^(DIN|DOUT)\d+$", n):
            return int(m.group(1)) == g
        return not re.match(r"^WL\d+$", n) or n in ("WL0", f"WL{rows - 1}")

    pex = extract(rows, cols, wanted)
    path = PL.OUT / f"pex_{rows}x{cols}.json"
    path.write_text(json.dumps(pex, indent=1, sort_keys=True) + "\n")
    show = ["WL0", "RWL", f"BL{j}", f"BLB{j}", "RBL", "PREB", "SAE", "CK", "CKB", "WENB", "RSB0", "WSEL0", "PA0", "PB0", "RA"]
    for n in show:
        if n in pex:
            print(f"{n:8} {pex[n]['c_ff']:8.1f} fF  {pex[n]['r_ohm']:8.1f} ohm  {pex[n]['um']:8.1f} um")
    print(f"{len(pex)} nets -> {path}")
    names = sorted(pex)
    print("sample names:", names[:10], names[-10:])


if __name__ == "__main__":
    main()
