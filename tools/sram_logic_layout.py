"""Static CMOS logic for the SRAM's periphery, drawn from the rules: a small
generator of gate columns, and the blocks made with it.

    python3 tools/sram_logic_layout.py

Writes build/sram/<block>/<block>.gds and says what DRC and LVS found;
exits 1 if any is not clean.

The generator. A block is one or two row pairs and a routing channel
between them. A row pair is a PMOS row in an n-well and an NMOS row, the
VDD and VSS rails on M1 outside them; the second pair is the first turned
over, so the channel lies between their NMOS rows. A row pair is a line of
columns; a column is a PMOS over an NMOS, each one island with one gate, its
contacts on the outer side (away from the other) and the inner. A column's
two gates on one net share a poly line down the well's edge, contacted in
the gap; on two nets (a transmission gate) each has its own contact beside
its island. Inner contacts on one net are joined by M1 across the gap.
Outer contacts on the rail's net are strapped to the rail.

Everything else goes by M2 to the net's M3 track in the channel: one track
per net, each contact row, gate contact or joined pair a stub, the stubs'
places chosen so that no two come within an M2 pitch where they overlap.
A net can also leave the block: an M2 port from its track up through the
top edge or down through the bottom. Wells are tied at the block's left
end (n+ tap under VDD, p+ under VSS).

Blocks:

databit: one per group of four columns (3400 nm), under the group block:
the data-in flip-flop (transmission-gate master-slave, positive edge, on
the bank's CK and CKB), the write gates WG = NOR(DQ, WENB) and WGB =
NOR(DQB, WENB) to the group's write drivers, the output latch (two NOR2s
on the sense amp's DOUTN and DOUTP), and the DOUT driver.
"""

import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_drc  # noqa: E402
import sram_layout as SL  # noqa: E402
import sram_periph_layout as PL  # noqa: E402

OUT = SL.OUT
GL = PL.GL
M1H = PL.M1H
V_END = PL.V_END
C_END = PL.C_END
HP = SL.HP
DIFF_OVER = SL.DIFF_OVER
IMP_ENC = SL.IMP_ENC
WELL_ENC = SL.WELL_ENC
PITCH = 64  # M2 and M3 pitch
PIN_LEN = 100  # a macro pin's length in from the edge (a port that leaves downwards)

# Depths from the PMOS row's outer contacts, towards the NMOS row.
D = {"vdd": -64, "po": 0, "pg": 64, "pi": 128, "mid": 227, "ni": 326, "ng": 390, "no": 454, "vss": 518}
D["well0"], D["well1"] = -119, D["pi"] + DIFF_OVER + WELL_ENC  # n-well: to the gap's middle
D["imp1"] = D["vss"] + 45  # implants' far edge
D["track0"] = D["vss"] + 2 * PITCH  # the channel's first track
TAP_X = (20, 120)  # the taps, at the block's left
LEFT = 180  # the first column
RAIL_X = (40, 104)  # M2 joining the pairs' VDD and VSS rails
RAILS = {"p": "VDD", "n": "VSS"}


class Dev:
    def __init__(self, outer, gate, inner, w):
        self.outer, self.gate, self.inner, self.w = outer, gate, inner, w


