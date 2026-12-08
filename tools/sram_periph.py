"""ptm22's SRAM periphery, simulated as a column in ngspice: how fast a macro
reads and writes, and what an access costs, before anything is drawn. Run
where ngspice is, from the repository's top folder:

    python3 tools/sram_periph.py [rows cols mux] [rows8]   (128 128 4 64 by default)

Two supplies. The cells, and the word-line drivers that feed them, are on
VDDA (0.95 V in tt) with PTM's LP devices; everything else is logic: VDD
(0.8 V) and the HP devices. Bitlines are precharged to VDD, below the cells'
supply, which only helps a cell keep its value on a read. A word-line driver
is an LP inverter on VDDA driven from VDD: VDDA - VDD (0.15 V) is well under
an LP PMOS's threshold, so an input at VDD holds it off and no level shifter
is needed. Its pull-down is two HP NMOS in series, the upper one's gate
held at VDD (a cascode): an LP NMOS driven from VDD barely turns on in the
slow corner (its threshold there is about VDD) and left the word line falling
for most of a nanosecond; the cascode shares the word line's VDDA between two
HP devices so that neither sees more than VDD.

The one-port (6T) column, as the macro will have it:
- precharge and equalize: three PMOS, on while PRE_N is low;
- the column mux: a PMOS per column to the sense amp (read), an NMOS pair
  per column to the write driver (write);
- the sense amp: a latch (cross-coupled inverters on a tail switch, SAE)
  whose nodes the mux connects to the bitlines until SAE fires, then cuts off;
- the word line: an RC line across `cols` cells, the column under test at
  its far end; the cell read or written is the bitline's far end.

The two-port (8T) read: RBL precharged to VDD, the read stacks on it, and a
skewed inverter senses it falling.

For each corner it measures the word line's rise, the time for the bitlines
to split by SENSE_MV (the sense amp's offset with margin), the access from
the word-line driver's input to the data out, the write (word line on to the
cell flipped), and the energy each takes from VDD and VDDA. Results go to
build/sram/periph_<rows>x<cols>.json.
"""

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rules as R  # noqa: E402
import sram_bitcell as B  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "build/sram"
L = R.GATE_LENGTH

# Wires, from the tech LEF: M2 (bitlines) and M3 (word lines), minimum width.
R_PER_UM = 0.75 / 0.032  # ohm
C_PER_UM = 3.984e-4 * 0.032 + 2 * 5.678e-5  # pF
CELL_W, CELL_H = 0.850, 0.256  # um, the 6T cell
CELL8_W = 0.949
DIFF_END = 52e-9  # the bitline contact's diffusion, gate edge to the shared edge (m)

# The sense amp's input offset: sigma(Vth) of its pull-downs, AVT / sqrt(WL),
# times 3, with margin: the bitlines must split this far before SAE.
SENSE_MV = 100

# Periphery sizes (nm). HP on VDD unless named _lp (on VDDA).
P = {
    "pre": 540, "eq": 270,               # precharge, equalize (PMOS)
    "rmux": 270, "wmux": 360, "wdrv": 360,  # read mux PMOS, write mux and driver NMOS
    "sa_n": 270, "sa_p": 135, "sa_tail": 540,
    "wl_p_lp": 3240, "wl_n_cas": 3240,    # word-line driver: LP PMOS on VDDA; a cascode of two HP NMOS
    "out_n": 180, "out_p": 270,          # data-out inverter
    "rbl_pre": 270, "rsense_n": 90, "rsense_p": 540,  # 8T: RBL precharge, skewed sense inverter
}


def mos(name, d, g, s, kind, w, lp=False, ad=None):
    model = {("n", False): "ptm22_nfet", ("p", False): "ptm22_pfet",
             ("n", True): "ptm22_nfet_lp", ("p", True): "ptm22_pfet_lp"}[(kind, lp)]
    bulk = "VSS" if kind == "n" else ("VDDA" if lp else "VDD")
    # Source and drain diffusion: half a gate pitch long, as the cells have.
    a = ad if ad is not None else w * 1e-9 * R.CPP / 2 * 1e-9
    p = 2 * (w * 1e-9 + R.CPP / 2 * 1e-9)
    return f"{name} {d} {g} {s} {bulk} {model} w={w}n l={L}n ad={a:.4g} as={a:.4g} pd={p:.4g} ps={p:.4g}"


