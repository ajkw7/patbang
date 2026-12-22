# SPDX-License-Identifier: Apache-2.0
"""Host link protocol (see src/pb_host.v): builds the DI units for each
transaction and decodes the DO units read back. Transport-independent, so the
cocotb tests and patload share it."""

OP_WREG, OP_RREG, OP_WTX, OP_RRX, OP_STAT, OP_RCAP, OP_FLAG = range(7)

ADDR_ENGINE_EN, ADDR_LANE_EN, ADDR_CFG_CRC, ADDR_DBG_ENG = 0x410, 0x411, 0x412, 0x413
ADDR_CLEAR, ADDR_CRC_RESET = 0x414, 0x415


def crc16(c, value, nbits):
    for i in range(nbits - 1, -1, -1):
        fb = ((c >> 15) ^ (value >> i)) & 1
        c = ((c << 1) & 0xFFFF) ^ (0x1021 if fb else 0)
    return c


def cfg_crc(writes, c=0xFFFF):
    """CFG_CRC after the given (addr, data) writes, as pb_core computes it."""
    for a, d in writes:
        c = 0xFFFF if a == ADDR_CRC_RESET else crc16(c, (a << 16) | d, 32)
    return c


class Txn:
    """units: DI value per SCK rise. n_read: units to sample (after 1 dummy)."""

    def __init__(self, units, n_read=0, quad=False):
        self.units = units
        self.n_read = n_read
        self.quad = quad

    def words(self, samples):
        """Decode sampled DO units into 16-bit words."""
        per = 4 if self.quad else 16
        out = []
        for i in range(0, len(samples), per):
            v = 0
            for u in samples[i:i + per]:
                v = (v << (4 if self.quad else 1)) | (u & (0xF if self.quad else 1))
            out.append(v)
        return out


def _cmd(op, eng, quad):
    c = (quad << 7) | (op << 4) | (eng & 3)
    return [(c >> i) & 1 for i in range(7, -1, -1)]


def _word(v, quad):
    if quad:
        return [(v >> s) & 0xF for s in (12, 8, 4, 0)]
    return [(v >> i) & 1 for i in range(15, -1, -1)]


def write_reg(addr, words, quad=True):
    units = _cmd(OP_WREG, 0, quad) + _word(addr, quad)
    for w in words:
        units += _word(w, quad)
    return Txn(units, 0, quad)


def read_reg(addr, n=1, quad=True):
    return Txn(_cmd(OP_RREG, 0, quad) + _word(addr, quad), n * (4 if quad else 16), quad)


def write_tx(eng, words, quad=True):
    units = _cmd(OP_WTX, eng, quad)
    for w in words:
        units += _word(w, quad)
    return Txn(units, 0, quad)


def read_rx(eng, n, quad=True):
    """Count word plus n data words (n = count from a previous read, or 4)."""
    return Txn(_cmd(OP_RRX, eng, quad), (1 + n) * (4 if quad else 16), quad)


def status(quad=True):
    return Txn(_cmd(OP_STAT, 0, quad), 4 * (4 if quad else 16), quad)


def read_cap(eng, quad=True):
    return Txn(_cmd(OP_RCAP, eng, quad), 4 if quad else 16, quad)


def write_flag(eng, v, quad=True):
    return Txn(_cmd(OP_FLAG, eng, quad) + _word(v & 1, quad), 0, quad)


def decode_status(words):
    w0, w1, w2, w3 = words
    return {
        "badstate": [(w0 >> e) & 1 for e in range(4)],
        "underflow": [(w0 >> (4 + e)) & 1 for e in range(4)],
        "overflow": [(w0 >> (8 + e)) & 1 for e in range(4)],
        "lane_err": (w0 >> 12) & 1, "cfg_err": (w0 >> 13) & 1, "irq": (w0 >> 14) & 1,
        "irq_src": ((w1 >> 5) & 3, w1 & 31),
        "rx_count": [(w2 >> (4 * e)) & 7 for e in range(4)],
        "tx_count": [(w3 >> (4 * e)) & 7 for e in range(4)],
    }


def load_sequence(img, eng_mask, lane_mask):
    """All config writes for an image, in address order, then the enables.
    Returns (txns, expected CFG_CRC). Consecutive addresses go in one burst."""
    writes = [(0x415, 0)] + sorted(img.items()) + [(ADDR_LANE_EN, lane_mask), (ADDR_ENGINE_EN, eng_mask)]
    txns, run = [], []
    for a, d in writes:
        if run and a == run[0][0] + len(run):
            run.append((a, d))
        else:
            if run:
                txns.append(write_reg(run[0][0], [d for _, d in run]))
            run = [(a, d)]
    txns.append(write_reg(run[0][0], [d for _, d in run]))
    return txns, cfg_crc(writes)


def steps(t, lo=3, hi=2):
    """Pin events for one transaction, shared by every driver (cocotb, MicroPython):
    ("set", sck, cs, di, clocks) sets the pins and holds them `clocks` core cycles
    (a driver that can't go that fast just ignores clocks); ("sample",) reads DO.
    DO for data unit i is sampled just before the rise that follows the one that
    shifted it out, and the last unit is sampled without a further rise, so no
    extra RX word is popped."""
    yield ("set", 0, 0, 0, 3)
    hdr = len(t.units)
    units = t.units + [0] * t.n_read  # 1 dummy, then n_read - 1 more rises
    for r, u in enumerate(units):
        yield ("set", 0, 0, u, lo)
        if t.n_read and r >= hdr + 1:
            yield ("sample",)
        yield ("set", 1, 0, u, hi)
    if t.n_read:
        yield ("set", 0, 0, 0, lo)
        yield ("sample",)
    yield ("set", 0, 0, 0, 2)
    yield ("set", 0, 1, 0, 4)


def parse_image(lines):
    """Image text -> (img, engine_en, lane_en). patasm writes the enables as comments."""
    img, eng, lanes = {}, 0xF, 0xFF
    for line in lines:
        line = line.strip()
        if line.startswith("# engine_en"):
            eng = int(line.split()[2], 0)
        elif line.startswith("# lane_en"):
            lanes = int(line.split()[2], 0)
        line = line.split("#", 1)[0].strip()
        if line:
            a, v = line.split()
            img[int(a, 16)] = int(v, 16)
    return img, eng, lanes
