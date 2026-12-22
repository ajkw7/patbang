# SPDX-License-Identifier: Apache-2.0
"""pb_core RTL in lockstep with patsim: lane pads, engine states, flags and
host FIFO results must match on every cycle."""

import os
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

from patbang.asm import assemble
from patbang.bus import Bench, I2CChecker, I2CSlave, Line, ns, SpiSlave, UartSource
from patbang.image import ENGINE_WORDS, LANE_BASE, decode, encode
from patbang.sim import Chip

EX = os.path.join(os.path.dirname(__file__), "..", "..", "examples")
FAST_I2C_SUBST = {"T_SS = 6us, T_HQ = 2.5us, T_HD = 400ns, T_LO = 4.6us": "T_SS = 1.5us, T_HQ = 0.5us, T_HD = 400ns, T_LO = 1.1us"}


def prog(name, subst=None):
    text = open(os.path.join(EX, name)).read()
    for a, b in (subst or {}).items():
        text = text.replace(a, b)
    return assemble(text)


class Lockstep:
    def __init__(self, dut, img, lines=None, out_delay=0, in_delay=0):
        self.dut = dut
        self.img = img
        self.sim = Chip()
        for p in decode(img):
            self.sim.load(p)
        self.bench = Bench(self.sim, out_delay, in_delay, lines)
        self.n = 0

    async def setup(self, eng_mask, lane_mask):
        d = self.dut
        cocotb.start_soon(Clock(d.clk, 25, unit="ns").start())
        for sig in (d.cfg_we, d.tx_we, d.rx_re, d.flag_we, d.run, d.cfg_addr, d.cfg_wdata,
                    d.tx_eng, d.tx_data, d.rx_eng, d.flag_eng, d.flag_val, d.rd_addr):
            sig.value = 0
        d.lane_in.value = 0xFF
        d.rst_n.value = 0
        await ClockCycles(d.clk, 5)
        d.rst_n.value = 1
        writes = sorted(self.img.items()) + [(0x410, eng_mask), (0x411, lane_mask)]
        for a, v in writes:
            await FallingEdge(d.clk)
            d.cfg_we.value = 1
            d.cfg_addr.value = a
            d.cfg_wdata.value = v
            await FallingEdge(d.clk)
            d.cfg_we.value = 0
            await ClockCycles(d.clk, 2)
        await ClockCycles(d.clk, 4)
        assert int(d.cfg_err.value) == 0
        for e in range(4):
            self.sim.engines[e].enabled = bool((eng_mask >> e) & 1)
        self.sim.lane_en = lane_mask
        self.set_run(1)

    def set_run(self, v):
        self.dut.run.value = v
        self.sim.run_pin = v

    def dump(self, e):
        r = getattr(self.dut.g_eng, "__getitem__")(e).g_on.eng
        se = self.sim.engines[e]
        p = se.prog
        lv = ([c.level() for c in self.sim.cond], [c.level() & (1 - c.prev) for c in self.sim.cond],
              [(1 - c.level()) & c.prev for c in self.sim.cond])
        print("RUN rtl", int(self.dut.run.value), int(self.dut.run_s1.value), int(self.dut.run_s2.value), "eng_en", self.dut.eng_en.value,
              "sim", self.sim.run_pin, self.sim.run_s1, self.sim.run_s2, [x.enabled for x in self.sim.engines])
        print("DUMP engine", e, "state", se.state, "sim edges", p.edges[se.state] if se.state < len(p.edges) else [])
        for sidx, n, a in (p.edges[se.state] if se.state < len(p.edges) else []):
            print("  sym", sidx, p.symbols[sidx], "val", se.sym(sidx, lv), [se.src(x, lv) for x in (p.symbols[sidx][0], p.symbols[sidx][3])])
        print("  rtl e0", hex(int(r.e0.value)), "e1", hex(int(r.e1.value)), "w0", hex(int(r.w0.value)), "w1", hex(int(r.w1.value)),
              "take", int(r.take0.value), int(r.take1.value), "srcv", hex(int(r.srcv.value)))
        sv = sum(se.src(i, lv) << i for i in range(34))
        print("  sim srcv", hex(sv), "sim pipe", se.pipe, "inflight", se.inflight, "sdly", p.sample_delay, "rxf", list(se.rxf))
        for sidx, n, a in (p.edges[se.state] if se.state < len(p.edges) else []):
            print("  sim act", a, p.actions[a])
        print("  rtl act", hex(int(r.act.value)), "pv", r.pv.value, "sv", r.sv.value, "land_p", r.land_p.value, "push_ok", r.push_ok.value, "rx_cnt", int(r.rx_cnt.value), "running", r.running.value)

    def rtl_drives(self):
        oe = int(self.dut.lane_oe.value)
        out = int(self.dut.lane_out.value)
        return [((out >> l) & 1) if (oe >> l) & 1 else None for l in range(8)]

    def compare(self):
        d, s = self.dut, self.sim
        where = f"cycle {self.n}"
        assert self.rtl_drives() == s.outputs(), f"{where}: pads {self.rtl_drives()} vs {s.outputs()}"
        st = int(d.dbg_state.value)
        assert [(st >> (5 * e)) & 31 for e in range(4)] == [e.state for e in s.engines], f"{where}: states"
        for e, se in enumerate(s.engines):
            if se.prog is None:
                continue
            r = getattr(d.g_eng, "__getitem__")(e).g_on.eng
            rtl = dict(tmr=int(r.tmr.value), cnt=int(r.cnt.value), cnt1=int(r.cnt1.value), txs=int(r.txs.value),
                       rxs=int(r.rxs.value), inflight=int(r.inflight.value), rxc=int(r.rx_cnt.value),
                       txc=int(r.tx_cnt.value), flag=int(r.host_flag.value))
            sim = dict(tmr=se.tmr, cnt=se.cnt, cnt1=se.cnt1, txs=se.txs, rxs=se.rxs, inflight=se.inflight,
                       rxc=len(se.rxf), txc=len(se.txf), flag=se.host_flag)
            assert rtl == sim, f"{where}: engine {e} regs rtl {rtl} sim {sim}"
        for l, c in enumerate(s.cond):
            rc = getattr(d.g_cond, "__getitem__")(l).c
            assert (int(rc.s1.value), int(rc.s2.value), int(rc.f.value), int(rc.prev.value)) == (c.s1, c.s2, c.f, c.prev), \
                f"{where}: conditioner {l}"
        flags = s.status()
        assert int(d.irq.value) == flags["irq"], where
        if flags["irq"]:
            ie, ist = s.irq_src
            assert int(d.irq_src.value) == (ie << 5 | ist), where
        assert int(d.lane_err.value) == flags["lane_err"], f"{where}: lane_err"
        for name in ("badstate", "underflow", "overflow"):
            v = int(getattr(d, name).value)
            assert [(v >> e) & 1 for e in range(4)] == flags[name], f"{where}: {name}"

    async def cycle(self, ops=None):
        d = self.dut
        ops = ops or {}
        await FallingEdge(d.clk)
        if os.environ.get("DBG_CYCLE") and self.n == int(os.environ["DBG_CYCLE"]):
            self.dump(int(os.environ.get("DBG_ENG", "0")))
        self.compare()
        if "run" in ops:
            self.set_run(ops.pop("run"))
        pins = self.bench.pins_for(self.sim.outputs())
        d.lane_in.value = sum(p << l for l, p in enumerate(pins))
        d.tx_we.value = "tx" in ops
        d.rx_re.value = "rx" in ops
        d.flag_we.value = "flag" in ops
        if "tx" in ops:
            d.tx_eng.value, d.tx_data.value = ops["tx"]
        if "rx" in ops:
            d.rx_eng.value = ops["rx"]
        if "flag" in ops:
            d.flag_eng.value, d.flag_val.value = ops["flag"]
        rtl = {}
        if "tx" in ops or "rx" in ops:
            await Timer(1, unit="ns")
            if "tx" in ops:
                rtl["tx"] = bool(int(d.tx_ready.value))
            if "rx" in ops:
                rtl["rx"] = int(d.rx_data.value) if int(d.rx_valid.value) else None
        await RisingEdge(d.clk)
        res = self.sim.step(pins, ops)
        assert rtl == res, f"cycle {self.n}: host ops rtl {rtl} vs sim {res}"
        self.n += 1
        return res


