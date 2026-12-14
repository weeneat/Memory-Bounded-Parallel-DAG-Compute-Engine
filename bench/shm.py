"""Time BlockWriter packing 100 MiB of access-log rows into a /dev/shm segment, and read_block reading
them back: run from the repository root as taskset -c 3 python3 -m bench.shm"""

import os

from bench.harness import MiB, bench, machine_state, make_log
from dagrun.shm import SHM, BlockWriter, read_block

LOG = "work/access-256MiB-seed7.csv"
NAME = f"dagrun-{os.getpid()}-bench"
PATH = os.path.join(SHM, NAME)


def block_writer(records):
    writer = BlockWriter(NAME)
    for record in records:
        writer.write(record)
    return writer.close()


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
    bench("block_writer", lambda: life(block_writer, records), 7, payload)
    try:  # one segment, written once, for the reader
        blocks = block_writer(records)
        bench("read_block", lambda: read_all(read_block, blocks), 7, payload)
    finally:
        os.unlink(PATH)
