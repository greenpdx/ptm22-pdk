"""The cells' layouts, as one library: each cell laid out clean (by
layout_cells.py, in build/layout/) gathered into one GDS and one LEF, as
LibreLane reads a library's cells. Run where KLayout's Python module is, from the repository's top folder:

    python3 tools/collect_layouts.py

writes libs.ref/ptm22_sc/gds/ptm22_sc.gds and libs.ref/ptm22_sc/lef/ptm22_sc.lef.

lclayout names a cell in capitals (PTM22_SC__INV_1); the netlists, and
the Liberty and Verilog to come, name it as cells.py does (ptm22_sc__inv_1),
and LibreLane matches them by name: both files take the netlists' names.
Its LEF is mended as a standard cell's wants: VSS used as GROUND, the
symmetry X Y (no R90: rows are not turned), no empty LAYER.
"""

import json
import re
from pathlib import Path

import klayout.db as db

ROOT = Path(__file__).resolve().parent.parent
LIB = "ptm22_sc"
BUILD = ROOT / "build/layout"
OUT = ROOT / f"libs.ref/{LIB}"


def laid_out():
    """The cells laid out clean, by their netlists' names, in cells.json's order."""
    summary = json.loads((BUILD / "summary.json").read_text())
    table = json.loads((OUT / "cells.json").read_text())
    return [name for name in table if summary.get(name, {}).get("status", "").startswith("ok")]


def lef_of(name):
    """A cell's LEF macro, mended."""
    text = (BUILD / name / f"{name}.lef").read_text()
    big = name.upper()
    text = re.sub(rf"\b{big}\b", name, text)
    text = text.replace(" SYMMETRY X Y R90 ;", " SYMMETRY X Y ;")
    # VSS is ground.
    text = re.sub(r"(PIN VSS\n(?:.*\n)*?\s*USE )POWER", r"\1GROUND", text, count=1)
    # A LAYER with nothing after it, before another LAYER or the END.
    text = re.sub(r"\n\s*LAYER \w+ ;\s*(?=\n\s*(?:LAYER|END))", "", text)
    return text.strip() + "\n"


def main():
    names = laid_out()
    library = db.Layout()
    library.dbu = 0.001
    for name in names:
        cell_layout = db.Layout()
        cell_layout.read(str(BUILD / name / f"{name}.gds"))
        top = cell_layout.top_cell()
        top.name = name
        library.create_cell(name).copy_tree(top)
    gds = OUT / f"gds/{LIB}.gds"
    gds.parent.mkdir(parents=True, exist_ok=True)
    library.write(str(gds))
    lef = OUT / f"lef/{LIB}.lef"
    lef.parent.mkdir(parents=True, exist_ok=True)
    lef.write_text(
        'VERSION 5.8 ;\nBUSBITCHARS "[]" ;\nDIVIDERCHAR "/" ;\n\n'
        + "\n".join(lef_of(name) for name in names)
        + "\nEND LIBRARY\n"
    )
    print(f"{len(names)} cells: {gds.relative_to(ROOT)}, {lef.relative_to(ROOT)}")


main()
