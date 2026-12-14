import os
import tempfile
import unittest

from dagrun.sort import map_task, reduce_task, run, sample_bounds
from dagrun.splits import split_ranges


class SortTasksTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.lines = [b"%06d" % (i * 7919 % 200_000) for i in range(200_000)] + [b"", b"", b"zz"]
        self.path = os.path.join(self.dir, "input")
        with open(self.path, "wb") as f:
            f.write(b"\n".join(self.lines))  # the last line, b"zz", has no newline

    def test_sampled_bounds_cut_the_lines_into_ranges_of_about_equal_count(self):
        bounds = sample_bounds(self.path, 4)
        self.assertEqual(bounds, sorted(bounds))
        self.assertLessEqual(set(bounds), set(self.lines))  # whole lines, never pieces of one
        for bound, expected in zip(bounds, (b"050000", b"100000", b"150000")):
            self.assertLess(abs(int(bound) - int(expected)), 5_000)  # within 2.5% of the 200,000 lines
        self.assertEqual(sample_bounds(self.path, 4), bounds)  # the same seed samples the same lines
        self.assertEqual(sample_bounds(self.path, 1), [])
        open(os.path.join(self.dir, "empty"), "wb").close()
        self.assertEqual(sample_bounds(os.path.join(self.dir, "empty"), 4), [])

    def test_map_and_reduce_tasks_sort_every_line_by_range(self):
        bounds = [b"050000", b"100000", b"150000"]
        runs = []
        for i, (start, end) in enumerate(split_ranges(self.path, 3)):
            result, pid, peak = run((map_task, (self.path, start, end, f"{self.dir}/m{i}", 100_000, bounds)))
            runs += result
            self.assertEqual(pid, os.getpid())
            self.assertGreater(peak, 10 << 20)  # bytes, though getrusage reports KiB
        self.assertGreater(len(runs), 3 * 4)  # each task reads four 128 KiB blocks, each past the budget
        parts = [os.path.join(self.dir, f"part{p}") for p in range(4)]
        for p, part in enumerate(parts):
            reduce_task([path for q, path, _ in runs if q == p], part)
        output = b"".join(open(part, "rb").read() for part in parts)
        self.assertEqual(output, b"".join(line + b"\n" for line in sorted(self.lines)))
