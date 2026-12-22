# SPDX-License-Identifier: Apache-2.0
"""patcheck: static checks on assembled programs. The assembler already rejects
hard errors (unknown names, too many edges, symbols, actions, states or periods,
two counter load values, drives to inputs); these are the warnings."""

from .asm import (ALWAYS, CNT1_LAST, CNT1_ZERO, CNT_LAST, CNT_ZERO, RXF_FULL,
                  TMR_ZERO, TXF_EMPTY)
from .image import encode


def _srcs(sym):
    a, ia, op, b, ib = sym
    return {(a, ia), (b, ib)}


def _always_true(sym):
    a, ia, op, b, ib = sym
    if op == "and":
        return (a, ia) == (ALWAYS, 0) and (b, ib) == (ALWAYS, 0)
    return (a, ia) == (ALWAYS, 0) or (b, ib) == (ALWAYS, 0) or (a == b and ia != ib)


def _never_true(sym):
    a, ia, op, b, ib = sym
    if op == "and":
        return (a == b and ia != ib) or (a, ia) == (ALWAYS, 1) or (b, ib) == (ALWAYS, 1)
    return (a, ia) == (ALWAYS, 1) and (b, ib) == (ALWAYS, 1)


def check(p):
    """Warnings for one program, as (state or None, message)."""
    w = []
    names = p.state_names
    used_syms = [p.symbols[s] for es in p.edges for s, _, _ in es]
    used_acts = [p.actions[a] for es in p.edges for _, _, a in es]
    src_used = set().union(*[_srcs(s) for s in used_syms]) if used_syms else set()
    src_ids = {s for s, _ in src_used}

    # reachability from state 0
    seen, todo = {0}, [0]
    while todo:
        st = todo.pop()
        for s, n, _ in p.edges[st] if st < len(p.edges) else []:
            if not _never_true(p.symbols[s]) and n not in seen:
                seen.add(n)
                todo.append(n)
    for i, n in enumerate(names):
        if i not in seen:
            w.append((n, "unreachable from the first state"))
        elif not p.edges[i]:
            w.append((n, "no edges: the engine stops here until RUN or ENGINE_EN drops"))

    for i, es in enumerate(p.edges):
        for k, (s, n, a) in enumerate(es):
            if _never_true(p.symbols[s]):
                w.append((names[i], f"edge {k} can never be taken"))
        if len(es) == 2 and _always_true(p.symbols[es[0][0]]):
            w.append((names[i], "edge 1 is never taken: edge 0 is always true"))

    def any_act(attr, val=True):
        return any(getattr(a, attr) == val for a in used_acts)

    if TMR_ZERO in src_ids and not any(a.tmr is not None for a in used_acts):
        w.append((None, "tmr0 is tested but the timer is never loaded"))
    if src_ids & {CNT_ZERO, CNT_LAST} and not any_act("cnt", "load"):
        w.append((None, "cnt0/cnt_last are tested but CNT0 is never loaded"))
    if src_ids & {CNT1_ZERO, CNT1_LAST} and not any_act("cnt1", "load"):
        w.append((None, "CNT1 is tested but never loaded"))
    if any_act("push") and (RXF_FULL, 1) not in src_used:
        w.append((None, "push_rx is never gated by !rxf_full: words are dropped (OVERFLOW) if the host reads too slowly"))
    if any_act("pop") and (TXF_EMPTY, 1) not in src_used:
        w.append((None, "pop_tx is never gated by !txf_empty: an empty FIFO gives all 1s (UNDERFLOW)"))
    loaded = {a.tmr for a in used_acts if a.tmr is not None}
    for i, n in enumerate(p.period_names):
        if i not in loaded:
            w.append((None, f"period {n} is never loaded"))
    if p.sample_delay and not any(a.sin is not None for a in used_acts):
        w.append((None, "sample_delay is set but nothing is sampled"))
    pins_used = {s % 8 for s in src_ids if s < 24}
    pins_used |= {a.sin for a in used_acts if a.sin is not None}
    pins_used |= {a.drv[0] for a in used_acts if a.drv is not None}
    for l in p.lanes.values():
        if l.pin not in pins_used and l.source != "tx":
            w.append((None, f"lane {l.name} is declared but never used"))
    return w


def check_all(programs):
    """Per-program warnings plus chip-level problems (lane conflicts raise)."""
    encode(programs)
    out = []
    engines = [p.engine for p in programs]
    if len(set(engines)) != len(engines):
        out.append((None, None, "two programs for the same engine"))
    for p in programs:
        for st, msg in check(p):
            out.append((p.engine, st, msg))
    return out
