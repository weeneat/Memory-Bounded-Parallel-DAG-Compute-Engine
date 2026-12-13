"""Cut an input file into newline-aligned byte ranges, so no line belongs to two map tasks."""

import io
import itertools
import os

CHUNK = 128 * 1024  # bytes per read() system call when scanning for newlines or reading lines


def next_line_start(fd, offset):
    """Return the first offset >= offset where a line begins, or the end of the file."""
    if offset == 0:
        return 0
    pos = offset - 1  # if the byte before offset is b"\n", a line begins exactly at offset
    while chunk := os.pread(fd, CHUNK, pos):
        newline = chunk.find(b"\n")
        if newline >= 0:
            return pos + newline + 1
        pos += len(chunk)
    return pos


def split_ranges(path, n):
    """Return at most n contiguous [start, end) ranges that cover path and begin at line starts."""
    if n < 1:
        raise ValueError(f"need at least one split, got {n}")
    fd = os.open(path, os.O_RDONLY)
    try:
        size = os.fstat(fd).st_size
        bounds = [0]
        for i in range(1, n):
            target = i * size // n
            if target > bounds[-1]:  # a long line may already reach past this target
                bounds.append(next_line_start(fd, target))
    finally:
        os.close(fd)
    bounds.append(size)
    return [(start, end) for start, end in zip(bounds, bounds[1:]) if start < end]


def read_blocks(path, start, end):
    """Yield [start, end) in blocks of about CHUNK bytes; every block but the last ends a line."""
    fd = os.open(path, os.O_RDONLY)
    try:
        while start < end:
            block = os.pread(fd, min(CHUNK, end - start), start)
            if not block:  # the file shrank after it was split
                return
            if start + len(block) < end:  # end at the last b"\n"; the next block rereads the rest
                cut = block.rfind(b"\n") + 1
                if cut == 0:  # a line longer than CHUNK: read all of it, but never past end
                    stop = min(next_line_start(fd, start + len(block)), end)
                    block = os.pread(fd, stop - start, start)
                else:
                    block = block[:cut]
            start += len(block)
            yield block
    finally:
        os.close(fd)


def read_lines(path, start, end):
    """Iterate over the lines of [start, end) as bytes, each keeping its b"\\n" if it has one."""
    # BytesIO shares each block without copying it and splits it into lines in C, as a file would.
    return itertools.chain.from_iterable(map(io.BytesIO, read_blocks(path, start, end)))
