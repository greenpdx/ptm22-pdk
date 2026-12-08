"""The SRAM macro's views, for a design flow: its GDS (origin at its lower
left, pin shapes drawn), a LEF abstract, a Verilog model and blackbox, and
(from sram_char.py's numbers) Liberty for each corner. Run from the
repository's top folder after `sram_periph_layout.py bank ROWS COLS`:

    python3 tools/sram_views.py [rows cols]      (64 128 by default)

The macro is ptm22_sram_1rw_{words}x{bits}: rows x 4 words (a 4:1 column
mux) of cols / 4 bits. Address A[2:0] picks PA (the row's low bits), A[5:3]
PB, A[7:6] the column. On CLK's rising edge, with EN high: WE high writes
DIN to A; WE low reads A onto DOUT, which holds until the next read.
Everything is under build/sram/macro/.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sram_layout as SL  # noqa: E402
import sram_periph_layout as PL  # noqa: E402

db = SL.db
MACRO_OUT = PL.OUT / "macro"
SPACE = {"M1": 32, "M2": 32, "M3": 32, "M4": 64, "M5": 64}


def macro_name(rows, cols):
    return f"ptm22_sram_1rw_{rows * 4}x{cols // 4}"


def addr_bits(rows):
    return 8 if rows == 64 else None


def pin_name(n):
    """The layout's names, as buses: A3 -> A[3], DIN12 -> DIN[12]."""
    for bus in ("DOUT", "DIN", "A"):
        if n.startswith(bus) and n[len(bus):].isdigit():
            return f"{bus}[{n[len(bus):]}]"
    return n


def load_pins(rows, cols):
    p = json.loads((PL.OUT / "bank" / f"ptm22_sram__bank_{rows}x{cols}_pins.json").read_text())
    x0, y0, x1, y1 = p["box"]

    def shift(r):
        return [r[0] - x0, r[1] - y0, r[2] - x0, r[3] - y0]

    sig = {pin_name(n): dict(v, rect=shift(v["rect"])) for n, v in p["signal"].items()}
    pwr = {n: dict(v, rect=shift(v["rect"])) for n, v in p["power"].items()}
    return (x1 - x0, y1 - y0), (x0, y0), sig, pwr


def obstruction(w, h, holes):
    """Rectangles covering (0, 0, w, h) but the holes (rects), a band at a
    time between the holes' y edges."""
    ys = sorted({0, h} | {y for r in holes for y in (max(0, r[1]), min(h, r[3]))})
    out = []
    for ya, yb in zip(ys, ys[1:]):
        if yb <= ya:
            continue
        xs = sorted((max(0, r[0]), min(w, r[2])) for r in holes if r[1] < yb and r[3] > ya)
        x = 0
        for a, b in xs:
            if a > x:
                out.append((x, ya, a, yb))
            x = max(x, b)
        if x < w:
            out.append((x, ya, w, yb))
    return out


def um(v):
    return f"{v / 1000:.3f}"


def lef(rows, cols):
    name = macro_name(rows, cols)
    (w, h), _, sig, pwr = load_pins(rows, cols)
    out = ["VERSION 5.8 ;", 'BUSBITCHARS "[]" ;', 'DIVIDERCHAR "/" ;', "", f"MACRO {name}", "  CLASS BLOCK ;",
           f"  FOREIGN {name} 0 0 ;", "  ORIGIN 0 0 ;", f"  SIZE {um(w)} BY {um(h)} ;", "  SYMMETRY X Y ;"]

    def pin(n, layer, rect, direction, use):
        return [f"  PIN {n}", f"    DIRECTION {direction} ;", f"    USE {use} ;", "    PORT", f"      LAYER {layer} ;",
                f"        RECT {' '.join(um(v) for v in rect)} ;", "    END", f"  END {n}"]

    def key(n):
        base, _, idx = n.partition("[")
        return (base, int(idx[:-1]) if idx else -1)

    for n in sorted(sig, key=key):
        v = sig[n]
        out += pin(n, v["layer"], v["rect"], v["dir"].upper(), "CLOCK" if n == "CLK" else "SIGNAL")
    for n, v in pwr.items():
        out += pin(n, v["layer"], v["rect"], "INOUT", "GROUND" if n == "VSS" else "POWER")
    out.append("  OBS")
    for layer in ("M1", "M2", "M3", "M4", "M5"):
        holes = [[r[0] - SPACE[layer], r[1] - SPACE[layer], r[2] + SPACE[layer], r[3] + SPACE[layer]]
                 for v in list(sig.values()) + list(pwr.values()) if v["layer"] == layer for r in [v["rect"]]]
        out.append(f"    LAYER {layer} ;")
        out += [f"      RECT {' '.join(um(v) for v in r)} ;" for r in obstruction(w, h, holes)]
    out += ["  END", f"END {name}", "", "END LIBRARY", ""]
    return name, "\n".join(out)


