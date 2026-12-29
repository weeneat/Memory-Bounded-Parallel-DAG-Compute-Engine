"""Pin one reference DAG to 1/2/4 CPUs and verify the same result after two deaths."""

import hashlib
import json
import os
from pathlib import Path
import sys
import time

from bench.harness import MiB, machine_state, make_log
from bench.recovery import trial
from bench.reference import direct
from dagrun.telemetry import timeline


def check(log, victims):
    killed = {r[3] for r in log if r[-1] == "killed"}
    if len(victims) != len(killed) or set(victims) != killed:
        raise ValueError("victims do not match observed worker deaths")
    lost = sorted(r[:2] for r in log if r[3] in victims and r[-1] != "cancelled")
    seen, repeated = set(), []
    for s, t, a, pid, start, end, stats, outcome in log:
        if outcome == "cancelled":
            continue
        if (s, t) in seen:
            repeated.append((s, t))
        seen.add((s, t))
        if outcome == "committed" and stats["cap"] != 128 * MiB:
            raise ValueError("worker cap missing")
    if len(victims) not in (0, 2) or sorted(repeated) != lost:
        raise ValueError(f"expected two deaths and selective replay of {lost}, got {repeated}")
    return repeated


if __name__ == "__main__":
    out, size = Path(sys.argv[1]), int(sys.argv[2])
    cpus = sorted(os.sched_getaffinity(0))
    path = f"work/access-{size}MiB-seed7.csv"
    make_log(path, size * MiB)
    for label, n, seed in (("one", 1, None), ("two", 2, None), ("four", 4, None), ("fault", 4, 7)):
        if len(cpus) < n:
            raise ValueError("insufficient CPUs")
        os.sched_setaffinity(0, cpus[:n])
        print(machine_state(), label, cpus[:n], flush=True)
        rows, seconds, log, victims = trial(path, seed)
        data = "".join(f"{k},{v}\n" for k, v in rows).encode()
        (out / f"{label}.csv").write_bytes(data)
        (out / f"{label}.svg").write_text(timeline(log))
        (out / f"{label}.json").write_text(json.dumps(dict(seconds=seconds, log=log, victims=victims)))
        repeated = check(log, victims)
        if seed is not None and len(victims) != 2:
            raise ValueError("incomplete injection")
        if data != (out / "one.csv").read_bytes():
            raise ValueError("different output bytes")
        print(seconds, hashlib.sha256(data).hexdigest(), flush=True)
    clean = json.loads((out / "four.json").read_text())["seconds"]
    print("replayed", repeated, "overhead", seconds / clean - 1)
    start = time.monotonic()
    if rows != direct(path):
        raise ValueError("different from direct count")
    print("direct seconds", time.monotonic() - start)