def lanes_of(*progs):
    return sum(1 << l.pin for p in progs for l in p.lanes.values() if not l.shared)


class Host:
    """Feeds TX words and reads RX words through host ops, one op of each kind per cycle."""

    def __init__(self, ls, eng, words, read_every=1):
        self.ls, self.eng = ls, eng
        self.pending = list(words)
        self.got = []
        self.read_every = read_every

    def ops(self, ops):
        sim_e = self.ls.sim.engines[self.eng]
        if self.pending and "tx" not in ops and len(sim_e.txf) < 4:
            ops["tx"] = (self.eng, self.pending[0])
        if "rx" not in ops and self.ls.n % self.read_every == 0 and sim_e.rxf:
            ops["rx"] = self.eng
        return ops

    def done(self, res, ops):
        if ops.get("tx", (None,))[0] == self.eng and res.get("tx"):
            self.pending.pop(0)
        if ops.get("rx") == self.eng and res.get("rx") is not None:
            self.got.append(res["rx"])


async def run_hosts(ls, hosts, cycles, until=None):
    for _ in range(cycles):
        ops = {}
        for h in hosts:
            ops = h.ops(ops)
        res = await ls.cycle(ops)
        for h in hosts:
            h.done(res, ops)
        if until and until():
            break


@cocotb.test()
async def uart_rx(dut):
    p = prog("uart_rx.pat")
    ls = Lockstep(dut, encode([p]))
    data = [0x00, 0xFF, 0x55, 0xA3]
    src = ls.bench.add(UartSource(0, 115200 * 1.02, data, start=20))
    await ls.setup(1, lanes_of(p))
    h = Host(ls, 0, [], read_every=100)
    await run_hosts(ls, [h], int(src.end) + 1500)
    assert h.got == data


