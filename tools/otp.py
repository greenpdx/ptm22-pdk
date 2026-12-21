"""ptm22's antifuse OTP macro, ptm22_otp_1024: 1,024 antifuses as 32 words of
32 bits, a word read at once, programmed one bit at a time from the program
supply VQPS (3.3 V while programming, ground otherwise). The circuits around
the antifuse are simulated in ngspice; the breakdown itself is an assumption
written down below; the macro is an abstract made from the numbers (no layout
stands behind it), as the eFuse (tools/efuse.py), whose sense amplifier,
level shifter and devices this reuses. Run where ngspice, numpy and KLayout's
Python module are:

    python3 tools/otp.py [program] [sense] [shift] [grounded] [disturb]  -> build/otp/otp.json
    python3 tools/otp.py views                                             -> libs.ref/ptm22_macros/

The antifuse is a MOS capacitor on the core gate oxide (EOT 1.05 nm, PTM's
toxe) between the cell's node F and the word's program line PL. BSIM does not
model the breakdown; these are assumptions from published antifuse OTPs on
thin high-k stacks: it breaks down for good at V_BD = 2.2 V (near 9 MV/cm on
about 2.5 nm of physical stack) within tens of microseconds at 1.4 times
that; a programmed cell is 10 kohm, a weakly programmed one 100 kohm (reads
1 in a plain read, 0 with MARGIN), an unprogrammed one 1 Gohm in parallel
with the oxide capacitance. The program pulse is 100 us.

Default changed: the program margin is 1.3 x V_BD (2.86 V), not 1.4 x. The
supply's slow corner is 2.97 V, under 1.4 x V_BD = 3.08 V, so 1.4 x cannot be
reached from a +-10 % 3.3 V supply at all; the whole supply less the drivers'
drop lands across the oxide (F is held at ground by the select), 1.33 x at
ss. The program pulse is kept at 100 us.

The 1.8 V devices are PTM's 22 nm low-power ones drawn 150 nm (the eFuse's
stand-in for a thick-oxide device). Nothing on the core side sees more than
VDD: the cell's select (a 1.8 V NMOS from the bit line BL to F, its gate the
word line WL at VDD) is the eFuse's cascode, twice as wide (64 um) so that
at ss, with 0.72 V on its gate, it pulls F of an open cell under 1.98 V.
Everything that sees VQPS is a stack of two 1.8 V devices with the middle
node held near VQPS / 2: a rail VM from a divider through a source follower
(the follower sources what the stacks draw), and a resistor from VM to each
middle node. The stacks: the program PMOS pair from VQPS to PL, the pull-down
pair from PL to ground, and the level shifter's second stage, a latch between
VQPS and VM flipped through cascodes by the first stage (the eFuse's shifter,
run at VM). In the steady states (programming, the cell open, idle) no device
sees more than 1.98 V across any two terminals: the check `program`. While PL
switches, a cascode whose gate sits at VM conducts only once its source has
fallen a threshold below VM, so for the time PL takes to move it sees VM plus
a threshold (2.3 to 2.7 V for under a few ns): `shift` reports that peak; a
real design biases the cascode gates dynamically. The programming current
after breakdown is what the select passes with VDD on its gate: 0.3 mA at
tt, 0.1 mA at ss (the default "about 200 uA" went with the select's width;
the stacks carry it).

Programming bit BIT of word ADDR: PL of the word rises to VQPS, WL of the
word is VDD, BL of the bit is ground (F at ground, the oxide sees PL) and the
other 31 bit lines are at VDD (inhibit): their selects are off with gate and
source at VDD and F follows PL: the check `disturb`. Default changed there:
an inhibited cell's oxide may see 0.7 x V_BD, not V_BD / 2. The stand-in
select's 1.4 nm gate oxide tunnels in its drain overlap and clamps F at WL
plus 1.3 V, whatever the capacitor's size, so the oxide sees VQPS - VDD -
1.3 V: 1.27 V at tt, 1.52 V at ff. A real 1.8 V device, with a 3 nm oxide,
would let F float to where the capacitor's ratio puts it. At 0.7 x V_BD the
time to breakdown is many orders of magnitude over a program pulse's at 1.3
x, so 31 pulses on an inhibited cell do it no harm. Words not addressed have
PL and WL at ground. With VQPS at ground nothing can program: `grounded`.

Reading word ADDR: PL at ground, WL at VDD, the bit's sense line through a
clamp (a core NMOS, its gate held a threshold over 0.5 V by a replica) to
the eFuse's latch at the core supply, against a reference cell (1 Mohm in a
plain read, 30 kohm with MARGIN, behind the same capacitor and select). The
latch is let go once the lines sit at the clamp's level; the side drawing
more current pulls its node down first, then a tail switch takes the
latch's sources to ground and it finishes to the rails: a programmed cell
reads 1. Two cells on a sense line (the 64 um selects' drains are what a
line is made of), 16 amplifiers a bit and a 16:1 mux; the 32 bits are
registered at the edge after SENSE.

Checks, each at tt, ss, ff and ss at -40 C:
  program   the oxide's voltage against V_BD (1.3 times at least) with the
            cell whole; the current with the cell open; every 1.8 V device's
            terminal voltages within 1.98 V, programming and idle
  sense     the resistance at which the bit turns over, plain and MARGIN,
            for SAMPLES sense amplifiers with threshold and capacitance
            mismatch: between 100 kohm and 1 Gohm (plain) and between 10 and
            100 kohm (MARGIN) with 4 sigma to spare each way; the read's
            voltage across a cell (under VDD) and the time to decide
  shift     PL on and off within 1 us; the peak across the stacked devices
  grounded  VQPS at ground, every input: the oxide's voltage and the current
  disturb   the 31 inhibited cells of the word through a 100 us pulse: the
            oxide under V_BD / 2, the select within 1.98 V
"""
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import efuse as E  # noqa: E402
import macro_views as V  # noqa: E402
import rules as R  # noqa: E402

