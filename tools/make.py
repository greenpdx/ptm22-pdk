"""Writes ptm22's layer files from `rules.py`:

    libs.ref/ptm22_sc/techlef/ptm22_sc__nom.tlef   the tech LEF (sites, layers, vias, R and C)
    libs.tech/klayout/ptm22.lyp                     KLayout's layer properties (also CReda's)
    libs.tech/klayout/ptm22.map                     LEF/DEF layers to GDS, for stream-out
    libs.tech/klayout/ptm22.lyt                     KLayout's technology (LibreLane's stream-out)
    libs.tech/klayout/ptm22.drc, ptm22.lvs          the DRC and LVS decks
    libs.tech/librelane/config.tcl                  LibreLane's PDK config
    libs.tech/librelane/ptm22_sc/                   its cell library's config, tracks.info
    libs.tech/creda/ptm22.stack                     CReda's 3D stack
    libs.tech/ngspice/ptm22.lib                     the models in corners: .lib tt, ss, ff
    RULES.md                                        the rules, as a table

    python3 tools/make.py        (from the repository's top folder)
"""

import json
import math
import re
from pathlib import Path

import rules as R

ROOT = Path(__file__).resolve().parent.parent
EPS0 = 8.854e-12  # F/m


def um(nm):
    return f"{nm / 1000:.4f}".rstrip("0").rstrip(".")


def write(path, text):
    path = ROOT / path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    print(f"wrote {path.relative_to(ROOT)}")


def metal(name):
    return next(m for m in R.METALS if m[0] == name)


# ---- the tech LEF ----


