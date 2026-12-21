"""ptm22's native 8 KB two-port SRAM, ptm22_sram_1rw1r_2048x32n, drawn and
checked: four banks of the two-port macro ptm22_sram_1rw1r_512x32
(sram_dual.py) side by side in a row, one bank control per port and an
output mux per data bit, as 7nm-pdk's sram/banked.py builds its macros.
Run where KLayout is, from the repository's top folder:

    python3 tools/sram_banked.py blocks       the blocks alone: DRC and LVS each
    python3 tools/sram_banked.py [--once]     the macro: DRC, LVS, and LVS against
                                              three wrong schematics (--once: not those)

Writes build/sram/banked/: the blocks, ptm22_sram_1rw1r_2048x32n.gds (the
banks as the libs.ref cell, placed four times), its LVS copy (the banks'
arrays flat, as sram_dual.py checks them), the pin map and the wires'
geometry for sram_banked_char.py.

The ports and their behaviour are the interim block's (sram_block.py):
A0[10:9] and A1[10:9] pick the bank, A0[8:0] and A1[8:0] the word in it.
Only the addressed bank's EN goes high. Each port's bank control keeps the
bank of its last read in a 2-bit register, loaded only on a read (port 0:
EN0 high and WE0 low; port 1: EN1 high), so DOUT keeps the last word read
through idle cycles and port 0's writes, as the bank's own DOUT does.

    the top channel: port 1's lines to the banks' top pins (A1, EN1, DOUT1)
    port 1's logic  |  bank 0  |  bank 1  |  bank 2  |  bank 3
    port 0's logic  |  (the banks as drawn, port 0 down, port 1 up)
    the bottom channel: port 0's lines to the banks' bottom pins
    the pins: all 126 on M4 on the bottom edge, at the lower left corner

The left column holds each port's logic in rows of gate blocks (the
generator of sram_logic_layout.py): the bank control (bankctl: the clock,
the load condition, the 2-bit register with its hold mux, the bank enables
E<k> = EN & A[10:9]==k and the registered selects S<k>), and one output mux
per data bit (outmux: Y = OR_k(D<k> & S<k>), a NAND-NAND and two
inverters). A block's lines leave it on M4 risers to the port's channel.
Port 1's blocks are port 0's turned over.

The channels are M3 (64 nm pitch) and M5 (128 nm) tracks across the macro,
joined by M4 to the banks' pins, the blocks' risers and the pins: the
lines to banks 2 and 3, the bank enables and the lines every bank shares
(CLK, A, WE0, WM0, DIN0) on M5, the rest on M3. Port 1's pins run up the
left column on M4 to the top channel.

Supplies: M6 straps over the whole macro, each a pin (VDD, VSS, VDDA side
by side, every STRAP_PITCH): joined to the banks' M5 mains (both edges)
and to M5 lines over the logic rows. The banks' mains end at their
edges, so M5 bridges join them bank to bank, and the left column's VDD
and VSS to bank 0; the left column's VDDA straps (its logic has none) are
joined on M5 in its free middle and on M6 to a VDDA strap at bank 0's
edge. Each supply is one net inside the macro. M7 and M8 are left free
for the chip's grid.
"""

import json
import re
import shutil
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_drc  # noqa: E402
import sram_layout as SL  # noqa: E402
import sram_logic_layout as LG  # noqa: E402
import sram_periph_layout as PL  # noqa: E402

db = SL.db
ROOT = Path(__file__).resolve().parent.parent
OUT = SL.OUT / "banked"
NAME = "ptm22_sram_1rw1r_2048x32n"
BANK = "ptm22_sram_1rw1r_512x32"
BANK_CORE = "ptm22_sram__dual_128x128"  # the bank's own cell, under the libs.ref one
BANK_GDS = ROOT / "libs.ref/ptm22_sram/gds" / f"{BANK}.gds"
BANK_LEF = ROOT / "libs.ref/ptm22_sram/lef" / f"{BANK}.lef"
BANK_SP = SL.OUT / "dual" / "ptm22_sram__dual_128x128_lvs.lvs.sp"  # the bank's schematic, as its LVS took it
KEEP = ("ptm22_sram__rowdrv_130", "ptm22_sram__colperiph_128", "ptm22_sram__colperiph_128n",
        "ptm22_sram__control0", "ptm22_sram__control1")  # kept as cells in the bank's LVS
BW, BH = 199308, 62214
D, Dev = LG.D, LG.Dev
M1H, V_END, V3_END = PL.M1H, PL.V_END, PL.V3_END
PITCH = LG.PITCH
GRID = 128  # M4's pitch: risers and pins on x = 64 + 128 k
PIN_X0, PIN_PITCH, PIN_H = 1088, 384, 400  # the pins: the interim block's places
MUX_W = 4608  # an output mux block's width
COLS = 12  # mux blocks across the left column
XB = 56192  # the left column's width: bank 0 starts here
ROW_GAP = 320  # between logic rows: a riser's via stack under a row
STRAP_W, STRAP_SP, STRAP_PITCH = 768, 512, 24960  # the M6 supply straps: width, space, a triplet's pitch
PWR_LINE = 256  # the M5 supply lines over the logic rows
BANK_MAINS = {"VSS": [(300, 1100), (61114, 61914)], "VDD": [(1400, 2200), (60014, 60814)],
              "VDDA": [(2500, 3300), (58914, 59714)]}  # the bank's M5 supply lines, bank y

PINS = (["CLK", "EN0", "WE0"] + [f"WM0[{m}]" for m in range(4)] + [f"A0[{i}]" for i in range(11)]
        + [f"DIN0[{i}]" for i in range(32)] + [f"DOUT0[{i}]" for i in range(32)] + ["EN1"]
        + [f"A1[{i}]" for i in range(11)] + [f"DOUT1[{i}]" for i in range(32)])


def flat(n):
    """A pin's name in the schematic and the layout's labels: A0[3] -> A0_3."""
    return n.replace("[", "_").replace("]", "")


def pin_x(n):
    return PIN_X0 + PIN_PITCH * PINS.index(n)


# ---------------------------------------------------------------------------
# The blocks.

SMALL = (360, 240)


