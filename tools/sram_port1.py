#!/usr/bin/env python3
"""The two-port macro's second port, simulated in ngspice before anything is
drawn: the read-only port that goes through each cell's read stack. Run
where ngspice is, from the repository's top folder:

    python3 tools/sram_port1.py [rows cols mux]         (128 128 4 by default)

The cell is the one-port macro's 6T core (sram_bitcell.SIZES6, LP devices on
VDDA) with a read stack beside it: RPD, its gate on QB, under RPG, its gate
on the read word line RWL, onto the read bitline RBL. The first port reads
and writes through the core as the one-port bank does; this port only reads,
and never touches the storage nodes.

A read bitline is single-ended: it falls if the cell's QB is high and stays
if it is low. Sensing it with an inverter needs it to fall half way, which
one read stack takes most of a nanosecond to do in tt on 128 rows (and a
replica cannot time that against a 3-sigma weak cell). So it is sensed as
the first port's bitlines are, by the same latch sense amplifier, against a
reference that falls half as fast:

- the reference column, at the far end of every row: cells whose pull-down
  gates are tied on, so the row being read turns one on. Its bitline, REF,
  runs along under the columns to every sense amplifier's other input, and
  that wire and those inputs make it over three times a bitline's
  capacitance; the reference cell's read stack is REFERENCE['m'] stacks
  side by side (on REFERENCE['bitlines'] bitlines strapped together), so
  that REF falls about half as far as a real bitline does;
- the replica, timing the sense amplifiers as the first port's does: a dummy
  row's driver on a line loaded as RWL is, turning on REPLICA['k'] read
  stacks (gates tied on) at the far end of a bitline as long as a real one.
  An inverter senses it, and buffered it is SAE.

The read, from the start pulse (which stands for the clock's):
- the pulse sets the enable latch EN (two NAND2s); EN, through four
  inverters, turns the precharge off (PREB), and PREB enables the row's
  NAND2 and its driver (sram_periph's word-line driver: an LP PMOS on VDDA
  over a cascode of HP NMOS), so no read word line rises while the bitlines
  are being precharged (to VDD, by HP PMOS);
- a PMOS per column (the 4:1 column mux) passes RBL to the sense amplifier's
  node SA, another passes REF to SAB (with dummies of the other columns'
  mux devices, so that both nodes weigh the same); the replica's signal
  cuts both off (ISO) and, two inverters later, fires the amplifier (SAE):
  were it fired with its nodes still on their lines, RBL's being a third
  of REF's weight would decide the read. Its outputs set or reset the output latch (two NOR2s), which holds
  DOUT until the next read;
- SAE, inverted, resets EN: RWL goes off, the precharge on, which pulls the
  replica back up and SAE down.

What it measures, per corner:
- sizing: the read of a 0 (the bitline falls) with each of STACKS (RPD and
  RPG widths);
- with each of REPLICAS, REFERENCES and AMPS, the two worst cases of
  threshold mismatch, 3 sigma in all, shared between the cell's read stack,
  the reference cell's and the sense amplifier's pair as each one's effect
  on the split is (worst()): `fall`, the bitline falling with a weak
  read stack, against a strong reference cell and the amplifier's offset;
  `stay`, the bitline staying, the column's other cells all leaking at
  their worst (QB high, RWL off), against a weak reference cell and the
  offset. The read must come out right; the split between SA and SAB when
  SAE starts to rise is shown;
- disturb: the same two with the first port's word line on in the same row
  for the whole read (its bitlines at VDD, as when it reads or writes
  another column there): QB low rises by the read disturb, QB high sags
  towards VDD.

The first port writing or reading another row shares no node with this
port's read but the supplies, so it is not simulated here.

Results go to build/sram/port1_<rows>x<cols>.json.
"""

import json
import math
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rules as R  # noqa: E402
import sram_bitcell as B  # noqa: E402
import sram_periph as S  # noqa: E402
import sram_bank as BK  # noqa: E402

OUT = S.OUT
L = R.GATE_LENGTH
CELL_W = 1.080  # um: the cell with its read column
T0 = 200  # ps: the start pulse
PULSE = {"tt": 60, "ss": 150, "ff": 40}  # ps: its width (the clock pulse's, about)
T_END = {"tt": 1500, "ss": 4500, "ff": 1000}  # ps

