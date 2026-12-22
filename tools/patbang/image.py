# SPDX-License-Identifier: Apache-2.0
"""patasm back end: encode Programs into the chip's config image, and decode it.

Config address space (16-bit words, written with WRITE_REG):

  engine e, word w:  addr = (e << 8) | w
    0x00-0x0F  symbols      [5:0] srcA [6] invA [12:7] srcB [13] invB [14] op (1 = OR)
    0x10-0x4F  edges        word 0x10 + 2*state + edge:
                            [0] valid [4:1] symbol [9:5] next [13:10] action
    0x50-0x6F  actions      word 0x50 + 2*a = bits [15:0], 0x51 + 2*a = bits [23:16]
    0x70-0x73  periods      raw = N - 1 (TMR_ZERO N cycles after the load)
    0x74       counters     [7:0] CNT0 load [15:8] CNT1 load
    0x75       shift        [3:0] TX width-1 [4] TX MSB first
                            [11:8] RX width-1 [12] RX MSB first [15:14] SAMPLE_DLY
  lane l:            addr = 0x400 | l
                            [1:0] mode (0 input, 1 push-pull, 2 open-drain)
                            [2] source TX_SHIFT_MSB [4:3] owner [5] INIT [7:6] filter (0,1,2,4)

Action word (24b): [0] DRV_EN [3:1] DRV_PIN [5:4] DRV_VAL (0, 1, release, TX MSB)
  [6] SIN_EN [9:7] SIN_LANE [10] SOUT [11] PUSH_RX [12] POP_TX [13] TMR_LD [15:14] TMR_SEL
  [17:16] CNT_OP [19:18] CNT1_OP (0 none, 1 load, 2 decrement) [20] CAPTURE [21] IRQ
  [22] CRC [23] CRC_SRC

Latches power up random, so an image writes every word of every engine.
"""

from .asm import NOP, Action, AsmError, Lane, Program

ENGINE_WORDS = 0x76
LANE_BASE = 0x400
MODES = ["input", "push_pull", "open_drain"]
FILTERS = [0, 1, 2, 4]
DRV_VALS = [0, 1, "rel", "tx"]
CNT_OPS = [None, "load", "dec", None]  # 3 = none


def eaddr(e, w):
    return (e << 8) | w


# -- fields ---------------------------------------------------------------

def enc_symbol(s):
    a, ia, op, b, ib = s
    return a | ia << 6 | b << 7 | ib << 13 | (op == "or") << 14


def dec_symbol(v):
    return (v & 63, (v >> 6) & 1, "or" if (v >> 14) & 1 else "and", (v >> 7) & 63, (v >> 13) & 1)


def enc_edge(sym, nxt, act):
    return 1 | sym << 1 | nxt << 5 | act << 10


def dec_edge(v):
    if not v & 1:
        return None
    return ((v >> 1) & 15, (v >> 5) & 31, (v >> 10) & 15)


def enc_action(a):
    v = 0
    if a.drv is not None:
        v |= 1 | a.drv[0] << 1 | DRV_VALS.index(a.drv[1]) << 4
    if a.sin is not None:
        v |= 1 << 6 | a.sin << 7
    v |= a.sout << 10 | a.push << 11 | a.pop << 12
    if a.tmr is not None:
        v |= 1 << 13 | a.tmr << 14
    v |= CNT_OPS.index(a.cnt) << 16 | CNT_OPS.index(a.cnt1) << 18
    v |= a.capture << 20 | a.irq << 21
    return v


def dec_action(v):
    f = {}
    if v & 1:
        f["drv"] = ((v >> 1) & 7, DRV_VALS[(v >> 4) & 3])
    if (v >> 6) & 1:
        f["sin"] = (v >> 7) & 7
    f["sout"] = bool((v >> 10) & 1)
    f["push"] = bool((v >> 11) & 1)
    f["pop"] = bool((v >> 12) & 1)
    if (v >> 13) & 1:
        f["tmr"] = (v >> 14) & 3
    f["cnt"] = CNT_OPS[(v >> 16) & 3]
    f["cnt1"] = CNT_OPS[(v >> 18) & 3]
    f["capture"] = bool((v >> 20) & 1)
    f["irq"] = bool((v >> 21) & 1)
    return Action(**f)


def enc_lane(lane, owner):
    return (MODES.index(lane.mode) | (lane.source == "tx") << 2 | owner << 3
            | (lane.init & 1) << 5 | FILTERS.index(lane.filt) << 6)


# -- image ----------------------------------------------------------------