@cocotb.test()
async def spi_master(dut):
    p = prog("spi_master_m0.pat")
    ls = Lockstep(dut, encode([p]))
    slv = ls.bench.add(SpiSlave(4, 5, 6, 7, [0x12, 0x34, 0x56, 0x78, 0x9A, 0xBC]))
    await ls.setup(2, lanes_of(p))
    h = Host(ls, 1, [0xA5, 0x3C, 0xFF, 0x00, 0x81, 0x7E], read_every=40)  # slow host
    await run_hosts(ls, [h], 1500)
    assert slv.received == [0xA5, 0x3C, 0xFF, 0x00, 0x81, 0x7E]
    assert h.got == [0x12, 0x34, 0x56, 0x78, 0x9A, 0xBC]


@cocotb.test()
async def spi_host_flag(dut):
    p = prog("spi_master_m0.pat")
    ls = Lockstep(dut, encode([p]))
    slv = ls.bench.add(SpiSlave(4, 5, 6, 7, list(range(8))))
    await ls.setup(2, lanes_of(p))
    await ls.cycle({"flag": (1, 1)})
    h = Host(ls, 1, list(range(8)), read_every=30)
    await run_hosts(ls, [h], 1500, until=lambda: len(slv.received) == 8)
    await ls.cycle({"flag": (1, 0)})
    await run_hosts(ls, [h], 100)
    assert slv.cs_falls == 1 and slv.received == list(range(8))


def i2c_words():
    w = lambda d, s=0, a=1, p=0: (s << 10) | (d << 2) | (a << 1) | p  # noqa: E731
    return [w(0xA0, s=1), w(0x12), w(0xA1, s=1), w(0xFF, a=0), w(0xFF, a=1, p=1)]


@cocotb.test()
async def i2c_master_400k(dut):
    p = prog("i2c_master.pat", {"T_SS = 6us, T_HQ = 2.5us, T_HD = 400ns, T_LO = 4.6us": "T_SS = 1.5us, T_HQ = 0.5us, T_HD = 400ns, T_LO = 1.1us"})
    lines = [Line(rise=ns(300), fall=ns(300)) if l in (2, 3) else Line() for l in range(8)]
    ls = Lockstep(dut, encode([p]), lines=lines, out_delay=1, in_delay=1)
    chk = ls.bench.add(I2CChecker(2, 3, 400_000))
    slv = ls.bench.add(I2CSlave(2, 3, 0x50, [0xC3, 0x5A]))
    await ls.setup(4, lanes_of(p))
    h = Host(ls, 2, i2c_words())
    await run_hosts(ls, [h], 9000, until=lambda: len(h.got) == 5)
    await run_hosts(ls, [h], 300)
    assert slv.written == [0x12]
    assert [w >> 1 for w in h.got[3:]] == [0xC3, 0x5A]
    assert chk.log == ["S", "S", "P"] and chk.violations == []


