import os

from patbang.asm import assemble
from patbang.sim import Chip

EX = os.path.join(os.path.dirname(__file__), "..", "..", "examples")


def load(name, chip=None, subst=None):
    text = open(os.path.join(EX, name)).read()
    for a, b in (subst or {}).items():
        text = text.replace(a, b)
    prog = assemble(text)
    chip = chip or Chip()
    chip.load(prog)
    chip.start(prog.engine)
    chip.run_pin = 1
    return chip, prog
