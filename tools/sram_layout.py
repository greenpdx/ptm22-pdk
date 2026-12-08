"""ptm22's SRAM bitcells drawn from the rules: the 6T cell of the one-port
macros and the 8T cell of the two-port ones, each checked with ptm22's DRC
deck alone and as a 4 x 4 array (cells mirrored, as an array places them),
and with its LVS deck against the netlist from sram_bitcell.py. Run where
KLayout's Python module is, from the repository's top folder:

    python3 tools/sram_layout.py

Writes build/sram/<cell>/<cell>.gds (and the array's), and says what DRC and
LVS found; exits 1 if either is not clean.

The 6T cell is the usual thin cell: two poly rows across it, the cell two
gate pitches tall, contacts on its top and bottom edges shared with the
rows above and below. On the left an NMOS column holds the pass gate (top
row, the word line) over the pull-down (bottom row); next to it, in the
n-well, a short PMOS column holds the pull-up. The right half is the left
turned half a turn round the cell's centre. Each inverter's gate is one
poly line across the cell, contacted in the gap beside the other side's
NMOS and strapped on M1 to the storage node it drives.

Wiring: M1 joins each storage node; bitlines BL and BLB, and VDD, run up
M2; VSS and the word line run across on M3 (VSS on the cell's top and
bottom edges, shared with the next row; the word line through the middle).
The word line's poly is contacted on the cell's left and right edges,
shared with the next cell.

The 8T cell is the 6T core with a read column on its right: the read
pull-down under the Q gate's line (top row), the read pass gate under the
read word line (bottom row), RBL up M2, RWL across on M3.

Both are under LPDEV: their transistors are the LP devices, on VDDA. The
marker reaches past the cell's top and bottom so that a cell alone is as
wide as LPDEV must be; in an array the cells' markers merge.
"""

import subprocess
import sys
from pathlib import Path

import klayout.db as db

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_drc  # noqa: E402
import rules as R  # noqa: E402
import sram_bitcell as B  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "build/sram"
DECK_LVS = ROOT / "libs.tech/klayout/ptm22.lvs"

RULE = {rid: value for rid, _, value, _ in R.BASE_RULES}
CONT = RULE["CO.1"]
HC = CONT // 2
CE = RULE["CO.4"]  # diffusion round a contact
PAD = CONT + 2 * RULE["CO.5"]  # poly round a gate contact
HP = PAD // 2
END_CAP = RULE["PO.3"]
POLY_SPACE = RULE["PO.2"]
POLY_DIFF = RULE["PO.5"]
N_TO_WELL = RULE["DF.3"]
WELL_ENC = RULE["NW.3"]
DIFF_SPACE = RULE["DF.2"]
IMP_ENC = RULE["IM.2"]
CPP = R.CPP
H = 2 * CPP  # two gate rows
ROW_BOTTOM, ROW_TOP = CPP // 2, 3 * CPP // 2  # the two poly rows' centres
MW = {name: width for name, _, _, width, _, _, _ in R.METALS}
CUT = {name: (size, side, end) for name, _, _, size, _, side, end, _ in R.CUTS}
LAYER = {name: (gds, dt) for name, gds, dt, _ in R.BASE}
METAL = {name: R.METAL_GDS[name] for name in R.METAL_GDS}
VIA = R.VIA_GDS

X_NMOS = 50  # the NMOS column's outer edge: the bottom row's gate end caps of
# this cell and its mirror image to the left are POLY_SPACE apart.
DIFF_OVER = HC + CE  # diffusion past a contact centred on a shared edge


