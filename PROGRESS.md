# Project ledger

## Résumé bullets

Each bullet rests on evidence recorded below. A number enters only after a perf record measures it.

- Designed a single-host parallel DAG engine in Python, specifying zero-copy shared-memory shuffles,
  kernel-enforced worker memory caps, external merge sort and lineage-based recovery.

## Milestones

| Milestone | Status | Evidence |
| --- | --- | --- |
| Project design | Done | DESIGN.md follows one log line from a lazy pipeline through a map task, a `/dev/shm` shuffle, an external merge and a worker crash, and defines a check for each milestone. |
| Vertical slice | Next | — |
| Zero-copy and caps | Planned | — |
| Spill and external sort | Planned | — |
| DAG and stages | Planned | — |
| Lineage and speculation | Planned | — |
| Measure and present | Planned | — |

## Commits

Each entry gives the change, the decision with the alternatives it rejected, the verification and the
perf record. Commits that leave `dagrun/` unchanged have no perf record.

1. `9c2ce8d` **Define the design and learning workflow.** Probes on this host (CPython 3.14.4, 128 MiB
   `RLIMIT_AS`) found a 33 MiB worker baseline, a recoverable `MemoryError` at the cap, a SIGKILL under a
   cgroup cap and a failed `SharedMemory` attach that deleted its segment. Decision: fork workers and
   map 64 KiB windows of `/dev/shm` files instead of the default forkserver and whole-segment attaches,
   which cannot ship lambdas or stay under the cap. The zero-copy milestone turns the probes into tests.
2. **Add a README and align the workflow with the full brief.** AGENTS.md now caps commits at 50 lines
   of non-test Python, requires a perf record with ideal and practical times after each engine commit,
   adds the Codex co-author trailer and the final retrospective. DESIGN.md gains a schedule.

## Benchmarks

Every result names its commit, command, workload and the memory state at its start.

| Commit | Workload | Measured | Ideal | Practical | Record |
| --- | --- | --- | --- | --- | --- |
