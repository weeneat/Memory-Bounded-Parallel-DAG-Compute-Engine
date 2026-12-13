"""Time dagrun.ipc between processes on two cores against raw socket calls: python3 -m bench.ipc"""

import multiprocessing
import os
import pickle
import socket
import statistics

from bench.harness import bench, machine_state
from dagrun.ipc import Receiver, send

TASK, TRIPS = ("map", 3, "work/access-256MiB-seed7.csv", 67210509, 134421057), 10_000


def framed_echo(sock):  # answer every message with the same object, as a worker answers a task
    receiver = Receiver(sock)
    while True:
        for message in receiver.receive():
            send(sock, message)


def raw_echo(sock):  # the same without frames, trusting each recv() to return one whole message
    while data := sock.recv(65536):
        sock.sendall(pickle.dumps(pickle.loads(data), pickle.HIGHEST_PROTOCOL))


if __name__ == "__main__":
    (framed, framed_end), (raw, raw_end) = socket.socketpair(), socket.socketpair()
    os.sched_setaffinity(0, {4})  # a forked child inherits its parent's CPU set
    for serve, end in ((framed_echo, framed_end), (raw_echo, raw_end)):
        multiprocessing.get_context("fork").Process(target=serve, args=(end,), daemon=True).start()
    os.sched_setaffinity(0, {2})
    print(f"{machine_state()}; the parent runs on CPU 2, its children on CPU 4")
    replies = Receiver(framed)

    def ours():
        for _ in range(TRIPS):
            send(framed, TASK)
            while not replies.receive():
                pass

    def raw_floor():
        for _ in range(TRIPS):
            raw.sendall(pickle.dumps(TASK, pickle.HIGHEST_PROTOCOL))
            pickle.loads(raw.recv(65536))

    for fn in (ours, raw_floor):
        fn()  # warm up
        times = bench(fn.__name__, fn, 7)
        print(f"{'':24} {statistics.median(times) / TRIPS * 1e6:.2f} us per round trip")
