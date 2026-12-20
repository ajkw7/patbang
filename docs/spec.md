# PATBANG v0.2: programmable protocol pattern engine

PATBANG drives and reads serial protocols without a CPU. Each protocol is a small state machine over the pins, with actions on transitions. Programs are compiled on the host and loaded over SPI, so a new protocol needs a new program, never new silicon. It is an entry for the [Jane Street protocol emulator ASIC competition](https://blog.janestreet.com/protocol-emulator-asic-competition/), due 18 Jan 2027, 23:59 AoE.

Differentiators: cycle-exact by construction (every lane is evaluated every clock); 4 independent engines for several protocols or several candidate settings at once (auto-baud); programs are finite state machines, so they can be checked formally, not only tested.

## Changes from v0.1

| # | Change | Reason |
| --- | --- | --- |
| 1 | RXF\_FULL counts a push when it is issued; RXF\_NE and READ\_RX count only words that have landed | The full check missed pushes in flight, so the SPI example overflowed on the 5th byte when the host was slow |
| 2 | SPI example pushes on the last falling edge; HOST\_FLAG holds CS\_N low while the host refills the FIFO | Lets DONE see its own push; gives HOST\_FLAG a use and supports transfers longer than the FIFO |
| 3 | drive\_reg is 1 whenever its engine is stopped, and rst\_n sets it | It had no defined value; at 0, MOSI stuck low and SDA was held low |
| 4 | I2C example rewritten: separate START/STOP timing (T\_SS), data hold after SCL falls (T\_HD), SDA settles before SCL rises for repeated START, separate low and high times | START, STOP and bus-free times were below standard-mode minimums; SDA could fall with SCL high (false START); tLOW was 1.24 µs at 400 kHz |
| 5 | Area budget uses the precedent's routed latch density and adds config readback; readback becomes a CRC if it costs more than 0.1 mm² | Latches were budgeted at raw cell area; the readback mux was missing |
| 6 | Week 1 includes hardening one engine through the Tiny Tapeout flow | The first full GDS run was on 11 Jan, too late to learn runtime, latch acceptance and density |
| 7 | Auto-baud uses a 0x55 sync byte | A wrong baud rate can still produce a correctly framed byte |
| 8 | No level-shift Pmod; the Pmod carries only pull-ups | IHP pads translate the 1.2 V core to 3.3 V I/O, and the demo board is 3.3 V |
| 9 | Verification: I2C bus model checks timing minimums; formal covers the RX reservation and drive\_reg | Matches fixes 1, 3 and 4 |
| 10 | Behaviour that lived only in the v0.1 change table is now in the body; stale references removed | Judges read the body, not the history |
| 11 | SRAM config storage is a week-1 trial for the edge tables | The FAQ allows SRAM macros; edge tables are over half the config bits, and an SRAM avoids the latch question |
| 12 | SWD flexibility test is Must; the write-up is drafted from week 2 | The FAQ makes flexibility the main criterion and weights the write-up heavily |
| 13 | Area budget also checked in cells (about 1k per tile) | FAQ guidance |
| 14 | UK shipping question closed | The FAQ says Tiny Tapeout ships worldwide |
| 15 | Config storage sits behind one interface with two builds: A (latches) and B (SRAM edge tables plus flops); the week-1 hardening run picks one | Settles the latch question through the flow itself, with no outside answer needed |

## Targets and limits

| Item | Value |
| --- | --- |
| Process | IHP SG13 130 nm CMOS5L via Tiny Tapeout, March 2027 shuttle |
| Area | Up to 8×4 tiles (about 1.0 mm², about 32k logic cells at the FAQ’s 1k per tile); winners get the full slot; target 0.8 mm² or less |
| Core supply | 1.2 V; pads translate to 3.3 V I/O |
| Clock | 50 MHz (20 ns); the demo board’s RP2350 supplies it, and 60 MHz is confirmed OK; one tested board was +92 ppm, far inside UART’s ±2% |
| Pad limits | IHP unconfirmed; Tiny Tapeout estimates about 10 ns round trip and about 66 MHz max output |
| SPI master SCLK | f\_clk/4 = 12.5 MHz full duplex; f\_clk/2 = 25 MHz TX-only or calibrated |
| Host link SCK | About 10 MHz sampled, ×4 lanes (about 5 MB/s) |
| Timer | 16b at 20 ns, so periods up to 1.31 ms |
| Demo board I/O | 3.3 V, matching the pads; a Pmod adds I2C and 1-Wire pull-ups |

## Rule compliance (Jane Street)

PATBANG meets the [competition rules and FAQ](https://blog.janestreet.com/protocol-emulator-asic-competition/). What remains is making the repo public with its licence by 18 Jan and choosing latch, SRAM or DFF config storage. Judging has no fixed weighting: flexibility for unplanned protocols comes first, then protocols demonstrated, unique architecture, and design and verification approach, with the write-up weighted heavily. Selections are expected in early February, and small non-functional fixes such as re-hardening are possible after the deadline.

| Rule | Status | Action |
| --- | --- | --- |
| Start from ttihp-verilog-template; tiles set to 8×4 in info.yaml | To do | Create the repo from the template on 21 Dec; RTL in Verilog |
| Pass the Tiny Tapeout flow and precheck; own GDS flow only if past the 6-hour GitHub Actions limit, via the ttihp27a custom GDS action | Planned | One-engine hardening run in week 1; full precheck 11–15 Jan |
| Open source; repo may stay private until submission | To do | Apache-2.0 LICENSE from day one; make the repo public by 18 Jan |
| Repo holds RTL, tests and a passing GDS/precheck run | Planned | |
| Architecture and ISA docs, assembler with example programs, verification write-up | Planned | patasm, examples/, write-up |
| Describe AI tool use in the write-up | Planned | Write-up section |
| 24 digital pins, no analog pads | Complies | 8 in, 8 out, 8 bidirectional lanes |
| 1.2 V tile supply; I/O at about 10 ns round trip and up to about 66 MHz out (estimates); external Pmods allowed | Complies | Pads give 3.3 V I/O, so no level shifter; a Pmod adds pull-ups (10 kΩ for 100 kHz I2C; check pad drive before choosing stronger ones for 400 kHz) |
| Flops don’t start at zero; designs must use rst\_n; deselected designs lose state | Complies | Reset and power-up rule (Architecture); patload reloads config after every reset or reselect |
| Custom SDC goes in src/config.json (PNR\_SDC\_FILE, SIGNOFF\_SDC\_FILE) and replaces the defaults entirely | Not used | Default constraints; single clock domain |
| Clock: no fixed target; 60 MHz confirmed; one board measured +92 ppm | Complies | RP2350 at its default 150 MHz divided by 3 gives exactly 50 MHz; otherwise patasm takes the real clock and recomputes periods |
| Software side: toolchain and examples; loading the program is part of the design | Planned | patasm, patload on the demo board MCU, examples/ |
| SRAM macros allowed if they fit and pass precheck (fix power pins with ExtendPowerStripes; check LVS and IR drop) | Option | Week-1 trial for the edge tables (Architecture) |
| Latch-based config | Not covered by the FAQ | Precedent: [TT IHP 26a #160](https://tinytapeout.com/chips/ttihp26a/160) packs 672 latches into one tile on sg13g2. Build A uses latches; build B (SRAM plus flops) stays passing precheck in CI; the week-1 hardening run decides |
| Shipping | Complies | Tiny Tapeout ships worldwide, UK included |
| Gate-level simulation strongly recommended | Planned | UART RX and SPI |

## Top-level interface

| Pin | Name | Function |
| --- | --- | --- |
| clk, rst\_n, ena | | Tiny Tapeout standard |
| ui\_in\[0\] | HOST\_SCK | Host link clock |
| ui\_in\[1\] | HOST\_CS\_N | Host link select |
| ui\_in\[2\] | RUN | Global engine enable |
| ui\_in\[3\] | DBG\_SEL | Selects what uo\_out\[3\] shows |
| ui\_in\[7:4\] | HOST\_DI\[3:0\] | Host to chip data (DI0 alone in 1-bit mode) |
| uo\_out\[0\] | IRQ | Interrupt |
| uo\_out\[1\] | RXF\_NE | Any RX FIFO not empty |
| uo\_out\[2\] | TXF\_E | Any TX FIFO empty |
| uo\_out\[3\] | DBG | Selectable debug signal |
| uo\_out\[7:4\] | HOST\_DO\[3:0\] | Chip to host data (DO0 alone in 1-bit mode) |
| uio\[7:0\] | P0–P7 | Protocol lanes, bidirectional |

## Architecture

Pins pass through the input conditioner to the symbol units, which drive the four engines. Engines act on pins and on their datapath (shift registers, timer, counters, FIFOs), and the host link reaches everything.

**Input conditioner (8 lanes):** 2-flop synchronizer; optional glitch filter of N stable samples, N in {0, 1, 2, 4}; edge detect giving LEVEL, RISE and FALL per lane as 1-cycle pulses. The NRZI view is frozen with USB.

**Symbol units (16 per engine):** symbol = termA OP termB, OP in {AND, OR}; term = \[NOT\] source, a 6b source plus 1b invert, so 15b per symbol. 34 sources:

- Lane LEVEL, RISE, FALL (24)
- TMR\_ZERO, CNT\_ZERO, CNT\_LAST, CNT1\_ZERO, CNT1\_LAST
- RXF\_FULL, TXF\_EMPTY, ALWAYS
- TXS\_MSB (TX shift MSB) and HOST\_FLAG (host-writable while running)

**Engine:** 32 states (16 on reduced engines), one active per engine, binary encoded. Up to 2 outgoing edges per state, edge 0 first: edge = {valid 1b, symbol 4b, next\_state 5b, action 4b}. Each cycle, edge 0 is taken if it matches, else edge 1, else the engine stays. Symbols use values from the start of the cycle and actions take effect at its end. On a 16-state engine, a next\_state of 16 or more goes to state 0 and sets BADSTATE.

**Stopped engines:** RUN low or engine disabled puts the engine in state 0. Its push-pull lanes drive INIT, its open-drain lanes release, its drive\_reg bits are 1, and its SAMPLE\_DLY pipeline and reserved pushes are cleared.

**Reset and power-up:** flops and latches power up with random values, and the design loses power whenever it is deselected. Engine enables, per-lane LANE\_EN bits, drive\_reg (to 1), error flags, FIFO pointers and reservation counts, and the host-link state are therefore flops reset by rst\_n. A lane drives only when its LANE\_EN is set, so every lane comes up as an input whatever the latched config holds. The host writes the config, then sets LANE\_EN and the engine enables; patload repeats this after every reset or reselect.

**Actions (16 per engine, 24b, action 0 = NOP):**

| Field | Bits | Function |
| --- | --- | --- |
| DRV\_EN, DRV\_PIN, DRV\_VAL | 1, 3, 2 | Drive one lane: 0, 1, release, or TX shift MSB; on a bound lane, sets drive\_reg |
| SIN\_EN, SIN\_LANE | 1, 3 | Shift a lane into RX shift (through SAMPLE\_DLY) |
| SOUT | 1 | Advance TX shift |
| PUSH\_RX | 1 | RX shift to RX FIFO (through SAMPLE\_DLY; reserves its slot when issued) |
| POP\_TX | 1 | TX FIFO to TX shift |
| TMR\_LD, TMR\_SEL | 1, 2 | Load the timer from one of 4 period registers |
| CNT\_OP | 2 | CNT0: none, load, decrement |
| CNT1\_OP | 2 | CNT1: none, load, decrement |
| CAPTURE | 1 | Store the timer in the capture register |
| IRQ | 1 | Raise IRQ, latch engine and state |
| CRC, CRC\_SRC | 1, 1 | Feed the CRC unit with the sampled lane bit or the TX MSB (frozen stretch) |

**Per-engine datapath:**

- **Shift registers:** TX and RX, 16b each; width and MSB/LSB-first configurable; TX fills with 1.
- **SAMPLE\_DLY (2b, 0–3 cycles):** SIN requests and PUSH\_RX pass through the same pipeline, so a push always lands after the samples issued before it. The host calibrates it per board to cover synchronizer, pad and slave delays.
- **Timer:** 16b down-counter with 4 period registers. TMR\_LD with period N raises TMR\_ZERO exactly N cycles later, then holds at 0. patasm converts times to periods.
- **Counters:** CNT0 and CNT1, 8b each, each with a load register. CNT\_LAST is true at 1, CNT\_ZERO at 0.
- **FIFOs:** RX and TX, 4 × 16b each. RXF\_FULL is true when landed words plus pushes in flight reach 4; RXF\_NE and READ\_RX use landed words only. POP\_TX on empty loads all 1s and sets UNDERFLOW; PUSH\_RX on full drops the word and sets OVERFLOW; both flags are sticky.
- **Capture:** 16b register.

**Lanes (shared):** per lane, mode INPUT, PUSH\_PULL or OPEN\_DRAIN; source ACTION or TX\_SHIFT\_MSB; owner engine 0–3; INIT; drive\_reg for bound lanes. A bound lane outputs MSB AND drive\_reg (open-drain: drives 0, releases for 1). Drives from a non-owner engine are ignored and set LANE\_ERR.

**Debug output:** uo\_out\[3\] shows, by DBG\_SEL plus a register, any engine’s state-changed pulse, any symbol, or IRQ.

**CRC unit (shared, frozen stretch):** 16b LFSR, programmable polynomial, init and inversion; CRC-5, -8 and -16.

**Host link (split quad SPI):** mode 0; 1-bit (DI0, DO0) or 4-bit (DI\[3:0\], DO\[3:0\]), chosen by a mode bit in the first header, which always arrives on DI0 before quad mode switches on. SCK is sampled synchronously; DO changes on SCK rising edges and the host samples one period later, after dummy nibbles (count set by simulation). Commands: WRITE\_REG, READ\_REG, WRITE\_TX eng, READ\_RX eng, STATUS, READ\_CAPTURE eng, WRITE\_FLAG eng. READ\_REG reads config back; if readback is dropped for area, STATUS instead returns CFG\_CRC, a CRC-16 of every config write received since reset. Config writes reach only stopped engines; writes to a running one are ignored and set CFG\_ERR. STATUS reports BADSTATE, UNDERFLOW, OVERFLOW, LANE\_ERR and CFG\_ERR.

## Area budget

Config storage, engine muxes and config readback are of similar size, so week-1 synthesis of one engine, muxes and its readback slice included, sets the plan. The week-1 hardening run measures real density.

| Item | Estimate |
| --- | --- |
| Config bits per 32-state engine | Symbols 16 × 15b = 240; edges 32 × 2 × 14b = 896; actions 16 × 24b = 384; periods, counters, shift, misc about 140; total about 1.66 kbit |
| Config for 4 engines | About 6.6 kbit. The precedent’s 672 latches per tile (about 0.031 mm²) is about 47 µm² per latch routed, so about 0.31 mm²; DFF fallback roughly double |
| Muxes, 4 engines | Edge 32:1 × 28b, 32 term muxes of 34:1, action 16:1 × 24b: about 2.3k mux2 equivalents per engine, 0.15–0.25 mm² routed |
| Config readback | 6.6 kbit to 16b words: about 6.6k mux2 equivalents, 0.1–0.18 mm² |
| Runtime flops and host link | About 900 flops (FIFOs, shift registers, timers, counters, capture, pipelines) plus host link: about 0.06–0.1 mm², TBC |
| Total | About 0.7–0.85 mm² with readback, 0.6–0.65 mm² without |
| In cells | About 6.6k latches, 16k mux2 equivalents with readback, 900 flops and control: about 24k of the FAQ’s roughly 32k, before clock-tree and routing room |
| Target | 0.8 mm² or less of the 1.0 mm² slot |

Fallback ladder if over budget: 0) replace readback with CFG\_CRC, 1) engines 2–3 at 16 states, 2) 3 engines, 3) 2 engines.

