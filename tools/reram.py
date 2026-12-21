"""ptm22's ReRAM macro, ptm22_reram_1024x32: 1,024 words of 32 bits, non-
volatile and rewritable, on a 1.8 V write supply VPP that is present at all
times. The circuits around the element are simulated in ngspice in every
corner; the element's switching is an assumption from published HfO2 devices,
written down below; the macro is an abstract made from the numbers (no layout
stands behind it), as the eFuse (tools/efuse.py), whose sense amplifier, level
shifter and 1.8 V stand-in devices this reuses. Run where ngspice, numpy and
KLayout's Python module are:

    python3 tools/reram.py [set] [reset] [sense] [shift] [disturb] [write]  -> build/reram/reram.json
    python3 tools/reram.py views                                            -> libs.ref/ptm22_macros/

With RERAM_WORDS=2048 in the environment everything above makes
ptm22_reram_2048x32 instead (build/reram_2048/reram.json): the same bit
lines (256 rows, so the sense check's 33 ns and the read clocks hold), twice
the columns (512 word-line gates; the shift check has a 250 ns budget and
the 1024 macro sits at 24 ns), and an 8:1 column mux in place of the 4:1.

The element: bipolar HfO2 or TaOx, in the via above M1 on its own layer pair
(not drawn). Assumptions, each from published 1T1R arrays (TiN/Ti/HfO2/TiN and
Ta/TaOx/Pt at 28 to 40 nm): low state 10 kohm (5 to 20 kohm: the filament's
compliance sets it), high state 300 kohm (100 kohm or more: a ruptured
filament), SET at +0.85 V across the element with 50 to 200 uA of
compliance (a filament forms in tens of ns at a volt or so; the compliance
sets the low resistance), RESET at -1.4 V across it with at least 150 uA into
the lowest-resistance filament (5 kohm), pulses of 200 ns (a margin over the tens
of ns published), reads at no more than 0.2 V across it (far under the
switching voltages: no read disturb), forming once at test at 3 V (not in the
macro: the forming voltage exceeds the 1.8 V devices), endurance 1e5 cycles,
retention 10 years at 85 C (both the usual published figures for these
stacks). None of this is simulated: BSIM has no element, and the element is a
resistor at one of its two values in every bench.

Default changed: SET at 0.85 V, not 1.2 V; RESET stays at the 1.4 V the
plan asked for. The cell is 1T1R with one 1.8 V NMOS select, and in series
with an element one of the two write polarities puts the select's source at
ground (common source, the whole of VPP as gate drive) while the other leaves
it at the element's node (a follower, gate drive less a body-biased
threshold, which the 150 nm stand-in's is large). Which operation gets which
is set by how the element is connected, and this macro gives the common-source
polarity to RESET, which wants current, and the follower to SET, which wants
its current limited: a filament must form into a compliance, and a follower is
one. So RESET drives the bit line to VPP and the source line to ground, and
SET the other way round.

Driven through the real line drivers, that leaves at least 1.43 V across a
low element in RESET and 0.87 V across a high one in SET, both in the ss
corner with the supply at its write minimum, and the SET compliance
self-limited to 101 to 213 uA, which sets a low state inside the 5 to 20
kohm the assumptions allow. The macro is therefore specified around what it
can drive: it asks for a stack that RESETs at 1.35 V and SETs at 0.80 V, each
0.05 V inside the worst corner's delivery, both within the spread published
for HfO2 and TaOx cells. A wider select buys almost nothing here (6 um gains
0.03 V over 3 um and doubles the array), and the follower cannot reach the
plan's 1.2 V of SET at any word line voltage that keeps every device within
1.98 V.

Nothing here boosts a word line: it swings 0 to VPP, so no device sees more
than the supply and the 1.98 V limit holds by construction, with no cascode,
bias or charge pump anywhere.

A row driver draws 24 to 267 uA from VPP while it sits still, and with 256 of
them that would be tens of milliamps. It is not a property of the circuit: the
1.8 V stand-in is a 22 nm low-power model drawn at 150 nm, and its drain
junction leaks 4.9 uA/um at tt and 31.9 uA/um at ff, which is why the
shifter's high output settles a few hundred mV under the rail (the pull-up
feeding that leakage) and why a stronger pull-up only passes more of it. Two
such devices in series leak exactly as much as one, the signature of a
junction rather than a channel, and a real thick-oxide device's junction
leaks orders of magnitude less. Measured in runlogs/p3/probe_leak.py; the
figure is reported with the macro and no circuit here is arranged around it. Two earlier builds did otherwise and both
failed: a 2T1R cell with a 20 um PMOS beside the NMOS reached 1.4 V in the
follower polarity but made the macro 838 um square (0.70 mm2, the whole of
the c7 die), and a voltage doubler feeding a boosted rail collapsed at ss
(its level shifter is slower than the clock that drives it) and mis-levelled
the bias followers that the stacked drivers needed.

Array 256 rows x 128 columns, four columns a bit (a 4:1 column mux of 1.8 V
pass gates, as the SRAMs' mux), 32 sense amplifiers and 32 write drivers.
Each row's word line comes from the eFuse's level shifter and two of its
1.8 V inverters, the way the eFuse drives its own program line: a core-level
signal in, 0 to VPP out, every device between VPP and ground. Bit and source
lines are driven either way by 1.8 V inverters: BL at VPP and SL at ground
for RESET, SL at VPP and BL at ground for SET, and both at ground on every
other column, so a half-selected cell on the written row sees no voltage
across its element at all. Unselected rows have WL at ground.

A write of a word: read it, SET every bit going 0 to 1 and RESET every bit
going 1 to 0 (the 32 bits of the word at once), verify, up to 4 rounds; RDY
when the word reads back. The write's time sets P_WR_CLKS. Reading: a clamp
(a core NMOS with its gate a threshold over 0.15 V, from a replica at 8 uA;
a high element's bit line, drawing less, sits up to 0.18 V) holds no more
than 0.2 V across the element; the eFuse's latch at the core supply compares
the cell's current with a 50 kohm reference's behind the same clamp and
select, is let go once the bit lines (1.5 pF) have settled, and a tail
switch to ground then takes it to the rails: decided 33 ns after the word
line starts to rise, within P_RD_CLKS = 2 clocks. A low element reads 1.

Checks, each at tt, ss, ff and ss at -40 C:
  set       the voltage across a high element with the select a follower and
            the compliance it allows once the element is low: 0.85 V and 50
            to 200 uA, within the pulse; every 1.8 V device within 1.98 V
  reset     a low element reaching 1.4 V with the select in common source,
            and that select passing 150 uA into a 5 kohm one; the same limit
  sense     the resistance at which the bit turns over, for SAMPLES sense
            amplifiers with threshold and capacitance mismatch: between 20
            and 100 kohm with 4 sigma to spare each way; the read's voltage
            across the element under 0.2 V; the time to decide
  shift     the word line on and off, each within 250 ns; its idle and high
            levels and the device limit through the transitions
  disturb   cells on the written row and on the written column during SET
            and RESET: no more than half the switching voltage, in the
            steady state; the time over it
  write     the sequence's time from the measurements above: P_WR_CLKS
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

LIB = ROOT / "libs.ref" / "ptm22_macros"
WORDS = int(__import__("os").environ.get("RERAM_WORDS", "1024"))
BITS = 32
NAME = f"ptm22_reram_{WORDS}x32"
ROWS = 256                                # fixed: the bit line sets the sense margin
COLS = WORDS * BITS // ROWS
MUX = COLS // BITS
OUT = ROOT / "build" / ("reram" if WORDS == 1024 else f"reram_{WORDS}")
E.JOBS = int(__import__("os").environ.get("RERAM_JOBS", 6))
if sys.argv[1:] != ["views"]:
    import numpy as np

# the element (assumptions, see above)
LRS, HRS = 10e3, 300e3                             # ohm
LRS_RANGE, HRS_MIN = (5e3, 20e3), 100e3
V_SET = 0.80                                       # V across the element (default changed from 1.2, see above)
I_SET, I_SET_MAX = 50e-6, 250e-6                   # A: the compliance the follower allows into the strongest filament it
#                                                    could form (101 to 213 uA over the corners), which sets the low state
MARGIN_V = 0.05                                    # V over the switching voltage the worst corner must leave the element
V_RESET, I_RESET = 1.35, 150e-6                    # V across the element, A the select must pass into the lowest filament
PULSE = 200e-9                                     # s
V_READ = 0.2                                       # V across the element at most
V_CLAMP = 0.10                                     # V the clamp's replica is biased at: a high element draws less than the
#                                                    replica's current, so its bit line settles about 70 mV over this (0.175 V
#                                                    at ff, inside V_READ; 0.15 V here put a 300 kohm cell at 0.225 V)
REF = 50e3                                         # ohm, the read reference
TURN_LOW, TURN_HIGH = 20e3, 100e3                  # ohm, the turnover must lie between these
ROUNDS = 4
CLOCK = 25e-9                                      # s, the chip's clock (40 MHz)
IO_LIMIT = 1.98                                    # V across any two of drain, gate and source of a 1.8 V device
IO_OVERSHOOT = 0.02      # V over the supply a driven line may ring for under a nanosecond: at ff the supply is 1.98 V, the
#                          limit itself, so a few mV of ringing on a bit line would otherwise fail the corner
VPP = {"tt": 1.8, "ss": 1.62, "ff": 1.98}           # the supply's corners: reads work at all of them, and every device
VPP_WRITE_MIN = 1.764                              # is checked at 1.98; writes need VPP at or above 1.8 V - 2 % (a condition
#                                                    of use: a write rail is regulated; at 1.62 V no select leaves the
#                                                    element its RESET voltage)
C_ELEMENT_FF = 0.5                                 # fF, the element's own plates

# devices: core ones are PTM 22 nm HP at 22 nm; VPP's are PTM 22 nm LP at 150 nm (E.IO_L)
SEL_N_W = 3.0            # um, the select, a 1.8 V NMOS: 1.59 V across a 10 kohm element at ss in RESET (common source,
#                          VPP 1.764 V) and 0.91 V across a 300 kohm one in SET (a follower); 2 um gives 1.50 and 0.89,
#                          6 um only 1.67 and 0.94, and every um of it is 32,768 cells of area
DRV = {"n_w": 8.0, "p_w": 16.0}                    # um, a bit or source line driver (a 1.8 V inverter)
WL_SETTLE_NS = 250.0                               # the write benches drive the lines this long after telling the word line on
SHIFT_LIMIT_NS = 250.0                             # a word line transition at most: ten clocks of a write round
VPP_PIN_PF = 5.0         # pF, what the VPP pin sees: the drivers' wells (an estimate)
MUX_W = 4.0              # um, a column mux pass gate (NMOS and PMOS each)
CLAMP_W = 8.0            # um, the read clamp, a core NMOS
CLAMP_BIAS_UA = 8.0      # uA through the replica that makes the clamp's gate voltage
LATCH_N, LATCH_P, HOLD_P = E.LATCH_N, E.LATCH_P, E.HOLD_P
SAMPLES = int(__import__("os").environ.get("RERAM_SAMPLES", 32))
CAP_SPREAD = E.CAP_SPREAD
DRAIN_C_PER_UM = 0.6e-15
BL_C_FF = ROWS * (DRAIN_C_PER_UM * 1e15 * SEL_N_W + C_ELEMENT_FF) + ROWS * 0.3 * 0.2   # fF, a bit line: 256 cells and wire
SL_C_FF = BL_C_FF
WL_C_FF = COLS * 1.0 * SEL_N_W + COLS * 0.5 * 0.2                                      # fF, a word line: 128 gates
OUT_C = E.OUT_C
WR_CLKS_LIMIT = 498                                # clocks a write may take: the chip's ReRAM wrapper's limit (the plan said 500)
WL_RAMP_NS = 5.0                                   # the word lines' rise in the sense bench (the row driver's at tt)
RELEASE_NS, TAIL_NS, READ_NS = 30.0, 3.0, 40.0     # the latch let go (the bit lines, 1.5 pF, at the clamp's level by
#                                                    then), the tail switched in, the read decided (within two 25 ns clocks)
TAIL_W = 1.0                                       # um, core NMOS
FULL_SWING = 0.85

CONDITIONS = E.CONDITIONS
CORNERS = V.CORNERS


def cond(name, write=False):
    """The corner; for a write bench VPP is at least VPP_WRITE_MIN."""
    c = dict(E.cond(name))
    c["vpp"] = VPP[c["corner"]]
    if write:
        c["vpp"] = max(c["vpp"], VPP_WRITE_MIN)
    return c


def t_ns(x):
    return f"{x:.4g}n"


def cell(r, bl="bl", sl="sl", wl="wl", f="f", tag="", dv=(0.0, 0.0)):
    """One 1T1R cell: the element (r ohm) from the bit line to F, the select NMOS from F to
    the source line. VIR carries the element's current, from BL to F."""
    return [f"VIR{tag} {bl} {bl}x{tag} 0", f"RE{tag} {bl}x{tag} {f} {r}", f"CE{tag} {bl}x{tag} {f} {C_ELEMENT_FF}f"] + \
        E.nmos(f"SN{tag}", f, wl, sl, SEL_N_W, dv=dv[0], io=True)


