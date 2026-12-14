"""Time Pool.map on tiny tasks and on CPU-bound ones: python3 -m bench.scheduler

The coordinator runs on CPU 2 and the workers on CPUs 4, 3, 5 and 1, separate physical cores here.
"""

import os
import statistics
import time

from bench.harness import bench, machine_state
from dagrun.scheduler import Pool

TINY, STEPS, SPINS, CPUS = 10_000, 200_000, 64, (4, 3, 5, 1)


def spin(steps):  # a CPU-bound task: interpreter work only
    total = 0
    for i in range(steps):
        total += i
    return total


def handler(task):  # ("tiny", i) returns i; ("spin", w, n) runs spins w, w + n, ... below SPINS
    if task[0] == "tiny":
        return task[1]
    return [spin(STEPS) for _ in range(task[1], SPINS, task[2])]


if __name__ == "__main__":
    os.sched_setaffinity(0, {2})
    print(f"{machine_state()}; coordinator on CPU 2, workers on CPUs {CPUS}")
    bench(f"in-process: {SPINS} spins", lambda: [spin(STEPS) for _ in range(SPINS)], 7)
    for n in (1, 2, 4):
        pool = Pool(handler, n)
        for cpu, (pid, _) in zip(CPUS, pool.workers.values()):
            os.sched_setaffinity(pid, {cpu})
        tiny, spins = [("tiny", i) for i in range(TINY)], [("spin", i, SPINS) for i in range(SPINS)]
        used = time.process_time()
        times = bench(f"{n} workers: tiny tasks", lambda: pool.map(tiny), 7)
        used = (time.process_time() - used) / (7 * TINY) * 1e6
        each = statistics.median(times) / TINY * 1e6
        print(f"{'':24} {each:.2f} us per task; the coordinator used {used:.2f} us of CPU per task")
        bench(f"{n} workers: {SPINS} spins", lambda: pool.map(spins), 7)
        bench(f"{n} workers: {n} shares", lambda: pool.map([("spin", w, n) for w in range(n)]), 7)
        pool.close()
