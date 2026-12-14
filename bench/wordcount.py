"""Time word_count against one process and against forks that only count, on five physical cores:
run from the repository root as taskset -c 1-5 python3 -m bench.wordcount"""

import os

from bench.harness import MiB, bench, machine_state, make_text
from dagrun.splits import split_ranges
from dagrun.wordcount import count_range, word_count

PATH = "work/text-256MiB-seed7.txt"


def free_running(path, n):  # n forks that each count one range and exit: no messages, no merge
    ranges = split_ranges(path, n)
    for start, end in ranges:
        if os.fork() == 0:
            try:
                count_range((path, start, end))
            finally:
                os._exit(0)
    for _ in ranges:
        os.wait()


if __name__ == "__main__":
    make_text(PATH, 256 * MiB)
    size = os.path.getsize(PATH)
    words = sum(count_range((PATH, 0, size)).values())  # also warms the page cache
    print(f"{machine_state()}\ninput {PATH}: {size} bytes, {words} words")
    runs = [("in-process", lambda: count_range((PATH, 0, size)))] + [
        (f"{fn.__name__}({n})", lambda fn=fn, n=n: fn(PATH, n))
        for n in (1, 2, 4) for fn in (free_running, word_count)]
    for label, fn in runs:
        bench(label, fn, 7, size)  # the perf record divides each median by the word count
