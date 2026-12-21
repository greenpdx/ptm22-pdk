"""The native 8 KB macro's views, for a design flow: run from the
repository's top folder after sram_banked.py (and, for Liberty,
sram_banked_char.py for each corner):

    python3 tools/sram_banked_views.py

Writes libs.ref/ptm22_sram/{gds,lef,lib,verilog}/ptm22_sram_1rw1r_2048x32n*:
the GDS (origin at the lower left, pins on M4's pin datatype, the supply
straps on M6's), a LEF abstract, a Verilog model and blackbox, and Liberty
for each corner characterized.

The macro: 2048 words of 32 bits, two ports on one clock, the interim
block's ports in its order.

  Port 0 reads and writes. On CLK's rising edge with EN0 high: WE0 high
  writes DIN0 to A0, a byte at a time where WM0's bit is high; WE0 low reads
  A0 onto DOUT0, which holds until the next read. A write to the bank that
  port 0 last read from (A0[10:9]) leaves DOUT0 undefined until the next
  read, as the bank's own DOUT0 is after a write; a write to another bank
  leaves it as it was.

  Port 1 only reads. On CLK's rising edge with EN1 high it reads A1 onto
  DOUT1, which holds until the next read.

Both ports work in one cycle; a read by port 1 of the word port 0 writes in
that cycle is undefined.

Layers: M1 to M6 used. M1 to M5 are obstructions over the whole macro but
for the pins; M6 is the supply straps (pins) and obstruction between them.
M7 and M8 are free: a chip's grid on M7 straps over the M6 pins.
"""

import json
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rules as R  # noqa: E402
import sram_banked as BK  # noqa: E402
import sram_banked_char as CH  # noqa: E402
import sram_views as V  # noqa: E402

NAME = BK.NAME
ROOT = BK.ROOT
REF = ROOT / "libs.ref/ptm22_sram"
SLEWS, LOADS = CH.SLEWS_PS, CH.LOADS_FF
SPACE = dict(V.SPACE, M6=64)


def geo():
    return json.loads((BK.OUT / f"{NAME}_geo.json").read_text())


def lef():
    g = geo()
    w, h = g["box"][2], g["box"][3]
    um = V.um
    out = ["VERSION 5.8 ;", 'BUSBITCHARS "[]" ;', 'DIVIDERCHAR "/" ;', "", f"MACRO {NAME}", "  CLASS BLOCK ;",
           f"  FOREIGN {NAME} 0 0 ;", "  ORIGIN 0 0 ;", f"  SIZE {um(w)} BY {um(h)} ;", "  SYMMETRY X Y ;"]
    for p in BK.PINS:
        r = g["pins"][p]
        d = "OUTPUT" if p.startswith("DOUT") else "INPUT"
        out += [f"  PIN {p}", f"    DIRECTION {d} ;", f"    USE {'CLOCK' if p == 'CLK' else 'SIGNAL'} ;", "    PORT",
                "      LAYER M4 ;", f"        RECT {' '.join(um(v) for v in r)} ;", "    END", f"  END {p}"]
    for net in ("VDD", "VSS", "VDDA"):
        out += [f"  PIN {net}", "    DIRECTION INOUT ;", f"    USE {'GROUND' if net == 'VSS' else 'POWER'} ;", "    PORT",
                "      LAYER M6 ;"]
        out += [f"        RECT {um(x0)} {um(0)} {um(x1)} {um(h)} ;" for n, x0, x1 in g["straps"] if n == net]
        out += ["    END", f"  END {net}"]
    out.append("  OBS")
    pins4 = [g["pins"][p] for p in BK.PINS]
    straps = [[x0, 0, x1, h] for _, x0, x1 in g["straps"]]
    for layer in ("M1", "M2", "M3", "M4", "M5", "M6"):
        sp = SPACE[layer]
        rects = pins4 if layer == "M4" else (straps if layer == "M6" else [])
        holes = [[r[0] - sp, r[1] - sp, r[2] + sp, r[3] + sp] for r in rects]
        out.append(f"    LAYER {layer} ;")
        out += [f"      RECT {' '.join(um(v) for v in r)} ;" for r in V.obstruction(w, h, holes)]
    out += ["  END", f"END {NAME}", "", "END LIBRARY", ""]
    return "\n".join(out)


