# Performance and limits

The final [acceptance record](../perf/079-acceptance.md) measured revision
`6a87b9f` on an i7-10750H with CPython 3.14.4. Reproduce with
`taskset -c 2-5 ./bench.sh` on a host allowing those CPUs, or use
`./bench.sh` for the first four available logical CPUs. Workloads share
a seeded 2,147,839,961-byte log. Data generation is outside timed jobs.

| Question | Comparison | What changed |
| --- | --- | --- |
| Can the byte sort match GNU? | GNU 30.38 s, engine 34.43 s | Identical output hashes. Four workers peaked at 61.6–62.1 MiB RSS and spilled 352 runs. |
| Does early counting help? | Off 37.34 s, on 7.58 s | 576 runs became 16. Both matched the 26.56 s shell pipeline. |
| Does the lazy error-count DAG scale? | 38.54, 19.91, 11.82 s on 1, 2, 4 CPUs | 3.26× from one to four CPUs. Worker count stayed at four. |
| How much does generality cost? | Direct byte Counter 6.90 s, DAG 11.82 s | The direct version omits named rows and two general shuffles. |
| What did two SIGKILLs cost? | Clean 11.82 s, recovery 14.89 s | 26.03% extra elapsed time in this run. The 300 path counts matched. |

## Follow the recovery trace

Open `fault.svg` under the directory printed by the suite. In the recorded
run the first victim died during map 1. The second finished map 3, then died
during map 4. Removing its committed map 3 left a hole even though its earlier
bar says committed. Attempts 4, 6 and 7 restored maps 1, 3 and 4. The 20
ordinary tasks thus took 23 attempts. All four SVGs parsed and their title
counts equalled their respective JSON attempt counts.

Clean execution reported 229,376 page-rounded shared bytes and zero spill bytes.
Retries consumed early shared slots. The fault run reported 221,184 shared
bytes plus 3,164 disk bytes. Those counters omit unfinished writes. The largest
reported clean four-CPU worker peak was 17.44 MiB. The program verifies the
128 MiB address limit separately. A peak reported by a successful task cannot
bound a later killed task.

## Transfer and interpretation

At 100 MiB the medians were 261 ms for descriptors and 263 ms for a queue.
Their seven-run ranges overlap and the [earlier check](../perf/073-payload.md)
favored the queue. At 500 MiB, medians over three pairs were 797 and 1,221 ms.
Both approaches decode Python objects. The descriptor path keeps payloads off
the coordinator's control socket and pays to write, map and delete tmpfs pages.

These are single-host observations. The large jobs ran once per suite and
cache state, swap activity and clock throttling can change absolute times.
An independent clean checkout validated generation and the command. Its sort
and aggregate shared CPUs with other checks. For historical stages, consult
[027](../perf/027-milestone-3-sort.md), [032](../perf/032-milestone-3-aggregate.md)
and [054](../perf/054-stages-on-workers.md). Avoid inferring a regression or
speedup by dividing results from different sizes or machine states.
