# SPDX-License-Identifier: Apache-2.0
"""Parse .pat source into a Program (engine configuration).

Bitstream encoding is patasm's job; this module produces the decoded
configuration that patsim runs.
"""

import re
from dataclasses import dataclass, field

N_SYMBOLS = 16
N_ACTIONS = 16  # action 0 is NOP
N_PERIODS = 4
FIFO_DEPTH = 4
CLOCK_HZ = 40_000_000  # default core clock; patasm --clock overrides

# Source numbering (6b field)
LEVEL, RISE, FALL = 0, 8, 16
TMR_ZERO, CNT_ZERO, CNT_LAST, CNT1_ZERO, CNT1_LAST = 24, 25, 26, 27, 28
RXF_FULL, TXF_EMPTY, ALWAYS, TXS_MSB, HOST_FLAG = 29, 30, 31, 32, 33
N_SOURCES = 34

NAMED_SOURCES = {
    "tmr0": TMR_ZERO, "cnt0": CNT_ZERO, "cnt_last": CNT_LAST,
    "cnt1_0": CNT1_ZERO, "cnt1_last": CNT1_LAST, "rxf_full": RXF_FULL,
    "txf_empty": TXF_EMPTY, "always": ALWAYS, "txs_msb": TXS_MSB,
    "host_flag": HOST_FLAG,
}

MODES = ("input", "push_pull", "open_drain")


class AsmError(Exception):
    pass


@dataclass
class Lane:
    name: str
    pin: int
    mode: str
    source: str = "action"  # "action" or "tx" (bound to TX_SHIFT_MSB)
    init: int = 0
    filt: int = 0
    shared: bool = False  # read-only view of a lane another engine owns


@dataclass(frozen=True)
class Action:
    drv: tuple = None        # (pin, val), val in 0, 1, "rel", "tx"
    sin: int = None          # lane pin
    sout: bool = False
    push: bool = False
    pop: bool = False
    tmr: int = None          # period register index
    cnt: str = None          # "load" or "dec"
    cnt1: str = None
    capture: bool = False
    irq: bool = False


NOP = Action()


@dataclass
class Program:
    engine: int = 0
    n_states: int = 32
    lanes: dict = field(default_factory=dict)       # name -> Lane
    period_names: list = field(default_factory=list)
    periods: list = field(default_factory=lambda: [0] * N_PERIODS)  # raw: N-1
    symbols: list = field(default_factory=list)     # (a, inva, op, b, invb)
    actions: list = field(default_factory=lambda: [NOP])
    state_names: list = field(default_factory=list)
    edges: list = field(default_factory=list)       # per state: [(sym, next, act)]
    cnt_load: int = 0
    cnt1_load: int = 0
    tx_width: int = 16
    tx_msb_first: bool = True
    rx_width: int = 16
    rx_msb_first: bool = True
    sample_delay: int = 0
    clock_hz: int = CLOCK_HZ

    def usage(self):
        return {
            "states": (len(self.state_names), self.n_states),
            "symbols": (len(self.symbols), N_SYMBOLS),
            "actions": (len(self.actions), N_ACTIONS),
            "periods": (len(self.period_names), N_PERIODS),
        }


def _options(tokens, keys, choices):
    """Split into {key: value} and the one flag given (or None); anything unknown is an error."""
    kv, flag = {}, None
    for t in tokens:
        k, eq, v = t.partition("=")
        if k not in (keys if eq else choices):
            raise AsmError(f"unknown option {t}")
        if eq:
            if k in kv:
                raise AsmError(f"option {k} given twice")
            kv[k] = v
        elif flag is not None:
            raise AsmError(f"only one of {', '.join(choices)} allowed")
        else:
            flag = t
    return kv, flag


def _int(text, what):
    if not re.fullmatch(r"[+-]?[0-9]{1,9}", text):
        raise AsmError(f"{what} must be a number, not {text}")
    return int(text)


def _number(toks):
    """The value of a directive that takes a single number."""
    if len(toks) != 2:
        raise AsmError(f"expected {toks[0]} followed by one number")
    return _int(toks[1], toks[0])


