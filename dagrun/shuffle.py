"""The shuffle's disk side: sorted runs that a worker spills when its buffer fills, read back as streams.

A run is a series of blocks, each a 4-byte little-endian length and then one zlib-compressed block in
dagrun.shm's format: a marshalled list of records. A zero length ends the run. A reader holds one block
at a time, so that heapq.merge can merge many runs under a worker's memory cap.
"""

import marshal
import struct
import zlib

from dagrun.shm import VERSION, cuts

LENGTH = struct.Struct("<I")  # the compressed size of the block that follows
END = LENGTH.pack(0)  # no block compresses to nothing, so a zero length can mark the run's end
LEVEL = 1  # zlib's fastest level, since a run is written once and read once


def write_run(path, records):
    """Write records, already sorted, to a new run file at path, and return the file's size."""
    with open(path, "xb") as f:  # "x" refuses an existing file, so one attempt never overwrites another's
        for start, end, _ in cuts(records):
            block = zlib.compress(marshal.dumps(records[start:end], VERSION), LEVEL)
            f.write(LENGTH.pack(len(block)))
            f.write(block)
        f.write(END)  # without it, a run cut short at a block boundary would read as a shorter run
        return f.tell()


def read_run(path):
    """Yield the records of the run at path in order, decompressing one block at a time."""
    with open(path, "rb") as f:
        while (header := f.read(LENGTH.size)) != END:
            if len(header) < LENGTH.size:
                raise EOFError(f"the run {path} ends without its end marker")
            (length,) = LENGTH.unpack(header)
            yield from marshal.loads(zlib.decompress(f.read(length)))
