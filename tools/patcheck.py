#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""patcheck: assemble programs and report static warnings.

  patcheck.py uart_rx.pat spi_master_m0.pat [--strict]

Exit status 1 on assembler errors, or on any warning with --strict.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from patbang.asm import AsmError, assemble  # noqa: E402
from patbang.check import check_all  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pat", nargs="+")
    ap.add_argument("--clock", type=float, default=40e6)
    ap.add_argument("--states", type=int, default=32)
    ap.add_argument("--strict", action="store_true", help="fail on warnings")
    a = ap.parse_args()
    progs = []
    try:
        for path in a.pat:
            progs.append(assemble(open(path).read(), n_states=a.states, clock_hz=a.clock))
        warnings = check_all(progs)
    except AsmError as e:
        sys.exit(f"patcheck: {e}")
    for eng, st, msg in warnings:
        where = f"engine {eng}" + (f", {st}" if st else "") if eng is not None else "chip"
        print(f"warning: {where}: {msg}")
    print(f"{len(progs)} program(s), {len(warnings)} warning(s)")
    sys.exit(1 if warnings and a.strict else 0)


if __name__ == "__main__":
    main()