class Block:
    def __init__(self, name, width):
        self.name, self.width = name, width
        self.c = SL.Cell(name)
        self.terms = []  # (net, [(x, (y of each V1))]): where a stub may go
        self.pairs = []  # (y0, s)
        self.ports = []  # (net, "up"/"down")
        self.globals = set()
        self.labels = {}
        self.blocked = []  # (x, y0, y1): M2 already there
        self.port_blocked = []  # x where a port must not leave (M2 outside the block there)
        self.port_x = {}
        # A port that leaves downwards is a macro's pin: with pin_grid (the
        # block's x origin in the macro, its x's sign there, the routing
        # tracks' pitch) its last PIN_LEN are jogged onto a track, pin_x.
        self.pin_grid = None
        self.pin_x = {}

    def on_grid(self, x):
        """The tracks either side of x (the block's own x), the nearer first; x itself if it is on one."""
        if not self.pin_grid:
            return [x]
        origin, sign, pitch = self.pin_grid
        at = origin + sign * x
        lo = at // pitch * pitch
        return [(g - origin) * sign for g in sorted({lo, lo if at == lo else lo + pitch}, key=lambda g: abs(g - at))]

    def y(self, pair, d):
        y0, s = pair
        return y0 - s * d

    def row_pair(self, y0, flip, columns, anchored=()):
        """Columns left to right; y0 the PMOS row's outer contacts; flip:
        the NMOS row above (the pair turned over)."""
        pair = (y0, -1 if flip else 1)
        self.pairs.append(pair)
        Y = lambda d: self.y(pair, d)  # noqa: E731
        c, W = self.c, self.width
        # Wells, implants, rails, taps.
        c.box("NWELL", 0, Y(D["well0"]), W, Y(D["well1"]))
        c.box("NIMP", 0, Y(D["well0"]), TAP_X[1] + IMP_ENC, Y(D["well1"]))
        c.box("PIMP", TAP_X[1] + IMP_ENC, Y(D["well0"]), W, Y(D["well1"]))
        c.box("PIMP", 0, Y(D["well1"]), TAP_X[1] + IMP_ENC, Y(D["imp1"]))
        c.box("NIMP", TAP_X[1] + IMP_ENC, Y(D["well1"]), W, Y(D["imp1"]))
        for rail, kind in (("vdd", "n"), ("vss", "p")):
            yr = Y(D[rail])
            c.m("M1", 0, yr - M1H, W, yr + M1H)
            c.box("DIFF", TAP_X[0], yr - 25, TAP_X[1], yr + 25)
            for x in PL.contacts_x(*TAP_X):
                c.contact(x, yr)
        x0 = LEFT
        # Anchored columns (x, column): placed where the line of columns
        # passes x, or at x if it ends short of it.
        anchored = sorted(anchored, key=lambda a: a[0])
        for col in columns:
            while anchored and anchored[0][0] <= x0:
                x0 = self.column(pair, x0, anchored.pop(0)[1])
            x0 = self.column(pair, x0, col)
        for x, col in anchored:
            x0 = self.column(pair, max(x0, x), col)
        assert x0 - 70 <= W, f"{self.name}: columns reach {x0 - 70}, the block is {W}"
        self.extents = getattr(self, "extents", []) + [x0]
        return x0

    def island(self, pair, kind, x0, dev):
        """An island, its contacts and M1 rows; outer contacts on the rail's
        net strapped to it; returns the contact xs."""
        Y = lambda d: self.y(pair, d)  # noqa: E731
        o, i = ("po", "pi") if kind == "p" else ("no", "ni")
        c = self.c
        ya, yb = sorted((Y(D[o]), Y(D[i])))
        c.box("DIFF", x0, ya - DIFF_OVER, x0 + dev.w, yb + DIFF_OVER)
        xs = PL.contacts_x(x0, x0 + dev.w)
        for d in (o, i):
            for x in xs:
                c.contact(x, Y(D[d]))
            c.m("M1", xs[0] - C_END, Y(D[d]) - M1H, xs[-1] + C_END, Y(D[d]) + M1H)
        rail = "vdd" if kind == "p" else "vss"
        span = (xs[0] - C_END + M1H, xs[-1] + C_END - M1H)  # where a V1 fits on the row
        if dev.outer == RAILS[kind]:
            ya, yb = sorted((Y(D[o]), Y(D[rail])))
            c.m("M1", xs[0] - C_END, ya - M1H, xs[-1] + C_END, yb + M1H)
        return span

    def column(self, pair, x0, col):
        Y = lambda d: self.y(pair, d)  # noqa: E731
        c = self.c
        p, n = col
        span = max(p.w, n.w)
        xp = self.island(pair, "p", x0, p)
        xn = self.island(pair, "n", x0, n)

        def poly_h(xa, xb, d):
            c.box("POLY", xa, Y(d) - GL / 2, xb, Y(d) + GL / 2)

        if p.gate == n.gate:
            xv = x0 + span + 41
            ya, yb = sorted((Y(D["pg"]), Y(D["ng"])))
            c.box("POLY", xv - GL / 2, ya - GL / 2, xv + GL / 2, yb + GL / 2)
            poly_h(x0 - SL.END_CAP, xv, D["pg"])
            poly_h(x0 - SL.END_CAP, xv, D["ng"])
            self.pad(xv, Y(D["mid"]), p.gate)
            nxt = xv + 89
        else:
            # Two gate contacts, an M2 pitch apart: their stubs run side by side.
            xg = {"p": x0 + p.w + 39}
            xg["n"] = max(x0 + n.w + 39, xg["p"] + PITCH)
            if n.w > p.w:
                xg["n"] = x0 + n.w + 39
                xg["p"] = max(xg["p"], xg["n"] + PITCH)
            for dev, d, k in ((p, "pg", "p"), (n, "ng", "n")):
                poly_h(x0 - SL.END_CAP, xg[k], D[d])
                self.pad(xg[k], Y(D[d]), dev.gate)
            nxt = max(xg.values()) + 89
        # Terminals: each a list of candidates (x, the ys of its V1s there).
        def row_c(span, y):
            return [(x, (y,)) for x in range(span[0], span[1] + 1, 8)]

        # Outer contacts: on one net (a transmission gate's), one stub through
        # both rows; else each its own.
        if p.outer == n.outer and p.outer not in RAILS.values():
            lo, hi = max(xp[0], xn[0]), min(xp[1], xn[1])
            self.terms.append((p.outer, [(x, (Y(D["po"]), Y(D["no"]))) for x in range(lo, hi + 1, 8)]))
        else:
            if p.outer != RAILS["p"]:
                self.terms.append((p.outer, row_c(xp, Y(D["po"]))))
            if n.outer != RAILS["n"]:
                self.terms.append((n.outer, row_c(xn, Y(D["no"]))))
        if p.inner == n.inner:
            # M1 across the gap where both rows are; the stub from either row.
            lo, hi = max(xp[0], xn[0]), min(xp[1], xn[1])
            if p.gate == n.gate:
                hi = min(hi, xv - C_END - M1H - 32)  # clear of the gate's contact in the gap
            xj = lo
            ya, yb = sorted((Y(D["pi"]), Y(D["ni"])))
            c.m("M1", xj - M1H, ya - M1H, xj + M1H, yb + M1H)
            self.terms.append((p.inner, row_c(xn, Y(D["ni"])) + row_c(xp, Y(D["pi"]))))
        else:
            self.terms.append((p.inner, row_c(xp, Y(D["pi"]))))
            self.terms.append((n.inner, row_c(xn, Y(D["ni"]))))
        return nxt

    def pad(self, x, y, net):
        self.c.poly_pad(x, y)
        self.c.m("M1", x - C_END, y - M1H, x + C_END, y + M1H)
        self.terms.append((net, [(x, (y,))]))

    def power_stacks(self, power):
        """power: (x, "VDD" or "VSS") where a grid strap passes: a via stack
        up to an M3 pad on each of that net's rails, kept clear by the
        router (call before route)."""
        self.power = []
        for x, net in power:
            for pair in self.pairs:
                ry = self.y(pair, D[net.lower()])
                self.blocked.append((x, ry, ry))
                self.c.cut("V1", x, ry)
                self.c.m("M2", x - M1H, ry - V_END, x + M1H, ry + V_END)
                self.c.cut("V2", x, ry)
                self.c.m("M3", x - PL.V3_END, ry - M1H, x + PL.V3_END, ry + M1H)
                self.power.append((x, ry, net))

    def crossing(self, net):
        """x where M2 crosses that net's rails (after route)."""
        ys = [self.y(p, D[net.lower()]) for p in self.pairs]
        return [x for x, y0, y1, _ in self.owners + [(x, a, e, "") for x, a, e in self.blocked]
                if any(y0 - 2 * V_END - 32 < yr < y1 + 2 * V_END + 32 for yr in ys)]

    def channel(self):
        """The tracks' y: between the pairs' NMOS rows (or under the only one)."""
        y0, s = self.pairs[0]
        return lambda k: y0 - s * (D["track0"] + k * PITCH)

    def route(self, nets_order=None):
        """Tracks, stubs, ports. A net on both pairs is split: its top
        terminals on a track in the channel's top part, its bottom ones on a
        track in the bottom part, the two joined by one M2 wherever it fits;
        so stubs from the two pairs never meet. Globals keep one track, in
        the middle."""
        c = self.c
        two = len(self.pairs) == 2

        def side(t):
            yv = t[1][0][1][0]
            return 0 if not two or abs(yv - self.pairs[0][0]) < abs(yv - self.pairs[1][0]) else 1

        nets = defaultdict(list)
        for t in self.terms:
            nets[t[0]].append(t)
        names = [n for n in (nets_order or sorted(nets)) if n in nets or n in self.globals]
        names += [n for n in sorted(nets) if n not in names]
        names += [n for n, _ in self.ports if n not in names]
        sides = {n: {side(t) for t in nets[n]} for n in names}
        split = [n for n in names if sides[n] == {0, 1} and n not in self.globals]

        def key(t):
            return (t[0], side(t)) if t[0] in split else t[0]

        # Track keys and their ranks: 0 the top part, 1 the middle (globals),
        # 2 the bottom part.
        keys, rank, members = [], {}, defaultdict(list)
        for t in self.terms:
            members[key(t)].append(t)
        for n in names:
            if n in split:
                for s in (0, 1):
                    keys.append((n, s))
                    rank[(n, s)] = 0.5 if s == 0 else 1.5  # next to the middle: their joins cross little
            else:
                keys.append(n)
                rank[n] = 1 if (n in self.globals or not sides[n]) else (0 if sides[n] == {0} else 2)

        def span(k):
            n = k[0] if isinstance(k, tuple) else k
            if n in self.globals:
                return 0, self.width
            xs = [x for t in nets[n] for x, _ in t[1]]
            if n in ("VDD", "VSS"):
                xs.append(0)
            if isinstance(k, tuple):  # the join may be out to the right
                xs.append(self.width)
            return min(xs) - 2 * PITCH, max(xs) + 2 * PITCH

        track = self.channel()
        slot, k0 = {}, 0
        share = getattr(self, "share", False)
        for r in (0, 0.5, 1, 1.5, 2):
            ends = []
            for k in sorted((k for k in keys if rank[k] == r), key=lambda k: span(k)[0]):
                a, e = span(k)
                i = next((i for i, end in enumerate(ends) if end < a), None) if share else None
                if i is None:
                    ends.append(e)
                    i = len(ends) - 1
                else:
                    ends[i] = e
                slot[k] = k0 + i
            k0 += len(ends)
        ty = {k: track(slot[k]) for k in keys}
        self.n_tracks = k0
        if two:
            y_far = self.y(self.pairs[1], D["vss"])
            assert all(abs(t - self.pairs[0][0]) + PITCH <= abs(y_far - self.pairs[0][0]) for t in ty.values()), "channel too narrow"

        used = list(self.blocked)  # (x, y0, y1) of M2 already placed
        owners = []
        xs_on = defaultdict(list)

        def free(x, ya, yb):
            sp = PITCH // 2  # M2 spacing, end to end
            return all(abs(x - u) >= PITCH or yb + V_END + sp <= u0 - V_END or ya - V_END >= u1 + V_END + sp for u, u0, u1 in used)

        def take(x, ya, yb, what):
            used.append((x, ya, yb))
            owners.append((x, ya, yb, what))

        top = max(self.y(p, d) for p in self.pairs for d in (D["well0"], D["imp1"]))
        bot = min(self.y(p, d) for p in self.pairs for d in (D["well0"], D["imp1"]))

        # The pairs' rails, joined up M2 at the left end, over the taps.
        if two:
            for k, rail in enumerate(("vdd", "vss")):
                x = RAIL_X[k]
                ys = [self.y(pr, D[rail]) for pr in self.pairs]
                for yv in ys:
                    c.cut("V1", x, yv)
                c.m("M2", x - M1H, min(ys) - V_END, x + M1H, max(ys) + V_END)
                take(x, min(ys), max(ys), rail)
                rn = rail.upper()
                for kk in keys:
                    if (kk[0] if isinstance(kk, tuple) else kk) == rn:
                        c.cut("V2", x, ty[kk])
                        xs_on[kk].append(x)

        # A port leaves from the pair nearest its way out; there, from the
        # terminal with the most room (not a gate contact, if it can).
        port_of = {}
        for net, way in self.ports:
            want = 0 if way == "up" else len(self.pairs) - 1
            ts = [t for t in nets[net] if side(t) == want] or nets[net]
            port_of[id(max(ts, key=lambda t: len(t[1])))] = way

        def stub(t):
            net, cands = t
            k = key(t)
            way = port_of.get(id(t))
            if len(nets[net]) < 2 and net not in self.globals and not way and net not in ("VDD", "VSS"):
                return  # one terminal and nowhere to go
            xp = None  # a pin's x, on a track
            for x, ys in cands:
                ya, yb = min(ys + (ty[k],)), max(ys + (ty[k],))
                if way == "up":
                    yb = top
                elif way == "down":
                    ya = bot
                if way and any(abs(x - b) < PITCH for b in self.port_blocked):
                    continue
                if way == "down" and self.pin_grid:
                    # Straight down if x is on a track; else down to PIN_LEN
                    # from the edge, across, and down the track.
                    xp = next((g for g in self.on_grid(x) if M1H <= g <= self.width - M1H
                               and not any(abs(g - b) < PITCH for b in self.port_blocked)
                               and (free(x, ya, yb) if g == x else
                                    free(x, bot + PIN_LEN + V_END, yb) and free(g, bot + V_END, bot + PIN_LEN + 2 * M1H - V_END))), None)
                    if xp is not None:
                        break
                elif free(x, ya, yb):
                    break
            else:
                xs = [x for x, _ in cands]
                near = [o for o in owners if min(xs) - PITCH < o[0] < max(xs) + PITCH]
                raise AssertionError(f"no room for a stub of {net}, x {min(xs)}..{max(xs)}; near: {near}")
            if xp is not None and xp != x:
                ya = bot + PIN_LEN + V_END
                take(xp, bot + V_END, bot + PIN_LEN + 2 * M1H - V_END, net + " pin")
                c.m("M2", xp - M1H, bot, xp + M1H, bot + PIN_LEN + 2 * M1H)
                c.m("M2", min(x, xp) - M1H, bot + PIN_LEN, max(x, xp) + M1H, bot + PIN_LEN + 2 * M1H)
            take(x, ya, yb, net)
            for yv in ys:
                c.cut("V1", x, yv)
            c.m("M2", x - M1H, ya - (0 if way == "down" and xp in (None, x) else V_END), x + M1H, yb + (0 if way == "up" else V_END))
            c.cut("V2", x, ty[k])
            xs_on[k].append(x)
            self.labels.setdefault(net, (x, ys[0]))
            if way:
                self.port_x[net] = x
                self.pin_x[net] = x if xp is None else xp

        def joiner(n):
            """One M2 from the top part's track to the bottom part's."""
            ta, tb = ty[(n, 0)], ty[(n, 1)]
            xs = [x for t in nets[n] for x, _ in t[1]]
            lo, hi = min(xs), max(xs)
            mid = (lo + hi) / 2
            # Keep out of where terminals' stubs may want to be, if it can.
            want = [(min(x for x, _ in t[1]) - PITCH, max(x for x, _ in t[1]) + PITCH) for t in self.terms]
            # Near the net's own terminals (a joiner far off drags both
            # tracks out to it: the control's address lines once ran the
            # strip's length and back), out of other terminals' way first.
            # A small block keeps them past the shorter pair, where there is room.
            if getattr(self, "joiner_near", False):
                lo_t, hi_t = min(xs), max(xs)
                cands = sorted(range(LEFT, self.width - PITCH + 1, 16),
                               key=lambda x: (not lo_t - 4 * PITCH <= x <= hi_t + 4 * PITCH, sum(a <= x <= e for a, e in want), abs(x - mid)))
            else:
                clear = min(self.extents) if two else self.width  # past here, only the longer pair has columns
                cands = sorted(range(LEFT, self.width - PITCH + 1, 16),
                               key=lambda x: (x < clear, sum(a <= x <= e for a, e in want), abs(x - mid)))
            ya, yb = sorted((ta, tb))
            x = next((x for x in cands if free(x, ya, yb)), None)
            if x is None:
                near = [o for o in owners if lo - PITCH < o[0] < hi + PITCH]
                raise AssertionError(f"no room to join {n}'s two tracks, x {lo}..{hi}; near: {near}")
            take(x, ya, yb, n + " joined")
            c.m("M2", x - M1H, ya - V_END, x + M1H, yb + V_END)
            for k in ((n, 0), (n, 1)):
                c.cut("V2", x, ty[k])
                xs_on[k].append(x)

        items = sorted(self.terms, key=lambda t: len(t[1]))
        # Gate contacts first (their place is fixed), then the ports (they
        # run furthest), then the joins of split nets, then the rest, the
        # most constrained first.
        for t in items:
            if len(t[1]) == 1 and id(t) not in port_of:
                stub(t)
        for t in items:
            if id(t) in port_of:
                stub(t)
        for n in split:
            joiner(n)
        for t in items:
            if len(t[1]) > 1 and id(t) not in port_of:
                stub(t)
        self.spans = {}
        for k, xs in xs_on.items():
            n = k[0] if isinstance(k, tuple) else k
            if n in self.globals:
                x0, x1 = 0, self.width - (48 if n in getattr(self, "global_cut", ()) else 0)
            else:
                x0, x1 = min(xs) - V_END, max(xs) + V_END
            c.m("M3", x0, ty[k] - M1H, x1, ty[k] + M1H)
            self.spans[k] = (x0, x1)
        self.tracks = ty
        self.top, self.bot = top, bot
        self.owners = owners
        return ty


