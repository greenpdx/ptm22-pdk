"""ptm22's SRAM bitcells, sized in ngspice: the 6T cell of the one-port (1RW)
macros and the 8T cell of the small two-port (1R1W) ones. Run where ngspice
is, from the repository's top folder:

    python3 tools/sram_bitcell.py sweep      every sizing, every corner
    python3 tools/sram_bitcell.py check      the chosen sizing (SIZES), every corner

For each sizing and corner it measures:
- hold and read static noise margin (SNM), from the two halves' transfer
  curves (Seevinck: the largest square in the smaller lobe of the butterfly);
- the same with the devices skewed by 3 sigma of threshold mismatch, the
  way that makes the cell flip on a read (a stand-in for Monte Carlo: PTM has
  no mismatch model);
- write margin: the bitline voltage at which a stored 1 flips, word line on
  (higher is easier to write), nominal and 3-sigma skewed against the write;
- read current, word line on, bitline at VDD, the side holding 0;
- leakage power of a cell holding its value, bitlines at VDD;
- for the 8T cell, the read port's current and its off current on the read
  bitline (which sets how many cells one read bitline can hold).

Results go to build/sram/bitcell_<what>.json.

The cells are PTM's LP devices (ptm22_nfet_lp, ptm22_pfet_lp: thicker
oxide, higher threshold) on the arrays' own supply VDDA, 0.95 V in tt: they
leak about a hundred times less than the HP ones the logic uses, and at
0.95 V read nearly as fast.

Devices: the 6T cell is two inverters (PU, PD) and two pass gates (PG) to
BL and BLB; the 8T adds a read stack: RPD (gate QB) under RPG (gate RWL) on
the read bitline RBL. Q is the node on BL's side.
"""

import itertools
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rules as R  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "build/sram"
L = R.GATE_LENGTH
DIFF_MIN = next(v for rid, _, v, _ in R.BASE_RULES if rid == "DF.1")

# Threshold mismatch: sigma(Vth) = AVT / sqrt(W L). AVT of 22 nm high-k
# metal-gate planar devices is reported near 1.2-1.6 mV um; 1.5 is taken.
AVT_MV_UM = 1.5
SKEW_SIGMA = 3

NFET, PFET = "ptm22_nfet_lp", "ptm22_pfet_lp"


def supply(corner):
    return R.CORNERS[corner]["vdda"]


# The chosen sizings (nm), from `sweep`.
# 6T: read stability and writability pull against each other; the worst
# corner is ss (0.855 V; sized at 125 C, the corner now 100 C) with 3-sigma mismatch. The fastest reading
# sizing with both margins at least 50 mV there: no read assist needed.
SIZES6 = {"pu": 50, "pg": 90, "pd": 135, "lpg": 22, "wlu": 0.0, "rpd": 90, "rpg": 90}
# 8T: its read port does not touch the storage nodes and a two-port macro
# writes whole rows (no column mux, so no half-selected cells), so the core
# only has to hold and be written: minimum pull-down, no read assist.
SIZES8 = {"pu": 50, "pg": 60, "pd": 70, "lpg": 22, "wlu": 0.0, "rpd": 90, "rpg": 90}
# 10T: the two-port macro's cell. The 6T core as it is (the first port reads
# and writes through it, with a column mux, so it must stand a read as the 6T
# does) and two read stacks, one on each storage node, on a pair of read
# bitlines: the second port senses their difference as the first does its
# bitlines'. The stacks are as wide as the pull-down: the read port is the
# fast one.
SIZES10 = dict(SIZES6, rpd=135, rpg=135)
SIZES = SIZES6
# lpg: the pass gates' length (nm); wlu: word-line underdrive on a read, a
# fraction of VDD.


def sigma_vth(w_nm, l_nm=L):
    return AVT_MV_UM * 1e-3 / math.sqrt(w_nm * 1e-3 * l_nm * 1e-3)


