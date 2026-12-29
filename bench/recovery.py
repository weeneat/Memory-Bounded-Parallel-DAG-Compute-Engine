"""Run the reference DAG with two seeded SIGKILLs inside the scheduler's waits."""

import contextlib
import functools
import os
import random
import signal
import tempfile
import time

from bench.harness import MiB
from bench.reference import errors
from dagrun.dag import stages
from dagrun.execute import work
from dagrun.lineage import Run
from dagrun.scheduler import Pool
from dagrun.segments import owned


def trial(path, seed=None):
    plan = stages(errors(path).node)
    rng, victims = random.Random(seed), []
    start = time.monotonic()
    with tempfile.TemporaryDirectory(dir="work") as where, owned() as prefix:
        handler = functools.partial(work, plan, pack=True, shared=prefix)
        with contextlib.closing(Pool(handler, 4, 128 * MiB)) as pool:
            run = Run(plan, where, 32 * MiB, 12, 4, pool)
            wait = pool.answers

            def inject(timeout):
                owners = {sock for sock, _, _ in run.done[plan[0]].values()}
                targets = [sock for sock in run.running if not victims or sock in owners]
                if len(victims) < 2 and targets:
                    replies = wait(rng.uniform(0.0001, 0.001))
                    if not replies:
                        pid = pool.workers[rng.choice(targets)][0]
                        os.kill(pid, signal.SIGKILL)
                        victims.append(pid)
                        return wait()
                    return replies
                return wait(timeout)

            if seed is not None:
                pool.answers = inject
            result = run.records()
    return result, time.monotonic() - start, run.log, victims