**Config storage builds:** all config sits behind one `cfg_store` module (host write port, full-width read for the engines), and a Verilog parameter selects the build. Both builds run the same lockstep tests against patsim, and CI hardens both.

- **Build A:** latches throughout.
- **Build B:** SRAM edge tables, flops for everything else. Flops roughly double the non-SRAM config area, so B may need fallback rung 1.

The week-1 hardening run picks the build: A if latches pass the flow and precheck and fit, otherwise B.

**SRAM edge tables (build B):** each engine’s edge table (896 bits, over half its config) is read by state index. A 1-port SRAM addressed by next\_state, with its registered output used as the current state’s edges, replaces those latches and the 32:1 edge mux, and readback of the edges comes from the SRAM’s own read port. It needs one macro per engine and a symbol-to-next\_state-to-SRAM-address path that closes at 50 MHz. It wins on area if the smallest CMOS5L macro is under about 0.06 mm²; it also wins if latches are refused.

## Example programs

**UART RX 8N1, 115200 baud:** a one-state bit loop. 50 MHz / 115200 = 434.03, so T\_BIT = 434. Sampling is mid-bit, which tolerates the ±2% baud error target.

```
.engine 0
.lane   RX = P0 input
.period T_BIT = 434, T_HALF = 217
.rxshift width=8 lsb_first

IDLE:  on fall(RX)        -> START do tmr=T_HALF
START: on tmr0 & !RX      -> BIT   do tmr=T_BIT, cnt=8
       on tmr0 &  RX      -> IDLE                      ; false start
BIT:   on tmr0 & cnt_last -> STOP  do sample RX, tmr=T_BIT, cnt--
       on tmr0            -> BIT   do sample RX, tmr=T_BIT, cnt--
STOP:  on tmr0 &  RX      -> IDLE  do push_rx
       on tmr0 & !RX      -> IDLE  do irq              ; framing error
```

