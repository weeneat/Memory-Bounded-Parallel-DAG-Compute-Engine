# Explanation 052: ordering a plan and rejecting cycles

**Commit explained:** `4ba1003` "Order a plan's operators and reject cycles" (commit 138).
- **`dagrun/dag.py`:** new, with `Node` and `order`.
- **`tests/test_dag.py`:** four tests.

## Why it exists

**Milestone 4 turns a pipeline into a plan.** DESIGN.md:
- "Build the lazy `Dataset` API. Reject cycles, order operators topologically, fuse narrow operators
  into one pass per partition and cut stages at `group_by_key`, `join` and `sort_by`."
- Its check: "A hand-built cyclic graph is rejected with the cycle named."

**A plan is a graph whose nodes are operators.** An edge runs from an operator to each one that reads
its output.
- **Running it needs an order in which every operator comes after the operators it reads.** That is a
  *topological order*, and it exists exactly when the graph has no cycle.
- **This commit builds the graph's node and that order.**
- **The `Dataset` methods that build nodes come next.**

## A concrete input, traced

**The test's diamond** (`work/dag-trace-4ba1003.txt`). A log is read once, mapped and filtered
separately, joined, and written beside the raw read:

```
read_csv#1 ──► map#2 ────┐
     │  └────► filter#3 ─┴─► join#4 ──► write#5
     └──────────────────────────────────►┘
```

**Step 1: the walk from `write#5` finds every node, following parents.** `todo` is a stack, so `pop`
takes its last item:

```
step 1: pop write#5      new; graph gets write#5: [join#4, read_csv#1]; todo now [join#4, read_csv#1]
step 2: pop read_csv#1   new; graph gets read_csv#1: []; todo now [join#4]
step 3: pop join#4       new; graph gets join#4: [map#2, filter#3]; todo now [map#2, filter#3]
step 4: pop filter#3     new; graph gets filter#3: [read_csv#1]; todo now [map#2, read_csv#1]
step 5: pop read_csv#1   seen already; todo now [map#2]
step 6: pop map#2        new; graph gets map#2: [read_csv#1]; todo now [read_csv#1]
step 7: pop read_csv#1   seen already; todo now []
```

`read_csv#1` is reached three times, once per reader, but enters `graph` once.

**Step 2: `graphlib` turns `graph`, each node to its parents, into a count and a list per node.** The
count is how many parents are not yet emitted; the list is who reads the node:

```
write#5: (2, []), join#4: (2, [write#5]), read_csv#1: (0, [write#5, filter#3, map#2]),
map#2: (1, [join#4]), filter#3: (1, [join#4])
```

**Step 3: Kahn's algorithm emits nodes as their counts reach 0.**
1. Only `read_csv#1` starts at 0.
2. Emitting it lowers `write#5` to 1 and `filter#3` and `map#2` to 0, in the order of its list.
3. Those two lower `join#4` to 0.
4. That lowers `write#5` to 0.

```
order: [read_csv#1, filter#3, map#2, join#4, write#5]
```

**A cycle.**
- `filter#7` reads `map#6`, and `map#8` reads `filter#7`.
- Then `map#6` is made to read `map#8`.

```
cycle: map#8 -> map#6 -> filter#7 -> map#8
```

Each node is followed by one that reads it: `map#6` reads `map#8`, `filter#7` reads `map#6`, and
`map#8` reads `filter#7`.

## The code, line by line

```python
import graphlib
import itertools

_ids = itertools.count(1)
```

**`graphlib` is the standard library's topological sorter,** in Python since 3.9.

**`itertools.count(1)` is an endless iterator: 1, 2, 3, ….**
- Each `next(_ids)` gives a new number, so every node in this process gets its own id.
- The leading underscore marks the name as the module's own, by convention.

```python
class Node:
    def __init__(self, op, parents=(), **args):
        self.op, self.parents, self.args, self.id = op, list(parents), args, next(_ids)

    def __repr__(self):
        return f"{self.op}#{self.id}"
```

**What a node holds:**
- **`op`** names the operator, such as `"map"`.
- **`**args`** collects any keyword arguments into a dict, such as `path="log.csv"` or, later, the
  function a `map` applies.
- **`parents`** is copied into a new list. The caller's tuple stays unchanged, and a test can append
  to it to make a cycle by hand.

**`__repr__` is what `repr()` and lists print:** `map#2`. The `#` and id tell two maps apart in a
cycle's name.

