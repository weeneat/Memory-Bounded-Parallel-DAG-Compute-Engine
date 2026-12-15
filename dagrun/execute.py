"""Run a plan stage by stage as tasks: each runs one stage over one part of its input, reading the runs its
parent stage spilled and spilling its own."""

from dagrun.dag import fuse
from dagrun.shuffle import ShuffleBuffer, group_runs
from dagrun.splits import read_blocks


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
