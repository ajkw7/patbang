## How it works

PATBANG drives and reads serial protocols without a CPU. Each of 4 engines runs a small state machine over 8 bidirectional lanes, with actions on transitions (drive a lane, shift a bit, load a timer, push or pop a FIFO). Programs are compiled on the host with patasm and loaded over a split quad-SPI host link, so a new protocol needs a new program, not new silicon. Full specification: [spec.md](spec.md).

## How to test

1. Hold RUN (ui[2]) low and reset the chip.
2. Assemble programs with `tools/patasm.py` and load them over the host link (ui[0] SCK, ui[1] CS_N, ui[7:4] DI, uo[7:4] DO; protocol in spec.md). Check CFG_CRC (0x412) against the value patasm's host tools compute.
3. Set RUN high. Lanes P0–P7 (uio) run the protocol; RXF_NE, TXF_E and IRQ on uo[2:0] flag FIFO and engine events.

## External hardware

A Pmod with pull-ups for I2C and 1-Wire (10 kΩ for 100 kHz). The demo board's RP2350 is the host.
