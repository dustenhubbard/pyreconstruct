"""Split the suite into parts that run on separate machines (`--part K/N`).

A test's part comes from its file and function name, so every test is in
exactly one part whatever order the tests are collected in, and the slow tests
of one file spread over the parts. The label of a parametrized case is left
out: a label can depend on the machine (a path, a font), and a case labeled
differently on two machines could otherwise land in neither part.
"""

import argparse
import re
import zlib


def part_of(nodeid, parts):
    """Which part, 1 to `parts`, the test with this id belongs to."""
    function = nodeid.split("[", 1)[0]
    return zlib.crc32(function.encode("utf-8")) % parts + 1


def suite_part(text):
    """`K/N` as (K, N), for the command line."""
    match = re.fullmatch(r"([1-9][0-9]*)/([1-9][0-9]*)", text)
    if match:
        part, parts = map(int, match.groups())
        if part <= parts:
            return part, parts
    raise argparse.ArgumentTypeError(f"{text!r} is not K/N with K from 1 to N")
