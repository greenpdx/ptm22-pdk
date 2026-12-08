"""Does OpenROAD's router reach every pin of every cell? For each logic
cell a small design is made: four copies, abutted in two rows (one row
flipped), every pin to a port of its own. OpenROAD places them so, then
finds each pin's access points and routes, M2 the lowest layer, as
LibreLane does. From the repository's top folder:

    python3 tools/check_routing.py           writes build/routing/
    sh build/routing/all.sh                  where OpenROAD is
    python3 tools/check_routing.py --read    what came of it

A cell passes with no "No access point" (DRT-0073), the routing done and
no violation left. check_access.py is the same question asked of the
LEF's shapes alone, without OpenROAD: layout_cells.py keeps a layout by
it, and this is what it was made to agree with.
"""

import json
import re
import sys
from pathlib import Path

import rules as R

ROOT = Path(__file__).resolve().parent.parent
LIB = "ptm22_sc"
OUT = ROOT / "build/routing"
TLEF = f"libs.ref/{LIB}/techlef/{LIB}__nom.tlef"
LEF = f"libs.ref/{LIB}/lef/{LIB}.lef"
TRACKS = f"libs.tech/librelane/{LIB}/tracks.info"
# Around the cells: room for the ports' wires, a whole number of sites and rows.
MARGIN = (31 * R.SITE_WIDTH, 3 * R.CELL_HEIGHT)
COPIES = 4


def um(nm):
    return f"{nm / 1000:.3f}"


def logic_cells():
    cells = json.loads((ROOT / f"libs.ref/{LIB}/cells.json").read_text())
    return {name: c for name, c in cells.items() if c["kind"] != "physical" and c["inputs"] + c["outputs"]}


def tracks():
    """make_tracks for each layer, from the library's tracks.info."""
    at = {}
    for line in (ROOT / TRACKS).read_text().split("\n"):
        if line.strip():
            layer, axis, offset, pitch = line.split()
            at.setdefault(layer, {})[axis] = (offset, pitch)
    return [f"make_tracks {layer} -x_offset {a['X'][0]} -x_pitch {a['X'][1]} -y_offset {a['Y'][0]} -y_pitch {a['Y'][1]}"
            for layer, a in at.items()]


def write():
    text = (ROOT / LEF).read_text()
    width = {m.group(1): round(float(m.group(2)) * 1000) for m in re.finditer(r"MACRO (\S+)\n.*?SIZE ([\d.]+) BY", text, re.S)}
    OUT.mkdir(parents=True, exist_ok=True)
    h, (x0, y0) = R.CELL_HEIGHT, MARGIN
    low, high = R.METALS[1][0], R.METALS[5][0]
    for name, cell in logic_cells().items():
        ports, insts = [], []
        for i in range(COPIES):
            conn = []
            for p in cell["inputs"] + cell["outputs"]:
                ports.append(f"{'input' if p in cell['inputs'] else 'output'} {p}_{i}")
                conn.append(f".{p}({p}_{i})")
            insts.append(f"  {name} u{i} ({', '.join(conn)});")
        (OUT / f"{name}.v").write_text(f"module t ({', '.join(ports)});\n" + "\n".join(insts) + "\nendmodule\n")
        w = width[name]
        core = max(2 * w, 32 * R.SITE_WIDTH)
        tcl = [
            f"read_lef {TLEF}",
            f"read_lef {LEF}",
            f"read_verilog build/routing/{name}.v",
            "link_design t",
            f'initialize_floorplan -die_area "0 0 {um(2 * x0 + core)} {um(2 * y0 + 2 * h)}" '
            f'-core_area "{um(x0)} {um(y0)} {um(x0 + core)} {um(y0 + 2 * h)}" -site ptm22_site',
            *tracks(),
            "set block [ord::get_db_block]",
        ]
        for i, (x, y, orient) in enumerate(((x0, y0, "R0"), (x0 + w, y0, "R0"), (x0, y0 + h, "MX"), (x0 + w, y0 + h, "MX"))):
            tcl += [f"set inst [$block findInst u{i}]", f"$inst setOrient {orient}", f"$inst setLocation {x} {y}", "$inst setPlacementStatus PLACED"]
        tcl += [
            f"place_pins -hor_layers {R.METALS[2][0]} -ver_layers {low}",
            f"set_routing_layers -signal {low}-{high}",
            'if {[catch {pin_access} err]} { puts "ACCESS FAILED $err" } else { puts "ACCESS OK" }',
            'if {[catch {global_route} err]} { puts "ROUTE FAILED $err" }',
            f'if {{[catch {{detailed_route -output_drc build/routing/{name}.drc -droute_end_iter 12}} err]}} {{ puts "ROUTE FAILED $err" }} else {{ puts "ROUTE OK" }}',
        ]
        (OUT / f"{name}.tcl").write_text("\n".join(tcl) + "\n")
    (OUT / "all.sh").write_text(
        "#!/bin/sh\n# From the repository's top folder, where OpenROAD is.\n"
        + "".join(f"openroad -exit -threads 2 build/routing/{name}.tcl > build/routing/{name}.log 2>&1\n" for name in logic_cells())
    )
    print(f"{len(logic_cells())} cells: build/routing/. Now, where OpenROAD is:  sh build/routing/all.sh")


def read():
    bad = 0
    names = list(logic_cells())
    for name in names:
        path = OUT / f"{name}.log"
        log = path.read_text() if path.exists() else ""
        shut = sorted(set(re.findall(r"No access point for u\d/(\S+) ", log)))
        left = re.findall(r"Number of violations = (\d+)", log)
        if shut:
            said = "no access point for " + ", ".join(shut)
        elif "ACCESS OK" not in log or "ROUTE OK" not in log:
            said = "did not run" if not log else "failed: " + " | ".join(re.findall(r"(?:ACCESS|ROUTE) FAILED (.*)", log))
        elif not left or left[-1] != "0":
            said = f"{left[-1] if left else '?'} violations left"
        else:
            continue
        bad += 1
        print(f"{name:28} {said}")
    print(f"{len(names) - bad} of {len(names)} cells reached and routed clean")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    read() if "--read" in sys.argv else write()
