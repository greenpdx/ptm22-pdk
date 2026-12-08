"""The two-port SRAM macro's views, for a design flow: its GDS (origin at its
lower left, pin shapes drawn), a LEF abstract, a Verilog model and blackbox,
and (from sram_dual_char.py's numbers) Liberty for each corner. Run from the
repository's top folder after `sram_dual.py ROWS COLS`:

    python3 tools/sram_dual_views.py [rows cols]      (128 128 by default)

The macro is ptm22_sram_1rw1r_{words}x{bits}: rows x 4 words (a 4:1 column
mux) of cols / 4 bits, two ports on one clock.

  Port 0 reads and writes. On CLK's rising edge with EN0 high: WE0 high
  writes DIN0 to A0, a byte at a time where WM0's bit is high (WM0[m] is
  byte m, DIN0[8m+7:8m]); WE0 low reads A0 onto DOUT0, which holds until
  the next read.

  Port 1 only reads. On CLK's rising edge with EN1 high it reads A1 onto
  DOUT1, which holds until the next read.

Both work in one cycle, on the same word or different ones. Only a read by
port 1 of the word port 0 is writing in that cycle is undefined (the word
is written as port 0 says). Each port's read data is out within the cycle
(the clock to output delay, in the Liberty), with no second clock.

The address: A[2:0] and A[6:3] pick the row, A[8:7] the column of the four.
The supplies are VDD (0.80 V: the logic), VDDA (0.95 V: the cells and the
word lines) and VSS, each two M5 lines across the macro, at its bottom and
top edges. Everything is under build/sram/macro/.
"""

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sram_layout as SL  # noqa: E402
import sram_views as V  # noqa: E402

db = SL.db
DUAL_OUT = SL.OUT / "dual"
MACRO_OUT = V.MACRO_OUT
LIB_CORNERS = V.LIB_CORNERS
BUSES = ("DOUT0", "DOUT1", "DIN0", "WM0", "A0", "A1")


def macro_name(rows, cols):
    return f"ptm22_sram_1rw1r_{rows * 4}x{cols // 4}"


def pin_name(n):
    """The layout's names, as buses: A0_3 -> A0[3], DIN0_12 -> DIN0[12]."""
    m = re.fullmatch(r"([A-Z]+[01])_(\d+)", n)
    return f"{m.group(1)}[{m.group(2)}]" if m and m.group(1) in BUSES else n


def load_pins(rows, cols):
    """The macro's size, its origin in the layout, its signal pins
    {name: layer, rect, dir} and its supplies {name: layer, rects}."""
    p = json.loads((DUAL_OUT / f"ptm22_sram__dual_{rows}x{cols}_pins.json").read_text())
    x0, y0, x1, y1 = p["box"]

    def shift(r):
        return [r[0] - x0, r[1] - y0, r[2] - x0, r[3] - y0]

    sig = {pin_name(n): dict(v, rect=shift(v["rect"])) for n, v in p["signal"].items()}
    pwr = {n: dict(v, rects=[shift(r) for r in v["rects"]]) for n, v in p["power"].items()}
    return (x1 - x0, y1 - y0), (x0, y0), sig, pwr


def lef(rows, cols):
    name = macro_name(rows, cols)
    (w, h), _, sig, pwr = load_pins(rows, cols)
    um = V.um
    out = ["VERSION 5.8 ;", 'BUSBITCHARS "[]" ;', 'DIVIDERCHAR "/" ;', "", f"MACRO {name}", "  CLASS BLOCK ;",
           f"  FOREIGN {name} 0 0 ;", "  ORIGIN 0 0 ;", f"  SIZE {um(w)} BY {um(h)} ;", "  SYMMETRY X Y ;"]

    def pin(n, layer, rects, direction, use):
        port = [f"      LAYER {layer} ;"] + [f"        RECT {' '.join(um(v) for v in r)} ;" for r in rects]
        return [f"  PIN {n}", f"    DIRECTION {direction} ;", f"    USE {use} ;", "    PORT"] + port + ["    END", f"  END {n}"]

    def key(n):
        base, _, idx = n.partition("[")
        return (base, int(idx[:-1]) if idx else -1)

    for n in sorted(sig, key=key):
        v = sig[n]
        out += pin(n, v["layer"], [v["rect"]], v["dir"].upper(), "CLOCK" if n == "CLK" else "SIGNAL")
    for n, v in pwr.items():
        out += pin(n, v["layer"], v["rects"], "INOUT", "GROUND" if n == "VSS" else "POWER")
    out.append("  OBS")
    for layer in ("M1", "M2", "M3", "M4", "M5"):
        sp = V.SPACE[layer]
        rects = [v["rect"] for v in sig.values() if v["layer"] == layer] + [r for v in pwr.values() if v["layer"] == layer for r in v["rects"]]
        holes = [[r[0] - sp, r[1] - sp, r[2] + sp, r[3] + sp] for r in rects]
        out.append(f"    LAYER {layer} ;")
        out += [f"      RECT {' '.join(um(v) for v in r)} ;" for r in V.obstruction(w, h, holes)]
    out += ["  END", f"END {name}", "", "END LIBRARY", ""]
    return name, "\n".join(out)


