# PATBANG v0.2

Programmable protocol pattern engine for the [Jane Street protocol emulator ASIC competition](https://blog.janestreet.com/protocol-emulator-asic-competition/) (due 18 Jan 2027, 23:59 AoE). Four state-machine engines drive and read serial protocols without a CPU. Programs are compiled on the host and loaded over SPI.

Strengths: cycle-exact; 4 engines run at once (several protocols, or auto-baud); programs are FSMs, so they can be checked formally.

## Targets

| Item | Value |
| --- | --- |
| Process | IHP CMOS5L via Tiny Tapeout, March 2027 shuttle, 8×4 tiles (~1.0 mm², ~32k cells); target ≤0.8 mm² |
| Clock | 40 MHz (RP2350 at 120 MHz / 3); 50 MHz missed the slow corner by 0.05 ns, the typical corner reaches 79 MHz |
| I/O | 24 digital pins, 3.3 V (pads translate from the 1.2 V core); Pmod with I2C pull-ups only |
| SPI master | 10 MHz full duplex; 20 MHz TX-only |
| Host link | ~8 MHz, ×4 lanes, ~4 MB/s |
| Timer | 16b, 25 ns steps, up to 1.64 ms |

## Pins

| Pin | Function |
| --- | --- |
| ui\[0\], ui\[1\] | HOST\_SCK, HOST\_CS\_N |
| ui\[2\] | RUN (global enable) |
| ui\[3\] | DBG\_SEL |
| ui\[7:4\] | HOST\_DI\[3:0\] |
| uo\[0–3\] | IRQ, RXF\_NE, TXF\_E, DBG |
| uo\[7:4\] | HOST\_DO\[3:0\] |
| uio\[7:0\] | Protocol lanes P0–P7 |

## Architecture

**Input conditioner:** per lane, 2-flop synchronizer, glitch filter (0, 1, 2 or 4 samples), and LEVEL, RISE and FALL.

**Symbols (16 per engine):** `[NOT] src OP [NOT] src`, OP = AND or OR. 34 sources: lane LEVEL/RISE/FALL, TMR\_ZERO, CNT\_ZERO/LAST, CNT1\_ZERO/LAST, RXF\_FULL, TXF\_EMPTY, ALWAYS, TXS\_MSB, HOST\_FLAG.

**Engine:** 32 states (16 on reduced engines), 2 edges per state, edge 0 first. Edge = {valid, symbol 4b, next 5b, action 4b}. Symbols see start-of-cycle values; actions apply at the end of the cycle. On a 16-state engine, next ≥16 goes to state 0 and sets BADSTATE.

**Actions (16 per engine, 24b, action 0 = NOP):** drive one lane (0, 1, release, TX MSB), shift a lane in, shift out, push RX, pop TX, load timer (one of 4 periods), CNT0 and CNT1 load/decrement, capture, IRQ, CRC.

**Datapath per engine:**
- TX/RX shift 16b; width and bit order set per program; TX fills with 1.
- SAMPLE\_DLY (0–3 cycles, calibrated by the host) delays shift-ins and RX pushes together.
- Timer: a load with period N gives TMR\_ZERO N cycles later, then holds.
- CNT0, CNT1: 8b; CNT\_LAST = 1, CNT\_ZERO = 0.
- FIFOs: 4 × 16b each way. RXF\_FULL counts pushes when issued; READ\_RX sees landed words. Pop when empty gives all 1s and sets UNDERFLOW; push when full drops the word and sets OVERFLOW.
- 16b capture register.

**Lanes:** mode INPUT, PUSH\_PULL or OPEN\_DRAIN; one owner engine; INIT value. A lane bound to TX\_SHIFT\_MSB outputs MSB AND drive\_reg. Drives from a non-owner set LANE\_ERR.

**Stop and reset:** when RUN is low or the engine is disabled, the engine goes to state 0, push-pull lanes drive INIT, open-drain lanes release, drive\_reg = 1, and pending pushes clear. rst\_n clears enables, LANE\_EN, flags and FIFO pointers. Every lane powers up as an input, and patload reloads the config after each reset.

**Host link:** split quad SPI, mode 0, sampled with the core clock. A transaction is CS\_N low to high. The first 8 SCK rises carry the command byte on DI0, MSB first: \[7\] Q (rest of the transaction 4 bits per clock), \[6:4\] op, \[1:0\] engine. Words go MSB (or top nibble) first. DO changes after each SCK rise and the host samples it at the next rise; reads have 1 dummy unit after the header.

| Op | Transaction |
| --- | --- |
| 0 WRITE\_REG | addr, then data words (address increments) |
| 1 READ\_REG | addr, dummy, words (address increments) |
| 2 WRITE\_TX | data words to the engine's TX FIFO |
| 3 READ\_RX | dummy, count (0–4), then that many FIFO words |
| 4 STATUS | dummy, 4 words: flags, IRQ source, RX counts, TX counts |
| 5 READ\_CAP | dummy, capture register |
| 6 WRITE\_FLAG | one word; bit 0 sets HOST\_FLAG |

Control registers: 0x410 ENGINE\_EN, 0x411 LANE\_EN, 0x412 CFG\_CRC (read only), 0x413 DBG\_ENG, 0x414 write to clear flags and IRQ, 0x415 write to reset CFG\_CRC. CFG\_CRC is CRC-16/CCITT over {addr, data} of every performed write; patload checks it after a load. Config readback is dropped (fallback step 0); READ\_REG reads the control registers.

**Config writes** go through per-engine copies of the write stage (fan-out split four ways), and an engine is held stopped while a write to it is in flight.

**Config storage:** one config store module (pb\_cfg) with two builds selected by a parameter: A = latches, B = SRAM edge tables plus flops. The week-1 hardening run picks one.

## Config map

16-bit words written with WRITE\_REG. Engine e, word w is at `(e << 8) | w`; lane l is at `0x400 | l`; 0x410 is ENGINE\_EN and 0x411 is LANE\_EN. Latches power up random, so every image writes all 480 words. A write takes 3 cycles (address and data registered, then a one-cycle strobe), so latch enables never see them change.

| Words | Content |
| --- | --- |
| 0x00–0x0F | Symbols: \[5:0\] srcA, \[6\] invA, \[12:7\] srcB, \[13\] invB, \[14\] OR |
| 0x10–0x4F | Edges, `0x10 + 2·state + edge`: \[0\] valid, \[4:1\] symbol, \[9:5\] next, \[13:10\] action |
| 0x50–0x6F | Actions, 2 words each (bits 15:0, then 23:16) |
| 0x70–0x73 | Periods, stored as N−1 |
| 0x74 | CNT0 load \[7:0\], CNT1 load \[15:8\] |
| 0x75 | TX width−1 \[3:0\], TX MSB-first \[4\], RX width−1 \[11:8\], RX MSB-first \[12\], SAMPLE\_DLY \[15:14\] |
| Lane | Mode \[1:0\], source TX \[2\], owner \[4:3\], INIT \[5\], filter \[7:6\] |

Action bits: \[0\] DRV\_EN, \[3:1\] pin, \[5:4\] value (0, 1, release, TX MSB), \[6\] SIN\_EN, \[9:7\] lane, \[10\] SOUT, \[11\] PUSH\_RX, \[12\] POP\_TX, \[13\] TMR\_LD, \[15:14\] period, \[17:16\] CNT0 op, \[19:18\] CNT1 op (none, load, decrement), \[20\] CAPTURE, \[21\] IRQ, \[22\] CRC, \[23\] CRC\_SRC.

## Area

| Item | Estimate |
| --- | --- |
| Config, 4 engines | 6.6 kbit; latches ~0.31 mm² (flops ~2×) |
| Engine muxes | ~9k mux2, 0.15–0.25 mm² |
| Config readback | ~6.6k mux2, 0.1–0.18 mm² |
| Flops, FIFOs, host link | ~0.06–0.1 mm² |
| Total | 0.7–0.85 mm² with readback, ~0.65 mm² without |
| Measured, full chip (Yosys, generic cells, no readback) | Build A: 29.3k cells including 6.5k latches. Build B: 18.0k cells plus 4 edge SRAMs |

Fallback order: drop readback (done: CFG\_CRC instead), then 16-state engines 2–3, then 3 engines, then 2.

## Examples

**UART RX 8N1, 115200:** periods are given as times; patasm converts them for the clock (`--clock`, default 40 MHz).

```
.engine 0
.lane   RX = P0 input
.period T_BIT = 1/115200, T_HALF = 1/230400
.rxshift width=8 lsb_first

IDLE:  on fall(RX)        -> START do tmr=T_HALF
START: on tmr0 & !RX      -> BIT   do tmr=T_BIT, cnt=8
       on tmr0 &  RX      -> IDLE
BIT:   on tmr0 & cnt_last -> STOP  do sample RX, tmr=T_BIT, cnt--
       on tmr0            -> BIT   do sample RX, tmr=T_BIT, cnt--
STOP:  on tmr0 &  RX      -> IDLE  do push_rx
       on tmr0 & !RX      -> IDLE  do irq
```

**SPI master mode 0, 10 MHz:** HOST\_FLAG holds CS\_N low while the host refills the FIFO. Works with up to 50 ns of pad plus slave delay (SAMPLE\_DLY = 3 at the limit).

```
.engine 1
.lane   SCLK = P4 push_pull action       init=0
.lane   MOSI = P5 push_pull tx_shift_msb init=0
.lane   MISO = P6 input
.lane   CS_N = P7 push_pull action       init=1
.txshift width=8 msb_first fill=1
.rxshift width=8 msb_first
.sample_delay 2

IDLE: on !txf_empty & !rxf_full -> L2   do pop_tx, cnt=8, drive CS_N=0
RISE: on always    -> H2   do drive SCLK=1, sample MISO
H2:   on always    -> FALL
FALL: on cnt_last  -> DONE do drive SCLK=0, sout, cnt--, push_rx
      on always    -> L2   do drive SCLK=0, sout, cnt--
L2:   on always    -> RISE
DONE: on !txf_empty & !rxf_full -> RISE do pop_tx, cnt=8
      on !host_flag -> IDLE do drive CS_N=1
```

**I2C master, 100/400 kHz:** the host pushes {START, D7–D0, A, STOP} per byte; RX gets {D7–D0, A}.

```
.engine 2
.lane   SCL = P2 open_drain action
.lane   SDA = P3 open_drain tx_shift_msb
.period T_SS = 6us, T_HQ = 2.5us, T_HD = 400ns, T_LO = 4.6us   ; 400 kHz: 1.5us, 0.5us, 400ns, 1.1us
.txshift width=11 msb_first fill=1
.rxshift width=9  msb_first

IDLE: on !txf_empty & !rxf_full -> CHK do pop_tx
CHK:  on txs_msb   -> RS0  do tmr=T_LO
      on always    -> LO   do sout, cnt=9, tmr=T_LO
RS0:  on tmr0      -> RS1  do drive SCL=release, tmr=T_SS
RS1:  on tmr0      -> RS2  do drive SDA=0, tmr=T_SS
RS2:  on tmr0      -> RS3  do drive SCL=0, sout, tmr=T_HD
RS3:  on tmr0      -> LO   do drive SDA=1, cnt=9, tmr=T_LO
LO:   on tmr0      -> HI   do drive SCL=release, tmr=T_HQ
HI:   on tmr0      -> HI2  do sample SDA, tmr=T_HQ
HI2:  on tmr0      -> HOLD do drive SCL=0, cnt--, tmr=T_HD
HOLD: on tmr0 & cnt0 -> END do sout, tmr=T_LO
      on tmr0      -> LO   do sout, tmr=T_LO
END:  on txs_msb   -> SP1  do push_rx, drive SDA=0, tmr=T_LO
      on always    -> IDLE do push_rx
SP1:  on tmr0      -> SP2  do drive SCL=release, tmr=T_SS
SP2:  on tmr0      -> IDLE do drive SDA=1
```

**More examples** (in `examples/`, each tested on patsim and in RTL lockstep): UART TX (host pushes `(byte << 1) | 0x200`), SPI master modes 1–3, WS2812 TX with datasheet timing checked, PS/2 RX with a 1.5 ms resync timeout, 1-Wire master (reset, presence, READ ROM; slot timing checked), SWD PHY (the host builds SWD packets; reads a target's IDCODE). UART RX, SPI, I2C and UART TX run together on all 4 engines and all 8 lanes.

**Auto-baud:** UART RX on all 4 engines at 9600, 19200, 57600 and 115200, all reading P0 (`.lane RX = P0 shared` reads a lane another engine owns); the first to receive 0x55 wins.

## Protocols

- **Done:** UART RX/TX, SPI master modes 0–3, I2C master (100/400 kHz), WS2812, PS/2 RX, 1-Wire master, auto-baud (4 engines on one pin), SWD flexibility test (IDCODE read, written on the frozen RTL).
- **Frozen:** USB-LS RX, CRC offload, 10BASE-T TX.
- **Not doing:** I2C clock stretching or multi-master.

## Tools and verification

- **Tools:** patasm (assembler), patsim (golden model), patcheck (static checks: unreachable and stuck states, dead edges, unloaded timers and counters, ungated FIFO actions, unused lanes and periods), patload (MicroPython loader for the demo board, sharing the host-link code the tests use).
- **Tests:** RTL runs in lockstep with patsim (pads, states, registers, flags and host results compared every cycle) for both builds: UART, SPI, I2C, three engines at once, and random programs with random pins, host traffic and RUN toggles. Bus models include pad delays and check I2C timing minimums.
- **Formal (Yosys SAT, k-induction, 1/2/4 engines, 32/16 states):** FIFO counts never exceed 4, the SAMPLE\_DLY pipeline is consistent, the state stays below N\_STATES, a running engine's config is never written, a stopped owner's lane shows its stopped value, a disabled lane never drives. A planted bug is caught.
- **Top level:** cocotb tests drive the real pins: load over the host link (quad and 1-bit), check CFG\_CRC, run UART, SPI and I2C together, read results back, IRQ and clear. The same tests run gate-level.
- **Hardware:** FPGA bring-up.

## Schedule

1. **21–27 Dec:** repo, patsim, patasm, one-engine RTL (builds A and B); harden both; pick storage and fallback.
2. **28 Dec–3 Jan:** all RTL, unit tests, lockstep; start docs.
3. **4–10 Jan:** integration, examples, formal, FPGA. RTL freeze on 10 Jan.
4. **11–15 Jan:** hardening, precheck, gate-level sims, SWD.
5. **16–17 Jan:** write-up; submit on 17 Jan.

## Open

- Do latches pass the CMOS5L flow? (Week-1 run.)
- SRAM macro size and timing. (Week-1 run.)
- Pad drive strength, for 400 kHz pull-ups.
