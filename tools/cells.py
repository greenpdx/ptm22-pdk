"""ptm22_sc's cells as transistor netlists, and what each one does.

A static gate is written as its pull-down network: inputs in series
("s") and in parallel ("p"). The pull-up is its dual. A device in a
stack of n in series is n times as wide, so a gate drives about as an
inverter of its strength does. Cells of more than one stage, and the
latches and flip-flops, are written out device by device.

    python3 tools/cells.py   ->  libs.ref/ptm22_sc/spice/ptm22_sc.spice
                                 libs.ref/ptm22_sc/cells.json (each cell's pins and function)
"""

import json
from pathlib import Path

import rules as R

ROOT = Path(__file__).resolve().parent.parent
LIB = "ptm22_sc"


class Cell:
    def __init__(self, name, inputs, outputs, function, kind="comb"):
        self.name = f"{LIB}__{name}"
        self.inputs, self.outputs = inputs, outputs
        self.function = function  # Python expressions of the inputs, per output
        self.kind = kind
        self.lines, self.count = [], 0

    def fet(self, kind, d, g, s, width):
        """A transistor; one wider than fits a row of the cell, as equal
        fingers side by side, each on an even number of nanometres."""
        body = "VDD" if kind == "p" else "VSS"
        model = "ptm22_pfet" if kind == "p" else "ptm22_nfet"
        fingers = -(-width // R.MAX_FINGER)
        each = 2 * round(width / fingers / 2)
        for _ in range(fingers):
            self.count += 1
            self.lines.append(f"M{self.count} {d} {g} {s} {body} {model} w={each}n l={R.GATE_LENGTH}n")

    def network(self, kind, tree, top, bottom, scale, depth=1, nets=None):
        """Devices of a series-parallel tree between two nets."""
        if isinstance(tree, str):
            unit = R.WN if kind == "n" else R.WP
            width = round(unit * scale * depth)
            # A unit-drive cell keeps each device to one finger: its stacks
            # as wide as a finger allows, not `depth` times. Fingers would
            # double its devices and their joins, more than lclayout can
            # route in a cell this small; the drives above take them.
            if scale == 1:
                width = min(width, max(unit, R.MAX_FINGER))
            self.fet(kind, top, tree, bottom, width)
            return
        op, *parts = tree
        if op == "p":
            for part in parts:
                self.network(kind, part, top, bottom, scale, depth, nets)
        else:
            stack = depth + len(parts) - 1
            nodes = [top] + [self.node() for _ in parts[1:]] + [bottom]
            for at, part in enumerate(parts):
                self.network(kind, part, nodes[at], nodes[at + 1], scale, stack, nets)

    def node(self):
        self.nodes = getattr(self, "nodes", 0) + 1
        return f"n{self.nodes}"

    def gate(self, pulldown, out, scale=1):
        """A static gate: out is the complement of the pull-down's
        conduction. The pull-up is the dual: series for parallel."""

        def dual(tree):
            if isinstance(tree, str):
                return tree
            op, *parts = tree
            return ("p" if op == "s" else "s", *map(dual, parts))

        self.network("n", pulldown, out, "VSS", scale)
        self.network("p", dual(pulldown), out, "VDD", scale)

    def inv(self, a, y, scale=1):
        self.gate(a, y, scale)

    def clocked(self, a, y, on, off, scale=1):
        """A clocked inverter (C2MOS): y = not a while `on` is high (`off`
        low), else y left as it is. Each side a stack of two, the input
        and the clock: no wiring across from NMOS to PMOS, as a
        transmission gate needs."""
        # Unit width, not twice as a stack of two usually is: a clocked
        # inverter drives only a node of the state, and one finger each
        # keeps the cell small enough to place.
        p, n = self.node(), self.node()
        self.fet("p", y, off, p, round(R.WP * scale))
        self.fet("p", p, a, "VDD", round(R.WP * scale))
        self.fet("n", y, on, n, round(R.WN * scale))
        self.fet("n", n, a, "VSS", round(R.WN * scale))

    def spice(self):
        pins = " ".join(self.inputs + self.outputs + ["VDD", "VSS"])
        return "\n".join([f".subckt {self.name} {pins}", *self.lines, f".ends {self.name}", ""])


def build():
    cells = []

    def comb(name, inputs, outputs, function):
        cell = Cell(name, inputs, outputs, function)
        cells.append(cell)
        return cell

    # Inverters and buffers.
    for x in (1, 2, 4, 8):
        comb(f"inv_{x}", ["A"], ["Y"], {"Y": "not A"}).inv("A", "Y", x)
        c = comb(f"buf_{x}", ["A"], ["X"], {"X": "A"})
        c.inv("A", "an", max(1, x // 4) if x > 2 else 1)
        c.inv("an", "X", x)
    for x in (1, 4, 8):
        c = comb(f"clkbuf_{x}", ["A"], ["X"], {"X": "A"})
        c.inv("A", "an", max(1, x // 4) if x > 2 else 1)
        c.inv("an", "X", x)

    # A delay cell, for repairing hold: three starved inverters, each a
    # stack of four a side on one gate (the series resistance is the delay;
    # unit widths, bypassing network()'s widening of stacks), and a unit
    # inverter to drive the output. Into a unit gate load: 123 ps at tt,
    # 52 ps at ff, 376 ps at ss, with the output edge the inverter's.
    c = comb("dly_1", ["A"], ["X"], {"X": "A"})

    def starved(cell, a, y, stack):
        pn = [y] + [cell.node() for _ in range(stack - 1)] + ["VDD"]
        nn = [y] + [cell.node() for _ in range(stack - 1)] + ["VSS"]
        for k in range(stack):
            cell.fet("p", pn[k], a, pn[k + 1], R.WP)
            cell.fet("n", nn[k], a, nn[k + 1], R.WN)

    starved(c, "A", "d1", 4)
    starved(c, "d1", "d2", 4)
    starved(c, "d2", "d3", 4)
    c.inv("d3", "X", 1)

    # One-stage gates: NAND, NOR, AOI, OAI.
    one = {
        "nand2": (["A", "B"], ("s", "A", "B"), "not (A and B)"),
        "nand3": (["A", "B", "C"], ("s", "A", "B", "C"), "not (A and B and C)"),
        "nor2": (["A", "B"], ("p", "A", "B"), "not (A or B)"),
        "nor3": (["A", "B", "C"], ("p", "A", "B", "C"), "not (A or B or C)"),
        "aoi21": (["A1", "A2", "B1"], ("p", ("s", "A1", "A2"), "B1"), "not ((A1 and A2) or B1)"),
        "aoi22": (
            ["A1", "A2", "B1", "B2"],
            ("p", ("s", "A1", "A2"), ("s", "B1", "B2")),
            "not ((A1 and A2) or (B1 and B2))",
        ),
        "oai21": (["A1", "A2", "B1"], ("s", ("p", "A1", "A2"), "B1"), "not ((A1 or A2) and B1)"),
        "oai22": (
            ["A1", "A2", "B1", "B2"],
            ("s", ("p", "A1", "A2"), ("p", "B1", "B2")),
            "not ((A1 or A2) and (B1 or B2))",
        ),
        # Four in one stage: as wide as one stage goes. A stack of five is
        # slower than two stages (its resistance, and the body effect up
        # it); wider functions are made of these by synthesis.
        "nand4": (["A", "B", "C", "D"], ("s", "A", "B", "C", "D"), "not (A and B and C and D)"),
        "nor4": (["A", "B", "C", "D"], ("p", "A", "B", "C", "D"), "not (A or B or C or D)"),
        "aoi211": (
            ["A1", "A2", "B1", "C1"],
            ("p", ("s", "A1", "A2"), "B1", "C1"),
            "not ((A1 and A2) or B1 or C1)",
        ),
        "aoi221": (
            ["A1", "A2", "B1", "B2", "C1"],
            ("p", ("s", "A1", "A2"), ("s", "B1", "B2"), "C1"),
            "not ((A1 and A2) or (B1 and B2) or C1)",
        ),
        "aoi222": (
            ["A1", "A2", "B1", "B2", "C1", "C2"],
            ("p", ("s", "A1", "A2"), ("s", "B1", "B2"), ("s", "C1", "C2")),
            "not ((A1 and A2) or (B1 and B2) or (C1 and C2))",
        ),
        "oai211": (
            ["A1", "A2", "B1", "C1"],
            ("s", ("p", "A1", "A2"), "B1", "C1"),
            "not ((A1 or A2) and B1 and C1)",
        ),
    }
    for base, (inputs, tree, function) in one.items():
        for x in (1, 2) if base in ("nand2", "nor2") else (1,):
            comb(f"{base}_{x}", inputs, ["Y"], {"Y": function}).gate(tree, "Y", x)

    # Two-stage gates: AND and OR, a gate and an inverter.
    two = {
        "and2": (["A", "B"], ("s", "A", "B"), "A and B"),
        "and3": (["A", "B", "C"], ("s", "A", "B", "C"), "A and B and C"),
        "or2": (["A", "B"], ("p", "A", "B"), "A or B"),
        "or3": (["A", "B", "C"], ("p", "A", "B", "C"), "A or B or C"),
        "and4": (["A", "B", "C", "D"], ("s", "A", "B", "C", "D"), "A and B and C and D"),
        "or4": (["A", "B", "C", "D"], ("p", "A", "B", "C", "D"), "A or B or C or D"),
    }
    for base, (inputs, tree, function) in two.items():
        for x in (1, 2) if base in ("and2", "or2") else (1,):
            c = comb(f"{base}_{x}", inputs, ["X"], {"X": function})
            c.gate(tree, "xn", 1)
            c.inv("xn", "X", x)

    # XOR and XNOR: the inputs inverted, then an AOI22.
    c = comb("xor2_1", ["A", "B"], ["Y"], {"Y": "A != B"})
    c.inv("A", "an")
    c.inv("B", "bn")
    c.gate(("p", ("s", "A", "B"), ("s", "an", "bn")), "Y")
    c = comb("xnor2_1", ["A", "B"], ["Y"], {"Y": "A == B"})
    c.inv("A", "an")
    c.inv("B", "bn")
    c.gate(("p", ("s", "A", "bn"), ("s", "an", "B")), "Y")

    # A mux: X = S ? A1 : A0.
    c = comb("mux2_1", ["A0", "A1", "S"], ["X"], {"X": "A1 if S else A0"})
    c.inv("S", "sn")
    c.gate(("p", ("s", "A0", "sn"), ("s", "A1", "S")), "xn")
    c.inv("xn", "X")

    # A four-way mux: X = (A0, A1, A2, A3)[S1 S0]. Each half picked by S0
    # in an AOI22 (inverted), then the half by S1 in an OAI22:
    # X = not ((y0n or S1) and (y1n or s1n)).
    c = comb("mux4_1", ["A0", "A1", "A2", "A3", "S0", "S1"], ["X"], {"X": "(A0, A1, A2, A3)[S0 + 2 * S1]"})
    c.inv("S0", "s0n")
    c.inv("S1", "s1n")
    c.gate(("p", ("s", "A0", "s0n"), ("s", "A1", "S0")), "y0n")
    c.gate(("p", ("s", "A2", "s0n"), ("s", "A3", "S0")), "y1n")
    c.gate(("s", ("p", "y0n", "S1"), ("p", "y1n", "s1n")), "X")

    # Half and full adders, the full one a mirror adder.
    c = comb("ha_1", ["A", "B"], ["COUT", "SUM"], {"SUM": "A != B", "COUT": "A and B"})
    c.inv("A", "an")
    c.inv("B", "bn")
    c.gate(("p", ("s", "A", "B"), ("s", "an", "bn")), "SUM")
    c.gate(("s", "A", "B"), "cn")
    c.inv("cn", "COUT")
    c = comb(
        "fa_1",
        ["A", "B", "CIN"],
        ["COUT", "SUM"],
        {"SUM": "(A + B + CIN) % 2 == 1", "COUT": "(A + B + CIN) >= 2"},
    )
    c.gate(("p", ("s", "A", "B"), ("s", "CIN", ("p", "A", "B"))), "con")
    c.gate(("p", ("s", "A", "B", "CIN"), ("s", ("p", "A", "B", "CIN"), "con")), "sn")
    c.inv("con", "COUT")
    c.inv("sn", "SUM")

    # Ties: a device holding the output to a rail through its gate.
    c = comb("tiehi_1", [], ["HI"], {"HI": "True"})
    c.fet("n", "lo", "lo", "VSS", R.WN)
    c.fet("p", "HI", "lo", "VDD", R.WP)
    c = comb("tielo_1", [], ["LO"], {"LO": "False"})
    c.fet("p", "hi", "hi", "VDD", R.WP)
    c.fet("n", "LO", "hi", "VSS", R.WN)

    # Latches and flip-flops are C2MOS: clocked inverters hold the state,
    # stacks of the input and a clock, which lclayout lays out as it lays
    # out a NAND; transmission gates, which need the NMOS and PMOS rows
    # wired across, it could not place in a cell.

    # A latch, transparent while GATE is high: Q = D.
    c = Cell("dlxtp_1", ["D", "GATE"], ["Q"], {"Q": "latch"}, "latch")
    cells.append(c)
    c.inv("GATE", "gn")
    c.clocked("D", "a", "GATE", "gn")  # a = not D while open
    c.inv("a", "b")
    c.clocked("b", "a", "gn", "GATE")  # held while closed
    c.inv("a", "Q")  # Q = not a = D

    # A flip-flop on the rising edge: a master open while CLK is low, a
    # slave open while it is high. With RESET_B low, Q is 0 at once.
    def flop(name, reset):
        inputs = ["D", "CLK"] + (["RESET_B"] if reset else [])
        c = Cell(name, inputs, ["Q"], {"Q": "flop"}, "flop")
        cells.append(c)
        c.inv("CLK", "cn")
        c.inv("cn", "cb")
        if reset:
            c.inv("RESET_B", "r")
        c.clocked("D", "a", "cn", "cb")  # master: a = not D while CLK is low
        if reset:
            c.gate(("p", "a", "r"), "b")  # NOR: b = 0 in reset, so a held at 1
        else:
            c.inv("a", "b")
        c.clocked("b", "a", "cb", "cn")  # master held while CLK is high
        c.clocked("a", "s", "cb", "cn")  # slave: s = not a = D while CLK is high
        if reset:
            c.gate(("s", "s", "RESET_B"), "t")  # NAND: t = 1 in reset, so s held at 0
        else:
            c.inv("s", "t")
        c.clocked("t", "s", "cn", "cb")  # slave held while CLK is low
        c.inv("t", "Q")  # Q = not t = s = D

    flop("dfxtp_1", False)
    flop("dfrtp_1", True)

    # A clock gate: GATE latched while CLK is low, ANDed with CLK.
    c = Cell("dlclkp_1", ["CLK", "GATE"], ["GCLK"], {"GCLK": "clock gate"}, "clockgate")
    cells.append(c)
    c.inv("CLK", "cn")
    c.clocked("GATE", "a", "cn", "CLK")  # a = not GATE while CLK is low
    c.inv("a", "en")
    c.clocked("en", "a", "CLK", "cn")  # held while CLK is high
    c.gate(("s", "en", "CLK"), "gn")
    c.inv("gn", "GCLK", 2)

    # Physical cells: no logic.
    for name, pins in (
        ("tapvpwrvgnd_1", []),
        ("fill_1", []),
        ("fill_2", []),
        ("fill_4", []),
        ("fill_8", []),
    ):
        cells.append(Cell(name, pins, [], {}, "physical"))
    for x in (4, 8):
        c = Cell(f"decap_{x}", [], [], {}, "physical")
        cells.append(c)
        c.fet("n", "VSS", "VDD", "VSS", R.WN * x)
        c.fet("p", "VDD", "VSS", "VDD", R.WP * x)
    c = Cell("diode_2", ["DIODE"], [], {}, "physical")
    cells.append(c)
    c.lines.append(f"D1 VSS DIODE ptm22_ndiode area={R.WN * R.WN * 4}e-18")
    return cells


if __name__ == "__main__":
    cells = build()
    head = [
        f"* {LIB}: ptm22's standard cells, transistor netlists. Made by tools/cells.py.",
        "* Devices ptm22_nfet and ptm22_pfet: .lib ptm22.lib tt (or ss, ff).",
        "* ptm22_ndiode: an antenna diode.",
        ".model ptm22_ndiode d (is=1e-17 n=1.0)",
        "",
    ]
    out = ROOT / f"libs.ref/{LIB}/spice/{LIB}.spice"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(head) + "\n".join(cell.spice() for cell in cells))
    table = {
        cell.name: {
            "kind": cell.kind,
            "inputs": cell.inputs,
            "outputs": cell.outputs,
            "function": cell.function,
            "devices": sum(1 for line in cell.lines if line.startswith("M")),
        }
        for cell in cells
    }
    (ROOT / f"libs.ref/{LIB}/cells.json").write_text(json.dumps(table, indent=1) + "\n")
    print(f"{len(cells)} cells, {sum(t['devices'] for t in table.values())} transistors -> {out.relative_to(ROOT)}")