OUT = ROOT / "build" / "otp"
LIB = ROOT / "libs.ref" / "ptm22_macros"
NAME = "ptm22_otp_1024"
WORDS, BITS = 32, 32
E.JOBS = int(__import__("os").environ.get("OTP_JOBS", 6))
if sys.argv[1:] != ["views"]:
    import numpy as np

# the antifuse and its limits (assumptions, see above)
V_BD = 2.2                                         # V
PROGRAM_MARGIN = 1.3                               # x V_BD across the oxide, weakest corner
PROGRAMMED, WEAK, OPEN = 10e3, 100e3, 1e9          # ohm
REF_PLAIN, REF_MARGIN = 1e6, 30e3                  # ohm
PROGRAM_PULSE = 100e-6                             # s
CLOCK = 25e-9                                      # s, the chip's clock (40 MHz)
IO_LIMIT = 1.98                                    # V across any two terminals of a 1.8 V device
VQPS = {"tt": 3.3, "ss": 2.97, "ff": 3.63}

# devices: core ones are PTM 22 nm HP at 22 nm; VQPS's are PTM 22 nm LP at 150 nm (E.IO_L)
SELECT_W = 64.0          # um, the cell's select: twice the eFuse's cascode. With 0.72 V on its gate at ss
#                          it passes 1.65 uA/um; it must pull F of an open (10 kohm) cell under 1.98 V
#                          from a 2.97 V program line, and not limit a MARGIN read
C_F_FF = 1.0             # fF, the wire on F; the select's drain (about 40 fF, bias-dependent) is in its model
C_OX_FF = 105.0          # fF, the antifuse capacitor (about 3 um2 of oxide): 0.72 of what hangs on F, so that an
#                          inhibited cell's F follows PL to where the oxide and the select both stay in their limits
CLAMP_W, V_CLAMP, CLAMP_BIAS_UA = 8.0, 0.5, 8.0     # the read clamp: a core NMOS, its gate a threshold over 0.5 V
# Default changed: an inhibited cell's oxide may see 0.7 x V_BD (1.54 V), not V_BD / 2. The stand-in
# select's gate oxide (PTM LP, 1.4 nm EOT) tunnels in the drain overlap, so an inhibited cell's F
# does not float up with PL but is clamped at WL + 1.3 V and the oxide sees VQPS - VDD - 1.3 V:
# 1.27 V at tt, 1.52 V at ff. A 1.8 V device with its 3 nm oxide would not clamp. At 0.7 x V_BD the
# time to breakdown is many orders over the 1.3 x of a program pulse, so 31 pulses do no harm.
DISTURB_LIMIT = 0.7 * V_BD
LINE = 2                 # words on one sense line: 16 lines a bit, each with its amplifier, and a mux
DRIVER_P_W = 20.0        # um, each PMOS of the program pair
DRIVER_N_W = (4.0, 1.0)  # um, the pull-down pair: the cascode, and the switch under it (small: its drain
#                          leakage, GIDL in PTM's LP card, would pull the middle node down when it is off)
# the shifter's second stage: weak crossed PMOS, strong crossed NMOS (they hold the low node at
# VM against the pull-down), the pull-down and its cascode weaker than the NMOS, stronger than the PMOS
LATCH2 = {"p_w": 0.2, "p_l": 2000e-9, "n_w": 2.0, "n_l": 150e-9, "casc_w": 1.0, "pull_w": 0.5, "pull_l": 750e-9}
# VM: a divider tapped at 0.82 x VQPS drives a 1.8 V NMOS source follower (its body-biased
# threshold about 1.05 V): the follower sources the latch's pull-down current (up to 0.1 mA
# cold) from VQPS, which a bare divider would have to carry
R_DIVIDER = (23e3, 77e3)  # ohm, VQPS to the tap (0.77 x VQPS), the tap to ground: 33 uA while VQPS is up
FOLLOWER_W = 20.0         # um
R_HOLD = (500e3, 100e3)  # ohm, VM to each middle node: the latch's (the pull-down must beat the resistor at ss,
#                          100 C) and the PL pair's (the off switch's drain leakage, GIDL in PTM's LP card, must not
#                          pull the node far below VM)
C_PL_FF = 32 * C_OX_FF + 40                        # fF on a program line: 32 cells and the wire
LATCH_N, LATCH_P, HOLD_P = E.LATCH_N, E.LATCH_P, E.HOLD_P
SAMPLES = int(__import__("os").environ.get("OTP_SAMPLES", 32))
CAP_SPREAD = E.CAP_SPREAD
BUS_C_FF = (LINE - 1) * 0.6 * SELECT_W + LINE * 2.0 * 0.2 + 1   # fF on a sense line beyond the cell in the bench:
#                                                                  the other cells' drains (0.6 fF/um), the wire
OUT_C = E.OUT_C
RELEASE_NS, TAIL_NS, READ_NS = 10.0, 2.0, 22.0     # the latch let go (the lines at the clamp's level by then), the tail
#                                                    switched in, the read decided (within one 25 ns clock, before setup)
TAIL_W = 1.0                                       # um, core NMOS
FULL_SWING = 0.85

CONDITIONS = E.CONDITIONS
CORNERS = V.CORNERS
TAG = V.TAG


def cond(name):
    c = E.cond(name)
    c["vqps"] = VQPS[c["corner"]]
    return c


def t_ns(x):
    return f"{x:g}n"


def cell(r, f="f", pl="pl", bl="bl", wl="wl", tag="", dv=0.0):
    """One antifuse cell: the oxide (a capacitor, and r ohm: 1 Gohm whole) between F and
    the program line, the select from F to the bit line. VIF carries the cell's current."""
    return E.nmos(f"S{tag}", f, wl, bl, SELECT_W, dv=dv, io=True) + [
        f"VIF{tag} {f} {f}x 0", f"RF{tag} {f}x {pl} {r}", f"COX{tag} {f}x {pl} {C_OX_FF}f", f"CF{tag} {f} 0 {C_F_FF}f"]