@cocotb.test()
async def three_engines(dut):
    ps = [prog("uart_rx.pat"), prog("spi_master_m0.pat"),
          prog("i2c_master.pat", {"T_SS = 6us, T_HQ = 2.5us, T_HD = 400ns, T_LO = 4.6us": "T_SS = 1.5us, T_HQ = 0.5us, T_HD = 400ns, T_LO = 1.1us"})]
    lines = [Line(rise=ns(300), fall=ns(300)) if l in (2, 3) else Line() for l in range(8)]
    ls = Lockstep(dut, encode(ps), lines=lines)
    ls.bench.add(UartSource(0, 115200, [0x31, 0x32], start=20))
    ls.bench.add(SpiSlave(4, 5, 6, 7, [0xAB, 0xCD]))
    i2c = ls.bench.add(I2CSlave(2, 3, 0x50))
    await ls.setup(7, lanes_of(*ps))
    hs = [Host(ls, 0, [], 50), Host(ls, 1, [0x11, 0x22], 50),
          Host(ls, 2, [(1 << 10) | (0xA0 << 2) | 2, (0x77 << 2) | 3], 50)]
    await run_hosts(ls, hs, 9500)
    assert hs[0].got == [0x31, 0x32] and hs[1].got == [0xAB, 0xCD] and i2c.written == [0x77]


class Noise:
    """Random lane drive: 0, 1 or released, changing now and then."""

    def __init__(self, rng):
        self.rng = rng
        self.v = [None] * 8

    def drive(self, t):
        for l in range(8):
            if self.rng.random() < 0.05:
                self.v[l] = self.rng.choice([0, 1, None, None])
        return dict(enumerate(self.v))

    def observe(self, t, bench):
        pass


def random_image(rng):
    img = {}
    for e in range(4):
        b = e << 8
        for w in range(ENGINE_WORDS):
            img[b | w] = 0
        for i in range(16):
            a, b2 = rng.randrange(36), rng.randrange(36)
            img[b | i] = a | rng.getrandbits(1) << 6 | b2 << 7 | rng.getrandbits(1) << 13 | rng.getrandbits(1) << 14
        for st in range(32):
            for k in range(2):
                valid = 1 if (st == 0 and k == 0) or rng.random() < 0.8 else 0
                img[b | (0x10 + 2 * st + k)] = valid | rng.randrange(16) << 1 | rng.randrange(8) << 5 | rng.randrange(16) << 10
        for i in range(16):
            v = rng.getrandbits(22)
            img[b | (0x50 + 2 * i)] = v & 0xFFFF
            img[b | (0x51 + 2 * i)] = v >> 16
        for i in range(4):
            img[b | (0x70 + i)] = rng.randrange(12)
        img[b | 0x74] = rng.randrange(6) | rng.randrange(6) << 8
        img[b | 0x75] = rng.randrange(16) | rng.getrandbits(1) << 4 | rng.randrange(16) << 8 | rng.getrandbits(1) << 12 | rng.randrange(4) << 14
    for l in range(8):
        img[LANE_BASE | l] = rng.getrandbits(8)
    return img


@cocotb.test()
async def fuzz(dut):
    seed = int(os.environ.get("FUZZ_SEED", "1"))
    cycles = int(os.environ.get("FUZZ_CYCLES", "4000"))
    rng = random.Random(seed)
    ls = Lockstep(dut, random_image(rng))
    ls.bench.add(Noise(rng))
    await ls.setup(0xF, rng.getrandbits(8))
    for _ in range(cycles):
        ops = {}
        if rng.random() < 0.3:
            ops["tx"] = (rng.randrange(4), rng.getrandbits(16))
        if rng.random() < 0.3:
            ops["rx"] = rng.randrange(4)
        if rng.random() < 0.05:
            ops["flag"] = (rng.randrange(4), rng.getrandbits(1))
        if rng.random() < 0.003:
            ops["run"] = 1 - ls.sim.run_pin
        await ls.cycle(ops)