def gds(rows, cols):
    """The macro's cell: the bank moved to put its lower left at the origin,
    its pins drawn on each metal's pin datatype and named there."""
    name = macro_name(rows, cols)
    (w, h), (x0, y0), sig, pwr = load_pins(rows, cols)
    ly = db.Layout()
    ly.read(str(PL.OUT / "bank" / f"ptm22_sram__bank_{rows}x{cols}.gds"))
    bank = ly.cell(f"ptm22_sram__bank_{rows}x{cols}")
    top = ly.create_cell(name)
    top.insert(db.CellInstArray(bank.cell_index(), db.Trans(-x0, -y0)))
    for n, v in list(sig.items()) + list(pwr.items()):
        m = SL.METAL[v["layer"]]
        r = v["rect"]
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


def verilog(rows, cols):
    name = macro_name(rows, cols)
    words, bits = rows * 4, cols // 4
    ab = (words - 1).bit_length()
    model = f"""// {name}: {words} words x {bits} bits, one read/write port, ptm22 (a
// synthetic 22 nm process: not manufacturable). Synchronous: on CLK's
// rising edge with EN high, WE high writes DIN to A, WE low reads A onto
// DOUT. DOUT holds between reads; after a write it is undefined until the
// next read (the sense amplifier fires on every access).
`timescale 1ns / 1ps
module {name} (
`ifdef USE_POWER_PINS
    inout VDD,
    inout VDDA,
    inout VSS,
`endif
    input CLK,
    input EN,
    input WE,
    input [{ab - 1}:0] A,
    input [{bits - 1}:0] DIN,
    output reg [{bits - 1}:0] DOUT
);
  reg [{bits - 1}:0] mem [0:{words - 1}];
  always @(posedge CLK) begin
    if (EN) begin
      if (WE) begin
        mem[A] <= DIN;
        DOUT <= {{{bits}{{1'bx}}}};
      end else begin
        DOUT <= mem[A];
      end
    end
  end
endmodule
"""
    blackbox = f"""// {name}: blackbox for synthesis (see {name}.v for its behaviour).
(* blackbox *)
module {name} (
`ifdef USE_POWER_PINS
    inout VDD,
    inout VDDA,
    inout VSS,
`endif
    input CLK,
    input EN,
    input WE,
    input [{ab - 1}:0] A,
    input [{bits - 1}:0] DIN,
    output [{bits - 1}:0] DOUT
);
endmodule
"""
    return model, blackbox


def _corner_tag(corner):
    """As the standard cells' libraries name a corner: tt_0p80v_25c."""
    import rules as R
    c = R.CORNERS[corner]
    return f"{corner}_{c['vdd']:.2f}".replace(".", "p") + f"v_{c['temp']}c".replace("-", "m")


LIB_CORNERS = {c: _corner_tag(c) for c in ("tt", "ss", "ff")}


