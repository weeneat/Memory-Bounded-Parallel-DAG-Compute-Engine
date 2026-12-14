"""Move rows of the access log from a forked producer to this process, timing the wall clock and both
processes' CPU seconds: run from the repository root as taskset -c 2,3 python3 -m bench.transfer"""

import os
import resource
import socket
import time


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
    ready = control.recv(64)
    if not ready:
        os.waitpid(pid, 0)
        raise RuntimeError("the producer died before it was ready")
    start, wall = cpu(), time.perf_counter()
    control.sendall(b"g")
    count = consume()
    wall, mine = time.perf_counter() - wall, cpu() - start
    producer = float(control.recv(64))
    os.waitpid(pid, 0)
    control.close()
    return count, int(ready), wall, producer, mine
