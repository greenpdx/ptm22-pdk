# ptm22: a synthetic 22 nm PDK

A process that no fab makes, for learning, comparing designs and testing open-source tools.
**It cannot be manufactured.** The transistors are PTM's 22 nm high-performance models.
Everything else is made here from one file of rules: layers, design rules, stack, tech LEF,
DRC and LVS decks, a standard-cell library and its timing in three corners, and a generator
of SRAM macros.

Its 7 nm sibling, [7nm-pdk](https://github.com/greenpdx/7nm-pdk), has the same 54 cells on a
gate-all-around nanosheet process built from the physics up: FO4 3.1 ps against 7.4 ps here.

## The process in brief

The full tables are in [RULES.md](RULES.md).

- **Gate:** 22 nm drawn. Contacted gate pitch 128 nm.
- **Supply:** 0.8 V nominal.
- **Corners:**
  - tt: 0.8 V at 25 °C, the models as published.
  - ss: 0.72 V at 100 °C.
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

## The memories (ptm22_sram)

Two SRAM macros, each made by a generator written here: drawn from the rules, DRC and LVS
clean, simulated from their extracted layouts, and delivered with the views a design flow
reads (GDS, LEF, a Verilog model and blackbox, Liberty in the three corners).

| | `ptm22_sram_1rw_256x32` | `ptm22_sram_1rw1r_512x32` |
| --- | --- | --- |
| Ports | one, read or write | one read or write with a byte write mask, one read only, on one clock |
| Bit cell | 6T, 850 x 256 nm | 10T, 1398 x 256 nm |
| Size | 117.7 x 30.6 um | 199.3 x 62.2 um |
| Clock to output, tt | 0.42 ns | 0.50 ns, 0.55 ns on the read port |
| Clock to output, ss | 1.28 ns | 1.66 ns, 2.04 ns |
| Clock to output, ff | 0.21 ns | 0.23 ns, 0.22 ns |
| Cycle, tt | 0.59 ns | 0.84 ns |
| Leakage, tt | 14.5 uW | 35 uW |

- **Read data in the same cycle.** An access starts on the clock's rising edge and times
  itself from a replica column. The output is valid before the next edge, with no second
  clock, and holds until the next read.
- **Two ports at once.** In the two-port macro both ports work in the same cycle, on
  different words or on the same one. Only a read by the second port of the word the first
  is writing in that cycle is undefined.
- **Two supplies.** The cells and word lines use the low-power transistors on VDDA (0.95 V),
  which keeps the array's leakage low. The logic is on VDD (0.8 V). No level shifter is
  needed between them.
- **Power pins** are M5 lines across the macro. The macros use M1 to M5.
- **Signal pins on the routing tracks.** Control pins are on M2 and data pins on M4, each
  centred on a track, so a router reaches them without leaving its grid.
- **Checked beyond DRC and LVS.** Reads pass with three sigma of transistor mismatch, each
  LVS is shown to reject wrong schematics, and the power grid's IR drop is solved with the
  currents the simulation draws.

The macros' views are in `libs.ref/ptm22_sram/`. The commands in
[Making the memories](#making-the-memories) make them again.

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
| `libs.tech/klayout/ptm22.lyt` | KLayout's technology, for LibreLane's stream-out | `make.py` |
| `libs.tech/magic/ptm22.tech`, `.magicrc`, `.tcl` | Magic's tech file and setup: stream-out, a design's LEF, extraction for LVS | `make.py` |
| `libs.tech/netgen/ptm22_setup.tcl` | Netgen's setup, for a design's LVS | `make.py` |
| `libs.tech/librelane/` | LibreLane's PDK config, the cell library's config and tracks, `meta.json`, the flow's steps this PDK leaves out, and `defaults.json`, design settings sized for these cells (the hold margin, the clock tree's sink groups) | `make.py` |
| `libs.tech/openrcx/ptm22.rules` | OpenRCX's rules: capacitance of each metal over, under and between the others, for a routed design's extraction and final timing; `stack.json`, the metals they are made from | `make.py`, `rcx_reference.py`, OpenRCX |
| `libs.tech/creda/ptm22.stack` | a 3D layer stack for viewers | `make.py` |
| `libs.ref/ptm22_sc/spice/ptm22_sc.spice` | the 54 cells as transistor netlists | `cells.py` |
| `libs.ref/ptm22_sc/cells.json` | each cell's pins, kind and function | `cells.py` |
| `libs.ref/ptm22_sc/gds/ptm22_sc.gds`, `lef/ptm22_sc.lef` | the cells' layouts and LEF abstracts | `layout_cells.py`, `draw_physical.py`, `collect_layouts.py` |
| `libs.ref/ptm22_sc/lib/ptm22_sc__<corner>.lib` | Liberty timing and power: `tt_0p80v_25c`, `ss_0p72v_100c`, `ff_0p88v_m40c` | `liberty.py` |
| `libs.ref/ptm22_sram/gds`, `lef`, `verilog`, `lib` | the two SRAM macros: layout, LEF abstract, Verilog model and blackbox, Liberty in the three corners | the `sram_*.py` tools, copied from `build/sram/macro/` |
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

- **ngspice** for the models, the cell checks and the memories.
- **KLayout**, with its Python module, for DRC, LVS and the physical cells.
- **librecell** (`lclayout` and `lctime`) for the layouts and the timing.
- **OpenSTA** and **Yosys** for the timing check.
- **Icarus Verilog** for the memories' model check.

Every command below is run from the top of this repository.

## Making the library

| Command | Makes |
| --- | --- |
| `python3 tools/layout_cells.py` | each logic cell laid out by lclayout, kept only DRC and LVS clean and with every pin where a router can reach it (`build/layout/`) |
| `python3 tools/draw_physical.py` | the well tap, fills, decaps and antenna diode, drawn from the rules |
| `python3 tools/collect_layouts.py` | the layouts gathered into `ptm22_sc.gds` and `ptm22_sc.lef` |
| `python3 tools/liberty.py [--corners tt,ss,ff] [--jobs N]` | each cell timed by lctime in each corner, merged into one Liberty file per corner |

lclayout may run a cell's own M2 across its input pins, where a router's via would land.
`layout_cells.py` keeps such a layout out: four cells are laid out with M2 running up and
down only, and two start from the seed that left their pins clear.

`tools/lctime_run.py` runs lctime with two repairs:
- every simulation runs at the library's temperature, which lctime otherwise applies only to
  flip-flops;
- the flip-flops' clock-to-output window is long enough for the slow corner.

## Making the memories

The cells need the low-power model card (see above). Each step reads what the one before
wrote under `build/sram/`. The simulations run many ngspice jobs at once.

| Command | Makes |
| --- | --- |
| `python3 tools/sram_bitcell.py check` | the bit cells' margins in every corner: read stability, write margin, mismatch |
| `python3 tools/sram_layout.py` | the bit cells drawn and checked: DRC alone and in an array, LVS |

The one-port macro (64 rows of 128 cells, four columns to a bit):

| Command | Makes |
| --- | --- |
| `python3 tools/sram_periph_layout.py bank 64 128` | the layout: array, row drivers, column circuits, control and power grid; DRC, LVS and three wrong schematics that LVS must reject |
| `python3 tools/sram_pex.py` | each wire's capacitance and resistance from the layout |
| `python3 tools/sram_bank_ctl.py 64 128 3 --pex tt` (and `ss`, `ff`) | a read, a write and the enable simulated on the extracted macro |
| `python3 tools/sram_char.py tt` (and `ss`, `ff`) | setup, hold, clock to output, pin capacitance, leakage and energy for Liberty |
| `python3 tools/sram_ir.py` | IR drop on VDD, VDDA and VSS |
| `python3 tools/sram_views.py` | GDS, LEF, Verilog and Liberty in `build/sram/macro/` |
| `python3 tools/check_sram_views.py` | the views read by Icarus Verilog, Yosys, OpenSTA and KLayout |

The two-port macro (128 rows of 128 cells):

| Command | Makes |
| --- | --- |
| `python3 tools/sram_dual.py` | the layout, DRC, LVS and three wrong schematics (`--once` leaves those out; a full LVS takes most of an hour) |
| `python3 tools/sram_dual_pex.py` | each wire's capacitance and resistance |
| `python3 tools/sram_dual_ctl.py --pex` | fifteen cases in each corner: each port's reads and writes, both ports in one cycle, a masked write, reads with three sigma of mismatch |
| `python3 tools/sram_dual_char.py tt` (and `ss`, `ff`) | the tables for Liberty |
| `python3 tools/sram_dual_ir.py` | IR drop with both ports working |
| `python3 tools/sram_dual_views.py` | the views in `build/sram/macro/` |
| `python3 tools/check_sram_dual_views.py` | the views read by the same four tools |

Both generators take the rows and cells per row as arguments. Only the sizes above have
been taken through every step.

### OpenRCX's rules

OpenRCX makes its rules from wire patterns it draws itself and a SPEF saying what each
pattern's wires have. Here that SPEF comes from a 2D field solver (`tools/rcx_reference.py`),
on the metals in `libs.tech/openrcx/stack.json`:

```
openroad -exit tools/rcx/patterns.tcl
python3 tools/rcx_reference.py libs.tech/openrcx/stack.json build/rcx/patterns.def build/rcx/reference.spef
openroad -exit tools/rcx/rules.tcl
```

## Checks

| Command | Checks |
| --- | --- |
| `python3 tools/check_cells.py tt` (and `ss`, `ff`) | every logic cell against its function, in ngspice. Combinational cells at every input; the latch, the flip-flops and the clock gate through sequences that open, hold, clock and reset them |
| `klayout -b -r tools/check_klayout.py` | KLayout reads the layer properties and the tech LEF |
| `python3 tools/check_drc.py` | the DRC deck on each cell's layout |
| `python3 tools/check_lvs.py` | each cell's layout against its netlist |
| `python3 tools/check_access.py` | every pin of every cell has a place for a router's via or wire, clear of the cell's own wires |
| `python3 tools/check_routing.py`, `sh build/routing/all.sh`, then `python3 tools/check_routing.py --read` | OpenROAD finds a way in to every pin of every logic cell and routes four copies of it clean |
| `python3 tools/check_fo4.py` | an inverter's FO4 delay from the Liberty against ngspice, in each corner |
| `python3 tools/check_sta.py` | OpenSTA reads each corner's Liberty without a warning, and times a small design Yosys maps onto it |
| `openroad -exit tools/rcx/check.tcl`, then `python3 tools/check_rcx.py` | OpenRCX extracts its own calibration patterns with the rules within 5 % of the field solver |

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
- **The two-port memory's read port** is at 0.55 ns from clock to output in tt, where 0.5 ns
  was the aim. A faster setting of its replica fails the mismatch check in ff.
- **The memories' extraction** is this repository's own (plates, a fringe term and each
  wire's longest run), not a field solver's, and the IR drop's peak has no decoupling in it.
- **Memory sizes:** one size of each macro is verified. There is no compiler for other
  word counts or widths yet.
- **Extraction corners:** one set of OpenRCX rules (nominal wires) serves every timing corner.
- **Crossing layers as plates:** the rules take the layer over or under a wire as a solid plate, so
  capacitance to crossing wires is an upper bound. A wire beside one of another layer (OpenRCX's
  diagonal patterns) and a lone wire come out up to half low in OpenRCX's own check.

## License

Apache License 2.0: see [LICENSE](LICENSE). The PTM model cards are not part of this
repository and are not covered by it.

## Sources

Predictive Technology Model, https://mec.umn.edu/ptm (formerly ptm.asu.edu):
- Y. Cao, *Predictive Technology Model for Robust Nanoelectronic Design*, Springer, 2011.
- W. Zhao, Y. Cao, "New generation of predictive technology model for sub-45nm early design
  exploration," IEEE Trans. Electron Devices 53(11), 2006.
