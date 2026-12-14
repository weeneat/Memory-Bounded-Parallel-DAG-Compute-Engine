import marshal
import mmap
import os
import unittest

from dagrun.shm import BLOCK, PREFIX, SHM, BlockWriter, read_block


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
        for record in records:
            writer.write(record)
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
        writer.write(b"first")
        with self.assertRaises(FileExistsError):
            BlockWriter(writer.name)
        self.assertEqual(read_records(*writer.close()[0]), [b"first"])
        self.assertEqual(self.writer("empty").close(), [])

    def test_read_block_returns_one_blocks_records_and_leaves_nothing_open_or_mapped(self):
        records = [b"x" * (2 * BLOCK), b""] + [b"%d," % i * (i % 30) for i in range(3_000)] + [b""]
        writer = self.writer("read")
        for record in records:
            writer.write(record)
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
        writer.write("é")  # marshal writes it as 2 bytes of UTF-8, though len() counts 1
        with self.assertRaisesRegex(TypeError, "records must be bytes"):
            writer.flush()
        os.close(writer.fd)
