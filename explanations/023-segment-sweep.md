# Explanation 023: finding and deleting a coordinator's segments

**Commit explained:** `45d8f24` "Find and delete each coordinator's segments by name" (commit 58). It
added `dagrun/segments.py` and `tests/test_segments.py`.

## What it is for

DESIGN.md's second milestone asks that the coordinator delete its segments on success, on error and
on `SIGINT` and `SIGTERM`, and that it remove at startup "those left by dead coordinators". The check
is that no `dagrun-*` entries remain "after a normal run, a crash or Ctrl-C".

- **A crash runs no cleanup.** A coordinator killed with `SIGKILL`, by the kernel's OOM killer or by
  a segmentation fault runs none of its own code, so its segments stay in `/dev/shm`. There they hold
  RAM, because `/dev/shm` is a RAM-backed tmpfs.
- **Only a later process can delete them.** So the next coordinator must tell, from what is left,
  which segments belong to a coordinator that no longer runs.

This commit makes that possible by naming: every segment of a run is named `dagrun-<pid>-...`, after
the pid of its coordinator, whichever worker writes it. DESIGN.md's example descriptor
`("dagrun-7-w1-s0p3a0", 131072, 65536)` already has this form: coordinator 7, worker 1, stage 0,
partition 3, attempt 0.

## A concrete input, traced

`work/segments_trace_45d8f24.py` gets the pid of a dead process by forking a child that exits at once
and reaping it. It then creates three empty segments:
- `dagrun-2428953-w0` and `dagrun-2428953-w1-s0p3a0`, of the dead pid 2428953;
- `dagrun-2428952-w0`, of the script itself, pid 2428952.

Then it calls `sweep()`. Under `strace -e trace=openat,getdents64,close,kill,unlink`
(`work/segments-trace-45d8f24.txt`):

```
openat(AT_FDCWD, "/dev/shm", O_RDONLY|O_NONBLOCK|O_CLOEXEC|O_DIRECTORY) = 3
getdents64(3, 0x290f2be0 /* 6 entries */, 32768) = 224
getdents64(3, 0x290f2be0 /* 0 entries */, 32768) = 0
close(3)                                = 0
kill(2428952, 0)                        = 0
kill(2428953, 0)                        = -1 ESRCH (No such process)
openat(AT_FDCWD, "/dev/shm", O_RDONLY|O_NONBLOCK|O_CLOEXEC|O_DIRECTORY) = 3
getdents64(3, 0x290f2be0 /* 6 entries */, 32768) = 224
getdents64(3, 0x290f2be0 /* 0 entries */, 32768) = 0
close(3)                                = 0
unlink("/dev/shm/dagrun-2428953-w1-s0p3a0") = 0
unlink("/dev/shm/dagrun-2428953-w0")    = 0
swept True
```

Step by step:

1. **`os.listdir(SHM)` reads the directory.**
   - It opens `/dev/shm` and reads its entries with `getdents64` until a call returns 0 entries,
     then closes the descriptor.
   - The 6 entries are `.`, `..`, the three segments and one file of another program,
     `lttng-ust-wait-8-1000`. `listdir` drops `.` and `..` and returns four names.
2. **`map(OWNER.match, ...)` tries the pattern `dagrun-([0-9]{1,7})-` on each name.**
   - It matches the three segments, with group 1 being `2428953`, `2428953` and `2428952`.
   - It does not match `lttng-ust-wait-8-1000`, so `match` returns `None` there.
   - The set comprehension keeps the matches and converts their pids to `int`:
     `owners = {2428952, 2428953}`. A set holds each coordinator once, however many segments it has.
3. **`running(pid)` asks the kernel about each owner, once.**
   - `os.kill(2428952, 0)` returns 0, because the script is running.
   - `os.kill(2428953, 0)` fails with `ESRCH`, "no such process", which Python raises as
     `ProcessLookupError`. So `dead = {2428953}`.
4. **`delete(2428953)` lists the directory again** and unlinks the two names that start with
   `dagrun-2428953-`. It returns 2, which `sweep` ignores.
