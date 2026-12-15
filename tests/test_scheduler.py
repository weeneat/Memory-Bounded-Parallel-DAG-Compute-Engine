import os
import resource
import signal
import time
import unittest

from dagrun.ipc import send
from dagrun.scheduler import Pool, TaskFailed


class PoolTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(signal.signal, signal.SIGALRM, signal.signal(signal.SIGALRM, self.too_slow))
        # Every 10 s, interrupt whatever blocks, so a hung run fails instead of stopping the suite.
        signal.setitimer(signal.ITIMER_REAL, 10, 10)
        self.addCleanup(signal.setitimer, signal.ITIMER_REAL, 0)

    def too_slow(self, signum, frame):
        raise TimeoutError("the test took over 10 s")

    def pool(self, handler, n, cap=None):
        pool = Pool(handler, n, cap)
        self.addCleanup(pool.close)  # reaps the workers even when the test fails
        return pool

    def test_results_come_back_in_task_order_from_every_worker(self):
        for n in range(1, 5):
            with self.subTest(workers=n):
                pool = self.pool(lambda task: (task * task, os.getpid()), n)
                pids = [pid for pid, _ in pool.workers.values()]
                results = pool.map(range(10))
                self.assertEqual([square for square, _ in results], [i * i for i in range(10)])
                self.assertEqual({pid for _, pid in results}, set(pids))
                self.assertEqual(pool.map([]), [])
                pool.close()
                for pid in pids:  # reaped, so no longer a child of this process
                    self.assertRaises(ChildProcessError, os.waitpid, pid, os.WNOHANG)

    def test_answers_waits_for_a_worker_and_returns_every_answer_one_read_completes(self):
        pool = self.pool(lambda task: task * 2, 2)
        first, second = pool.workers
        send(first, (7, 10))
        send(first, (8, -1))
        time.sleep(0.5)  # the worker answers both long before this ends, so one read takes both
        self.assertEqual(pool.answers(), [(first, 7, True, 20), (first, 8, True, -2)])
        send(second, (9, 4))
        self.assertEqual(pool.answers(), [(second, 9, True, 8)])  # waits for that worker, which answers

    def test_answers_reports_each_killed_worker_once_it_is_reaped_and_replaced(self):
        pool = self.pool(lambda task: time.sleep(task) or task, 2)
        (first, (one, _)), (second, (two, _)) = pool.workers.items()
        send(first, (1, 60))  # each sleeps a minute, unless killed
        send(second, (2, 60))
        time.sleep(0.2)  # both have read their tasks
        send(second, (3, 0))  # left unread, so that reading its socket gives ECONNRESET, not end of file
        os.kill(one, signal.SIGKILL)
        os.kill(two, signal.SIGKILL)
        deaths = []
        while len(deaths) < 2:
            deaths += pool.answers()
        self.assertEqual(set(deaths), {(first, None, False, f"worker {one} was killed by signal 9"),
                                       (second, None, False, f"worker {two} was killed by signal 9")})
        for pid in (one, two):
            self.assertRaises(ChildProcessError, os.waitpid, pid, os.WNOHANG)  # reaped
        self.assertEqual((first.fileno(), second.fileno()), (-1, -1))  # closed
        self.assertEqual(pool.map([0.01, 0]), [0.01, 0])  # on the new workers, which are waited on

    def test_no_worker_holds_the_coordinators_end_of_any_pair_or_its_selector(self):
        pool = self.pool(abs, 3)
        os.kill(next(iter(pool.workers.values()))[0], signal.SIGKILL)
        self.assertEqual(len(pool.answers()), 1)  # its death; a fourth worker is forked after the selector
        pool.map(range(3))  # one task each, so every worker has closed what it inherited
        ours = {f"socket:[{os.fstat(sock.fileno()).st_ino}]" for sock in pool.workers}
        ours.add("anon_inode:[eventpoll]")  # the selector's epoll instance
        for pid, _ in pool.workers.values():
            fds = os.listdir(f"/proc/{pid}/fd")
            self.assertFalse({os.readlink(f"/proc/{pid}/fd/{fd}") for fd in fds} & ours)

    def test_a_reply_larger_than_the_receive_buffer_arrives_whole(self):
        pool = self.pool(lambda n: b"x" * n, 2)
        self.assertEqual(pool.map([3_000_000, 5]), [b"x" * 3_000_000, b"x" * 5])

    def test_a_failed_task_raises_with_the_workers_traceback(self):
        pool = self.pool(lambda task: 1 // task, 3)
        with self.assertRaisesRegex(TaskFailed, r"(?s)task 2 failed:.*ZeroDivisionError"):
            pool.map([1, 2, 0, 3])

    def test_a_map_fails_naming_a_worker_that_died_which_is_reaped_and_replaced(self):
        pool = self.pool(lambda task: os._exit(3) if task == 2 else task, 2)
        with self.assertRaisesRegex(TaskFailed, r"^worker \d+ exited with status 3$") as caught:
            pool.map(range(5))
        self.assertRaises(ChildProcessError, os.waitpid, int(str(caught.exception).split()[1]), os.WNOHANG)
        self.assertEqual(len(pool.workers), 2)

    def test_every_worker_runs_under_the_pools_memory_cap(self):
        pool = self.pool(lambda task: (os.getpid(), resource.getrlimit(resource.RLIMIT_AS)), 3, cap=2**40)
        results = pool.map(range(6))  # 1 TiB: a cap no task here comes near
        self.assertEqual({pid for pid, _ in results}, {pid for pid, _ in pool.workers.values()})
        self.assertEqual({limits for _, limits in results}, {(2**40, 2**40)})
