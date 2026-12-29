Take `ts,GET,/x,503,4` twice and `ts,GET,/y,200,1` once.
Both paths in `5851cc9` (W5-01) must return `[('/x', 2)]`.

## Following the two computations

[077](077-stages-through-run.md) showed how the pool records attempts.
Here collections supplies Counter, multiprocessing a second fork pool, tempfile
scoped spills and time the monotonic stopwatch. The harness supplies binary
units, machine context and the generator. Dataset and SUM build the lazy job,
run_stages executes it and the splits helpers keep both readers on whole lines.

errors names five fields, selects the two 5xx rows, emits units and sums by
path. Negating the count sorts largest first, then the path breaks ties.
counts takes one (path, start, end) triple. Star expansion passes those arguments
to read_blocks. Splitting on LF and skipping blanks handles block ends.
rsplit takes three commas from the right, the slice drops timestamp and method,
and := binds [path, status, ms]. Index 1 tests a bytes prefix, index 0 supplies
the key. Counter sees two identical keys, possibly in separate workers.

direct explicitly forks four processes. map hands each range to counts, sum
starts from an empty Counter and adds each partial. Leaving the context reaps
the pool. Decode only distinct keys and sort with the same ordering contract.

The main guard avoids running at import. Generate at least 16 MiB, report
machine state, warm the oracle and print cardinality and total. Each of five
temporary directories survives both clocks and is then removed. The first
difference covers plan construction and execution, the second the independent
count. Multiplication converts seconds to milliseconds, round keeps three
decimals. Either comparison raises even under Python -O.

Run `taskset -c 2-5 python3 -m bench.reference` and expect 300 and 99893
before the five pairs. Why would comparing totals alone miss a partition bug?
