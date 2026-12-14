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
        self.workers = {}  # each worker's socket -> (pid, Receiver)
        for _ in range(n):
            pid, sock = start_worker(handler, list(self.workers), cap)
            self.workers[sock] = pid, Receiver(sock)

    def close(self):
        """Close every socket, so each worker exits after its current task, and reap them all."""
        for sock in self.workers:
            sock.close()
        for pid, _ in self.workers.values():
            os.waitpid(pid, 0)
        self.workers = {}

    def map(self, tasks):
        """Run tasks, one at a time on each worker, and return their results in task order."""
        todo, idle = list(enumerate(tasks))[::-1], list(self.workers)  # pop() takes the first task
        results = [None] * len(todo)
        with selectors.DefaultSelector() as selector:
            for sock in self.workers:
                selector.register(sock, selectors.EVENT_READ)
            while todo or len(idle) < len(self.workers):
                while todo and idle:
                    send(idle.pop(), todo.pop())
                for key, _ in selector.select():  # sockets with bytes or end of file to read
                    for task_id, ok, value in self.workers[key.fileobj][1].receive():
                        if not ok:
                            raise TaskFailed(f"task {task_id} failed:\n{value}")
                        results[task_id] = value
                        idle.append(key.fileobj)
        return results
