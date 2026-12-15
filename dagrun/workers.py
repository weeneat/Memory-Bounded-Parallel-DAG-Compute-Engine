"""Forked worker processes that run tasks the coordinator sends over socket pairs."""

import os
import resource
import socket
import traceback

from dagrun.ipc import Receiver, send


def vm_size():
    """Return the bytes of address space this process has mapped: what RLIMIT_AS limits, and what a
    worker forked now starts with."""
    with open("/proc/self/status") as f:
        return next(int(line.split()[1]) * 1024 for line in f if line.startswith("VmSize:"))


def start_worker(handler, inherited=(), cap=None):
    """Fork a worker that answers each (task_id, task) message with handler(task).

    Returns the worker's pid and the coordinator's end of their socket pair. inherited lists the
    sockets of earlier workers and the coordinator's selector: the child closes its copies, so closing one
    is enough for that worker to see end of file and exit. cap, if given, limits the worker's address
    space to that many bytes, counting what it inherits from the coordinator: a task that allocates
    past it gets a MemoryError, which serve() reports like any other failure.
    """
    ours, theirs = socket.socketpair()
    pid = os.fork()
    if pid == 0:  # the child must never return into the coordinator's code
        status = 1
        try:
            for sock in (ours, *inherited):
                sock.close()
            if cap is not None:  # the hard limit too, so that no task can raise it again
                resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
            serve(theirs, handler)
            status = 0
        finally:
            os._exit(status)
    theirs.close()
    return pid, ours


def serve(sock, handler):
    """Answer tasks with (task_id, True, result) or (task_id, False, traceback) until EOF."""
    receiver = Receiver(sock)
    while True:
        try:
            tasks = receiver.receive()
        except EOFError:
            return  # the coordinator closed its end: no more tasks
        for task_id, task in tasks:
            try:
                send(sock, (task_id, True, handler(task)))
            except Exception:  # report a failed or unpicklable result and keep serving
                send(sock, (task_id, False, traceback.format_exc()))