def gds(rows, cols):
    """The macro's cell: the layout moved to put its lower left at the
    origin, its pins drawn on each metal's pin datatype and named there."""
    name = macro_name(rows, cols)
    (w, h), (x0, y0), sig, pwr = load_pins(rows, cols)
    ly = db.Layout()
    ly.read(str(DUAL_OUT / f"ptm22_sram__dual_{rows}x{cols}.gds"))
    body = ly.cell(f"ptm22_sram__dual_{rows}x{cols}")
    top = ly.create_cell(name)
    top.insert(db.CellInstArray(body.cell_index(), db.Trans(-x0, -y0)))
    shapes = [(n, v["layer"], v["rect"]) for n, v in sig.items()] + [(n, v["layer"], r) for n, v in pwr.items() for r in v["rects"]]
    for n, layer, r in shapes:
        m = SL.METAL[layer]
        top.shapes(ly.layer(m, SL.R.PIN)).insert(db.Box(*r))
        top.shapes(ly.layer(m, SL.R.LABEL)).insert(db.Text(n, db.Trans((r[0] + r[2]) // 2, (r[1] + r[3]) // 2)))
    top.shapes(ly.layer(SL.R.BOUNDARY[1], SL.R.BOUNDARY[2])).insert(db.Box(0, 0, w, h))
    path = MACRO_OUT / f"{name}.gds"
    path.parent.mkdir(parents=True, exist_ok=True)
    opt = db.SaveLayoutOptions()
    opt.clear_cells()
    opt.add_cell(top.cell_index())
    ly.write(str(path), opt)
    return path


def ports(ab, bits, masks, reg):
    out = "reg " if reg else ""
    return f"""`ifdef USE_POWER_PINS
    inout VDD,
    inout VDDA,
    inout VSS,
`endif
    input CLK,
    input EN0,
    input WE0,
    input [{masks - 1}:0] WM0,
    input [{ab - 1}:0] A0,
    input [{bits - 1}:0] DIN0,
    output {out}[{bits - 1}:0] DOUT0,
    input EN1,
    input [{ab - 1}:0] A1,
    output {out}[{bits - 1}:0] DOUT1"""


def verilog(rows, cols):
    name = macro_name(rows, cols)
    words, bits = rows * 4, cols // 4
    masks = max(1, bits // 8)
    per = bits // masks
    ab = (words - 1).bit_length()
    model = f"""// {name}: {words} words x {bits} bits, two ports on one clock, ptm22 (a
// synthetic 22 nm process: not manufacturable).
// Port 0 reads and writes: on CLK's rising edge with EN0 high, WE0 high
// writes DIN0 to A0 where WM0 is high (WM0[m]: bits {per}m+{per - 1} to {per}m), WE0 low reads
// A0 onto DOUT0. DOUT0 holds between reads; after a write it is undefined
// until the next read (the sense amplifier fires on every access).
// Port 1 reads: on CLK's rising edge with EN1 high it reads A1 onto DOUT1,
// which holds between reads. Both ports work in the same cycle; a read by
// port 1 of the word port 0 is writing in that cycle is undefined.
`timescale 1ns / 1ps
module {name} (
{ports(ab, bits, masks, True)}
);
  reg [{bits - 1}:0] mem [0:{words - 1}];
  integer m;
  reg [{bits - 1}:0] word;
  always @(posedge CLK) begin
    if (EN0) begin
      if (WE0) begin
        word = mem[A0];
        for (m = 0; m < {masks}; m = m + 1)
          if (WM0[m]) word[{per} * m +: {per}] = DIN0[{per} * m +: {per}];
        mem[A0] <= word;
        DOUT0 <= {{{bits}{{1'bx}}}};
      end else begin
        DOUT0 <= mem[A0];
      end
    end
    if (EN1) begin
      if (EN0 && WE0 && A0 == A1) DOUT1 <= {{{bits}{{1'bx}}}};
      else DOUT1 <= mem[A1];
    end
  end
endmodule
"""
    blackbox = f"""// {name}: blackbox for synthesis (see {name}.v for its behaviour).
(* blackbox *)
module {name} (
{ports(ab, bits, masks, False)}
);
endmodule
"""
    return model, blackbox


def liberty(rows, cols, ch):
    """One corner's Liberty from sram_dual_char.py's numbers (ch). Times in
    ns, capacitance in pF, energy in pJ, leakage in nW."""
    import rules as R
    name = macro_name(rows, cols)
    words, bits = rows * 4, cols // 4
    masks = max(1, bits // 8)
    ab = (words - 1).bit_length()
    corner = ch["corner"]
    cond = R.CORNERS[corner]
    lib = f"{name}__{LIB_CORNERS[corner]}"
    (w, h), _, _, _ = load_pins(rows, cols)

    def ns(ps):
        return f"{ps / 1000:.4f}"

    def values(rows_):
        return ", ".join('"' + ", ".join(ns(x) for x in r) + '"' for r in rows_)

    slews = ", ".join(ns(x) for x in ch["slews_ps"])
    loads = ", ".join(f"{x / 1000:.4f}" for x in ch["loads_ff"])

    def constraint(kind, d):
        """d: {setup|hold}_{rise|fall}_ps, each a table [data slew][clock slew]."""
        out = ["      timing () {", '        related_pin : "CLK" ;', f"        timing_type : {kind}_rising ;"]
        for edge in ("rise", "fall"):
            out += [f"        {edge}_constraint (sram_constraint) {{", f"          values ({values(d[f'{kind}_{edge}_ps'])}) ;", "        }"]
        return out + ["      }"]

    def inputs(n, bus, d, cap):
        head = [f"    bus ({n}) {{", f"      bus_type : bus_{bus} ;"] if bus else [f"    pin ({n}) {{"]
        return head + ["      direction : input ;", f"      capacitance : {cap:.5f} ;", '      related_power_pin : "VDD" ;',
                       '      related_ground_pin : "VSS" ;'] + constraint("setup", d) + constraint("hold", d) + ["    }"]

    def output(n, d):
        """d: {rise|fall}: {delay_ps, transition_ps}, each a table [clock slew][load]."""
        out = [f"    bus ({n}) {{", f"      bus_type : bus_{bits} ;", "      direction : output ;",
               f"      max_capacitance : {ch['loads_ff'][-1] / 1000:.4f} ;", '      related_power_pin : "VDD" ;',
               '      related_ground_pin : "VSS" ;', "      timing () {", '        related_pin : "CLK" ;',
               "        timing_type : rising_edge ;", "        timing_sense : non_unate ;"]
        for edge in ("rise", "fall"):
            out += [f"        cell_{edge} (sram_delay) {{", f"          values ({values(d[edge]['delay_ps'])}) ;", "        }",
                    f"        {edge}_transition (sram_delay) {{", f"          values ({values(d[edge]['transition_ps'])}) ;", "        }"]
        return out + ["      }", "    }"]

    def power(when, fj):
        return ["      internal_power () {", f'        when : "{when}" ;', f'        rise_power (scalar) {{ values ("{fj / 1000:.4f}") ; }}',
                '        fall_power (scalar) { values ("0") ; }', "      }"]

    e = ch["energy_fj"]
    cap = ch["cap_pf"]
    out = [f"/* {name}: {words} words x {bits} bits, a read/write port and a read port on one clock; ptm22, a",
           "   synthetic 22 nm process, not manufacturable. Post-layout: the macro's wires measured from its layout",
           "   (sram_dual_pex.py), the macro simulated with them (sram_dual_ctl.py, sram_dual_char.py).",
           f"   Leakage: {ch['leakage_parts_nw']} nW. */",
           f"library ({lib}) {{", "  delay_model : table_lookup ;", "  technology (cmos) ;", '  time_unit : "1ns" ;',
           '  voltage_unit : "1V" ;', '  current_unit : "1mA" ;', '  pulling_resistance_unit : "1kohm" ;',
           '  leakage_power_unit : "1nW" ;', "  capacitive_load_unit (1, pf) ;", "  nom_process : 1 ;",
           f"  nom_voltage : {cond['vdd']} ;", f"  nom_temperature : {cond['temp']} ;",
           f"  voltage_map (VDD, {cond['vdd']}) ;", f"  voltage_map (VDDA, {cond['vdda']}) ;", "  voltage_map (VSS, 0) ;",
           "  input_threshold_pct_rise : 50 ;", "  input_threshold_pct_fall : 50 ;", "  output_threshold_pct_rise : 50 ;",
           "  output_threshold_pct_fall : 50 ;", "  slew_lower_threshold_pct_rise : 20 ;", "  slew_lower_threshold_pct_fall : 20 ;",
           "  slew_upper_threshold_pct_rise : 80 ;", "  slew_upper_threshold_pct_fall : 80 ;", "  slew_derate_from_library : 1 ;",
           f"  operating_conditions ({LIB_CORNERS[corner]}) {{", "    process : 1 ;", f"    voltage : {cond['vdd']} ;",
           f"    temperature : {cond['temp']} ;", "    tree_type : balanced_tree ;", "  }",
           f"  default_operating_conditions : {LIB_CORNERS[corner]} ;",
           "  lu_table_template (sram_delay) {", "    variable_1 : input_net_transition ;",
           "    variable_2 : total_output_net_capacitance ;", f'    index_1 ("{slews}") ;', f'    index_2 ("{loads}") ;', "  }",
           "  lu_table_template (sram_constraint) {", "    variable_1 : constrained_pin_transition ;",
           "    variable_2 : related_pin_transition ;", f'    index_1 ("{slews}") ;', f'    index_2 ("{slews}") ;', "  }"]
    for n_bits in sorted({ab, bits, masks}):
        out += [f"  type (bus_{n_bits}) {{", "    base_type : array ;", "    data_type : bit ;", f"    bit_width : {n_bits} ;",
                f"    bit_from : {n_bits - 1} ;", "    bit_to : 0 ;", "    downto : true ;", "  }"]
    out += [f"  cell ({name}) {{", f"    area : {w * h / 1e6:.3f} ;", "    interface_timing : true ;", "    dont_use : true ;",
            "    dont_touch : true ;", f"    cell_leakage_power : {ch['leakage_nw']:.1f} ;",
            "    pg_pin (VDD) { voltage_name : VDD ; pg_type : primary_power ; }",
            "    pg_pin (VDDA) { voltage_name : VDDA ; pg_type : primary_power ; }",
            "    pg_pin (VSS) { voltage_name : VSS ; pg_type : primary_ground ; }",
            "    pin (CLK) {", "      direction : input ;", "      clock : true ;", f"      capacitance : {cap['CLK']:.5f} ;",
            '      related_power_pin : "VDD" ;', '      related_ground_pin : "VSS" ;',
            f"      min_period : {ns(ch['min_period_ps'])} ;", f"      min_pulse_width_high : {ns(ch['clk_min_high_ps'])} ;",
            f"      min_pulse_width_low : {ns(ch['clk_min_low_ps'])} ;"]
    out += power("EN0 & WE0 & !EN1", e["write0"]) + power("EN0 & !WE0 & !EN1", e["read0"]) + power("!EN0 & EN1", e["read1"])
    out += power("EN0 & WE0 & EN1", e["write0"] + e["read1"]) + power("EN0 & !WE0 & EN1", e["read0"] + e["read1"]) + ["    }"]
    c0, c1 = ch["port0"], ch["port1"]
    out += inputs("EN0", None, c0["addr"], cap["A0"]) + inputs("WE0", None, c0["addr"], cap["A0"])
    out += inputs("WM0", masks, c0["addr"], cap["WM0"]) + inputs("A0", ab, c0["addr"], cap["A0"])
    out += inputs("DIN0", bits, c0["din"], cap["DIN0"]) + output("DOUT0", c0["dout"])
    out += inputs("EN1", None, c1["addr"], cap["A1"]) + inputs("A1", ab, c1["addr"], cap["A1"]) + output("DOUT1", c1["dout"])
    out += ["  }", "}", ""]
    return lib, "\n".join(out)


def main():
    args = [int(a) for a in sys.argv[1:3]]
    rows, cols = (args + [128, 128][len(args):])[:2]
    name = macro_name(rows, cols)
    MACRO_OUT.mkdir(parents=True, exist_ok=True)
    _, text = lef(rows, cols)
    (MACRO_OUT / f"{name}.lef").write_text(text)
    g = gds(rows, cols)
    model, bb = verilog(rows, cols)
    (MACRO_OUT / f"{name}.v").write_text(model)
    (MACRO_OUT / f"{name}_blackbox.v").write_text(bb)
    made = [g.name, f"{name}.lef", f"{name}.v", f"{name}_blackbox.v"]
    for corner in LIB_CORNERS:
        ch = DUAL_OUT / f"char_{rows}x{cols}_{corner}.json"
        if ch.exists():
            lib, text = liberty(rows, cols, json.loads(ch.read_text()))
            (MACRO_OUT / f"{lib}.lib").write_text(text)
            made.append(f"{lib}.lib")
    print(f"{name}: {', '.join(made)} in {MACRO_OUT}")


if __name__ == "__main__":
    main()
