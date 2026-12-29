"""Move rows of the access log from a forked producer to this process, timing the wall clock and both
processes' CPU seconds: run from the repository root as taskset -c 2,3 python3 -m bench.transfer"""

import multiprocessing
import os
import resource
import signal
import socket
import statistics
import time

from bench.harness import MiB, machine_state, make_log
from dagrun.ipc import Receiver, send
from dagrun.segments import owned
from dagrun.shm import SHM, BlockWriter, cuts, read_block


def cpu():
    """CPU seconds this process has used so far, in user and kernel mode, counting all its threads."""
    usage = resource.getrusage(resource.RUSAGE_SELF)
    return usage.ru_utime + usage.ru_stime


def transfer(method, load, passes):
    """Fork a producer that loads its rows, waits for the go, then sends them passes times by method,
    while this process receives them. method() returns produce(rows, passes), run in the producer,
    and consume(), run here, which returns how many rows it received. Return the rows received, the
    bytes sent, the wall seconds, and the CPU seconds the producer and this process spent after the go.
    """
    produce, consume = method()
    control, theirs = socket.socketpair()
    pid = os.fork()
    if pid == 0:
        status = 1
        try:
            rows = load()
            theirs.sendall(b"%d" % (passes * sum(map(len, rows))))
            theirs.recv(1)  # the go
            start = cpu()
            produce(rows, passes)
            theirs.sendall(b"%.6f" % (cpu() - start))
            status = 0
        finally:
            os._exit(status)
    theirs.close()  # so that recv() sees end of file if the producer dies
    try:
        ready = control.recv(64)
        if not ready:
            raise RuntimeError("the producer died before it was ready")
        start, wall = cpu(), time.perf_counter()
        control.sendall(b"g")
        count = consume()
        wall, mine = time.perf_counter() - wall, cpu() - start
        producer = float(control.recv(64))
    except BaseException:  # left running, the producer could block forever or write after the cleanup
        os.kill(pid, signal.SIGKILL)
        raise
    finally:
        os.waitpid(pid, 0)
        control.close()
    return count, int(ready), wall, producer, mine


def by_queue():
    """Send the rows through a multiprocessing.Queue, in the same lists as the descriptor method's blocks."""
    queue = multiprocessing.get_context("fork").Queue()

    def produce(rows, passes):
        for _ in range(passes):
            for start, end, _ in cuts(rows):
                queue.put(rows[start:end])
        queue.put(None)
        queue.close()
        queue.join_thread()  # wait until the feeder thread has written everything to the pipe

    def consume():
        count = 0
        while (batch := queue.get()) is not None:
            count += len(batch)
        return count

    return produce, consume


def by_descriptor(prefix):
    """Write each pass into a /dev/shm segment, and send its blocks' descriptors through a socket pair."""
    ours, theirs = socket.socketpair()

    def produce(rows, passes):
        for i in range(passes):
            writer = BlockWriter(f"{prefix}transfer{i}")
            writer.write(rows)
            send(theirs, (writer.name, writer.close()))
        send(theirs, None)

    def consume():  # read every block, deleting each segment once read, as a reducer's coordinator would
        theirs.close()  # the producer has its own copy
        receiver, count = Receiver(ours), 0
        with ours:
            while True:
                for message in receiver.receive():
                    if message is None:
                        return count
                    for block in message[1]:
                        count += len(read_block(block))
                    os.unlink(os.path.join(SHM, message[0]))

    return produce, consume


def payload(path, size):
    """Whole rows up to the payload target, then a final fragment for the exact byte count."""
    with open(path, "rb") as source:
        rows = source.read(size + size // 10 + 1024).split(b"\n")
    extra = sum(map(len, rows)) - size
    if extra < 0:
        raise ValueError("not enough payload")
    while rows and len(rows[-1]) <= extra:
        extra -= len(rows.pop())
    if extra:
        rows[-1] = rows[-1][:-extra]
    return rows


if __name__ == "__main__":
    LOG = "work/access-256MiB-seed7.csv"
    make_log(LOG, 256 * MiB)
    load = lambda: payload(LOG, 100 * MiB)
    expected = len(load())
    print(machine_state())
    with owned() as prefix:
        methods = {"descriptor": lambda: by_descriptor(prefix), "queue": by_queue}
        for passes, reps in ((1, 7), (5, 3)):  # 100 MiB and 500 MiB, the methods interleaved
            runs = [[transfer(method, load, passes) for method in methods.values()] for _ in range(reps)]
            if any(r[:2] != (expected * passes, 100 * MiB * passes) for pair in runs for r in pair):
                raise ValueError("incomplete transfer")
            for name, results in zip(methods, zip(*runs)):  # each method's runs: medians and spreads
                count, nbytes, wall, producer, consumer = map(statistics.median, zip(*results))
                walls, cpus = sorted(r[2] for r in results), sorted(r[3] + r[4] for r in results)
                print(f"{name:10} {nbytes / MiB:.1f} MiB, {count:,} rows: wall {wall:.3f} s [{walls[0]:.3f}-"
                      f"{walls[-1]:.3f}], {nbytes / MiB / wall:.1f} MiB/s; CPU {producer:.3f} s producer + "
                      f"{consumer:.3f} s consumer [{cpus[0]:.3f}-{cpus[-1]:.3f} s in all]")
