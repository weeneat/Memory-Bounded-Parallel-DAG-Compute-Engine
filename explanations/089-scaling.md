When map 1 dies and the second victim owns 0 while running 4,
the repeated stage/task pairs must be (0,1), (0,0) and (0,4).

## cf99e27 · W6-03

[086](086-two-kills.md) creates the victims. check builds the set of their
tasks. Walk the log, excluding cancelled backups, and collect each repeated
pair in execution order. Check committed workers reported the 128 MiB cap.
Require two distinct victims and exact nonempty set equality, then return
the repeats for inspection. This check targets map-phase deaths in this job,
where the next stage still needs every map.

The main block uses sys arguments for output Path and MiB. Sort the allowed
Linux CPU IDs and make the seeded log. Each tuple sets a label, CPU count
and optional fault seed. sched_setaffinity changes this thread before fork.
Print conditions and call trial. Format simple synthetic keys and integers
as UTF-8 CSV. Save raw bytes, timeline from 088 and JSON containing elapsed
seconds, full log and victim pids. Compare to one.csv before printing
SHA-256. Divide the last duration by four.json's clean time and subtract
one. Finally compare with direct from 078, which parses bytes independently.

Create work/check-scale and run `taskset -c 2-5 python3 -m bench.scaling work/check-scale 16`.
Expect four equal hashes. Why would doubling the number of map splits
alongside CPU count complicate this comparison?