def liberty(rows, cols, ch):
    """One corner's Liberty from sram_char.py's numbers (ch). Times in ns,
    capacitance in pF, energy in pJ (pF x V^2), leakage in nW."""
    import rules as R
    name = macro_name(rows, cols)
    words, bits = rows * 4, cols // 4
    ab = (words - 1).bit_length()
    corner = ch["corner"]
    cond = R.CORNERS[corner]
    lib = f"{name}__{LIB_CORNERS[corner]}"
    (w, h), _, _, _ = load_pins(rows, cols)
    b = ch["bank"]

    def ns(ps):
        return f"{ps / 1000:.4f}"

    period = max(b["read_cycle_ps"], b["write_cycle_ps"])
    loads = ", ".join(f"{x['load_ff'] / 1000:.4f}" for x in ch["dout"]["rise"])

    def row(edge, key):
        return ", ".join(ns(x[key]) for x in ch["dout"][edge])

    def constraint(kind, d):
        return [f"      timing () {{", '        related_pin : "CLK" ;', f"        timing_type : {kind}_rising ;",
                f'        rise_constraint (scalar) {{ values ("{ns(d[f"{kind}_rise_ps"])}") ; }}',
                f'        fall_constraint (scalar) {{ values ("{ns(d[f"{kind}_fall_ps"])}") ; }}', "      }"]

    def inputs(n, bus, d, cap):
        head = [f"    bus ({n}) {{", f"      bus_type : {bus} ;"] if bus else [f"    pin ({n}) {{"]
        return head + ["      direction : input ;", f"      capacitance : {cap:.5f} ;", '      related_power_pin : "VDD" ;',
                       '      related_ground_pin : "VSS" ;'] + constraint("setup", d) + constraint("hold", d) + ["    }"]

    e_read, e_write = b["read_energy_fj"] / 1000, b["write_energy_fj"] / 1000
    cap = ch["cap_pf"]
    out = [f"/* {name}: {words} words x {bits} bits, one read/write port; ptm22, a synthetic 22 nm process,",
           "   not manufacturable. Post-layout: the bank's wires measured from its layout (sram_pex.py), the",
           f"   bank simulated with them (sram_bank_ctl.py, sram_char.py). Leakage: {ch['leakage_parts_nw']} nW. */",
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
           "  lu_table_template (sram_load) {", "    variable_1 : total_output_net_capacitance ;", f'    index_1 ("{loads}") ;', "  }"]
    for n_bits in sorted({ab, bits}):
        out += [f"  type (bus_{n_bits}) {{", "    base_type : array ;", "    data_type : bit ;", f"    bit_width : {n_bits} ;",
                f"    bit_from : {n_bits - 1} ;", "    bit_to : 0 ;", "    downto : true ;", "  }"]
    out += [f"  cell ({name}) {{", f"    area : {w * h / 1e6:.3f} ;", "    interface_timing : true ;", "    dont_use : true ;",
            "    dont_touch : true ;", f"    cell_leakage_power : {ch['leakage_nw']:.1f} ;",
            "    pg_pin (VDD) { voltage_name : VDD ; pg_type : primary_power ; }",
            "    pg_pin (VDDA) { voltage_name : VDDA ; pg_type : primary_power ; }",
            "    pg_pin (VSS) { voltage_name : VSS ; pg_type : primary_ground ; }",
            "    pin (CLK) {", "      direction : input ;", "      clock : true ;", f"      capacitance : {cap['CLK']:.5f} ;",
            '      related_power_pin : "VDD" ;', '      related_ground_pin : "VSS" ;',
            f"      min_period : {ns(period)} ;", f"      min_pulse_width_high : {ns(ch['clk_min_high_ps'])} ;",
            f"      min_pulse_width_low : {ns(ch['clk_min_low_ps'])} ;",
            "      internal_power () {", '        when : "EN & WE" ;', f'        rise_power (scalar) {{ values ("{e_write:.4f}") ; }}',
            '        fall_power (scalar) { values ("0") ; }', "      }",
            "      internal_power () {", '        when : "EN & !WE" ;', f'        rise_power (scalar) {{ values ("{e_read:.4f}") ; }}',
            '        fall_power (scalar) { values ("0") ; }', "      }", "    }"]
    out += inputs("EN", None, ch["addr"], cap["A0"]) + inputs("WE", None, ch["addr"], cap["A0"])
    out += inputs("A", f"bus_{ab}", ch["addr"], cap["A0"]) + inputs("DIN", f"bus_{bits}", ch["din"], cap["DIN"])
    out += [f"    bus (DOUT) {{", f"      bus_type : bus_{bits} ;", "      direction : output ;",
            f"      max_capacitance : {ch['dout']['rise'][-1]['load_ff'] / 1000:.4f} ;", '      related_power_pin : "VDD" ;',
            '      related_ground_pin : "VSS" ;', "      timing () {", '        related_pin : "CLK" ;', "        timing_type : rising_edge ;",
            "        timing_sense : non_unate ;", f'        cell_rise (sram_load) {{ values ("{row("rise", "delay_ps")}") ; }}',
            f'        rise_transition (sram_load) {{ values ("{row("rise", "transition_ps")}") ; }}',
            f'        cell_fall (sram_load) {{ values ("{row("fall", "delay_ps")}") ; }}',
            f'        fall_transition (sram_load) {{ values ("{row("fall", "transition_ps")}") ; }}', "      }", "    }", "  }", "}", ""]
    return lib, "\n".join(out)


def main():
    args = [int(a) for a in sys.argv[1:3]]
    rows, cols = (args + [64, 128][len(args):])[:2]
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
        ch = PL.OUT / f"char_{rows}x{cols}_{corner}.json"
        if ch.exists():
            lib, text = liberty(rows, cols, json.loads(ch.read_text()))
            (MACRO_OUT / f"{lib}.lib").write_text(text)
            made.append(f"{lib}.lib")
    print(f"{name}: {', '.join(made)} in {MACRO_OUT}")


if __name__ == "__main__":
    main()