# The chosen sizes (nm). HP on VDD unless said.
STACK = (135, 135)  # RPD, RPG: LP
REPLICA = {"k": 2, "p": 270, "n": 180}  # replica cells; its inverter's PMOS, NMOS
REFERENCE = {"m": 2, "bitlines": 1}  # the reference cell's read stack, in cells' stacks; its bitlines
AMP = 1080  # the sense amplifier's NMOS pair; its PMOS half that, its tail twice
P = dict(S.P, rbl_pre=270, ref_pre=540, latch=360, dec=540, nor_n=135, nor_p=270,
         pre_chain=[180, 720, 2880, 11520], sae_chain=[540, 2160])

# What is tried.
STACKS = [(90, 90), (110, 110), (135, 135)]
REPLICAS = [{"k": 2, "p": 270, "n": 180}, {"k": 2, "p": 180, "n": 360}, {"k": 3, "p": 270, "n": 180}]
REFERENCES = [{"m": 1.5, "bitlines": 1}, {"m": 1.75, "bitlines": 1}, {"m": 2, "bitlines": 1}, {"m": 2.5, "bitlines": 1}]
AMPS = [540, 1080]


def cells(stack, weak=0.0, ref=0.0, m=1):
    """The cell (sram_bitcell's 6T core and the read stack), a cell as only
    its read stack, and the reference's; weak, ref: sigmas of threshold by
    which the cell's and the reference's stack are weak (each shared between
    its two devices)."""
    s = B.SIZES6
    rpd, rpg = stack
    a = rpg * 1e-9 * S.DIFF_END
    p = 2 * S.DIFF_END + rpg * 1e-9

    def stack_of(g, sig, n=1):
        # n stacks side by side: n times as wide, their mismatch averaged.
        wd, wg = round(n * rpd), round(n * rpg)
        dv = [sig / math.sqrt(2) * B.sigma_vth(w) for w in (wd, wg)]
        return [f"MRPD RN {g} VSS VSS ptm22_nfet_lp w={wd}n l={L}n delvto={dv[0]:.5f}",
                f"MRPG RBL RWL RN VSS ptm22_nfet_lp w={wg}n l={L}n ad={n * a:.4g} pd={n * p:.4g} delvto={dv[1]:.5f}"]

    return "\n".join([
        ".subckt c9 BL BLB WL RBL RWL VDDA VSS",
        f"MPUL Q QB VDDA VDDA ptm22_pfet_lp w={s['pu']}n l={L}n",
        f"MPDL Q QB VSS VSS ptm22_nfet_lp w={s['pd']}n l={L}n",
        f"MPGL BL WL Q VSS ptm22_nfet_lp w={s['pg']}n l={s['lpg']}n",
        f"MPUR QB Q VDDA VDDA ptm22_pfet_lp w={s['pu']}n l={L}n",
        f"MPDR QB Q VSS VSS ptm22_nfet_lp w={s['pd']}n l={L}n",
        f"MPGR BLB WL QB VSS ptm22_nfet_lp w={s['pg']}n l={s['lpg']}n"] + stack_of("QB", weak) + [
        ".ends c9",
        ".subckt rs RBL RWL G VSS"] + stack_of("G", 0.0) + [".ends rs",
        ".subckt rf RBL RWL G VSS"] + stack_of("G", ref, m) + [".ends rf",
        ".subckt rfo RBL RWL G VSS"] + stack_of("G", 0.0, m) + [".ends rfo"])


def nor2(name, a, b, y):
    return [S.mos(f"M{name}pa", f"{name}m", a, "VDD", "p", P["nor_p"]), S.mos(f"M{name}pb", y, b, f"{name}m", "p", P["nor_p"]),
            S.mos(f"M{name}na", y, a, "VSS", "n", P["nor_n"]), S.mos(f"M{name}nb", y, b, "VSS", "n", P["nor_n"])]