def encode(programs):
    """Programs (at most one per engine) -> {addr: value} for the whole chip."""
    img = {}
    owners = {}
    by_engine = {}
    for p in programs:
        if p.engine in by_engine:
            raise AsmError(f"two programs for engine {p.engine}")
        by_engine[p.engine] = p
        for lane in p.lanes.values():
            if lane.shared:
                continue
            if lane.pin in owners:
                raise AsmError(f"P{lane.pin} used by engines {owners[lane.pin]} and {p.engine}")
            owners[lane.pin] = p.engine
    for e in range(4):
        for w in range(ENGINE_WORDS):
            img[eaddr(e, w)] = 0
        p = by_engine.get(e)
        if p is None:
            continue
        for i, s in enumerate(p.symbols):
            img[eaddr(e, i)] = enc_symbol(s)
        for st, edges in enumerate(p.edges):
            for k, (sym, nxt, act) in enumerate(edges):
                img[eaddr(e, 0x10 + 2 * st + k)] = enc_edge(sym, nxt, act)
        for i, a in enumerate(p.actions):
            v = enc_action(a)
            img[eaddr(e, 0x50 + 2 * i)] = v & 0xFFFF
            img[eaddr(e, 0x51 + 2 * i)] = v >> 16
        for i, n in enumerate(p.periods):
            img[eaddr(e, 0x70 + i)] = n
        img[eaddr(e, 0x74)] = p.cnt_load | p.cnt1_load << 8
        img[eaddr(e, 0x75)] = ((p.tx_width - 1) | p.tx_msb_first << 4 | (p.rx_width - 1) << 8
                               | p.rx_msb_first << 12 | p.sample_delay << 14)
    for l in range(8):
        img[LANE_BASE | l] = 0
    for p in programs:
        for lane in p.lanes.values():
            if not lane.shared:
                img[LANE_BASE | lane.pin] = enc_lane(lane, p.engine)
    return img


def decode(img, n_states=32):
    """{addr: value} -> list of Programs, one per engine that has any valid edge."""
    out = []
    for e in range(4):
        g = lambda w: img.get(eaddr(e, w), 0)  # noqa: E731
        edges = []
        for st in range(n_states):
            edges.append([x for x in (dec_edge(g(0x10 + 2 * st)), dec_edge(g(0x11 + 2 * st))) if x])
        if not any(edges):
            continue
        while edges and not edges[-1]:
            edges.pop()
        p = Program(engine=e, n_states=n_states)
        p.edges = edges
        p.state_names = [f"S{i}" for i in range(len(edges))]
        n_sym = 1 + max((s for es in edges for s, _, _ in es), default=0)
        n_act = 1 + max((a for es in edges for _, _, a in es), default=0)
        p.symbols = [dec_symbol(g(i)) for i in range(n_sym)]
        p.actions = [dec_action(g(0x50 + 2 * i) | g(0x51 + 2 * i) << 16) for i in range(n_act)]
        p.periods = [g(0x70 + i) for i in range(4)]
        p.period_names = [f"T{i}" for i in range(4)]
        p.cnt_load, p.cnt1_load = g(0x74) & 0xFF, g(0x74) >> 8
        s = g(0x75)
        p.tx_width, p.tx_msb_first = (s & 15) + 1, bool((s >> 4) & 1)
        p.rx_width, p.rx_msb_first = ((s >> 8) & 15) + 1, bool((s >> 12) & 1)
        p.sample_delay = s >> 14
        for l in range(8):
            v = img.get(LANE_BASE | l, 0)
            if (v >> 3) & 3 == e:
                p.lanes[f"P{l}"] = Lane(f"P{l}", l, MODES[min(v & 3, 2)], "tx" if (v >> 2) & 1 else "action",
                                        (v >> 5) & 1, FILTERS[(v >> 6) & 3])
        out.append(p)
    return out


def write_image(img, f, engine_en=None, lane_en=None):
    if engine_en is not None:
        f.write(f"# engine_en 0x{engine_en:x}\n")
    if lane_en is not None:
        f.write(f"# lane_en 0x{lane_en:02x}\n")
    for addr in sorted(img):
        f.write(f"{addr:04x} {img[addr]:04x}\n")


def read_image(f):
    img = {}
    for line in f:
        line = line.split("#", 1)[0].strip()
        if line:
            a, v = line.split()
            img[int(a, 16)] = int(v, 16)
    return img


def listing(p, source=None):
    names = p.state_names
    out = [f"engine {p.engine}"]
    for k, (used, cap) in p.usage().items():
        out.append(f"  {k:8} {used}/{cap}")
    out.append("symbols")
    for i, s in enumerate(p.symbols):
        out.append(f"  {i:2}  {enc_symbol(s):04x}  {s}")
    out.append("edges")
    for st, edges in enumerate(p.edges):
        for k, (sym, nxt, act) in enumerate(edges):
            out.append(f"  {st:2}.{k} {enc_edge(sym, nxt, act):04x}  {names[st]:6} sym{sym:<2} -> {names[nxt]:6} act{act}")
    out.append("actions")
    for i, a in enumerate(p.actions):
        desc = "NOP" if a == NOP else ", ".join(f"{k}={v}" for k, v in a.__dict__.items()
                                                 if v is not None and v is not False)
        out.append(f"  {i:2}  {enc_action(a):06x}  {desc}")
    out.append("periods  " + ", ".join(f"{n}={v + 1}" for n, v in zip(p.period_names, p.periods)))
    return "\n".join(out)
