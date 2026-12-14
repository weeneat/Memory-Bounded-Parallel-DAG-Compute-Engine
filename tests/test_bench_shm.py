import os
import unittest

from bench.shm import PATH, block_writer, one_loop
from dagrun.shm import BLOCK


def remove_segment():
    if os.path.exists(PATH):
        os.unlink(PATH)


class OneLoopTest(unittest.TestCase):
    def test_the_practical_baseline_writes_the_same_segment_as_block_writer(self):
        self.addCleanup(remove_segment)
        records = [b"%d" % i * (i % 50) for i in range(5_000)] + [b"x" * (BLOCK + 1), b"", b"end"]
        segments = []
        for fn in (block_writer, one_loop):
            fn(records)
            with open(PATH, "rb") as f:
                segments.append(f.read())
            os.unlink(PATH)
        self.assertGreater(len(segments[0]), 4 * BLOCK)
        self.assertEqual(segments[0], segments[1])
