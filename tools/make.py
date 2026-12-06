"""Writes ptm22's layer files from `rules.py`:

    libs.ref/ptm22_sc/techlef/ptm22_sc__nom.tlef   the tech LEF (sites, layers, vias, R and C)
    libs.tech/klayout/ptm22.lyp                     KLayout's layer properties (also CReda's)
    libs.tech/klayout/ptm22.map                     LEF/DEF layers to GDS, for stream-out
    libs.tech/creda/ptm22.stack                     CReda's 3D stack
    libs.tech/ngspice/ptm22.lib                     the models in corners: .lib tt, ss, ff
    RULES.md                                        the rules, as a table

    python3 tools/make.py        (from the repository's top folder)
"""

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
            f"  OFFSET {um(pitch / 2)} ;",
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

        def rect(layer):
            # The pad: the cut and its enclosure, never narrower than
            # the layer's own wire.
            _, direction, _, width, _, _, _ = metal(layer)
            along, across = max(half + end, width / 2), max(half + side, width / 2)
            x, y = (along, across) if direction == "H" else (across, along)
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
    """KLayout's LEF/DEF layer map: a LEF layer and purpose to GDS."""
    purposes = {"drawing": "NET,SPNET,VIA", "pin": "PIN", "label": "LEFPIN,LABEL"}
    out = ["# LEF/DEF layer, purpose, GDS layer, datatype (KLayout's map)"]
    for name, purpose, layer, dt in layers():
        if name in ("NWELL", "DIFF", "NIMP", "PIMP", "POLY", "BOUNDARY"):
            out.append(f"{name} {purposes.get(purpose, 'NET')} {layer} {dt}")
        else:
            out.append(f"{name} {purposes[purpose]} {layer} {dt}")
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
    # The server hands clients their drawing files from its tech folder.
    serve = ROOT.parent.parent / "tech/ptm22"
    serve.mkdir(parents=True, exist_ok=True)
    for made in ("libs.tech/creda/ptm22.stack", "libs.tech/klayout/ptm22.lyp"):
        (serve / Path(made).name).write_text((ROOT / made).read_text())


# ---- the models in corners ----


def corners():
    card = (ROOT / "models/22nm_hp.pm").read_text()

    def shifted(corner):
        c = R.CORNERS[corner]
        text = card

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
        return "".join(out).replace(".model  nmos  nmos", ".model ptm22_nfet nmos").replace(
            ".model  pmos  pmos", ".model ptm22_pfet pmos"
        )

    out = [
        "* ptm22: PTM 22 nm HP (Metal Gate / High-K / Strained-Si) in corners.",
        "* Y. Cao, Predictive Technology Model for Robust Nanoelectronic Design, Springer 2011;",
        "* W. Zhao, Y. Cao, IEEE Trans. Electron Devices 53(11), 2006. https://mec.umn.edu/ptm",
        "* Made by tools/make.py: tt as published; ss and ff with vth0 moved by dvth",
        "* (both slower or both faster) and u0 scaled.",
        "* Use: .lib ptm22.lib tt   then the devices ptm22_nfet and ptm22_pfet.",
        "",
    ]
    for corner, c in R.CORNERS.items():
        out += [
            f".lib {corner}",
            f"* vdd {c['vdd']} V, {c['temp']} C, dvth {c['dvth']:+} V, mobility x{c['mobility']}",
            shifted(corner).strip(),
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
        "pgate = (pdiff & poly) & nwell",
        "ngate = (ndiff & poly).not(nwell)",
        "psd = (pdiff & nwell) - pgate",
        "nsd = ndiff.not(nwell) - ngate",
        "ntap = ndiff & nwell",
        "ptap = pdiff.not(nwell)",
        "# n+ diffusion with no gate: an antenna diode to the substrate.",
        "ndio = nsd.not_interacting(ngate)",
        "",
        'extract_devices(mos4("ptm22_pfet"), { "SD" => psd, "G" => pgate, "W" => nwell, "tS" => psd, "tD" => psd, "tG" => poly, "tW" => nwell })',
        'extract_devices(mos4("ptm22_nfet"), { "SD" => nsd, "G" => ngate, "W" => bulk, "tS" => nsd, "tD" => nsd, "tG" => poly, "tW" => bulk })',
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
