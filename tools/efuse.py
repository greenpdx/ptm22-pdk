"""ptm22's fuse macro, ptm22_efuse_128: 128 electrical fuses, read one bit at a
time, programmed one bit at a time from the fuse supply VQPS. The circuits
are simulated in ngspice; the macro is an abstract made from the numbers (no
layout stands behind it), as sub10's 7 nm fuse macro, whose circuit this is.
Run where ngspice, numpy and KLayout's Python module are:

    python3 tools/efuse.py [program] [sense] [shift] [grounded]   -> build/efuse/efuse.json
    python3 tools/efuse.py views                                    -> libs.ref/ptm22_macros/

The fuse is an M1 neck between the cell's node F and ground: 32 nm wide (M1's
least), 60 nm thick, 0.75 ohm a square, 133 squares long: 100 ohm whole. It is
taken as blown at 10 kohm or more; 2 kohm is a weakly blown one, which must
still read 1. It blows at a current density of 3e8 A/cm2 (the 7 nm macro's
assumption): 5.8 mA through the neck.

PTM 22 nm has no thick-oxide transistor. The parts that see the fuse supply
(1.8 V) are PTM's 22 nm low-power devices (ptm22_nfet_lp, ptm22_pfet_lp) drawn
150 nm long: a stand-in for a thick-oxide device, whose model card has not
been fitted at 1.8 V. These numbers show the circuit works with devices of
about that strength; a real process's thick-oxide devices would replace them.

The bit cell. A PMOS from VQPS to F programs the fuse; only with VQPS at 1.8 V
can a current that matters reach it. A read reaches F through an NMOS, the
cell's select: when the fuse opens during programming, F rises to VQPS, and
this transistor keeps the core side under the core supply less a threshold.
No core transistor sees the fuse supply.

Programming. The cell's PMOS is switched from the core's logic through a
level shifter on VQPS (two NMOS pulling against a weak crossed PMOS pair).
With VQPS at ground nothing can turn it on.

Reading. A latch of two crossed inverters at the core supply, whose NMOS
sources go down two lines: the fuses' (the selects of 16 cells on it; 8 such
lines, each with its latch, and a mux of the 8 latches) and the reference's (1 kohm of the same metal behind the same select). The latch's
outputs are held high while the selected fuse and the reference take a
current, then let go: the side over less resistance falls first. A whole
fuse reads 0, a blown one (even at 2 kohm) 1.

Checks, each at tt, ss, ff and ss at -40 C:
  program   a whole fuse's current against the blow current (1.2 times at
            least); the core side's voltage with F at VQPS
  sense     the resistance at which the bit turns over, for SAMPLES sense
            amplifiers with threshold and capacitance mismatch: between
            100 ohm and 2 kohm with 4 sigma to spare each way, every one;
            and a read's current through a whole fuse: its heat, and what is
            left when the read ends (under 1 % of the blow current)
  shift     the level shifter turns the programming PMOS on and off, each
            within 200 ns (a programming pulse is 5 us)
  grounded  VQPS at ground, every input: the fuse's current
"""
import json
import math
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import rules as R  # noqa: E402

OUT = ROOT / "build" / "efuse"
LIB = ROOT / "libs.ref" / "ptm22_macros"
NAME = "ptm22_efuse_128"
BITS = 128
JOBS = int(__import__("os").environ.get("EFUSE_JOBS", 16))

# the fuse (M1) and its limits
M1_W, M1_T, M1_RSQ = 32e-9, 60e-9, 0.75          # m, m, ohm a square (RULES.md)
RHO = M1_RSQ * M1_T                                # ohm m
NECK_SQUARES = 133
BLOW_DENSITY = 3e8                                 # A/cm2
PROGRAM_MARGIN = 1.2
BLOWN, WEAK, REFERENCE = 10e3, 2e3, 1e3            # ohm
REFERENCE_W = 3 * 32e-9
HEAT_CAPACITY = 3.45e6                             # J/(m3 K), copper
READ_WARMING_LIMIT = 50                            # K
PROGRAM_PULSE = 5e-6                               # s

# devices: core ones are PTM 22 nm HP at 22 nm; the fuse supply's are PTM 22 nm LP at 150 nm
IO_L = 150e-9
PROGRAM_W = 160.0        # um, the programming PMOS: 1.2 x the blow current at ss, 100 C
CASCODE_W = 32.0         # um, the cell's select: at ss, 100 C its gate sees only 0.72 V
LATCH_N, LATCH_P, HOLD_P = 0.6, 0.3, 1.2          # um
SHIFT = {"n_w": 8.0, "p_w": 0.2, "p_l": 1000e-9}
IOINV = {"n_w": 2.0, "p_w": 4.0}
AVT = {"core": 1.5, "io": 3.0}                     # mV um, threshold mismatch
SAMPLES = 48
LINE = 16                 # fuses on one sense line; 8 lines, each with its own sense amplifier
CAP_SPREAD = 0.02                                   # the two lines' capacitance mismatch, one sigma
DRAIN_C_PER_UM = 0.6e-15                            # F/um of a select's width on the line
CELL_PITCH = 2.0                                    # um along the sense line
M1_C_PER_UM = 0.2e-15
OUT_C = 1e-15

T = 4.0                  # the benches' times against the 7 nm macro's (ps -> this many times longer)
READ_NS = 790 * T / 1000  # SENSE's clock edge to BIT decided: within one 5 ns clock (RV_FUSE_CTRL reads a fuse a clock)
SETTLE = 200e-12 * T

