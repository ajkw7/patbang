# SPDX-License-Identifier: Apache-2.0
"""End-to-end tests of tt_um_patbang through its pins: load programs over the
host link, run UART, SPI and I2C engines against bus models, read results
back over the host link. Also runs as a gate-level test (GATES=yes)."""

import os
import sys

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
from patbang import hostlink as hl  # noqa: E402
from patbang.asm import assemble  # noqa: E402
from patbang.bus import Bench, I2CChecker, I2CSlave, Line, ns, SpiSlave, UartSource  # noqa: E402
from patbang.image import encode  # noqa: E402

EX = os.path.join(os.path.dirname(__file__), "..", "examples")
FAST_I2C = {"T_SS = 6us, T_HQ = 2.5us, T_HD = 400ns, T_LO = 4.6us": "T_SS = 1.5us, T_HQ = 0.5us, T_HD = 400ns, T_LO = 1.1us"}


def prog(name, subst=None):
    text = open(os.path.join(EX, name)).read()
    for a, b in (subst or {}).items():
        text = text.replace(a, b)
    return assemble(text)


class Host:
    """Drives ui_in like the demo board's RP2350: SCK low `lo` and high `hi` clocks."""

    def __init__(self, dut, lo=3, hi=2):
        self.dut, self.lo, self.hi = dut, lo, hi
        self.sck, self.cs, self.run, self.dbg_sel, self.di = 0, 1, 0, 0, 0
        self.apply()

    def apply(self):
        self.dut.ui_in.value = self.sck | self.cs << 1 | self.run << 2 | self.dbg_sel << 3 | (self.di & 15) << 4

    def do(self):
        return (int(self.dut.uo_out.value) >> 4) & 15

    async def txn(self, t):
        samples = []
        await FallingEdge(self.dut.clk)
        for ev in hl.steps(t, self.lo, self.hi):
            if ev[0] == "sample":
                samples.append(self.do())
            else:
                _, self.sck, self.cs, self.di, clocks = ev
                self.apply()  # pins change at a falling clock edge and hold `clocks` cycles
                for _ in range(clocks):
                    await FallingEdge(self.dut.clk)
        return t.words(samples)

    async def read_rx(self, eng, quad=True):
        (count,) = await self.txn(hl.read_rx(eng, 0, quad))
        if count == 0:
            return []
        words = await self.txn(hl.read_rx(eng, count, quad))
        assert words[0] == count
        return words[1:]


async def bus_loop(dut, bench):
    """Every clock: pad drives -> bus models -> lane inputs."""
    while True:
        await FallingEdge(dut.clk)
        oe, out = int(dut.uio_oe.value), int(dut.uio_out.value)
        drv = [((out >> l) & 1) if (oe >> l) & 1 else None for l in range(8)]
        pins = bench.pins_for(drv)
        dut.uio_in.value = sum(p << l for l, p in enumerate(pins))


async def start(dut):
    cocotb.start_soon(Clock(dut.clk, 25, unit="ns").start())
    dut.ena.value = 1
    dut.uio_in.value = 0xFF
    host = Host(dut)
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 5)
    return host


@cocotb.test()
async def test_reset_lanes_are_inputs(dut):
    await start(dut)
    assert int(dut.uio_oe.value) == 0
    assert int(dut.uo_out.value) & 0xF0 == 0


@cocotb.test()
async def test_load_and_run_three_protocols(dut):
    host = await start(dut)
    ps = [prog("uart_rx.pat"), prog("spi_master_m0.pat"), prog("i2c_master.pat", FAST_I2C)]
    lane_mask = sum(1 << l.pin for p in ps for l in p.lanes.values() if not l.shared)
    txns, crc = hl.load_sequence(encode(ps), 0b0111, lane_mask)
    for t in txns:
        await host.txn(t)

    # CFG_CRC, enables: quad read, then 1-bit read
    assert await host.txn(hl.read_reg(hl.ADDR_ENGINE_EN, 3)) == [0b0111, lane_mask, crc]
    assert await host.txn(hl.read_reg(hl.ADDR_CFG_CRC, 1, quad=False)) == [crc]

    lines = [Line(rise=ns(300), fall=ns(300)) if l in (2, 3) else Line() for l in range(8)]
    bench = Bench(None, lines=lines)
    bench.add(UartSource(0, 115200, [0x4F, 0x4B], start=200))
    spi = bench.add(SpiSlave(4, 5, 6, 7, [0xAB, 0xCD]))
    chk = bench.add(I2CChecker(2, 3, 400_000))
    i2c = bench.add(I2CSlave(2, 3, 0x50, [0x99]))
    cocotb.start_soon(bus_loop(dut, bench))

    host.run = 1
    host.apply()
    await host.txn(hl.write_tx(1, [0x11, 0x22], quad=False))
    w = lambda d, s=0, a=1, p=0: (s << 10) | (d << 2) | (a << 1) | p  # noqa: E731
    await host.txn(hl.write_tx(2, [w(0xA0, s=1), w(0x5A), w(0xA1, s=1), w(0xFF, a=1, p=1)]))
    await ClockCycles(dut.clk, 12000)

    assert await host.read_rx(0) == [0x4F, 0x4B]
    assert await host.read_rx(1, quad=False) == [0xAB, 0xCD]
    assert spi.received == [0x11, 0x22]
    i2c_rx = await host.read_rx(2)
    assert [x & 1 for x in i2c_rx[:3]] == [0, 0, 0]          # ACKs
    assert i2c_rx[3] >> 1 == 0x99
    assert i2c.written == [0x5A]
    assert chk.log == ["S", "S", "P"] and chk.violations == []

    st = hl.decode_status(await host.txn(hl.status()))
    assert st["overflow"] == [0] * 4 and st["underflow"] == [0, 0, 0, 0]
    assert st["lane_err"] == 0 and st["cfg_err"] == 0
    assert st["rx_count"] == [0] * 4 and st["tx_count"] == [0] * 4


@cocotb.test()
async def test_irq_and_clear(dut):
    """UART framing error raises IRQ (uo_out[0]); STATUS shows the source; 0x414 clears it."""
    host = await start(dut)
    p = prog("uart_rx.pat")
    txns, _ = hl.load_sequence(encode([p]), 0b0001, 0b1)
    for t in txns:
        await host.txn(t)
    bench = Bench(None)
    bench.add(UartSource(0, 115200, [0x41], start=100, stop_bits=[0]))
    cocotb.start_soon(bus_loop(dut, bench))
    host.run = 1
    host.apply()
    await ClockCycles(dut.clk, 5500)
    assert int(dut.uo_out.value) & 1 == 1
    st = hl.decode_status(await host.txn(hl.status()))
    assert st["irq"] == 1 and st["irq_src"] == (0, p.state_names.index("STOP"))
    await host.txn(hl.write_reg(hl.ADDR_CLEAR, [1]))
    await ClockCycles(dut.clk, 5)
    assert int(dut.uo_out.value) & 1 == 0


@cocotb.test()
async def test_slow_irregular_host(dut):
    """A slow bit-banged host (like patload in MicroPython) works too."""
    host = await start(dut)
    host.lo, host.hi = 23, 17
    p = prog("uart_rx.pat")
    txns, crc = hl.load_sequence(encode([p]), 0b0001, 0b1)
    for t in txns[:3]:
        await host.txn(t)
    host.lo, host.hi = 5, 41
    for t in txns[3:]:
        await host.txn(t)
    assert await host.txn(hl.read_reg(hl.ADDR_ENGINE_EN, 3, quad=False)) == [1, 1, crc]
