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


def lef_of(name, folder=None):
    """A cell's LEF macro, mended: the cell laid out in build/layout/, or
    in the folder given."""
    folder = folder or BUILD / name
    text = (folder / f"{name}.lef").read_text()
    big = name.upper()
    text = re.sub(rf"\b{big}\b", name, text)
    text = text.replace(" SYMMETRY X Y R90 ;", " SYMMETRY X Y ;")
    # VSS is ground (within its own PIN: the physical cells have it GROUND
    # already, and their VDD's POWER must stay).
    text = re.sub(r"PIN VSS\n.*?END VSS", lambda m: m.group(0).replace("USE POWER", "USE GROUND"), text, count=1, flags=re.S)
    # A LAYER with nothing after it, before another LAYER or the END.
    text = re.sub(r"\n\s*LAYER \w+ ;\s*(?=\n\s*(?:LAYER|END))", "", text)
    # Each pin's direction, from cells.json: lclayout gives none, or INOUT to
    # all, and OpenROAD takes a cell with no INPUT for no buffer at all.
    cell = CELLS.get(name, {})
    ins, outs = set(cell.get("inputs", [])), set(cell.get("outputs", []))
    text = re.sub(r"\n\s*DIRECTION \w+ ;", "", text)

    def direction(m):
        pin = m.group(2)
        way = "INPUT" if pin in ins else "OUTPUT" if pin in outs else "INOUT"
        return f"{m.group(1)}\n   DIRECTION {way} ;"
    text = re.sub(r"(\n\s*PIN (\S+))", direction, text)
    return whole_pins(name, text, folder).strip() + "\n"


def um(nm):
    return f"{nm / 1000:.3f}"


def whole_pins(name, text, folder):
    """Each signal pin as all of its net's M1 and M2 in the cell: lclayout
    gives a pin's M1 only, sometimes a square too small to land a via on,
    and puts the M2 its net jogs on in the obstructions, so no router can
    reach it. The net is followed through V1 in the cell's GDS; what joins
    a pin leaves the M2 obstructions."""
    ly = db.Layout()
    ly.read(str(folder / f"{name}.gds"))
    cell = ly.top_cell()

    def region(*specs):
        r = db.Region()
        for spec in specs:
            li = ly.find_layer(*spec)
            if li is not None:
                r.insert(cell.begin_shapes_rec(li))
        return r.merged()
    m1, v1, m2 = region((10, 0), (10, 2)), region((11, 0)), region((12, 0), (12, 2))
    taken = db.Region()

    def mend(m):
        nonlocal taken
        pin, body = m.group(1), m.group(2)
        if "USE SIGNAL" not in body:
            return m.group(0)
        rects = [[round(float(v) * 1000) for v in r.split()] for r in re.findall(r"RECT ([-\d. ]+);", body)]
        a1, a2 = m1.interacting(db.Region([db.Box(*r) for r in rects])), db.Region()
        while True:
            cuts = v1.interacting(a1) + v1.interacting(a2)
            n1, n2 = (m1.interacting(cuts) + a1).merged(), m2.interacting(cuts).merged()
            if n1.area() == a1.area() and n2.area() == a2.area():
                break
            a1, a2 = n1, n2
        if a2.is_empty():
            return m.group(0)
        taken += a2
        port = ["    PORT", "     CLASS CORE ;"]
        for layer, reg in (("M1", a1), ("M2", a2)):
            port.append(f"       LAYER {layer} ;")
            for piece in reg.each():
                for t in piece.decompose_trapezoids(0):
                    b = t.bbox()
                    port.append(f"        RECT {um(b.left)} {um(b.bottom)} {um(b.right)} {um(b.top)} ;")
        port.append("    END")
        body = re.sub(r"    PORT\n.*?\n    END", "\n".join(port), body, count=1, flags=re.S)
        return f"PIN {pin}\n{body}END {pin}"
    text = re.sub(r"PIN (\S+)\n(.*?)END \1", mend, text, flags=re.S)
    # The cell's own V1 cuts, as obstructions: without them the power grid's
    # via arrays and the router's vias land beside them, closer than V1.2.
    cuts = [p.bbox() for p in v1.each()]
    if cuts:
        lines = ["    LAYER V1 ;"] + [f"     RECT {um(b.left)} {um(b.bottom)} {um(b.right)} {um(b.top)} ;" for b in cuts]
        text = re.sub(r"\n OBS\n", "\n OBS\n" + "\n".join(lines) + "\n", text, count=1)
    if taken.is_empty():
        return text

    def obs(m):
        rects = [[round(float(v) * 1000) for v in r.split()] for r in re.findall(r"RECT ([-\d. ]+);", m.group(1))]
        left = db.Region([db.Box(*r) for r in rects]) - taken
        lines = ["    LAYER M2 ;"]
        for piece in left.merged().each():
            for t in piece.decompose_trapezoids(0):
                b = t.bbox()
                lines.append(f"     RECT {um(b.left)} {um(b.bottom)} {um(b.right)} {um(b.top)} ;")
        return "\n".join(lines) + "\n" if len(lines) > 1 else ""
    head, sep, tail = text.partition("\n OBS\n")
    return head + sep + re.sub(r"(?m)^    LAYER M2 ;\n((?:\s*RECT [^\n]*\n)*)", obs, tail)


CELLS = json.loads((OUT / "cells.json").read_text())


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


if __name__ == "__main__":
    main()