CONDITIONS = {"tt": ("tt", None), "ss": ("ss", None), "ff": ("ff", None), "ss_n40c": ("ss", -40)}
VQPS = {"tt": 1.8, "ss": 1.62, "ff": 1.98}
CORNERS = ("tt", "ss", "ff")
TAG = {"tt": "tt_0p80v_25c", "ss": "ss_0p72v_100c", "ff": "ff_0p88v_m40c"}


def cond(name):
    corner, temp = CONDITIONS[name]
    c = R.CORNERS[corner]
    return {"name": name, "corner": corner, "vdd": c["vdd"], "temp": c["temp"] if temp is None else temp,
            "vqps": VQPS[corner]}


def geometry():
    neck_area = M1_W * M1_T * 1e4                   # cm2
    return {"sheet_ohm": M1_RSQ, "intact_ohm": M1_RSQ * NECK_SQUARES, "neck_length_um": NECK_SQUARES * M1_W * 1e6,
            "neck_area_cm2": neck_area, "blow_current_a": BLOW_DENSITY * neck_area,
            "reference_length_um": REFERENCE / M1_RSQ * REFERENCE_W * 1e6}


# ---------------------------------------------------------------- ngspice


def ngspice(deck, files=()):
    with tempfile.TemporaryDirectory(prefix="efuse_") as tmp:
        tmp = Path(tmp)
        (tmp / "deck.sp").write_text(deck.replace("@DIR@", str(tmp)))
        done = subprocess.run(["ngspice", "-b", str(tmp / "deck.sp")], capture_output=True, text=True,
                              env={"OMP_NUM_THREADS": "1", "PATH": "/usr/bin:/bin"}, timeout=900)
        out = done.stdout + done.stderr
        data = {}
        for f in files:
            p = tmp / f
            if p.exists():
                import numpy as np
                data[f] = np.loadtxt(p)
        return out, data


def measures(out):
    return {m.group(1).lower(): float(m.group(2)) for m in re.finditer(r"^(\w+)\s+=\s+([-+0-9.eE]+)", out, re.M)}


def head(c, ramp=False):
    vdd = c["vdd"]
    return [f"* efuse, {c['name']}", f".lib {ROOT}/libs.tech/ngspice/ptm22.lib {c['corner']}", f".temp {c['temp']}",
            f"VDD vdd 0 PWL(0 0 {100 * T}p {vdd})" if ramp else f"VDD vdd 0 {vdd}"]


def nmos(n, d, g, s, w, dv=0.0, io=False):
    model, l = ("ptm22_nfet_lp", IO_L) if io else ("ptm22_nfet", R.GATE_LENGTH * 1e-9)
    gate = g if dv == 0 else f"{g}_{n}"
    extra = [] if dv == 0 else [f"V{n} {gate} {g} {dv}"]
    return extra + [f"M{n} {d} {gate} {s} 0 {model} w={w}u l={l}"]


def pmos(n, d, g, s, w, b=None, dv=0.0, io=False, l=None):
    model = "ptm22_pfet_lp" if io else "ptm22_pfet"
    l = l or (IO_L if io else R.GATE_LENGTH * 1e-9)
    gate = g if dv == 0 else f"{g}_{n}"
    extra = [] if dv == 0 else [f"V{n} {gate} {g} {-dv}"]
    return extra + [f"M{n} {d} {gate} {s} {b or s} {model} w={w}u l={l}"]


def sigma(kind, w_um, l_um):
    return AVT[kind] * 1e-3 / math.sqrt(w_um * l_um)


def bus_capacitance():
    return (LINE - 1) * DRAIN_C_PER_UM * CASCODE_W + LINE * CELL_PITCH * M1_C_PER_UM


def each(fn, jobs):
    with ThreadPoolExecutor(JOBS) as pool:
        return list(pool.map(fn, jobs))


# ---------------------------------------------------------------- the sense amplifier


def sense_deck(c, r_fuse, dv=None, dcap=0.0, sel=True):
    """dv: threshold shifts (V) of [latch PMOS a, b, latch NMOS a, b, select a, b]. Select rises
    at 225 ps x T, the latch is let go at 400 ps x T."""
    vdd = c["vdd"]
    dv = dv or [0.0] * 6
    cap = bus_capacitance()
    t = lambda ps: f"{ps * T:g}p"
    lines = head(c, ramp=True)
    lines += pmos("HA", "a", "pcb", "vdd", HOLD_P) + pmos("HB", "b", "pcb", "vdd", HOLD_P) + pmos("HE", "a", "pcb", "b", HOLD_P / 2, b="vdd")
    lines += pmos("PA", "a", "b", "vdd", LATCH_P, dv=dv[0]) + pmos("PB", "b", "a", "vdd", LATCH_P, dv=dv[1])
    lines += nmos("NA", "a", "b", "sa", LATCH_N, dv=dv[2]) + nmos("NB", "b", "a", "sb", LATCH_N, dv=dv[3])
    lines += [f"VSEL sel 0 PWL(0 0 {t(220)} 0 {t(225)} {vdd if sel else 0})", f"VPC pcb 0 PWL(0 0 {t(400)} 0 {t(405)} {vdd})"]
    lines += nmos("CA", "sa", "sel", "f", CASCODE_W, dv=dv[4], io=True) + nmos("CB", "sb", "sel", "fr", CASCODE_W, dv=dv[5], io=True)
    lines += ["VIF f fx 0", f"RF fx 0 {r_fuse}", f"RR fr 0 {REFERENCE}", f"CSA sa 0 {cap:.4g}", f"CSB sb 0 {cap * (1 + dcap):.4g}",
              f"CA a 0 {OUT_C:.4g}", f"CB b 0 {OUT_C * (1 - dcap):.4g}"]
    return lines


