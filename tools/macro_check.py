"""What the macros' view checks share (check_otp_views.py, check_reram_views.py):
running a tool, the blackbox parsed by Icarus, a wrapper synthesized by Yosys
against the Liberty and timed by OpenSTA in each corner, and the LEF read by
KLayout and compared with the blackbox's pins and the GDS. The wrapper, wrap.v,
is written by the caller into the test folder; its instance is `m`."""

import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rules as R  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TLEF = ROOT / "libs.ref/ptm22_sc/techlef/ptm22_sc__nom.tlef"
SC = ROOT / "libs.ref/ptm22_sc/lib"
TAGS = {"tt": "tt_0p80v_25c", "ss": "ss_0p72v_100c", "ff": "ff_0p88v_m40c"}


def run(cmd, cwd):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def blackbox_parses(path, t):
    code, out = run(["iverilog", "-o", "bb.vvp", str(path)], t)
    print(f"Icarus blackbox: {'parses' if code == 0 else 'FAILED: ' + out[-300:]}")
    return code == 0


def synthesize_and_time(name, t, lib_dir, outputs, inputs, period):
    """Yosys keeps the macro as a cell in wrap.v's synthesis against the tt Liberty; OpenSTA
    reads each corner's Liberty without a warning and times CLK to the outputs and the inputs'
    setup and hold through the macro. Returns how many steps failed."""
    bad = 0
    for corner, tag in TAGS.items():
        lib = lib_dir / "lib" / f"{name}__{tag}.lib"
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
            kept = re.search(rf"\s1\s+{name}\b|{name}\s+1\b", out) is not None
            ok = code == 0 and kept
            bad += not ok
            print(f"Yosys: {'the macro kept as a cell, the wrapper mapped to the standard cells' if ok else 'FAILED: ' + out[-600:]}")
        reports = "".join(f"report_checks -path_delay max -through [get_pins m/{p}*] -format full -digits 3\n" for p in outputs)
        reports += "".join(f"report_checks -path_delay {d} -to [get_pins m/{p}*] -format full -digits 3\n" for p in inputs for d in ("max", "min"))
        (t / f"sta_{corner}.tcl").write_text(f"""read_liberty {sc}
read_liberty {lib}
read_verilog wrap_syn.v
link_design wrap
create_clock -name clk -period {period} [get_ports CLK]
set_input_delay 0.3 -clock clk [delete_from_list [all_inputs] [get_ports CLK]]
set_output_delay 0.2 -clock clk [all_outputs]
{reports}report_check_types -min_pulse_width -min_period -verbose
""")
        code, out = run(["sta", "-no_splash", "-exit", f"sta_{corner}.tcl"], t)
        (t / f"sta_{corner}.log").write_text(out)
        arcs = all(re.search(rf"m/{p}(\[\d+\])? \({name}\)", out) for p in outputs + inputs)
        ok = code == 0 and arcs and "Error" not in out and "Warning" not in out
        bad += not ok
        slack = re.findall(r"([-0-9.]+)\s+slack \((MET|VIOLATED)\)", out)
        worst = min((float(s) for s, _ in slack), default=None)
        print(f"OpenSTA {corner}: {'outputs and setup/hold checks timed through the macro; worst slack ' + str(worst) + ' ns of ' + str(len(slack)) if ok else 'FAILED: ' + out[-800:]}")
    return bad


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


def blackbox_pins(path):
    """Every bit of every port of the blackbox, as the LEF names them (ADDR[0] ...), the
    power pins under USE_POWER_PINS included."""
    text = path.read_text()
    pins = []
    for m in re.finditer(r"^\s*(input|output|inout)\s+(?:reg\s+)?(?:\[(\d+):(\d+)\]\s+)?(\w+)", text, re.M):
        hi, lo, name = m.group(2), m.group(3), m.group(4)
        pins += [f"{name}[{i}]" for i in range(int(lo), int(hi) + 1)] if hi else [name]
    return pins


def physical(name, lib_dir, blackbox, pin_layers):
    """KLayout reads the LEF with the tech LEF; the blackbox's pins are the LEF's; the GDS has
    the LEF's size, origin at the lower left, every LEF pin shape on the pin datatype with a
    label. Returns how many steps failed."""
    import klayout.db as db
    bad = 0
    lef = lib_dir / "lef" / f"{name}.lef"
    ly = db.Layout()
    opt = db.LoadLayoutOptions()
    cfg = opt.lefdef_config
    cfg.lef_files = [str(TLEF)]
    opt.lefdef_config = cfg
    try:
        ly.read(str(lef), opt)
        cell = ly.cell(name)
        ok = cell is not None
        size = cell.bbox() if ok else None
    except Exception as e:  # noqa: BLE001
        ok, size = False, e
    bad += not ok
    print(f"KLayout LEF: {'read, macro ' + str(size) if ok else 'FAILED: ' + str(size)}")

    mine = lef_pins(lef, name)
    bb = blackbox_pins(blackbox)
    missing = [p for p in bb if p not in mine]
    extra = [p for p in mine if p not in bb]
    ok = not missing and not extra
    bad += not ok
    print(f"Pins: {str(len(bb)) + ' blackbox pins, each in the LEF, and no others' if ok else 'FAILED: missing ' + str(missing[:8]) + ', extra ' + str(extra[:8])}")

    g = db.Layout()
    g.read(str(lib_dir / "gds" / f"{name}.gds"))
    top = g.cell(name)
    box = top.bbox()
    size_txt = re.search(r"SIZE ([\d.]+) BY ([\d.]+)", lef.read_text()).groups()
    ok = (box.left, box.bottom) == (0, 0) and (box.width() / 1000, box.height() / 1000) == tuple(float(v) for v in size_txt)
    labels = {}
    for layer_name in pin_layers:
        num = R.METAL_GDS[layer_name]
        for s in top.shapes(g.layer(num, R.LABEL)).each():
            if s.is_text():
                labels.setdefault(s.text.string, []).append(s.text.trans.disp)
        boxes = {(s.box.left, s.box.bottom, s.box.right, s.box.top) for s in top.shapes(g.layer(num, R.PIN)).each() if s.is_box()}
        for p, rects in mine.items():
            for lay, *r in rects:
                if lay == layer_name and tuple(round(v * 1000) for v in r) not in boxes:
                    ok = False
                    print(f"  {p}: {lay} {r} not on the GDS pin layer")
    unlabelled = [p for p in mine if p not in labels]
    ok = ok and not unlabelled
    bad += not ok
    print(f"GDS: {'origin at the lower left, the LEF size, every pin shape and label there' if ok else 'FAILED: box ' + str(box) + ', unlabelled ' + str(unlabelled[:8])}")
    return bad
