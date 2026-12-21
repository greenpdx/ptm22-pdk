// ptm22_sram_1rw1r_2048x32: behavioural model, 2048 x 32, two ports (tools/sram_block.py).
// Port 0 reads and writes with byte masks, port 1 reads; a read gives DOUT
// at the next rising edge. A port 1 read of the word port 0 writes in the
// same clock is undefined (X here).
module ptm22_sram_1rw1r_2048x32 (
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
    reg [31:0] r_D0, r_D1;
    integer i;
    always @(posedge CLK) begin
        if (EN0 && WE0) begin
            for (i = 0; i < 4; i = i + 1)
                if (WM0[i]) mem[A0][8*i +: 8] <= DIN0[8*i +: 8];
        end
        if (EN0 && !WE0) r_D0 <= mem[A0];
        if (EN1) r_D1 <= (EN0 && WE0 && A0 == A1) ? 32'bx : mem[A1];
    end
    assign DOUT0 = r_D0;
    assign DOUT1 = r_D1;
endmodule