**SPI master mode 0, SCLK = f\_clk/4, full duplex:** MOSI changes on the falling edge and MISO is sampled on the rising edge through SAMPLE\_DLY. The push is issued on the last falling edge, so DONE’s RXF\_FULL check already counts it. Bytes run back to back while the TX FIFO has data. For a transaction longer than the FIFO, the host sets HOST\_FLAG first: CS\_N then stays low while DONE waits for more data, and clearing the flag ends the transaction.

```
.engine 1
.lane   SCLK = P4 push_pull action       init=0
.lane   MOSI = P5 push_pull tx_shift_msb init=0
.lane   MISO = P6 input
.lane   CS_N = P7 push_pull action       init=1
.txshift width=8 msb_first fill=1
.rxshift width=8 msb_first
.sample_delay 2                           ; host-calibrated, 0-3

IDLE: on !txf_empty & !rxf_full -> RISE do pop_tx, cnt=8, drive CS_N=0
RISE: on always    -> H2   do drive SCLK=1, sample MISO
H2:   on always    -> FALL
FALL: on cnt_last  -> DONE do drive SCLK=0, sout, cnt--, push_rx
      on always    -> L2   do drive SCLK=0, sout, cnt--
L2:   on always    -> RISE
DONE: on !txf_empty & !rxf_full -> RISE do pop_tx, cnt=8   ; back-to-back
      on !host_flag -> IDLE do drive CS_N=1                ; flag set: hold CS_N low and wait
```

