# ptm22_sc's LibreLane config. Made by tools/make.py.
set ::env(PLACE_SITE) "ptm22_site"
set ::env(WELLTAP_CELL) "ptm22_sc__tapvpwrvgnd_1"
set ::env(ENDCAP_CELL) "ptm22_sc__fill_2"
set ::env(FILL_CELLS) "ptm22_sc__fill_1 ptm22_sc__fill_2 ptm22_sc__fill_4 ptm22_sc__fill_8"
set ::env(DECAP_CELLS) "ptm22_sc__decap_4 ptm22_sc__decap_8"
set ::env(DIODE_CELL) "ptm22_sc__diode_2/DIODE"
set ::env(SYNTH_DRIVING_CELL) "ptm22_sc__inv_2/Y"
set ::env(SYNTH_BUFFER_CELL) "ptm22_sc__buf_1/A/X"
set ::env(SYNTH_TIEHI_CELL) "ptm22_sc__tiehi_1/HI"
set ::env(SYNTH_TIELO_CELL) "ptm22_sc__tielo_1/LO"
set ::env(OUTPUT_CAP_LOAD) 5
set ::env(MAX_TRANSITION_CONSTRAINT) 0.2
set ::env(MAX_CAPACITANCE_CONSTRAINT) 0.05
set ::env(CTS_ROOT_BUFFER) "ptm22_sc__clkbuf_4"
set ::env(CTS_CLK_BUFFERS) "ptm22_sc__clkbuf_4 ptm22_sc__clkbuf_1"
set ::env(CELL_PAD_EXCLUDE) "ptm22_sc__tap* ptm22_sc__decap* ptm22_sc__fill*"
set ::env(GPL_CELL_PADDING) 0
set ::env(DPL_CELL_PADDING) 0
set ::env(SYNTH_EXCLUDED_CELL_FILE) "$::env(PDK_ROOT)/$::env(PDK)/libs.tech/librelane/ptm22_sc/synth_exclude.cells"
set ::env(PNR_EXCLUDED_CELL_FILE) "$::env(PDK_ROOT)/$::env(PDK)/libs.tech/librelane/ptm22_sc/pnr_exclude.cells"
