"""The native 8 KB macro's views, tried in the tools a design flow uses: run
from the repository's top folder after sram_banked_views.py:

    python3 tools/check_sram_banked_views.py

  - Icarus Verilog: the model: every address written through port 0 and
    read back on both ports, a byte-masked write, both ports in one cycle,
    DOUT0 after writes to its own bank and to another, held outputs;
  - Yosys: a wrapper using the macro synthesized against its Liberty (the
    macro kept as a cell);
  - OpenSTA: the wrapper timed with each corner's Liberty: CLK to DOUT0 and
    DOUT1, the setup and hold checks;
  - KLayout: the LEF read with the standard cells' tech LEF, its size the
    GDS's; the GDS's pin shapes and labels the LEF's pins; the signal pins
    where the interim block (ptm22_sram_1rw1r_2048x32) has them, in its
    order.
"""

import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sram_layout as SL  # noqa: E402
import sram_banked as BK  # noqa: E402

ROOT = BK.ROOT
NAME = BK.NAME
REF = ROOT / "libs.ref/ptm22_sram"
INTERIM = REF / "lef/ptm22_sram_1rw1r_2048x32.lef"
TLEF = ROOT / "libs.ref/ptm22_sc/techlef/ptm22_sc__nom.tlef"
SC = ROOT / "libs.ref/ptm22_sc/lib"
TAGS = {"tt": "tt_0p80v_25c", "ss": "ss_0p72v_100c", "ff": "ff_0p88v_m40c"}


def run(cmd, cwd):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def lef_pins(path, name):
    """{pin: [(layer, x0, y0, x1, y1) um]} of a LEF macro, in file order."""
    text = path.read_text()
    body = text[text.index(f"MACRO {name}"):]
    pins = {}
    for m in re.finditer(r"  PIN (\S+)\n(.*?)\n  END \1", body, re.S):
        rects, layer = [], None
        for line in m.group(2).splitlines():
            lm = re.match(r"\s*LAYER (\S+) ;", line)
            if lm:
                layer = lm.group(1)
            rm = re.match(r"\s*RECT ([-\d.]+) ([-\d.]+) ([-\d.]+) ([-\d.]+) ;", line)
            if rm:
                rects.append((layer,) + tuple(round(float(v), 3) for v in rm.groups()))
        pins[m.group(1)] = rects
    return pins


