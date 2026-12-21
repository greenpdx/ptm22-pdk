"""The native 8 KB macro's timing and power for Liberty: the bank's own
(its Liberty, libs.ref/ptm22_sram/lib/ptm22_sram_1rw1r_512x32__*.lib) with
what banking adds, simulated in ngspice from the layout's wires. Run where
ngspice is, from the repository's top folder, after `sram_banked.py` has
drawn the macro:

    python3 tools/sram_banked_char.py corner [JOBS=n]       (tt, ss or ff)

Writes build/sram/banked/char_{corner}.json.

The glue's wires are measured from the drawing (sram_banked.py's geometry
file): each net is its channel track (M3 or M5) and its M4 verticals, an RC
tree: per micron, the sheet resistance over the width, and a capacitance
of its own neighbours on the track's row either side (a parallel plate:
eps t / s over the length they face), a fringe where it has none (Sakurai's
1.4 (t/h)^0.222 eps per edge) and its area over the substrate; the M4
verticals a fringe both sides. The vias' resistance is the rules'. The
gates are the transistors as drawn (the blocks' netlists, which LVS
matches); a bank's pins are their Liberty capacitance.

What it reports, per corner:
  - the input pins' delays to each bank (an ideal ramp at the pin, 20-80 %
    slew SLEWS_PS): the clock's to each bank's CLK, each data line's to
    each bank's pin;
  - setup and hold at the pins, as tables over the pin's slew and CLK's:
    the bank's own table at the slews that reach it, plus the line's delay
    less the clock's, the worst bank and bit; for EN, A[10:9] and WE0 also
    through the bank control: the enables E<k> to the banks (EN's setup
    plus the control's delay), and its 2-bit register (bisected, 2 ps);
  - clock to DOUT, rising and falling, over CLK's slew and the load
    LOADS_FF: the clock's line to bank k, the bank's clock to DOUT at that
    slew, then the bank's output driver (its databit's inverter, 405/270 nm)
    on the line to the output mux, the mux, and the line to the pin, every
    bank and bit, the worst; and the path through the select register (the
    clock to S<k> to the mux), the later of the two;
  - each input pin's capacitance (the charge a ramp gives, over its swing);
  - leakage: four banks' and the glue's (all of it, simulated);
  - each operation's energy: the bank's and the glue's (the control's and
    its lines' simulated charge, the output lines' C V^2 for half the bits).
"""

import json
import os
import re
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np

TRAPZ = getattr(np, "trapezoid", None) or np.trapz

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rules as R  # noqa: E402
import sram_banked as BK  # noqa: E402
import sram_logic_layout as LG  # noqa: E402
import sram_periph as SP  # noqa: E402

OUT = BK.OUT
ROOT = BK.ROOT
SLEWS_PS = [10, 50, 150]
LOADS_FF = [2, 10, 40]
EPS = 8.854e-3 * R.DIELECTRIC_K  # fF / um
RS = {name: rho * 10 / thick for name, _, _, _, _, thick, rho in R.METALS}  # ohm / square
THICK = {name: thick / 1000 for name, _, _, _, _, thick, _ in R.METALS}
WIDTH = {"M3": 0.032, "M4": 0.064, "M5": 0.064}
PITCH = {"M3": 0.064, "M5": 0.128}
VIA_R = {name: ohm for name, _, _, _, _, _, _, ohm in R.CUTS}
SCALE = {"tt": 1.0, "ss": 1.6, "ff": 0.8}  # benches' windows against tt's
DOUT_DRV = (405, 270)  # the bank's DOUT driver (sram_logic_layout.py's databit)
LIB_TAG = {"tt": "tt_0p80v_25c", "ss": "ss_0p72v_100c", "ff": "ff_0p88v_m40c"}


def per_um(layer):
    return RS[layer] / WIDTH[layer]


def fringe(layer):
    h = R.STACK_UM[layer][0]
    return 1.4 * (THICK[layer] / h) ** 0.222 * EPS


def area(layer):
    return EPS * WIDTH[layer] / R.STACK_UM[layer][0]


def lateral(layer):
    return EPS * THICK[layer] / (PITCH[layer] - WIDTH[layer])


C_M4 = 2 * fringe("M4") + area("M4")  # fF / um, a vertical


# ---------------------------------------------------------------------------
# The bank's Liberty.

