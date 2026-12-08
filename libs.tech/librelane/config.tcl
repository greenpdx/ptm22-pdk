# ptm22's LibreLane config: a synthetic 22 nm process, which no fab makes.
# Made by tools/make.py from tools/rules.py.
set ::env(PROCESS) 22
set ::env(DEF_UNITS_PER_MICRON) 1000

if { ![info exist ::env(STD_CELL_LIBRARY)] } { set ::env(STD_CELL_LIBRARY) ptm22_sc }
if { ![info exist ::env(STD_CELL_LIBRARY_OPT)] } { set ::env(STD_CELL_LIBRARY_OPT) ptm22_sc }

set ::env(VDD_PIN) "VDD"
set ::env(GND_PIN) "VSS"
set ::env(VDD_PIN_VOLTAGE) "0.80"
set ::env(GND_PIN_VOLTAGE) "0.00"
set ::env(SCL_POWER_PINS) "VDD"
set ::env(SCL_GROUND_PINS) "VSS"

# The tech LEF (one: nominal); the cells.
set ::env(TECH_LEFS) "nom_* $::env(PDK_ROOT)/$::env(PDK)/libs.ref/$::env(STD_CELL_LIBRARY)/techlef/$::env(STD_CELL_LIBRARY)__nom.tlef"
set ::env(CELL_LEFS) [glob "$::env(PDK_ROOT)/$::env(PDK)/libs.ref/$::env(STD_CELL_LIBRARY)/lef/*.lef"]
set ::env(CELL_GDS) [glob "$::env(PDK_ROOT)/$::env(PDK)/libs.ref/$::env(STD_CELL_LIBRARY)/gds/*.gds"]
set ::env(CELL_SPICE_MODELS) [glob "$::env(PDK_ROOT)/$::env(PDK)/libs.ref/$::env(STD_CELL_LIBRARY)/spice/*.spice"]

# Timing: a Liberty per corner, nominal wires.
set ::env(LIB) [dict create "*_tt_0p80v_25c" "$::env(PDK_ROOT)/$::env(PDK)/libs.ref/$::env(STD_CELL_LIBRARY)/lib/ptm22_sc__tt_0p80v_25c.lib" "*_ss_0p72v_100c" "$::env(PDK_ROOT)/$::env(PDK)/libs.ref/$::env(STD_CELL_LIBRARY)/lib/ptm22_sc__ss_0p72v_100c.lib" "*_ff_0p88v_m40c" "$::env(PDK_ROOT)/$::env(PDK)/libs.ref/$::env(STD_CELL_LIBRARY)/lib/ptm22_sc__ff_0p88v_m40c.lib"]
set ::env(STA_CORNERS) "nom_tt_0p80v_25c nom_ss_0p72v_100c nom_ff_0p88v_m40c"
set ::env(DEFAULT_CORNER) "nom_tt_0p80v_25c"
set ::env(TIMING_VIOLATION_CORNERS) "*tt*"
set ::env(MAX_FANOUT_CONSTRAINT) 10
set ::env(CLOCK_UNCERTAINTY_CONSTRAINT) 0.01
set ::env(CLOCK_TRANSITION_CONSTRAINT) 0.05
set ::env(TIME_DERATING_CONSTRAINT) 5
set ::env(IO_DELAY_CONSTRAINT) 20

# Signoff: KLayout's stream-out and DRC; Magic's stream-out beside it (the two
# compared by XOR), the design's LEF, and extraction for Netgen's LVS. OpenRCX
# extracts the wires for the final timing (one set of rules for every corner).
set ::env(RCX_RULESETS) "nom_* $::env(PDK_ROOT)/$::env(PDK)/libs.tech/openrcx/ptm22.rules"
set ::env(PRIMARY_GDSII_STREAMOUT_TOOL) "klayout"
set ::env(KLAYOUT_TECH) "$::env(PDK_ROOT)/$::env(PDK)/libs.tech/klayout/ptm22.lyt"
set ::env(KLAYOUT_PROPERTIES) "$::env(PDK_ROOT)/$::env(PDK)/libs.tech/klayout/ptm22.lyp"
set ::env(KLAYOUT_DEF_LAYER_MAP) "$::env(PDK_ROOT)/$::env(PDK)/libs.tech/klayout/ptm22.map"
set ::env(KLAYOUT_DRC_RUNSET) "$::env(PDK_ROOT)/$::env(PDK)/libs.tech/klayout/ptm22.drc"
set ::env(MAGICRC) "$::env(PDK_ROOT)/$::env(PDK)/libs.tech/magic/ptm22.magicrc"
set ::env(MAGIC_TECH) "$::env(PDK_ROOT)/$::env(PDK)/libs.tech/magic/ptm22.tech"
set ::env(MAGIC_PDK_SETUP) "$::env(PDK_ROOT)/$::env(PDK)/libs.tech/magic/ptm22.tcl"
set ::env(NETGEN_SETUP) "$::env(PDK_ROOT)/$::env(PDK)/libs.tech/netgen/ptm22_setup.tcl"

set ::env(TRACKS_INFO_FILE) "$::env(PDK_ROOT)/$::env(PDK)/libs.tech/librelane/$::env(STD_CELL_LIBRARY)/tracks.info"

# Power: M1 rails, M4 straps up, M5 across.
set ::env(FP_PDN_RAIL_LAYER) M1
set ::env(FP_PDN_VERTICAL_LAYER) M4
set ::env(FP_PDN_HORIZONTAL_LAYER) M5
set ::env(FP_PDN_RAIL_OFFSET) 0
set ::env(FP_PDN_RAIL_WIDTH) 0.064
set ::env(FP_PDN_VWIDTH) 0.256
set ::env(FP_PDN_HWIDTH) 0.256
set ::env(FP_PDN_VSPACING) 0.256
set ::env(FP_PDN_HSPACING) 0.256
set ::env(FP_PDN_VOFFSET) 2
set ::env(FP_PDN_VPITCH) 12.8
set ::env(FP_PDN_HOFFSET) 2
set ::env(FP_PDN_HPITCH) 12.8
set ::env(FP_PDN_CORE_RING_VWIDTH) 0.256
set ::env(FP_PDN_CORE_RING_HWIDTH) 0.256
set ::env(FP_PDN_CORE_RING_VSPACING) 0.256
set ::env(FP_PDN_CORE_RING_HSPACING) 0.256
set ::env(FP_PDN_CORE_RING_VOFFSET) 1
set ::env(FP_PDN_CORE_RING_HOFFSET) 1
set ::env(MACRO_BLOCKAGES_LAYER) "M1 M2 M3 M4"

# Routing: M2 up (M1 is the cells'), pins on M2 and M3, the clock from M4
# (a sixth of M2's and M3's resistance), and timed as such before routing.
set ::env(FP_IO_HLAYER) "M3"
set ::env(FP_IO_VLAYER) "M2"
set ::env(RT_MIN_LAYER) "M2"
set ::env(RT_MAX_LAYER) "M6"
set ::env(RT_CLOCK_MIN_LAYER) "M4"
set ::env(CLOCK_WIRE_RC_LAYERS) "M4 M5"
set ::env(SIGNAL_WIRE_RC_LAYERS) "M2 M3"
set ::env(GRT_LAYER_ADJUSTMENTS) "0.99,0,0,0,0,0,0,0"
set ::env(FP_TAPCELL_DIST) 10
set ::env(HEURISTIC_ANTENNA_THRESHOLD) 90

source "$::env(PDK_ROOT)/$::env(PDK)/libs.tech/librelane/$::env(STD_CELL_LIBRARY)/config.tcl"
