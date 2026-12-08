"""ptm22's two-port SRAM macro, drawn and checked: one port that reads and
writes (port 0, with byte write masks) and one that only reads (port 1), on
one clock. Run where KLayout is, from the repository's top folder:

    python3 tools/sram_dual.py [rows cols] [--once]        (128 128 by default)

The macro is rows x 4 words (a 4:1 column mux) of cols / 4 bits. Writes
build/sram/dual/ptm22_sram__dual_<rows>x<cols>.gds, runs DRC on it and LVS
against the macro's schematic, and against three wrong schematics that LVS
must refuse (--once: not those; the full macro's LVS is most of an hour a
run); exits 1 if any of it is not as it should be.

The cell is the 10T one (sram_layout.py): the 6T core, which port 0 reads
and writes through WL, BL and BLB as the one-port macro does, and a read
stack on each storage node, on a read word line and a pair of read bitlines:
port 1's, which senses their difference as port 0 does its bitlines'. The
two ports share nothing but the cells and the clock, so both work in one
cycle; only a read by port 1 of the word port 0 is writing is undefined.

    port 1's control strip                        (the macro's top edge)
    port 1's column periphery
    the replica word line's row, an empty row
    bus | row drivers 0 | array | replica 0 | replica 1 | row drivers 1 | bus
    the adapter row
    port 0's column periphery (sram_periph_layout.py)
    port 0's control strip                        (the macro's bottom edge)

Port 0 is the one-port bank with three changes. The cell is wider and its
core's bitlines are not where the column periphery looks for a column's
(the read bitlines are): the adapter row carries BL and BLB across on M3.
The control decodes 128 rows (PB is sixteen lines). Each byte has a write
mask WM<m> and a write strobe WENB<m> of its own.

Port 1 is port 0's periphery turned half a turn. Its row drivers are the
same column, facing the array from the right; they drive the read word
lines (two M3 lines a row, one for each stack), which cross the replica
columns. Its read bitlines go up M2 through the empty row and the replica
word line's row into the same column periphery, turned, its write parts
tied off (turned, a column's read bitlines come to it the right way round:
the one a stored 0 pulls down where the periphery has BL). Its control strip is the first port's without the
write parts, turned. Its access is timed by a replica column of its own
(replica 1: read stacks, on at the far end from its precharge). Its gate
line is the top row's read word lines, which the driver column's last row
drives: a read word line as the array's are, its cells' stacks off the read
bitlines, so the replica's driver has a word line's load.

Each word line is strapped: an M5 line over its row, joined to its M3 in
every group through M4. Port 0's word line has one, a row's two read word
lines share one. Minimum M3 across the array is some 4 kohm; the strap
brings a line to a seventh of that.

The clock comes in at the bottom edge and is carried up the left edge on M4
to port 1's strip. Supplies: M4 straps from the M5 lines over port 0's
strip to M5 lines over port 1's, the macro's VDD, VDDA and VSS pins.
"""

import json
import os
import re
import shutil
import sys
from pathlib import Path

