"""Run a plan stage by stage as tasks: each runs one stage over one part of its input, reading the runs its
parent stage spilled and spilling its own."""

import functools

from dagrun.dag import fuse, stages
from dagrun.scheduler import Pool
from dagrun.shuffle import ShuffleBuffer, group_runs, join_groups, range_of
from dagrun.splits import read_blocks, split_ranges

STRIDE = 256  # a range shuffle samples every 256th key of each run, within 3.5% of even (record 048)


def stage_input(stage, task):
    """The records one task of stage reads: the lines of its byte range of the file, for a read_csv stage;
    a join of two partitions' groups; a sort's key range of its runs; or the groups of its partition's."""
    head = stage.nodes[0]
    if head.op == "read_csv":
        blocks = read_blocks(head.args["path"], *task)  # each block ends a line, so none is cut in two
        return (line for block in blocks for line in block.decode().split("\n"))
    if head.op == "join":
        return join_groups(group_runs(task[0]), group_runs(task[1]))
    return range_of(*task) if head.op == "sort_by" else group_runs(task)


def run_task(stage, task, prefix, budget, partitions):
    """Run one task of stage on its input, task. Return its records if the stage ends the plan, or else
    the runs it spilled, each (partition, path, size), and their sample of keys."""
    records = fuse(stage)(stage_input(stage, task))
    if stage.shuffle is None:
        return list(records)
    if stage.shuffle == "hash":
        buffer = ShuffleBuffer(prefix, budget, partitions)
    else:  # a sort_by node: its key orders the records, in one partition sampled for the ranges' bounds
        key, buffer = stage.shuffle.args["fn"], ShuffleBuffer(prefix, budget, 1, STRIDE)
        records = ((key(record), record) for record in records)
    buffer.extend(records)
    buffer.spill()
    return buffer.runs, buffer.sample


def task_inputs(stage, results, tasks, partitions):
    """The input of each task of stage: tasks byte ranges of the file; or each partition's runs from every
    task of each parent stage, in task order, then spill order, so a key's values keep theirs; or, for a
    sort, its parent's runs and one of the key ranges cut at equal steps through the sorted sample."""
    head, parents = stage.nodes[0], stage.parents
    if head.op == "read_csv":
        return split_ranges(head.args["path"], tasks)

    def part(parent, q):
        return [path for runs, _ in results[parent] for p, path, _ in runs if p == q]
    if head.op == "sort_by":
        sample = sorted(key for _, keys in results[parents[0]] for key in keys)
        bounds = [sample[len(sample) * q // partitions] for q in range(1, partitions)] if sample else []
        return [(part(parents[0], 0), low, high) for low, high in zip([None, *bounds], [*bounds, None])]
    return [tuple(part(parent, q) for parent in parents) if head.op == "join" else part(parents[0], q)
            for q in range(partitions)]


def work(plan, task):
    """A worker's handler: run task, (stage number, input, prefix, budget, partitions), of plan, a list of
    stages. A stage holds the job's functions, which pickle cannot send, so a worker has the plan from the
    memory it forks with, and a task names its stage by number."""
    number, given, prefix, budget, partitions = task
    return run_task(plan[number], given, prefix, budget, partitions)


def run_stages(sink, where, budget, tasks, partitions, workers=0, cap=None):
    """Run the plan ending at sink a stage at a time, spilling into the directory where, and return its
    records in task order. A stage's tasks run on that many forked workers, each limited to cap bytes of
    address space if given, or else in this process, one at a time."""
    plan, results = stages(sink), {}
    handler = functools.partial(work, plan)
    pool = Pool(handler, workers, cap) if workers else None  # forked now, so each worker has the plan
    try:
        for number, stage in enumerate(plan):
            inputs = task_inputs(stage, results, tasks, partitions)
            given = [(number, task, f"{where}/s{number}t{t}", budget, partitions)
                     for t, task in enumerate(inputs)]
            results[stage] = pool.map(given) if pool else list(map(handler, given))
    finally:
        if pool:  # a failed task too: each worker sees its socket close, exits and is reaped
            pool.close()
    return [record for records in results[stage] for record in records]