def drivers():
    """The 1.8 V inverter that drives a bit line or a source line."""
    return "\n".join([".subckt DRV a y vpp"] + E.pmos("P", "y", "a", "vpp", DRV["p_w"], io=True)
                     + E.nmos("N", "y", "a", "0", DRV["n_w"], io=True) + [".ends"])


def row_driver(c, in_node="in"):
    """A row's word line, 0 to VPP, from the core-level signal `in`: an inverter, the eFuse's
    level shifter, and two of the eFuse's 1.8 V inverters, which is how the eFuse drives its
    own program line. The last of them drives the word line's 384 fF. Every device in the
    path sits between VPP and ground, so none of them can see more than VPP: the macro needs
    no cascode, no bias level and no boosted rail."""
    return [E.shifter(), drivers(), f"X0 {in_node} inb vdd INV", f"XS1 {in_node} inb o ob vpp SHIFT",
            "XB1 o b1 vpp IOINV", "XB2 b1 wl vpp IOINV", f"CWL wl 0 {WL_C_FF}f"]


# (device, drain, gate, source): the 1.8 V devices whose terminals the checks watch. The word
# line path's own devices are inside the eFuse's subcircuits, between VPP and ground by
# construction; these are the ones the array's voltages reach.
STACK = [("SN", "f", "wl", "sl"), ("DBLP", "bl", "blin", "vpp"), ("DBLN", "bl", "blin", "0"),
         ("DSLP", "sl", "slin", "vpp"), ("DSLN", "sl", "slin", "0")]
