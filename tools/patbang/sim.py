# SPDX-License-Identifier: Apache-2.0
"""patsim: cycle-accurate golden model of the PATBANG core.

One call to Chip.step() is one clock edge. Engines evaluate symbols on
start-of-cycle values and their actions take effect at the edge. Host
operations (write_tx, read_rx, set_flag, ...) happen between edges.
"""

from collections import deque

from .asm import (ALWAYS, CNT1_LAST, CNT1_ZERO, CNT_LAST, CNT_ZERO, FALL,
                  FIFO_DEPTH, HOST_FLAG, NOP, RISE, RXF_FULL, TMR_ZERO,
                  TXF_EMPTY, TXS_MSB)


class Conditioner:
    """2-flop synchronizer, optional glitch filter, edge detect."""

    def __init__(self):
        self.s1 = self.s2 = self.f = self.prev = 1
        self.filt = 0
        self.hist = deque([1, 1, 1, 1], maxlen=4)

    def level(self):
        return self.f if self.filt else self.s2

    def clock(self, pin):
        self.prev = self.level()
        if self.filt:
            self.hist.append(self.s2)
            last = list(self.hist)[-self.filt:]
            if all(v == last[0] for v in last):
                self.f = last[0]
        self.s2, self.s1 = self.s1, pin


class LaneState:
    def __init__(self, cfg, owner):
        self.cfg = cfg
        self.owner = owner
        self.val = None
        self.drive_reg = 1
        self.reset()

    def reset(self):
        """Value while the owning engine is stopped."""
        self.drive_reg = 1
        self.val = self.cfg.init if self.cfg.mode == "push_pull" else "rel"