os.environ["SRAM_DUAL"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_drc  # noqa: E402
import sram_layout as SL  # noqa: E402
import sram_logic_layout as LG  # noqa: E402
import sram_periph_layout as PL  # noqa: E402

OUT = PL.OUT / "dual"
H, P, GW = PL.H, PL.CW, PL.GW
X = PL.X
M1H, V_END, C_END, V3_END, M4H = PL.M1H, PL.V_END, PL.C_END, PL.V3_END, PL.M4H
SH, DH, MAIN, MAINS_Y = PL.SH, PL.DH, PL.MAIN, PL.MAINS_Y
MW4 = SL.MW["M4"]
G_LO, G_HI, MID = PL.G_LO, PL.G_HI, PL.MID
W6 = SL.width_of(SL.B.SIZES6)  # the cell's core
D = (P - W6) // 2  # a read column's width: the core starts here
BL_X = PL.BL_X  # the read bitlines, from each edge of the cell: where the periphery has a column's bitlines
CORE_X = D + PL.BL_X  # the core's bitlines, from each edge
NW = D + SL.X_NMOS + max(SL.B.SIZES6["pd"], SL.B.SIZES6["pg"]) + SL.N_TO_WELL  # the core's n-well: NW to P - NW
S1 = {"pd": SL.B.SIZES10["rpd"], "pg": SL.B.SIZES10["rpg"], "lpg": PL.GL}  # replica 1's cell: a read stack
RBL1_X = PL.RX + min(S1["pd"], S1["pg"]) // 2

Y0 = 128  # the adapter row's height: the array's first row starts here
Y1 = 128  # from the rows' top to port 1's column periphery
GAP0 = 8  # between port 0's driver column and the array: its VDD strap and a read word line, both M3
JOG = 512  # between replica 1 and port 1's driver column: the read word lines step off the driver's track there
# The replica cells that are on. Post-layout (sram_dual_ctl.py --pex), all
# corners: port 0's amplifier has 100 mV or more with four (three leaves it
# 130 to 160 mV, 35 ps later); port 1's needs two (three leaves 46 mV at ff,
# too little for a weak stack and amplifier together).
K0 = 4
K1 = 2
CLK_X = 96  # the clock's M4 up the left edge
CLK_Y = 1250  # its M5 runs, from the macro's edges: between the VSS and VDD lines
CLK_TAP = 250  # where it leaves a control strip's clock pin, from the strip's edge


def cx(j, v):
    """x of the cell's v in column j, from the array's left edge (odd columns mirrored)."""
    return j * P + v if j % 2 == 0 else (j + 1) * P - v


def row_y(i):
    return Y0 + i * H


def rows0(rows):
    """Port 0's driver rows' A and B: the array's, the empty row off, the replica word line."""
    return [(f"PA{i % 8}", f"PB{i // 8}") for i in range(rows)] + [("VSS", "VSS"), ("RA", "RA")]


def rows1(rows):
    """Port 1's: the array's read word lines, the empty row off, the top row's read word lines (replica 1's gate line)."""
    return [(f"PA{i % 8}", f"PB{i // 8}") for i in range(rows)] + [("VSS", "VSS"), ("RA", "RA")]


def strip(width, port, rows, masks, power=(), port_blocked=(), pin_grid=None):
    """A control strip at least width wide, its pins labelled."""
    name = f"ptm22_sram__control{port}"
    crows = 128 if rows > 64 else 64
    for _ in range(4):
        try:
            b = LG.control(width, name=name, power=power, rows=crows, port=port, masks=masks, port_blocked=port_blocked,
                           pin_grid=pin_grid)
            break
        except AssertionError as e:
            m = re.search(r"columns reach (\d+)", str(e))
            if not m:
                raise
            width = int(m.group(1)) + 200
    else:
        raise AssertionError("the control strip does not fit")
    down, up = LG.control_ports(crows, port, masks)
    for net in down + up:
        x, y = b.labels[net]
        b.c.label(net, x, y)
    b.c.label("VDD", 60, b.y(b.pairs[0], LG.D["vdd"]))
    b.c.label("VSS", 60, b.y(b.pairs[0], LG.D["vss"]))
    return b


def geometry(rows, cols):
    g = {"rows": rows, "cols": cols, "groups": cols // 4}
    g["gpb"] = max(1, cols // 16)
    g["masks"] = g["groups"] // g["gpb"]
    g["bus"] = PL.bus_nets(rows)
    g["BUSW"] = 64 * (len(g["bus"]) + 4)
    g["XA"] = g["BUSW"] + X["cell"] + GAP0
    g["xra"] = g["XA"] + cols * P  # replica 0
    g["xrb"] = g["xra"] + P  # replica 1
    return g


def place(g, jog):
    g["xRB"] = g["xrb"] + P + jog  # port 1's driver column: its array side
    g["xRBe"] = g["xRB"] + X["cell"]  # and its outer side
    g["W"] = g["xRBe"] + g["BUSW"]
    g["wctl"] = g["xRBe"] - g["BUSW"]


def layout(rows, cols):
    """The macro, written; returns its GDS, the GDS for LVS, DRC's result and what the schematic needs."""
    assert rows % 2 == 0 and cols % 8 == 0
    g = geometry(rows, cols)
    groups, masks, gpb, bus = g["groups"], g["masks"], g["gpb"], g["bus"]
    BUSW, XA, xra, xrb = g["BUSW"], g["XA"], g["xra"], g["xrb"]
    yg = row_y(rows)  # the empty row
    yT = row_y(rows + 2)  # the top of the rows
    cp, gy = PL.colperiph(cols)
    db = gy["db"]
    y = PL.col_y()
    wenb_x = [XA + k * GW + db.port_x["WENB"] for k in range(groups)]

    # The strips: both as wide as from one driver column's outer side to the
    # other's; if one needs more, the gap before port 1's driver column grows.
    jog = JOG
    for _ in range(4):
        place(g, jog)
        # Where each strip sits on the macro's M2 tracks (port 1's is turned half a turn).
        grid0, grid1 = (BUSW, 1, PL.M2_TRACKS[1]), (g["xRBe"], -1, PL.M2_TRACKS[1])
        b0 = strip(g["wctl"], 0, rows, masks, port_blocked=[x - BUSW for x in wenb_x], pin_grid=grid0)
        b1 = strip(g["wctl"], 1, rows, 0, pin_grid=grid1)
        need = max(b0.width, b1.width)
        if need <= g["wctl"]:
            break
        jog += need - g["wctl"]
    else:
        raise AssertionError("the control strips do not fit")
    xRB, xRBe, W = g["xRB"], g["xRBe"], g["W"]

    cp1, gy1 = PL.colperiph(cols, False)  # port 1's: turned half a turn over the rows
    db1 = gy1["db"]
    y1 = yT + Y1

    def tx(x):
        return XA + cols * P - x

    def ty(yy):
        return y1 - yy

    # Data pins on M4, each on a routing track, reached by a jog on M3: port 0's
    # (the next track, if the nearest is the last pin's), port 1's.
    pins0, last = [], -10 ** 9
    for x in sorted(XA + k * GW + db.port_x[n] for k in range(groups) for n in ("DIN", "DOUT")):
        last = max(PL.on_track(x, PL.M4_TRACKS), last + PL.M4_TRACKS[1])
        pins0.append((x, last))
    # Port 1's group k is the array's groups - 1 - k.
    pins1 = [(x, PL.on_track(x, PL.M4_TRACKS)) for x in (tx(k * GW + db1.port_x["DOUT"]) for k in range(groups))]

    # The grid's straps: in each group a VSS, a VDD and a VDDA strap, clear of
    # the data pins' M4. Under a strap, in each strip, a via stack onto that
    # net's rails where no M2 crosses them (so the strip routes the same with
    # it), if there is such a place.
    m4 = [x4 for _, x4 in pins0 + pins1]
    cross0 = {n: [BUSW + x for x in b0.crossing(n)] for n in ("VSS", "VDD")}
    cross1 = {n: [xRBe - x for x in b1.crossing(n)] for n in ("VSS", "VDD")}

    def stack(x, taken):
        """Where under a strap at x its via stack clears the M2 there: x, a little either side, or nowhere."""
        return next((x + d for d in (0, 32, -32, 64, -64, 16, -16, 48, -48) if all(abs(x + d - f) >= 64 for f in taken)), None)

    straps, st0, st1 = [], [], []
    for k in range(groups):
        got, gx = {}, XA + k * GW
        for net in ("VSS", "VDD", "VDDA"):
            best = None  # the place whose stacks reach the most strips
            for o in range(300, GW - 300, 32):
                x = gx + o
                if not (all(abs(x - p) >= SH + M4H + MW4 for p in m4) and all(abs(x - q) >= 2 * SH + MW4 for q in got.values())):
                    continue
                st = (None, None) if net == "VDDA" else (stack(x, cross0[net]), stack(x, cross1[net]))
                n = sum(v is not None for v in st)
                if best is None or n > best[0]:
                    best = (n, x, st)
                if n == 2 or net == "VDDA":
                    break
            assert best, f"no room for group {k}'s {net} strap"
            _, got[net], (a, b) = best
            straps.append((got[net], net))
            if a is not None:
                st0.append((a - BUSW, net))
            if b is not None:
                st1.append((xRBe - b, net))
    for net in ("VSS", "VDD"):
        n = [sum(1 for _, m in st if m == net) for st in (st0, st1)]
        assert min(n) >= groups // 2, f"too few of {net}'s straps reach a strip: {n} of {groups}"
    b0 = strip(b0.width, 0, rows, masks, st0, [x - BUSW for x in wenb_x], grid0)
    b1 = strip(b1.width, 1, rows, 0, st1, pin_grid=grid1)

    w = SL.Cell(f"ptm22_sram__dwire_{rows}x{cols}")

    # ---- port 0: the channel under the column periphery, the strip under it.
    CTL_COL = [f"WSEL{k}" for k in range(4)] + [f"RSB{k}" for k in range(4)] + ["PREB", "SAE", "CK", "CKB"]
    wen = [f"WENB{m}" for m in range(masks)]
    y_j = db.bot - 100  # DIN, DOUT: V2 and V3 here
    y_jog = y_j - 64  # or here: a group's two pins jog on a track each
    t0 = y_jog - 128
    order = ["RBL", None] + [n for n in b0.port_x if n in bus or n in CTL_COL] + wen
    track = {n: t0 - 64 * k for k, n in enumerate(order) if n}
    y_ct = min(track.values()) - 96  # the strip's top
    dy0 = y_ct - b0.top
    y_cb = b0.bot + dy0  # the macro's bottom edge
    port = {n: BUSW + x for n, x in b0.port_x.items()}
    dest = {}

    def rows_to_bus(nets, px, bus_x, side):
        """Each driver row's A and B across on M1 to its bus line; returns how far each line reaches."""
        lo, hi = {}, {}
        for i, ab in enumerate(nets):
            f = PL.Frame(w, row_y(i), i % 2 == 1)
            for net, gg in zip(ab, (G_LO, G_HI)):
                yy = f.y(gg)
                if net == "VSS":  # a row kept off: its gates on the row's VSS rail, up or down M2
                    ye = f.y(0 if gg == G_LO else H)
                    w.cut("V1", px, yy)
                    w.m("M2", px - M1H, min(yy, ye) - V_END, px + M1H, max(yy, ye) + V_END)
                    w.cut("V2", px, ye)
                    continue
                x = bus_x[net]
                w.m("M1", min(x - C_END, px), yy - M1H, max(x + C_END, px), yy + M1H)
                w.cut("V1", x, yy)
                lo[net], hi[net] = min(lo.get(net, yy), yy), max(hi.get(net, yy), yy)
        return lo, hi

    bus_x = {n: BUSW - 160 - 64 * k for k, n in enumerate(bus)}
    _, reach = rows_to_bus(rows0(rows), BUSW + X["pad"], bus_x, 0)
    for net in bus:
        x = bus_x[net]
        w.m("M2", x - M1H, track[net] - V_END, x + M1H, reach[net] + V_END)
        dest[net] = x
    # The column lines: M2 up under the driver column, the periphery's M3
    # line carried left to it.
    to = {"PREB": (y["eg"], XA + PL.EQ_PAD), "SAE": (gy["track"]["SAE"], XA + 60)}
    for k in range(4):
        to[f"WSEL{k}"] = (y["wg"][k], XA + k * P + PL.PAD_X)
        to[f"RSB{k}"] = (y["rg"][k], XA + k * P + PL.PAD_X)
    for net in ("CK", "CKB"):
        to[net] = (db.tracks[net], XA + 60)
    free = [x for x in range(XA - 500, BUSW + 300, -64) if all(abs(x - p) >= 96 for p in port.values())]
    assert len(free) >= len(CTL_COL), "no room under the driver column"
    for net, x in zip(CTL_COL, free):
        yt, x1 = to[net]
        w.m("M2", x - M1H, track[net] - V_END, x + M1H, yt + V_END)
        w.cut("V2", x, yt)
        w.m("M3", x - V_END, yt - M1H, x1 + V_END, yt + M1H)
        dest[net] = x
    # The replica bitline: on down from the column periphery.
    x = xra + PL.RBL_X
    assert port["RBL"] == x or abs(port["RBL"] - x) >= 64, "RBL's port beside its line"
    w.m("M2", x - M1H, track["RBL"] - V_END, x + M1H, db.bot + V_END)
    dest["RBL"] = x
    for net, yt in track.items():
        if net in wen:
            continue
        xs = (port[net], dest[net])
        w.m("M3", min(xs) - V_END, yt - M1H, max(xs) + V_END, yt + M1H)
        w.m("M2", port[net] - M1H, y_ct - 10, port[net] + M1H, yt + V_END)
        for x in set(xs):
            w.cut("V2", x, yt)
    # The write strobes: each byte's track under its groups, their lines down to it.
    for m, net in enumerate(wen):
        yt = track[net]
        xs = wenb_x[m * gpb:(m + 1) * gpb]
        w.m("M3", min(xs + [port[net]]) - V_END, yt - M1H, max(xs + [port[net]]) + V_END, yt + M1H)
        w.m("M2", port[net] - M1H, y_ct - 10, port[net] + M1H, yt + V_END)
        w.cut("V2", port[net], yt)
        for x in xs:
            w.m("M2", x - M1H, yt - V_END, x + M1H, db.bot + 10)
            w.cut("V2", x, yt)
    # DIN, DOUT: on down M2, V2 and V3 onto M4, to the bottom edge.
    for i, (x, x4) in enumerate(pins0):
        yv = y_jog if i % 2 else y_j
        w.m("M2", x - M1H, yv - V_END, x + M1H, db.bot + 10)
        w.cut("V2", x, yv)
        w.m("M3", min(x, x4) - V3_END, yv - M1H, max(x, x4) + V3_END, yv + M1H)
        w.cut("V3", x4, yv)
        w.m("M4", x4 - M4H, y_cb, x4 + M4H, yv + V3_END)

    # ---- the adapter row: the core's bitlines across on M3 to where the read
    # bitlines are in the cell (which end at the array's edge); replica 0's bitline.
    ya = Y0 - 96
    for j in range(cols):
        for core, line in ((CORE_X, BL_X), (P - CORE_X, P - BL_X)):
            xc, xl = XA + cx(j, core), XA + cx(j, line)
            w.m("M2", xc - M1H, ya - V_END, xc + M1H, Y0)
            w.cut("V2", xc, ya)
            w.m("M3", min(xc, xl) - V_END, ya - M1H, max(xc, xl) + V_END, ya + M1H)
            w.cut("V2", xl, ya)
            w.m("M2", xl - M1H, 0, xl + M1H, ya + V_END)
    w.m("M2", xra + PL.RBL_X - M1H, 0, xra + PL.RBL_X + M1H, Y0)

    # ---- the replica columns. 0: the top K cells on, their gate line up M2 to
    # the replica word line's row. 1: read stacks, the bottom K1 on, their gate
    # line up the column to the top row's read word line, at its driver's end.
    for i in range(rows):
        PL.replica_cell(PL.XFrame(w, xra, row_y(i), i % 2 == 1), i >= rows - K0)
        PL.replica_cell(PL.XFrame(w, xrb, row_y(i), i % 2 == 1), i < K1, S1)
    yr = row_y(rows + 1) + MID
    w.m("M2", xra + PL.RWL_X - M1H, yg - V_END, xra + PL.RWL_X + M1H, yr + V_END)
    w.cut("V2", xra + PL.RWL_X, yr)
    y_ra1 = row_y(rows + 1) + SL.ROW_BOTTOM
    w.m("M2", xrb + PL.RWL_X - M1H, row_y(K1) - V_END, xrb + PL.RWL_X + M1H, y_ra1 + V_END)
    w.cut("V2", xrb + PL.RWL_X, y_ra1)

    # ---- the empty row: wells, LPDEV, VDDA's and the read bitlines' M2 carried
    # across; taps: n+ in each core's well on its VDDA line, p+ on each column edge.
    w.box("LPDEV", XA, yg, xrb + P, yg + H)
    y0t, y1t, ymt = yg + 100, yg + 156, yg + 128

    def tap(kind, x0, x1, xv):
        w.box("DIFF", x0, y0t, x1, y1t)
        w.box("NIMP" if kind == "n" else "PIMP", x0 - PL.IMP_ENC, y0t - PL.IMP_ENC, x1 + PL.IMP_ENC, y1t + PL.IMP_ENC)
        xs = PL.contacts_x(x0, x1)
        for x in xs:
            w.contact(x, ymt)
        w.m("M1", min(xs[0], xv) - C_END, ymt - M1H, max(xs[-1], xv) + C_END, ymt + M1H)
        w.cut("V1", xv, ymt)

    for j in range(cols + 1):  # the last: the cell over replica 0, whose VDDA line is the replica's gates'
        a = XA + j * P
        w.box("NWELL", a + NW, yg + (0 if j < cols else 96), a + P - NW, yg + H)
        xv = a + P // 2
        w.m("M2", xv - M1H, yg, xv + M1H, yg + H)
        tap("n", xv - 80, xv + 80, xv)
        if j < cols:
            for xr in (a + BL_X, a + P - BL_X):
                w.m("M2", xr - M1H, yg, xr + M1H, yg + H)
    ys = PL.Frame(w, yg, rows % 2 == 1).y(G_HI)  # VDDA's M3 across the row
    for j in range(cols + 1):
        b = XA + j * P
        x0, x1 = (b + 40 if j == 0 else b - 150), (b - 40 if j == cols else b + 150)
        tap("p", x0, x1, b)
        ya_, yb_ = (yg, ymt) if j % 2 == 0 else (ymt, yg + H)
        w.m("M2", b - M1H, ya_ - V_END, b + M1H, yb_ + V_END)

    # ---- the replica word line's row: cells across the array and over
    # replica 0, their read stacks off the read bitlines (they load the row's
    # read word lines, replica 1's gate line, as a row of the array does).
    bit, _ = SL.cell10t()
    dummy, _ = SL.cell10t(on_rbl=False)
    for j in range(cols + 1):
        PL.paste(w, dummy, SL.db.Trans(0, Y0) * PL.tile(rows + 1, j, XA))

    # ---- port 1's driver column: its rows' lines to the bus on its right; each
    # word line steps off the driver's track to the cells' two read word lines.
    busb_x = {n: xRBe + 160 + 64 * k for k, n in enumerate(bus)}
    low1, _ = rows_to_bus(rows1(rows), xRBe - X["pad"], busb_x, 1)
    xj = xRB - 150
    for i in list(range(rows)) + [rows + 1]:
        f = PL.Frame(w, row_y(i), i % 2 == 1)
        ym = f.y(MID)
        w.m("M3", xj - V_END, ym - M1H, xRB, ym + M1H)
        w.cut("V2", xj, ym)
        w.m("M2", xj - M1H, row_y(i) + SL.ROW_BOTTOM - V_END, xj + M1H, row_y(i) + SL.ROW_TOP + V_END)
        for yl in (row_y(i) + SL.ROW_BOTTOM, row_y(i) + SL.ROW_TOP):
            w.cut("V2", xj, yl)
            w.m("M3", (xra if i < rows else xrb), yl - M1H, xj + V_END, yl + M1H)

    # ---- the word lines' straps: over each row an M5 line for port 0's word
    # line and one for the two read word lines, joined to them in each group
    # through an M4 stub. Even and odd rows take different M4 tracks: the
    # stubs of two rows would be too close end to end.
    V4_END = SL.CUT["V4"][0] // 2 + SL.CUT["V4"][2]
    M5H = SL.MW["M5"] // 2
    clear = SH + M4H + MW4
    tracks = []
    for k in range(groups):
        gx = XA + k * GW
        o = next((o for o in range(96, GW - 480, 32)
                  if all(abs(gx + o + 128 * q - x) >= clear for q in range(4) for x, _ in straps)), None)
        assert o is not None, f"no room for group {k}'s word line stubs"
        tracks.append(gx + o)
    for i in list(range(rows)) + [rows + 1]:
        f = PL.Frame(w, row_y(i), i % 2 == 1)
        q = 2 * (i % 2)
        y_w, y_r = f.y(MID), sorted((f.y(SL.ROW_BOTTOM), f.y(SL.ROW_TOP)))
        y5w, y5r = f.y(SL.ROW_BOTTOM), f.y(SL.ROW_TOP)
        for x0 in tracks:
            xw, xr = x0 + 128 * q, x0 + 128 * (q + 1)
            w.cut("V3", xw, y_w)
            w.cut("V4", xw, y5w)
            w.m("M4", xw - M4H, min(y_w - V3_END, y5w - V4_END), xw + M4H, max(y_w + V3_END, y5w + V4_END))
            for yl in y_r:
                w.cut("V3", xr, yl)
            w.cut("V4", xr, y5r)
            w.m("M4", xr - M4H, y_r[0] - V4_END, xr + M4H, y_r[1] + V4_END)
        a, b = tracks[0] - V4_END, tracks[-1] + 128 * 3 + V4_END
        for y5 in (y5w, y5r):
            w.m("M5", a, y5 - M5H, b, y5 + M5H)

    # ---- port 1: its column periphery over the rows (the read bitlines on up
    # to it), the channel, the strip. Its write parts are tied off on two
    # lines in the channel: TIE0 (VSS: DIN, the write mux, CK) and TIE1 (VDD:
    # the write strobes, CKB).
    for j in range(cols):
        for xr in (XA + j * P + BL_X, XA + j * P + P - BL_X):
            w.m("M2", xr - M1H, yT, xr + M1H, y1)
    y_pf = ty(db1.bot)  # the periphery's far side
    y_j1 = y_pf + 100  # DOUT: V2 and V3 here
    tie = {"TIE0": y_j1 + 128, "TIE1": y_j1 + 192}
    t1 = tie["TIE1"] + 128
    CTL_COL1 = [f"RSB{k}" for k in range(4)] + ["PREB", "SAE"]
    order1 = ["RBL", None] + [n for n in b1.port_x if n in bus or n in CTL_COL1]
    track1 = {n: t1 + 64 * k for k, n in enumerate(order1) if n}
    y_c1 = max(track1.values()) + 96  # the strip's array side
    yo_1 = y_c1 + b1.top  # the strip's y is yo_1 - y, its x xRBe - x
    y_top = yo_1 - b1.bot  # the macro's top edge
    port1 = {n: xRBe - x for n, x in b1.port_x.items()}
    dest1 = {}
    for net in bus:
        x = busb_x[net]
        w.m("M2", x - M1H, low1[net] - V_END, x + M1H, track1[net] + V_END)
        dest1[net] = x
    # The periphery's lines: each carried right on M3 to an M2 over the replica
    # columns, up to its track. The strip's column select k is the periphery's 3 - k.
    to1 = {"PREB": (y["eg"], PL.EQ_PAD, "PREB"), "SAE": (gy1["track"]["SAE"], 60, "SAE"),
           "CK": (db1.tracks["CK"], 60, "TIE0"), "CKB": (db1.tracks["CKB"], 60, "TIE1")}
    for k in range(4):
        to1[f"WSEL{k}"] = (y["wg"][k], k * P + PL.PAD_X, "TIE0")
        to1[f"RSB{k}"] = (y["rg"][k], k * P + PL.PAD_X, f"RSB{3 - k}")
    free = [x for x in range(xrb + 400, xRB - 200, 64) if all(abs(x - p) >= 96 for p in port1.values())]
    assert len(free) >= len(to1), "no room over the replica columns"
    tie_x = {"TIE0": [], "TIE1": []}
    for (line, (yf, x1, net)), x in zip(sorted(to1.items()), free):
        yt = ty(yf)
        w.cut("V2", x, yt)
        w.m("M3", tx(x1) - V_END, yt - M1H, x + V_END, yt + M1H)
        yn = tie[net] if net in tie else track1[net]
        w.m("M2", x - M1H, yt - V_END, x + M1H, yn + V_END)
        if net in tie:
            w.cut("V2", x, yn)
            tie_x[net].append(x)
        else:
            dest1[net] = x
    x = xrb + RBL1_X  # replica 1's bitline: on up
    assert port1["RBL"] == x or abs(port1["RBL"] - x) >= 64, "port 1's RBL port beside its line"
    w.m("M2", x - M1H, yg - V_END, x + M1H, track1["RBL"] + V_END)
    dest1["RBL"] = x
    for net, yt in track1.items():
        xs = (port1[net], dest1[net])
        w.m("M3", min(xs) - V_END, yt - M1H, max(xs) + V_END, yt + M1H)
        w.m("M2", port1[net] - M1H, yt - V_END, port1[net] + M1H, y_c1 + 10)
        for x in set(xs):
            w.cut("V2", x, yt)
    for k in range(groups):
        for pin, net in (("DIN", "TIE0"), ("WENB", "TIE1")):
            x = tx(k * GW + db1.port_x[pin])
            w.m("M2", x - M1H, y_pf - 10, x + M1H, tie[net] + V_END)
            w.cut("V2", x, tie[net])
            tie_x[net].append(x)
    for x, x4 in pins1:
        w.m("M2", x - M1H, y_pf - 10, x + M1H, y_j1 + V_END)
        w.cut("V2", x, y_j1)
        w.m("M3", min(x, x4) - V3_END, y_j1 - M1H, max(x, x4) + V3_END, y_j1 + M1H)
        w.cut("V3", x4, y_j1)
        w.m("M4", x4 - M4H, y_j1 - V3_END, x4 + M4H, y_top)
    for x, net in straps:  # the tie lines onto the straps
        if net != "VDDA":
            t = "TIE0" if net == "VSS" else "TIE1"
            w.cut("V3", x, tie[t])
            tie_x[t].append(x)
    for t, xs in tie_x.items():
        w.m("M3", min(xs) - V3_END, tie[t] - M1H, max(xs) + V3_END, tie[t] + M1H)

    # ---- the supplies. Driver columns: a VDD, a VDDA and a VSS strap each.
    xd0 = {"VDD": BUSW + (X["np1"] + X["nn0"]) // 2, "VDDA": BUSW + X["m2_vdda"], "VSS": BUSW + X["m2_vss2"]}
    xd1 = {n: xRBe - (x - BUSW) for n, x in xd0.items()}
    for xd in (xd0, xd1):
        for i in range(rows + 2):
            f = PL.Frame(w, row_y(i), i % 2 == 1)
            w.cut("V3", xd["VDD"], f.y(G_LO))
            yv = f.y(G_HI)
            w.cut("V2", xd["VDDA"], yv)
            w.cut("V3", xd["VDDA"], yv)
            w.m("M3", xd["VDDA"] - V3_END, yv - M1H, xd["VDDA"] + V3_END, yv + M1H)
        for i in range(rows + 3):
            w.cut("V3", xd["VSS"], row_y(i))
    # VDDA across the empty row: the cells' lines, the cell's over replica 0, the replicas' gates.
    w.m("M3", xd0["VDDA"], ys - M1H, xd1["VDDA"], ys + M1H)
    for x in [XA + j * P + P // 2 for j in range(cols + 1)] + [xrb + PL.VDD_X]:
        w.cut("V2", x, ys)
    w.m("M2", xrb + PL.VDD_X - M1H, yg - V_END, xrb + PL.VDD_X + M1H, ys + V_END)
    # The groups' straps, bottom edge to top edge.
    for x, net in straps:
        if net == "VDDA":
            w.cut("V3", x, ys)
        else:
            if net == "VSS":
                for i in range(rows + 3):
                    w.cut("V3", x, row_y(i))
            w.cut("V3", x, gy["track"][net])
            w.cut("V3", x, ty(gy1["track"][net]))
    for x, ry, net in b0.power:
        w.cut("V3", BUSW + x, ry + dy0)
    for x, ry, net in b1.power:
        w.cut("V3", xRBe - x, yo_1 - ry)
    mains = [{net: y_cb + d for net, d in MAINS_Y.items()}, {net: y_top - d for net, d in MAINS_Y.items()}]
    assert mains[0]["VDDA"] + MAIN // 2 < y_ct and mains[1]["VDDA"] - MAIN // 2 > y_c1
    for mm in mains:
        for net, yc in mm.items():
            w.m("M5", BUSW, yc - MAIN // 2, xRBe, yc + MAIN // 2)
    for x, net, hw in [(x, n, SH) for x, n in straps] + [(x, n, DH) for xd in (xd0, xd1) for n, x in xd.items()]:
        w.m("M4", x - hw, y_cb, x + hw, y_top)
        for mm in mains:
            PL.via4_array(w, x, mm[net], MAIN // 2, hw)

    # ---- the clock: from each strip's pin up to M4 beside it, M5 to the left
    # edge, M4 up the edge.
    m4_all = m4 + [x for x, _ in straps]
    wide = list(xd0.values()) + list(xd1.values())

    def clock_tap(xc, y3, y5):
        xv = next(x for d in range(0, 4000, 32) for x in (xc + d, xc - d)
                  if all(abs(x - p) >= SH + M4H + MW4 for p in m4_all) and all(abs(x - p) >= DH + M4H + MW4 for p in wide))
        w.cut("V2", xc, y3)
        w.m("M3", min(xc - V_END, xv - V3_END), y3 - M1H, max(xc + V_END, xv + V3_END), y3 + M1H)
        w.cut("V3", xv, y3)
        w.m("M4", xv - M4H, min(y3, y5) - 44, xv + M4H, max(y3, y5) + 44)
        w.cut("V4", xv, y5)
        w.m("M5", CLK_X - 44, y5 - 64, xv + 44, y5 + 64)
        w.cut("V4", CLK_X, y5)

    clock_tap(port["CLK"], y_cb + CLK_TAP, y_cb + CLK_Y)
    clock_tap(port1["CLK"], y_top - CLK_TAP, y_top - CLK_Y)
    w.m("M4", CLK_X - M4H, y_cb + CLK_Y - 44, CLK_X + M4H, y_top - CLK_Y + 44)

    # ---- together.
    files = {}
    for c in (PL.rowdrv(rows + 2), cp, cp1, b0.c, b1.c, w, bit):
        files[c.name] = SL.write(c, c.cell, OUT / f"{c.name}.gds")
    ly = SL.db.Layout()
    for path in files.values():
        ly.read(str(path))
    name = f"ptm22_sram__dual_{rows}x{cols}"
    top = ly.create_cell(name)
    T = SL.db.Trans
    rd = f"ptm22_sram__rowdrv_{rows + 2}"
    insts = [(rd, T(BUSW, Y0)), (rd, T(T.M90, xRBe, Y0)), (cp.name, T(XA, 0)), (cp1.name, T(T.R180, XA + cols * P, y1)),
             (b0.name, T(BUSW, round(dy0))), (b1.name, T(T.R180, xRBe, round(yo_1))), (w.name, T())]
    for nm, t in insts:
        top.insert(SL.db.CellInstArray(ly.cell(nm).cell_index(), t))
    bi = ly.cell(bit.name).cell_index()
    for i in range(rows):
        for j in range(cols):
            top.insert(SL.db.CellInstArray(bi, T(0, Y0) * PL.tile(i, j, XA)))
    box = [0, round(y_cb), W, round(y_top)]
    top.shapes(ly.layer(SL.R.BOUNDARY[1], SL.R.BOUNDARY[2])).insert(SL.db.Box(*box))
    # The pins, for the macro's views.
    pinmap = {"box": box, "signal": {}, "power": {}}
    d0, _ = LG.control_ports(128 if rows > 64 else 64, 0, masks)
    d1, _ = LG.control_ports(128 if rows > 64 else 64, 1, 0)

    def pin_of(n, p):
        if n == "CLK":
            return "CLK"
        m = re.fullmatch(r"([A-Z]+?)(\d+)", n)
        return f"{m.group(1)}{p}_{m.group(2)}" if m else f"{n}{p}"

    for n in d0:
        x = BUSW + b0.pin_x[n]
        pinmap["signal"][pin_of(n, 0)] = {"layer": "M2", "rect": [x - M1H, box[1], x + M1H, box[1] + LG.PIN_LEN], "dir": "input"}
    for n in d1[1:]:
        x = xRBe - b1.pin_x[n]
        pinmap["signal"][pin_of(n, 1)] = {"layer": "M2", "rect": [x - M1H, box[3] - LG.PIN_LEN, x + M1H, box[3]], "dir": "input"}
    for x, x4 in pins0:
        k, n = next((k, n) for k in range(groups) for n in ("DIN", "DOUT") if XA + k * GW + db.port_x[n] == x)
        pinmap["signal"][f"{n}0_{k}"] = {"layer": "M4", "rect": [x4 - M4H, box[1], x4 + M4H, box[1] + 400],
                                        "dir": "input" if n == "DIN" else "output"}
    for k, (_, x) in enumerate(pins1):
        pinmap["signal"][f"DOUT1_{groups - 1 - k}"] = {"layer": "M4", "rect": [x - M4H, box[3] - 400, x + M4H, box[3]], "dir": "output"}
    for net in MAINS_Y:
        pinmap["power"][net] = {"layer": "M5", "rects": [[BUSW, round(mm[net] - MAIN // 2), xRBe, round(mm[net] + MAIN // 2)] for mm in mains]}
    (OUT / f"{name}_pins.json").write_text(json.dumps(pinmap, indent=1) + "\n")
    path = OUT / f"{name}.gds"
    opt = SL.db.SaveLayoutOptions()
    opt.clear_cells()
    opt.add_cell(top.cell_index())
    ly.write(str(path), opt)
    counts, _ = check_drc.drc(path)
    # For LVS: the array and the wiring flattened; the driver column, the
    # column periphery and the strips kept.
    keep = {ly.cell(nm).cell_index() for nm in (rd, cp.name, cp1.name, b0.name, b1.name)}
    for inst in list(top.each_inst()):
        if inst.cell_index not in keep:
            inst.flatten()
    flat = path.with_name(path.stem + "_lvs.gds")
    ly.write(str(flat), opt)
    drc = "DRC did not run" if counts is None else ("clean" if not counts else ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    return path, flat, drc, {"width": b0.width, "width1": b1.width, "box": box, "tracks": (len(track), len(track1))}


def netlist(rows, cols, info):
    """The macro's schematic."""
    g = geometry(rows, cols)
    groups, masks = g["groups"], g["masks"]
    crows = 128 if rows > 64 else 64
    s6 = SL.B.SIZES6
    nl, GL = "ptm22_nfet_lp", PL.GL
    n0, n1 = "ptm22_sram__control0", "ptm22_sram__control1"
    out = [LG.control_netlist(n0, info["width"], crows, 0, masks), LG.control_netlist(n1, info["width1"], crows, 1, 0),
           PL.rowdrv_netlist(rows + 2), PL.colperiph_netlist(cols), PL.colperiph_netlist(cols, False)]
    name = f"ptm22_sram__dual_{rows}x{cols}"
    t = [f".subckt {name}"]
    d0, u0 = LG.control_ports(crows, 0, masks)
    d1, u1 = LG.control_ports(crows, 1, 0)
    t.append(f"XCTL0 {' '.join(d0 + u0)} VDD VSS {n0}")
    t.append(f"XCTL1 CLK {' '.join('X' + n for n in d1[1:] + u1)} VDD VSS {n1}")
    r0 = [f"{a} {b} {wl}" for (a, b), wl in zip(rows0(rows), [f"WL{i}" for i in range(rows)] + ["WLSP", "RWL"])]
    t.append(f"XRD0 {' '.join(r0)} VDD VDDA VSS ptm22_sram__rowdrv_{rows + 2}")
    x1 = [(a if a == "VSS" else "X" + a, b if b == "VSS" else "X" + b) for a, b in rows1(rows)]
    r1 = [f"{a} {b} {wl}" for (a, b), wl in zip(x1, [f"XL{i}" for i in range(rows)] + ["XLSP", "XRWL"])]
    t.append(f"XRD1 {' '.join(r1)} VDD VDDA VSS ptm22_sram__rowdrv_{rows + 2}")
    cp = [f"BL{j} BLB{j}" for j in range(cols)] + [f"DIN{k} DOUT{k}" for k in range(groups)]
    cp += [f"WSEL{k} RSB{k}" for k in range(4)] + ["PREB SAE RBL CK CKB"] + [f"WENB{m}" for m in range(masks)] + ["VDD VSS"]
    t.append(f"XCP0 {' '.join(cp)} {PL.colperiph_name(cols)}")
    # Port 1's, turned: its column j is the array's cols - 1 - j; its group k
    # the array's groups - 1 - k;
    # its select k the strip's 3 - k; its write parts tied off.
    cp = [f"XB{cols - 1 - j} XBB{cols - 1 - j}" for j in range(cols)] + [f"VSS DOUT1_{groups - 1 - k}" for k in range(groups)]
    cp += [f"VSS XRSB{3 - k}" for k in range(4)] + ["XPREB XSAE VSS VDD"] + ["VDD"] * masks + ["VDD VSS"]
    t.append(f"XCP1 {' '.join(cp)} {PL.colperiph_name(cols, False)}")
    # The cells, the replica word line's row, the replica columns.
    cell = SL.B.netlist_10t().splitlines()[1:-1]

    def cells(tag, ren):
        for line in cell:
            f = line.split()
            t.append(" ".join([f"{f[0]}_{tag}"] + [ren.get(x, f"{x}_{tag}") for x in f[1:5]] + f[5:]))

    for i in range(rows):
        for j in range(cols):
            cells(f"{i}_{j}", {"WBL": f"BL{j}", "WBLB": f"BLB{j}", "WWL": f"WL{i}", "RBL": f"XB{j}", "RBLB": f"XBB{j}",
                               "RWL": f"XL{i}", "RWL2": f"XL{i}", "VDD": "VDDA", "VSS": "VSS"})
    for j in range(cols + 1):
        cells(f"t{j}", {"WBL": f"DBL{j}", "WBLB": f"DBLB{j}", "WWL": "RWL", "RBL": f"DXB{j}", "RBLB": f"DXBB{j}",
                        "RWL": "XRWL", "RWL2": "XRWL", "VDD": "VDDA", "VSS": "VSS"})
    for i in range(rows):
        for tag, on, bl, wl, sz in (("R", i >= rows - K0, "RBL", "RWL", s6), ("X", i < K1, "XRBL", "XRWL", S1)):
            t += [f"M{tag}P{i} {bl} {wl if on else 'VSS'} {tag}Q{i} VSS {nl} w={sz['pg']}n l={sz['lpg']}n",
                  f"M{tag}D{i} {tag}Q{i} VDDA VSS VSS {nl} w={sz['pd']}n l={GL}n"]
    t.append(f".ends {name}")
    return "\n".join(out + ["\n".join(t)])


def check(rows, cols, wrong=True):
    """wrong: also try three wrong schematics, which LVS must refuse."""
    path, flat, drc, info = layout(rows, cols)
    nl = netlist(rows, cols, info)
    lvs = SL.lvs(flat, nl)
    # The database of this run, kept for sram_dual_pex.py: the wrong
    # schematics tried below write over the one LVS leaves.
    report = flat.with_suffix(".lvsdb")
    if report.exists():
        shutil.copyfile(report, flat.with_name(path.stem + "_match.lvsdb"))
    tests = {}
    for what, old, new in (("port 0's row 0 on PA1", "XRD0 PA0 PB0 WL0 ", "XRD0 PA1 PB0 WL0 "),
                           ("port 1's row 0 on PA1", "XRD1 XPA0 XPB0 XL0 ", "XRD1 XPA1 XPB0 XL0 "),
                           ("port 1's first column's bitlines swapped", f"XCP1 XB{cols - 1} XBB{cols - 1} ", f"XCP1 XBB{cols - 1} XB{cols - 1} ")):
        if not wrong or nl.count(old) != 1:
            tests[what] = "not tried"
            continue
        tests[what] = SL.lvs(flat, nl.replace(old, new)).split(" ")[0]
    b = info["box"]
    ok = drc == "clean" and lvs == "match" and all(v == ("mismatch" if wrong else "not tried") for v in tests.values())
    print(f"{path.stem}  {b[2] - b[0]} x {b[3] - b[1]} nm, channels {info['tracks']} tracks   DRC: {drc}   LVS: {lvs}   "
          + "; ".join(f"{k}: {v}" for k, v in tests.items()), flush=True)
    return ok


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--once"]
    r, c = (int(a) for a in (args[:2] or ["128", "128"]))
    sys.exit(0 if check(r, c, "--once" not in sys.argv) else 1)