def parse_bank_lib(corner):
    text = (ROOT / "libs.ref/ptm22_sram/lib" / f"{BK.BANK}__{LIB_TAG[corner]}.lib").read_text()
    lib = {"leakage": float(re.search(r"cell_leakage_power : ([\d.]+)", text).group(1)), "pins": {}}
    lib["min_period"] = float(re.search(r"min_period : ([\d.]+)", text).group(1))
    lib["mpw"] = float(re.search(r"min_pulse_width_high : ([\d.]+)", text).group(1))
    lib["power"] = [(w, float(v)) for w, v in re.findall(r'when : "([^"]+)" ;\s*rise_power \(scalar\) \{ values \("([\d.]+)"\)', text)]
    for m in re.finditer(r"\n    (pin|bus) \((\w+)\) \{(.*?)\n    \}", text, re.S):
        name, body = m.group(2), m.group(3)
        d = {}
        c = re.search(r"\n      capacitance : ([\d.]+)", body)
        d["cap"] = float(c.group(1)) if c else None
        for t in re.finditer(r"timing \(\) \{(.*?)\n      \}", body, re.S):
            tb = t.group(1)
            kind = re.search(r"timing_type : (\w+)", tb).group(1)
            for tab, vals in re.findall(r"(\w+) \(\w+\) \{\s*values \(([^;]*)\) ;", tb):
                rows = [[float(v) for v in r.split(",")] for r in re.findall(r'"([^"]*)"', vals)]
                d[(kind, tab)] = np.array(rows)
        lib["pins"][name] = d
    return lib


def interp2(table, x, y, xs=SLEWS_PS, ys=SLEWS_PS):
    """Bilinear in a 3x3 table (ns) over two index lists (ps); straight on
    past the ends."""
    def w(v, grid):
        i = 0 if v <= grid[1] else 1
        return i, (v - grid[i]) / (grid[i + 1] - grid[i])
    i, a = w(x, xs)
    j, b = w(y, ys)
    t = table
    return float((1 - a) * (1 - b) * t[i, j] + a * (1 - b) * t[i + 1, j] + (1 - a) * b * t[i, j + 1] + a * b * t[i + 1, j + 1])


def bank_pin(lib, pin):
    """The bank's Liberty entry of a pin (its bus's)."""
    return lib["pins"][re.sub(r"\[\d+\]", "", pin)]


# ---------------------------------------------------------------------------
# The wires.

class Wires:
    def __init__(self, geo):
        self.geo = geo
        self.mid = (geo["yb"] + geo["yt"]) / 2
        self.terms = {}
        for net, x, what, y in geo["terms"]:
            self.terms.setdefault(net, []).append((x, what, y))
        # Each track's capacitance per micron: its neighbours on its layer's
        # rows either side, a fringe where it has none, its area.
        self.cpu = {}
        for ch, nets in geo["nets"].items():
            for n, v in nets.items():
                lay, y, (a, e) = v["layer"], v["y"], v["span"]
                L = (e - a) / 1000
                faced = 0.0
                for m, w in nets.items():
                    if m != n and w["layer"] == lay and abs(abs(w["y"] - y) - PITCH[lay] * 1000) < 1:
                        lo, hi = max(a, w["span"][0]), min(e, w["span"][1])
                        faced += max(0, hi - lo) / 1000
                c = L * (2 * fringe(lay) + area(lay)) + faced * (lateral(lay) - fringe(lay))
                self.cpu[(ch, n)] = c / max(L, 1e-3)

    def channels(self, net):
        return [ch for ch in ("bottom", "top") if net in self.geo["nets"][ch]]

    def c_total(self, net):
        """The net's wire capacitance, fF."""
        lines, _ = self.tree(net, "x")
        return sum(float(l.split()[3][:-1]) for l in lines if l.startswith("C"))

    def tree(self, net, tag):
        """The net as SPICE R and C (fF): returns the lines and its nodes
        {"pin" or what: node}."""
        lines, nodes = [], {}
        k = [0]

        def r(a, b, ohm):
            k[0] += 1
            lines.append(f"R{tag}_{k[0]} {a} {b} {max(ohm, 1e-3):.4g}")

        def c(a, ff):
            if ff > 0:
                k[0] += 1
                lines.append(f"C{tag}_{k[0]} {a} 0 {ff:.5g}f")

        chans = self.channels(net)
        terms = self.terms[net]
        pin = [t for t in terms if t[1] == "pin"]
        track_nodes = {}
        for ch in chans:
            v = self.geo["nets"][ch][net]
            lay, yt = v["layer"], v["y"]
            mine = [t for t in terms if t[1] != "pin" and ((t[2] < self.mid) == (ch == "bottom"))]
            xs = sorted({t[0] for t in mine} | ({pin[0][0]} if pin else set()))
            node = {x: f"{tag}_{ch[0]}{i}" for i, x in enumerate(xs)}
            track_nodes[ch] = (node, yt, lay)
            cpu = self.cpu[(ch, net)]
            for xa, xb in zip(xs, xs[1:]):
                L = (xb - xa) / 1000
                r(node[xa], node[xb], per_um(lay) * L)
                c(node[xa], cpu * L / 2)
                c(node[xb], cpu * L / 2)
            via = VIA_R["V3"] if lay == "M3" else VIA_R["V4"]
            for x, what, y in mine:
                L = abs(yt - y) / 1000
                n2 = f"{tag}_v{len(nodes)}"
                r(node[x], n2, per_um("M4") * L + via + VIA_R["V2"])
                c(node[x], C_M4 * L / 2)
                c(n2, C_M4 * L / 2)
                nodes[what] = n2
        if pin:
            x = pin[0][0]
            nodes["pin"] = f"{tag}_pin"
            prev, y0 = nodes["pin"], 0
            for ch in sorted(track_nodes, key=lambda ch: track_nodes[ch][1]):
                node, yt, lay = track_nodes[ch]
                L = (yt - y0) / 1000
                r(prev, node[x], per_um("M4") * L + (VIA_R["V3"] if lay == "M3" else VIA_R["V4"]))
                c(prev, C_M4 * L / 2)
                c(node[x], C_M4 * L / 2)
                prev, y0 = node[x], yt
        return lines, nodes


