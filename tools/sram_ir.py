"""IR drop on the bank's power grid: VDD, VDDA and VSS as drawn, fed from
the macro's M5 power pins, loaded by the currents the post-layout simulation
draws. Run where KLayout and ngspice are, from the repository's top folder,
after `sram_periph_layout.py bank ROWS COLS` and `sram_pex.py`:

    python3 tools/sram_ir.py [rows cols] [corner ...]     (64 128, tt ff by default)

The grid: each net's metal (M1 to M5, from the LVS database: the shapes
LVS put on the net) is cut into rectangles; along each, a resistor chain
through every point something lands on (a via, a contact, a neighbouring
piece), the sheet resistance times the run over the width; each via cut its
resistance. The pins hold their voltage either along their whole length
(the design's grid lands on them all along) or only at their two ends (the
bound, with nothing landing along them).

The load: the post-layout bench (sram_bank_ctl.py), with each part's supply
pins on a source of its own, so its current is measured apart: the control,
the precharge, the group under test's sense amplifier and data bit (times the
groups: they all fire at once), the row's decoder and driver, the cells. Each
part's current enters the grid at that block's contacts on the net, spread
evenly; the row's and the cells' at the row under test, which is taken as
the worst row for the grid. The grid is resistive only: with no decoupling,
the peak (a 10 ps average) is a bound; the average over a cycle at the
fastest rate is the static drop.

It writes build/sram/ir_{rows}x{cols}.json.
"""

import json
import re
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spl
from scipy.sparse.csgraph import connected_components

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rules as R  # noqa: E402
import sram_layout as SL  # noqa: E402
import sram_periph_layout as PL  # noqa: E402
import sram_pex as PX  # noqa: E402

db = SL.db
NETS = ("VDD", "VDDA", "VSS")
METALS = ["M1", "M2", "M3", "M4", "M5"]
CUTS = {c[0]: (c[1], c[2], c[7]) for c in R.CUTS}  # name: below, above, ohm
STEP = 1000  # nm: two pieces of one shape side by side are joined every this
BIN = 2000  # nm: the lookup's bins
R_MIN = 1e-3  # ohm: points at one place
K = 3
SMOOTH = 10  # ps: the peak's averaging

# The bench's parts, by their elements' names.
PARTS = [("ctl", r"^(xctl|MXPD)"), ("pre", r"^(MPW|MPB|MPG|MPRB)"), ("grp", r"^(xg|xdb)$"),
         ("row", r"^M(XRN|XWD|XRRN|XRWD)"), ("cells", r"^(xc\d|xw\d|MRP|MRD)")]
# Where each part sits: the block whose contacts its current enters at.
WHERE = {"ctl": "control", "oth": "control", "pre": "colperiph", "grp": "colperiph", "row": "rowdrv", "cells": "array"}
BLOCKS = {"ptm22_sram__control": "control", "ptm22_sram__rowdrv": "rowdrv", "ptm22_sram__colperiph": "colperiph"}


# ---- the load ----

def split_supplies(deck):
    """Puts each part's supply pins on a 0 V source of its own; returns the
    deck and the (part, net) pairs."""
    out, depth, used = [], 0, set()
    for line in deck.split("\n"):
        low = line.strip().lower()
        if low.startswith(".subckt"):
            depth += 1
        elif low.startswith(".ends"):
            depth -= 1
        elif depth == 0 and line[:1] in ("M", "m", "X", "x"):
            tok = line.split()
            part = next((p for p, rx in PARTS if re.match(rx, tok[0])), "oth")
            last = 5 if tok[0][0] in "Mm" else len(tok) - 1
            for i in range(1, min(last, len(tok))):
                if tok[i] in NETS:
                    used.add((part, tok[i]))
                    tok[i] = f"{tok[i]}_{part}"
            line = " ".join(tok)
        out.append(line)
    used = sorted(used)
    src = [f"vmc_{p}_{n.lower()} {n} {n}_{p} 0" if n != "VSS" else f"vmc_{p}_vss VSS_{p} VSS 0" for p, n in used]
    i = next(k for k, ln in enumerate(out) if ln.strip().lower() == ".control")
    return "\n".join(out[:i] + src + out[i:]), used


