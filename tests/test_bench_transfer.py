import gc
import os
import signal
import socket
import time
import unittest
import warnings

from bench.transfer import batches, by_descriptor, by_queue, transfer
from dagrun.ipc import Receiver, send
from dagrun.segments import owned
from dagrun.shm import BLOCK, SHM, BlockWriter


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


def reap(pid):
    """Kill and reap a child that a failed test left running; do nothing if it was reaped already."""
    try:
        if os.waitpid(pid, os.WNOHANG) == (0, 0):  # still running, and still this process's child
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
    except ChildProcessError:
        pass


ROWS = [b"%d" % i * (i % 50) for i in range(5_000)] + [b"", b"x" * 100_000, b"end"]  # one row past a block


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

        with warnings.catch_warnings(record=True) as caught:  # a socket left open warns when freed
            warnings.simplefilter("always", ResourceWarning)
            with self.assertRaisesRegex(RuntimeError, "died"):
                transfer(nothing, lambda: 1 / 0, 1)
            gc.collect()
        self.assertEqual([w.message for w in caught if w.category is ResourceWarning], [])
        try:  # no child of this process has exited without being reaped
            self.assertEqual(os.waitpid(-1, os.WNOHANG), (0, 0))
        except ChildProcessError:  # this process has no children at all
            pass

    def test_a_failing_consumer_has_the_producer_killed_and_reaped_before_the_error_goes_on(self):
        r, w = os.pipe()
        self.addCleanup(os.close, r)
        self.addCleanup(os.close, w)

        def method():  # a producer that would write a segment in 5 s, and a consumer that fails first
            def produce(rows, passes):
                signal.signal(signal.SIGTERM, signal.SIG_IGN)  # deaf to it, as one stuck in C code would be
                os.write(w, b"%d" % os.getpid())
                time.sleep(5)
                BlockWriter(f"{prefix}late").close()

            def consume():  # fails as owned()'s SIGTERM handler would make it fail
                pids.append(int(os.read(r, 32)))
                raise SystemExit(128 + signal.SIGTERM)

            return produce, consume

        pids, start = [], time.monotonic()
        with owned() as prefix, self.assertRaises(SystemExit):
            transfer(method, lambda: [], 1)
        self.addCleanup(reap, pids[0])
        self.assertLess(time.monotonic() - start, 2)  # killed, not waited for
        with self.assertRaises(ChildProcessError):  # and reaped
            os.waitpid(pids[0], os.WNOHANG)

    def test_a_queue_delivers_every_row_of_every_pass(self):
        count, nbytes, _, _, _ = transfer(by_queue, lambda: ROWS, 3)
        self.assertEqual((count, nbytes), (3 * len(ROWS), 3 * sum(map(len, ROWS))))

    def test_each_batch_ends_as_soon_as_its_rows_fill_a_block(self):
        packed = [[len(row) + 4 for row in batch] for batch in batches(ROWS)]
        self.assertEqual([row for batch in batches(ROWS) for row in batch], ROWS)
        self.assertGreater(len(packed), 5)
        for sizes in packed[:-1]:
            self.assertGreaterEqual(sum(sizes), BLOCK)  # full
            self.assertLess(sum(sizes[:-1]), BLOCK)  # and not before its last row

    def test_descriptors_deliver_every_row_and_leave_no_segment_or_open_socket(self):
        with warnings.catch_warnings(record=True) as caught, owned() as prefix:
            warnings.simplefilter("always", ResourceWarning)
            count, nbytes, _, _, _ = transfer(lambda: by_descriptor(prefix), lambda: ROWS, 3)
            gc.collect()
            left = [name for name in os.listdir(SHM) if name.startswith(prefix)]
        self.assertEqual((count, nbytes), (3 * len(ROWS), 3 * sum(map(len, ROWS))))
        self.assertEqual(left, [])  # each segment was deleted once read
        self.assertEqual([w.message for w in caught if w.category is ResourceWarning], [])
