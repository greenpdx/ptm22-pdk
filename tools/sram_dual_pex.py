"""The two-port macro's wires, measured from its layout as sram_pex.py
measures the one-port bank's: each net's capacitance and the resistance of
its longest run, for the post-layout simulation (sram_dual_ctl.py --pex).
Run where KLayout is, from the repository's top folder, after
`sram_dual.py ROWS COLS` has drawn and checked the macro:

    python3 tools/sram_dual_pex.py [rows cols]        (128 128 by default)

The names are the schematic's (sram_dual.py): port 0's nets plain, port 1's
with an X before them; a block's own nets are its instance's name, a dot,
the net: XCTL0 and XCTL1 (the control strips), XRD0 and XRD1 (the driver
columns), XCP0 and XCP1 (the column peripheries). A word line's resistance
is that of its lines side by side: its M3 (two lines, for a row's read word
lines) and the M5 strap over it, which are joined all along. It writes
build/sram/dual/pex_{rows}x{cols}.json: {net: {"c_ff", "r_ohm", "um"}}.
"""

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sram_layout as SL  # noqa: E402
import sram_pex as PX  # noqa: E402

db = SL.db
OUT = SL.OUT / "dual"
SKIP = re.compile(r"^(VDD|VDDA|VSS|X?Q\d+|[RX]Q\d+|(Q|QB|RN|RNB)_\w+|DBLB?\d+|XBB?D|\$.*)$")


def instance_of(cell, trans):
    """The schematic's instance of a block: by its cell, and for the driver
    column (one cell, placed twice) by whether it is mirrored."""
    if cell.endswith("__control0"):
        return "XCTL0"
    if cell.endswith("__control1"):
        return "XCTL1"
    if "__rowdrv_" in cell:
        return "XRD1" if trans.is_mirror() else "XRD0"
    if "__colperiph_" in cell:
        return "XCP1" if cell.endswith("n") else "XCP0"
    return None


STRAPPED = re.compile(r"^(WL\d+|XL\d+|RWL|XRWL)$")


def strapped_r(shapes, dbu):
    """A strapped word line's resistance: its long runs on M3 and M5 in parallel."""
    g = 0.0
    for layer in ("M3", "M5"):
        reg = shapes.get(layer)
        if reg is None or reg.is_empty():
            continue
        runs = []
        for p in reg.merged().each():
            bb = p.bbox()
            ln = max(bb.width(), bb.height()) * dbu
            if ln:
                runs.append((ln, PX.RS[layer] * ln / (p.area() * dbu * dbu / ln)))
        longest = max(ln for ln, _ in runs)
        g += sum(1 / r for ln, r in runs if ln > 0.8 * longest)
    return 1 / g if g else 0.0


def extract(rows, cols, wanted=None):
    name = f"ptm22_sram__dual_{rows}x{cols}"
    gds = OUT / f"{name}_lvs.gds"
    report = OUT / f"{name}_match.lvsdb"  # the matching run's, as sram_dual.py keeps it
    assert gds.exists() and report.exists(), f"run sram_dual.py {rows} {cols} first"
    ids = PX.layer_ids(report)
    lvs = db.LayoutVsSchematic()
    lvs.read(str(report))
    regions = {n: lvs.layer_by_name(lid) for n, lid in ids.items()}
    env = PX.Env(gds)
    dbu = env.ly.dbu
    xref = lvs.xref()
    ily = lvs.internal_layout()
    place = {}  # cell -> [(instance, placement)]
    for inst in lvs.internal_top_cell().each_inst():
        cell = ily.cell(inst.cell_index).name
        who = instance_of(cell, inst.cplx_trans)
        if who:
            place.setdefault(cell, []).append((who, inst.cplx_trans))
    out = {}
    for cp in xref.each_circuit_pair():
        lc = cp.first()
        if lc is None:
            continue
        if lc.name == name:
            where = [("", None)]
        elif lc.name in place:
            where = [(who + ".", t) for who, t in place[lc.name]]
        else:
            continue
        for np_ in xref.each_net_pair(cp):
            a, b = np_.first(), np_.second()
            if a is None or b is None:
                continue
            if where[0][0] and a.pin_count() > 0:
                continue  # a block's pin: the top's net has it, whole
            if SKIP.match(b.expanded_name()):
                continue
            shapes = None
            for prefix, trans in where:
                full = prefix + b.expanded_name()
                if wanted and not wanted(full):
                    continue
                if shapes is None:
                    shapes = {n: lvs.shapes_of_net(a, reg, True) for n, reg in regions.items()}
                placed = shapes if trans is None else {n: s.transformed(trans) for n, s in shapes.items()}
                cf, rr, um = PX.net_cap(env, placed, dbu)
                if not prefix and STRAPPED.match(full):
                    rr = strapped_r(placed, dbu)
                out[full] = {"c_ff": round(cf, 3), "r_ohm": round(rr, 1), "um": round(um, 1)}
    return out


def main():
    args = [int(a) for a in sys.argv[1:3]]
    rows, cols = (args + [128, 128][len(args):])[:2]
    groups = cols // 4
    ends_g = (0, groups - 1)  # the groups a simulation may test: each port's far one is the other's near one
    ends_j = (0, 1, 2, 3, cols - 4, cols - 3, cols - 2, cols - 1)
    ends_i = (0, rows - 1, rows, rows + 1)

    def wanted(n):
        m = re.match(r"^(BL|BLB|XB|XBB)(\d+)$", n)
        if m:
            return int(m.group(2)) in ends_j
        m = re.match(r"^(WL|XL)(\d+)$", n)
        if m:
            return int(m.group(2)) in ends_i
        last = re.search(r"(\d+)$", n.split(".")[-1])
        if n.startswith("XCP"):
            return bool(last) and int(last.group(1)) in ends_g
        if n.startswith("XRD"):
            return bool(last) and int(last.group(1)) in ends_i
        m = re.match(r"^(DIN|DOUT|DOUT1_)(\d+)$", n)
        if m:
            return int(m.group(2)) in ends_g
        return True

    pex = extract(rows, cols, wanted)
    path = OUT / f"pex_{rows}x{cols}.json"
    path.write_text(json.dumps(pex, indent=1, sort_keys=True) + "\n")
    j = cols - 4
    show = ["WL0", "XL0", f"XL{rows - 1}", "RWL", "XRWL", f"BL{j}", f"XB{j}", "XB0", "RBL", "XRBL", "PREB", "XPREB", "SAE", "XSAE",
            "CK", "CKB", "WENB0", "WENB3", "RSB0", "XRSB0", "WSEL0", "PA0", "PB0", "XPA0", "XPB0", "RA", "XRA", "CLK"]
    for n in show:
        if n in pex:
            print(f"{n:8} {pex[n]['c_ff']:8.1f} fF  {pex[n]['r_ohm']:8.1f} ohm  {pex[n]['um']:8.1f} um")
    print(f"{len(pex)} nets -> {path}")
    names = sorted(pex)
    print("sample names:", names[:12], names[-12:])


if __name__ == "__main__":
    main()