def cell6t():
    s = B.SIZES6
    a = s["pg"] * 1e-9 * DIFF_END
    p = 2 * DIFF_END + s["pg"] * 1e-9
    return "\n".join([
        ".subckt c6 BL BLB WL VDDA VSS",
        f"MPUL Q QB VDDA VDDA ptm22_pfet_lp w={s['pu']}n l={L}n",
        f"MPDL Q QB VSS VSS ptm22_nfet_lp w={s['pd']}n l={L}n",
        f"MPGL BL WL Q VSS ptm22_nfet_lp w={s['pg']}n l={s['lpg']}n ad={a:.4g} pd={p:.4g}",
        f"MPUR QB Q VDDA VDDA ptm22_pfet_lp w={s['pu']}n l={L}n",
        f"MPDR QB Q VSS VSS ptm22_nfet_lp w={s['pd']}n l={L}n",
        f"MPGR BLB WL QB VSS ptm22_nfet_lp w={s['pg']}n l={s['lpg']}n ad={a:.4g} pd={p:.4g}",
        ".ends c6",
    ])


def cell8t():
    s = B.SIZES8
    a = s["rpg"] * 1e-9 * DIFF_END
    p = 2 * DIFF_END + s["rpg"] * 1e-9
    return "\n".join([
        ".subckt c8 RBL RWL VDDA VSS",
        f"MPUL Q QB VDDA VDDA ptm22_pfet_lp w={s['pu']}n l={L}n",
        f"MPDL Q QB VSS VSS ptm22_nfet_lp w={s['pd']}n l={L}n",
        f"MPUR QB Q VDDA VDDA ptm22_pfet_lp w={s['pu']}n l={L}n",
        f"MPDR QB Q VSS VSS ptm22_nfet_lp w={s['pd']}n l={L}n",
        f"MRPD RN QB VSS VSS ptm22_nfet_lp w={s['rpd']}n l={L}n",
        f"MRPG RBL RWL RN VSS ptm22_nfet_lp w={s['rpg']}n l={L}n ad={a:.4g} pd={p:.4g}",
        ".ends c8",
    ])


def wl_driver(name, dec, wl):
    """The word-line driver: LP PMOS from VDDA, the HP cascode pull-down."""
    return [mos(f"M{name}p", wl, dec, "VDDA", "p", P["wl_p_lp"], lp=True),
            mos(f"M{name}t", wl, "VDD", f"{name}mid", "n", P["wl_n_cas"]),
            mos(f"M{name}b", f"{name}mid", dec, "VSS", "n", P["wl_n_cas"])]


def head(corner):
    c = R.CORNERS[corner]
    return [f"* sram column, {corner}", f".lib {ROOT}/libs.tech/ngspice/ptm22.lib {corner}",
            f".temp {c['temp']}", f"vdd VDD 0 {c['vdd']}", f"vdda VDDA 0 {c['vdda']}", "vss VSS 0 0"]


def pwl(points):
    return "pwl(" + " ".join(f"{t}p {v}" for t, v in points) + ")"


def word_line(cols, cell, pins_other, test_pins, w_name="WL", width=CELL_W, r=None, c=None):
    """The driver's output WL0, an RC line across `cols` cells; the last
    cell is the column under test, the others' bitlines held at VDD. r, c:
    a segment's (ohm, pF), if not the minimum-width wire's."""
    r = R_PER_UM * width if r is None else r
    c = C_PER_UM * width if c is None else c
    lines = []
    for j in range(cols):
        a, b = f"{w_name}{j}", f"{w_name}{j + 1}"
        lines.append(f"rw{j} {a} {b} {r:.3f}")
        lines.append(f"cw{j} {b} VSS {c:.4g}p")
        pins = test_pins if j == cols - 1 else pins_other
        lines.append(f"xw{j} {pins.format(wl=b, j=j)} {cell}")
    return lines, f"{w_name}{cols}"