def assemble(text, n_states=32, clock_hz=CLOCK_HZ):
    p = Program(n_states=n_states)
    p.clock_hz = clock_hz
    pending = []
    cur = None
    single = set()  # directives that may appear only once
    states_ln = None

    for ln, raw in enumerate(text.splitlines(), 1):
        line = raw.split(";", 1)[0].strip()
        if not line:
            continue
        try:
            if line.startswith("."):
                d = line.replace(",", " ").split()[0]
                if d in single:
                    raise AsmError(f"{d} given twice")
                if d not in (".lane", ".period"):
                    single.add(d)
                if d == ".states":
                    states_ln = ln
                _directive(p, line)
                continue
            m = re.match(r"(\w+):\s*(.*)$", line)
            if m:
                cur = m[1]
                if cur in p.state_names:
                    raise AsmError(f"state {cur} defined twice")
                p.state_names.append(cur)
                rest = m[2]
            else:
                rest = line
            if not rest:
                continue
            if cur is None:
                raise AsmError("edge before any state label")
            m = re.match(r"on\s+(.+?)\s*->\s*(\w+)(?:\s+do\s+(.+))?$", rest)
            if not m:
                raise AsmError(f"cannot parse: {rest}")
            pending.append((ln, cur, m[1], m[2], m[3] or ""))
        except AsmError as e:
            raise AsmError(f"line {ln}: {e}") from None

    if len(p.state_names) > n_states:
        raise AsmError(f"{len(p.state_names)} states, engine has {n_states}")
    if len(p.state_names) > p.n_states:
        raise AsmError(f"line {states_ln}: {len(p.state_names)} states, .states allows {p.n_states}")
    p.edges = [[] for _ in p.state_names]
    for ln, st, expr, nxt, acts in pending:
        try:
            if nxt not in p.state_names:
                raise AsmError(f"unknown state {nxt}")
            si = p.state_names.index(st)
            if len(p.edges[si]) >= 2:
                raise AsmError(f"state {st} has more than 2 edges")
            sym = _intern(p.symbols, _parse_expr(p, expr), N_SYMBOLS, "symbols")
            act = _intern(p.actions, _parse_actions(p, acts), N_ACTIONS, "actions")
            p.edges[si].append((sym, p.state_names.index(nxt), act))
        except AsmError as e:
            raise AsmError(f"line {ln}: {e}") from None
    return p


def _intern(table, item, limit, what):
    if item in table:
        return table.index(item)
    if len(table) >= limit:
        raise AsmError(f"more than {limit} {what}")
    table.append(item)
    return len(table) - 1


def _pin(tok):
    m = re.fullmatch(r"P([0-7])", tok)
    if not m:
        raise AsmError(f"bad pin {tok}")
    return int(m[1])


def _directive(p, line):
    toks = line.replace(",", " ").split()
    d = toks[0]
    if d == ".engine":
        p.engine = _number(toks)
        if not 0 <= p.engine <= 3:
            raise AsmError("engine must be 0-3")
    elif d == ".states":
        p.n_states = _number(toks)
        if p.n_states < 1:
            raise AsmError(".states must be at least 1")
    elif d == ".lane":
        # .lane NAME = Pn mode [action|tx_shift_msb] [init=v] [filter=n]
        # .lane NAME = Pn shared   (read another engine's lane; no ownership)
        if len(toks) < 5 or toks[2] != "=":
            raise AsmError("expected .lane NAME = Pn mode ...")
        name, pin, mode = toks[1], _pin(toks[3]), toks[4]
        if name in p.lanes:
            raise AsmError(f"lane {name} defined twice")
        if name in NAMED_SOURCES:
            raise AsmError(f"lane name {name} is a built-in source")
        if mode == "shared":
            if len(toks) > 5:
                raise AsmError("a shared lane takes no options")
            if any(l.pin == pin for l in p.lanes.values()):
                raise AsmError(f"P{pin} used twice")
            p.lanes[name] = Lane(name, pin, "input", shared=True)
            return
        if mode not in MODES:
            raise AsmError(f"bad lane mode {mode}")
        kv, flag = _options(toks[5:], ("init", "filter"), ("action", "tx_shift_msb"))
        src = "tx" if flag == "tx_shift_msb" else "action"
        if any(l.pin == pin for l in p.lanes.values()):
            raise AsmError(f"P{pin} used twice")
        filt = _int(kv.get("filter", "0"), "filter")
        if filt not in (0, 1, 2, 4):
            raise AsmError("filter must be 0, 1, 2 or 4")
        init = _int(kv.get("init", "0"), "init")
        if init not in (0, 1):
            raise AsmError("init must be 0 or 1")
        p.lanes[name] = Lane(name, pin, mode, src, init, filt)
    elif d == ".period":
        body = line[len(".period"):]
        for part in body.split(","):
            m = re.fullmatch(r"\s*(\w+)\s*=\s*(\S+)\s*", part)
            if not m:
                raise AsmError(f"bad period {part.strip()}")
            if m[1] in p.period_names:
                raise AsmError(f"period {m[1]} defined twice")
            n = period_cycles(m[2], p.clock_hz)
            if not 1 <= n <= 65536:
                raise AsmError(f"period {m[1]} out of range 1-65536")
            if len(p.period_names) >= N_PERIODS:
                raise AsmError(f"more than {N_PERIODS} periods")
            p.periods[len(p.period_names)] = n - 1  # TMR_ZERO exactly n cycles after load
            p.period_names.append(m[1])
    elif d in (".txshift", ".rxshift"):
        keys = ("width", "fill") if d == ".txshift" else ("width",)
        kv, flag = _options(toks[1:], keys, ("lsb_first", "msb_first"))
        w = _int(kv.get("width", "16"), "width")
        if not 1 <= w <= 16:
            raise AsmError("width must be 1-16")
        msb = flag != "lsb_first"
        if d == ".txshift":
            if kv.get("fill", "1") != "1":
                raise AsmError("TX shift always fills with 1")
            p.tx_width, p.tx_msb_first = w, msb
        else:
            p.rx_width, p.rx_msb_first = w, msb
    elif d == ".sample_delay":
        p.sample_delay = _number(toks)
        if not 0 <= p.sample_delay <= 3:
            raise AsmError("sample_delay must be 0-3")
    else:
        raise AsmError(f"unknown directive {d}")