@cocotb.test()
async def more_examples(dut):
    """UART TX, SPI modes 1-3, WS2812 and PS/2 RX, one after another, each in lockstep."""
    from patbang.bus import Ps2Device, UartSink, WS2812

    async def one(name, devices, words, cycles, eng, lines=None):
        p = prog(name)
        ls = Lockstep(dut, encode([p]), lines=lines)
        devs = [ls.bench.add(d) for d in devices]
        await ls.setup(1 << eng, lanes_of(p))
        h = Host(ls, eng, words, read_every=20)
        await run_hosts(ls, [h], cycles)
        return devs, h

    (sink,), _ = await one("uart_tx.pat", [UartSink(1, 115200)], [(0x5A << 1) | 0x200], 4000, 3)
    assert sink.bytes == [0x5A]
    for mode in (1, 2, 3):
        (slv,), h = await one(f"spi_master_m{mode}.pat", [SpiSlave(4, 5, 6, 7, [0x9C, 0x3E], mode=mode)],
                              [0x51, 0xE7], 300, 1)
        assert slv.received == [0x51, 0xE7] and h.got == [0x9C, 0x3E]
    (led,), _ = await one("ws2812.pat", [WS2812(1)], [0xC3, 0x0F], 3500, 3)
    assert led.frames == [[0xC3, 0x0F]] and led.violations == []
    lines = [Line(rise=ns(1000), fall=ns(100)) for _ in range(8)]
    dev = Ps2Device(0, 1, [0xA7], start_us=10)
    (_,), h = await one("ps2_rx.pat", [dev], [], int(dev.end) + 400, 3, lines=lines)
    assert [(w >> 1) & 0xFF for w in h.got] == [0xA7]


@cocotb.test()
async def four_engines(dut):
    ps = [prog("uart_rx.pat"), prog("spi_master_m0.pat"), prog("i2c_master.pat", FAST_I2C_SUBST), prog("uart_tx.pat")]
    lines = [Line(rise=ns(300), fall=ns(300)) if l in (2, 3) else Line() for l in range(8)]
    from patbang.bus import UartSink
    ls = Lockstep(dut, encode(ps), lines=lines)
    ls.bench.add(UartSource(0, 115200, [0x31], start=20))
    ls.bench.add(SpiSlave(4, 5, 6, 7, [0xAB]))
    i2c = ls.bench.add(I2CSlave(2, 3, 0x50))
    sink = ls.bench.add(UartSink(1, 115200))
    await ls.setup(0xF, 0xFF)
    hs = [Host(ls, 0, [], 50), Host(ls, 1, [0x11], 50),
          Host(ls, 2, [(1 << 10) | (0xA0 << 2) | 2, (0x77 << 2) | 3], 50), Host(ls, 3, [(0x4B << 1) | 0x200], 50)]
    await run_hosts(ls, hs, 6000)
    assert hs[0].got == [0x31] and hs[1].got == [0xAB] and i2c.written == [0x77] and sink.bytes == [0x4B]


@cocotb.test()
async def flexibility_examples(dut):
    """SWD (IDCODE read), 1-Wire (reset + READ ROM, first byte) and auto-baud
    (four engines sharing one input lane), each in lockstep."""
    from patbang import swd
    from patbang.bus import OneWireDevice, SwdTarget

    # SWD
    p = prog("swd_phy.pat")
    lines = [Line(rise=ns(100), fall=ns(10)) for _ in range(8)]
    ls = Lockstep(dut, encode([p]), lines=lines)
    ls.bench.add(SwdTarget(2, 3, dpidr=0x0BC12477))
    await ls.setup(1 << 2, lanes_of(p))
    bits, off = swd.connect_and_read_idcode()
    words = swd.pack(bits)
    h = Host(ls, 2, words, read_every=10)
    await run_hosts(ls, [h], len(words) * 16 * 40 + 400, until=lambda: len(h.got) == len(words))
    ack, data, par_ok = swd.decode_read(swd.unpack(h.got), off)
    assert (ack, data, par_ok) == (1, 0x0BC12477, True)

    # 1-Wire
    p = prog("onewire.pat")
    lines = [Line(rise=ns(1000), fall=ns(100)) for _ in range(8)]
    ls = Lockstep(dut, encode([p]), lines=lines)
    dev = ls.bench.add(OneWireDevice(1))
    await ls.setup(1 << 3, lanes_of(p))
    h = Host(ls, 3, [(0x33 << 1) | 1, 0xFF << 1], read_every=100)
    await run_hosts(ls, [h], ns(3_000_000), until=lambda: len(h.got) == 2)
    assert h.got[0] & 1 == 0 and (h.got[1] >> 1) & 0xFF == dev.rom[0] and dev.violations == []

    # Auto-baud
    ps = [prog(f"autobaud_{r}.pat") for r in (9600, 19200, 57600, 115200)]
    ls = Lockstep(dut, encode(ps))
    ls.bench.add(UartSource(0, 57600, [0x55], start=20))
    await ls.setup(0xF, lanes_of(*ps))
    hs = [Host(ls, e, [], 100) for e in range(4)]
    await run_hosts(ls, hs, ns(200_000))
    assert hs[2].got == [0x55]
