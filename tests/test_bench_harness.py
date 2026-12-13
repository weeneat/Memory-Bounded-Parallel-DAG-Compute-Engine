import os
import tempfile
import unittest

from bench.harness import make_log


class MakeLogTest(unittest.TestCase):
    def test_same_seed_gives_same_bytes_of_whole_five_field_rows(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        first, second = os.path.join(tmp.name, "a.csv"), os.path.join(tmp.name, "b.csv")
        make_log(first, 100_000)
        make_log(second, 100_000)
        with open(first, "rb") as a, open(second, "rb") as b:
            data = a.read()
            self.assertEqual(data, b.read())
        self.assertGreaterEqual(len(data), 100_000)
        self.assertTrue(data.endswith(b"\n"))
        self.assertTrue(all(len(row.split(b",")) == 5 for row in data.splitlines()))
