import itertools
import marshal
import mmap
import os
import unittest
from unittest import mock

from dagrun.shm import BLOCK, PREFIX, SHM, BlockWriter, cuts, read_block


def read_records(name, offset, length):
    """Parse one block's records, reading the segment as a plain file."""
    with open(os.path.join(SHM, name), "rb") as f:
        data = os.pread(f.fileno(), length, offset)
    if data[:1] != b"[" or any(data[i:i + 1] != b"s" for i in record_starts(data)):
        raise ValueError("not a list of bytes in marshal's format 2")
    return marshal.loads(data)


def record_starts(data):
    """Where each record's type byte sits in a marshalled list of bytes."""
    pos, count = PREFIX, int.from_bytes(data[1:PREFIX], "little")
    for _ in range(count):
        yield pos
        pos += PREFIX + int.from_bytes(data[pos + 1:pos + PREFIX], "little")


class BlockWriterTest(unittest.TestCase):
    def writer(self, tag):
        """A writer of a new segment, which the test removes even if it fails."""
        writer = BlockWriter(f"dagrun-{os.getpid()}-test-{tag}")
        self.addCleanup(os.unlink, os.path.join(SHM, writer.name))
        return writer

    def test_blocks_hold_whole_records_and_start_where_mmap_can_map(self):
        a, b = b"a" * 32_761, b"b" * 32_760  # 5 + (5 + 32,761) + (5 + 32,760): a block exactly
        tight = b"t" * (BLOCK - 18)  # leaves 8 bytes, one short of what a 4-byte record takes
        records = [a, b, b"x" * (2 * BLOCK), tight, b"four"]
        records += [b"%d" % i * (i % 40) for i in range(4_000)]
        writer = self.writer("pack")
        writer.write(records)
        blocks = writer.close()
        self.assertEqual([r for block in blocks for r in read_records(*block)], records)
        self.assertEqual([length for _, _, length in blocks[:3]], [BLOCK, 2 * BLOCK + 2 * PREFIX, BLOCK - 8])
        for block in blocks:  # a block is longer than BLOCK only to hold one longer record
            self.assertTrue(block[2] <= BLOCK or len(read_records(*block)) == 1)
        firsts = [read_records(*block)[0] for block in blocks]
        for (_, start, length), (_, next_start, _), first in zip(blocks, blocks[1:], firsts[1:]):
            self.assertEqual(next_start % mmap.ALLOCATIONGRANULARITY, 0)
            self.assertTrue(0 <= next_start - start - length < mmap.ALLOCATIONGRANULARITY)
            self.assertGreater(length + PREFIX + len(first), BLOCK)  # the next record did not fit

    def test_an_existing_segment_is_never_overwritten_and_no_records_make_no_blocks(self):
        writer = self.writer("once")
        writer.write([b"first"])
        with self.assertRaises(FileExistsError):
            BlockWriter(writer.name)
        self.assertEqual(read_records(*writer.close()[0]), [b"first"])
        self.assertEqual(self.writer("empty").close(), [])

    def test_read_block_returns_one_blocks_records_and_leaves_nothing_open_or_mapped(self):
        records = [b"x" * (2 * BLOCK), b""] + [b"%d," % i * (i % 30) for i in range(3_000)] + [b""]
        writer = self.writer("read")
        writer.write(records)
        blocks = writer.close()
        fds = len(os.listdir("/proc/self/fd"))
        read = [read_block(block) for block in blocks]
        self.assertEqual(read, [read_records(*block) for block in blocks])
        self.assertEqual([r for block in read for r in block], records)
        self.assertEqual(len(os.listdir("/proc/self/fd")), fds)
        with open("/proc/self/maps") as f:
            self.assertNotIn(writer.name, f.read())

    def test_a_record_that_is_not_bytes_is_refused_rather_than_misplaced(self):
        writer = self.writer("str")
        with self.assertRaisesRegex(TypeError, "records must be bytes"):
            writer.write(["é"])  # marshal writes it as 2 bytes of UTF-8, though len() counts 1
        self.assertEqual(writer.close(), [])  # nothing was written

    def test_a_short_write_raises_and_records_no_block(self):
        writer = self.writer("short")
        with mock.patch("os.pwrite", return_value=3), self.assertRaisesRegex(OSError, "short write"):
            writer.write([b"abc"])  # a 13-byte block, of which the stub reports 3 bytes written
        self.assertEqual(writer.close(), [])

    def test_each_call_starts_a_new_block_and_close_releases_the_descriptor(self):
        fds = len(os.listdir("/proc/self/fd"))
        writer = self.writer("calls")
        writer.write([b"a"])
        writer.write([])  # no records: no block
        writer.write([b"b", b"c"])
        blocks = writer.close()
        self.assertEqual(len(os.listdir("/proc/self/fd")), fds)
        self.assertEqual([read_records(*block) for block in blocks], [[b"a"], [b"b", b"c"]])


class CutsTest(unittest.TestCase):
    def test_each_slice_is_the_most_one_block_holds_and_its_exact_size(self):
        records = [b"a" * 32_761, b"b" * 32_760]  # 5 + (5 + 32,761) + (5 + 32,760): a block exactly
        records += [b"s" * 10] * 9_000 + [b"m" * 3_000] * 60 + [b""] * 20_000  # guesses that grow and shrink
        records += [b"x" * (BLOCK + 1)] + [b"t" * 40] * 5_000  # one record too long for any block
        slices = list(itertools.islice(cuts(records), len(records) + 1))  # stops a cut that never ends
        covered = [i for start, end, _ in slices for i in range(start, end)]
        self.assertEqual(covered, list(range(len(records))))  # every record once, in order
        for start, end, length in slices:
            self.assertEqual(len(marshal.dumps(records[start:end], 2)), length)
            self.assertTrue(length <= BLOCK or end - start == 1)  # longer only to hold one longer record
            if end < len(records):
                self.assertGreater(length + PREFIX + len(records[end]), BLOCK)  # the next did not fit
        self.assertEqual(slices[0], (0, 2, BLOCK))
        self.assertIn((29_062, 29_063, BLOCK + 1 + 2 * PREFIX), slices)
        self.assertEqual(list(cuts([])), [])

    def test_each_guess_starts_from_the_last_blocks_count(self):
        class Counted(list):  # counts the records looked up one at a time, as stepping does
            steps = 0

            def __getitem__(self, i):
                Counted.steps += isinstance(i, int)
                return list.__getitem__(self, i)

        slices = list(cuts(Counted([b"r" * 47] * 20_000)))  # 52 bytes each: 1,260 records a block
        self.assertEqual(len(slices), 16)
        self.assertLess(Counted.steps, 2_600)  # 2 a record as the first block grows, then 1 a block