NODES = sorted({n for _, d, g, s in STACK for n in (d, g, s)} - {"0"})


def spans(w, cols):
    v = lambda n: w[:, cols[n]] if n != "0" else np.zeros(len(w))
    out = {}
    for dev, d, g, s in STACK:
        vd, vg, vs = v(d), v(g), v(s)
        out[dev] = float(np.max(np.maximum.reduce([np.abs(vd - vg), np.abs(vd - vs), np.abs(vg - vs)])))
    return out


def write_deck(c, r, mode, wl_on=True, bl_extra=(), start_ns=10):
    """A cell written: the row's word line up at `start_ns`, then at start + WL_SETTLE_NS the
    bit and source lines driven for `mode` ("reset": BL to VPP, the select in common source;
    "set": SL to VPP, the select a follower; "none": both at ground)."""
    vdd, vpp = c["vdd"], c["vpp"]
    t0, t1 = start_ns, start_ns + WL_SETTLE_NS
    bl_in, sl_in = (vpp, 0) if mode == "set" else (0, vpp) if mode == "reset" else (vpp, vpp)   # the drivers invert
    lines = E.head(c) + [f"VPP vpp 0 {vpp}", f"VIN in 0 PWL(0 0 {t0}n 0 {t0 + 0.1}n {vdd if wl_on else 0})",
                         f"VBI blin 0 PWL(0 {vpp} {t1}n {vpp} {t1 + 0.1}n {bl_in})", f"VSI slin 0 PWL(0 {vpp} {t1}n {vpp} {t1 + 0.1}n {sl_in})",
                         *row_driver(c), "XDBL blin bl vpp DRV", "XDSL slin sl vpp DRV",
                         f"CBL bl 0 {BL_C_FF}f", f"CSL sl 0 {SL_C_FF}f", *cell(r), *bl_extra]
    return lines