def ports(reg):
    out = "reg " if reg else ""
    return f"""`ifdef USE_POWER_PINS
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
    output {out}[31:0] DOUT0,
    input EN1,
    input [10:0] A1,
    output {out}[31:0] DOUT1"""


def verilog():
    model = f"""// {NAME}: 2048 words x 32 bits, two ports on one clock, ptm22 (a
// synthetic 22 nm process: not manufacturable). Four 512-word banks
// (ptm22_sram_1rw1r_512x32); A0[10:9], A1[10:9] pick the bank.
// Port 0 reads and writes: on CLK's rising edge with EN0 high, WE0 high
// writes DIN0 to A0 where WM0 is high (WM0[m]: bits 8m+7 to 8m), WE0 low reads
// A0 onto DOUT0, which holds until the next read. A write to the bank port 0
// last read from leaves DOUT0 undefined until the next read (that bank's
// sense amplifiers fire on the write); a write to another bank leaves it.
// Port 1 reads: on CLK's rising edge with EN1 high it reads A1 onto DOUT1,
// which holds until the next read. Both ports work in the same cycle; a read
// by port 1 of the word port 0 is writing in that cycle is undefined.
`timescale 1ns / 1ps
module {NAME} (
{ports(False)}
);
  reg [31:0] mem [0:2047];
  reg [31:0] d0 [0:3];  // each bank's DOUT0 and DOUT1
  reg [31:0] d1 [0:3];
  reg [1:0] r_B0, r_B1;  // the bank each port last read
  integer m;
  reg [31:0] word;
  always @(posedge CLK) begin
    if (EN0) begin
      if (WE0) begin
        word = mem[A0];
        for (m = 0; m < 4; m = m + 1)
          if (WM0[m]) word[8 * m +: 8] = DIN0[8 * m +: 8];
        mem[A0] <= word;
        d0[A0[10:9]] <= 32'bx;
      end else begin
        d0[A0[10:9]] <= mem[A0];
        r_B0 <= A0[10:9];
      end
    end
    if (EN1) begin
      if (EN0 && WE0 && A0 == A1) d1[A1[10:9]] <= 32'bx;
      else d1[A1[10:9]] <= mem[A1];
      r_B1 <= A1[10:9];
    end
  end
  assign DOUT0 = d0[r_B0];
  assign DOUT1 = d1[r_B1];
endmodule
"""
    blackbox = f"""// {NAME}: blackbox for synthesis (see {NAME}.v for its behaviour).
(* blackbox *)
module {NAME} (
{ports(False)}
);
endmodule
"""
    return model, blackbox


# ---------------------------------------------------------------------------
# Liberty: the bank's tables with what the glue adds (sram_banked_char.py).

