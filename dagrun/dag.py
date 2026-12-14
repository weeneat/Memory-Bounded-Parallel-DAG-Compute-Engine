"""The plan of a job: operators as nodes of a graph, checked for cycles and ordered parents first."""

import graphlib
import itertools

_ids = itertools.count(1)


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