def track_offsets(pitch):
    """Where a layer's first tracks are, across and up (nm). The cells are
    drawn on lclayout's grid: across, on multiples of the site's width from
    a cell's left edge; up, half an M1 pitch off the rail's middle. A layer
    of that pitch has its tracks there, so that every pin is on a track;
    a wider layer's tracks are half its pitch in, both ways."""
    return (0 if pitch == R.SITE_WIDTH else pitch // 2), pitch // 2


def capacitance(name):
    """Area (pF/um^2) and edge (pF/um) capacitance of a metal, to the
    layer below: a plate over the dielectric under it, and fringe at
    each edge, taken as the plate's own height over the gap to the
    neighbour, plus half again for the fringe (a crude model: about
    0.12 fF/um in all for a minimum M1 wire between two others)."""
    bottom, thick = R.STACK_UM[name]
    under = f"M{int(name[1:]) - 1}"
    below = 0.0 if name == "M1" else sum(R.STACK_UM[under])
    height = max(bottom - below, 0.04)  # um
    eps = EPS0 * R.DIELECTRIC_K  # F/m
    area = eps / (height * 1e-6)  # F/m^2, which is pF/um^2
    space = metal(name)[4] / 1000  # um
    edge = eps * (thick / space + 0.5) * 1e6  # F/m to pF/um
    return area, edge


def tlef():
    out = [
        "# ptm22: a synthetic 22 nm process, built on PTM's 22 nm HP models.",
        "# It cannot be manufactured. Made by tools/make.py from tools/rules.py.",
        "VERSION 5.8 ;",
        'BUSBITCHARS "[]" ;',
        'DIVIDERCHAR "/" ;',
        "",
        "UNITS",
        f"  DATABASE MICRONS {R.DBU_PER_UM} ;",
        "END UNITS",
        "",
        f"MANUFACTURINGGRID {um(R.GRID_NM)} ;",
        "",
        "SITE ptm22_site",
        "  CLASS CORE ;",
        "  SYMMETRY Y ;",
        f"  SIZE {um(R.SITE_WIDTH)} BY {um(R.CELL_HEIGHT)} ;",
        "END ptm22_site",
        "",
    ]
    for name in ("NWELL", "DIFF", "POLY"):
        out += [f"LAYER {name}", "  TYPE MASTERSLICE ;", f"END {name}", ""]
    cuts = {cut[0]: cut for cut in R.CUTS}

    def cut_layer(name):
        _, _, _, size, space, _, _, ohm = cuts[name]
        return [
            f"LAYER {name}",
            "  TYPE CUT ;",
            f"  WIDTH {um(size)} ;",
            f"  SPACING {um(space)} ;",
            f"  RESISTANCE {ohm} ;",
            f"END {name}",
            "",
        ]

    out += cut_layer("CONT")
    for at, (name, direction, pitch, width, space, thick, rho) in enumerate(R.METALS):
        bottom, _ = R.STACK_UM[name]
        rsq = rho * 1e-8 / (thick * 1e-9)  # Ohm per square
        area, edge = capacitance(name)
        out += [
            f"LAYER {name}",
            "  TYPE ROUTING ;",
            f"  DIRECTION {'HORIZONTAL' if direction == 'H' else 'VERTICAL'} ;",
            f"  PITCH {um(pitch)} ;",
            f"  OFFSET {' '.join(um(v) for v in track_offsets(pitch))} ;",
            f"  WIDTH {um(width)} ;",
            f"  MINWIDTH {um(width)} ;",
            f"  SPACING {um(space)} ;",
            f"  AREA {round((width / 1000) ** 2 * R.MIN_AREA_SQUARES, 6)} ;",
            f"  THICKNESS {R.STACK_UM[name][1]} ;",
            f"  HEIGHT {bottom} ;",
            f"  RESISTANCE RPERSQ {rsq:.4f} ;",
            f"  CAPACITANCE CPERSQDIST {area:.3e} ;",
            f"  EDGECAPACITANCE {edge:.3e} ;",
            f"END {name}",
            "",
        ]
        if at + 1 < len(R.METALS):
            out += cut_layer(f"V{at + 1}")
    out += [
        "LAYER OVERLAP",
        "  TYPE OVERLAP ;",
        "END OVERLAP",
        "",
    ]
    # A via of each cut: the metal below long along its direction, the
    # metal above along its own.
    for name, below, above, size, _, side, end, _ in R.CUTS:
        if below == "DIFF":
            continue
        half = size / 2

        def rect(layer, turned=False):
            # The pad: the cut and its enclosure, never narrower than
            # the layer's own wire.
            _, direction, _, width, _, _, _ = metal(layer)
            along, across = max(half + end, width / 2), max(half + side, width / 2)
            x, y = (along, across) if (direction == "H") != turned else (across, along)
            return f"    RECT {um(-x)} {um(-y)} {um(x)} {um(y)} ;"

        out += [
            f"VIA {name}_C DEFAULT",
            f"  LAYER {below} ;",
            rect(below),
            f"  LAYER {name} ;",
            f"    RECT {um(-half)} {um(-half)} {um(half)} {um(half)} ;",
            f"  LAYER {above} ;",
            rect(above),
            f"END {name}_C",
            "",
        ]
        # Onto a cell's pin, the metal below may have to lie the other way:
        # a pin with a wire beside it has no room for the pad along M1.
        if name == "V1":
            out += [
                f"VIA {name}_T DEFAULT",
                f"  LAYER {below} ;",
                rect(below, turned=True),
                f"  LAYER {name} ;",
                f"    RECT {um(-half)} {um(-half)} {um(half)} {um(half)} ;",
                f"  LAYER {above} ;",
                rect(above),
                f"END {name}_T",
                "",
            ]
    # Arrays of cuts for power, generated to fit.
    for name, below, above, size, space, side, end, ohm in R.CUTS:
        if below == "DIFF":
            continue
        out += [
            f"VIARULE {name}_GEN GENERATE",
            f"  LAYER {below} ;",
            f"    ENCLOSURE {um(side)} {um(end)} ;",
            f"  LAYER {above} ;",
            f"    ENCLOSURE {um(side)} {um(end)} ;",
            f"  LAYER {name} ;",
            f"    RECT {um(-size / 2)} {um(-size / 2)} {um(size / 2)} {um(size / 2)} ;",
            f"    SPACING {um(size + space)} BY {um(size + space)} ;",
            f"    RESISTANCE {ohm} ;",
            f"END {name}_GEN",
            "",
        ]
    out.append("END LIBRARY")
    write("libs.ref/ptm22_sc/techlef/ptm22_sc__nom.tlef", "\n".join(out) + "\n")


# ---- layers: names, GDS numbers ----


def layers():
    """(name, purpose, gds layer, datatype) of every layer drawn."""
    rows = [(name, "drawing", layer, dt) for name, layer, dt, _ in R.BASE]
    for name in R.METAL_GDS:
        rows += [
            (name, "drawing", R.METAL_GDS[name], R.DRAWING),
            (name, "pin", R.METAL_GDS[name], R.PIN),
            (name, "label", R.METAL_GDS[name], R.LABEL),
        ]
        via = f"V{name[1:]}"
        if via in R.VIA_GDS:
            rows.append((via, "drawing", R.VIA_GDS[via], R.DRAWING))
    rows.append((R.BOUNDARY[0], "drawing", R.BOUNDARY[1], R.BOUNDARY[2]))
    return sorted(rows, key=lambda row: (row[2], row[3]))


def lyp():
    out = ['<?xml version="1.0" encoding="utf-8"?>', "<layer-properties>"]
    for name, purpose, layer, dt in layers():
        colour, pattern = R.LOOK[name]
        if purpose == "pin":
            pattern = "I1"
        if purpose == "label":
            pattern, colour = "I1", colour
        out += [
            " <properties>",
            f"  <frame-color>{colour}</frame-color>",
            f"  <fill-color>{colour}</fill-color>",
            "  <frame-brightness>0</frame-brightness>",
            "  <fill-brightness>0</fill-brightness>",
            f"  <dither-pattern>{pattern}</dither-pattern>",
            "  <line-style/>",
            "  <valid>true</valid>",
            f"  <visible>{'true' if purpose != 'label' else 'false'}</visible>",
            "  <transparent>false</transparent>",
            "  <width>1</width>",
            "  <marked>false</marked>",
            "  <xfill>false</xfill>",
            "  <animation>0</animation>",
            f"  <name>{name}.{purpose} - {layer}/{dt}</name>",
            f"  <source>{layer}/{dt}@1</source>",
            " </properties>",
        ]
    out.append("</layer-properties>")
    write("libs.tech/klayout/ptm22.lyp", "\n".join(out) + "\n")


def layer_map():
    """KLayout's LEF/DEF layer map: a LEF layer and purpose to GDS. A pin
    is metal: drawn on the layer itself and again on its pin datatype,
    with its name as text on the label datatype (as Magic writes them)."""
    out = ["# LEF/DEF layer, purpose, GDS layer, datatype (KLayout's map)"]
    for name, purpose, layer, dt in layers():
        if name in ("NWELL", "DIFF", "NIMP", "PIMP", "POLY", "LPDEV", "BOUNDARY"):
            out.append(f"{name} NET {layer} {dt}")
        elif purpose == "drawing":
            out.append(f"{name} {'NET,SPNET,PIN,LEFPIN,VIA' if name.startswith('M') else 'NET,SPNET,VIA'} {layer} {dt}")
        elif purpose == "pin":
            out.append(f"{name} PIN,LEFPIN {layer} {dt}")
        else:
            out.append(f"NAME {name}/PIN {layer} {dt}")
    out.append(f"DIEAREA ALL {R.BOUNDARY[1]} {R.BOUNDARY[2]}")
    write("libs.tech/klayout/ptm22.map", "\n".join(out) + "\n")


def stack():
    out = [
        "# ptm22's stack: where each layer sits and how thick it is, in microns",
        "# above the substrate. Made by tools/make.py from tools/rules.py.",
        "#",
        "# The layer the standard cells mark their box with: BOUNDARY.",
        f"cell-area {R.BOUNDARY[1]}/{R.BOUNDARY[2]}",
        "",
        "# layer   bottom   thickness",
    ]
    gds = {name: (layer, dt) for name, layer, dt, _ in R.BASE}
    gds.update({name: (layer, R.DRAWING) for name, layer in R.METAL_GDS.items()})
    gds.update({name: (layer, R.DRAWING) for name, layer in R.VIA_GDS.items()})
    for name, (bottom, thick) in R.STACK_UM.items():
        layer, dt = gds[name]
        out.append(f"{layer}/{dt:<6} {bottom:<8} {thick:<9} # {name}")
    write("libs.tech/creda/ptm22.stack", "\n".join(out) + "\n")


# ---- the models in corners ----


def corners():
    cards = {"": (ROOT / "models/22nm_hp.pm").read_text(), "_lp": (ROOT / "models/22nm_lp.pm").read_text()}

    def shifted(corner, suffix):
        c = R.CORNERS[corner]
        text = cards[suffix]

        def model(kind, body):
            def vth(m):
                value = float(m.group(2))
                value += c["dvth"] if kind == "nmos" else -c["dvth"]
                return f"{m.group(1)}{value:.5f}"

            def u0(m):
                return f"{m.group(1)}{float(m.group(2)) * c['mobility']:.6g}"

            body = re.sub(r"(vth0\s*=\s*)(-?[0-9.eE+-]+)", vth, body, count=1)
            body = re.sub(r"(\bu0\s*=\s*)(-?[0-9.eE+-]+)", u0, body, count=1)
            return body

        parts = re.split(r"(?m)^(?=\.model)", text)
        out = []
        for part in parts:
            kind = re.match(r"\.model\s+\S+\s+(\S+)", part)
            out.append(model(kind.group(1).lower(), part) if kind else part)
        return "".join(out).replace(".model  nmos  nmos", f".model ptm22_nfet{suffix} nmos").replace(
            ".model  pmos  pmos", f".model ptm22_pfet{suffix} pmos"
        )

    out = [
        "* ptm22: PTM 22 nm HP (Metal Gate / High-K / Strained-Si) in corners.",
        "* Y. Cao, Predictive Technology Model for Robust Nanoelectronic Design, Springer 2011;",
        "* W. Zhao, Y. Cao, IEEE Trans. Electron Devices 53(11), 2006. https://mec.umn.edu/ptm",
        "* Made by tools/make.py: tt as published; ss and ff with vth0 moved by dvth",
        "* (both slower or both faster) and u0 scaled.",
        "* Use: .lib ptm22.lib tt   then the devices ptm22_nfet and ptm22_pfet.",
        "* Each corner also has PTM 22 nm LP, ptm22_nfet_lp and ptm22_pfet_lp, shifted the",
        "* same way: the SRAM arrays' devices (under LPDEV), on their supply VDDA.",
        "",
    ]
    for corner, c in R.CORNERS.items():
        out += [
            f".lib {corner}",
            f"* vdd {c['vdd']} V, vdda {c['vdda']} V, {c['temp']} C, dvth {c['dvth']:+} V, mobility x{c['mobility']}",
            shifted(corner, "").strip(),
            shifted(corner, "_lp").strip(),
            f".endl {corner}",
            "",
        ]
    write("libs.tech/ngspice/ptm22.lib", "\n".join(out) + "\n")


# ---- the rules, for people ----


def rules_md():
    out = [
        "# ptm22 rules",
        "",
        "Made by `tools/make.py` from `tools/rules.py`; change them there. Lengths in nm.",
        "",
        f"Grid {R.GRID_NM} nm. Gate length {R.GATE_LENGTH}, contacted gate pitch {R.CPP}. "
        f"Standard cells {R.TRACKS} tracks, {R.CELL_HEIGHT} tall, on a site {R.SITE_WIDTH} wide; "
        f"rails {R.RAIL_WIDTH} on M1.",
        "",
        "## Base layers",
        "",
        "| Rule | Layer(s) | Value | What |",
        "| --- | --- | --- | --- |",
    ]
    out += [f"| {rid} | {layer} | {value} | {what} |" for rid, layer, value, what in R.BASE_RULES]
    out += [
        "",
        "## Metals",
        "",
        "| Layer | GDS | Direction | Pitch | Width | Spacing | Thickness | R (Ohm/sq) |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for name, direction, pitch, width, space, thick, rho in R.METALS:
        rsq = rho * 1e-8 / (thick * 1e-9)
        out.append(
            f"| {name} | {R.METAL_GDS[name]} | {direction} | {pitch} | {width} | {space} | {thick} | {rsq:.3f} |"
        )
    out += [
        "",
        "## Cuts",
        "",
        "| Cut | From | To | Size | Spacing | Enclosure, sides | Enclosure, ends | R (Ohm) |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for name, below, above, size, space, side, end, ohm in R.CUTS:
        out.append(f"| {name} | {below} | {above} | {size} | {space} | {side} | {end} | {ohm} |")
    out += [
        "",
        "## GDS layers",
        "",
        "| Layer | Purpose | GDS |",
        "| --- | --- | --- |",
    ]
    out += [f"| {name} | {purpose} | {layer}/{dt} |" for name, purpose, layer, dt in layers()]
    write("RULES.md", "\n".join(out) + "\n")


def drc_deck():
    """KLayout's DRC deck: every rule of rules.py a layout can break.

        klayout -b -r ptm22.drc -rd input=cell.gds -rd report=cell.lyrdb
    """

    def nm(value):
        return f"{value / 1000:.4f}".rstrip("0").rstrip(".")

    rule = {rid: value for rid, _, value, _ in R.BASE_RULES}
    base = {name: (layer, dt) for name, layer, dt, _ in R.BASE}
    out = [
        "# ptm22's DRC deck, for KLayout. Made by tools/make.py from tools/rules.py.",
        "#   klayout -b -r ptm22.drc -rd input=<gds> -rd report=<lyrdb> [-rd top=<cell>]",
        "# (LibreLane's KLayout.DRC names the cell topcell.)",
        "$top ||= $topcell",
        '$top ? source($input, $top) : source($input)',
        'report("ptm22 DRC", $report)',
        "deep",
        "",
    ]
    for name, (layer, dt) in base.items():
        out.append(f"{name.lower()} = input({layer}, {dt})")
    for name, layer in R.METAL_GDS.items():
        # A metal is its drawing and its pins: pins are metal too.
        out.append(f"{name.lower()} = input({layer}, {R.DRAWING}) + input({layer}, {R.PIN})")
    for name, layer in R.VIA_GDS.items():
        out.append(f"{name.lower()} = input({layer}, {R.DRAWING})")
    out += [
        "gate = poly & diff",
        "pdiff = diff & pimp",
        "ndiff = diff & nimp",
        "",
        "# ---- base layers ----",
        f'nwell.width({nm(rule["NW.1"])}).output("NW.1", "n-well width < {rule["NW.1"]} nm")',
        f'nwell.space({nm(rule["NW.2"])}).output("NW.2", "n-well spacing < {rule["NW.2"]} nm")',
        f'nwell.enclosing(pdiff, {nm(rule["NW.3"])}).output("NW.3", "n-well enclosure of p+ diffusion < {rule["NW.3"]} nm")',
        # p+ diffusion outside the well is a substrate tap, and n+ inside it
        # a well tap: no transistor of either may be there.
        f'(pdiff & poly).not(nwell).output("NW.3b", "PMOS gate outside the n-well")',
        f'(ndiff & poly & nwell).output("NW.3c", "NMOS gate in the n-well")',
        f'diff.width({nm(rule["DF.1"])}).output("DF.1", "diffusion width < {rule["DF.1"]} nm")',
        f'diff.space({nm(rule["DF.2"])}).output("DF.2", "diffusion spacing < {rule["DF.2"]} nm")',
        f'ndiff.not(nwell).separation(nwell, {nm(rule["DF.3"])}).output("DF.3", "n+ diffusion to n-well < {rule["DF.3"]} nm")',
        f'pdiff.not(nwell).separation(nwell, {nm(rule["TP.1"])}).output("TP.1", "substrate tap to n-well < {rule["TP.1"]} nm")',
        f'diff.not(nimp + pimp).output("IM.0", "diffusion with no implant")',
        f'(nimp & pimp).output("IM.1", "n+ and p+ implants overlap")',
        f'poly.width({nm(rule["PO.1"])}).output("PO.1", "poly width < {rule["PO.1"]} nm (the gate length)")',
        f'lpdev.enclosing(gate.inside(lpdev), {nm(rule["LP.1"])}).output("LP.1", "LPDEV enclosure of a gate < {rule["LP.1"]} nm")',
        'gate.interacting(lpdev).not_inside(lpdev).output("LP.2", "a gate partly under LPDEV")',
        f'lpdev.width({nm(rule["LP.3"])}).output("LP.3", "LPDEV width < {rule["LP.3"]} nm")',
        f'lpdev.space({nm(rule["LP.4"])}).output("LP.4", "LPDEV spacing < {rule["LP.4"]} nm")',
        f'poly.space({nm(rule["PO.2"])}).output("PO.2", "poly spacing < {rule["PO.2"]} nm")',
        f'poly.enclosing(gate, {nm(rule["PO.3"])}, projection).polygons.not(diff).output("PO.3", "poly past diffusion < {rule["PO.3"]} nm")',
        # Poly beside diffusion, not the gate's own edges where it crosses.
        f'poly.not(diff).edges.not(diff.edges).separation(diff.edges, {nm(rule["PO.5"])}, projection).output("PO.5", "poly to unrelated diffusion < {rule["PO.5"]} nm")',
        "",
        "# ---- contacts ----",
        f'cont.edges.without_length({nm(rule["CO.1"])}).output("CO.1", "contact not {rule["CO.1"]} nm square")',
        f'cont.space({nm(rule["CO.2"])}).output("CO.2", "contact spacing < {rule["CO.2"]} nm")',
        f'cont.and(diff).separation(gate, {nm(rule["CO.3"])}).output("CO.3", "diffusion contact to gate < {rule["CO.3"]} nm")',
        f'cont.not(diff + poly).output("CO.0", "contact on neither diffusion nor poly")',
        f'cont.and(gate).output("CO.6", "contact on a gate")',
        f'diff.enclosing(cont.and(diff), {nm(rule["CO.4"])}).output("CO.4", "diffusion enclosure of contact < {rule["CO.4"]} nm")',
        f'poly.enclosing(cont.and(poly), {nm(rule["CO.5"])}).output("CO.5", "poly enclosure of contact < {rule["CO.5"]} nm")',
        'cont.not(m1).output("CO.7", "contact not covered by M1")',
        "",
        "# ---- metals and vias ----",
    ]
    for name, _, _, width, space, _, _ in R.METALS:
        m = name.lower()
        area = (width / 1000) ** 2 * R.MIN_AREA_SQUARES
        out += [
            f'{m}.width({nm(width)}).output("{name}.W", "{name} width < {width} nm")',
            f'{m}.space({nm(space)}).output("{name}.S", "{name} spacing < {space} nm")',
            f'{m}.with_area(nil, {area:.6f}).output("{name}.A", "{name} area < {area * 1e6:.0f} nm^2")',
        ]
    for name, below, above, size, space, side, end, _ in R.CUTS:
        if below == "DIFF":
            continue
        v = name.lower()
        out += [
            f'{v}.edges.without_length({nm(size)}).output("{name}.1", "{name} not {size} nm square")',
            f'{v}.space({nm(space)}).output("{name}.2", "{name} spacing < {space} nm")',
            f'{v}.not({below.lower()}).output("{name}.3", "{name} not on {below}")',
            f'{v}.not({above.lower()}).output("{name}.4", "{name} not under {above}")',
            f'{below.lower()}.enclosing({v}, {nm(side)}).output("{name}.5", "{below} enclosure of {name} < {side} nm")',
            f'{above.lower()}.enclosing({v}, {nm(side)}).output("{name}.6", "{above} enclosure of {name} < {side} nm")',
        ]
    out += [
        "",
        "# ---- the grid ----",
        f'(diff + poly + cont + {" + ".join(n.lower() for n in R.METAL_GDS)}).ongrid({nm(R.GRID_NM)}).output("GRID", "off the {R.GRID_NM} nm grid")',
    ]
    write("libs.tech/klayout/ptm22.drc", "\n".join(out) + "\n")


def lvs_deck():
    """KLayout's LVS deck: a cell's transistors, diodes and nets from its
    layout, compared with its netlist.

        klayout -b -r ptm22.lvs -rd input=cell.gds -rd schematic=cell.sp -rd report=cell.lvsdb

    A cell has no taps of its own: the row's tap cells join the n-well to
    VDD and the substrate to VSS. So the rails, found by their labels, are
    joined to the well and the substrate here, as the taps will join them.
    """
    base = {name: (layer, dt) for name, layer, dt, _ in R.BASE}
    m1 = R.METAL_GDS["M1"]
    out = [
        "# ptm22's LVS deck, for KLayout. Made by tools/make.py from tools/rules.py.",
        "#   klayout -b -r ptm22.lvs -rd input=<gds> -rd schematic=<spice> -rd report=<lvsdb>",
        "source($input)",
        "schematic($schematic)",
        "report_lvs($report)",
        "deep",
        "",
    ]
    for name, (layer, dt) in base.items():
        out.append(f"{name.lower()} = input({layer}, {dt})")
    for name, layer in R.METAL_GDS.items():
        out.append(f"{name.lower()} = input({layer}, {R.DRAWING}) + input({layer}, {R.PIN})")
    for name, layer in R.VIA_GDS.items():
        out.append(f"{name.lower()} = input({layer}, {R.DRAWING})")
    out += [
        f"m1_text = labels({m1}, {R.LABEL})",
        "bulk = polygon_layer",
        "",
        "pdiff = diff & pimp",
        "ndiff = diff & nimp",
        "pgate_all = (pdiff & poly) & nwell",
        "ngate_all = (ndiff & poly).not(nwell)",
        "# Under LPDEV, a gate is an LP device.",
        "pgate = pgate_all.not(lpdev)",
        "ngate = ngate_all.not(lpdev)",
        "pgate_lp = pgate_all & lpdev",
        "ngate_lp = ngate_all & lpdev",
        "psd = (pdiff & nwell) - pgate_all",
        "nsd = ndiff.not(nwell) - ngate_all",
        "ntap = ndiff & nwell",
        "ptap = pdiff.not(nwell)",
        "# n+ diffusion with no gate: an antenna diode to the substrate.",
        "ndio = nsd.not_interacting(ngate_all)",
        "",
        'extract_devices(mos4("ptm22_pfet"), { "SD" => psd, "G" => pgate, "W" => nwell, "tS" => psd, "tD" => psd, "tG" => poly, "tW" => nwell })',
        'extract_devices(mos4("ptm22_nfet"), { "SD" => nsd, "G" => ngate, "W" => bulk, "tS" => nsd, "tD" => nsd, "tG" => poly, "tW" => bulk })',
        'extract_devices(mos4("ptm22_pfet_lp"), { "SD" => psd, "G" => pgate_lp, "W" => nwell, "tS" => psd, "tD" => psd, "tG" => poly, "tW" => nwell })',
        'extract_devices(mos4("ptm22_nfet_lp"), { "SD" => nsd, "G" => ngate_lp, "W" => bulk, "tS" => nsd, "tD" => nsd, "tG" => poly, "tW" => bulk })',
        'extract_devices(diode("ptm22_ndiode"), { "P" => ndio, "N" => ndio, "tA" => bulk, "tC" => ndio })',
        "",
        "connect(psd, cont)",
        "connect(nsd, cont)",
        "connect(ntap, cont)",
        "connect(ptap, cont)",
        "connect(ndio, cont)",
        "connect(poly, cont)",
        "connect(cont, m1)",
        *(f"connect({below.lower()}, {name.lower()})\nconnect({name.lower()}, {above.lower()})"
          for name, below, above, *_ in R.CUTS if below != "DIFF"),
        "connect(m1, m1_text)",
        "connect(nwell, ntap)",
        'connect_global(bulk, "VSS")',
        'connect_global(ptap, "VSS")',
        "# The rails, joined to the well and the substrate as the row's taps join them.",
        'vdd_rail = m1.interacting(m1_text.texts("VDD"))',
        'vss_rail = m1.interacting(m1_text.texts("VSS"))',
        "connect(vdd_rail, m1)",
        "connect(nwell, vdd_rail)",
        "connect(vss_rail, m1)",
        'connect_global(vss_rail, "VSS")',
        "",
        "# Fingers side by side are one transistor, in both. A cell of no",
        "# devices (a fill, the tap) is kept: its rails are its pins.",
        "netlist.make_top_level_pins",
        "netlist.combine_devices",
        "schematic.combine_devices",
        'puts(compare ? "LVS match" : "LVS mismatch")',
    ]
    write("libs.tech/klayout/ptm22.lvs", "\n".join(out) + "\n")


# ---- Magic and Netgen ----


def magic_tech():
    """Magic's tech file: each GDS layer a type of its own, the metals
    joined through their vias, and LEF's layer names, for LibreLane's
    Magic steps (stream-out, the design's LEF, extraction for LVS).

    A via is a contact type exactly as big as its cut: no squares are
    made on output, so a GDS read in and written out is unchanged. The
    base layers are kept but not made into devices: LVS of a design is
    cell by cell (each cell's transistors are checked by ptm22.lvs).
    One lambda is one grid step, 1 nm."""
    metals = [name for name, *_ in R.METALS]
    n = len(metals)
    base = [name for name, *_ in R.BASE]
    via = {f"V{i + 1}": (metals[i], metals[i + 1]) for i in range(n - 1)}

    def t(name):  # a layer's Magic type
        return name.lower()

    out = [
        "# ptm22's Magic tech: a synthetic 22 nm process, which no fab makes.",
        "# Made by tools/make.py from tools/rules.py. Lengths in nm (one lambda).",
        "tech",
        "  format 35",
        "  ptm22",
        "end",
        "",
        "version",
        "  version 1",
        '  description "ptm22: synthetic 22 nm, for LibreLane (stream-out, LEF, LVS extraction)"',
        "end",
        "",
        "planes",
        *(f"  {t(b)}" for b in base),
        *(f"  metal{i + 1}" for i in range(n)),
        "  comment",
        "end",
        "",
        "types",
        *(f"  {t(b)} {t(b)}" for b in base),
    ]
    for i, m in enumerate(metals):
        out.append(f"  metal{i + 1} {t(m)},metal{i + 1}")
        if f"V{i + 1}" in via:
            out.append(f"  metal{i + 1} v{i + 1}")
        out.append(f" -metal{i + 1} obs{t(m)}")
    out += ["  comment boundary", "end", "", "contact"]
    out += [f"  {t(v)} {t(lo)} {t(hi)}" for v, (lo, hi) in via.items()]
    out += ["  stackable", "end", "", "aliases"]
    out += [f"  all{t(m)} *{t(m)}" for m in metals]
    out += ["end", "", "styles", "  styletype mos"]
    looks = {"nwell": 12, "diff": 2, "nimp": 50, "pimp": 51, "poly": 1, "cont": 32, "lpdev": 52}
    out += [f"  {t(b)} {looks.get(t(b), 53)}" for b in base]
    for i, m in enumerate(metals):
        out.append(f"  {t(m)} {20 + i % 8}")
        out.append(f"  obs{t(m)} {20 + i % 8}")
        if f"V{i + 1}" in via:
            out.append(f"  v{i + 1} {20 + i % 8} 32")
    out += ["  boundary 33", "end", "", "compose"]
    # An obstruction painted over metal (a cell's LEF has them over its own
    # rails) leaves the metal: else a pin would be lost under it.
    for i, m in enumerate(metals):
        on_plane = [t(m)] + [f"v{k}" for k in (i, i + 1) if f"V{k}" in via]
        out += [f"  paint {have} obs{t(m)} {have}" for have in on_plane]
    out += ["end", "", "connect"]
    out += [f"  {t(b)} {t(b)}" for b in base]
    out += [f"  all{t(m)} all{t(m)}" for m in metals]
    out += ["end", ""]

    # GDS out and in: drawing, pins (from port labels), labels.
    gds = {name: (layer, dt) for name, layer, dt, _ in R.BASE}
    out += ["cifoutput", "style gdsii", " scalefactor 1 nanometers", " options calma-permissive-labels",
            " gridlimit 1", ""]
    for b in base:
        out += [f" layer {b} {t(b)}", f"  calma {gds[b][0]} {gds[b][1]}"]
    for i, m in enumerate(metals):
        g = R.METAL_GDS[m]
        out += [f" layer {m} all{t(m)}", f"  calma {g} {R.DRAWING}",
                f" layer {m}PIN", f"  labels all{t(m)} port", f"  calma {g} {R.PIN}",
                f" layer {m}TXT", f"  labels all{t(m)}", f"  calma {g} {R.LABEL}"]
        if f"V{i + 1}" in via:
            out += [f" layer V{i + 1} v{i + 1}", f"  calma {R.VIA_GDS[f'V{i + 1}']} {R.DRAWING}"]
    # The outline: drawn, or a cell's fixed box (the design's die area).
    out += [" templayer CELLBOUND", "  boundary", f" layer {R.BOUNDARY[0]} boundary", "  or CELLBOUND",
            f"  calma {R.BOUNDARY[1]} {R.BOUNDARY[2]}", "end", ""]

    out += ["cifinput", "style gdsii", " scalefactor 1 nanometers", " gridlimit 1",
            " options ignore-unknown-layer-labels", ""]
    for b in base:
        out += [f" layer {t(b)} {b}", f"  labels {b}", f" calma {b} {gds[b][0]} {gds[b][1]}"]
    for m in metals:
        g = R.METAL_GDS[m]
        out += [f" layer {t(m)} {m},{m}PIN,{m}TXT", f"  labels {m}", f"  labels {m}PIN port",
                f"  labels {m}TXT text", f" calma {m} {g} {R.DRAWING}", f" calma {m}PIN {g} {R.PIN}",
                f" calma {m}TXT {g} {R.LABEL}"]
    # The cuts last: a contact painted over its metals.
    for v in via:
        out += [f" layer {t(v)} {v}", f" calma {v} {R.VIA_GDS[v]} {R.DRAWING}"]
    out += [f" layer boundary {R.BOUNDARY[0]}", f" calma {R.BOUNDARY[0]} {R.BOUNDARY[1]} {R.BOUNDARY[2]}",
            "end", ""]

    # Width and spacing of the metals and cuts: a partial deck (the
    # signoff is ptm22.drc), so that Magic's own checks mean something.
    # Before `lef`, which takes a wire's width from here.
    out += ["drc", " style drc variants (fast),(full)", ""]
    for name, _, _, width, space, *_ in R.METALS:
        out += [f' width all{t(name)} {width} "{name}.W: {name} width < {width} nm"',
                f' spacing all{t(name)} all{t(name)} {space} touching_ok "{name}.S: {name} spacing < {space} nm"']
    for name, below, _, size, space, *_ in R.CUTS:
        if below != "DIFF":
            out += [f' width {t(name)} {size} "{name}.1: {name} width < {size} nm"',
                    f' spacing {t(name)} {t(name)} {space} touching_ok "{name}.2: {name} spacing < {space} nm"']
    out += ["end", ""]

    out += ["lef"]
    out += [f"  masterslice {t(b)} {b}" for b in ("NWELL", "DIFF", "POLY")]
    out += [f"  routing {t(m)} {m}" for m in metals]
    out += ["  cut cont CONT"] + [f"  cut {t(v)} {v}" for v in via]
    out += [f"  obs obs{t(m)} {m}" for m in metals]
    # A via in a cell's obstructions is an obstruction on the metal under it.
    out += [f"  obs obs{t(lo)} {v}" for v, (lo, _) in via.items()]
    out += ["end", ""]

    # Extraction: nets only (no devices), with each metal's sheet
    # resistance in milliohms.
    out += ["extract", " style ngspice", " cscale 1", " lambda 0.1", " units microns", " step 10",
            " sidehalo 1", ""]
    out += [f" planeorder {t(b)} {k}" for k, b in enumerate(base)]
    out += [f" planeorder metal{i + 1} {len(base) + i}" for i in range(n)]
    out.append(f" planeorder comment {len(base) + n}")
    for name, _, _, _, _, thick, rho in R.METALS:
        out.append(f" resist all{t(name)}/metal{metals.index(name) + 1} {round(rho * 1e-8 / (thick * 1e-9) * 1000)}")
    for name, *_, ohm in R.CUTS:
        if name in via:
            out.append(f" contact {t(name)} {ohm * 1000:g}")
    out += ["end", "", "wiring", "end", "", "router", "end", "", "plowing", "end", "", "plot", "end", ""]
    write("libs.tech/magic/ptm22.tech", "\n".join(out))
    write("libs.tech/magic/ptm22.magicrc", "\n".join([
        "# ptm22's .magicrc: LibreLane's Magic steps start from this. Made by tools/make.py.",
        "set PTM22_MAGIC [file dirname [file normalize [info script]]]",
        "tech load $PTM22_MAGIC/ptm22.tech",
        'if {[tech name] != "ptm22"} {quit -noprompt}',
        "source $PTM22_MAGIC/ptm22.tcl",
        "snap internal",
        "ext2spice scale off",
        "",
    ]))
    write("libs.tech/magic/ptm22.tcl", "\n".join([
        "# ptm22's Magic setup (LibreLane's MAGIC_PDK_SETUP), sourced by ptm22.magicrc.",
        "set VDD VDD",
        "set GND VSS",
        "set SUB VSS",
        "",
    ]))


def netgen_setup():
    """Netgen's setup for LVS: the transistors (for a netlist with
    them in it), and the cells that carry no logic left out."""
    devices = ["ptm22_nfet", "ptm22_pfet", "ptm22_nfet_lp", "ptm22_pfet_lp"]
    out = [
        "# ptm22's Netgen setup, for LVS. Made by tools/make.py.",
        "permute default",
        "property default",
        "property parallel none",
        "set cells1 [cells list -all -circuit1]",
        "set cells2 [cells list -all -circuit2]",
        "",
        "# Transistors: source and drain swap; fingers side by side are one.",
        f"foreach dev {{{' '.join(devices)}}} {{",
        "    foreach c {1 2} {",
        '        if {[lsearch [set cells$c] $dev] >= 0} {',
        '            permute "-circuit$c $dev" 1 3',
        '            property "-circuit$c $dev" parallel enable',
        '            property "-circuit$c $dev" parallel {l critical}',
        '            property "-circuit$c $dev" parallel {w add}',
        '            property "-circuit$c $dev" tolerance {l 0.01} {w 0.01}',
        '            property "-circuit$c $dev" delete mult',
        "        }",
        "    }",
        "}",
        "",
        "# Fills, the tap and decaps only join the rails: not compared.",
        "foreach c {1 2} {",
        "    foreach cell [set cells$c] {",
        f"        if {{[regexp {{^{SCL}__(fill|tapvpwrvgnd|decap)_[0-9]+$}} $cell]}} {{",
        '            ignore class "-circuit$c $cell"',
        "        }",
        "    }",
        "}",
        "",
        "# A cell black-boxed in LVS: its pins matched by name.",
        "if {[model blackbox]} {",
        "    foreach cell $cells1 {",
        '        if {[model "-circuit1 $cell"] == "blackbox" && [lsearch $cells2 $cell] >= 0} {',
        '            equate pins "-circuit1 $cell" "-circuit2 $cell"',
        "        }",
        "    }",
        "}",
        "",
    ]
    write("libs.tech/netgen/ptm22_setup.tcl", "\n".join(out))


# ---- LibreLane ----

SCL = "ptm22_sc"


def lib_tag(corner):
    """The Liberty files' corner tag, as liberty.py names them: tt_0p80v_25c."""
    v = R.CORNERS[corner]
    volts = f"{v['vdd']:.2f}".replace(".", "p")
    temp = f"m{-v['temp']}" if v["temp"] < 0 else f"{v['temp']}"
    return f"{corner}_{volts}v_{temp}c"


def lyt():
    """KLayout's technology: the DBU and the layer properties. LibreLane's
    stream-out reads it, with the layer map and the cells' GDS."""
    out = [
        '<?xml version="1.0" encoding="utf-8"?>',
        "<technology>",
        " <name>ptm22</name>",
        " <description>ptm22: a synthetic 22 nm process (made by tools/make.py)</description>",
        f" <dbu>{1 / R.DBU_PER_UM}</dbu>",
        " <layer-properties_file>ptm22.lyp</layer-properties_file>",
        " <add-other-layers>true</add-other-layers>",
        "</technology>",
    ]
    write("libs.tech/klayout/ptm22.lyt", "\n".join(out) + "\n")


def librelane():
    """LibreLane's PDK config (libs.tech/librelane/config.tcl) and the cell
    library's (ptm22_sc/config.tcl, tracks.info). Signoff is KLayout's:
    the stream-out, and DRC with ptm22.drc; there is no Magic tech."""
    tags = {c: lib_tag(c) for c in R.CORNERS}
    root = "$::env(PDK_ROOT)/$::env(PDK)"
    ref = f"{root}/libs.ref/$::env(STD_CELL_LIBRARY)"
    lib_dict = " ".join(f'"*_{tags[c]}" "{ref}/lib/{SCL}__{tags[c]}.lib"' for c in R.CORNERS)
    rail = R.RAIL_WIDTH / 1000
    out = [
        "# ptm22's LibreLane config: a synthetic 22 nm process, which no fab makes.",
        "# Made by tools/make.py from tools/rules.py.",
        "set ::env(PROCESS) 22",
        f"set ::env(DEF_UNITS_PER_MICRON) {R.DBU_PER_UM}",
        "",
        f"if {{ ![info exist ::env(STD_CELL_LIBRARY)] }} {{ set ::env(STD_CELL_LIBRARY) {SCL} }}",
        f"if {{ ![info exist ::env(STD_CELL_LIBRARY_OPT)] }} {{ set ::env(STD_CELL_LIBRARY_OPT) {SCL} }}",
        "",
        'set ::env(VDD_PIN) "VDD"',
        'set ::env(GND_PIN) "VSS"',
        f'set ::env(VDD_PIN_VOLTAGE) "{R.CORNERS["tt"]["vdd"]:.2f}"',
        'set ::env(GND_PIN_VOLTAGE) "0.00"',
        'set ::env(SCL_POWER_PINS) "VDD"',
        'set ::env(SCL_GROUND_PINS) "VSS"',
        "",
        "# The tech LEF (one: nominal); the cells.",
        f'set ::env(TECH_LEFS) "nom_* {ref}/techlef/$::env(STD_CELL_LIBRARY)__nom.tlef"',
        f'set ::env(CELL_LEFS) [glob "{ref}/lef/*.lef"]',
        f'set ::env(CELL_GDS) [glob "{ref}/gds/*.gds"]',
        f'set ::env(CELL_SPICE_MODELS) [glob "{ref}/spice/*.spice"]',
        "",
        "# Timing: a Liberty per corner, nominal wires.",
        f"set ::env(LIB) [dict create {lib_dict}]",
        f'set ::env(STA_CORNERS) "{" ".join(f"nom_{tags[c]}" for c in R.CORNERS)}"',
        f'set ::env(DEFAULT_CORNER) "nom_{tags["tt"]}"',
        'set ::env(TIMING_VIOLATION_CORNERS) "*tt*"',
        "set ::env(MAX_FANOUT_CONSTRAINT) 10",
        # 10 ps: a flip-flop and a gate are about 40 ps here, so sky130's share
        # of a period would ask every short path for hold buffers.
        "set ::env(CLOCK_UNCERTAINTY_CONSTRAINT) 0.01",
        "set ::env(CLOCK_TRANSITION_CONSTRAINT) 0.05",
        "set ::env(TIME_DERATING_CONSTRAINT) 5",
        "set ::env(IO_DELAY_CONSTRAINT) 20",
        "",
        "# Signoff: KLayout's stream-out and DRC; Magic's stream-out beside it (the two",
        "# compared by XOR), the design's LEF, and extraction for Netgen's LVS. OpenRCX",
        "# extracts the wires for the final timing (one set of rules for every corner).",
        f'set ::env(RCX_RULESETS) "nom_* {root}/libs.tech/openrcx/ptm22.rules"',
        'set ::env(PRIMARY_GDSII_STREAMOUT_TOOL) "klayout"',
        f'set ::env(KLAYOUT_TECH) "{root}/libs.tech/klayout/ptm22.lyt"',
        f'set ::env(KLAYOUT_PROPERTIES) "{root}/libs.tech/klayout/ptm22.lyp"',
        f'set ::env(KLAYOUT_DEF_LAYER_MAP) "{root}/libs.tech/klayout/ptm22.map"',
        f'set ::env(KLAYOUT_DRC_RUNSET) "{root}/libs.tech/klayout/ptm22.drc"',
        f'set ::env(MAGICRC) "{root}/libs.tech/magic/ptm22.magicrc"',
        f'set ::env(MAGIC_TECH) "{root}/libs.tech/magic/ptm22.tech"',
        f'set ::env(MAGIC_PDK_SETUP) "{root}/libs.tech/magic/ptm22.tcl"',
        f'set ::env(NETGEN_SETUP) "{root}/libs.tech/netgen/ptm22_setup.tcl"',
        "",
        f'set ::env(TRACKS_INFO_FILE) "{root}/libs.tech/librelane/$::env(STD_CELL_LIBRARY)/tracks.info"',
        "",
        "# Power: M1 rails, M4 straps up, M5 across.",
        "set ::env(FP_PDN_RAIL_LAYER) M1",
        "set ::env(FP_PDN_VERTICAL_LAYER) M4",
        "set ::env(FP_PDN_HORIZONTAL_LAYER) M5",
        "set ::env(FP_PDN_RAIL_OFFSET) 0",
        f"set ::env(FP_PDN_RAIL_WIDTH) {rail}",
        "set ::env(FP_PDN_VWIDTH) 0.256",
        "set ::env(FP_PDN_HWIDTH) 0.256",
        "set ::env(FP_PDN_VSPACING) 0.256",
        "set ::env(FP_PDN_HSPACING) 0.256",
        "set ::env(FP_PDN_VOFFSET) 2",
        "set ::env(FP_PDN_VPITCH) 12.8",
        "set ::env(FP_PDN_HOFFSET) 2",
        "set ::env(FP_PDN_HPITCH) 12.8",
        "set ::env(FP_PDN_CORE_RING_VWIDTH) 0.256",
        "set ::env(FP_PDN_CORE_RING_HWIDTH) 0.256",
        "set ::env(FP_PDN_CORE_RING_VSPACING) 0.256",
        "set ::env(FP_PDN_CORE_RING_HSPACING) 0.256",
        "set ::env(FP_PDN_CORE_RING_VOFFSET) 1",
        "set ::env(FP_PDN_CORE_RING_HOFFSET) 1",
        'set ::env(MACRO_BLOCKAGES_LAYER) "M1 M2 M3 M4"',
        "",
        "# Routing: M2 up (M1 is the cells'), pins on M2 and M3, the clock from M4",
        "# (a sixth of M2's and M3's resistance), and timed as such before routing.",
        'set ::env(FP_IO_HLAYER) "M3"',
        'set ::env(FP_IO_VLAYER) "M2"',
        'set ::env(RT_MIN_LAYER) "M2"',
        'set ::env(RT_MAX_LAYER) "M6"',
        'set ::env(RT_CLOCK_MIN_LAYER) "M4"',
        'set ::env(CLOCK_WIRE_RC_LAYERS) "M4 M5"',
        'set ::env(SIGNAL_WIRE_RC_LAYERS) "M2 M3"',
        # One per routing layer of the tech LEF, M1 up: M1 is the cells'.
        f'set ::env(GRT_LAYER_ADJUSTMENTS) "{",".join(["0.99"] + ["0"] * (len(R.METALS) - 1))}"',
        "set ::env(FP_TAPCELL_DIST) 10",
        "set ::env(HEURISTIC_ANTENNA_THRESHOLD) 90",
        "",
        f'source "{root}/libs.tech/librelane/$::env(STD_CELL_LIBRARY)/config.tcl"',
    ]
    write("libs.tech/librelane/config.tcl", "\n".join(out) + "\n")

    def cell(name):
        return f"{SCL}__{name}"

    out = [
        f"# {SCL}'s LibreLane config. Made by tools/make.py.",
        f'set ::env(PLACE_SITE) "ptm22_site"',
        f'set ::env(WELLTAP_CELL) "{cell("tapvpwrvgnd_1")}"',
        # The row's ends: a fill, whose n-well stops at its edges; the logic
        # cells' and decaps' n-well reach 35 nm past theirs, which beside a
        # fill lands in its well, but at a row's open end is a sliver.
        f'set ::env(ENDCAP_CELL) "{cell("fill_2")}"',
        f'set ::env(FILL_CELLS) "{cell("fill_1")} {cell("fill_2")} {cell("fill_4")} {cell("fill_8")}"',
        f'set ::env(DECAP_CELLS) "{cell("decap_4")} {cell("decap_8")}"',
        f'set ::env(DIODE_CELL) "{cell("diode_2")}/DIODE"',
        f'set ::env(SYNTH_DRIVING_CELL) "{cell("inv_2")}/Y"',
        f'set ::env(SYNTH_BUFFER_CELL) "{cell("buf_1")}/A/X"',
        f'set ::env(SYNTH_TIEHI_CELL) "{cell("tiehi_1")}/HI"',
        f'set ::env(SYNTH_TIELO_CELL) "{cell("tielo_1")}/LO"',
        "set ::env(OUTPUT_CAP_LOAD) 5",
        "set ::env(MAX_TRANSITION_CONSTRAINT) 0.2",
        "set ::env(MAX_CAPACITANCE_CONSTRAINT) 0.05",
        f'set ::env(CTS_ROOT_BUFFER) "{cell("clkbuf_8")}"',
        # clkbuf_4 and _8; not clkbuf_1, a tree with it in is twice as slow.
        # With clkbuf_4 alone the tree covers distance in chains of one
        # fanout and cannot upsize a loaded stage, and the load differences
        # become skew: RV_CHIP's reg tree was 34 buffers deep with 60 to
        # 200 ps between same-depth branches.
        f'set ::env(CTS_CLK_BUFFERS) "{cell("clkbuf_4")} {cell("clkbuf_8")}"',
        f'set ::env(CELL_PAD_EXCLUDE) "{cell("tap*")} {cell("decap*")} {cell("fill*")}"',
        "set ::env(GPL_CELL_PADDING) 0",
        "set ::env(DPL_CELL_PADDING) 0",
        f'set ::env(SYNTH_EXCLUDED_CELL_FILE) "{root}/libs.tech/librelane/{SCL}/synth_exclude.cells"',
        f'set ::env(PNR_EXCLUDED_CELL_FILE) "{root}/libs.tech/librelane/{SCL}/pnr_exclude.cells"',
    ]
    write(f"libs.tech/librelane/{SCL}/config.tcl", "\n".join(out) + "\n")
    # Synthesis never picks the physical cells, nor dly_1: its function is
    # buf_1's, and mapping to a cell made of series resistance would hand
    # synthesis a buffer a hundred times too slow. The repair passes keep
    # it: repair_timing -hold picks the slowest buffer the library offers.
    physical = ["tapvpwrvgnd_1", "fill_1", "fill_2", "fill_4", "fill_8", "decap_4", "decap_8", "diode_2", "dly_1"]
    write(f"libs.tech/librelane/{SCL}/synth_exclude.cells", "\n".join(cell(c) for c in physical) + "\n")
    write(f"libs.tech/librelane/{SCL}/pnr_exclude.cells", "")
    # The flow's steps this PDK has no files for yet, taken out (or one put
    # in another's place): LibreLane reads `meta` from a design's config, and
    # the server puts this there for a run on ptm22. Magic's DRC is left out:
    # its deck is partial, and KLayout's is the signoff.
    no_magic_drc = ["Magic.DRC", "Checker.MagicDRC"]
    steps = {s: None for s in no_magic_drc + ["OpenROAD.IRDropReport"]}
    meta = {"version": 2, "flow": "Classic", "substituting_steps": steps}
    write("libs.tech/librelane/meta.json", json.dumps(meta, indent=1) + "\n")
    # Design settings sized for these cells, which LibreLane takes only from a
    # design's config: the server puts them in a run's config unless it sets
    # them. Hold is repaired to a margin of 10 ps, as LibreLane's 0.1 ns is
    # for sky130's: a 4096 flip-flop pipeline needs 37 buffers at 10 ps, and
    # more buffers than it has cells at 20 ps with the clock's old settings.
    # The clock tree's leaves are groups of 8 sinks within 20 um; LibreLane's
    # own groups, sized for sky130, make three times the buffers.
    defaults = {"PL_RESIZER_HOLD_SLACK_MARGIN": 0.01, "GRT_RESIZER_HOLD_SLACK_MARGIN": 0.01,
                "CTS_SINK_CLUSTERING_SIZE": 8, "CTS_SINK_CLUSTERING_MAX_DIAMETER": 20}
    write("libs.tech/librelane/defaults.json", json.dumps(defaults, indent=1) + "\n")
    tracks = []
    for name, _, pitch, *_ in R.METALS:
        for axis, offset in zip(("X", "Y"), track_offsets(pitch)):
            tracks.append(f"{name} {axis} {um(offset)} {um(pitch)}")
    write(f"libs.tech/librelane/{SCL}/tracks.info", "\n".join(tracks) + "\n")


def check():
    """What the rules must hold among themselves, said before anything is
    written."""
    wrong = []
    for name, _, pitch, width, space, _, _ in R.METALS:
        if width + space != pitch:
            wrong.append(f"{name}: width {width} + spacing {space} is not its pitch {pitch}")
        if width % (2 * R.GRID_NM):
            wrong.append(f"{name}: width {width} is odd: a centred wire's edges fall off the grid")
    for name, below, above, size, _, side, end, _ in R.CUTS:
        # A pad is widened to its wire (see `tlef`); it must also fit the
        # wire's pitch.
        for layer in (below, above):
            if not layer.startswith("M"):
                continue
            _, _, pitch, width, space, _, _ = metal(layer)
            if max(size + 2 * side, width) > pitch - space:
                wrong.append(f"{name}: its {layer} pad is wider than a wire on {layer}'s pitch allows")
            if (size + 2 * end) % (2 * R.GRID_NM) or (size + 2 * side) % (2 * R.GRID_NM):
                wrong.append(f"{name}: a pad on {layer} has an edge off the grid")
    for name, _, _, _, _, thick, _ in R.METALS:
        if round(R.STACK_UM[name][1] * 1000) != thick:
            wrong.append(f"{name}: the stack has it {R.STACK_UM[name][1]} um thick, the metals {thick} nm")
    names = list(R.STACK_UM)
    for lower, upper in zip(names[4:], names[5:]):
        if abs(sum(R.STACK_UM[lower]) - R.STACK_UM[upper][0]) > 1e-9:
            wrong.append(f"the stack: {upper} does not sit on {lower}")
    if R.CELL_HEIGHT != R.TRACKS * metal("M1")[2]:
        wrong.append(f"cell height {R.CELL_HEIGHT} is not {R.TRACKS} M1 tracks")
    if R.SITE_WIDTH != metal("M2")[2]:
        wrong.append(f"site width {R.SITE_WIDTH} is not M2's pitch")
    if wrong:
        raise SystemExit("rules.py does not hold together:\n  " + "\n  ".join(wrong))


def rcx_stack():
    """The metals as tools/rcx_reference.py reads them, for OpenRCX's rules:
    each one's bottom, thickness and width (nm) and sheet resistance."""
    layers = {}
    for name, _, _, width, _, thick, rho in R.METALS:
        bottom, _ = R.STACK_UM[name]
        layers[name] = {"z": round(bottom * 1000), "t": thick, "w": width, "rsq": round(rho * 1e-8 / (thick * 1e-9), 4)}
    write("libs.tech/openrcx/stack.json", json.dumps({"eps": R.DIELECTRIC_K, "layers": layers}, indent=1) + "\n")


if __name__ == "__main__":
    check()
    tlef()
    lyp()
    layer_map()
    stack()
    corners()
    rules_md()
    drc_deck()
    lvs_deck()
    lyt()
    magic_tech()
    netgen_setup()
    rcx_stack()
    librelane()
