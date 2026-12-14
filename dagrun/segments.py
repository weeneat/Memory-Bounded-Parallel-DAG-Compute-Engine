"""Which /dev/shm segments belong to which coordinator, and deleting them.

Every segment of a run is named dagrun-<pid>-... after its coordinator's pid, whichever worker writes
it: a coordinator finds its own by name, and a later one finds those of coordinators no longer running.
"""

import contextlib
import os
import re
import signal

from dagrun.shm import SHM

# Linux pids have at most 7 digits (pid_max is at most 4,194,304): a longer number is not a pid, and
# os.kill() would raise OverflowError on it
OWNER = re.compile(r"dagrun-([0-9]{1,7})-")


def unlink(name):
    try:
        os.unlink(os.path.join(SHM, name))
    except (FileNotFoundError, PermissionError):  # deleted meanwhile, or another user's
        pass


def delete(pid):
    """Delete every segment of the coordinator with this pid, and return how many there were."""
    names = [name for name in os.listdir(SHM) if name.startswith(f"dagrun-{pid}-")]
    for name in names:
        unlink(name)
    return len(names)


def running(pid):
    """Whether a process has this pid. Signal 0 checks that one could be sent, and sends nothing."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:  # it exists, but belongs to another user
        return True
    return True


def sweep():
    """Delete the segments of coordinators that are no longer running, and return their pids."""
    owners = {int(owner[1]) for owner in map(OWNER.match, os.listdir(SHM)) if owner}
    dead = {pid for pid in owners if not running(pid)}
    for pid in dead:
        delete(pid)
    return dead


def terminate(signum, frame):
    """Handle SIGTERM as Python handles Ctrl-C: by raising, so that cleanup code runs on the way out."""
    raise SystemExit(128 + signum)


@contextlib.contextmanager
def owned():
    """Run a coordinator's work: sweep first, then yield the prefix to name this coordinator's segments.

    However the work ends, by returning, raising, Ctrl-C (SIGINT) or SIGTERM, every segment with the
    prefix is deleted. SIGKILL runs nothing: the next coordinator's sweep deletes those segments.
    """
    sweep()
    pid = os.getpid()
    previous = signal.signal(signal.SIGTERM, terminate)
    try:
        yield f"dagrun-{pid}-"
    finally:
        signal.signal(signal.SIGTERM, previous)
        delete(pid)