def tables(ch, lib):
    """Setup and hold tables (ps, [data slew][clock slew]) per input, clock
    to DOUT tables (ps, [clock slew][load]) per port, the caps (fF)."""
    lines = ch["lines"]

    def clock(k, sc):
        d, s = lines["CLK"][f"bank{k}:CLK"][f"{sc}r"]
        return d, s

    def empty():
        return {f"{kind}_{e}": [[-1e9] * 3 for _ in SLEWS] for kind in ("setup", "hold") for e in ("rise", "fall")}

    def bank_term(t, kind, e, pin, d, s_d, k, sc):
        dc, s_c = clock(k, sc)
        tab = CH.bank_pin(lib, pin)[(f"{kind}_rising", f"{e}_constraint")]
        v = CH.interp2(tab, s_d, s_c) * 1000
        return v + d - dc if kind == "setup" else v - d + dc

    def shared(t, nets):
        for net, pin in nets:
            for k in range(4):
                for i, sd in enumerate(SLEWS):
                    for j, sc in enumerate(SLEWS):
                        for e, ek in (("rise", "r"), ("fall", "f")):
                            d, s_d = lines[net][f"bank{k}:{pin}"][f"{sd}{ek}"]
                            for kind in ("setup", "hold"):
                                v = bank_term(t, kind, e, pin, d, s_d, k, sc)
                                t[f"{kind}_{e}"][i][j] = max(t[f"{kind}_{e}"][i][j], v)

    def enables(t, port, pin):
        en = f"EN{port}"
        for k in range(4):
            for key, (d, s_e, e_rise) in ch["enable"][str(port)][f"bank{k}"].items():
                m = re.fullmatch(rf"{pin}(\d+)([rf])", key)
                if not m:
                    continue
                sd, e = int(m.group(1)), "rise" if m.group(2) == "r" else "fall"
                i = SLEWS.index(sd)
                for j, sc in enumerate(SLEWS):
                    for kind in ("setup", "hold"):
                        v = bank_term(t, kind, "rise" if e_rise else "fall", en, d, s_e, k, sc)
                        t[f"{kind}_{e}"][i][j] = max(t[f"{kind}_{e}"][i][j], v)

    def register(t, port, pin):
        for i, sd in enumerate(SLEWS):
            for j, sc in enumerate(SLEWS):
                for e, rising in (("rise", True), ("fall", False)):
                    for kind in ("setup", "hold"):
                        v = ch["ff"][f"{port}/{pin}/{kind}/{rising}/{sd}/{sc}"]
                        v = 1e4 if v is None else v
                        t[f"{kind}_{e}"][i][j] = max(t[f"{kind}_{e}"][i][j], v)

    out = {}
    out["A0"] = empty()
    shared(out["A0"], [(f"A0_{i}", f"A0[{i}]") for i in range(9)])
    for pin in ("A9", "A10"):
        enables(out["A0"], 0, pin)
    register(out["A0"], 0, "A9")
    out["WM0"] = empty()
    shared(out["WM0"], [(f"WM0_{m}", f"WM0[{m}]") for m in range(4)])
    out["DIN0"] = empty()
    shared(out["DIN0"], [(f"DIN0_{i}", f"DIN0[{i}]") for i in range(32)])
    out["WE0"] = empty()
    shared(out["WE0"], [("WE0", "WE0")])
    register(out["WE0"], 0, "WE")
    out["EN0"] = empty()
    enables(out["EN0"], 0, "EN")
    register(out["EN0"], 0, "EN")
    out["A1"] = empty()
    shared(out["A1"], [(f"A1_{i}", f"A1[{i}]") for i in range(9)])
    for pin in ("A9", "A10"):
        enables(out["A1"], 1, pin)
    register(out["A1"], 1, "A9")
    out["EN1"] = empty()
    enables(out["EN1"], 1, "EN")
    register(out["EN1"], 1, "EN")
    for n, t in out.items():
        for v in t.values():
            assert all(x > -1e8 for r in v for x in r), f"{n}: a table entry not found"

    dout = {}
    for port in (0, 1):
        d = {e: {"delay_ps": [[0] * 3 for _ in SLEWS], "transition_ps": [[0] * 3 for _ in SLEWS]} for e in ("rise", "fall")}
        bank_tab = CH.bank_pin(lib, f"DOUT{port}")
        for i, sc in enumerate(SLEWS):
            for j, load in enumerate(LOADS):
                for e, ek in (("rise", "r"), ("fall", "f")):
                    best, tr = -1e9, 0
                    for k in range(4):
                        dc, s_c = clock(k, sc)
                        t_bank = CH.interp2(bank_tab[("rising_edge", f"cell_{e}")], s_c, LOADS[0], SLEWS, LOADS) * 1000
                        for bit in range(32):
                            add, slew = ch["dout"][f"{port}/{k}/{bit}"][f"{load}{ek}"]
                            best = max(best, dc + t_bank + add)
                            tr = max(tr, slew)
                    for key in (f"{port}/0/3", f"{port}/3/0"):
                        dl, sl = ch["select"][key][f"{sc}_{load}{ek}"]
                        if dl is not None:
                            best = max(best, dl)
                            tr = max(tr, sl or 0)
                    d[e]["delay_ps"][i][j] = best
                    d[e]["transition_ps"][i][j] = tr
        dout[f"DOUT{port}"] = d

    # Capacitance: measured for the pins with gates; for the buses, the
    # largest of each bit's wire and bank pins (and the measured bits).
    g = json.loads((BK.OUT / f"{NAME}_geo.json").read_text())
    w = CH.Wires(g)

    def est(net, pin):
        return w.c_total(net) + 4 * CH.bank_pin(lib, pin)["cap"] * 1000

    caps = dict(ch["caps"])
    cap = {"CLK": caps["CLK"], "EN0": caps["EN0"], "WE0": caps["WE0"], "EN1": caps["EN1"]}
    cap["A0"] = max([caps["A0_9"], caps["A0_10"], caps["A0_0"]] + [est(f"A0_{i}", f"A0[{i}]") for i in range(9)])
    cap["WM0"] = max([caps["WM0_0"]] + [est(f"WM0_{m}", f"WM0[{m}]") for m in range(4)])
    cap["DIN0"] = max([caps["DIN0_0"], caps["DIN0_31"]] + [est(f"DIN0_{i}", f"DIN0[{i}]") for i in range(32)])
    cap["A1"] = max([caps["A1_9"], caps["A1_10"], caps["A1_0"]] + [est(f"A1_{i}", f"A1[{i}]") for i in range(9)])
    return out, dout, cap