def bit_line(rows, name, height=CELL_H, r=None, c=None):
    """An RC line of `rows` segments, node {name}0 at the periphery; r, c a
    segment's (ohm, pF), if not the minimum-width wire's."""
    r = R_PER_UM * height if r is None else r
    c = C_PER_UM * height if c is None else c
    return [f"r{name}{i} {name}{i} {name}{i + 1} {r:.3f}\nc{name}{i} {name}{i + 1} VSS {c:.4g}p" for i in range(rows)]


def run(deck, files):
    out, data = B.ngspice(deck, files)
    for f, d in data.items():
        if d is None:
            raise RuntimeError(f"{f} not written:\n{out[-3000:]}")
    return out, data


def crossing(t, v, level, rising, after=0.0):
    """First time v crosses level (rising or falling) after `after`."""
    ok = (t > after) & ((v >= level) if rising else (v <= level))
    idx = np.nonzero(ok)[0]
    if not len(idx):
        return None
    i = idx[0]
    # Interpolate only across a real crossing: the sample before on the
    # other side of the level and inside the window; else the sample itself.
    if i == 0 or t[i - 1] <= after or v[i] == v[i - 1] or ((v[i - 1] >= level) if rising else (v[i - 1] <= level)):
        return t[i]
    return t[i - 1] + (level - v[i - 1]) * (t[i] - t[i - 1]) / (v[i] - v[i - 1])


def energy(t, i, v, t0, t1):
    m = (t >= t0) & (t <= t1)
    return float(np.trapezoid(-i[m] * v, t[m]))


T_EVAL = 100  # ps: precharge off, the decoder selects the row
LONG = 4000  # ps: the word line's first, open-ended pulse, to find the timing
C_CELL_BL = 0.13e-15  # F: a cell's pass-gate drain on a bitline (junction and overlap), for the
# columns not simulated in full; the column under test has its cells' own.


