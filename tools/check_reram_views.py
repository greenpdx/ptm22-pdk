"""The ReRAM macro's views, tried in the tools a design flow uses: run from the
repository's top folder after `reram.py views`:

    python3 tools/check_reram_views.py

  - Icarus Verilog: the model: words loaded with +reram and read, every word
    written and read back with RDY at the P_RD_CLKS-th and P_WR_CLKS-th edge
    and not before, a request while busy ignored, DOUT held, a stuck cell
    (+reram_stuck) keeping its value through a write; the blackbox parses;
  - Yosys: a wrapper using the macro synthesized against its Liberty (the
    macro kept as a cell);
  - OpenSTA: the wrapper timed with each corner's Liberty: CLK to DOUT and
    RDY, the setup and hold checks, the clock's minimum period;
  - KLayout: the LEF read with the standard cells' tech LEF; every pin of the
    blackbox in the LEF; the GDS's outline the LEF's size, its pin shapes and
    labels the LEF's pins.
"""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import macro_check as C  # noqa: E402

import os
WORDS = int(os.environ.get("RERAM_WORDS", "1024"))     # as tools/reram.py
NAME = f"ptm22_reram_{WORDS}x32"
AB = (WORDS - 1).bit_length()
LIB = C.ROOT / "libs.ref/ptm22_macros"


def main():
    t = C.ROOT / ("build/reram/test" if WORDS == 1024 else f"build/reram_{WORDS}/test")
    t.mkdir(parents=True, exist_ok=True)
    bad = 0
    conn = ".CLK(CLK), .EN(EN), .WE(WE), .A(A), .DIN(DIN), .DOUT(DOUT), .RDY(RDY)"
    vdir = LIB / "verilog"
    wr = int(re.search(r"P_WR_CLKS = (\d+)", (vdir / f"{NAME}.v").read_text()).group(1))

    (t / "words.hex").write_text("\n".join(f"{(k * 0x9e3779b1 + 7) & 0xffffffff:08x}" for k in range(WORDS)) + "\n")
    (t / "tb.v").write_text(f"""`timescale 1ns / 1ps
module tb;
  reg CLK = 0, EN = 0, WE = 0;
  reg [{AB - 1}:0] A = 0;
  reg [31:0] DIN = 0;
  wire [31:0] DOUT;
  wire RDY;
  integer i, n, errors = 0, rdys;
  {NAME} m ({conn});
  always #12.5 CLK = ~CLK;
  always @(posedge CLK) if (RDY) rdys = rdys + 1;
  function [31:0] pat(input integer k);
    begin pat = k * 32'h9e3779b1 + 7; end
  endfunction
  // a request, then wait: RDY must come at edge `clks` after the request's edge and at no other
  task request(input we, input [{AB - 1}:0] a, input [31:0] d, input integer clks);
    begin
      @(negedge CLK); EN = 1; WE = we; A = a; DIN = d;
      @(negedge CLK); EN = 0; WE = 0;                 // the request's edge, edge 0, has passed
      for (n = 1; n <= clks; n = n + 1) begin
        @(negedge CLK);                               // edge n has passed: RDY rises at edge clks only
        if (RDY !== (n == clks)) errors = errors + 1;
      end
      @(negedge CLK); if (RDY !== 1'b0) errors = errors + 1;
    end
  endtask
  initial begin
    rdys = 0;
    for (i = 0; i < {WORDS}; i = i + 1) begin request(0, i, 0, 2); if (DOUT !== pat(i)) errors = errors + 1; end
    for (i = 0; i < {WORDS}; i = i + 1) request(1, i, ~pat(i), {wr});
    for (i = 0; i < {WORDS}; i = i + 1) begin request(0, i, 0, 2); if (DOUT !== ((~pat(i)) ^ (i == 7 ? 32'h8 : 32'h0))) errors = errors + 1; end
    // a request while busy is ignored: a write to 5, then a read of 6 one clock later
    @(negedge CLK); EN = 1; WE = 1; A = 5; DIN = 32'h5555aaaa;
    @(negedge CLK); WE = 0; A = 6;
    @(negedge CLK); EN = 0;
    repeat ({wr}) @(negedge CLK);
    if (DOUT !== ~pat({WORDS - 1})) errors = errors + 1;                 // no read happened; DOUT holds
    request(0, 5, 0, 2); if (DOUT !== 32'h5555aaaa) errors = errors + 1;
    // cell 7 * 32 + 3 is stuck (+reram_stuck): it keeps its loaded value through every write
    request(1, 7, 32'h0, {wr}); request(0, 7, 0, 2);
    if (DOUT !== (pat(7) & 32'h8)) errors = errors + 1;
    if (rdys !== {WORDS} * 3 + 1 + 3) errors = errors + 1;
    $display("errors %0d", errors);
    $finish;
  end
endmodule
""")
    code, out = C.run(["iverilog", "-o", "tb.vvp", "tb.v", str(vdir / f"{NAME}.v")], t)
    if code == 0:
        code, out = C.run(["vvp", "tb.vvp", "+reram=words.hex", f"+reram_stuck={7 * 32 + 3}"], t)
    ok = code == 0 and "errors 0" in out
    bad += not ok
    print(f"Icarus: {'reads the loaded words, writes and reads back all ' + str(WORDS) + ' with RDY at the P_RD_CLKS-th and P_WR_CLKS-th edge only, ignores a request while busy, holds DOUT, a stuck cell keeps its value' if ok else 'FAILED: ' + out[-400:]}")
    bad += not C.blackbox_parses(vdir / f"{NAME}_blackbox.v", t)

    (t / "wrap.v").write_text(f"""module wrap (input CLK, input EN, input WE, input [{AB - 1}:0] A, input [31:0] DIN, output reg [31:0] Q, output reg R);
  wire [31:0] DOUT;
  wire RDY;
  {NAME} m ({conn});
  always @(posedge CLK) begin Q <= DOUT; R <= RDY; end
endmodule
""")
    bad += C.synthesize_and_time(NAME, t, LIB, ["DOUT", "RDY"], ["EN", "WE", "A", "DIN"], period=25.0)
    bad += C.physical(NAME, LIB, vdir / f"{NAME}_blackbox.v", pin_layers=("M2", "M5"))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
