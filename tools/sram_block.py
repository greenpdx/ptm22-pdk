"""ptm22's 8 KB two-port SRAM, ptm22_sram_1rw1r_2048x32: four of the 2 KB
macros (ptm22_sram_1rw1r_512x32) and their bank logic, placed and routed by
LibreLane as one hard block. Run from the repository's top folder, where
docker is:

    python3 tools/sram_block.py files        the design under build/sram/block/
    python3 tools/sram_block.py run [tag]    LibreLane on it (tag: run name, b1 by default)
    python3 tools/sram_block.py views [tag]  GDS, LEF, Verilog and Liberty (OpenSTA's
                                             timing model of the routed block, each corner)
                                             in build/sram/block/views/ and libs.ref/ptm22_sram/

The same pins as the 2 KB macro, by name, with two address bits more:
A0[10:9] and A1[10:9] pick the bank, A0[8:0] and A1[8:0] the word in it.
Port 0 reads and writes (byte masks WM0), port 1 only reads; both work in
the same cycle, as in the 2 KB macro. A read on one rising edge gives DOUT
at the next: a 2 bit register per port keeps the bank of the last read
and picks that bank's output. Only the addressed bank's EN goes high.

    the upper row: u_b2, u_b3 as drawn (N): port 0 below them, port 1 above
    the middle channel: port 0's lines to all four banks, its output mux
    the lower row: u_b0, u_b1 turned over (FS): port 0 above, port 1 below
    the left channel: the lines between the pins and the channels

Every signal pin is on M4 on the bottom edge, near the lower left corner,
three tracks apart, in the order of PINS. The supplies VDD, VDDA and VSS
are the M6 straps over the whole block (and M5 ones in the channels):
place the block where a grid on M7 can reach them.
"""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HERE = ROOT / "tools" / "sram_block"
OUT = ROOT / "build" / "sram" / "block"
NAME = "ptm22_sram_1rw1r_2048x32"
BANK = "ptm22_sram_1rw1r_512x32"
LIBS = ROOT / "libs.ref" / "ptm22_sram"
IMAGE = "ghcr.io/librelane/librelane:3.0.17"
CORNERS = ["tt_0p80v_25c", "ss_0p72v_100c", "ff_0p88v_m40c"]

BANK_W, BANK_H = 199.308, 62.214          # um, the 2 KB macro (its LEF)
X_PITCH, Y_PITCH = 0.128, 1.408           # macro origins: M4 tracks, whole rows
LEFT, GAP, RIGHT = 22.016, 8.0, 4.0       # the left channel, between the banks, the right edge
BOTTOM, MIDDLE, TOP = 12.672, 26.0, 12.0  # the channels: port 1 below, port 0 between, port 1 above
PIN_X0, PIN_STEP = 1.088, 0.384           # the first pin's centre and the spacing (3 M4 tracks)
PIN_W, PIN_L = 0.064, 0.4                 # M4 pin: width, length into the block
CLOCK_PERIOD = 5.0                        # ns, as the RV chip


