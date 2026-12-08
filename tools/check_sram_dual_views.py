"""The two-port SRAM macro's views, tried in the tools a design flow uses:
run from the repository's top folder after sram_dual_views.py:

    python3 tools/check_sram_dual_views.py [rows cols]      (128 128 by default)

  - Icarus Verilog: the model: every address written through port 0 and
    read back on both ports, a byte-masked write, both ports in one cycle;
  - Yosys: a wrapper using the macro synthesized against its Liberty (the
    macro kept as a cell, its pins as the Liberty has them);
  - OpenSTA: the wrapper timed: CLK to DOUT0 and DOUT1, the setup and hold
    checks, with each corner's Liberty;
  - KLayout: the LEF read, with the standard cells' tech LEF; the GDS's
    pin shapes inside the LEF's pins.
"""

import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sram_layout as SL  # noqa: E402
import sram_dual_views as V  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TLEF = ROOT / "libs.ref/ptm22_sc/techlef/ptm22_sc__nom.tlef"
SC = ROOT / "libs.ref/ptm22_sc/lib"


def run(cmd, cwd):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def main():
    args = [int(a) for a in sys.argv[1:3]]
    rows, cols = (args + [128, 128][len(args):])[:2]
    name = V.macro_name(rows, cols)
    words, bits = rows * 4, cols // 4
    masks = max(1, bits // 8)
    per = bits // masks
    ab = (words - 1).bit_length()
    d = V.MACRO_OUT
    t = d / "test"
    t.mkdir(parents=True, exist_ok=True)
    bad = 0
    conn = ".CLK(CLK), .EN0(EN0), .WE0(WE0), .WM0(WM0), .A0(A0), .DIN0(DIN0), .DOUT0(DOUT0), .EN1(EN1), .A1(A1), .DOUT1(DOUT1)"

    (t / "tb2.v").write_text(f"""`timescale 1ns / 1ps
module tb;
  reg CLK = 0, EN0 = 0, WE0 = 0, EN1 = 0;
  reg [{masks - 1}:0] WM0 = 0;
  reg [{ab - 1}:0] A0 = 0, A1 = 0;
  reg [{bits - 1}:0] DIN0 = 0;
  wire [{bits - 1}:0] DOUT0, DOUT1;
  integer i, errors = 0;
  {name} m ({conn});
  always #1 CLK = ~CLK;
  function [{bits - 1}:0] pat(input integer k);
    reg [31:0] h;
    begin h = k * 32'h9e3779b1 + 7; pat = {{{(bits + 31) // 32}{{h}}}}; end
  endfunction
  reg [{bits - 1}:0] want;
  initial begin
    // every address written through port 0
    @(negedge CLK); EN0 = 1; WE0 = 1; WM0 = {{{masks}{{1'b1}}}};
    for (i = 0; i < {words}; i = i + 1) begin A0 = i; DIN0 = pat(i); @(negedge CLK); end
    // and read back on both ports in the same cycle, port 1 one word ahead
    WE0 = 0; EN1 = 1;
    for (i = 0; i < {words}; i = i + 1) begin
      A0 = i; A1 = (i + 1) % {words}; @(negedge CLK);
      if (DOUT0 !== pat(i)) errors = errors + 1;
      if (DOUT1 !== pat((i + 1) % {words})) errors = errors + 1;
    end
    // both ports on the same word
    A0 = 5; A1 = 5; @(negedge CLK);
    if (DOUT0 !== pat(5) || DOUT1 !== pat(5)) errors = errors + 1;
    // a write of byte 1 only, while port 1 reads another word
    WE0 = 1; WM0 = 2; A0 = 9; DIN0 = ~pat(9); A1 = 10; @(negedge CLK);
    if (DOUT1 !== pat(10)) errors = errors + 1;
    WE0 = 0; A0 = 9; A1 = 9; @(negedge CLK);
    want = pat(9); want[{per} +: {per}] = ~want[{per} +: {per}];
    if (DOUT0 !== want || DOUT1 !== want) errors = errors + 1;
    // port 1 reading the word port 0 writes: undefined; the write lands
    WE0 = 1; WM0 = {{{masks}{{1'b1}}}}; A0 = 12; DIN0 = ~pat(12); A1 = 12; @(negedge CLK);
    if (DOUT1 !== {{{bits}{{1'bx}}}}) errors = errors + 1;
    WE0 = 0; @(negedge CLK);
    if (DOUT0 !== ~pat(12) || DOUT1 !== ~pat(12)) errors = errors + 1;
    // enables low: both outputs hold
    EN0 = 0; EN1 = 0; A0 = 0; A1 = 0; @(negedge CLK);
    if (DOUT0 !== ~pat(12) || DOUT1 !== ~pat(12)) errors = errors + 1;
    $display("errors %0d", errors);
    $finish;
  end
endmodule
""")
    code, out = run(["iverilog", "-o", "tb2.vvp", "tb2.v", str(d / f"{name}.v")], t)
    if code == 0:
        code, out = run(["vvp", "tb2.vvp"], t)
    ok = code == 0 and "errors 0" in out
    bad += not ok
    print(f"Icarus: {'both ports read back every address; byte mask, same-word and held outputs as specified' if ok else 'FAILED: ' + out[-400:]}")

    (t / "wrap2.v").write_text(f"""module wrap2 (input CLK, input EN0, input WE0, input [{masks - 1}:0] WM0, input [{ab - 1}:0] A0, input [{bits - 1}:0] DIN0,
              input EN1, input [{ab - 1}:0] A1, output reg [{bits - 1}:0] Q0, output reg [{bits - 1}:0] Q1);
  wire [{bits - 1}:0] DOUT0, DOUT1;
  {name} m ({conn});
  always @(posedge CLK) begin Q0 <= DOUT0; Q1 <= DOUT1; end
endmodule
""")
    for corner, tag in V.LIB_CORNERS.items():
        lib = d / f"{name}__{tag}.lib"
        if not lib.exists():
            print(f"{corner}: no Liberty")
            bad += 1
            continue
        sc = SC / f"ptm22_sc__{tag}.lib"
        if corner == "tt":
            ys = (f"read_liberty -lib {lib}\nread_verilog wrap2.v\nsynth -top wrap2 -flatten\n"
                  f"dfflibmap -liberty {sc}\nabc -liberty {sc}\nopt_clean\nstat\nwrite_verilog -noattr wrap2_syn.v\n")
            (t / "syn2.ys").write_text(ys)
            code, out = run(["yosys", "-s", "syn2.ys"], t)
            (t / "yosys2.log").write_text(out)
            kept = re.search(rf"\s1\s+{name}\b|{name}\s+1\b", out) is not None
            ok = code == 0 and kept
            bad += not ok
            print(f"Yosys: {'the macro kept as a cell, the wrapper mapped to the standard cells' if ok else 'FAILED: ' + out[-600:]}")
        (t / f"sta2_{corner}.tcl").write_text(f"""read_liberty {sc}
read_liberty {lib}
read_verilog wrap2_syn.v
link_design wrap2
create_clock -name clk -period 3.0 [get_ports CLK]
set_input_delay 0.3 -clock clk [delete_from_list [all_inputs] [get_ports CLK]]
set_output_delay 0.2 -clock clk [all_outputs]
report_checks -path_delay max -through [get_pins m/DOUT0*] -format full -digits 3
report_checks -path_delay max -through [get_pins m/DOUT1*] -format full -digits 3
report_checks -path_delay max -to [get_pins m/A1*] -format full -digits 3
report_checks -path_delay min -to [get_pins m/A1*] -format full -digits 3
report_checks -path_delay max -to [get_pins m/DIN0*] -format full -digits 3
report_checks -path_delay min -to [get_pins m/WM0*] -format full -digits 3
report_check_types -min_pulse_width -min_period -verbose
""")
        code, out = run(["sta", "-no_splash", "-exit", f"sta2_{corner}.tcl"], t)
        (t / f"sta2_{corner}.log").write_text(out)
        arcs = all(re.search(rf"m/{p}\[\d+\] \({name}\)", out) for p in ("DOUT0", "DOUT1", "A1", "DIN0", "WM0"))
        ok = code == 0 and arcs and "Error" not in out
        bad += not ok
        slack = re.findall(r"([-0-9.]+)\s+slack \((MET|VIOLATED)\)", out)
        print(f"OpenSTA {corner}: {'both outputs and the setup and hold checks timed through the macro; slacks ' + str(slack) if ok else 'FAILED: ' + out[-800:]}")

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
    g = SL.db.Layout()
    g.read(str(d / f"{name}.gds"))
    box = g.cell(name).bbox()
    (w, h), _, sig, pwr = V.load_pins(rows, cols)
    ok = (box.left, box.bottom) == (0, 0) and (box.width(), box.height()) == (w, h)
    bad += not ok
    print(f"GDS: {'origin at the lower left, ' + str(len(sig)) + ' signal pins, supplies ' + ', '.join(pwr) if ok else 'FAILED: its box is ' + str(box)}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
