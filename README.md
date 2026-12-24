# PATBANG

![](../../workflows/gds/badge.svg) ![](../../workflows/docs/badge.svg) ![](../../workflows/test/badge.svg) ![](../../workflows/fpga/badge.svg)

Programmable protocol pattern engine for the Jane Street protocol emulator ASIC competition (IHP CMOS5L via Tiny Tapeout, 8x4 tiles).

## Documentation

- [Specification](docs/spec.md)
- [Datasheet text](docs/info.md)
- [Write-up draft](docs/writeup.md)

## Layout

- `src/` — RTL
- `examples/` — protocol programs
- `tools/` — patasm, patsim, patcheck, patload and bus models (see [tools/README.md](tools/README.md))
- `test/` — cocotb top-level and lockstep tests
- `formal/` — proofs

## Testing

```sh
uv run pytest -q tools/tests
```

## License

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
