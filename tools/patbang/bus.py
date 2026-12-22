# SPDX-License-Identifier: Apache-2.0
"""Bus models for patsim: delays, wired lines and reference devices."""

from collections import deque

CLK_HZ = 40_000_000


def ns(t):
    """Cycles for t nanoseconds at CLK_HZ (rounded up)."""
    return -(-int(t * CLK_HZ) // 1_000_000_000)


class Line:
    """One wire: wired-AND of drivers, pull-up when released.

    fall/rise are transition times in cycles; rise applies only when the
    pull-up does the work (nobody drives 1).
    """

    def __init__(self, rise=0, fall=0):
        self.v = 1
        self.rise = rise
        self.fall = fall
        self.cnt = 0
        self.contention = 0

    def update(self, drivers):
        zeros = any(d == 0 for d in drivers)
        ones = any(d == 1 for d in drivers)
        if zeros and ones:
            self.contention += 1
        target = 0 if zeros else 1
        delay = self.fall if target == 0 else (0 if ones else self.rise)
        if target == self.v:
            self.cnt = 0
            return
        self.cnt += 1
        if self.cnt > delay:
            self.v = target
            self.cnt = 0


class Bench:
    """Chip plus devices. out_delay: chip pad to bus; in_delay: bus to chip pad (cycles)."""

    def __init__(self, chip, out_delay=0, in_delay=0, lines=None):
        self.chip = chip
        self.t = 0
        self.lines = lines or [Line() for _ in range(8)]
        self.outq = [deque([None] * out_delay) for _ in range(8)]
        self.inq = [deque([1] * in_delay) for _ in range(8)]
        self.devices = []

    def add(self, dev):
        self.devices.append(dev)
        return dev

    def step(self, n=1):
        for _ in range(n):
            self.chip.step(self.pins_for(self.chip.outputs()))

    def pins_for(self, drv):
        """Advance the bus one cycle given the chip's pad drives; return the chip's input pins."""
        if True:
            dev = [[] for _ in range(8)]
            for d in self.devices:
                for lane, v in d.drive(self.t).items():
                    dev[lane].append(v)
            for l in range(8):
                self.outq[l].append(drv[l])
                self.lines[l].update([self.outq[l].popleft()] + dev[l])
            for d in self.devices:
                d.observe(self.t, self)
            pins = []
            for l in range(8):
                self.inq[l].append(self.lines[l].v)
                pins.append(self.inq[l].popleft())
            self.t += 1
            return pins

    def level(self, lane):
        return self.lines[lane].v


class Edges:
    """Edge detector on bus lines, for devices."""

    def __init__(self, *lanes):
        self.lanes = lanes
        self.prev = {l: 1 for l in lanes}

    def update(self, bench):
        cur = {l: bench.level(l) for l in self.lanes}
        ev = {l: (self.prev[l], cur[l]) for l in self.lanes}
        self.prev = cur
        return cur, ev


# -- UART ---------------------------------------------------------------

class UartSource:
    """Sends 8N1 bytes at a (possibly wrong) baud rate."""

    def __init__(self, lane, baud, data, start=100, gap=0, stop_bits=None):
        self.lane = lane
        self.bit = CLK_HZ / baud
        self.frames = []
        t = start
        for i, b in enumerate(data):
            stop = 1 if stop_bits is None else stop_bits[i]
            bits = [0] + [(b >> k) & 1 for k in range(8)] + [stop]
            self.frames.append((t, bits))
            t += 10 * self.bit + gap
        self.end = t
        self.i = 0

    def drive(self, t):
        while self.i < len(self.frames) and t >= self.frames[self.i][0] + 10 * self.bit:
            self.i += 1
        if self.i < len(self.frames):
            t0, bits = self.frames[self.i]
            if t >= t0:
                return {self.lane: bits[int((t - t0) / self.bit)]}
        return {self.lane: 1}

    def observe(self, t, bench):
        pass


# -- SPI ----------------------------------------------------------------

class SpiSlave:
    """SPI slave, modes 0-3 (cpol, cpha). tco: cycles from the shifting edge
    (or CS fall in CPHA 0) to MISO change."""

    def __init__(self, sclk, mosi, miso, cs, tx, tco=0, mode=0):
        self.p = dict(sclk=sclk, mosi=mosi, miso=miso, cs=cs)
        self.tx = deque(tx)
        self.tco = tco
        self.cpol, self.cpha = (mode >> 1) & 1, mode & 1
        self.edges = Edges(sclk, cs)
        self.received = []
        self.sched = deque()  # (t, value)
        self.out = None
        self.byte = 0xFF
        self.bits = 0
        self.sr = 0
        self.cs_falls = 0
        self.unclocked = False

    def _next_byte(self):
        self.byte = self.tx.popleft() if self.tx else 0xFF

    def drive(self, t):
        while self.sched and self.sched[0][0] <= t:
            self.out = self.sched.popleft()[1]
        return {self.p["miso"]: self.out}

    def observe(self, t, bench):
        cur, ev = self.edges.update(bench)
        cs, sclk = self.p["cs"], self.p["sclk"]
        if ev[cs] == (1, 0):
            self.cs_falls += 1
            self.bits = 0
            self.sr = 0
            self._next_byte()
            self.unclocked = True
            if self.cpha == 0:
                self.sched.append((t + self.tco, (self.byte >> 7) & 1))
        elif ev[cs] == (0, 1):
            if self.unclocked:
                self.tx.appendleft(self.byte)  # loaded but never clocked out
                self.unclocked = False
            self.sched.append((t + self.tco, None))
        if cur[cs] != 0:
            return
        lead = ev[sclk] == (self.cpol, 1 - self.cpol)
        trail = ev[sclk] == (1 - self.cpol, self.cpol)
        sample_edge = lead if self.cpha == 0 else trail
        shift_edge = trail if self.cpha == 0 else lead
        if sample_edge:
            self.sr = ((self.sr << 1) | bench.level(self.p["mosi"])) & 0xFF
            self.bits += 1
            self.unclocked = False
            if self.bits == 8:
                self.received.append(self.sr)
        elif shift_edge:
            if self.bits == 8:
                self.bits = 0
                self._next_byte()
                self.unclocked = self.cpha == 0
            bit = (self.byte >> (7 - self.bits)) & 1
            self.sched.append((t + self.tco, bit))


# -- I2C ----------------------------------------------------------------

I2C_SPEC_NS = {  # minimum times in ns (UM10204)
    100_000: dict(t_hd_sta=4000, t_su_sta=4700, t_su_sto=4000, t_buf=4700, t_low=4700, t_high=4000),
    400_000: dict(t_hd_sta=600, t_su_sta=600, t_su_sto=600, t_buf=1300, t_low=1300, t_high=600),
}


class I2CSlave:
    """Slave with a 7-bit address. Writes are stored; reads return read_data."""

    def __init__(self, scl, sda, addr, read_data=(), hold=10):
        self.scl, self.sda = scl, sda
        self.addr = addr
        self.read_data = deque(read_data)
        self.hold = hold
        self.edges = Edges(scl, sda)
        self.mode = "idle"
        self.bits = 0
        self.sr = 0
        self.rw = 0
        self.byte = 0
        self.master_ack = False
        self.written = []
        self.log = []
        self.sched = deque()
        self.out = None

    def drive(self, t):
        while self.sched and self.sched[0][0] <= t:
            self.out = self.sched.popleft()[1]
        return {self.sda: self.out}

    def _set(self, t, v):
        self.sched.append((t + self.hold, v))

    def observe(self, t, bench):
        cur, ev = self.edges.update(bench)
        scl_hi = cur[self.scl] == 1 and ev[self.scl][0] == 1
        if scl_hi and ev[self.sda] == (1, 0):
            self.log.append("S")
            self.mode, self.bits, self.sr = "addr", 0, 0
            self.sched.clear()
            self.out = None
            return
        if scl_hi and ev[self.sda] == (0, 1):
            self.log.append("P")
            self.mode = "idle"
            self.sched.clear()
            self.out = None
            return
        if ev[self.scl] == (0, 1):
            sda = cur[self.sda]
            if self.mode in ("addr", "wdata"):
                self.sr = ((self.sr << 1) | sda) & 0xFF
                self.bits += 1
            elif self.mode == "rdata":
                self.bits += 1
            elif self.mode == "ack_in":
                self.master_ack = sda == 0
        elif ev[self.scl] == (1, 0):
            if self.mode in ("addr", "wdata") and self.bits == 8:
                if self.mode == "addr":
                    if self.sr >> 1 == self.addr:
                        self.rw = self.sr & 1
                        self.ack_kind = "addr"
                        self.mode = "ack_out"
                        self._set(t, 0)
                    else:
                        self.mode = "wait"
                else:
                    self.written.append(self.sr)
                    self.ack_kind = "w"
                    self.mode = "ack_out"
                    self._set(t, 0)
            elif self.mode == "ack_out":
                if self.ack_kind == "addr" and self.rw:
                    self._load_read(t)
                else:
                    self.mode, self.bits, self.sr = "wdata", 0, 0
                    self._set(t, None)
            elif self.mode == "rdata":
                if self.bits == 8:
                    self.mode = "ack_in"
                    self._set(t, None)
                else:
                    self._set(t, None if (self.byte >> (7 - self.bits)) & 1 else 0)
            elif self.mode == "ack_in":
                if self.master_ack:
                    self._load_read(t)
                else:
                    self.mode = "wait"
                    self._set(t, None)

    def _load_read(self, t):
        self.mode, self.bits = "rdata", 0
        self.byte = self.read_data.popleft() if self.read_data else 0xFF
        self._set(t, None if self.byte & 0x80 else 0)


class I2CChecker:
    """Checks UM10204 minimum times on the bus and logs START/STOP."""

    def __init__(self, scl, sda, rate):
        self.scl, self.sda = scl, sda
        self.spec = {k: ns(v) for k, v in I2C_SPEC_NS[rate].items()}
        self.edges = Edges(scl, sda)
        self.last = {}
        self.violations = []
        self.log = []

    def drive(self, t):
        return {}

    def _min(self, name, start_ev, t):
        if start_ev in self.last:
            d = t - self.last[start_ev]
            if d < self.spec[name]:
                self.violations.append((t, name, d, self.spec[name]))

    def observe(self, t, bench):
        cur, ev = self.edges.update(bench)
        scl_e, sda_e = ev[self.scl], ev[self.sda]
        if scl_e[0] == 1 and cur[self.scl] == 1 and sda_e == (1, 0):
            self.log.append("S")
            self._min("t_buf", "stop", t)
            if self.last.get("scl_rise", -1) > self.last.get("stop", -1):
                self._min("t_su_sta", "scl_rise", t)
            self.last["start"] = t
        elif scl_e[0] == 1 and cur[self.scl] == 1 and sda_e == (0, 1):
            self.log.append("P")
            self._min("t_su_sto", "scl_rise", t)
            self.last["stop"] = t
        elif sda_e[0] != sda_e[1] and scl_e == (1, 0):
            self.violations.append((t, "sda_with_scl_fall", 0, 1))
        if scl_e == (1, 0):
            self._min("t_high", "scl_rise", t)
            if self.last.get("start", -1) > self.last.get("scl_fall", -1):
                self._min("t_hd_sta", "start", t)
            self.last["scl_fall"] = t
        elif scl_e == (0, 1):
            self._min("t_low", "scl_fall", t)
            self.last["scl_rise"] = t


# -- UART sink, WS2812, PS/2 ------------------------------------------------

class UartSink:
    """Receives 8N1 from a line at a baud rate; records bytes and framing errors."""

    def __init__(self, lane, baud):
        self.lane = lane
        self.bit = CLK_HZ / baud
        self.edges = Edges(lane)
        self.start = None
        self.bytes = []
        self.framing = 0

    def drive(self, t):
        return {}

    def observe(self, t, bench):
        cur, ev = self.edges.update(bench)
        if self.start is None:
            if ev[self.lane] == (1, 0):
                self.start = t
                self.samples = []
            return
        k = len(self.samples)
        if t >= self.start + (k + 0.5) * self.bit:
            self.samples.append(cur[self.lane])
            if len(self.samples) == 10:
                b = sum(v << i for i, v in enumerate(self.samples[1:9]))
                if self.samples[0] != 0 or self.samples[9] != 1:
                    self.framing += 1
                self.bytes.append(b)
                self.start = None


class WS2812:
    """Decodes a WS2812 data line: high time decides the bit, low >= 50 us latches.
    Checks each phase against the datasheet (+-150 ns)."""

    T0H, T1H, T0L, T1L, TOL, RES = 400, 800, 850, 450, 150, 50_000

    def __init__(self, lane):
        self.lane = lane
        self.edges = Edges(lane)
        self.edges.prev[lane] = 0  # data line idles low
        self.last = 0
        self.level = 0
        self.bits = []
        self.frames = []
        self.violations = []
        self.pending = None  # (bit, high ns) waiting for its low time

    def drive(self, t):
        return {}

    def _ns(self, cycles):
        return cycles * 1e9 / CLK_HZ

    def _check(self, name, got, want):
        if abs(got - want) > self.TOL:
            self.violations.append((name, round(got), want))

    def observe(self, t, bench):
        cur, ev = self.edges.update(bench)
        e = ev[self.lane]
        if e == (0, 1):
            low = self._ns(t - self.last)
            if self.pending is not None:
                bit, _ = self.pending
                if low >= self.RES:
                    self._latch()
                else:
                    self._check("T1L" if bit else "T0L", low, self.T1L if bit else self.T0L)
                self.pending = None
            self.last = t
        elif e == (1, 0):
            high = self._ns(t - self.last)
            bit = 1 if high > 600 else 0
            self._check("T1H" if bit else "T0H", high, self.T1H if bit else self.T0H)
            self.bits.append(bit)
            self.pending = (bit, high)
            self.last = t
        elif cur[self.lane] == 0 and self.pending is not None and self._ns(t - self.last) >= self.RES:
            self.pending = None
            self._latch()

    def _latch(self):
        if self.bits:
            self.frames.append([sum(b << (7 - i) for i, b in enumerate(self.bits[k:k + 8]))
                                for k in range(0, len(self.bits), 8)])
        self.bits = []


class Ps2Device:
    """PS/2 device sending bytes to the host: open-drain CLK and DATA,
    11-bit frames (start, 8 data LSB first, odd parity, stop), clock period `period_us`."""

    def __init__(self, clk, dat, data, period_us=80, start_us=50, gap_us=300, bad_parity=()):
        self.clk, self.dat = clk, dat
        half = ns(period_us * 500)
        self.events = []  # (t, clk, dat) with None = released
        t = ns(start_us * 1000)
        for i, b in enumerate(data):
            par = 1 ^ (bin(b).count("1") & 1)
            if i in bad_parity:
                par ^= 1
            bits = [0] + [(b >> k) & 1 for k in range(8)] + [par, 1]
            for bit in bits:
                self.events.append((t, None, None if bit else 0))          # data set while CLK high
                self.events.append((t + half // 2, 0, None if bit else 0))  # CLK falls: host samples
                self.events.append((t + half // 2 + half, None, None if bit else 0))
                t += 2 * half
            self.events.append((t, None, None))
            t += ns(gap_us * 1000)
        self.end = t
        self.i = 0
        self.state = (None, None)

    def drive(self, t):
        while self.i < len(self.events) and self.events[self.i][0] <= t:
            self.state = self.events[self.i][1:]
            self.i += 1
        return {self.clk: self.state[0], self.dat: self.state[1]}

    def observe(self, t, bench):
        pass


# -- SWD target, 1-Wire device ------------------------------------------------

class SwdTarget:
    """SW-DP target answering DPIDR reads (ACK OK) and accepting DP writes.
    Samples SWDIO on SWCLK rising edges and drives it just after them. Any
    malformed request locks it out until a line reset, as real targets do."""

    def __init__(self, swclk, swdio, dpidr=0x0BC12477, tco=4):
        self.clk, self.io = swclk, swdio
        self.dpidr = dpidr
        self.tco = tco
        self.edges = Edges(swclk)
        self.ones = 0
        self.state = "reset"   # reset, idle, req, resp, lockout
        self.req = []
        self.out_bits = []
        self.sched = deque()
        self.out = None
        self.writes = []
        self.wbits = None

    def drive(self, t):
        while self.sched and self.sched[0][0] <= t:
            self.out = self.sched.popleft()[1]
        return {self.io: self.out}

    def observe(self, t, bench):
        cur, ev = self.edges.update(bench)
        if ev[self.clk] != (0, 1):
            return
        bit = bench.level(self.io)
        # what to drive after this rising edge
        nxt = self.out_bits.pop(0) if self.out_bits else None
        self.sched.append((t + self.tco, nxt))
        if getattr(self, "pending_write", False):
            self.wskip -= 1
            if self.wskip < 0:
                self.pending_write = False
                self.wbits = []
        if self.wbits is not None:
            self.wbits.append(bit)
            if len(self.wbits) == 34:  # trn already consumed: data 32 + parity + spare
                data = sum(b << i for i, b in enumerate(self.wbits[1:33]))
                self.writes.append(data)
                self.wbits = None
                self.state = "idle"
            return
        self.ones = self.ones + 1 if bit else 0
        if self.ones >= 50:
            self.state = "reset"
            self.out_bits = []
            return
        if self.state == "reset" and bit == 0:
            self.state = "idle"
        elif self.state == "idle" and bit == 1:
            self.state, self.req = "req", [1]
        elif self.state == "req":
            self.req.append(bit)
            if len(self.req) == 8:
                self._request()
        elif self.state == "resp" and not self.out_bits:
            self.state = "idle"

    def _request(self):
        start, apndp, rnw, a2, a3, par, stop, park = self.req
        if (apndp + rnw + a2 + a3) & 1 != par or stop != 0 or park != 1:
            self.state = "lockout"
            return
        ack = [1, 0, 0]  # OK, LSB first
        if rnw:
            data = [(self.dpidr >> i) & 1 for i in range(32)] if (apndp, a2, a3) == (0, 0, 0) else [0] * 32
            # after this edge: turnaround (released), then ACK, data, parity, turnaround
            self.out_bits = [None] + ack + data + [sum(data) & 1] + [None]
            self.state = "resp"
        else:
            # turnaround, ACK, turnaround, then the host's 32 data bits and parity
            self.out_bits = [None] + ack + [None]
            self.state = "resp"
            self.wskip = 4  # rising edges before the data: trn, ACK x3 (the 2nd trn is wbits[0])
            self.wbits = None
            self.pending_write = True


class OneWireDevice:
    """1-Wire slave answering a reset with presence and READ ROM (0x33) with its ROM.
    Checks the master's timing: reset low >= 480 us, write-0 low 60-120 us,
    write-1/read low 1-15 us."""

    def __init__(self, dq, rom=(0x28, 0xFF, 0x4C, 0x3A, 0x61, 0x16, 0x03, 0x9C)):
        self.dq = dq
        self.rom = list(rom)
        self.edges = Edges(dq)
        self.fell = None
        self.drives = deque()  # (t_from, t_to)
        self.own = False
        self.bits = []
        self.reading = []
        self.commands = []
        self.presences = 0
        self.violations = []
        self.slot_start = None

    def drive(self, t):
        while self.drives and self.drives[0][1] <= t:
            self.drives.popleft()
        self.own = bool(self.drives) and self.drives[0][0] <= t
        return {self.dq: 0 if self.own else None}

    def observe(self, t, bench):
        cur, ev = self.edges.update(bench)
        us = lambda c: c * 1e6 / CLK_HZ  # noqa: E731
        if ev[self.dq] == (1, 0) and not self.own:
            self.fell = t
            if self.reading:  # read slot: hold low for a 0 bit
                b = self.reading.pop(0)
                if b == 0:
                    self.drives.append((t, t + ns(30_000)))
            else:
                self.slot_start = t
        elif ev[self.dq] == (0, 1) and self.fell is not None:
            low = us(t - self.fell)
            self.fell = None
            if low >= 480 - 1:
                self.bits, self.reading = [], []
                self.presences += 1
                self.drives.append((t + ns(30_000), t + ns(150_000)))
            elif low > 470:
                self.violations.append(("reset", low))
            elif self.slot_start is not None:
                if 1 <= low <= 15:
                    bit = 1
                elif 60 <= low <= 120:
                    bit = 0
                else:
                    self.violations.append(("slot", low))
                    bit = 1
                self.slot_start = None
                self.bits.append(bit)
                if len(self.bits) == 8:
                    cmd = sum(b << i for i, b in enumerate(self.bits))
                    self.commands.append(cmd)
                    self.bits = []
                    if cmd == 0x33:
                        self.reading = [(byte >> i) & 1 for byte in self.rom for i in range(8)]
