"""Pin one reference DAG to 1/2/4 CPUs and verify the same result after two deaths."""

import hashlib
import json
import os
from pathlib import Path
import sys

from bench.harness import MiB, machine_state, make_log
from bench.recovery import trial
from bench.reference import direct
from dagrun.telemetry import timeline


def check(log, victims):
    lost = {r[:2] for r in log if r[3] in victims}
    seen, repeated = set(), []
    for s, t, a, pid, start, end, stats, outcome in log:
        if outcome == "cancelled":
            continue
        if (s, t) in seen:
            repeated.append((s, t))
        seen.add((s, t))
        if outcome == "committed" and stats["cap"] != 128 * MiB:
            raise ValueError("worker cap missing")
    if len(set(victims)) != 2 or set(repeated) != lost or not lost:
        raise ValueError(f"expected two deaths and selective replay of {lost}, got {repeated}")
    return repeated


if __name__ == "__main__":
    out, size = Path(sys.argv[1]), int(sys.argv[2])
    cpus = sorted(os.sched_getaffinity(0))
    path = f"work/access-{size}MiB-seed7.csv"
    make_log(path, size * MiB)
    for label, n, seed in (("one", 1, None), ("two", 2, None), ("four", 4, None), ("fault", 4, 7)):
        os.sched_setaffinity(0, cpus[:n])
        print(machine_state(), label, cpus[:n], flush=True)
        rows, seconds, log, victims = trial(path, seed)
        data = "".join(f"{k},{v}\n" for k, v in rows).encode()
        (out / f"{label}.csv").write_bytes(data)
        (out / f"{label}.svg").write_text(timeline(log))
        (out / f"{label}.json").write_text(json.dumps(dict(seconds=seconds, log=log, victims=victims)))
        if data != (out / "one.csv").read_bytes():
            raise ValueError("different output bytes")
        print(seconds, hashlib.sha256(data).hexdigest(), flush=True)
    print("replayed", check(log, victims), "overhead", seconds / json.loads((out / "four.json").read_text())["seconds"] - 1)
    if rows != direct(path):
        raise ValueError("different from direct count")