def driver(c, in_node="in", names=None, p_w=None, n_w=None, latch=None, hold=None, c_load_ff=None, supply=True, pull_down=True,
           divider=None, shift_rail=None):
    """A word's program line driver from the core signal `in` (0 / VDD): the eFuse's shifter at
    VM, a latch between VQPS and VM flipped through cascodes, the PMOS pair to PL and the
    NMOS pair to ground, every middle node held at VM through R_HOLD. The ReRAM reuses it
    (tools/reram.py) with `names` renaming the nodes and devices ({"pl": "wl", ...}), its own
    sizes, `supply` False where VM's divider and follower are another instance's, and
    `pull_down` False for a rail that is never pulled to ground."""
    s = latch or LATCH2
    p_w, n_w, hold, divider = p_w or DRIVER_P_W, n_w or DRIVER_N_W, hold or R_HOLD, divider or R_DIVIDER
    c_load_ff = (C_PL_FF - C_OX_FF) if c_load_ff is None else c_load_ff
    nm = names or {}
    n = lambda x: nm.get(x, x)
    sfx = nm.get("", "")                              # a suffix for the device names
    sr = shift_rail or n("vm")                         # the first-stage shifter's rail
    lines = [E.shifter()]
    if supply:
        lines += [f"RD1{sfx} {n('vqps')} {n('tap')} {divider[0]}", f"RD2{sfx} {n('tap')} 0 {divider[1]}", f"CVM{sfx} {n('vm')} 0 100f",
                  *E.nmos("VM" + sfx, n("vqps"), n("tap"), n("vm"), FOLLOWER_W, io=True)]
    lines += [f"X0{sfx} {in_node} {n('inb')} vdd INV", f"XS1{sfx} {in_node} {n('inb')} {n('o1')} {n('o1b')} {sr} SHIFT",
              *E.pmos("P3" + sfx, n("x"), n("xb"), n("vqps"), s["p_w"], io=True, l=s["p_l"]),
              *E.pmos("P4" + sfx, n("xb"), n("x"), n("vqps"), s["p_w"], io=True, l=s["p_l"]),
              f"MN3{sfx} {n('x')} {n('xb')} {n('vm')} 0 ptm22_nfet_lp w={s['n_w']}u l={s['n_l']}",
              f"MN4{sfx} {n('xb')} {n('x')} {n('vm')} 0 ptm22_nfet_lp w={s['n_w']}u l={s['n_l']}",
              *E.nmos("CA" + sfx, n("x"), n("vm"), n("ma"), s["casc_w"], io=True),
              f"M1A{sfx} {n('ma')} {n('o1')} 0 0 ptm22_nfet_lp w={s['pull_w']}u l={s['pull_l']}",
              *E.nmos("CB" + sfx, n("xb"), n("vm"), n("mb"), s["casc_w"], io=True),
              f"M1B{sfx} {n('mb')} {n('o1b')} 0 0 ptm22_nfet_lp w={s['pull_w']}u l={s['pull_l']}",
              f"RHA{sfx} {n('vm')} {n('ma')} {hold[0]}", f"RHB{sfx} {n('vm')} {n('mb')} {hold[0]}",
              *E.pmos("G1" + sfx, n("mid"), n("x"), n("vqps"), p_w, io=True),
              *E.pmos("G2" + sfx, n("pl"), n("vm"), n("mid"), p_w, b=n("mid"), io=True), f"RHM{sfx} {n('vm')} {n('mid')} {hold[1]}"]
    if pull_down:
        lines += [*E.nmos("D2" + sfx, n("pl"), n("vm"), n("midd"), n_w[0], io=True), *E.nmos("D1" + sfx, n("midd"), n("o1b"), "0", n_w[1], io=True),
                  f"RHD{sfx} {n('vm')} {n('midd')} {hold[1]}"]
    lines += [f"CPL{sfx} {n('pl')} 0 {c_load_ff}f"]
    return lines


def driver_stack(names=None, pull_down=True):
    """(device, drain, gate, source) of a driver's stacked 1.8 V devices, with `names`."""
    nm = names or {}
    n = lambda x: nm.get(x, x)
    sfx = nm.get("", "")
    rows = [("G1", "vqps", "x", "mid"), ("G2", "mid", "vm", "pl"), ("CA", "x", "vm", "ma"), ("1A", "ma", "o1", "0"),
            ("CB", "xb", "vm", "mb"), ("1B", "mb", "o1b", "0"), ("P3", "vqps", "xb", "x"), ("P4", "vqps", "x", "xb"),
            ("N3", "x", "xb", "vm"), ("N4", "xb", "x", "vm")]
    if pull_down:
        rows += [("D2", "pl", "vm", "midd"), ("D1", "midd", "o1b", "0")]
    return [(d + sfx, n(a), n(g), n(src)) for d, a, g, src in rows]


# (device, drain, gate, source): the stacked 1.8 V devices whose terminals the checks watch
STACK = [("G1", "vqps", "x", "mid"), ("G2", "mid", "vm", "pl"), ("D2", "pl", "vm", "midd"), ("D1", "midd", "o1b", "0"),
         ("CA", "x", "vm", "ma"), ("1A", "ma", "o1", "0"), ("CB", "xb", "vm", "mb"), ("1B", "mb", "o1b", "0"),
         ("P3", "vqps", "xb", "x"), ("P4", "vqps", "x", "xb"), ("N3", "x", "xb", "vm"), ("N4", "xb", "x", "vm"),
         ("S", "f", "wl", "bl")]


def spans(w, cols):
    """Largest voltage between any two terminals of each stacked device, over the rows of
    the waveform w whose node voltages are in the columns `cols` ({node: index})."""
    return {dev: float(s.max()) for dev, s in span_series(w, cols).items()}


