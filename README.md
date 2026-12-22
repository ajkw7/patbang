![](../../workflows/gds/badge.svg) ![](../../workflows/docs/badge.svg) ![](../../workflows/test/badge.svg) ![](../../workflows/fpga/badge.svg)

# PATBANG

Programmable protocol pattern engine for the Jane Street protocol emulator ASIC competition (IHP CMOS5L via Tiny Tapeout, 8x4 tiles).

- [Specification](docs/spec.md)
- [Datasheet text](docs/info.md)
- [Write-up draft](docs/writeup.md)

Layout: `src/` RTL, `examples/` protocol programs, `tools/` patasm, patsim, patcheck, patload and bus models, `test/` cocotb top-level and lockstep tests, `formal/` proofs.

Licensed under Apache-2.0.
