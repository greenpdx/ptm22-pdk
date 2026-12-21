// ptm22_reram_1024x32: blackbox for synthesis (see ptm22_reram_1024x32.v for its behaviour).
(* blackbox *)
module ptm22_reram_1024x32 (
`ifdef USE_POWER_PINS
    inout VDD,
    inout VSS,
`endif
    input CLK,
    input EN,
    input WE,
    input [9:0] A,
    input [31:0] DIN,
    output [31:0] DOUT,
    output RDY,
    input VPP
);
endmodule