# ---------------------------------------------------------------------------
# Benches.

def head(corner):
    return SP.head(corner) + [".option rshunt=1e12"]


def ramp(t50, v0, v1, slew):
    """A ramp through 50 % at t50 (ps), 20-80 % in slew (ps)."""
    full = slew / 0.6
    return f"pwl(0 {v0} {t50 - full / 2:.2f}p {v0} {t50 + full / 2:.2f}p {v1})"


def run(lines, probes, t_end, step=1):
    deck = lines + [".control", f"tran {step}p {t_end}p",
                    "wrdata @DIR@/w.txt " + " ".join(f"v({p})" for p in probes), ".endc", ".end"]
    out, data = SP.run("\n".join(deck), ["w.txt"])
    d = data["w.txt"]
    t = d[:, 0] * 1e12
    return t, {p: d[:, 2 * i + 1] for i, p in enumerate(probes)}


def cross(t, v, level, rising, after=0.0):
    x = SP.crossing(t, v, level, rising, after)
    return None if x is None else float(x)


def slew_of(t, v, vdd, rising, after=0.0):
    a = cross(t, v, 0.2 * vdd if rising else 0.8 * vdd, rising, after)
    b = cross(t, v, 0.8 * vdd if rising else 0.2 * vdd, rising, after)
    return None if a is None or b is None else b - a


def subckts(port):
    top, bot = BK.bankctl_columns(port)
    ctl = LG.device_netlist(f"bankctl{port}", BK.bankctl_pins(port) + ["VDD", "VSS"], [top, bot])
    top, bot = BK.outmux_columns()
    mux = LG.device_netlist("outmux", BK.OUTMUX_PINS + ["VDD", "VSS"], [top, bot])
    return [ctl, mux]


class Ctx:
    def __init__(self, corner):
        self.corner = corner
        self.vdd = R.CORNERS[corner]["vdd"]
        self.geo = json.loads((OUT / f"{BK.NAME}_geo.json").read_text())
        self.w = Wires(self.geo)
        self.lib = parse_bank_lib(corner)
        self.blocks = {b[0]: b for b in self.geo["blocks"]}

    def bank_loads(self, nodes, tag):
        """The banks' pins on a net: their Liberty capacitance."""
        out = []
        for what, node in nodes.items():
            m = re.match(r"bank(\d):(.+)", what)
            if m:
                out.append(f"Cpin{tag}_{m.group(1)} {node} 0 {bank_pin(self.lib, m.group(2))['cap'] * 1000:.4g}f")
        return out


