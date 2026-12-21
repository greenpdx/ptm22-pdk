// ptm22_otp_1024: 32 words of 32 antifuses, a word read at once, programmed one bit at a time from the VQPS supply.
// ptm22, a predictive process that no fab makes. A model of what the circuit does (tools/otp.py).
`timescale 1ps/1fs
module ptm22_otp_1024 #(
    parameter P_INIT = "",                 // a $readmemh file of the 32 words, one a line
    parameter integer P_PROG_CLKS = 4012  // clocks PROG must be held: the 100 us pulse and the shifter at 40 MHz
) (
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
    output reg [31:0] DATA,
    input VQPS
);
    // SENSE high at a clock edge: DATA is word ADDR after that edge, weakly programmed cells
    // read 0 when MARGIN was high with SENSE. PROG high for P_PROG_CLKS edges in a row with one
    // ADDR and BIT and VQPS high: bit BIT of word ADDR is programmed, for good. A cell is never
    // un-programmed. +otp=<file> loads the words ($readmemh, 32 words, one a line);
    // +otp_weak=<n> makes cell n (word n / 32, bit n % 32) program weakly: 1 in a plain
    // read, 0 with MARGIN.
    reg [31:0] words [0:31];
    reg [31:0] weak [0:31];
    reg [1023:0] file;
    integer weak_at, held, i;
    reg [4:0] last_addr, last_bit;
    initial begin
        for (i = 0; i < 32; i = i + 1) begin words[i] = 0; weak[i] = 0; end
        held = 0; weak_at = -1; DATA = 0; last_addr = 0; last_bit = 0;
        if (P_INIT != "") $readmemh(P_INIT, words);
        if ($value$plusargs("otp=%s", file)) $readmemh(file, words);
        if (!$value$plusargs("otp_weak=%d", weak_at)) weak_at = -1;
    end
    always @(posedge CLK) begin
        if (SENSE) DATA <= MARGIN ? (words[ADDR] & ~weak[ADDR]) : words[ADDR];
        if (PROG && VQPS === 1'b1 && (held == 0 || (ADDR == last_addr && BIT == last_bit))) begin
            held = held + 1;
            if (held >= P_PROG_CLKS) begin
                words[ADDR][BIT] = 1'b1;
                if (ADDR * 32 + BIT == weak_at) weak[ADDR][BIT] = 1'b1;
            end
        end else held = 0;
        last_addr <= ADDR; last_bit <= BIT;
    end
endmodule