def decide(job):
    """True if the bit reads 1 (blown): the fuse's side, a, stays high."""
    name, r_fuse, dv, dcap = job
    c = cond(name)
    deck = "\n".join(sense_deck(c, r_fuse, dv, dcap) + [
        ".control", f"tran {0.2 * T}p {800 * T}p uic", f"meas tran va find v(a) at={790 * T}p",
        f"meas tran vb find v(b) at={790 * T}p", ".endc", ".end"])
    out, _ = ngspice(deck)
    m = measures(out)
    if "va" not in m:
        raise RuntimeError(out[-1500:])
    return m["va"] > m["vb"], abs(m["va"] - m["vb"]) / c["vdd"]


def turnover(job):
    name, dv, dcap = job
    lo, hi = math.log10(20), math.log10(20000)
    if decide((name, 10 ** lo, dv, dcap))[0] or not decide((name, 10 ** hi, dv, dcap))[0]:
        return None
    for _ in range(9):
        mid = (lo + hi) / 2
        lo, hi = (lo, mid) if decide((name, 10 ** mid, dv, dcap))[0] else (mid, hi)
    return 10 ** ((lo + hi) / 2)


def wave(lines, tran, signals):
    deck = "\n".join(lines + [".control", f"save {' '.join(signals)}", tran, "set wr_singlescale",
                              f"wrdata @DIR@/w.txt {' '.join(signals)}", ".endc", ".end"])
    out, data = ngspice(deck, ["w.txt"])
    if "w.txt" not in data:
        raise RuntimeError(out[-2000:])
    return data["w.txt"]


def read_current(name):
    import numpy as np
    c, g = cond(name), geometry()
    w = wave(sense_deck(c, g["intact_ohm"]), f"tran {0.1 * T}p {800 * T}p uic", ["i(vif)", "v(a)", "v(b)"])
    w = w[w[:, 0] > SETTLE]
    t, i = w[:, 0], np.abs(w[:, 1])
    i2t = float(np.trapezoid(i ** 2, t))
    peak = float(i.max())
    warming = i2t * RHO / ((g["neck_area_cm2"] * 1e-4) ** 2 * HEAT_CAPACITY)
    return {"condition": name, "peak_ua": peak * 1e6, "peak_of_blow_current": peak / g["blow_current_a"],
            "charge_fc": float(np.trapezoid(i, t) * 1e15), "after_ua": float(i[-1] * 1e6), "warming_k": warming,
            "heat_of_a_program_pulse": i2t / (g["blow_current_a"] ** 2 * PROGRAM_PULSE)}


def run_sense():
    import numpy as np
    g = geometry()
    rng = np.random.default_rng(7)
    lg = R.GATE_LENGTH * 1e-3
    s_p, s_n, s_c = sigma("core", LATCH_P, lg), sigma("core", LATCH_N, lg), sigma("io", CASCODE_W, IO_L * 1e6)
    draws = [([*rng.normal(0, s_p, 2), *rng.normal(0, s_n, 2), *rng.normal(0, s_c, 2)], float(rng.normal(0, CAP_SPREAD)))
             for _ in range(SAMPLES)]
    names = list(CONDITIONS)
    jobs = [(n, [0.0] * 6, 0.0) for n in names] + [(n, [float(v) for v in dv], dc) for n in names for dv, dc in draws]
    got = each(turnover, jobs)
    out = {"sigma_mv": {"latch_pmos": s_p * 1e3, "latch_nmos": s_n * 1e3, "select": s_c * 1e3}, "samples": SAMPLES,
           "bus_capacitance_ff": bus_capacitance() * 1e15, "conditions": {}}
    ok = True
    for k, n in enumerate(names):
        mine = got[len(names) + k * SAMPLES: len(names) + (k + 1) * SAMPLES]
        bad = sum(1 for r in mine if r is None or not g["intact_ohm"] < r < WEAK)
        r = np.array([x if x else 0.0 for x in mine])
        row = {"turnover_ohm": got[k], "lowest_ohm": float(r.min()), "highest_ohm": float(r.max()),
               "median_ohm": float(np.median(r)), "sigma_ohm": float(r.std(ddof=1)), "wrong": bad,
               "sigmas_above_intact": float((np.median(r) - g["intact_ohm"]) / r.std(ddof=1)),
               "sigmas_below_weak": float((WEAK - np.median(r)) / r.std(ddof=1))}
        ok &= bad == 0 and min(row["sigmas_above_intact"], row["sigmas_below_weak"]) > 4
        out["conditions"][n] = row
        print(f"sense {n}: turns over at {row['turnover_ohm'] or 0:.0f} ohm; with mismatch {row['lowest_ohm']:.0f} to "
              f"{row['highest_ohm']:.0f} ohm; {row['sigmas_above_intact']:.1f} sigma above a whole fuse, "
              f"{row['sigmas_below_weak']:.1f} below a weak one; {bad} wrong", flush=True)
    out["read"] = each(read_current, names)
    for r in out["read"]:
        print(f"read {r['condition']}: peak {r['peak_ua']:.0f} uA ({100 * r['peak_of_blow_current']:.1f} % of the blow current), "
              f"{r['charge_fc']:.1f} fC, warms the neck {r['warming_k']:.1f} K at most, {r['after_ua']:.2f} uA after", flush=True)
    # what is left at the end of the read: under 1 % of the blow current (at ss, 100 C the latch is
    # still finishing when the 3.2 ns window closes: 19 uA, no warming to speak of)
    ok &= all(r["heat_of_a_program_pulse"] < 1e-3 and r["after_ua"] < 0.01 * g["blow_current_a"] * 1e6
              and r["warming_k"] < READ_WARMING_LIMIT for r in out["read"])
    full = [decide((n, r, None, 0.0)) for n in names for r in (g["intact_ohm"], WEAK, BLOWN)]
    out["full_swing"] = min(d for _, d in full)
    ok &= out["full_swing"] > 0.85
    out["ok"] = bool(ok)
    return update("sense", out)