def net_names(port):
    p = str(port)
    names = {"CLK": "CLK", "EN": f"EN{p}", "WE": "WE0", "A9": f"A{p}_9", "A10": f"A{p}_10"}
    names.update({f"E{k}": f"E{p}_{k}" for k in range(4)})
    names.update({f"S{k}": f"S{p}_{k}" for k in range(4)})
    return names


def mux_blocks(ctx, port):
    """The port's mux blocks in bit order: their cell names."""
    order = []
    for r in (1, 2, 3):
        order += sorted((n for n in ctx.blocks if n.startswith(f"ptm22_sram__bk_mux{port}_r{r}c")),
                        key=lambda n: int(n.rsplit("c", 1)[1]))
    assert len(order) == 32
    return order


def row_s(nodes_all, port, k, row):
    return next(v for w, v in nodes_all[f"S{port}_{k}"].items() if w.startswith(f"ptm22_sram__bk_mux{port}_r{row}c"))


def ctl_bench(ctx, port, waves, extra_probes=(), loads_s=True):
    """The bank control as drawn with its lines: CLK, EN, A9, A10 (WE) from
    their pins (waves: {pin net: pwl}), E<k> to the banks, S<k> to the mux
    blocks (their gates). Returns lines and the nodes of interest."""
    lines = head(ctx.corner) + subckts(port)
    ctl = f"ptm22_sram__bk_ctl{port}"
    names = net_names(port)
    if port == 1:
        names.pop("WE")
    pins = {}
    nodes_all = {}
    for n, net in names.items():
        lt, nodes = ctx.w.tree(net, net)
        lines += lt + ctx.bank_loads(nodes, net)
        nodes_all[net] = nodes
        pins[n] = nodes[f"{ctl}:{n}"]
        if "pin" in nodes:
            lines.append(f"V{net} {nodes['pin']} 0 {waves.get(net, '0')}")
    # The other control's clock input, on CLK too.
    other = f"ptm22_sram__bk_ctl{1 - port}:CLK"
    if other in nodes_all["CLK"]:
        lines.append(f"Cclk_other {nodes_all['CLK'][other]} 0 1.5f")
    order = BK.bankctl_pins(port)
    lines.append("Xctl " + " ".join(pins[n] for n in order) + f" VDD VSS bankctl{port}")
    # The S lines' loads: every mux block's gates (D at 0, Y light).
    if loads_s:
        for i, blk in enumerate(mux_blocks(ctx, port)):
            # A row's blocks share its S tracks; one of them has the risers.
            row = blk.split("_r")[1].split("c")[0]
            s_nodes = [row_s(nodes_all, port, k, row) for k in range(4)]
            lines.append(f"Xm{i} VSS VSS VSS VSS {' '.join(s_nodes)} ym{i} VDD VSS outmux")
            lines.append(f"Cym{i} ym{i} 0 1f")
    return lines, nodes_all, pins


def line_delays(job):
    """A shared input's (or CLK's) delay and slew from its pin to each bank's
    pin, rising and falling, for each pin slew."""
    corner, net = job
    ctx = Ctx(corner)
    vdd = ctx.vdd
    out = {}
    lt, nodes = ctx.w.tree(net, "n")
    banks = sorted(w for w in nodes if w.startswith("bank"))
    for slew in SLEWS_PS:
        for rising in (True, False):
            v0, v1 = (0, vdd) if rising else (vdd, 0)
            t0 = 100
            lines = head(corner) + lt + ctx.bank_loads(nodes, "n") + [f"Vin {nodes['pin']} 0 {ramp(t0, v0, v1, slew)}"]
            # Gates of the controls on it (CLK, WE0): their first inverter, about 1.5 fF.
            for w, nd in nodes.items():
                if w.startswith("ptm22_sram__bk_ctl"):
                    lines.append(f"Cg_{len(lines)} {nd} 0 1.5f")
            t, v = run(lines, [nodes[b] for b in banks], int(1500 * SCALE[corner]))
            for b in banks:
                d = cross(t, v[nodes[b]], vdd / 2, rising) - t0
                s = slew_of(t, v[nodes[b]], vdd, rising)
                out.setdefault(b, {})[f"{slew}{'r' if rising else 'f'}"] = (d, s)
    return net, out