def bankctl_columns(port):
    """Port 0's has WE: it loads the register on a read only. top, bottom: the
    two pairs' columns; the ports' gates are in the bottom pair."""
    top, bot = [], []
    bot += LG.inv_cols("CLK", "CKB", 540, 360)
    top += LG.inv_cols("CKB", "CK", 540, 360)
    if port == 0:
        bot += LG.inv_cols("WE", "WEB", *SMALL)
        bot += LG.nand_cols(["EN", "WEB"], "LDB", 360, 360, "LDB")
    else:
        bot += LG.inv_cols("EN", "LDB", *SMALL)
    bot += LG.inv_cols("LDB", "LD", *SMALL)
    for b in range(2):
        a = f"A{9 + b}"
        bot += LG.nand_cols([a, "LD"], f"N1_{b}", 360, 360, f"N1_{b}")
        bot += LG.inv_cols(a, f"AB{b}", *SMALL)
        # The hold mux: D = A when LD, else Q.
        top += LG.nand_cols([f"Q{b}", "LDB"], f"N2_{b}", 360, 360, f"N2_{b}")
        top += LG.nand_cols([f"N1_{b}", f"N2_{b}"], f"D{b}", 360, 360, f"D{b}")
        top += LG.ff_columns(f"D{b}", f"Q{b}", f"QB{b}", out=SMALL)
    for k in range(4):
        b1 = "A10" if k & 2 else "AB1"
        b0 = "A9" if k & 1 else "AB0"
        q1 = "Q1" if k & 2 else "QB1"
        q0 = "Q0" if k & 1 else "QB0"
        bot += LG.nand_cols(["EN", b1, b0], f"EB{k}", 480, 720, f"EB{k}")
        bot += LG.inv_cols(f"EB{k}", f"E{k}", 1440, 960)
        top += LG.nand_cols([q1, q0], f"SB{k}", 480, 480, f"SB{k}")
        top += LG.inv_cols(f"SB{k}", f"S{k}", 1080, 720)
    return top, bot


def bankctl_pins(port):
    return (["CLK", "EN"] + (["WE"] if port == 0 else []) + ["A9", "A10"] + [f"E{k}" for k in range(4)]
            + [f"S{k}" for k in range(4)])


def outmux_columns():
    top, bot = [], []
    for k in range(4):
        bot += LG.nand_cols([f"D{k}", f"S{k}"], f"N{k}", 240, 240, f"N{k}")
    bot += LG.inv_cols("YN", "Y", 1080, 720)
    top += LG.nand_cols(["N0", "N1", "N2", "N3"], "YP", 360, 600, "YP")
    top += LG.inv_cols("YP", "YN", 480, 320)
    return top, bot


OUTMUX_PINS = [f"D{k}" for k in range(4)] + [f"S{k}" for k in range(4)] + ["Y"]


def extent(cols):
    b = LG.Block("x", 10 ** 6)
    return b.row_pair(0, False, cols)


class OnGrid:
    """A grid x a block's port must not take. The generator checks
    port_blocked against a port's terminal and against the grid track it
    jogs to; only the track matters here (what blocks it is M4 above the
    block, not M2 in it), so this blocks only x's on the grid."""

    def __init__(self, x, origin):
        self.x, self.origin = x, origin

    def __rsub__(self, v):
        return v - self.x if (v + self.origin) % GRID == 0 else 10 ** 6


def block(name, width, top, bot, ports, globals_=(), pin_grid=None, port_blocked=(), power=(), n_tracks=None):
    """A two-pair block, ports all down (a port-1 block is placed turned
    over); its first pair's PMOS outer contacts at y 0."""
    if n_tracks is None:  # a first pass, to count the channel's tracks
        n_tracks = block(name, width, top, bot, ports, globals_, None, (), power, 400).n_tracks + 1
    b = LG.Block(name, width)
    b.pin_grid = pin_grid
    b.share = True
    b.joiner_near = True
    b.port_blocked = [OnGrid(x, pin_grid[0]) for x in port_blocked] if pin_grid else []
    b.globals = set(globals_)
    b.ports = [(n, "down") for n in ports]
    b.row_pair(0, False, top)
    yr = -D["track0"] - n_tracks * PITCH
    b.row_pair(yr - D["vss"], True, bot)
    b.power_stacks(power)
    b.route()
    b.n_tracks_used = n_tracks
    return b


def finish(b, pins):
    """Labels for the block's own check: its pins and rails."""
    for net in pins:
        if net in b.labels:
            x, y = b.labels[net]
            b.c.label(net, x, y)
    b.c.label("VDD", 60, b.y(b.pairs[0], D["vdd"]))
    b.c.label("VSS", 60, b.y(b.pairs[0], D["vss"]))


