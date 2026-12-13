"""Benchmark newline-aligned splits and line reading against the OS's and CPython's limits.

Run from the repository root: taskset -c 2 python3 -m bench.splits
"""

import os
import statistics

from bench.harness import MiB, bench, machine_state, make_log
from dagrun.splits import CHUNK, read_lines, split_ranges

PATH = "work/access-256MiB-seed7.csv"


def os_ceiling():
    """Copy every byte from the page cache into one reused buffer: the least work any reader does."""
    buf = bytearray(CHUNK)
    with open(PATH, "rb", buffering=0) as f:
        while f.readinto(buf):
            pass


def python_floor():
    """CPython's cheapest line loop: one bytes object per line, with no generator and no limit."""
    with open(PATH, "rb", buffering=CHUNK) as f:
        for _ in f:
            pass


def ours():
    """Split the file into 4 ranges and read every line of each in turn, as 4 map tasks would."""
    for start, end in split_ranges(PATH, 4):
        for _ in read_lines(PATH, start, end):
            pass


if __name__ == "__main__":
    os.makedirs("work", exist_ok=True)
    make_log(PATH, 256 * MiB)
    with open(PATH, "rb") as f:
        lines = sum(chunk.count(b"\n") for chunk in iter(lambda: f.read(CHUNK), b""))
    size = os.path.getsize(PATH)
    print(f"{machine_state()}\ninput {PATH}: {size} bytes, {lines} lines")
    bench("split_ranges(n=4)", lambda: split_ranges(PATH, 4), 1000)
    for fn in (os_ceiling, python_floor, ours):
        fn()  # warm the page cache and the code paths before timing
        times = bench(fn.__name__, fn, 7, size)
        print(f"{'':24} {statistics.median(times) / lines * 1e9:.1f} ns per line")