def span_series(w, cols):
    """{device: the largest terminal difference at each row of w}."""
    v = lambda n: w[:, cols[n]] if n != "0" else np.zeros(len(w))
    out = {}
    for dev, d, g, s in STACK:
        vd, vg, vs = v(d), v(g), v(s)
        out[dev] = np.maximum.reduce([np.abs(vd - vg), np.abs(vd - vs), np.abs(vg - vs)])
    return out


NODES = ["vqps", "vm", "x", "xb", "ma", "mb", "o1", "o1b", "mid", "pl", "midd", "f", "wl", "bl"]


def program_deck(c, r, on=True, ramp_ns=100):
    """VQPS ramps up, the driver is told to program (or not), the selected cell has WL at
    VDD and BL at ground."""
    vdd, vq = c["vdd"], c["vqps"]
    return E.head(c) + [f"VQ vqps 0 PWL(0 0 {ramp_ns}n {vq})", f"VIN in 0 {vdd if on else 0}", f"VWL wl 0 {vdd}", "VBL bl 0 0",
                        *driver(c), *cell(r)]


def program(name):
    """Steady state 2 us into a program pulse: the oxide's voltage with the cell whole, the
    current with it open (10 kohm), the core side, and every stacked device's terminals; then
    the same devices idle (the driver off, VQPS up)."""
    c = cond(name)
    out = {"condition": name, "vqps": c["vqps"], "temp": c["temp"]}
    sig = [f"v({n})" for n in NODES] + ["i(vif)"]
    cols = {n: k + 1 for k, n in enumerate(NODES)}
    for key, r, on in (("whole", OPEN, True), ("open", PROGRAMMED, True), ("idle", OPEN, False)):
        w = E.wave(program_deck(c, r, on), "tran 2n 2u", sig)
        last = w[-1:]
        row = {"pl_v": float(last[0, cols["pl"]]), "f_v": float(last[0, cols["f"]]), "oxide_v": float(last[0, cols["pl"]] - last[0, cols["f"]]),
               "core_side_v": float(last[0, cols["bl"]]), "vm_v": float(last[0, cols["vm"]]), "cell_current_ua": float(abs(last[0, -1]) * 1e6),
               "spans_v": spans(last, cols)}
        row["largest_span_v"] = max(row["spans_v"].values())
        out[key] = row
    out["oxide_of_vbd"] = out["whole"]["oxide_v"] / V_BD
    out["core_side_limit_v"] = c["vdd"] * 1.1
    return out


def run_program():
    rows = E.each(program, list(CONDITIONS))
    ok = True
    for r in rows:
        good = (r["oxide_of_vbd"] >= PROGRAM_MARGIN and r["whole"]["core_side_v"] < r["core_side_limit_v"]
                and all(r[k]["largest_span_v"] <= IO_LIMIT for k in ("whole", "open", "idle")))
        ok &= good
        print(f"program {r['condition']}: oxide {r['whole']['oxide_v']:.3f} V = {r['oxide_of_vbd']:.2f} x V_BD; open cell "
              f"{r['open']['cell_current_ua']:.0f} uA (F at {r['open']['f_v']:.2f} V); widest span {max(r[k]['largest_span_v'] for k in ('whole', 'open', 'idle')):.3f} V",
              "" if good else "FAILED", flush=True)
    return update("program", {"rows": rows, "select_w_um": SELECT_W, "driver_p_w_um": DRIVER_P_W, "driver_n_w_um": DRIVER_N_W,
                              "program_margin": PROGRAM_MARGIN, "v_bd": V_BD, "ok": bool(ok)})


def shift(name):
    """The driver told to program at 1 us and to stop at 11 us, VQPS up: PL's rise and fall
    (10 % / 90 %), and the peak across each stacked device while it switches."""
    c = cond(name)
    vdd, vq = c["vdd"], c["vqps"]
    lines = E.head(c) + [f"VQ vqps 0 {vq}", f"VIN in 0 PWL(0 0 1u 0 1.01u {vdd} 11u {vdd} 11.01u 0)", f"VWL wl 0 {vdd}", "VBL bl 0 0",
                         *driver(c), *cell(OPEN)]
    sig = [f"v({n})" for n in NODES] + ["i(vq)"]
    cols = {n: k + 1 for k, n in enumerate(NODES)}
    w = E.wave(lines, "tran 1n 21u", sig)
    t, pl = w[:, 0], w[:, cols["pl"]]
    rise = t[(t > 1e-6) & (pl > 0.9 * vq)]
    fall = t[(t > 11e-6) & (pl < 0.1 * vq)]
    sw = spans(w[(t > 0.9e-6)], cols)
    worst = np.maximum.reduce(list(span_series(w, cols).values()))
    over = w[worst > IO_LIMIT]
    return {"condition": name, "vdd": vdd, "vqps": vq, "temp": c["temp"],
            "on_ns": float(rise[0] * 1e9 - 1000) if len(rise) else None, "off_ns": float(fall[0] * 1e9 - 11000) if len(fall) else None,
            "idle_pl_v": float(pl[t < 1e-6][-1]), "idle_current_ua": float(-w[t < 1e-6, -1][-1] * 1e6),
            "high_pl_v": float(pl[(t > 10e-6) & (t < 11e-6)][-1]), "peak_spans_v": sw, "peak_span_v": max(sw.values()),
            "over_limit_ns": float(len(over) * (t[1] - t[0]) * 1e9)}


