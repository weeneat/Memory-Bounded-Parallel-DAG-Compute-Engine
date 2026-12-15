"""Run a plan stage by stage as tasks: each runs one stage over one part of its input, reading the runs its
parent stage spilled and spilling its own."""

from dagrun.dag import fuse, stages
from dagrun.shuffle import ShuffleBuffer, group_runs
from dagrun.splits import read_blocks, split_ranges


def stage_input(stage, task):
    """The records one task of stage reads: the lines of its byte range of the file, for a read_csv stage,
    or else the groups of its partition's runs."""
    head = stage.nodes[0]
    if head.op == "read_csv":
        blocks = read_blocks(head.args["path"], *task)  # each block ends a line, so none is cut in two
        return (line for block in blocks for line in block.decode().split("\n"))
    return group_runs(task)


def run_task(stage, task, prefix, budget, partitions):
    """Run one task of stage on its input, task. Return its records if the stage ends the plan, or else
    the runs it spilled by hash partition, each (partition, path, size)."""
    records = fuse(stage)(stage_input(stage, task))
    if stage.shuffle is None:
        return list(records)
    buffer = ShuffleBuffer(prefix, budget, partitions)
    buffer.extend(records)
    buffer.spill()
    return buffer.runs


def task_inputs(stage, results, tasks, partitions):
    """The input of each task of stage: tasks byte ranges of the file, or each partition's runs from
    every task of the parent stage, in task order, then spill order, so a key's values keep theirs."""
    head = stage.nodes[0]
    if head.op == "read_csv":
        return split_ranges(head.args["path"], tasks)
    runs = [run for result in results[stage.parents[0]] for run in result]
    return [[path for p, path, _ in runs if p == q] for q in range(partitions)]


def run_stages(sink, where, budget, tasks, partitions):
    """Run the plan ending at sink in this process, a task at a time, spilling into the directory where,
    and return its records in task order."""
    results = {}
    for number, stage in enumerate(stages(sink)):
        inputs = task_inputs(stage, results, tasks, partitions)
        results[stage] = [run_task(stage, task, f"{where}/s{number}t{t}", budget, partitions)
                          for t, task in enumerate(inputs)]
    return [record for records in results[stage] for record in records]
