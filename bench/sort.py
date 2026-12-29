"""Milestone 3's check: sort a seeded log on four workers capped at 128 MiB, compare it with LC_ALL=C
gnusort and report time, peak RSS, runs and spilled bytes: taskset -c 2-5 python3 -m bench.sort [MiB]"""

import hashlib
import os
import shutil
import subprocess
import sys
import time

from bench.harness import MiB, machine_state, make_log
from dagrun.sort import external_sort

GNU = [shutil.which("gnusort") or "sort", "-S", "256M", "-T", "work", "--parallel=4"]  # about the memory of the four workers


def digest(path):
    """Return the SHA-256 of the file at path and delete it, so that no two outputs crowd the page cache."""
    with open(path, "rb") as f:
        h = hashlib.sha256()
        while block := f.read(1 << 20):
            h.update(block)
    os.unlink(path)
    return h.hexdigest()


def gnusort(path, out):
    """Sort path into out with GNU sort in the C locale; return its seconds and its peak RSS in bytes."""
    t = time.perf_counter()
    child = subprocess.Popen([*GNU, "-o", out, path], env=dict(os.environ, LC_ALL="C"))
    _, status, usage = os.wait4(child.pid, 0)  # wait4, unlike wait, reports this child's own usage
    child.returncode = os.waitstatus_to_exitcode(status)
    assert child.returncode == 0, f"gnusort exited with {child.returncode}"
    return time.perf_counter() - t, usage.ru_maxrss * 1024


if __name__ == "__main__":
    size = int(sys.argv[1]) if len(sys.argv) > 1 else 2048
    path, out = f"work/access-{size}MiB-seed7.csv", "work/sort-bench.out"
    make_log(path, size * MiB)
    print(f"{machine_state()}\ninput {path}: {os.path.getsize(path):,} bytes")
    for rep in range(int(sys.argv[2]) if len(sys.argv) > 2 else 3):
        seconds, rss = gnusort(path, out)
        reference = digest(out)
        print(f"gnusort        {seconds:6.2f} s; peak RSS {rss / MiB:.1f} MiB", flush=True)
        t = time.perf_counter()
        stats = external_sort(path, out, 4, budget=64 * MiB, cap=128 * MiB)
        seconds, same = time.perf_counter() - t, digest(out) == reference
        peaks = ", ".join(f"{peak / MiB:.1f}" for peak in sorted(stats["peaks"].values()))
        print(f"external_sort  {seconds:6.2f} s; {stats['runs']} runs, {stats['spilled']:,} bytes spilled; "
              f"peak RSS per worker {peaks} MiB; same bytes as gnusort: {same}", flush=True)
        assert same, "external_sort's output differs from gnusort's"
