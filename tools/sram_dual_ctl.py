"""The two-port macro, simulated with its control as drawn: both control
strips, the group blocks and the data blocks are the transistor netlists
that sram_logic_layout.py and sram_periph_layout.py draw (and LVS against);
the cell is the 10T one. The two-port counterpart of sram_bank_ctl.py. Run
where ngspice is, from the repository's top folder:

    python3 tools/sram_dual_ctl.py [rows cols] [--pex] [--quick] [corners]     (128 128 by default)

One deck holds both ports on one clock, so a case can use either or both.
There are two clock edges. At the first both ports are disabled and every
address bit is the opposite of the one to come, so the flip-flops hold
that; the inputs then change, a setup time (SETUP) before the second edge,
which is the one measured: EN newly on, every address bit newly changed.
The cell under test (T) is at the far end of port 0's word line and bitlines
and of port 1's read word lines and read bitlines, each from that port's
drivers and periphery (the two are not the same corner of the array; each
port sees its own worst place). The lines a control drives along the array
reach T's column last, but for the sense enables, which reach it first (the
worst case for the split). On T's row the NEAR cells next to T are whole
cells, each on its own columns' bitlines (their capacitance and precharge,
for both ports); the row's other cells are their gates on the three lines.
In T's column the cell next to the periphery and U are whole; the others
are their pass gates and read stacks, their storage nodes held (they are
not accessed), so the bitlines have their leakage and capacitance. U, in
T's column on the next row, is what port 0 writes when the two ports are on
different rows.

Cases, per corner:
  port 0 alone: read a 0 and a 1; write a 0 into a 1 and a 1 into a 0; a
      write with the byte's mask off (the cell must keep its bit).
  port 1 alone: read a 0 and a 1; the same with the read stack and the
      sense amplifier's pair weak together (3 sigma between them).
  both: port 1 reads T while port 0 writes U; both read T; port 0 writes T
      while port 1 reads it (DOUT1 is then undefined: reported; T must end
      with port 0's bit, and its neighbours must keep theirs).

Results go to build/sram/dual/dual_ctl_<rows>x<cols>.json. --pex: the wires
from build/sram/dual/pex_<rows>x<cols>.json (sram_pex.py's form, the nets
named as sram_dual.py's schematic names them). --quick: tt's cases only,
no mismatch. Overrides for trials: K0=<n> K1=<n> (replica cells on),
SAE1=<a,b,c> (port 1's sense chain's NMOS), SAE1P=<n> (its first PMOS),
RWL1=<n> (replica 1's gate line: 3 as drawn, the top row's read word lines
from their driver, the cells at the driver's end; 0 a short line with no
load; 1 a line across the array loaded as a read word line is, the cells at
its far end; 2 that line out and back), ENFIX=1 (for a control strip drawn
before the clock pulse's NAND took EN from its flip-flop's master, ENQ_f1:
makes it so), ONLY=<case,case> (those cases alone). JOBS=<n> (or SRAM_JOBS
in the environment): simulations at once, 22 at most by default.
"""

import json
import math
import os
import re
import subprocess
import sys
import tempfile
from multiprocessing import Pool
from pathlib import Path

import numpy as np

os.environ["SRAM_DUAL"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent))
import rules as R  # noqa: E402
import sram_bank as BK  # noqa: E402
import sram_bank_ctl as BC  # noqa: E402
import sram_bitcell as B  # noqa: E402
import sram_logic_layout as LG  # noqa: E402
import sram_periph as S  # noqa: E402
import sram_periph_layout as PL  # noqa: E402

OUT = S.OUT / "dual"
L = R.GATE_LENGTH
T0 = 200
SEG = BC.SEG
CELL_W = PL.CW * 1e-3  # um: the 10T cell
CELL_H = S.CELL_H
MASKS = 4
K0 = 4  # replica 0's cells on (sram_dual.K0)
K1 = 2  # replica 1's (sram_dual.K1)
RWL1 = 3  # replica 1's gate line: as drawn (the top row's read word lines)
C_CELL_RBL = S.C_CELL_BL * B.SIZES10["rpg"] / B.SIZES6["pg"]  # a cell's read stack's drain on a read bitline
T_RUN = {"tt": 2600, "ss": 5200, "ff": 1800}  # ps after the clock's edge
GAP = {"tt": 700, "ss": 1600, "ff": 450}  # ps from the first clock edge to the one measured
SETUP = {"tt": 150, "ss": 350, "ff": 100}  # ps: the inputs change this long before it
NEAR = 3  # whole cells beside T on its row
STEP = 2  # ps
SKEW = B.SKEW_SIGMA / math.sqrt(2)  # the stack's and the amplifier's sigmas, 3 between them


