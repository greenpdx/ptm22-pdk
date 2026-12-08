"""The SRAM macro's timing and power for Liberty, post-layout: run where
ngspice is, from the repository's top folder, after sram_pex.py has
measured the bank's wires:

    python3 tools/sram_char.py [rows cols] corner      (64 128 by default)

Writes build/sram/char_{rows}x{cols}_{corner}.json:

  - setup and hold of an address bit (A0; WE and EN have the same flops)
    and of DIN (the far data block's flop, at the end of CK's line), for a
    rising and a falling bit, against CLK's rising edge: bisected to 2 ps
    on a bench of the control strip as extracted, CK's and CKB's lines
    with the data blocks' gates, the far data block;
  - CLK's least high time that still starts an access (the word-line
    enable latch set by the clock pulse);
  - the input capacitance of CLK, A0 and DIN: the charge their source gives
    over a swing, over the swing;
  - clock to DOUT, rising and falling, and DOUT's transition, at three
    loads: the whole bank post-layout (sram_bank_ctl.py's bench);
  - the cycle and the energy of a read and a write, from the same bench.
"""

import json
import re
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rules as R  # noqa: E402
import sram_bank as BK  # noqa: E402
import sram_bank_ctl as BC  # noqa: E402
import sram_logic_layout as LG  # noqa: E402
import sram_periph as S  # noqa: E402
import sram_periph_layout as PL  # noqa: E402

OUT = BC.OUT
LOADS_FF = [2, 10, 40]
T0 = 1000  # the edge under test (ps); a first clock at 100 loads the old bit


def blocks(pex, cols):
    """The control (without PREB's last stage) and the far data block, as
    the post-layout bank has them."""
    g = cols // 4 - 1
    bottom, top, _ = LG.control_columns()
    ctl = BC.with_junctions(LG.device_netlist("ctl", LG.CONTROL_PINS + ["PREI"], [top, bottom]))
    ctl = BC.with_caps(ctl, pex.caps("XCTL", BC.subckt_nets(ctl)[1], "c"))
    dbn = BC.with_junctions(LG.device_netlist("db", LG.DATABIT_PINS, list(LG.databit_columns())))
    dbn = BC.with_caps(dbn, pex.caps("XCP", [(n, f"{n}_{g}") for n in BC.subckt_nets(dbn)[1]], "d"))
    return ctl, dbn


def bench(corner, rows, cols, pex, waves, measure, t_end=T0 + 600):
    """The control and the far data block; waves: {source: pwl points};
    measure: node names to write. Returns t (ps) and {node: v}."""
    c = R.CORNERS[corner]
    vdd = c["vdd"]
    groups = cols // 4
    per = groups // BC.SEG
    width = cols * S.CELL_W
    ctl, dbn = blocks(pex, cols)
    lines = S.head(corner) + [ctl, dbn]
    pins = {n: 0.0 for n in LG.CTL_DOWN}
    pins["EN"] = vdd
    for n, pts in waves.items():
        lines.append(f"v{n} {n} 0 {S.pwl(pts)}")
    for n, v in pins.items():
        if n not in waves:
            lines.append(f"v{n} {n} 0 {v}")
    lines += ["vpreb PREB 0 0", f"vrbl RBL 0 {vdd}"]  # precharge on, the replica bitline high: no access ends
    lines.append("xctl " + " ".join(LG.CONTROL_PINS) + " PREI ctl")
    loads = {"CK": [("p", 180), ("p", 180), ("n", 180), ("n", 180)], "CKB": [("p", 180), ("p", 180), ("n", 180), ("n", 180)],
             "WENB": [("p", 240), ("n", 120), ("p", 240), ("n", 120)]}
    far = {}
    for net, gates in loads.items():
        ld = [BC.gl(f"ML{net}{{i}}_{g}_{m}", "{n}", w, kind) for g in range(per) for m, (kind, w) in enumerate(gates)]
        lad, far[net] = BC.ladder(net.lower(), net, width, ld, pex.get(net))
        lines += lad
    if "DIN" not in waves:
        lines.append("vdin DIN 0 0")
    lines += [f"xdb DIN DOUT WG WGB DN DP {far['CK']} {far['CKB']} {far['WENB']} VDD VSS db", "vdn DN 0 0", "vdp DP 0 0"]
    names = [f"v({n})" for n in measure]
    lines += [".control", "option rshunt=1e12", f"tran 1p {t_end}p", f"wrdata @DIR@/b.txt {' '.join(names)}", ".endc", ".end"]
    _, data = S.run("\n".join(lines), ["b.txt"])
    d = data["b.txt"]
    return d[:, 0] * 1e12, {n: d[:, 2 * i + 1] for i, n in enumerate(names)}