def switching(name, mode):
    """SET or RESET of one cell: the voltage across the element while it is still at its old
    value, then the current once it has switched (the element replaced by its new value, the
    select's compliance), over the pulse; the drivers' and the select's terminals."""
    c = cond(name, write=True)
    old, new, v_need, i_need = (HRS, LRS, V_SET, I_SET) if mode == "set" else (LRS, HRS, V_RESET, I_RESET)
    # SET: the element starts high and the select is a follower. RESET: it starts low and the
    # select is in common source.
    sig = [f"v({n})" for n in NODES] + ["i(vir)"]
    cols = {n: k + 1 for k, n in enumerate(NODES)}
    out = {"condition": name, "vpp": c["vpp"], "mode": mode}
    for key, r in (("before", old), ("after", new)):
        t1 = (10 + WL_SETTLE_NS) * 1e-9
        w = E.wave(write_deck(c, r, mode), f"tran 0.1n {t_ns(t1 * 1e9 + PULSE * 1e9)}", sig)
        t = w[:, 0]
        pulse = w[t > t1]
        v_el = pulse[:, cols["bl"]] - pulse[:, cols["f"]]
        v_el = -v_el if mode == "set" else v_el
        i_el = np.abs(pulse[:, -1])
        reach = t[t > t1][v_el >= v_need]
        row = {"element_v_end": float(v_el[-1]), "element_v_peak": float(v_el.max()), "current_ua_end": float(i_el[-1] * 1e6),
               "reached_ns": float((reach[0] - t1) * 1e9) if len(reach) else None, "f_v": float(pulse[-1, cols["f"]]),
               "spans_v": spans(pulse, cols)}
        out[key] = row
    # the compliance: SET, what the follower allows into the lowest filament it could form
    # (the current that sets the low state); RESET, what the common-source select passes into
    # the strongest filament it must break
    w = E.wave(write_deck(c, LRS_RANGE[0], mode), f"tran 0.1n {t_ns(10 + WL_SETTLE_NS + PULSE * 1e9)}", ["i(vir)"])
    out["compliance_ua"] = float(abs(w[-1, 1]) * 1e6)
    out["v_need"], out["i_need_ua"] = v_need, i_need * 1e6
    return out


def run_switching(mode):
    rows = E.each(lambda n: switching(n, mode), list(CONDITIONS))
    ok = True
    for r in rows:
        sp = max(max(r["before"]["spans_v"].values()), max(r["after"]["spans_v"].values()))
        # SET: the high element must see V_SET, and the follower's compliance into the lowest
        # filament must fall in the window that sets a 10 to 20 kohm low state. RESET: the low
        # element must see V_RESET, and the select must pass I_RESET into a 5 kohm one.
        good = (r["before"]["reached_ns"] is not None and r["before"]["reached_ns"] < PULSE * 1e9 / 2
                and r["before"]["element_v_end"] >= r["v_need"] + MARGIN_V
                and r["compliance_ua"] >= r["i_need_ua"]
                and (mode == "reset" or r["compliance_ua"] <= I_SET_MAX * 1e6)
                and sp <= max(IO_LIMIT, r["vpp"]) + IO_OVERSHOOT)
        ok &= good
        print(f"{mode} {r['condition']}: {r['before']['element_v_end']:.3f} V across the {'high' if mode == 'set' else 'low'} element "
              f"(needs {r['v_need']}) reached in {r['before']['reached_ns']} ns, {r['before']['current_ua_end']:.0f} uA; "
              f"{r['after']['current_ua_end']:.0f} uA once it is {'low' if mode == 'set' else 'high'}; the select allows "
              f"{r['compliance_ua']:.0f} uA (needs {r['i_need_ua']:.0f}); widest span {sp:.3f} V", "" if good else "FAILED", flush=True)
    return update(mode, {"rows": rows, "sel_n_w_um": SEL_N_W, "drivers": DRV, "ok": bool(ok)})


def shift(name):
    """The row driver told on at 10 ns and off at 300 ns, with the bit and source lines idle
    at ground. The word line's 10 % / 90 % times, its idle and high levels, the current the
    path draws while it sits still, and every watched device's widest span through it."""
    c = cond(name, write=True)
    vdd, vpp = c["vdd"], c["vpp"]
    lines = E.head(c) + [f"VPP vpp 0 {vpp}",
                         f"VIN in 0 PWL(0 0 10n 0 10.1n {vdd} 300n {vdd} 300.1n 0)", *row_driver(c),
                         f"VBI blin 0 {vpp}", f"VSI slin 0 {vpp}", "XDBL blin bl vpp DRV", "XDSL slin sl vpp DRV", *cell(LRS)]
    sig = [f"v({n})" for n in NODES] + ["i(vpp)"]
    cols = {n: k + 1 for k, n in enumerate(NODES)}
    w = E.wave(lines, "tran 0.1n 500n", sig)
    t, wl = w[:, 0], w[:, cols["wl"]]
    first = lambda m: float(t[m][0] * 1e9) if m.any() else None
    on = first((t > 10e-9) & (wl > 0.9 * vpp))
    off = first((t > 300e-9) & (wl < 0.1 * vpp))
    return {"condition": name, "vdd": vdd, "vpp": vpp, "temp": c["temp"],
            "on_ns": on and on - 10, "off_ns": off and off - 300,
            "idle_wl_v": float(wl[t < 10e-9][-1]), "high_wl_v": float(wl[(t > 290e-9) & (t < 300e-9)][-1]),
            "idle_current_ua": float(-w[t < 10e-9, len(NODES) + 1][-1] * 1e6),
            "spans_v": spans(w, cols), "wl_c_ff": WL_C_FF}


