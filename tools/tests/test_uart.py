import random

import pytest

from helpers import load
from patbang.bus import Bench, UartSource


@pytest.mark.parametrize("err", [-0.02, 0.0, 0.02])
def test_uart_rx_bytes(err):
    chip, p = load("uart_rx.pat")
    data = [random.Random(1).randrange(256) for _ in range(12)]
    data = [0x00, 0xFF, 0x55, 0xAA] + data
    b = Bench(chip)
    src = b.add(UartSource(0, 115200 * (1 + err), data))
    got = []
    while b.t < src.end + 2000:
        b.step(100)
        while (w := chip.read_rx(0)) is not None:
            got.append(w)
    assert got == data
    assert chip.status()["overflow"][0] == 0


def test_uart_framing_error_irq():
    chip, p = load("uart_rx.pat")
    b = Bench(chip)
    src = b.add(UartSource(0, 115200, [0x41, 0x42], stop_bits=[1, 0]))
    b.step(int(src.end) + 3000)
    assert chip.read_rx(0) == 0x41
    assert chip.read_rx(0) is None
    assert chip.irq == 1 and chip.irq_src == (0, p.state_names.index("STOP"))
