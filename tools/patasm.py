#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""patasm: assemble .pat programs into one PATBANG config image.

  patasm.py uart_rx.pat spi_master_m0.pat -o chip.img -l chip.lst

The image is one "addr value" write per line (hex), covering every config
word, for patload to send with WRITE_REG after each reset.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from patbang.asm import AsmError, assemble  # noqa: E402
from patbang.image import encode, listing, write_image  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pat", nargs="+", help="one .pat per engine")
    ap.add_argument("-o", "--out", default="chip.img")
    ap.add_argument("-l", "--listing")
    ap.add_argument("--clock", type=float, default=40e6, help="core clock in Hz, for periods given as times (default 40e6)")
    ap.add_argument("--states", default="32,32,32,32", help="states per engine 0-3, e.g. 32,32,16,16")
    a = ap.parse_args()
    sizes = [int(x) for x in a.states.split(",")]
    progs = []
    try:
        for path in a.pat:
            text = open(path).read()
            p = assemble(text, clock_hz=a.clock)
            progs.append(assemble(text, n_states=sizes[p.engine], clock_hz=a.clock))
        img = encode(progs)
    except AsmError as e:
        sys.exit(f"patasm: {e}")
    eng_en = sum(1 << p.engine for p in progs)
    lane_en = sum(1 << l.pin for p in progs for l in p.lanes.values() if not l.shared)
    with open(a.out, "w") as f:
        write_image(img, f, eng_en, lane_en)
    if a.listing:
        with open(a.listing, "w") as f:
            for path, p in zip(a.pat, progs):
                f.write(f"# {path}\n{listing(p)}\n\n")
    for path, p in zip(a.pat, progs):
        use = ", ".join(f"{k} {u}/{c}" for k, (u, c) in p.usage().items())
        print(f"{os.path.basename(path)}: engine {p.engine}: {use}")
    print(f"{a.out}: {len(img)} words")


if __name__ == "__main__":
    main()
