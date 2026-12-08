# The patterns extracted with the rules, to set beside the reference
# (tools/check_rcx.py). From the repository's top folder:
#   openroad -exit tools/rcx/check.tcl
read_lef libs.ref/ptm22_sc/techlef/ptm22_sc__nom.tlef
read_def build/rcx/patterns.def
define_process_corner -ext_model_index 0 X
extract_parasitics -ext_model_file libs.tech/openrcx/ptm22.rules -cc_model 12 -max_res 0 -context_depth 10 -coupling_threshold 0.1
write_spef build/rcx/extracted.spef
