"""Time BlockWriter packing 100 MiB of access-log rows into a /dev/shm segment, and read_block reading
them back, each against the fastest CPython found: run from the repository root as
taskset -c 3 python3 -m bench.shm"""

import os

from bench.harness import MiB, bench, machine_state, make_log
from dagrun.ipc import HEADER
from dagrun.shm import BLOCK, HEAD, SHM, UNPACK, BlockWriter, read_block

LOG = "work/access-256MiB-seed7.csv"
NAME = f"dagrun-{os.getpid()}-bench"
PATH = os.path.join(SHM, NAME)


def block_writer(records):
    writer = BlockWriter(NAME)
    for record in records:
        writer.write(record)
    return writer.close()


def one_loop(records):  # the fastest CPython found: the same segment from one loop over local names
    fd = os.open(PATH, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    pending, offset, pack = bytearray(), 0, HEADER.pack
    for record in records:
        if len(pending) + 4 + len(record) > BLOCK:
            os.pwrite(fd, pending, offset)
            offset += len(pending) + -len(pending) % 4096
            pending = bytearray()
        pending += pack(len(record))
        pending += record
    os.pwrite(fd, pending, offset)
    os.close(fd)


def pread_block(block):  # the fastest CPython found: one pread into bytes, then read_block's loop
    name, offset, length = block
    fd = os.open(os.path.join(SHM, name), os.O_RDONLY)
    try:
        data = os.pread(fd, length, offset)
    finally:
        os.close(fd)
    records, pos = [], 0
    while pos < length:
        (size,) = UNPACK(data, pos)
        pos += HEAD
        records.append(data[pos:pos + size])
        pos += size
    return records


def read_all(read, blocks):  # what each timed read does: every block, dropping its rows as a reducer would
    for block in blocks:
        read(block)


def life(fn, records):  # what each timed call does: create, fill and delete one segment
    try:
        fn(records)
    finally:
        os.unlink(PATH)


if __name__ == "__main__":
    make_log(LOG, 256 * MiB)
    with open(LOG, "rb") as f:  # whole rows, without their newlines
        records = f.read(100 * MiB).rpartition(b"\n")[0].split(b"\n")
    payload = sum(map(len, records))
    print(f"{machine_state()}\ninput: {len(records)} rows of {LOG}, {payload} bytes")
    for fn in (block_writer, one_loop):
        bench(fn.__name__, lambda fn=fn: life(fn, records), 7, payload)
    try:  # one segment, written once, for the readers
        blocks = block_writer(records)
        for fn in (read_block, pread_block):
            bench(fn.__name__, lambda fn=fn: read_all(fn, blocks), 7, payload)
    finally:
        os.unlink(PATH)