def ff_check(ctx, port, pin, kind, rising, slew_d, slew_c, offset):
    """One run of the control's register: the pin changes `offset` ps
    before (setup) or after (hold) CLK's 50 %; True if the register does
    as it should."""
    vdd = ctx.vdd
    p = str(port)
    tc = 1000 * SCALE[ctx.corner]
    td = tc - offset if kind == "setup" else tc + offset
    # The register starts at 0 (a reset edge first loads 0), then the edge
    # under test. Steady: A at 1 for the EN/WE checks; EN at 1, WE at 0 for
    # the A checks.
    t_reset = 100 * SCALE[ctx.corner]
    clk = (f"pwl(0 0 {t_reset - 20}p 0 {t_reset}p {vdd} {t_reset + 150 * SCALE[ctx.corner]}p {vdd} "
           f"{t_reset + 170 * SCALE[ctx.corner]}p 0 {tc - slew_c / 1.2:.1f}p 0 {tc + slew_c / 1.2:.1f}p {vdd})")
    waves = {"CLK": clk}
    a9, en, we = f"A{p}_9", f"EN{p}", "WE0"
    lo_hi = (0, vdd) if rising else (vdd, 0)
    # Before the reset edge everything loads 0 into the register.
    if pin == "A9":
        # Load enabled throughout; A9 goes to its new value at td.
        a_old, a_new = lo_hi
        waves[en] = f"{vdd}"
        waves[a9] = (f"pwl(0 0 {t_reset + 200}p 0 {t_reset + 230}p {a_old} "
                     f"{td - slew_d / 1.2:.1f}p {a_old} {td + slew_d / 1.2:.1f}p {a_new})")
        want_new = kind == "setup"
        want = (a_new if want_new else a_old) > vdd / 2
    else:
        # A9 at 1 after the reset; the enable (EN, or WE low) changes at td.
        waves[a9] = f"pwl(0 0 {t_reset + 200}p 0 {t_reset + 230}p {vdd})"
        if pin == "EN":
            waves[en] = (f"pwl(0 {vdd} {t_reset + 200}p {vdd} {t_reset + 230}p {lo_hi[0]} "
                         f"{td - slew_d / 1.2:.1f}p {lo_hi[0]} {td + slew_d / 1.2:.1f}p {lo_hi[1]})")
            load_after = rising
        else:  # WE: low enables
            waves[en] = f"{vdd}"
            waves[we] = (f"pwl(0 0 {t_reset + 200}p 0 {t_reset + 230}p {lo_hi[0]} "
                         f"{td - slew_d / 1.2:.1f}p {lo_hi[0]} {td + slew_d / 1.2:.1f}p {lo_hi[1]})")
            load_after = not rising
        load = load_after if kind == "setup" else not load_after
        want = load  # loads A9 = 1, else holds 0
    lines, nodes, pins = ctl_bench(ctx, port, waves, loads_s=False)
    for k in range(4):
        lines.append(f"Cs{k} {pins[f'S{k}']} 0 20f")
    t, v = run(lines, ["xctl.q0"], int(tc + 700 * SCALE[ctx.corner]), 2)
    q = v["xctl.q0"][-1] > vdd / 2
    return q == want


def constraint(job):
    corner, port, pin, kind, rising, sd, sc = job
    ctx = Ctx(corner)
    lo, hi = -300.0, 600.0 * SCALE[corner]
    ok = lambda off: ff_check(ctx, port, pin, kind, rising, sd, sc, off)  # noqa: E731
    if not ok(hi):
        return job, None
    if ok(lo):
        return job, lo
    while hi - lo > 2:
        mid = (lo + hi) / 2
        if ok(mid):
            hi = mid
        else:
            lo = mid
    return job, hi