def cell10(name, skew=0.0, side=0):
    """The 10T cell; skew: sigmas by which one read stack (side 0: RBL's, 1:
    RBLB's) is weak, shared between its two devices."""
    s = B.SIZES10
    a, p = s["pg"] * 1e-9 * S.DIFF_END, 2 * S.DIFF_END + s["pg"] * 1e-9
    ar, pr = s["rpg"] * 1e-9 * S.DIFF_END, 2 * S.DIFF_END + s["rpg"] * 1e-9
    n = "ptm22_nfet_lp"

    def dv(w, on):
        return f" delvto={skew / math.sqrt(2) * B.sigma_vth(w):.5f}" if (skew and on) else ""

    return "\n".join([
        f".subckt {name} WBL WBLB WWL RBL RBLB RWL RWL2 VDDA VSS",
        f"MPUL Q QB VDDA VDDA ptm22_pfet_lp w={s['pu']}n l={L}n",
        f"MPDL Q QB VSS VSS {n} w={s['pd']}n l={L}n",
        f"MPGL WBL WWL Q VSS {n} w={s['pg']}n l={s['lpg']}n ad={a:.4g} pd={p:.4g}",
        f"MPUR QB Q VDDA VDDA ptm22_pfet_lp w={s['pu']}n l={L}n",
        f"MPDR QB Q VSS VSS {n} w={s['pd']}n l={L}n",
        f"MPGR WBLB WWL QB VSS {n} w={s['pg']}n l={s['lpg']}n ad={a:.4g} pd={p:.4g}",
        f"MRPD RN QB VSS VSS {n} w={s['rpd']}n l={L}n" + dv(s["rpd"], side == 0),
        f"MRPG RBL RWL RN VSS {n} w={s['rpg']}n l={L}n ad={ar:.4g} pd={pr:.4g}" + dv(s["rpg"], side == 0),
        f"MRPDB RNB Q VSS VSS {n} w={s['rpd']}n l={L}n" + dv(s["rpd"], side == 1),
        f"MRPGB RBLB RWL2 RNB VSS {n} w={s['rpg']}n l={L}n ad={ar:.4g} pd={pr:.4g}" + dv(s["rpg"], side == 1),
        f".ends {name}",
    ])


def held10(name):
    """A cell that is not accessed, its storage nodes given (Q, QB): its pass gates and read stacks."""
    keep = [x for x in cell10("x").splitlines()[1:-1] if x.split()[0] in ("MPGL", "MPGR", "MRPD", "MRPG", "MRPDB", "MRPGB")]
    return "\n".join([f".subckt {name} WBL WBLB WWL RBL RBLB RWL RWL2 Q QB VSS"] + keep + [f".ends {name}"])


def group(name, skew=0.0, side=0):
    """The group block; skew: sigmas of the pair's mismatch, against the side that must fall (0: SA)."""
    text = PL.group_netlist().replace("ptm22_sram__group", name)
    if skew:
        w = PL.GD["MSN"][1]
        dv = skew * math.sqrt(2) * B.sigma_vth(w)
        dev = "MSN " if side == 0 else "MSNB "
        text = "\n".join(line + (f" delvto={dv:.5f}" if line.startswith(dev) else "") for line in text.splitlines())
    return text


def run(deck, files, timeout=7200):
    with tempfile.TemporaryDirectory(prefix="sramd_") as tmp:
        tmp = Path(tmp)
        (tmp / "deck.sp").write_text(deck.replace("@DIR@", str(tmp)))
        done = subprocess.run(["ngspice", "-b", str(tmp / "deck.sp")], capture_output=True, text=True,
                              env={"OMP_NUM_THREADS": "1", "PATH": "/usr/bin:/bin"}, timeout=timeout)
        data = {}
        for f in files:
            if not (tmp / f).exists():
                raise RuntimeError(f"{f} not written:\n{(done.stdout + done.stderr)[-3000:]}")
            data[f] = np.loadtxt(tmp / f)
        return data


