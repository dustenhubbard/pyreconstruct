"""Split the suite into parts that run on separate machines (`--part K/N`).

A test's part comes from its own id, so every test is in exactly one part
whatever order the tests are collected in, and the slow cases of one file
spread over all the parts.
"""

import argparse
import re
import zlib


def part_of(nodeid, parts):
    """Which part, 1 to `parts`, the test with this id belongs to."""
    return zlib.crc32(nodeid.encode("utf-8")) % parts + 1


def suite_part(text):
    """`K/N` as (K, N), for the command line."""
    match = re.fullmatch(r"([1-9][0-9]*)/([1-9][0-9]*)", text)
    if match:
        part, parts = map(int, match.groups())
        if part <= parts:
            return part, parts
    raise argparse.ArgumentTypeError(f"{text!r} is not K/N with K from 1 to N")
