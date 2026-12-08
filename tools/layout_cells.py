"""Lays out ptm22_sc's cells with lclayout, several at once, each within a
time limit, and says which came out. Run where lclayout is, from the repository's top folder:

    python3 tools/layout_cells.py [--jobs N] [--timeout S] [--tries N]
                                  [--placers meta,smt] [--placements N]
                                  [--router steiner] [cell ...]

The layouts go to build/layout/<cell>/ (GDS, LEF and lclayout's log). A layout is
kept only LVS clean (lclayout's own check), DRC clean (ptm22's deck) and with
every pin where a router can reach it (check_access.py: lclayout may lay a
cell's own M2 over a pin); with --tries, another seed is tried until one is. Each seed tries the
placers in turn: lclayout's default (`meta`) is quick on small cells and
gives up on larger ones (the xor, the adders, the latch and flip-flops);
its SMT placer solves those.

The SMT placer is slow on the flip-flops, and slowest proving narrow widths
impossible: SMT_WIDTH starts it wider (by tools/run_lclayout.py). A
placement it finds is kept in tools/placements/ and used from then on, so
that the cell is only routed again. build/layout/summary.json says what
became of each.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import time

import check_access
import check_drc
import collect_layouts
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIB = "ptm22_sc"
BUILD = ROOT / "build/layout"
PLACEMENTS = ROOT / "tools/placements"
# Where the SMT placer starts, in transistor columns, for the cells it
# would otherwise spend hours on (the widths that came out).
SMT_WIDTH = {f"{LIB}__dfxtp_1": 18, f"{LIB}__dfrtp_1": 24}
# Cells whose M2 lclayout may run up and down only (M2's own way): run
# across, it lay over the cell's input pins, and no seed kept them clear.
M2_UP_ONLY = {f"{LIB}__{c}" for c in ("mux2_1", "mux4_1", "ha_1", "dlclkp_1")}
# The seed a cell's tries start from: the first that gave a layout with
# every pin within a router's reach. (The flip-flop does not route with
# M2 one way only.)
SEED = {f"{LIB}__dlclkp_1": 2, f"{LIB}__dfxtp_1": 77}


def netlist():
    """The cells' netlist as lclayout reads it: it knows a device's kind
    by its model's first letter, so the models are named nmos and pmos."""
    text = (ROOT / f"libs.ref/{LIB}/spice/{LIB}.spice").read_text()
    text = text.replace("ptm22_nfet", "nmos").replace("ptm22_pfet", "pmos")
    path = BUILD / "cells_for_lclayout.sp"
    path.write_text(text)
    return path


def attempt(cell, spice, timeout, extra, seed, placer):
    """One run of lclayout; what came of it, and its log."""
    out = BUILD / cell
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    # lclayout's choices depend on Python's hashing: another seed, another
    # placement and routing to try.
    env = {**os.environ, "PYTHONHASHSEED": str(seed), "PTM22_SMT_WIDTH": str(SMT_WIDTH.get(cell, 0)),
           "PTM22_M2_WAYS": "v" if cell in M2_UP_ONLY else "hv"}
    # A placement kept from before is used as it is; else lclayout stores
    # the one it makes, to be kept if it is the SMT placer's.
    kept = PLACEMENTS / f"{cell}.json"
    placement = out / "placement.json"
    if kept.exists():
        shutil.copy(kept, placement)
    try:
        done = subprocess.run(
            ["python3", "tools/run_lclayout.py", "--tech", "tools/lclayout_tech.py", "--netlist", str(spice), "--cell", cell,
             "--output-dir", str(out), "--placer", placer, "--placement-file", str(placement), *extra],
            cwd=ROOT, capture_output=True, text=True, timeout=timeout, env=env,
        )
        log = done.stdout + done.stderr
    except subprocess.TimeoutExpired:
        return "timeout", ""
    (out / "lclayout.log").write_text(log)
    errors = [line.split("ERROR:", 1)[1].strip() for line in log.splitlines() if "ERROR:" in line]
    lvs = re.search(r"LVS result: (\w+)", log)
    gds = out / f"{cell}.gds"
    if not gds.exists():
        return "failed", errors[-1] if errors else ""
    if not (lvs and lvs.group(1) == "SUCCESS"):
        return "LVS failed", errors[-1] if errors else ""
    # lclayout's own clean-up may give up and leave a layout that is fine,
    # or not: ptm22's DRC deck says.
    counts, problem = check_drc.drc(gds)
    if counts is None:
        return "DRC did not run", " | ".join(problem)
    if counts:
        return "DRC", ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))
    _, size, pins, obs = next(check_access.macros(collect_layouts.lef_of(cell)))
    if shut := check_access.blocked(size, pins, obs):
        return "pins", "no way in to " + ", ".join(shut)
    if placer == "smt" and not kept.exists() and placement.exists():
        PLACEMENTS.mkdir(exist_ok=True)
        shutil.copy(placement, kept)
    return "ok", ""


def one(cell, spice, timeout, extra, tries, placers):
    """A cell laid out, LVS and DRC clean, in as many tries as allowed:
    each seed with each placer in turn."""
    start = time.time()
    said = []
    first = SEED.get(cell, 0)
    for seed in range(first, first + tries):
        for placer in placers:
            status, why = attempt(cell, spice, timeout, extra, seed, placer)
            said.append(status)
            if status == "ok":
                break
        if status == "ok":
            break
    tried = f" (try {len(said)}, {placer})" if len(said) > 1 else ""
    return cell, status + tried, round(time.time() - start), why


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("cells", nargs="*")
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    parser.add_argument("--timeout", type=int, default=600, help="seconds for one try")
    parser.add_argument("--tries", type=int, default=1, help="tries a cell, each with another seed")
    parser.add_argument("--placers", default="meta,smt", help="lclayout's placers, tried in turn")
    parser.add_argument("--placements", type=int, default=1, help="placements lclayout tries to route")
    parser.add_argument("--router", default="dijkstra", choices=["dijkstra", "steiner"])
    args = parser.parse_args()
    extra = ["--place-max-candidates", str(args.placements), "--signal-router", args.router]
    BUILD.mkdir(parents=True, exist_ok=True)
    table = json.loads((ROOT / f"libs.ref/{LIB}/cells.json").read_text())
    wanted = [f"{LIB}__{c}" if not c.startswith(LIB) else c for c in args.cells] or [
        name for name, cell in table.items() if cell["kind"] != "physical"
    ]
    spice = netlist()
    summary_path = BUILD / "summary.json"
    summary = json.loads(summary_path.read_text()) if summary_path.exists() else {}
    with ThreadPoolExecutor(args.jobs) as pool:
        for cell, status, seconds, why in pool.map(lambda c: one(c, spice, args.timeout, extra, args.tries, args.placers.split(",")), wanted):
            summary[cell] = {"status": status, "seconds": seconds, "why": why}
            print(f"{cell:28} {status:18} {seconds:5d}s  {why[:90]}", flush=True)
    summary_path.write_text(json.dumps(summary, indent=1, sort_keys=True) + "\n")
    ok = sum(1 for each in summary.values() if each["status"].startswith("ok"))
    print(f"\n{ok} of {len(summary)} cells laid out, LVS and DRC clean")


main()
