import pytest

from helpers import load
from patbang.bus import Bench, SpiSlave

SCLK, MOSI, MISO, CS = 4, 5, 6, 7


def run_spi(tx, miso_bytes, d_out=0, d_in=0, tco=0, sdly=2, read_every=1, flag=None, cycles=None):
    chip, p = load("spi_master_m0.pat", subst={".sample_delay 2": f".sample_delay {sdly}"})
    b = Bench(chip, out_delay=d_out, in_delay=d_in)
    slv = b.add(SpiSlave(SCLK, MOSI, MISO, CS, miso_bytes, tco=tco))
    if flag is not None:
        chip.set_flag(1, flag)
    pending = list(tx)
    got = []
    t = 0
    limit = cycles or 200 + 60 * len(tx) * max(read_every, 1)
    while t < limit:
        while pending and chip.write_tx(1, pending[0]):
            pending.pop(0)
        b.step()
        t += 1
        if read_every and t % read_every == 0:
            while (w := chip.read_rx(1)) is not None:
                got.append(w)
        if flag is not None and not pending and len(slv.received) == len(tx):
            chip.set_flag(1, 0)
    while (w := chip.read_rx(1)) is not None:
        got.append(w)
    return chip, slv, got


def test_spi_full_duplex():
    tx = [0xA5, 0x3C, 0xFF, 0x00, 0x81, 0x7E]
    rx = [0x12, 0x34, 0x56, 0x78, 0x9A, 0xBC]
    chip, slv, got = run_spi(tx, rx)
    assert slv.received == tx
    assert got == rx
    assert chip.status()["overflow"][1] == 0


def test_spi_slow_host_no_overflow():
    """Host reads RX rarely: the engine must stall, not overflow."""
    tx = list(range(1, 11))
    rx = [0xF0 + i for i in range(10)]
    chip, slv, got = run_spi(tx, rx, read_every=400, cycles=6000)
    assert chip.status()["overflow"][1] == 0
    assert got == rx
    assert slv.received == tx


def test_spi_host_flag_holds_cs():
    tx = list(range(10))
    chip, slv, got = run_spi(tx, [0] * 10, flag=1, read_every=50, cycles=4000)
    assert slv.received == tx
    assert slv.cs_falls == 1


def sample_window(d_out, d_in, tco):
    ok = []
    for sdly in range(4):
        _, _, got = run_spi([0xA5, 0x5A, 0xC3], [0x96, 0x69, 0x3C],
                            d_out=d_out, d_in=d_in, tco=tco, sdly=sdly)
        if got == [0x96, 0x69, 0x3C]:
            ok.append(sdly)
    return ok


@pytest.mark.parametrize("d_out,d_in,tco", [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 2), (1, 0, 1), (0, 1, 1)])
def test_spi_sample_delay_calibrates(d_out, d_in, tco):
    """Pad plus slave delay up to 2 cycles (40 ns) leaves a working SAMPLE_DLY."""
    assert sample_window(d_out, d_in, tco)
