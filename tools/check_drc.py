"""ptm22's DRC deck run on each cell laid out (build/layout/<cell>/<cell>.gds),
or on GDS files given. Run where KLayout is, from the repository's top folder:

    python3 tools/check_drc.py [file.gds ...]

Says each cell's violations by rule; exits 1 if any. A cell alone is
narrower than an n-well may be: its well joins its neighbours' in a row,
so NW.1 (n-well width) is left to the DRC of a whole design.
"""

import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DECK = ROOT / "libs.tech/klayout/ptm22.drc"


def drc(gds):
    report = gds.with_suffix(".lyrdb")
    done = subprocess.run(
        ["klayout", "-b", "-r", str(DECK), "-rd", f"input={gds}", "-rd", f"report={report}"],
        capture_output=True, text=True, env={"QT_QPA_PLATFORM": "offscreen", "PATH": "/usr/bin:/bin"},
    )
    if done.returncode or not report.exists():
        return None, (done.stdout + done.stderr).strip().splitlines()[-3:]
    items = ET.parse(report).getroot().find("items")
    counts = Counter()
    for item in items if items is not None else []:
        category = item.findtext("category").strip("'")
        if category != "NW.1":
            counts[category] += 1
    return counts, []


def main():
    files = [Path(f) for f in sys.argv[1:]] or sorted((ROOT / "build/layout").glob("*/*.gds"))
    bad = 0
    for gds in files:
        counts, error = drc(gds)
        if counts is None:
            print(f"{gds.stem:28} DRC did not run: {' | '.join(error)}")
            bad += 1
        elif counts:
            print(f"{gds.stem:28} {sum(counts.values()):4} violations: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
            bad += 1
        else:
            print(f"{gds.stem:28}    clean")
    print(f"\n{len(files) - bad} of {len(files)} clean")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