def column6t(corner, rows, cols, mux, write, t_sae=None, wl_off=None):
    """One access of the 6T array: the selected row's word line across
    `cols` columns, the column under test in full, the others as their
    bitlines' capacitance with their own precharge. The word line goes off
    at wl_off (open-ended if None), the precharge back on 40 ps later."""
    c = R.CORNERS[corner]
    vdd, vdda = c["vdd"], c["vdda"]
    t_off = wl_off if wl_off is not None else T_EVAL + LONG
    t_end = t_off + 1200
    lines = head(corner) + [cell6t()]
    wl, wl_far = word_line(cols, "c6", "BO{j} BBO{j} {wl} VDDA VSS", f"BL{rows} BLB{rows} {{wl}} VDDA VSS")
    lines += wl
    # The other columns: lumped bitlines, each with its precharge.
    c_bl = rows * (C_PER_UM * CELL_H * 1e-12 + C_CELL_BL)
    for j in range(cols - 1):
        lines += [f"cbo{j} BO{j} VSS {c_bl:.4g}", f"cbbo{j} BBO{j} VSS {c_bl:.4g}",
                  mos(f"MPO{j}", f"BO{j}", "PREB", "VDD", "p", P["pre"]),
                  mos(f"MPBO{j}", f"BBO{j}", "PREB", "VDD", "p", P["pre"])]
    lines += wl_driver("WD", "DEC", "WL0")
    lines += bit_line(rows, "BL") + bit_line(rows, "BLB")
    for i in range(1, rows):
        lines.append(f"xc{i} BL{i} BLB{i} VSS VDDA VSS c6")
    lines += [mos("MPB", "BL0", "PREB", "VDD", "p", P["pre"]), mos("MPBB", "BLB0", "PREB", "VDD", "p", P["pre"]),
              mos("MPE", "BL0", "PREB", "BLB0", "p", P["eq"])]
    if write:
        lines += [mos("MWM", "BL0", "WSEL", "WD", "n", P["wmux"]), mos("MWD", "WD", "WEN", "VSS", "n", P["wdrv"]),
                  mos("MWMB", "BLB0", "WSEL", "WDB", "n", P["wmux"]), mos("MWDB", "WDB", "VSS", "VSS", "n", P["wdrv"])]
        q0 = vdda
    else:
        lines += [mos("MRM", "BL0", "RSB", "SA", "p", P["rmux"]), mos("MRMB", "BLB0", "RSB", "SAB", "p", P["rmux"])]
        for k in range(mux - 1):
            lines += [mos(f"MRO{k}", "VDD", "VDD", "SA", "p", P["rmux"]), mos(f"MROB{k}", "VDD", "VDD", "SAB", "p", P["rmux"])]
        lines += [mos("MSP", "SA", "SAB", "VDD", "p", P["sa_p"]), mos("MSN", "SA", "SAB", "TAIL", "n", P["sa_n"]),
                  mos("MSPB", "SAB", "SA", "VDD", "p", P["sa_p"]), mos("MSNB", "SAB", "SA", "TAIL", "n", P["sa_n"]),
                  mos("MST", "TAIL", "SAE", "VSS", "n", P["sa_tail"]),
                  # DOUT_N, the sense amp's SA side inverted: it rises as a 0 is read.
                  mos("MOP", "DOUTN", "SA", "VDD", "p", P["out_p"]), mos("MON", "DOUTN", "SA", "VSS", "n", P["out_n"]),
                  mos("MOPB", "DOUTP", "SAB", "VDD", "p", P["out_p"]), mos("MONB", "DOUTP", "SAB", "VSS", "n", P["out_n"]),
                  "cout DOUTN VSS 1f", "coutb DOUTP VSS 1f"]
        q0 = 0.0
    lines += [
        f"vpre PREB 0 {pwl([(0, 0), (T_EVAL, 0), (T_EVAL + 10, vdd), (t_off + 40, vdd), (t_off + 50, 0)])}",
        f"vdec DEC 0 {pwl([(0, vdd), (T_EVAL, vdd), (T_EVAL + 15, 0), (t_off, 0), (t_off + 15, vdd)])}",
    ]
    if write:
        lines += [f"vwsel WSEL 0 {pwl([(0, 0), (T_EVAL, 0), (T_EVAL + 10, vdd), (t_off, vdd), (t_off + 10, 0)])}",
                  f"vwen WEN 0 {pwl([(0, 0), (T_EVAL, 0), (T_EVAL + 10, vdd), (t_off, vdd), (t_off + 10, 0)])}"]
    elif t_sae is None:
        lines += ["vrsb RSB 0 0", "vsae SAE 0 0"]
    else:
        lines += [f"vrsb RSB 0 {pwl([(0, 0), (t_sae, 0), (t_sae + 5, vdd), (t_off + 40, vdd), (t_off + 50, 0)])}",
                  f"vsae SAE 0 {pwl([(0, 0), (t_sae, 0), (t_sae + 5, vdd), (t_off + 40, vdd), (t_off + 50, 0)])}"]
    ic = [f"v(xw{cols - 1}.Q)={q0}", f"v(xw{cols - 1}.QB)={vdda - q0}"]
    ic += [f"v(xc{i}.Q)={vdda - q0}" for i in range(1, rows)] + [f"v(xc{i}.QB)={q0}" for i in range(1, rows)]
    for j in range(cols - 1):
        ic += [f"v(xw{j}.Q)={vdda if j % 2 else 0}", f"v(xw{j}.QB)={0 if j % 2 else vdda}"]
    lines += [".ic " + " ".join(ic)]
    names = [f"v({wl_far})", "v(BL0)", "v(BLB0)", f"v(xw{cols - 1}.Q)", f"v(xw{cols - 1}.QB)", "i(vdd)", "i(vdda)"]
    if not write:
        names += ["v(SA)", "v(SAB)", "v(DOUTN)"]
    lines += [".control", "option rshunt=1e12", f"tran 1p {t_end}p", f"wrdata @DIR@/w.txt {' '.join(names)}", ".endc", ".end"]
    _, data = run("\n".join(lines), ["w.txt"])
    d = data["w.txt"]
    t = d[:, 0] * 1e12
    v = {n: d[:, 2 * k + 1] for k, n in enumerate(names)}
    v["wl"] = v[names[0]]
    v["q"], v["qb"] = v[names[3]], v[names[4]]
    return t, v, vdd, vdda, t_off, t_end


