# ptm22 for lclayout, the standard cell generator: its layers, rules and
# grid, taken from rules.py. lclayout reads this file as a module.
#
#   lclayout --tech tools/lclayout_tech.py --netlist <cells for lclayout> --cell <name> --output-dir <dir>
#
# All lengths in nanometres (the database unit below).

import os
import sys

# lclayout runs this without a __file__: rules.py is found beside it from
# the PDK's folder, or where PTM22_TOOLS says.
sys.path.insert(0, os.environ.get("PTM22_TOOLS") or os.path.join(os.getcwd(), "tools"))
import rules as R  # noqa: E402

from lclayout.layout.layers import *  # noqa: E402,F401,F403
from lclayout.writer.gds_writer import GdsWriter  # noqa: E402
from lclayout.writer.lef_writer import LefWriter  # noqa: E402

db_unit = 1e-9
transistor_channel_width_sizing = 1

M1 = next(m for m in R.METALS if m[0] == "M1")
M2 = next(m for m in R.METALS if m[0] == "M2")
CONT = next(c for c in R.CUTS if c[0] == "CONT")
V1 = next(c for c in R.CUTS if c[0] == "V1")
rule = {rid: value for rid, _, value, _ in R.BASE_RULES}

base = {name: (layer, dt) for name, layer, dt, _ in R.BASE}
m1, v1, m2 = R.METAL_GDS["M1"], R.VIA_GDS["V1"], R.METAL_GDS["M2"]
output_map = {
    # One diffusion layer with its implant: n+ over NMOS, p+ over PMOS.
    l_ndiffusion: [base["DIFF"], base["NIMP"]],
    l_pdiffusion: [base["DIFF"], base["PIMP"]],
    l_nplus: base["NIMP"],
    l_pplus: base["PIMP"],
    l_nwell: base["NWELL"],
    l_pwell: [],
    l_poly: base["POLY"],
    l_poly_contact: base["CONT"],
    l_ndiff_contact: base["CONT"],
    l_pdiff_contact: base["CONT"],
    l_metal1: (m1, R.DRAWING),
    l_metal1_label: (m1, R.LABEL),
    l_metal1_pin: (m1, R.PIN),
    l_via1: (v1, R.DRAWING),
    l_metal2: (m2, R.DRAWING),
    l_metal2_label: (m2, R.LABEL),
    l_metal2_pin: (m2, R.PIN),
    l_abutment_box: (R.BOUNDARY[1], R.BOUNDARY[2]),
    l_border_horizontal: [],
    l_border_vertical: [],
}

output_writers = [
    LefWriter(
        db_unit=1e-6,
        output_map={l_metal1: "M1", l_via1: "V1", l_metal2: "M2"},
        obstruction_layers=[l_metal1, l_metal2],
        site="ptm22_site",
    ),
    GdsWriter(db_unit=db_unit, output_map=output_map),
]

# Diffusion is contacted, not routed; poly, M1 and M2 route. M2 goes both
# ways unless PTM22_M2_WAYS says "v": a cell whose M2 runs across lies over
# its own pins, where a router's via would land (see layout_cells.py).
routing_layers = {
    l_ndiffusion: "",
    l_pdiffusion: "",
    l_poly: "hv",
    l_metal1: "hv",
    l_metal2: os.environ.get("PTM22_M2_WAYS", "hv"),
}

min_spacing = {
    (l_ndiffusion, l_ndiffusion): rule["DF.2"],
    (l_pdiffusion, l_pdiffusion): rule["DF.2"],
    (l_pdiffusion, l_ndiffusion): rule["DF.2"],
    # A gate contact is drawn with a poly pad CO.5 larger all round, and
    # it is the pad that must keep its spacing to diffusion (PO.5). (Not
    # to poly: lclayout would keep a gate's contact off its own gate.)
    (l_ndiffusion, l_poly_contact): rule["PO.5"] + rule["CO.5"],
    (l_pdiffusion, l_poly_contact): rule["PO.5"] + rule["CO.5"],
    (l_ndiffusion, l_pplus): rule["IM.2"],
    (l_pdiffusion, l_nplus): rule["IM.2"],
    (l_nwell, l_nwell): rule["NW.2"],
    # No p-well is drawn (the substrate is p), but lclayout asks.
    (l_nwell, l_pwell): 0,
    (l_pwell, l_pwell): rule["NW.2"],
    (l_nwell, l_pplus): 10,
    (l_pwell, l_nplus): 10,
    (l_poly, l_ndiffusion): rule["PO.5"],
    (l_poly, l_pdiffusion): rule["PO.5"],
    (l_poly, l_poly): rule["PO.2"],
    (l_poly, l_ndiff_contact): rule["CO.3"],
    (l_poly, l_pdiff_contact): rule["CO.3"],
    # lclayout counts two grid points exactly the spacing apart as a
    # clash, so with wires on a grid of pitch = width + spacing every
    # neighbour of a pin would be taken. It is told 1 nm less: its wires
    # sit on the grid, so what it draws still has the full spacing (the
    # DRC deck checks the real rule).
    (l_metal1, l_metal1): M1[4] - 1,
    (l_metal2, l_metal2): M2[4] - 1,
}

