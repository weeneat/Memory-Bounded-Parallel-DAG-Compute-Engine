import operator
import os
import tempfile
import unittest
import zlib

from dagrun.aggregate import aggregate


class AggregateTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir, self.path = tmp.name, os.path.join(tmp.name, "input")
        row = b"2026-12-07T10:00:%02dZ,GET,/api/items/%d,200,%d"  # each 300 rows hold all 300 keys once
        self.rows = [row % (i % 60, i * 7919 % 300, i % 1999 + 1) for i in range(3_000)]
        with open(self.path, "wb") as f:
            f.write(b"\n".join(self.rows) + b"\n")

    def test_each_op_folds_a_field_by_key_as_one_pass_over_the_rows_would(self):
        for op, fold in (("count", operator.add), ("sum", operator.add), ("min", min), ("max", max)):
            expected = {}
            for row in self.rows:
                fields = row.split(b",")
                value = 1 if op == "count" else int(fields[4])
                expected[fields[2]] = fold(expected[fields[2]], value) if fields[2] in expected else value
            out = os.path.join(self.dir, op)
            stats = aggregate(self.path, out, 3, 2, op, 4, budget=46_000)  # 200 keys a spill, of 300
            with open(out, "rb") as f:
                pairs = [line.rsplit(b",", 1) for line in f.read().splitlines()]
            self.assertEqual({key: int(partial) for key, partial in pairs}, expected)
            self.assertEqual([key for key, _ in pairs],  # each partition in turn, its keys in order
                             sorted(expected, key=lambda key: (zlib.crc32(key) % 3, key)))
            self.assertGreater(stats["runs"], 3 * 3 * 2)  # each map task spilled more than twice
        self.assertEqual(sorted(os.listdir(self.dir)), ["count", "input", "max", "min", "sum"])  # no runs
