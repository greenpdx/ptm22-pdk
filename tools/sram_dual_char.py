"""The two-port SRAM macro's timing and power for Liberty, post-layout: run
where ngspice is, from the repository's top folder, after sram_dual_pex.py
has measured the macro's wires and sram_dual_ctl.py --pex has run:

    python3 tools/sram_dual_char.py [rows cols] corner [JOBS=n]      (128 128 by default)

Writes build/sram/dual/char_{rows}x{cols}_{corner}.json:

  - setup and hold against CLK's rising edge, for a rising and a falling
    bit, as tables over the bit's transition and the clock's (20 to 80 %):
    port 0's address (A0; EN0, WE0 and WM0 have the same flip-flops on the
    same clock), port 0's DIN (the far data block's flip-flop, at the end of
    the clock's lines), port 1's address (EN1 the same). Each entry is
    bisected to 2 ps on a bench of that port's control strip as extracted,
    with (port 0) the clock's lines, the data blocks' gates on them and the
    far data block. A bit is caught when its flip-flop holds it after the edge;
  - CLK's least high and low times that still start an access and catch
    the bits, the worse of the two strips';
  - the input capacitance of CLK, A0, WM0, DIN0 and A1: the charge their
    source gives over a swing, over the swing;
  - clock to DOUT0 and DOUT1, rising and falling, and their transitions, as
    tables over the clock's transition and the load: the whole macro
    post-layout (sram_dual_ctl.py's bench), a read at the far cell;
  - the least period (the longest of the reads' and the write's cycles) and
    each operation's energy, from sram_dual_ctl.py's results;
  - the leakage, by parts.
"""

import json
import os
import re
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rules as R  # noqa: E402
import sram_bank as BK  # noqa: E402
import sram_bank_ctl as BC  # noqa: E402
import sram_dual_ctl as D  # noqa: E402
import sram_logic_layout as LG  # noqa: E402
import sram_periph as S  # noqa: E402
import sram_periph_layout as PL  # noqa: E402

OUT = D.OUT
LOADS_FF = [2, 10, 40]
SLEWS_PS = [10, 50, 150]  # 20 to 80 %
SCALE = {"tt": 1, "ss": 3, "ff": 1}  # a corner's times against tt's: the benches' clocks and ranges
MASKS = D.MASKS
PEX = {}


def pex_of(rows, cols):
    key = (rows, cols)
    if key not in PEX:
        PEX[key] = BC.Pex(OUT / f"pex_{rows}x{cols}.json")
    return PEX[key]


def ramp(t50, a, b, slew):
    """a -> b, its middle at t50, slew its 20 to 80 % time."""
    full = slew / 0.6
    return [(t50 - full / 2, a), (t50 + full / 2, b)]


def blocks(rows, cols, port):
    """A port's control strip (without PREB's last stage), its pins, and
    the far data block, as the post-layout macro has them."""
    pex = pex_of(rows, cols)
    masks = MASKS if port == 0 else 0
    bottom, top, _ = LG.control_columns(None, rows, port, masks)
    down, up = LG.control_ports(rows, port, masks)
    ctl = BC.with_junctions(LG.device_netlist(f"ctl{port}", down + up + ["VDD", "VSS", "PREI"], [top, bottom]))
    ctl = BC.with_caps(ctl, pex.caps(f"XCTL{port}", BC.subckt_nets(ctl)[1], f"c{port}"))
    g = cols // 4 - 1
    dbn = BC.with_junctions(LG.device_netlist("db", LG.DATABIT_PINS, list(LG.databit_columns())))
    dbn = BC.with_caps(dbn, pex.caps("XCP0", [(n, f"{n}_{g}") for n in BC.subckt_nets(dbn)[1]], "d"))
    return ctl, down, up, dbn


