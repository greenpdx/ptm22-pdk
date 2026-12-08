"""IR drop on the two-port macro's power grid: VDD, VDDA and VSS as drawn,
fed from the macro's M5 power pins (a line at the bottom edge and one at the
top, per net), loaded by the currents the post-layout simulation draws with
both ports working in the same cycle. Run where KLayout and ngspice are,
from the repository's top folder, after sram_dual.py, sram_dual_pex.py and
sram_dual_char.py:

    python3 tools/sram_dual_ir.py [rows cols] [corner ...]     (128 128, tt ff by default)

The grid and its solution are sram_ir.py's. The load is sram_dual_ctl.py's
bench with each part's supply pins on a source of its own: each port's
control strip, precharge, sense amplifier and data bit, row decoder and
driver, and the cells. The bench draws one group and a few columns; what it
leaves out is put back by scale: a group's amplifier and data bit times the
groups; the column under test's precharge times the groups (one column per
group is the one selected), a neighbour column's times the columns that
are not; the row's cells times the row's.

Two cases per corner, the heaviest: port 0 reading or writing while port 1
reads. The static drop is each block's charge in the access over the
shortest cycle (the Liberty's min_period); the peak is a 10 ps average, with
no decoupling: a bound. It writes build/sram/dual/ir_{rows}x{cols}.json.
"""

import json
import re
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rules as R  # noqa: E402
import sram_ir as IR  # noqa: E402
import sram_layout as SL  # noqa: E402
import sram_pex as PX  # noqa: E402

db = SL.db
OUT = SL.OUT / "dual"
NETS = IR.NETS

# The bench's parts, by their elements' names (the first that matches).
PARTS = [("ctl0", r"^(xctl0|MXpreD)"), ("ctl1", r"^(xctl1|MXxpreD)"),
         ("row0", r"^M(XRN|XWD|XUN|XUD|XRRN|XRWD)[a-z]"), ("row1", r"^M(XXN|XXD|XXRN|XXRWD)[a-z]"),
         ("sel0", r"^MP(B|BB|RB)$"), ("sel1", r"^MXP(B|BB)$"),
         ("near0", r"^MPWB?\d"), ("near1", r"^MXWB?\d"),
         ("go0", r"^MPGB?\d"), ("go1", r"^MXPGB?\d"),
         ("grp0", r"^(xg0|xdb0)$"), ("grp1", r"^(xg1|xdb1)$"),
         ("cellrow", r"^(xt|xw\d+)$"), ("cells", r"^(xu|xc\d+|MX?R[PD]\d)")]
WHERE = {"ctl0": "control0", "ctl1": "control1", "oth": "control0", "row0": "rowdrv0", "row1": "rowdrv1",
         "sel0": "colperiph0", "near0": "colperiph0", "grp0": "colperiph0",
         "sel1": "colperiph1", "near1": "colperiph1", "grp1": "colperiph1", "go0": "colperiph0", "go1": "colperiph1", "cellrow": "array", "cells": "array"}


def scale(part, cols, near):
    groups = cols // 4
    return {"grp0": groups, "grp1": groups, "sel0": groups, "sel1": groups, "go0": groups, "go1": groups,
            "near0": (cols - groups) / near, "near1": (cols - groups) / near, "cellrow": cols / (near + 1)}.get(part, 1)