5. **`sweep()` returns `{2428953}`.** The script's own segment is still there, and the script deletes
   it itself at the end.

## The code, line by line

### The module and the pattern

```python
"""Which /dev/shm segments belong to which coordinator, and deleting them.

Every segment of a run is named dagrun-<pid>-... after its coordinator's pid, whichever worker writes
it: a coordinator finds its own by name, and a later one finds those of coordinators no longer running.
"""

import os
import re

from dagrun.shm import SHM
```

`SHM` is `"/dev/shm"`, from `dagrun/shm.py` ([014](014-block-writer.md)). Both modules then agree on
the directory.

```python
# Linux pids have at most 7 digits (pid_max is at most 4,194,304): a longer number is not a pid, and
# os.kill() would raise OverflowError on it
OWNER = re.compile(r"dagrun-([0-9]{1,7})-")
```

- **`re.compile` builds the pattern once,** when the module is imported, not on every call.
- **`OWNER.match(name)` anchors at the start of the name.** It returns a match object, or `None`.
  `match(...)[1]` is the text of group 1, the digits between the hyphens.
- **`[0-9]` rather than `\d`.** In a `str` pattern, `\d` matches any Unicode decimal digit, so
  `\d+` would match `١٢`, the Arabic-Indic digits 1 and 2. `[0-9]` matches only ASCII digits.
- **`{1,7}`, one to seven digits.**
  - `/proc/sys/kernel/pid_max` is 4,194,304 here, the most Linux allows on 64-bit machines, so every
    pid has at most 7 digits.
  - A name like `dagrun-99999999999-w0` is therefore not a segment of ours, and the pattern skips
    it.
  - With `[0-9]+` it would match, and `os.kill(99999999999, 0)` raises
    `OverflowError: Python int too large to convert to C int`, crashing every sweep. One of the
    seeded bugs does exactly that.
- **The final hyphen makes the digits the whole field.** Without it, `{1,7}` would take the first
  seven digits of `dagrun-12345678-w0` and read pid 1234567.

### `unlink`

```python
def unlink(name):
    try:
        os.unlink(os.path.join(SHM, name))
    except (FileNotFoundError, PermissionError):  # deleted meanwhile, or another user's
        pass
```

