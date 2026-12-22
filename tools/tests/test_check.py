import os

import pytest

from patbang.asm import AsmError, assemble
from patbang.check import check, check_all

EX = os.path.join(os.path.dirname(__file__), "..", "..", "examples")


def msgs(text):
    return [m for _, m in check(assemble(text))]


def test_examples_only_warn_about_ungated_receivers():
    for f in sorted(os.listdir(EX)):
        if f.endswith(".pat"):
            for m in msgs(open(os.path.join(EX, f)).read()):
                assert "push_rx is never gated" in m, (f, m)


def test_unreachable_and_stuck_states():
    m = msgs(".lane X = P0 input\nA: on X -> B\nB: on X -> B\nC: on X -> A\nD: on X -> E\nE:\n")
    assert any("unreachable" in x for x in m)
    assert sum("unreachable" in x for x in m) == 3  # C, D, E


def test_stuck_state():
    m = msgs(".lane X = P0 input\nA: on X -> B\nB:\n")
    assert any("no edges" in x for x in m)


def test_never_true_and_shadowed_edges():
    m = msgs(".lane X = P0 input\nA: on X & !X -> A\n   on always -> A\nB: on always -> A\n   on X -> B\n")
    assert any("can never be taken" in x for x in m)
    assert any("edge 1 is never taken" in x for x in m)


def test_timer_counter_and_fifo_hazards():
    m = msgs(".lane X = P0 output\n" if False else
             ".lane X = P0 input\n.period T = 10, U = 20\n"
             "A: on tmr0 & cnt_last -> A do pop_tx, push_rx, tmr=T\n")
    assert any("CNT0 is never loaded" in x for x in m)
    assert any("pop_tx is never gated" in x for x in m)
    assert any("period U is never loaded" in x for x in m)
    assert any("lane X is declared but never used" in x for x in m)


def test_lane_conflict_between_programs():
    a = assemble(".engine 0\n.lane X = P0 input\nA: on X -> A\n")
    b = assemble(".engine 1\n.lane Y = P0 input\nA: on Y -> A\n")
    with pytest.raises(AsmError):
        check_all([a, b])


def test_shared_lane_is_not_a_conflict():
    a = assemble(".engine 0\n.lane X = P0 input\nA: on X -> A\n")
    b = assemble(".engine 1\n.lane Y = P0 shared\nA: on Y -> A\n")
    assert check_all([a, b]) == []
    with pytest.raises(AsmError, match="shared"):
        assemble(".engine 1\n.lane Y = P0 shared\nA: on Y -> A do drive Y=1\n")
