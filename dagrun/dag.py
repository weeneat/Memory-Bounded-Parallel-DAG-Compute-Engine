"""The plan of a job: operators as nodes of a graph, checked for cycles and ordered parents first."""

import collections
import functools
import graphlib
import itertools
import os
import tempfile

_ids = itertools.count(1)


def SUM(a, b):
    """Opt into associative summation. Use operator.add for a strict left fold."""
    return a + b



ROWS = {}  # read_csv's Row class for each tuple of columns, made once, so workers rebuild rows as this one


def _row(columns, fields):
    """How pickle rebuilds a Row sent by a worker: by its columns, since no module holds its class."""
    return ROWS[columns]._make(fields)


class Node:
    """One operator of a plan: its name, its arguments, and the nodes whose output it reads."""

    def __init__(self, op, parents=(), **args):
        self.op, self.parents, self.args, self.id = op, list(parents), args, next(_ids)

    def __repr__(self):
        return f"{self.op}#{self.id}"


def order(sink):
    """Return sink and every node it reads from, directly or not, each once and after its parents.
    A node that reads its own output, directly or not, raises ValueError naming the cycle, each node
    followed by one that reads it."""
    graph, todo = {}, [sink]
    while todo:  # a walk over parents, so every reachable node is found once, however deep the plan
        node = todo.pop()
        if node not in graph:
            graph[node] = node.parents
            todo.extend(node.parents)
    try:
        return list(graphlib.TopologicalSorter(graph).static_order())
    except graphlib.CycleError as error:  # args[1]: the cycle, each node a parent of the next, closed
        raise ValueError("cycle: " + " -> ".join(map(repr, error.args[1]))) from None


class Dataset:
    """A lazy pipeline: each method returns a new Dataset whose node reads this one's, and nothing runs
    until collect."""

    def __init__(self, node):
        self.node = node

    @classmethod
    def read_csv(cls, path, columns):
        """The rows of the CSV file at path, each a namedtuple of str fields named by columns."""
        columns = tuple(columns)
        if columns not in ROWS:
            ROWS[columns] = collections.namedtuple("Row", columns)
            ROWS[columns].__reduce__ = lambda row: (_row, (row._fields, tuple(row)))
        return cls(Node("read_csv", path=path, row=ROWS[columns]))

    def then(self, op, **args):
        return Dataset(Node(op, [self.node], **args))

    def map(self, fn):
        return self.then("map", fn=fn)

    def filter(self, fn):
        return self.then("filter", fn=fn)

    def sort_by(self, fn):
        return self.then("sort_by", fn=fn)

    def group_by_key(self):
        """(key, value) records as one (key, [its values in the order they came]) record per key."""
        return self.then("group_by_key")

    def reduce(self, fn):
        """Each (key, values) record as (key, its values folded by fn from the left)."""
        return self.then("reduce", fn=fn)

    def join(self, other):
        """An inner join of two Datasets of (key, value) records: (key, (this value, other's value)) for
        every pair of records with equal keys. Keys found on one side only are dropped."""
        return Dataset(Node("join", [self.node, other.node]))

    def explain(self):
        """Return the plan's stages, one line each, as describe() prints them."""
        return describe(stages(self.node))

    def collect(self, workers=4, budget=64 << 20, cap=None, spill_dir=None):
        """Run the plan and return this Dataset's records as a list. Each stage runs as that many tasks on
        as many forked workers, or in this process if workers is 0. A task spills its records past 80% of
        budget bytes, by default beside the first file the plan reads, on a disk unlike /tmp here; cap, if
        given, limits each worker's address space."""
        from dagrun.execute import run_stages  # here, since that module imports this one
        if spill_dir is None:
            spill_dir = os.path.dirname(os.path.abspath(
                next(node.args["path"] for node in order(self.node) if node.op == "read_csv")))
        with tempfile.TemporaryDirectory(prefix="dagrun-spill-", dir=spill_dir) as where:
            return run_stages(self.node, where, budget, max(workers, 1), max(workers, 1), workers, cap)

    def write(self, path, workers=4, budget=64 << 20, cap=None, log=None):
        """Run the plan as collect does, spilling beside path, and write this Dataset's records to path as
        CSV, one line per record: each record a sequence of fields, str() of each, quoted where a field
        holds a comma, quote or line break."""
        from dagrun.execute import run_stages
        with tempfile.TemporaryDirectory(prefix="dagrun-spill-", dir=os.path.dirname(os.path.abspath(path))) as where:
            n = max(workers, 1)
            parts = run_stages(self.node, where, budget, n, n, workers, cap, log, write=True)
            joined = os.path.join(where, "joined")
            with open(joined, "xb") as out:
                for part in parts:
                    with open(part, "rb") as source:
                        while os.sendfile(out.fileno(), source.fileno(), None, 1 << 30):
                            pass
            os.replace(joined, path)


