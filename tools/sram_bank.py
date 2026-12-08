"""One bank of ptm22's one-port SRAM, its critical path simulated from the
clock edge in ngspice: the control, the decode, the word line, the column,
the replica that times the sense amp, and the output latch. Run where
ngspice is, from the repository's top folder:

    python3 tools/sram_bank.py [rows cols mux]          (64 128 4 by default)

A bank is `rows` word lines of `cols` cells, `cols / mux` bits wide.

The access, from the rising clock:
- the address flip-flop (ptm22_sc's dfxtp) launches the row address;
- a pulse made from the clock (PULSE_INV inverters and a NAND2) sets the
  word-line enable latch, WLEN (two NAND2s); WLEN turns the precharge off,
  through four inverters, and the precharge line enables the decoders, so
  no word line can rise while the bitlines are being precharged;
- the row decoder: predecoders of three address bits, a NAND4 each with
  WLEN, buffered onto a line that runs past eight rows; each row a NAND2 of
  one line from each predecoder, driving the row's word-line driver (an LP
  PMOS on VDDA, a cascode of HP NMOS: see sram_periph.py);
- the replica: a dummy row decoded the same way drives a replica word line
  loaded as a real one, which turns on REPLICA_K replica cells (pass gate and
  pull-down, the cell's own, the pull-down's gate held on) on a replica
  bitline as long as a real one. It falls REPLICA_K times as fast as a real
  bitline splits; an inverter senses it and, buffered, it is the sense
  amp's enable, SAE. So SAE tracks the cells, the word line and the
  decoders through every corner, where a delay chain of logic would not;
- SAE fires the sense amps (and cuts them off the bitlines); an inverter
  on, DONEN resets WLEN: the word line goes off and the precharge on, which
  pulls the replica bitline back up and SAE down;
- the sense amp's two outputs set or reset the output latch (two NOR2s),
  which holds DOUT until the next read.

Writes use the same timing: the write drivers pull a bitline down while the
word line is on, and the replica ends the word line; a write must be done
by then in every corner.

It reports, per corner: clock to word line, the bitlines' split when SAE
fires (it must be at least the sense amp's margin, SENSE_MV), clock to DOUT,
the cycle (clock to the bitlines precharged again), whether a write flips
the cell before the word line goes off, and the energy of each.
"""

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rules as R  # noqa: E402
import sram_bitcell as B  # noqa: E402
import sram_periph as S  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "build/sram"
L = R.GATE_LENGTH
SC = "ptm22_sc__"

REPLICA_K = 3  # replica cells pulling the replica bitline
PULSE_INV = 7  # the clock pulse's width, in inverters: long enough to set the enable latch
T0 = 200  # ps: the clock's rising edge

# Sizes (nm) of the bank's own gates, HP on VDD.
G = {
    "row_nand_n": 540, "row_nand_p": 540,   # the row NAND2, driving the word-line driver
    "latch_n": 360, "latch_p": 360,          # the enable latch's NAND2s, and the clock pulse's
    "pre_chain": [180, 720, 2880, 11520],    # NMOS of the precharge line's four inverters (PMOS 1.5x)
    "pdec_n": 540, "pdec_p": 270,            # predecoder NAND4
    "pdec_inv_n": 720, "pdec_inv_p": 1080,   # its inverter, onto the predecode line
    "sae_chain": [180, 720, 2880],           # NMOS of the SAE inverters from the replica bitline
    "sae_first_p": 720,                      # the first one's PMOS: a high trip point, to fire early
    "iso": 270,                              # sense amp isolation PMOS
}
PRE_DRIVERS = 8  # the precharge line's last stage is spread along the bank in this many pieces


def gate_load(name, node, w, kind="n", lp=False, l=L):
    """A transistor as only a gate load (source and drain on its rail)."""
    model = ("ptm22_nfet" if kind == "n" else "ptm22_pfet") + ("_lp" if lp else "")
    rail = "VSS" if kind == "n" else ("VDDA" if lp else "VDD")
    return f"{name} {rail} {node} {rail} {rail} {model} w={w}n l={l}n"


