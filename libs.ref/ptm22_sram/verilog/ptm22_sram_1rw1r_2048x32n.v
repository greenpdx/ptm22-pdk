// ptm22_sram_1rw1r_2048x32n: 2048 words x 32 bits, two ports on one clock, ptm22 (a
// synthetic 22 nm process: not manufacturable). Four 512-word banks
// (ptm22_sram_1rw1r_512x32); A0[10:9], A1[10:9] pick the bank.
// Port 0 reads and writes: on CLK's rising edge with EN0 high, WE0 high
// writes DIN0 to A0 where WM0 is high (WM0[m]: bits 8m+7 to 8m), WE0 low reads
// A0 onto DOUT0, which holds until the next read. A write to the bank port 0
// last read from leaves DOUT0 undefined until the next read (that bank's
// sense amplifiers fire on the write); a write to another bank leaves it.
// Port 1 reads: on CLK's rising edge with EN1 high it reads A1 onto DOUT1,
// which holds until the next read. Both ports work in the same cycle; a read
// by port 1 of the word port 0 is writing in that cycle is undefined.
`timescale 1ns / 1ps
module ptm22_sram_1rw1r_2048x32n (
`ifdef USE_POWER_PINS
    inout VDD,
    inout VDDA,
    inout VSS,
`endif
    input CLK,
    input EN0,
    input WE0,
    input [3:0] WM0,
    input [10:0] A0,
    input [31:0] DIN0,
    output [31:0] DOUT0,
    input EN1,
    input [10:0] A1,
    output [31:0] DOUT1
);
  reg [31:0] mem [0:2047];
  reg [31:0] d0 [0:3];  // each bank's DOUT0 and DOUT1
  reg [31:0] d1 [0:3];
  reg [1:0] r_B0, r_B1;  // the bank each port last read
  integer m;
  reg [31:0] word;
  always @(posedge CLK) begin
    if (EN0) begin
      if (WE0) begin
        word = mem[A0];
        for (m = 0; m < 4; m = m + 1)
          if (WM0[m]) word[8 * m +: 8] = DIN0[8 * m +: 8];
        mem[A0] <= word;
        d0[A0[10:9]] <= 32'bx;
      end else begin
        d0[A0[10:9]] <= mem[A0];
        r_B0 <= A0[10:9];
      end
    end
    if (EN1) begin
      if (EN0 && WE0 && A0 == A1) d1[A1[10:9]] <= 32'bx;
      else d1[A1[10:9]] <= mem[A1];
      r_B1 <= A1[10:9];
    end
  end
  assign DOUT0 = d0[r_B0];
  assign DOUT1 = d1[r_B1];
endmodule
