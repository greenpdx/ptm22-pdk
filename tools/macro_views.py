"""The abstract views of a ptm22 macro made from numbers, as efuse.py makes the
eFuse's: a LEF (outline, pins, obstructions), a GDS of the same (outline, pin
shapes and labels), the Verilog port list, and a Liberty file per corner.
otp.py and reram.py describe their macro in a dict and call these; efuse.py
keeps its own copy of the same code.

A macro's description:
  name       the cell's name
  pins       [(pin, kind, width)]: kind "input", "output" or "supply" (a signal-
             supply like VQPS: DIRECTION INPUT, USE SIGNAL); width 0 for a wire
  supplies   {pin: (use, direction, width_nm)} of the M5 lines, VSS and VDD
             first; the others sit in the middle
  logic      {standard cell: count}, for the area, the leakage and the pins'
             capacitance
  io_area    um2 of the 1.8 V devices and the array, counted at half fill
  cap        {input pin: [(cell, pin, count)]} whose capacitances add up
  out_load   {output: how many inv_1 inputs it may drive}
  access_ns  the simulated access, from the clock edge that starts it to the
             output's flop: minimum_period on CLK when it needs more than the
             cells' own clock period
  about      one line for the file heads
  note       a line for the Liberty's head
"""
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import rules as R  # noqa: E402

SITE_W, SITE_H = 64, 704             # nm
M2_PITCH, M2_W, PIN_LEN, PIN_EVERY = 64, 32, 200, 4
M5_OFF, M5_PITCH = 64, 128
FILL = 0.7
IO_AREA_PER_UM = 0.6                 # um2 a um of width of a 150 nm device, with its contacts, at half fill
TAG = {"tt": "tt_0p80v_25c", "ss": "ss_0p72v_100c", "ff": "ff_0p88v_m40c"}
CORNERS = ("tt", "ss", "ff")
SC = ROOT / "libs.ref" / "ptm22_sc"


def groups(text, kind):
    """(argument, body) of each `kind (arg) { ... }` at any depth."""
    out = []
    for m in re.finditer(r"\b%s\s*\(\s*\"?([^)\"]*)\"?\s*\)\s*\{" % kind, text):
        depth, i = 1, m.end()
        while depth:
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            i += 1
        out.append((m.group(1), text[m.end():i - 1]))
    return out


def cells_lib(corner, logic, load):
    """The cells' leakage and pin capacitances, and the flop's setup, hold, clock-to-Q
    delay and transition at `load` pF (the outputs are a flop's Q, read at the output's
    own max_capacitance, not the flop's heaviest table load)."""
    text = (SC / "lib" / f"ptm22_sc__{TAG[corner]}.lib").read_text()
    cells = {}
    for name, body in groups(text, "cell"):
        if name not in set(logic) | {"ptm22_sc__inv_1", "ptm22_sc__dfxtp_1"}:
            continue
        leak = re.search(r"cell_leakage_power\s*:\s*([-0-9.eE+]+)", body)
        caps = {p: float(c.group(1)) for p, pb in groups(body, "pin") if (c := re.search(r"\bcapacitance\s*:\s*([-0-9.eE+]+)", pb))}
        cells[name] = {"leakage": float(leak.group(1)) if leak else 0.0, "cap": caps, "body": body}
    num = r"[-0-9.]+(?:e[-+]?\d+)?"

    def at_load(vb, vals):
        idx = re.search(r"index_1\s*\((.*?)\)\s*;", vb, re.S)
        loads = [float(v) for v in re.findall(num, idx.group(1))] if idx else []
        if not loads or len(vals) % len(loads):
            return max(vals)
        n = len(vals) // len(loads)
        rows = [max(vals[i * n:(i + 1) * n]) for i in range(len(loads))]
        if load <= loads[0]:
            return rows[0]
        for i in range(1, len(loads)):
            if load <= loads[i]:
                f = (load - loads[i - 1]) / (loads[i] - loads[i - 1])
                return rows[i - 1] + f * (rows[i] - rows[i - 1])
        return rows[-1]

    t = {}
    for _, pb in groups(cells["ptm22_sc__dfxtp_1"]["body"], "pin"):
        for _, tb in groups(pb, "timing"):
            kind = re.search(r"timing_type\s*:\s*\"?(\w+)", tb)
            kind = kind.group(1) if kind else "delay"
            for table in ("rise_constraint", "fall_constraint", "cell_rise", "cell_fall", "rise_transition", "fall_transition"):
                for _, vb in groups(tb, table):
                    vals = [float(v) for v in re.findall(num, " ".join(re.findall(r"values\s*\((.*?)\)\s*;", vb, re.S)))]
                    key = kind if "constraint" in table else ("transition" if "transition" in table else "delay")
                    if vals:
                        v = max(vals) if "constraint" in table else at_load(vb, vals)
                        t[key] = max(t.get(key, -1.0), v)
    units = re.search(r"leakage_power_unit\s*:\s*\"1(\w+)\"", text)
    return cells, {"setup": t["setup_rising"], "hold": t["hold_rising"], "delay": t["delay"], "transition": t["transition"]}, \
        (units.group(1) if units else "nW")