# ---------------------------------------------------------------- programming


def shifter():
    s, i = SHIFT, IOINV
    return "\n".join([".subckt SHIFT in inb out outb vq"] + nmos("1", "outb", "in", "0", s["n_w"], io=True)
                     + nmos("2", "out", "inb", "0", s["n_w"], io=True)
                     + pmos("3", "outb", "out", "vq", s["p_w"], io=True, l=s["p_l"])
                     + pmos("4", "out", "outb", "vq", s["p_w"], io=True, l=s["p_l"]) + [".ends",
                     ".subckt IOINV a y vq"] + pmos("P", "y", "a", "vq", i["p_w"], io=True) + nmos("N", "y", "a", "0", i["n_w"], io=True)
                     + [".ends", ".subckt INV a y vdd"] + pmos("P", "y", "a", "vdd", R.WP / 1000) + nmos("N", "y", "a", "0", R.WN / 1000)
                     + [".ends"])


def program(name):
    c, g = cond(name), geometry()
    out = {"condition": name, "vqps": c["vqps"], "temp": c["temp"]}
    for key, r in (("intact", g["intact_ohm"]), ("blown", BLOWN)):
        lines = head(c) + [f"VQ vqps 0 PWL(0 0 1n {c['vqps']})", "VPG pgb 0 0", "RCA ca 0 1e9",
                           *pmos("PG", "f", "pgb", "vqps", PROGRAM_W, io=True), "VIF f fx 0", f"RF fx 0 {r}",
                           *nmos("CA", "ca", "vdd", "f", CASCODE_W, io=True)]
        out_, _ = ngspice("\n".join(lines + [".control", "tran 10p 20n uic", "meas tran ifuse find i(vif) at=19n",
                                             "meas tran vf find v(f) at=19n", "meas tran vca find v(ca) at=19n", ".endc", ".end"]))
        m = measures(out_)
        out[key] = {"current_ma": m["ifuse"] * 1e3, "f_v": m["vf"], "core_side_v": m["vca"]}
    out["of_blow_current"] = out["intact"]["current_ma"] * 1e-3 / g["blow_current_a"]
    out["core_side_limit_v"] = c["vdd"] * 1.1
    return out


def run_program():
    g = geometry()
    rows = each(program, list(CONDITIONS))
    ok = True
    for r in rows:
        good = r["of_blow_current"] >= PROGRAM_MARGIN and r["blown"]["core_side_v"] < r["core_side_limit_v"]
        ok &= good
        print(f"program {r['condition']}: {r['intact']['current_ma']:.2f} mA at {r['vqps']} V = {r['of_blow_current']:.2f} x the blow "
              f"current; core side {r['blown']['core_side_v']:.3f} V with the fuse open (F at {r['blown']['f_v']:.2f} V)",
              "" if good else "FAILED", flush=True)
    return update("program", {"geometry": g, "rows": rows, "program_w_um": PROGRAM_W, "ok": bool(ok)})


def shift(name):
    c = cond(name)
    vdd, vq = c["vdd"], c["vqps"]
    lines = head(c) + [shifter(), f"VQ vqps 0 {vq}", f"VIN in0 0 PWL(0 0 2n 0 2.01n {vdd} 202n {vdd} 202.01n 0)",
                       "X0 in0 inb vdd INV", "X1 inb in vdd INV", "XS in inb o ob vqps SHIFT",
                       "XB1 o b1 vqps IOINV", "XB2 b1 pg vqps IOINV", "XB3 pg pgb vqps IOINV"]
    for k in range(2):
        lines += pmos(f"L{k}", f"fl{k}", "pgb", "vqps", PROGRAM_W, io=True)
    lines += ["RL0 fl0 0 100", "RL1 fl1 0 1e6"]
    w = wave(lines, "tran 20p 222n", ["v(pgb)", "v(o)", "i(vq)"])
    t, pgb = w[:, 0], w[:, 1]
    fall = t[(t > 2e-9) & (pgb < 0.1 * vq)]
    rise = t[(t > 202e-9) & (pgb > 0.9 * vq)]
    return {"condition": name, "vdd": vdd, "vqps": vq, "temp": c["temp"],
            "on_ns": float(fall[0] * 1e9 - 2) if len(fall) else None, "off_ns": float(rise[0] * 1e9 - 202) if len(rise) else None,
            "idle_high_v": float(pgb[t < 2e-9][-1]), "idle_current_ua": float(-w[t < 2e-9, 3][-1] * 1e6)}