**I2C master, 100 and 400 kHz:** the host pushes one 11-bit word per byte, {START, D7–D0, A, STOP}. A is sent as the 9th bit: 1 releases SDA so a slave can ACK on writes; on reads the host sends D = 0xFF and A = 0 for ACK or 1 for NACK on the last byte. The RX word is {D7–D0, A}. START=1 with SCL low gives a repeated START.

Four periods set the timing. T\_SS covers START and STOP setup and hold. T\_HQ is half the SCL high time. T\_HD is the data hold after SCL falls (400 ns, above the 300 ns maximum fall time). T\_LO is the rest of the low time.

- **100 kHz:** high 5 µs, low 5 µs, START/STOP 5 µs.
- **400 kHz:** high 1.0 µs, low 1.5 µs, START/STOP 1.3 µs.

Bus-free time before a START is RS0 + RS1 (7.5 µs, or 1.8 µs at 400 kHz). The program uses 13 states and 14 actions plus NOP, so it fits a reduced engine.

```
.engine 2
.lane   SCL = P0 open_drain action
.lane   SDA = P1 open_drain tx_shift_msb
.period T_SS = 250, T_HQ = 125, T_HD = 20, T_LO = 230   ; 100 kHz
;       T_SS = 65,  T_HQ = 25,  T_HD = 20, T_LO = 55    ; 400 kHz
.txshift width=11 msb_first fill=1        ; {START, D7..D0, A, STOP}
.rxshift width=9  msb_first               ; {D7..D0, A}

IDLE: on !txf_empty & !rxf_full -> CHK do pop_tx
CHK:  on txs_msb   -> RS0  do tmr=T_HQ                      ; START: let released SDA rise
      on always    -> LO   do sout, cnt=9, tmr=T_LO          ; D7 onto SDA, SCL low
RS0:  on tmr0      -> RS1  do drive SCL=release, tmr=T_SS
RS1:  on tmr0      -> RS2  do drive SDA=0, tmr=T_SS          ; START after tSU;STA
RS2:  on tmr0      -> RS3  do drive SCL=0, sout, tmr=T_HD    ; after tHD;STA
RS3:  on tmr0      -> LO   do drive SDA=1, cnt=9, tmr=T_LO   ; SDA follows D7
LO:   on tmr0      -> HI   do drive SCL=release, tmr=T_HQ
HI:   on tmr0      -> HI2  do sample SDA, tmr=T_HQ
HI2:  on tmr0      -> HOLD do drive SCL=0, cnt--, tmr=T_HD
HOLD: on tmr0 & cnt0 -> END do sout, tmr=T_LO               ; SDA moves T_HD after SCL falls
      on tmr0      -> LO   do sout, tmr=T_LO
END:  on txs_msb   -> SP1  do push_rx, drive SDA=0, tmr=T_HD ; STOP requested
      on always    -> IDLE do push_rx                        ; SCL held low
SP1:  on tmr0      -> SP2  do drive SCL=release, tmr=T_SS
SP2:  on tmr0      -> IDLE do drive SDA=1                    ; STOP after tSU;STO
```

