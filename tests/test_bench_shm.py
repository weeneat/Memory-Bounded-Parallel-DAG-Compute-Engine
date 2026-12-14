import os
import unittest

from bench.shm import PATH, block_writer, life, read_all
from dagrun.shm import BLOCK, read_block

RECORDS = [b"%d" % i * (i % 50) for i in range(5_000)] + [b"x" * (BLOCK + 1), b"", b"end"]


def remove_segment():
    if os.path.exists(PATH):
        os.unlink(PATH)


class ShmBenchTest(unittest.TestCase):
    def test_the_timed_writer_and_reader_return_every_record(self):
        self.addCleanup(remove_segment)
        blocks = block_writer(RECORDS)
        self.assertGreater(len(blocks), 4)
        self.assertEqual([r for block in blocks for r in read_block(block)], RECORDS)
        seen = []
        read_all(seen.append, blocks)
        self.assertEqual(seen, blocks)  # every block, once, in order

    def test_a_timed_write_deletes_its_segment_even_when_it_fails(self):
        self.addCleanup(remove_segment)
        life(block_writer, RECORDS)
        self.assertFalse(os.path.exists(PATH))
        with self.assertRaises(TypeError):
            life(block_writer, RECORDS + [None])  # len(None) fails after the segment was created
        self.assertFalse(os.path.exists(PATH))
