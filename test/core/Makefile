# Lockstep tests: pb_core RTL against patsim, cycle by cycle.
#   make                 build A (latches)
#   make CFG_STORE=1     build B (SRAM edge tables + flops)
SIM ?= icarus
TOPLEVEL_LANG = verilog
SRC = $(CURDIR)/../../src
CFG_STORE ?= 0
VERILOG_SOURCES = $(SRC)/pb_core.v $(SRC)/pb_engine.v $(SRC)/pb_cfg.v $(SRC)/pb_cfgreg.v $(SRC)/pb_sram.v $(SRC)/pb_cond.v
COMPILE_ARGS += -Ppb_core.CFG_STORE=$(CFG_STORE)
SIM_BUILD = sim_build/cfg$(CFG_STORE)
TOPLEVEL = pb_core
COCOTB_TEST_MODULES = test_lockstep
export PYTHONPATH := $(CURDIR)/../../tools:$(PYTHONPATH)
include $(shell cocotb-config --makefiles)/Makefile.sim
