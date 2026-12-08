// ptm22_sram_1rw_256x32: blackbox for synthesis (see ptm22_sram_1rw_256x32.v for its behaviour).
(* blackbox *)
module ptm22_sram_1rw_256x32 (
`ifdef USE_POWER_PINS
    inout VDD,
    inout VDDA,
    inout VSS,
`endif
    input CLK,
    input EN,
    input WE,
    input [7:0] A,
    input [31:0] DIN,
    output [31:0] DOUT
);
endmodule
