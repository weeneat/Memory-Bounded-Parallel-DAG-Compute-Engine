import os
import pathlib
import signal
import time
import unittest

from dagrun.segments import delete, owned, sweep
from dagrun.shm import SHM


def dead_pid():
    """The pid of a child that has exited and been reaped, which no process has for now."""
    pid = os.fork()
    if pid == 0:
        os._exit(0)
    os.waitpid(pid, 0)
    return pid


def coordinator(body):
    """Fork a coordinator that makes three segments under owned(), then runs body; return its pid once
    the segments exist. It exits with 1 if body raised, else 0, or 2 if SIGTERM's handler stayed changed.
    """
    ready_r, ready_w = os.pipe()
    pid = os.fork()
    if pid == 0:
        status = 1
        try:
            with owned() as prefix:
                for worker in range(3):
                    pathlib.Path(SHM, f"{prefix}w{worker}").touch(mode=0o600, exist_ok=False)
                os.write(ready_w, b"r")
                body()
            status = 0 if signal.getsignal(signal.SIGTERM) == signal.SIG_DFL else 2
        finally:
            os._exit(status)
    os.close(ready_w)
    os.read(ready_r, 1)  # end of file instead, if the child died first
    os.close(ready_r)
    return pid


def segments_of(pid):
    return sorted(name for name in os.listdir(SHM) if name.startswith(f"dagrun-{pid}-"))


class SegmentsTest(unittest.TestCase):
    def make(self, *names):
        for name in names:
            path = pathlib.Path(SHM, name)
            path.touch(mode=0o600, exist_ok=False)
            self.addCleanup(path.unlink, missing_ok=True)

    def left(self, *names):
        return [name for name in names if pathlib.Path(SHM, name).exists()]

    def test_delete_removes_one_coordinators_segments_and_no_others(self):
        pid = dead_pid()
        mine = [f"dagrun-{pid}-w0", f"dagrun-{pid}-w1-s0p3a0"]
        others = [f"dagrun-{pid}0-w0", f"dagrun-{pid + 1}-w0"]  # a longer pid, and the next one
        self.make(*mine, *others)
        self.assertEqual(delete(pid), 2)
        self.assertEqual(self.left(*mine, *others), others)

    def test_sweep_deletes_only_the_segments_of_coordinators_no_longer_running(self):
        pid = dead_pid()
        dead = [f"dagrun-{pid}-w0", f"dagrun-{pid}-w1"]
        # this process, pid 1 (root's, so os.kill raises PermissionError), and two names with no pid
        kept = [f"dagrun-{os.getpid()}-w0", "dagrun-1-w0", f"dagrun-test{pid}-w0", "dagrun-99999999999-w0"]
        self.make(*dead, *kept)
        swept = sweep()  # other dead coordinators' leftovers, if any, are swept too
        self.assertIn(pid, swept)
        self.assertNotIn(os.getpid(), swept)
        self.assertEqual(self.left(*dead, *kept), kept)

    def finish(self, pid, sig=None):
        """Send sig, if given, then reap the coordinator: return its exit code and the segments it left."""
        self.addCleanup(delete, pid)  # if the test fails, its segments must still go
        if sig is not None:
            os.kill(pid, sig)
        return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), segments_of(pid)

    def test_a_coordinator_deletes_its_segments_however_it_ends(self):
        def succeed():
            pass

        def fail():
            raise ValueError("a task failed")

        def wait():
            time.sleep(60)

        for body, sig, code in ((succeed, None, 0), (fail, None, 1), (wait, signal.SIGINT, 1),
                                (wait, signal.SIGTERM, 1)):
            with self.subTest(body=body.__name__, sig=sig):
                self.assertEqual(self.finish(coordinator(body), sig), (code, []))

    def test_the_next_coordinator_sweeps_what_a_killed_one_left(self):
        pid = coordinator(lambda: time.sleep(60))
        left = [f"dagrun-{pid}-w0", f"dagrun-{pid}-w1", f"dagrun-{pid}-w2"]
        self.assertEqual(self.finish(pid, signal.SIGKILL), (-signal.SIGKILL, left))
        self.assertEqual(self.finish(coordinator(lambda: None)), (0, []))
        self.assertEqual(segments_of(pid), [])
