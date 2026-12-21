// ptm22_otp_1024: blackbox for synthesis (see ptm22_otp_1024.v for its behaviour).
(* blackbox *)
module ptm22_otp_1024 (
`ifdef USE_POWER_PINS
    inout VDD,
    inout VSS,
`endif
    input CLK,
    input [4:0] ADDR,
    input [4:0] BIT,
    input SENSE,
    input MARGIN,
    input PROG,
    output [31:0] DATA,
    input VQPS
);
endmodule