def ff_columns(d, q, qb, ck="CK", ckb="CKB", wn=120, wp=180, wt=180, out=None):
    """A positive-edge master-slave flip-flop: D in, Q and QB (the slave's
    feedback node) out; its internal nets prefixed by q. out: (wp, wn) of
    the inverters that drive Q and QB and of the one that drives the slave,
    for a flip-flop with a load on its outputs."""
    m, mb, f1, s = f"{q}_m", f"{q}_mb", f"{q}_f1", f"{q}_s"
    op, on = out or (wp, wn)
    return [
        (Dev(d, ck, m, wp), Dev(d, ckb, m, wt)),  # master's input gate, open while CK is low
        (Dev("VDD", m, mb, op), Dev("VSS", m, mb, on)),
        (Dev("VDD", mb, f1, wp), Dev("VSS", mb, f1, wn)),
        (Dev(f1, ckb, m, wp), Dev(f1, ck, m, wt)),  # master's feedback, closed while CK is high
        (Dev(mb, ckb, s, wp), Dev(mb, ck, s, wt)),  # slave's input gate, open while CK is high
        (Dev("VDD", s, q, op), Dev("VSS", s, q, on)),
        (Dev("VDD", q, qb, op), Dev("VSS", q, qb, on)),
        (Dev(qb, ck, s, wp), Dev(qb, ckb, s, wt)),  # slave's feedback
    ]


