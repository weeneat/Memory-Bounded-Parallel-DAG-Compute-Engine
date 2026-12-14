"""Time a forked worker's whole life against bare forks: taskset -c 2 python3 -m bench.workers"""

import os
import resource
import socket
import statistics

from bench.harness import bench, machine_state
from dagrun.ipc import Receiver, send
from dagrun.workers import start_worker

LIVES = 200


def fork_only():  # CPython's floor for creating and reaping a process
    if (pid := os.fork()) == 0:
        os._exit(0)
    os.waitpid(pid, 0)


def life_raw():  # the cheapest code doing a worker's life: fork, one raw exchange, exit and reap
    ours, theirs = socket.socketpair()
    if (pid := os.fork()) == 0:
        theirs.sendall(theirs.recv(64))
        os._exit(0)
    ours.sendall(b"x")
    ours.recv(64)
    os.waitpid(pid, 0)


def life_ours():  # start a worker, run one task, close its socket and reap it
    pid, sock = start_worker(abs)
    send(sock, (0, -1))
    receiver = Receiver(sock)
    while not receiver.receive():
        pass
    sock.close()
    os.waitpid(pid, 0)


if __name__ == "__main__":
    with open("/proc/self/status") as f:
        anon = next(int(line.split()[1]) for line in f if line.startswith("RssAnon"))
    print(f"{machine_state()}; RssAnon {anon / 1024:.1f} MiB")
    for fn in (fork_only, life_raw, life_ours):
        faults = resource.getrusage(resource.RUSAGE_CHILDREN).ru_minflt
        times = bench(fn.__name__, lambda: [fn() for _ in range(LIVES)], 7)
        faults = (resource.getrusage(resource.RUSAGE_CHILDREN).ru_minflt - faults) / (7 * LIVES)
        each = statistics.median(times) / LIVES * 1e6
        print(f"{'':24} {each:.0f} us each, {faults:.0f} faults per child")