# ---------------------------------------------------------------- netlists

def netlist_6t(name="ptm22_sram__cell6t"):
    s = SIZES6
    return "\n".join([
        f".subckt {name} BL BLB WL VDD VSS",
        f"MPUL Q QB VDD VDD {PFET} w={s['pu']}n l={L}n",
        f"MPDL Q QB VSS VSS {NFET} w={s['pd']}n l={L}n",
        f"MPGL BL WL Q VSS {NFET} w={s['pg']}n l={s['lpg']}n",
        f"MPUR QB Q VDD VDD {PFET} w={s['pu']}n l={L}n",
        f"MPDR QB Q VSS VSS {NFET} w={s['pd']}n l={L}n",
        f"MPGR BLB WL QB VSS {NFET} w={s['pg']}n l={s['lpg']}n",
        f".ends {name}",
    ])


def netlist_8t(name="ptm22_sram__cell8t"):
    s = SIZES8
    return "\n".join([
        f".subckt {name} WBL WBLB WWL RBL RWL VDD VSS",
        f"MPUL Q QB VDD VDD {PFET} w={s['pu']}n l={L}n",
        f"MPDL Q QB VSS VSS {NFET} w={s['pd']}n l={L}n",
        f"MPGL WBL WWL Q VSS {NFET} w={s['pg']}n l={s['lpg']}n",
        f"MPUR QB Q VDD VDD {PFET} w={s['pu']}n l={L}n",
        f"MPDR QB Q VSS VSS {NFET} w={s['pd']}n l={L}n",
        f"MPGR WBLB WWL QB VSS {NFET} w={s['pg']}n l={s['lpg']}n",
        f"MRPD RN QB VSS VSS {NFET} w={s['rpd']}n l={L}n",
        f"MRPG RBL RWL RN VSS {NFET} w={s['rpg']}n l={L}n",
        f".ends {name}",
    ])


def netlist_10t(name="ptm22_sram__cell10t"):
    """RWL is two lines in the cell (one for each stack), joined at the row's end."""
    s = SIZES10
    return "\n".join(netlist_6t(name).splitlines()[:-1]).replace(" BL BLB WL VDD VSS", " WBL WBLB WWL RBL RBLB RWL RWL2 VDD VSS").replace(
        "MPGL BL WL", "MPGL WBL WWL").replace("MPGR BLB WL", "MPGR WBLB WWL") + "\n" + "\n".join([
        f"MRPD RN QB VSS VSS {NFET} w={s['rpd']}n l={L}n",
        f"MRPG RBL RWL RN VSS {NFET} w={s['rpg']}n l={L}n",
        f"MRPDB RNB Q VSS VSS {NFET} w={s['rpd']}n l={L}n",
        f"MRPGB RBLB RWL2 RNB VSS {NFET} w={s['rpg']}n l={L}n",
        f".ends {name}",
    ])


# ---------------------------------------------------------------- ngspice

def ngspice(deck, files=()):
    """Run a deck; return its stdout and the data files it wrote (name: array)."""
    with tempfile.TemporaryDirectory(prefix="sram_") as tmp:
        tmp = Path(tmp)
        text = deck.replace("@DIR@", str(tmp))
        (tmp / "deck.sp").write_text(text)
        done = subprocess.run(["ngspice", "-b", str(tmp / "deck.sp")], capture_output=True, text=True,
                              env={"OMP_NUM_THREADS": "1", "PATH": "/usr/bin:/bin"}, timeout=600)
        data = {}
        for f in files:
            p = tmp / f
            data[f] = np.loadtxt(p) if p.exists() else None
        return done.stdout + done.stderr, data


def head(corner):
    c = R.CORNERS[corner]
    return [f"* sram bitcell, {corner}", f".lib {ROOT}/libs.tech/ngspice/ptm22.lib {corner}",
            f".temp {c['temp']}", f"vdd VDD 0 {c['vdda']}", "vss VSS 0 0"]


