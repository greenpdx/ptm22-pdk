"""ptm22's SRAM periphery drawn from the rules, pitch-matched to the bitcells.

    python3 tools/sram_periph_layout.py

Writes build/sram/<block>/<block>.gds and says what DRC and LVS found for
each block; exits 1 if any is not clean.

Blocks so far:

rowdrv: the row decoder's last stage and the word-line driver, one per row,
on the array's row pitch (two gate rows, 256 nm), mirrored row to row as the
array is. Left to right:

    A/B pads | NAND2 PMOS (VDD well) | NAND2 NMOS | driver PMOS (LP, VDDA
    well) | driver NMOS cascode | (the array)

Gates run across in poly, as in the bitcell. The PMOS columns share their
source contacts with the rows above and below (the rails on the row's
edges); the NMOS stacks are each row's own, with the series node between
their two gates uncontacted. The NAND2's output (DEC) reaches the driver on
M1; the driver's output is the word line, up to M3 through the row's middle,
where the array's word line runs. The cascode's top gate is tied to VDD.

Supplies run up M2 (VDD twice, VDDA, VSS twice) and are strapped across each
row on M3: VSS on the row's edges (shared, and on into the array's VSS), VDD
a track above. The wells are tied in the end caps, top and bottom of the
column, as are p+ substrate taps under the NMOS.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_drc  # noqa: E402
import sram_layout as SL  # noqa: E402
import sram_periph as SP  # noqa: E402

ROOT = SL.ROOT
OUT = SL.OUT
H = SL.H
HC, CE, HP = SL.HC, SL.CE, SL.HP
CONT = SL.CONT
GL = 22  # gate length
M1H = SL.MW["M1"] // 2
V_END = SL.CUT["V1"][0] // 2 + SL.CUT["V1"][2]  # metal past a via's centre, along
C_END = HC + SL.CUT["CONT"][2]  # M1 past a contact's centre, along
DIFF_OVER = SL.DIFF_OVER
IMP_ENC = SL.IMP_ENC
WELL_ENC = SL.WELL_ENC

# Shared-edge columns: contacts on the edges and the middle, gates between.
G_LO, G_HI, MID = H // 4, 3 * H // 4, H // 2
# Private stacks: contact, gate, gate, contact, inside the row.
ST_LO = 35  # diffusion from here to H - ST_LO; 70 to the next row's
ST_C1 = ST_LO + CE + HC  # 54
ST_G1 = ST_C1 + HC + 18 + GL // 2  # 97
ST_G2 = ST_G1 + GL + 40  # 159
ST_C2 = H - ST_C1  # 202
assert ST_G2 + GL // 2 + 18 + HC == ST_C2


def contacts_x(x0, x1):
    """Contact centres on a diffusion from x0 to x1, at the contact pitch,
    centred."""
    pitch = CONT + SL.RULE["CO.2"]
    n = (x1 - x0 - 2 * CE - CONT) // pitch + 1
    span = (n - 1) * pitch
    start = (x0 + x1) // 2 - span // 2
    return [start + i * pitch for i in range(n)]


class Frame:
    """Draws into a cell with a row's transform: y0 and mirrored or not."""

    def __init__(self, c, y0=0, mirror=False):
        self.c, self.y0, self.mirror = c, y0, mirror

    def y(self, y):
        return self.y0 + (H - y if self.mirror else y)

    def box(self, layer, x0, y0, x1, y1):
        self.c.box(layer, x0, self.y(y0), x1, self.y(y1))

    def m(self, metal, x0, y0, x1, y1):
        self.c.m(metal, x0, self.y(y0), x1, self.y(y1))

    def contact(self, x, y):
        self.c.contact(x, self.y(y))

    def cut(self, name, x, y):
        self.c.cut(name, x, self.y(y))

    def label(self, text, x, y):
        self.c.label(text, x, self.y(y))

    def poly_pad(self, x, y):
        self.c.poly_pad(x, self.y(y))

    def hline(self, metal, x0, x1, y):
        self.m(metal, x0, y - M1H, x1, y + M1H)

    def vline(self, metal, x, y0, y1):
        self.m(metal, x - M1H, y0, x + M1H, y1)

    def contact_row(self, x0, x1, y):
        """Contacts across a diffusion from x0 to x1 at y, and M1 over them."""
        xs = contacts_x(x0, x1)
        for x in xs:
            self.contact(x, y)
        self.hline("M1", xs[0] - C_END, xs[-1] + C_END, y)
        return xs


