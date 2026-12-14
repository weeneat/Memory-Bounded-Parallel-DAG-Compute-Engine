# Perf record 042: the narrow walk made linear

| | |
| --- | --- |
| Measured code | `dagrun/dag.py` `stages` at `1b83275` "Walk a narrow chain in linear time", against `67f1483`, from `work/code-1b83275` and `work/code-67f1483` |
| Command | From the repository root, record 040's probe on each version in turn, twice, in the order old, new, old, new: `CODE=work/code-<commit> taskset -c 3 python3 -u work/stages_probe_67f1483.py` (`work/stages-ab-1b83275.txt`) |
| Ideal | Record 040's estimate: a C walk at 10 ns a node |
| Practical baseline | Record 040's hand-written cutter, measured again in each run |
| Machine | [000-host-ceilings.md](000-host-ceilings.md); CPython 3.14.4, CPU 3 |
| State | 2026-12-15 02:18:21: load 0.72, package 66 °C, MemAvailable 4,068 MiB, and `top` showed nothing busy. At 02:19:21: load 0.94, package 94 °C. The alternating order keeps any slowdown from heat out of the old-against-new comparison: the two runs of each version agree within 1.5% |
| Workload | Record 040's: DESIGN's reference job, the diamond join, and chains of 1,001, 5,001 and 20,001 nodes. 7 runs per case in each of the four runs |

## Results

**Medians, each run's 7:**

| Plan | `67f1483`, round 1 | `67f1483`, round 2 | `1b83275`, round 1 | `1b83275`, round 2 | Old ÷ new |
| --- | --- | --- | --- | --- | --- |
| Reference job, 6 nodes | 16.37 µs | 16.15 µs | 16.23 µs | 16.12 µs | 1.01× |
| Diamond join, 7 nodes | 19.96 µs | 19.96 µs | 19.61 µs | 19.88 µs | 1.01× |
| Chain, 1,001 nodes | 1,856 µs | 1,852 µs | 1,767 µs | 1,791 µs | 1.04× |
| Chain, 5,001 nodes | 10,570 µs | 10,723 µs | 8,980 µs | 9,008 µs | 1.18× |
| Chain, 20,001 nodes | 70,513 µs | 71,003 µs | 37,862 µs | 37,914 µs | 1.87× |

**The walks are now linear.**
- **Record 040 measured `order` alone at 36,540 µs on the 20,001-node chain.** The new `stages` takes
  37,862–37,914 µs. That leaves about 1.3 ms for the walk: 66 ns a node, where it was 1.69 µs.
- **On the reference job nothing changed.** Its narrow chains are at most three nodes long.

## Gap

| Plan | Measured | Ideal (est.) | × ideal | Practical | × practical |
| --- | --- | --- | --- | --- | --- |
| Reference job, 6 nodes | 16.12 µs | 0.06 µs | 269× | 5.51 µs | 2.93× |
| Chain, 20,001 nodes | 37,862 µs | 200 µs | 189× | 8,210 µs | 4.61× |

**What is left of the gap is `order`'s `graphlib`.** Record 035 measured it at about 1.75 µs a node. The
whole hand-written cutter, its set-based cycle check and its walk together, costs about 0.41 µs a node.
Record 035's reasons for keeping `graphlib` stand.
