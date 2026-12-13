"""Time dagrun.ipc between processes on two cores against raw socket calls: python3 -m bench.ipc"""

import multiprocessing
import os
import pickle
import socket
import statistics

from bench.harness import MiB, bench, machine_state
from dagrun.ipc import Receiver, send

TASK, TRIPS = ("map", 3, "work/access-256MiB-seed7.csv", 67210509, 134421057), 10_000
BIG = b"x" * (64 * MiB)  # one large message, as a big task result would be


def framed_echo(sock):  # answer every message with the same object, as a worker answers a task
    receiver = Receiver(sock)
    while True:
        for message in receiver.receive():
            send(sock, message)


def raw_echo(sock):  # the same without frames, trusting each recv() to return one whole message
    while data := sock.recv(65536):
        sock.sendall(pickle.dumps(pickle.loads(data), pickle.HIGHEST_PROTOCOL))


def serve_big(sock):  # answer every message with BIG
    receiver = Receiver(sock)
    while True:
        for _ in receiver.receive():
            send(sock, BIG)


def serve_big_raw(sock):  # answer every byte with BIG's bytes alone
    while sock.recv(1):
        sock.sendall(BIG)


if __name__ == "__main__":
    (framed, framed_end), (raw, raw_end), (big, big_end), (big_raw, big_raw_end) = (
        socket.socketpair() for _ in range(4))
    os.sched_setaffinity(0, {4})  # a forked child inherits its parent's CPU set
    children = ((framed_echo, framed_end), (raw_echo, raw_end),
                (serve_big, big_end), (serve_big_raw, big_raw_end))
    for serve, end in children:
        multiprocessing.get_context("fork").Process(target=serve, args=(end,), daemon=True).start()
    os.sched_setaffinity(0, {2})
    print(f"{machine_state()}; the parent runs on CPU 2, its children on CPU 4")
    replies, big_replies, buf = Receiver(framed), Receiver(big), bytearray(len(BIG))

    def ours():
        for _ in range(TRIPS):
            send(framed, TASK)
            while not replies.receive():
                pass

    def raw_floor():
        for _ in range(TRIPS):
            raw.sendall(pickle.dumps(TASK, pickle.HIGHEST_PROTOCOL))
            pickle.loads(raw.recv(65536))

    def transfer_ours():  # one 64 MiB message
        send(big, None)
        while not big_replies.receive():
            pass

    def transfer_raw(fresh=False):  # the cheapest equivalent: recv_into a reused or a new buffer
        big_raw.send(b"g")
        view = memoryview(bytearray(len(BIG)) if fresh else buf)
        while view:
            view = view[big_raw.recv_into(view):]

    for fn in (ours, raw_floor):
        fn()  # warm up
        times = bench(fn.__name__, fn, 7)
        print(f"{'':24} {statistics.median(times) / TRIPS * 1e6:.2f} us per round trip")
    transfers = (("transfer_ours", transfer_ours), ("transfer_raw", transfer_raw),
                 ("transfer_raw_fresh", lambda: transfer_raw(fresh=True)))
    for name, fn in transfers:
        fn()
        bench(name, fn, 7, len(BIG))