def bankctl_width(port):
    top, bot = bankctl_columns(port)
    return -(-(max(extent(top), extent(bot)) + 256) // GRID) * GRID


def fixed_terms(top, bot, width):
    """x of the block's terminals that have one place (gate contacts)."""
    b = LG.Block("x", width)
    b.row_pair(0, False, top)
    b.row_pair(-5000, True, bot)
    return [t[1][0][0] for t in b.terms if len(t[1]) == 1]


def bankctl_power(port, bx=0, avoid=(), offset=0):
    """x of the supply stacks along the control: about every 20 tracks, on
    the riser grid, where no gate contact's stub must pass, off the x's in
    avoid (the pins that run up past it)."""
    w = bankctl_width(port)
    fixed = fixed_terms(*bankctl_columns(port), w)
    xs = []
    for want in range(64 + (20 + offset) * GRID, w - 256, 20 * GRID):
        for d in sorted(range(-8, 9), key=abs):
            x = want + d * GRID
            if (64 <= x <= w - 256 and all(abs(x - f) >= 112 for f in fixed) and x not in xs
                    and bx + x not in avoid):
                xs.append(x)
                break
    return xs


def mux_power(bx, avoid):
    """The mux block's supply stack: one grid x, near its middle."""
    fixed = fixed_terms(*outmux_columns(), MUX_W)
    for x in sorted(range(64 + 2 * GRID, MUX_W - 256, GRID), key=lambda x: abs(x - MUX_W // 2)):
        if bx + x not in avoid and all(abs(x - f) >= 112 for f in fixed):
            return x
    raise AssertionError("no place for the mux block's supply stack")


def make_bankctl(name, port, bx, avoid=()):
    """avoid: x's its supply stacks must not take (the pins that run past)."""
    w = bankctl_width(port)
    top, bot = bankctl_columns(port)
    for offset in (0, 1, -1, 2, -2, 3, -3, 4, -4, 5, -5):
        xs = bankctl_power(port, bx, avoid, offset)
        power = [(x, n) for x in xs for n in ("VDD", "VSS")]
        try:
            b = block(name, w, top, bot, bankctl_pins(port), (), None, (), power)
            break
        except AssertionError:
            continue
    else:
        raise AssertionError(f"{name}: no room for its supply stacks and ports")
    b.power_x = [bx + x for x in xs]
    finish(b, bankctl_pins(port))
    return b


def make_outmux(name, bx, s_ports, avoid=()):
    top, bot = outmux_columns()
    ports = [f"D{k}" for k in range(4)] + ["Y"] + ([f"S{k}" for k in range(4)] if s_ports else [])
    xp = mux_power(bx, avoid)
    b = block(name, MUX_W, top, bot, ports, [f"S{k}" for k in range(4)], None, (), [(xp, "VDD"), (xp, "VSS")])
    b.power_x = [bx + xp]
    finish(b, OUTMUX_PINS)
    return b


JOG_LEVELS = 4  # M3 levels under a row, for its ports' jogs to their risers


def allocate_jogs(b, bx, blocked, extra=(), extra_nets=()):
    """Each port of the block (an M2 straight down out of it) to a riser on
    a free M4 track: down to an M3 level under the block, along it to the
    track. Sets b.riser {net: the riser's x} and b.jog {net: (the port's x,
    the riser's x, level)}, block x's."""
    levels = []
    used = set()
    b.riser, b.jog = {}, {}
    for net, xl in sorted(b.port_x.items(), key=lambda t: t[1]):
        xm = bx + xl
        g0 = (xm - 64) // GRID * GRID + 64
        for g in sorted((g0 + d * GRID for d in range(-16, 18)), key=lambda g: abs(g - xm)):
            if g in blocked or g in used or (net in extra_nets and g in extra):
                continue
            a, e = min(xm, g) - V3_END, max(xm, g) + V3_END
            lv = next((i for i, L in enumerate(levels) if all(e + 32 <= a2 or a >= e2 + 32 for a2, e2 in L)), None)
            if lv is None:
                if len(levels) >= JOG_LEVELS:
                    continue
                levels.append([])
                lv = len(levels) - 1
            levels[lv].append((a, e))
            used.add(g)
            b.riser[net] = g - bx
            b.jog[net] = (xl, g - bx, lv)
            break
        else:
            raise AssertionError(f"{b.name}: no track for {net}'s riser")


def check_blocks():
    """Each block alone: DRC and LVS."""
    bad = 0
    tests = [("ptm22_sram__bk_ctl0", lambda: make_bankctl("ptm22_sram__bk_ctl0", 0, 0),
              bankctl_columns(0), bankctl_pins(0)),
             ("ptm22_sram__bk_ctl1", lambda: make_bankctl("ptm22_sram__bk_ctl1", 1, 0),
              bankctl_columns(1), bankctl_pins(1)),
             ("ptm22_sram__bk_mux", lambda: make_outmux("ptm22_sram__bk_mux", 0, False), outmux_columns(), OUTMUX_PINS),
             ("ptm22_sram__bk_muxs", lambda: make_outmux("ptm22_sram__bk_muxs", 0, True), outmux_columns(), OUTMUX_PINS)]
    for name, make, (top, bot), pins in tests:
        b = make()
        nl = LG.device_netlist(name, pins + ["VDD", "VSS"], [top, bot])
        drc, lvs = PL.check(b.c, nl)
        h = b.top - b.bot
        n_dev = 2 * (len(top) + len(bot))
        ok = drc == "clean" and lvs == "match"
        bad += not ok
        print(f"{name:22} {b.width} x {h} nm, {n_dev} transistors, {b.n_tracks} tracks   DRC: {drc}   LVS: {lvs}", flush=True)
    return bad == 0


# ---------------------------------------------------------------------------
# The bank's pins, from its LEF.

def bank_pins():
    """{pin: (layer, (x0, y0, x1, y1))} in nm, the bank's own frame."""
    pins, name, layer = {}, None, None
    for line in BANK_LEF.read_text().splitlines():
        f = line.split()
        if not f:
            continue
        if f[0] == "PIN":
            name = f[1]
        elif f[0] == "END" and len(f) > 1 and f[1] == name:
            name = None
        elif f[0] == "OBS":
            name = None
        elif f[0] == "LAYER":
            layer = f[1]
        elif f[0] == "RECT" and name and name not in ("VDD", "VDDA", "VSS") and name not in pins:
            pins[name] = (layer, tuple(round(float(v) * 1000) for v in f[1:5]))
    return pins


BANK_NET = {"CLK": "CLK", "WE0": "WE", "EN0": "EN", "EN1": "XEN"}


def bank_net(pin):
    """The bank's schematic's name of a pin's net."""
    if pin in BANK_NET:
        return BANK_NET[pin]
    m = re.fullmatch(r"(\w+?)\[(\d+)\]", pin)
    base, i = m.group(1), m.group(2)
    return {"A0": f"A{i}", "WM0": f"WM{i}", "DIN0": f"DIN{i}", "DOUT0": f"DOUT{i}", "A1": f"XA{i}",
            "DOUT1": f"DOUT1_{i}"}[base]


BANK_PIN_ORDER = (["CLK"] + [f"A0[{i}]" for i in range(9)] + ["WE0", "EN0"] + [f"WM0[{m}]" for m in range(4)]
                  + [f"DIN0[{i}]" for i in range(32)] + [f"DOUT0[{i}]" for i in range(32)]
                  + [f"A1[{i}]" for i in range(9)] + ["EN1"] + [f"DOUT1[{i}]" for i in range(32)])


def macro_net(pin, k):
    """The macro's net on bank k's pin."""
    if pin == "EN0":
        return f"E0_{k}"
    if pin == "EN1":
        return f"E1_{k}"
    m = re.fullmatch(r"DOUT([01])\[(\d+)\]", pin)
    if m:
        return f"B{m.group(1)}_{k}_{m.group(2)}"
    return flat(pin)


# ---------------------------------------------------------------------------
# The channels.

class Channel:
    """Tracks across the macro on M3 and M5, from y0 up; each net one track,
    nets that do not overlap sharing one (the left edge first), in two bands:
    band 0 (the nets with a pin) under band 1. Every vertical is M4, from
    below (a pin) or from above (a bank's pin, a block's riser). Two nets'
    verticals within a pitch of each other must be one from below that ends
    under the other, which comes from above: checked by check()."""

    def __init__(self, y0):
        self.y0 = y0
        self.nets = defaultdict(lambda: {"layer": "M3", "band": 0, "terms": []})
        self.through = set()  # x of pins that run up through the channel

    def add(self, net, x, layer=None, side="above", band=None):
        self.nets[net]["terms"].append((x, side))
        if layer:
            self.nets[net]["layer"] = layer
        if band is not None:
            self.nets[net]["band"] = band

    def xs(self, n):
        return [x for x, _ in self.nets[n]["terms"]]

    def assign(self):
        self.y, self.span = {}, {}
        base = self.y0
        self.n_M3 = self.n_M5 = 0
        for band in (0, 1):
            top = base
            for layer, pitch in (("M3", 64), ("M5", 128)):
                ends = []
                nets = sorted((n for n, v in self.nets.items() if v["layer"] == layer and v["band"] == band),
                              key=lambda n: min(self.xs(n)))
                for n in nets:
                    a, e = min(self.xs(n)) - 64, max(self.xs(n)) + 64
                    self.span[n] = (a, e)
                    i = next((i for i, end in enumerate(ends) if end + 2 * pitch <= a), None)
                    if i is None:
                        ends.append(e)
                        i = len(ends) - 1
                    else:
                        ends[i] = e
                    self.y[n] = base + pitch + i * pitch
                setattr(self, "n_" + layer, getattr(self, "n_" + layer) + len(ends))
                top = max(top, base + pitch * (len(ends) + 1))
            base = top + 64
        self.depth = base - self.y0
        return self.depth

    def check(self):
        v = []
        for n, d in self.nets.items():
            for x, side in d["terms"]:
                v.append((x, n, side))
        v += [(x, "@through", "through") for x in self.through]
        v.sort()
        for i, (xa, na, sa) in enumerate(v):
            for xb, nb, sb in v[i + 1:]:
                if xb - xa >= GRID:
                    break
                if na == nb:
                    continue
                ok = False
                if {sa, sb} == {"above", "below"}:
                    above, below = (na, nb) if sa == "above" else (nb, na)
                    ok = self.y[above] - self.y[below] >= 160
                assert ok, f"verticals of {na} ({sa}) and {nb} ({sb}) at {xa}, {xb}"

    def draw(self, c):
        for n, v in self.nets.items():
            a, e = self.span[n]
            w = 16 if v["layer"] == "M3" else 32
            c.m(v["layer"], a, self.y[n] - w, e, self.y[n] + w)
            for x in self.xs(n):
                c.cut("V3" if v["layer"] == "M3" else "V4", x, self.y[n])


class Macro:
    def __init__(self):
        self.c = SL.Cell(NAME)
        self.ly = self.c.layout
        self.top = self.c.cell
        self.verts = defaultdict(list)  # (net, x) -> [y]: M4 from the lowest to the highest
        self.wires = []  # (net, layer, x0, y0, x1, y1): the glue's wires, for the extraction
        self.power_lines = {}  # y -> net: the M5 supply lines over the logic rows
        self.terms = []  # (net, x, what, y): each vertical's far end, for the extraction

    def m(self, net, metal, x0, y0, x1, y1):
        self.c.m(metal, x0, y0, x1, y1)
        self.wires.append((net, metal, min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)))


def stack_m2_m4(mac, net, x, y, up):
    """From an M2 ending at y (a bank's pin, a block's port) to an M4 going
    on up (up) or down: M2 on past y, V2, an M3 pad, V3. Returns the V3's y."""
    s = 1 if up else -1
    yv = y + s * 120  # its M4 ends 76 off the edge: the bank has M4 at its edge by some pins
    mac.m(net, "M2", x - M1H, y - s * 100, x + M1H, yv + s * V_END)
    mac.c.cut("V2", x, yv)
    mac.m(net, "M3", x - V3_END, yv - M1H, x + V3_END, yv + M1H)
    mac.c.cut("V3", x, yv)
    return yv


def stack_label(mac, net, x, y, top_metal, text):
    """From top_metal at (x, y) down to an M1 pad with a label, for LVS's
    names: the vias and pads between."""
    order = ["M1", "M2", "M3", "M4", "M5", "M6"]
    vias = {"M2": "V1", "M3": "V2", "M4": "V3", "M5": "V4", "M6": "V5"}
    for m in order[1:order.index(top_metal) + 1]:
        mac.c.cut(vias[m], x, y)
    for m in order[:order.index(top_metal)]:
        h = {"M1": 16, "M2": 16, "M3": 16, "M4": 32, "M5": 32}[m]
        e = {"M1": 26, "M2": 26, "M3": 32, "M4": 44, "M5": 44}[m]
        if m in ("M2", "M4"):
            mac.m(net, m, x - h, y - e, x + h, y + e)
        else:
            mac.m(net, m, x - e, y - h, x + e, y + h)
    mac.c.label(text, x, y)


def layout(write=True):
    """Draws the macro; returns the Macro, the blocks placed and the geometry."""
    OUT.mkdir(parents=True, exist_ok=True)
    mac = Macro()
    pins = bank_pins()
    pin_xs = [pin_x(p) for p in PINS]
    through = ["CLK", "EN1"] + [p for p in PINS if p.startswith(("A1", "DOUT1"))]
    through_xs = [pin_x(p) for p in through]
    p0_xs = [pin_x(p) for p in PINS if p not in through]

    # The blocks of each port, the row nearest the channel first: a row's
    # risers pass over the rows nearer the channel, so its ports avoid
    # their risers and supply pads, and the pins that run up past them.
    rows = {}
    for port in (0, 1):
        # The pins that run up past the rows: port 1's and CLK. Port 0's
        # end in the bottom channel's band 0: there only the risers of nets
        # with a pin (band 0 too) must keep off them.
        avoid = set(through_xs)
        blocked = set(through_xs)
        extra = set(p0_xs) if port == 0 else set()
        ctl = make_bankctl(f"ptm22_sram__bk_ctl{port}", port, 0, avoid)
        allocate_jogs(ctl, 0, blocked | set(ctl.power_x), extra, ("CLK", "EN", "WE", "A9", "A10"))
        blocked |= {ctl.riser[n] for n in ctl.riser} | set(ctl.power_x)
        layout_rows = [(0, [(ctl, 0)])]
        n3 = 32 - 2 * COLS  # the last row's, at the right end
        spec = [(1, list(range(COLS)), COLS - 2), (2, list(range(COLS)), COLS - 1),
                (3, list(range(COLS - n3, COLS)), COLS - n3)]
        for r, cols, s_col in spec:
            row = []
            for c in cols:
                bx = c * MUX_W
                b = make_outmux(f"ptm22_sram__bk_mux{port}_r{r}c{c}", bx, c == s_col, avoid)
                row.append((b, bx))
            # The row's supply pads first: its own risers keep off them too.
            pads = {x for b, _ in row for x in b.power_x}
            taken = set()
            for b, bx in row:
                allocate_jogs(b, bx, blocked | pads | taken, extra, ("Y",))
                taken |= {bx + x for x in b.riser.values()}
            blocked |= taken | pads
            layout_rows.append((r, row))
        rows[port] = layout_rows
    # The bits: row 1's blocks first, then row 2's, then row 3's.
    for port in (0, 1):
        order = []
        for r in (1, 2, 3):
            order += [(b, bx) for rr, row in rows[port] if rr == r for b, bx in row]
        assert len(order) == 32
        for i, (b, _) in enumerate(order):
            b.bit = i
        rows[port + 10] = order

    # Heights, and the rows' places.
    def h(row):
        return max(b.top - b.bot for b, _ in row)

    # The bottom channel first: its nets and their layers.
    bot = Channel(0)
    topc = Channel(0)
    shared0 = ["CLK", "WE0"] + [f"A0[{i}]" for i in range(9)] + [f"WM0[{m}]" for m in range(4)] + [f"DIN0[{i}]" for i in range(32)]
    shared1 = [f"A1[{i}]" for i in range(9)]
    for p in shared0:
        bot.add(flat(p), pin_x(p), "M5", "below")
    for p in ["EN0", "A0[9]", "A0[10]"] + [f"DOUT0[{i}]" for i in range(32)]:
        bot.add(flat(p), pin_x(p), None, "below")
    for p in shared1:
        topc.add(flat(p), pin_x(p), "M5", "below")
    for p in ["CLK", "EN1", "A1[9]", "A1[10]"] + [f"DOUT1[{i}]" for i in range(32)]:
        topc.add(flat(p), pin_x(p), None, "below")
    bot.through = set(through_xs) - {pin_x("CLK")}  # CLK runs on up too: kept clear by the rows
    # The banks' pins.
    for k in range(4):
        bx = XB + k * BW
        for p in BANK_PIN_ORDER:
            ch = bot if p in shared0 or p in ("EN0",) or p.startswith("DOUT0") else topc
            n = macro_net(p, k)
            layer, (x0, _, x1, _) = pins[p]
            x = bx + (x0 + x1) // 2
            lay = None
            if p in ("EN0", "EN1") or (p.startswith("DOUT") and k >= 2):
                lay = "M5"
            if p.startswith("DOUT") and k < 2:
                lay = "M3"
            ch.add(n, x, lay, "above" if ch is bot else "below")
    # The blocks' risers.
    for port, ch in ((0, bot), (1, topc)):
        p = str(port)
        for r, row in rows[port]:
            for b, bx in row:
                if b.name.startswith("ptm22_sram__bk_ctl"):
                    names = {"CLK": "CLK", "EN": f"EN{p}", "WE": "WE0", "A9": f"A{p}_9", "A10": f"A{p}_10"}
                    names.update({f"E{k}": f"E{p}_{k}" for k in range(4)})
                    names.update({f"S{k}": f"S{p}_{k}" for k in range(4)})
                    for n, x in b.riser.items():
                        ch.add(names[n], bx + x, "M5" if re.fullmatch(r"E\d", n) else None,
                               "above" if port == 0 else "below")
        for i, (b, bx) in enumerate(rows[port + 10]):
            for n, x in b.riser.items():
                if n == "Y":
                    net = f"DOUT{p}_{i}"
                elif n.startswith("D"):
                    net = f"B{p}_{n[1]}_{i}"
                else:
                    net = f"S{p}_{n[1]}"
                ch.add(net, bx + x, None, "above" if port == 0 else "below")
    # The bottom channel's band 1: the nets with no pin.
    for n in bot.nets:
        bot.nets[n]["band"] = 1 if re.match(r"(B0_|E0_|S0_)", n) else 0
    d_bot = bot.assign()
    d_top = topc.assign()
    # The y's: pins at 0, the bottom channel above them, the banks, the
    # top channel.
    y_c0 = 640  # the bottom channel's lower edge
    yb = y_c0 + d_bot + 320  # the banks' bottom edge
    yt = yb + BH
    y_t0 = yt + 320
    height = y_t0 + d_top + 256
    height = -(-height // 16) * 16
    width = XB + 4 * BW
    bot.y0 = y_c0
    bot.assign()
    topc.y0 = y_t0
    topc.assign()
    bot.check()
    topc.check()
    # The bottom channel's tracks count up from y_c0; the banks' and blocks'
    # verticals come down to them, the pins' up.

    # Place the banks.
    mac.ly.read(str(BANK_GDS))
    bank_cell = mac.ly.cell(BANK)
    for k in range(4):
        mac.top.insert(db.CellInstArray(bank_cell.cell_index(), db.Trans(XB + k * BW, yb)))

    # The banks' pins down (port 0) and up (port 1) to the channels.
    for k in range(4):
        bx = XB + k * BW
        for p in BANK_PIN_ORDER:
            layer, (x0, y0, x1, y1) = pins[p]
            x = bx + (x0 + x1) // 2
            n = macro_net(p, k)
            down = y0 == 0
            ch = bot if down else topc
            if layer == "M2":
                yv = stack_m2_m4(mac, n, x, yb if down else yt, not down)
                mac.verts[(n, x)] += [yv, ch.y[n]]
                mac.terms.append((n, x, f"bank{k}:{p}", yv))
            else:  # M4: into the pin
                mac.verts[(n, x)] += [yb + 200 if down else yt - 200, ch.y[n]]
                mac.terms.append((n, x, f"bank{k}:{p}", yb if down else yt))

    # The logic rows: port 0's up from yb, port 1's down from yt (turned over).
    blocks = []
    for port in (0, 1):
        edge = yb if port == 0 else yt
        ch = bot if port == 0 else topc
        s = 1 if port == 0 else -1
        y_edge = edge
        p = str(port)
        names_ctl = {"CLK": "CLK", "EN": f"EN{p}", "WE": "WE0", "A9": f"A{p}_9", "A10": f"A{p}_10"}
        names_ctl.update({f"E{k}": f"E{p}_{k}" for k in range(4)})
        names_ctl.update({f"S{k}": f"S{p}_{k}" for k in range(4)})
        bits = {id(b): i for i, (b, _) in enumerate(rows[port + 10])}
        for r, row in sorted(rows[port], key=lambda t: t[0]):
            hr = h(row)
            for b, bx in row:
                gds = SL.write(b.c, b.c.cell, OUT / "blocks" / f"{b.name}.gds")
                mac.ly.read(str(gds))
                cell = mac.ly.cell(b.name)
                if port == 0:
                    t = db.Trans(bx, y_edge - b.bot)  # its bottom on the row's edge
                else:
                    t = db.Trans(db.Trans.M0, bx, y_edge + b.bot)
                mac.top.insert(db.CellInstArray(cell.cell_index(), t))
                blocks.append((b, port, bx, t))
                # Risers: from each port's end down M2 to its M3 level, along
                # it to the riser's track, up or down M4 to the channel.
                for n, (xl, xr, lv) in b.jog.items():
                    if b.name.startswith("ptm22_sram__bk_ctl"):
                        net = names_ctl[n]
                    elif n == "Y":
                        net = f"DOUT{p}_{bits[id(b)]}"
                    elif n.startswith("D"):
                        net = f"B{p}_{n[1]}_{bits[id(b)]}"
                    else:
                        net = f"S{p}_{n[1]}"
                    yl = y_edge - s * (60 + 64 * lv)
                    xp, xq = bx + xl, bx + xr
                    mac.m(net, "M2", xp - M1H, y_edge + s * 50, xp + M1H, yl - s * V_END)
                    mac.c.cut("V2", xp, yl)
                    mac.m(net, "M3", min(xp, xq) - V3_END, yl - M1H, max(xp, xq) + V3_END, yl + M1H)
                    mac.c.cut("V3", xq, yl)
                    mac.verts[(net, xq)] += [yl, ch.y[net]]
                    mac.terms.append((net, xq, f"{b.name}:{n}", yl))
                # Supplies: the rails up to M5 lines over the row.
                ys = {}
                for xp, yr, net in getattr(b, "power", []):
                    ys[(bx + xp, y_edge + s * (yr - b.bot))] = net
                for (xm, ym), net in ys.items():
                    mac.c.cut("V3", xm, ym)
                    mac.m(net, "M4", xm - 32, ym - 44, xm + 32, ym + 44)
                    mac.c.cut("V4", xm, ym)
                    assert mac.power_lines.setdefault(ym, net) == net
            y_edge += s * (hr + ROW_GAP)
        if port == 0:
            top_of_port0 = y_edge
        else:
            bottom_of_port1 = y_edge
    assert top_of_port0 + 2000 < bottom_of_port1, "the logic rows do not fit beside the banks"
    for ym, net in mac.power_lines.items():
        mac.m(net, "M5", 0, ym - PWR_LINE // 2, XB - 256, ym + PWR_LINE // 2)

    # The pins: M4 up from the edge to their tracks.
    for p in PINS:
        n = flat(p)
        x = pin_x(p)
        ys = [0]
        if n in bot.nets:
            ys.append(bot.y[n])
        if n in topc.nets:
            ys.append(topc.y[n])
        mac.verts[(n, x)] += ys
        mac.terms.append((n, x, "pin", 0))
        mac.c.box(SL.METAL["M4"], x - 32, 0, x + 32, PIN_H, 2)
        mac.ly.cell(NAME).shapes(mac.ly.layer(SL.METAL["M4"], 5)).insert(db.Text(p, db.Trans(x, PIN_H // 2)))
        stack_label(mac, n, x, 240, "M4", n)
    # The verticals.
    for (n, x), ys in mac.verts.items():
        lo, hi = min(ys), max(ys)
        lo_e = 0 if lo == 0 else 44
        mac.m(n, "M4", x - 32, lo - lo_e, x + 32, hi + 44)
    bot.draw(mac.c)
    topc.draw(mac.c)
    for ch in (bot, topc):
        for n, v in ch.nets.items():
            a, e = ch.span[n]
            w = 16 if v["layer"] == "M3" else 32
            mac.wires.append((n, v["layer"], a, ch.y[n] - w, e, ch.y[n] + w))

    # The supply straps on M6: VDD, VSS, VDDA side by side.
    straps = []
    x = 1024
    while x + 3 * STRAP_W + 2 * STRAP_SP < width - 1024:
        for j, net in enumerate(("VDD", "VSS", "VDDA")):
            x0 = x + j * (STRAP_W + STRAP_SP)
            straps.append((net, x0, x0 + STRAP_W))
        x += STRAP_PITCH
    # A VDDA strap at bank 0's left edge (the left column's logic has no
    # VDDA: this one ties its VDDA straps to the banks').
    VDDA_EDGE = (XB + 2048, XB + 2048 + STRAP_W)
    straps.append(("VDDA", *VDDA_EDGE))
    straps.sort(key=lambda s: s[1])
    for net, x0, x1 in straps:
        mac.c.box(SL.METAL["M6"], x0, 0, x1, height, 2)
        mac.c.m("M6", x0, 0, x1, height)
        mac.ly.cell(NAME).shapes(mac.ly.layer(SL.METAL["M6"], 5)).insert(db.Text(net, db.Trans((x0 + x1) // 2, height // 2)))

        def v5(xa, xb, ya, yb_):
            # V5s where the strap crosses an M5 line of its net.
            for xv in range(xa + 16 + 28, xb - 16 - 28 + 1, 128):
                for yv in range(ya + 16 + 28, yb_ - 16 - 28 + 1, 128):
                    mac.c.cut("V5", xv, yv)
        # The banks' mains.
        for k in range(4):
            bx = XB + k * BW
            if bx + 1856 <= x0 and x1 <= bx + 197452:
                for ya, yb_ in BANK_MAINS[net]:
                    v5(x0, x1, yb + ya, yb + yb_)
        # The logic rows' lines.
        if x1 <= XB - 256:
            for ym, n in mac.power_lines.items():
                if n == net:
                    v5(x0, x1, ym - PWR_LINE // 2, ym + PWR_LINE // 2)
    # The supplies' names for LVS: an M1 label under a strap or a line.
    mid = (top_of_port0 + bottom_of_port1) // 2
    for j, net in enumerate(("VDD", "VSS", "VDDA")):
        s0 = next(s for s in straps if s[0] == net and s[2] <= XB - 256)
        xs = (s0[1] + s0[2]) // 2
        ys = mid + j * 600
        mac.c.box(SL.METAL["M5"], xs - 200, ys - 100, xs + 200, ys + 100)
        for xv in (xs - 64, xs + 64):
            mac.c.cut("V5", xv, ys)
        stack_label(mac, net, xs, ys, "M5", net)

    # The supplies joined inside the macro: each bank's mains end at its
    # edges, so without these the banks' VDD and VDDA would be islands
    # (joined only by a chip's grid).
    def v5_box(xa, xb, ya, yb_):
        for xv in range(xa + 16 + 28, xb - 16 - 28 + 1, 128):
            for yv in range(ya + 16 + 28, yb_ - 16 - 28 + 1, 128):
                mac.c.cut("V5", xv, yv)
    # bank to bank, every main
    for k in range(3):
        xa, xb = XB + k * BW + 197452 - 800, XB + (k + 1) * BW + 1856 + 800
        for net, mains in BANK_MAINS.items():
            for ya, yb_ in mains:
                mac.m(net, "M5", xa, yb + ya, xb, yb + yb_)
                # a strap over the gap (none on either bank alone) lands here
                for n2, x0, x1 in straps:
                    on_bank = any(XB + j * BW + 1856 <= x0 and x1 <= XB + j * BW + 197452 for j in range(4))
                    if n2 == net and xa <= x0 and x1 <= xb and not on_bank:
                        v5_box(x0, x1, yb + ya, yb + yb_)
    # VDD: the left column's straps to bank 0, at its VDD mains' height
    left = [s for s in straps if s[2] <= XB - 256]
    for ya, yb_ in BANK_MAINS["VDD"]:
        mac.m("VDD", "M5", left[0][1], yb + ya, XB + 1856 + 800, yb + yb_)
        for net, x0, x1 in left:
            if net == "VDD":
                v5_box(x0, x1, yb + ya, yb + yb_)
    # VSS: the left column's VSS lines that lie in a VSS main's height, on
    # into bank 0
    for ym, net in mac.power_lines.items():
        for ya, yb_ in BANK_MAINS.get(net, []):
            if yb + ya <= ym - PWR_LINE // 2 and ym + PWR_LINE // 2 <= yb + yb_:
                mac.m(net, "M5", XB - 512, ym - PWR_LINE // 2, XB + 1856 + 800, ym + PWR_LINE // 2)
    # VDDA: the left column's straps joined on M5 in the free middle, and to
    # the edge strap on M6 (no strap between them)
    yj = mid - 1600
    lv = [s for s in left if s[0] == "VDDA"]
    mac.m("VDDA", "M5", lv[0][1], yj - 128, lv[-1][2], yj + 128)
    for net, x0, x1 in lv:
        v5_box(x0, x1, yj - 128, yj + 128)
    mac.c.box(SL.METAL["M6"], lv[-1][1], yj - STRAP_W // 2, VDDA_EDGE[1], yj + STRAP_W // 2)

    box = [0, 0, width, height]
    mac.top.shapes(mac.ly.layer(SL.R.BOUNDARY[1], SL.R.BOUNDARY[2])).insert(db.Box(*box))
    geo = {"box": box, "yb": yb, "yt": yt, "XB": XB, "BW": BW, "straps": straps,
           "pins": {p: [pin_x(p) - 32, 0, pin_x(p) + 32, PIN_H] for p in PINS},
           "channels": {"bottom": {"y0": y_c0, "M3": bot.n_M3, "M5": bot.n_M5, "depth": d_bot},
                        "top": {"y0": y_t0, "M3": topc.n_M3, "M5": topc.n_M5, "depth": d_top}},
           "blocks": [(b.name, port, bx, list(t.disp.to_s().split(",")), t.is_mirror()) for b, port, bx, t in blocks],
           "wires": mac.wires, "verts": {f"{n}|{x}": [min(v), max(v)] for (n, x), v in mac.verts.items()}}
    geo["nets"] = {name: {n: {"layer": v["layer"], "y": ch.y[n], "span": ch.span[n]} for n, v in ch.nets.items()}
                   for name, ch in (("bottom", bot), ("top", topc))}
    geo["terms"] = mac.terms
    path = OUT / f"{NAME}.gds"
    if not write:
        return mac, blocks, geo, path
    (OUT / f"{NAME}_geo.json").write_text(json.dumps(geo) + "\n")
    opt = db.SaveLayoutOptions()
    opt.clear_cells()
    opt.add_cell(mac.top.cell_index())
    mac.ly.write(str(path), opt)
    return mac, blocks, geo, path


def lvs_copy(path):
    """The macro as LVS takes it: the banks' wrapper cells flattened into the
    top, inside the bank its array and wiring flat (as sram_dual.py's check
    has them), its blocks kept."""
    ly = db.Layout()
    ly.read(str(path))
    top = ly.top_cells()[0]
    wrap = ly.cell(BANK).cell_index()
    for inst in list(top.each_inst()):
        if inst.cell_index == wrap:
            inst.flatten(1)
    core = ly.cell(BANK_CORE)
    keep = {ly.cell(n).cell_index() for n in KEEP}
    for inst in list(core.each_inst()):
        if inst.cell_index not in keep:
            inst.flatten()
    out = path.with_name(path.stem + "_lvs.gds")
    opt = db.SaveLayoutOptions()
    opt.clear_cells()
    opt.add_cell(top.cell_index())
    ly.write(str(out), opt)
    return out


# ---------------------------------------------------------------------------
# The schematic.

BANK_SUB_PINS = ([bank_net(p) for p in BANK_PIN_ORDER] + ["VDD", "VDDA", "VSS"])


def netlist(blocks):
    """The macro's schematic: the bank's (as its LVS took it, its pins
    named), the blocks' (one subcircuit per drawn cell) and the top."""
    text = BANK_SP.read_text()
    head = f".subckt {BANK_CORE}\n"
    assert text.count(head) == 1
    text = text.replace(head, f".subckt {BANK_CORE} {' '.join(BANK_SUB_PINS)}\n")
    text = text.replace("\n.end\n", "\n")
    out = [text.rstrip()]
    t = [f".subckt {NAME} " + " ".join(flat(p) for p in PINS) + " VDD VDDA VSS"]
    for k in range(4):
        t.append(f"XBANK{k} " + " ".join(macro_net(p, k) for p in BANK_PIN_ORDER) + f" VDD VDDA VSS {BANK_CORE}")
    seen = set()
    bit = {0: 0, 1: 0}
    for b, port, bx, _ in blocks:
        p = str(port)
        if b.name.startswith("ptm22_sram__bk_ctl"):
            top, bot = bankctl_columns(port)
            pins = bankctl_pins(port)
            conn = {"CLK": "CLK", "EN": f"EN{p}", "WE": "WE0", "A9": f"A{p}_9", "A10": f"A{p}_10"}
            conn.update({f"E{k}": f"E{p}_{k}" for k in range(4)})
            conn.update({f"S{k}": f"S{p}_{k}" for k in range(4)})
        else:
            top, bot = outmux_columns()
            pins = OUTMUX_PINS
            i = int(b.bit)
            conn = {f"D{k}": f"B{p}_{k}_{i}" for k in range(4)}
            conn.update({f"S{k}": f"S{p}_{k}" for k in range(4)})
            conn["Y"] = f"DOUT{p}_{i}"
        if b.name not in seen:
            out.append(LG.device_netlist(b.name, pins + ["VDD", "VSS"], [top, bot]))
            seen.add(b.name)
        t.append(f"X{b.name[12:]} " + " ".join(conn[n] for n in pins) + f" VDD VSS {b.name}")
    t.append(f".ends {NAME}")
    return "\n".join(out + t) + "\n"


def lvs_run(gds, text, tag):
    """LVS in its own files (several run at once)."""
    import subprocess
    spice = gds.with_name(f"{gds.stem}.{tag}.sp")
    spice.write_text(text + ".end\n")
    report = gds.with_name(f"{gds.stem}.{tag}.lvsdb")
    done = subprocess.run(["klayout", "-b", "-r", str(SL.DECK_LVS), "-rd", f"input={gds}", "-rd", f"schematic={spice}",
                           "-rd", f"report={report}"], capture_output=True, text=True,
                          env={"QT_QPA_PLATFORM": "offscreen", "PATH": "/usr/bin:/bin"})
    said = (done.stdout + done.stderr).strip().splitlines()
    if "LVS match" in said:
        # The deck pairs the top's nets by how they connect, not by name: a
        # pin label on the wrong net still matches. Its paired nets' names
        # must agree too.
        lvs = db.LayoutVsSchematic()
        lvs.read(str(report))
        xr = lvs.xref()
        named, differ = 0, []
        for cp in xr.each_circuit_pair():
            a, b = cp.first(), cp.second()
            if not a or not b or a.name.upper() != NAME.upper():
                continue
            for pair in xr.each_net_pair(cp):
                x, y = pair.first(), pair.second()
                if x and y and x.name and y.name and not x.name.startswith("$") and not y.name.startswith("$"):
                    named += 1
                    if x.name.upper() != y.name.upper():
                        differ.append(f"{x.name}~{y.name}")
        if differ:
            return "mismatch (names: " + ", ".join(differ[:4]) + ")"
        return f"match ({named} named nets agree)"
    if "LVS mismatch" in said:
        return "mismatch"
    return "did not run: " + " | ".join(said[-3:])


def wrong_netlists(nl):
    """Three wrong schematics LVS must refuse."""
    line = next(l for l in nl.splitlines() if l.startswith("Xbk_mux0_") and " B0_0_0 " in f" {l} ")
    swapped = line.replace(" B0_1_0 ", " @ ").replace(" B0_2_0 ", " B0_1_0 ").replace(" @ ", " B0_2_0 ")
    assert swapped != line
    bad1 = nl.replace(line, swapped)
    assert nl.count(" E1_1 B1_1_0 ") == 1
    bad2 = nl.replace(" E1_1 B1_1_0 ", " E1_2 B1_1_0 ")
    first = nl.index(f".subckt {NAME} ")
    end = nl.index("\n", first)
    hdr = nl[first:end]
    # The pins A0[3] and A0[4] swapped: in the body, not the header (LVS
    # pairs the top's pins by their nets' names, not their order).
    stop = nl.index(".ends", end)
    body = nl[end:stop].replace(" A0_3 ", " @ ").replace(" A0_4 ", " A0_3 ").replace(" @ ", " A0_4 ")
    bad3 = nl[:end] + body + nl[stop:]
    assert bad3 != nl
    return [("port 0 bit 0's mux: banks 1 and 2 swapped", bad1), ("bank 1's EN1 on bank 2's enable", bad2),
            ("pins A0[3] and A0[4] swapped", bad3)]


def check(wrong=True, only_wrong=False):
    from concurrent.futures import ThreadPoolExecutor
    mac, blocks, geo, path = layout()
    flat_gds = lvs_copy(path)
    nl = netlist(blocks)
    jobs = [("LVS", nl)] + (wrong_netlists(nl) if wrong else [])
    if only_wrong:  # the negatives alone, for a changed test: the real one says nothing
        jobs = [("LVS (not run)", None)] + wrong_netlists(nl)
    with ThreadPoolExecutor(max_workers=len(jobs) + 1) as ex:
        f_drc = ex.submit(check_drc.drc, path)
        fs = [ex.submit(lvs_run, flat_gds, text, f"t{i}") if text is not None else None for i, (_, text) in enumerate(jobs)]
        counts, _ = f_drc.result()
        res = [f.result() if f is not None else "not run" for f in fs]
    drc = "DRC did not run" if counts is None else ("clean" if not counts else ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    b = geo["box"]
    ok = drc == "clean" and res[0].startswith("match") and all(r.startswith("mismatch") for r in res[1:])
    print(f"{NAME}  {b[2]} x {b[3]} nm   DRC: {drc}   LVS: {res[0]}   "
          + "; ".join(f"{what}: {r}" for (what, _), r in zip(jobs[1:], res[1:])), flush=True)
    return ok


if __name__ == "__main__":
    if sys.argv[1:2] == ["blocks"]:
        sys.exit(0 if check_blocks() else 1)
    if sys.argv[1:2] == ["layout"]:  # the layout and DRC only
        mac, blocks, geo, path = layout()
        counts, _ = check_drc.drc(path)
        print(geo["box"], geo["channels"], "DRC:", counts, flush=True)
        sys.exit(0)
    sys.exit(0 if check("--once" not in sys.argv, "--negatives" in sys.argv) else 1)
