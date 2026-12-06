# ptm22: a synthetic 22 nm PDK

A process that no fab makes, for learning, comparing designs and testing open-source tools.
**It cannot be manufactured.** The transistors are PTM's 22 nm high-performance models.
Everything else is made here from one file of rules: layers, design rules, stack, tech LEF,
DRC and LVS decks, a standard-cell library and its timing in three corners.

Its 7 nm sibling, [7nm-pdk](https://github.com/greenpdx/7nm-pdk), has the same 54 cells on a
gate-all-around nanosheet process built from the physics up: FO4 3.1 ps against 7.4 ps here.

## The process in brief

The full tables are in [RULES.md](RULES.md).

- **Gate:** 22 nm drawn. Contacted gate pitch 128 nm.
- **Supply:** 0.8 V nominal.
- **Corners:**
  - tt: 0.8 V at 25 °C, the models as published.
  - ss: 0.72 V at 125 °C.
  - ff: 0.88 V at −40 °C.
- **Corners are derived, not published:** vth0 is moved by ±30 mV and mobility by ±10 %.
- **Metals:**
  - M1–M3: pitch 64, width 32.
  - M4–M6: pitch 128.
  - M7–M8: pitch 720, thick, for power.
- **Directions:** M1 horizontal, alternating upwards.
- **Cells:** 11 tracks, 704 nm tall, on a 64 nm site. VDD and VSS run on M1 along the top
  and bottom.
- **Device widths:** NMOS 90 nm, PMOS 135 nm. A stack of n in series is n times as wide.

## The cells (ptm22_sc)

| Kind | Cells |
| --- | --- |
| Inverters, buffers | inv 1/2/4/8, buf 1/2/4/8, clkbuf 1/4 |
| One stage | nand2 1/2, nand3, nand4, nor2 1/2, nor3, nor4, aoi21, aoi22, aoi211, aoi221, aoi222, oai21, oai22, oai211 |
| Two stages | and2 1/2, and3, and4, or2 1/2, or3, or4, xor2, xnor2, mux2, mux4 |
| Arithmetic | ha (half adder), fa (mirror full adder) |
| Sequential | dlxtp (latch), dfxtp (flip-flop), dfrtp (flip-flop with RESET_B), dlclkp (clock gate) |
| Ties | tiehi, tielo |
| Physical | tapvpwrvgnd, fill 1/2/4/8, decap 4/8, diode |

Names follow sky130's, so that tools' settings read the same: `ptm22_sc__<cell>_<drive>`.

## Getting the transistor models

The PTM model cards are not in this repository: PTM publishes them without terms for
redistribution. Get them from the Predictive Technology Model site,
https://mec.umn.edu/ptm (formerly ptm.asu.edu): the 22 nm high-performance (Metal Gate /
High-K / Strained-Si) and low-power cards. Save them as:

```
models/22nm_hp.pm
models/22nm_lp.pm
```

Then build the corner file every tool reads, `libs.tech/ngspice/ptm22.lib`:

```
python3 tools/make.py
```

## What is here

| Path | What | Made by |
| --- | --- | --- |
| `tools/rules.py` | **The rules: the one place to change them.** Geometry, layers, GDS numbers, stack, colours, corners | hand |
| `RULES.md` | the rules as tables | `make.py` |
| `libs.tech/ngspice/ptm22.lib` | the models in corners, `.lib tt`, `ss`, `ff`; devices `ptm22_nfet`, `ptm22_pfet` (not in the repository: see above) | `make.py` |
| `libs.ref/ptm22_sc/techlef/ptm22_sc__nom.tlef` | tech LEF: the site, 8 metals and their vias, R and C | `make.py` |
| `libs.tech/klayout/ptm22.lyp` | KLayout's layer properties | `make.py` |
| `libs.tech/klayout/ptm22.map` | LEF/DEF layers to GDS, for stream-out | `make.py` |
| `libs.tech/klayout/ptm22.drc`, `ptm22.lvs` | KLayout DRC and LVS decks | `make.py` |
| `libs.tech/creda/ptm22.stack` | a 3D layer stack for viewers | `make.py` |
| `libs.ref/ptm22_sc/spice/ptm22_sc.spice` | the 54 cells as transistor netlists | `cells.py` |
| `libs.ref/ptm22_sc/cells.json` | each cell's pins, kind and function | `cells.py` |
| `libs.ref/ptm22_sc/gds/ptm22_sc.gds`, `lef/ptm22_sc.lef` | the cells' layouts and LEF abstracts | `layout_cells.py`, `draw_physical.py`, `collect_layouts.py` |
| `libs.ref/ptm22_sc/lib/ptm22_sc__<corner>.lib` | Liberty timing and power: `tt_0p80v_25c`, `ss_0p72v_125c`, `ff_0p88v_m40c` | `liberty.py` |
| `models/inv_fo4.sp` | an FO4 inverter chain, to try the models | hand |

