# SPDX-License-Identifier: Apache-2.0
"""Host side of SWD over the swd_phy.pat engine: builds the bit stream (16 bits per
FIFO word, LSB first, 1 = released) and decodes the sampled bits. Shared by the
tests and patload; plain Python, so it also runs in MicroPython."""

LINE_RESET = [1] * 56
JTAG_TO_SWD = [(0xE79E >> i) & 1 for i in range(16)]
IDLE = [0] * 8


def request(apndp, rnw, addr):
    a2, a3 = (addr >> 2) & 1, (addr >> 3) & 1
    par = (apndp + rnw + a2 + a3) & 1
    return [1, apndp, rnw, a2, a3, par, 0, 1]  # start, APnDP, RnW, A[2:3], parity, stop, park


def read_bits(apndp, addr):
    """Request, turnaround, ACK (3), data (32), parity, turnaround: 46 bits.
    The host releases everything after the request so the target can drive."""
    return request(apndp, 1, addr) + [1] * 38


def write_bits(apndp, addr, value):
    data = [(value >> i) & 1 for i in range(32)]
    par = sum(data) & 1
    return request(apndp, 0, addr) + [1] * 5 + data + [par]  # trn, ACK(3), trn, data, parity


def pack(bits):
    """Bits -> 16-bit TX words, LSB first; padded with idle 0s."""
    bits = bits + [0] * (-len(bits) % 16)
    return [sum(b << i for i, b in enumerate(bits[k:k + 16])) for k in range(0, len(bits), 16)]


def unpack(words):
    return [(w >> i) & 1 for w in words for i in range(16)]


def connect_and_read_idcode():
    """Bit stream: line reset, JTAG-to-SWD, line reset, idle, read DPIDR (DP 0x0).
    Returns (bits, offset of the DPIDR read within them)."""
    bits = LINE_RESET + JTAG_TO_SWD + LINE_RESET + IDLE
    off = len(bits)
    bits += read_bits(0, 0x0) + IDLE
    return bits, off


def decode_read(rx_bits, off):
    """ACK and data of a read whose request starts at bit `off`. ACK 1 = OK."""
    ack = rx_bits[off + 9] | rx_bits[off + 10] << 1 | rx_bits[off + 11] << 2
    data = sum(rx_bits[off + 12 + i] << i for i in range(32))
    parity_ok = (sum((data >> i) & 1 for i in range(32)) & 1) == rx_bits[off + 44]
    return ack, data, parity_ok