def run_shift():
    rows = each(shift, list(CONDITIONS))
    ok = True
    for r in rows:
        good = r["on_ns"] is not None and r["off_ns"] is not None and r["idle_high_v"] > 0.98 * r["vqps"]
        ok &= good
        print(f"shifter {r['condition']}: on in {r['on_ns']} ns, off in {r['off_ns']} ns, idle {r['idle_high_v']:.3f} V",
              "" if good else "FAILED", flush=True)
    return update("shift", {"sizes": SHIFT, "rows": rows, "ok": bool(ok)})


def grounded(job):
    import numpy as np
    name, prog, sel = job
    c = cond(name)
    g = geometry()
    lines = [x for x in sense_deck(c, g["intact_ohm"], sel=bool(sel)) if not x.startswith(("VIF", "RF "))]
    lines += [shifter(), "VQ vqps 0 0", f"VIN in 0 {c['vdd'] * prog}", "X9 in inb vdd INV", "XS in inb o ob vqps SHIFT",
              "XB1 o b1 vqps IOINV", "XB2 b1 pg vqps IOINV", "XB3 pg pgb vqps IOINV",
              *pmos("PG", "f", "pgb", "vqps", PROGRAM_W, io=True), "VIF f fx 0", f"RF fx 0 {g['intact_ohm']}"]
    w = wave(lines, f"tran {0.2 * T}p {2 * T}n uic", ["i(vif)", "i(vq)"])
    w = w[w[:, 0] > SETTLE]
    return {"condition": name, "prog": prog, "select": sel, "peak_fuse_ua": float(np.abs(w[:, 1]).max() * 1e6),
            "end_fuse_ua": float(abs(w[-1, 1]) * 1e6), "peak_from_vqps_ua": float(np.abs(w[:, 2]).max() * 1e6)}


def run_grounded():
    rows = each(grounded, [(n, p, s) for n in CONDITIONS for p in (0, 1) for s in (0, 1)])
    worst = max(r["peak_fuse_ua"] for r in rows)
    idle = max(r["peak_fuse_ua"] for r in rows if not r["select"])
    reads = {r["condition"]: r["peak_fuse_ua"] for r in rows if r["select"] and not r["prog"]}
    same = all(abs(r["peak_fuse_ua"] - reads[r["condition"]]) < 0.02 * reads[r["condition"]] for r in rows if r["select"])
    out = {"rows": rows, "largest_fuse_current_ua": worst, "largest_without_a_read_ua": idle,
           "of_blow_current": worst * 1e-6 / geometry()["blow_current_a"], "ok": bool(idle < 1.0 and same)}
    print(f"VQPS grounded: fuse current at most {worst:.1f} uA (a read's), {idle:.3f} uA without a read",
          "OK" if out["ok"] else "FAILED", flush=True)
    return update("grounded", out)


def update(key, value):
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "efuse.json"
    data = json.loads(path.read_text()) if path.exists() else {}
    data[key] = value
    data.update(bits=BITS, program_w_um=PROGRAM_W, cascode_w_um=CASCODE_W, conditions=list(CONDITIONS))
    data["ok"] = bool(all(data.get(k, {}).get("ok") for k in ("program", "sense", "shift", "grounded")))
    path.write_text(json.dumps(data, indent=1) + "\n")
    return value["ok"]


# ---------------------------------------------------------------- views

SITE_W, SITE_H = 64, 704             # nm
M2_PITCH, M2_W, PIN_LEN, PIN_EVERY = 64, 32, 200, 4
M5_OFF, M5_PITCH = 64, 128
FILL = 0.7
IO_AREA_PER_UM = 0.6                 # um2 a um of width of a 150 nm device, with its contacts, at half fill
LOGIC = {"ptm22_sc__dfxtp_1": 11, "ptm22_sc__nand3_1": BITS, "ptm22_sc__nor2_1": BITS, "ptm22_sc__inv_1": 3 * 7 + BITS,
         "ptm22_sc__buf_2": 8, "ptm22_sc__nand2_1": 8, "ptm22_sc__mux4_1": 3}
PINS = [("CLK", "input", 0), ("ADDR", "input", 7), ("SENSE", "input", 0), ("PROG", "input", 0), ("BIT", "output", 0),
        ("VQPS", "supply", 0)]
CAP = {"CLK": [("ptm22_sc__dfxtp_1", "CLK", 11)], "ADDR": [("ptm22_sc__dfxtp_1", "D", 1)],
       "SENSE": [("ptm22_sc__dfxtp_1", "D", 1)], "PROG": [("ptm22_sc__dfxtp_1", "D", 1)]}


def groups(text, kind):
    """(argument, body) of each `kind (arg) { ... }` at any depth."""
    out = []
    for m in re.finditer(r"\b%s\s*\(\s*\"?([^)\"]*)\"?\s*\)\s*\{" % kind, text):
        depth, i = 1, m.end()
        while depth:
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            i += 1
        out.append((m.group(1), text[m.end():i - 1]))
    return out


