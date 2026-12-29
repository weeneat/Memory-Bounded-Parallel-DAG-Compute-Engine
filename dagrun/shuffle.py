"""The shuffle's disk side: sorted runs that a worker spills when its buffer fills, read back as streams.

A run is a series of blocks, each a 4-byte little-endian length and then one zlib-compressed block in
dagrun.shm's format: a marshalled list of records. A zero length ends the run. A reader holds one block
at a time, so that heapq.merge can merge many runs under a worker's memory cap.
"""

import bisect
import collections
import errno
import heapq
import itertools
import marshal
import operator
import os
import struct
import zlib
from sys import getsizeof

from dagrun.shm import BLOCK, PREFIX, SHM, VERSION, BlockWriter, cuts, read_block

LENGTH = struct.Struct("<I")  # the compressed size of the block that follows
END = LENGTH.pack(0)  # no block compresses to nothing, so a zero length can mark the run's end
LEVEL = 1  # zlib's fastest level, since a run is written once and read once
# What a held record costs beyond its length, measured for log rows: 47.3 bytes of object header,
# allocator rounding and list slot, plus 8 for its slot in a partition's slice while spilling
OVERHEAD = 56
# What a held pair costs beyond its key's and its value's own sizes: the pair, 64 bytes as allocated,
# 8-byte slots in the held list, a partition's list and a sort's keys, and the allocator's rounding
HELD = 96
KEY, VALUE = operator.itemgetter(0), operator.itemgetter(1)
BATCH = 1024  # pairs charged at once, in C: the most by which a buffer can pass its limit


def write_run(path, records, size=len, *, indexed=False):
    """Write records, already sorted, to a new run file at path, and return the file's size."""
    with open(path, "xb") as f:  # "x" refuses an existing file, so one attempt never overwrites another's
        index = []
        for start, end, _ in cuts(records, size):  # size, as cuts takes it, for records other than bytes
            if indexed:
                index.append((records[end - 1][0], f.tell()))
            block = zlib.compress(marshal.dumps(records[start:end], VERSION), LEVEL)
            f.write(LENGTH.pack(len(block)))
            f.write(block)
        f.write(END)  # without it, a run cut short at a block boundary would read as a shorter run
        if indexed:
            trailer = marshal.dumps(index, VERSION)
            f.write(trailer)
            f.write(LENGTH.pack(len(trailer)))
        return f.tell()


def shared_run(name, pairs, allowance):
    """Try a tail in page-aligned blocks. Return None if disk should take the whole run."""
    writer = BlockWriter(name)
    keep = False
    try:
        start = 0
        while start < len(pairs):
            end = min(start + 1024, len(pairs))
            while len(data := marshal.dumps(pairs[start:end], VERSION)) > BLOCK:
                if end == start + 1:
                    return None
                end = (start + end) // 2
            if writer.offset + len(data) > allowance:
                return None
            writer.put(data, len(data))
            start = end
        keep = True
        return tuple(writer.blocks), writer.offset
    finally:
        writer.close()
        if not keep:
            os.unlink(os.path.join(SHM, name))


def seek_range(f, low):
    """Seek to the first block whose last key could be in the range, including ties."""
    f.seek(-LENGTH.size, os.SEEK_END)
    length, = LENGTH.unpack(f.read(LENGTH.size))
    f.seek(-LENGTH.size - length, os.SEEK_END)
    index = marshal.loads(f.read(length))
    pos = bisect.bisect_left(index, low, key=KEY)
    if pos == len(index):
        return False
    f.seek(index[pos][1])
    return True


def read_run(path, low=None):
    """Yield the records of the run at path in order, decompressing one block at a time."""
    if isinstance(path, tuple):
        for block in path:
            yield from read_block(block)
        return
    with open(path, "rb") as f:
        if low is not None and str(path).endswith(".range") and not seek_range(f, low):
            return
        while (header := f.read(LENGTH.size)) != END:
            if len(header) < LENGTH.size:
                raise EOFError(f"the run {path} ends without its end marker")
            (length,) = LENGTH.unpack(header)
            yield from marshal.loads(zlib.decompress(f.read(length)))


def merge_runs(paths):
    """Yield the records of the sorted runs at paths as one sorted stream, holding one block of each."""
    return heapq.merge(*map(read_run, paths))


def write_lines(path, records):
    """Write records to a new file at path, each followed by a newline, and return the file's size."""
    records = iter(records)  # islice below must resume where the last batch stopped, not restart
    with open(path, "xb") as f:
        while batch := list(itertools.islice(records, 4096)):  # join a batch in C, then write it once
            f.write(b"\n".join(batch))
            f.write(b"\n")
        return f.tell()


