Give two maps (/x,1), (/x,1) and (/x,1). In 20de6b8 the first sends
(/x,2), the second (/x,1), and reduce(SUM) still returns (/x,3).

## W5-05

[070](070-join-sort-stages.md) showed the same producer can feed a join.
SUM now adds two arguments in a distinct function. Identity signals that
regrouping is allowed. Plain operator.add preserves the original fold order,
important when floating point rounding changes a sum.

After cutting stages, defaultdict(list) collects consumers by walking parent
links. A hash writer combines only if all readers start with grouping and
have a second node that reduces with this very function. Short circuiting
guards the index and argument lookup. A join would need the original rows.

partials uses a dict and a byte charge. A repeat replaces the old total, so
subtract its shallow size. A new key pays its own size plus an estimated 96
bytes for dictionary storage. Store and charge the new value. Reaching the
limit yields the entries, then releases the dictionary. The last yield drains
a short batch. getsizeof excludes nested objects. run_task reserves one
quarter for this generator, leaving the rest for ShuffleBuffer and its
ordinary partitioning. This avoids the bytes-only assumptions of CombineBuffer.

Run `python3 -m unittest discover -s tests -p test_execute.py -v`.
The test reads every run from one 1 MiB map over 9,000 pairs. Thirteen paths
produce exactly thirteen partials. Then join the raw stream to its counts,
check the planner disables combining and compare all rows with run_local.
How many joined rows would survive if the raw side were combined too?
