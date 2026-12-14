import os
import pathlib
import re
import resource
import tempfile
import unittest
from unittest import mock

from dagrun.scheduler import TaskFailed
from dagrun.sort import external_sort, map_task, reduce_task, run, sample_bounds
from dagrun.splits import split_ranges
from dagrun.workers import vm_size


def limit(task):  # the job's handler, reporting the worker's address-space cap in place of its peak RSS
    result, pid, _ = run(task)
    return result, pid, resource.getrlimit(resource.RLIMIT_AS)[0]


def fail(paths, part):  # at module level, so that a task can name it for a worker to look up
    raise OSError(f"no space left for {part}")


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
        output = b"".join(pathlib.Path(part).read_bytes() for part in parts)
        self.assertEqual(output, b"".join(line + b"\n" for line in sorted(self.lines)))

    def test_the_job_sorts_every_line_on_workers_and_keeps_no_runs(self):
        out, expected = os.path.join(self.dir, "out"), b"".join(line + b"\n" for line in sorted(self.lines))
        stats = external_sort(self.path, out, 3, budget=100_000)
        self.assertEqual(pathlib.Path(out).read_bytes(), expected)
        self.assertEqual(stats["runs"], 3 * 4 * 3)  # per task, a spill for each of its 4 blocks, in 3 ranges
        self.assertGreater(stats["spilled"], len(expected) // 10)  # every line, compressed under tenfold
        self.assertTrue(0 < len(stats["peaks"]) <= 3 and os.getpid() not in stats["peaks"])
        self.assertTrue(all(peak > 10 << 20 for peak in stats["peaks"].values()))
        self.assertRaises(ChildProcessError, os.waitpid, -1, os.WNOHANG)  # every worker was reaped
        self.assertEqual(sorted(os.listdir(self.dir)), ["input", "out"])  # the spill directory is gone
        self.assertRaises(FileExistsError, external_sort, self.path, out, 3)
        self.assertEqual(pathlib.Path(out).read_bytes(), expected)  # never overwritten

    def test_a_failed_job_leaves_neither_output_nor_runs(self):
        out, spill = os.path.join(self.dir, "out"), os.path.join(self.dir, "spill")
        os.mkdir(spill)
        for spill_dir, where in ((None, self.dir), (spill, spill)):  # by default, beside out
            with mock.patch("dagrun.sort.reduce_task", fail):  # fails once the map tasks have written runs
                with self.assertRaisesRegex(TaskFailed, re.escape(f"for {where}/dagrun-spill-")):
                    external_sort(self.path, out, 3, budget=100_000, spill_dir=spill_dir)
            self.assertEqual((sorted(os.listdir(self.dir)), os.listdir(spill)), (["input", "spill"], []))
        with mock.patch("dagrun.sort.sample_bounds", side_effect=KeyboardInterrupt):  # as Ctrl-C would
            self.assertRaises(KeyboardInterrupt, external_sort, self.path, out, 3)
        self.assertEqual(sorted(os.listdir(self.dir)), ["input", "spill"])

    def test_the_budget_must_fit_under_the_cap_less_what_the_coordinator_maps(self):
        out, cap = os.path.join(self.dir, "out"), vm_size() + (64 << 20)
        with self.assertRaisesRegex(ValueError, "exceeds cap"):
            external_sort(self.path, out, 3, budget=(64 << 20) + 1, cap=cap)
        self.assertEqual(os.listdir(self.dir), ["input"])  # refused before anything was made
        with mock.patch("dagrun.sort.run", limit):
            stats = external_sort(self.path, out, 3, budget=100_000, cap=cap)
        self.assertEqual(set(stats["peaks"].values()), {cap})  # and the workers ran under the cap