def bench_lines(corner, rows, cols, port, waves):
    """The strip, its inputs (waves: {pin: pwl points}; the rest low, EN
    high), no access ending (PREB low, the replica bitline high); port 0:
    CK's and CKB's lines with the data blocks' gates, the far data block."""
    vdd = R.CORNERS[corner]["vdd"]
    pex = pex_of(rows, cols)
    ctl, down, up, dbn = blocks(rows, cols, port)
    lines = S.head(corner) + [ctl, dbn]
    for n in down + (["DIN"] if port == 0 else []):
        if n in waves:
            lines.append(f"v{n} {n} 0 {S.pwl(waves[n])}")
        else:
            lines.append(f"v{n} {n} 0 {vdd if n == 'EN' else 0}")
    lines += ["vpreb PREB 0 0", f"vrbl RBL 0 {vdd}"]
    lines.append("xctl " + " ".join(down + up) + f" VDD VSS PREI ctl{port}")
    if port == 0:
        groups = cols // 4
        per = groups // BC.SEG
        width = cols * D.CELL_W
        far = {}
        for net in ("CK", "CKB"):
            ld = [BC.gl(f"ML{net}{{i}}_{g}_{m}", "{n}", w, kind) for g in range(per)
                  for m, (kind, w) in enumerate([("p", 180), ("p", 180), ("n", 180), ("n", 180)])]
            lad, far[net] = BC.ladder(net.lower(), net, width, ld, pex.get(net))
            lines += lad
        lines += [f"xdb DIN DOUT WG WGB DN DP {far['CK']} {far['CKB']} WENB{MASKS - 1} VDD VSS db", "vdn DN 0 0", "vdp DP 0 0"]
    return lines


def bench(corner, rows, cols, port, waves, measure, t_end):
    names = [f"v({n})" for n in measure]
    lines = bench_lines(corner, rows, cols, port, waves)
    lines += [".control", "option rshunt=1e12", "option klu", f"tran 1p {t_end}p", f"wrdata @DIR@/b.txt {' '.join(names)}", ".endc", ".end"]
    d = D.run("\n".join(lines), ["b.txt"])["b.txt"]
    return d[:, 0] * 1e12, {n: d[:, 2 * i + 1] for i, n in enumerate(measure)}


def times(corner):
    k = SCALE[corner]
    return {"first": 100 * k, "high": 300 * k, "set": 500 * k, "t0": 1000 * k + 200, "look": 400 * k}


def clock(corner, slew):
    """A first edge (loads the old bit), then the one under test, its middle at t0."""
    vdd, T = R.CORNERS[corner]["vdd"], times(corner)
    return [(0, 0), (T["first"], 0), (T["first"] + 10, vdd), (T["first"] + T["high"], vdd), (T["first"] + T["high"] + 10, 0)] + ramp(T["t0"], 0, vdd, slew)


def held(corner, rows, cols, port, pin, q, wave, slew_c, want):
    vdd, T = R.CORNERS[corner]["vdd"], times(corner)
    t, v = bench(corner, rows, cols, port, {"CLK": clock(corner, slew_c), pin: wave}, [q], T["t0"] + T["look"] + 50)
    return (float(np.interp(T["t0"] + T["look"], t, v[q])) > vdd / 2) == bool(want)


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


def constraint(job):
    """One table entry: setup or hold of pin (its flip-flop's output q) for a
    bit going to `new`, the bit's and the clock's transitions."""
    corner, rows, cols, port, pin, q, kind, new, slew_d, slew_c = job
    vdd, T, k = R.CORNERS[corner]["vdd"], times(corner), SCALE[corner]
    a, b = (1 - new) * vdd, new * vdd
    lo, hi = -150 * k - slew_d, 300 * k + slew_d + slew_c

    def setup_ok(s):  # old -> new, its middle s before the clock's
        return held(corner, rows, cols, port, pin, q, [(0, a)] + ramp(T["t0"] - s, a, b, slew_d), slew_c, new)

    def hold_ok(h):  # new long before, back to old h after the clock's middle
        return held(corner, rows, cols, port, pin, q, [(0, a)] + ramp(T["set"], a, b, 10) + ramp(T["t0"] + h, b, a, slew_d), slew_c, new)

    try:
        return round(bisect(setup_ok if kind == "setup" else hold_ok, lo, hi), 1)
    except Exception as e:  # noqa: BLE001
        return f"failed: {str(e)[-200:]}"


def pulse(job):
    """CLK's least high (or low) time at the edge under test that still
    starts an access and catches a bit that changed before it."""
    corner, rows, cols, port, kind = job
    vdd, T, k = R.CORNERS[corner]["vdd"], times(corner), SCALE[corner]
    step = [(0, 0), (T["set"], 0), (T["set"] + 10, vdd)]
    probes = ["xctl.WLL", "xctl.A0Q"] + (["xdb.DQ"] if port == 0 else [])
    waves = {"A0": step, "DIN": step} if port == 0 else {"A0": step}
    t0 = T["t0"]

    def ok(w):
        if kind == "high":
            ck = [(0, 0), (T["first"], 0), (T["first"] + 10, vdd), (T["first"] + T["high"], vdd), (T["first"] + T["high"] + 10, 0),
                  (t0 - 5, 0), (t0 + 5, vdd), (t0 + 5 + w, vdd), (t0 + 15 + w, 0)]
        else:
            ck = [(0, 0), (T["first"], 0), (T["first"] + 10, vdd), (t0 - w - 15, vdd), (t0 - w - 5, 0), (t0 - 5, 0), (t0 + 5, vdd)]
        # the latch WLL is set by the pulse and stays (no access ends on this bench)
        t, v = bench(corner, rows, cols, port, dict(waves, CLK=ck), probes, t0 + T["look"] + 250 * k)
        return all(float(np.interp(t0 + T["look"] + 200 * k, t, v[p])) > vdd / 2 for p in probes)

    try:
        return round(bisect(ok, 5, 400 * k), 1)
    except Exception as e:  # noqa: BLE001
        return f"failed: {str(e)[-200:]}"


