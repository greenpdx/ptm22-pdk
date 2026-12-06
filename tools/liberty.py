"""ptm22_sc's timing: a Liberty file per corner, each cell characterized by
librecell's lctime with ngspice and the corner's models. Run where lctime is, from the repository's top folder:

    python3 tools/liberty.py [--corners tt,ss,ff] [--jobs N] [--merge-only] [cell ...]

For each corner it writes a template (build/timing/<corner>/template.lib):
the library's units, thresholds, supply and temperature, and every cell
with its pins, function, area (from the LEF) and power pins. lctime times
each logic cell from the template and its netlist, in parallel; the cells
are merged back into the template, and the whole is written to
libs.ref/ptm22_sc/lib/<library>.lib.

- The tie cells and the physical cells are written as they are: nothing in
  them switches.
- The latch: lctime reads its group as it reads a flip-flop's
  (`clocked_on`, `next_state`); the Liberty written says it as Liberty does
  (`enable`, `data_in`).
- The clock gate (dlclkp) is left out: lctime does not characterize an
  integrated clock gate.

A cell's function is written from cells.json's, and checked to be the same
on every input.
"""

import argparse
import ast
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import rules as R

ROOT = Path(__file__).resolve().parent.parent
LIB = "ptm22_sc"
BUILD = ROOT / "build/timing"
OUT = ROOT / f"libs.ref/{LIB}/lib"
MODELS = ROOT / "libs.tech/ngspice/ptm22.lib"
NETLIST = ROOT / f"libs.ref/{LIB}/spice/{LIB}.spice"

# The tables' indices: input slews (ns, 20-80 %) and output loads (pF).
# An inverter's input is about 0.25 fF, an FO4 load 1 fF; a drive of 8
# drives tens of fF.
SLEWS = [0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2]
LOADS = [0.0005, 0.001, 0.002, 0.004, 0.008, 0.016, 0.032]
# The clock's slews, for setup and hold.
CLOCK_SLEWS = [0.005, 0.02, 0.1]
# ngspice's step: the delays are picoseconds.
TIME_STEP = 1e-13
# The slews are measured 20 % to 80 % (the template's thresholds). lctime
# drives an input with a ramp from 0 to 100 % in the time it is given, whose
# 20-80 % slew is only 0.6 of it: it is given each slew over 0.6, so that the
# ramp has the slew the table says, and the tables' indices are written back.
LOW, HIGH = 0.2, 0.8
RAMP = 1 / (HIGH - LOW)

# Functions cells.json says in Python that are clearer written out.
SPELLED = {
    "mux2_1": {"X": "(A0&!S) | (A1&S)"},
    "mux4_1": {"X": "(A0&!S0&!S1) | (A1&S0&!S1) | (A2&!S0&S1) | (A3&S0&S1)"},
    "fa_1": {"SUM": "A^B^CIN", "COUT": "(A&B) | (A&CIN) | (B&CIN)"},
    "tiehi_1": {"HI": "1"},
    "tielo_1": {"LO": "0"},
}


def library_name(corner):
    """sky130's way: ptm22_sc__tt_0p80v_25c."""
    c = R.CORNERS[corner]
    volts = f"{c['vdd']:.2f}".replace(".", "p")
    temp = f"{c['temp']}".replace("-", "m")
    return f"{LIB}__{corner}_{volts}v_{temp}c"


def liberty_function(expr):
    """cells.json's Python function as Liberty's: ! & | ^."""
    def walk(node):
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Constant):
            return "1" if node.value else "0"
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            inner = walk(node.operand)
            return f"!{inner}" if isinstance(node.operand, ast.Name) else f"!({inner})"
        if isinstance(node, ast.BoolOp):
            op = "&" if isinstance(node.op, ast.And) else "|"
            parts = [walk(v) if isinstance(v, ast.Name) else f"({walk(v)})" for v in node.values]
            return op.join(parts)
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            a, b = walk(node.left), walk(node.comparators[0])
            if isinstance(node.ops[0], ast.NotEq):
                return f"{a}^{b}"
            if isinstance(node.ops[0], ast.Eq):
                return f"!({a}^{b})"
        raise ValueError(f"no Liberty for {ast.dump(node)}")

    return walk(ast.parse(expr, mode="eval").body)


