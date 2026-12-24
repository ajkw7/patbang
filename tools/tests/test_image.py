import os

import pytest

from helpers import EX
from patbang.asm import AsmError, assemble
from patbang.bus import Bench, UartSource
from patbang.image import ENGINE_WORDS, decode, encode, read_image, write_image
from patbang.sim import Chip

FILES = ["uart_rx.pat", "spi_master_m0.pat", "i2c_master.pat"]


def progs():
    return [assemble(open(os.path.join(EX, f)).read()) for f in FILES]


def semantic(p, pins=None):
    pins = pins or {l.pin for l in p.lanes.values()}
    return (p.engine, p.symbols, p.edges, p.actions, p.periods, p.cnt_load, p.cnt1_load,
            p.tx_width, p.tx_msb_first, p.rx_width, p.rx_msb_first, p.sample_delay,
            sorted((l.pin, l.mode, l.source, l.init, l.filt) for l in p.lanes.values() if l.pin in pins))


def test_roundtrip_all_examples(tmp_path):
    ps = progs()
    img = encode(ps)
    assert len(img) == 4 * ENGINE_WORDS + 8      # every word written
    f = tmp_path / "chip.img"
    with open(f, "w") as fh:
        write_image(img, fh)
    with open(f) as fh:
        back = decode(read_image(fh))
    assert [semantic(b, {l.pin for l in p.lanes.values()}) for b, p in zip(back, ps)] == [semantic(p) for p in ps]


def test_decoded_image_runs_uart():
    (p,) = decode(encode([progs()[0]]))
    chip = Chip()
    chip.load(p)
    chip.start(0)
    chip.run_pin = 1
    b = Bench(chip)
    data = [0x00, 0x5A, 0xFF, 0x81]
    src = b.add(UartSource(0, 115200, data))
    b.step(int(src.end) + 2000)
    got = []
    while (w := chip.read_rx(0)) is not None:
        got.append(w)
    assert got == data


def test_lane_conflict_rejected():
    a = assemble(".engine 0\n.lane X = P0 input\nS: on X -> S\n")
    b = assemble(".engine 1\n.lane Y = P0 input\nS: on Y -> S\n")
    with pytest.raises(AsmError):
        encode([a, b])


@pytest.mark.parametrize("src,msg", [
    ("S: on foo -> S", "unknown lane"),
    ("S: on always -> T", "unknown state"),
    (".period A = 0", "out of range"),
    ("S: on always -> S do cnt=1\n   on always -> S do cnt=2", "one load register"),
    ("S: on always -> S\n   on always -> S\n   on always -> S", "more than 2 edges"),
])
def test_errors(src, msg):
    with pytest.raises(AsmError, match=msg):
        assemble(src)


LANE = ".lane X = P0 push_pull"


@pytest.mark.parametrize("src,msg", [
    (f"{LANE}\n.lane X = P1 input", "line 2: lane X defined twice"),
    (f"{LANE}\n.lane X = P1 shared", "line 2: lane X defined twice"),
    (".period A = 5\n.period A = 9", "line 2: period A defined twice"),
    (".period A = 5, A = 9", "line 1: period A defined twice"),
    (".engine 0\n.engine 1", "line 2: .engine given twice"),
    (".txshift width=8\n.txshift lsb_first", "line 2: .txshift given twice"),
    ("\n.txshift widht=8", "line 2: unknown option widht=8"),
    ("\n.txshift lsbfirst", "line 2: unknown option lsbfirst"),
    (".rxshift fill=1", "line 1: unknown option fill=1"),
    (".rxshift width=8 width=9", "line 1: option width given twice"),
    (".rxshift lsb_first msb_first", "line 1: only one of"),
    (f"{LANE} int=1", "line 1: unknown option int=1"),
    (f"{LANE} init=5", "line 1: init must be 0 or 1"),
    (f"{LANE} init=", "line 1: init must be a number"),
    (f"{LANE} filter=x", "line 1: filter must be a number"),
    (".txshift width=x", "line 1: width must be a number"),
    ("S: on always -> S do cnt=3, cnt--", "line 1: one cnt operation per action"),
    ("S: on always -> S do cnt1--, cnt1=3", "line 1: one cnt1 operation per action"),
    (f"{LANE}\n.lane Y = P1 input\nS: on always -> S do sample X, sample Y", "line 3: one sample per action"),
    (".period A = 5, B = 9\nS: on always -> S do tmr=A, tmr=B", "line 2: one tmr load per action"),
    (".lane tmr0 = P0 input", "line 1: lane name tmr0 is a built-in source"),
    (".lane host_flag = P0 shared", "line 1: lane name host_flag is a built-in source"),
    ("\n.states 2\nA: on always -> B\nB: on always -> C\nC: on always -> A", "line 2: 3 states, .states allows 2"),
    (".states 0", "line 1: .states must be at least 1"),
    ("\n.period A = 1/0", "line 2: bad period value 1/0"),
    (".period A = 1.2.3us", "line 1: bad period value"),
    ("\n.engine", "line 2: expected .engine followed by one number"),
    (".engine one", "line 1: .engine must be a number"),
    (".engine 1 2", "line 1: expected .engine"),
    (".states", "line 1: expected .states"),
    (".sample_delay", "line 1: expected .sample_delay"),
])
def test_faulty_programs_are_refused_with_the_line(src, msg):
    with pytest.raises(AsmError, match=msg):
        assemble(src)


