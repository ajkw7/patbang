"""UART TX, SPI modes 0-3, WS2812, PS/2 and all four engines at once, on patsim."""

import pytest

from helpers import load
from patbang.asm import assemble
from patbang.bus import (Bench, I2CChecker, I2CSlave, Line, Ps2Device, SpiSlave, UartSink,
                         UartSource, WS2812, ns)
from patbang.sim import Chip

import os

EX = os.path.join(os.path.dirname(__file__), "..", "..", "examples")


def feed(chip, eng, pending):
    while pending and chip.write_tx(eng, pending[0]):
        pending.pop(0)


def drain(chip, eng, out):
    while (w := chip.read_rx(eng)) is not None:
        out.append(w)


def uart_word(b):
    return (b << 1) | 0x200


def test_uart_tx():
    chip, p = load("uart_tx.pat")
    b = Bench(chip)
    sink = b.add(UartSink(1, 115200))
    data = [0x55, 0x00, 0xFF, 0x41, 0x0D]
    pending = [uart_word(x) for x in data]
    for _ in range(60):
        feed(chip, 3, pending)
        b.step(1000)
    assert sink.bytes == data and sink.framing == 0


@pytest.mark.parametrize("mode", [0, 1, 2, 3])
@pytest.mark.parametrize("d_out,d_in,tco", [(0, 0, 0), (1, 0, 1)])
def test_spi_modes(mode, d_out, d_in, tco):
    sdly = 2 if (d_out, d_in, tco) == (0, 0, 0) else 3
    chip, p = load(f"spi_master_m{mode}.pat", subst={".sample_delay 2": f".sample_delay {sdly}"})
    b = Bench(chip, out_delay=d_out, in_delay=d_in)
    tx = [0xA5, 0x3C, 0x81, 0x7E, 0x00, 0xFF]
    rx = [0x12, 0x34, 0x56, 0x78, 0x9A, 0xBC]
    slv = b.add(SpiSlave(4, 5, 6, 7, rx, tco=tco, mode=mode))
    got, pending = [], list(tx)
    for _ in range(1200):
        feed(chip, 1, pending)
        b.step()
        drain(chip, 1, got)
    assert slv.received == tx
    assert got == rx
    assert slv.cs_falls == 1  # back to back, one transaction
    assert b.level(4) == (mode >> 1)  # SCLK idles at CPOL


def test_ws2812_frame():
    chip, p = load("ws2812.pat")
    b = Bench(chip)
    led = b.add(WS2812(1))
    frame = [0x10, 0x80, 0xFF, 0x00, 0x5A, 0xA5]  # two LEDs, GRB
    pending = list(frame)
    for _ in range(400):
        feed(chip, 3, pending)
        b.step(100)
    assert led.frames == [frame]
    assert led.violations == []


def test_ps2_rx():
    chip, p = load("ps2_rx.pat")
    lines = [Line(rise=ns(1000), fall=ns(100)) for _ in range(8)]
    b = Bench(chip, lines=lines)
    data = [0x1C, 0xF0, 0x1C, 0x5A]
    dev = b.add(Ps2Device(0, 1, data, bad_parity=(3,)))
    got = []
    while b.t < dev.end + ns(200_000):
        b.step(1000)
        drain(chip, 3, got)
    frames = [((w >> 1) & 0xFF, (w >> 9) & 1, w & 1, (w >> 10) & 1) for w in got]
    assert [f[0] for f in frames] == data
    assert all(f[2] == 0 and f[3] == 1 for f in frames)        # start, stop
    ok = [(bin(d).count("1") + par) & 1 == 1 for d, par, _, _ in frames]
    assert ok == [True, True, True, False]                      # host spots the bad parity


def test_ps2_timeout_resyncs():
    chip, p = load("ps2_rx.pat")
    lines = [Line(rise=ns(1000), fall=ns(100)) for _ in range(8)]
    b = Bench(chip, lines=lines)
    dev = b.add(Ps2Device(0, 1, [0x33]))
    dev.events = dev.events[:12]  # device stops after 4 bits
    b.step(ns(3_000_000))
    assert chip.irq == 1 and chip.engines[3].state == 0
    assert chip.read_rx(3) is None


def test_four_engines_at_once():
    """UART RX, SPI, I2C and UART TX on all 8 lanes and all 4 engines."""
    chip = Chip()
    progs = {}
    for f in ("uart_rx.pat", "spi_master_m0.pat", "i2c_master.pat", "uart_tx.pat"):
        progs[f] = assemble(open(os.path.join(EX, f)).read())
        chip.load(progs[f])
        chip.start(progs[f].engine)
    chip.run_pin = 1
    lines = [Line(rise=ns(1000), fall=ns(300)) if l in (2, 3) else Line() for l in range(8)]
    b = Bench(chip, lines=lines)
    b.add(UartSource(0, 115200, [0x48, 0x49]))
    spi = b.add(SpiSlave(4, 5, 6, 7, [0xC0, 0xDE]))
    chk = b.add(I2CChecker(2, 3, 100_000))
    i2c = b.add(I2CSlave(2, 3, 0x50))
    sink = b.add(UartSink(1, 115200))
    pend = {1: [0x01, 0x02], 2: [(1 << 10) | (0xA0 << 2) | 2, (0x42 << 2) | 3], 3: [uart_word(0x4F), uart_word(0x4B)]}
    got = {0: [], 1: [], 2: []}
    for _ in range(120):
        for e, ws in pend.items():
            feed(chip, e, ws)
        b.step(500)
        for e in got:
            drain(chip, e, got[e])
    assert got[0] == [0x48, 0x49]
    assert got[1] == [0xC0, 0xDE] and spi.received == [0x01, 0x02]
    assert i2c.written == [0x42] and chk.violations == [] and [w & 1 for w in got[2]] == [0, 0]
    assert sink.bytes == [0x4F, 0x4B]