# Pins and the rails on M1, as LibreLane's router reaches them from M2.
pin_layer = l_metal1
power_layer = [l_metal1]
connectable_layers = {l_nwell}

unit_cell_width = R.CPP
unit_cell_height = R.CELL_HEIGHT

# Gates drawn well past their diffusion (the rule's least is PO.3), so
# that each reaches a grid row clear of the diffusion, where its contact
# can go: rows are an M1 pitch apart, and a contact needs half a gate and
# the poly-to-diffusion spacing of room.
gate_extension = M1[2] + R.GATE_LENGTH // 2 + rule["PO.5"] + 1
assert gate_extension >= rule["PO.3"]
# Diffusion from the cell's edge: room for its gate's extension toward
# the rail, and the poly's spacing to what is beyond the cell.
transistor_offset_y = gate_extension + rule["PO.5"]

routing_grid_pitch_x = unit_cell_width // 2
routing_grid_pitch_y = M1[2]
grid_offset_x = routing_grid_pitch_x
grid_offset_y = routing_grid_pitch_y // 2
grid_ys = list(range(grid_offset_y, grid_offset_y + unit_cell_height, routing_grid_pitch_y))

power_rail_width = R.RAIL_WIDTH

minimum_gate_width_nfet = R.WN
minimum_gate_width_pfet = R.WN
minimum_pin_width = M1[3]

# Poly is routed as wide as a gate; only its contact pads are wider.
wire_width = {l_poly: R.GATE_LENGTH, l_metal1: M1[3], l_metal2: M2[3]}
wire_width_horizontal = dict(wire_width)

via_size = {
    l_poly_contact: CONT[3],
    l_pdiff_contact: CONT[3],
    l_ndiff_contact: CONT[3],
    l_via1: V1[3],
}

minimum_width = {l_poly: R.GATE_LENGTH, l_metal1: M1[3], l_metal2: M2[3]}

minimum_enclosure = {
    (l_ndiffusion, l_ndiff_contact): rule["CO.4"],
    (l_pdiffusion, l_pdiff_contact): rule["CO.4"],
    (l_nplus, l_ndiff_contact): 20,
    (l_pplus, l_pdiff_contact): 20,
    (l_nwell, l_nplus): 10,
    (l_pwell, l_pplus): 10,
    (l_poly, l_poly_contact): rule["CO.5"],
    (l_metal1, l_ndiff_contact): (M1[3] - CONT[3]) // 2,
    (l_metal1, l_pdiff_contact): (M1[3] - CONT[3]) // 2,
    (l_metal1, l_poly_contact): (M1[3] - CONT[3]) // 2,
    (l_metal1, l_via1): V1[5],
    (l_metal2, l_via1): V1[5],
    (l_nwell, l_pdiffusion): rule["NW.3"],
    (l_pwell, l_ndiffusion): rule["NW.3"],
}

minimum_notch = {
    l_ndiffusion: rule["DF.2"],
    l_pdiffusion: rule["DF.2"],
    l_poly: rule["PO.2"],
    l_metal1: M1[4],
    l_metal2: M2[4],
    l_nwell: rule["NW.2"],
}

min_area = {l_metal1: M1[3] ** 2 * R.MIN_AREA_SQUARES, l_metal2: M2[3] ** 2 * R.MIN_AREA_SQUARES}

orientation_change_penalty = 100
weights_horizontal = {l_poly: 2, l_metal1: 1, l_metal2: 1}
weights_vertical = {l_poly: 2, l_metal1: 1, l_metal2: 2}
via_weights = {
    (l_metal1, l_ndiffusion): 500,
    (l_metal1, l_pdiffusion): 500,
    (l_metal1, l_pplus): 1,
    (l_metal1, l_nplus): 1,
    (l_metal1, l_poly): 500,
    (l_metal1, l_metal2): 400,
}
multi_via = {(l_metal1, l_poly): 1, (l_metal1, l_metal2): 1}