def input_cap(job):
    """The charge the pin's source gives over a 0 -> VDD ramp, over VDD
    (CLK low for the data pins: their flip-flops' masters open). pF."""
    corner, rows, cols, port, pin = job
    vdd = R.CORNERS[corner]["vdd"]
    wave = [(0, 0), (500, 0), (520, vdd)]
    waves = {pin: wave} if pin == "CLK" else {"CLK": [(0, 0)], pin: wave}
    lines = bench_lines(corner, rows, cols, port, waves)
    lines += [".control", "option rshunt=1e12", "option klu", "tran 1p 900p", f"wrdata @DIR@/i.txt i(v{pin})", ".endc", ".end"]
    d = D.run("\n".join(lines), ["i.txt"])["i.txt"]
    t, i = d[:, 0] * 1e12, d[:, 1]
    sel = (t > 480) & (t < 880)
    trapz = getattr(np, "trapezoid", None) or np.trapz
    return float(trapz(-i[sel], t[sel] * 1e-12)) / vdd * 1e12


def arc(job):
    """Clock to an output and its transition: a read of `value` at the far
    cell, the clock's transition and the output's load."""
    corner, rows, cols, port, value, slew_c, load = job
    kw = dict(op0="read") if port == 0 else dict(op1=True)
    try:
        t, v, vdd, vdda, t_end = D.macro(corner, rows, cols, value=value, over={"clk_tr": slew_c / 0.6}, pex=pex_of(rows, cols), dout_ff=load, **kw)
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)[-200:]}
    t_clk = S.crossing(t, v["clk"], vdd / 2, True, D.T0 + D.GAP[corner] - 200)
    d = v[f"dout{port}"]
    rising = bool(value)
    t50 = S.crossing(t, d, vdd / 2, rising, t_clk)
    lo, hi = (0.2, 0.8) if rising else (0.8, 0.2)
    ta, tb = S.crossing(t, d, lo * vdd, rising, t_clk), S.crossing(t, d, hi * vdd, rising, t_clk)
    return {"delay_ps": round(t50 - t_clk, 1) if t50 else None, "transition_ps": round(tb - ta, 1) if (ta and tb) else None}


def op_power(corner, body, t_end=3000):
    """The static power (nW) of a deck's body: its supplies' mean draw over
    the last 500 ps of a run (a DC point alone may leave a latch at its
    metastable middle, drawing through both halves)."""
    c = R.CORNERS[corner]
    lines = S.head(corner) + body + [".control", "option rshunt=1e12", f"tran 1p {t_end}p", "wrdata @DIR@/p.txt i(vdd) i(vdda)", ".endc", ".end"]
    d = D.run("\n".join(lines), ["p.txt"])["p.txt"]
    t = d[:, 0] * 1e12
    sel = t > t_end - 500
    return float(np.mean(np.abs(d[sel, 1])) * c["vdd"] + np.mean(np.abs(d[sel, 3])) * c["vdda"]) * 1e9