def nor2_columns(a, b, y, x, wp=240, wn=120):
    """Y = NOR(A, B): PMOS VDD-A-x-B-Y, NMOS each Y to VSS."""
    return [(Dev("VDD", a, x, wp), Dev("VSS", a, y, wn)),
            (Dev(x, b, y, wp), Dev("VSS", b, y, wn))]


def inv_column(a, y, wp, wn):
    return [(Dev("VDD", a, y, wp), Dev("VSS", a, y, wn))]


DATABIT_PINS = ["DIN", "DOUT", "WG", "WGB", "DOUTN", "DOUTP", "CK", "CKB", "WENB", "VDD", "VSS"]


def databit_columns(invert=False):
    """invert: the sense amplifier's two outputs the other way round on the
    latch, so DOUT is the other way up."""
    flop = ff_columns("DIN", "DQ", "DQB") + inv_column("QLB", "DOUT", 405, 270)
    n, p = ("DOUTP", "DOUTN") if invert else ("DOUTN", "DOUTP")
    logic = (nor2_columns("DQ", "WENB", "WG", "X1") + nor2_columns("DQB", "WENB", "WGB", "X2")
             + nor2_columns(n, "QLB", "QL", "X3", 180) + nor2_columns(p, "QL", "QLB", "X4", 180))
    return flop, logic