def mos(name, d, g, s, kind, w, skew=0.0, l=L):
    """A device; skew in sigmas, + makes it stronger."""
    sig = sigma_vth(w, l)
    if kind == "n":
        dv = -skew * sig
        return f"{name} {d} {g} {s} VSS {NFET} w={w}n l={l}n delvto={dv:.5f}"
    dv = skew * sig  # PMOS vth0 is negative: + shift weakens |Vth|, makes it stronger
    return f"{name} {d} {g} {s} VDD {PFET} w={w}n l={l}n delvto={dv:.5f}"


def half(sizes, side, skew, wl_on):
    """One inverter of the cell with its pass gate, input IN, output OUT,
    the pass gate to a bitline at VDD."""
    s, k = sizes, skew
    return [
        mos("MPU", "OUT", "IN", "VDD", "p", s["pu"], k.get(f"pu{side}", 0)),
        mos("MPD", "OUT", "IN", "VSS", "n", s["pd"], k.get(f"pd{side}", 0)),
        mos("MPG", "BL", "WL", "OUT", "n", s["pg"], k.get(f"pg{side}", 0), s["lpg"]),
        "vbl BL 0 dc @VDD@",
        f"vwl WL 0 dc {'@WLR@' if wl_on else 0}",
    ]


def transfer(sizes, corner, side, skew, wl_on):
    """A half's transfer curve: (in, out) arrays."""
    vdd = supply(corner)
    deck = head(corner) + half(sizes, side, skew, wl_on) + [
        "vin IN 0 dc 0",
        ".control",
        f"dc vin 0 {vdd} {vdd / 400:.6f}",
        "wrdata @DIR@/vtc.txt v(OUT)",
        ".endc",
        ".end",
    ]
    text = "\n".join(deck).replace("@WLR@", str(vdd * (1 - sizes["wlu"]))).replace("@VDD@", str(vdd))
    out, data = ngspice(text, ["vtc.txt"])
    d = data["vtc.txt"]
    if d is None:
        raise RuntimeError(f"transfer curve failed:\n{out[-2000:]}")
    return d[:, 0], d[:, 1]


def snm(sizes, corner, skew, wl_on):
    """Seevinck's static noise margin: the smaller lobe's largest square."""
    xl, yl = transfer(sizes, corner, "l", skew, wl_on)  # left half: in QB, out Q
    xr, yr = transfer(sizes, corner, "r", skew, wl_on)  # right half: in Q, out QB
    # On the butterfly, x = Q, y = QB: curve 1 is (Q=yl, QB=xl), curve 2 is (Q=xr, QB=yr).
    # Rotate 45 degrees: u across the diagonal, v along it.
    def rotated(q, qb):
        u, v = (qb - q) / math.sqrt(2), (q + qb) / math.sqrt(2)
        order = np.argsort(u)
        return u[order], v[order]
    u1, v1 = rotated(yl, xl)
    u2, v2 = rotated(xr, yr)
    lo, hi = max(u1[0], u2[0]), min(u1[-1], u2[-1])
    u = np.linspace(lo, hi, 4000)
    d = np.interp(u, u1, v1) - np.interp(u, u2, v2)
    lobe_a, lobe_b = d.max(), (-d).max()
    return min(lobe_a, lobe_b) / math.sqrt(2)


def op(deck_lines, corner, wants, wlr=None):
    """Operating point; returns {name: value} of the expressions asked."""
    vdd = supply(corner)
    lines = head(corner) + deck_lines + [".control", "op"]
    for i, w in enumerate(wants):
        lines += [f"let r{i} = {w}", f"echo RES {i} $&r{i}"]
    lines += [".endc", ".end"]
    out, _ = ngspice("\n".join(lines).replace("@WLR@", str(vdd if wlr is None else wlr)).replace("@VDD@", str(vdd)))
    got = {}
    for line in out.splitlines():
        if line.startswith("RES "):
            _, i, value = line.split()
            got[wants[int(i)]] = float(value)
    if len(got) != len(wants):
        raise RuntimeError(f"op failed:\n{out[-2000:]}")
    return got


