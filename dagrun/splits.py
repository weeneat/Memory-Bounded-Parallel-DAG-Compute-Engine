"""Cut an input file into newline-aligned byte ranges, so no line belongs to two map tasks."""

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


def read_lines(path, start, end):
    """Yield each line of [start, end) as bytes, keeping its b"\\n" if it has one."""
    with open(path, "rb", buffering=CHUNK) as f:
        f.seek(start)
        while start < end:
            line = f.readline(end - start)  # the limit keeps a changed file from reading past end
            if not line:  # the file shrank after it was split
                return
            start += len(line)
            yield line
