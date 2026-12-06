"""lclayout, with its SMT placer started at a width of our choosing.

lclayout's SMT placer tries cell widths from the narrowest a cell could be,
one column at a time, proving each too narrow before the next. For a
flip-flop each proof takes the solver many minutes, and it never reaches a
width that fits. With PTM22_SMT_WIDTH set, it starts there instead. Run as
lclayout is run:

    PTM22_SMT_WIDTH=20 python3 tools/run_lclayout.py --placer smt --tech ... --cell ...
"""

import os
import sys

from lclayout.place import smt_placer
from lclayout.standalone import main

start = int(os.environ.get("PTM22_SMT_WIDTH", "0"))
place = smt_placer.SMTPlacer.place


def placed_from(self, transistors):
    """The placer's own search, from `start` columns: what it would do,
    with the narrower widths not tried."""
    transistors = list(transistors)
    nmos = [t for t in transistors if t.channel_type == smt_placer.ChannelType.NMOS]
    pmos = [t for t in transistors if t.channel_type == smt_placer.ChannelType.PMOS]
    widest = max(len(nmos), len(pmos)) * 2
    for width in range(max(start, max(len(nmos), len(pmos))), widest + 1):
        smt_placer.logger.info(f"Try cell width {width}")
        cells = self._place(nmos, pmos, width, 1)
        if cells:
            yield from cells
        else:
            smt_placer.logger.info(f"Placement of width {width} is impossible")


if start:
    smt_placer.SMTPlacer.place = placed_from
sys.exit(main())