def inv(name, a, y, wn, wp, lp=False):
    rail = "VDDA" if lp else "VDD"
    return [S.mos(f"M{name}p", y, a, rail, "p", wp, lp=lp), S.mos(f"M{name}n", y, a, "VSS", "n", wn, lp=lp)]


def nand2(name, a, b, y, wn, wp):
    return [S.mos(f"M{name}pa", y, a, "VDD", "p", wp), S.mos(f"M{name}pb", y, b, "VDD", "p", wp),
            S.mos(f"M{name}na", y, a, f"{name}m", "n", wn), S.mos(f"M{name}nb", f"{name}m", b, "VSS", "n", wn)]


def nand(name, ins, y, wn, wp):
    """A NAND of any inputs: PMOS in parallel, NMOS in series (the first input at the output)."""
    out = [S.mos(f"M{name}p{i}", y, a, "VDD", "p", wp) for i, a in enumerate(ins)]
    nodes = [y] + [f"{name}m{i}" for i in range(len(ins) - 1)] + ["VSS"]
    out += [S.mos(f"M{name}n{i}", nodes[i], a, nodes[i + 1], "n", wn) for i, a in enumerate(ins)]
    return out


def chain(name, a, y, widths, first_p=None):
    """Inverters in a row, NMOS widths given, PMOS 1.5x (or first_p for the first)."""
    out, node = [], a
    for i, wn in enumerate(widths):
        nxt = y if i == len(widths) - 1 else f"{name}{i}"
        wp = first_p if (i == 0 and first_p) else round(1.5 * wn)
        out += inv(f"{name}s{i}", node, nxt, wn, wp)
        node = nxt
    return out