def same_function(python, liberty, inputs):
    """Whether two functions agree on every input."""
    as_python = liberty.replace("!", " not ").replace("&", " and ").replace("|", " or ")
    for values in itertools.product((0, 1), repeat=len(inputs)):
        env = dict(zip(inputs, values))
        if bool(eval(python, {}, dict(env))) != bool(eval(as_python, {}, dict(env))):
            return False
    return True


def functions(name, cell):
    """A cell's outputs' Liberty functions, checked against cells.json's."""
    short = name.split("__", 1)[1]
    out = {}
    for pin, python in cell["function"].items():
        liberty = SPELLED.get(short, {}).get(pin) or liberty_function(python)
        if not same_function(python, liberty, cell["inputs"]):
            raise SystemExit(f"{name}.{pin}: {liberty} is not {python}")
        out[pin] = liberty
    return out


def areas():
    """Each cell's area (um^2), from the library's LEF."""
    text = (ROOT / f"libs.ref/{LIB}/lef/{LIB}.lef").read_text()
    return {
        m.group(1): float(m.group(2)) * float(m.group(3))
        for m in re.finditer(r"MACRO (\S+)\n(?:.*\n)*? SIZE ([\d.]+) BY ([\d.]+) ;", text)
    }


def numbers(values):
    return ", ".join(f"{v:g}" for v in values)


def cell_text(name, cell, area):
    """A cell as the template says it: what lctime needs to time it."""
    kind = cell["kind"]
    lines = [f"  cell ({name}) {{", f"    area : {area:.6f};", f'    cell_footprint : "{name.rsplit("_", 1)[0]}";']
    if kind == "physical":
        lines.append("    dont_touch : true;")
    if kind == "flop":
        lines += ["    ff (IQ, IQN) {", '      clocked_on : "CLK";', '      next_state : "D";']
        if "RESET_B" in cell["inputs"]:
            lines.append('      clear : "!RESET_B";')
        lines.append("    }")
    if kind == "latch":
        # As lctime reads it; made Liberty's in the end (see `finish`).
        lines += ["    latch (IQ, IQN) {", '      clocked_on : "GATE";', '      next_state : "D";', "    }"]
    lines += [
        "    pg_pin (VDD) {", '      pg_type : "primary_power";', '      voltage_name : "VDD";', "    }",
        "    pg_pin (VSS) {", '      pg_type : "primary_ground";', '      voltage_name : "VSS";', "    }",
    ]
    for pin in cell["inputs"]:
        lines += [f"    pin ({pin}) {{", "      direction : input;"]
        if pin in ("CLK", "GATE") and kind in ("flop", "latch"):
            lines.append('      clock : "true";')
        if kind == "physical":
            lines.append("      capacitance : 0;")
        lines += ['      related_power_pin : "VDD";', '      related_ground_pin : "VSS";', "    }"]
    if kind in ("flop", "latch"):
        outs = {"Q": "IQ"}
    elif kind == "comb":
        outs = functions(name, cell)
    else:
        outs = {}
    for pin, function in outs.items():
        lines += [
            f"    pin ({pin}) {{", "      direction : output;", f'      function : "{function}";',
            f"      max_capacitance : {LOADS[-1]:g};", '      related_power_pin : "VDD";', '      related_ground_pin : "VSS";', "    }",
        ]
    lines.append("  }")
    return "\n".join(lines)


