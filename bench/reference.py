"""Compare the three-stage error count with a direct forked Counter on the same input."""

import collections
import multiprocessing
import tempfile
import time

from bench.harness import MiB, machine_state, make_log
from dagrun.dag import SUM, Dataset
from dagrun.execute import run_stages
from dagrun.splits import read_blocks, split_ranges


def errors(path):
    rows = Dataset.read_csv(path, ("ts", "method", "path", "status", "ms"))
    return (rows.filter(lambda r: r.status.startswith("5")).map(lambda r: (r.path, 1))
            .group_by_key().reduce(SUM).sort_by(lambda kv: (-kv[1], kv[0])))


def counts(task):
    return collections.Counter(fields[0] for block in read_blocks(*task)
                               for line in block.split(b"\n") if line
                               if (fields := line.rsplit(b",", 3)[1:])[1].startswith(b"5"))


def direct(path):
    with multiprocessing.get_context("fork").Pool(4) as pool:
        total = sum(pool.map(counts, [(path, *r) for r in split_ranges(path, 4)]), collections.Counter())
    return sorted(((k.decode(), n) for k, n in total.items()), key=lambda kv: (-kv[1], kv[0]))


if __name__ == "__main__":
    path = "work/access-16MiB-seed7.csv"
    make_log(path, 16 * MiB)
    print(machine_state())
    expected = direct(path)
    print(len(expected), sum(n for k, n in expected))
    for _ in range(5):
        with tempfile.TemporaryDirectory(dir="work") as where:
            start = time.perf_counter()
            result = run_stages(errors(path).node, where, 16 * MiB, 4, 4, workers=4)
            middle = time.perf_counter()
            check = direct(path)
            print(round((middle - start) * 1000, 3), round((time.perf_counter() - middle) * 1000, 3))
            if result != check or result != expected:
                raise ValueError("incorrect error counts or ordering")
