"""The aggregate job: SUM, COUNT, MIN or MAX of one field of a CSV file's rows, grouped by another."""

import functools
import operator

from dagrun.combine import CombineBuffer, PairBuffer, fold_runs
from dagrun.sort import run_job
from dagrun.splits import read_blocks

FOLDS = {"sum": operator.add, "count": operator.add, "min": min, "max": max}  # COUNT sums a 1 per row


def map_task(path, start, end, prefix, budget, *, partitions, fold, key, value, combine):
    """Fold the rows of bytes [start, end) of path, as pairs of field key and integer field value, or 1
    if value is None, into partials spilled as runs by hash partition, and return the runs. Without
    combine, the pairs are spilled unfolded, as a job without a combiner spills them."""
    buffer = (CombineBuffer(prefix, budget, partitions, fold) if combine
              else PairBuffer(prefix, budget, partitions))
    for block in read_blocks(path, start, end):
        rows = (line.split(b",") for line in block.split(b"\n") if line)  # lazily: no list of rows
        buffer.extend((row[key], 1 if value is None else int(row[value])) for row in rows)
    buffer.spill()
    return buffer.runs


def reduce_task(paths, out, *, fold):
    """Write each key of the runs at paths with its folded partial into the new file out, as key,value
    lines in key order, and return the file's size."""
    with open(out, "xb") as f:
        f.writelines(b"%s,%d\n" % pair for pair in fold_runs(paths, fold))
        return f.tell()


def aggregate(path, out, workers, key, op, value=None, *, combine=True, budget=64 << 20, cap=None,
              spill_dir=None):
    """Write op, a name in FOLDS, of integer field value of path's rows, grouped by field key, into the new
    file out as key,value lines: one hash partition per worker, each with its keys in byte order. Fields
    count from 0, and COUNT takes no value. Without combine, the map tasks spill every pair unfolded.
    The job runs as run_job runs it, and returns what it returns.
    """
    value = None if op == "count" else value
    maps = functools.partial(map_task, partitions=workers, fold=FOLDS[op], key=key, value=value,
                             combine=combine)
    reduces = functools.partial(reduce_task, fold=FOLDS[op])
    return run_job(path, out, workers, maps, reduces, workers, budget=budget, cap=cap, spill_dir=spill_dir)
