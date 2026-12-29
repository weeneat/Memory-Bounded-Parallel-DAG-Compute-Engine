"""Run a plan stage by stage as tasks: each runs one stage over one part of its input, reading the runs its
parent stage spilled and spilling its own."""

from collections import namedtuple
import contextlib
import csv
import functools
import os
import resource
from sys import getsizeof

from dagrun.dag import ROWS, fuse, stages
from dagrun.scheduler import Pool
from dagrun.segments import owned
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


def partials(records, limit):
    """Combine SUM in bounded batches, reserving space for the downstream shuffle."""
    totals, held = {}, 0
    for key, value in records:
        if key in totals:
            value = totals[key] + value
            held -= getsizeof(totals[key])
        else:
            held += getsizeof(key) + 96
        totals[key] = value
        held += getsizeof(value)
        if held >= limit:
            yield from totals.items()
            totals, held = {}, 0
    yield from totals.items()


def run_task(stage, task, prefix, budget, partitions, segment=None, stats=None):
    """Run one task of stage on its input, task. Return its records if the stage ends the plan, or else
    the runs it spilled, each (partition, path, size), and their sample of keys."""
    stats = {} if stats is None else stats
    stats.update(shared=0, runs=0, spilled=0)
    records = fuse(stage)(stage_input(stage, task))
    if stage.shuffle is None:
        if getattr(stage, "write", False):
            path = prefix + "-part"
            with open(path, "x", encoding="utf-8", newline="") as f:
                write = csv.writer(f, lineterminator="\n").writerow
                count = 0
                for count, row in enumerate(records, 1):
                    write(row)
                stats["records"] = count
            return [path]
        result = list(records)
        stats["records"] = len(result)
        return result
    if stage.shuffle == "hash":
        if stage.combine:
            records = partials(records, budget // 4)
            budget -= budget // 4
        buffer = ShuffleBuffer(prefix, budget, partitions)
    else:  # a sort_by node: its key orders the records, in one partition sampled for the ranges' bounds
        key, buffer = stage.shuffle.args["fn"], ShuffleBuffer(prefix, budget, 1, STRIDE)
        records = ((key(record), record) for record in records)
    buffer.extend(records)
    buffer.spill(segment)
    stats["records"] = buffer.count
    for _, path, size in buffer.runs:
        if isinstance(path, tuple):
            stats["shared"] += size
        else:
            stats["runs"] += 1
            stats["spilled"] += size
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


Report = namedtuple("Report", "value stats")


def work(plan, task, pack=False, shared=None):
    """A worker's handler: run task, (stage number, input, prefix, budget, partitions), of plan, a list of
    stages. A stage holds the job's functions, which pickle cannot send, so a worker has the plan from the
    memory it forks with, and a task names its stage by number. With pack, a last stage's records that are
    all Rows of one class go back as its columns and plain tuples: pickle then calls no Python code per row,
    as it does for a Row (record 055)."""
    number, given, prefix, budget, partitions = task
    segment = None
    if shared and int(prefix.rsplit("a", 1)[1]) < 16:  # 16 attempts × 4 MiB, including retries
        segment = shared + os.path.basename(prefix)
    stats = {}
    records = run_task(plan[number], given, prefix, budget, partitions, segment, stats)
    kind = type(records[0]) if pack and plan[number].shuffle is None and records else None
    if kind in ROWS.values() and all(type(record) is kind for record in records):
        records = kind._fields, list(map(tuple, records))
    if shared:
        stats["peak"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
        stats["cap"] = resource.getrlimit(resource.RLIMIT_AS)[0]
        return Report(records, stats)
    return records


def unpack(records):
    """A last task's records as work returned them, Rows sent as columns and tuples made Rows again."""
    if isinstance(records, tuple):  # a last stage's records are otherwise a list
        return map(functools.partial(tuple.__new__, ROWS[records[0]]), records[1])  # _make, less its checks
    return records


def run_stages(sink, where, budget, tasks, partitions, workers=0, cap=None, log=None, write=False):
    """Run the plan ending at sink, spilling into the directory where, and return its records in task order.
    With workers, a stage's tasks run on that many forked workers, each limited to cap bytes of address space
    if given, as soon as its parents' have committed; each attempt is appended to the list log if given (see
    lineage.Run). Without, the stages run here, a task at a time."""
    plan, results = stages(sink), {}
    plan[-1].write = write
    if workers:
        from dagrun.lineage import Run  # here, since that module imports this one
        with owned() as shared, contextlib.closing(
                Pool(functools.partial(work, plan, pack=True, shared=shared), workers, cap)) as pool:
            return Run(plan, where, budget, tasks, partitions, pool, log).records()  # closed on failure too
    for number, stage in enumerate(plan):
        inputs = task_inputs(stage, results, tasks, partitions)
        results[stage] = [work(plan, (number, task, f"{where}/s{number}t{t}", budget, partitions))
                          for t, task in enumerate(inputs)]
    return [record for records in results[stage] for record in records]