`os.unlink` removes the file's name. A tmpfs file keeps its pages until no name, descriptor or
mapping refers to it, so a reader that has the file open or mapped can finish
([022](022-capped-reader.md)'s question). Two errors are expected and ignored:

- **`FileNotFoundError` (`ENOENT`).** Another process deleted the name between the listing and this
  call, such as a second coordinator's sweep running at the same moment.
- **`PermissionError` (`EPERM`).** `/dev/shm` is `drwxrwxrwt`. The final `t` is the sticky bit, which
  lets a user delete only their own files there. A dead coordinator of another user leaves segments
  this user cannot delete, and the sweep must go on past them instead of failing every startup.

Any other error, such as `EIO`, still raises.

### `delete`

```python
def delete(pid):
    """Delete every segment of the coordinator with this pid, and return how many there were."""
    names = [name for name in os.listdir(SHM) if name.startswith(f"dagrun-{pid}-")]
    for name in names:
        unlink(name)
    return len(names)
```

- **One listing, then the names with the coordinator's prefix.** The trailing hyphen matters again:
  `dagrun-12-` does not prefix `dagrun-123-w0`.
- **The coordinator calls this at the end of every run.** The next commit adds that. The sweep calls
  it for each dead coordinator.
- **It returns the count,** so the coordinator can log how many segments it removed, and the test can
  check it.
- **Two costs record 013 measured:**
  - the f-string inside the comprehension builds the prefix again for every name, 0.094 µs each;
  - `os.path.join` costs 0.2 µs more than joining with `+`.

  Both are small beside the kernel's 1.5–1.9 µs per unlink, and both will go at the next change to
  `delete()`.

### `running`

```python
def running(pid):
    """Whether a process has this pid. Signal 0 checks that one could be sent, and sends nothing."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:  # it exists, but belongs to another user
        return True
    return True
```

- **Signal 0 sends nothing.** `kill(2)` with signal 0 makes the kernel check that the process
  exists and that the caller may signal it.
- **Three outcomes:**
  - success: the process exists, and belongs to us;
  - `ESRCH`: no process has this pid, and Python raises `ProcessLookupError`;
  - `EPERM`: the process exists, but belongs to another user, and Python raises `PermissionError`.
    Pid 1, the init process, is root's, so `os.kill(1, 0)` raises it for any ordinary user. The
    test uses this.
- **Only `ESRCH` means dead.**
- **A zombie counts as running.** A process that has exited but has not yet been reaped by its parent
  still holds its pid, so `kill` succeeds. Its segments are kept until the parent reaps it. That is
  why the test's `dead_pid()` reaps its child with `waitpid` before using the pid.
- **A reused pid counts as running too.** Pids wrap around at `pid_max`, so after many processes an
  unrelated one may receive a dead coordinator's pid.
  - The sweep then keeps that coordinator's segments until the new process exits too.
  - This mistake leaks RAM for a while. The opposite mistake, deleting a running coordinator's
    segments, would destroy a run's data.
  - Comparing each process's start time with the segment's would close the gap. PROGRESS entry 58
    rejected that for now.

### `sweep`

```python
def sweep():
    """Delete the segments of coordinators that are no longer running, and return their pids."""
    owners = {int(owner[1]) for owner in map(OWNER.match, os.listdir(SHM)) if owner}
    dead = {pid for pid in owners if not running(pid)}
    for pid in dead:
        delete(pid)
    return dead
```

- **The owners.** `map(OWNER.match, names)` applies the bound method `OWNER.match` to each name
  lazily. The set comprehension keeps the non-`None` matches and turns group 1 into an `int`.
- **One `kill` per owner:** the dead are those for which `running` is false.
- **`delete` for each dead owner,** which lists `/dev/shm` again, as the trace shows.
  - Record 013 measured a one-pass version: it saves 0.3–0.4 µs a segment when deleting.
  - It was slower when nothing is dead, the usual case at startup.
- **It returns the dead pids,** so a coordinator can report whose segments it removed.

## The tests

```python
def dead_pid():
    """The pid of a child that has exited and been reaped, which no process has for now."""
    pid = os.fork()
    if pid == 0:
        os._exit(0)
    os.waitpid(pid, 0)
    return pid
```

- **A pid no process has, for a moment.** The child exits at once; reaping it with `waitpid` frees
  its pid, so `kill(pid, 0)` fails with `ESRCH`.
- **The pid will be reused only after the kernel has handed out the rest of the range,** millions of
  pids here. So it stays free for the length of a test.
- **`os._exit` skips Python's cleanup in the child,** as in every fork in this project
  ([007](007-forked-workers.md)).

```python
    def make(self, *names):
        for name in names:
            path = pathlib.Path(SHM, name)
            path.touch(mode=0o600, exist_ok=False)
            self.addCleanup(path.unlink, missing_ok=True)

    def left(self, *names):
        return [name for name in names if pathlib.Path(SHM, name).exists()]
```

- **`make` creates empty files.** The code under test looks only at names.
  - `touch(exist_ok=False)` opens with `O_CREAT | O_EXCL`, so the test never adopts a file that is
    already there.
  - Each file gets a cleanup that removes it even when an assertion fails.
  - `missing_ok=True` makes the cleanup quiet when the code under test has already deleted the file,
    as it should.
- **`left` returns the given names that still exist,** in order, so one `assertEqual` checks what was
  deleted and what was kept.

```python
    def test_delete_removes_one_coordinators_segments_and_no_others(self):
        pid = dead_pid()
        mine = [f"dagrun-{pid}-w0", f"dagrun-{pid}-w1-s0p3a0"]
        others = [f"dagrun-{pid}0-w0", f"dagrun-{pid + 1}-w0"]  # a longer pid, and the next one
        self.make(*mine, *others)
        self.assertEqual(delete(pid), 2)
        self.assertEqual(self.left(*mine, *others), others)
```

- **`dagrun-<pid>0-w0` is the trap for a missing final hyphen.** For pid 2428953 it is
  `dagrun-24289530-w0`, which `startswith("dagrun-2428953")` would match.
- **`dagrun-<pid + 1>-w0`** checks that a neighbouring pid is untouched.
- **`delete` needs no live or dead coordinator,** but a dead pid keeps the test from touching a real
  process's segments.

```python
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
```

The four kept names each cover one way to go wrong:

| Kept name | Why it must stay |
| --- | --- |
| `dagrun-<this pid>-w0` | Its coordinator, the test process, is running |
| `dagrun-1-w0` | Pid 1 is running, though `kill` answers `EPERM`, not success |
| `dagrun-test<pid>-w0` | No pid follows `dagrun-`, so it is not a coordinator's segment |
| `dagrun-99999999999-w0` | 11 digits cannot be a pid; matching it would crash `os.kill` |

- **The checks are `assertIn` and `assertNotIn`, not equality.** A real leftover of another dead
  coordinator in `/dev/shm` would also be swept, and the test should not fail because of it.
- **The last `assertEqual`** checks the files themselves.

### Seeded bugs

All six were caught:

| Bug | Caught by |
| --- | --- |
| `delete` prefix without the final hyphen | the `delete` test: `dagrun-<pid>0-w0` was deleted |
| The sweep ignoring liveness (`dead = owners`) | the sweep test: this process's segment was deleted |
| `PermissionError` counted as dead | the sweep test: `dagrun-1-w0` was deleted |
| `[0-9]+` instead of `[0-9]{1,7}` | the sweep test: `OverflowError` from `os.kill` |
| `delete` returning 0 | the `delete` test |
| The sweep deleting nothing | the sweep test |

## What it costs

Record 013 measured these, on CPU 3:
- **Deleting 1,000 segments of 64 KiB takes 7.0 ms,** 1.09–1.11× the cheapest CPython code and
  1.13–1.18× a C program that lists and unlinks. The kernel's share is 1.5–1.9 µs a file plus
  0.27 µs a page.
- **A startup sweep that finds nothing dead takes 0.36 ms per 1,000 entries,** less than half of
  one worker's life.

## How to verify it yourself

```sh
python3 -m unittest tests.test_segments -v
strace -e trace=openat,getdents64,close,kill,unlink python3 work/segments_trace_45d8f24.py
cat /proc/sys/kernel/pid_max        # 4194304: why 7 digits are enough
stat -c '%A' /dev/shm               # drwxrwxrwt: the sticky bit behind PermissionError
python3 -c "import os; os.kill(1, 0)"   # PermissionError: pid 1 exists but is root's
```

## How it fits the project

- **The naming rule ties together every piece of milestone 2's cleanup:**
  - the coordinator deletes its own segments with `delete(os.getpid())`;
  - each startup sweeps away what crashed coordinators left;
  - the tests already name their segments `dagrun-<test pid>-...`, so a killed test run is swept
    like any other.
- **Next commit:** the coordinator's side. It sweeps at startup, deletes its own segments when it
  finishes, fails or receives `SIGINT` or `SIGTERM`, and runs the check "no `dagrun-*` entries remain
  after a normal run, a crash or Ctrl-C".
- **Milestone 5 relies on it.** When a worker dies, DESIGN.md has the coordinator delete the
  segments that worker owned. Names that also say which worker wrote each one, as `w1` does in
  `dagrun-7-w1-s0p3a0`, let it find them the same way.

## A question to reason through

A coordinator with pid 4242 crashes and leaves `dagrun-4242-w0-s0p0a0`. Before the next coordinator
starts, an unrelated process is given pid 4242. What does `sweep()` do with the segment, and when will
it finally be deleted?

Then a harder case. Another user's coordinator is running, and this user's sweep lists its segments.
Suppose `running()` had a bug that called every process dead. Which part of the system would still
keep that user's segments safe, and why?
