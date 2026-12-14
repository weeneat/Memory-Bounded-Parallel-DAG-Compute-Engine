"""Time BlockWriter packing 100 MiB of access-log rows into a /dev/shm segment, against the same steps
in one loop: run from the repository root as taskset -c 3 python3 -m bench.shm"""

import os

from bench.harness import MiB, bench, machine_state, make_log
from dagrun.ipc import HEADER
from dagrun.shm import BLOCK, SHM, BlockWriter

LOG = "work/access-256MiB-seed7.csv"
NAME = f"dagrun-{os.getpid()}-bench"
PATH = os.path.join(SHM, NAME)


def block_writer(records):
    writer = BlockWriter(NAME)
    for record in records:
        writer.write(record)
    writer.close()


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