class Engine:
    def __init__(self, chip, idx, n_states=32):
        self.chip = chip
        self.idx = idx
        self.n_states = n_states
        self.prog = None
        self.enabled = False
        self.host_flag = 0
        self.txf = deque()
        self.rxf = deque()
        self.badstate = self.underflow = self.overflow = 0
        self.stop()

    # -- state while stopped -------------------------------------------
    def stop(self):
        self.state = 0
        self.tmr = 0
        self.cnt = self.cnt1 = 0
        p = self.prog
        self.txs = (1 << p.tx_width) - 1 if p else 0xFFFF
        self.rxs = 0
        self.cap = getattr(self, "cap", 0)
        self.pipe = []
        self.inflight = 0
        for ln in self.chip.lanes:
            if ln is not None and ln.owner == self.idx:
                ln.reset()

    def running(self):
        return self.chip.run_s2 and self.enabled and self.prog is not None

    def outbit(self):
        p = self.prog
        if p is None:
            return 1
        return (self.txs >> (p.tx_width - 1)) & 1 if p.tx_msb_first else self.txs & 1

    # -- sources and symbols -------------------------------------------
    def src(self, s, lv):
        level, rise, fall = lv
        if s < 8:
            return level[s]
        if s < 16:
            return rise[s - RISE]
        if s < 24:
            return fall[s - FALL]
        if s == TMR_ZERO:
            return int(self.tmr == 0)
        if s == CNT_ZERO:
            return int(self.cnt == 0)
        if s == CNT_LAST:
            return int(self.cnt == 1)
        if s == CNT1_ZERO:
            return int(self.cnt1 == 0)
        if s == CNT1_LAST:
            return int(self.cnt1 == 1)
        if s == RXF_FULL:
            return int(len(self.rxf) + self.inflight >= FIFO_DEPTH)
        if s == TXF_EMPTY:
            return int(len(self.txf) == 0)
        if s == ALWAYS:
            return 1
        if s == TXS_MSB:
            return self.outbit()
        if s == HOST_FLAG:
            return self.host_flag
        return 0  # unused source codes read 0

    def sym(self, k, lv):
        a, ia, op, b, ib = self.prog.symbols[k]
        va = self.src(a, lv) ^ ia
        vb = self.src(b, lv) ^ ib
        return (va & vb) if op == "and" else (va | vb)

    # -- one clock edge ------------------------------------------------
    def clock(self, lv):
        if not self.running():
            self.stop()
            return
        p = self.prog
        st = self.state
        nxt, act = st, NOP
        for s, n, a in p.edges[st] if st < len(p.edges) else []:
            if self.sym(s, lv):
                nxt, act = n, p.actions[a]
                break
        if nxt >= self.n_states:
            nxt = 0
            self.badstate = 1

        old_out = self.outbit()
        old_tmr = self.tmr
        mask_tx = (1 << p.tx_width) - 1
        mask_rx = (1 << p.rx_width) - 1

        # SAMPLE_DLY pipeline: issue, then land items due this cycle
        if act.sin is not None:
            self.pipe.append([p.sample_delay, 0, act.sin])
        if act.push:
            self.pipe.append([p.sample_delay, 1, None])
            self.inflight += 1
        due = sorted((it for it in self.pipe if it[0] == 0), key=lambda it: it[1])
        self.pipe = [it for it in self.pipe if it[0] != 0]
        for it in self.pipe:
            it[0] -= 1
        for _, kind, lane in due:
            if kind == 0:
                b = lv[0][lane]
                if p.rx_msb_first:
                    self.rxs = ((self.rxs << 1) | b) & mask_rx
                else:
                    self.rxs = (self.rxs >> 1) | (b << (p.rx_width - 1))
            else:
                self.inflight -= 1
                if len(self.rxf) >= FIFO_DEPTH:
                    self.overflow = 1
                else:
                    self.rxf.append(self.rxs)

        # timer and counters
        self.tmr = p.periods[act.tmr] if act.tmr is not None else max(self.tmr - 1, 0)
        if act.cnt == "load":
            self.cnt = p.cnt_load
        elif act.cnt == "dec":
            self.cnt = max(self.cnt - 1, 0)
        if act.cnt1 == "load":
            self.cnt1 = p.cnt1_load
        elif act.cnt1 == "dec":
            self.cnt1 = max(self.cnt1 - 1, 0)

        # TX shift
        if act.pop:
            if self.txf:
                self.txs = self.txf.popleft() & mask_tx
            else:
                self.txs = mask_tx
                self.underflow = 1
        elif act.sout:
            if p.tx_msb_first:
                self.txs = ((self.txs << 1) | 1) & mask_tx
            else:
                self.txs = (self.txs >> 1) | (1 << (p.tx_width - 1))

        # drive
        if act.drv is not None:
            pin, val = act.drv
            ln = self.chip.lanes[pin]
            if ln is None or ln.owner != self.idx:
                self.chip.lane_err = 1
            elif ln.cfg.source == "tx":
                ln.drive_reg = 0 if val == 0 else 1
            else:
                ln.val = old_out if val == "tx" else val

        if act.capture:
            self.cap = old_tmr
        if act.irq:
            self.chip.irq = 1
            self.chip.irq_src = (self.idx, st)
        self.state = nxt


