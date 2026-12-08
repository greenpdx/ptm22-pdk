"""ptm22's rules: the one place its geometry, layers and stack are written.

Every file of the PDK that says something about layers (the tech LEF, the
layer map, KLayout's layer properties, CReda's stack, the rules table) is
made from this by `make.py`. Lengths are in nanometres unless named `_um`.
"""

# The grid every shape sits on, and the database unit of the tech LEF.
GRID_NM = 1
DBU_PER_UM = 1000

# A transistor.
GATE_LENGTH = 22  # drawn; PTM's Leff is about this, less lint
CPP = 128  # contacted gate pitch: gate, contact, gate. Twice the M1 pitch, so
# that a gate and the contacts either side of it each have an M1 track:
# lclayout routes on a grid of half the gate pitch. (A 22 nm process has
# about 90, with one-way M1 and double patterning; ptm22 keeps the 22 nm
# gate and takes a 28 nm-like pitch instead.)

# A standard cell: 11 tracks of M1, the site one M2 track wide.
TRACKS = 11
SITE_WIDTH = 64
CELL_HEIGHT = 704  # TRACKS * M1 pitch
RAIL_WIDTH = 64  # VDD and VSS on M1, along the top and bottom

# Base layers (not routed): GDS layer, datatype, and what each is.
BASE = [
    # name     gds  dt  what
    ("NWELL", 1, 0, "n-well, where the PMOS sit"),
    ("DIFF", 2, 0, "active area: diffusion, sources and drains"),
    ("NIMP", 3, 0, "n+ implant: NMOS diffusion and n-well taps"),
    ("PIMP", 4, 0, "p+ implant: PMOS diffusion and substrate taps"),
    ("POLY", 5, 0, "gate (metal gate in the process; poly by name)"),
    ("CONT", 6, 0, "contact: diffusion or gate up to M1"),
    # Transistors under LPDEV are PTM's LP ones (thicker oxide, higher
    # threshold): the SRAM arrays', on their own supply VDDA.
    ("LPDEV", 7, 0, "low-power devices: SRAM arrays' transistors (PTM LP)"),
]

# Routing layers, bottom up. Direction, pitch, width, spacing (nm),
# thickness (nm), and its effective resistivity (uOhm cm): copper at
# these widths, its surface and grain scattering counted, is near 4.
METALS = [
    # name dir  pitch width space thick  rho
    # Even widths, so a wire centred on its track has its edges on the grid.
    ("M1", "H", 64, 32, 32, 60, 4.5),
    ("M2", "V", 64, 32, 32, 60, 4.5),
    ("M3", "H", 64, 32, 32, 60, 4.5),
    ("M4", "V", 128, 64, 64, 120, 3.2),
    ("M5", "H", 128, 64, 64, 120, 3.2),
    ("M6", "V", 128, 64, 64, 120, 3.2),
    ("M7", "H", 720, 360, 360, 720, 2.2),
    ("M8", "V", 720, 360, 360, 720, 2.2),
]
# GDS layer of each metal and of the via above it.
METAL_GDS = {"M1": 10, "M2": 12, "M3": 14, "M4": 16, "M5": 18, "M6": 20, "M7": 22, "M8": 24}
VIA_GDS = {"V1": 11, "V2": 13, "V3": 15, "V4": 17, "V5": 19, "V6": 21, "V7": 23}
# Datatypes: drawing, pin, label. A cell's outline is its own layer.
DRAWING, PIN, LABEL = 0, 2, 5
BOUNDARY = ("BOUNDARY", 100, 0, "a cell's outline: its place and size")

# Cuts: name, between, size (square), spacing, the metal's enclosure of
# it on its two sides and at its two ends, and its resistance (Ohm).
CUTS = [
    # name   below  above  size space side end   ohm
    ("CONT", "DIFF", "M1", 28, 36, 2, 8, 30.0),
    ("V1", "M1", "M2", 28, 36, 2, 12, 15.0),
    ("V2", "M2", "M3", 28, 36, 2, 12, 15.0),
    ("V3", "M3", "M4", 28, 36, 2, 18, 12.0),
    ("V4", "M4", "M5", 56, 72, 4, 16, 5.0),
    ("V5", "M5", "M6", 56, 72, 4, 16, 5.0),
    ("V6", "M6", "M7", 56, 72, 4, 60, 4.0),
    ("V7", "M7", "M8", 320, 400, 20, 40, 0.5),
]

