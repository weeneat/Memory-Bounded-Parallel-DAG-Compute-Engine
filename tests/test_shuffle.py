import os
import tempfile
import tracemalloc
import unittest
import zlib

from dagrun.shm import BLOCK
from dagrun.shuffle import LENGTH, OVERHEAD, SpillBuffer, read_run, write_run


class RunTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "run")

    def test_a_run_reads_back_its_records_in_order_and_is_compressed(self):
        records = sorted(b"2026-12-07T10:%02d:%02dZ,GET,/api/items/%d" % (i % 60, i % 37, i % 101)
                         for i in range(20_000)) + [b"z" * (2 * BLOCK)]  # and one longer than a block
        size = write_run(self.path, records)
        self.assertEqual(size, os.path.getsize(self.path))
        self.assertLess(size, sum(map(len, records)) / 4)
        self.assertEqual(list(read_run(self.path)), records)

    def test_reading_holds_one_block_of_records_at_a_time(self):
        write_run(self.path, [b"%020d" % i for i in range(200_000)])  # about 11 MB as bytes objects
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        self.assertEqual(sum(1 for _ in read_run(self.path)), 200_000)
        self.assertLess(tracemalloc.get_traced_memory()[1], 1 << 20)

    def test_a_run_is_never_overwritten_and_no_records_make_an_empty_one(self):
        self.assertEqual(write_run(self.path, []), LENGTH.size)  # the end marker alone
        with self.assertRaises(FileExistsError):
            write_run(self.path, [b"other"])
        self.assertEqual(list(read_run(self.path)), [])

    def test_a_run_cut_anywhere_raises_rather_than_ending_early(self):
        size = write_run(self.path, [b"%d" % i for i in range(10_000)])
        with open(self.path, "rb") as f:
            first = LENGTH.size + LENGTH.unpack(f.read(LENGTH.size))[0]  # where the second block starts
        cases = {"in the end marker": (size - 1, EOFError), "at the end marker": (size - 4, EOFError),
                "in the last block": (size - 5, zlib.error), "at the first block's end": (first, EOFError)}
        for where, (length, error) in cases.items():
            with self.subTest(where):
                os.truncate(self.path, length)
                with self.assertRaises(error):
                    list(read_run(self.path))


class SpillBufferTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.prefix = os.path.join(tmp.name, "s0m0a0")

    def test_held_records_spill_sorted_before_they_pass_80_percent_of_the_budget(self):
        rows = [b"%06d" % (i * 7919 % 10_000) for i in range(10_000)]  # 0 to 9999, shuffled
        buffer = SpillBuffer(self.prefix, (6 + OVERHEAD) * 1_000 * 5 // 4)  # holds 1,000 such rows
        for i in range(0, len(rows), 100):
            buffer.extend(rows[i:i + 100])
            self.assertLessEqual(buffer.held, buffer.limit)
        runs = buffer.finish()
        self.assertEqual([len(list(read_run(path))) for _, path, _ in runs], [1_000] * 10)
        for _, path, size in runs:
            self.assertEqual(size, os.path.getsize(path))
            self.assertEqual(list(read_run(path)), sorted(read_run(path)))
        self.assertEqual(sorted(r for _, path, _ in runs for r in read_run(path)), sorted(rows))

    def test_each_spill_writes_one_run_per_range_partition_that_has_records(self):
        self.assertEqual(SpillBuffer(self.prefix, 1 << 20).finish(), [])
        buffer = SpillBuffer(self.prefix, 1 << 20, [b"b", b"d"])
        buffer.extend([b"d", b"a", b"c", b"b", b"e", b"a"])
        buffer.spill()
        buffer.extend([b"c"])
        self.assertEqual([(p, list(read_run(path))) for p, path, _ in buffer.finish()],
                         [(0, [b"a", b"a"]), (1, [b"b", b"c"]), (2, [b"d", b"e"]), (1, [b"c"])])
