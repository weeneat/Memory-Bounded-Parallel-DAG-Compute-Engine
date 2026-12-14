import collections
import os
import sys
import tempfile
import unittest
from unittest import mock

from bench.aggregate import pipeline

HOG = [sys.executable, "-c",  # a sort that first fills 64 MiB
       "import sys; b = b'x' * (64 << 20); sys.stdout.buffer.writelines(sorted(sys.stdin.buffer))"]


class PipelineTest(unittest.TestCase):
    def test_awk_sort_and_uniq_count_the_third_field_as_a_counter_does(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        log = os.path.join(tmp.name, "log.csv")
        paths = [b"/api/items/%d" % (i * 7 % 13) if i % 4 else b"/api/users" for i in range(999)]
        rows = [b"t,GET,%s,200,%d" % (path, i) for i, path in enumerate(paths)]
        with open(log, "wb") as f:
            f.write(b"\n".join(rows) + b"\n")
        counts, _, rss = pipeline(log)
        self.assertEqual(counts, collections.Counter(row.split(b",")[2] for row in rows))
        self.assertGreater(rss, 1 << 20)
        with mock.patch("bench.aggregate.GNU", HOG):  # a sort that holds 64 MiB, more than awk or uniq
            hog_counts, _, hog_rss = pipeline(log)
        self.assertEqual(hog_counts, counts)
        self.assertGreater(hog_rss, 64 << 20)  # the largest of the three peaks, not the smallest