def bank(corner, rows, cols, mux, write, k=REPLICA_K):
    c = R.CORNERS[corner]
    vdd, vdda = c["vdd"], c["vdda"]
    P = S.P
    s6 = B.SIZES6
    lines = S.head(corner) + [f".include {ROOT}/libs.ref/ptm22_sc/spice/ptm22_sc.spice", S.cell6t()]
    t_end = T0 + 3000

    # ---- clock, address, enable latch ----
    lines += [f"vclk CLK 0 {S.pwl([(0, 0), (T0, 0), (T0 + 10, vdd), (T0 + 1500, vdd), (T0 + 1510, 0)])}",
              f"xff VDD CLK AQ VDD VSS {SC}dfxtp_1",
              *(f"xd{i} {'CLK' if i == 1 else f'd{i - 1}'} d{i} VDD VSS {SC}inv_1" for i in range(1, PULSE_INV + 1))]
    # SETN: low for a moment after the clock rises. The enable latch, two
    # NAND2s: SETN sets WLEN, DONEN (low once the read is sensed) resets it.
    lines += nand("XPU", ["CLK", f"d{PULSE_INV}"], "SETN", G["latch_n"], G["latch_p"])
    lines += nand("XL1", ["SETN", "WLENB"], "WLEN", G["latch_n"], G["latch_p"])
    lines += nand("XL2", ["DONEN", "WLEN"], "WLENB", G["latch_n"], G["latch_p"])
    # The precharge line, high (precharge off) while WLEN is: four inverters,
    # the last spread along the bank, each piece driving its share of the line.
    lines += chain("XPC", "WLEN", "PRE0", G["pre_chain"])
    lines += [f"rprewire PRE0 PREB {S.R_PER_UM * cols * S.CELL_W / PRE_DRIVERS / 2:.1f}"]

    # ---- row decode: the selected row's path ----
    wire_c = S.C_PER_UM * rows * S.CELL_H  # a predecode line past `rows` rows (pF)
    # The predecoders are enabled by the precharge line itself: no word line
    # can rise while the bitlines are still being precharged.
    for g, ins in (("A", ["AQ", "VDD", "VDD", "PREB"]), ("B", ["VDD", "VDD", "VDD", "PREB"])):
        lines += nand(f"XP{g}", ins, f"P{g}N", G["pdec_n"], G["pdec_p"])
        lines += inv(f"XP{g}I", f"P{g}N", f"P{g}", G["pdec_inv_n"], G["pdec_inv_p"])
        lines += [f"cp{g} P{g} VSS {wire_c:.4g}p"]
    lines += nand2("XRN", "PA", "PB", "DEC", G["row_nand_n"], G["row_nand_p"])
    for i in range(7):  # the other rows each predecode line passes
        lines += [gate_load(f"MLA{i}n", "PA", G["row_nand_n"]), gate_load(f"MLA{i}p", "PA", G["row_nand_p"], "p"),
                  gate_load(f"MLB{i}n", "PB", G["row_nand_n"]), gate_load(f"MLB{i}p", "PB", G["row_nand_p"], "p")]
    lines += S.wl_driver("XWD", "DEC", "WL0")
    wl, wl_far = S.word_line(cols, "c6", "BO{j} BBO{j} {wl} VDDA VSS", f"BL{rows} BLB{rows} {{wl}} VDDA VSS")
    lines += wl
    c_bl = rows * (S.C_PER_UM * S.CELL_H * 1e-12 + S.C_CELL_BL)
    for j in range(cols - 1):
        lines += [f"cbo{j} BO{j} VSS {c_bl:.4g}", f"cbbo{j} BBO{j} VSS {c_bl:.4g}",
                  S.mos(f"MPO{j}", f"BO{j}", "PREB", "VDD", "p", P["pre"]),
                  S.mos(f"MPBO{j}", f"BBO{j}", "PREB", "VDD", "p", P["pre"])]

    # ---- the column under test ----
    lines += S.bit_line(rows, "BL") + S.bit_line(rows, "BLB")
    for i in range(1, rows):
        lines.append(f"xc{i} BL{i} BLB{i} VSS VDDA VSS c6")
    lines += [S.mos("MPB", "BL0", "PREB", "VDD", "p", P["pre"]), S.mos("MPBB", "BLB0", "PREB", "VDD", "p", P["pre"]),
              S.mos("MPE", "BL0", "PREB", "BLB0", "p", P["eq"])]
    # The column mux, selected (gate low) for the column under test; the
    # other columns' devices on the mux's output, off.
    lines += [S.mos("MRM", "BL0", "VSS", "MO", "p", P["rmux"]), S.mos("MRMB", "BLB0", "VSS", "MOB", "p", P["rmux"])]
    for m in range(mux - 1):
        lines += [S.mos(f"MRO{m}", "VDD", "VDD", "MO", "p", P["rmux"]), S.mos(f"MROB{m}", "VDD", "VDD", "MOB", "p", P["rmux"])]
    if write:
        # Write 0 into a 1: BL pulled down while WLEN is on.
        lines += [S.mos("MWM", "BL0", "VDD", "WD", "n", P["wmux"]), S.mos("MWD", "WD", "WLEN", "VSS", "n", P["wdrv"]),
                  S.mos("MWMB", "BLB0", "VDD", "WDB", "n", P["wmux"]), S.mos("MWDB", "WDB", "VSS", "VSS", "n", P["wdrv"])]
    # The sense amp: isolation PMOS from the mux to its nodes, cut off by SAE.
    lines += [S.mos("MIS", "MO", "SAE", "SA", "p", G["iso"]), S.mos("MISB", "MOB", "SAE", "SAB", "p", G["iso"]),
              S.mos("MSP", "SA", "SAB", "VDD", "p", P["sa_p"]), S.mos("MSN", "SA", "SAB", "TAIL", "n", P["sa_n"]),
              S.mos("MSPB", "SAB", "SA", "VDD", "p", P["sa_p"]), S.mos("MSNB", "SAB", "SA", "TAIL", "n", P["sa_n"]),
              S.mos("MST", "TAIL", "SAE", "VSS", "n", P["sa_tail"])]
    lines += inv("XON", "SA", "DOUTN", P["out_n"], P["out_p"]) + inv("XOP", "SAB", "DOUTP", P["out_n"], P["out_p"])
    lines += [f"xq1 DOUTN QB Q VDD VSS {SC}nor2_1", f"xq2 DOUTP Q QB VDD VSS {SC}nor2_1", "cq Q VSS 2f"]
    # The other sense amps on SAE: their tails and isolation devices.
    for i in range(cols // mux - 1):
        lines += [gate_load(f"MSL{i}", "SAE", P["sa_tail"]), gate_load(f"MIL{i}a", "SAE", G["iso"], "p"),
                  gate_load(f"MIL{i}b", "SAE", G["iso"], "p")]
    lines += [f"csae SAE VSS {S.C_PER_UM * cols * S.CELL_W:.4g}p"]

    # ---- the replica ----
    lines += nand("XRA", ["VDD", "VDD", "VDD", "PREB"], "RAN", G["pdec_n"], G["pdec_p"])
    lines += inv("XRAI", "RAN", "RA", G["pdec_inv_n"], G["pdec_inv_p"]) + [f"cra RA VSS {wire_c:.4g}p"]
    lines += nand2("XRRN", "RA", "VDD", "RDEC", G["row_nand_n"], G["row_nand_p"])
    lines += S.wl_driver("XRWD", "RDEC", "RWL0")
    r_seg, c_seg = S.R_PER_UM * S.CELL_W, S.C_PER_UM * S.CELL_W
    for j in range(cols):  # the replica word line: a real one's wire and pass-gate gates
        lines += [f"rrw{j} RWL{j} RWL{j + 1} {r_seg:.3f}", f"crw{j} RWL{j + 1} VSS {c_seg:.4g}p",
                  gate_load(f"MRG{j}a", f"RWL{j + 1}", s6["pg"], lp=True, l=s6["lpg"]),
                  gate_load(f"MRG{j}b", f"RWL{j + 1}", s6["pg"], lp=True, l=s6["lpg"])]
    lines += S.bit_line(rows, "RBL")
    a = s6["pg"] * 1e-9 * S.DIFF_END
    pdj = 2 * S.DIFF_END + s6["pg"] * 1e-9
    for i in range(1, rows + 1):
        on = i > rows - k  # the replica cells: the far end of the replica bitline
        g = f"RWL{cols}" if on else "VSS"
        lines += [f"MRP{i} RBL{i} {g} RN{i} VSS ptm22_nfet_lp w={s6['pg']}n l={s6['lpg']}n ad={a:.4g} pd={pdj:.4g}",
                  f"MRD{i} RN{i} VDDA VSS VSS ptm22_nfet_lp w={s6['pd']}n l={L}n"]
    lines += [S.mos("MPRB", "RBL0", "PREB", "VDD", "p", P["pre"]),
              f"xdn SAE DONEN VDD VSS {SC}inv_1"]
    lines += chain("XSC", "RBL0", "SAE", G["sae_chain"], first_p=G["sae_first_p"])

    # ---- initial state: idle, precharged, the cell under test holding its value ----
    q0 = vdda if write else 0.0
    ic = [f"v(xw{cols - 1}.Q)={q0}", f"v(xw{cols - 1}.QB)={vdda - q0}", "v(WLEN)=0", f"v(WLENB)={vdd}", f"v(DONEN)={vdd}",
          f"v(Q)={vdd}", "v(QB)=0", "v(xff.s)=0", f"v(xff.t)={vdd}"]
    ic += [f"v(xc{i}.Q)={vdda - q0}" for i in range(1, rows)] + [f"v(xc{i}.QB)={q0}" for i in range(1, rows)]
    for j in range(cols - 1):
        ic += [f"v(xw{j}.Q)={vdda if j % 2 else 0}", f"v(xw{j}.QB)={0 if j % 2 else vdda}"]
    names = ["v(CLK)", f"v({wl_far})", "v(BL0)", "v(BLB0)", f"v(xw{cols - 1}.Q)", f"v(xw{cols - 1}.QB)",
             "v(SA)", "v(SAB)", "v(SAE)", "v(Q)", "v(RBL0)", "v(WLEN)", "i(vdd)", "i(vdda)"]
    lines += [".ic " + " ".join(ic), ".control", "option rshunt=1e12", f"tran 1p {t_end}p",
              f"wrdata @DIR@/w.txt {' '.join(names)}", ".endc", ".end"]
    _, data = S.run("\n".join(lines), ["w.txt"])
    d = data["w.txt"]
    t = d[:, 0] * 1e12
    v = {n: d[:, 2 * i + 1] for i, n in enumerate(names)}
    return t, v, names, vdd, vdda, t_end


def measure(corner, rows, cols, mux, k=REPLICA_K):
    out = {"corner": corner, "k": k}
    t, v, n, vdd, vdda, t_end = bank(corner, rows, cols, mux, write=False, k=k)
    wl, q, qb = v[n[1]], v[n[4]], v[n[5]]
    t_clk = S.crossing(t, v["v(CLK)"], vdd / 2, True, 0)
    t_wl = S.crossing(t, wl, vdda / 2, True, t_clk)
    t_sae = S.crossing(t, v["v(SAE)"], vdd / 2, True, t_clk)
    split = float(np.interp(t_sae, t, v["v(SAB)"] - v["v(SA)"])) if t_sae else None
    t_q = S.crossing(t, v["v(Q)"], vdd / 2, False, t_clk)
    # The cycle: from the clock until the bitlines are precharged again,
    # after the word line has gone off.
    t_wl_off = S.crossing(t, wl, 0.1 * vdda, False, t_sae) if t_sae else None
    t_pre = S.crossing(t, np.minimum(v["v(BL0)"], v["v(BLB0)"]), 0.95 * vdd, True, t_wl_off) if t_wl_off else None
    out.update({"clk_to_wl_ps": t_wl - t_clk if t_wl else None,
                "clk_to_sae_ps": t_sae - t_clk if t_sae else None,
                "split_at_sae_mv": split * 1e3 if split is not None else None,
                "clk_to_dout_ps": t_q - t_clk if t_q else None,
                "read_cycle_ps": t_pre - t_clk if t_pre else None,
                "read_ok": bool(t_q and v["v(Q)"][-1] < vdd / 2 and q[-1] < vdda / 2),
                "read_energy_fj": (S.energy(t, v["i(vdd)"], vdd, t_clk, t_end) + S.energy(t, v["i(vdda)"], vdda, t_clk, t_end)) * 1e3})
    t, v, n, vdd, vdda, t_end = bank(corner, rows, cols, mux, write=True, k=k)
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
    return out


def main():
    args = [int(a) for a in sys.argv[1:4]]
    rows, cols, mux = (args + [64, 128, 4][len(args):])[:3]
    ks = [int(x) for x in sys.argv[4].split(",")] if len(sys.argv) > 4 else [REPLICA_K]
    rows_out = []
    for k in ks:
        for corner in R.CORNERS:
            r = measure(corner, rows, cols, mux, k)
            rows_out.append(r)
            print(" ".join(f"{a} {b:.1f}" if isinstance(b, float) else f"{a} {b}" for a, b in r.items()), flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"bank_{rows}x{cols}m{mux}.json").write_text(json.dumps({"sizes": G, "results": rows_out}, indent=1) + "\n")


if __name__ == "__main__":
    main()