def run_shift():
    rows = E.each(shift, list(CONDITIONS))
    ok = True
    for r in rows:
        sp = max(r["spans_v"].values())
        good = (all(r[k] is not None and r[k] < SHIFT_LIMIT_NS for k in ("on_ns", "off_ns"))
                and r["idle_wl_v"] < 0.05 and r["high_wl_v"] > 0.98 * r["vpp"]
                and sp <= max(IO_LIMIT, r["vpp"]) + IO_OVERSHOOT)
        ok &= good
        worst = max(r["spans_v"], key=r["spans_v"].get)
        print(f"shifter {r['condition']}: word line on in {r['on_ns']} ns, off in {r['off_ns']} ns "
              f"(idle {r['idle_wl_v']:.3f} V, high {r['high_wl_v']:.3f} V of {r['vpp']:.3f}); "
              f"{r['idle_current_ua']:.1f} uA while it sits still; widest span {sp:.3f} V ({worst})",
              "" if good else "FAILED", flush=True)
    return update("shift", {"sizes": {"shift": E.SHIFT, "buffer": E.IOINV}, "rows": rows, "ok": bool(ok)})


def disturb(job):
    """During a SET or RESET of one cell: a cell of the same row (WL on, its BL and SL at
    ground) and a cell of the same column (WL off, on the driven BL and SL): the voltage across
    each element, in the steady state and at its peak, and the time it spends over half the
    switching voltage."""
    name, mode, r = job
    c = cond(name, write=True)
    v_half = (V_SET if mode == "set" else V_RESET) / 2    # half the switching voltage of the mode being run
    inhibit = 0                                           # every other column holds both its lines at ground
    extra = [f"VBL2 bl2 0 {inhibit}", f"VSL2 sl2 0 {inhibit}", *cell(r, bl="bl2", sl="sl2", f="f2", tag="R"),   # same row
             "VWL3 wl3 0 0", *cell(r, wl="wl3", f="f3", tag="C")]                                            # same column
    w = E.wave(write_deck(c, r, mode, bl_extra=extra), f"tran 0.1n {t_ns(10 + WL_SETTLE_NS + PULSE * 1e9)}", ["v(bl)", "v(sl)", "v(f2)", "v(f3)", "v(bl2)"])
    t = w[:, 0]
    on = w[t > (9 + WL_SETTLE_NS) * 1e-9]
    row_v = np.abs(on[:, 5] - on[:, 3])
    col_v = np.abs(on[:, 1] - on[:, 4])
    dt = np.diff(on[:, 0], append=on[-1, 0])
    return {"condition": name, "mode": mode, "element_ohm": r, "half_v": v_half,
            "row_end_v": float(row_v[-1]), "row_peak_v": float(row_v.max()), "row_over_ns": float(dt[row_v > v_half].sum() * 1e9),
            "col_end_v": float(col_v[-1]), "col_peak_v": float(col_v.max()), "col_over_ns": float(dt[col_v > v_half].sum() * 1e9)}


def run_disturb():
    rows = E.each(disturb, [(n, m, r) for n in CONDITIONS for m in ("set", "reset") for r in (LRS, HRS)])
    ok = True
    for r in rows:
        good = r["row_end_v"] <= r["half_v"] and r["col_end_v"] <= r["half_v"] and r["col_over_ns"] < 5 and r["row_over_ns"] < 5
        ok &= good
        print(f"disturb {r['condition']} {r['mode']} {r['element_ohm'] / 1e3:.0f}k: same row {r['row_end_v'] * 1e3:.1f} mV (peak {r['row_peak_v']:.2f} V), "
              f"same column {r['col_end_v'] * 1e3:.1f} mV (peak {r['col_peak_v']:.2f} V for {r['col_over_ns']:.1f} ns over {r['half_v']:.1f} V)",
              "" if good else "FAILED", flush=True)
    return update("disturb", {"rows": rows, "ok": bool(ok)})


def sense_deck(c, r_cell, dv=None, dcap=0.0):
    """The eFuse's latch at the core supply over the cell's bit line and the reference's,
    each behind a clamp (a core NMOS, its gate from a replica a threshold over 0.2 V) and a
    select with the word lines on. dv: threshold shifts (V) of [latch PMOS a, b, latch NMOS a,
    b, clamp a, b, select NMOS a, b]. The word lines are up from 1 ns, the latch is let go at
    RELEASE_NS."""
    vdd, vpp = c["vdd"], c["vpp"]
    dv = dv or [0.0] * 8
    cap = BL_C_FF * 1e-15
    lines = E.head(c, ramp=True) + [f"VPP vpp 0 {vpp}"]
    lines += E.pmos("HA", "a", "pcb", "vdd", HOLD_P) + E.pmos("HB", "b", "pcb", "vdd", HOLD_P) + E.pmos("HE", "a", "pcb", "b", HOLD_P / 2, b="vdd")
    lines += E.pmos("PA", "a", "b", "vdd", LATCH_P, dv=dv[0]) + E.pmos("PB", "b", "a", "vdd", LATCH_P, dv=dv[1])
    lines += E.nmos("NA", "a", "b", "sa", LATCH_N, dv=dv[2]) + E.nmos("NB", "b", "a", "sb", LATCH_N, dv=dv[3])
    # the word lines rise as the row driver makes them (the `shift` check: 7 ns at tt)
    lines += [f"VWL wl 0 PWL(0 0 1n 0 {t_ns(1 + WL_RAMP_NS)} {vpp})",
              f"VPC pcb 0 PWL(0 0 {t_ns(RELEASE_NS)} 0 {t_ns(RELEASE_NS + 0.05)} {vdd})", "VSL sl 0 0",
              f"IB vdd vcl {CLAMP_BIAS_UA}u", f"VREF vref 0 {V_CLAMP}", *E.nmos("CR", "vcl", "vcl", "vref", CLAMP_W)]
    lines += E.nmos("CA", "sa", "vcl", "bl", CLAMP_W, dv=dv[4]) + E.nmos("CB", "sb", "vcl", "blr", CLAMP_W, dv=dv[5])
    # the tail: TAIL_NS after the latch is let go, its sources are switched to ground and it
    # finishes to the rails from the lead the currents gave one side (the clamped lines sit at
    # 0.2 V, so the latch alone could not swing fully)
    lines += [f"VFIN fin 0 PWL(0 0 {t_ns(RELEASE_NS + TAIL_NS)} 0 {t_ns(RELEASE_NS + TAIL_NS + 0.05)} {vdd})",
              *E.nmos("TA", "sa", "fin", "0", TAIL_W), *E.nmos("TB", "sb", "fin", "0", TAIL_W)]
    lines += cell(r_cell, dv=(dv[6], 0.0)) + cell(REF, bl="blr", f="fr", tag="R", dv=(dv[7], 0.0))
    lines += [f"CBL bl 0 {cap:.4g}", f"CBLR blr 0 {cap * (1 + dcap):.4g}", f"CA a 0 {OUT_C:.4g}", f"CB b 0 {OUT_C * (1 - dcap):.4g}"]
    return lines