def cell(sizes, skew, wl, bl, blb):
    s, k = sizes, skew
    return [
        mos("MPUL", "Q", "QB", "VDD", "p", s["pu"], k.get("pul", 0)),
        mos("MPDL", "Q", "QB", "VSS", "n", s["pd"], k.get("pdl", 0)),
        mos("MPGL", "BL", "WL", "Q", "n", s["pg"], k.get("pgl", 0), s["lpg"]),
        mos("MPUR", "QB", "Q", "VDD", "p", s["pu"], k.get("pur", 0)),
        mos("MPDR", "QB", "Q", "VSS", "n", s["pd"], k.get("pdr", 0)),
        mos("MPGR", "BLB", "WL", "QB", "n", s["pg"], k.get("pgr", 0), s["lpg"]),
        f"vwl WL 0 dc {wl}",
        f"vbl BL 0 dc {bl}",
        f"vblb BLB 0 dc {blb}",
    ]


def write_margin(sizes, corner, skew):
    """BL swept down from VDD with WL on and a 1 held at Q: the BL voltage
    at which Q flips. 0 if it never does."""
    vdd = supply(corner)
    deck = head(corner) + cell(sizes, skew, "@VDD@", 0, "@VDD@") + [
        f".nodeset v(Q)={vdd} v(QB)=0",
        ".control",
        f"dc vbl {vdd} 0 {-vdd / 800:.6f}",
        "wrdata @DIR@/wm.txt v(Q) v(QB)",
        ".endc",
        ".end",
    ]
    text = "\n".join(deck).replace("@VDD@", str(vdd))
    out, data = ngspice(text, ["wm.txt"])
    d = data["wm.txt"]
    if d is None:
        raise RuntimeError(f"write margin failed:\n{out[-2000:]}")
    bl, q, qb = d[:, 0], d[:, 1], d[:, 3]
    if q[0] < qb[0]:
        return float("nan")  # did not hold the 1 to start with
    flipped = np.nonzero(q < qb)[0]
    return float(bl[flipped[0]]) if len(flipped) else 0.0


def read_current(sizes, corner):
    """WL on, both bitlines at VDD, Q holding 0: the current BL gives."""
    vdd = supply(corner)
    got = op(cell(sizes, {}, "@WLR@", "@VDD@", "@VDD@") + [f".nodeset v(Q)=0 v(QB)={vdd}"], corner,
             ["-i(vbl)", "v(Q)", "v(QB)"], wlr=vdd * (1 - sizes["wlu"]))
    return got["-i(vbl)"], got["v(Q)"], got["v(QB)"]


def leakage(sizes, corner):
    """Holding a 1 at Q, WL off, bitlines at VDD: power from every source."""
    vdd = supply(corner)
    got = op(cell(sizes, {}, 0, "@VDD@", "@VDD@") + [f".nodeset v(Q)={vdd} v(QB)=0"], corner,
             ["-i(vdd)", "-i(vbl)", "-i(vblb)"])
    return vdd * sum(got.values())


def read_port(sizes, corner):
    """8T read stack: current with QB high and RWL on; off current of an
    unselected cell (RWL off) with QB high, the worst one; RBL at VDD."""
    vdd = supply(corner)
    stack = lambda rwl: [
        mos("MRPD", "RN", "G", "VSS", "n", sizes["rpd"]),
        mos("MRPG", "RBL", "RWL", "RN", "n", sizes["rpg"]),
        "vg G 0 dc @VDD@", f"vrwl RWL 0 dc {rwl}", "vrbl RBL 0 dc @VDD@",
    ]
    on = op(stack("@VDD@"), corner, ["-i(vrbl)"])["-i(vrbl)"]
    off = op(stack(0), corner, ["-i(vrbl)"])["-i(vrbl)"]
    return on, off


