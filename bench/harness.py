"""Benchmark helpers: the machine state, a seeded access log and repeated timing."""

import itertools
import os
import random
import statistics
import subprocess
import sys
import timeit

MiB = 1 << 20


def machine_state():
    """Describe the measured commit, interpreter, usable CPUs and memory at the start of a run."""
    with open("/proc/meminfo") as f:
        kib = {line.split(":")[0]: int(line.split()[1]) for line in f}
    git = lambda *args: subprocess.run(["git", *args], capture_output=True, text=True)
    commit = git("rev-parse", "--short", "HEAD").stdout.strip()
    if git("diff", "--quiet", "HEAD", "--", "dagrun").returncode:
        commit += " with uncommitted dagrun/ changes"
    return (f"commit {commit}; {sys.implementation.name} {sys.version.split()[0]}; "
            f"{len(os.sched_getaffinity(0))} CPUs; MemAvailable {kib['MemAvailable'] // 1024} MiB; "
            f"swap used {(kib['SwapTotal'] - kib['SwapFree']) // 1024} MiB")


def make_log(path, size, seed=7):
    """Write a seeded access log of at least size bytes, unless path already holds one that long."""
    if os.path.exists(path) and os.path.getsize(path) >= size:
        return
    rng = random.Random(seed)
    paths = [f"/api/{kind}/{i}" for kind in ("orders", "users", "items") for i in range(100)]
    written = 0
    with open(path, "wb") as f:
        while written < size:
            rows = [f"2026-12-07T{rng.randrange(24):02d}:{rng.randrange(60):02d}:{rng.randrange(60):02d}Z,"
                    f"{rng.choice(('GET', 'POST'))},{rng.choice(paths)},"
                    f"{rng.choice((200, 200, 200, 304, 404, 500, 503))},{rng.randrange(1, 2000)}\n"
                    for _ in range(10_000)]
            written += f.write("".join(rows).encode())


def make_text(path, size, seed=7):
    """Write seeded text of at least size bytes: lines of 12 words drawn with Zipf weights."""
    if os.path.exists(path) and os.path.getsize(path) >= size:
        return
    rng = random.Random(seed)
    letters = "abcdefghijklmnopqrstuvwxyz"
    vocab = ["".join(rng.choices(letters, k=rng.randint(2, 9))) for _ in range(50_000)]
    weights = list(itertools.accumulate(1 / r for r in range(1, len(vocab) + 1)))  # Zipf: 1 / rank
    with open(path, "wb") as f:
        while f.tell() < size:
            words = rng.choices(vocab, cum_weights=weights, k=12_000)
            lines = (" ".join(words[i:i + 12]) for i in range(0, len(words), 12))
            f.write(("\n".join(lines) + "\n").encode())


def bench(label, fn, reps, nbytes=0):
    """Time reps calls of fn with the garbage collector on; print the spread, return each call's seconds."""
    times = timeit.repeat(fn, setup="gc.enable()", repeat=reps, number=1)
    med = statistics.median(times)
    rate = f"  {nbytes / MiB / med:8.1f} MiB/s" if nbytes else ""
    print(f"{label:24} median {med * 1e3:9.3f} ms  min {min(times) * 1e3:9.3f} ms  "
          f"max {max(times) * 1e3:9.3f} ms{rate}")
    return times