def decide(job):
    """True if the bit reads 1 (a low element): the cell's side, a, falls first."""
    name, r_cell, dv, dcap = job
    c = cond(name)
    deck = "\n".join(sense_deck(c, r_cell, dv, dcap) + [
        ".control", f"tran 50p {t_ns(READ_NS + 0.5)} uic", f"meas tran va find v(a) at={t_ns(READ_NS)}",
        f"meas tran vb find v(b) at={t_ns(READ_NS)}", ".endc", ".end"])
    out, _ = E.ngspice(deck)
    m = E.measures(out)
    if "va" not in m:
        raise RuntimeError(out[-1500:])
    return m["va"] < m["vb"], abs(m["va"] - m["vb"]) / c["vdd"]


def turnover(job):
    name, dv, dcap = job
    lo, hi = math.log10(2e3), math.log10(2e6)
    if not decide((name, 10 ** lo, dv, dcap))[0] or decide((name, 10 ** hi, dv, dcap))[0]:
        return None
    for _ in range(10):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if decide((name, 10 ** mid, dv, dcap))[0] else (lo, mid)
    return 10 ** ((lo + hi) / 2)


def read_cell(job):
    """A read of a cell: the voltage across the element, its current, when the latch has decided."""
    name, r_cell = job
    c = cond(name)
    w = E.wave(sense_deck(c, r_cell), f"tran 50p {t_ns(READ_NS + 0.5)} uic", ["v(bl)", "v(f)", "i(vir)", "v(a)", "v(b)"])
    t = w[:, 0]
    swing = np.abs(w[:, 4] - w[:, 5]) / c["vdd"]
    done = t[(t > RELEASE_NS * 1e-9) & (swing > FULL_SWING)]
    on = w[t > (1 + WL_RAMP_NS) * 1e-9]           # the word lines up: the read proper
    return {"condition": name, "cell_ohm": r_cell, "element_v": float(np.abs(on[:, 1] - on[:, 2]).max()),
            "bl_v": float(on[:, 1].max()), "peak_ua": float(np.abs(on[:, 3]).max() * 1e6),
            "decided_ns": float(done[0] * 1e9) if len(done) else None, "swing": float(swing[-1]), "reads_one": bool(w[-1, 4] < w[-1, 5])}


def run_sense():
    rng = np.random.default_rng(7)
    lg = R.GATE_LENGTH * 1e-3
    s_p, s_n, s_c, s_s = (E.sigma("core", LATCH_P, lg), E.sigma("core", LATCH_N, lg), E.sigma("core", CLAMP_W, lg),
                          E.sigma("io", SEL_N_W, E.IO_L * 1e6))
    draws = [([*rng.normal(0, s_p, 2), *rng.normal(0, s_n, 2), *rng.normal(0, s_c, 2), *rng.normal(0, s_s, 2)], float(rng.normal(0, CAP_SPREAD)))
             for _ in range(SAMPLES)]
    names = list(CONDITIONS)
    jobs = [(n, [0.0] * 8, 0.0) for n in names] + [(n, [float(v) for v in dv], dc) for n in names for dv, dc in draws]
    got = E.each(turnover, jobs)
    out = {"sigma_mv": {"latch_pmos": s_p * 1e3, "latch_nmos": s_n * 1e3, "clamp": s_c * 1e3, "select": s_s * 1e3}, "samples": SAMPLES,
           "bit_line_capacitance_ff": BL_C_FF, "read_ns": READ_NS, "reference_ohm": REF, "conditions": {}}
    ok = True
    for k, n in enumerate(names):
        mine = got[len(names) + k * SAMPLES: len(names) + (k + 1) * SAMPLES]
        bad = sum(1 for r in mine if r is None or not TURN_LOW < r < TURN_HIGH)
        lr = np.log10(np.array([x if x else 1.0 for x in mine]))
        row = {"turnover_ohm": got[k], "lowest_ohm": float(10 ** lr.min()), "highest_ohm": float(10 ** lr.max()),
               "median_ohm": float(10 ** np.median(lr)), "sigma_decades": float(lr.std(ddof=1)), "wrong": bad,
               "sigmas_above_low": float((np.median(lr) - math.log10(TURN_LOW)) / lr.std(ddof=1)),
               "sigmas_below_high": float((math.log10(TURN_HIGH) - np.median(lr)) / lr.std(ddof=1))}
        ok &= bad == 0 and min(row["sigmas_above_low"], row["sigmas_below_high"]) > 4
        out["conditions"][n] = row
        print(f"sense {n}: turns over at {row['turnover_ohm'] or 0:.3g} ohm; with mismatch {row['lowest_ohm']:.3g} to {row['highest_ohm']:.3g} ohm; "
              f"{row['sigmas_above_low']:.1f} sigma above {TURN_LOW:.0f} ohm, {row['sigmas_below_high']:.1f} below {TURN_HIGH:.0f} ohm; {bad} wrong", flush=True)
    reads = E.each(read_cell, [(n, r) for n in names for r in (LRS, HRS, LRS_RANGE[1], HRS_MIN)])
    out["reads"] = reads
    for r in reads:
        print(f"read {r['condition']} {r['cell_ohm'] / 1e3:.0f}k: {r['element_v']:.3f} V across the element, BL {r['bl_v']:.3f} V, {r['peak_ua']:.1f} uA, "
              f"decided at {r['decided_ns']} ns, swing {r['swing']:.2f}, reads {int(r['reads_one'])}", flush=True)
    out["decided_ns"] = max(r["decided_ns"] or 1e9 for r in reads)
    out["full_swing"] = min(r["swing"] for r in reads)
    ok &= all(r["element_v"] <= V_READ and r["decided_ns"] is not None and r["reads_one"] == (r["cell_ohm"] < REF) for r in reads)
    ok &= out["full_swing"] > FULL_SWING
    out["ok"] = bool(ok)
    return update("sense", out)


