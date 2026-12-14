"""Records in 64 KiB blocks of /dev/shm segments, which processes pass as (name, offset, length).

A segment is a file in /dev/shm, a RAM-backed filesystem. Each record is a 4-byte length and its bytes.
Each block holds whole records and starts where mmap can map from, so that a reader can map one block
instead of receiving its bytes through a socket.
"""

import mmap
import os

from dagrun.ipc import HEADER

BLOCK = 64 * 1024  # the most bytes in a block, unless one record is longer
SHM = "/dev/shm"
# Bound once, because the compiler gives an imported name such as HEADER no fast method call: in a
# loop, HEADER.pack and HEADER.size would be looked up again for every record (perf record 009)
PACK, UNPACK, HEAD = HEADER.pack, HEADER.unpack_from, HEADER.size
FIT = BLOCK - HEAD  # a record fits if the block then holds at most FIT bytes


class BlockWriter:
    """Write records into a new segment, packed into blocks."""

    def __init__(self, name):
        self.name, self.offset, self.blocks, self.pending = name, 0, [], bytearray()
        # O_EXCL refuses an existing name, so one attempt never overwrites another's output
        self.fd = os.open(os.path.join(SHM, name), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)

    def write(self, record):
        """Append one record, after writing out the current block if the record would not fit in it."""
        pending = self.pending  # += extends this same bytearray, so nothing needs storing back
        if len(pending) + len(record) > FIT:
            self.flush()
            pending = self.pending  # flush() started a new one
        pending += PACK(len(record))
        pending += record

    def flush(self):
        """Write the pending records, if any, as one block, so that the next record starts a new block."""
        if not self.pending:
            return
        length = len(self.pending)
        if os.pwrite(self.fd, self.pending, self.offset) != length:
            raise OSError(f"short write to {SHM}/{self.name}")
        self.blocks.append((self.name, self.offset, length))
        # mmap maps only from multiples of 4096 bytes on Linux; the gap up to one is left unwritten
        self.offset += length + -length % mmap.ALLOCATIONGRANULARITY
        self.pending = bytearray()

    def close(self):
        """Write the last block, close the segment and return the descriptors of its blocks."""
        self.flush()
        os.close(self.fd)
        return self.blocks


def read_block(block):
    """Map one block, given as (name, offset, length), and return its records as bytes.

    Only the block's own pages are mapped, never the whole segment, so that a worker under a memory cap
    can read a block of a segment larger than its cap. A failed mapping deletes nothing.
    """
    name, offset, length = block
    fd = os.open(os.path.join(SHM, name), os.O_RDONLY)
    try:
        window = mmap.mmap(fd, length, prot=mmap.PROT_READ, offset=offset)
    finally:
        os.close(fd)  # the mapping keeps its pages reachable without the descriptor
    with window:  # slicing copies each record out, so none keeps the mapping open after the return
        records, pos = [], 0
        while pos < length:
            (size,) = UNPACK(window, pos)
            pos += HEAD
            records.append(window[pos:pos + size])
            pos += size
        return records
