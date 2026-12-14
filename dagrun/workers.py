"""Forked worker processes that run tasks the coordinator sends over socket pairs."""

import os
import socket
import traceback

from dagrun.ipc import Receiver, send


def start_worker(handler, inherited=()):
    """Fork a worker that answers each (task_id, task) message with handler(task).

    Returns the worker's pid and the coordinator's end of their socket pair. inherited lists the
    sockets of earlier workers: the child closes its copies, so that closing one in the coordinator
    is enough for that worker to see end of file and exit.
    """
    ours, theirs = socket.socketpair()
    pid = os.fork()
    if pid == 0:  # the child must never return into the coordinator's code
        status = 1
        try:
            for sock in (ours, *inherited):
                sock.close()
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