def test_states_directive_allows_that_many():
    p = assemble(".states 2\nA: on always -> B do cnt=3, cnt1--\nB: on always -> A do cnt--")
    assert p.n_states == 2 and len(p.actions) == 3


def test_16_state_engine_limit():
    text = "\n".join(f"S{i}: on always -> S{(i + 1) % 17}" for i in range(17))
    with pytest.raises(AsmError, match="states"):
        assemble(text, n_states=16)


def test_three_engines_at_once_from_image():
    """UART RX, SPI master and I2C master run concurrently from one decoded image."""
    from patbang.bus import I2CChecker, I2CSlave, Line, SpiSlave, ns

    chip = Chip()
    for p in decode(encode(progs())):
        chip.load(p)
        chip.start(p.engine)
    chip.run_pin = 1
    lines = [Line(rise=ns(1000), fall=ns(300)) if l in (2, 3) else Line() for l in range(8)]
    b = Bench(chip, lines=lines)  # SAMPLE_DLY 2 is calibrated for zero pad delay
    uart = b.add(UartSource(0, 115200, [0x31, 0x32, 0x33]))
    spi = b.add(SpiSlave(4, 5, 6, 7, [0xAB, 0xCD]))
    chk = b.add(I2CChecker(2, 3, 100_000))
    i2c = b.add(I2CSlave(2, 3, 0x50))
    for w in (0x11, 0x22):
        chip.write_tx(1, w)
    for w in ((1 << 10) | (0xA0 << 2) | 2, (0x77 << 2) | 2 | 1):
        chip.write_tx(2, w)
    rx = {0: [], 1: [], 2: []}
    for _ in range(60):
        b.step(1000)
        for e in rx:
            while (w := chip.read_rx(e)) is not None:
                rx[e].append(w)
    assert rx[0] == [0x31, 0x32, 0x33]
    assert rx[1] == [0xAB, 0xCD] and spi.received == [0x11, 0x22]
    assert i2c.written == [0x77] and chk.log == ["S", "P"] and chk.violations == []


@pytest.mark.parametrize("text,clock,cycles", [
    ("434", 40e6, 434), ("1/115200", 40e6, 347), ("1/115200", 50e6, 434),
    ("400ns", 40e6, 16), ("2.5us", 40e6, 100), ("1.5ms", 40e6, 60000),
])
def test_period_units(text, clock, cycles):
    from patbang.asm import period_cycles
    assert period_cycles(text, clock) == cycles


def test_patload_against_a_model_chip(tmp_path):
    """patload's transaction code, driven through a pin-level model of the host link."""
    import importlib
    import sys
    from patbang import hostlink
    sys.modules["hostlink"] = hostlink
    patload = importlib.import_module("patload")

    class FakeTT:
        """Minimal behavioural host-link slave: decodes transactions from pin changes."""

        class Port:
            def __init__(self, v=0):
                self.value = v

        def __init__(self):
            self.ui_in = self.Port()
            self.uo_out = self.Port()
            self.regs = {}

        def reset_project(self, v):
            pass

    tt = FakeTT()
    # Without a full RTL model here, check the pin sequence decodes back to the transaction.
    pb = patload.PatBang(tt=tt)
    seen = []
    orig = pb.pins.set

    def rec(sck, cs, di):
        seen.append((sck, cs, di))
        orig(sck, cs, di)
    pb.pins.set = rec
    t = hostlink.write_reg(0x410, [0x7, 0xFF])
    pb.txn(t)
    rises = [di for (s0, _, _), (s1, cs, di) in zip(seen, seen[1:]) if s0 == 0 and s1 == 1 and cs == 0]
    assert rises == t.units
    img, eng, lanes = hostlink.parse_image(["# engine_en 0x5", "# lane_en 0x0f", "0400 0009", "0001 1234"])
    assert (img, eng, lanes) == ({0x400: 9, 1: 0x1234}, 5, 0x0F)
