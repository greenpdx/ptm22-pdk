"""The P3 check: an inverter's FO4 delay from ptm22_sc's Liberty, against
ngspice. Run where ngspice is, from the repository's top folder, after liberty.py:

    python3 tools/check_fo4.py [tt ss ff]

ngspice: inv_1 driving four inv_1, each of which drives four, and so on
(1, 4, 16, 64), so that each stage's load is four real inputs, their
Miller capacitance with it. The delay is that of the second stage, 50 % to
50 %, and its input's slew is measured too (20 % to 80 %).

Liberty: inv_1's cell_rise and cell_fall at a load of four times its input
capacitance and at that slew, interpolated in its tables.

The two should agree to within some percent: the Liberty's input
capacitance is an average, where the gate's charge depends on what its
output is doing.
"""

import re
import subprocess
import sys
import tempfile
from pathlib import Path

import rules as R

ROOT = Path(__file__).resolve().parent.parent
LIB = "ptm22_sc"
CELL = f"{LIB}__inv_1"
# How far apart the two may be, as a fraction of ngspice's.
AGREE = 0.15


def library(corner):
    c = R.CORNERS[corner]
    volts = f"{c['vdd']:.2f}".replace(".", "p")
    return ROOT / f"libs.ref/{LIB}/lib/{LIB}__{corner}_{volts}v_{str(c['temp']).replace('-', 'm')}c.lib"


def ngspice(corner):
    """The second stage's delay (rise, fall) and its input's slew, in ns."""
    c = R.CORNERS[corner]
    vdd = c["vdd"]
    lines = [
        "* FO4 of inv_1, by tools/check_fo4.py",
        f".lib {ROOT / 'libs.tech/ngspice/ptm22.lib'} {corner}",
        f".include {ROOT / f'libs.ref/{LIB}/spice/{LIB}.spice'}",
        f".temp {c['temp']}",
        f"vdd vdd 0 {vdd}",
        # A ramp, shaped by a first inverter that drives four.
        f"vin in 0 pulse(0 {vdd} 50p 10p 10p 400p 800p)",
        f"x0 in a vdd 0 {CELL}",
    ]
    # Stage by stage: each inverter of a stage drives four of the next.
    nodes = ["a"]
    for stage in range(1, 4):
        next_nodes = []
        for k, node in enumerate(nodes):
            for j in range(4):
                out = f"n{stage}_{k}_{j}"
                lines.append(f"x{out} {node} {out} vdd 0 {CELL}")
                next_nodes.append(out)
        nodes = next_nodes
    lo, mid, hi = 0.2 * vdd, 0.5 * vdd, 0.8 * vdd
    lines += [
        ".tran 0.1p 1.6n",
        ".control",
        "run",
        # Stage 1's first inverter, from a to n1_0_0 (it drives four).
        f"meas tran tphl trig v(a) val={mid} rise=1 targ v(n1_0_0) val={mid} fall=1",
        f"meas tran tplh trig v(a) val={mid} fall=1 targ v(n1_0_0) val={mid} rise=1",
        f"meas tran slew_r trig v(a) val={lo} rise=1 targ v(a) val={hi} rise=1",
        f"meas tran slew_f trig v(a) val={hi} fall=1 targ v(a) val={lo} fall=1",
        "echo RESULT $&tphl $&tplh $&slew_r $&slew_f",
        ".endc",
        ".end",
    ]
    with tempfile.TemporaryDirectory() as work:
        deck = Path(work) / "fo4.sp"
        deck.write_text("\n".join(lines) + "\n")
        done = subprocess.run(["ngspice", "-b", str(deck)], capture_output=True, text=True)
    found = re.search(r"RESULT (\S+) (\S+) (\S+) (\S+)", done.stdout)
    if not found:
        raise SystemExit(f"ngspice said nothing to measure:\n{done.stdout[-2000:]}{done.stderr[-2000:]}")
    tphl, tplh, slew_r, slew_f = (float(v) * 1e9 for v in found.groups())
    return {"rise": tplh, "fall": tphl, "slew_rise": slew_r, "slew_fall": slew_f}


def tables(path):
    """inv_1's input capacitance (pF) and its delay tables."""
    text = path.read_text()
    cell = re.search(rf"cell \({CELL}\) \{{(.*?)\n  \}}", text, re.S).group(1)
    capacitance = float(re.search(r"\bcapacitance : ([\d.e-]+);", cell).group(1))

    def table(kind):
        block = re.search(rf"{kind} \(\w+\) \{{(.*?)\}}", cell, re.S).group(1)
        rows = [[float(v) for v in row.split(",")] for row in re.findall(r'"([^"]+)"', block)]
        return rows[0], rows[1], rows[2:]  # loads, slews, values[load][slew]

    return capacitance, table("cell_rise"), table("cell_fall")


def interpolate(table, load, slew):
    """Bilinear, as an STA tool does; outside the table, from its edge."""
    loads, slews, values = table

    def where(axis, x):
        i = max(0, min(len(axis) - 2, next((k for k in range(len(axis) - 1) if x <= axis[k + 1]), len(axis) - 2)))
        return i, (x - axis[i]) / (axis[i + 1] - axis[i])

    i, u = where(loads, load)
    j, v = where(slews, slew)
    return (
        values[i][j] * (1 - u) * (1 - v) + values[i + 1][j] * u * (1 - v)
        + values[i][j + 1] * (1 - u) * v + values[i + 1][j + 1] * u * v
    )


def main():
    corners = sys.argv[1:] or list(R.CORNERS)
    bad = 0
    for corner in corners:
        measured = ngspice(corner)
        capacitance, rise, fall = tables(library(corner))
        load = 4 * capacitance
        # The output rises as the input falls, and falls as it rises.
        lib_rise = interpolate(rise, load, measured["slew_fall"])
        lib_fall = interpolate(fall, load, measured["slew_rise"])
        spice_fo4 = (measured["rise"] + measured["fall"]) / 2
        lib_fo4 = (lib_rise + lib_fall) / 2
        off = (lib_fo4 - spice_fo4) / spice_fo4
        ok = abs(off) <= AGREE
        bad += not ok
        print(
            f"{corner}: FO4 ngspice {spice_fo4 * 1000:.2f} ps (rise {measured['rise'] * 1000:.2f}, fall {measured['fall'] * 1000:.2f}), "
            f"Liberty {lib_fo4 * 1000:.2f} ps (rise {lib_rise * 1000:.2f}, fall {lib_fall * 1000:.2f}); "
            f"load 4 x {capacitance * 1000:.3f} fF, slew {measured['slew_rise'] * 1000:.1f}/{measured['slew_fall'] * 1000:.1f} ps; "
            f"{off * 100:+.1f} % {'ok' if ok else 'TOO FAR'}"
        )
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
