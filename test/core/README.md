# Lockstep tests

pb_core RTL runs beside patsim; pad drives, engine states and registers,
conditioners, flags and host FIFO results are compared every cycle.

    make                  # build A (latches)
    make CFG_STORE=1      # build B (SRAM edge tables + flops)
    FUZZ_SEED=7 FUZZ_CYCLES=20000 make TESTCASE=fuzz

On a mismatch, `DBG_CYCLE=<n> DBG_ENG=<e>` prints the engine's decision at that cycle.
