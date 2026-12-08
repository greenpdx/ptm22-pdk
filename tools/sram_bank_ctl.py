"""One bank, simulated with its control as drawn: the control strip, the
group block and the data block are the transistor netlists that
sram_logic_layout.py and sram_periph_layout.py draw (and LVS against), not
the idealized control of sram_bank.py. Run where ngspice is, from the
repository's top folder:

    python3 tools/sram_bank_ctl.py [rows cols k]      (64 128 3 by default, mux 4; k replica cells)

The column under test is the far one from the control (the last group's
first column), so the long lines the control drives from the strip's left
(CK and CKB, WENB, the column selects) reach it last, and SAE, driven from
the right end under the replica, reaches it first; its cell is the far end of the
word line and of the bitline. The other columns are their bitlines'
capacitance with their precharge, and their gates on the control's lines.
Address 0 is read (a 0) and written (a 0 into a 1); DIN comes through the
data block's flip-flop, DOUT out of its latch.

It reports, per corner, what sram_bank.py does: clock to word line, to SAE,
the split at SAE, clock to DOUT, the cycle, whether the write lands and
with what slack, and the energy of each.
"""

import json
import re
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rules as R  # noqa: E402
import sram_bank as BK  # noqa: E402
import sram_bitcell as B  # noqa: E402
import sram_logic_layout as LG  # noqa: E402
import sram_periph as S  # noqa: E402
import sram_periph_layout as PL  # noqa: E402

OUT = BK.OUT
L = R.GATE_LENGTH
T0 = 200
SEG = 8  # segments of each long line's RC ladder


class Pex:
    """The layout's wires (sram_pex.py): net -> c_ff, r_ohm. Names are as
    LVS gives them, upper case; a block's inner nets are its instance's
    name, a dot, the net."""

    def __init__(self, path):
        self.d = {k.upper(): v for k, v in json.loads(Path(path).read_text()).items()}
        self.used = set()

    def get(self, *names):
        for n in names:
            v = self.d.get(n.upper())
            if v:
                self.used.add(n.upper())
                return v
        return None

    def inner(self, inst, net):
        return self.get(*[f"{i}{s}{net}" for i in (inst, inst[1:]) for s in (".", ":", "/")])

    def caps(self, inst, nets, tag):
        """Capacitors to VSS on these nets, from the block instance's nets."""
        out = []
        for n in nets:
            v = self.inner(inst, n[1]) if isinstance(n, tuple) else self.inner(inst, n)
            node = n[0] if isinstance(n, tuple) else n
            if v:
                out.append(f"cpx{tag}_{node} {node} VSS {v['c_ff']:.4g}f")
        return out


def with_junctions(text, ext_nm=72):
    """Each transistor line without diffusion areas gets its source and
    drain: an island's, w by ext_nm (the gate's edge to the diffusion's)."""
    out = []
    for line in text.splitlines():
        m = re.match(r"^M\S+ .* w=(\d+)n l=\S+$", line)
        if m and "ad=" not in line:
            w, e = int(m.group(1)) * 1e-9, ext_nm * 1e-9
            a, p = w * e, 2 * (w + e)
            line += f" ad={a:.4g} as={a:.4g} pd={p:.4g} ps={p:.4g}"
        out.append(line)
    return "\n".join(out)


def subckt_nets(text):
    """A subcircuit's pins and its other nets."""
    lines = text.splitlines()
    pins = lines[0].split()[2:]
    nets = set()
    for line in lines[1:]:
        if line.startswith("M"):
            nets.update(line.split()[1:4])
    return pins, sorted(nets - set(pins) - {"VDD", "VSS", "VDDA"})


def with_caps(text, caps):
    lines = text.splitlines()
    return "\n".join(lines[:-1] + caps + lines[-1:])