def cells_lib(corner):
    text = (ROOT / "libs.ref" / "ptm22_sc" / "lib" / f"ptm22_sc__{TAG[corner]}.lib").read_text()
    cells = {}
    for name, body in groups(text, "cell"):
        if name not in set(LOGIC) | {"ptm22_sc__inv_1"}:
            continue
        leak = re.search(r"cell_leakage_power\s*:\s*([-0-9.eE+]+)", body)
        caps = {p: float(c.group(1)) for p, pb in groups(body, "pin") if (c := re.search(r"\bcapacitance\s*:\s*([-0-9.eE+]+)", pb))}
        cells[name] = {"leakage": float(leak.group(1)) if leak else 0.0, "cap": caps, "body": body}
    # BIT is the output flop's Q: its delay and transition are read at BIT's own max_capacitance
    # (and the worst input slew), not at the flop's heaviest table load (0.032 pF gave a 0.56 ns
    # transition at ss, far over the 0.2 ns limit, for a pin that may only carry 0.0064 pF)
    bit_load = 32 * cells["ptm22_sc__inv_1"]["cap"]["A"]
    num = r"[-0-9.]+(?:e[-+]?\d+)?"

    def at_load(vb, vals):
        idx = re.search(r"index_1\s*\((.*?)\)\s*;", vb, re.S)
        loads = [float(v) for v in re.findall(num, idx.group(1))] if idx else []
        if not loads or len(vals) % len(loads):
            return max(vals)
        n = len(vals) // len(loads)
        rows = [max(vals[i * n:(i + 1) * n]) for i in range(len(loads))]
        if bit_load <= loads[0]:
            return rows[0]
        for i in range(1, len(loads)):
            if bit_load <= loads[i]:
                f = (bit_load - loads[i - 1]) / (loads[i] - loads[i - 1])
                return rows[i - 1] + f * (rows[i] - rows[i - 1])
        return rows[-1]

    t = {}
    for _, pb in groups(cells["ptm22_sc__dfxtp_1"]["body"], "pin"):
        for _, tb in groups(pb, "timing"):
            kind = re.search(r"timing_type\s*:\s*\"?(\w+)", tb)
            kind = kind.group(1) if kind else "delay"
            for table in ("rise_constraint", "fall_constraint", "cell_rise", "cell_fall", "rise_transition", "fall_transition"):
                for _, vb in groups(tb, table):
                    vals = [float(v) for v in re.findall(num, " ".join(re.findall(r"values\s*\((.*?)\)\s*;", vb, re.S)))]
                    key = kind if "constraint" in table else ("transition" if "transition" in table else "delay")
                    if vals:
                        v = max(vals) if "constraint" in table else at_load(vb, vals)
                        t[key] = max(t.get(key, -1.0), v)
    units = re.search(r"leakage_power_unit\s*:\s*\"1(\w+)\"", text)
    return cells, {"setup": t["setup_rising"], "hold": t["hold_rising"], "delay": t["delay"], "transition": t["transition"]}, \
        (units.group(1) if units else "nW")


def cell_area():
    text = (ROOT / "libs.ref" / "ptm22_sc" / "lef" / "ptm22_sc.lef").read_text()
    a = 0.0
    for c, k in LOGIC.items():
        s = re.search(r"MACRO\s+%s\b.*?SIZE\s+([\d.]+)\s+BY\s+([\d.]+)" % c, text, re.S)
        a += float(s.group(1)) * float(s.group(2)) * k
    return a


def area():
    s = SHIFT
    per_bit = IO_AREA_PER_UM * (PROGRAM_W + CASCODE_W + 2 * s["n_w"] + 2 * s["p_w"] * s["p_l"] / IO_L
                                + 3 * (IOINV["n_w"] + IOINV["p_w"]))
    return cell_area() + BITS * per_bit + BITS // LINE * IO_AREA_PER_UM * 2 * CASCODE_W, per_bit


def size():
    a = area()[0] / FILL * 1e6                       # nm2
    h = max(16, round(math.sqrt(a) / SITE_H)) * SITE_H
    pins = sum(max(1, w) for _, kind, w in PINS if kind == "input")
    w = max(math.ceil(a / h / (2 * SITE_W)) * 2, PIN_EVERY * (pins + 2)) * SITE_W
    return w, h


