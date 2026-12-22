#!/bin/sh
# Formal checks with Yosys's built-in SAT solver (no extra tools): k-induction on
# the assertions under `ifdef FORMAL in src/. Build B config (flops), 1 and 2 engines.
set -e
cd "$(dirname "$0")/../src"
for n in 1 2 4; do
  for ns in 32 16; do
    echo "== N_ENG=$n N_STATES=$ns"
    yosys -p "
      read_verilog -formal -DFORMAL pb_core.v pb_engine.v pb_cfg.v pb_cfgreg.v pb_sram.v pb_cond.v
      chparam -set N_ENG $n -set CFG_STORE 1 -set N_STATES $ns pb_core
      prep -top pb_core
      flatten; memory -nomap; memory_map; opt -fast
      async2sync
      sat -tempinduct -prove-asserts -set-assumes -seq 1 -set-at 1 rst_n 0 -maxsteps 6 -timeout 1500
    " | grep -E "SUCCESS|FAIL|ERROR" | tail -1
  done
done