def clock(vdd, high=400):
    """A first edge at 100 (loads the old bit), the one under test at T0."""
    return [(0, 0), (100, 0), (110, vdd), (100 + high, vdd), (110 + high, 0), (T0, 0), (T0 + 10, vdd)]


def captured(corner, rows, cols, pex, pin, q, t_change, old, new):
    """Whether the flop holds `new` after T0, the pin going old -> new at t_change."""
    vdd = R.CORNERS[corner]["vdd"]
    a, b = old * vdd, new * vdd
    tc = max(t_change, 450)
    wave = [(0, a), (tc, a), (tc + 10, b)]
    t, v = bench(corner, rows, cols, pex, {"CLK": clock(vdd), pin: wave}, [q])
    y = float(np.interp(T0 + 400, t, v[f"v({q})"]))
    return (y > vdd / 2) == bool(new)


def bisect(ok_at, lo, hi, step=2):
    """The least x in [lo, hi] with ok_at(x) true, ok_at rising in x."""
    assert ok_at(hi), "never right"
    if ok_at(lo):
        return lo
    while hi - lo > step:
        mid = (lo + hi) / 2
        if ok_at(mid):
            hi = mid
        else:
            lo = mid
    return hi


def hold_ok(corner, rows, cols, pex, pin, q, h, bit):
    """The bit set long before T0, changing at T0 + h: is the bit kept?"""
    vdd = R.CORNERS[corner]["vdd"]
    a, b = bit * vdd, (1 - bit) * vdd
    wave = [(0, b), (450, b), (460, a), (T0 + h, a), (T0 + h + 10, b)]
    t, v = bench(corner, rows, cols, pex, {"CLK": clock(vdd), pin: wave}, [q])
    y = float(np.interp(T0 + 400, t, v[f"v({q})"]))
    return (y > vdd / 2) == bool(bit)


def flop(corner, rows, cols, pex, pin, q):
    out = {}
    for new, edge in ((1, "rise"), (0, "fall")):
        out[f"setup_{edge}_ps"] = bisect(lambda s: captured(corner, rows, cols, pex, pin, q, T0 - s, 1 - new, new), -150, 300)
        out[f"hold_{edge}_ps"] = bisect(lambda h: hold_ok(corner, rows, cols, pex, pin, q, h, new), -150, 300)
    return out


PROBES = ["xctl.WLL", "xctl.A0Q", "xdb.DQ"]


def pulse_ok(corner, rows, cols, pex, wave):
    """A0 and DIN 0 -> 1 at 450: after this clock, is the word-line enable
    set and both bits caught (through the flops' slaves)?"""
    vdd = R.CORNERS[corner]["vdd"]
    step = [(0, 0), (450, 0), (460, vdd)]
    t, v = bench(corner, rows, cols, pex, {"CLK": wave, "A0": step, "DIN": step}, PROBES, t_end=T0 + 800)
    return all(float(np.interp(T0 + 600, t, v[f"v({p})"])) > vdd / 2 for p in PROBES)


def min_high(corner, rows, cols, pex):
    """CLK's least high time at T0 that still starts an access and lets the
    bits through."""
    vdd = R.CORNERS[corner]["vdd"]
    return bisect(lambda w: pulse_ok(corner, rows, cols, pex, [(0, 0), (100, 0), (110, vdd), (400, vdd), (410, 0), (T0, 0),
                                                                (T0 + 10, vdd), (T0 + 10 + w, vdd), (T0 + 20 + w, 0)]), 5, 400)


def min_low(corner, rows, cols, pex):
    """CLK's least low time before T0: the bits change while it is high,
    the flops' masters open only while it is low."""
    vdd = R.CORNERS[corner]["vdd"]
    return bisect(lambda w: pulse_ok(corner, rows, cols, pex, [(0, 0), (100, 0), (110, vdd), (T0 - w - 10, vdd), (T0 - w, 0),
                                                                (T0, 0), (T0 + 10, vdd)]), 5, 400)


