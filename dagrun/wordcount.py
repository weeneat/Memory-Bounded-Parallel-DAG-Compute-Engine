"""Count words in parallel: each worker counts the words of one newline-aligned range of a file."""

import collections

from dagrun.scheduler import Pool
from dagrun.splits import read_blocks, split_ranges


def count_range(task):
    """Count the words, runs of bytes between ASCII whitespace, in bytes [start, end) of path."""
    path, start, end = task
    counts = collections.Counter()
    for block in read_blocks(path, start, end):  # each block ends a line, so no word is cut in two
        counts.update(block.split())
    return counts


def word_count(path, workers):
    """Count the words of path on that many forked workers and merge their counts."""
    pool = Pool(count_range, workers)
    try:
        total = collections.Counter()
        for counts in pool.map([(path, start, end) for start, end in split_ranges(path, workers)]):
            total.update(counts)
        return total
    finally:
        pool.close()