def databit(name="ptm22_sram__databit", y0=0, n_tracks=None, port_blocked=(), wenb_port=False, invert=False):
    """The block, its first pair's PMOS outer contacts at y0; its ports kept
    off port_blocked. wenb_port: for a macro with byte write masks, where
    each byte has its own WENB: the line stops short of the next block, and
    an M2 at the block's right end brings it down to the bottom edge."""
    if n_tracks is None:  # a first pass, to count the channel's tracks
        n_tracks = databit(name, y0, 400, port_blocked, wenb_port, invert).n_tracks + 1
    b = Block(name, PL.GW)
    b.share = True
    b.port_blocked = list(port_blocked)
    flop, logic = databit_columns(invert)
    b.globals = {"CK", "CKB", "WENB"}
    b.ports = [("DIN", "down"), ("DOUT", "down"), ("WG", "up"), ("WGB", "up"), ("DOUTN", "up"), ("DOUTP", "up")]
    x_w = PL.GW - 96  # WENB's own way down, past the last column
    if wenb_port:
        b.global_cut = {"WENB"}
        b.blocked.append((x_w, -10 ** 7, 10 ** 7))
    b.row_pair(y0, False, logic)  # the nets that go up to the group block
    yr = y0 - D["track0"] - n_tracks * PITCH  # the second pair's VSS rail, under the channel
    b.row_pair(yr - D["vss"], True, flop)  # DIN and DOUT, down to the macro's edge
    b.route(["CK", "CKB", "WENB", "DIN", "DOUT", "WG", "WGB", "DOUTN", "DOUTP"])
    if wenb_port:
        yt = b.tracks["WENB"]
        b.c.m("M2", x_w - M1H, b.bot, x_w + M1H, yt + V_END)
        b.c.cut("V2", x_w, yt)
        b.port_x["WENB"] = x_w
    return b