def currents(job):
    """One read or write at a corner: t (ps), the clock's edge, and each
    (part, net)'s current (A, drawn from VDD/VDDA, returned into VSS)."""
    corner, rows, cols, write = job
    import sram_bank_ctl as BC
    import sram_periph as S
    got = {}
    run0 = S.run

    def run(deck, files):
        deck, used = split_supplies(deck)
        probes = " ".join(f"i(vmc_{p}_{n.lower()})" for p, n in used)
        deck = re.sub(r"(wrdata @DIR@/w\.txt[^\n]*)", lambda m: m.group(1) + " " + probes, deck)
        out, data = run0(deck, files)
        got["used"], got["d"] = used, data["w.txt"]
        return out, data

    S.run = run
    try:
        t, v, names, vdd, vdda, t_end = BC.bank(corner, rows, cols, write, k=K, pex=BC.Pex(PL.OUT / f"pex_{rows}x{cols}.json"))
    finally:
        S.run = run0
    d = got["d"]
    cur = {f"{p}/{n}": d[:, 2 * (len(names) + i) + 1].tolist() for i, (p, n) in enumerate(got["used"])}
    t_clk = S.crossing(t, v["v(CLK)"], vdd / 2, True, 0)
    return {"corner": corner, "write": write, "t": t.tolist(), "t_clk": t_clk, "cur": cur, "vdd": vdd, "vdda": vdda}


def cycle_ps(corner, rows, cols, write):
    path = PL.OUT / f"bank_ctl_{rows}x{cols}_k{K}_pex_{corner}.json"
    r = json.loads(path.read_text())[0]
    return r["write_cycle_ps" if write else "read_cycle_ps"]


# ---- the grid ----

class Graph:
    def __init__(self):
        self.n = 0
        self.edges = []

    def node(self):
        self.n += 1
        return self.n - 1

    def edge(self, a, b, ohm):
        if a != b:
            self.edges.append((a, b, max(ohm, R_MIN)))