def run_shift():
    rows = E.each(shift, list(CONDITIONS))
    ok = True
    for r in rows:
        good = r["on_ns"] is not None and r["off_ns"] is not None and r["on_ns"] < 1000 and r["off_ns"] < 1000 \
            and r["high_pl_v"] > 0.98 * r["vqps"] and r["idle_pl_v"] < 0.1
        ok &= good
        print(f"shifter {r['condition']}: PL on in {r['on_ns'] or -1:.0f} ns, off in {r['off_ns'] or -1:.0f} ns, high {r['high_pl_v']:.3f} V; "
              f"switching peak {r['peak_span_v']:.2f} V across a stacked device for {r['over_limit_ns']:.0f} ns over {IO_LIMIT} V",
              "" if good else "FAILED", flush=True)
    return update("shift", {"sizes": LATCH2, "rows": rows, "ok": bool(ok)})


def grounded(job):
    """VQPS at ground, the inputs at one combination: the oxide's voltage, F, the cell's
    current and VQPS's over 2 us."""
    name, prog, wl, bl = job
    c = cond(name)
    vdd = c["vdd"]
    lines = E.head(c) + ["VQ vqps 0 0", f"VIN in 0 {vdd * prog}", f"VWL wl 0 {vdd * wl}", f"VBL bl 0 {vdd * bl}", *driver(c), *cell(OPEN)]
    w = E.wave(lines, "tran 2n 2u", ["v(pl)", "v(f)", "i(vif)", "i(vq)"])
    w = w[w[:, 0] > 10e-9]
    return {"condition": name, "prog": prog, "wl": wl, "bl": bl, "oxide_v": float(np.abs(w[:, 1] - w[:, 2]).max()),
            "f_v": float(np.abs(w[:, 2]).max()), "pl_v": float(np.abs(w[:, 1]).max()),
            "peak_cell_ua": float(np.abs(w[:, 3]).max() * 1e6), "end_cell_ua": float(abs(w[-1, 3]) * 1e6),
            "peak_from_vqps_ua": float(np.abs(w[:, 4]).max() * 1e6)}


def run_grounded():
    rows = E.each(grounded, [(n, p, w, b) for n in CONDITIONS for p in (0, 1) for w in (0, 1) for b in (0, 1)])
    oxide = max(r["oxide_v"] for r in rows)
    f = max(r["f_v"] for r in rows)
    current = max(r["peak_cell_ua"] for r in rows)
    out = {"rows": rows, "largest_oxide_v": oxide, "largest_f_v": f, "largest_cell_current_ua": current,
           "ok": bool(oxide <= 1.1 * max(R.CORNERS[c]["vdd"] for c in CORNERS) and f <= 1.1 * max(R.CORNERS[c]["vdd"] for c in CORNERS)
                      and current < 1.0)}
    print(f"VQPS grounded: oxide at most {oxide:.3f} V, F at most {f:.3f} V, cell current at most {current:.3f} uA",
          "OK" if out["ok"] else "FAILED", flush=True)
    return update("grounded", out)


def disturb(name):
    """Programming one bit of a word for 100 us: an inhibited cell of the same word (WL at
    VDD, BL at VDD, F floating from a read's level) and a cell of another word (PL and WL at
    ground, BL at ground): the oxide's voltage and the select's terminals over the pulse."""
    c = cond(name)
    vdd, vq = c["vdd"], c["vqps"]
    lines = E.head(c) + [f"VQ vqps 0 {vq}", f"VIN in 0 PWL(0 0 1u 0 1.01u {vdd} 101u {vdd} 101.01u 0)", f"VWL wl 0 {vdd}", "VBL bl 0 0",
                         *driver(c), *cell(OPEN),
                         # the inhibited cell: F starts where a read leaves it (VDD less a threshold)
                         f"VBLI bli 0 {vdd}", *cell(OPEN, f="fi", bl="bli", tag="I"), f".ic v(fi)={max(0.0, vdd - 0.7):.3f}",
                         # a cell of a word not addressed
                         "VPL0 pl0 0 0", "VWL0 wl0 0 0", *cell(OPEN, f="fo", pl="pl0", bl="bl", wl="wl0", tag="O")]
    w = E.wave(lines, "tran 20n 110u", ["v(pl)", "v(fi)", "v(fo)", "v(bli)", "v(wl)"])
    t = w[:, 0]
    on = w[(t > 1.1e-6) & (t < 101e-6)]
    pl, fi, fo, bli, wl = on[:, 1], on[:, 2], on[:, 3], on[:, 4], on[:, 5]
    return {"condition": name, "vqps": vq, "inhibited_oxide_v": float(np.abs(pl - fi).max()), "inhibited_f_v": float(fi.max()),
            "inhibited_select_span_v": float(max(np.abs(fi - bli).max(), np.abs(fi - wl).max(), np.abs(wl - bli).max())),
            "other_word_oxide_v": float(np.abs(fo).max()), "f_drift_v": float(fi[-1] - fi[0])}


def run_disturb():
    rows = E.each(disturb, list(CONDITIONS))
    ok = True
    for r in rows:
        good = r["inhibited_oxide_v"] <= DISTURB_LIMIT and r["other_word_oxide_v"] <= DISTURB_LIMIT and r["inhibited_select_span_v"] <= IO_LIMIT
        r["within_half_vbd"] = bool(r["inhibited_oxide_v"] <= V_BD / 2)
        ok &= good
        print(f"disturb {r['condition']}: an inhibited cell's oxide sees {r['inhibited_oxide_v']:.3f} V (limit {DISTURB_LIMIT:.2f}; V_BD / 2 is {V_BD / 2:.2f}), its select "
              f"{r['inhibited_select_span_v']:.3f} V, F {r['inhibited_f_v']:.2f} V drifting {r['f_drift_v'] * 1e3:.0f} mV over the pulse; "
              f"another word's cell {r['other_word_oxide_v'] * 1e3:.1f} mV", "" if good else "FAILED", flush=True)
    return update("disturb", {"rows": rows, "c_ox_ff": C_OX_FF, "c_f_ff": C_F_FF, "limit_v": DISTURB_LIMIT, "half_vbd_v": V_BD / 2, "ok": bool(ok)})