WIDE = {"group_by_key", "join", "sort_by"}  # operators that read their input shuffled: each starts a stage


class Stage:
    """Nodes run in one pass over a partition: a source or wide node, then the narrow ones after it; the
    stages its first node reads; and how its output is cut: "hash" by key, a sort_by node's ranges or
    None, for the plan's result."""

    def __init__(self, nodes, parents, shuffle):
        self.nodes, self.parents, self.shuffle = nodes, parents, shuffle

    def __repr__(self):
        return " -> ".join(node.op for node in self.nodes)


def stages(sink):
    """Cut the plan ending at sink into stages, each after the stages it reads. A narrow node that two
    stages read is computed in each, as Spark does: nothing between shuffles is kept."""
    order(sink)  # a cycle raises here, before the walks below could follow it forever
    made, ordered = {}, []
    def stage_of(tail, shuffle):
        if (tail, shuffle) not in made:
            nodes = [tail]
            while nodes[-1].op not in WIDE and nodes[-1].parents:  # a narrow node has one parent
                nodes.append(nodes[-1].parents[0])
            nodes.reverse()  # walked back from the tail, so turned into running order once, not per node
            head = nodes[0]
            cut = "hash" if head.op in ("group_by_key", "join") else head  # how head's inputs are shuffled
            parents = [stage_of(parent, cut) for parent in head.parents] if head.op in WIDE else []
            made[tail, shuffle] = Stage(nodes, parents, shuffle)
            ordered.append(made[tail, shuffle])  # after its parents, which stage_of just made
        return made[tail, shuffle]

    stage_of(sink, None)
    consumers = collections.defaultdict(list)
    for stage in ordered:
        for parent in stage.parents:
            consumers[parent].append(stage)
    for stage in ordered:
        stage.combine = stage.shuffle == "hash" and all(
            child.nodes[0].op == "group_by_key" and len(child.nodes) > 1
            and child.nodes[1].op == "reduce" and child.nodes[1].args["fn"] is SUM
            for child in consumers[stage])
    return ordered


def describe(plan):
    """One line per stage of plan, a list from stages(): its nodes, the stages it reads and its shuffle."""
    number, lines = {stage: i for i, stage in enumerate(plan, 1)}, []
    for stage in plan:
        reads = " and ".join(f"stage {number[parent]}" for parent in stage.parents)
        cut = {None: "", "hash": ", hash shuffle"}.get(stage.shuffle, ", range shuffle")
        lines.append(f"stage {number[stage]}: {stage!r}{', reads ' + reads if reads else ''}{cut}")
    return "\n".join(lines)


STEP = {"map": map, "filter": filter,  # each narrow operator as a lazy iterator: map(fn, records) and so on
        "reduce": lambda fn, records: ((key, functools.reduce(fn, values)) for key, values in records)}


def fuse(stage):
    """Return one function from the stage's input to its output, both iterables of records: lines of the
    file for a read_csv stage, else its wide node's output. Each record goes through every narrow node
    before the next is read, so the stage is one pass that holds one record at a time."""
    head, narrow = stage.nodes[0], stage.nodes[1:]

    def run(records):
        if head.op == "read_csv":  # empty lines are skipped, as a map task skips them
            make = head.args["row"]._make  # once, not per line: each lookup binds a new method (record 043)
            records = (make(line.split(",")) for line in records if line)
        for node in narrow:
            records = STEP[node.op](node.args["fn"], records)
        return records
    return run


def read_local(node):  # empty lines are skipped, as a map task skips them
    with open(node.args["path"], encoding="utf-8", newline="") as f:
        return [node.args["row"](*line.split(",")) for line in f.read().split("\n") if line]


def group_local(node, records):
    groups = collections.defaultdict(list)
    for key, value in records:
        groups[key].append(value)
    return list(groups.items())


def join_local(node, left, right):  # a hash join: index the right side's values by key, then walk the left
    rights = collections.defaultdict(list)
    for key, value in right:
        rights[key].append(value)
    return [(key, (value, other)) for key, value in left for other in rights.get(key, ())]


LOCAL = {"read_csv": read_local,  # each operator over all of its input at once
         "map": lambda node, records: [node.args["fn"](record) for record in records],
         "filter": lambda node, records: [record for record in records if node.args["fn"](record)],
         "sort_by": lambda node, records: sorted(records, key=node.args["fn"]),
         "group_by_key": group_local,
         "join": join_local,
         "reduce": lambda node, records: [(k, functools.reduce(node.args["fn"], vs)) for k, vs in records]}


def run_local(sink):
    """Run the plan ending at sink in this process and return sink's records: the reference results."""
    results = {}
    for node in order(sink):
        results[node] = LOCAL[node.op](node, *(results[parent] for parent in node.parents))
    return results[sink]