def read(job):
    """One read. job: corner, rows, cols, mux, stack, replica, and qb (the
    cell's QB high: its bitline falls), weak and ref (sigmas), leak (the
    bitline's other cells' QB high), wl0 (the first port's word line on)."""
    corner, rows, cols, mux = job["corner"], job["rows"], job["cols"], job["mux"]
    stack, rep, rfc, amp = job["stack"], job["replica"], job["reference"], job["amp"]
    c = R.CORNERS[corner]
    vdd, vdda = c["vdd"], c["vdda"]
    t_end = T_END[corner]
    groups = cols // mux
    lines = S.head(corner) + [cells(stack, job.get("weak", 0.0), job.get("ref", 0.0), rfc["m"])]
    lines += [f"vgh GH 0 {vdda}", "vgl GL 0 0", f"vgo GO 0 {vdda if job.get('leak') else 0}"]
    # The row: RWL across the columns, the column read and the reference's
    # at its far end; the other columns as their bitlines' capacitance,
    # every second one falling.
    c_bl = rows * (S.C_PER_UM * S.CELL_H * 1e-12 + S.C_CELL_BL * stack[1] / 90)
    for j in range(cols):
        a, b = f"RWL{j}", f"RWL{j + 1}"
        lines += [f"rw{j} {a} {b} {S.R_PER_UM * CELL_W:.3f}", f"cw{j} {b} VSS {S.C_PER_UM * CELL_W:.4g}p"]
        if j < cols - 1:
            lines += [f"xw{j} RO{j} {b} {'GH' if j % 2 else 'GL'} VSS rs", f"cro{j} RO{j} VSS {c_bl:.4g}",
                      S.mos(f"MPO{j}", f"RO{j}", "PREB", "VDD", "p", P["rbl_pre"])]
    far = f"RWL{cols}"
    lines.append(f"xt TBL TBLB TWL RBL{rows} {far} VDDA VSS c9")
    wl0 = S.pwl([(0, 0), (T0, 0), (T0 + 20, vdda)]) if job.get("wl0") else "0"
    lines += [f"vtwl TWL 0 {wl0}", f"vtbl TBL 0 {vdd}", f"vtblb TBLB 0 {vdd}"]
    lines += S.bit_line(rows, "RBL")
    lines += [f"xc{i} RBL{i} VSS GO VSS rs" for i in range(1, rows)]
    # The reference: its column (the row's cell on, the others off), and its
    # line under the columns with the other groups' sense amplifiers on it.
    lines += S.bit_line(rows, "RF")
    lines += [f"xf{i} RF{i} VSS GH VSS rfo" for i in range(1, rows)] + [f"xf{rows} RF{rows} {far} GH VSS rf"]
    if rfc["bitlines"] > 1:
        lines.append(f"cfx RF0 VSS {(rfc['bitlines'] - 1) * rows * S.C_PER_UM * S.CELL_H * 1e-12:.4g}")
    w_um = cols * CELL_W
    lines += [f"rfw RF0 REF {S.R_PER_UM * w_um / 2:.3f}", f"cfw REF VSS {S.C_PER_UM * w_um:.4g}p",
              S.mos("MPF", "RF0", "PREB", "VDD", "p", P["ref_pre"]),
              S.mos("MFO", "REF", "ISO", "SBO", "p", P["rmux"] * (groups - 1)),
              BK.gate_load("MFOn", "SBO", (amp + P["out_n"]) * (groups - 1)),
              BK.gate_load("MFOp", "SBO", (amp // 2 + P["out_p"]) * (groups - 1), "p")]
    # The column's periphery: precharge, mux, sense amplifier, latch, output.
    lines += [S.mos("MPR", "RBL0", "PREB", "VDD", "p", P["rbl_pre"]), S.mos("MRM", "RBL0", "ISO", "SA", "p", P["rmux"]),
              S.mos("MPSA", "SA", "PREB", "VDD", "p", 135), S.mos("MPSB", "SAB", "PREB", "VDD", "p", 135),
              S.mos("MRF", "REF", "ISO", "SAB", "p", P["rmux"])]
    # The other columns' mux devices on SA, and as many dummies on SAB: the
    # amplifier's two sides must weigh the same once it is cut off.
    lines += [S.mos(f"MRO{k}", "VDD", "VDD", "SA", "p", P["rmux"]) for k in range(mux - 1)]
    lines += [S.mos(f"MRD{k}", "VDD", "VDD", "SAB", "p", P["rmux"]) for k in range(mux - 1)]
    # The amplifier's offset: its pair's thresholds apart, against the right read.
    off = (1 if job["qb"] else -1) * job.get("off", 0.0) / math.sqrt(2) * B.sigma_vth(amp)
    lines += [S.mos("MSP", "SA", "SAB", "VDD", "p", amp // 2), S.mos("MSN", "SA", "SAB", "TAIL", "n", amp) + f" delvto={off:.5f}",
              S.mos("MSPB", "SAB", "SA", "VDD", "p", amp // 2), S.mos("MSNB", "SAB", "SA", "TAIL", "n", amp) + f" delvto={-off:.5f}",
              S.mos("MST", "TAIL", "SAE", "VSS", "n", 2 * amp)]
    lines += BK.inv("ON", "SA", "DOUTN", P["out_n"], P["out_p"]) + BK.inv("OP", "SAB", "DOUTP", P["out_n"], P["out_p"])
    lines += nor2("LA", "DOUTN", "LQB", "LQ") + nor2("LB", "DOUTP", "LQ", "LQB")
    lines += BK.inv("DO", "LQB", "DOUT", P["out_n"], P["out_p"]) + ["cout DOUT VSS 2f"]
    # The replica: its row's line as loaded as RWL, its bitline as long.
    n_seg = 16
    per = cols / n_seg
    for j in range(n_seg):
        a, b = f"RX{j}", f"RX{j + 1}"
        lines += [f"rx{j} {a} {b} {S.R_PER_UM * CELL_W * per:.3f}", f"cx{j} {b} VSS {S.C_PER_UM * CELL_W * per:.4g}p",
                  BK.gate_load(f"MXL{j}", b, round(stack[1] * per), lp=True)]
    lines += S.bit_line(rows, "RR")
    k = rep["k"]
    lines += [f"xr{i} RR{i} {'RX%d' % n_seg if i > rows - k else 'VSS'} GH VSS rs" for i in range(1, rows + 1)]
    lines += [S.mos("MPRR", "RR0", "PREB", "VDD", "p", P["rbl_pre"])]
    # ISO first, SAE two inverters after it: the amplifier's nodes are cut
    # off their lines (RBL light, REF heavy) before it fires.
    lines += BK.inv("RI", "RR0", "DONE", rep["n"], rep["p"]) + BK.chain("IC", "DONE", "ISO", P["sae_chain"])
    lines += [BK.gate_load("MSLi", "ISO", 2 * mux * P["rmux"] * (groups - 1), "p")]
    lines += BK.chain("SC", "ISO", "SAE", P["sae_chain"])
    lines += [BK.gate_load("MSLt", "SAE", 2 * amp * (groups - 1))]
    lines += BK.inv("RB", "SAE", "RB", 180, 270)
    # The control: the enable latch, the precharge line, the rows' gates and drivers.
    lines += BK.nand2("EA", "SB", "ENB", "EN", P["latch"], P["latch"]) + BK.nand2("EB", "RB", "EN", "ENB", P["latch"], P["latch"])
    lines += BK.chain("PC", "EN", "PREB", P["pre_chain"])
    lines += BK.nand2("DN", "PREB", "VDD", "DEC", P["dec"], P["dec"]) + S.wl_driver("RD", "DEC", "RWL0")
    lines += BK.nand2("DR", "PREB", "VDD", "DECR", P["dec"], P["dec"]) + S.wl_driver("RX", "DECR", "RX0")
    pw = PULSE[corner]
    lines.append(f"vsb SB 0 {S.pwl([(0, vdd), (T0, vdd), (T0 + 10, 0), (T0 + pw, 0), (T0 + pw + 10, vdd)])}")
    qb = vdda if job["qb"] else 0.0
    # The output latch starts on the other value, so that it must change.
    lq = vdd if job["qb"] else 0.0
    ic = [f"v(xt.QB)={qb}", f"v(xt.Q)={vdda - qb}", "v(EN)=0", f"v(ENB)={vdd}", "v(PREB)=0", f"v(LQ)={lq}", f"v(LQB)={vdd - lq}",
          f"v(RBL0)={vdd}", f"v(SA)={vdd}", f"v(SAB)={vdd}", f"v(RR0)={vdd}", f"v(RF0)={vdd}", "v(DONE)=0", "v(SAE)=0", "v(ISO)=0"]
    names = [f"v({far})", "v(RBL0)", "v(REF)", "v(SA)", "v(SAB)", "v(SAE)", "v(DOUT)", "v(xt.Q)", "v(xt.QB)", "v(RR0)",
             "v(RF0)", "v(DEC)", "i(vdd)", "i(vdda)"]
    lines += [".ic " + " ".join(ic), ".control", "option rshunt=1e12", f"tran 1p {t_end}p",
              f"wrdata @DIR@/w.txt {' '.join(names)}", ".endc", ".end"]
    _, data = S.run("\n".join(lines), ["w.txt"])
    d = data["w.txt"]
    t = d[:, 0] * 1e12
    v = {n: d[:, 2 * i + 1] for i, n in enumerate(names)}
    X = S.crossing
    rel = lambda x: None if x is None else float(x - T0)
    t_on = X(t, v[names[0]], vdda / 2, True, T0)
    t_off = X(t, v[names[0]], vdda / 2, False, t_on) if t_on is not None else None
    t_sae = X(t, v["v(SAE)"], vdd / 2, True, T0)
    t_m = X(t, v["v(SAE)"], 0.15 * vdd, True, T0)  # before the amplifier's tail conducts: the split it is given
    t_do = X(t, v["v(DOUT)"], vdd / 2, not job["qb"], T0)
    back = None
    if t_off is not None:
        back = X(t, np.minimum(np.minimum(v["v(RBL0)"], v["v(RR0)"]), v["v(RF0)"]), 0.95 * vdd, True, t_off)
    at = (lambda n: float(np.interp(t_m, t, v[n]))) if t_m is not None else (lambda n: float("nan"))
    sign = 1 if job["qb"] else -1
    window = (t >= T0) & (t <= (t_off + 50 if t_off is not None else t_end))
    r = {k: job[k] for k in ("corner", "stack", "replica", "reference", "amp")}
    r.update({k: job.get(k, 0) for k in ("qb", "weak", "ref", "off", "leak", "wl0")})
    r.update({
        "rwl_on_ps": rel(t_on), "rwl_off_ps": rel(t_off), "sae_ps": rel(t_sae), "dout_ps": rel(t_do),
        "rwl_to_dout_ps": None if None in (t_on, t_do) else float(t_do - t_on),
        "cycle_ps": rel(back),
        "split_mv": sign * (at("v(SAB)") - at("v(SA)")) * 1e3,
        "rbl_fall_mv": (vdd - at("v(RBL0)")) * 1e3, "ref_fall_mv": (vdd - at("v(REF)")) * 1e3,
        "read_ok": bool((v["v(DOUT)"][-1] > vdd / 2) == (not job["qb"])),
        "kept": bool((v["v(xt.QB)"][-1] > vdda / 2) == bool(job["qb"])),
        "qb_max_mv": float(v["v(xt.QB)"][window].max() * 1e3), "qb_min_mv": float(v["v(xt.QB)"][window].min() * 1e3),
        "energy_vdd_fj": S.energy(t, v["i(vdd)"], vdd, T0, t_end) * 1e3,
        "energy_vdda_fj": S.energy(t, v["i(vdda)"], vdda, T0, t_end) * 1e3,
    })
    return r


def front_end():
    """Clock to the word line at its far end, from the one-port bank's
    post-layout runs (build/sram/post_<corner>.txt), if they are there: the
    flop, the pulse, the predecoders and the row's gate, which this bench
    stands a start pulse and a latch in for."""
    got = {}
    for corner in R.CORNERS:
        p = OUT / f"post_{corner}.txt"
        if p.exists():
            f = p.read_text().split()
            got[corner] = float(f[f.index("clk_to_wl_ps") + 1])
    return got


def show(tag, r):
    f = lambda x: "   -  " if x is None else f"{x:6.0f}"
    print(f"{tag:42} {r['corner']}: RWL on {f(r['rwl_on_ps'])} off {f(r['rwl_off_ps'])}  SAE {f(r['sae_ps'])}  DOUT {f(r['dout_ps'])}  "
          f"cycle {f(r['cycle_ps'])} ps  split {r['split_mv']:5.0f} mV (RBL -{r['rbl_fall_mv']:3.0f}, REF -{r['ref_fall_mv']:3.0f})  "
          f"read {'ok' if r['read_ok'] else 'WRONG'}  cell {'kept' if r['kept'] else 'FLIPPED'}  "
          f"QB {r['qb_min_mv']:4.0f}..{r['qb_max_mv']:4.0f} mV  E {r['energy_vdd_fj']:5.0f} + {r['energy_vdda_fj']:4.0f} fJ", flush=True)


# What a sigma of each moves the split by (mV), about, in ss where they
# count most: the read stack, the reference cell; the amplifier's is its
# pair's sigma.
SENS = {"weak": 37.0, "ref": 12.0}


def worst(amp, fall):
    """The worst case SKEW_SIGMA from nominal: each part's sigmas in
    proportion to its effect on the split. fall: the bitline falls (a weak
    read stack, a strong reference); else it stays (a weak reference, the
    column's other cells leaking)."""
    s = {"weak": SENS["weak"] if fall else 0.0, "ref": SENS["ref"], "off": math.sqrt(2) * B.sigma_vth(amp) * 1e3}
    norm = math.sqrt(sum(x * x for x in s.values()))
    a = {k: B.SKEW_SIGMA * x / norm for k, x in s.items()}
    return {"qb": 1, "weak": a["weak"], "ref": -a["ref"], "off": a["off"]} if fall else {"qb": 0, "leak": 1, "ref": a["ref"], "off": a["off"]}


def main():
    args = [int(a) for a in sys.argv[1:]]
    rows, cols, mux = (args + [128, 128, 4][len(args):])[:3]
    base = {"rows": rows, "cols": cols, "mux": mux, "stack": STACK, "replica": REPLICA, "reference": REFERENCE, "amp": AMP}
    jobs = []
    for corner in R.CORNERS:
        b = dict(base, corner=corner)
        jobs += [("sizing", dict(b, stack=s, qb=1)) for s in STACKS]
        jobs += [("nominal stay", dict(b, qb=0))]
        for r in REPLICAS:
            for f in REFERENCES:
                for a in AMPS:
                    jobs += [("fall", dict(b, replica=r, reference=f, amp=a, **worst(a, True))),
                             ("stay", dict(b, replica=r, reference=f, amp=a, **worst(a, False)))]
        jobs += [("disturb fall", dict(b, wl0=1, **worst(AMP, True))), ("disturb stay", dict(b, wl0=1, **worst(AMP, False)))]
    with Pool(20) as pool:
        done = pool.map(read, [j for _, j in jobs])
    result = {"rows": rows, "cols": cols, "mux": mux, "chosen": {"stack": STACK, "replica": REPLICA, "reference": REFERENCE, "amp": AMP, "sizes": P}, "runs": []}
    for (what, job), r in zip(jobs, done):
        r["what"] = what
        result["runs"].append(r)
        show(f"{what} {r['stack'][0]}/{r['stack'][1]} k{r['replica']['k']} {r['replica']['p']}/{r['replica']['n']} ref {r['reference']['m']} amp {r['amp']}", r)
    # The port, with the chosen sizes: clock to DOUT, the cycle, the energy.
    fe = front_end()
    result["port"] = []
    for corner in R.CORNERS:
        pick = lambda what: next(x for x in result["runs"] if x["what"] == what and x["corner"] == corner
                                 and tuple(x["stack"]) == STACK and x["replica"] == REPLICA and x["reference"] == REFERENCE and x["amp"] == AMP)
        r, s = pick("sizing"), pick("nominal stay")
        slow = max((x["rwl_to_dout_ps"] for x in (r, s) if x["rwl_to_dout_ps"] is not None), default=None)
        ok = corner in fe and slow is not None and r["cycle_ps"] is not None
        row = {"corner": corner, "clk_to_wl_ps_one_port": fe.get(corner), "rwl_to_dout_ps": slow,
               "clk_to_dout_ps": fe[corner] + slow if ok else None,
               "cycle_ps": fe[corner] + r["cycle_ps"] - r["rwl_on_ps"] if ok else None,
               "bench_start_to_dout_ps": max(r["dout_ps"] or 0, s["dout_ps"] or 0), "bench_cycle_ps": r["cycle_ps"],
               "energy_vdd_fj": r["energy_vdd_fj"], "energy_vdda_fj": r["energy_vdda_fj"]}
        result["port"].append(row)
        print("port " + ", ".join(f"{k} {v:.0f}" if isinstance(v, float) else f"{k} {v}" for k, v in row.items()))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"port1_{rows}x{cols}.json").write_text(json.dumps(result, indent=1) + "\n")


if __name__ == "__main__":
    main()