# The row driver's columns (x, nm).
W = {"nand_p": SP.P.get("dec_p", 540), "nand_n": SP.P.get("dec_n", 540),
     "drv_p": SP.P["wl_p_lp"] // 2, "drv_n": SP.P["wl_n_cas"]}
WELL_GAP = SL.N_TO_WELL + WELL_ENC  # PMOS to NMOS diffusion across a well edge
X = {}
X["pad"] = 40  # the A and B gate contacts
X["np0"] = X["pad"] + HP + SL.POLY_DIFF + 1  # NAND PMOS
X["np1"] = X["np0"] + W["nand_p"]
X["jog"] = X["np1"] + WELL_GAP // 2  # the NAND's gates step from the PMOS rows to the stack's
X["nn0"] = X["np1"] + WELL_GAP  # NAND NMOS
X["nn1"] = X["nn0"] + W["nand_n"]
X["dec"] = X["nn1"] + SL.END_CAP + SL.POLY_SPACE + HP  # the driver's input contact
X["dp0"] = X["nn1"] + WELL_GAP  # driver PMOS
X["dp1"] = X["dp0"] + W["drv_p"]
X["dj"] = X["dp1"] + 50  # the driver's gate steps down to the stack's
X["dn0"] = X["dp1"] + WELL_GAP  # driver NMOS
X["dn1"] = X["dn0"] + W["drv_n"]
X["wl"] = X["dn1"] - CE - HC  # the word line's step up to M3
X["vdd_g"] = X["dn1"] + SL.END_CAP + SL.POLY_SPACE + HP  # the cascode gate's contact
# The array starts here: its word line's poly contact is centred on its edge.
X["cell"] = X["vdd_g"] + 2 * HP + SL.POLY_SPACE + 1
# M2 supplies.
X["m2_vdd"] = X["np0"] + 83
X["m2_vss"] = (X["nn0"] + X["nn1"]) // 2
X["m2_vdda"] = (X["dp0"] + X["dp1"]) // 2
X["m2_vss2"] = (X["dn0"] + X["dn1"]) // 2
X["m2_vdd2"] = X["vdd_g"]
WELLS = [(X["np0"] - WELL_ENC, X["np1"] + WELL_ENC), (X["dp0"] - WELL_ENC, X["dp1"] + WELL_ENC)]
assert X["dec"] + HP + SL.POLY_DIFF <= X["dp0"]
assert X["dj"] + GL // 2 + SL.POLY_SPACE <= X["dn0"] - SL.END_CAP


def row(f, i):
    """One row of the decoder's last stage and the word-line driver."""
    y_imp0, y_imp1 = -DIFF_OVER - IMP_ENC, H + DIFF_OVER + IMP_ENC
    y_w0, y_w1 = -DIFF_OVER - WELL_ENC, H + DIFF_OVER + WELL_ENC
    for x0, x1 in WELLS:
        f.box("NWELL", x0, y_w0, x1, y_w1)
        f.box("PIMP", x0, y_imp0, x1, y_imp1)
    f.box("NIMP", WELLS[0][1], y_imp0, WELLS[1][0], y_imp1)
    f.box("NIMP", WELLS[1][1], y_imp0, X["cell"], y_imp1)
    f.box("LPDEV", X["dp0"] - 40, -SL.LP_OVER, X["dp1"] + 40, H + SL.LP_OVER)

    # Diffusion: the PMOS columns on the shared edges, the NMOS stacks inside.
    for a, b in (("np0", "np1"), ("dp0", "dp1")):
        f.box("DIFF", X[a], -DIFF_OVER, X[b], H + DIFF_OVER)
    for a, b in (("nn0", "nn1"), ("dn0", "dn1")):
        f.box("DIFF", X[a], ST_LO, X[b], H - ST_LO)

    def poly_h(x0, x1, y):
        f.box("POLY", x0, y - GL / 2, x1, y + GL / 2)

    def poly_v(x, y0, y1):
        f.box("POLY", x - GL / 2, y0 - GL / 2, x + GL / 2, y1 + GL / 2)

    # NAND2: A on the PMOS's lower gate and the stack's lower (VSS side), B
    # on the upper ones; each steps between the rows in the well gap.
    for g_p, g_n in ((G_LO, ST_G1), (G_HI, ST_G2)):
        f.poly_pad(X["pad"], g_p)
        poly_h(X["pad"], X["jog"], g_p)
        poly_v(X["jog"], min(g_p, g_n), max(g_p, g_n))
        poly_h(X["jog"], X["nn1"] + SL.END_CAP, g_n)
    # Driver: DEC on both PMOS gates and the stack's lower gate, VDD on its upper.
    # The input: a bar as wide as its contact's pad, so no notch.
    f.box("POLY", X["dec"] - HP, G_LO - GL / 2, X["dec"] + HP, G_HI + GL / 2)
    f.poly_pad(X["dec"], MID)
    for g in (G_LO, G_HI):
        poly_h(X["dec"], X["dj"], g)
    poly_v(X["dj"], G_LO, G_HI)
    poly_h(X["dj"], X["dn1"] + SL.END_CAP, ST_G1)
    poly_h(X["dn0"] - SL.END_CAP, X["vdd_g"], ST_G2)
    f.poly_pad(X["vdd_g"], ST_G2)

    # Contacts and M1.
    for y in (0, H):
        f.contact_row(X["np0"], X["np1"], y)  # VDD
        f.contact_row(X["dp0"], X["dp1"], y)  # VDDA
    dec_p = f.contact_row(X["np0"], X["np1"], MID)
    f.contact_row(X["nn0"], X["nn1"], ST_C1)  # VSS
    dec_n = f.contact_row(X["nn0"], X["nn1"], ST_C2)
    wl_p = f.contact_row(X["dp0"], X["dp1"], MID)
    f.contact_row(X["dn0"], X["dn1"], ST_C1)  # VSS
    wl_n = f.contact_row(X["dn0"], X["dn1"], ST_C2)
    # A and B: M1 pads on their contacts.
    for g in (G_LO, G_HI):
        f.hline("M1", X["pad"] - C_END, X["pad"] + C_END, g)
    # DEC: the PMOS's middle, across the stack, a step up to its output
    # contacts, on to the driver's input.
    f.hline("M1", dec_p[0] - C_END, X["dec"], MID)
    f.vline("M1", dec_n[-1], MID - M1H, ST_C2 + M1H)
    f.vline("M1", X["dec"], MID - C_END, MID + C_END)
    # WL: the PMOS's middle, across the stack, a step up to its output
    # contacts; up to M3 there.
    f.hline("M1", wl_p[0] - C_END, wl_n[-1] + M1H, MID)
    f.vline("M1", wl_n[-1], MID - M1H, ST_C2 + M1H)
    f.cut("V1", wl_n[-1], MID)
    f.vline("M2", wl_n[-1], MID - V_END, MID + V_END)
    f.cut("V2", wl_n[-1], MID)
    f.hline("M3", wl_n[-1] - V_END, X["cell"] + V_END, MID)
    # The cascode's gate: up to the VDD M2.
    f.vline("M1", X["vdd_g"], ST_G2 - C_END, ST_G2 + C_END)
    f.cut("V1", X["vdd_g"], ST_G2)

    # M2 supplies, M3 straps.
    for x in (X["m2_vdd"], X["m2_vss"], X["m2_vdda"], X["m2_vss2"], X["m2_vdd2"]):
        f.vline("M2", x, -V_END, H + V_END)
    for y in (0, H):
        f.cut("V1", X["m2_vdd"], y)
        f.cut("V1", X["m2_vdda"], y)
        f.hline("M3", 0, X["cell"] + V_END, y)  # VSS
        f.cut("V2", X["m2_vss"], y)
        f.cut("V2", X["m2_vss2"], y)
    f.cut("V1", X["m2_vss"], ST_C1)
    f.cut("V1", X["m2_vss2"], ST_C1)
    f.hline("M3", X["m2_vdd"] - V_END, X["m2_vdd2"] + V_END, G_LO)  # VDD
    f.cut("V2", X["m2_vdd"], G_LO)
    f.cut("V2", X["m2_vdd2"], G_LO)

    f.label(f"A{i}", X["pad"], G_LO)
    f.label(f"B{i}", X["pad"], G_HI)
    f.label(f"WL{i}", wl_p[0], MID)


TAP_Y0, TAP_Y1 = -DIFF_OVER - 60 - 50, -DIFF_OVER - 60  # tap diffusion, below a column's edge


def cap(f):
    """The column's end: n+ taps in the wells, p+ taps under the NMOS, each
    on M1 and up to its M2 supply. Drawn below y = 0 of the frame."""
    yt = (TAP_Y0 + TAP_Y1) // 2
    taps = [("n", "np0", "np1", "m2_vdd"), ("p", "nn0", "nn1", "m2_vss"),
            ("n", "dp0", "dp1", "m2_vdda"), ("p", "dn0", "dn1", "m2_vss2")]
    for kind, a, b, m2 in taps:
        x0, x1 = X[a], X[b]
        f.box("DIFF", x0, TAP_Y0, x1, TAP_Y1)
        f.box("NIMP" if kind == "n" else "PIMP", x0 - IMP_ENC, TAP_Y0 - IMP_ENC, x1 + IMP_ENC, TAP_Y1 + IMP_ENC)
        f.contact_row(x0, x1, yt)
        f.cut("V1", X[m2], yt)
        f.vline("M2", X[m2], yt - V_END, 0)
    for x0, x1 in WELLS:
        f.box("NWELL", x0, TAP_Y0 - WELL_ENC, x1, 0)


def rowdrv(n):
    c = SL.Cell(f"ptm22_sram__rowdrv_{n}")
    for i in range(n):
        row(Frame(c, i * H, i % 2 == 1), i)
    cap(Frame(c, 0, False))
    top = Frame(c, n * H - H, True)  # y -> n*H - y: below 0 is above the top
    cap(top)
    f0 = Frame(c)
    f0.label("VDD", X["m2_vdd"], 0)
    f0.label("VDDA", X["m2_vdda"], 0)
    f0.label("VSS", X["nn0"] + 30, ST_C1)
    c.box(SL.R.BOUNDARY[1], 0, 0, X["cell"], n * H, SL.R.BOUNDARY[2])
    return c


def rowdrv_netlist(n):
    def m(name, d, g, s, b, model, w):
        return f"{name} {d} {g} {s} {b} {model} w={w}n l={GL}n"

    pins = " ".join([f"A{i} B{i} WL{i}" for i in range(n)])
    lines = [f".subckt ptm22_sram__rowdrv_{n} {pins} VDD VDDA VSS"]
    for i in range(n):
        lines += [
            m(f"MNPA{i}", f"DEC{i}", f"A{i}", "VDD", "VDD", "ptm22_pfet", W["nand_p"]),
            m(f"MNPB{i}", f"DEC{i}", f"B{i}", "VDD", "VDD", "ptm22_pfet", W["nand_p"]),
            m(f"MNNA{i}", f"S{i}", f"A{i}", "VSS", "VSS", "ptm22_nfet", W["nand_n"]),
            m(f"MNNB{i}", f"DEC{i}", f"B{i}", f"S{i}", "VSS", "ptm22_nfet", W["nand_n"]),
            m(f"MWP{i}", f"WL{i}", f"DEC{i}", "VDDA", "VDDA", "ptm22_pfet_lp", 2 * W["drv_p"]),
            m(f"MWT{i}", f"WL{i}", "VDD", f"C{i}", "VSS", "ptm22_nfet", W["drv_n"]),
            m(f"MWB{i}", f"C{i}", f"DEC{i}", "VSS", "VSS", "ptm22_nfet", W["drv_n"]),
        ]
    lines.append(f".ends ptm22_sram__rowdrv_{n}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Column bands: under the array, the full width of it, gates across in poly.
#
#   write mux (NMOS, gate WSEL<k>)     <- the array's bottom edge
#   precharge (PMOS, PREB)  \
#   equalize  (PMOS, PREB)   } one n-well, on VDD
#   read mux  (PMOS, RSB<k>)/
#
# Column j is mux slot k = j % 4 of group j // 4. The mux bands have four
# gate rows, one per slot, each across the whole width; a column's two
# transistors (BL, BLB) sit on its slot's row. Each gate row is contacted
# once per group, between the column's two islands, and strapped on M3.
# The muxes' far sides (WD/WDB, MO/MOB) join across the group on M3, below
# their band. Columns alternate mirrored, as the array's do.

# The two-port macro (SRAM_DUAL=1 in the environment): the 10T cell's pitch.
# Its read bitlines are where the periphery looks for a column's bitlines
# (BL_X from each edge), so the second port's periphery, over the array,
# takes them as they come; the first port's, under it, gets the core's
# bitlines across the macro's adapter row.
DUAL = os.environ.get("SRAM_DUAL") == "1"
CW = SL.cell10t()[1] if DUAL else SL.width_of(SL.B.SIZES6)  # column pitch: 850, or 1398
BL_X = SL.X_NMOS + min(SL.B.SIZES6["pd"], SL.B.SIZES6["pg"]) // 2  # BL's M2 in the cell; BLB at CW - BL_X
ISL = 30  # an island's edge from the column's: 60 to the mirrored neighbour's
PAD_X = CW // 2  # gate contacts, between a column's islands
STUB = {"L": 250, "R": CW - 250}  # the muxes' far side, up M2 to the group's M3
CWD = {"wmux": 350, "pre": SP.P["pre"] // 2, "eq": SP.P["eq"], "rmux": SP.P["rmux"]}
assert ISL + CWD["wmux"] + SL.POLY_DIFF + HP <= PAD_X


class Col:
    """A column's frame: x mirrored in odd columns."""

    def __init__(self, c, j):
        self.c, self.j = c, j
        self.x0 = j * CW

    def x(self, x):
        return self.x0 + (CW - x if self.j % 2 else x)

    def box(self, layer, x0, y0, x1, y1):
        self.c.box(layer, self.x(x0), y0, self.x(x1), y1)

    def contact_row(self, x0, x1, y):
        a, b = sorted((self.x(x0), self.x(x1)))
        xs = contacts_x(a, b)
        for x in xs:
            self.c.contact(x, y)
        self.c.m("M1", xs[0] - C_END, y - M1H, xs[-1] + C_END, y + M1H)
        return xs

    def cut(self, name, x, y):
        self.c.cut(name, self.x(x), y)

    def vline(self, metal, x, y0, y1):
        self.c.m(metal, self.x(x) - M1H, y0, self.x(x) + M1H, y1)

    def hline(self, metal, x0, x1, y):
        self.c.m(metal, self.x(x0), y - M1H, self.x(x1), y + M1H)

    def label(self, text, x, y):
        self.c.label(text, self.x(x), y)


def island(f, side, w, y_top, y_bot, nets):
    """A diffusion island on a column's side, from contact row y_top down to
    y_bot; nets: its contact rows' nets, top first (gates between)."""
    x0, x1 = (ISL, ISL + w) if side == "L" else (CW - ISL - w, CW - ISL)
    f.box("DIFF", x0, y_bot - DIFF_OVER, x1, y_top + DIFF_OVER)
    rows = [y_top - k * CPP for k in range(len(nets))]
    assert rows[-1] == y_bot
    return x0, x1, rows


CPP = SL.CPP


def col_y():
    """The bands' rows (y, nm; the array's bottom edge at 0)."""
    y = {}
    # Write mux: NMOS, its top 80 below the array's n-wells (to -99).
    y["w"] = [-99 - SL.N_TO_WELL - DIFF_OVER - CPP * k for k in range(5)]  # contact rows
    y["wg"] = [y["w"][k] - CPP // 2 for k in range(4)]
    y["wd"] = y["w"][4] - CPP // 2  # M3 WD, WDB a track below
    y["wdb"] = y["w"][4] - CPP
    # Precharge: PMOS, across the n-well's edge from the write mux.
    p0 = y["w"][4] - DIFF_OVER - WELL_GAP - DIFF_OVER
    y["p"] = [p0, p0 - CPP, p0 - 2 * CPP]
    y["pg"] = [p0 - CPP // 2, p0 - 3 * CPP // 2]
    # Equalize: its own island, a diffusion space below.
    e0 = y["p"][2] - 2 * DIFF_OVER - SL.DIFF_SPACE
    y["e"] = [e0, e0 - CPP]
    y["eg"] = e0 - CPP // 2
    r0 = y["e"][1] - 2 * DIFF_OVER - SL.DIFF_SPACE
    y["r"] = [r0 - CPP * k for k in range(5)]
    y["rg"] = [y["r"][k] - CPP // 2 for k in range(4)]
    y["mo"] = y["r"][4] - CPP // 2
    y["mob"] = y["r"][4] - CPP
    return y


EQ_PAD = 180  # the equalizer's gate contact, beside BL's M2


def colbands(n, name=None, replica=False):
    """n columns' bands (n a multiple of 4); with the replica column's
    precharge, column n, if replica."""
    c = SL.Cell(name or f"ptm22_sram__colbands_{n}")
    y = col_y()
    width = n * CW
    groups = n // 4
    # Gate rows across the whole width; the precharge's on over the replica column.
    for g in y["wg"] + [y["eg"]] + y["rg"]:
        c.box("POLY", 0, g - GL / 2, width, g + GL / 2)
    for g in y["pg"]:
        c.box("POLY", 0, g - GL / 2, width + (CW if replica else 0), g + GL / 2)
    if replica:  # its precharge: one island, two fingers, under RBL
        f = Col(c, n)
        x0, x1, rows = island(f, "L", CWD["pre"], y["p"][0], y["p"][2], [1, 2, 3])
        for r in (rows[0], rows[2]):
            for x in contacts_x(*sorted((f.x(x0), f.x(x1)))):
                c.contact(x, r)
        f.contact_row(x0, x1, rows[1])
        f.cut("V1", RBL_X, rows[1])
        f.label("RBL", RBL_X, rows[1])
        width += CW
    # Implants, well, its tap.
    w_top = y["p"][0] + DIFF_OVER + WELL_ENC
    w_bot = y["r"][4] - DIFF_OVER - WELL_ENC
    c.box("NIMP", -20, y["w"][4] - DIFF_OVER - IMP_ENC, width + 20, y["w"][0] + DIFF_OVER + IMP_ENC)
    c.box("NWELL", -350, w_bot, width + 50, w_top)
    c.box("PIMP", -20, w_bot, width + 20, w_top)
    c.box("NIMP", -270, w_bot + WELL_ENC - IMP_ENC, -20, w_top - WELL_ENC + IMP_ENC)
    c.box("DIFF", -250, w_bot + WELL_ENC, -50, w_top - WELL_ENC)
    for yy in (y["p"][0], y["p"][2]):
        xs = contacts_x(-250, -50)
        for x in xs:
            c.contact(x, yy)
        c.m("M1", xs[0] - C_END, yy - M1H, width, yy + M1H)  # VDD, across

    for j in range(n):
        f = Col(c, j)
        k, grp = j % 4, j // 4
        # BL, BLB on M2: from the array down to the read mux.
        for side, x in (("L", BL_X), ("R", CW - BL_X)):
            f.vline("M2", x, y["r"][k] - V_END, 0)
        # Write mux: slot k's row; top BL/BLB, bottom WD/WDB.
        for side, bx in (("L", BL_X), ("R", CW - BL_X)):
            x0, x1, rows = island(f, side, CWD["wmux"], y["w"][k], y["w"][k + 1], [1, 2])
            f.contact_row(x0, x1, rows[0])
            f.contact_row(x0, x1, rows[1])
            f.cut("V1", bx, rows[0])
            f.cut("V1", STUB[side], rows[1])
            f.vline("M2", STUB[side], y["wd" if side == "L" else "wdb"] - V_END, rows[1] + V_END)
            f.cut("V2", STUB[side], y["wd" if side == "L" else "wdb"])
        # Precharge: VDD, BL, VDD (two fingers).
        for side, bx in (("L", BL_X), ("R", CW - BL_X)):
            x0, x1, rows = island(f, side, CWD["pre"], y["p"][0], y["p"][2], [1, 2, 3])
            for r in (rows[0], rows[2]):  # under the VDD rails
                for x in contacts_x(*sorted((f.x(x0), f.x(x1)))):
                    c.contact(x, r)
            f.contact_row(x0, x1, rows[1])
            f.cut("V1", bx, rows[1])
        if k:  # the two VDD rails joined on M2 between the islands (slot 0 has PREB's M2 there)
            for r in (y["p"][0], y["p"][2]):
                f.cut("V1", PAD_X, r)
            f.vline("M2", PAD_X, y["p"][2] - V_END, y["p"][0] + V_END)
        # Equalize: BL above, BLB below, centred.
        e0x = (CW - CWD["eq"]) // 2
        f.box("DIFF", e0x, y["e"][1] - DIFF_OVER, e0x + CWD["eq"], y["e"][0] + DIFF_OVER)
        f.contact_row(e0x, e0x + CWD["eq"], y["e"][0])
        f.contact_row(e0x, e0x + CWD["eq"], y["e"][1])
        f.hline("M1", BL_X - C_END, e0x + CWD["eq"] // 2, y["e"][0])
        f.cut("V1", BL_X, y["e"][0])
        f.hline("M1", e0x + CWD["eq"] // 2, CW - BL_X + C_END, y["e"][1])
        f.cut("V1", CW - BL_X, y["e"][1])
        # Read mux: slot k's row; top BL/BLB, bottom MO/MOB.
        for side, bx in (("L", BL_X), ("R", CW - BL_X)):
            x0, x1, rows = island(f, side, CWD["rmux"], y["r"][k], y["r"][k + 1], [1, 2])
            f.contact_row(x0, x1, rows[0])
            f.contact_row(x0, x1, rows[1])
            f.cut("V1", bx, rows[0])
            f.cut("V1", STUB[side], rows[1])
            f.vline("M2", STUB[side], y["mo" if side == "L" else "mob"] - V_END, rows[1] + V_END)
            f.cut("V2", STUB[side], y["mo" if side == "L" else "mob"])
        f.label(f"BL{j}", BL_X, y["w"][k])
        f.label(f"BLB{j}", CW - BL_X, y["w"][k])
        if k == 0:
            f.label(f"WD{grp}", STUB["L"], y["w"][k + 1])
            f.label(f"WDB{grp}", STUB["R"], y["w"][k + 1])
            f.label(f"MO{grp}", STUB["L"], y["r"][k + 1])
            f.label(f"MOB{grp}", STUB["R"], y["r"][k + 1])
        # Gate contacts: in slot k's column, its two mux rows; in slot 0's,
        # the precharge's three.
        pads = [(PAD_X, y["wg"][k]), (PAD_X, y["rg"][k])]
        if k == 0:
            pads += [(PAD_X, y["pg"][0]), (PAD_X, y["pg"][1]), (EQ_PAD, y["eg"])]
        for px, py in pads:
            c.poly_pad(f.x(px), py)
            f.hline("M1", px - C_END, px + C_END, py)
            f.cut("V1", px, py)
            f.vline("M2", px, py - V_END, py + V_END)
        if k == 0:
            f.vline("M2", PAD_X, y["eg"] - V_END, y["pg"][0] + V_END)
            for px in (PAD_X, EQ_PAD):
                f.cut("V2", px, y["eg"])
            f.hline("M3", EQ_PAD - V_END, PAD_X + V_END, y["eg"])
            f.label("PREB", PAD_X, y["pg"][0])
        for name, gy in ((f"WSEL{k}", y["wg"][k]), (f"RSB{k}", y["rg"][k])):
            f.cut("V2", PAD_X, gy)
            if grp == 0:
                f.label(name, PAD_X, gy)
    # M3: each gate row's strap across its contacts, each group's far-side lines.
    for k in range(4):
        for gy in (y["wg"][k], y["rg"][k]):
            xs = [Col(c, 4 * g + k).x(PAD_X) for g in range(groups)]
            c.m("M3", min(xs) - V_END, gy - M1H, max(xs) + V_END, gy + M1H)
    xs = [Col(c, 4 * g).x(EQ_PAD) for g in range(groups)] + [Col(c, 4 * g).x(PAD_X) for g in range(groups)]
    c.m("M3", min(xs) - V_END, y["eg"] - M1H, max(xs) + V_END, y["eg"] + M1H)
    for g in range(groups):
        for side, names in (("L", ("wd", "mo")), ("R", ("wdb", "mob"))):
            xs = [Col(c, 4 * g + k).x(STUB[side]) for k in range(4)]
            for nm in names:
                c.m("M3", min(xs) - V_END, y[nm] - M1H, max(xs) + V_END, y[nm] + M1H)
    c.label("VDD", -100, y["p"][0])
    c.box(SL.R.BOUNDARY[1], 0, y["r"][4] - CPP - 2 * DIFF_OVER, width, 0, SL.R.BOUNDARY[2])
    return c


def colbands_netlist(n):
    def m(name, d, g, s, b, model, w):
        return f"{name} {d} {g} {s} {b} {model} w={w}n l={GL}n"

    groups = n // 4
    pins = [f"BL{j} BLB{j}" for j in range(n)] + [f"WD{g} WDB{g} MO{g} MOB{g}" for g in range(groups)]
    pins += [f"WSEL{k} RSB{k}" for k in range(4)] + ["PREB VDD VSS"]
    lines = [f".subckt ptm22_sram__colbands_{n} {' '.join(pins)}"]
    for j in range(n):
        k, g = j % 4, j // 4
        lines += [
            m(f"MWL{j}", f"BL{j}", f"WSEL{k}", f"WD{g}", "VSS", "ptm22_nfet", CWD["wmux"]),
            m(f"MWR{j}", f"BLB{j}", f"WSEL{k}", f"WDB{g}", "VSS", "ptm22_nfet", CWD["wmux"]),
            m(f"MPL{j}", f"BL{j}", "PREB", "VDD", "VDD", "ptm22_pfet", 2 * CWD["pre"]),
            m(f"MPR{j}", f"BLB{j}", "PREB", "VDD", "VDD", "ptm22_pfet", 2 * CWD["pre"]),
            m(f"MPE{j}", f"BL{j}", "PREB", f"BLB{j}", "VDD", "ptm22_pfet", CWD["eq"]),
            m(f"MRL{j}", f"BL{j}", f"RSB{k}", f"MO{g}", "VDD", "ptm22_pfet", CWD["rmux"]),
            m(f"MRR{j}", f"BLB{j}", f"RSB{k}", f"MOB{g}", "VDD", "ptm22_pfet", CWD["rmux"]),
        ]
    lines.append(f".ends ptm22_sram__colbands_{n}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# The group block: under each group of four columns (3400 nm), the sense
# amp, its isolation, the data-out inverters and the write drivers.
#
#   PMOS row (the bands' n-well, on down):  MIS MSP | MSPB MISB | MOP | MOPB
#   NMOS row:                               MST  MSN | MSNB      | MON | MONB
#   write row:                              MWD        MWDB
#
# Each of the latch's halves, and each output inverter, is a PMOS over an
# NMOS with one gate between them (a poly line down the well's edge, its
# contact in the gap); its output a short M1 line from one to the other.
# MIS and MST share SAE the same way. Contacts on a row's islands that are
# one net are one M1 line: SA under MIS and MSP, SAB under MSPB and MISB,
# TAIL under MST, MSN and MSNB, VDD and VSS likewise. Everything else goes
# down M2 to its M3 track under the block (SA, SAB, SAE, VDD, VSS, the write
# gates WG/WGB, and DOUTN/DOUTP out). MO and MOB go up M2 to the bands' M3
# lines; WD and WDB come down M2 from theirs, straight onto the drivers.

GW = 4 * CW  # a group's width
# Device x spans (group-local) and gate verticals; see the module's notes.
GV = 900  # the left latch half's gate (SAB)
GD = {
    "MIS": (GV - 351, 270), "MSP": (GV + 41, 135), "MSPB": (GV + 722 - 176, 135), "MISB": (GV + 722 + 81, 270),
    "MOP": (2131, 270), "MOPB": (2531, 270),
    "MST": (GV - 621, 540), "MSN": (GV + 41, 270), "MSNB": (GV + 722 - 311, 270),
    "MON": (2131, 180), "MONB": (2531, 180),
    "MWD": (200, 360), "MWDB": (1200, 360),
}
GVERT = {"SAE": 238, "SAB": GV, "SA": GV + 722, "SA2": 2090, "SAB2": 2490}
# Where WD/WDB come down from the write band: clear of the bands' M2 in their
# columns (at the wider pitch, the edge between two columns is, and is over MWDB).
DROP = {"WD": 337, "WDB": CW if DUAL else CW + CW - 337}
UP = {"MO": 760, "MOB": 1760}  # where MO/MOB go up to the bands' lines
TRACKS = ["SAE", "SA", "SAB", "VDD", "VSS", "WG", "WGB", "DOUTN", "DOUTP"]
NTAP = (GW - 537, GW - 137) if DUAL else (2900, 3300)  # the well's tap: under the bands' VDD line down (GW - 337)


def group_y(yp):
    y = {"p": yp, "pg": yp - CPP // 2, "pb": yp - CPP}
    y["n"] = y["pb"] - DIFF_OVER - WELL_GAP - DIFF_OVER  # NMOS top contacts
    y["mid"] = (y["pb"] + y["n"]) // 2  # the gap's gate contacts
    y["ng"], y["nb"] = y["n"] - CPP // 2, y["n"] - CPP
    y["w"] = y["nb"] - 2 * DIFF_OVER - SL.DIFF_SPACE
    y["wg"], y["wb"] = y["w"] - CPP // 2, y["w"] - CPP
    y["tap"] = y["wb"] - DIFF_OVER - SL.DIFF_SPACE - 25  # p+ tap, 50 tall
    y["track"] = {t: y["tap"] - 2 * CPP - k * 64 for k, t in enumerate(TRACKS)}
    y["well_top"] = yp + DIFF_OVER + WELL_ENC
    y["well_bot"] = y["pb"] - DIFF_OVER - WELL_ENC
    return y


def group(c, gx, yp, tops):
    """A group block at x gx, its PMOS row's top contacts at yp; the M2 drops
    for WD/WDB start at tops[net]."""
    y = group_y(yp)

    def X(x):
        return gx + x

    def isl(name, y_top):
        x0, w = GD[name]
        c.box("DIFF", X(x0), y_top - CPP - DIFF_OVER, X(x0 + w), y_top + DIFF_OVER)
        for yy in (y_top, y_top - CPP):
            for x in contacts_x(X(x0), X(x0 + w)):
                c.contact(x, yy)

    def m1_row(names, yy):
        """One M1 line over the contacts of these islands' row at yy."""
        xs = [x for nm in names for x in contacts_x(X(GD[nm][0]), X(GD[nm][0] + GD[nm][1]))]
        c.m("M1", min(xs) - C_END, yy - M1H, max(xs) + C_END, yy + M1H)

    def poly_h(x0, x1, yy):
        c.box("POLY", X(x0), yy - GL / 2, X(x1), yy + GL / 2)

    def poly_v(x, y0, y1):
        c.box("POLY", X(x) - GL / 2, min(y0, y1) - GL / 2, X(x) + GL / 2, max(y0, y1) + GL / 2)

    def pad(x, yy):
        c.poly_pad(X(x), yy)
        c.m("M1", X(x) - C_END, yy - M1H, X(x) + C_END, yy + M1H)

    def stub(x, y_from, net):
        """V1 at (x, y_from) on M1, M2 down to the net's track, V2."""
        yt = y["track"][net]
        c.cut("V1", X(x), y_from)
        c.m("M2", X(x) - M1H, yt - V_END, X(x) + M1H, y_from + V_END)
        c.cut("V2", X(x), yt)

    # Wells and implants: PMOS row in the n-well; NMOS and write rows n+;
    # the p+ tap.
    c.box("NWELL", X(0), y["well_bot"], X(GW), y["well_top"])
    # The well's n+ tap, right of the output inverters, its contacts on the
    # PMOS bottom row's line; p+ round it.
    nt0, nt1 = NTAP
    ny0, ny1 = y["pb"] - DIFF_OVER, y["pb"] + 38
    c.box("DIFF", X(nt0), ny0, X(nt1), ny1)
    c.box("NIMP", X(nt0 - IMP_ENC), ny0 - IMP_ENC, X(nt1 + IMP_ENC), ny1 + IMP_ENC)
    for a, b, c0, c1 in ((0, nt0 - IMP_ENC, y["well_bot"], y["well_top"]), (nt1 + IMP_ENC, GW, y["well_bot"], y["well_top"]),
                         (nt0 - IMP_ENC, nt1 + IMP_ENC, ny1 + IMP_ENC, y["well_top"]),
                         (nt0 - IMP_ENC, nt1 + IMP_ENC, y["well_bot"], ny0 - IMP_ENC)):
        c.box("PIMP", X(a), c0, X(b), c1)
    xs = contacts_x(X(nt0), X(nt1))
    for x in xs:
        c.contact(x, y["pb"])
    c.m("M1", xs[0] - C_END, y["pb"] - M1H, xs[-1] + C_END, y["pb"] + M1H)
    tap0, tap1 = y["tap"] - 25, y["tap"] + 25
    c.box("NIMP", X(0), tap1 + IMP_ENC, X(GW), y["well_bot"])
    c.box("PIMP", X(0), tap0 - IMP_ENC, X(GW), tap1 + IMP_ENC)
    c.box("DIFF", X(100), tap0, X(GW - 100), tap1)
    xs = contacts_x(X(100), X(GW - 100))
    for x in xs:
        c.contact(x, y["tap"])
    c.m("M1", xs[0] - C_END, y["tap"] - M1H, xs[-1] + C_END, y["tap"] + M1H)

    for nm in ("MIS", "MSP", "MSPB", "MISB", "MOP", "MOPB"):
        isl(nm, y["p"])
    for nm in ("MST", "MSN", "MSNB", "MON", "MONB"):
        isl(nm, y["n"])
    for nm in ("MWD", "MWDB"):
        isl(nm, y["w"])

    # Gates. Verticals: SAE (MIS, MST), SAB (MSP, MSN), SA (MSPB, MSNB),
    # SA2 (MOP, MON), SAB2 (MOPB, MONB); each line from its vertical across
    # its island to the end cap.
    for v, (p, n) in (("SAE", ("MIS", "MST")), ("SAB", ("MSP", "MSN")), ("SA", ("MSPB", "MSNB")),
                      ("SA2", ("MOP", "MON")), ("SAB2", ("MOPB", "MONB"))):
        xv = GVERT[v]
        poly_v(xv, y["pg"], y["ng"])
        for nm, gy in ((p, y["pg"]), (n, y["ng"])):
            x0, w = GD[nm]
            if x0 > xv:
                poly_h(xv, x0 + w + SL.END_CAP, gy)
            else:
                poly_h(x0 - SL.END_CAP, xv, gy)
        pad(xv, y["mid"])
    # MISB: its own gate contact, on its right.
    x0, w = GD["MISB"]
    poly_h(x0 - SL.END_CAP, x0 + w + 39, y["pg"])
    pad(x0 + w + 39, y["pg"])
    # Write drivers: WG on MWD's right, WGB on MWDB's left.
    x0, w = GD["MWD"]
    poly_h(x0 - SL.END_CAP, x0 + w + 39, y["wg"])
    pad(x0 + w + 39, y["wg"])
    x0, w = GD["MWDB"]
    poly_h(x0 - 39, x0 + w + SL.END_CAP, y["wg"])
    pad(x0 - 39, y["wg"])

    # M1 rows.
    m1_row(["MIS"], y["p"])  # MO
    m1_row(["MSP", "MSPB"], y["p"])  # VDD
    m1_row(["MISB"], y["p"])  # MOB
    m1_row(["MOP", "MOPB"], y["p"])  # VDD
    m1_row(["MIS", "MSP"], y["pb"])  # SA
    m1_row(["MSPB", "MISB"], y["pb"])  # SAB
    m1_row(["MOP"], y["pb"])  # DOUTN
    m1_row(["MOPB"], y["pb"])  # DOUTP
    m1_row(["MST"], y["n"])  # VSS
    m1_row(["MSN"], y["n"])  # SA
    m1_row(["MSNB"], y["n"])  # SAB
    m1_row(["MON"], y["n"])  # DOUTN
    m1_row(["MONB"], y["n"])  # DOUTP
    m1_row(["MST", "MSN", "MSNB"], y["nb"])  # TAIL
    m1_row(["MON", "MONB"], y["nb"])  # VSS
    for nm in ("MWD", "MWDB"):
        m1_row([nm], y["w"])  # WD, WDB
        m1_row([nm], y["wb"])  # VSS
    # Outputs of the PMOS-over-NMOS pairs.
    for xo in (GV + 108, GV + 722 - 108, 2220, 2660):
        c.m("M1", X(xo) - M1H, y["n"] - M1H, X(xo) + M1H, y["pb"] + M1H)

    # M2 to the tracks.
    stub(GVERT["SAE"], y["mid"], "SAE")
    stub(GD["MISB"][0] + GD["MISB"][1] + 39, y["pg"], "SAE")
    stub(700, y["pb"], "SA")
    stub(GVERT["SA"], y["mid"], "SA")
    stub(GVERT["SA2"], y["mid"], "SA")
    stub(GVERT["SAB"], y["mid"], "SAB")
    stub(1850, y["pb"], "SAB")
    stub(GVERT["SAB2"], y["mid"], "SAB")
    stub(1000, y["p"], "VDD")
    stub(2420, y["p"], "VDD")
    stub(GW - 337, y["pb"], "VDD")  # the well's tap; the bands' VDD comes down here too
    stub(450, y["n"], "VSS")
    c.cut("V1", X(450), y["wb"])
    c.cut("V1", X(450), y["tap"])
    stub(1500, y["wb"], "VSS")
    stub(2560, y["nb"], "VSS")
    stub(GD["MWD"][0] + GD["MWD"][1] + 39, y["wg"], "WG")
    stub(GD["MWDB"][0] - 39, y["wg"], "WGB")
    stub(2220, y["mid"], "DOUTN")
    stub(2660, y["mid"], "DOUTP")
    # WD, WDB down from above onto the drivers' drains.
    for net, x in DROP.items():
        c.m("M2", X(x) - M1H, y["w"] - V_END, X(x) + M1H, tops[net])
        c.cut("V1", X(x), y["w"])
    # MO, MOB up from the isolation devices.
    for net, x in UP.items():
        c.cut("V1", X(x), y["p"])
    # Tracks: SAE, VDD, VSS across the group (on into the next); the rest
    # from their first stub to their last.
    used = {"SAE": [GVERT["SAE"], GD["MISB"][0] + GD["MISB"][1] + 39], "SA": [700, GVERT["SA"], GVERT["SA2"]],
            "SAB": [GVERT["SAB"], 1850, GVERT["SAB2"]], "WG": [GD["MWD"][0] + GD["MWD"][1] + 39],
            "WGB": [GD["MWDB"][0] - 39], "DOUTN": [2220], "DOUTP": [2660]}
    for t, yt in y["track"].items():
        if t in ("SAE", "VDD", "VSS"):
            x0, x1 = X(0), X(GW)
        elif t in ("WG", "WGB", "DOUTN", "DOUTP"):  # to the data block's ports, wherever they come up
            x0, x1 = X(60), X(GW - 60)
        else:
            x0, x1 = X(min(used[t])) - V_END, X(max(used[t])) + V_END
        c.m("M3", x0, yt - M1H, x1, yt + M1H)
    return y


def group_test():
    c = SL.Cell("ptm22_sram__group")
    yp = 0
    y = group(c, 0, yp, {"WD": yp + 200, "WDB": yp + 200})
    for net, x in UP.items():  # standalone: MO, MOB stop just above
        c.m("M2", x - M1H, yp - V_END, x + M1H, yp + 120)
    def mid(nm):
        return GD[nm][0] + GD[nm][1] // 2

    lab = {"MO": (mid("MIS"), y["p"]), "MOB": (mid("MISB"), y["p"]),
           "WD": (mid("MWD"), y["w"]), "WDB": (mid("MWDB"), y["w"]),
           "SAE": (GVERT["SAE"], y["mid"]), "WG": (GD["MWD"][0] + GD["MWD"][1] + 39, y["wg"]),
           "WGB": (GD["MWDB"][0] - 39, y["wg"]), "DOUTN": (2220, y["mid"]), "DOUTP": (2660, y["mid"]),
           "VDD": (mid("MSP"), y["p"]), "VSS": (mid("MST"), y["n"])}
    for net, (x, yy) in lab.items():
        c.label(net, x, yy)
    c.box(SL.R.BOUNDARY[1], 0, y["track"][TRACKS[-1]] - 32, GW, yp + 200, SL.R.BOUNDARY[2])
    return c


def group_netlist():
    def m(name, d, g, s, b, model, w):
        return f"{name} {d} {g} {s} {b} {model} w={w}n l={GL}n"

    p, n = "ptm22_pfet", "ptm22_nfet"
    W_ = {k: v[1] for k, v in GD.items()}
    return "\n".join([
        ".subckt ptm22_sram__group MO MOB WD WDB SAE WG WGB DOUTN DOUTP VDD VSS",
        m("MIS", "MO", "SAE", "SA", "VDD", p, W_["MIS"]), m("MISB", "MOB", "SAE", "SAB", "VDD", p, W_["MISB"]),
        m("MSP", "SA", "SAB", "VDD", "VDD", p, W_["MSP"]), m("MSPB", "SAB", "SA", "VDD", "VDD", p, W_["MSPB"]),
        m("MSN", "SA", "SAB", "TAIL", "VSS", n, W_["MSN"]), m("MSNB", "SAB", "SA", "TAIL", "VSS", n, W_["MSNB"]),
        m("MST", "TAIL", "SAE", "VSS", "VSS", n, W_["MST"]),
        m("MOP", "DOUTN", "SA", "VDD", "VDD", p, W_["MOP"]), m("MON", "DOUTN", "SA", "VSS", "VSS", n, W_["MON"]),
        m("MOPB", "DOUTP", "SAB", "VDD", "VDD", p, W_["MOPB"]), m("MONB", "DOUTP", "SAB", "VSS", "VSS", n, W_["MONB"]),
        m("MWD", "WD", "WG", "VSS", "VSS", n, W_["MWD"]), m("MWDB", "WDB", "WGB", "VSS", "VSS", n, W_["MWDB"]),
        ".ends ptm22_sram__group",
    ])


def colperiph(n, replica=True, invert=False):
    """The bands and a group block under each group: the whole column
    periphery of n columns, and the replica column's precharge, RBL on down
    to the control below. invert: DOUT the other way up (the two-port
    macro's second port, whose bitlines are the other way round)."""
    c = colbands(n, colperiph_name(n, replica, invert), replica)
    y = col_y()
    yp = y["r"][4] - 2 * DIFF_OVER - SL.DIFF_SPACE  # the PMOS row: a diffusion space under the read mux
    for g in range(n // 4):
        gx = g * GW
        gy = group(c, gx, yp, {"WD": y["wd"] + V_END, "WDB": y["wdb"] + V_END})
        for net, x in DROP.items():
            c.cut("V2", gx + x, y["wd" if net == "WD" else "wdb"])
        # MO, MOB up to the bands' lines.
        for net, x in UP.items():
            yl = y["mo" if net == "MO" else "mob"]
            c.m("M2", gx + x - M1H, min(yl, yp) - V_END, gx + x + M1H, max(yl, yp) + V_END)
            c.cut("V2", gx + x, yl)
        # The bands' VDD down to the group's VDD track.
        xv = gx + GW - 337
        c.m("M2", xv - M1H, gy["pb"], xv + M1H, y["p"][0] + V_END)
        c.cut("V1", xv, y["p"][0])
        if g == 0:
            c.label("SAE", gx + GVERT["SAE"], gy["mid"])
            c.label("VSS", gx + GD["MST"][0] + GD["MST"][1] // 2, gy["n"])
    # The data blocks, one under each group: its ports up M2 to the group's
    # tracks, its rails up to the group's VDD and VSS.
    import sram_logic_layout as LG
    y_db = gy["track"][TRACKS[-1]] - 192
    # The group's own stubs on these tracks and below: the ports keep clear.
    lower = {"WG": [GD["MWD"][0] + GD["MWD"][1] + 39, GD["MWDB"][0] - 39, 2220, 2660],
             "WGB": [GD["MWDB"][0] - 39, 2220, 2660], "DOUTN": [2220, 2660], "DOUTP": [2660]}
    gpb = max(1, n // 16)  # groups per byte: the two-port macro's four write masks
    db = LG.databit(y0=y_db, port_blocked=sorted({x for v in lower.values() for x in v}), wenb_port=DUAL, invert=invert)
    for g in range(n // 4):
        gx = g * GW
        paste(c, db.c, SL.db.Trans(gx, 0))
        for net in ("WG", "WGB", "DOUTN", "DOUTP"):
            x = gx + db.port_x[net]
            yt = gy["track"][net]
            c.m("M2", x - M1H, db.top, x + M1H, yt + V_END)
            c.cut("V2", x, yt)
        for k, net in enumerate(("VDD", "VSS")):
            x = gx + LG.RAIL_X[k]
            yr = db.y(db.pairs[0], LG.D["vdd" if net == "VDD" else "vss"])
            yt = gy["track"][net]
            c.m("M2", x - M1H, yr - V_END, x + M1H, yt + V_END)
            c.cut("V2", x, yt)
        for net in ("DIN", "DOUT"):
            lx, ly = db.labels[net]
            c.label(f"{net}{g}", gx + lx, ly)
        if g == 0:
            for net in ("CK", "CKB") + (() if DUAL else ("WENB",)):
                lx, ly = db.labels[net]
                c.label(net, gx + lx, ly)
        if DUAL and g % gpb == 0:
            lx, ly = db.labels["WENB"]
            c.label(f"WENB{g // gpb}", gx + lx, ly)
            if gpb > 1:  # the byte's blocks' lines joined across the gaps
                c.m("M3", gx, db.tracks["WENB"] - M1H, gx + gpb * GW - 48, db.tracks["WENB"] + M1H)
    if replica:
        x = n * CW + RBL_X
        c.m("M2", x - M1H, db.bot, x + M1H, 0)
    gy["bottom"] = db.bot
    gy["db"] = db
    return c, gy


def colperiph_name(n, replica=True, invert=False):
    return f"ptm22_sram__colperiph_{n}" + ("" if replica else "n") + ("i" if invert else "")


def colperiph_netlist(n, replica=True, invert=False):
    body = colbands_netlist(n).splitlines()[1:-1]
    import sram_logic_layout as LG
    grp = group_netlist().splitlines()[1:-1]
    dbl = LG.device_netlist("db", LG.DATABIT_PINS, list(LG.databit_columns(invert))).splitlines()[1:-1]
    pins = [f"BL{j} BLB{j}" for j in range(n)] + [f"DIN{g} DOUT{g}" for g in range(n // 4)]
    gpb = max(1, n // 16)
    wen = " ".join(f"WENB{m}" for m in range(n // 4 // gpb)) if DUAL else "WENB"
    pins += [f"WSEL{k} RSB{k}" for k in range(4)] + [f"PREB SAE {'RBL ' if replica else ''}CK CKB {wen} VDD VSS"]
    name = colperiph_name(n, replica, invert)
    lines = [f".subckt {name} {' '.join(pins)}"] + body
    if replica:
        lines.append(f"MPRB RBL PREB VDD VDD ptm22_pfet w={2 * CWD['pre']}n l={GL}n")
    for g in range(n // 4):
        ren = {"MO": f"MO{g}", "MOB": f"MOB{g}", "WD": f"WD{g}", "WDB": f"WDB{g}", "WG": f"WG{g}", "WGB": f"WGB{g}",
               "DOUTN": f"DOUTN{g}", "DOUTP": f"DOUTP{g}", "SA": f"SA{g}", "SAB": f"SAB{g}", "TAIL": f"TAIL{g}"}
        for line in grp:
            f = line.split()
            f[0] = f"{f[0]}_{g}"
            f[1:5] = [ren.get(x, x) for x in f[1:5]]
            lines.append(" ".join(f))
        keep = {"CK", "CKB", "WENB", "VDD", "VSS"}
        if DUAL:
            keep.discard("WENB")
            ren["WENB"] = f"WENB{g // gpb}"
        for line in dbl:
            f = line.split()
            f[0] = f"{f[0]}_db{g}"
            f[1:5] = [ren.get(x, x if x in keep else f"{x}{g}" if x in ("DIN", "DOUT") else f"{x}_{g}") for x in f[1:5]]
            lines.append(" ".join(f))
    lines.append(f".ends {name}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# The replica column, right of the array, the same pitch. Each cell keeps
# only the bitline half's pass gate and pull-down, the pull-down's gate on
# VDDA (the node a 0 for good); the column's bitline is RBL. The top K cells,
# at the far end of RBL from its precharge, have their pass gates on the
# replica word line (RWL, up M2 to it); the rest, on VSS. RWL is a row of
# ordinary bitcells across the array one empty row above it (so they share
# no diffusion with the array's bitline contacts), driven like any word
# line: its load is a real word line's.

RX = 100  # the replica cell's NMOS column: clear of the neighbour's word-line contact on the edge
RBL_X = RX + min(SL.B.SIZES6["pd"], SL.B.SIZES6["pg"]) // 2
# RWL's M2, and the pass gate's contact. In the two-port macro, where the
# cell over the column has its word line's M2: the line runs up into it.
RWL_X = (CW - SL.width_of(SL.B.SIZES6)) // 2 if DUAL else 300
VDD_X = CW // 2  # the array's VDDA M2, through every cell's middle
VSS_X = CW - 70  # VSS's M2 up the replica column, joining the rows' M3 rails
K_REPLICA = 3


def replica_cell(f, on, s=None):
    """One replica cell in frame f (a row's); s: its pass gate (pg, lpg) and
    pull-down (pd), the 6T cell's unless given."""
    s = s or SL.B.SIZES6
    RBL_X = RX + min(s["pd"], s["pg"]) // 2
    mid = H // 2
    pd1, pg1 = RX + s["pd"], RX + s["pg"]
    f.box("DIFF", RX, -DIFF_OVER, pd1, mid)
    f.box("DIFF", RX, mid, pg1, H + DIFF_OVER)
    f.box("NIMP", 0, -DIFF_OVER - IMP_ENC, CW, H + DIFF_OVER + IMP_ENC)
    f.box("LPDEV", 0, -SL.LP_OVER, CW, H + SL.LP_OVER)
    # Pull-down gate (bottom row) to VDDA; pass gate (top row) to RWL or VSS.
    yb, yt = SL.ROW_BOTTOM, SL.ROW_TOP
    f.box("POLY", RX - SL.END_CAP, yb - GL / 2, VDD_X, yb + GL / 2)
    f.poly_pad(VDD_X, yb)
    f.hline("M1", VDD_X - C_END, VDD_X + C_END, yb)
    f.cut("V1", VDD_X, yb)
    f.box("POLY", RX - SL.END_CAP, yt - s["lpg"] / 2, RWL_X, yt + s["lpg"] / 2)
    f.poly_pad(RWL_X, yt)
    # VSS: the bottom-edge contact, M1 to the cell's edge, up to the M3 rails.
    f.contact(RBL_X, 0)
    f.hline("M1", -V_END, (RWL_X if not on else RBL_X) + C_END, 0)
    f.cut("V1", 0, 0)
    f.cut("V2", 0, 0)
    f.vline("M2", 0, -V_END, V_END)
    for y in (0, H):
        f.hline("M3", -V_END, CW + V_END, y)
        f.cut("V2", VSS_X, y)
    f.vline("M2", VSS_X, -V_END, H + V_END)  # the rails tied up the column
    if on:
        f.hline("M1", RWL_X - C_END, RWL_X + C_END, yt)
        f.cut("V1", RWL_X, yt)
        f.vline("M2", RWL_X, -V_END, H + V_END)
    else:
        f.vline("M1", RWL_X, -M1H, yt + C_END)
    # RBL: the top-edge contact, up to M2.
    f.contact(RBL_X, H)
    f.vline("M1", RBL_X, H - V_END, H + V_END)
    f.cut("V1", RBL_X, H)
    f.vline("M2", RBL_X, -V_END, H + V_END)
    f.vline("M2", VDD_X, -V_END, H + V_END)


class XFrame(Frame):
    """A row's frame shifted right by x0."""

    def __init__(self, c, x0, y0=0, mirror=False):
        super().__init__(c, y0, mirror)
        self.x0 = x0

    def box(self, layer, x0, y0, x1, y1):
        super().box(layer, self.x0 + x0, y0, self.x0 + x1, y1)

    def m(self, metal, x0, y0, x1, y1):
        super().m(metal, self.x0 + x0, y0, self.x0 + x1, y1)

    def contact(self, x, y):
        super().contact(self.x0 + x, y)

    def cut(self, name, x, y):
        super().cut(name, self.x0 + x, y)

    def label(self, text, x, y):
        super().label(text, self.x0 + x, y)

    def poly_pad(self, x, y):
        super().poly_pad(self.x0 + x, y)


def paste(dst, src, trans):
    """Copy src's shapes (not its labels) into dst, transformed."""
    for li in src.layout.layer_indexes():
        info = src.layout.get_info(li)
        if info.datatype == SL.R.LABEL:
            continue
        out = dst.layout.layer(info)
        for shape in src.cell.shapes(li).each():
            if shape.is_text():
                continue
            dst.cell.shapes(out).insert(shape.polygon.transformed(trans))


def gap_fill(c, x0, cols, y0, wells=True):
    """The empty row between the array and RWL's row: the n-wells, LPDEV
    and VDDA's M2 carried across."""
    s = SL.B.SIZES6
    nw = max(SL.X_NMOS + s["pd"], SL.X_NMOS + s["pg"]) + SL.N_TO_WELL
    c.box("LPDEV", x0, y0, x0 + cols * CW, y0 + H)
    for j in range(cols):
        a = x0 + j * CW
        if wells:
            c.box("NWELL", a + nw, y0, a + CW - nw, y0 + H)
        c.m("M2", a + VDD_X - M1H, y0, a + VDD_X + M1H, y0 + H)


def gap_taps(c, cols, yg):
    """The array's well taps, in the empty row over it (yg its bottom): an n+
    tap in each column's n-well (the replica column's too), on the column's
    VDDA M2; a p+ tap on each column edge, M2 down (even edges) or up (odd)
    to the VSS pad the row beside it has there. The replica column's RWL-row
    cell's n-well comes down into the row to its tap."""
    y0, y1, ym = yg + 100, yg + 156, yg + 128  # 81 from the rows' diffusion either side

    def tap(kind, x0, x1, xv):
        c.box("DIFF", x0, y0, x1, y1)
        c.box("NIMP" if kind == "n" else "PIMP", x0 - IMP_ENC, y0 - IMP_ENC, x1 + IMP_ENC, y1 + IMP_ENC)
        xs = contacts_x(x0, x1)
        for x in xs:
            c.contact(x, ym)
        c.m("M1", min(xs[0], xv) - C_END, ym - M1H, max(xs[-1], xv) + C_END, ym + M1H)
        c.cut("V1", xv, ym)

    for j in range(cols + 1):
        a = j * CW
        tap("n", a + VDD_X - 80, a + VDD_X + 80, a + VDD_X)
    xr = cols * CW
    c.box("NWELL", xr + 265, yg + 96, xr + CW - 265, yg + H)  # 80 clear of the replica's top diffusion
    for j in range(cols + 1):
        b = j * CW
        x0, x1 = (b + 40 if j == 0 else b - 150), (b - 40 if j == cols else b + 150)
        tap("p", x0, x1, b)
        ya, yb = (yg, ym) if j % 2 == 0 else (ym, yg + H)
        c.m("M2", b - M1H, ya - V_END, b + M1H, yb + V_END)


def replica_test(n=8):
    """A replica column of n rows, the empty row, and RWL's row's cell over
    it: flat, for LVS."""
    c = SL.Cell(f"ptm22_sram__replica_{n}")
    for i in range(n):
        replica_cell(XFrame(c, 0, i * H, i % 2 == 1), i >= n - K_REPLICA)
    gap_fill(c, 0, 1, n * H, wells=False)
    c.m("M2", RWL_X - M1H, n * H, RWL_X + M1H, n * H + H)
    bit, _ = SL.cell6t()
    i = n + 1
    paste(c, bit, SL.db.Trans(SL.db.Trans.M0 if i % 2 else SL.db.Trans.R0, 0, (i + i % 2) * H))
    yr = (n + 1) * H + H // 2
    c.m("M2", RWL_X - M1H, n * H, RWL_X + M1H, yr + V_END)
    c.cut("V2", RWL_X, yr)
    c.label("RWL", 0, (n + 1) * H + (H - SL.ROW_TOP if i % 2 else SL.ROW_TOP))
    c.label("RBL", RBL_X, H)
    c.label("VDDA", VDD_X, SL.ROW_BOTTOM)
    c.label("VSS", RBL_X, 0)
    c.box(SL.R.BOUNDARY[1], 0, 0, CW, (n + 2) * H, SL.R.BOUNDARY[2])
    return c


def replica_netlist(n=8):
    s = SL.B.SIZES6
    nl, L_ = "ptm22_nfet_lp", GL
    lines = [f".subckt ptm22_sram__replica_{n} RBL RWL VDDA VSS"]
    for i in range(n):
        g = "RWL" if i >= n - K_REPLICA else "VSS"
        lines += [f"MRP{i} RBL {g} RQ{i} VSS {nl} w={s['pg']}n l={s['lpg']}n",
                  f"MRD{i} RQ{i} VDDA VSS VSS {nl} w={s['pd']}n l={L_}n"]
    pl = "ptm22_pfet_lp"
    # RWL's row's cell: its bitlines go nowhere; its n-well (NWD) and its
    # VSS rails (DV0, DV1) are tied in the macro by the driver column, here
    # left apart.
    lines += [f"MPUL Q QB VDDA NWD {pl} w={s['pu']}n l={L_}n", f"MPDL Q QB DV0 VSS {nl} w={s['pd']}n l={L_}n",
              f"MPGL DBL RWL Q VSS {nl} w={s['pg']}n l={s['lpg']}n", f"MPUR QB Q VDDA NWD {pl} w={s['pu']}n l={L_}n",
              f"MPDR QB Q DV1 VSS {nl} w={s['pd']}n l={L_}n", f"MPGR DBLB RWL QB VSS {nl} w={s['pg']}n l={s['lpg']}n",
              f".ends ptm22_sram__replica_{n}"]
    return "\n".join(lines)


def top_rows(rows, cols):
    """Over the array and right of it: the replica column (rows high), the
    empty row, RWL's row of bitcells (cols + 1 wide), all relative to the
    array's origin."""
    c = SL.Cell(f"ptm22_sram__top_{rows}x{cols}")
    xr = cols * CW
    for i in range(rows):
        replica_cell(XFrame(c, xr, i * H, i % 2 == 1), i >= rows - K_REPLICA)
    yg = rows * H
    gap_fill(c, 0, cols, yg)
    gap_fill(c, xr, 1, yg, wells=False)
    assert rows % 2 == 0, "the taps' VSS pads assume an even number of rows"
    gap_taps(c, cols, yg)
    bit, _ = SL.cell6t()
    i = rows + 1
    for j in range(cols + 1):
        paste(c, bit, tile(i, j, 0))
    yr = (rows + 1) * H + H // 2
    c.m("M2", xr + RWL_X - M1H, yg - V_END, xr + RWL_X + M1H, yr + V_END)
    c.cut("V2", xr + RWL_X, yr)
    return c


def tile(i, j, x0):
    """The array's placement of the cell in row i, column j."""
    mx, my = j % 2, i % 2
    code = {(0, 0): SL.db.Trans.R0, (1, 0): SL.db.Trans.M90, (0, 1): SL.db.Trans.M0, (1, 1): SL.db.Trans.R180}[(mx, my)]
    return SL.db.Trans(code, x0 + (j + mx) * CW, (i + my) * H)


def bank_core(rows, cols):
    """The pieces together, for DRC across their edges: the driver column
    (rows, the empty row's spacer, RWL's), the array, the top rows and the
    replica, the column periphery under it all."""
    parts = []
    c = rowdrv(rows + 2)
    parts.append((SL.write(c, c.cell, OUT / "core" / "rowdrv.gds"), c.name, 0))
    x0 = X["cell"]
    c = top_rows(rows, cols)
    parts.append((SL.write(c, c.cell, OUT / "core" / "top.gds"), c.name, x0))
    c, _ = colperiph(cols)
    parts.append((SL.write(c, c.cell, OUT / "core" / "colperiph.gds"), c.name, x0))
    bit, _ = SL.cell6t()
    bgds = SL.write(bit, bit.cell, OUT / "core" / "cell6t.gds")
    ly = SL.db.Layout()
    for path, _, _ in parts:
        ly.read(str(path))
    ly.read(str(bgds))
    top = ly.create_cell(f"ptm22_sram__core_{rows}x{cols}")
    for _, name, x in parts:
        top.insert(SL.db.CellInstArray(ly.cell(name).cell_index(), SL.db.Trans(x, 0)))
    bi = ly.cell(bit.name).cell_index()
    for i in range(rows):
        for j in range(cols):
            top.insert(SL.db.CellInstArray(bi, tile(i, j, x0)))
    path = OUT / "core" / f"{top.name}.gds"
    opt = SL.db.SaveLayoutOptions()
    opt.clear_cells()
    opt.add_cell(top.cell_index())
    ly.write(str(path), opt)
    counts, _ = check_drc.drc(path)
    # For LVS: the array and the top rows flattened into the core (the
    # bitcells share diffusion across their edges, so the extractor would
    # lift their transistors out of them anyway); the driver column and the
    # column periphery kept as they are.
    keep = {ly.cell(parts[0][1]).cell_index(), ly.cell(parts[2][1]).cell_index()}
    for inst in list(top.each_inst()):
        if inst.cell_index not in keep:
            inst.flatten()
    ly.write(str(path.with_name(path.stem + "_lvs.gds")), opt)
    return path, ("DRC did not run" if counts is None else ("clean" if not counts else ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))))


def core_netlist(rows, cols, ab=None, extra=(), name=None):
    """The core's schematic, as its layout is joined so far: the supplies not
    yet strapped (each column's VDDA its own; the driver's and the column
    periphery's VDD apart); VSS one net through the substrate taps. ab: each
    driver row's A and B nets (else its own); extra: more lines in the top."""
    s = SL.B.SIZES6
    nl, pl = "ptm22_nfet_lp", "ptm22_pfet_lp"
    out = [rowdrv_netlist(rows + 2), colperiph_netlist(cols)]
    va = [f"VA{j}" for j in range(cols + 1)]
    t = []
    for i in range(rows):
        g = "RWL" if i >= rows - K_REPLICA else "VSS"
        t += [f"MRP{i} RBL {g} RQ{i} VSS {nl} w={s['pg']}n l={s['lpg']}n",
              f"MRD{i} RQ{i} VA{cols} VSS VSS {nl} w={s['pd']}n l={GL}n"]
    for j in range(cols + 1):
        nw = f"VA{j}"  # the column's n-well, tapped to its VDDA over the array
        t += [f"MD{j}a Q{j} QB{j} VA{j} {nw} {pl} w={s['pu']}n l={GL}n", f"MD{j}b Q{j} QB{j} VSS VSS {nl} w={s['pd']}n l={GL}n",
              f"MD{j}c DBL{j} RWL Q{j} VSS {nl} w={s['pg']}n l={s['lpg']}n", f"MD{j}d QB{j} Q{j} VA{j} {nw} {pl} w={s['pu']}n l={GL}n",
              f"MD{j}e QB{j} Q{j} VSS VSS {nl} w={s['pd']}n l={GL}n", f"MD{j}f DBLB{j} RWL QB{j} VSS {nl} w={s['pg']}n l={s['lpg']}n"]
    name = name or f"ptm22_sram__core_{rows}x{cols}"
    top = [f".subckt {name}"] + t + list(extra)
    rd = []
    for i in range(rows + 2):
        wl = f"WL{i}" if i < rows else ("WLSP" if i == rows else "RWL")
        rd += list(ab[i]) + [wl] if ab else [f"A{i}", f"B{i}", wl]
    top.append(f"XRD {' '.join(rd)} VDDR VDDAR VSS ptm22_sram__rowdrv_{rows + 2}")
    cp = [f"BL{j} BLB{j}" for j in range(cols)] + [f"DIN{g} DOUT{g}" for g in range(cols // 4)]
    cp += [f"WSEL{k} RSB{k}" for k in range(4)] + ["PREB SAE RBL CK CKB WENB VDDC VSS"]
    top.append(f"XCP {' '.join(cp)} ptm22_sram__colperiph_{cols}")
    for i in range(rows):
        for j in range(cols):
            for line in SL.B.netlist_6t().splitlines()[1:-1]:
                f = line.split()
                ren = {"BL": f"BL{j}", "BLB": f"BLB{j}", "WL": f"WL{i}", "VDD": f"VA{j}", "Q": f"Q{i}_{j}", "QB": f"QB{i}_{j}"}
                top.append(" ".join([f"{f[0]}_{i}_{j}"] + [ren.get(x, x) for x in f[1:5]] + f[5:]))
    top.append(f".ends {name}")
    out.append("\n".join(top))
    return "\n".join(out)


# ---------------------------------------------------------------------------
# The bank: the core, the control strip under it, and the wiring between.
#
#   x: the row lines' bus | the driver column | the array, the replica column
#   y: the array, the column periphery | DIN/DOUT onto M4 | the channel | the control
#
# The control's outputs leave its top on M2 into a channel of M3 tracks, one
# per net. From there M2 goes up: the row predecoders' lines (PA, PB, RA) in a
# bus left of the driver column, each row's A and B on M1 across to it; the
# column lines (WSEL, RSB, PREB, SAE, CK, CKB, WENB) under the driver column,
# their M3 lines in the column periphery carried left to meet them; RBL up
# the replica column. RBL has the top track, a spare one under it, so the
# control's other outputs never reach its M2. DIN and DOUT go down on M4 over
# the channel and the control to the macro's bottom edge, with the control's
# inputs (on M2).

V3_END = SL.CUT["V3"][0] // 2 + SL.CUT["V3"][2]  # M3 and M4 past a V3's centre, along
M4H = SL.MW["M4"] // 2
M2_TRACKS = (0, 64)  # the routing tracks across a macro: the first, and their pitch
M4_TRACKS = (64, 128)


def on_track(x, tracks):
    """The track nearest x."""
    first, pitch = tracks
    return first + pitch * round((x - first) / pitch)
SH = 96  # half a grid strap's width (M4)
DH = 3 * SH  # the driver column's: its three carry every row's driver, 30 um up
MAIN = 800  # an M5 supply line's width, over the control
MAINS_Y = {"VSS": 700, "VDD": 1800, "VDDA": 2900}  # their centres, over the macro's bottom edge
V4P = 128  # V4 pitch in a strap's landing: 56 cuts, 72 apart


def via4_array(w, x, yc, half_h, half_w=SH):
    """V4s where a strap (x, half_w each side) crosses a main (yc, half_h each side)."""
    s = SL.CUT["V4"][0] // 2 + 4  # the cut's half and its side enclosure
    xs = [x + d for d in range(-half_w + s, half_w - s + 1, V4P)]
    ys = list(range(yc - half_h + 64, yc + half_h - 63, V4P))
    for xx in xs:
        for yy in ys:
            w.cut("V4", xx, yy)


def grid(w, rows, cols, BUSW, gy, b, dy, straps):
    """The supplies: M4 straps down to M5 mains over the control.

    The driver column: a VDD strap (V3 on each row's VDD line, M3 at G_LO), a
    VDDA strap (on m2_vdda, V2 and V3 at each row's G_HI), a VSS strap (on the
    rows' M3 rails). The array's VDDA columns (M2) joined on M3 across the
    spacer row, at G_HI, to the driver's. Each group: a VSS strap from the
    top of the RWL row down (V3 on every row's M3 VSS rails, on the group's
    VSS track, on the control's VSS rails); a VDD strap from the group's VDD
    track down (on the control's VDD rails); a VDDA strap from the spacer
    row's VDDA line down. Under the control: M5 mains, VSS, VDD, VDDA, the
    macro's supply pins."""
    XA = BUSW + X["cell"]
    top = (rows + 2) * H
    xd = {"VDD": BUSW + (X["np1"] + X["nn0"]) // 2, "VDDA": BUSW + X["m2_vdda"], "VSS": BUSW + X["m2_vss2"]}
    xs = sorted(xd.values())
    assert all(b2 - a >= 2 * DH + SL.MW["M4"] for a, b2 in zip(xs, xs[1:]))
    assert xs[0] - DH >= 0 and xs[-1] + DH + SL.MW["M4"] <= XA
    for i in range(rows + 2):
        f = Frame(w, i * H, i % 2 == 1)
        w.cut("V3", xd["VDD"], f.y(G_LO))
        ya = f.y(G_HI)
        w.cut("V2", xd["VDDA"], ya)
        w.cut("V3", xd["VDDA"], ya)
        w.m("M3", xd["VDDA"] - V3_END, ya - M1H, xd["VDDA"] + V3_END, ya + M1H)
    for i in range(rows + 3):
        w.cut("V3", xd["VSS"], i * H)
    # VDDA across the spacer row.
    ys = Frame(w, rows * H, rows % 2 == 1).y(G_HI)
    xr = XA + cols * CW + VDD_X
    w.m("M3", xd["VDDA"], ys - M1H, xr + V_END, ys + M1H)
    for j in range(cols + 1):
        w.cut("V2", XA + j * CW + VDD_X, ys)
    # The groups' straps.
    y_cb = b.bot + dy
    tops = {}
    for x, net in straps:
        if net == "VDDA":
            assert xd["VDDA"] < x < xr
            w.cut("V3", x, ys)
            tops[x] = ys + V3_END
            continue
        if net == "VSS":
            for i in range(rows + 3):
                w.cut("V3", x, i * H)
            tops[x] = top + V3_END
        else:
            tops[x] = gy["track"]["VDD"] + V3_END
        w.cut("V3", x, gy["track"][net])
    for x, ry, net in b.power:
        w.cut("V3", BUSW + x, ry + dy)
    # The mains, and every strap down to them.
    W = BUSW + b.width
    mains = {net: y_cb + dy_m for net, dy_m in MAINS_Y.items()}
    assert mains["VDDA"] + MAIN // 2 < b.top + dy
    for net, yc in mains.items():
        w.m("M5", BUSW, yc - MAIN // 2, W, yc + MAIN // 2)
    for x, net, hw in [(x, n, SH) for x, n in straps] + [(x, n, DH) for n, x in xd.items()]:
        w.m("M4", x - hw, y_cb, x + hw, tops.get(x, top + V3_END))
        via4_array(w, x, mains[net], MAIN // 2, hw)
CTL_COL = [f"WSEL{k}" for k in range(4)] + [f"RSB{k}" for k in range(4)] + ["PREB", "SAE", "CK", "CKB", "WENB"]


def row_nets(rows):
    """Each driver row's A and B: the array's rows from the predecoders (A on
    PA, the row's low three address bits; B on PB, the next three), the spacer
    row off, RWL's row on RA."""
    return [(f"PA{i % 8}", f"PB{i // 8}") for i in range(rows)] + [("VSS", "VSS"), ("RA", "RA")]


def bus_nets(rows):
    return [f"PA{k}" for k in range(min(8, rows))] + [f"PB{k}" for k in range((rows + 7) // 8)] + ["RA"]


def control_block(width, power=(), pin_grid=None):
    """The control strip, at least width wide (wider if its columns need it),
    its pins labelled."""
    import re
    import sram_logic_layout as LG
    for _ in range(4):
        try:
            b = LG.control(width, power=power, pin_grid=pin_grid)
            break
        except AssertionError as e:
            m = re.search(r"columns reach (\d+)", str(e))
            if not m:
                raise
            width = int(m.group(1)) + 200
    else:
        raise AssertionError("the control strip does not fit")
    for net in LG.CTL_DOWN + LG.CTL_UP:
        x, y = b.labels[net]
        b.c.label(net, x, y)
    b.c.label("VDD", 60, b.y(b.pairs[0], LG.D["vdd"]))
    b.c.label("VSS", 60, b.y(b.pairs[0], LG.D["vss"]))
    return b


def bank_layout(rows, cols):
    """The bank, wired: written, DRC run; returns the GDS, the DRC result and
    a summary of its size."""
    assert rows <= 64 and cols % 4 == 0
    out = OUT / "bank"
    bus = bus_nets(rows)
    BUSW = 64 * (len(bus) + 4)
    bus_x = {n: BUSW - 160 - 64 * k for k, n in enumerate(bus)}
    XA = BUSW + X["cell"]  # the array's left edge
    parts = []
    c = rowdrv(rows + 2)
    parts.append((SL.write(c, c.cell, out / "rowdrv.gds"), c.name, BUSW, 0))
    c = top_rows(rows, cols)
    parts.append((SL.write(c, c.cell, out / "top.gds"), c.name, XA, 0))
    cp, gy = colperiph(cols)
    parts.append((SL.write(cp, cp.cell, out / "colperiph.gds"), cp.name, XA, 0))
    db = gy["db"]
    y = col_y()
    # DIN, DOUT: each its M4's x, on a routing track (the next one, if the
    # nearest is the last pin's), reached by a jog on M3.
    pins, last = [], -10 ** 9
    for x in sorted(XA + g * GW + db.port_x[n] for g in range(cols // 4) for n in ("DIN", "DOUT")):
        last = max(on_track(x, M4_TRACKS), last + M4_TRACKS[1])
        pins.append((x, last))
    # The grid's straps: in each group a VSS, a VDD and a VDDA strap, clear of the
    # data pins' M4 and of the control's fixed M2 (its gate contacts).
    # Its via stacks go where the control, routed without them, has no M2
    # across that net's rails: so it routes the same with them.
    import sram_logic_layout as LG
    pin_grid = (BUSW, 1, M2_TRACKS[1])
    assert BUSW % M2_TRACKS[1] == M2_TRACKS[0]
    b0 = control_block(XA + (cols + 1) * CW - BUSW, pin_grid=pin_grid)

    def crossing(net):
        ys = [b0.y(p, LG.D[net.lower()]) for p in b0.pairs]
        return [BUSW + x for x, y0, y1, _ in b0.owners + [(x, a, e, "") for x, a, e in b0.blocked]
                if any(y0 - 2 * V_END - 32 < yr < y1 + 2 * V_END + 32 for yr in ys)]

    cross = {n: crossing(n) for n in ("VSS", "VDD")}
    cross["VDDA"] = []  # it passes over the control on M4, no vias there
    straps = []  # (x, net)
    for g in range(cols // 4):
        got = {}
        for net in ("VSS", "VDD", "VDDA"):
            for o in range(300, GW - 300, 32):
                x = XA + g * GW + o
                if (all(abs(x - x4) >= SH + M4H + SL.MW["M4"] for _, x4 in pins) and all(abs(x - f) >= 64 for f in cross[net])
                        and all(abs(x - s) >= 2 * SH + SL.MW["M4"] for s in got.values())):
                    got[net] = x
                    break
            assert net in got, f"no room for group {g}'s {net} strap"
            straps.append((got[net], net))
    b = control_block(b0.width, [(x - BUSW, net) for x, net in straps if net != "VDDA"], pin_grid)

    # The channel's tracks, top down.
    y_j = db.bot - 100  # DIN, DOUT: V2 and V3 here
    y_jog = y_j - 64  # or here: a group's two pins jog on a track each
    t0 = y_jog - 128
    order = ["RBL", None] + [n for n in b.port_x if n in bus or n in CTL_COL]
    track = {n: t0 - 64 * k for k, n in enumerate(order) if n}
    y_ct = min(track.values()) - 96  # the control's top
    dy = y_ct - b.top
    parts.append((SL.write(b.c, b.c.cell, out / "control.gds"), b.name, BUSW, dy))
    y_cb = b.bot + dy  # the macro's bottom edge
    port = {n: BUSW + x for n, x in b.port_x.items()}

    w = SL.Cell(f"ptm22_sram__wire_{rows}x{cols}")
    dest = {}
    # The bus, and each row's A and B across to it.
    reach = {}
    px = BUSW + X["pad"]
    for i, ab in enumerate(row_nets(rows)):
        f = Frame(w, i * H, i % 2 == 1)
        for net, g in zip(ab, (G_LO, G_HI)):
            yy = f.y(g)
            if net == "VSS":  # the spacer row: its gates on the row's VSS rail, up or down M2
                ye = f.y(0 if g == G_LO else H)
                w.cut("V1", px, yy)
                w.m("M2", px - M1H, min(yy, ye) - V_END, px + M1H, max(yy, ye) + V_END)
                w.cut("V2", px, ye)
                continue
            x = bus_x[net]
            w.m("M1", x - C_END, yy - M1H, px, yy + M1H)
            w.cut("V1", x, yy)
            reach[net] = max(reach.get(net, yy), yy)
    for net in bus:
        x = bus_x[net]
        w.m("M2", x - M1H, track[net] - V_END, x + M1H, reach[net] + V_END)
        dest[net] = x
    # The column lines: M2 up under the driver column, the periphery's M3
    # line carried left to it (to: where that line starts).
    to = {"PREB": (y["eg"], XA + EQ_PAD), "SAE": (gy["track"]["SAE"], XA + 60)}
    for k in range(4):
        to[f"WSEL{k}"] = (y["wg"][k], XA + k * CW + PAD_X)
        to[f"RSB{k}"] = (y["rg"][k], XA + k * CW + PAD_X)
    for net in ("CK", "CKB", "WENB"):
        to[net] = (db.tracks[net], XA + 60)
    free = [x for x in range(XA - 500, BUSW + 300, -64) if all(abs(x - p) >= 96 for p in port.values())]
    assert len(free) >= len(CTL_COL), "no room under the driver column"
    for net, x in zip(CTL_COL, free):
        yt, x1 = to[net]
        w.m("M2", x - M1H, track[net] - V_END, x + M1H, yt + V_END)
        w.cut("V2", x, yt)
        w.m("M3", x - V_END, yt - M1H, x1 + V_END, yt + M1H)
        dest[net] = x
    # RBL: up the replica column's M2.
    x = XA + cols * CW + RBL_X
    assert port["RBL"] == x or abs(port["RBL"] - x) >= 64, "RBL's port beside its line"
    w.m("M2", x - M1H, track["RBL"] - V_END, x + M1H, db.bot + V_END)
    dest["RBL"] = x
    # The tracks, the ports up to them.
    for net, yt in track.items():
        xs = (port[net], dest[net])
        w.m("M3", min(xs) - V_END, yt - M1H, max(xs) + V_END, yt + M1H)
        w.m("M2", port[net] - M1H, y_ct - 10, port[net] + M1H, yt + V_END)
        for x in set(xs):
            w.cut("V2", x, yt)
    # DIN, DOUT: on down M2, V2 and V3 onto M4, to the bottom edge.
    for i, (x, x4) in enumerate(pins):
        yv = y_jog if i % 2 else y_j
        w.m("M2", x - M1H, yv - V_END, x + M1H, db.bot + 10)
        w.cut("V2", x, yv)
        w.m("M3", min(x, x4) - V3_END, yv - M1H, max(x, x4) + V3_END, yv + M1H)
        w.cut("V3", x4, yv)
        w.m("M4", x4 - M4H, y_cb, x4 + M4H, yv + V3_END)
    grid(w, rows, cols, BUSW, gy, b, dy, straps)
    parts.append((SL.write(w, w.cell, out / "wire.gds"), w.name, 0, 0))

    bit, _ = SL.cell6t()
    bgds = SL.write(bit, bit.cell, out / "cell6t.gds")
    ly = SL.db.Layout()
    for path, *_ in parts:
        ly.read(str(path))
    ly.read(str(bgds))
    top = ly.create_cell(f"ptm22_sram__bank_{rows}x{cols}")
    for _, nm, x, yy in parts:
        top.insert(SL.db.CellInstArray(ly.cell(nm).cell_index(), SL.db.Trans(round(x), round(yy))))
    bi = ly.cell(bit.name).cell_index()
    for i in range(rows):
        for j in range(cols):
            top.insert(SL.db.CellInstArray(bi, tile(i, j, XA)))
    W = BUSW + b.width
    h_top = (rows + 2) * H - TAP_Y0
    # The pins, for the macro's views: the control's inputs on M2 and the
    # data on M4, at the bottom edge; the supplies, the M5 mains.
    pin_len = LG.PIN_LEN
    pinmap = {"box": [0, round(y_cb), W, round(h_top)], "signal": {}, "power": {}}
    for n in LG.CTL_DOWN:
        x = BUSW + b.pin_x[n]
        pinmap["signal"][n] = {"layer": "M2", "rect": [x - M1H, round(y_cb), x + M1H, round(y_cb) + pin_len], "dir": "input"}
    for x, x4 in pins:
        g, k = next((g, n) for g in range(cols // 4) for n in ("DIN", "DOUT") if XA + g * GW + db.port_x[n] == x)
        pinmap["signal"][f"{k}{g}"] = {"layer": "M4", "rect": [x4 - M4H, round(y_cb), x4 + M4H, round(y_cb) + 4 * pin_len],
                                       "dir": "input" if k == "DIN" else "output"}
    for net, yc in {net: y_cb + dy_m for net, dy_m in MAINS_Y.items()}.items():
        pinmap["power"][net] = {"layer": "M5", "rect": [BUSW, round(yc - MAIN // 2), W, round(yc + MAIN // 2)]}
    (out / f"ptm22_sram__bank_{rows}x{cols}_pins.json").write_text(json.dumps(pinmap, indent=1) + "\n")
    top.shapes(ly.layer(SL.R.BOUNDARY[1], SL.R.BOUNDARY[2])).insert(SL.db.Box(0, round(y_cb), W, round(h_top)))
    path = out / f"{top.name}.gds"
    opt = SL.db.SaveLayoutOptions()
    opt.clear_cells()
    opt.add_cell(top.cell_index())
    ly.write(str(path), opt)
    counts, _ = check_drc.drc(path)
    # For LVS: the array, the top rows and the wiring flattened; the driver
    # column, the column periphery and the control kept.
    keep = {ly.cell(nm).cell_index() for _, nm, *_ in parts if nm in (parts[0][1], cp.name, b.name)}
    for inst in list(top.each_inst()):
        if inst.cell_index not in keep:
            inst.flatten()
    ly.write(str(path.with_name(path.stem + "_lvs.gds")), opt)
    drc = "DRC did not run" if counts is None else ("clean" if not counts else ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    return path, drc, (W, round(h_top - y_cb), len(track))


def bank_netlist(rows, cols):
    """The bank's schematic: the core, its driver rows on the predecoders,
    the control; the supplies joined by the grid: VDD (the driver's logic,
    the column periphery, the control), VDDA (the array's columns, the word
    line drivers), VSS."""
    import re
    import sram_logic_layout as LG
    bottom, top, anchored = LG.control_columns()
    ctl = LG.device_netlist("ptm22_sram__control", LG.CONTROL_PINS, [top, bottom, [col for _, col in anchored]])
    xc = f"XCTL {' '.join(LG.CONTROL_PINS)} ptm22_sram__control"
    name = f"ptm22_sram__bank_{rows}x{cols}"
    core = core_netlist(rows, cols, row_nets(rows), [xc], name)
    head, body = core.split(f".subckt {name}")
    body = re.sub(r"\bVA\d+\b", "VDDA", body)
    body = re.sub(r"\bVDDAR\b", "VDDA", body)
    body = re.sub(r"\bVDD[RC]\b", "VDD", body)
    return ctl + "\n" + head + f".subckt {name}" + body


def check(c, netlist):
    out = OUT / c.name
    gds = SL.write(c, c.cell, out / f"{c.name}.gds")
    counts, problem = check_drc.drc(gds)
    drc = "DRC did not run" if counts is None else ("clean" if not counts else ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    lvs = SL.lvs(gds, netlist)
    return drc, lvs


def beside_array(block_gds, x, n):
    """The block with an n x n bitcell array placed at x, for DRC across
    their edge."""
    cell, _ = SL.cell6t()
    arr = SL.array(cell, SL.width_of(SL.B.SIZES6), n)
    arr_gds = SL.write(cell, arr, OUT / "abut" / "array.gds")
    ly = SL.db.Layout()
    ly.read(str(block_gds))
    ly.read(str(arr_gds))
    top = ly.create_cell(block_gds.stem + "_abut")
    top.insert(SL.db.CellInstArray(ly.cell(block_gds.stem).cell_index(), SL.db.Trans()))
    top.insert(SL.db.CellInstArray(ly.cell(arr.name).cell_index(), SL.db.Trans(x, 0)))
    path = OUT / "abut" / f"{top.name}.gds"
    opt = SL.db.SaveLayoutOptions()
    opt.clear_cells()
    opt.add_cell(top.cell_index())
    ly.write(str(path), opt)
    counts, _ = check_drc.drc(path)
    return "DRC did not run" if counts is None else ("clean" if not counts else ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))


def check_bank(rows, cols):
    path, drc, (bw, bh, nt) = bank_layout(rows, cols)
    flat = path.with_name(path.stem + "_lvs.gds")
    nl = bank_netlist(rows, cols)
    lvs = SL.lvs(flat, nl)
    assert nl.count("XRD PA0 PB0 WL0 ") == 1
    wrong = SL.lvs(flat, nl.replace("XRD PA0 PB0 WL0 ", "XRD PA1 PB0 WL0 "))
    assert nl.count(" VDD VSS ptm22_sram__control") == 1
    apart = SL.lvs(flat, nl.replace(" VDD VSS ptm22_sram__control", " VDDL VSS ptm22_sram__control"))
    well = nl
    for d in "ad":
        old = f"MD{cols}{d} Q{cols} QB{cols} VDDA VDDA " if d == "a" else f"MD{cols}{d} QB{cols} Q{cols} VDDA VDDA "
        assert well.count(old) == 1
        well = well.replace(old, old[:-5] + "NWC ")
    untapped = SL.lvs(flat, well)
    ok = drc == "clean" and lvs == "match" and wrong != "match" and apart != "match" and untapped != "match"
    print(f"{path.stem:26} {bw} x {bh} nm, channel {nt} tracks   DRC: {drc}   LVS: {lvs}   (row 0 on PA1: {wrong.split(' ')[0]};"
          f" the control's VDD apart: {apart.split(' ')[0]}; the replica's well apart: {untapped.split(' ')[0]})")
    return ok


def main():
    if sys.argv[1:2] == ["bank"]:
        rows, cols = (int(a) for a in (sys.argv[2:4] or ["64", "16"]))
        sys.exit(0 if check_bank(rows, cols) else 1)
    bad = 0
    n = 4
    c = rowdrv(n)
    drc, lvs = check(c, rowdrv_netlist(n))
    wrong = SL.lvs(OUT / c.name / f"{c.name}.gds", rowdrv_netlist(n).replace("w=3240n", "w=3000n"))
    abut = beside_array(OUT / c.name / f"{c.name}.gds", X["cell"], n)
    ok = drc == "clean" and lvs == "match" and wrong != "match" and abut == "clean"
    bad += not ok
    print(f"{c.name:26} row {X['cell']} x {H} nm   DRC: {drc}   LVS: {lvs}   (wrong W: {wrong.split(' ')[0]})   by the array: {abut}")

    n = 8
    c = colbands(n)
    drc, lvs = check(c, colbands_netlist(n))
    gds = OUT / c.name / f"{c.name}.gds"
    wrong = SL.lvs(gds, colbands_netlist(n).replace(f"w={CWD['eq']}n", "w=200n"))
    abut = beside_array(gds, 0, n)
    ok = drc == "clean" and lvs == "match" and wrong != "match" and abut == "clean"
    bad += not ok
    y = col_y()
    print(f"{c.name:26} {CW} per column, {-(y['r'][4] - CPP):.0f} tall   DRC: {drc}   LVS: {lvs}   (wrong W: {wrong.split(' ')[0]})   under the array: {abut}")

    c = group_test()
    drc, lvs = check(c, group_netlist())
    gds = OUT / c.name / f"{c.name}.gds"
    wrong = SL.lvs(gds, group_netlist().replace("MST TAIL SAE VSS VSS ptm22_nfet w=540n", "MST TAIL SAE VSS VSS ptm22_nfet w=500n"))
    ok = drc == "clean" and lvs == "match" and wrong != "match"
    bad += not ok
    gy = group_y(0)
    print(f"{c.name:26} {GW} per group, {-(gy['track'][TRACKS[-1]] - 32) + 200:.0f} tall   DRC: {drc}   LVS: {lvs}   (wrong W: {wrong.split(' ')[0]})")

    n = 8
    c, gy = colperiph(n)
    drc, lvs = check(c, colperiph_netlist(n))
    gds = OUT / c.name / f"{c.name}.gds"
    abut = beside_array(gds, 0, n)
    ok = drc == "clean" and lvs == "match" and abut == "clean"
    bad += not ok
    print(f"{c.name:26} {CW} per column, {-gy['bottom']:.0f} tall (with the data blocks)   DRC: {drc}   LVS: {lvs}   under the array: {abut}")

    c = replica_test(8)
    drc, lvs = check(c, replica_netlist(8))
    gds = OUT / c.name / f"{c.name}.gds"
    wrong = SL.lvs(gds, replica_netlist(8).replace("MRP4 RBL VSS", "MRP4 RBL RWL"))
    ok = drc == "clean" and lvs == "match" and wrong != "match"
    bad += not ok
    print(f"{c.name:26} {CW} x {H} per cell, k={K_REPLICA}   DRC: {drc}   LVS: {lvs}   (one cell's gate wrong: {wrong.split(' ')[0]})")

    path, drc = bank_core(8, 8)
    bad += drc != "clean"
    flat = path.with_name(path.stem + "_lvs.gds")
    lvs = SL.lvs(flat, core_netlist(8, 8))
    nl = core_netlist(8, 8)
    assert nl.count("MPGL_0_0 BL0 WL0 ") == 1
    wrong = SL.lvs(flat, nl.replace("MPGL_0_0 BL0 WL0 ", "MPGL_0_0 BL0 WL1 "))
    bad += lvs != "match" or wrong == "match"
    print(f"{path.stem:26} driver + 8x8 array + replica + RWL row + column periphery   DRC: {drc}   LVS: {lvs}   (one pass gate on the next word line: {wrong.split(' ')[0]})")
    bad += not check_bank(64, 16)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