def read6t(corner, rows, cols, mux):
    t, v, vdd, vdda, _, _ = column6t(corner, rows, cols, mux, write=False)
    t_split = crossing(t, v["v(SAB)"] - v["v(SA)"], SENSE_MV / 1000, True, T_EVAL)
    if t_split is None:
        return {"corner": corner, "error": "bitlines never split"}
    t_sae = round(t_split + 10)
    t, v, vdd, vdda, t_off, t_end = column6t(corner, rows, cols, mux, write=False, t_sae=t_sae, wl_off=t_sae + 30)
    t_wl = crossing(t, v["wl"], vdda / 2, True, T_EVAL)
    t_out = crossing(t, v["v(DOUTN)"], vdd / 2, True, t_sae)
    t_restored = crossing(t, np.minimum(v["v(BL0)"], v["v(BLB0)"]), 0.95 * vdd, True, t_off + 50)
    return {"corner": corner, "wl_rise_ps": t_wl - T_EVAL, "split_ps": t_split - T_EVAL,
            "access_ps": None if t_out is None else t_out - T_EVAL,
            "precharge_ps": None if t_restored is None else t_restored - (t_off + 50),
            "cycle_ps": None if t_restored is None else t_restored - T_EVAL,
            "read_ok": bool(t_out is not None and v["q"][-1] < vdda / 2),
            "energy_vdd_fj": energy(t, v["i(vdd)"], vdd, 0, t_end) * 1e3,
            "energy_vdda_fj": energy(t, v["i(vdda)"], vdda, 0, t_end) * 1e3}


def write6t(corner, rows, cols, mux):
    t, v, vdd, vdda, _, _ = column6t(corner, rows, cols, mux, write=True)
    t_flip = crossing(t, v["qb"] - v["q"], 0, True, T_EVAL)
    if t_flip is None:
        return {"corner": corner, "error": "cell never flipped"}
    t, v, vdd, vdda, t_off, t_end = column6t(corner, rows, cols, mux, write=True, wl_off=round(t_flip + 50))
    t_wl = crossing(t, v["wl"], vdda / 2, True, T_EVAL)
    t_restored = crossing(t, np.minimum(v["v(BL0)"], v["v(BLB0)"]), 0.95 * vdd, True, t_off + 50)
    return {"corner": corner, "wl_rise_ps": t_wl - T_EVAL, "write_ps": t_flip - T_EVAL,
            "write_ok": bool(v["q"][-1] < vdda / 2 < v["qb"][-1]),
            "precharge_ps": None if t_restored is None else t_restored - (t_off + 50),
            "cycle_ps": None if t_restored is None else t_restored - T_EVAL,
            "energy_vdd_fj": energy(t, v["i(vdd)"], vdd, 0, t_end) * 1e3,
            "energy_vdda_fj": energy(t, v["i(vdda)"], vdda, 0, t_end) * 1e3}