def currents(job):
    """Both ports in one cycle at a corner: t (ps), the clock's edge, and
    each (part, net)'s current (A, drawn from VDD/VDDA, returned into VSS)."""
    corner, rows, cols, write = job
    import sram_bank_ctl as BC
    import sram_dual_ctl as DC
    got = {}
    run0, parts0 = DC.run, IR.PARTS

    def run(deck, files, timeout=7200):
        deck, used = IR.split_supplies(deck)
        # The standard solver: KLU stalls at the first step with the supplies split.
        deck = deck.replace("option klu\n", "")
        probes = " ".join(f"i(vmc_{p}_{n.lower()})" for p, n in used)
        deck = re.sub(r"(wrdata @DIR@/w\.txt[^\n]*)", lambda m: m.group(1) + " " + probes, deck)
        data = run0(deck, files, timeout)
        got["used"], got["d"] = used, data["w.txt"]
        return data

    DC.run, IR.PARTS = run, PARTS
    try:
        t, v, vdd, vdda, t_end = DC.macro(corner, rows, cols, op0="write" if write else "read", op1=True, same_row=False,
                                          pex=BC.Pex(OUT / f"pex_{rows}x{cols}.json"))
    finally:
        DC.run, IR.PARTS = run0, parts0
    d = got["d"]
    n0 = (d.shape[1] // 2) - len(got["used"])
    cur = {f"{p}/{n}": d[:, 2 * (n0 + i) + 1].tolist() for i, (p, n) in enumerate(got["used"])}
    t_clk = DC.S.crossing(t, v["clk"], vdd / 2, True, DC.T0 + DC.GAP[corner] - 50)
    return {"corner": corner, "write": write, "t": t.tolist(), "t_clk": t_clk, "cur": cur, "near": DC.NEAR}


def block_boxes(lvs):
    """The blocks' boxes: each port's control strip, column periphery (port
    1's is the one whose name ends in n) and row drivers (port 0's at left)."""
    out, drv = {}, []
    for inst in lvs.internal_top_cell().each_inst():
        name = lvs.internal_layout().cell(inst.cell_index).name
        m = re.match(r"ptm22_sram__(control0|control1|colperiph_\d+(n?)|rowdrv_\d+)", name)
        if not m:
            continue
        if m.group(1).startswith("control"):
            out[m.group(1)] = inst.bbox()
        elif m.group(1).startswith("colperiph"):
            out["colperiph1" if m.group(2) else "colperiph0"] = inst.bbox()
        else:
            drv.append(inst.bbox())
    drv.sort(key=lambda b: b.left)
    out["rowdrv0"], out["rowdrv1"] = drv[0], drv[-1]
    return out


def analyse(rows, cols, sims):
    top = f"ptm22_sram__dual_{rows}x{cols}"
    report = OUT / f"{top}_match.lvsdb"
    lvs = db.LayoutVsSchematic()
    lvs.read(str(report))
    ids = PX.layer_ids(report)
    ids.update(IR.cut_ids(report))
    regs = {n: lvs.layer_by_name(lid) for n, lid in ids.items()}
    nets = {}
    xref = lvs.xref()
    for cp in xref.each_circuit_pair():
        if cp.first() is not None and cp.first().name == top:
            for np_ in xref.each_net_pair(cp):
                if np_.first() is not None and np_.second() is not None and np_.second().name in NETS:
                    nets[np_.second().name] = np_.first()
    pins = json.loads((OUT / f"{top}_pins.json").read_text())["power"]
    boxes = block_boxes(lvs)
    result = {"blocks": {k: [b.left, b.bottom, b.right, b.top] for k, b in boxes.items()}, "nets": {}}
    for net in NETS:
        rects = pins[net]["rects"]
        # Both lines as one pin: the box around them holds only this net's M5.
        pin = [min(r[0] for r in rects), min(r[1] for r in rects), max(r[2] for r in rects), max(r[3] for r in rects)]
        grid = IR.Grid(lvs, nets[net], regs, pin)
        # Only the contacts current flows through: those on the net's poly are
        # gates (port 1's unused write lines, tied to a supply at one end).
        poly = IR.Layer(lvs.shapes_of_net(nets[net], regs["POLY"], True), 0)
        n_all = len(grid.contacts)
        grid.contacts = [c for c in grid.contacts if not poly.at(c[1], c[2])]
        info = {"resistors": grid.n_res, "vias": grid.n_via, "vias_unlanded": grid.missed, "contacts": len(grid.contacts), "gate_contacts_left_out": n_all - len(grid.contacts),
                "pin_points_along": len(grid.along), "pin_ends": len(grid.ends)}
        cx = np.array([c[1] for c in grid.contacts])
        cy = np.array([c[2] for c in grid.contacts])
        cn = np.array([c[0] for c in grid.contacts])
        cb = np.array([IR.where(boxes, x, y) for x, y in zip(cx, cy)])
        arr = cb == "array"
        rd = boxes["rowdrv0"]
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
            u = {b: unit(cb == b) for b in ("control0", "control1", "colperiph0", "colperiph1")}
            # The worst row for the rows' and the cells' current: each band's
            # drop per amp at its own contacts.
            per = []
            for k in range(n_band):
                r0, r1, ua = (unit((cb == b) & (band == k)) for b in ("rowdrv0", "rowdrv1", "array"))
                per.append((max(r0.max(), r1.max(), ua.max()), k, r0, r1, ua))
            worst = max(per, key=lambda p: p[0])
            u["rowdrv0"], u["rowdrv1"], u["array"] = worst[2], worst[3], worst[4]
            info[f"worst_row_{mode}"] = worst[1]
            info[f"ohm_{mode}"] = {b: round(float(u[b].max()), 3) for b in u}
            for sim in sims:
                key = f"{sim['corner']}_{'write' if sim['write'] else 'read'}"
                t = np.array(sim["t"])
                cyc = json.loads((OUT / f"char_{rows}x{cols}_{sim['corner']}.json").read_text())["min_period_ps"]
                tt = np.arange(sim["t_clk"] - 50, t[-1], 1.0)
                load = {b: np.zeros(len(tt)) for b in u}
                for pn, i in sim["cur"].items():
                    part, n = pn.split("/")
                    if n != net:
                        continue
                    b = WHERE[part]
                    if not (cb == b).any():  # no contacts of this net there: the nearest block's
                        info.setdefault("moved", set()).add(f"{part} -> control0")
                        b = "control0"
                    load[b] += np.interp(tt, t, np.array(i)) * scale(part, cols, sim["near"])
                avg = {b: float(np.trapezoid(load[b], tt) / cyc) for b in load}
                kern = np.ones(IR.SMOOTH) / IR.SMOOTH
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
        if "moved" in info:
            info["moved"] = sorted(info["moved"])
        result["nets"][net] = info
        print(net, json.dumps({k: v for k, v in info.items() if not isinstance(v, dict) or k.startswith(("ohm", "by"))}), flush=True)
    return result


def main():
    args = sys.argv[1:]
    nums = [int(a) for a in args if a.isdigit()]
    rows, cols = (nums + [128, 128][len(nums):])[:2]
    corners = [a for a in args if a in R.CORNERS] or ["tt", "ff"]
    jobs = [(c, rows, cols, w) for c in corners for w in (False, True)]
    with Pool(len(jobs)) as pool:
        sims = pool.map(currents, jobs)
    res = analyse(rows, cols, sims)
    path = OUT / f"ir_{rows}x{cols}.json"
    path.write_text(json.dumps(res, indent=1) + "\n")
    for net, info in res["nets"].items():
        for key, modes in info.items():
            if not isinstance(modes, dict) or "along" not in modes:
                continue
            for mode, r in modes.items():
                print(f"{net:5} {key:9} {mode:5}  static mV {r['static_mv']}  peak mV {r['peak_mv']}  avg mA {r['avg_ma']}")
    print(f"-> {path}")
    open_ = {net: info["unreached_along"] for net, info in res["nets"].items() if info["unreached_along"]}
    if open_:
        print(f"contacts with no metal path to the pin: {open_}")
        sys.exit(1)


if __name__ == "__main__":
    main()
