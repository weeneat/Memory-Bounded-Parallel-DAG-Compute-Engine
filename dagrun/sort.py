"""The external sort's tasks: sample range bounds, spill sorted runs from map tasks, merge each range."""

import os
import random
import resource

from dagrun.shuffle import SpillBuffer, merge_runs, write_lines
from dagrun.splits import read_blocks

SAMPLE = 4096  # bytes read at each sampled offset, enough to hold the line that starts after it


def sample_bounds(path, partitions, samples=10_000, seed=7):
    """Return partitions - 1 sampled lines that cut path's lines into ranges of about equal count."""
    rng, lines = random.Random(seed), []
    fd = os.open(path, os.O_RDONLY)
    try:
        size = os.fstat(fd).st_size
        for _ in range(samples if size else 0):
            chunk = os.pread(fd, SAMPLE, rng.randrange(size))
            start = chunk.find(b"\n") + 1  # the first line that starts inside the chunk
            end = chunk.find(b"\n", start)
            if end >= 0:  # that line ends inside the chunk too; with no newline at all, both finds fail
                lines.append(chunk[start:end])
    finally:
        os.close(fd)
    lines.sort()
    return [lines[len(lines) * p // partitions] for p in range(1, partitions)] if lines else []


def map_task(path, start, end, prefix, budget, bounds):
    """Spill the lines of bytes [start, end) of path as sorted runs, and return the runs."""
    buffer = SpillBuffer(prefix, budget, bounds)
    for block in read_blocks(path, start, end):
        lines = block.split(b"\n")
        if not lines[-1]:  # the block's last newline ends its last line rather than starting another
            lines.pop()
        buffer.extend(lines)
    return buffer.finish()


def reduce_task(paths, out):
    """Merge the sorted runs at paths into a new part file out, and return its size."""
    return write_lines(out, merge_runs(paths))


def run(task):
    """Call a (function, args) task, returning its result with this worker's pid and peak RSS in bytes."""
    function, args = task
    return function(*args), os.getpid(), resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
