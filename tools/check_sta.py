"""The P3 check that the Liberty is usable: OpenSTA reads each corner's
without a warning, and times a small design Yosys maps onto it. Run where
`sta` and `yosys` are, from the repository's top folder, after liberty.py:

    python3 tools/check_sta.py [tt ss ff]

The design: two 8-bit registers added into a 9-bit register, and an 8-bit
counter, all with an asynchronous reset: flip-flops with and without one,
an adder's carry chain, and the tie cells. Mapped by Yosys (dfflibmap, abc)
to the tt library, then timed in each corner on a 1 ns clock: the worst
path, and the fastest clock it would meet.
"""

import re
import subprocess
import sys
import tempfile
from pathlib import Path

import rules as R

ROOT = Path(__file__).resolve().parent.parent
LIB = "ptm22_sc"

DESIGN = """
module demo (input clk, input rst_n, input [7:0] a, input [7:0] b,
             output reg [8:0] sum, output reg [7:0] count);
  reg [7:0] ra, rb;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin ra <= 0; rb <= 0; sum <= 0; count <= 0; end
    else begin ra <= a; rb <= b; sum <= ra + rb; count <= count + 1; end
endmodule
"""


def library(corner):
    c = R.CORNERS[corner]
    volts = f"{c['vdd']:.2f}".replace(".", "p")
    return ROOT / f"libs.ref/{LIB}/lib/{LIB}__{corner}_{volts}v_{str(c['temp']).replace('-', 'm')}c.lib"


def run(command, work, script=None):
    """A command in `work`; for OpenSTA, its script as a file."""
    if script is not None:
        (work / "script.tcl").write_text(script)
        command = [*command, "script.tcl"]
    done = subprocess.run(command, cwd=work, capture_output=True, text=True)
    return done.returncode, done.stdout + done.stderr


def troubles(text):
    return [line.strip() for line in text.splitlines() if re.search(r"\b(warning|error)\b", line, re.I)]


def main():
    corners = sys.argv[1:] or list(R.CORNERS)
    bad = 0
    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        # Read: nothing said.
        for corner in corners:
            code, said = run(["sta", "-no_splash", "-exit"], work, f"read_liberty {library(corner)}\nexit\n")
            trouble = troubles(said)
            ok = code == 0 and not trouble
            bad += not ok
            print(f"{corner}: OpenSTA reads {library(corner).name}: {'no warnings' if ok else '; '.join(trouble[:5]) or said[-300:]}")

        # Map the design onto the tt library.
        (work / "demo.v").write_text(DESIGN)
        tt = library("tt")
        code, said = run(["yosys", "-q", "-p", (
            f"read_verilog demo.v; synth -top demo; dfflibmap -liberty {tt}; abc -liberty {tt}; "
            f"hilomap -singleton -hicell {LIB}__tiehi_1 HI -locell {LIB}__tielo_1 LO; "
            # Wires joined directly as buffers, and buses split: OpenSTA's
            # Verilog reader takes cells and plain wires.
            f"opt_clean -purge; insbuf -buf {LIB}__buf_1 A X; splitnets -ports; opt_clean; "
            f"stat -liberty {tt}; write_verilog -noattr demo_mapped.v")], work)
        if code or not (work / "demo_mapped.v").exists():
            print(f"Yosys could not map the design:\n{said[-1500:]}")
            sys.exit(1)
        cells = re.search(r"Number of cells:\s+(\d+)", said)
        area = re.search(r"Chip area for module .*?:\s+([\d.]+)", said)
        print(f"mapped by Yosys: {cells.group(1) if cells else '?'} cells, {area.group(1) if area else '?'} um^2")

        # Time it in each corner.
        for corner in corners:
            script = f"""read_liberty {library(corner)}
read_verilog demo_mapped.v
link_design demo
create_clock -name clk -period 1 [get_ports clk]
set_input_delay 0 -clock clk [delete_from_list [all_inputs] [get_ports clk]]
set_output_delay 0 -clock clk [all_outputs]
set_load 0.002 [all_outputs]
report_checks -path_delay max -digits 4
report_checks -path_delay min -digits 4
exit
"""
            code, said = run(["sta", "-no_splash", "-exit"], work, script)
            slacks = [float(s) for s in re.findall(r"^\s*(-?[\d.]+)\s+slack", said, re.M)]
            arrival = re.findall(r"^\s*(-?[\d.]+)\s+data arrival time", said, re.M)
            trouble = troubles(said)
            if code or len(slacks) < 2 or trouble:
                bad += 1
                print(f"{corner}: OpenSTA could not time it: {'; '.join(trouble[:5]) or said[-800:]}")
                continue
            setup, hold = slacks[0], slacks[1]
            fastest = 1 / (1 - setup)  # GHz, from a 1 ns clock
            print(f"{corner}: worst path {float(arrival[0]) * 1000:.1f} ps; setup slack {setup * 1000:.1f} ps, "
                  f"hold slack {hold * 1000:.1f} ps: meets a clock of {fastest:.2f} GHz (no wires)")
            (ROOT / f"build/timing/{corner}").mkdir(parents=True, exist_ok=True)
            (ROOT / f"build/timing/{corner}/demo_sta.txt").write_text(said)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
