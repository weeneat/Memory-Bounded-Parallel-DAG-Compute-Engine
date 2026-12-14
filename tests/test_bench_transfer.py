import os
import socket
import time
import unittest

from bench.transfer import transfer
from dagrun.ipc import Receiver, send


def by_socket():
    """The simplest method: pickle each pass's rows whole through a socket pair."""
    ours, theirs = socket.socketpair()

    def produce(rows, passes):
        for _ in range(passes):
            send(theirs, rows)
        send(theirs, None)

    def consume():
        theirs.close()  # the producer has its own copy
        receiver, count = Receiver(ours), 0
        try:
            while True:
                for rows in receiver.receive():
                    if rows is None:
                        return count
                    count += len(rows)
        finally:
            ours.close()

    return produce, consume


class TransferTest(unittest.TestCase):
    def test_transfer_counts_the_rows_and_times_both_processes(self):
        rows = [b"x" * i for i in range(1000)]
        count, nbytes, wall, producer, consumer = transfer(by_socket, lambda: rows, 3)
        self.assertEqual((count, nbytes), (3000, 3 * sum(range(1000))))
        self.assertGreater(wall, 0)
        self.assertGreaterEqual(min(producer, consumer), 0)

    def test_the_producers_cpu_seconds_start_at_the_go(self):
        def load():  # 0.2 s of CPU before the go, which must not be counted
            end = time.process_time() + 0.2
            while time.process_time() < end:
                pass
            return [b"row"]

        _, _, _, producer, _ = transfer(by_socket, load, 1)
        self.assertLess(producer, 0.1)

    def test_the_cpu_seconds_count_time_in_the_kernel(self):
        def in_the_kernel():  # reading /dev/zero spends nearly all its time copying zeros in the kernel
            def produce(rows, passes):
                with open("/dev/zero", "rb", buffering=0) as zero:
                    end = time.process_time() + 0.2
                    while time.process_time() < end:
                        zero.read(1 << 20)

            return produce, lambda: 0

        _, _, _, producer, _ = transfer(in_the_kernel, lambda: [], 1)
        self.assertGreater(producer, 0.15)

    def test_a_producer_that_dies_while_loading_is_reported_and_reaped(self):
        def nothing():  # a method with nothing to close, since it never gets to run
            return (lambda rows, passes: None), (lambda: 0)

        with self.assertRaisesRegex(RuntimeError, "died"):
            transfer(nothing, lambda: 1 / 0, 1)
        try:  # no child of this process has exited without being reaped
            self.assertEqual(os.waitpid(-1, os.WNOHANG), (0, 0))
        except ChildProcessError:  # this process has no children at all
            pass
