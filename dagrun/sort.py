"""The external sort: sample range bounds, spill sorted runs from map tasks, merge each range."""

import contextlib
import functools
import os
import random
import resource
import tempfile

from dagrun.scheduler import Pool
from dagrun.shuffle import SpillBuffer, merge_runs, write_lines
from dagrun.splits import read_blocks, split_ranges
from dagrun.workers import vm_size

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


def external_sort(path, out, workers, *, budget=64 << 20, cap=None, spill_dir=None):
    """Sort path's lines into the new file out on forked workers, as LC_ALL=C sort would: each map task
    spills sorted runs past 80% of budget bytes, and each sampled range of lines is one reduce task."""
    bounds = sample_bounds(path, workers)
    return run_job(path, out, workers, functools.partial(map_task, bounds=bounds), reduce_task,
                   len(bounds) + 1, budget=budget, cap=cap, spill_dir=spill_dir)


def run_job(path, out, workers, map_task, reduce_task, partitions, *, budget, cap, spill_dir):
    """Run map_task(path, start, end, prefix, budget) on workers ranges of path's lines, then
    reduce_task(paths, part) on each partition's runs, on forked workers, and join the parts into out.

    A forked worker starts with this process's address space, so budget must fit in cap, the limit on
    each worker's, less that. The runs go to a directory made in spill_dir, or else beside out, and
    removed however the job ends. Returns the number of runs, the bytes spilled and each worker's peak
    RSS, by pid.
    """
    if cap is not None and budget > cap - (mapped := vm_size()):  # checked before anything is made
        raise ValueError(f"budget {budget:,} exceeds cap {cap:,} less the {mapped:,} bytes mapped here")
    spill_dir = spill_dir or os.path.dirname(os.path.abspath(out))  # a disk, unlike /tmp here
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)  # fail now, not after sorting
    try:
        with tempfile.TemporaryDirectory(prefix="dagrun-spill-", dir=spill_dir) as spill:
            with contextlib.closing(Pool(run, workers, cap)) as pool:  # reaped before their runs go
                maps = pool.map([(map_task, (path, start, end, f"{spill}/m{i}", budget))
                                 for i, (start, end) in enumerate(split_ranges(path, workers))])
                runs = [entry for result, _, _ in maps for entry in result]  # by map task, then by spill
                parts = [f"{spill}/part{p}" for p in range(partitions)]
                reduces = pool.map([(reduce_task, ([name for q, name, _ in runs if q == p], part))
                                    for p, part in enumerate(parts)])
            for part in parts:  # the kernel appends each part to out, with no copy through Python
                with open(part, "rb") as f:
                    while os.sendfile(fd, f.fileno(), None, 1 << 30):  # None: from f's position, moving it
                        pass
    except BaseException:  # Ctrl-C too: leave no partial output
        os.unlink(out)
        raise
    finally:
        os.close(fd)
    peaks = {}
    for _, pid, peak in maps + reduces:  # a worker's peak is the largest it reported
        peaks[pid] = max(peaks.get(pid, 0), peak)
    return {"runs": len(runs), "spilled": sum(size for _, _, size in runs), "peaks": peaks}