def input_cap(corner, rows, cols, pex, pin):
    """The charge the pin's source gives over a 0 -> VDD ramp, over VDD
    (CLK held low for the data pins: their flops' masters open)."""
    vdd = R.CORNERS[corner]["vdd"]
    wave = [(0, 0), (500, 0), (520, vdd)]
    waves = {pin: wave} if pin == "CLK" else {"CLK": [(0, 0)], pin: wave}
    t, i = _current(corner, rows, cols, pex, waves, pin)
    sel = (t > 480) & (t < 780)
    trapz = getattr(np, "trapezoid", None) or np.trapz
    q = float(trapz(-i[sel], t[sel] * 1e-12))
    return q / vdd * 1e12  # pF


def _current(corner, rows, cols, pex, waves, pin):
    c = R.CORNERS[corner]
    vdd = c["vdd"]
    groups = cols // 4
    per = groups // BC.SEG
    width = cols * S.CELL_W
    ctl, dbn = blocks(pex, cols)
    lines = S.head(corner) + [ctl, dbn]
    for n, pts in waves.items():
        lines.append(f"v{n} {n} 0 {S.pwl(pts)}")
    for n in LG.CTL_DOWN:
        if n not in waves:
            lines.append(f"v{n} {n} 0 {vdd if n == 'EN' else 0}")
    lines += ["vpreb PREB 0 0", f"vrbl RBL 0 {vdd}", "xctl " + " ".join(LG.CONTROL_PINS) + " PREI ctl"]
    far = {}
    for net in ("CK", "CKB", "WENB"):
        ld = [BC.gl(f"ML{net}{{i}}_{g}_{m}", "{n}", w, kind) for g in range(per)
              for m, (kind, w) in enumerate([("p", 180), ("p", 180), ("n", 180), ("n", 180)])]
        lad, far[net] = BC.ladder(net.lower(), net, width, ld, pex.get(net))
        lines += lad
    if "DIN" not in waves:
        lines.append("vdin DIN 0 0")
    lines += [f"xdb DIN DOUT WG WGB DN DP {far['CK']} {far['CKB']} {far['WENB']} VDD VSS db", "vdn DN 0 0", "vdp DP 0 0"]
    lines += [".control", "option rshunt=1e12", "tran 1p 800p", f"wrdata @DIR@/i.txt i(v{pin})", ".endc", ".end"]
    _, data = S.run("\n".join(lines), ["i.txt"])
    d = data["i.txt"]
    return d[:, 0] * 1e12, d[:, 1]


def op_power(corner, body, t_end=3000):
    """The static power (nW) of a deck's body: its supplies' mean draw over
    the last 500 ps of a 3 ns run (a DC point alone may leave a latch at
    its metastable middle, drawing through both halves)."""
    c = R.CORNERS[corner]
    lines = S.head(corner) + body + [".control", "option rshunt=1e12", f"tran 1p {t_end}p",
                                     "wrdata @DIR@/p.txt i(vdd) i(vdda)", ".endc", ".end"]
    _, data = S.run("\n".join(lines), ["p.txt"])
    d = data["p.txt"]
    t = d[:, 0] * 1e12
    sel = t > t_end - 500
    return float(np.mean(np.abs(d[sel, 1])) * c["vdd"] + np.mean(np.abs(d[sel, 3])) * c["vdda"]) * 1e9