To make the rule-derived files again after changing `rules.py` or `cells.py`:

```
python3 tools/make.py && python3 tools/cells.py
```

`make.py` first checks that the rules hold together, and writes nothing if they don't:
- widths and spacings add up to pitches;
- wires and via pads sit on the grid;
- pads fit their wires' pitch;
- the cell is a whole number of tracks.

## The tools it needs

- **ngspice** for the models and the cell checks.
- **KLayout**, with its Python module, for DRC, LVS and the physical cells.
- **librecell** (`lclayout` and `lctime`) for the layouts and the timing.
- **OpenSTA** and **Yosys** for the timing check.

Every command below is run from the top of this repository.

## Making the library

| Command | Makes |
| --- | --- |
| `python3 tools/layout_cells.py` | each logic cell laid out by lclayout, kept only DRC and LVS clean (`build/layout/`) |
| `python3 tools/draw_physical.py` | the well tap, fills, decaps and antenna diode, drawn from the rules |
| `python3 tools/collect_layouts.py` | the layouts gathered into `ptm22_sc.gds` and `ptm22_sc.lef` |
| `python3 tools/liberty.py [--corners tt,ss,ff] [--jobs N]` | each cell timed by lctime in each corner, merged into one Liberty file per corner |

`tools/lctime_run.py` runs lctime with two repairs:
- every simulation runs at the library's temperature, which lctime otherwise applies only to
  flip-flops;
- the flip-flops' clock-to-output window is long enough for the slow corner.

## Checks

| Command | Checks |
| --- | --- |
| `python3 tools/check_cells.py tt` (and `ss`, `ff`) | every logic cell against its function, in ngspice. Combinational cells at every input; the latch, the flip-flops and the clock gate through sequences that open, hold, clock and reset them |
| `klayout -b -r tools/check_klayout.py` | KLayout reads the layer properties and the tech LEF |
| `python3 tools/check_drc.py` | the DRC deck on each cell's layout |
| `python3 tools/check_lvs.py` | each cell's layout against its netlist |
| `python3 tools/check_fo4.py` | an inverter's FO4 delay from the Liberty against ngspice, in each corner |
| `python3 tools/check_sta.py` | OpenSTA reads each corner's Liberty without a warning, and times a small design Yosys maps onto it |

## Not yet

- **Timing of the latch:** lctime does not characterize latches. It is in the Liberty with its
  function but without timing tables.
- **The clock gate (dlclkp)** is not in the Liberty: lctime does not characterize one.
- **Reset timing of dfrtp:** RESET_B to Q, and recovery and removal, are not characterized.
- **FO4 check in ss and ff:** `check_fo4.py` passes in tt (−3 %) but is just outside its 15 %
  limit in ss (−15 %) and ff (+17 %). A single point of the inverter's tables matches ngspice
  to 0.01 ps in every corner, so the tables look right; the gap is thought to come from the
  check itself, which compares a real inverter chain's waveform with tables made from linear
  input ramps. Not yet proven.
- **A LibreLane PDK configuration.**

## License

Apache License 2.0: see [LICENSE](LICENSE). The PTM model cards are not part of this
repository and are not covered by it.

## Sources

Predictive Technology Model, https://mec.umn.edu/ptm (formerly ptm.asu.edu):
- Y. Cao, *Predictive Technology Model for Robust Nanoelectronic Design*, Springer, 2011.
- W. Zhao, Y. Cao, "New generation of predictive technology model for sub-45nm early design
  exploration," IEEE Trans. Electron Devices 53(11), 2006.