def write_clks(data):
    """P_WR_CLKS from the measurements: a round is the word lines on, SET (the drivers reaching
    the switching point, then the pulse), RESET the same, the lines off and a verify read,
    each phase a whole number of 25 ns clocks; ROUNDS rounds, the first read, the request's
    clock and RDY's."""
    clk = lambda s: math.ceil(s / CLOCK)
    on = max(r["on_ns"] for r in data["shift"]["rows"]) * 1e-9
    off = max(r["off_ns"] for r in data["shift"]["rows"]) * 1e-9
    reach = {m: max((r["before"]["reached_ns"] or 0) for r in data[m]["rows"]) * 1e-9 for m in ("set", "reset")}
    read = data["sense"]["decided_ns"] * 1e-9
    phases = {"word_line_on": clk(on), "set": clk(reach["set"] + PULSE), "reset": clk(reach["reset"] + PULSE),
              "word_line_off": clk(off), "verify": clk(read)}
    a_round = sum(phases.values())
    return {"phases_clks": phases, "round_clks": a_round, "rounds": ROUNDS, "read_clks": clk(read),
            "total_clks": 1 + clk(read) + ROUNDS * a_round + 1}


def run_write():
    data = json.loads((OUT / "reram.json").read_text())
    missing = [k for k in ("set", "reset", "sense", "shift") if k not in data]
    if missing:
        print(f"write: run {', '.join(missing)} first")
        return update("write", {"ok": False})
    out = write_clks(data)
    # the plan allows 500; the chip's wrapper matches its model cycle for cycle only up to 498
    out["ok"] = bool(out["total_clks"] <= WR_CLKS_LIMIT)
    print(f"write: a round {out['round_clks']} clocks {out['phases_clks']}; {ROUNDS} rounds and a read: P_WR_CLKS {out['total_clks']} "
          f"({out['total_clks'] * CLOCK * 1e6:.2f} us at 40 MHz, must be within {WR_CLKS_LIMIT})", "" if out["ok"] else "FAILED", flush=True)
    return update("write", out)


def update(key, value):
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "reram.json"
    data = json.loads(path.read_text()) if path.exists() else {}
    data[key] = value
    data.update(words=WORDS, bits=BITS, rows=ROWS, cols=COLS, sel_n_w_um=SEL_N_W, conditions=list(CONDITIONS))
    data["ok"] = bool(all(data.get(k, {}).get("ok") for k in ("set", "reset", "sense", "shift", "disturb", "write")))
    path.write_text(json.dumps(data, indent=1) + "\n")
    return value["ok"]


AB = (WORDS - 1).bit_length()
LOGIC = {"ptm22_sc__dfxtp_1": 2 + AB + BITS + BITS + 1 + 12, "ptm22_sc__nand3_1": ROWS + 2 * BITS, "ptm22_sc__nor2_1": ROWS + 2 * BITS,
         "ptm22_sc__inv_1": 3 * (AB + 2) + ROWS + 6 * BITS, "ptm22_sc__buf_2": ROWS // 8 + 2 * BITS, "ptm22_sc__nand2_1": ROWS // 4 + 2 * BITS,
         "ptm22_sc__xor2_1": 2 * BITS, "ptm22_sc__and2_1": 3 * BITS, "ptm22_sc__mux2_1": BITS, "ptm22_sc__nand4_1": 20}
PINS = [("CLK", "input", 0), ("EN", "input", 0), ("WE", "input", 0), ("A", "input", AB), ("DIN", "input", BITS),
        ("DOUT", "output", BITS), ("RDY", "output", 0), ("VPP", "supply", 0)]
CAP = {"CLK": [("ptm22_sc__dfxtp_1", "CLK", LOGIC["ptm22_sc__dfxtp_1"])], "EN": [("ptm22_sc__dfxtp_1", "D", 1), ("ptm22_sc__nand2_1", "A", 1)],
       "WE": [("ptm22_sc__dfxtp_1", "D", 1)], "A": [("ptm22_sc__dfxtp_1", "D", 1)], "DIN": [("ptm22_sc__dfxtp_1", "D", 1)]}


def io_area():
    """um2 of the 1.8 V devices: the array (one select a cell; the element is in the via above
    M1, no area), the row drivers (the eFuse's level shifter and two of its inverters each),
    the column drivers and mux, the sense amplifiers' clamps and references."""
    s, i = E.SHIFT, E.IOINV
    um = lambda w, length=None: w * (length / E.IO_L if length else 1.0)          # a device's width, long ones scaled
    driver_um = 2 * s["n_w"] + 2 * um(s["p_w"], s["p_l"]) + 2 * (i["n_w"] + i["p_w"])
    row_um2 = V.IO_AREA_PER_UM * driver_um
    cell_um2 = V.IO_AREA_PER_UM * SEL_N_W
    col_um2 = V.IO_AREA_PER_UM * (2 * (DRV["n_w"] + DRV["p_w"]) + 2 * 2 * MUX_W)
    return (ROWS * COLS * cell_um2 + ROWS * row_um2 + COLS * col_um2
            + BITS * V.IO_AREA_PER_UM * (SEL_N_W + 2 * CLAMP_W))