def liberty(corner):
    ch = json.loads((BK.OUT / f"char_{corner}.json").read_text())
    lib = CH.parse_bank_lib(corner)
    cons, dout, cap = tables(ch, lib)
    cond = R.CORNERS[corner]
    tag = CH.LIB_TAG[corner]
    g = geo()
    w, h = g["box"][2], g["box"][3]

    def ns(ps):
        return f"{ps / 1000:.4f}"

    def values(rows_):
        return ", ".join('"' + ", ".join(ns(x) for x in r) + '"' for r in rows_)

    slews = ", ".join(ns(x) for x in SLEWS)
    loads = ", ".join(f"{x / 1000:.4f}" for x in LOADS)

    def constraint(kind, d):
        out = ["      timing () {", '        related_pin : "CLK" ;', f"        timing_type : {kind}_rising ;"]
        for e in ("rise", "fall"):
            out += [f"        {e}_constraint (sram_constraint) {{", f"          values ({values(d[f'{kind}_{e}'])}) ;", "        }"]
        return out + ["      }"]

    def inputs(n, bus, d, c):
        head = [f"    bus ({n}) {{", f"      bus_type : bus_{bus} ;"] if bus else [f"    pin ({n}) {{"]
        return head + ["      direction : input ;", f"      capacitance : {c / 1000:.5f} ;", '      related_power_pin : "VDD" ;',
                       '      related_ground_pin : "VSS" ;'] + constraint("setup", d) + constraint("hold", d) + ["    }"]

    def output(n, d):
        out = [f"    bus ({n}) {{", "      bus_type : bus_32 ;", "      direction : output ;",
               f"      max_capacitance : {LOADS[-1] / 1000:.4f} ;", '      related_power_pin : "VDD" ;',
               '      related_ground_pin : "VSS" ;', "      timing () {", '        related_pin : "CLK" ;',
               "        timing_type : rising_edge ;", "        timing_sense : non_unate ;"]
        for e in ("rise", "fall"):
            out += [f"        cell_{e} (sram_delay) {{", f"          values ({values(d[e]['delay_ps'])}) ;", "        }",
                    f"        {e}_transition (sram_delay) {{", f"          values ({values(d[e]['transition_ps'])}) ;", "        }"]
        return out + ["      }", "    }"]

    def power(when, pj):
        return ["      internal_power () {", f'        when : "{when}" ;', f'        rise_power (scalar) {{ values ("{pj:.4f}") ; }}',
                '        fall_power (scalar) { values ("0") ; }', "      }"]

    # Energy: the bank's, with the glue's: the control's (simulated), and for
    # a read the bank's output lines and the mux's lines to the pins, half
    # the bits switching (C V^2).
    bank_e = dict(lib["power"])
    v2 = cond["vdd"] ** 2
    cw = ch["c_wire_ff"]

    def lines_e(port):
        cb = sum(cw[f"B{port}_{k}_0"] for k in range(4)) / 4
        return 0.5 * 32 * (cb + cw[f"DOUT{port}_0"]) * v2 / 1000

    e_ctl = {int(p): v for p, v in ch["energy_ctl_pj"].items()}
    w0 = bank_e["EN0 & WE0 & !EN1"] + e_ctl[0]
    r0 = bank_e["EN0 & !WE0 & !EN1"] + e_ctl[0] + lines_e(0)
    r1 = bank_e["!EN0 & EN1"] + e_ctl[1] + lines_e(1)
    leak_banks = 4 * lib["leakage"]
    leak = leak_banks + ch["leak_glue_nw"]

    out = [f"/* {NAME}: 2048 words x 32 bits, a read/write port and a read port on one clock: four",
           "   ptm22_sram_1rw1r_512x32 banks, a bank control per port and an output mux per bit (sram_banked.py);",
           "   ptm22, a synthetic 22 nm process, not manufacturable. The bank's own Liberty with what the banking adds,",
           "   simulated with the wires measured from the layout (sram_banked_char.py).",
           f"   Leakage: banks {leak_banks:.1f}, glue {ch['leak_glue_nw']:.1f} nW. */",
           f"library ({NAME}__{tag}) {{", "  delay_model : table_lookup ;", "  technology (cmos) ;", '  time_unit : "1ns" ;',
           '  voltage_unit : "1V" ;', '  current_unit : "1mA" ;', '  pulling_resistance_unit : "1kohm" ;',
           '  leakage_power_unit : "1nW" ;', "  capacitive_load_unit (1, pf) ;", "  nom_process : 1 ;",
           f"  nom_voltage : {cond['vdd']} ;", f"  nom_temperature : {cond['temp']} ;",
           f"  voltage_map (VDD, {cond['vdd']}) ;", f"  voltage_map (VDDA, {cond['vdda']}) ;", "  voltage_map (VSS, 0) ;",
           "  input_threshold_pct_rise : 50 ;", "  input_threshold_pct_fall : 50 ;", "  output_threshold_pct_rise : 50 ;",
           "  output_threshold_pct_fall : 50 ;", "  slew_lower_threshold_pct_rise : 20 ;", "  slew_lower_threshold_pct_fall : 20 ;",
           "  slew_upper_threshold_pct_rise : 80 ;", "  slew_upper_threshold_pct_fall : 80 ;", "  slew_derate_from_library : 1 ;",
           f"  operating_conditions ({tag}) {{", "    process : 1 ;", f"    voltage : {cond['vdd']} ;",
           f"    temperature : {cond['temp']} ;", "    tree_type : balanced_tree ;", "  }",
           f"  default_operating_conditions : {tag} ;",
           "  lu_table_template (sram_delay) {", "    variable_1 : input_net_transition ;",
           "    variable_2 : total_output_net_capacitance ;", f'    index_1 ("{slews}") ;', f'    index_2 ("{loads}") ;', "  }",
           "  lu_table_template (sram_constraint) {", "    variable_1 : constrained_pin_transition ;",
           "    variable_2 : related_pin_transition ;", f'    index_1 ("{slews}") ;', f'    index_2 ("{slews}") ;', "  }"]
    for n_bits in (4, 11, 32):
        out += [f"  type (bus_{n_bits}) {{", "    base_type : array ;", "    data_type : bit ;", f"    bit_width : {n_bits} ;",
                f"    bit_from : {n_bits - 1} ;", "    bit_to : 0 ;", "    downto : true ;", "  }"]
    out += [f"  cell ({NAME}) {{", f"    area : {w * h / 1e6:.3f} ;", "    interface_timing : true ;", "    dont_use : true ;",
            "    dont_touch : true ;", f"    cell_leakage_power : {leak:.1f} ;",
            "    pg_pin (VDD) { voltage_name : VDD ; pg_type : primary_power ; }",
            "    pg_pin (VDDA) { voltage_name : VDDA ; pg_type : primary_power ; }",
            "    pg_pin (VSS) { voltage_name : VSS ; pg_type : primary_ground ; }",
            "    pin (CLK) {", "      direction : input ;", "      clock : true ;", f"      capacitance : {cap['CLK'] / 1000:.5f} ;",
            '      related_power_pin : "VDD" ;', '      related_ground_pin : "VSS" ;',
            f"      min_period : {lib['min_period']:.4f} ;", f"      min_pulse_width_high : {lib['mpw']:.4f} ;",
            f"      min_pulse_width_low : {lib['mpw']:.4f} ;"]
    out += power("EN0 & WE0 & !EN1", w0) + power("EN0 & !WE0 & !EN1", r0) + power("!EN0 & EN1", r1)
    out += power("EN0 & WE0 & EN1", w0 + r1) + power("EN0 & !WE0 & EN1", r0 + r1) + ["    }"]
    out += inputs("EN0", None, cons["EN0"], cap["EN0"]) + inputs("WE0", None, cons["WE0"], cap["WE0"])
    out += inputs("WM0", 4, cons["WM0"], cap["WM0"]) + inputs("A0", 11, cons["A0"], cap["A0"])
    out += inputs("DIN0", 32, cons["DIN0"], cap["DIN0"]) + output("DOUT0", dout["DOUT0"])
    out += inputs("EN1", None, cons["EN1"], cap["EN1"]) + inputs("A1", 11, cons["A1"], cap["A1"]) + output("DOUT1", dout["DOUT1"])
    out += ["  }", "}", ""]
    summary = {"corner": corner, "clk_dout0_ps": dout["DOUT0"], "clk_dout1_ps": dout["DOUT1"],
               "setup_max_ps": {n: max(max(max(r) for r in t[f"setup_{e}"]) for e in ("rise", "fall")) for n, t in cons.items()},
               "hold_max_ps": {n: max(max(max(r) for r in t[f"hold_{e}"]) for e in ("rise", "fall")) for n, t in cons.items()},
               "cap_ff": cap, "leakage_nw": leak, "leak_banks_nw": leak_banks, "leak_glue_nw": ch["leak_glue_nw"],
               "energy_pj": {"write0": w0, "read0": r0, "read1": r1}}
    return f"{NAME}__{tag}", "\n".join(out), summary


def main():
    for d in ("gds", "lef", "lib", "verilog"):
        (REF / d).mkdir(parents=True, exist_ok=True)
    made = []
    shutil.copyfile(BK.OUT / f"{NAME}.gds", REF / "gds" / f"{NAME}.gds")
    made.append(f"gds/{NAME}.gds")
    (REF / "lef" / f"{NAME}.lef").write_text(lef())
    made.append(f"lef/{NAME}.lef")
    model, bb = verilog()
    (REF / "verilog" / f"{NAME}.v").write_text(model)
    (REF / "verilog" / f"{NAME}_blackbox.v").write_text(bb)
    made += [f"verilog/{NAME}.v", f"verilog/{NAME}_blackbox.v"]
    summaries = {}
    for corner in ("tt", "ss", "ff"):
        if (BK.OUT / f"char_{corner}.json").exists():
            name, text, summary = liberty(corner)
            (REF / "lib" / f"{name}.lib").write_text(text)
            made.append(f"lib/{name}.lib")
            summaries[corner] = summary
    (BK.OUT / "views_summary.json").write_text(json.dumps(summaries, indent=1) + "\n")
    print(f"{NAME}: " + ", ".join(made) + f" in {REF}")


if __name__ == "__main__":
    main()
