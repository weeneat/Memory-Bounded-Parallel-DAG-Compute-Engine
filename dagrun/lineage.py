"""Run a plan's tasks on forked workers, each stage's as soon as its parents' have all committed."""

import itertools
import time

from dagrun.execute import task_inputs, unpack
from dagrun.ipc import send
from dagrun.scheduler import TaskFailed


class Run:
    """One run of plan, a list of stages, on pool. A task is a stage and an index into its inputs; an attempt
    is one try at a task on one worker, spilling under a prefix of its own. log gets a row per attempt: stage
    number, task, attempt, worker pid, start and end times, outcome."""

    def __init__(self, plan, where, budget, tasks, partitions, pool, log=None):
        self.plan, self.where, self.budget, self.pool = plan, where, budget, pool
        self.tasks, self.partitions, self.attempts = tasks, partitions, itertools.count()
        self.size, self.running, self.log = {}, {}, [] if log is None else log
        # running: socket -> (stage, task, attempt, start)
        self.done = {stage: {} for stage in plan}  # each stage's committed tasks: task -> (socket, result)

    def complete(self, stage):
        return len(self.done[stage]) == self.size.get(stage, -1)

    def inputs(self, stage):  # from its parents' committed results, in task order
        results = {p: [self.done[p][t][1] for t in range(self.size[p])] for p in stage.parents}
        return task_inputs(stage, results, self.tasks, self.partitions)

    def ready(self):
        """Yield each task neither committed nor running whose stage's parents have all committed."""
        busy = {(stage, t) for stage, t, *_ in self.running.values()}
        for stage in filter(lambda stage: all(map(self.complete, stage.parents)), self.plan):
            if stage not in self.size:
                self.size[stage] = len(self.inputs(stage))
            yield from ((stage, t) for t in range(self.size[stage])
                        if t not in self.done[stage] and (stage, t) not in busy)

    def records(self):
        """Run every task to a committed attempt and return the last stage's records in task order."""
        while not self.complete(self.plan[-1]):
            idle = [sock for sock in self.pool.workers if sock not in self.running]
            for sock, (stage, t) in zip(idle, self.ready()):
                number, attempt = self.plan.index(stage), next(self.attempts)
                prefix = f"{self.where}/s{number}t{t}a{attempt}"
                send(sock, (attempt, (number, self.inputs(stage)[t], prefix, self.budget, self.partitions)))
                self.running[sock] = stage, t, attempt, time.monotonic()
            for sock, attempt, ok, value in (self.pool.answers() if self.running else ()):
                if not ok:
                    raise TaskFailed(value if attempt is None else f"attempt {attempt} failed:\n{value}")
                stage, t, _, start = self.running.pop(sock)
                self.done[stage][t] = sock, value
                pid, end = self.pool.workers[sock][0], time.monotonic()
                self.log.append((self.plan.index(stage), t, attempt, pid, start, end, "committed"))
        last = self.done[self.plan[-1]]
        return [record for t in range(len(last)) for record in unpack(last[t][1])]