def ladder(name, start, length_um, loads, rc=None):
    """An M3 line from node start, SEG segments; loads: lines to hang on each
    segment's end, given the node as {n}. Returns the lines and the far node.
    rc: the line's extracted {r_ohm, c_ff}, if not the minimum wire's."""
    r = S.R_PER_UM * length_um / SEG if rc is None else rc["r_ohm"] / SEG
    c = S.C_PER_UM * length_um / SEG if rc is None else rc["c_ff"] * 1e-3 / SEG
    out, a = [], start
    for i in range(SEG):
        b = f"{name}_{i + 1}"
        out += [f"r{name}{i} {a} {b} {r:.2f}", f"c{name}{i} {b} VSS {c:.4g}p"]
        out += [ld.format(n=b, i=i) for ld in loads]
        a = b
    return out, a


def gl(name, node, w, kind):
    return BK.gate_load(name, node, w, kind)


def bank(corner, rows, cols, write, k=BK.REPLICA_K, probes=(), pex=None, dout_ff=5, value=0, en="high"):
    """pex: a Pex, for the post-layout run: every modelled wire as the
    layout has it, every block's inner nets their wires' capacitance, the
    blocks' transistors their diffusion. dout_ff: DOUT's load; value: the
    bit a read finds (DOUT starts at its opposite). en: EN held "high",
    raised 200 ps before the clock ("rise"), or held "low"."""
    c = R.CORNERS[corner]
    vdd, vdda = c["vdd"], c["vdda"]
    P = S.P
    s6 = B.SIZES6
    groups = cols // 4
    g_t = groups - 1  # the group under test
    width = cols * S.CELL_W  # um
    per = groups // SEG  # groups per ladder segment (the far group is the one under test)

    def rc(net):
        return pex.get(net) if pex else None

    # The control without PREB's last stage: its drivers are placed below,
    # along the bank, as the strip spreads them.
    bottom, top, _ = LG.control_columns()
    ctl = LG.device_netlist("ctl", LG.CONTROL_PINS + ["PREI"], [top, bottom])
    grp = PL.group_netlist()
    dbn = LG.device_netlist("db", LG.DATABIT_PINS, list(LG.databit_columns()))
    if pex:
        ctl, grp, dbn = (with_junctions(x) for x in (ctl, grp, dbn))
        ctl = with_caps(ctl, pex.caps("XCTL", subckt_nets(ctl)[1], "c"))
        grp = with_caps(grp, pex.caps("XCP", [(n, f"{n}{g_t}") for n in subckt_nets(grp)[1]], "g"))
        dbn = with_caps(dbn, pex.caps("XCP", [(n, f"{n}_{g_t}") for n in subckt_nets(dbn)[1]], "d"))
    lines = S.head(corner) + [S.cell6t(), ctl, grp, dbn]
    t_end = T0 + 3000
    # Inputs: the clock, address 0, EN, WE.
    lines += [f"vclk CLK 0 {S.pwl([(0, 0), (T0, 0), (T0 + 10, vdd), (T0 + 1500, vdd), (T0 + 1510, 0)])}"]
    lines += [f"va{i} A{i} 0 0" for i in range(8)]
    v_en = {"high": str(vdd), "low": "0", "rise": S.pwl([(0, 0), (T0 - 210, 0), (T0 - 200, vdd)])}[en]
    lines += [f"ven EN 0 {v_en}", f"vwe WE 0 {vdd if write else 0}"]
    lines.append("xctl " + " ".join(LG.CONTROL_PINS) + " PREI ctl")

    # PREB across the bank: an RC ladder; each column's precharge on the
    # segment over it (the word line's other columns, below, are the
    # columns: their bitlines and precharge), each column's equalizer a gate.
    c_bl = rows * (S.C_PER_UM * S.CELL_H * 1e-12 + S.C_CELL_BL)
    bl_rc = rc("BL0")
    if bl_rc:  # the wire as drawn, the cells' drains as before
        c_bl = bl_rc["c_ff"] * 1e-15 + rows * S.C_CELL_BL
    lad, preb = ladder("pre", "PREB", width, [], rc("PREB"))
    lines += lad
    lad, _ = ladder("prei", "PREI", width, [], pex.inner("XCTL", "PREI") if pex else None)
    lines += lad
    wn = BK.G["pre_chain"][-1] // LG.PRE_DRIVERS
    for i in range(LG.PRE_DRIVERS):  # driver i at the middle of its stretch: the ladder's node i + 1
        node = min(SEG, (i * SEG) // LG.PRE_DRIVERS + 1)
        lines += BK.inv(f"XPD{i}", f"prei_{node}", f"pre_{node}", wn, round(1.5 * wn))

    def pre_at(j):
        return f"pre_{min(SEG, j * SEG // cols + 1)}"

    lines += [gl(f"MPEO{j}", pre_at(j), P["eq"], "p") for j in range(cols - 1)]
    # The other lines along the bank: gate loads per segment, `per` groups each.
    long_lines = {
        "SAE": [("n", P["sa_tail"]), ("p", BK.G["iso"]), ("p", BK.G["iso"])],
        "CK": [("p", 180), ("p", 180), ("n", 180), ("n", 180)],
        "CKB": [("p", 180), ("p", 180), ("n", 180), ("n", 180)],
        "WENB": [("p", 240), ("n", 120), ("p", 240), ("n", 120)],
        "RSB0": [("p", P["rmux"]), ("p", P["rmux"])], "RSB1": [("p", P["rmux"])] * 2,
        "RSB2": [("p", P["rmux"])] * 2, "RSB3": [("p", P["rmux"])] * 2,
        "WSEL0": [("n", PL.CWD["wmux"])] * 2, "WSEL1": [("n", PL.CWD["wmux"])] * 2,
        "WSEL2": [("n", PL.CWD["wmux"])] * 2, "WSEL3": [("n", PL.CWD["wmux"])] * 2,
    }
    far = {}
    for net, gates in long_lines.items():
        loads = [gl(f"ML{net}{{i}}_{g}_{m}", "{n}", w, kind) for g in range(per) for m, (kind, w) in enumerate(gates)]
        lad, far[net] = ladder(net.lower(), net, width, loads, rc(net))
        lines += lad

    # Row 0: PA0 and PB0 down the driver column, the row NAND2, the driver,
    # the word line across the bank (the cell under test at its far end).
    wire_c = S.C_PER_UM * rows * S.CELL_H
    for line in [f"PA{i}" for i in range(8)] + [f"PB{i}" for i in range(8)]:
        c_line = rc(line)["c_ff"] * 1e-3 if rc(line) else wire_c
        lines.append(f"c{line} {line} VSS {c_line:.4g}p")
        n_other = 7 if line in ("PA0", "PB0") else 8
        for i in range(n_other):
            lines += [gl(f"MLR{line}{i}n", line, BK.G["row_nand_n"], "n"), gl(f"MLR{line}{i}p", line, BK.G["row_nand_p"], "p")]
    lines += BK.nand2("XRN", "PA0", "PB0", "DEC", BK.G["row_nand_n"], BK.G["row_nand_p"])
    lines += S.wl_driver("XWD", "DEC", "WL0")
    if pex:
        lines += pex.caps("XRD", [("DEC", "DEC0"), ("RDEC", f"DEC{rows + 1}")], "r")
    w_rc = rc("WL0")
    wl, wl_far = S.word_line(cols, "c6", "BO{j} BBO{j} {wl} VDDA VSS", f"BL{rows} BLB{rows} {{wl}} VDDA VSS",
                             r=w_rc["r_ohm"] / cols if w_rc else None, c=w_rc["c_ff"] * 1e-3 / cols if w_rc else None)
    lines += [x for x in wl]
    # The word line's other cells' bitlines: lumped above, per column (BO0_..);
    # the word_line helper names them BO{j}: give them their own caps.
    lines += [f"cwb{j} BO{j} VSS {c_bl:.4g}\ncwbb{j} BBO{j} VSS {c_bl:.4g}" for j in range(cols - 1)]
    lines += [S.mos(f"MPW{j}", f"BO{j}", pre_at(j), "VDD", "p", P["pre"]) + "\n" + S.mos(f"MPWB{j}", f"BBO{j}", pre_at(j), "VDD", "p", P["pre"])
              for j in range(cols - 1)]

    # The column under test: its bitlines, cells, precharge and equalize on
    # PREB's far end, the mux, the group block, the data block.
    j_t = 4 * g_t
    for name, net in (("BL", f"BL{j_t}"), ("BLB", f"BLB{j_t}")):
        b_rc = rc(net)
        lines += S.bit_line(rows, name, r=b_rc["r_ohm"] / rows if b_rc else None, c=b_rc["c_ff"] * 1e-3 / rows if b_rc else None)
    for i in range(1, rows):
        lines.append(f"xc{i} BL{i} BLB{i} VSS VDDA VSS c6")
    lines += [S.mos("MPB", "BL0", preb, "VDD", "p", P["pre"]), S.mos("MPBB", "BLB0", preb, "VDD", "p", P["pre"]),
              S.mos("MPE", "BL0", preb, "BLB0", "p", P["eq"])]
    lines += [S.mos("MRL", "BL0", far["RSB0"], "MO", "p", P["rmux"]), S.mos("MRR", "BLB0", far["RSB0"], "MOB", "p", P["rmux"]),
              S.mos("MWL", "BL0", far["WSEL0"], "WD", "n", PL.CWD["wmux"]), S.mos("MWR", "BLB0", far["WSEL0"], "WDB", "n", PL.CWD["wmux"])]
    for m in range(1, 4):  # the group's other three columns, their mux off
        lines += [f"cgo{m} GO{m} VSS {c_bl:.4g}", f"cgob{m} GOB{m} VSS {c_bl:.4g}",
                  S.mos(f"MPG{m}", f"GO{m}", preb, "VDD", "p", P["pre"]), S.mos(f"MPGB{m}", f"GOB{m}", preb, "VDD", "p", P["pre"]),
                  S.mos(f"MRG{m}", f"GO{m}", far[f"RSB{m}"], "MO", "p", P["rmux"]), S.mos(f"MRGB{m}", f"GOB{m}", far[f"RSB{m}"], "MOB", "p", P["rmux"]),
                  S.mos(f"MWG{m}", f"GO{m}", far[f"WSEL{m}"], "WD", "n", PL.CWD["wmux"]),
                  S.mos(f"MWGB{m}", f"GOB{m}", far[f"WSEL{m}"], "WDB", "n", PL.CWD["wmux"])]
    # SAE: the control's sense-enable chain is at the strip's right end, under
    # the replica column, next to this group: it gets SAE first (the worst
    # case for the split), the line's far end is the bank's left.
    lines.append("xg MO MOB WD WDB SAE WG WGB DOUTN DOUTP VDD VSS ptm22_sram__group")
    lines.append(f"xdb DIN DOUT WG WGB DOUTN DOUTP {far['CK']} {far['CKB']} {far['WENB']} VDD VSS db")
    lines += ["vdin DIN 0 0", f"cdout DOUT VSS {dout_ff}f"]
    if pex:
        lines += pex.caps("XCP", [(n, f"{n}{g_t}") for n in ("MO", "MOB", "WD", "WDB", "WG", "WGB", "DOUTN", "DOUTP")], "t")
        d = rc(f"DOUT{g_t}")
        if d:
            lines.append(f"cpxDOUT DOUT VSS {d['c_ff']:.4g}f")

    # The replica: RA down the driver column, the replica row's NAND2 and
    # driver, RWL across the bank (two pass-gate gates per column), RBL with
    # k cells on at its far end, its precharge on PREB's far end, and RBL
    # into the control's sense-enable chain.
    c_ra = rc("RA")["c_ff"] * 1e-3 if rc("RA") else wire_c
    lines += [f"cra RA VSS {c_ra:.4g}p"]
    lines += BK.nand2("XRRN", "RA", "VDD", "RDEC", BK.G["row_nand_n"], BK.G["row_nand_p"])
    lines += S.wl_driver("XRWD", "RDEC", "RWL0")
    r_seg, c_seg = S.R_PER_UM * S.CELL_W, S.C_PER_UM * S.CELL_W
    if rc("RWL"):
        r_seg, c_seg = rc("RWL")["r_ohm"] / cols, rc("RWL")["c_ff"] * 1e-3 / cols
    for j in range(cols):
        lines += [f"rrw{j} RWL{j} RWL{j + 1} {r_seg:.3f}", f"crw{j} RWL{j + 1} VSS {c_seg:.4g}p",
                  BK.gate_load(f"MRG{j}a", f"RWL{j + 1}", s6["pg"], lp=True, l=s6["lpg"]),
                  BK.gate_load(f"MRG{j}b", f"RWL{j + 1}", s6["pg"], lp=True, l=s6["lpg"])]
    r_rc = rc("RBL")
    lines += S.bit_line(rows, "RBX", r=r_rc["r_ohm"] / rows if r_rc else None, c=r_rc["c_ff"] * 1e-3 / rows if r_rc else None)
    a = s6["pg"] * 1e-9 * S.DIFF_END
    pdj = 2 * S.DIFF_END + s6["pg"] * 1e-9
    for i in range(1, rows + 1):
        g = f"RWL{cols}" if i > rows - k else "VSS"
        lines += [f"MRP{i} RBX{i} {g} RN{i} VSS ptm22_nfet_lp w={s6['pg']}n l={s6['lpg']}n ad={a:.4g} pd={pdj:.4g}",
                  f"MRD{i} RN{i} VDDA VSS VSS ptm22_nfet_lp w={s6['pd']}n l={L}n"]
    lines += [S.mos("MPRB", "RBX0", preb, "VDD", "p", P["pre"]), "rrbl RBX0 RBL 10"]

    q0 = vdda if (write or value) else 0.0
    ql = 0 if (value and not write) else vdd  # the output latch: DOUT starts at the bit's opposite
    ic = [f"v(xw{cols - 1}.Q)={q0}", f"v(xw{cols - 1}.QB)={vdda - q0}", "v(xctl.WLL)=0", f"v(xctl.WLLB)={vdd}", "v(xctl.WLEN)=0", f"v(xctl.WLENB)={vdd}",
          f"v(xctl.DONEN)={vdd}", f"v(xdb.QL)={ql}", f"v(xdb.QLB)={vdd - ql}"]
    ic += [f"v(xc{i}.Q)={vdda - q0}" for i in range(1, rows)] + [f"v(xc{i}.QB)={q0}" for i in range(1, rows)]
    for j in range(cols - 1):
        ic += [f"v(xw{j}.Q)={vdda if j % 2 else 0}", f"v(xw{j}.QB)={0 if j % 2 else vdda}"]
    names = ["v(CLK)", f"v({wl_far})", "v(BL0)", "v(BLB0)", f"v(xw{cols - 1}.Q)", f"v(xw{cols - 1}.QB)",
             "v(xg.SA)", "v(xg.SAB)", "v(SAE)", "v(DOUT)", "v(RBL)", "v(xctl.WLEN)", f"v({preb})", "i(vdd)", "i(vdda)"] + list(probes)
    lines += [".ic " + " ".join(ic), ".control", "option rshunt=1e12", f"tran 1p {t_end}p",
              f"wrdata @DIR@/w.txt {' '.join(names)}", ".endc", ".end"]
    _, data = S.run("\n".join(lines), ["w.txt"])
    d = data["w.txt"]
    t = d[:, 0] * 1e12
    v = {n: d[:, 2 * i + 1] for i, n in enumerate(names)}
    return t, v, names, vdd, vdda, t_end


def measure(corner, rows, cols, k=BK.REPLICA_K, pex=None):
    out = {"corner": corner, "k": k}
    t, v, n, vdd, vdda, t_end = bank(corner, rows, cols, write=False, k=k, pex=pex)
    wl, q = v[n[1]], v[n[4]]
    t_clk = S.crossing(t, v["v(CLK)"], vdd / 2, True, 0)
    t_wl = S.crossing(t, wl, vdda / 2, True, t_clk)
    t_sae = S.crossing(t, v[n[8]], vdd / 2, True, t_clk)
    split = float(np.interp(t_sae, t, v["v(xg.SAB)"] - v["v(xg.SA)"])) if t_sae else None
    t_q = S.crossing(t, v["v(DOUT)"], vdd / 2, False, t_clk)
    t_wl_off = S.crossing(t, wl, 0.1 * vdda, False, t_sae) if t_sae else None
    t_pre = S.crossing(t, np.minimum(v["v(BL0)"], v["v(BLB0)"]), 0.95 * vdd, True, t_wl_off) if t_wl_off else None
    out.update({"clk_to_wl_ps": t_wl - t_clk if t_wl else None,
                "clk_to_sae_ps": t_sae - t_clk if t_sae else None,
                "split_at_sae_mv": split * 1e3 if split is not None else None,
                "clk_to_dout_ps": t_q - t_clk if t_q else None,
                "read_cycle_ps": t_pre - t_clk if t_pre else None,
                "read_ok": bool(t_q and v["v(DOUT)"][-1] < vdd / 2 and q[-1] < vdda / 2),
                "read_energy_fj": (S.energy(t, v["i(vdd)"], vdd, t_clk, t_end) + S.energy(t, v["i(vdda)"], vdda, t_clk, t_end)) * 1e3})
    t, v, n, vdd, vdda, t_end = bank(corner, rows, cols, write=True, k=k, pex=pex)
    wl, q, qb = v[n[1]], v[n[4]], v[n[5]]
    t_clk = S.crossing(t, v["v(CLK)"], vdd / 2, True, 0)
    t_flip = S.crossing(t, qb - q, 0, True, t_clk)
    t_wl_on = S.crossing(t, wl, vdda / 2, True, t_clk)
    t_wl_off = S.crossing(t, wl, vdda / 2, False, t_wl_on) if t_wl_on else None
    t_wl_low = S.crossing(t, wl, 0.1 * vdda, False, t_wl_on) if t_wl_on else None
    t_pre = S.crossing(t, np.minimum(v["v(BL0)"], v["v(BLB0)"]), 0.95 * vdd, True, t_wl_low) if t_wl_low else None
    out.update({"write_ok": bool(t_flip and q[-1] < vdda / 2 < qb[-1]),
                "write_slack_ps": (t_wl_off - t_flip) if (t_flip and t_wl_off) else None,
                "write_cycle_ps": t_pre - t_clk if t_pre else None,
                "write_energy_fj": (S.energy(t, v["i(vdd)"], vdd, t_clk, t_end) + S.energy(t, v["i(vdda)"], vdda, t_clk, t_end)) * 1e3})
    # EN: an access starts in the very cycle EN is raised, and none while it is low.
    t, v, n, vdd, vdda, t_end = bank(corner, rows, cols, write=False, k=k, pex=pex, en="rise")
    t_clk = S.crossing(t, v["v(CLK)"], vdd / 2, True, 0)
    t_q = S.crossing(t, v["v(DOUT)"], vdd / 2, False, t_clk)
    out["en_rise_ok"] = bool(t_q and v["v(DOUT)"][-1] < vdd / 2)
    out["en_rise_clk_to_dout_ps"] = t_q - t_clk if t_q else None
    t, v, n, vdd, vdda, t_end = bank(corner, rows, cols, write=True, k=k, pex=pex, en="low")
    out["en_low_ok"] = bool(v[n[1]].max() < 0.1 * vdda and v[n[4]][-1] > vdda / 2 and v["v(DOUT)"].min() > 0.9 * vdd)
    return out


def main():
    argv = sys.argv[1:]
    post = "--pex" in argv
    argv = [a for a in argv if a != "--pex"]
    args = [int(a) for a in argv[:3]]
    rows, cols, k = (args + [64, 128, BK.REPLICA_K][len(args):])[:3]
    pex = Pex(OUT / f"pex_{rows}x{cols}.json") if post else None
    corners = [c for c in R.CORNERS if not argv[3:] or c in argv[3:]]
    results = []
    for corner in corners:
        r = measure(corner, rows, cols, k, pex)
        results.append(r)
        print(" ".join(f"{a} {b:.1f}" if isinstance(b, float) else f"{a} {b}" for a, b in r.items()), flush=True)
    if pex:
        print(f"extracted nets used: {len(pex.used)} of {len(pex.d)}", flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    tag = ("_pex" if post else "") + ("_" + "_".join(corners) if argv[3:] else "")
    (OUT / f"bank_ctl_{rows}x{cols}_k{k}{tag}.json").write_text(json.dumps(results, indent=1) + "\n")


if __name__ == "__main__":
    main()