def macro(corner, rows, cols, op0=None, op1=False, value=0, same_row=True, mask=True, uval=1, skew=0.0, over=None, pex=None, dout_ff=5):
    """One clock. op0: None, "read" or "write" (port 0); op1: port 1 reads T.
    value: T's bit. same_row: port 0 is on T's row (else on U's, the next).
    A write puts the opposite of what is there (T's, or U's uval). mask: the
    byte's write mask. skew: port 1's read stack and amplifier weak, sigmas
    each. over: {"k0", "k1", "sae1", "sae1p", "rwl1", "clk_tr", "probes"}."""
    over = over or {}
    k0, k1 = over.get("k0", K0), over.get("k1", K1)
    c = R.CORNERS[corner]
    vdd, vdda = c["vdd"], c["vdda"]
    P, s6, s10 = S.P, B.SIZES6, B.SIZES10
    groups = cols // 4
    g_t, j_t = groups - 1, cols - 4
    width = cols * CELL_W
    per = groups // SEG
    write = op0 == "write"
    din = (1 - value) if same_row else (1 - uval)
    t1 = T0 + GAP[corner]  # the edge measured
    t_end = t1 + T_RUN[corner]
    t_in = t1 - SETUP[corner]

    def wave(name, node, first, then):
        return f"v{name} {node} 0 {S.pwl([(0, vdd * first), (t_in, vdd * first), (t_in + 10, vdd * then)])}"

    def rc(net):
        return pex.get(net) if pex else None

    # The strips without PREB's last stage: its drivers are placed along the array below.
    g1_old = dict(LG.G1)
    if "sae1" in over:
        LG.G1["sae_chain"] = list(over["sae1"])
    if "sae1p" in over:
        LG.G1["sae_first_p"] = over["sae1p"]
    try:
        ctl, pins = {}, {}
        for port in (0, 1):
            bottom, top, _ = LG.control_columns(None, rows, port, MASKS if port == 0 else 0)
            down, up = LG.control_ports(rows, port, MASKS if port == 0 else 0)
            pins[port] = down + up
            ctl[port] = LG.device_netlist(f"ctl{port}", down + up + ["VDD", "VSS", "PREI"], [top, bottom])
            if over.get("enfix"):
                fixed = [re.sub(r"^(M\S+ \S+) ENQ (SETN|SETN_s1) ", r"\1 ENQ_f1 \2 ", x) for x in ctl[port].splitlines()]
                assert sum(a != b for a, b in zip(fixed, ctl[port].splitlines())) == 2
                ctl[port] = "\n".join(fixed)
    finally:
        LG.G1.clear()
        LG.G1.update(g1_old)
    dbn = LG.device_netlist("db", LG.DATABIT_PINS, list(LG.databit_columns()))
    grp, grw = group("grp"), group("grw", skew, value)
    if pex:
        ctl = {p: BC.with_junctions(x) for p, x in ctl.items()}
        grp, grw, dbn = (BC.with_junctions(x) for x in (grp, grw, dbn))
        for port in (0, 1):
            ctl[port] = BC.with_caps(ctl[port], pex.caps(f"XCTL{port}", BC.subckt_nets(ctl[port])[1], f"c{port}"))
    lines = S.head(corner) + [cell10("c10"), cell10("c10w", skew, value), held10("h10"), ctl[0], ctl[1], grp, grw, dbn]
    lines += [f"vqh QH 0 {vdda if value == 0 else 0}", f"vql QL 0 {0 if value == 0 else vdda}"]  # the held cells: T's opposite

    # Inputs. Port 0: row 0 (T's) or row 1 (U's), column 0 of the mux; port 1: row 0, column 0.
    hi = GAP[corner] // 2
    tr = over.get("clk_tr", 10)  # the measured edge's ramp, ps
    lines.append(f"vclk CLK 0 {S.pwl([(0, 0), (T0, 0), (T0 + 10, vdd), (T0 + hi, vdd), (T0 + hi + 10, 0), (t1, 0), (t1 + tr, vdd), (t1 + T_RUN[corner] // 2, vdd), (t1 + T_RUN[corner] // 2 + 10, 0)])}")
    na = len([p for p in pins[0] if re.fullmatch(r"A\d+", p)])
    for i in range(na):
        a0 = int(i == 0 and not same_row)
        lines += [wave(f"a{i}", f"A{i}", 1 - a0, a0), wave(f"xa{i}", f"XA{i}", 1, 0)]
    lines += [wave("en", "EN", 0, int(bool(op0))), wave("we", "WE", int(not write), int(write)), wave("xen", "XEN", 0, int(bool(op1)))]
    for m in range(MASKS):
        wm = int(mask or m != MASKS - 1)
        lines.append(wave(f"wm{m}", f"WM{m}", 1 - wm, wm))
    lines.append("xctl0 " + " ".join(pins[0]) + " VDD VSS PREI ctl0")
    lines.append("xctl1 CLK " + " ".join("X" + p for p in pins[1][1:]) + " VDD VSS XPREI ctl1")

    # The lines along the array, each a ladder; T's column on the far node.
    def pre_line(tag, pre, prei, inst):
        out, far = BC.ladder(tag, pre, width, [], rc(pre))
        lad, _ = BC.ladder(tag + "i", prei, width, [], pex.inner(inst, "PREI") if pex else None)
        out += lad
        wn = LG.G["pre_chain"][-1] // LG.PRE_DRIVERS
        for i in range(LG.PRE_DRIVERS):
            node = min(SEG, (i * SEG) // LG.PRE_DRIVERS + 1)
            out += BK.inv(f"X{tag}D{i}", f"{tag}i_{node}", f"{tag}_{node}", wn, round(1.5 * wn))
        return out, far

    lad, preb = pre_line("pre", "PREB", "PREI", "XCTL0")
    lines += lad
    lad, xpreb = pre_line("xpre", "XPREB", "XPREI", "XCTL1")
    lines += lad

    def at(tag, j):
        return f"{tag}_{min(SEG, j * SEG // cols + 1)}"

    for j in range(cols - 1):
        lines += [BC.gl(f"MPEO{j}", at("pre", j), P["eq"], "p"), BC.gl(f"MXEO{j}", at("xpre", j), P["eq"], "p")]
    sa = [("n", P["sa_tail"]), ("p", BK.G["iso"]), ("p", BK.G["iso"])]
    ck = [("p", 180), ("p", 180), ("n", 180), ("n", 180)]
    long_lines = {"SAE": sa, "XSAE": sa, "CK": ck, "CKB": ck}
    for k in range(4):
        long_lines[f"RSB{k}"] = long_lines[f"XRSB{k}"] = [("p", P["rmux"])] * 2
        long_lines[f"WSEL{k}"] = [("n", PL.CWD["wmux"])] * 2
    far = {}
    for net, gates in long_lines.items():
        loads = [BC.gl(f"ML{net}{{i}}_{g}_{m}", "{n}", w, kind) for g in range(per) for m, (kind, w) in enumerate(gates)]
        lad, far[net] = BC.ladder(net.lower(), net, width, loads, rc(net))
        lines += lad
    # The write strobes: a byte's groups each; the last byte's is T's.
    wen = [("p", 240), ("n", 120), ("p", 240), ("n", 120)]
    gpb = groups // MASKS
    for m in range(MASKS):
        net = f"WENB{m}"
        loads = [BC.gl(f"ML{net}{{i}}_{g}_{q}", "{n}", w, kind) for g in range(max(1, gpb // SEG)) for q, (kind, w) in enumerate(wen)]
        lad, far[net] = BC.ladder(net.lower(), net, width * (m + 1) / MASKS, loads, rc(net))
        lines += lad

    # The predecoders' lines up the driver columns: each its wire and its rows' NAND2s.
    wire_c = S.C_PER_UM * rows * CELL_H
    npb = rows // 8
    for x in ("", "X"):
        used = {f"{x}PA0": 1, f"{x}PB0": 2 if x == "" else 1, f"{x}PA1": 1 if x == "" else 0}  # NAND2s drawn below
        for line in [f"{x}PA{i}" for i in range(8)] + [f"{x}PB{i}" for i in range(npb)]:
            c_line = rc(line)["c_ff"] * 1e-3 if rc(line) else wire_c
            lines.append(f"c{line} {line} VSS {c_line:.4g}p")
            n_rows = npb if "PA" in line else 8
            for i in range(n_rows - used.get(line, 0)):
                lines += [BC.gl(f"MLR{line}{i}n", line, BK.G["row_nand_n"], "n"), BC.gl(f"MLR{line}{i}p", line, BK.G["row_nand_p"], "p")]

    # T's row. Port 0's word line and port 1's two read word lines (joined at
    # their driver), each across the array; T at the far end of all three.
    def seg(net, n, default_c):
        v = rc(net)
        return (v["r_ohm"] / n, v["c_ff"] * 1e-3 / n) if v else (S.R_PER_UM * default_c, S.C_PER_UM * default_c)

    lines += BK.nand2("XRN", "PA0", "PB0", "DEC", BK.G["row_nand_n"], BK.G["row_nand_p"]) + S.wl_driver("XWD", "DEC", "WT0")
    lines += BK.nand2("XXN", "XPA0", "XPB0", "XDEC", BK.G["row_nand_n"], BK.G["row_nand_p"]) + S.wl_driver("XXD", "XDEC", "XLD")
    r_w, c_w = seg("WL0", cols, CELL_W)
    r_x, c_x = seg("XL0", cols, CELL_W)
    if rc("XL0"):  # the net is both lines (its resistance theirs side by side, with their strap)
        r_x, c_x = 2 * r_x, c_x / 2
    c_bl = rows * (S.C_PER_UM * CELL_H * 1e-12 + S.C_CELL_BL)
    c_rbl = rows * (S.C_PER_UM * CELL_H * 1e-12 + C_CELL_RBL)
    if rc(f"BL{j_t}"):
        c_bl = rc(f"BL{j_t}")["c_ff"] * 1e-15 + rows * S.C_CELL_BL
    if rc(f"XB{j_t}"):
        c_rbl = rc(f"XB{j_t}")["c_ff"] * 1e-15 + rows * C_CELL_RBL
    for j in range(cols):
        a = {"w": f"WT{j}", "a": "XLD" if j == 0 else f"XLA{j}", "b": "XLD" if j == 0 else f"XLB{j}"}
        b = {"w": f"WT{j + 1}", "a": f"XLA{j + 1}", "b": f"XLB{j + 1}"}
        for q, (r_, c_) in (("w", (r_w, c_w)), ("a", (r_x, c_x)), ("b", (r_x, c_x))):
            lines += [f"rt{q}{j} {a[q]} {b[q]} {r_:.3f}", f"ct{q}{j} {b[q]} VSS {c_:.4g}p"]
        if j == cols - 1:
            lines.append(f"xt WBL{rows} WBLB{rows} {b['w']} XB{rows} XBB{rows} {b['a']} {b['b']} VDDA VSS c10w")
            continue
        if j < cols - 1 - NEAR:  # only its gates
            lines += [BK.gate_load(f"MGW{j}{q}", b["w"], s6["pg"], lp=True, l=s6["lpg"]) for q in "ab"]
            lines += [BK.gate_load(f"MGX{j}{q}", b[q], s10["rpg"], lp=True) for q in "ab"]
            continue
        lines.append(f"xw{j} BO{j} BBO{j} {b['w']} XO{j} XOB{j} {b['a']} {b['b']} VDDA VSS c10")
        lines += [f"cvw{j} BO{j} VSS {c_bl:.4g}", f"cvwb{j} BBO{j} VSS {c_bl:.4g}", f"cvx{j} XO{j} VSS {c_rbl:.4g}", f"cvxb{j} XOB{j} VSS {c_rbl:.4g}",
                  S.mos(f"MPW{j}", f"BO{j}", at("pre", j), "VDD", "p", P["pre"]), S.mos(f"MPWB{j}", f"BBO{j}", at("pre", j), "VDD", "p", P["pre"]),
                  S.mos(f"MXW{j}", f"XO{j}", at("xpre", j), "VDD", "p", P["pre"]), S.mos(f"MXWB{j}", f"XOB{j}", at("xpre", j), "VDD", "p", P["pre"])]
    wl_far, xl_far = f"WT{cols}", f"XLA{cols}"
    # U's row: port 0's word line with its cells' gates, U at its far end; its read word lines are off.
    lines += BK.nand2("XUN", "PA1", "PB0", "UDEC", BK.G["row_nand_n"], BK.G["row_nand_p"]) + S.wl_driver("XUD", "UDEC", "WU")
    loads = [BK.gate_load(f"MLWU{{i}}_{q}", "{n}", s6["pg"], lp=True, l=s6["lpg"]) for q in range(2 * cols // SEG)]
    lad, wu_far = BC.ladder("wu", "WU", width, loads, rc("WL1"))
    lines += lad

    # T's column: both pairs of bitlines, every cell; U next to T on port 0's
    # bitlines, at the near end of port 1's.
    for name, net in (("WBL", f"BL{j_t}"), ("WBLB", f"BLB{j_t}"), ("XB", f"XB{j_t}"), ("XBB", f"XBB{j_t}")):
        v = rc(net)
        lines += S.bit_line(rows, name, CELL_H, r=v["r_ohm"] / rows if v else None, c=v["c_ff"] * 1e-3 / rows if v else None)
    lines.append(f"xc1 WBL1 WBLB1 VSS XB{rows - 1} XBB{rows - 1} VSS VSS VDDA VSS c10")
    for i in range(2, rows - 1):
        lines.append(f"xc{i} WBL{i} WBLB{i} VSS XB{rows - i} XBB{rows - i} VSS VSS QH QL VSS h10")
    lines.append(f"xu WBL{rows - 1} WBLB{rows - 1} {wu_far} XB1 XBB1 VSS VSS VDDA VSS c10")
    for x, pre, mo, wsel in (("WBL", preb, "MO", True), ("XB", xpreb, "XMO", False)):
        t = "" if wsel else "X"
        bl, blb = f"{x}0", ("WBLB0" if wsel else "XBB0")
        wd = "WD" if wsel else "XWD"
        lines += [S.mos(f"M{t}PB", bl, pre, "VDD", "p", P["pre"]), S.mos(f"M{t}PBB", blb, pre, "VDD", "p", P["pre"]),
                  S.mos(f"M{t}PE", bl, pre, blb, "p", P["eq"]),
                  S.mos(f"M{t}RL", bl, far[f"{t}RSB0"], mo, "p", P["rmux"]), S.mos(f"M{t}RR", blb, far[f"{t}RSB0"], mo + "B", "p", P["rmux"]),
                  S.mos(f"M{t}WL", bl, far["WSEL0"] if wsel else "VSS", wd, "n", PL.CWD["wmux"]),
                  S.mos(f"M{t}WR", blb, far["WSEL0"] if wsel else "VSS", wd + "B", "n", PL.CWD["wmux"])]
        cb = c_bl if wsel else c_rbl
        for m in range(1, 4):
            go = f"{t}GO{m}"
            lines += [f"c{go} {go} VSS {cb:.4g}", f"c{go}b {go}B VSS {cb:.4g}",
                      S.mos(f"M{t}PG{m}", go, pre, "VDD", "p", P["pre"]), S.mos(f"M{t}PGB{m}", go + "B", pre, "VDD", "p", P["pre"]),
                      S.mos(f"M{t}RG{m}", go, far[f"{t}RSB{m}"], mo, "p", P["rmux"]), S.mos(f"M{t}RGB{m}", go + "B", far[f"{t}RSB{m}"], mo + "B", "p", P["rmux"]),
                      S.mos(f"M{t}WG{m}", go, far[f"WSEL{m}"] if wsel else "VSS", wd, "n", PL.CWD["wmux"]),
                      S.mos(f"M{t}WGB{m}", go + "B", far[f"WSEL{m}"] if wsel else "VSS", wd + "B", "n", PL.CWD["wmux"])]
    # The group and data blocks. Port 1's write parts are tied off as the macro ties them.
    lines.append("xg0 MO MOB WD WDB SAE WG WGB DOUTN DOUTP VDD VSS grp")
    lines.append(f"xdb0 DIN DOUT0 WG WGB DOUTN DOUTP {far['CK']} {far['CKB']} {far[f'WENB{MASKS - 1}']} VDD VSS db")
    lines.append("xg1 XMO XMOB XWD XWDB XSAE XWG XWGB XDOUTN XDOUTP VDD VSS grw")
    lines.append("xdb1 VSS DOUT1 XWG XWGB XDOUTN XDOUTP VSS VDD VDD VDD VSS db")
    lines += [wave("din", "DIN", 1 - din, din), f"cdout0 DOUT0 VSS {dout_ff}f", f"cdout1 DOUT1 VSS {dout_ff}f"]
    if pex:
        inner = ("MO", "MOB", "WD", "WDB", "WG", "WGB", "DOUTN", "DOUTP")
        lines += pex.caps("XCP0", [(n, f"{n}{g_t}") for n in inner], "t0")
        lines += pex.caps("XCP1", [("X" + n, f"{n}{groups - 1 - g_t}") for n in inner], "t1")
        for node, net in (("DOUT0", f"DOUT{g_t}"), ("DOUT1", f"DOUT1_{g_t}")):
            if rc(net):
                lines.append(f"cpx{node} {node} VSS {rc(net)['c_ff']:.4g}f")

    # Replica 0: RA, the replica row's driver, RWL across the array (the top
    # row's cells' pass gates), RBL with k0 cells on at its far end, its
    # precharge on PREB's far end.
    for x in ("", "X"):
        c_ra = rc(f"{x}RA")["c_ff"] * 1e-3 if rc(f"{x}RA") else wire_c
        lines.append(f"c{x}ra {x}RA VSS {c_ra:.4g}p")
    lines += BK.nand2("XRRN", "RA", "RA", "RDEC", BK.G["row_nand_n"], BK.G["row_nand_p"]) + S.wl_driver("XRWD", "RDEC", "RWL0")
    r_seg, c_seg = seg("RWL", cols, CELL_W)
    for j in range(cols):
        lines += [f"rrw{j} RWL{j} RWL{j + 1} {r_seg:.3f}", f"crw{j} RWL{j + 1} VSS {c_seg:.4g}p",
                  BK.gate_load(f"MRG{j}a", f"RWL{j + 1}", s6["pg"], lp=True, l=s6["lpg"]),
                  BK.gate_load(f"MRG{j}b", f"RWL{j + 1}", s6["pg"], lp=True, l=s6["lpg"])]
    v = rc("RBL")
    lines += S.bit_line(rows, "RBX", CELL_H, r=v["r_ohm"] / rows if v else None, c=v["c_ff"] * 1e-3 / rows if v else None)
    for i in range(1, rows + 1):
        g = f"RWL{cols}" if i > rows - k0 else "VSS"
        a, pd = s6["pg"] * 1e-9 * S.DIFF_END, 2 * S.DIFF_END + s6["pg"] * 1e-9
        if g == "VSS" and i % 8:  # an off cell: its drain on the line (one in eight is drawn, as eight)
            continue
        m = "" if g != "VSS" else " m=8"
        lines += [f"MRP{i} RBX{i} {g} RQ{i} VSS ptm22_nfet_lp w={s6['pg']}n l={s6['lpg']}n ad={a:.4g} pd={pd:.4g}{m}",
                  f"MRD{i} RQ{i} VDDA VSS VSS ptm22_nfet_lp w={s6['pd']}n l={L}n{m}"]
    lines += [S.mos("MPRB", "RBX0", preb, "VDD", "p", P["pre"]), "rrbl RBX0 RBL 10"]
    # Replica 1: XRA, the driver column's spare row, a short line (M3, then
    # M2 up the column from the cells that are on) to k1 read stacks at the
    # far end of XRBL from the strip, where its precharge and sense chain are.
    lines += BK.nand2("XXRN", "XRA", "XRA", "XRDEC", BK.G["row_nand_n"], BK.G["row_nand_p"]) + S.wl_driver("XXRWD", "XRDEC", "XRWL0")
    v = rc("XRWL")
    len_um = (rows - k1) * CELL_H + 1.0
    if over.get("rwl1", RWL1) == 3:
        # As drawn: the top row's read word lines, a row's load, from this
        # driver; the replica's cells on an M2 line from the driver's end.
        r3, c3 = seg("XRWL", cols, CELL_W)
        if not v:
            r3, c3 = r_x / 2, 2 * c_x
        a = "XRWL0"
        for j in range(cols):
            b = f"XRWT{j + 1}"
            lines += [f"rxrt{j} {a} {b} {r3:.3f}", f"cxrt{j} {b} VSS {c3:.4g}p",
                      BK.gate_load(f"MXRT{j}a", b, s10["rpg"], lp=True), BK.gate_load(f"MXRT{j}b", b, s10["rpg"], lp=True)]
            a = b
        lines.append(f"rxrw XRWL0 XRWL1 {S.R_PER_UM * len_um:.3f}")
        v = None
    elif over.get("rwl1", RWL1):
        n = cols * over["rwl1"]
        a = "XRWL0"
        for j in range(n):
            b = f"XRWT{j + 1}"
            lines += [f"rxrt{j} {a} {b} {r_x:.3f}", f"cxrt{j} {b} VSS {c_x:.4g}p", BK.gate_load(f"MXRT{j}", b, s10["rpg"], lp=True)]
            a = b
        lines.append(f"rxrw {a} XRWL1 1")
    else:
        lines += [f"rxrw XRWL0 XRWL1 {v['r_ohm'] if v else S.R_PER_UM * len_um:.3f}"]
    lines += [f"cxrw XRWL1 VSS {v['c_ff'] * 1e-3 if v else S.C_PER_UM * len_um:.4g}p"]
    v = rc("XRBL")
    lines += S.bit_line(rows, "XRBX", CELL_H, r=v["r_ohm"] / rows if v else None, c=v["c_ff"] * 1e-3 / rows if v else None)
    for i in range(1, rows + 1):
        g = "XRWL1" if i > rows - k1 else "VSS"
        a, pd = s10["rpg"] * 1e-9 * S.DIFF_END, 2 * S.DIFF_END + s10["rpg"] * 1e-9
        if g == "VSS" and i % 8:
            continue
        m = "" if g != "VSS" else " m=8"
        lines += [f"MXRP{i} XRBX{i} {g} XRQ{i} VSS ptm22_nfet_lp w={s10['rpg']}n l={PL.GL}n ad={a:.4g} pd={pd:.4g}{m}",
                  f"MXRD{i} XRQ{i} VDDA VSS VSS ptm22_nfet_lp w={s10['rpd']}n l={L}n{m}"]
    lines.append("rxrbl XRBX0 XRBL 10")

    def bit(inst, b):
        return [f"v({inst}.Q)={vdda if b else 0}", f"v({inst}.QB)={0 if b else vdda}"]

    ic = bit("xt", value) + bit("xu", uval)
    ic += bit("xc1", 1 - value)
    for j in range(cols - 1 - NEAR, cols - 1):
        ic += bit(f"xw{j}", j % 2)
    for x in ("xctl0", "xctl1"):
        ic += [f"v({x}.WLL)=0", f"v({x}.WLLB)={vdd}", f"v({x}.WLEN)=0", f"v({x}.WLENB)={vdd}", f"v({x}.DONEN)={vdd}"]
        ic += [f"v({x}.ENQ)=0", f"v({x}.ENQ_s)={vdd}", f"v({x}.ENB)={vdd}"]  # disabled before the first edge too
    q0 = (1 - value) if same_row else (1 - uval)  # each output starts at the opposite of what a read finds
    ic += [f"v(xdb0.QL)={vdd * q0}", f"v(xdb0.QLB)={vdd * (1 - q0)}", f"v(xdb1.QL)={vdd * (1 - value)}", f"v(xdb1.QLB)={vdd * value}"]
    names = {"clk": "v(CLK)", "wl": f"v({wl_far})", "wu": f"v({wu_far})", "bl": "v(WBL0)", "blb": "v(WBLB0)", "sae": "v(SAE)",
             "sa": "v(xg0.SA)", "sab": "v(xg0.SAB)", "dout0": "v(DOUT0)", "rbl": "v(RBL)",
             "xl": f"v({xl_far})", "xb": "v(XB0)", "xbb": "v(XBB0)", "xsae": "v(XSAE)", "xsa": "v(xg1.SA)", "xsab": "v(xg1.SAB)",
             "dout1": "v(DOUT1)", "xrbl": "v(XRBL)", "xbf": f"v(XB{rows})", "xbbf": f"v(XBB{rows})",
             "tq": "v(xt.Q)", "tqb": "v(xt.QB)", "uq": "v(xu.Q)", "uqb": "v(xu.QB)",
             "nq": f"v(xw{cols - 2}.Q)", "nqb": f"v(xw{cols - 2}.QB)", "cq": "v(xc1.Q)", "cqb": "v(xc1.QB)",
             "pa": "v(PA0)" if same_row else "v(PA1)", "wl0": "v(WT0)" if same_row else "v(WU)", "preb": f"v({preb})",
             "xpa": "v(XPA0)", "xl0": "v(XLD)", "xpreb": f"v({xpreb})", "xrwl": "v(XRWL1)",
             "ivdd": "i(vdd)", "ivdda": "i(vdda)"}
    names.update({f"probe:{n}": f"v({n})" for n in over.get("probes", ())})
    lines += [".ic " + " ".join(ic), ".control", "option rshunt=1e12", "option klu", f"tran {STEP}p {t_end}p",
              f"wrdata @DIR@/w.txt {' '.join(names.values())}", ".endc", ".end"]
    d = run("\n".join(lines), ["w.txt"])["w.txt"]
    t = d[:, 0] * 1e12
    return t, {k: d[:, 2 * i + 1] for i, k in enumerate(names)}, vdd, vdda, t_end


def case(job):
    """One case, measured."""
    corner, rows, cols, name, kw = job
    try:
        t, v, vdd, vdda, t_end = macro(corner, rows, cols, **kw)
    except Exception as e:  # one case that does not run must not lose the others
        return {"corner": corner, "case": name, "ok": False, "error": str(e)[-400:]}
    op0, op1, value = kw.get("op0"), kw.get("op1", False), kw.get("value", 0)
    same, mask, uval = kw.get("same_row", True), kw.get("mask", True), kw.get("uval", 1)
    X = S.crossing
    t_clk = X(t, v["clk"], vdd / 2, True, T0 + GAP[corner] - 50)
    out = {"corner": corner, "case": name}

    def rel(x):
        return round(x - t_clk, 1) if x is not None else None

    def stored(q, qb):
        return int(v[q][-1] > v[qb][-1])

    end = {"T": stored("tq", "tqb"), "U": stored("uq", "uqb"), "row": stored("nq", "nqb"), "col": stored("cq", "cqb")}
    want = {"T": value, "U": uval, "row": (cols - 2) % 2, "col": 1 - value}
    if op0 == "write" and mask:
        want["T" if same else "U"] = (1 - value) if same else (1 - uval)
    out["cells_ok"] = bool(all(end[k] == want[k] for k in end))
    if not (op0 == "write" and same and mask):  # the low node's bump (a read's disturb)
        out["t_cell_low_mv"] = round(1e3 * float(np.max(np.minimum(v["tq"], v["tqb"])[t > t_clk])), 1)
    ok = out["cells_ok"]
    if op0:
        wl = v["wl"] if same else v["wu"]
        t_wl = X(t, wl, vdda / 2, True, t_clk)
        out["clk_to_wl_ps"] = rel(t_wl)
        out["clk_to_pa_ps"], out["clk_to_wl_near_ps"] = rel(X(t, v["pa"], vdd / 2, True, t_clk)), rel(X(t, v["wl0"], vdda / 2, True, t_clk))
        out["clk_to_rbl_ps"] = rel(X(t, v["rbl"], vdd / 2, False, t_clk))
        if op0 == "read":
            e = value if same else uval
            t_sae = X(t, v["sae"], vdd / 2, True, t_clk)
            split = float(np.interp(t_sae, t, v["sab"] - v["sa"])) * (1 if e == 0 else -1) if t_sae else None
            t_q = X(t, v["dout0"], vdd / 2, e == 1, t_clk)
            good = bool(t_q) and bool((v["dout0"][-1] > vdd / 2) == bool(e))
            out.update({"clk_to_sae_ps": rel(t_sae), "split0_mv": round(split * 1e3, 1) if split is not None else None,
                        "clk_to_dout0_ps": rel(t_q), "read0_ok": good})
            ok = ok and good
            t_off = X(t, wl, 0.1 * vdda, False, t_sae) if t_sae else None
        else:
            q, qb = ("tq", "tqb") if same else ("uq", "uqb")
            new = (1 - value) if same else (1 - uval)
            d = (v[q] - v[qb]) * (1 if new else -1)
            t_flip = X(t, d, 0, True, t_clk) if mask else None
            t_drop = X(t, wl, vdda / 2, False, t_wl) if t_wl else None
            out.update({"write_slack_ps": round(t_drop - t_flip, 1) if (t_flip and t_drop) else None})
            if mask:
                ok = ok and bool(t_flip)
            t_off = X(t, wl, 0.1 * vdda, False, t_wl) if t_wl else None
        t_pre = X(t, np.minimum(v["bl"], v["blb"]), 0.95 * vdd, True, t_off) if t_off else None
        out["cycle0_ps"] = rel(t_pre)
        ok = ok and t_pre is not None
    if op1:
        t_xl = X(t, v["xl"], vdda / 2, True, t_clk)
        t_sae = X(t, v["xsae"], vdd / 2, True, t_clk)
        split = float(np.interp(t_sae, t, v["xsab"] - v["xsa"])) * (1 if value == 0 else -1) if t_sae else None
        t_q = X(t, v["dout1"], vdd / 2, value == 1, t_clk)
        good = bool(t_q) and bool((v["dout1"][-1] > vdd / 2) == bool(value))
        t_off = X(t, v["xl"], 0.1 * vdda, False, t_sae) if t_sae else None
        t_pre = X(t, np.minimum(v["xb"], v["xbb"]), 0.95 * vdd, True, t_off) if t_off else None
        out["clk_to_xpa_ps"], out["clk_to_xl_near_ps"] = rel(X(t, v["xpa"], vdd / 2, True, t_clk)), rel(X(t, v["xl0"], vdda / 2, True, t_clk))
        out["clk_to_xrwl_ps"], out["clk_to_xrbl_ps"] = rel(X(t, v["xrwl"], vdda / 2, True, t_clk)), rel(X(t, v["xrbl"], vdd / 2, False, t_clk))
        out.update({"clk_to_xl_ps": rel(t_xl), "clk_to_xsae_ps": rel(t_sae), "split1_mv": round(split * 1e3, 1) if split is not None else None,
                    "clk_to_dout1_ps": rel(t_q), "dout1_end": int(v["dout1"][-1] > vdd / 2), "read1_ok": good, "cycle1_ps": rel(t_pre)})
        if not (op0 == "write" and same and mask):  # reading the word being written: undefined
            ok = ok and good and t_pre is not None
        else:
            ok = ok and t_pre is not None
    out["energy_fj"] = round((S.energy(t, v["ivdd"], vdd, t_clk, t_end) + S.energy(t, v["ivdda"], vdda, t_clk, t_end)) * 1e3, 1)
    out["ok"] = bool(ok)
    return out


def cases(quick=False):
    c = []
    for b in (0, 1):
        c.append((f"p0_read{b}", dict(op0="read", value=b)))
        c.append((f"p0_write{1 - b}", dict(op0="write", value=b)))
        c.append((f"p1_read{b}", dict(op1=True, value=b)))
        if not quick:
            c.append((f"p1_read{b}_3sigma", dict(op1=True, value=b, skew=SKEW)))
        c.append((f"p1_read{b}_p0_write_other", dict(op0="write", op1=True, value=b, same_row=False, uval=b)))
        c.append((f"p1_read{b}_p0_read_same", dict(op0="read", op1=True, value=b)))
        c.append((f"p1_read{b}_p0_write_same", dict(op0="write", op1=True, value=b)))
    c.append(("p0_write_masked", dict(op0="write", value=1, mask=False)))
    return c


def main():
    argv = sys.argv[1:]
    post, quick = "--pex" in argv, "--quick" in argv
    over = {}
    only = None
    n_jobs = int(os.environ.get("SRAM_JOBS", 0)) or min(max(1, (os.cpu_count() or 2) - 2), 22)
    for a in [a for a in argv if "=" in a]:
        k, val = a.split("=")
        if k == "ONLY":
            only = val.split(",")
            continue
        if k == "JOBS":
            n_jobs = max(1, int(val))
            continue
        over[k.lower()] = [int(x) for x in val.split(",")] if "," in val else int(val)
    argv = [a for a in argv if not a.startswith("--") and "=" not in a]
    nums = [int(a) for a in argv if a.isdigit()]
    rows, cols = (nums + [128, 128][len(nums):])[:2]
    corners = [a for a in argv if a in R.CORNERS] or (["tt"] if quick else list(R.CORNERS))
    pex = BC.Pex(OUT / f"pex_{rows}x{cols}.json") if post else None
    jobs = []
    for corner in corners:
        for name, kw in cases(quick):
            if only and name not in only:
                continue
            jobs.append((corner, rows, cols, name, dict(kw, over=over, pex=pex)))
    with Pool(min(len(jobs), n_jobs)) as pool:
        results = pool.map(case, jobs, chunksize=1)
    for corner in corners:
        r = {x["case"]: x for x in results if x["corner"] == corner}
        g = lambda n, k: r.get(n, {}).get(k)  # noqa: E731
        bad = [n for n, x in r.items() if not x["ok"]]
        print(f"{corner}: clk to DOUT0 {g('p0_read0', 'clk_to_dout0_ps')}/{g('p0_read1', 'clk_to_dout0_ps')} ps, "
              f"DOUT1 {g('p1_read0', 'clk_to_dout1_ps')}/{g('p1_read1', 'clk_to_dout1_ps')} ps; "
              f"split0 {g('p0_read0', 'split0_mv')}/{g('p0_read1', 'split0_mv')} mV, split1 {g('p1_read0', 'split1_mv')}/{g('p1_read1', 'split1_mv')} mV; "
              f"cycle0 {g('p0_read0', 'cycle0_ps')} (write {g('p0_write0', 'cycle0_ps')}) ps, cycle1 {g('p1_read0', 'cycle1_ps')} ps; "
              f"write slack {g('p0_write0', 'write_slack_ps')}/{g('p0_write1', 'write_slack_ps')} ps; "
              f"energy read0 {g('p0_read0', 'energy_fj')} write0 {g('p0_write0', 'energy_fj')} read1 {g('p1_read0', 'energy_fj')} fJ; "
              f"failed: {', '.join(bad) or 'none'}", flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    tag = ("_pex" if post else "") + "".join(f"_{k}{'-'.join(map(str, v)) if isinstance(v, list) else v}" for k, v in sorted(over.items()))
    tag += ("_" + "_".join(corners) if len(corners) < len(R.CORNERS) else "") + ("_only" if only else "")
    path = OUT / f"dual_ctl_{rows}x{cols}{tag}.json"
    path.write_text(json.dumps(results, indent=1, default=float) + "\n")
    print(f"wrote {path.relative_to(S.ROOT)}", flush=True)
    return 0 if all(x["ok"] for x in results) else 1


if __name__ == "__main__":
    sys.exit(main())
