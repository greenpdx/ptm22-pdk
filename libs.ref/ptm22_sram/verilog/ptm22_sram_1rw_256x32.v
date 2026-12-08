// ptm22_sram_1rw_256x32: 256 words x 32 bits, one read/write port, ptm22 (a
// synthetic 22 nm process: not manufacturable). Synchronous: on CLK's
// rising edge with EN high, WE high writes DIN to A, WE low reads A onto
// DOUT. DOUT holds between reads; after a write it is undefined until the
// next read (the sense amplifier fires on every access).
`timescale 1ns / 1ps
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
    output reg [31:0] DOUT
);
  reg [31:0] mem [0:255];
  always @(posedge CLK) begin
    if (EN) begin
      if (WE) begin
        mem[A] <= DIN;
        DOUT <= {32{1'bx}};
      end else begin
        DOUT <= mem[A];
      end
    end
  end
endmodule
