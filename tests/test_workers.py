import os
import select
import signal
import unittest

from dagrun.ipc import Receiver, send
from dagrun.workers import start_worker


class WorkerTest(unittest.TestCase):
    def start(self, handler, inherited=()):
        pid, sock = start_worker(handler, inherited)
        sock.settimeout(5)  # a lost reply fails the test instead of hanging it
        self.addCleanup(self.reap, pid, sock)
        return pid, sock

    def reap(self, pid, sock):
        sock.close()
        try:
            if os.waitpid(pid, os.WNOHANG) == (0, 0):  # still running after a failed test
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
        except ChildProcessError:
            pass  # exit_code() has already reaped it

    def exit_code(self, pid, timeout=5):
        """Wait for pid to exit, at most timeout seconds, and return its exit code."""
        fd = os.pidfd_open(pid)  # becomes readable when the process exits
        try:
            self.assertTrue(select.select([fd], [], [], timeout)[0], f"worker {pid} did not exit")
        finally:
            os.close(fd)
        return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])

    def test_a_worker_answers_in_order_and_reports_a_failed_task(self):
        pid, sock = self.start(lambda n: 10 // n)
        for message in ((0, 5), (1, 0), (2, 2)):
            send(sock, message)
        replies, receiver = [], Receiver(sock)
        while len(replies) < 3:
            replies += receiver.receive()
        self.assertEqual([r[:2] for r in replies], [(0, True), (1, False), (2, True)])
        self.assertEqual((replies[0][2], replies[2][2]), (2, 5))
        self.assertIn("ZeroDivisionError", replies[1][2])
        sock.close()
        self.assertEqual(self.exit_code(pid), 0)

    def test_closing_a_socket_stops_its_worker_while_later_workers_run(self):
        first, first_sock = self.start(abs)
        self.start(abs, inherited=[first_sock])  # forked while first_sock was open
        first_sock.close()
        self.assertEqual(self.exit_code(first), 0)

    def test_the_coordinator_sees_end_of_file_when_a_worker_dies(self):
        pid, sock = self.start(lambda task: os._exit(3))
        send(sock, (0, None))
        self.assertRaises(EOFError, Receiver(sock).receive)
        self.assertEqual(self.exit_code(pid), 3)