**Auto-baud:** the host asks the far end to send 0x55. The UART RX program runs on engines 0–3 with different T\_BIT and T\_HALF, and the first engine to push 0x55 wins; the host stops the rest. Because 0x55 alternates bits, CAPTURE on successive edges measures the bit time directly as a second method.

## Toolchain (Python)

- **patasm:** .pat to config bitstream plus listing; converts times to timer periods; reserves NOP; reports state, action and period-register use against the engine size.
- **patsim:** cycle-accurate golden model (single edge only).
- **patcheck:** unreachable states, dead ends, index bounds, out-of-range next\_state on 16-state engines, lane ownership conflicts, ungated PUSH\_RX.
- **patload:** MicroPython plus PIO loader for the demo board, 1-bit and 4-bit host modes; recalibrates SAMPLE\_DLY and checks config by readback or CFG\_CRC.
- **examples/:** uart\_rx, uart\_tx, spi\_master\_m0 to m3, i2c\_master, ws2812, ps2\_rx, autobaud, onewire.
- **patc:** frozen.

## Protocols

| Protocol | Target | Status |
| --- | --- | --- |
| UART 8N1 RX and TX | Common baud rates, ±2% error | Must |
| SPI master modes 0–3 | f\_clk/4 full duplex; f\_clk/2 TX-only; transactions longer than the FIFO | Must |
| I2C master | 100 and 400 kHz within spec timing; start, address, ACK/NACK, data, repeated start, stop | Must |
| WS2812 TX, PS/2 RX, auto-baud (4 engines) | Demo programs | Should |
| 1-Wire | Demo program | Should, if time |
| Flexibility test: SWD (read a spare Pico’s IDCODE) | Written on the frozen RTL, documented as a protocol the chip wasn’t designed for; flexibility is the main judging criterion | Must |
| USB-LS RX, CRC offload, 10BASE-T TX | USB-LS and 10 Mbit Ethernet are Jane Street’s named stretch goals; USB-LS RX is first to unfreeze | Frozen stretch |
| 10BASE-T RX; I2C clock stretching and multi-master | | Non-goal |