def up(v, step):
    return round(-(-round(v / step, 6) // 1) * step, 3)


def geometry():
    x0 = LEFT
    x1 = up(x0 + BANK_W + GAP, X_PITCH)
    w = up(x1 + BANK_W + RIGHT, X_PITCH)
    y0 = BOTTOM
    y1 = up(y0 + BANK_H + MIDDLE, Y_PITCH)
    h = up(y1 + BANK_H + TOP, Y_PITCH)
    place = {"u_b0": (x0, y0, "FS"), "u_b1": (x1, y0, "FS"), "u_b2": (x0, y1, "N"), "u_b3": (x1, y1, "N")}
    return w, h, place


PINS = (["CLK", "EN0", "WE0"] + [f"WM0[{i}]" for i in range(4)] + [f"A0[{i}]" for i in range(11)]
        + [f"DIN0[{i}]" for i in range(32)] + [f"DOUT0[{i}]" for i in range(32)]
        + ["EN1"] + [f"A1[{i}]" for i in range(11)] + [f"DOUT1[{i}]" for i in range(32)])


def ports(power):
    pw = ("`ifdef USE_POWER_PINS\n    inout VDD,\n    inout VDDA,\n    inout VSS,\n`endif\n" if power else "")
    return f"""(
{pw}    input CLK,
    input EN0,
    input WE0,
    input [3:0] WM0,
    input [10:0] A0,
    input [31:0] DIN0,
    output [31:0] DOUT0,
    input EN1,
    input [10:0] A1,
    output [31:0] DOUT1
);"""


def rtl():
    banks = "\n".join(f"""    {BANK} u_b{b} (
`ifdef USE_POWER_PINS
        .VDD(VDD), .VDDA(VDDA), .VSS(VSS),
`endif
        .CLK(CLK), .EN0(EN0 && A0[10:9] == 2'd{b}), .WE0(WE0), .WM0(WM0), .A0(A0[8:0]), .DIN0(DIN0), .DOUT0(w_D0[{b}]),
        .EN1(EN1 && A1[10:9] == 2'd{b}), .A1(A1[8:0]), .DOUT1(w_D1[{b}])
    );""" for b in range(4))
    return f"""// {NAME}: 8 KB, 2048 words of 32 bits, two ports (tools/sram_block.py):
// four {BANK} banks; A0[10:9], A1[10:9] pick the bank. A read on
// one rising edge gives DOUT at the next. A register per port keeps the
// bank of the last clock's address and picks that bank's output.
module {NAME} {ports(True)}
    wire [31:0] w_D0 [0:3];
    wire [31:0] w_D1 [0:3];
    reg  [1:0]  r_B0, r_B1;

    always @(posedge CLK) begin
        r_B0 <= A0[10:9];
        r_B1 <= A1[10:9];
    end

{banks}

    assign DOUT0 = w_D0[r_B0];
    assign DOUT1 = w_D1[r_B1];
endmodule
"""


def blackbox():
    return f"""// {NAME}: blackbox for synthesis (see {NAME}.v for its behaviour).
(* blackbox *)
module {NAME} {ports(True)}
endmodule
"""


def model():
    """The behaviour, for simulation: as the 2 KB macro's model, 2048 words."""
    return f"""// {NAME}: behavioural model, 2048 x 32, two ports (tools/sram_block.py).
// Port 0 reads and writes with byte masks, port 1 reads; a read gives DOUT
// at the next rising edge. A port 1 read of the word port 0 writes in the
// same clock is undefined (X here).
module {NAME} {ports(True)}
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
"""


def def_template(w, h):
    """The die and every pin, for LibreLane's FP_DEF_TEMPLATE (DEF units: nm)."""
    pins = []
    for i, p in enumerate(PINS):
        x = round((PIN_X0 + i * PIN_STEP) * 1000)
        d = "OUTPUT" if p.startswith("DOUT") else "INPUT"
        use = " + USE CLOCK" if p == "CLK" else " + USE SIGNAL"
        pins.append(f"    - {p} + NET {p} + DIRECTION {d}{use}\n      + PORT\n        + LAYER M4 ( {-PIN_W * 500:.0f} 0 ) ( {PIN_W * 500:.0f} {PIN_L * 1000:.0f} )\n"
                    f"        + PLACED ( {x} 0 ) N ;")
    return (f"VERSION 5.8 ;\nDIVIDERCHAR \"/\" ;\nBUSBITCHARS \"[]\" ;\nDESIGN {NAME} ;\nUNITS DISTANCE MICRONS 1000 ;\n"
            f"DIEAREA ( 0 0 ) ( {round(w * 1000)} {round(h * 1000)} ) ;\nPINS {len(pins)} ;\n" + "\n".join(pins) + "\nEND PINS\nEND DESIGN\n")


def config(w, h, place):
    meta = json.loads((ROOT / "libs.tech" / "librelane" / "meta.json").read_text())
    c = json.loads((ROOT / "libs.tech" / "librelane" / "defaults.json").read_text())
    lib = lambda corner: f"pdk_dir::libs.ref/ptm22_sram/lib/{BANK}__{corner}.lib"
    c.update({
        "meta": meta,
        "DESIGN_NAME": NAME,
        "VERILOG_FILES": ["dir::src/" + NAME + ".v"],
        "CLOCK_PORT": "CLK",
        "CLOCK_PERIOD": CLOCK_PERIOD,
        "FP_SIZING": "absolute",
        "DIE_AREA": [0, 0, w, h],
        "FP_DEF_TEMPLATE": "dir::src/pins.def",
        "PL_TARGET_DENSITY_PCT": 30,
        "FP_MACRO_HORIZONTAL_HALO": 2,
        "FP_MACRO_VERTICAL_HALO": 2,
        "MACROS": {BANK: {
            "gds": [f"pdk_dir::libs.ref/ptm22_sram/gds/{BANK}.gds"],
            "lef": [f"pdk_dir::libs.ref/ptm22_sram/lef/{BANK}.lef"],
            "lib": {f"*_{k}": [lib(k)] for k in CORNERS},
            "vh": [f"pdk_dir::libs.ref/ptm22_sram/verilog/{BANK}_blackbox.v"],
            "instances": {n: {"location": [x, y], "orientation": o} for n, (x, y, o) in place.items()},
        }},
        "VDD_NETS": ["VDD", "VDDA"],
        "GND_NETS": ["VSS", "VSS"],
        "PDN_MACRO_CONNECTIONS": ["u_b[0-3] VDD VSS VDD VSS", "u_b[0-3] VDDA VSS VDDA VSS"],
        "PDN_HORIZONTAL_HALO": 2,
        "PDN_VERTICAL_HALO": 2,
        "PDN_CFG": "dir::src/pdn.cfg",
        "PNR_SDC_FILE": "dir::src/pnr.sdc",
        "PNR_CORNERS": ["nom_tt_0p80v_25c", "nom_ff_0p88v_m40c"],
        "HOLD_VIOLATION_CORNERS": ["*tt*", "*ff*"],
        "RSZ_CORNERS": ["nom_tt_0p80v_25c", "nom_ff_0p88v_m40c"],
        "CTS_CORNERS": ["nom_tt_0p80v_25c", "nom_ff_0p88v_m40c"],
        "CTS_MACRO_CLUSTERING_SIZE": 1,
        "RUN_POST_GRT_RESIZER_TIMING": True,
        "RUN_MAGIC_STREAMOUT": False,
        "RUN_KLAYOUT_XOR": False,
        "ROUTING_CORES": 12,
        # the output mux is the slow corner's longest step. ptm22_sc has its complex gates in one size
        # only, and a weak one driving the wire to the pins gave 1.7 ns slews (b1, b2): the mux is made
        # of gates of at most two in series, which come in sizes or are easily buffered
        "EXTRA_EXCLUDED_CELLS": ["ptm22_sc__" + c for c in ("mux2_1", "mux4_1", "buf_1", "aoi211_1", "aoi221_1",
                                 "aoi222_1", "oai211_1", "nand4_1", "nor4_1", "and4_1", "or4_1", "nor3_1")],
        "RUN_POST_GPL_DESIGN_REPAIR": True,
        "RUN_POST_GRT_DESIGN_REPAIR": True,
        "DESIGN_REPAIR_MAX_WIRE_LENGTH": 60,
        "GRT_DESIGN_REPAIR_MAX_WIRE_LENGTH": 60,
    })
    return c


def files():
    w, h, place = geometry()
    src = OUT / "src"
    src.mkdir(parents=True, exist_ok=True)
    (src / f"{NAME}.v").write_text(rtl())
    (src / "pins.def").write_text(def_template(w, h))
    shutil.copy(HERE / "pdn.cfg", src / "pdn.cfg")
    shutil.copy(HERE / "pnr.sdc", src / "pnr.sdc")
    (OUT / "config.json").write_text(json.dumps(config(w, h, place), indent=1) + "\n")
    print(f"{OUT}: {NAME} {w} x {h} um, {len(PINS)} pins from x {PIN_X0} to {PIN_X0 + (len(PINS) - 1) * PIN_STEP:.3f} um")
    for n, (x, y, o) in place.items():
        print(f"  {n} at {x}, {y} {o}")


def docker(cmd, workdir=OUT):
    full = ["sg", "docker", "-c", " ".join([
        "docker run --rm --user 1000:1000 -e HOME=/tmp",
        f"-v {ROOT}:/pdk/ptm22:ro -v {workdir}:/work -w /work", IMAGE, cmd])]
    return subprocess.run(full, check=False).returncode


def run(tag):
    return docker(f"librelane --manual-pdk --pdk-root /pdk --pdk ptm22 --run-tag {tag} --overwrite -j 12 config.json")


TIMING_TCL = """read_lef /pdk/ptm22/libs.ref/ptm22_sc/techlef/ptm22_sc__nom.tlef
foreach f [glob /pdk/ptm22/libs.ref/ptm22_sc/lef/*.lef] {{ read_lef $f }}
read_lef /pdk/ptm22/libs.ref/ptm22_sram/lef/{bank}.lef
read_liberty /pdk/ptm22/libs.ref/ptm22_sc/lib/ptm22_sc__{corner}.lib
read_liberty /pdk/ptm22/libs.ref/ptm22_sram/lib/{bank}__{corner}.lib
read_def {run}/final/def/{name}.def
read_spef {run}/final/spef/nom/{name}.nom.spef
read_sdc {run}/final/sdc/{name}.sdc
set_propagated_clock [all_clocks]
set_input_delay 0 -clock [get_clocks CLK] [delete_from_list [all_inputs] [get_ports CLK]]
set_output_delay 0 -clock [get_clocks CLK] [all_outputs]
write_timing_model -corner default -library_name {name}__{corner} -cell_name {name} views/{name}__{corner}.lib
puts "worst setup slack [sta::worst_slack -max]"
exit
"""


def views(tag):
    run_dir = f"runs/{tag}"
    final = OUT / run_dir / "final"
    v = OUT / "views"
    v.mkdir(exist_ok=True)
    for corner in CORNERS:
        tcl = OUT / f"timing_{corner}.tcl"
        tcl.write_text(TIMING_TCL.format(bank=BANK, corner=corner, run=run_dir, name=NAME))
        if docker(f"openroad -no_splash -exit {tcl.name}") != 0:
            sys.exit(f"timing model {corner} failed")
    shutil.copy(final / "gds" / f"{NAME}.gds", v / f"{NAME}.gds")
    shutil.copy(final / "lef" / f"{NAME}.lef", v / f"{NAME}.lef")
    (v / f"{NAME}.v").write_text(model())
    (v / f"{NAME}_blackbox.v").write_text(blackbox())
    for f in v.iterdir():
        kind = {".gds": "gds", ".lef": "lef", ".lib": "lib", ".v": "verilog"}[f.suffix]
        shutil.copy(f, LIBS / kind / f.name)
    print(f"views of {NAME} in {v} and {LIBS}")


def main():
    what = sys.argv[1] if len(sys.argv) > 1 else "files"
    tag = sys.argv[2] if len(sys.argv) > 2 else "b1"
    if what == "files":
        files()
    elif what == "run":
        files()
        sys.exit(run(tag))
    elif what == "views":
        views(tag)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