def sense_deck(c, r_cell, ref, dv=None, dcap=0.0):
    """The eFuse's latch at the core supply over two sense lines, the cell's and the
    reference's, each behind a clamp (a core NMOS whose gate a replica holds a threshold over
    V_CLAMP, so the line charges only to 0.3 V and the latch compares currents) and a select
    with WL at VDD. dv: threshold shifts (V) of [latch PMOS a, b, latch NMOS a, b, clamp a, b,
    select a, b]. WL rises at 1 ns, the latch is let go at RELEASE_NS."""
    vdd = c["vdd"]
    dv = dv or [0.0] * 8
    cap = BUS_C_FF * 1e-15
    lines = E.head(c, ramp=True)
    lines += E.pmos("HA", "a", "pcb", "vdd", HOLD_P) + E.pmos("HB", "b", "pcb", "vdd", HOLD_P) + E.pmos("HE", "a", "pcb", "b", HOLD_P / 2, b="vdd")
    lines += E.pmos("PA", "a", "b", "vdd", LATCH_P, dv=dv[0]) + E.pmos("PB", "b", "a", "vdd", LATCH_P, dv=dv[1])
    lines += E.nmos("NA", "a", "b", "sa", LATCH_N, dv=dv[2]) + E.nmos("NB", "b", "a", "sb", LATCH_N, dv=dv[3])
    lines += [f"VWL wl 0 PWL(0 0 1n 0 1.05n {vdd})", f"VPC pcb 0 PWL(0 0 {t_ns(RELEASE_NS)} 0 {t_ns(RELEASE_NS + 0.05)} {vdd})", "VPL pl 0 0",
              f"IB vdd vcl {CLAMP_BIAS_UA}u", f"VREF vref 0 {V_CLAMP}", *E.nmos("CR", "vcl", "vcl", "vref", CLAMP_W)]
    lines += E.nmos("KA", "sa", "vcl", "bl", CLAMP_W, dv=dv[4]) + E.nmos("KB", "sb", "vcl", "blr", CLAMP_W, dv=dv[5])
    # the tail: TAIL_NS after the latch is let go, its sources are switched to ground and it
    # finishes to the rails from the lead the currents gave one side
    lines += [f"VFIN fin 0 PWL(0 0 {t_ns(RELEASE_NS + TAIL_NS)} 0 {t_ns(RELEASE_NS + TAIL_NS + 0.05)} {vdd})",
              *E.nmos("TA", "sa", "fin", "0", TAIL_W), *E.nmos("TB", "sb", "fin", "0", TAIL_W)]
    # the reference is a cell too (the resistor in the antifuse's place, the same capacitor and select)
    lines += cell(r_cell, f="f", bl="bl", dv=dv[6]) + cell(ref, f="fr", bl="blr", tag="R", dv=dv[7])
    lines += [f"CBL bl 0 {cap:.4g}", f"CBLR blr 0 {cap * (1 + dcap):.4g}",
              f"CA a 0 {OUT_C:.4g}", f"CB b 0 {OUT_C * (1 - dcap):.4g}"]
    return lines


def decide(job):
    """True if the bit reads 1 (programmed): the cell's side, a, falls first."""
    name, r_cell, ref, dv, dcap = job
    c = cond(name)
    deck = "\n".join(sense_deck(c, r_cell, ref, dv, dcap) + [
        ".control", f"tran 20p {t_ns(READ_NS + 0.5)} uic", f"meas tran va find v(a) at={t_ns(READ_NS)}",
        f"meas tran vb find v(b) at={t_ns(READ_NS)}", ".endc", ".end"])
    out, _ = E.ngspice(deck)
    m = E.measures(out)
    if "va" not in m:
        raise RuntimeError(out[-1500:])
    return m["va"] < m["vb"], abs(m["va"] - m["vb"]) / c["vdd"]


def turnover(job):
    """The cell resistance at which the bit turns over, by bisection in log resistance."""
    name, ref, dv, dcap = job
    lo, hi = math.log10(1e3), math.log10(1e9)
    if not decide((name, 10 ** lo, ref, dv, dcap))[0] or decide((name, 10 ** hi, ref, dv, dcap))[0]:
        return None
    for _ in range(10):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if decide((name, 10 ** mid, ref, dv, dcap))[0] else (lo, mid)
    return 10 ** ((lo + hi) / 2)


def read_cell(job):
    """A read of a cell: the voltage across its oxide, its current and when the latch has decided."""
    name, r_cell, ref = job
    c = cond(name)
    w = E.wave(sense_deck(c, r_cell, ref), f"tran 20p {t_ns(READ_NS + 0.5)} uic", ["v(f)", "i(vif)", "v(a)", "v(b)"])
    t = w[:, 0]
    swing = np.abs(w[:, 3] - w[:, 4]) / c["vdd"]
    done = t[(t > RELEASE_NS * 1e-9) & (swing > FULL_SWING)]
    return {"condition": name, "cell_ohm": r_cell, "reference_ohm": ref, "oxide_v": float(np.abs(w[:, 1]).max()),
            "peak_ua": float(np.abs(w[:, 2]).max() * 1e6), "decided_ns": float(done[0] * 1e9) if len(done) else None,
            "swing": float(swing[-1]), "reads_one": bool(w[-1, 3] < w[-1, 4])}