## Verification

- **Unit:** cocotb per block; host link in 1-bit and 4-bit modes, with the dummy-nibble read timing.
- **Lockstep:** RTL in Verilator against patsim, cycle by cycle, with random programs and random lane stimulus.
- **Protocol:** every example against reference bus models that include pad and slave delays (10–25 ns). SPI runs at f\_clk/4 full duplex and f\_clk/2 TX-only, with a slow host to exercise RX back-pressure. UART runs with ±2% baud error and jitter. The I2C model checks the minimum times (tHD;STA, tSU;STA, tSU;STO, tBUF, tLOW, tHIGH, data hold) at 100 and 400 kHz, with rise and fall times at their spec maximums.
- **Formal (SymbiYosys):**
  - Active state below N\_STATES on every engine
  - FIFOs: no overflow or underflow when PUSH\_RX and POP\_TX are gated by RXF\_FULL and TXF\_EMPTY, pushes in flight included; flags set otherwise
  - A lane is driven only by its owner engine; a bound lane equals MSB AND drive\_reg; drive\_reg is 1 while its engine is stopped
  - Config writes are ignored while an engine runs
  - RUN low puts lanes in their stopped value within 3 cycles
  - CNT\_LAST with cnt-- exits a loop after exactly N iterations (and the same for CNT1)
