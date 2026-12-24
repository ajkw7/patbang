# Tools

- `patbang/asm.py`: .pat parser, producing the decoded engine configuration.
- `patbang/sim.py`: patsim, the cycle-accurate golden model.
- `patbang/bus.py`: bus models (pad delays, open-drain lines with rise and fall times, UART source, SPI mode 0 slave, I2C slave, I2C timing checker).
- `patbang/image.py`: config image encode and decode (address map in its docstring).
- `patbang/hostlink.py`: host link protocol (transactions, CFG_CRC, load sequence), shared by the tests and patload.
- `patasm.py`: `patasm.py a.pat b.pat -o chip.img -l chip.lst` writes the full config image and a listing.
- `patsim.py`: assembles a .pat and prints resource use.
- `patload.py`: MicroPython loader for the demo board (copy it and `patbang/hostlink.py` as `hostlink.py` to the board); see its docstring.
- `patbang/bus.py` also has a UART sink, SPI slave (modes 0-3), WS2812 decoder with timing checks and a PS/2 device.

Run the tests with `uv run pytest -q tools/tests` from the repository root.
