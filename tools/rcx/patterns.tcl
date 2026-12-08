# OpenRCX's calibration patterns for ptm22: wires of each metal at a range of
# spacings, over, under and between the other layers. From the repository's
# top folder:  openroad -exit tools/rcx/patterns.tcl
read_lef libs.ref/ptm22_sc/techlef/ptm22_sc__nom.tlef
bench_wires -len 20 -all
file mkdir build/rcx
write_def build/rcx/patterns.def