def main():
    t = BK.OUT / "test"
    t.mkdir(parents=True, exist_ok=True)
    bad = 0
    conn = ".CLK(CLK), .EN0(EN0), .WE0(WE0), .WM0(WM0), .A0(A0), .DIN0(DIN0), .DOUT0(DOUT0), .EN1(EN1), .A1(A1), .DOUT1(DOUT1)"
    vdir = REF / "verilog"

    (t / "tb.v").write_text(f"""`timescale 1ns / 1ps
module tb;
  reg CLK = 0, EN0 = 0, WE0 = 0, EN1 = 0;
  reg [3:0] WM0 = 0;
  reg [10:0] A0 = 0, A1 = 0;
  reg [31:0] DIN0 = 0;
  wire [31:0] DOUT0, DOUT1;
  integer i, errors = 0;
  {NAME} m ({conn});
  always #1 CLK = ~CLK;
  function [31:0] pat(input integer k);
    begin pat = k * 32'h9e3779b1 + 7; end
  endfunction
  reg [31:0] want;
  initial begin
    @(negedge CLK); EN0 = 1; WE0 = 1; WM0 = 4'hf;
    for (i = 0; i < 2048; i = i + 1) begin A0 = i; DIN0 = pat(i); @(negedge CLK); end
    WE0 = 0; EN1 = 1;
    for (i = 0; i < 2048; i = i + 1) begin
      A0 = i; A1 = 2047 - i; @(negedge CLK);
      if (DOUT0 !== pat(i)) errors = errors + 1;
      if (DOUT1 !== pat(2047 - i)) errors = errors + 1;
    end
    // a byte-masked write while port 1 reads another bank
    WE0 = 1; WM0 = 2; A0 = 9; DIN0 = ~pat(9); A1 = 1600; @(negedge CLK);
    if (DOUT1 !== pat(1600)) errors = errors + 1;
    WE0 = 0; A0 = 9; A1 = 9; @(negedge CLK);
    want = pat(9); want[8 +: 8] = ~want[8 +: 8];
    if (DOUT0 !== want || DOUT1 !== want) errors = errors + 1;
    // DOUT0 read from bank 0; a write to bank 2 leaves it
    WE0 = 1; WM0 = 4'hf; A0 = 1100; DIN0 = 32'h12345678; EN1 = 0; @(negedge CLK);
    if (DOUT0 !== want) errors = errors + 1;
    // and a write to bank 0 leaves it undefined
    A0 = 20; DIN0 = 32'h0; @(negedge CLK);
    if (DOUT0 !== 32'bx) errors = errors + 1;
    WE0 = 0; A0 = 1100; @(negedge CLK);
    if (DOUT0 !== 32'h12345678) errors = errors + 1;
    // port 1 reading the word port 0 writes: undefined; the write lands
    EN1 = 1; WE0 = 1; A0 = 700; DIN0 = 32'hcafef00d; A1 = 700; @(negedge CLK);
    if (DOUT1 !== 32'bx) errors = errors + 1;
    WE0 = 0; @(negedge CLK);
    if (DOUT0 !== 32'hcafef00d || DOUT1 !== 32'hcafef00d) errors = errors + 1;
    // enables low: both hold, whatever the addresses
    EN0 = 0; EN1 = 0; A0 = 2000; A1 = 3; @(negedge CLK); @(negedge CLK);
    if (DOUT0 !== 32'hcafef00d || DOUT1 !== 32'hcafef00d) errors = errors + 1;
    $display("errors %0d", errors);
    $finish;
  end
endmodule
""")
    code, out = run(["iverilog", "-o", "tb.vvp", "tb.v", str(vdir / f"{NAME}.v")], t)
    if code == 0:
        code, out = run(["vvp", "tb.vvp"], t)
    ok = code == 0 and "errors 0" in out
    bad += not ok
    print(f"Icarus: {'both ports read back all 2048 words; byte mask, bank-local write effects, held outputs as specified' if ok else 'FAILED: ' + out[-400:]}")
    code, out = run(["iverilog", "-o", "bb.vvp", str(vdir / f"{NAME}_blackbox.v")], t)
    ok = code == 0
    bad += not ok
    print(f"Icarus blackbox: {'parses' if ok else 'FAILED: ' + out[-300:]}")

    (t / "wrap.v").write_text(f"""module wrap (input CLK, input EN0, input WE0, input [3:0] WM0, input [10:0] A0, input [31:0] DIN0,
             input EN1, input [10:0] A1, output reg [31:0] Q0, output reg [31:0] Q1);
  wire [31:0] DOUT0, DOUT1;
  {NAME} m ({conn});
  always @(posedge CLK) begin Q0 <= DOUT0; Q1 <= DOUT1; end
endmodule
""")
    for corner, tag in TAGS.items():
        lib = REF / "lib" / f"{NAME}__{tag}.lib"
        if not lib.exists():
            print(f"{corner}: no Liberty")
            bad += 1
            continue
        sc = SC / f"ptm22_sc__{tag}.lib"
        if corner == "tt":
            ys = (f"read_liberty -lib {lib}\nread_verilog wrap.v\nsynth -top wrap -flatten\n"
                  f"dfflibmap -liberty {sc}\nabc -liberty {sc}\nopt_clean\nstat\nwrite_verilog -noattr wrap_syn.v\n")
            (t / "syn.ys").write_text(ys)
            code, out = run(["yosys", "-s", "syn.ys"], t)
            (t / "yosys.log").write_text(out)
            kept = re.search(rf"\s1\s+{NAME}\b|{NAME}\s+1\b", out) is not None
            ok = code == 0 and kept
            bad += not ok
            print(f"Yosys: {'the macro kept as a cell, the wrapper mapped to the standard cells' if ok else 'FAILED: ' + out[-600:]}")
        (t / f"sta_{corner}.tcl").write_text(f"""read_liberty {sc}
read_liberty {lib}
read_verilog wrap_syn.v
link_design wrap
create_clock -name clk -period 10.0 [get_ports CLK]
set_input_delay 0.3 -clock clk [delete_from_list [all_inputs] [get_ports CLK]]
set_output_delay 0.2 -clock clk [all_outputs]
report_checks -path_delay max -through [get_pins m/DOUT0*] -format full -digits 3
report_checks -path_delay max -through [get_pins m/DOUT1*] -format full -digits 3
report_checks -path_delay max -to [get_pins m/A1*] -format full -digits 3
report_checks -path_delay min -to [get_pins m/A1*] -format full -digits 3
report_checks -path_delay max -to [get_pins m/DIN0*] -format full -digits 3
report_checks -path_delay min -to [get_pins m/WM0*] -format full -digits 3
report_checks -path_delay max -to [get_pins m/EN0] -format full -digits 3
report_checks -path_delay min -to [get_pins m/EN1] -format full -digits 3
report_check_types -min_pulse_width -min_period -verbose
""")
        code, out = run(["sta", "-no_splash", "-exit", f"sta_{corner}.tcl"], t)
        (t / f"sta_{corner}.log").write_text(out)
        arcs = all(re.search(rf"m/{p}(\[\d+\])? \({NAME}\)", out) for p in ("DOUT0", "DOUT1", "A1", "DIN0", "WM0", "EN0", "EN1"))
        ok = code == 0 and arcs and "Error" not in out
        bad += not ok
        slack = re.findall(r"([-0-9.]+)\s+slack \((MET|VIOLATED)\)", out)
        print(f"OpenSTA {corner}: {'outputs and setup/hold checks timed through the macro; slacks ' + str(slack) if ok else 'FAILED: ' + out[-800:]}")

    # LEF: read by KLayout; its pins against the GDS's and the interim's.
    lef = REF / "lef" / f"{NAME}.lef"
    ly = SL.db.Layout()
    opt = SL.db.LoadLayoutOptions()
    cfg = opt.lefdef_config
    cfg.lef_files = [str(TLEF)]
    opt.lefdef_config = cfg
    try:
        ly.read(str(lef), opt)
        cell = ly.cell(NAME)
        ok = cell is not None
        size = cell.bbox() if ok else None
    except Exception as e:  # noqa: BLE001
        ok, size = False, e
    bad += not ok
    print(f"KLayout LEF: {'read, macro ' + str(size) if ok else 'FAILED: ' + str(size)}")

    mine = lef_pins(lef, NAME)
    sig = [p for p in mine if p not in ("VDD", "VSS", "VDDA")]
    ok = sig == BK.PINS
    old = lef_pins(INTERIM, "ptm22_sram_1rw1r_2048x32")
    # where: the layer and x span, on the bottom edge (the interim's pin
    # shapes run up its own wires, so their heights differ)
    def at(rects):
        return [(r[0], r[1], r[3], r[2]) for r in rects]
    moved = [p for p in BK.PINS if at(mine[p]) != at(old.get(p, [])) or mine[p][0][2] != 0]
    ok = ok and not moved
    bad += not ok
    print(f"Pins: {'126 signal pins in the interim order, each where the interim block has it (layer, x, on the bottom edge)' if ok else 'FAILED: order ' + str(sig == BK.PINS) + ', differ ' + str(moved[:8])}")

    g = SL.db.Layout()
    g.read(str(REF / "gds" / f"{NAME}.gds"))
    top = g.cell(NAME)
    box = top.bbox()
    size_txt = re.search(r"SIZE ([\d.]+) BY ([\d.]+)", lef.read_text()).groups()
    ok = (box.left, box.bottom) == (0, 0) and (box.width() / 1000, box.height() / 1000) == tuple(float(v) for v in size_txt)
    # every LEF pin rect drawn on the GDS pin datatype with its label
    labels = {}
    for layer_name, (num, _) in (("M4", (16, 2)), ("M6", (20, 2))):
        li = g.layer(num, 5)
        for s in top.shapes(li).each():
            if s.is_text():
                labels.setdefault(s.text.string, []).append(s.text.trans.disp)
        pi = g.layer(num, 2)
        boxes = {(s.box.left, s.box.bottom, s.box.right, s.box.top) for s in top.shapes(pi).each() if s.is_box()}
        for p, rects in mine.items():
            for lay, *r in rects:
                if lay == layer_name and tuple(round(v * 1000) for v in r) not in boxes:
                    ok = False
                    print(f"  {p}: {lay} {r} not on the GDS pin layer")
    missing = [p for p in mine if p not in labels]
    ok = ok and not missing
    bad += not ok
    print(f"GDS: {'origin at the lower left, the LEF size, every pin shape and label there' if ok else 'FAILED: box ' + str(box) + ', unlabelled ' + str(missing[:8])}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
