# SPDX-License-Identifier: Apache-2.0
"""patload: load and drive PATBANG from the Tiny Tapeout demo board (MicroPython).

Copy to the board:  tools/patload.py -> /patload.py
                    tools/patbang/hostlink.py -> /hostlink.py
                    your image from patasm (e.g. chip.img) -> /chip.img
Then in the REPL:

    import patload
    pb = patload.PatBang()          # selects tt_um_patbang, 40 MHz, reset
    pb.load("chip.img")             # writes every config word, checks CFG_CRC
    pb.run(True)
    pb.write_tx(1, [0xA5, 0x3C])    # SPI engine
    pb.read_rx(1)
    pb.status()

The host link is bit-banged through the SDK's ui_in/uo_out ports, so it is
slow (tens of kHz) but timing-free: the chip samples SCK with its own clock.
The SDK names below (DemoBoard, RPMode, shuttle, clock_project_PWM,
reset_project) come from the tt-micropython-firmware; check them against the
firmware on your board.
"""

import hostlink as hl


class TTPins:
    """ui_in / uo_out through the demo board SDK."""

    def __init__(self, tt):
        self.tt = tt
        self.run = 0
        self.dbg_sel = 0
        self.set(0, 1, 0)

    def set(self, sck, cs, di):
        self.tt.ui_in.value = sck | cs << 1 | self.run << 2 | self.dbg_sel << 3 | (di & 15) << 4

    def do(self):
        return (int(self.tt.uo_out.value) >> 4) & 15

    def irq(self):
        return int(self.tt.uo_out.value) & 1


class PatBang:
    def __init__(self, tt=None, clock_hz=40_000_000, quad=True):
        if tt is None:
            from ttboard.demoboard import DemoBoard
            from ttboard.mode import RPMode
            tt = DemoBoard.get()
            tt.mode = RPMode.ASIC_RP_CONTROL
            tt.shuttle.tt_um_patbang.enable()
            tt.clock_project_PWM(clock_hz)
        self.tt = tt
        self.quad = quad
        self.pins = TTPins(tt)
        self.reset()

    def reset(self):
        """Pulse rst_n. Config latches come up random: load again after this."""
        self.tt.reset_project(True)
        self.tt.reset_project(False)

    def txn(self, t):
        samples = []
        for ev in hl.steps(t):
            if ev[0] == "sample":
                samples.append(self.pins.do())
            else:
                self.pins.set(ev[1], ev[2], ev[3])
        return t.words(samples)

    # -- configuration ------------------------------------------------------
    def load(self, path):
        """Write an image from patasm and check CFG_CRC. Engines stay stopped (RUN low)."""
        with open(path) as f:
            img, eng, lanes = hl.parse_image(f)
        self.run(False)
        txns, crc = hl.load_sequence(img, eng, lanes)
        for t in txns:
            self.txn(t)
        got = self.read_reg(hl.ADDR_CFG_CRC)
        if got != crc:
            raise RuntimeError("CFG_CRC 0x%04x, expected 0x%04x: reload" % (got, crc))
        return crc

    def read_reg(self, addr, n=1):
        words = self.txn(hl.read_reg(addr, n, self.quad))
        return words[0] if n == 1 else words

    def write_reg(self, addr, *words):
        self.txn(hl.write_reg(addr, list(words), self.quad))

    # -- running --------------------------------------------------------------
    def run(self, on=True):
        self.pins.run = 1 if on else 0
        self.pins.set(0, 1, 0)

    def write_tx(self, eng, words):
        self.txn(hl.write_tx(eng, list(words), self.quad))

    def read_rx(self, eng):
        (count,) = self.txn(hl.read_rx(eng, 0, self.quad))
        if not count:
            return []
        return self.txn(hl.read_rx(eng, count, self.quad))[1:]

    def flag(self, eng, v):
        self.txn(hl.write_flag(eng, v, self.quad))

    def capture(self, eng):
        return self.txn(hl.read_cap(eng, self.quad))[0]

    def status(self):
        return hl.decode_status(self.txn(hl.status(self.quad)))

    def clear(self):
        self.write_reg(hl.ADDR_CLEAR, 1)
