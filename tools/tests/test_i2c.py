import pytest

from helpers import load
from patbang.bus import Bench, I2CChecker, I2CSlave, Line, ns

SCL, SDA = 2, 3
FAST = {"T_SS = 6us, T_HQ = 2.5us, T_HD = 400ns, T_LO = 4.6us": "T_SS = 1.5us, T_HQ = 0.5us, T_HD = 400ns, T_LO = 1.1us"}


def word(data, start=0, ack=1, stop=0):
    return (start << 10) | (data << 2) | (ack << 1) | stop


def run(words, rate, read_data=()):
    chip, p = load("i2c_master.pat", subst=FAST if rate == 400_000 else None)
    rise = ns(1000) if rate == 100_000 else ns(300)
    lines = [Line(rise=rise, fall=ns(300)) for _ in range(8)]
    b = Bench(chip, out_delay=1, in_delay=1, lines=lines)
    chk = b.add(I2CChecker(SCL, SDA, rate))
    slv = b.add(I2CSlave(SCL, SDA, 0x50, read_data))
    pending = list(words)
    got = []
    limit = 20000 * len(words) * (4 if rate == 100_000 else 1)
    for _ in range(limit):
        while pending and chip.write_tx(2, pending[0]):
            pending.pop(0)
        b.step()
        while (w := chip.read_rx(2)) is not None:
            got.append(w)
        if not pending and len(got) == len(words):
            break
    b.step(2000)
    return chip, slv, chk, got, b


@pytest.mark.parametrize("rate", [100_000, 400_000])
def test_i2c_write_then_read(rate):
    words = [
        word(0x50 << 1, start=1),              # address, write
        word(0x12),                            # register
        word(0x50 << 1 | 1, start=1),          # repeated START, read
        word(0xFF, ack=0),                     # read, ACK
        word(0xFF, ack=1, stop=1),             # read, NACK, STOP
    ]
    chip, slv, chk, got, b = run(words, rate, read_data=[0xC3, 0x5A])
    assert slv.written == [0x12]
    acks = [w & 1 for w in got]
    data = [w >> 1 for w in got]
    assert acks[:3] == [0, 0, 0]              # slave ACKed address, data, address
    assert data[3:] == [0xC3, 0x5A]
    assert chk.log == ["S", "S", "P"]
    assert chk.violations == []
    assert b.lines[SCL].contention == 0
    assert chip.status()["overflow"][2] == 0


def test_i2c_nack_on_wrong_address():
    chip, slv, chk, got, b = run([word(0x21 << 1, start=1, stop=1)], 100_000)
    assert got[0] & 1 == 1
    assert chk.log == ["S", "P"]
    assert chk.violations == []
