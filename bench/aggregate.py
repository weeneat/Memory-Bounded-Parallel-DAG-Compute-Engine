"""Milestone 3's check: count a seeded log's rows per path on four workers capped at 128 MiB, with and
without the combiner, against awk | gnusort | uniq -c: taskset -c 2-5 python3 -m bench.aggregate [MiB]"""

import os
import subprocess
import sys
import time

from bench.harness import MiB, machine_state, make_log
from bench.sort import GNU
from dagrun.aggregate import aggregate


def pipeline(path):
    """Count path's rows by third field with awk | gnusort | uniq -c; return counts, seconds, peak RSS."""
    t, env, peaks = time.perf_counter(), dict(os.environ, LC_ALL="C"), []
    with (subprocess.Popen(["awk", "-F,", "{print $3}", path], stdout=subprocess.PIPE, env=env) as awk,
          subprocess.Popen(GNU, stdin=awk.stdout, stdout=subprocess.PIPE, env=env) as sort,
          subprocess.Popen(["uniq", "-c"], stdin=sort.stdout, stdout=subprocess.PIPE, env=env) as uniq):
        awk.stdout.close(), sort.stdout.close()  # only the next process holds each pipe's read end
        counts = {key: int(n) for n, key in map(bytes.split, uniq.stdout.read().splitlines())}
        for child in (awk, sort, uniq):  # wait4, unlike wait, reports this child's own usage
            _, status, usage = os.wait4(child.pid, 0)
            child.returncode = os.waitstatus_to_exitcode(status)  # so leaving the with waits no more
            assert child.returncode == 0, f"{child.args[0]} exited with {child.returncode}"
            peaks.append(usage.ru_maxrss * 1024)
    return counts, time.perf_counter() - t, max(peaks)


if __name__ == "__main__":
    size = int(sys.argv[1]) if len(sys.argv) > 1 else 2048
    path, out = f"work/access-{size}MiB-seed7.csv", "work/aggregate-bench.out"
    make_log(path, size * MiB)
    print(f"{machine_state()}\ninput {path}: {os.path.getsize(path):,} bytes", flush=True)
    for _ in range(int(sys.argv[2]) if len(sys.argv) > 2 else 3):
        reference, seconds, rss = pipeline(path)
        print(f"awk | gnusort | uniq -c  {seconds:6.2f} s; peak RSS {rss / MiB:.1f} MiB", flush=True)
        for combine in (True, False):
            t = time.perf_counter()
            stats = aggregate(path, out, 4, 2, "count", combine=combine, budget=64 * MiB, cap=128 * MiB)
            seconds = time.perf_counter() - t
            with open(out, "rb") as f:
                same = {key: int(n) for key, n in (line.rsplit(b",", 1) for line in f)} == reference
            os.unlink(out)
            peaks = ", ".join(f"{peak / MiB:.1f}" for peak in sorted(stats["peaks"].values()))
            print(f"combiner {'on ' if combine else 'off'}  {seconds:6.2f} s; {stats['runs']} runs, "
                  f"{stats['spilled']:,} bytes spilled; peak RSS per worker {peaks} MiB; same: {same}",
                  flush=True)
            assert same, "aggregate's counts differ from uniq -c's"