def leakage(corner, rows, cols, pex):
    """Idle: every bitcell (its bitlines precharged, its word line low), each
    driver row (its row off), the control (the clock low), each group and
    data block. The column bands' muxes and precharge are left out: off, or
    on to a bitline already at VDD. nW, and the parts."""
    vdd, vdda = R.CORNERS[corner]["vdd"], R.CORNERS[corner]["vdda"]
    cell = op_power(corner, [S.cell6t(), "vbl BL 0 {}".format(vdd), "vblb BLB 0 {}".format(vdd), "vwl WL 0 0",
                             "xc BL BLB WL VDDA VSS c6", f".nodeset v(xc.Q)=0 v(xc.QB)={vdda}"])
    row = op_power(corner, BK.nand2("XRN", "PA", "PB", "DEC", BK.G["row_nand_n"], BK.G["row_nand_p"])
                   + S.wl_driver("XWD", "DEC", "WL") + ["vpa PA 0 0", "vpb PB 0 0"])
    ctl, dbn = blocks(pex, cols)
    # One clock, so every flop and latch has resolved; EN low, no access.
    clk = S.pwl([(0, 0), (300, 0), (310, vdd), (800, vdd), (810, 0)])
    clkb = S.pwl([(0, vdd), (300, vdd), (310, 0), (800, 0), (810, vdd)])
    ins = [f"v{n} {n} 0 {clk if n == 'CLK' else 0}" for n in LG.CTL_DOWN]
    control = op_power(corner, [ctl] + ins + ["vpreb PREB 0 0", f"vrbl RBL 0 {vdd}", "xctl " + " ".join(LG.CONTROL_PINS) + " PREI ctl"])
    data = op_power(corner, [dbn, "vdin DIN 0 0", f"vck CK 0 {clk}", f"vckb CKB 0 {clkb}", f"vwenb WENB 0 {vdd}",
                             "vdn DN 0 0", f"vdp DP 0 {S.pwl([(0, 0), (1000, 0), (1010, vdd), (1200, vdd), (1210, 0)])}",
                             "xdb DIN DOUT WG WGB DN DP CK CKB WENB VDD VSS db"])
    group = op_power(corner, [PL.group_netlist(), f"vmo MO 0 {vdd}", f"vmob MOB 0 {vdd}", "vsae SAE 0 0", "vwg WG 0 0", "vwgb WGB 0 0",
                              "xg MO MOB WD WDB SAE WG WGB DOUTN DOUTP VDD VSS ptm22_sram__group"])
    n_cells = (rows + 1) * (cols + 1)  # the array, the RWL row, the replica column (its cells count as whole ones)
    parts = {"array": cell * n_cells, "row_drivers": row * (rows + 2), "control": control, "groups": (data + group) * (cols // 4)}
    return sum(parts.values()), {k: round(v, 1) for k, v in parts.items()}


def read_arcs(corner, rows, cols, pex):
    out = {"rise": [], "fall": []}
    vdd = R.CORNERS[corner]["vdd"]
    for load in LOADS_FF:
        for value, edge in ((1, "rise"), (0, "fall")):
            t, v, n, vdd, vdda, t_end = BC.bank(corner, rows, cols, False, pex=pex, dout_ff=load, value=value)
            t_clk = S.crossing(t, v["v(CLK)"], vdd / 2, True, 0)
            d = v["v(DOUT)"]
            rising = bool(value)
            t50 = S.crossing(t, d, vdd / 2, rising, t_clk)
            lo, hi = (0.2, 0.8) if rising else (0.8, 0.2)
            ta, tb = S.crossing(t, d, lo * vdd, rising, t_clk), S.crossing(t, d, hi * vdd, rising, t_clk)
            out[edge].append({"load_ff": load, "delay_ps": t50 - t_clk if t50 else None,
                              "transition_ps": (tb - ta) if (ta and tb) else None})
    return out


def main():
    argv = sys.argv[1:]
    corner = argv[-1]
    nums = [int(a) for a in argv[:-1]]
    rows, cols = (nums + [64, 128][len(nums):])[:2]
    pex = BC.Pex(OUT / f"pex_{rows}x{cols}.json")
    res = {"corner": corner, "vdd": R.CORNERS[corner]["vdd"], "vdda": R.CORNERS[corner]["vdda"]}
    res["addr"] = flop(corner, rows, cols, pex, "A0", "xctl.A0Q")
    print("A0", res["addr"], flush=True)
    res["din"] = flop(corner, rows, cols, pex, "DIN", "xdb.DQ")
    print("DIN", res["din"], flush=True)
    res["clk_min_high_ps"] = min_high(corner, rows, cols, pex)
    res["clk_min_low_ps"] = min_low(corner, rows, cols, pex)
    print("CLK min high, low", res["clk_min_high_ps"], res["clk_min_low_ps"], flush=True)
    res["cap_pf"] = {p: input_cap(corner, rows, cols, pex, p) for p in ("CLK", "A0", "DIN")}
    print("caps", res["cap_pf"], flush=True)
    res["leakage_nw"], res["leakage_parts_nw"] = leakage(corner, rows, cols, pex)
    print("leakage", res["leakage_nw"], res["leakage_parts_nw"], flush=True)
    res["dout"] = read_arcs(corner, rows, cols, pex)
    print("DOUT", res["dout"], flush=True)
    full = json.loads((OUT / f"bank_ctl_{rows}x{cols}_k{BK.REPLICA_K}_pex_{corner}.json").read_text())[0]
    res["bank"] = full
    (OUT / f"char_{rows}x{cols}_{corner}.json").write_text(json.dumps(res, indent=1) + "\n")


if __name__ == "__main__":
    main()
