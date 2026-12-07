# Project ledger

| Milestone | Evidence | Résumé wording supported so far |
| --- | --- | --- |
| Project design | DESIGN.md follows one log line from a lazy pipeline through a map task, a `/dev/shm` shuffle, an external merge and a worker crash, and defines a check for each milestone. Probes on this host (CPython 3.14.4, 128 MiB `RLIMIT_AS`) found a 33 MiB worker baseline, a recoverable `MemoryError` at the cap, a SIGKILL under a cgroup cap, and a failed `SharedMemory` attach that deleted its segment. The zero-copy milestone turns these probes into tests. | Designed a single-host parallel DAG engine in Python, specifying zero-copy shared-memory shuffles, kernel-enforced worker memory caps, external merge sort and lineage-based recovery. |

Current state is project design. The first implementation milestone is newline-aligned input splitting and its test.
Add benchmark results here when measured, with the command, workload, memory state and code revision used.