**`Node` defines no `__eq__` or `__hash__`, so it keeps `object`'s.** Each node equals only itself and
hashes by identity. Two maps with the same function are still two operators, which is what a plan
needs. It also lets nodes serve as dict keys and set members.

```python
def order(sink):
    graph, todo = {}, [sink]
    while todo:  # a walk over parents, so every reachable node is found once, however deep the plan
        node = todo.pop()
        if node not in graph:
            graph[node] = node.parents
            todo.extend(node.parents)
```

**`graph` does two jobs.** It is the set of nodes already seen, and the map `graphlib` wants, from each
node to its predecessors.

**The walk uses an explicit stack, not recursion.** Python stops a recursion at 1,000 frames by default
(`sys.getrecursionlimit()`). The fourth test orders a 5,001-node chain.

**`if node not in graph` makes the walk end on a cycle.** Without it, `map#6`, `map#8` and `filter#7`
would be pushed forever.

```python
    try:
        return list(graphlib.TopologicalSorter(graph).static_order())
```

**What `graphlib` does (`/usr/lib/python3.14/graphlib.py`):**
1. **`TopologicalSorter(graph)` calls `add(node, *parents)` for each entry.**
   - `add` keeps a `_NodeInfo` per node, a class with `__slots__` `node`, `npredecessors` and
     `successors`.
   - It adds each parent count to `npredecessors`, and appends the node to each parent's `successors`.
2. **`static_order()` is a generator.** It first calls `prepare()`.
   - `prepare()` lists the nodes with no predecessors.
   - It then always runs `_find_cycle()`, a depth-first search along `successors` with its own stack.
3. **It loops: `get_ready()` hands out the ready nodes, and `done(*nodes)` lowers their successors'
   counts.**

**`list(...)` runs the generator to its end.**

```python
    except graphlib.CycleError as error:  # args[1]: the cycle, each node a parent of the next, closed
        raise ValueError("cycle: " + " -> ".join(map(repr, error.args[1]))) from None
```

**`CycleError` is a subclass of `ValueError`.** `prepare` raises it as
`CycleError("nodes are in a cycle", cycle)`.
- `cycle` is the search's path from the repeated node back to it, along `successors`.
- So each node is followed by one that reads it, and the first node is repeated at the end.

**`from None` drops the `CycleError` from the traceback.**
- Python would otherwise print "During handling of the above exception, another exception occurred".
- The message already holds everything.

## The tests

1. **`test_every_node_comes_once_after_all_of_its_parents`:** the diamond, with `write` also reading
   `read_csv` directly. Five nodes, `read_csv` first and `write` last, and every parent's index below
   its reader's.
2. **`test_a_cycle_is_rejected_with_each_node_followed_by_one_that_reads_it`:** the three-node cycle.
   - The test maps each name in the message back to its node.
   - It checks the cycle is closed, holds all three, and that each node is a parent of the next.
   - It does not fix which node comes first, since that depends on `graphlib`'s search order.
3. **`test_a_node_that_reads_itself_is_a_cycle`:** `cycle: map#n -> map#n`.
4. **`test_a_chain_deeper_than_the_recursion_limit_is_ordered`:** 5,001 nodes, in order.

**Five seeded bugs, all caught:**
- parents ignored;
- the walk stopping at the sink;
- the cycle reversed;
- the walk's order returned unsorted;
- the cycle left unclosed.

## Cost

**Record 035:** 12.4 µs for the reference job's seven operators, and about 1.75 µs a node.
- That is 4–7× hand-written orderings, because `graphlib` always searches for a cycle first.
- It is 3 parts in a million of a 4.4 s job.

## How to verify it yourself

```sh
python3 -m unittest tests.test_dag -v
python3 -c "
from dagrun.dag import Node, order
a = Node('map'); b = Node('filter', [a]); a.parents.append(b)
order(b)"     # ValueError: cycle: ...
```

## How it fits the project

**Next, the `Dataset` API builds these nodes:**
- `read_csv` makes a source;
- `map`, `filter` and the others add a node reading the last.

**A single-process runner, then, walks `order(sink)` to give the reference results** that milestone 4's
check compares against. After that, the planner cuts the ordered nodes into stages at each shuffle.

## Questions to reason through

1. The walk pops `read_csv#1` three times but stores it once. What would `order` return if `graph`
   were a list of `(node, parents)` pairs instead, and why would `graphlib` still accept it?
2. In the diamond, why does `filter#3` come out before `map#2`, though `map#2` was made first?
3. If a cycle's nodes were all unreachable from `sink`, would `order(sink)` notice it? Should it?