class SpillBuffer:
    """A map task's records, held until they would pass 80% of budget bytes, then sorted and spilled.

    Each spill writes one run per range partition. bounds lists the first record of each partition but
    the first, in order: partition p holds the records r with bounds[p - 1] <= r < bounds[p].
    """

    def __init__(self, prefix, budget, bounds=()):
        self.prefix, self.limit, self.bounds = prefix, budget * 4 // 5, [*bounds, None]
        self.records, self.held, self.runs = [], 0, []  # runs: (partition, path, size), in spill order

    def extend(self, records):
        """Hold a list of records, first spilling what is held if they would take it past the limit."""
        cost = sum(map(len, records)) + OVERHEAD * len(records)  # the same records always cost the same
        if self.held + cost > self.limit and self.records:
            self.spill()
        self.records += records
        self.held += cost

    def spill(self):
        """Sort what is held and write each partition's share of it as a run."""
        self.records.sort()
        start = 0
        for partition, bound in enumerate(self.bounds):
            end = len(self.records) if bound is None else bisect.bisect_left(self.records, bound, start)
            if start < end:
                path = f"{self.prefix}-{len(self.runs)}"
                self.runs.append((partition, path, write_run(path, self.records[start:end])))
            start = end
        self.records, self.held = [], 0

    def finish(self):
        """Spill what is still held and return every run as (partition, path, size)."""
        if self.records:
            self.spill()
        return self.runs


def place(key, partitions):
    """Return key's hash partition: crc32 of its str(), which, unlike hash(), is the same in every process
    and every run for keys of one type among str, bytes, int, float and tuples of them. A str is its own
    str(), so no copy is made of it, as repr() would make."""
    return zlib.crc32(str(key).encode()) % partitions


class ShuffleBuffer:
    """A stage task's (key, value) pairs, held until they would pass 80% of budget bytes, then spilled as
    one run per hash partition, sorted by key, stably, so that equal keys keep the order they came in.
    With one partition no key is hashed. With a stride, every stride-th key of each run, from the first,
    joins a sample, from which a range shuffle picks its bounds."""

    def __init__(self, prefix, budget, partitions, stride=None):
        self.prefix, self.limit, self.partitions, self.stride = prefix, budget * 4 // 5, partitions, stride
        self.count = 0
        self.pairs, self.held, self.runs, self.sample = [], 0, [], []  # runs: (partition, path, size)

    def extend(self, pairs):
        """Hold pairs, charged in batches of BATCH, first spilling if a batch would take the charge past the
        limit. A key or value is charged its own size, not that of the objects it holds."""
        pairs = iter(pairs)  # islice below must resume where the last batch stopped, not restart
        while batch := list(itertools.islice(pairs, BATCH)):
            self.count += len(batch)
            cost = sum(map(getsizeof, map(KEY, batch))) + sum(map(getsizeof, map(VALUE, batch)))
            cost += HELD * len(batch)
            if self.held + cost > self.limit and self.pairs:
                self.spill()
            self.pairs += batch
            self.held += cost

    def spill(self, segment=None, allowance=4 << 20):
        """Write the pairs held as sorted runs, one per partition that has any, and drop them."""
        parts = collections.defaultdict(list)
        for pair in self.pairs:
            parts[place(pair[0], self.partitions) if self.partitions > 1 else 0].append(pair)
        self.pairs, self.held = [], 0
        for partition, pairs in sorted(parts.items()):
            pairs.sort(key=KEY)
            if self.stride:
                self.sample += map(KEY, pairs[::self.stride])
            if segment and allowance:
                try:
                    shared = shared_run(f"{segment}-{partition}", pairs, allowance)
                except OSError as error:
                    if error.errno != errno.ENOSPC:
                        raise
                    shared = None
                if shared:
                    self.runs.append((partition, *shared))
                    allowance -= shared[1]
                    continue
            guess = len(marshal.dumps(pairs[0], VERSION)) - PREFIX  # blocks cut as if all were this size
            path = f"{self.prefix}-{len(self.runs)}"
            if self.stride:
                path += ".range"
            size = write_run(path, pairs, lambda pair: guess, indexed=bool(self.stride))
            self.runs.append((partition, path, size))


def merge_pairs(paths):
    """The pairs of the sorted runs at paths as one stream in key order. Equal keys come in the order of
    paths, then of each run, so a key's values keep the order they came in."""
    return heapq.merge(*map(read_run, paths), key=KEY)


def group_runs(paths):
    """Yield (key, [value, ...]) for each key of the sorted runs at paths, in key order."""
    for key, pairs in itertools.groupby(merge_pairs(paths), KEY):
        yield key, list(map(VALUE, pairs))


def join_groups(left, right):
    """Yield (key, (value, other)) for each value of a left group with each other of the right group of
    the same key, as run_local's join pairs them. Both are iterators of (key, values) in key order."""
    group = next(right, None)
    for key, values in left:
        while group is not None and group[0] < key:  # right keys that no left key has
            group = next(right, None)
        if group is not None and group[0] == key:
            yield from ((key, (value, other)) for value in values for other in group[1])


def range_of(paths, low, high):
    """The values of the sorted runs at paths whose keys k have low <= k < high, in key order, as an
    iterator; None leaves that end open. A run is read only up to its first block past high."""
    pairs = heapq.merge(*(read_run(path, low) for path in paths), key=KEY)
    if low is not None:
        pairs = itertools.dropwhile(lambda pair: pair[0] < low, pairs)
    if high is not None:
        pairs = itertools.takewhile(lambda pair: pair[0] < high, pairs)
    return map(VALUE, pairs)
