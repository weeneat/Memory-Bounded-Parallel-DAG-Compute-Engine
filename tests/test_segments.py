import os
import pathlib
import unittest

from dagrun.segments import delete, sweep
from dagrun.shm import SHM


def dead_pid():
    """The pid of a child that has exited and been reaped, which no process has for now."""
    pid = os.fork()
    if pid == 0:
        os._exit(0)
    os.waitpid(pid, 0)
    return pid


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
