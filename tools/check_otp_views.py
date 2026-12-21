"""The OTP macro's views, tried in the tools a design flow uses: run from the
repository's top folder after `otp.py views`:

    python3 tools/check_otp_views.py

  - Icarus Verilog: the model: words loaded with +otp, read plain and with
    MARGIN, a bit programmed by holding PROG for P_PROG_CLKS edges and read
    back, a weak cell (+otp_weak) reading 1 plain and 0 with MARGIN, PROG
    with VQPS low or for too few edges doing nothing; the blackbox parses;
  - Yosys: a wrapper using the macro synthesized against its Liberty (the
    macro kept as a cell);
  - OpenSTA: the wrapper timed with each corner's Liberty: CLK to DATA, the
    setup and hold checks, the clock's minimum period;
  - KLayout: the LEF read with the standard cells' tech LEF; every pin of the
    blackbox in the LEF; the GDS's outline the LEF's size, its pin shapes and
    labels the LEF's pins.
"""

import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import macro_check as C  # noqa: E402

NAME = "ptm22_otp_1024"
LIB = C.ROOT / "libs.ref/ptm22_macros"


def main():
    t = C.ROOT / "build/otp/test"
    t.mkdir(parents=True, exist_ok=True)
    bad = 0
    conn = ".CLK(CLK), .ADDR(ADDR), .BIT(BIT), .SENSE(SENSE), .MARGIN(MARGIN), .PROG(PROG), .DATA(DATA), .VQPS(VQPS)"
    vdir = LIB / "verilog"
    clks = int(re.search(r"P_PROG_CLKS = (\d+)", (vdir / f"{NAME}.v").read_text()).group(1))

    (t / "words.hex").write_text("\n".join(f"{(k * 0x9e3779b1 + 7) & 0xffffffff:08x}" for k in range(32)) + "\n")
    (t / "tb.v").write_text(f"""`timescale 1ns / 1ps
module tb;
  reg CLK = 0, SENSE = 0, MARGIN = 0, PROG = 0, VQPS = 0;
  reg [4:0] ADDR = 0, BIT = 0;
  wire [31:0] DATA;
  integer i, errors = 0;
  {NAME} m ({conn});
  always #12.5 CLK = ~CLK;
  function [31:0] pat(input integer k);
    begin pat = k * 32'h9e3779b1 + 7; end
  endfunction
  task read(input [4:0] a, input margin);
    begin @(negedge CLK); ADDR = a; MARGIN = margin; SENSE = 1; @(negedge CLK); SENSE = 0; MARGIN = 0; end
  endtask
  task program(input [4:0] a, input [4:0] b, input integer n);
    begin @(negedge CLK); ADDR = a; BIT = b; PROG = 1; repeat (n) @(negedge CLK); PROG = 0; end
  endtask
  initial begin
    for (i = 0; i < 32; i = i + 1) begin read(i, 0); if (DATA !== pat(i)) errors = errors + 1; end
    // word 3 has bit 9 clear: program it, with VQPS up, for exactly P_PROG_CLKS edges
    read(3, 0); if (DATA[9] !== 1'b0) errors = errors + 1;
    program(3, 9, {clks - 1}); read(3, 0); if (DATA[9] !== 1'b0) errors = errors + 1;   // too few edges, VQPS low
    VQPS = 1; program(3, 9, {clks - 1}); read(3, 0); if (DATA[9] !== 1'b0) errors = errors + 1;   // too few edges
    program(3, 9, {clks}); read(3, 0); if (DATA !== (pat(3) | 32'h200)) errors = errors + 1;
    read(3, 1); if (DATA !== (pat(3) | 32'h200)) errors = errors + 1;   // a good cell reads 1 with MARGIN too
    // cell 5 * 32 + 17 (clear in the pattern) is weak (+otp_weak): reads 1 plain, 0 with MARGIN
    read(5, 0); if (DATA[17] !== 1'b0) errors = errors + 1;
    program(5, 17, {clks}); read(5, 0); if (DATA[17] !== 1'b1) errors = errors + 1;
    read(5, 1); if (DATA[17] !== 1'b0) errors = errors + 1;
    // VQPS low: PROG does nothing to a clear bit; DATA holds without SENSE
    VQPS = 0; program(7, 0, {clks + 5}); read(7, 0); if (DATA !== pat(7) || DATA[0] !== 1'b0) errors = errors + 1;
    @(negedge CLK); ADDR = 9; @(negedge CLK); if (DATA !== pat(7)) errors = errors + 1;
    $display("errors %0d", errors);
    $finish;
  end
endmodule
""")
    code, out = C.run(["iverilog", "-o", "tb.vvp", "tb.v", str(vdir / f"{NAME}.v")], t)
    if code == 0:
        code, out = C.run(["vvp", "tb.vvp", "+otp=words.hex", f"+otp_weak={5 * 32 + 17}"], t)
    ok = code == 0 and "errors 0" in out
    bad += not ok
    print(f"Icarus: {'reads the loaded words plain and with MARGIN, programs a bit in P_PROG_CLKS edges and not fewer, a weak cell reads 1 and 0 with MARGIN, VQPS low programs nothing' if ok else 'FAILED: ' + out[-400:]}")
    bad += not C.blackbox_parses(vdir / f"{NAME}_blackbox.v", t)

    (t / "wrap.v").write_text(f"""module wrap (input CLK, input [4:0] ADDR, input [4:0] BIT, input SENSE, input MARGIN, input PROG, input VQPS, output reg [31:0] Q);
  wire [31:0] DATA;
  {NAME} m ({conn});
  always @(posedge CLK) Q <= DATA;
endmodule
""")
    bad += C.synthesize_and_time(NAME, t, LIB, ["DATA"], ["ADDR", "BIT", "SENSE", "MARGIN", "PROG"], period=25.0)
    bad += C.physical(NAME, LIB, vdir / f"{NAME}_blackbox.v", pin_layers=("M2", "M5"))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
