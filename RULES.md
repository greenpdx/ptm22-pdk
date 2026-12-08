# ptm22 rules

Made by `tools/make.py` from `tools/rules.py`; change them there. Lengths in nm.

Grid 1 nm. Gate length 22, contacted gate pitch 128. Standard cells 11 tracks, 704 tall, on a site 64 wide; rails 64 on M1.

## Base layers

| Rule | Layer(s) | Value | What |
| --- | --- | --- | --- |
| NW.1 | NWELL | 300 | width |
| NW.2 | NWELL | 300 | spacing |
| NW.3 | NWELL DIFF | 80 | enclosure of PMOS diffusion |
| DF.1 | DIFF | 50 | width |
| DF.2 | DIFF | 60 | spacing |
| DF.3 | DIFF NWELL | 80 | NMOS diffusion to n-well |
| TP.1 | DIFF NWELL | 80 | substrate tap (p+ diffusion outside the n-well) to n-well |
| PO.1 | POLY | 22 | width (the gate length) |
| PO.2 | POLY | 40 | spacing (gates themselves sit a gate pitch apart) |
| PO.3 | POLY DIFF | 30 | extension past diffusion (end cap) |
| PO.4 | DIFF POLY | 45 | extension of diffusion past the gate |
| PO.5 | POLY DIFF | 20 | spacing of unrelated poly to diffusion |
| CO.1 | CONT | 28 | size, exactly (square) |
| CO.2 | CONT | 36 | spacing |
| CO.3 | CONT POLY | 18 | contact on diffusion to gate |
| CO.4 | DIFF CONT | 5 | diffusion enclosure of contact |
| CO.5 | POLY CONT | 5 | poly enclosure of contact |
| IM.1 | NIMP PIMP | 0 | n+ and p+ implants abut, never overlap |
| IM.2 | NIMP DIFF | 20 | implant enclosure of diffusion |
| LP.1 | LPDEV POLY | 40 | LPDEV enclosure of a gate under it |
| LP.2 | LPDEV POLY | 0 | a gate is wholly under LPDEV or wholly out of it |
| LP.3 | LPDEV | 300 | width |
| LP.4 | LPDEV | 300 | spacing |

## Metals

| Layer | GDS | Direction | Pitch | Width | Spacing | Thickness | R (Ohm/sq) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| M1 | 10 | H | 64 | 32 | 32 | 60 | 0.750 |
| M2 | 12 | V | 64 | 32 | 32 | 60 | 0.750 |
| M3 | 14 | H | 64 | 32 | 32 | 60 | 0.750 |
| M4 | 16 | V | 128 | 64 | 64 | 120 | 0.267 |
| M5 | 18 | H | 128 | 64 | 64 | 120 | 0.267 |
| M6 | 20 | V | 128 | 64 | 64 | 120 | 0.267 |
| M7 | 22 | H | 720 | 360 | 360 | 720 | 0.031 |
| M8 | 24 | V | 720 | 360 | 360 | 720 | 0.031 |

## Cuts

| Cut | From | To | Size | Spacing | Enclosure, sides | Enclosure, ends | R (Ohm) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| CONT | DIFF | M1 | 28 | 36 | 2 | 8 | 30.0 |
| V1 | M1 | M2 | 28 | 36 | 2 | 12 | 15.0 |
| V2 | M2 | M3 | 28 | 36 | 2 | 12 | 15.0 |
| V3 | M3 | M4 | 28 | 36 | 2 | 18 | 12.0 |
| V4 | M4 | M5 | 56 | 72 | 4 | 16 | 5.0 |
| V5 | M5 | M6 | 56 | 72 | 4 | 16 | 5.0 |
| V6 | M6 | M7 | 56 | 72 | 4 | 60 | 4.0 |
| V7 | M7 | M8 | 320 | 400 | 20 | 40 | 0.5 |

## GDS layers

| Layer | Purpose | GDS |
| --- | --- | --- |
| NWELL | drawing | 1/0 |
| DIFF | drawing | 2/0 |
| NIMP | drawing | 3/0 |
| PIMP | drawing | 4/0 |
| POLY | drawing | 5/0 |
| CONT | drawing | 6/0 |
| LPDEV | drawing | 7/0 |
| M1 | drawing | 10/0 |
| M1 | pin | 10/2 |
| M1 | label | 10/5 |
| V1 | drawing | 11/0 |
| M2 | drawing | 12/0 |
| M2 | pin | 12/2 |
| M2 | label | 12/5 |
| V2 | drawing | 13/0 |
| M3 | drawing | 14/0 |
| M3 | pin | 14/2 |
| M3 | label | 14/5 |
| V3 | drawing | 15/0 |
| M4 | drawing | 16/0 |
| M4 | pin | 16/2 |
| M4 | label | 16/5 |
| V4 | drawing | 17/0 |
| M5 | drawing | 18/0 |
| M5 | pin | 18/2 |
| M5 | label | 18/5 |
| V5 | drawing | 19/0 |
| M6 | drawing | 20/0 |
| M6 | pin | 20/2 |
| M6 | label | 20/5 |
| V6 | drawing | 21/0 |
| M7 | drawing | 22/0 |
| M7 | pin | 22/2 |
| M7 | label | 22/5 |
| V7 | drawing | 23/0 |
| M8 | drawing | 24/0 |
| M8 | pin | 24/2 |
| M8 | label | 24/5 |
| BOUNDARY | drawing | 100/0 |
