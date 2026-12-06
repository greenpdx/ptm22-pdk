"""Every cell of ptm22_sc simulated in ngspice and checked against what it
should do: each logic cell at every combination of its inputs; the latch,
the flip-flops and the clock gate through sequences that open, hold,
clock and reset them. Run where ngspice is, from the repository's top folder:

    python3 tools/check_cells.py [corner]      (tt by default)
"""

import itertools
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CORNER = sys.argv[1] if len(sys.argv) > 1 else "tt"
VDD = {"tt": 0.8, "ss": 0.72, "ff": 0.88}[CORNER]
SLOT = 200  # ps per step
EDGE = 10  # ps

cells = json.loads((ROOT / "libs.ref/ptm22_sc/cells.json").read_text())


def pwl(values):
    """A PWL source holding each value for a slot."""
    points, level = [], None
    for at, value in enumerate(values):
        v = VDD if value else 0.0
        t = at * SLOT
        if level is None:
            points.append(f"0p {v}")
        elif v != level:
            points.append(f"{t}p {level}")
            points.append(f"{t + EDGE}p {v}")
        level = v
    return "pwl(" + " ".join(points) + ")"


def run(name, pins, inputs, outputs, wave, probes):
    """Simulate a cell with its inputs driven slot by slot; read the
    outputs at the given times (ps). Returns {(pin, time): volts}."""
    slots = len(next(iter(wave.values()))) if wave else 1
    lines = [
        f"* check {name}",
        f".lib {ROOT}/libs.tech/ngspice/ptm22.lib {CORNER}",
        f".include {ROOT}/libs.ref/ptm22_sc/spice/ptm22_sc.spice",
        f"vdd VDD 0 {VDD}",
        "vss VSS 0 0",
    ]
    for pin in inputs:
        lines.append(f"v{pin} {pin} 0 {pwl(wave[pin])}")
    for pin in outputs:
        lines.append(f"c{pin} {pin} 0 2f")  # a load of a few gates
    lines.append(f"x0 {' '.join(pins)} VDD VSS {name}")
    lines.append(f".tran 1p {slots * SLOT}p")
    lines.append(".control")
    lines.append("run")
    for at, (pin, t) in enumerate(probes):
        lines.append(f"meas tran p{at} find v({pin}) at={t}p")
    lines += [".endc", ".end"]
    with tempfile.NamedTemporaryFile("w", suffix=".sp", delete=False) as f:
        f.write("\n".join(lines) + "\n")
    out = subprocess.run(["ngspice", "-b", f.name], capture_output=True, text=True).stdout
    got = {}
    for line in out.splitlines():
        words = line.split()
        if len(words) >= 3 and words[0].startswith("p") and words[0][1:].isdigit() and words[1] == "=":
            got[probes[int(words[0][1:])]] = float(words[2])
    return got


def level(volts):
    if volts > 0.8 * VDD:
        return 1
    if volts < 0.2 * VDD:
        return 0
    return None  # neither: a failure


def comb(name, cell):
    inputs, outputs = cell["inputs"], cell["outputs"]
    cases = list(itertools.product([0, 1], repeat=len(inputs))) or [()]
    wave = {pin: [case[at] for case in cases] for at, pin in enumerate(inputs)}
    probes = [(pin, (n + 1) * SLOT - 20) for n in range(len(cases)) for pin in outputs]
    got = run(name, inputs + outputs, inputs, outputs, wave, probes)
    wrong = []
    for n, case in enumerate(cases):
        env = dict(zip(inputs, case))
        for pin in outputs:
            want = int(bool(eval(cell["function"][pin], {}, env)))
            volts = got.get((pin, (n + 1) * SLOT - 20))
            if volts is None or level(volts) != want:
                wrong.append(f"{env} {pin}: want {want}, got {volts}")
    return len(cases), wrong


def sequence(name, cell, steps, checks):
    """steps: input values per slot; checks: (slot, pin, value), read at
    the end of the slot."""
    inputs, outputs = cell["inputs"], cell["outputs"]
    wave = {pin: [step[pin] for step in steps] for pin in inputs}
    probes = [(pin, (slot + 1) * SLOT - 20) for slot, pin, _ in checks]
    got = run(name, inputs + outputs, inputs, outputs, wave, probes)
    wrong = []
    for slot, pin, want in checks:
        volts = got.get((pin, (slot + 1) * SLOT - 20))
        if volts is None or level(volts) != want:
            wrong.append(f"slot {slot} {pin}: want {want}, got {volts}")
    return len(checks), wrong


def latch(name, cell):
    s = [
        {"D": 1, "GATE": 1},  # open: Q follows D
        {"D": 1, "GATE": 0},  # closed
        {"D": 0, "GATE": 0},  # D changes: Q holds 1
        {"D": 0, "GATE": 1},  # open: 0
        {"D": 0, "GATE": 0},
        {"D": 1, "GATE": 0},  # holds 0
    ]
    return sequence(name, cell, s, [(0, "Q", 1), (2, "Q", 1), (3, "Q", 0), (5, "Q", 0)])


def flop(name, cell):
    reset = "RESET_B" in cell["inputs"]
    steps, checks, q = [], [], None

    def step(d, clk, rb=1, want=None):
        steps.append({"D": d, "CLK": clk, **({"RESET_B": rb} if reset else {})})
        if want is not None:
            checks.append((len(steps) - 1, "Q", want))

    step(1, 0)
    step(1, 1, want=1)  # rising edge takes 1
    step(0, 1, want=1)  # D changes while high: Q holds
    step(0, 0, want=1)  # falling edge: nothing
    step(0, 1, want=0)  # rising edge takes 0
    step(1, 0, want=0)
    step(1, 1, want=1)
    if reset:
        step(1, 1, rb=0, want=0)  # reset while the clock is high
        step(1, 0, rb=0, want=0)
        step(1, 1, rb=0, want=0)  # an edge while reset: still 0
        step(1, 0, rb=1, want=0)
        step(1, 1, rb=1, want=1)  # out of reset, the next edge takes D
    return sequence(name, cell, steps, checks)


def clockgate(name, cell):
    s, checks = [], []

    def step(clk, gate, want):
        s.append({"CLK": clk, "GATE": gate})
        checks.append((len(s) - 1, "GCLK", want))

    step(0, 1, 0)
    step(1, 1, 1)  # enabled: the clock passes
    step(0, 1, 0)
    step(0, 0, 0)  # disabled while low
    step(1, 0, 0)  # the clock does not pass
    step(1, 1, 0)  # enabled while high: not until the next low
    step(0, 1, 0)
    step(1, 1, 1)
    return sequence(name, cell, s, checks)


def main():
    total, failed = 0, []
    for name, cell in cells.items():
        kind = cell["kind"]
        if kind == "physical":
            continue
        test = {"comb": comb, "latch": latch, "flop": flop, "clockgate": clockgate}[kind]
        count, wrong = test(name, cell)
        total += count
        status = "ok" if not wrong else f"FAILED ({len(wrong)})"
        print(f"{name:28} {kind:9} {count:3} checks  {status}")
        for line in wrong[:4]:
            print(f"    {line}")
        if wrong:
            failed.append(name)
    print(f"\n{CORNER}: {total} checks over {sum(c['kind'] != 'physical' for c in cells.values())} cells; "
          f"{len(failed)} failed{': ' + ', '.join(failed) if failed else ''}")
    sys.exit(1 if failed else 0)


main()