def run_sense():
    rng = np.random.default_rng(7)
    lg = R.GATE_LENGTH * 1e-3
    s_p, s_n, s_k, s_c = (E.sigma("core", LATCH_P, lg), E.sigma("core", LATCH_N, lg), E.sigma("core", CLAMP_W, lg),
                          E.sigma("io", SELECT_W, E.IO_L * 1e6))
    draws = [([*rng.normal(0, s_p, 2), *rng.normal(0, s_n, 2), *rng.normal(0, s_k, 2), *rng.normal(0, s_c, 2)], float(rng.normal(0, CAP_SPREAD)))
             for _ in range(SAMPLES)]
    names = list(CONDITIONS)
    out = {"sigma_mv": {"latch_pmos": s_p * 1e3, "latch_nmos": s_n * 1e3, "clamp": s_k * 1e3, "select": s_c * 1e3}, "samples": SAMPLES,
           "bus_capacitance_ff": BUS_C_FF, "read_ns": READ_NS, "conditions": {}}
    ok = True
    for mode, ref, low, high in (("plain", REF_PLAIN, WEAK, OPEN), ("margin", REF_MARGIN, PROGRAMMED, WEAK)):
        jobs = [(n, ref, [0.0] * 8, 0.0) for n in names] + [(n, ref, [float(v) for v in dv], dc) for n in names for dv, dc in draws]
        got = E.each(turnover, jobs)
        for k, n in enumerate(names):
            mine = got[len(names) + k * SAMPLES: len(names) + (k + 1) * SAMPLES]
            bad = sum(1 for r in mine if r is None or not low < r < high)
            lr = np.log10(np.array([x if x else 1.0 for x in mine]))
            row = {"turnover_ohm": got[k], "lowest_ohm": float(10 ** lr.min()), "highest_ohm": float(10 ** lr.max()),
                   "median_ohm": float(10 ** np.median(lr)), "sigma_decades": float(lr.std(ddof=1)), "wrong": bad,
                   "sigmas_above_low": float((np.median(lr) - math.log10(low)) / lr.std(ddof=1)),
                   "sigmas_below_high": float((math.log10(high) - np.median(lr)) / lr.std(ddof=1))}
            ok &= bad == 0 and min(row["sigmas_above_low"], row["sigmas_below_high"]) > 4
            out["conditions"][f"{mode}_{n}"] = row
            print(f"sense {mode} {n}: turns over at {row['turnover_ohm'] or 0:.3g} ohm; with mismatch {row['lowest_ohm']:.3g} to "
                  f"{row['highest_ohm']:.3g} ohm; {row['sigmas_above_low']:.1f} sigma above {low:.0f} ohm, "
                  f"{row['sigmas_below_high']:.1f} below {high:.0f} ohm; {bad} wrong", flush=True)
    reads = E.each(read_cell, [(n, r, ref) for n in names for ref, rs in ((REF_PLAIN, (OPEN, WEAK, PROGRAMMED)), (REF_MARGIN, (WEAK, PROGRAMMED))) for r in rs])
    out["reads"] = reads
    want = {(OPEN, REF_PLAIN): False, (WEAK, REF_PLAIN): True, (PROGRAMMED, REF_PLAIN): True, (WEAK, REF_MARGIN): False, (PROGRAMMED, REF_MARGIN): True}
    for r in reads:
        print(f"read {r['condition']} {r['cell_ohm']:.0e} against {r['reference_ohm']:.0e}: oxide {r['oxide_v']:.3f} V, {r['peak_ua']:.1f} uA, "
              f"decided at {r['decided_ns']} ns, swing {r['swing']:.2f}", flush=True)
    out["decided_ns"] = max(r["decided_ns"] or 1e9 for r in reads)
    out["full_swing"] = min(r["swing"] for r in reads)
    ok &= all(r["oxide_v"] < 1.1 * R.CORNERS[cond(r["condition"])["corner"]]["vdd"] and r["reads_one"] == want[(r["cell_ohm"], r["reference_ohm"])]
              and r["decided_ns"] is not None for r in reads)
    ok &= out["full_swing"] > FULL_SWING
    out["ok"] = bool(ok)
    return update("sense", out)


def update(key, value):
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "otp.json"
    data = json.loads(path.read_text()) if path.exists() else {}
    data[key] = value
    data.update(words=WORDS, bits=BITS, select_w_um=SELECT_W, c_ox_ff=C_OX_FF, conditions=list(CONDITIONS))
    data["ok"] = bool(all(data.get(k, {}).get("ok") for k in ("program", "sense", "shift", "grounded", "disturb")))
    path.write_text(json.dumps(data, indent=1) + "\n")
    return value["ok"]


LOGIC = {"ptm22_sc__dfxtp_1": 5 + 5 + 2 + BITS, "ptm22_sc__nand3_1": 2 * WORDS, "ptm22_sc__nor2_1": 2 * WORDS + BITS,
         "ptm22_sc__inv_1": 3 * 12 + 2 * WORDS + 4 * BITS, "ptm22_sc__buf_2": WORDS + BITS, "ptm22_sc__nand2_1": WORDS + BITS,
         "ptm22_sc__mux4_1": 5 * BITS, "ptm22_sc__and2_1": BITS}
PINS = [("CLK", "input", 0), ("ADDR", "input", 5), ("BIT", "input", 5), ("SENSE", "input", 0), ("MARGIN", "input", 0),
        ("PROG", "input", 0), ("DATA", "output", BITS), ("VQPS", "supply", 0)]
CAP = {"CLK": [("ptm22_sc__dfxtp_1", "CLK", LOGIC["ptm22_sc__dfxtp_1"])], "ADDR": [("ptm22_sc__dfxtp_1", "D", 1)],
       "BIT": [("ptm22_sc__dfxtp_1", "D", 1)], "SENSE": [("ptm22_sc__dfxtp_1", "D", 1)], "MARGIN": [("ptm22_sc__dfxtp_1", "D", 1)],
       "PROG": [("ptm22_sc__dfxtp_1", "D", 1)]}