# ---------------------------------------------------------------- skews

# + stronger, - weaker, in sigmas. Q holds 0 on a read (BL pulls it up
# through PGL); the read flips the cell if Q rises past the right half's trip.
READ_SKEW = {"pdl": -1, "pgl": +1, "pdr": +1, "pur": -1}
# Writing 0 into a 1 at Q: hard when PGL is weak and PUL strong.
WRITE_SKEW = {"pgl": -1, "pul": +1}


def scaled(skew):
    """The skew as a point SKEW_SIGMA from nominal in the devices' joint
    (independent, unit) mismatch space: each device gets SKEW_SIGMA / sqrt(n)."""
    n = math.sqrt(sum(v * v for v in skew.values()))
    return {k: v * SKEW_SIGMA / n for k, v in skew.items()}


def measure(sizes, corner):
    vdd = supply(corner)
    iread, q, qb = read_current(sizes, corner)
    r = {
        "vdd": vdd,
        "hold_snm": snm(sizes, corner, {}, False),
        "read_snm": snm(sizes, corner, {}, True),
        "read_snm_3s": snm(sizes, corner, scaled(READ_SKEW), True),
        "write_margin": write_margin(sizes, corner, {}),
        "write_margin_3s": write_margin(sizes, corner, scaled(WRITE_SKEW)),
        "read_current_ua": iread * 1e6,
        "read_kept_0": q < vdd / 2 < qb,
        "leakage_nw": leakage(sizes, corner) * 1e9,
    }
    on, off = read_port(sizes, corner)
    r["rport_current_ua"] = on * 1e6
    r["rport_off_na"] = off * 1e9
    return r


def sweep():
    grid = [dict(SIZES, pu=DIFF_MIN, pg=pg, pd=pd, lpg=lpg, wlu=wlu)
            for pg, pd, lpg, wlu in itertools.product([50, 60, 70, 90], [70, 90, 110, 135], [22, 24], [0.0, 0.1, 0.2])
            if pd >= pg]
    rows = []
    for sizes in grid:
        for corner in R.CORNERS:
            r = measure(sizes, corner)
            rows.append({"sizes": sizes, "corner": corner, **r})
            print(f"pg {sizes['pg']:3}/{sizes['lpg']} pd {sizes['pd']:3} wlu {sizes['wlu']:.1f} {corner}  "
                  f"hold {r['hold_snm']*1e3:5.0f}  read {r['read_snm']*1e3:5.0f} ({r['read_snm_3s']*1e3:5.0f} 3s)  "
                  f"write {r['write_margin']*1e3:5.0f} ({r['write_margin_3s']*1e3:5.0f} 3s) mV  "
                  f"Iread {r['read_current_ua']:6.1f} uA  leak {r['leakage_nw']:6.2f} nW", flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "bitcell_sweep.json").write_text(json.dumps(rows, indent=1) + "\n")


def check():
    result = {}
    for kind, sizes in (("6t", SIZES6), ("8t", SIZES8)):
        rows = {}
        for corner in R.CORNERS:
            rows[corner] = r = measure(sizes, corner)
            print(f"{kind} {corner}: " + ", ".join(f"{k} {v:.4g}" if isinstance(v, float) else f"{k} {v}"
                                                  for k, v in r.items()), flush=True)
        sig = {k: sigma_vth(sizes[k], sizes["lpg"] if k == "pg" else L) * 1e3 for k in ("pu", "pg", "pd", "rpd", "rpg")}
        result[kind] = {"sizes": sizes, "sigma_vth_mv": sig, "corners": rows}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "bitcell_check.json").write_text(json.dumps(result, indent=1) + "\n")


if __name__ == "__main__":
    {"sweep": sweep, "check": check}[sys.argv[1] if len(sys.argv) > 1 else "check"]()