def device_netlist(name, pins, columns_list):
    lines = [f".subckt {name} {' '.join(pins)}"]
    k = 0
    for cols in columns_list:
        for p, n in cols:
            lines.append(f"MP{k} {p.outer} {p.gate} {p.inner} VDD ptm22_pfet w={p.w}n l={GL}n")
            lines.append(f"MN{k} {n.outer} {n.gate} {n.inner} VSS ptm22_nfet w={n.w}n l={GL}n")
            k += 1
    lines.append(f".ends {name}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Gate builders: lists of columns.

def inv_cols(a, y, wp, wn, split=1440):
    """An inverter; wider than split, as parallel columns."""
    m = max(1, -(-wn // split))
    return [(Dev("VDD", a, y, round(wp / m)), Dev("VSS", a, y, round(wn / m))) for _ in range(m)]


def nand_cols(ins, y, wp, wn, tag):
    """NAND of ins: PMOS in parallel, NMOS in series from VSS (the first
    input at VSS, the last at Y)."""
    nodes = ["VSS"] + [f"{tag}_s{i}" for i in range(1, len(ins))] + [y]
    return [(Dev("VDD", a, y, wp), Dev(nodes[i], a, nodes[i + 1], wn)) for i, a in enumerate(ins)]


def chain_cols(a, y, widths, tag, first_p=None):
    """Inverters in a row: NMOS widths given, PMOS 1.5x (first_p for the first)."""
    out, node = [], a
    for i, wn in enumerate(widths):
        nxt = y if i == len(widths) - 1 else f"{tag}{i}"
        wp = first_p if (i == 0 and first_p) else round(1.5 * wn)
        out += inv_cols(node, nxt, wp, wn)
        node = nxt
    return out


# ---------------------------------------------------------------------------
# The bank's control: a strip under the bank, two row pairs.
#
# Bottom pair (inputs come up from the macro's pins): the input flip-flops
# (row address A0-A5, column address A6-A7, WE, EN), the clock drivers CK
# and CKB, the clock pulse and the word-line enable latch, the precharge
# line's driver chain. Top pair (outputs go up to the bank): the row
# predecoders PA0-7 (A0-A2) and PB0-7 (A3-A5), each a NAND4 with PREB and a
# driver; the replica row's RA the same with its address inputs tied high;
# the column selects RSB0-3 (read, low active) and WSEL0-3 (write); the
# write strobe WENB; and at the right end, under the replica column, the
# sense-enable chain from RBL and DONEN back to the latch.

G = {"latch": 360, "pre_chain": [180, 720, 2880, 11520], "pdec_n": 540, "pdec_p": 270,
     "pdec_inv_n": 720, "pdec_inv_p": 1080, "sae_chain": [180, 720, 2880], "sae_first_p": 720,
     "ck_n": 1440, "ck_p": 2160, "small_n": 120, "small_p": 180, "pulse_inv": 7,
     "ff_out": (360, 240), "ckl": (1080, 720)}
ADDR = [f"A{i}" for i in range(8)]
CTL_DOWN = ["CLK"] + ADDR + ["WE", "EN"]
CTL_UP = (["CK", "CKB", "WENB", "PREB", "RA", "SAE", "RBL"] + [f"PA{k}" for k in range(8)] + [f"PB{k}" for k in range(8)]
          + [f"RSB{k}" for k in range(4)] + [f"WSEL{k}" for k in range(4)])


PRE_DRIVERS = 8  # PREB's last stage, spread along the bank in this many drivers

# The two-port macro's second port (read only) has a control strip of its
# own, on the same clock: the address and EN flip-flops, the clock pulse and
# the enable latch, PREB, the predecoders and RA, the sense chain as the
# first port's; its column selects RSB0-3 are not gated by a write; its
# replica bitline's precharge is in the strip.
G1 = dict(G, rbl_pre=540)


def control_ports(rows=64, port=0, masks=0):
    """The strip's pins: those that go down to the macro's edge, those that
    go up to the bank. rows: 8 x 8 or 8 x 16 word lines; masks: byte write
    masks WM<m>, each with its own write strobe WENB<m>."""
    nb = (rows - 1).bit_length() - 3  # PB's address bits: 3 or 4
    addr = [f"A{i}" for i in range(3 + nb + 2)]
    pre = [f"PA{k}" for k in range(8)] + [f"PB{k}" for k in range(1 << nb)]
    if port == 1:
        return ["CLK"] + addr + ["EN"], ["PREB", "RA", "SAE", "RBL"] + pre + [f"RSB{k}" for k in range(4)]
    down = ["CLK"] + addr + ["WE", "EN"] + [f"WM{m}" for m in range(masks)]
    wen = [f"WENB{m}" for m in range(masks)] or ["WENB"]
    up = ["CK", "CKB"] + wen + ["PREB", "RA", "SAE", "RBL"] + pre + [f"RSB{k}" for k in range(4)] + [f"WSEL{k}" for k in range(4)]
    return down, up


def control_columns(width=None, rows=64, port=0, masks=0):
    """The bottom pair's columns, the top pair's, and the anchored ones: PREB's
    drivers, spread evenly along the strip (width; the sum of columns is the
    same either way)."""
    g = G1 if port else G
    s_n, s_p, L = g["small_n"], g["small_p"], g["latch"]
    down, _ = control_ports(rows, port, masks)
    nb = (rows - 1).bit_length() - 3
    # The strip's flip-flops: on a clock pair of their own (CKL, CKLB), so
    # the first port's long clock lines to the data blocks do not slow them;
    # their outputs driven hard: the address is what a word line waits for.
    bottom = []
    for a in down[1:]:
        bottom += ff_columns(a, f"{a}Q", f"{a}B", "CKL", "CKLB", out=g["ff_out"])
    bottom += inv_cols("CLK", "CKLB", *g["ckl"]) + inv_cols("CKLB", "CKL", *g["ckl"])
    if not port:
        bottom += inv_cols("CLK", "CKB", g["ck_p"], g["ck_n"])
        bottom += inv_cols("CLK", "CKI", 540, 360) + inv_cols("CKI", "CK", g["ck_p"], g["ck_n"])
    bottom += chain_cols("CLK", "D7", [s_n] * g["pulse_inv"], "D", first_p=s_p)
    # The pulse takes EN from its flip-flop's master (ENQ_f1), which has it at
    # the clock's edge and holds it while the clock is high; the slave's
    # output comes only after the pulse is over.
    bottom += nand_cols(["ENQ_f1", "D7", "CLK"], "SETN", L, L, "SETN")
    # The word-line enable latch, its node WLL kept to the latch: the clock
    # pulse is short, and must flip it with the line's load behind a buffer.
    bottom += nand_cols(["WLENB", "SETN"], "WLL", L, L, "WLEN")
    bottom += nand_cols(["WLL", "DONEN"], "WLENB", L, L, "WLENB")
    bottom += inv_cols("WLL", "WLLB", 540, 360) + inv_cols("WLLB", "WLEN", 1080, 720)
    # PREB: three stages here onto PREI, a line along the strip; the last
    # stage PRE_DRIVERS drivers along it, each driving PREB where it is, so
    # the precharge goes off along the whole bank at once.
    bottom += chain_cols("WLEN", "PREI", g["pre_chain"][:-1], "PC")
    wn = g["pre_chain"][-1] // PRE_DRIVERS
    width = width or 116318
    anchored = [(round((i + 0.5) * width / PRE_DRIVERS), inv_cols("PREI", "PREB", round(1.5 * wn), wn)[0])
                for i in range(PRE_DRIVERS)]
    top = []
    sense = chain_cols("RBL", "SAE", g["sae_chain"], "SC", first_p=g["sae_first_p"]) + inv_cols("SAE", "DONEN", s_p, s_n)
    if port:
        # The second port's strip is turned half a turn over the bank: its
        # left end is under that port's replica column and its row lines' bus.
        top += [(Dev("VDD", "PREB", "RBL", g["rbl_pre"]), Dev("VSS", "PREB", "RPD", 60))]  # the replica bitline's precharge
        top += sense

    def bit(name, on):
        return f"{name}Q" if on else f"{name}B"

    for grp, base, n in (("PA", 0, 3), ("PB", 3, nb)):
        if n == 4:
            # Sixteen lines: a NAND of four address bits and PREB is five in
            # series, and its line comes 100 ps after PA's. In two steps
            # instead: PX and PY, each of two bits, settled before PREB
            # rises; then a NAND3 of one of each and PREB, quicker than PA's.
            for half, lo in (("PX", base), ("PY", base + 2)):
                for k in range(4):
                    ins = [bit(f"A{lo}", k & 1), bit(f"A{lo + 1}", k >> 1 & 1)]
                    bottom += nand_cols(ins, f"{half}{k}N", L, L, f"{half}{k}") + inv_cols(f"{half}{k}N", f"{half}{k}", 540, 360)
            for k in range(16):
                top += nand_cols([f"PX{k & 3}", f"PY{k >> 2}", "PREB"], f"{grp}{k}N", g["pdec_p"], g["pdec_n"], f"{grp}{k}")
                top += inv_cols(f"{grp}{k}N", f"{grp}{k}", g["pdec_inv_p"], g["pdec_inv_n"])
            continue
        for k in range(1 << n):
            ins = [bit(f"A{base + i}", k >> i & 1) for i in range(n)] + ["PREB"]
            top += nand_cols(ins, f"{grp}{k}N", g["pdec_p"], g["pdec_n"], f"{grp}{k}")
            top += inv_cols(f"{grp}{k}N", f"{grp}{k}", g["pdec_inv_p"], g["pdec_inv_n"])
    top += nand_cols(["VDD", "VDD", "VDD", "PREB"], "RAN", g["pdec_p"], g["pdec_n"], "RA")
    top += inv_cols("RAN", "RA", g["pdec_inv_p"], g["pdec_inv_n"])
    # The column selects and the write strobes: in the top pair of a 64-row
    # strip; a 128-row one's top pair is full of predecoders, so they go in
    # the bottom pair, their lines up through the top one.
    sel = top if rows <= 64 else bottom
    ca, cb = f"A{3 + nb}", f"A{4 + nb}"
    for k in range(4):
        c6, c7 = bit(ca, k & 1), bit(cb, k >> 1 & 1)
        sel += nand_cols([c6, c7] + ([] if port else ["WEB"]), f"RS{k}N", L, L, f"RS{k}")
        sel += inv_cols(f"RS{k}N", f"RS{k}P", 540, 360) + inv_cols(f"RS{k}P", f"RSB{k}", g["ck_p"], g["ck_n"])
        if not port:
            sel += nand_cols([c6, c7, "WEQ", "PREB"], f"WS{k}N", g["pdec_p"], g["pdec_n"], f"WS{k}")
            sel += inv_cols(f"WS{k}N", f"WSEL{k}", g["pdec_inv_p"], g["pdec_inv_n"])
    if port:
        pass
    elif masks:
        for m in range(masks):
            sel += nand_cols(["WEQ", "WLEN", f"WM{m}Q"], f"WEN0_{m}", L, L, f"WEN{m}")
            sel += inv_cols(f"WEN0_{m}", f"WEN1_{m}", 540, 360) + inv_cols(f"WEN1_{m}", f"WENB{m}", 1080, 720)
    else:
        sel += nand_cols(["WEQ", "WLEN"], "WEN0", L, L, "WEN")
        sel += inv_cols("WEN0", "WEN1", 540, 360) + inv_cols("WEN1", "WENB", g["ck_p"], g["ck_n"])
    if not port:
        top += sense
    return bottom, top, anchored


def control(width, name="ptm22_sram__control", y0=0, n_tracks=None, power=(), rows=64, port=0, masks=0, port_blocked=(),
            pin_grid=None):
    """The control strip, width wide; its top pair's PMOS outer contacts at y0.
    power: (x, "VDD" or "VSS") where a grid strap comes down: a via stack up
    to an M3 pad on each of that net's rails, kept clear by the router.
    port_blocked: x where no port may leave (M2 outside the strip there).
    pin_grid: where the strip sits on the macro's routing tracks (see Block),
    so that its pins are on them."""
    if n_tracks is None:  # a first pass, to count the channel's tracks
        n_tracks = control(width, name, y0, 400, power, rows, port, masks, port_blocked, pin_grid).n_tracks + 1
    b = Block(name, width)
    b.pin_grid = pin_grid
    b.share = True
    b.joiner_near = True  # its split nets' joins by their terminals: short address lines
    b.port_blocked = list(port_blocked)
    bottom, top, anchored = control_columns(width, rows, port, masks)
    b.globals = set()
    down, up = control_ports(rows, port, masks)
    b.ports = [(n, "down") for n in down] + [(n, "up") for n in up]
    b.row_pair(y0, False, top)
    yr = y0 - D["track0"] - n_tracks * PITCH
    b.row_pair(yr - D["vss"], True, bottom, anchored)
    b.power_stacks(power)
    b.route()
    return b


def control_netlist(name, width, rows=64, port=0, masks=0):
    bottom, top, anchored = control_columns(width, rows, port, masks)
    down, up = control_ports(rows, port, masks)
    return device_netlist(name, down + up + ["VDD", "VSS"], [top, bottom, [col for _, col in anchored]])


CONTROL_PINS = CTL_DOWN + CTL_UP + ["VDD", "VSS"]


def simulate(corner):
    """The data block alone, transistor level: DIN captured on CK's rising
    edge, the write gates during WENB's low pulses, the output latch set
    and reset by DOUTN/DOUTP pulses and holding between."""
    import sram_periph as SP
    import numpy as np
    c = SL.B.R.CORNERS[corner]
    vdd = c["vdd"]
    name = "ptm22_sram__databit"
    pw = lambda pts: SP.pwl([(t, v * vdd) for t, v in pts])  # noqa: E731
    edges = [500, 1500, 2500, 3500]
    ck = [(0, 0)]
    for e in edges:
        ck += [(e - 5, 0), (e + 5, 1), (e + 495, 1), (e + 505, 0)]
    ckb = [(t, 1 - v) for t, v in ck]
    lines = SP.head(corner) + [device_netlist(name, DATABIT_PINS, list(databit_columns())),
        f"x1 DIN DOUT WG WGB DOUTN DOUTP CK CKB WENB VDD VSS {name}",
        f"vck CK 0 {pw(ck)}", f"vckb CKB 0 {pw(ckb)}",
        f"vdin DIN 0 {pw([(0, 0), (300, 0), (310, 1), (1200, 1), (1210, 0), (2300, 0), (2310, 1)])}",
        f"vwenb WENB 0 {pw([(0, 1), (1700, 1), (1710, 0), (1900, 0), (1910, 1), (2700, 1), (2710, 0), (2900, 0), (2910, 1)])}",
        f"vdn DOUTN 0 {pw([(0, 0), (600, 0), (610, 1), (700, 1), (710, 0)])}",
        f"vdp DOUTP 0 {pw([(0, 0), (1100, 0), (1110, 1), (1200, 1), (1210, 0)])}",
        "cwg WG 0 2f", "cwgb WGB 0 2f", "cdout DOUT 0 5f",
        f".ic v(x1.QL)={vdd} v(x1.QLB)=0",
        ".control", "option rshunt=1e12", "tran 1p 3600p",
        "wrdata @DIR@/w.txt v(x1.DQ) v(WG) v(WGB) v(DOUT) v(CK)", ".endc", ".end"]
    _, data = SP.run("\n".join(lines), ["w.txt"])
    d = data["w.txt"]
    t = d[:, 0] * 1e12
    v = {k: d[:, 2 * i + 1] / vdd for i, k in enumerate(["DQ", "WG", "WGB", "DOUT", "CK"])}

    def at(k, ps):
        return float(np.interp(ps, t, v[k]))

    want = [("DQ", 900, 1), ("DQ", 1900, 0), ("DQ", 2900, 1), ("WG", 1850, 1), ("WGB", 1850, 0),
            ("WG", 2850, 0), ("WGB", 2850, 1), ("WG", 2300, 0), ("WGB", 2300, 0),
            ("DOUT", 1000, 0), ("DOUT", 1400, 1), ("DOUT", 3500, 1)]
    ok = all(abs(at(k, ps) - want_v) < 0.1 for k, ps, want_v in want)
    ck_q = SP.crossing(t, v["DQ"], 0.5, True, edges[2]) - edges[2]  # 0 to 1 here (the first edge may find it 1 already)
    ck_q_f = SP.crossing(t, v["DQ"], 0.5, False, edges[1]) - edges[1]
    return ok, ck_q, ck_q_f


def main():
    bad = 0
    name = "ptm22_sram__databit"
    b = databit(name)
    for net, (x, y) in b.labels.items():
        if net in ("DIN", "DOUT", "WG", "WGB", "DOUTN", "DOUTP", "CK", "CKB", "WENB"):
            b.c.label(net, x, y)
    yv = b.y(b.pairs[0], D["vdd"])
    b.c.label("VDD", 60, yv)
    b.c.label("VSS", 60, b.y(b.pairs[0], D["vss"]))
    nl = device_netlist(name, DATABIT_PINS, list(databit_columns()))
    drc, lvs = PL.check(b.c, nl)
    ok = drc == "clean" and lvs == "match"
    bad += not ok
    print(f"{name:26} {b.width} wide   DRC: {drc}   LVS: {lvs}")
    # The control strip, as wide as a 64 x 128 bank with its driver column
    # and replica column.
    width = PL.X["cell"] + 128 * PL.CW + PL.CW
    b = control(width)
    for net in CTL_DOWN + CTL_UP:
        x, y = b.labels[net]
        b.c.label(net, x, y)
    b.c.label("VDD", 60, b.y(b.pairs[0], D["vdd"]))
    b.c.label("VSS", 60, b.y(b.pairs[0], D["vss"]))
    bottom, top, anchored = control_columns(width)
    nl = device_netlist(b.name, CONTROL_PINS, [top, bottom, [col for _, col in anchored]])
    drc, lvs = PL.check(b.c, nl)
    bad += not (drc == "clean" and lvs == "match")
    n_dev = 2 * (len(top) + len(bottom) + len(anchored))
    h = b.y(b.pairs[0], D["well0"]) - b.y(b.pairs[1], D["well0"])
    print(f"{b.name:26} {width} x {h} nm, {n_dev} transistors, {b.n_tracks} tracks   DRC: {drc}   LVS: {lvs}")
    for corner in ("tt", "ss", "ff"):
        ok, r, f = simulate(corner)
        bad += not ok
        print(f"  {corner}: {'works' if ok else 'FAILS'}   CK to DQ {r:.0f} ps rising, {f:.0f} ps falling")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