def cell_area(logic):
    text = (SC / "lef" / "ptm22_sc.lef").read_text()
    a = 0.0
    for c, k in logic.items():
        s = re.search(r"MACRO\s+%s\b.*?SIZE\s+([\d.]+)\s+BY\s+([\d.]+)" % c, text, re.S)
        a += float(s.group(1)) * float(s.group(2)) * k
    return a


def size(m):
    """Width and height in nm: the area over the fill factor, about square, a whole
    number of sites each way, and wide enough for the input pins on their tracks."""
    a = (cell_area(m["logic"]) + m["io_area"]) / FILL * 1e6      # nm2
    h = max(16, round(math.sqrt(a) / SITE_H)) * SITE_H
    pins = sum(max(1, w) for _, kind, w in m["pins"] if kind == "input")
    w = max(math.ceil(a / h / (2 * SITE_W)) * 2, PIN_EVERY * (pins + 2)) * SITE_W
    return w, h


def geometry(m):
    w, h = size(m)
    pins, at = {}, {"input": 0, "output": 0}
    for n, kind, width in m["pins"]:
        if kind == "supply":
            continue
        for i in (range(width) if width else [None]):
            at[kind] += 1
            x = M2_PITCH * PIN_EVERY * at[kind]
            y0, y1 = (0, PIN_LEN) if kind == "input" else (h - PIN_LEN, h)
            pins[n if i is None else f"{n}[{i}]"] = ("M2", [x - M2_W // 2, y0, x + M2_W // 2, y1], kind)
    track = lambda y: M5_OFF + round((y - M5_OFF) / M5_PITCH) * M5_PITCH
    line = lambda y, wide: [M5_PITCH, track(y) - wide // 2, w - M5_PITCH, track(y) + wide // 2]
    names = list(m["supplies"])
    middle = names[2:]
    supplies = {"VSS": line(SITE_H, m["supplies"]["VSS"][2]), "VDD": line(h - SITE_H, m["supplies"]["VDD"][2])}
    for k, p in enumerate(middle):
        supplies[p] = line(h * (k + 1) / (len(middle) + 1), m["supplies"][p][2])
    return (w, h), pins, supplies


def um(nm):
    return f"{nm / 1000:.4f}".rstrip("0").rstrip(".")


def lef(m):
    name = m["name"]
    (w, h), pins, supplies = geometry(m)
    out = ["VERSION 5.8 ;", 'BUSBITCHARS "[]" ;', 'DIVIDERCHAR "/" ;', "", f"MACRO {name}", "  CLASS BLOCK ;",
           f"  FOREIGN {name} 0 0 ;", "  ORIGIN 0 0 ;", f"  SIZE {um(w)} BY {um(h)} ;", "  SYMMETRY X Y ;"]

    def pin(p, layer, rect, direction, use):
        return [f"  PIN {p}", f"    DIRECTION {direction} ;", f"    USE {use} ;", "    PORT", f"      LAYER {layer} ;",
                f"        RECT {' '.join(um(v) for v in rect)} ;", "    END", f"  END {p}"]

    for p, (layer, rect, kind) in pins.items():
        out += pin(p, layer, rect, kind.upper(), "CLOCK" if p == "CLK" else "SIGNAL")
    for p, rect in supplies.items():
        use, direction, _ = m["supplies"][p]
        out += pin(p, "M5", rect, direction, use)
    out.append("  OBS")
    for layer in ("M1", "M2", "M3", "M4"):
        out += [f"    LAYER {layer} ;", f"      RECT 0 {um(PIN_LEN + SITE_H // 2)} {um(w)} {um(h - PIN_LEN - SITE_H // 2)} ;"]
    out += ["    LAYER M1 ;", f"      RECT 0 0 {um(w)} {um(h)} ;"]
    return "\n".join(out + ["  END", f"END {name}", "", "END LIBRARY", ""])


def gds(m, path):
    import klayout.db as db
    (w, h), pins, supplies = geometry(m)
    ly = db.Layout()
    ly.dbu = 0.001
    top = ly.create_cell(m["name"])
    box = lambda r: db.Box(*(round(v) for v in r))
    top.shapes(ly.layer(R.BOUNDARY[1], R.BOUNDARY[2])).insert(box([0, 0, w, h]))
    for p, layer, r in [(p, layer, r) for p, (layer, r, _) in pins.items()] + [(p, "M5", r) for p, r in supplies.items()]:
        b = box(r)
        for datatype in (R.DRAWING, R.PIN):
            top.shapes(ly.layer(R.METAL_GDS[layer], datatype)).insert(b)
        top.shapes(ly.layer(R.METAL_GDS[layer], R.LABEL)).insert(db.Text(p, db.Trans(b.center().x, b.center().y)))
    ly.write(str(path))


def port_list(m, reg=()):
    """The ports: the power pins (VDD, VSS and any other supply with USE POWER, a Liberty
    pg_pin) under USE_POWER_PINS, as a netlist has them; a supply with USE SIGNAL an input."""
    rows, power = [], ["VDD", "VSS"]
    for p, kind, width in m["pins"]:
        bus = f"[{width - 1}:0] " if width else ""
        if kind == "supply" and m["supplies"][p][0] == "POWER":
            power.append(p)
        elif kind in ("input", "supply"):
            rows.append(f"    input {bus}{p}")
        else:
            rows.append(f"    output {'reg ' if p in reg else ''}{bus}{p}")
    return "`ifdef USE_POWER_PINS\n" + "".join(f"    inout {p},\n" for p in power) + "`endif\n" + ",\n".join(rows)


def liberty(m, corner):
    """One corner's Liberty. Outputs are flops clocked by CLK: delay and transition
    are the flop's at the output's load; inputs take the flop's setup and hold."""
    name = m["name"]
    inv_in = None
    cells, flop, unit = cells_lib(corner, m["logic"], 0.0)
    inv_in = cells["ptm22_sc__inv_1"]["cap"]["A"]
    loads = {p: m["out_load"].get(p, 32) * inv_in for p, kind, _ in m["pins"] if kind == "output"}
    cells, flop, unit = cells_lib(corner, m["logic"], max(loads.values()))
    scale = {"nW": 1.0, "pW": 1e-3, "uW": 1e3, "mW": 1e6}.get(unit, 1.0)
    c = R.CORNERS[corner]
    t = TAG[corner]
    w, h = size(m)
    leak = sum(cells[x]["leakage"] * k for x, k in m["logic"].items()) * scale
    lib = f"{name}__{t}"
    supply = ['      related_power_pin : "VDD" ;', '      related_ground_pin : "VSS" ;']
    widths = sorted({wd for _, _, wd in m["pins"] if wd})
    out = [f"/* {name}: {m['about']}. ptm22, a predictive process that no fab makes.", f"   {m['note'](corner)} No layout stands behind the area. */",
           f"library ({lib}) {{", "  delay_model : table_lookup ;", "  technology (cmos) ;", '  time_unit : "1ns" ;',
           '  voltage_unit : "1V" ;', '  current_unit : "1mA" ;', '  pulling_resistance_unit : "1kohm" ;',
           '  leakage_power_unit : "1nW" ;', "  capacitive_load_unit (1, pf) ;", "  nom_process : 1 ;",
           f"  nom_voltage : {c['vdd']} ;", f"  nom_temperature : {c['temp']} ;", f"  voltage_map (VDD, {c['vdd']}) ;",
           "  voltage_map (VSS, 0) ;"]
    for p, (use, _, _) in m["supplies"].items():
        if p not in ("VDD", "VSS") and use == "POWER":
            out += [f"  voltage_map ({p}, {m['supply_v'][p][corner]}) ;"]
    out += ["  input_threshold_pct_rise : 50 ;", "  input_threshold_pct_fall : 50 ;",
            "  output_threshold_pct_rise : 50 ;", "  output_threshold_pct_fall : 50 ;", "  slew_lower_threshold_pct_rise : 20 ;",
            "  slew_lower_threshold_pct_fall : 20 ;", "  slew_upper_threshold_pct_rise : 80 ;", "  slew_upper_threshold_pct_fall : 80 ;",
            "  slew_derate_from_library : 1 ;", f"  operating_conditions ({t}) {{", "    process : 1 ;", f"    voltage : {c['vdd']} ;",
            f"    temperature : {c['temp']} ;", "    tree_type : balanced_tree ;", "  }", f"  default_operating_conditions : {t} ;"]
    for wd in widths:
        out += [f"  type (bus_{wd}) {{", "    base_type : array ;", "    data_type : bit ;", f"    bit_width : {wd} ;",
                f"    bit_from : {wd - 1} ;", "    bit_to : 0 ;", "    downto : true ;", "  }"]
    out += [f"  cell ({name}) {{", f"    area : {w * h / 1e6:.3f} ;", "    interface_timing : true ;", "    dont_use : true ;",
            "    dont_touch : true ;", f"    cell_leakage_power : {leak:.4f} ;",
            "    pg_pin (VDD) { voltage_name : VDD ; pg_type : primary_power ; }",
            "    pg_pin (VSS) { voltage_name : VSS ; pg_type : primary_ground ; }"]
    for p, (use, _, _) in m["supplies"].items():
        if p not in ("VDD", "VSS") and use == "POWER":
            out += [f"    pg_pin ({p}) {{ voltage_name : {p} ; pg_type : primary_power ; }}"]
    for p, kind, width in m["pins"]:
        head = [f"    bus ({p}) {{", f"      bus_type : bus_{width} ;"] if width else [f"    pin ({p}) {{"]
        if kind == "supply":
            if m["supplies"][p][0] == "POWER":
                continue
            cap = m.get("supply_cap_pf", {}).get(p, 0)
            out += head + ["      direction : input ;", f"      capacitance : {cap:.6f} ;", f"      /* {m['supply_note'][p]} */", "    }"]
        elif kind == "input":
            cap = sum(cells[x]["cap"][pin] * k for x, pin, k in m["cap"][p])
            out += head + ["      direction : input ;", f"      capacitance : {cap:.6f} ;"] + supply
            if p == "CLK":
                out += ["      clock : true ;"]
                if m["access_ns"] + flop["setup"] > m.get("cells_period_ns", 1.0):
                    out += [f"      minimum_period : {m['access_ns'] + flop['setup']:.4f} ;"]
            else:
                for kt in ("setup", "hold"):
                    out += ["      timing () {", '        related_pin : "CLK" ;', f"        timing_type : {kt}_rising ;",
                            f'        rise_constraint (scalar) {{ values ("{flop[kt]:.6f}") ; }}',
                            f'        fall_constraint (scalar) {{ values ("{flop[kt]:.6f}") ; }}', "      }"]
            out += ["    }"]
        else:
            out += head + ["      direction : output ;", f"      max_capacitance : {loads[p]:.6f} ;"] + supply
            out += ["      timing () {", '        related_pin : "CLK" ;', "        timing_type : rising_edge ;", "        timing_sense : non_unate ;"]
            for edge in ("rise", "fall"):
                out += [f'        cell_{edge} (scalar) {{ values ("{flop["delay"]:.6f}") ; }}',
                        f'        {edge}_transition (scalar) {{ values ("{flop["transition"]:.6f}") ; }}']
            out += ["      }", "    }"]
    return lib, "\n".join(out + ["  }", "}", ""])


def write(m, lib_dir, model, blackbox):
    for d in ("lef", "gds", "verilog", "lib"):
        (lib_dir / d).mkdir(parents=True, exist_ok=True)
    name = m["name"]
    (lib_dir / "lef" / f"{name}.lef").write_text(lef(m))
    gds(m, lib_dir / "gds" / f"{name}.gds")
    (lib_dir / "verilog" / f"{name}.v").write_text(model)
    (lib_dir / "verilog" / f"{name}_blackbox.v").write_text(blackbox)
    for corner in CORNERS:
        lib, text = liberty(m, corner)
        (lib_dir / "lib" / f"{lib}.lib").write_text(text)
    w, h = size(m)
    print(f"{name}: {um(w)} x {um(h)} um, views in {lib_dir}")
