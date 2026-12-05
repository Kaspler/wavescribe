# SPDX-License-Identifier: Apache-2.0
"""RDS groups built from scratch, as a station sends them, and the multiplex signal that carries
them: for the RDS tests and the stand-in rtl_sdr's stations (tests/fake_world.py).

With numpy alone, neither scipy nor the receiver's code: the stand-in starts with this, and a real
rtl_sdr sends its first samples a moment after it starts. Its own encoder also checks the
receiver's decoder against a second reading of the standard."""

from collections.abc import Callable

import numpy as np

Group = tuple[int, int, int, int]  # the 16-bit words of blocks A to D

POLY = 0x5B9  # the block code's generator: x^10 + x^8 + x^7 + x^5 + x^4 + x^3 + 1
OFFSETS = {"A": 0x0FC, "B": 0x198, "C": 0x168, "C'": 0x350, "D": 0x1B4}  # added to each checkword


def encode_block(data: int, offset: str) -> int:
    """A 16-bit word and its checkword: the remainder of the word times x^10 divided by the
    generator, plus the offset word of its place in the group."""
    rest = data << 10
    for bit in range(25, 9, -1):
        if rest >> bit & 1:
            rest ^= POLY << (bit - 10)
    return data << 10 | (rest ^ OFFSETS[offset])


def lowpass_taps(numtaps: int, cutoff_hz: float, fs: float) -> np.ndarray:
    """A windowed-sinc low-pass (Hamming window), unity gain at DC: the filter scipy's
    ``firwin`` designs for the same arguments."""
    c = 2 * cutoff_hz / fs
    m = np.arange(numtaps) - (numtaps - 1) / 2
    h = c * np.sinc(c * m) * np.hamming(numtaps)
    return h / h.sum()


def name_groups(
    pi: int,
    ps: str,
    pty: int = 1,
    af: tuple[int, int] = (0xE1, 52),
    tp: int = 1,
    ta: int = 1,
    ms: int = 1,
    di: int = 0,
) -> list[Group]:
    """The four 0A groups that carry a name, each with a pair of alternative-frequency codes.
    ``ms``: 1 music, 0 speech. ``di``: the decoder identification bits d3 d2 d1 d0, sent one per
    group, d3 with the name's first segment and d0 (stereo) with its last."""
    ps = ps.ljust(8)
    return [
        (
            pi,
            (tp << 10) | (pty << 5) | (ta << 4) | (ms << 3) | ((di >> (3 - seg) & 1) << 2) | seg,
            (af[0] << 8) | af[1],
            (ord(ps[2 * seg]) << 8) | ord(ps[2 * seg + 1]),
        )
        for seg in range(4)
    ]


