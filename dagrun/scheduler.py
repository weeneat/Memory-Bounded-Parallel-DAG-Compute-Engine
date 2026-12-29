"""Run tasks on forked workers from one thread that waits on all of their sockets at once."""

import os
import selectors

from dagrun.ipc import Receiver, send
from dagrun.workers import start_worker


class TaskFailed(Exception):
    """A task raised an exception in its worker. The message holds the worker's traceback."""


class Pool:
    """n forked workers that run one handler on each task they are given.

    cap, if given, limits each worker's address space to that many bytes (see start_worker).
    """

    def __init__(self, handler, n, cap=None):
        self.handler, self.cap, self.workers = handler, cap, {}  # each worker's socket -> (pid, Receiver)
        self.selector = selectors.DefaultSelector()
        for _ in range(n):
            self.start()

    def start(self):
        """Fork a worker, which closes its copies of the selector and the others' sockets, and wait on it."""
        pid, sock = start_worker(self.handler, [*self.workers, self.selector], self.cap)
        self.workers[sock] = pid, Receiver(sock)
        self.selector.register(sock, selectors.EVENT_READ)

    def replace(self, sock):
        """Reap the worker on sock, which has died, fork another in its place and say how the first died."""
        pid, _ = self.workers.pop(sock)
        self.selector.unregister(sock)
        sock.close()
        code = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
        self.start()
        how = f"was killed by signal {-code}" if code < 0 else f"exited with status {code}"
        return f"worker {pid} {how}"

    def close(self):
        """Close every socket, so each worker exits after its current task, and reap them all."""
        self.selector.close()
        for sock in self.workers:
            sock.close()
        for pid, _ in self.workers.values():
            os.waitpid(pid, 0)
        self.workers = {}

    def answers(self, timeout=None):
        """Wait until some worker has sent bytes or died, and return the answers they complete, each (socket,
        task_id, ok, value): value is the result, or for a task that failed, its traceback. A worker that
        died gives (socket, None, False, how it died) once it is reaped and another forked in its place."""
        answers = []
        for key, _ in self.selector.select(timeout):
            sock = key.fileobj
            try:
                answers += [(sock, *answer) for answer in self.workers[sock][1].receive()]
            except (EOFError, ConnectionResetError):  # its end closed, with bytes unread if reset: it died
                answers.append((sock, None, False, self.replace(sock)))
        return answers

    def map(self, tasks):
        """Run tasks, one at a time on each worker, and return their results in task order."""
        todo, idle = list(enumerate(tasks))[::-1], list(self.workers)  # pop() takes the first task
        results = [None] * len(todo)
        while todo or len(idle) < len(self.workers):
            while todo and idle:
                send(idle.pop(), todo.pop())
            for sock, task_id, ok, value in self.answers():
                if not ok:  # a task that failed, or a worker that died
                    raise TaskFailed(value if task_id is None else f"task {task_id} failed:\n{value}")
                results[task_id] = value
                idle.append(sock)
        return results