class Cell:
    def __init__(self, name):
        self.name = name
        self.layout = db.Layout()
        self.layout.dbu = 1 / R.DBU_PER_UM
        self.cell = self.layout.create_cell(name)

    def box(self, layer, x0, y0, x1, y1, dt=0):
        if isinstance(layer, str):
            layer = LAYER[layer]
        else:
            layer = (layer, dt)
        x0, x1 = sorted((x0, x1))
        y0, y1 = sorted((y0, y1))
        self.cell.shapes(self.layout.layer(*layer)).insert(db.Box(round(x0), round(y0), round(x1), round(y1)))

    def label(self, text, x, y):
        self.cell.shapes(self.layout.layer(METAL["M1"], R.LABEL)).insert(db.Text(text, db.Trans(round(x), round(y))))

    def contact(self, x, y):
        self.box("CONT", x - HC, y - HC, x + HC, y + HC)

    def cut(self, name, x, y):
        size = CUT[name][0] // 2
        self.box(VIA[name], x - size, y - size, x + size, y + size)

    def m(self, metal, x0, y0, x1, y1):
        self.box(METAL[metal], x0, y0, x1, y1)

    def pad(self, metal, x, y, vertical, cuts):
        """Metal round cuts at (x, y): the side enclosure across, the end
        enclosure along; `cuts` the cuts it must hold (CONT, V1, V2)."""
        half_w = MW[metal] // 2
        end = max(CUT[c][0] // 2 + CUT[c][2] for c in cuts)
        if vertical:
            self.m(metal, x - half_w, y - end, x + half_w, y + end)
        else:
            self.m(metal, x - end, y - half_w, x + end, y + half_w)

    def poly_line(self, x0, x1, y, length):
        self.box("POLY", x0, y - length / 2, x1, y + length / 2)

    def poly_pad(self, x, y):
        self.box("POLY", x - HP, y - HP, x + HP, y + HP)
        self.contact(x, y)


def core(c, s, width, turn):
    """Draw one half of the 6T core, or the other turned round the centre.
    Returns the half's points of interest."""
    W = width

    def T(x, y):
        return (W - x, H - y) if turn else (x, y)

    def box(layer, x0, y0, x1, y1):
        (a, b), (d, e) = T(x0, y0), T(x1, y1)
        c.box(layer, a, b, d, e)

    def m(metal, x0, y0, x1, y1):
        (a, b), (d, e) = T(x0, y0), T(x1, y1)
        c.m(metal, a, b, d, e)

    pd_x1, pg_x1 = X_NMOS + s["pd"], X_NMOS + s["pg"]
    cn = X_NMOS + min(s["pd"], s["pg"]) / 2  # the NMOS column's contacts
    wl_end = pg_x1 + END_CAP
    qpad = max(wl_end + POLY_SPACE, pg_x1 + POLY_DIFF) + HP  # the gate's contact
    nw = max(pd_x1, pg_x1) + N_TO_WELL
    xp0 = nw + WELL_ENC
    cp = xp0 + s["pu"] / 2
    mid = H // 2

    # NMOS column: pull-down below (bottom row), pass gate above (top row).
    box("DIFF", X_NMOS, -DIFF_OVER, pd_x1, mid)
    box("DIFF", X_NMOS, mid, pg_x1, H + DIFF_OVER)
    # PMOS column, the pull-up: from the bottom edge to past the middle contact.
    box("DIFF", xp0, -DIFF_OVER, xp0 + s["pu"], mid + HC + CE)
    # Implants: n+ from the cell's edge to the well's, p+ inside it.
    box("NIMP", 0, -DIFF_OVER - IMP_ENC, nw, H + DIFF_OVER + IMP_ENC)
    box("PIMP", nw, -DIFF_OVER - IMP_ENC, W / 2, H + DIFF_OVER + IMP_ENC)
    for x, y in ((cn, 0), (cn, mid), (cn, H), (cp, 0), (cp, mid)):
        c.contact(*T(x, y))

    # Poly. Bottom row: this half's inverter gate (QB), across the NMOS and
    # PMOS columns and on to its contact beside the other side's NMOS.
    # Top row: the word line, over the pass gate, from its contact on the
    # cell's edge; then, a poly space on, the other inverter's gate (Q) from
    # its contact here across to the far edge.
    x_far = W - X_NMOS + END_CAP
    (a, b), (d, e) = T(qpad - HP, ROW_TOP - 11), T(x_far, ROW_TOP + 11)
    c.box("POLY", a, b, d, e)
    c.poly_pad(*T(qpad, ROW_TOP))
    (a, b), (d, e) = T(-HP, ROW_TOP - s["lpg"] / 2), T(wl_end, ROW_TOP + s["lpg"] / 2)
    c.box("POLY", a, b, d, e)
    c.poly_pad(*T(0, ROW_TOP))

    # M1. The storage node: NMOS and PMOS middle contacts, and up to the
    # other inverter's gate contact.
    half = MW["M1"] // 2
    m1_end = HC + CUT["CONT"][2]
    m("M1", cn - m1_end, mid - half, cp + m1_end, mid + half)
    m("M1", qpad - half, mid - half, qpad + half, ROW_TOP + m1_end)
    # Bitline: the top-edge contact, a via up to M2, M2 up the cell.
    c.pad("M1", *T(cn, H), True, ["CONT", "V1"])
    c.cut("V1", *T(cn, H))
    v_end = CUT["V1"][0] // 2 + CUT["V1"][2]
    m("M2", cn - half, -v_end, cn + half, H + v_end)
    # VSS: the bottom-edge NMOS contact, along M1 to the cell's edge, up to M3.
    v1_end = CUT["V1"][0] // 2 + CUT["V1"][2]
    m("M1", -v1_end, -half, cn + m1_end, half)
    c.cut("V1", *T(0, 0))
    c.cut("V2", *T(0, 0))
    c.pad("M2", *T(0, 0), True, ["V1", "V2"])
    m("M3", -v1_end, -half, W + v1_end, half)
    # VDD: the bottom-edge PMOS contact, along M1 to the middle, up to M2,
    # and M2 up the cell's middle.
    xc = W / 2
    m("M1", cp - m1_end, -half, xc + v1_end, half)
    c.cut("V1", *T(xc, 0))
    m("M2", xc - half, -v_end, xc + half, H + v_end)
    # Word line: the poly contact on the edge, up through M1 and M2 to M3
    # through the middle.
    c.pad("M1", *T(0, ROW_TOP), True, ["CONT", "V1"])
    c.cut("V1", *T(0, ROW_TOP))
    m("M2", -half, mid - v_end, half, ROW_TOP + v_end)
    c.cut("V2", *T(0, mid))
    m("M3", -v1_end, mid - half, W + v1_end, mid + half)
    return {"cn": cn, "cp": cp, "nw": nw, "xp0": xp0, "qpad": qpad, "pd_x1": pd_x1}


def width_of(s):
    pd_x1, pg_x1 = X_NMOS + s["pd"], X_NMOS + s["pg"]
    nw = max(pd_x1, pg_x1) + N_TO_WELL
    xp1 = nw + WELL_ENC + s["pu"]
    return 2 * (xp1 + DIFF_SPACE // 2)


LP_OVER = max(0, (next(v for rid, _, v, _ in R.BASE_RULES if rid == "LP.3") - H + 1) // 2)


def frame(c, W, s, names):
    """Well, outline and the pins' labels."""
    p = core(c, s, W, False)
    core(c, s, W, True)
    c.box("NWELL", p["nw"], -DIFF_OVER - WELL_ENC, W - p["nw"], H + DIFF_OVER + WELL_ENC)
    bl, blb, wl = names
    c.label(bl, p["cn"], H)
    c.label(blb, W - p["cn"], 0)
    c.label(wl, 0, ROW_TOP)
    c.label("VDD", p["cp"], 0)
    c.label("VSS", p["cn"], 0)
    c.label("VSS", W - p["cn"], H)
    return p


def cell6t():
    s = B.SIZES6
    c = Cell("ptm22_sram__cell6t")
    W = width_of(s)
    frame(c, W, s, ("BL", "BLB", "WL"))
    c.box("LPDEV", 0, -LP_OVER, W, H + LP_OVER)
    c.box(R.BOUNDARY[1], 0, 0, W, H, R.BOUNDARY[2])
    return c, W


def cell8t(s=None, name="ptm22_sram__cell8t", on_rbl=True):
    """on_rbl: the read stack's drain on the read bitline (not, for a cell
    that only loads a read word line: the bitline passes over it)."""
    s = s or B.SIZES8
    c = Cell(name)
    W6 = width_of(s)
    p = frame(c, W6, s, ("WBL", "WBLB", "WWL"))
    half = MW["M1"] // 2
    m1_end = HC + CUT["CONT"][2]
    v_end = CUT["V1"][0] // 2 + CUT["V1"][2]
    # The read column, past the core's right edge (where the core's word
    # line contact is, now not shared).
    rwl0 = W6 + HP + POLY_SPACE
    rx0 = rwl0 + END_CAP
    rx1 = rx0 + max(s["rpd"], s["rpg"])
    # The edge: room for the read word line's contact, and for the Q gate's
    # end cap to be a poly space from the mirrored neighbour's.
    W = rx1 + max(POLY_DIFF + HP, END_CAP + POLY_SPACE // 2)
    # The read bitline's contacts: 45 from the stack's far edge (the middle of
    # a 90 nm stack), so the line is where a column's bitline is from the
    # cell's edge whatever the stack's width.
    rc = rx0 + max(min(s["rpd"], s["rpg"]) - 45, min(s["rpd"], s["rpg"]) / 2)
    c.box("DIFF", rx0, -DIFF_OVER, rx0 + s["rpg"], H // 2)
    c.box("DIFF", rx0, H // 2, rx0 + s["rpd"], H + DIFF_OVER)
    c.box("NIMP", W6, -DIFF_OVER - IMP_ENC, W, H + DIFF_OVER + IMP_ENC)
    # The Q gate's line (top row) runs on across the read column: the read
    # pull-down. The read word line: the bottom row, from the cell's edge.
    c.poly_line(W6 - X_NMOS + END_CAP, rx1 + END_CAP, ROW_TOP, R.GATE_LENGTH)
    c.poly_line(rwl0, W + HP, ROW_BOTTOM, R.GATE_LENGTH)
    c.poly_pad(W, ROW_BOTTOM)
    # RBL: the bottom-edge contact, up to M2, M2 up the cell.
    c.contact(rc, 0)
    c.pad("M1", rc, 0, True, ["CONT", "V1"])
    if on_rbl:
        c.cut("V1", rc, 0)
    c.m("M2", rc - half, -v_end, rc + half, H + v_end)
    # VSS: the top-edge contact, along M1 to the cell's edge, up to M3.
    c.contact(rc, H)
    c.m("M1", rc - m1_end, H - half, W + v_end, H + half)
    c.cut("V1", W, H)
    c.cut("V2", W, H)
    c.pad("M2", W, H, True, ["V1", "V2"])
    c.m("M3", W6, H - half, W + v_end, H + half)
    c.m("M3", W6, -half, W + v_end, half)
    c.m("M3", W6, H // 2 - half, W + v_end, H // 2 + half)
    # RWL: the poly contact on the edge, straight up to M3 along the bottom row.
    c.pad("M1", W, ROW_BOTTOM, True, ["CONT", "V1"])
    c.cut("V1", W, ROW_BOTTOM)
    c.pad("M2", W, ROW_BOTTOM, True, ["V1", "V2"])
    c.cut("V2", W, ROW_BOTTOM)
    c.m("M3", -v_end, ROW_BOTTOM - half, W + v_end, ROW_BOTTOM + half)
    c.label("RBL", rc, 0)
    c.label("RWL", W, ROW_BOTTOM)
    c.label("VSS", rc, H)
    c.box("LPDEV", 0, -LP_OVER, W, H + LP_OVER)
    c.box(R.BOUNDARY[1], 0, 0, W, H, R.BOUNDARY[2])
    return c, W


def cell10t(on_rbl=True):
    """The 8T cell's core and read column, and the same turned half a turn
    round the cell's centre: the core is its own image, the read column's is
    a second one on the left, on the other storage node. on_rbl: see cell8t."""
    half, w8 = cell8t(B.SIZES10, "ptm22_sram__half10t", on_rbl)
    d = w8 - width_of(B.SIZES10)  # a read column's width
    W = w8 + d
    c = Cell("ptm22_sram__cell10t" if on_rbl else "ptm22_sram__cell10d")
    lpdev, edge = c.layout.layer(*LAYER["LPDEV"]), c.layout.layer(R.BOUNDARY[1], R.BOUNDARY[2])
    for li in half.layout.layer_indexes():
        info = half.layout.get_info(li)
        out = c.layout.layer(info)
        if out in (lpdev, edge):
            continue
        region = db.Region()
        for shape in half.cell.shapes(li).each():
            if shape.is_text():
                t = shape.text
                c.cell.shapes(out).insert(db.Text(t.string, db.Trans(t.x + d, t.y)))
                if t.string in ("RBL", "RWL"):
                    c.cell.shapes(out).insert(db.Text({"RBL": "RBLB", "RWL": "RWL2"}[t.string], db.Trans(W - t.x - d, H - t.y)))
            else:
                region.insert(shape.polygon.transformed(db.Trans(d, 0)))
                region.insert(shape.polygon.transformed(db.Trans(db.Trans.R180, W - d, H)))
        c.cell.shapes(out).insert(region.merged())
    # Each stack's read word line on M3 across the whole cell (the half's stops at its own edge).
    half_w, v_end = MW["M3"] // 2, CUT["V1"][0] // 2 + CUT["V1"][2]
    for yl in (ROW_BOTTOM, H - ROW_BOTTOM):
        c.m("M3", -v_end, yl - half_w, W + v_end, yl + half_w)
    c.box("LPDEV", 0, -LP_OVER, W, H + LP_OVER)
    c.box(R.BOUNDARY[1], 0, 0, W, H, R.BOUNDARY[2])
    return c, W


def array(c, W, n=4):
    """n x n of the cell, mirrored as an array places them."""
    ly = c.layout
    top = ly.create_cell(c.name + "_array")
    for i in range(n):
        for j in range(n):
            mx, my = j % 2, i % 2
            code = {(0, 0): db.Trans.R0, (1, 0): db.Trans.M90, (0, 1): db.Trans.M0, (1, 1): db.Trans.R180}[(mx, my)]
            dx = (j + mx) * W
            dy = (i + my) * H
            top.insert(db.CellInstArray(c.cell.cell_index(), db.Trans(code, dx, dy)))
    return top


def write(c, top_cell, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    opt = db.SaveLayoutOptions()
    opt.clear_cells()
    opt.add_cell(top_cell.cell_index())
    c.layout.write(str(path), opt)
    return path


def lvs(gds, netlist):
    spice = gds.with_suffix(".lvs.sp")
    spice.write_text(netlist + "\n.end\n")
    report = gds.with_suffix(".lvsdb")
    done = subprocess.run(
        ["klayout", "-b", "-r", str(DECK_LVS), "-rd", f"input={gds}", "-rd", f"schematic={spice}", "-rd", f"report={report}"],
        capture_output=True, text=True, env={"QT_QPA_PLATFORM": "offscreen", "PATH": "/usr/bin:/bin"},
    )
    said = (done.stdout + done.stderr).strip().splitlines()
    if "LVS match" in said:
        return "match"
    if "LVS mismatch" in said:
        return f"mismatch (see {report.name})"
    return "did not run: " + " | ".join(said[-3:])


def main():
    bad = 0
    for make, netlist in ((cell6t, B.netlist_6t()), (cell8t, B.netlist_8t()), (cell10t, B.netlist_10t())):
        c, W = make()
        out = OUT / c.name
        gds = write(c, c.cell, out / f"{c.name}.gds")
        top = array(c, W)
        gds_array = write(c, top, out / f"{c.name}_array.gds")
        area = W * H / 1e6
        results = []
        for g in (gds, gds_array):
            counts, problem = check_drc.drc(g)
            results.append("DRC did not run" if counts is None else
                           ("clean" if not counts else ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))))
        result_lvs = lvs(gds, netlist)
        ok = results == ["clean", "clean"] and result_lvs == "match"
        bad += not ok
        print(f"{c.name:22} {W} x {H} nm = {area:.4f} um2   DRC cell: {results[0]}   DRC 4x4: {results[1]}   LVS: {result_lvs}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