def enable_paths(job):
    """EN's and A9/A10's delays through the control to each bank's EN pin:
    {bank: {f"{pin}{slew}{r|f}": (delay, slew at the bank, E rising)}}."""
    corner, port = job
    ctx = Ctx(corner)
    vdd = ctx.vdd
    p = str(port)
    out = {}
    nets = {"EN": f"EN{p}", "A9": f"A{p}_9", "A10": f"A{p}_10"}
    for pin in ("EN", "A9", "A10"):
        # The other bits: EN's test once per bank; an address bit's with the
        # other bit at 0 and at 1 (EN high).
        for other in range(4 if pin == "EN" else 2):
            for slew in SLEWS_PS:
                for rising in (True, False):
                    lo_hi = (0, vdd) if rising else (vdd, 0)
                    t0 = 400
                    waves = {"CLK": "0", nets[pin]: ramp(t0, *lo_hi, slew)}
                    if pin == "EN":
                        waves[nets["A9"]], waves[nets["A10"]] = f"{(other & 1) * vdd}", f"{(other >> 1) * vdd}"
                    else:
                        waves[nets["EN"]] = f"{vdd}"
                        waves[nets["A10" if pin == "A9" else "A9"]] = f"{other * vdd}"
                    lines, nodes, pins = ctl_bench(ctx, port, waves, loads_s=False)
                    for k in range(4):
                        lines.append(f"Cs{k} {pins[f'S{k}']} 0 20f")
                    probes = [nodes[f"E{p}_{k}"][f"bank{k}:EN{p}"] for k in range(4)]
                    t, v = run(lines, probes, int(1200 * SCALE[corner]))
                    for k in range(4):
                        nd = probes[k]
                        start_low = float(np.interp(t0 - 150, t, v[nd])) < vdd / 2
                        for e_rise in (True, False):
                            if start_low != e_rise:
                                continue  # no edge this way: it starts there
                            d = cross(t, v[nd], vdd / 2, e_rise, t0 - 150)
                            if d is not None and float(v[nd][-1] > vdd / 2) == e_rise:
                                s_ = slew_of(t, v[nd], vdd, e_rise, t0 - 150)
                                out.setdefault(f"bank{k}", {})[f"{pin}{slew}{'r' if rising else 'f'}"] = (d - t0, s_, e_rise)
    return job, out


def dout_path(job):
    """Bank k's output driver to the pin through bit i's mux: the delay from
    the driver's input to the pin, less the driver's own into 2 fF (what the
    bank's Liberty has), and the pin's slew, for each load."""
    corner, port, k, i = job
    ctx = Ctx(corner)
    vdd = ctx.vdd
    p = str(port)
    blk = mux_blocks(ctx, port)[i]
    lt_b, nb = ctx.w.tree(f"B{p}_{k}_{i}", "b")
    lt_y, ny = ctx.w.tree(f"DOUT{p}_{i}", "y")
    wp, wn = DOUT_DRV
    res = {}
    for load in LOADS_FF:
        for rising in (True, False):
            t0 = 100
            q = ramp(t0, vdd, 0, 30) if rising else ramp(t0, 0, vdd, 30)  # the latch's QLB: the other way
            d_nodes = ["VSS"] * 4
            d_nodes[k] = nb[f"{blk}:D{k}"]
            s_nodes = ["VDD" if j == k else "VSS" for j in range(4)]
            lines = head(corner) + subckts(port) + lt_b + lt_y + [
                f"Vq qlb 0 {q}",
                f"Mdp {nb[f'bank{k}:DOUT{p}[{i}]']} qlb VDD VDD ptm22_pfet w={wp}n l={LG.GL}n",
                f"Mdn {nb[f'bank{k}:DOUT{p}[{i}]']} qlb VSS VSS ptm22_nfet w={wn}n l={LG.GL}n",
                f"Mrp ref qlb VDD VDD ptm22_pfet w={wp}n l={LG.GL}n",
                f"Mrn ref qlb VSS VSS ptm22_nfet w={wn}n l={LG.GL}n", "Cref ref 0 2f",
                f"Xm {' '.join(d_nodes)} {' '.join(s_nodes)} {ny[f'{blk}:Y']} VDD VSS outmux",
                f"Cl {ny['pin']} 0 {load}f"]
            t, v = run(lines, ["ref", ny["pin"]], int(1500 * SCALE[corner]))
            t_ref = cross(t, v["ref"], vdd / 2, rising)
            t_pin = cross(t, v[ny["pin"]], vdd / 2, rising)
            s = slew_of(t, v[ny["pin"]], vdd, rising)
            res[f"{load}{'r' if rising else 'f'}"] = (t_pin - t_ref, s)
    return job, res


