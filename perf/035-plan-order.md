# Perf record 035: ordering a plan

| | |
| --- | --- |
| Measured code | `dagrun/dag.py` `order` at `4ba1003` "Order a plan's operators and reject cycles", loaded from `work/code-4ba1003` |
| Command | From the repository root: `CODE=work/code-4ba1003 taskset -c 3 python3 -u work/dag_probe_4ba1003.py` (`work/dag-probe-4ba1003.txt`) |
| Ideal | A C walk that touches each node and edge once, in cache: 5 ns a node (an estimate; perf/000 measures no graph walk) |
| Practical baseline | The cheaper of two hand-written CPython orderings, each checked to put every node after its parents: an iterative depth-first search and Kahn's algorithm |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, CPU 3 |
| State | 2026-12-15 01:34:08: load 0.19, package 67 °C, MemAvailable 3,468 MiB. 01:34:23: package 92 °C |
| Workload | The reference job's plan as a chain of 7 nodes: `read_csv`, `filter`, `map`, `group_by_key`, `reduce`, `sort_by`, `write`, ordered 20,000 times a run. A chain of 5,001 nodes, ordered 20 times a run. 7 runs each, interleaved |

## Results

| Plan | `order` (ours, `graphlib`) | Depth-first search | Kahn's algorithm |
| --- | --- | --- | --- |
| Reference, 7 nodes | **12.40 µs [12.36–12.77]**, 1,772 ns a node | 1.76 µs [1.72–1.81] | 3.15 µs [3.11–3.29] |
| Chain, 5,001 nodes | **8,745 µs [8,695–8,866]**, 1,749 ns a node | 72,668 µs [72,456–74,064] | 2,124 µs [2,074–2,158], 425 ns a node |

**`order` costs about 1.75 µs a node, whatever the plan's size.** `graphlib.TopologicalSorter` does
three things:
1. **`add` makes a `_NodeInfo` object for every node,** and appends each node to its parents'
   successor lists.
2. **`prepare` always runs `_find_cycle`,** a depth-first search over every node, even when there is no
   cycle. That way it can raise `CycleError` with the cycle before giving out any node.
3. **`static_order` then runs Kahn's algorithm** through `get_ready` and `done`, which check each node's
   state as they go.

**Kahn's algorithm alone, by hand, costs 425–450 ns a node:**
- count each node's parents;
- emit the nodes whose count is 0;
- lower their readers' counts as they go.

It finds that a cycle exists, because nodes are left over, but not which nodes form it.

**The depth-first search is fastest on small plans, at 1.76 µs, and quadratic on long ones.**
- `parent in path` scans a list that grows to 5,001 nodes, so each step costs more as it goes deeper.
- A set beside the list would make it linear.

## Ideal on this host

**An estimate, since perf/000 measures no graph walk:** a C walk that reads each node's parents once
and keeps a count per node, in cache, at 5 ns a node.
- **Reference plan:** 7 × 5 ns = 0.035 µs.
- **Chain:** 5,001 × 5 ns = 25 µs.

## Gap

| Plan | Measured | Ideal (est.) | × ideal | Practical | × practical |
| --- | --- | --- | --- | --- | --- |
| Reference, 7 nodes | 12.40 µs | 0.035 µs | 354× | 1.76 µs, depth-first | 7.05× |
| Chain, 5,001 nodes | 8,745 µs | 25 µs | 350× | 2,124 µs, Kahn's | 4.12× |

**The gap does not matter at a plan's size.**
- The reference job orders its plan once, in 12.4 µs.
- Record 032's 2 GiB count took 4.4 s, so ordering would be 3 parts in a million.

**`graphlib` stays.**
- It is the standard library's, and it names the cycle.
- It walks without recursion, so a deep plan cannot exhaust Python's stack.

The 4–7× saved by hand-writing it would cost a cycle-naming search of our own, to save microseconds.