- **Gate-level:** post-layout sims of UART RX and SPI master only.
- **FPGA:** bring-up before tapeout, host link through RP2350 PIO.
- The write-up includes the statement of AI tool use, design help received included.

## Limitations

- Full-duplex SPI tops out at 12.5 MHz; 25 MHz works TX-only or after per-board calibration.
- The host link runs at about 10 MHz, about 5 MB/s in 4-bit mode.
- The 16b timer covers 1.31 ms, so bit periods longer than that (below about 760 baud) need a counter loop.
- Timing resolution is one clock (20 ns); CAPTURE has no sub-cycle resolution.
- Two edges per state and one driven lane per action: wider branching or multi-lane updates cost extra states.
- I2C has no clock stretching and no multi-master arbitration; SCL high time includes the bus rise time.
- Config changes need the engine stopped; HOST\_FLAG is the only live control.
- Reduced engines (fallback ladder) have 16 states.
- IHP pad limits and latch-based config acceptance in the IHP flow are unconfirmed; the DFF fallback doubles config area.
- Without selection by Jane Street there is no competition silicon.

## Schedule

1. **21–27 Dec:** repo from the template (8×4 tiles, Apache-2.0); patsim and patasm; one-engine RTL with `cfg_store` in builds A and B. Synthesize one engine with its muxes and readback slice, and harden both builds through the Tiny Tapeout flow to measure runtime, latch acceptance and density. Lock the build, the fallback ladder rung and the readback decision.
2. **28 Dec–3 Jan:** all blocks RTL, unit tests, lockstep harness. Start the architecture and ISA docs from this spec.
3. **4–10 Jan:** integration, UART, SPI, I2C and auto-baud examples, formal, FPGA bring-up. RTL freeze on 10 Jan. Draft the verification write-up as results come in.
4. **11–15 Jan:** IHP hardening, precheck, GDS, gate-level sims; write the SWD program on the frozen RTL.
5. **16–18 Jan:** finish the write-up and the AI-use statement; submit on 17 Jan, with no planned work on 18 Jan.

## Open items

**Decided:** Verilog; Apache-2.0; CNT1 kept; SWD as the flexibility test (Must); HOST\_FLAG kept (SPI CS hold); auto-baud by 0x55 sync byte; no level shifter; shipping to the UK is covered by Tiny Tapeout’s worldwide shipping.

**Still open:**

- Does build A (latches) pass the IHP CMOS5L flow and precheck? The FAQ doesn’t cover latches. (Week-1 hardening run.)
- Is the SRAM edge table smaller than latches plus the edge mux, and does its address path close at 50 MHz? (Week-1 hardening of build B; the template’s CMOS5L SRAM example gives macro sizes.)
- What drive strength do the Tiny Tapeout IHP pads use? (Tiny Tapeout pinout docs; it sets the strongest I2C pull-up for 400 kHz.)
- Does config readback fit, or does CFG\_CRC replace it? (Week-1 synthesis; the threshold is 0.1 mm².)
- Will four engines harden within the 6-hour GitHub Actions limit? (Scale from the week-1 one-engine run.)
- Does the demo board firmware keep the RP2350 at 150 MHz (so /3 gives exactly 50 MHz), and are its host-link GPIOs consecutive for PIO? (Check the board files.)
- How many dummy nibbles does a host-link read need? (Set by host-link simulation.)
