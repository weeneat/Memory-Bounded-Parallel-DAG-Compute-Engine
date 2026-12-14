"""Records in 64 KiB blocks of /dev/shm segments, which processes pass as (name, offset, length).

A segment is a file in /dev/shm, a RAM-backed filesystem. Each block is one list of records, each bytes,
in marshal's format 2, which C code packs and parses: a type byte and a 4-byte count, then a type byte,
a 4-byte length and the bytes of each record. Each block starts where mmap can map from, so that a reader
can map one block instead of receiving its bytes through a socket.
"""

import marshal
import mmap
import os

BLOCK = 64 * 1024  # the most bytes in a block, unless one record is longer
SHM = "/dev/shm"
VERSION = 2  # marshal's format 2 has no back-references: it writes every record out in full
PREFIX = 5  # what it writes before the list and before each record: a type byte and a 4-byte number


def cuts(records, size=len):
    """Yield (start, end, length) for consecutive slices of records, each the most that one block holds.

    size(record) is a record's marshalled length less PREFIX: len for bytes, as BlockWriter needs.
    """
    start, count = 0, 1
    while start < len(records):
        end = min(start + count, len(records))  # first guess: as many records as the last block held
        length = PREFIX * (end - start + 1) + sum(map(size, records[start:end]))
        while end < len(records) and length + PREFIX + size(records[end]) <= BLOCK:
            length += PREFIX + size(records[end])
            end += 1
        while length > BLOCK and end - start > 1:  # too many: drop records, keeping at least one
            end -= 1
            length -= PREFIX + size(records[end])
        yield start, end, length
        start, count = end, end - start


class BlockWriter:
    """Write records into a new segment, packed into blocks."""

    def __init__(self, name):
        self.name, self.offset, self.blocks = name, 0, []
        # O_EXCL refuses an existing name, so one attempt never overwrites another's output
        self.fd = os.open(os.path.join(SHM, name), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)

    def write(self, records):
        """Write a list of records into as few blocks as hold them; the next call starts a new block."""
        for start, end, length in cuts(records):
            self.put(marshal.dumps(records[start:end], VERSION), length)

    def put(self, block, length):
        """Write one block, which must be length bytes long, where mmap can map it from."""
        if len(block) != length:  # a record other than bytes may not take PREFIX + len() bytes
            raise TypeError(f"records must be bytes: a block of {len(block)} bytes, not {length}")
        if os.pwrite(self.fd, block, self.offset) != length:
            raise OSError(f"short write to {SHM}/{self.name}")
        self.blocks.append((self.name, self.offset, length))
        # mmap maps only from multiples of 4096 bytes on Linux; the gap up to one is left unwritten
        self.offset += length + -length % mmap.ALLOCATIONGRANULARITY

    def close(self):
        """Close the segment and return the descriptors of its blocks."""
        os.close(self.fd)
        return self.blocks


def read_block(block):
    """Map one block, given as (name, offset, length), and return its list of records.

    Only the block's own pages are mapped, never the whole segment, so that a worker under a memory cap
    can read a block of a segment larger than its cap. A failed mapping deletes nothing.
    """
    name, offset, length = block
    fd = os.open(os.path.join(SHM, name), os.O_RDONLY)
    try:
        window = mmap.mmap(fd, length, prot=mmap.PROT_READ, offset=offset)
    finally:
        os.close(fd)  # the mapping keeps its pages reachable without the descriptor
    with window:  # marshal copies each record out, so none keeps the mapping open after the return
        return marshal.loads(window)
