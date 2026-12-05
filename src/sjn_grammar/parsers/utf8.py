"""Determine which Unicode scalars can complete a pending UTF-8 sequence."""

from sjn_grammar.grammar.ir import MAX_SCALAR, SCALAR_RANGES, Interval


def possible_scalars(pending: bytes) -> tuple[Interval, ...]:
    """Return intervals for a nonempty tail left by strict UTF-8 decoding."""
    leading = pending[0]
    if leading < 0xE0:
        width, minimum, maximum = 2, 0x80, 0x7FF
    elif leading < 0xF0:
        width, minimum, maximum = 3, 0x800, 0xFFFF
    else:
        width, minimum, maximum = 4, 0x10000, MAX_SCALAR

    value = leading & (0x7F >> width)
    for byte in pending[1:]:
        value = (value << 6) | (byte & 0x3F)
    missing_bits = 6 * (width - len(pending))
    lower = max(value << missing_bits, minimum)
    upper = min(((value + 1) << missing_bits) - 1, maximum)
    return tuple(
        (max(lower, first), min(upper, last))
        for first, last in SCALAR_RANGES
        if max(lower, first) <= min(upper, last)
    )
