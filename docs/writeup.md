# PATBANG: write-up

*For the Jane Street protocol emulator ASIC competition. Numbers are from the repo's CI.*

## What it is

PATBANG is a programmable protocol engine: four small state machines that drive and read up to eight pins, cycle-exactly, with no CPU. A protocol is a program of at most 32 states. Each state has two guarded edges; a guard is one of 16 per-engine symbols (two of 34 signals: pin levels and edges, timer, counters, FIFO flags, TX bit, host flag, combined with AND or OR); an edge fires one of 16 actions (drive a pin, sample a pin, shift, push or pop a FIFO, load the timer or counters, capture, IRQ). Programs are assembled on the host (patasm) and written into config storage over a quad-SPI host link.

Why this shape: every engine evaluates every cycle, so timing is exact and predictable (pin-to-pin in whole clock cycles); and because a program is a finite state machine with explicit guards, it can be checked statically (patcheck) and compared cycle by cycle with a golden model (patsim).

## Flexibility

The main test is protocols the chip wasn't designed around. After the RTL was frozen, these were written as programs only:

- **SWD:** a 1 MHz bit-level PHY (16 bits per FIFO word, open-drain SWDIO sampled at each falling edge); the host builds request, turnaround, ACK and parity in software. Reads a target's IDCODE; malformed requests get no ACK, as on real targets.
- **1-Wire:** reset and presence, write-0/write-1/read slots built from four timer periods, READ ROM.
- **Auto-baud:** the same UART program at four rates on four engines, all reading one pin through a shared-lane declaration.
- **WS2812, PS/2, UART TX, SPI modes 1–3.**

The designed-for set is UART RX/TX, SPI master modes 0–3 (10 MHz full duplex at the 40 MHz clock) and I2C master at 100 and 400 kHz with every UM10204 minimum time checked.

## Architecture

| Block | Notes |
| --- | --- |
| Input conditioner | 8 lanes: 2-flop synchroniser, glitch filter (0/1/2/4 samples), level, rise, fall |
| Engine (×4) | 32 states, binary encoded; 16 symbols; 16 actions; TX/RX shift (1–16 bits, either order); SAMPLE_DLY 0–3 cycles; 16-bit timer with 4 periods; two 8-bit counters; 4-word FIFOs each way; capture register |
| Lanes | Per lane: input, push-pull or open-drain; driven by an action or by the TX shift bit gated by a drive register; one owning engine, others may read |
| Host link | Split quad SPI sampled with the core clock: register write/read, TX/RX FIFO access, status, capture, host flag; 1-bit or 4-bit per transaction |
| Config storage | Build A: latches. Build B: SRAM for the edge tables, flops elsewhere. One parameter selects; both pass every test |
| Integrity | CFG_CRC (CRC-16 over every performed config write) replaces readback; writes take 3 cycles so latch enables never see address or data change |

Full ISA, config map and host-link protocol: [spec.md](spec.md).

## Implementation

IHP CMOS5L via Tiny Tapeout, 8×4 tiles. Build A hardens with 41% utilisation; DRC, LVS and antenna clean. 50 MHz missed the slow corner (1.08 V, 125 °C) by about 0.05 ns, so the design runs at 40 MHz; the typical corner reaches 79 MHz. patasm takes periods as times (`1/115200`, `400ns`), so programs don't depend on the clock.

## Verification

| Level | What | Result |
| --- | --- | --- |
| Golden model | patsim, cycle-accurate, with bus models: UART, SPI slave (modes 0–3), I2C slave and UM10204 timing checker, WS2812 decoder with datasheet timing, PS/2 device, 1-Wire device with slot timing, SWD target | 62 Python tests |
| Lockstep | RTL beside patsim; pads, states, registers, conditioners, flags and host results compared every cycle; directed tests plus random programs with random pins, host traffic and RUN toggling | 9 tests × 2 builds; 40 random runs (320k cycles) clean |
| Top level | Real pins: load over the host link (quad and 1-bit, slow and irregular host), check CFG_CRC, run protocols, read back, IRQ and clear; also gate-level after hardening | 4 tests × 2 builds |
| Formal | Yosys SAT k-induction on FIFO bounds, pipeline consistency, state range, config lockout while running, lane stopped values | Proven for 1, 2 and 4 engines, 32 and 16 states |
| Static | patcheck on every example | Only expected warnings (receivers can't stall) |

Bugs found by this flow before silicon: SPI first-bit sampling after CS (fixed with one state), I2C repeated-START and STOP timing below spec, latch write glitches on back-to-back writes, a push landing after a stop, a config write racing RUN, and simulator sensitivity of functions reading module signals.

## Use of AI tools

This project was developed with Claude (Anthropic) as an assistant. Claude reviewed the specification against the rules, FAQ and protocol specs; wrote most of the RTL, the Python toolchain (patasm, patsim, patcheck, patload), the bus models, the cocotb and formal test benches and the example programs; analysed hardening logs; and drafted this write-up. The author set the goals and architecture direction, made the design decisions, ran the hardening flow and reviewed the results. Every design change was checked by the tests above.