# Rules of the base layers that a DRC deck and the cell generator need.
BASE_RULES = [
    # rule id, layer(s), value (nm), what
    ("NW.1", "NWELL", 300, "width"),
    ("NW.2", "NWELL", 300, "spacing"),
    ("NW.3", "NWELL DIFF", 80, "enclosure of PMOS diffusion"),
    ("DF.1", "DIFF", 50, "width"),
    ("DF.2", "DIFF", 60, "spacing"),
    ("DF.3", "DIFF NWELL", 80, "NMOS diffusion to n-well"),
    ("TP.1", "DIFF NWELL", 80, "substrate tap (p+ diffusion outside the n-well) to n-well"),
    ("PO.1", "POLY", GATE_LENGTH, "width (the gate length)"),
    ("PO.2", "POLY", 40, "spacing (gates themselves sit a gate pitch apart)"),
    ("PO.3", "POLY DIFF", 30, "extension past diffusion (end cap)"),
    ("PO.4", "DIFF POLY", 45, "extension of diffusion past the gate"),
    ("PO.5", "POLY DIFF", 20, "spacing of unrelated poly to diffusion"),
    ("CO.1", "CONT", 28, "size, exactly (square)"),
    ("CO.2", "CONT", 36, "spacing"),
    ("CO.3", "CONT POLY", 18, "contact on diffusion to gate"),
    ("CO.4", "DIFF CONT", 5, "diffusion enclosure of contact"),
    ("CO.5", "POLY CONT", 5, "poly enclosure of contact"),
    ("IM.1", "NIMP PIMP", 0, "n+ and p+ implants abut, never overlap"),
    ("IM.2", "NIMP DIFF", 20, "implant enclosure of diffusion"),
    ("LP.1", "LPDEV POLY", 40, "LPDEV enclosure of a gate under it"),
    ("LP.2", "LPDEV POLY", 0, "a gate is wholly under LPDEV or wholly out of it"),
    ("LP.3", "LPDEV", 300, "width"),
    ("LP.4", "LPDEV", 300, "spacing"),
]

# Where each layer sits: bottom and thickness, in microns above the
# substrate's surface, and the dielectric under the metals (low-k).
STACK_UM = {
    "NWELL": (-0.30, 0.30),
    "DIFF": (0.0, 0.04),
    "POLY": (0.045, 0.05),
    "CONT": (0.04, 0.08),
    "M1": (0.12, 0.06),
    "V1": (0.18, 0.06),
    "M2": (0.24, 0.06),
    "V2": (0.30, 0.06),
    "M3": (0.36, 0.06),
    "V3": (0.42, 0.08),
    "M4": (0.50, 0.12),
    "V4": (0.62, 0.10),
    "M5": (0.72, 0.12),
    "V5": (0.84, 0.10),
    "M6": (0.94, 0.12),
    "V6": (1.06, 0.40),
    "M7": (1.46, 0.72),
    "V7": (2.18, 0.50),
    "M8": (2.68, 0.72),
}
DIELECTRIC_K = 2.7

# Colours for KLayout and CReda: fill (frame the same), KLayout pattern.
LOOK = {
    "NWELL": ("#c8a464", "I9"),
    "DIFF": ("#00cc66", "I5"),
    "NIMP": ("#9ccc00", "I1"),
    "PIMP": ("#cc9c00", "I1"),
    "POLY": ("#ff0000", "I9"),
    "CONT": ("#ffffff", "I0"),
    "LPDEV": ("#8080ff", "I3"),
    "M1": ("#3c8cff", "I5"),
    "V1": ("#90c0ff", "I0"),
    "M2": ("#ff66cc", "I9"),
    "V2": ("#ffa8e0", "I0"),
    "M3": ("#33cccc", "I5"),
    "V3": ("#99eeee", "I0"),
    "M4": ("#cc66ff", "I9"),
    "V4": ("#e0b0ff", "I0"),
    "M5": ("#ffcc33", "I5"),
    "V5": ("#ffe699", "I0"),
    "M6": ("#66cc33", "I9"),
    "V6": ("#b3e699", "I0"),
    "M7": ("#ff8040", "I5"),
    "V7": ("#ffc0a0", "I0"),
    "M8": ("#a0a0ff", "I9"),
    "BOUNDARY": ("#808080", "I1"),
}

# The transistors as the cells draw them: unit widths, and the supply.
WN = 90  # nm
WP = 135  # nm, 1.5 times: PTM's PMOS is about that much weaker
VDD = 0.8

# Corners: the models' threshold shifted (V, NMOS and PMOS alike made
# slower or faster) and mobility scaled, with the supply and temperature.
# VDDA is the SRAM arrays' supply, for the LP devices (PTM made them for
# 0.95 V), moved with the corner as VDD is.
CORNERS = {
    "tt": {"dvth": 0.0, "mobility": 1.00, "vdd": 0.80, "vdda": 0.95, "temp": 25},
    "ss": {"dvth": 0.03, "mobility": 0.90, "vdd": 0.72, "vdda": 0.855, "temp": 100},
    "ff": {"dvth": -0.03, "mobility": 1.10, "vdd": 0.88, "vdda": 1.045, "temp": -40},
}

# The widest transistor drawn in one piece: a row of a cell holds about
# this much between the rail and the middle. Wider ones are fingers.
MAX_FINGER = 136

# A metal shape's least area, in squares of its own width.
MIN_AREA_SQUARES = 1