class Layer:
    """One net's shapes on one metal, as rectangles; each rectangle's points
    along its long side."""

    def __init__(self, region, rs):
        self.rs = rs
        self.boxes, self.pts, self.bins = [], [], {}
        for poly in region.merged().each():
            for piece in poly.decompose_trapezoids(0):
                b = piece.bbox()
                if b.width() <= 0 or b.height() <= 0:
                    continue
                k = len(self.boxes)
                self.boxes.append(b)
                self.pts.append([])
                for bx in range(b.left // BIN, b.right // BIN + 1):
                    for by in range(b.bottom // BIN, b.top // BIN + 1):
                        self.bins.setdefault((bx, by), []).append(k)

    def horizontal(self, k):
        b = self.boxes[k]
        return b.width() >= b.height()

    def put(self, k, x, y, node):
        self.pts[k].append((x if self.horizontal(k) else y, node))

    def at(self, x, y):
        return [k for k in self.bins.get((x // BIN, y // BIN), []) if self.boxes[k].contains(db.Point(x, y))]

    def attach(self, x, y, g):
        ks = self.at(x, y)
        if not ks:
            return None
        node = g.node()
        for k in ks:
            self.put(k, x, y, node)
        return node

    def join(self, g):
        """Pieces of one shape that touch: a shared point every STEP."""
        for k, b in enumerate(self.boxes):
            seen = set()
            for bx in range(b.left // BIN, b.right // BIN + 1):
                for by in (b.top // BIN, b.bottom // BIN):
                    for j in self.bins.get((bx, by), []):
                        seen.add(j)
            for by in range(b.bottom // BIN, b.top // BIN + 1):
                for bx in (b.left // BIN, b.right // BIN):
                    for j in self.bins.get((bx, by), []):
                        seen.add(j)
            for j in seen:
                if j <= k:
                    continue
                o = self.boxes[j]
                if o.bottom == b.top or o.top == b.bottom:  # one above the other
                    lo, hi = max(b.left, o.left), min(b.right, o.right)
                    y = b.top if o.bottom == b.top else b.bottom
                    pts = [(x, y) for x in self._along(lo, hi)]
                elif o.left == b.right or o.right == b.left:  # side by side
                    lo, hi = max(b.bottom, o.bottom), min(b.top, o.top)
                    x = b.right if o.left == b.right else b.left
                    pts = [(x, y) for y in self._along(lo, hi)]
                else:
                    continue
                for x, y in pts:
                    node = g.node()
                    self.put(k, x, y, node)
                    self.put(j, x, y, node)

    @staticmethod
    def _along(lo, hi):
        if hi < lo:
            return []
        if hi - lo <= STEP:
            return [(lo + hi) // 2]
        return list(range(lo + STEP // 2, hi, STEP))

    def chain(self, g):
        for k, b in enumerate(self.boxes):
            w = (b.height() if self.horizontal(k) else b.width())
            pts = sorted(self.pts[k])
            for (pa, a), (pb, b_) in zip(pts, pts[1:]):
                g.edge(a, b_, self.rs * (pb - pa) / w)


def cut_ids(report):
    orig = {}
    with open(report) as f:
        for k, line in enumerate(f):
            m = re.match(r"\s*L\((l\d+)(?: '(\d+)/(\d+)')?\)", line)
            if m and m.group(2):
                orig[(int(m.group(2)), int(m.group(3)))] = m.group(1)
            if line.startswith(" D(") or k > 400:
                break
    return {"CONT": orig[(6, 0)], **{v: orig[(SL.VIA[v], 0)] for v in ("V1", "V2", "V3", "V4")}}


def centers(region):
    return [(p.bbox().center().x, p.bbox().center().y) for p in region.each()]


class Grid:
    """One net: its resistor graph, its contacts (node, x, y), its pin."""

    def __init__(self, lvs, net, regs, pin):
        g = self.g = Graph()
        lay = {m: Layer(lvs.shapes_of_net(net, regs[m], True), PX.RS[m]) for m in METALS}
        for L in lay.values():
            L.join(g)
        self.missed = 0
        self.n_via = 0
        for v in ("V1", "V2", "V3", "V4"):
            lo, hi, ohm = CUTS[v]
            for x, y in centers(lvs.shapes_of_net(net, regs[v], True)):
                a, b = lay[lo].attach(x, y, g), lay[hi].attach(x, y, g)
                if a is None or b is None:
                    self.missed += 1
                    continue
                g.edge(a, b, ohm)
                self.n_via += 1
        self.contacts = []
        for x, y in centers(lvs.shapes_of_net(net, regs["CONT"], True)):
            a = lay["M1"].attach(x, y, g)
            if a is not None:
                self.contacts.append((a, x, y))
        # The pin: its pieces' nodes (held along the length), and its ends.
        px0, py0, px1, py1 = pin
        pinbox = db.Box(px0, py0, px1, py1)
        self.along, self.ends = set(), set()
        m5 = lay["M5"]
        for k, b in enumerate(m5.boxes):
            if not b.overlaps(pinbox):
                continue
            cy = (b.bottom + b.top) // 2
            for x in (max(b.left, px0), min(b.right, px1)):
                node = g.node()
                m5.put(k, x, cy, node)
                self.ends.add(node)
        for L in lay.values():
            L.chain(g)
        for k, b in enumerate(m5.boxes):
            if b.overlaps(pinbox):
                self.along.update(n for _, n in m5.pts[k])
        a, b, r = (np.array(x) for x in zip(*g.edges))
        n = g.n
        gc = 1.0 / r
        self.G = sp.coo_matrix((np.concatenate([gc, gc, -gc, -gc]), (np.concatenate([a, b, a, b]), np.concatenate([a, b, b, a]))),
                               shape=(n, n)).tocsr()
        self.n_res = len(r)

    def solver(self, fixed):
        """Drops at every node for injected currents: returns solve(I) and
        the nodes reached from the pin."""
        n = self.g.n
        fixed = np.array(sorted(fixed))
        _, comp = connected_components(self.G, directed=False)
        live = np.isin(comp, np.unique(comp[fixed]))
        free = np.where(live)[0]
        free = free[~np.isin(free, fixed)]
        idx = -np.ones(n, dtype=int)
        idx[free] = np.arange(len(free))
        lu = spl.splu(self.G[free][:, free].tocsc())

        def solve(inject):
            out = np.zeros(n)
            out[free] = lu.solve(inject[free])
            return out
        return solve, live


# ---- the analysis ----

def block_boxes(lvs):
    out = {}
    for inst in lvs.internal_top_cell().each_inst():
        name = re.sub(r"_\d+$", "", lvs.internal_layout().cell(inst.cell_index).name)
        if name in BLOCKS:
            out[BLOCKS[name]] = inst.bbox()
    return out


def where(boxes, x, y):
    for name, b in boxes.items():
        if b.contains(db.Point(int(x), int(y))):
            return name
    return "array"


def analyse(rows, cols, sims):
    gds = PL.OUT / "bank" / f"ptm22_sram__bank_{rows}x{cols}_lvs.gds"
    report = gds.with_suffix(".lvsdb")
    lvs = db.LayoutVsSchematic()
    lvs.read(str(report))
    ids = PX.layer_ids(report)
    ids.update(cut_ids(report))
    regs = {n: lvs.layer_by_name(lid) for n, lid in ids.items()}
    top = f"ptm22_sram__bank_{rows}x{cols}"
    nets = {}
    xref = lvs.xref()
    for cp in xref.each_circuit_pair():
        if cp.first() is not None and cp.first().name == top:
            for np_ in xref.each_net_pair(cp):
                if np_.first() is not None and np_.second() is not None and np_.second().name in NETS:
                    nets[np_.second().name] = np_.first()
    pins = json.loads((PL.OUT / "bank" / f"{top}_pins.json").read_text())["power"]
    boxes = block_boxes(lvs)
    groups = cols // 4
    result = {"blocks": {k: [b.left, b.bottom, b.right, b.top] for k, b in boxes.items()}, "nets": {}}
    for net in NETS:
        grid = Grid(lvs, nets[net], regs, pins[net]["rect"])
        info = {"resistors": grid.n_res, "vias": grid.n_via, "vias_unlanded": grid.missed, "contacts": len(grid.contacts)}
        cx = np.array([c[1] for c in grid.contacts])
        cy = np.array([c[2] for c in grid.contacts])
        cn = np.array([c[0] for c in grid.contacts])
        cb = np.array([where(boxes, x, y) for x, y in zip(cx, cy)])
        # The rows: the driver column's height, in bands of a row (the rows,
        # the spacer and the replica).
        arr = cb == "array"
        rd = boxes["rowdrv"]
        n_band = rows + 2
        band = np.clip(((cy - rd.bottom) * n_band) // rd.height(), 0, n_band - 1).astype(int)
        info["by_block"] = {b: int((cb == b).sum()) for b in sorted(set(cb))}
        for mode, fixed in (("along", grid.along), ("ends", grid.ends)):
            solve, live = grid.solver(fixed)
            info[f"unreached_{mode}"] = int((~live[cn]).sum())

            def unit(mask):
                inj = np.zeros(grid.g.n)
                if mask.sum():
                    np.add.at(inj, cn[mask], 1.0 / mask.sum())
                return solve(inj)[cn]
            u = {b: unit(cb == b) for b in ("control", "colperiph")}
            # The worst row for the row's and the cells' current: each band's
            # drop per amp at its own contacts.
            per = []
            for k in range(n_band):
                ur, ua = unit((cb == "rowdrv") & (band == k)), unit(arr & (band == k))
                per.append((max(ur.max(), ua.max()), k, ur, ua))
            worst = max(per, key=lambda p: p[0])
            u["rowdrv"], u["array"] = worst[2], worst[3]
            info[f"worst_row_{mode}"] = worst[1]
            info[f"ohm_{mode}"] = {b: round(float(u[b].max()), 3) for b in u}
            for sim in sims:
                key = f"{sim['corner']}_{'write' if sim['write'] else 'read'}"
                t = np.array(sim["t"])
                t_clk = sim["t_clk"]
                cyc = cycle_ps(sim["corner"], rows, cols, sim["write"])
                tt = np.arange(t_clk - 50, t[-1], 1.0)
                load = {b: np.zeros(len(tt)) for b in u}
                for pn, i in sim["cur"].items():
                    part, n = pn.split("/")
                    if n != net:
                        continue
                    ii = np.interp(tt, t, np.array(i)) * (groups if part == "grp" else 1)
                    b = WHERE[part]
                    if not (cb == b).any():  # no contacts of this net there: the nearest block's
                        info.setdefault("moved", []).append(f"{part} -> control")
                        b = "control"
                    load[b] += ii
                # Static: each block's charge in the access, over the cycle.
                avg = {b: float(np.trapezoid(load[b], tt) / cyc) for b in load}
                kern = np.ones(SMOOTH) / SMOOTH
                sm = {b: np.convolve(load[b], kern, mode="same") for b in load}
                drop_avg = sum(u[b] * avg[b] for b in u)
                M = np.stack([u[b] for b in u], axis=1)
                I = np.stack([sm[b] for b in u], axis=0)
                peak = np.zeros(len(cn))
                for s in range(0, len(tt), 200):
                    peak = np.maximum(peak, (M @ I[:, s:s + 200]).max(axis=1))
                info.setdefault(key, {})[mode] = {
                    "avg_ma": {b: round(avg[b] * 1e3, 3) for b in avg},
                    "peak_ma": {b: round(float(sm[b].max()) * 1e3, 3) for b in sm},
                    "static_mv": {b: round(float(drop_avg[cb == b].max()) * 1e3, 2) for b in u if (cb == b).any()},
                    "peak_mv": {b: round(float(peak[cb == b].max()) * 1e3, 2) for b in u if (cb == b).any()},
                }
        result["nets"][net] = info
        print(net, json.dumps({k: v for k, v in info.items() if not isinstance(v, dict) or k.startswith(("ohm", "by"))}), flush=True)
    return result


def main():
    args = [a for a in sys.argv[1:]]
    nums = [int(a) for a in args if a.isdigit()]
    rows, cols = (nums + [64, 128][len(nums):])[:2]
    corners = [a for a in args if a in R.CORNERS] or ["tt", "ff"]
    jobs = [(c, rows, cols, w) for c in corners for w in (False, True)]
    with Pool(len(jobs)) as pool:
        sims = pool.map(currents, jobs)
    res = analyse(rows, cols, sims)
    path = PL.OUT / f"ir_{rows}x{cols}.json"
    path.write_text(json.dumps(res, indent=1) + "\n")
    for net, info in res["nets"].items():
        for key, modes in info.items():
            if not isinstance(modes, dict) or "along" not in modes:
                continue
            for mode, r in modes.items():
                print(f"{net:5} {key:9} {mode:5}  static mV {r['static_mv']}  peak mV {r['peak_mv']}  avg mA {r['avg_ma']}")
    print(f"-> {path}")
    # A contact the metal does not reach (LVS may join it through diffusion or a
    # well) is a supply left to the silicon: an error.
    open_ = {net: info["unreached_along"] for net, info in res["nets"].items() if info["unreached_along"]}
    if open_:
        print(f"contacts with no metal path to the pin: {open_}")
        sys.exit(1)


if __name__ == "__main__":
    main()
