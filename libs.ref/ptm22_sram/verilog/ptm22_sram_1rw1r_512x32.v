// ptm22_sram_1rw1r_512x32: 512 words x 32 bits, two ports on one clock, ptm22 (a
// synthetic 22 nm process: not manufacturable).
// Port 0 reads and writes: on CLK's rising edge with EN0 high, WE0 high
// writes DIN0 to A0 where WM0 is high (WM0[m]: bits 8m+7 to 8m), WE0 low reads
// A0 onto DOUT0. DOUT0 holds between reads; after a write it is undefined
// until the next read (the sense amplifier fires on every access).
// Port 1 reads: on CLK's rising edge with EN1 high it reads A1 onto DOUT1,
// which holds between reads. Both ports work in the same cycle; a read by
// port 1 of the word port 0 is writing in that cycle is undefined.
`timescale 1ns / 1ps
module ptm22_sram_1rw1r_512x32 (
`ifdef USE_POWER_PINS
    inout VDD,
    inout VDDA,
    inout VSS,
`endif
    input CLK,
    input EN0,
    input WE0,
    input [3:0] WM0,
    input [8:0] A0,
    input [31:0] DIN0,
    output reg [31:0] DOUT0,
    input EN1,
    input [8:0] A1,
    output reg [31:0] DOUT1
);
  reg [31:0] mem [0:511];
  integer m;
  reg [31:0] word;
  always @(posedge CLK) begin
    if (EN0) begin
      if (WE0) begin
        word = mem[A0];
        for (m = 0; m < 4; m = m + 1)
          if (WM0[m]) word[8 * m +: 8] = DIN0[8 * m +: 8];
        mem[A0] <= word;
        DOUT0 <= {32{1'bx}};
      end else begin
        DOUT0 <= mem[A0];
      end
    end
    if (EN1) begin
      if (EN0 && WE0 && A0 == A1) DOUT1 <= {32{1'bx}};
      else DOUT1 <= mem[A1];
    end
  end
endmodule