def select_path(job):
    """CLK at the pin to DOUT through the select register: bank k's output
    steady, the register switching to it on the edge."""
    corner, port, k_from, k_to = job
    ctx = Ctx(corner)
    vdd = ctx.vdd
    p = str(port)
    res = {}
    blk = mux_blocks(ctx, port)[0]
    for slew in SLEWS_PS:
        for load in LOADS_FF:
            for rising in (True, False):
                t_reset, tc = 200, 900
                clk = (f"pwl(0 0 {t_reset - 20}p 0 {t_reset}p {vdd} {t_reset + 200}p {vdd} {t_reset + 220}p 0 "
                       f"{tc - slew / 1.2:.1f}p 0 {tc + slew / 1.2:.1f}p {vdd})")
                b_from, b_to = [(k_from >> j) & 1 for j in (0, 1)], [(k_to >> j) & 1 for j in (0, 1)]
                waves = {"CLK": clk, f"EN{p}": f"{vdd}"}
                for j, a in ((0, f"A{p}_9"), (1, f"A{p}_10")):
                    waves[a] = f"pwl(0 {b_from[j] * vdd} {t_reset + 300}p {b_from[j] * vdd} {t_reset + 330}p {b_to[j] * vdd})"
                lines, nodes, pins = ctl_bench(ctx, port, waves)
                lt_y, ny = ctx.w.tree(f"DOUT{p}_0", "y")
                d = ["VSS"] * 4
                d[k_to] = "VDD" if rising else "VSS"
                d[k_from] = "VSS" if rising else "VDD"
                s_nodes = [row_s(nodes, port, j, blk.split("_r")[1].split("c")[0]) for j in range(4)]
                lines += lt_y + [f"Xsel {' '.join(d)} {' '.join(s_nodes)} {ny[f'{blk}:Y']} VDD VSS outmux",
                                 f"Cl {ny['pin']} 0 {load}f"]
                t, v = run(lines, [ny["pin"]], int(tc + 1200 * SCALE[corner]))
                tp = cross(t, v[ny["pin"]], vdd / 2, rising, tc - 50)
                res[f"{slew}_{load}{'r' if rising else 'f'}"] = (None if tp is None else tp - tc, slew_of(t, v[ny["pin"]], vdd, rising, tc - 50))
    return job, res


def pin_cap(job):
    """A pin's capacitance: the charge a 50 ps ramp gives, over the swing."""
    corner, net = job
    ctx = Ctx(corner)
    vdd = ctx.vdd
    lt, nodes = ctx.w.tree(net, "n")
    lines = head(corner) + subckts(0) + subckts(1)[:1] + lt + ctx.bank_loads(nodes, "n")
    # The controls' and muxes' gates on it, as drawn.
    for what, nd in nodes.items():
        m = re.match(r"ptm22_sram__bk_ctl(\d):(\w+)", what)
        if m:
            port = int(m.group(1))
            pins = BK.bankctl_pins(port)
            conn = [nd if n == m.group(2) else ("VSS" if n in ("CLK", "EN", "WE", "A9", "A10") else f"z{len(lines)}_{n}")
                    for n in pins]
            lines.append(f"Xc{len(lines)} {' '.join(conn)} VDD VSS bankctl{port}")
    lines.append(f"Vin src 0 {ramp(200, 0, vdd, 50)}")
    lines.append(f"Vm src {nodes['pin']} 0")
    deck = lines + [".control", f"tran 1p {int(2500 * SCALE[corner])}p", "wrdata @DIR@/w.txt i(Vm)", ".endc", ".end"]
    out, data = SP.run("\n".join(deck), ["w.txt"])
    d = data["w.txt"]
    q = TRAPZ(d[:, 1], d[:, 0])
    return job, abs(q) / vdd * 1e15  # fF


def leakage(corner):
    """The glue's leakage, nW: both controls and all 64 mux blocks, idle."""
    ctx = Ctx(corner)
    lines = head(corner) + subckts(0) + subckts(1)[:1]
    lines.append("Xc0 VSS VSS VSS VSS VSS c0e0 c0e1 c0e2 c0e3 c0s0 c0s1 c0s2 c0s3 VDD VSS bankctl0")
    lines.append("Xc1 VSS VSS VSS VSS c1e0 c1e1 c1e2 c1e3 c1s0 c1s1 c1s2 c1s3 VDD VSS bankctl1")
    for i in range(64):
        lines.append(f"Xm{i} VSS VSS VSS VSS VSS VSS VSS VSS y{i} VDD VSS outmux")
    deck = lines + [".control", "op", "print i(vdd)", ".endc", ".end"]
    out, _ = SP.run("\n".join(deck), [])
    m = re.search(r"i\(vdd\)\s*=\s*([-\d.eE+]+)", out)
    return abs(float(m.group(1))) * ctx.vdd * 1e9