def geometry_views():
    w, h = size()
    pins, at = {}, {"input": 0, "output": 0}
    for n, kind, width in PINS:
        if kind == "supply":
            continue
        for i in (range(width) if width else [None]):
            at[kind] += 1
            x = M2_PITCH * PIN_EVERY * at[kind]
            y0, y1 = (0, PIN_LEN) if kind == "input" else (h - PIN_LEN, h)
            pins[n if i is None else f"{n}[{i}]"] = ("M2", [x - M2_W // 2, y0, x + M2_W // 2, y1], kind)
    track = lambda y: M5_OFF + round((y - M5_OFF) / M5_PITCH) * M5_PITCH
    line = lambda y, wide: [M5_PITCH, track(y) - wide // 2, w - M5_PITCH, track(y) + wide // 2]
    supplies = {"VSS": line(SITE_H, 256), "VDD": line(h - SITE_H, 256), "VQPS": line(h / 2, 1024)}
    return (w, h), pins, supplies


def um(nm):
    return f"{nm / 1000:.4f}".rstrip("0").rstrip(".")


def lef():
    (w, h), pins, supplies = geometry_views()
    out = ["VERSION 5.8 ;", 'BUSBITCHARS "[]" ;', 'DIVIDERCHAR "/" ;', "", f"MACRO {NAME}", "  CLASS BLOCK ;",
           f"  FOREIGN {NAME} 0 0 ;", "  ORIGIN 0 0 ;", f"  SIZE {um(w)} BY {um(h)} ;", "  SYMMETRY X Y ;"]

    def pin(p, layer, rect, direction, use):
        return [f"  PIN {p}", f"    DIRECTION {direction} ;", f"    USE {use} ;", "    PORT", f"      LAYER {layer} ;",
                f"        RECT {' '.join(um(v) for v in rect)} ;", "    END", f"  END {p}"]

    for p, (layer, rect, kind) in pins.items():
        out += pin(p, layer, rect, kind.upper(), "CLOCK" if p == "CLK" else "SIGNAL")
    for p, rect in supplies.items():
        out += pin(p, "M5", rect, "INPUT" if p == "VQPS" else "INOUT", {"VSS": "GROUND", "VDD": "POWER"}.get(p, "SIGNAL"))
    out.append("  OBS")
    for layer in ("M1", "M2", "M3", "M4"):
        out += [f"    LAYER {layer} ;", f"      RECT 0 {um(PIN_LEN + SITE_H // 2)} {um(w)} {um(h - PIN_LEN - SITE_H // 2)} ;"]
    out += ["    LAYER M1 ;", f"      RECT 0 0 {um(w)} {um(h)} ;"]
    return "\n".join(out + ["  END", f"END {NAME}", "", "END LIBRARY", ""])


def gds(path):
    import klayout.db as db
    (w, h), pins, supplies = geometry_views()
    ly = db.Layout()
    ly.dbu = 0.001
    top = ly.create_cell(NAME)
    box = lambda r: db.Box(*(round(v) for v in r))
    top.shapes(ly.layer(R.BOUNDARY[1], R.BOUNDARY[2])).insert(box([0, 0, w, h]))
    for p, layer, r in [(p, layer, r) for p, (layer, r, _) in pins.items()] + [(p, "M5", r) for p, r in supplies.items()]:
        b = box(r)
        for datatype in (0, 2):
            top.shapes(ly.layer(R.METAL_GDS[layer], datatype)).insert(b)
        top.shapes(ly.layer(R.METAL_GDS[layer], 5)).insert(db.Text(p, db.Trans(b.center().x, b.center().y)))
    ly.write(str(path))


def port_list(reg=()):
    rows = []
    for p, kind, width in PINS:
        bus = f"[{width - 1}:0] " if width else ""
        rows.append(f"    input {bus}{p}" if kind in ("input", "supply") else f"    output {'reg ' if p in reg else ''}{bus}{p}")
    return "`ifdef USE_POWER_PINS\n    inout VDD,\n    inout VSS,\n`endif\n" + ",\n".join(rows)


def verilog():
    about = f"{BITS} electrical fuses, read one bit at a time, programmed one bit at a time from the VQPS supply"
    head = f"// {NAME}: {about}.\n// ptm22, a predictive process that no fab makes. A model of what the circuit does (tools/efuse.py).\n"
    body = f"""    // SENSE high at a clock edge: BIT is fuse ADDR after that edge. PROG high for P_BLOW_CLKS
    // edges in a row with one ADDR and VQPS high: that fuse is blown, for good. A fuse cannot
    // be made whole again. +fuses=<file> loads the bits; +fuse_weak=<n> makes fuse n read
    // 0 after it is programmed, to test what a design does when a fuse fails to blow.
    reg [{BITS - 1}:0] fuses;
    reg [{BITS - 1}:0] image [0:0];
    reg [1023:0] file;
    integer weak_at, held;
    reg [6:0] last;
    initial begin
        fuses = 0; held = 0; weak_at = -1; BIT = 1'b0; last = 0;
        if (P_INIT != "") begin $readmemb(P_INIT, image); fuses = image[0]; end
        if ($value$plusargs("fuses=%s", file)) begin $readmemb(file, image); fuses = image[0]; end
        if (!$value$plusargs("fuse_weak=%d", weak_at)) weak_at = -1;
    end
    always @(posedge CLK) begin
        if (SENSE) BIT <= fuses[ADDR];
        if (PROG && VQPS === 1'b1 && (held == 0 || ADDR == last)) begin
            held = held + 1;
            if (held >= P_BLOW_CLKS && ADDR != weak_at) fuses[ADDR] = 1'b1;
        end else held = 0;
        last <= ADDR;
    end"""
    params = '    parameter P_INIT = "",              // a $readmemb file of the bits, one a line\n' \
             "    parameter integer P_BLOW_CLKS = 200  // clocks PROG must be held: 5 us at 40 MHz"
    model = f"{head}`timescale 1ps/1fs\nmodule {NAME} #(\n{params}\n) (\n{port_list(('BIT',))}\n);\n{body}\nendmodule\n"
    bb = f"// {NAME}: blackbox for synthesis (see {NAME}.v for its behaviour).\n(* blackbox *)\nmodule {NAME} (\n{port_list()}\n);\nendmodule\n"
    return model, bb


def liberty(corner, data):
    cells, flop, unit = cells_lib(corner)
    scale = {"nW": 1.0, "pW": 1e-3, "uW": 1e3, "mW": 1e6}.get(unit, 1.0)
    c = R.CORNERS[corner]
    t = TAG[corner]
    w, h = size()
    leak = sum(cells[x]["leakage"] * k for x, k in LOGIC.items()) * scale
    lib = f"{NAME}__{t}"
    turn = data["sense"]["conditions"][corner]["turnover_ohm"]
    supply = ['      related_power_pin : "VDD" ;', '      related_ground_pin : "VSS" ;']
    out = [f"/* {NAME}: {BITS} electrical fuses (tools/efuse.py). ptm22, a predictive process that no fab makes.",
           f"   A whole fuse reads 0, a blown one 1; the bit turns over at {turn:.0f} ohm. No layout stands behind the area. */",
           f"library ({lib}) {{", "  delay_model : table_lookup ;", "  technology (cmos) ;", '  time_unit : "1ns" ;',
           '  voltage_unit : "1V" ;', '  current_unit : "1mA" ;', '  pulling_resistance_unit : "1kohm" ;',
           '  leakage_power_unit : "1nW" ;', "  capacitive_load_unit (1, pf) ;", "  nom_process : 1 ;",
           f"  nom_voltage : {c['vdd']} ;", f"  nom_temperature : {c['temp']} ;", f"  voltage_map (VDD, {c['vdd']}) ;",
           "  voltage_map (VSS, 0) ;", "  input_threshold_pct_rise : 50 ;", "  input_threshold_pct_fall : 50 ;",
           "  output_threshold_pct_rise : 50 ;", "  output_threshold_pct_fall : 50 ;", "  slew_lower_threshold_pct_rise : 20 ;",
           "  slew_lower_threshold_pct_fall : 20 ;", "  slew_upper_threshold_pct_rise : 80 ;", "  slew_upper_threshold_pct_fall : 80 ;",
           "  slew_derate_from_library : 1 ;", f"  operating_conditions ({t}) {{", "    process : 1 ;", f"    voltage : {c['vdd']} ;",
           f"    temperature : {c['temp']} ;", "    tree_type : balanced_tree ;", "  }", f"  default_operating_conditions : {t} ;",
           "  type (bus_7) {", "    base_type : array ;", "    data_type : bit ;", "    bit_width : 7 ;", "    bit_from : 6 ;",
           "    bit_to : 0 ;", "    downto : true ;", "  }",
           f"  cell ({NAME}) {{", f"    area : {w * h / 1e6:.3f} ;", "    interface_timing : true ;", "    dont_use : true ;",
           "    dont_touch : true ;", f"    cell_leakage_power : {leak:.4f} ;",
           "    pg_pin (VDD) { voltage_name : VDD ; pg_type : primary_power ; }",
           "    pg_pin (VSS) { voltage_name : VSS ; pg_type : primary_ground ; }"]
    for p, kind, width in PINS:
        head = [f"    bus ({p}) {{", f"      bus_type : bus_{width} ;"] if width else [f"    pin ({p}) {{"]
        if kind == "supply":
            out += head + ["      direction : input ;", "      capacitance : 0 ;",
                           "      /* the fuse supply, 1.8 V only while programming, else ground: a wide wire, not a signal */", "    }"]
        elif kind == "input":
            cap = sum(cells[x]["cap"][pin] * k for x, pin, k in CAP[p])
            out += head + ["      direction : input ;", f"      capacitance : {cap:.6f} ;"] + supply
            if p == "CLK":
                out += ["      clock : true ;"]
            else:
                for kt in ("setup", "hold"):
                    out += ["      timing () {", '        related_pin : "CLK" ;', f"        timing_type : {kt}_rising ;",
                            f'        rise_constraint (scalar) {{ values ("{flop[kt]:.6f}") ; }}',
                            f'        fall_constraint (scalar) {{ values ("{flop[kt]:.6f}") ; }}', "      }"]
            out += ["    }"]
        else:
            out += head + ["      direction : output ;", f"      max_capacitance : {32 * cells['ptm22_sc__inv_1']['cap']['A']:.6f} ;"] + supply
            out += ["      timing () {", '        related_pin : "CLK" ;', "        timing_type : rising_edge ;", "        timing_sense : non_unate ;"]
            for edge in ("rise", "fall"):
                out += [f'        cell_{edge} (scalar) {{ values ("{READ_NS + flop["delay"]:.6f}") ; }}',
                        f'        {edge}_transition (scalar) {{ values ("{flop["transition"]:.6f}") ; }}']
            out += ["      }", "    }"]
    return lib, "\n".join(out + ["  }", "}", ""])


def views():
    data = json.loads((OUT / "efuse.json").read_text())
    if not data.get("ok"):
        sys.exit("build/efuse/efuse.json: not every check passed; no views")
    for d in ("lef", "gds", "verilog", "lib"):
        (LIB / d).mkdir(parents=True, exist_ok=True)
    (LIB / "lef" / f"{NAME}.lef").write_text(lef())
    gds(LIB / "gds" / f"{NAME}.gds")
    model, bb = verilog()
    (LIB / "verilog" / f"{NAME}.v").write_text(model)
    (LIB / "verilog" / f"{NAME}_blackbox.v").write_text(bb)
    for corner in CORNERS:
        name, text = liberty(corner, data)
        (LIB / "lib" / f"{name}.lib").write_text(text)
    w, h = size()
    print(f"{NAME}: {um(w)} x {um(h)} um ({area()[1]:.1f} um2 of fuse-supply devices a bit), views in {LIB}")


RUNS = {"program": run_program, "shift": run_shift, "grounded": run_grounded, "sense": run_sense}

if __name__ == "__main__":
    args = sys.argv[1:]
    if args == ["views"]:
        views()
    else:
        sys.exit(0 if all([RUNS[n]() for n in (args or list(RUNS))]) else 1)