def text_groups(pi: int, rt: str, pty: int = 1, ab: int = 0) -> list[Group]:
    """The 2A groups of a radiotext, four characters each (pad or end ``rt`` as the station
    would)."""
    rt = rt.ljust(-(-len(rt) // 4) * 4)
    return [
        (
            pi,
            (2 << 12) | (1 << 10) | (pty << 5) | (ab << 4) | seg,
            (ord(rt[4 * seg]) << 8) | ord(rt[4 * seg + 1]),
            (ord(rt[4 * seg + 2]) << 8) | ord(rt[4 * seg + 3]),
        )
        for seg in range(len(rt) // 4)
    ]


def country_group(pi: int, ecc: int, pty: int = 1) -> Group:
    """A 1A group of variant 0: no paging, the extended country code in block C's low byte."""
    return (pi, (1 << 12) | (1 << 10) | (pty << 5), ecc & 0xFF, 0)


def mjd(year: int, month: int, day: int) -> int:
    """The Modified Julian Date of a day, by the formula the RDS standard gives for it."""
    leap = 1 if month <= 2 else 0
    return 14956 + day + int((year - 1900 - leap) * 365.25) + int((month + 1 + leap * 12) * 30.6001)


def clock_group(
    pi: int,
    year: int,
    month: int,
    day: int,
    hour: int,
    minute: int,
    offset_half_hours: int = 0,
    pty: int = 1,
) -> Group:
    """A 4A group: the day as its Modified Julian Date, hour and minute in UTC, and the local
    offset in half hours (negative: west of Greenwich)."""
    m = mjd(year, month, day)
    sign = 1 if offset_half_hours < 0 else 0
    return (
        pi,
        (4 << 12) | (1 << 10) | (pty << 5) | (m >> 15),
        ((m & 0x7FFF) << 1) | (hour >> 4),
        ((hour & 15) << 12) | (minute << 6) | (sign << 5) | abs(offset_half_hours),
    )


def type_name_groups(pi: int, name: str, ab: int = 0, pty: int = 1) -> list[Group]:
    """The two 10A groups of a programme type name, four characters each."""
    name = name.ljust(8)
    return [
        (
            pi,
            (10 << 12) | (1 << 10) | (pty << 5) | (ab << 4) | seg,
            (ord(name[4 * seg]) << 8) | ord(name[4 * seg + 1]),
            (ord(name[4 * seg + 2]) << 8) | ord(name[4 * seg + 3]),
        )
        for seg in range(2)
    ]


RT_PLUS_AID = 0x4BD7


def announce_group(pi: int, group_type: int, aid: int = RT_PLUS_AID, pty: int = 1) -> Group:
    """A 3A group announcing an open data application (``aid``) on group ``group_type`` A."""
    return (pi, (3 << 12) | (1 << 10) | (pty << 5) | (group_type << 1), 0, aid)


def rt_plus_group(
    pi: int,
    group_type: int,
    first: tuple[int, int, int],
    second: tuple[int, int, int] = (0, 0, 0),
    toggle: int = 0,
    running: int = 1,
    pty: int = 1,
) -> Group:
    """A RadioText Plus group: two tags, each (content type, start, length marker), the length
    marker being the number of characters after the first."""
    (t1, s1, l1), (t2, s2, l2) = first, second
    return (
        pi,
        (group_type << 12) | (1 << 10) | (pty << 5) | (toggle << 4) | (running << 3) | (t1 >> 3),
        ((t1 & 7) << 13) | (s1 << 7) | (l1 << 1) | (t2 >> 5),
        ((t2 & 31) << 11) | (s2 << 5) | l2,
    )


def bits_of(sent: list[Group], blocks: Callable[[int, str], int] = encode_block) -> list[int]:
    out = []
    for group in sent:
        for data, offset in zip(group, "ABCD", strict=True):
            block = blocks(data, offset)
            out += [(block >> (25 - i)) & 1 for i in range(26)]
    return out


MPX_RATE = 240_000


def mpx(
    bits: list[int],
    seconds: float,
    phase: float = 1.1,
    freq_error_hz: float = 0.8,
    rds_level: float = 0.04,
    seed: int = 0,
) -> np.ndarray:
    """A station's multiplex at 240 kHz: 1 kHz audio, a pilot and the RDS bits."""
    n = int(seconds * MPX_RATE)
    t = np.arange(n) / MPX_RATE
    # Differential coding, then one biphase symbol per bit (+ then - for a 1, - then + for a 0).
    sent, prev = [], 0
    for b in bits:
        prev ^= b
        sent.append(prev)
    pos = t * 1187.5
    k = np.minimum(pos.astype(int), len(sent) - 1)
    first_half = (pos - np.floor(pos)) < 0.5
    sym = np.where(np.array(sent)[k] == 1, 1.0, -1.0) * np.where(first_half, 1.0, -1.0)
    shaped = np.convolve(sym, lowpass_taps(301, 2400, MPX_RATE))[:n]  # a causal FIR, as sent
    sub = np.cos(2 * np.pi * (57_000 + freq_error_hz) * t + phase)
    rng = np.random.default_rng(seed)
    return (
        0.4 * np.sin(2 * np.pi * 1000 * t)
        + 0.09 * np.cos(2 * np.pi * 19_000 * t)
        + rds_level * shaped * sub
        + 0.002 * rng.normal(size=n)
    ).astype(np.float32)