def leak(job):
    """One part's idle power, nW: a cell (bitlines precharged, word lines
    low), a driver row (off), a strip (the clock low, after one clock so
    every latch has resolved), a group with its data block."""
    corner, rows, cols, part = job
    vdd, vdda = R.CORNERS[corner]["vdd"], R.CORNERS[corner]["vdda"]
    clk = S.pwl([(0, 0), (300, 0), (310, vdd), (800, vdd), (810, 0)])
    clkb = S.pwl([(0, vdd), (300, vdd), (310, 0), (800, 0), (810, vdd)])
    if part == "cell":
        return op_power(corner, [D.cell10("c10"), f"vbl BL 0 {vdd}", f"vblb BLB 0 {vdd}", f"vxb XB 0 {vdd}", f"vxbb XBB 0 {vdd}",
                                 "xc BL BLB VSS XB XBB VSS VSS VDDA VSS c10", f".ic v(xc.Q)=0 v(xc.QB)={vdda}"])
    if part == "row":
        return op_power(corner, BK.nand2("XRN", "PA", "PB", "DEC", BK.G["row_nand_n"], BK.G["row_nand_p"])
                        + S.wl_driver("XWD", "DEC", "WL") + ["vpa PA 0 0", "vpb PB 0 0"])
    if part in ("control0", "control1"):
        port = int(part[-1])
        ctl, down, up, _ = blocks(rows, cols, port)
        ins = [f"v{n} {n} 0 {clk if n == 'CLK' else 0}" for n in down]
        return op_power(corner, [ctl] + ins + ["vpreb PREB 0 0", f"vrbl RBL 0 {vdd}", "xctl " + " ".join(down + up) + f" VDD VSS PREI ctl{port}"])
    _, _, _, dbn = blocks(rows, cols, 0)
    data = op_power(corner, [dbn, "vdin DIN 0 0", f"vck CK 0 {clk}", f"vckb CKB 0 {clkb}", f"vwenb WENB 0 {vdd}", "vdn DN 0 0",
                             f"vdp DP 0 {S.pwl([(0, 0), (1000, 0), (1010, vdd), (1200, vdd), (1210, 0)])}",
                             "xdb DIN DOUT WG WGB DN DP CK CKB WENB VDD VSS db"])
    group = op_power(corner, [PL.group_netlist(), f"vmo MO 0 {vdd}", f"vmob MOB 0 {vdd}", "vsae SAE 0 0", "vwg WG 0 0", "vwgb WGB 0 0",
                              "xg MO MOB WD WDB SAE WG WGB DOUTN DOUTP VDD VSS ptm22_sram__group"])
    return data + group


def work(task):
    kind, job = task
    return {"constraint": constraint, "pulse": pulse, "cap": input_cap, "arc": arc, "leak": leak}[kind](job)


