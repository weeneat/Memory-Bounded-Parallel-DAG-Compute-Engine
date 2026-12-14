import os
import unittest

from bench.shm import PATH, block_writer, one_loop, pread_block
from dagrun.shm import BLOCK, read_block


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

    def test_the_practical_reader_returns_what_read_block_returns(self):
        self.addCleanup(remove_segment)
        blocks = block_writer([b"%d" % i * (i % 50) for i in range(5_000)] + [b"x" * (BLOCK + 1), b""])
        self.assertGreater(len(blocks), 4)
        self.assertEqual([pread_block(block) for block in blocks], [read_block(block) for block in blocks])