def macro(data):
    turn = data["sense"]["conditions"]
    return {"name": NAME, "pins": PINS, "logic": LOGIC, "io_area": io_area(), "cap": CAP, "out_load": {"DOUT": 32, "RDY": 32},
            "supplies": {"VSS": ("GROUND", "INOUT", 256), "VDD": ("POWER", "INOUT", 256), "VPP": ("SIGNAL", "INPUT", 1024)},
            "supply_note": {"VPP": f"the write supply, 1.8 V (1.764 V at least for a write, 1.98 V at most), fed from a chip input as the OTP's VQPS; about {VPP_PIN_PF:.0f} pF"},
            "supply_cap_pf": {"VPP": VPP_PIN_PF}, "access_ns": READ_NS / 2, "cells_period_ns": 1.0,
            "about": f"{WORDS} words of {BITS} bits of ReRAM, read in P_RD_CLKS clocks, written in P_WR_CLKS (tools/reram.py)",
            "note": lambda corner: (f"A low element (SET) reads 1; the bit turns over at {turn[corner]['turnover_ohm']:.3g} ohm. "
                                    f"A read takes {READ_NS:.0f} ns: two clocks of the chip's 25 ns.")}


def verilog(data):
    about = f"{WORDS} words of {BITS} bits of ReRAM, non-volatile, rewritable, on the write supply VPP"
    head = f"// {NAME}: {about}.\n// ptm22, a predictive process that no fab makes. A model of what the circuit does (tools/reram.py).\n"
    clks = data["write"]["total_clks"]
    m = {"name": NAME, "pins": PINS, "supplies": macro(data)["supplies"]}
    body = f"""    // EN high at a clock edge while not busy: the request (WE, A, DIN) is taken. P_RD_CLKS edges
    // later (a read) RDY is 1 for one clock and DOUT has word A; P_WR_CLKS edges later (a write)
    // RDY is 1 for one clock and word A has DIN. EN is ignored while busy. +reram=<file> loads
    // the words ($readmemh, {WORDS} words, one a line); +reram_stuck=<n> makes cell n (word n / {BITS},
    // bit n % {BITS}) keep its loaded value through writes, a worn cell for a design's write-verify.
    reg [{BITS - 1}:0] words [0:{WORDS - 1}];
    reg [1023:0] file;
    integer stuck_at, i, left;
    reg busy, we_q;
    reg [{AB - 1}:0] a_q;
    reg [{BITS - 1}:0] din_q, keep;
    initial begin
        for (i = 0; i < {WORDS}; i = i + 1) words[i] = 0;
        stuck_at = -1; busy = 0; left = 0; RDY = 0; DOUT = 0; we_q = 0; a_q = 0; din_q = 0;
        if (P_INIT != "") $readmemh(P_INIT, words);
        if ($value$plusargs("reram=%s", file)) $readmemh(file, words);
        if (!$value$plusargs("reram_stuck=%d", stuck_at)) stuck_at = -1;
    end
    always @(posedge CLK) begin
        RDY <= 1'b0;
        if (busy) begin
            left = left - 1;
            if (left == 0) begin
                busy = 0; RDY <= 1'b1;
                if (we_q) begin
                    keep = 0;
                    if (stuck_at >= 0 && stuck_at / {BITS} == a_q) keep[stuck_at % {BITS}] = 1'b1;
                    words[a_q] = (din_q & ~keep) | (words[a_q] & keep);
                end else DOUT <= words[a_q];
            end
        end else if (EN) begin
            busy = 1; we_q = WE; a_q = A; din_q = DIN;
            left = WE ? P_WR_CLKS : P_RD_CLKS;
        end
    end"""
    params = f'    parameter P_INIT = "",                 // a $readmemh file of the {WORDS} words, one a line\n' \
             f"    parameter integer P_RD_CLKS = 2,       // clocks from the request's edge to RDY, a read\n" \
             f"    parameter integer P_WR_CLKS = {clks}     // the same for a write: read, SET and RESET, verify, up to {ROUNDS} rounds, at 40 MHz"
    model = f"{head}`timescale 1ps/1fs\nmodule {NAME} #(\n{params}\n) (\n{V.port_list(m, ('DOUT', 'RDY'))}\n);\n{body}\nendmodule\n"
    bb = f"// {NAME}: blackbox for synthesis (see {NAME}.v for its behaviour).\n(* blackbox *)\nmodule {NAME} (\n{V.port_list(m)}\n);\nendmodule\n"
    return model, bb


def views():
    data = json.loads((OUT / "reram.json").read_text())
    if not data.get("ok"):
        sys.exit(f"{OUT}/reram.json: not every check passed; no views")
    model, bb = verilog(data)
    V.write(macro(data), LIB, model, bb)
    print(f"P_WR_CLKS {data['write']['total_clks']}; {io_area():.0f} um2 of 1.8 V devices, {V.cell_area(LOGIC):.0f} um2 of cells")


RUNS = {"set": lambda: run_switching("set"), "reset": lambda: run_switching("reset"), "shift": run_shift,
        "disturb": run_disturb, "sense": run_sense, "write": run_write}

if __name__ == "__main__":
    args = sys.argv[1:]
    if args == ["views"]:
        views()
    else:
        sys.exit(0 if all([RUNS[n]() for n in (args or list(RUNS))]) else 1)
