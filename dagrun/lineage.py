"""Run a plan's tasks on forked workers, each stage's as soon as its parents' have all committed."""

import itertools
from pathlib import Path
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
        # running: socket -> (stage, task, attempt, start, pid)
        self.done = {stage: {} for stage in plan}  # each stage's committed tasks: task -> (socket, result, attempt)
        self.retired, self.deaths = {}, 0
        self.parents = {}  # attempt -> committed input attempt ids

    def complete(self, stage):
        return len(self.done[stage]) == self.size.get(stage, -1)

    def inputs(self, stage):  # from its parents' committed results, in task order
        results = {p: [self.done[p][t][1] for t in range(self.size[p])] for p in stage.parents}
        return task_inputs(stage, results, self.tasks, self.partitions)

    def ready(self):
        """Yield each task neither committed nor running whose stage's parents have all committed."""
        busy = {(stage, t) for stage, t, *_ in self.running.values()}
        needed = {self.plan[-1]}
        for stage in reversed(self.plan):
            if stage in needed and (stage not in self.size or any(
                    t not in self.done[stage] and (stage, t) not in busy for t in range(self.size[stage]))):
                needed.update(stage.parents)
        for stage in self.plan:
            if stage not in needed or not all(map(self.complete, stage.parents)):
                continue
            if stage not in self.size:
                self.size[stage] = len(self.inputs(stage))
            yield from ((stage, t) for t in range(self.size[stage])
                        if t not in self.done[stage] and (stage, t) not in busy)

    def finish(self, sock, outcome):
        stage, t, attempt, start, pid = self.running.pop(sock)
        self.log.append((self.plan.index(stage), t, attempt, pid, start, time.monotonic(), outcome))
        return stage, t, attempt

    def discard(self, stage, t, attempt):
        prefix = f"s{self.plan.index(stage)}t{t}a{attempt}-"
        for path in Path(self.where).glob(prefix + "*"):
            path.unlink()

    def died(self, sock, reason):
        if sock in self.running:
            self.discard(*self.finish(sock, "killed"))
        for stage in self.plan[:-1]:  # terminal records already live in the coordinator
            for t, (owner, _, attempt) in list(self.done[stage].items()):
                if owner is sock:
                    del self.done[stage][t]
                    self.retired[attempt] = stage, t
        self.deaths += 1
        if self.deaths > 8:
            raise TaskFailed(reason)

    def reclaim(self):
        pinned = {a for _, _, child, *_ in self.running.values() for a in self.parents[child]}
        for attempt in self.retired.keys() - pinned:
            self.discard(*self.retired.pop(attempt), attempt)

    def records(self):
        """Run every task to a committed attempt and return the last stage's records in task order."""
        while not self.complete(self.plan[-1]):
            idle = [sock for sock in self.pool.workers if sock not in self.running]
            for sock, (stage, t) in zip(idle, self.ready()):
                number, attempt = self.plan.index(stage), next(self.attempts)
                prefix = f"{self.where}/s{number}t{t}a{attempt}"
                try:
                    send(sock, (attempt, (number, self.inputs(stage)[t], prefix, self.budget, self.partitions)))
                except (BrokenPipeError, ConnectionResetError):
                    self.died(sock, self.pool.replace(sock))
                    break
                self.parents[attempt] = tuple(self.done[p][i][2] for p in stage.parents
                                              for i in range(self.size[p]))
                self.running[sock] = stage, t, attempt, time.monotonic(), self.pool.workers[sock][0]
            for sock, attempt, ok, value in (self.pool.answers() if self.running else ()):
                if attempt is None:
                    self.died(sock, value)
                    continue
                if not ok:
                    if sock in self.running:
                        self.finish(sock, "failed")
                    raise TaskFailed(value if attempt is None else f"attempt {attempt} failed:\n{value}")
                stage, t, _ = self.finish(sock, "committed")
                self.done[stage][t] = sock, value, attempt
            self.reclaim()
        last = self.done[self.plan[-1]]
        return [record for t in range(len(last)) for record in unpack(last[t][1])]