def template(corner, cells):
    c = R.CORNERS[corner]
    name = library_name(corner)
    # The corner by its library's name: tt_0p80v_25c.
    conditions = name.split("__", 1)[1]
    area = areas()
    head = f"""library ({name}) {{
  delay_model : table_lookup;
  technology (cmos);
  revision : 1.0;
  comment : "ptm22, a synthetic 22 nm process: not manufacturable. Made by tools/liberty.py with lctime.";
  time_unit : "1ns";
  voltage_unit : "1V";
  current_unit : "1mA";
  pulling_resistance_unit : "1kohm";
  leakage_power_unit : "1nW";
  capacitive_load_unit (1, pf);

  operating_conditions ({conditions}) {{
    process : 1;
    voltage : {c['vdd']:g};
    temperature : {c['temp']};
    tree_type : balanced_tree;
  }}
  default_operating_conditions : {conditions};
  nom_process : 1;
  nom_voltage : {c['vdd']:g};
  nom_temperature : {c['temp']};
  voltage_map (VDD, {c['vdd']:g});
  voltage_map (VSS, 0);

  input_threshold_pct_rise : 50;
  input_threshold_pct_fall : 50;
  output_threshold_pct_rise : 50;
  output_threshold_pct_fall : 50;
  slew_lower_threshold_pct_rise : {LOW * 100:g};
  slew_lower_threshold_pct_fall : {LOW * 100:g};
  slew_upper_threshold_pct_rise : {HIGH * 100:g};
  slew_upper_threshold_pct_fall : {HIGH * 100:g};
  slew_derate_from_library : 1;

  default_cell_leakage_power : 0;
  default_fanout_load : 1;
  default_inout_pin_cap : 0;
  default_input_pin_cap : 0;
  default_output_pin_cap : 0;
  default_max_transition : {SLEWS[-1]:g};
  in_place_swap_mode : match_footprint;

  lu_table_template (delay_template_7x7) {{
    variable_1 : total_output_net_capacitance;
    variable_2 : input_net_transition;
    index_1 ("{numbers(LOADS)}");
    index_2 ("{numbers(SLEWS)}");
  }}
  lu_table_template (constraint_template_3x7) {{
    variable_1 : related_pin_transition;
    variable_2 : constrained_pin_transition;
    index_1 ("{numbers(CLOCK_SLEWS)}");
    index_2 ("{numbers(SLEWS)}");
  }}
  power_lut_template (energy_template_7x7) {{
    variable_1 : total_output_net_capacitance;
    variable_2 : input_transition_time;
    index_1 ("{numbers(LOADS)}");
    index_2 ("{numbers(SLEWS)}");
  }}
"""
    body = "\n".join(cell_text(n, cell, area[n]) for n, cell in cells.items())
    path = BUILD / corner / "template.lib"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(head + "\n" + body + "\n}\n")
    return path


def characterize(corner, name, cell, base):
    """lctime on one cell: its Liberty, or why not."""
    work = BUILD / corner / "work" / name
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    out = BUILD / corner / "cells" / f"{name}.lib"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)
    command = [
        sys.executable, str(ROOT / "tools/lctime_run.py"), "--liberty", str(base), "--cell", name, "--spice", str(NETLIST),
        "--library", f"{MODELS} {corner}",
        "--output-loads", numbers(LOADS), "--slew-times", numbers(s * RAMP for s in SLEWS),
        "--time-step", f"{TIME_STEP:g}", "--workingdir", str(work), "--output", str(out),
    ]
    if cell["kind"] in ("flop", "latch"):
        command += ["--related-pin-transition", numbers(s * RAMP for s in CLOCK_SLEWS)]
    start = time.time()
    done = subprocess.run(command, capture_output=True, text=True)
    (work / "lctime.log").write_text(done.stdout + done.stderr)
    seconds = round(time.time() - start)
    if done.returncode or not out.exists():
        said = [line for line in (done.stdout + done.stderr).splitlines() if "ERROR" in line or "Error" in line or "assert" in line.lower()]
        return name, False, seconds, (said or (done.stdout + done.stderr).strip().splitlines()[-1:] or ["no output"])[-1][:160]
    return name, True, seconds, ""