def main():
    argv = sys.argv[1:]
    n_jobs = int(os.environ.get("SRAM_JOBS", 0)) or min(max(1, (os.cpu_count() or 2) - 2), 22)
    for a in [a for a in argv if a.startswith("JOBS=")]:
        n_jobs = max(1, int(a.split("=")[1]))
    argv = [a for a in argv if "=" not in a]
    corner = argv[-1]
    nums = [int(a) for a in argv[:-1]]
    rows, cols = (nums + [128, 128][len(nums):])[:2]
    flops = {("port0", "addr"): (0, "A0", "xctl.A0Q"), ("port0", "din"): (0, "DIN", "xdb.DQ"), ("port1", "addr"): (1, "A0", "xctl.A0Q")}
    tasks = {}
    for key, (port, pin, q) in flops.items():
        for kind in ("setup", "hold"):
            for new, edge in ((1, "rise"), (0, "fall")):
                for i, sd in enumerate(SLEWS_PS):
                    for j, sc in enumerate(SLEWS_PS):
                        tasks[key + (f"{kind}_{edge}_ps", i, j)] = ("constraint", (corner, rows, cols, port, pin, q, kind, new, sd, sc))
    for port in (0, 1):
        for kind in ("high", "low"):
            tasks[("pulse", port, kind)] = ("pulse", (corner, rows, cols, port, kind))
        for value, edge in ((1, "rise"), (0, "fall")):
            for i, sc in enumerate(SLEWS_PS):
                for j, load in enumerate(LOADS_FF):
                    tasks[(f"port{port}", "dout", edge, i, j)] = ("arc", (corner, rows, cols, port, value, sc, load))
    for name, (port, pin) in {"CLK": (0, "CLK"), "A0": (0, "A0"), "WM0": (0, "WM0"), "DIN0": (0, "DIN"), "A1": (1, "A0"), "CLK1": (1, "CLK")}.items():
        tasks[("cap", name)] = ("cap", (corner, rows, cols, port, pin))
    for part in ("cell", "row", "control0", "control1", "group"):
        tasks[("leak", part)] = ("leak", (corner, rows, cols, part))
    keys = list(tasks)
    with Pool(min(len(keys), n_jobs)) as pool:
        done = dict(zip(keys, pool.map(work, [tasks[k] for k in keys], chunksize=1)))
    n = len(SLEWS_PS)
    res = {"corner": corner, "vdd": R.CORNERS[corner]["vdd"], "vdda": R.CORNERS[corner]["vdda"], "slews_ps": SLEWS_PS, "loads_ff": LOADS_FF,
           "port0": {"addr": {}, "din": {}, "dout": {}}, "port1": {"addr": {}, "dout": {}}}
    bad = []
    for (pk, fk) in flops:
        for kind in ("setup", "hold"):
            for edge in ("rise", "fall"):
                name = f"{kind}_{edge}_ps"
                table = [[done[(pk, fk, name, i, j)] for j in range(n)] for i in range(n)]
                bad += [f"{pk} {fk} {name}: {x}" for r in table for x in r if isinstance(x, str)]
                res[pk][fk][name] = table
    for port in (0, 1):
        for edge in ("rise", "fall"):
            cells = [[done[(f"port{port}", "dout", edge, i, j)] for j in range(len(LOADS_FF))] for i in range(n)]
            bad += [f"port{port} dout {edge}: {c}" for r in cells for c in r if c.get("delay_ps") is None or c.get("transition_ps") is None]
            res[f"port{port}"]["dout"][edge] = {k: [[c.get(k) for c in r] for r in cells] for k in ("delay_ps", "transition_ps")}
    for kind in ("high", "low"):
        vals = [done[("pulse", port, kind)] for port in (0, 1)]
        bad += [f"clock min {kind}: {x}" for x in vals if isinstance(x, str)]
        res[f"clk_min_{kind}_ps"] = max(x for x in vals if not isinstance(x, str)) if not any(isinstance(x, str) for x in vals) else None
    cap = {k[1]: done[k] for k in done if k[0] == "cap"}
    cap["CLK"] += cap.pop("CLK1")  # the pin feeds both strips (the wire between them is in the first's extraction)
    res["cap_pf"] = {k: round(v, 6) for k, v in cap.items()}
    lk = {k[1]: done[k] for k in done if k[0] == "leak"}
    parts = {"array": lk["cell"] * ((rows + 1) * (cols + 1)), "row_drivers": lk["row"] * 2 * (rows + 2),
             "control": lk["control0"] + lk["control1"], "groups": lk["group"] * 2 * (cols // 4)}
    res["leakage_nw"], res["leakage_parts_nw"] = round(sum(parts.values()), 1), {k: round(v, 1) for k, v in parts.items()}
    full = [x for x in json.loads((OUT / f"dual_ctl_{rows}x{cols}_pex.json").read_text()) if x["corner"] == corner]
    by = {x["case"]: x for x in full}
    bad += [f"sram_dual_ctl.py's case {x['case']} failed" for x in full if not x["ok"]]
    res["min_period_ps"] = max(x[k] for x in full for k in ("cycle0_ps", "cycle1_ps") if x.get(k))
    res["energy_fj"] = {"read0": max(by[f"p0_read{b}"]["energy_fj"] for b in (0, 1)), "write0": max(by[f"p0_write{b}"]["energy_fj"] for b in (0, 1)),
                        "read1": max(by[f"p1_read{b}"]["energy_fj"] for b in (0, 1))}
    res["macro"] = {c: {k: v for k, v in by[c].items() if re.search(r"_ps$|_mv$", k)} for c in ("p0_read0", "p0_read1", "p0_write0", "p0_write1", "p1_read0", "p1_read1")}
    res["problems"] = bad
    (OUT / f"char_{rows}x{cols}_{corner}.json").write_text(json.dumps(res, indent=1) + "\n")
    show = lambda t: f"{t[0][0]} to {t[-1][-1]}"  # noqa: E731
    print(f"{corner}: A0 setup {show(res['port0']['addr']['setup_rise_ps'])} / hold {show(res['port0']['addr']['hold_rise_ps'])} ps; "
          f"DIN0 setup {show(res['port0']['din']['setup_rise_ps'])} / hold {show(res['port0']['din']['hold_rise_ps'])}; "
          f"A1 setup {show(res['port1']['addr']['setup_rise_ps'])} / hold {show(res['port1']['addr']['hold_rise_ps'])}; "
          f"DOUT0 {show(res['port0']['dout']['rise']['delay_ps'])}, DOUT1 {show(res['port1']['dout']['rise']['delay_ps'])} ps; "
          f"clock high {res['clk_min_high_ps']} low {res['clk_min_low_ps']} period {res['min_period_ps']} ps; caps {res['cap_pf']}; "
          f"leakage {res['leakage_nw']} nW {res['leakage_parts_nw']}; energy {res['energy_fj']}; problems: {bad or 'none'}", flush=True)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
