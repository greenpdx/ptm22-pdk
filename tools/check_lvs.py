"""ptm22's LVS deck run on each cell laid out (build/layout/<cell>/<cell>.gds),
or on GDS files given, against the cell's netlist in ptm22_sc.spice. Run
where KLayout is, from the repository's top folder:

    python3 tools/check_lvs.py [file.gds ...]

Says of each cell whether its layout and netlist match; exits 1 if any
don't. The deck (libs.tech/klayout/ptm22.lvs, made by make.py) joins the
n-well and substrate to the rails, as a row's tap cells do.
"""

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIB = "ptm22_sc"
DECK = ROOT / "libs.tech/klayout/ptm22.lvs"


def schematic(cell, out):
    """The cell's subcircuit alone, with the models it names."""
    text = (ROOT / f"libs.ref/{LIB}/spice/{LIB}.spice").read_text()
    body = re.search(rf"^\.subckt {cell} .*?^\.ends.*?$", text, re.M | re.S | re.I)
    if not body:
        return None
    models = re.findall(r"^\.model .*$", text, re.M)
    out.write_text("\n".join(models + [body.group(0)]) + "\n.end\n")
    return out


def lvs(gds):
    """'match', or why not."""
    cell = gds.stem
    spice = schematic(cell, gds.with_suffix(".lvs.sp"))
    if spice is None:
        return f"no netlist for {cell}"
    report = gds.with_suffix(".lvsdb")
    done = subprocess.run(
        ["klayout", "-b", "-r", str(DECK), "-rd", f"input={gds}", "-rd", f"schematic={spice}", "-rd", f"report={report}"],
        capture_output=True, text=True, env={"QT_QPA_PLATFORM": "offscreen", "PATH": "/usr/bin:/bin"},
    )
    said = (done.stdout + done.stderr).strip().splitlines()
    if "LVS match" in said:
        return "match"
    if "LVS mismatch" in said:
        return f"mismatch (see {report.name})"
    return "did not run: " + " | ".join(said[-3:])


def main():
    files = [Path(f) for f in sys.argv[1:]] or sorted((ROOT / "build/layout").glob("*/*.gds"))
    bad = 0
    for gds in files:
        result = lvs(gds)
        bad += result != "match"
        print(f"{gds.stem:28} {result}")
    print(f"\n{len(files) - bad} of {len(files)} match")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