def column8t(corner, rows, cols, wl_off=None):
    c = R.CORNERS[corner]
    vdd, vdda = c["vdd"], c["vdda"]
    t_off = wl_off if wl_off is not None else T_EVAL + LONG
    t_end = t_off + 1200
    lines = head(corner) + [cell8t()]
    wl, wl_far = word_line(cols, "c8", "RO{j} {wl} VDDA VSS", f"RBL{rows} {{wl}} VDDA VSS", "RWL", CELL8_W)
    c_bl = rows * (C_PER_UM * CELL_H * 1e-12 + C_CELL_BL)
    for j in range(cols - 1):
        lines += [f"cro{j} RO{j} VSS {c_bl:.4g}", mos(f"MPO{j}", f"RO{j}", "PREB", "VDD", "p", P["rbl_pre"])]
    lines += wl
    lines += wl_driver("WD", "DEC", "RWL0")
    lines += bit_line(rows, "RBL")
    for i in range(1, rows):
        lines.append(f"xc{i} RBL{i} VSS VDDA VSS c8")
    lines += [mos("MPR", "RBL0", "PREB", "VDD", "p", P["rbl_pre"]),
              mos("MSP", "DOUT", "RBL0", "VDD", "p", P["rsense_p"]), mos("MSN", "DOUT", "RBL0", "VSS", "n", P["rsense_n"]),
              "cout DOUT VSS 1f"]
    lines += [f"vpre PREB 0 {pwl([(0, 0), (T_EVAL, 0), (T_EVAL + 10, vdd), (t_off + 40, vdd), (t_off + 50, 0)])}",
              f"vdec DEC 0 {pwl([(0, vdd), (T_EVAL, vdd), (T_EVAL + 15, 0), (t_off, 0), (t_off + 15, vdd)])}"]
    ic = [f"v(xw{cols - 1}.QB)={vdda}", f"v(xw{cols - 1}.Q)=0"]
    ic += [f"v(xc{i}.QB)=0" for i in range(1, rows)] + [f"v(xc{i}.Q)={vdda}" for i in range(1, rows)]
    for j in range(cols - 1):
        ic += [f"v(xw{j}.Q)={vdda if j % 2 else 0}", f"v(xw{j}.QB)={0 if j % 2 else vdda}"]
    lines += [".ic " + " ".join(ic), ".control", "option rshunt=1e12", f"tran 1p {t_end}p",
              f"wrdata @DIR@/w.txt v({wl_far}) v(RBL0) v(DOUT) i(vdd) i(vdda)", ".endc", ".end"]
    _, data = run("\n".join(lines), ["w.txt"])
    d = data["w.txt"]
    t = d[:, 0] * 1e12
    return t, (d[:, k] for k in (1, 3, 5, 7, 9)), vdd, vdda, t_off, t_end


def read8t(corner, rows, cols):
    t, (wlv, rbl, dout, ivdd, ivdda), vdd, vdda, _, _ = column8t(corner, rows, cols)
    t_out = crossing(t, dout, vdd / 2, True, T_EVAL)
    if t_out is None:
        return {"corner": corner, "error": "RBL never tripped the sense"}
    t, (wlv, rbl, dout, ivdd, ivdda), vdd, vdda, t_off, t_end = column8t(corner, rows, cols, wl_off=round(t_out + 20))
    t_wl = crossing(t, wlv, vdda / 2, True, T_EVAL)
    t_restored = crossing(t, rbl, 0.95 * vdd, True, t_off + 50)
    return {"corner": corner, "wl_rise_ps": t_wl - T_EVAL, "access_ps": t_out - T_EVAL,
            "precharge_ps": None if t_restored is None else t_restored - (t_off + 50),
            "cycle_ps": None if t_restored is None else t_restored - T_EVAL,
            "energy_vdd_fj": energy(t, ivdd, vdd, 0, t_end) * 1e3, "energy_vdda_fj": energy(t, ivdda, vdda, 0, t_end) * 1e3}


def main():
    args = [int(a) for a in sys.argv[1:]]
    rows, cols, mux, rows8 = (args + [128, 128, 4, 64][len(args):])[:4]
    result = {"rows": rows, "cols": cols, "mux": mux, "rows8": rows8, "sizes": P, "read6t": [], "write6t": [], "read8t": []}
    for corner in R.CORNERS:
        for name, fn, a in (("read6t", read6t, (rows, cols, mux)), ("write6t", write6t, (rows, cols, mux)),
                            ("read8t", read8t, (rows8, 32))):
            r = fn(corner, *a)
            result[name].append(r)
            print(f"{name} {corner}: " + ", ".join(f"{k} {v:.1f}" if isinstance(v, float) else f"{k} {v}"
                                                   for k, v in r.items() if k != "corner"), flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"periph_{rows}x{cols}.json").write_text(json.dumps(result, indent=1) + "\n")


if __name__ == "__main__":
    main()
