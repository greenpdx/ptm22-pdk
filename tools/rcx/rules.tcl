# OpenRCX's rules from the patterns and what the field solver says of them
# (tools/rcx_reference.py). From the repository's top folder:
#   openroad -exit tools/rcx/rules.tcl
read_lef libs.ref/ptm22_sc/techlef/ptm22_sc__nom.tlef
read_def build/rcx/patterns.def
bench_read_spef build/rcx/reference.spef
# write_rules puts its file, a log and a scratch file where it runs, and
# takes the file's name as relative to there.
cd build/rcx
write_rules -file ptm22.rules
file mkdir ../../libs.tech/openrcx
file copy -force ptm22.rules ../../libs.tech/openrcx/ptm22.rules