def finish(text):
    """The merged library as Liberty says it: a latch's group; and the
    slews lctime was given (over 0.6, see RAMP) as the slews they are."""
    def latch(match):
        group = match.group(0)
        return group.replace("clocked_on", "enable").replace("next_state", "data_in")

    text = re.sub(r"latch \(IQ, ?IQN\) \{[^}]*\}", latch, text)

    # A flip-flop's setup and hold tables name templates lctime writes
    # into a cell's own library, which the merge leaves out; the template's
    # constraint_template_3x7 has the same variables and size.
    text = re.sub(r"\b(?:setup|hold)_template_3x7\b", "constraint_template_3x7", text)

    # Clock to Q is an edge's arc, not a combinational one through the
    # clock pin: lctime writes it with no timing_type.
    text = re.sub(
        r'(related_pin : "CLK";\n)(\s*)timing_sense : non_unate;',
        r"\1\2timing_type : rising_edge;",
        text,
    )

    # Yosys (dfflibmap) maps a flip-flop only if its group's pins and its
    # output's function are plain names, as "!RESET_B" and "IQ": lctime
    # writes them in parentheses.
    text = re.sub(
        r'((?:clocked_on|next_state|clear|preset|enable|data_in) : )"\((!?\w+)\)"',
        r'\1"\2"',
        text,
    )
    text = re.sub(r'(function : )"\((IQ\w*)\)"', r'\1"\2"', text)

    # libertymerge writes a group's attributes before its groups: the
    # default operating conditions go back after the conditions they name.
    default = re.search(r"\n *default_operating_conditions : [^;]+;", text)
    if default:
        text = text.replace(default.group(0), "", 1)
        group = re.search(r"\n *operating_conditions \([^)]*\) \{[^}]*\}", text)
        text = text[: group.end()] + default.group(0) + text[group.end():]

    def index(match):
        values = [float(v) for v in match.group(2).split(",")]
        for real in (SLEWS, CLOCK_SLEWS):
            given = [s * RAMP for s in real]
            if len(values) == len(given) and all(abs(v - g) <= 1e-6 + 1e-4 * g for v, g in zip(values, given)):
                return f'{match.group(1)}"{", ".join(f"{s:f}" for s in real)}"'
        return match.group(0)

    return re.sub(r'(index_\d \(\s*\\?\s*)"([^"]+)"', index, text)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("cells", nargs="*")
    parser.add_argument("--corners", default="tt,ss,ff")
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    parser.add_argument("--merge-only", action="store_true", help="time nothing: the library again from the cells timed before")
    args = parser.parse_args()
    if args.merge_only:
        args.cells = ["-"]  # none timed; none of those kept thrown away
    table = json.loads((ROOT / f"libs.ref/{LIB}/cells.json").read_text())
    # The clock gate: lctime does not do one.
    cells = {n: c for n, c in table.items() if c["kind"] != "clockgate"}
    timed = [n for n, c in cells.items() if c["kind"] in ("comb", "flop", "latch") and c["inputs"]]
    if args.cells:
        timed = [n for n in timed if n.split("__", 1)[1] in args.cells or n in args.cells]
    bad = 0
    for corner in args.corners.split(","):
        base = template(corner, cells)
        kept = BUILD / corner / "cells"
        # All of them timed again: none kept from before. Some: the others
        # as they were timed last.
        if not args.cells:
            shutil.rmtree(kept, ignore_errors=True)
        with ThreadPoolExecutor(args.jobs) as pool:
            results = list(pool.map(lambda n: characterize(corner, n, cells[n], base), timed))
        for name, ok, seconds, why in results:
            print(f"{corner} {name:28} {'ok' if ok else 'FAILED':6} {seconds:5d}s  {why}", flush=True)
            bad += not ok
        made = sorted(str(path) for path in kept.glob("*.lib"))
        merged = BUILD / corner / "merged.lib"
        merged.unlink(missing_ok=True)
        subprocess.run(["libertymerge", "-b", str(base), "-o", str(merged), "-u", *made], check=True, capture_output=True)
        OUT.mkdir(parents=True, exist_ok=True)
        final = OUT / f"{library_name(corner)}.lib"
        final.write_text(finish(merged.read_text()))
        every = [n for n, c in cells.items() if c["kind"] in ("comb", "flop", "latch") and c["inputs"]]
        print(f"{corner}: {len(made)} of {len(every)} cells timed -> {final.relative_to(ROOT)}", flush=True)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
