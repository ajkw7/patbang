#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Assemble a .pat file and report what it uses. The simulator itself is
patbang.sim (used by the tests in tools/tests)."""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from patbang.asm import AsmError, assemble  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("pat")
    ap.add_argument("--states", type=int, default=32, help="engine size (32 or 16)")
    a = ap.parse_args()
    try:
        p = assemble(open(a.pat).read(), n_states=a.states)
    except AsmError as e:
        sys.exit(f"{a.pat}: {e}")
    print(f"engine {p.engine}")
    for k, (used, cap) in p.usage().items():
        print(f"  {k:8} {used}/{cap}")
    for i, name in enumerate(p.state_names):
        for s, n, act in p.edges[i]:
            print(f"  {i:2} {name:6} sym{s:<2} -> {p.state_names[n]:6} act{act}")


if __name__ == "__main__":
    main()