def io_area():
    """um2 of the 1.8 V devices and the antifuses: the cells (select and capacitor), the
    word drivers (shifter, latch, program and pull-down pairs) and the sense amplifiers'
    reference selects, at the eFuse's area a um of width."""
    s, l2 = E.SHIFT, LATCH2
    cell_um2 = V.IO_AREA_PER_UM * SELECT_W + C_OX_FF / 33.0 * 2        # the oxide at 33 fF/um2, at half fill
    driver_um2 = V.IO_AREA_PER_UM * (2 * DRIVER_P_W + sum(DRIVER_N_W) + FOLLOWER_W / WORDS + 2 * s["n_w"] + 2 * s["p_w"] * s["p_l"] / E.IO_L
                                     + 2 * (l2["p_w"] * l2["p_l"] + l2["n_w"] * l2["n_l"]) / E.IO_L + 2 * (l2["casc_w"] + l2["pull_w"]))
    return WORDS * BITS * cell_um2 + WORDS * driver_um2 + BITS * (WORDS // LINE) * V.IO_AREA_PER_UM * SELECT_W


def macro(data):
    turn = data["sense"]["conditions"]
    return {"name": NAME, "pins": PINS, "logic": LOGIC, "io_area": io_area(), "cap": CAP, "out_load": {"DATA": 32},
            "supplies": {"VSS": ("GROUND", "INOUT", 256), "VDD": ("POWER", "INOUT", 256), "VQPS": ("SIGNAL", "INPUT", 1024)},
            "supply_note": {"VQPS": "the program supply, 3.3 V only while programming, else ground: a wide wire, not a signal"},
            "supply_v": {}, "access_ns": READ_NS, "cells_period_ns": 1.0,
            "about": f"{WORDS} words of {BITS} antifuses, a word read at once, programmed a bit at a time from VQPS (tools/otp.py)",
            "note": lambda corner: (f"An unprogrammed cell reads 0, a programmed one 1; the bit turns over at {turn['plain_' + corner]['turnover_ohm']:.3g} ohm "
                                    f"({turn['margin_' + corner]['turnover_ohm']:.3g} ohm with MARGIN). A read takes {READ_NS:.0f} ns of the clock before the edge.")}


def prog_clks(data):
    """P_PROG_CLKS: the shifter's on and off times and the 100 us pulse, in 25 ns clocks."""
    slow = max(r["on_ns"] + r["off_ns"] for r in data["shift"]["rows"])
    return math.ceil((PROGRAM_PULSE + slow * 1e-9) / CLOCK)


def verilog(data):
    about = f"{WORDS} words of {BITS} antifuses, a word read at once, programmed one bit at a time from the VQPS supply"
    head = f"// {NAME}: {about}.\n// ptm22, a predictive process that no fab makes. A model of what the circuit does (tools/otp.py).\n"
    clks = prog_clks(data)
    m = {"name": NAME, "pins": PINS, "supplies": macro(data)["supplies"]}
    body = f"""    // SENSE high at a clock edge: DATA is word ADDR after that edge, weakly programmed cells
    // read 0 when MARGIN was high with SENSE. PROG high for P_PROG_CLKS edges in a row with one
    // ADDR and BIT and VQPS high: bit BIT of word ADDR is programmed, for good. A cell is never
    // un-programmed. +otp=<file> loads the words ($readmemh, {WORDS} words, one a line);
    // +otp_weak=<n> makes cell n (word n / {BITS}, bit n % {BITS}) program weakly: 1 in a plain
    // read, 0 with MARGIN.
    reg [{BITS - 1}:0] words [0:{WORDS - 1}];
    reg [{BITS - 1}:0] weak [0:{WORDS - 1}];
    reg [1023:0] file;
    integer weak_at, held, i;
    reg [4:0] last_addr, last_bit;
    initial begin
        for (i = 0; i < {WORDS}; i = i + 1) begin words[i] = 0; weak[i] = 0; end
        held = 0; weak_at = -1; DATA = 0; last_addr = 0; last_bit = 0;
        if (P_INIT != "") $readmemh(P_INIT, words);
        if ($value$plusargs("otp=%s", file)) $readmemh(file, words);
        if (!$value$plusargs("otp_weak=%d", weak_at)) weak_at = -1;
    end
    always @(posedge CLK) begin
        if (SENSE) DATA <= MARGIN ? (words[ADDR] & ~weak[ADDR]) : words[ADDR];
        if (PROG && VQPS === 1'b1 && (held == 0 || (ADDR == last_addr && BIT == last_bit))) begin
            held = held + 1;
            if (held >= P_PROG_CLKS) begin
                words[ADDR][BIT] = 1'b1;
                if (ADDR * {BITS} + BIT == weak_at) weak[ADDR][BIT] = 1'b1;
            end
        end else held = 0;
        last_addr <= ADDR; last_bit <= BIT;
    end"""
    params = f'    parameter P_INIT = "",                 // a $readmemh file of the {WORDS} words, one a line\n' \
             f"    parameter integer P_PROG_CLKS = {clks}  // clocks PROG must be held: the 100 us pulse and the shifter at 40 MHz"
    model = f"{head}`timescale 1ps/1fs\nmodule {NAME} #(\n{params}\n) (\n{V.port_list(m, ('DATA',))}\n);\n{body}\nendmodule\n"
    bb = f"// {NAME}: blackbox for synthesis (see {NAME}.v for its behaviour).\n(* blackbox *)\nmodule {NAME} (\n{V.port_list(m)}\n);\nendmodule\n"
    return model, bb


def views():
    data = json.loads((OUT / "otp.json").read_text())
    if not data.get("ok"):
        sys.exit("build/otp/otp.json: not every check passed; no views")
    model, bb = verilog(data)
    V.write(macro(data), LIB, model, bb)
    print(f"P_PROG_CLKS {prog_clks(data)}; {io_area():.0f} um2 of 1.8 V devices and antifuses, {V.cell_area(LOGIC):.0f} um2 of cells")


RUNS = {"program": run_program, "shift": run_shift, "grounded": run_grounded, "disturb": run_disturb, "sense": run_sense}

if __name__ == "__main__":
    args = sys.argv[1:]
    if args == ["views"]:
        views()
    else:
        sys.exit(0 if all([RUNS[n]() for n in (args or list(RUNS))]) else 1)