class Chip:
    def __init__(self, n_states=(32, 32, 32, 32)):
        self.lanes = [None] * 8
        self.cond = [Conditioner() for _ in range(8)]
        self.run_pin = 0
        self.run_s1 = self.run_s2 = 0
        self.lane_en = 0
        self.irq = 0
        self.irq_src = None
        self.lane_err = self.cfg_err = 0
        self.cycle = 0
        self.engines = [Engine(self, i, n) for i, n in enumerate(n_states)]

    # -- host operations -----------------------------------------------
    def load(self, prog):
        e = self.engines[prog.engine]
        if e.running():
            self.cfg_err = 1
            return False
        if prog.n_states > e.n_states:
            raise ValueError("program needs more states than the engine has")
        for i, ln in enumerate(self.lanes):
            if ln is not None and ln.owner == prog.engine:
                self.lanes[i] = None
        for cfg in prog.lanes.values():
            if cfg.shared:
                continue
            ln = self.lanes[cfg.pin]
            if ln is not None:
                raise ValueError(f"P{cfg.pin} already owned by engine {ln.owner}")
            self.lanes[cfg.pin] = LaneState(cfg, prog.engine)
            self.cond[cfg.pin].filt = cfg.filt
        e.prog = prog
        e.stop()
        return True

    def lane_mask(self, eng):
        return sum(1 << i for i, ln in enumerate(self.lanes)
                   if ln is not None and ln.owner == eng)

    def start(self, *engs):
        """Set LANE_EN for the engines' lanes and enable them (RUN separately)."""
        for e in engs:
            self.lane_en |= self.lane_mask(e)
            self.engines[e].enabled = True

    def write_tx(self, eng, word):
        f = self.engines[eng].txf
        if len(f) >= FIFO_DEPTH:
            return False
        f.append(word)
        return True

    def read_rx(self, eng):
        f = self.engines[eng].rxf
        return f.popleft() if f else None

    def set_flag(self, eng, v):
        self.engines[eng].host_flag = int(bool(v))

    def status(self):
        return {
            "badstate": [e.badstate for e in self.engines],
            "underflow": [e.underflow for e in self.engines],
            "overflow": [e.overflow for e in self.engines],
            "lane_err": self.lane_err,
            "cfg_err": self.cfg_err,
            "irq": self.irq,
        }

    # -- pins ----------------------------------------------------------
    def lane_drive(self, l):
        """Pad drive of lane l: None (released), 0 or 1."""
        ln = self.lanes[l]
        if ln is None or not (self.lane_en >> l) & 1 or ln.cfg.mode == "input":
            return None
        e = self.engines[ln.owner]
        if not e.running():
            v = ln.cfg.init if ln.cfg.mode == "push_pull" else "rel"
        elif ln.cfg.source == "tx":
            v = e.outbit() & ln.drive_reg
        else:
            v = ln.val
        if ln.cfg.mode == "push_pull":
            return None if v == "rel" else v
        return 0 if v == 0 else None

    def outputs(self):
        return [self.lane_drive(l) for l in range(8)]

    def rxf_ne(self):
        return int(any(e.rxf for e in self.engines))

    def txf_e(self):
        return int(any(not e.txf for e in self.engines if e.prog))

    # -- clock edge ----------------------------------------------------
    def step(self, pins, ops=None):
        """One clock edge. ops: host operations applied at this same edge,
        seeing FIFO state from before it (as the RTL does):
        {"tx": (eng, word), "rx": eng, "flag": (eng, v)}. Returns {"tx": accepted, "rx": word or None}."""
        ops = ops or {}
        res = {}
        pre_tx = {i: len(e.txf) for i, e in enumerate(self.engines)}
        pre_rx = {i: len(e.rxf) for i, e in enumerate(self.engines)}
        level = [c.level() for c in self.cond]
        rise = [l & (1 - c.prev) for l, c in zip(level, self.cond)]
        fall = [(1 - l) & c.prev for l, c in zip(level, self.cond)]
        lv = (level, rise, fall)
        for e in self.engines:
            e.clock(lv)
        self.run_s2, self.run_s1 = self.run_s1, self.run_pin
        for c, p in zip(self.cond, pins):
            c.clock(p)
        if "tx" in ops:
            eng, word = ops["tx"]
            res["tx"] = pre_tx[eng] < FIFO_DEPTH
            if res["tx"]:
                self.engines[eng].txf.append(word)
        if "rx" in ops:
            eng = ops["rx"]
            res["rx"] = self.engines[eng].rxf.popleft() if pre_rx[eng] else None
        if "flag" in ops:
            eng, v = ops["flag"]
            self.engines[eng].host_flag = int(bool(v))
        self.cycle += 1
        return res