def ctl_energy(corner, port):
    """The control's energy for a read of a new bank, pJ: the supply's
    charge over the cycle (its own gates and the lines it drives, E<k> to a
    bank and S<k> to the muxes)."""
    ctx = Ctx(corner)
    vdd = ctx.vdd
    p = str(port)
    clk = f"pwl(0 0 480p 0 520p {vdd} 980p {vdd} 1020p 0)"
    waves = {"CLK": clk, f"EN{p}": f"pwl(0 0 200p 0 230p {vdd})", f"A{p}_9": f"pwl(0 0 200p 0 230p {vdd})"}
    lines, nodes, pins = ctl_bench(ctx, port, waves)
    deck = lines + [".control", f"tran 1p {int(1600 * SCALE[corner])}p", "wrdata @DIR@/w.txt i(vdd)", ".endc", ".end"]
    out, data = SP.run("\n".join(deck), ["w.txt"])
    d = data["w.txt"]
    sel = d[:, 0] > 300e-12
    q = TRAPZ(d[sel, 1], d[sel, 0])
    return abs(q) * vdd * 1e12


def main():
    corner = sys.argv[1]
    jobs = int(next((a.split("=")[1] for a in sys.argv if a.startswith("JOBS=")), "4"))
    ctx = Ctx(corner)
    res = {"corner": corner}
    shared0 = ["CLK", "WE0"] + [f"A0_{i}" for i in range(9)] + [f"WM0_{m}" for m in range(4)] + [f"DIN0_{i}" for i in range(32)]
    shared1 = [f"A1_{i}" for i in range(9)]
    work = [(corner, n) for n in shared0 + shared1]
    with Pool(jobs) as pool:
        res["lines"] = dict(pool.map(line_delays, work))
        print("lines done", flush=True)
        res["enable"] = {str(j[1]): o for j, o in pool.map(enable_paths, [(corner, 0), (corner, 1)])}
        print("enables done", flush=True)
        dj = [(corner, port, k, i) for port in (0, 1) for k in range(4) for i in range(32)]
        res["dout"] = {"/".join(map(str, j[1:])): o for j, o in pool.map(dout_path, dj)}
        print("dout done", flush=True)
        sj = [(corner, port, 0, 3) for port in (0, 1)] + [(corner, port, 3, 0) for port in (0, 1)]
        res["select"] = {"/".join(map(str, j[1:])): o for j, o in pool.map(select_path, sj)}
        print("select done", flush=True)
        cj = []
        for port in (0, 1):
            for pin in (["EN", "A9"] + (["WE"] if port == 0 else [])):  # A10's register bit is A9's
                for kind in ("setup", "hold"):
                    for rising in (True, False):
                        for sd in SLEWS_PS:
                            for sc in SLEWS_PS:
                                cj.append((corner, port, pin, kind, rising, sd, sc))
        res["ff"] = {"/".join(map(str, j[1:])): v for j, v in pool.map(constraint, cj)}
        print("ff done", flush=True)
        caps = ["CLK", "EN0", "WE0", "A0_9", "A0_10", "EN1", "A1_9", "A1_10", "A0_0", "WM0_0", "DIN0_0", "DIN0_31", "A1_0"]
        res["caps"] = {j[1]: c for j, c in pool.map(pin_cap, [(corner, n) for n in caps])}
    res["leak_glue_nw"] = leakage(corner)
    res["energy_ctl_pj"] = {str(port): ctl_energy(corner, port) for port in (0, 1)}
    # The output lines' C V^2, half the bits switching: the bank's DOUT
    # lines to the muxes (the farthest bank) and the muxes' lines to the pins.
    res["c_wire_ff"] = {n: ctx.w.c_total(n) for n in ["CLK"] + [f"B{p}_{k}_0" for p in "01" for k in range(4)]
                        + ["DOUT0_0", "DOUT1_0", "E0_3", "E1_3", "S0_0", "S1_0"]}
    (OUT / f"char_{corner}.json").write_text(json.dumps(res, indent=1, default=float) + "\n")
    print(f"wrote {OUT / f'char_{corner}.json'}", flush=True)


if __name__ == "__main__":
    main()
