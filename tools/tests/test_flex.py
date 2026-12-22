"""Auto-baud, 1-Wire and the SWD flexibility test, on patsim."""

import os

import pytest

from patbang import swd
from patbang.asm import assemble
from patbang.bus import Bench, Line, OneWireDevice, SwdTarget, UartSource, ns
from patbang.sim import Chip

EX = os.path.join(os.path.dirname(__file__), "..", "..", "examples")
RATES = [9600, 19200, 57600, 115200]


def chip_with(*files):
    chip = Chip()
    for f in files:
        p = assemble(open(os.path.join(EX, f)).read())
        chip.load(p)
        chip.start(p.engine)
    chip.run_pin = 1
    return chip


@pytest.mark.parametrize("baud", RATES)
def test_autobaud_picks_the_right_rate(baud):
    chip = chip_with(*[f"autobaud_{r}.pat" for r in RATES])
    b = Bench(chip)
    src = b.add(UartSource(0, baud * 1.01, [0x55, 0x55]))
    got = {e: [] for e in range(4)}
    winner = None
    while b.t < src.end + 20_000 and winner is None:
        b.step(200)
        for e in range(4):
            while (w := chip.read_rx(e)) is not None:
                got[e].append(w)
                if w == 0x55 and winner is None:
                    winner = e
    assert winner is not None and RATES[winner] == baud, got


def run_swd(bits, target, cycles_per_word=1300):
    chip = chip_with("swd_phy.pat")
    lines = [Line(rise=ns(100), fall=ns(10)) for _ in range(8)]
    b = Bench(chip, lines=lines)
    b.add(target)
    words, rx = swd.pack(bits), []
    pending = list(words)
    for _ in range(len(words) * cycles_per_word // 100 + 50):
        while pending and chip.write_tx(2, pending[0]):
            pending.pop(0)
        b.step(100)
        while (w := chip.read_rx(2)) is not None:
            rx.append(w)
    assert len(rx) == len(words)
    assert b.lines[3].contention == 0
    return swd.unpack(rx)


def test_swd_reads_idcode():
    bits, off = swd.connect_and_read_idcode()
    tgt = SwdTarget(2, 3, dpidr=0x0BC12477)
    ack, data, par_ok = swd.decode_read(run_swd(bits, tgt), off)
    assert (ack, data, par_ok) == (1, 0x0BC12477, True)


def test_swd_write_then_read():
    bits, off = swd.connect_and_read_idcode()
    bits += swd.write_bits(0, 0x0, 0x0000001E) + swd.IDLE  # ABORT: clear sticky errors
    off2 = len(bits)
    bits += swd.read_bits(0, 0x0) + swd.IDLE
    tgt = SwdTarget(2, 3, dpidr=0x2BA01477)
    rx = run_swd(bits, tgt)
    assert swd.decode_read(rx, off)[:2] == (1, 0x2BA01477)
    assert tgt.writes == [0x1E]
    assert swd.decode_read(rx, off2)[:2] == (1, 0x2BA01477)


def test_swd_bad_request_gets_no_ack():
    bits = swd.LINE_RESET + swd.IDLE
    off = len(bits)
    bad = swd.read_bits(0, 0)
    bad[5] ^= 1  # wrong parity
    bits += bad + swd.IDLE
    ack, _, _ = swd.decode_read(run_swd(bits, SwdTarget(2, 3)), off)
    assert ack == 0b111  # nobody drives: line floats high


def test_onewire_read_rom():
    chip = chip_with("onewire.pat")
    lines = [Line(rise=ns(1000), fall=ns(100)) for _ in range(8)]
    b = Bench(chip, lines=lines)
    dev = b.add(OneWireDevice(1))
    pending = [(0x33 << 1) | 1] + [(0xFF << 1)] * 8
    rx = []
    for _ in range(1000):
        while pending and chip.write_tx(3, pending[0]):
            pending.pop(0)
        b.step(ns(10_000))
        while (w := chip.read_rx(3)) is not None:
            rx.append(w)
    assert dev.presences == 1 and dev.commands[0] == 0x33
    assert rx[0] & 1 == 0                       # presence seen
    assert [(w >> 1) & 0xFF for w in rx[1:]] == dev.rom
    assert dev.violations == []


def test_onewire_no_device():
    chip = chip_with("onewire.pat")
    b = Bench(chip)
    chip.write_tx(3, (0xCC << 1) | 1)
    b.step(ns(2_000_000))
    assert chip.read_rx(3) & 1 == 1             # no presence pulse