UNITS = {"ns": 1e-9, "us": 1e-6, "ms": 1e-3, "s": 1.0}


def period_cycles(text, clock_hz):
    """A period as cycles: 434 (cycles), 8.68us / 400ns / 1.5ms, or 1/115200 (seconds)."""
    try:
        m = re.fullmatch(r"(\d+)", text)
        if m:
            return int(m[1])
        m = re.fullmatch(r"([\d.]+)(ns|us|ms|s)", text)
        if m:
            secs = float(m[1]) * UNITS[m[2]]
        else:
            m = re.fullmatch(r"1/([\d.]+)", text)
            if not m:
                raise AsmError(f"bad period value {text}")
            secs = 1 / float(m[1])
        return max(1, round(secs * clock_hz))
    except (ValueError, ArithmeticError):  # 1.2.3us, 1/0, or too large
        raise AsmError(f"bad period value {text}") from None


def _lane(p, name):
    if name not in p.lanes:
        raise AsmError(f"unknown lane {name}")
    return p.lanes[name]


def _term(p, t):
    t = t.strip()
    inv = 0
    while t.startswith("!"):
        inv ^= 1
        t = t[1:].strip()
    m = re.fullmatch(r"(rise|fall)\((\w+)\)", t)
    if m:
        base = RISE if m[1] == "rise" else FALL
        return base + _lane(p, m[2]).pin, inv
    if t in NAMED_SOURCES:
        return NAMED_SOURCES[t], inv
    return LEVEL + _lane(p, t).pin, inv


def _parse_expr(p, expr):
    if "&" in expr and "|" in expr:
        raise AsmError("mix of & and |")
    op = "or" if "|" in expr else "and"
    terms = re.split(r"[&|]", expr)
    if len(terms) > 2:
        raise AsmError("a symbol has at most 2 terms")
    a, ia = _term(p, terms[0])
    if len(terms) == 1:
        return (a, ia, "and", ALWAYS, 0)
    b, ib = _term(p, terms[1])
    return (a, ia, op, b, ib)


def _parse_actions(p, text):
    f = {}

    def once(key, val, what):
        if key in f:
            raise AsmError(f"one {what} per action")
        f[key] = val

    for item in [s.strip() for s in text.split(",") if s.strip()]:
        m = re.fullmatch(r"drive\s+(\w+)\s*=\s*(\w+)", item)
        if m:
            val = {"0": 0, "1": 1, "release": "rel", "tx": "tx"}.get(m[2])
            if val is None:
                raise AsmError(f"bad drive value {m[2]}")
            lane = _lane(p, m[1])
            if lane.mode == "input":
                raise AsmError(f"lane {m[1]} is an input" + (" (shared)" if lane.shared else ""))
            once("drv", (lane.pin, val), "drive")
            continue
        m = re.fullmatch(r"sample\s+(\w+)", item)
        if m:
            once("sin", _lane(p, m[1]).pin, "sample")
            continue
        m = re.fullmatch(r"tmr\s*=\s*(\w+)", item)
        if m:
            if m[1] not in p.period_names:
                raise AsmError(f"unknown period {m[1]}")
            once("tmr", p.period_names.index(m[1]), "tmr load")
            continue
        m = re.fullmatch(r"(cnt1?)\s*=\s*(\d+)", item)
        if m:
            v = int(m[2])
            if not 0 <= v <= 255:
                raise AsmError("counter load out of range")
            attr = "cnt_load" if m[1] == "cnt" else "cnt1_load"
            prev = getattr(p, attr + "_set", None)
            if prev is not None and prev != v:
                raise AsmError(f"{m[1]} has one load register; already {prev}")
            setattr(p, attr, v)
            setattr(p, attr + "_set", v)
            once(m[1], "load", f"{m[1]} operation")
            continue
        m = re.fullmatch(r"(cnt1?)--", item)
        if m:
            once(m[1], "dec", f"{m[1]} operation")
            continue
        flag = {"sout": "sout", "push_rx": "push", "pop_tx": "pop",
                "capture": "capture", "irq": "irq"}.get(item)
        if flag:
            f[flag] = True
            continue
        raise AsmError(f"unknown action {item}")
    return Action(**f)
