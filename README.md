# ptm22: a synthetic 22 nm PDK

A process that no fab makes, for learning, comparing designs and testing open-source tools.
**It cannot be manufactured.** The transistors are PTM's 22 nm high-performance models.
Everything else is made here from one file of rules: layers, design rules, stack, tech LEF,
DRC and LVS decks, a standard-cell library and its timing in three corners, and a generator
of SRAM macros.

Its 7 nm sibling, [7nm-pdk](https://github.com/greenpdx/7nm-pdk), has the same cells (54 of the 56) on a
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
| Inverters, buffers | inv 1/2/4/8, buf 1/2/4/8, clkbuf 1/4/8, dly (a hold-repair delay of 123 ps at tt) |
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

## The macros (ptm22_macros)

Three non-volatile macros for a chip's identity, keys, trim and settings. None has a layout:
they are abstracts (LEF, a GDS of the outline and pins, a Verilog model and blackbox,
Liberty in the three corners) whose circuits ngspice has checked around an assumed storage
element, with their sizes taken from their devices' area. Where the circuit sees more than
VDD it is built from PTM's 22 nm low-power device drawn 150 nm, the stand-in for a 1.8 V
device. A tool each: `tools/efuse.py`, `tools/otp.py`, `tools/reram.py`.

| | `ptm22_efuse_128` | `ptm22_otp_1024` | `ptm22_reram_1024x32` / `_2048x32` |
| --- | --- | --- | --- |
| What | 128 bits blown once, one at a time, with 1.8 V | 32 words of 32 antifuse bits, programmed one bit at a time with 3.3 V | 1024 (or 2048) words of 32 bits, written word by word and read on 1.8 V |
| Element | a polysilicon fuse, 100 ohm intact, 10 kohm or more blown | a thin-oxide capacitor, breaking down at 2.2 V to 10 kohm | a resistive element, 10 kohm set, 300 kohm reset, switching at 0.80 V (SET) and 1.35 V (RESET) |
| Size | 160.3 x 160.5 um | 310.3 x 310.5 um | 315.3 x 315.4 um (2048: 437.0 x 436.5) |
| Pins | CLK, ADDR[6:0], SENSE, PROG, BIT; VQPS, VDD, VSS | CLK, ADDR[4:0], BIT[4:0], SENSE, MARGIN, PROG, DATA[31:0]; VQPS, VDD, VSS | CLK, EN, WE, A[9:0], DIN[31:0], DOUT[31:0], RDY; VPP, VDD, VSS |
| Supply for the element | VQPS, 1.8 V while programming, else ground (a signal pin) | VQPS, 3.3 V while programming, else ground (a signal pin) | VPP, 1.8 V, at least 1.764 V to write (a signal pin) |
| Programming, tt | 15.1 mA through the fuse, 2.6 x what blows it; 5 us | 3.3 V on the oxide, 1.5 x its breakdown; 100 us a bit, 0.3 mA once broken down | 0.96 V across a reset element (SET needs 0.80), 1.68 V across a set one (RESET needs 1.35); 200 ns pulses |
| Programming, ss to ff | 7.5 mA (1.3 x) to 19.5 mA (3.4 x) | 2.97 V (1.35 x) to 3.63 V (1.65 x); 0.1 to 0.36 mA | 0.87 to 1.21 V for SET, its compliance 101 to 213 uA; 1.43 to 1.95 V for RESET |
| Reading, tt | the sense amplifier turns over at 1021 ohm, 981 to 1049 with mismatch | at 1.3 Mohm (0.94 to 2.1 with mismatch), 31 kohm with MARGIN | at 51.5 kohm, 47 to 55 with mismatch |
| Reading, ss to ff | 1063 ohm (917 to 1184) to 1007 ohm (994 to 1021) | 1.5 Mohm (1.0 to 3.6) to 0.92 Mohm (0.76 to 3.6) | 51.8 kohm (47 to 56) to 51.1 kohm (47 to 54) |
| Clocks | the bit addressed is read in the cycle after SENSE; PROG held P_BLOW_CLKS edges (200) | the word is read in the cycle after SENSE; PROG held P_PROG_CLKS edges (4012) | a read takes P_RD_CLKS (2), a write P_WR_CLKS (92, 2.3 us); RDY marks the last |
| Clock to output | 3.2 ns (BIT, from SENSE's edge) | 0.07 to 0.18 ns (DATA, registered) | 0.07 to 0.18 ns (DOUT, registered) |

- **eFuse.** The fuse's neck is drawn to blow at 5.8 mA; a 1.8 V program transistor and a
  cascode put 15 mA through it, and nothing on the core side sees more than VDD. The
  reader is a latch over the fuse's bit line and a reference of 1 kohm, decided within one
  clock. With VQPS at ground nothing can blow.
- **OTP.** Every device that sees 3.3 V is a stack of two 1.8 V ones around a rail at
  VQPS / 2, so no device sees more than 1.98 V in the steady states (programming, after
  breakdown, idle); the checks `program`, `shift`, `grounded` say so for each corner.
  While a word is programmed the other 31 bits of the word are inhibited with their bit
  lines at VDD (`disturb`). A read is a current comparison through a clamp against a
  reference cell: 1 Mohm plain, 30 kohm with MARGIN, which tells a weakly programmed cell
  (100 kohm) from a good one. The read decides in 12 ns; the Liberty gives CLK a minimum
  period of 22 ns.
- **ReRAM.** A 1T1R cell: the element from the bit line to one 3 um NMOS select to the
  source line, with the word line swinging 0 to VPP and nothing boosted, so no device can see
  more than the supply. In series with an element, one write polarity leaves the select's
  source at ground (common source, the whole supply as gate drive) and the other at the
  element's node (a follower, gate drive less a body-biased threshold). This macro gives the
  common-source polarity to RESET, which wants current, and the follower to SET, which wants
  its current limited, since a filament must form into a compliance and a follower is one. So
  RESET drives the bit line to VPP and SET the source line, and the macro asks for an element
  that switches at 1.35 V and 0.80 V, each 0.05 V inside what the worst corner delivers. A
  write reads the word, SETs the bits going up and RESETs those going down, reads to verify,
  and repeats up to four times; `write` counts the clocks that takes from the checks'
  switching times and sets P_WR_CLKS. The read clamps the bit line near 0.1 V, so a high
  element sits at 0.19 V at most, and decides against a 50 kohm reference. A stuck cell
  (plusarg `+reram_stuck=<cell>`) keeps its value; the model's `+reram=<file>` loads an image.
  **Writes need VPP at 1.764 V or more** (1.8 V less 2 %, a regulated write rail): at 1.62 V
  the slow corners leave a low element 1.3 V and it would not reset. Reads and every
  device-stress check hold over the supply's whole 1.62 to 1.98 V range.
  Two earlier builds of this macro are worth knowing about, both recorded in the tool's
  docstring. A 2T1R cell with a 20 um PMOS beside the NMOS met a 1.4 V SET in the follower
  polarity, but 32,768 of them made the macro 837.8 um square, 0.70 mm2, as large as the whole
  chip. A charge pump feeding a boosted word line rail then collapsed in the ss corner, where
  its level shifter is slower than the clock driving it. Swapping which operation gets the
  follower removed the need for either.

The storage elements themselves are assumptions: BSIM has no fuse, breakdown or resistive
switching (see [Not yet](#not-yet)). The numbers above are in `build/efuse/efuse.json`,
`build/otp/otp.json` and `build/reram/reram.json`, with the circuits' sizes and every corner;
`tools/otp.py` and `tools/reram.py` say in their docstrings where they departed from the
plan and why. The commands in [Making the macros](#making-the-macros) make the views again.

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
| `libs.ref/ptm22_sc/spice/ptm22_sc.spice` | the 56 cells as transistor netlists | `cells.py` |
| `libs.ref/ptm22_sc/cells.json` | each cell's pins, kind and function | `cells.py` |
| `libs.ref/ptm22_sc/gds/ptm22_sc.gds`, `lef/ptm22_sc.lef` | the cells' layouts and LEF abstracts | `layout_cells.py`, `draw_physical.py`, `collect_layouts.py` |
| `libs.ref/ptm22_sc/lib/ptm22_sc__<corner>.lib` | Liberty timing and power: `tt_0p80v_25c`, `ss_0p72v_100c`, `ff_0p88v_m40c` | `liberty.py` |
| `libs.ref/ptm22_sram/gds`, `lef`, `verilog`, `lib` | the two SRAM macros: layout, LEF abstract, Verilog model and blackbox, Liberty in the three corners | the `sram_*.py` tools, copied from `build/sram/macro/` |
| `libs.ref/ptm22_macros/lef`, `gds`, `verilog`, `lib` | the eFuse, OTP and ReRAM macros: LEF abstract, a GDS of the outline and pins, Verilog model and blackbox, Liberty in the three corners (no layout: see [The macros](#the-macros-ptm22_macros)) | `efuse.py`, `otp.py`, `reram.py` with `macro_views.py` |
| `build/efuse/efuse.json`, `build/otp/otp.json`, `build/reram/reram.json` | every number the macros' checks measured, which their views are made from | the same tools |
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

## Making the macros

Each tool simulates its circuits in ngspice (`EFUSE_JOBS` jobs at once, 16 by default; the
checks of all three macros share it), writes what it measured to `build/<macro>/<macro>.json`, and
refuses to make the views unless every check passed. `SAMPLES` in each tool (`OTP_SAMPLES`,
`RERAM_SAMPLES`) is the Monte Carlo's sense amplifiers.

| Command | Makes |
| --- | --- |
| `python3 tools/efuse.py` | the eFuse's checks: `program`, `sense`, `shift`, `grounded` |
| `python3 tools/efuse.py views` | `ptm22_efuse_128` in `libs.ref/ptm22_macros/` |
| `python3 tools/otp.py` | the OTP's checks: `program`, `shift`, `grounded`, `disturb`, `sense` (any subset as arguments) |
| `python3 tools/otp.py views` | `ptm22_otp_1024` |
| `python3 tools/reram.py` | the ReRAM's checks: `set`, `reset`, `shift`, `disturb`, `sense`, then `write`, which sets P_WR_CLKS from the others; with `RERAM_WORDS=2048` the double macro (same bit lines, twice the columns, an 8:1 mux) |
| `python3 tools/reram.py views` | `ptm22_reram_1024x32` (`RERAM_WORDS=2048`: `ptm22_reram_2048x32`) |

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
| `python3 tools/check_otp_views.py`, `python3 tools/check_reram_views.py` | the OTP's and the ReRAM's views: the model in Icarus Verilog with its plusargs (loaded words, a weak or stuck cell, programming or writing and reading back, the request timing), the blackbox parsed, Yosys keeping the macro as a cell, OpenSTA timing a wrapper with each corner's Liberty, KLayout reading the LEF with the tech LEF, the blackbox's pins all in the LEF, the GDS the LEF's size with every pin shape and label |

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
- **The macros have no layout.** The eFuse, OTP and ReRAM are abstracts: their sizes are their
  devices' area over a fill factor, and nothing was drawn or extracted. The LEF and GDS hold
  the outline, the pins and the obstructions only.
- **The storage elements are not simulated.** BSIM has no fuse, no oxide breakdown and no
  resistive switching. The fuse's blow current, the antifuse's breakdown voltage and the
  ReRAM's SET and RESET points are assumptions written in the tools' docstrings, taken from
  published devices; the circuits around them are what ngspice checks.
- **No thick-oxide device.** PTM's 22 nm low-power card drawn 150 nm stands in for a 1.8 V
  device wherever the macros see 1.8 or 3.3 V. Its 1.4 nm gate oxide tunnels: an inhibited
  OTP cell's node is clamped by it (`tools/otp.py` says what that costs), and a real process's
  thick-oxide devices would replace it. Its drain junction also leaks 4.9 uA/um at tt and
  31.9 uA/um at ff, which is not physical for a 150 nm device: two in series leak exactly as
  much as one, the signature of a junction rather than a channel. So any node these macros
  hold at 1.8 V above an off device draws microamps, which is why a ReRAM row driver draws
  24 to 267 uA while it sits still, and why its level shifter's high output settles a few
  hundred mV under the rail. The figure is reported, not designed around;
  `runlogs/p3/probe_leak.py` measures it.
- **The OTP's stacked drivers** keep every device within 1.98 V in their steady states, but a
  cascode whose gate sits at VQPS / 2 sees up to 2.7 V for a few nanoseconds while the program
  line moves. A real design biases the cascode gates dynamically.
- **No supply rules for the macros' VQPS and VPP.** The rules say nothing about 3.3 V or 1.8 V
  wiring; the macros' supply pins are M5 lines like VDD's. Neither is a power pin in the chip: both
  are signal pins driven from a chip input, VQPS from a pad while programming and grounded
  otherwise, VPP from a regulated 1.8 V rail. They are signals so that the power grid cannot tie
  them to the 0.8 V VDD, which would leave a ReRAM that can never write, and the cost is that the
  timing flow checks them as logic nets: see the next item.
- **The ReRAM's VPP is reported as a slew and capacitance violation.** The macro's VPP pin is 5 pF,
  which no standard cell can drive, and no buffer tree can help because the load is a single sink
  pin and buffering only divides a load across several. The net is therefore left alone
  (`RSZ_DONT_TOUCH_LIST` in `build/chip_32k/mk_config.py`, not the SDC, since `set_dont_touch` is
  not an OpenSTA command), so the chip input drives the macro pin directly, which is what a rail
  should look like. OpenSTA cannot be told to skip the two checks: a limit on a pin is refused
  outright, and a looser limit on a port is ignored because the tightest limit wins.
  `set_disable_timing` on the macro pin removes the third. So the run reports one max slew and one
  max capacitance violation on `i_VPP` and they are expected.
- **One hold path in the enrollment block does not close.** Up to three adjacent bit pairs of
  `r_Key`, the 256 bit key shifter in `RV_ENROLL.v`, miss hold by 4 to 40 ps depending on the
  corner. The cause is clock skew with almost no common path: two flops 9 um apart straddle the
  centre of the placeable region, which is where the clock tree's first bisection falls, so they are
  served by opposite halves of it and the 5 % derate on 0.68 ns of insertion delay is not cancelled.
  It is not the hold repair margin, the buffer budget, setup, or placement; each was measured and
  ruled out. A hold violation is a functional risk that clocking slower does not remove, and
  `r_Key` turns only during boot enrollment. The full measurements, what was ruled out and what
  would fix it are in `runlogs/p3/hold_u_enr.md`.

## License

Apache License 2.0: see [LICENSE](LICENSE). The PTM model cards are not part of this
repository and are not covered by it.

## Sources

Predictive Technology Model, https://mec.umn.edu/ptm (formerly ptm.asu.edu):
- Y. Cao, *Predictive Technology Model for Robust Nanoelectronic Design*, Springer, 2011.
- W. Zhao, Y. Cao, "New generation of predictive technology model for sub-45nm early design
  exploration," IEEE Trans. Electron Devices 53(11), 2006.
