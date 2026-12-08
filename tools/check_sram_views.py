"""The SRAM macro's views, tried in the tools a design flow uses: run from
the repository's top folder after sram_views.py:

    python3 tools/check_sram_views.py [rows cols]      (64 128 by default)

  - Icarus Verilog: the model, written and read back at every address;
  - Yosys: a wrapper using the macro synthesized against its Liberty (the
    macro kept as a cell, its pins as the Liberty has them);
  - OpenSTA: the wrapper timed: CLK to DOUT, the setup and hold checks;
  - KLayout: the LEF read, with the standard cells' tech LEF.
"""

import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sram_layout as SL  # noqa: E402
import sram_views as V  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TLEF = ROOT / "libs.ref/ptm22_sc/techlef/ptm22_sc__nom.tlef"


def run(cmd, cwd):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def main():
    args = [int(a) for a in sys.argv[1:3]]
    rows, cols = (args + [64, 128][len(args):])[:2]
    name = V.macro_name(rows, cols)
    words, bits = rows * 4, cols // 4
    ab = (words - 1).bit_length()
    d = V.MACRO_OUT
    t = d / "test"
    t.mkdir(parents=True, exist_ok=True)
    bad = 0

    # Icarus: every address written with a pattern, then read back.
    (t / "tb.v").write_text(f"""`timescale 1ns / 1ps
module tb;
  reg CLK = 0, EN = 0, WE = 0;
  reg [{ab - 1}:0] A = 0;
  reg [{bits - 1}:0] DIN = 0;
  wire [{bits - 1}:0] DOUT;
  integer i, errors = 0;
  {name} m (.CLK(CLK), .EN(EN), .WE(WE), .A(A), .DIN(DIN), .DOUT(DOUT));
  always #1 CLK = ~CLK;
  function [{bits - 1}:0] pat(input integer k);
    reg [31:0] h;
    begin h = k * 32'h9e3779b1 + 7; pat = {{{(bits + 31) // 32}{{h}}}}; end
  endfunction
  initial begin
    @(negedge CLK); EN = 1; WE = 1;
    for (i = 0; i < {words}; i = i + 1) begin A = i; DIN = pat(i); @(negedge CLK); end
    WE = 0;
    for (i = 0; i < {words}; i = i + 1) begin
      A = i; @(negedge CLK);
      if (DOUT !== pat(i)) errors = errors + 1;
    end
    EN = 0; A = 0; @(negedge CLK);
    if (DOUT !== pat({words - 1})) errors = errors + 1;  // EN low: DOUT holds
    $display("errors %0d", errors);
    $finish;
  end
endmodule
""")
    code, out = run(["iverilog", "-o", "tb.vvp", "tb.v", str(d / f"{name}.v")], t)
    if code == 0:
        code, out = run(["vvp", "tb.vvp"], t)
    ok = code == 0 and "errors 0" in out
    bad += not ok
    print(f"Icarus: {'writes and reads back every address' if ok else 'FAILED: ' + out[-400:]}")

    # Yosys: a wrapper with a register on DOUT, against the Liberty.
    lib = d / f"{name}__{V.LIB_CORNERS['tt']}.lib"
    (t / "wrap.v").write_text(f"""module wrap (input CLK, input EN, input WE, input [{ab - 1}:0] A, input [{bits - 1}:0] DIN, output reg [{bits - 1}:0] Q);
  wire [{bits - 1}:0] DOUT;
  {name} m (.CLK(CLK), .EN(EN), .WE(WE), .A(A), .DIN(DIN), .DOUT(DOUT));
  always @(posedge CLK) Q <= DOUT;
endmodule
""")
    sc = ROOT / "libs.ref/ptm22_sc/lib/ptm22_sc__tt_0p80v_25c.lib"
    ys = (f"read_liberty -lib {lib}\nread_verilog wrap.v\nsynth -top wrap -flatten\n"
          f"dfflibmap -liberty {sc}\nabc -liberty {sc}\nopt_clean\nstat\nwrite_verilog -noattr wrap_syn.v\n")
    (t / "syn.ys").write_text(ys)
    code, out = run(["yosys", "-s", "syn.ys"], t)
    (t / "yosys.log").write_text(out)
    kept = re.search(rf"\s1\s+{name}\b|{name}\s+1\b", out) is not None
    ok = code == 0 and kept
    bad += not ok
    print(f"Yosys: {'the macro kept as a cell, the wrapper mapped to the standard cells' if ok else 'FAILED: ' + out[-600:]}")

    # OpenSTA: the wrapper timed at 2 ns.
    (t / "sta.tcl").write_text(f"""read_liberty {sc}
read_liberty {lib}
read_verilog wrap_syn.v
link_design wrap
create_clock -name clk -period 2.0 [get_ports CLK]
set_input_delay 0.2 -clock clk [delete_from_list [all_inputs] [get_ports CLK]]
set_output_delay 0.2 -clock clk [all_outputs]
report_checks -path_delay max -format full -digits 3
report_checks -path_delay min -format full -digits 3
report_check_types -min_pulse_width -min_period -verbose
""")
    code, out = run(["sta", "-no_splash", "-exit", "sta.tcl"], t)
    (t / "sta.log").write_text(out)
    arc = re.search(rf"m/DOUT\[\d+\] \({name}\)", out) is not None
    ok = code == 0 and arc and "Error" not in out
    bad += not ok
    slack = re.findall(r"([-0-9.]+)\s+slack \((MET|VIOLATED)\)", out)
    print(f"OpenSTA: {'CLK to DOUT timed through the macro; slacks ' + str(slack) if ok else 'FAILED: ' + out[-800:]}")

    # KLayout: the LEF read with the tech LEF.
    ly = SL.db.Layout()
    opt = SL.db.LoadLayoutOptions()
    cfg = opt.lefdef_config
    cfg.lef_files = [str(TLEF)]
    opt.lefdef_config = cfg
    try:
        ly.read(str(d / f"{name}.lef"), opt)
        cell = ly.cell(name)
        ok = cell is not None
        size = cell.bbox() if ok else None
    except Exception as e:  # noqa: BLE001
        ok, size = False, e
    bad += not ok
    print(f"KLayout LEF: {'read, macro ' + str(size) if ok else 'FAILED: ' + str(size)}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
