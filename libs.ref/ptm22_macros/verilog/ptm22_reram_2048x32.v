// ptm22_reram_2048x32: 2048 words of 32 bits of ReRAM, non-volatile, rewritable, on the write supply VPP.
// ptm22, a predictive process that no fab makes. A model of what the circuit does (tools/reram.py).
`timescale 1ps/1fs
module ptm22_reram_2048x32 #(
    parameter P_INIT = "",                 // a $readmemh file of the 2048 words, one a line
    parameter integer P_RD_CLKS = 2,       // clocks from the request's edge to RDY, a read
    parameter integer P_WR_CLKS = 96     // the same for a write: read, SET and RESET, verify, up to 4 rounds, at 40 MHz
) (
`ifdef USE_POWER_PINS
    inout VDD,
    inout VSS,
`endif
    input CLK,
    input EN,
    input WE,
    input [10:0] A,
    input [31:0] DIN,
    output reg [31:0] DOUT,
    output reg RDY,
    input VPP
);
    // EN high at a clock edge while not busy: the request (WE, A, DIN) is taken. P_RD_CLKS edges
    // later (a read) RDY is 1 for one clock and DOUT has word A; P_WR_CLKS edges later (a write)
    // RDY is 1 for one clock and word A has DIN. EN is ignored while busy. +reram=<file> loads
    // the words ($readmemh, 2048 words, one a line); +reram_stuck=<n> makes cell n (word n / 32,
    // bit n % 32) keep its loaded value through writes, a worn cell for a design's write-verify.
    reg [31:0] words [0:2047];
    reg [1023:0] file;
    integer stuck_at, i, left;
    reg busy, we_q;
    reg [10:0] a_q;
    reg [31:0] din_q, keep;
    initial begin
        for (i = 0; i < 2048; i = i + 1) words[i] = 0;
        stuck_at = -1; busy = 0; left = 0; RDY = 0; DOUT = 0; we_q = 0; a_q = 0; din_q = 0;
        if (P_INIT != "") $readmemh(P_INIT, words);
        if ($value$plusargs("reram=%s", file)) $readmemh(file, words);
        if (!$value$plusargs("reram_stuck=%d", stuck_at)) stuck_at = -1;
    end
    always @(posedge CLK) begin
        RDY <= 1'b0;
        if (busy) begin
            left = left - 1;
            if (left == 0) begin
                busy = 0; RDY <= 1'b1;
                if (we_q) begin
                    keep = 0;
                    if (stuck_at >= 0 && stuck_at / 32 == a_q) keep[stuck_at % 32] = 1'b1;
                    words[a_q] = (din_q & ~keep) | (words[a_q] & keep);
                end else DOUT <= words[a_q];
            end
        end else if (EN) begin
            busy = 1; we_q = WE; a_q = A; din_q = DIN;
            left = WE ? P_WR_CLKS : P_RD_CLKS;
        end
    end
endmodule
