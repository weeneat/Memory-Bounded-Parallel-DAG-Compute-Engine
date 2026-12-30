# ef5fda1 · Look _make up once per partition

One partition contains a million nonempty lines of the same schema. How often should Python bind `Row._make`?

Chapter 166 · [Reading order](INDEX.md) · `ef5fda19a6ed3d4137c93d59a63bc44e5447ac07`  
Parent `42bf02b403b635c275f3782732425c449d303880` · [Explain fusing](165-42bf02b403b6.md)

## Follow the change

Move lookup of the namedtuple constructor outside the per-line generator. Accessing a class method binds it to the class. Holding the resulting callable once per partition removes repeated binding while preserving the line split and empty-line filter.

## Evidence at the time

The entry beginning at `PROGRESS.md` line 1655 records the decision and the checks available at this point.

> **Look `_make` up once per partition.** A fused `read_csv` stage now binds `Row._make` before its
> parse generator, instead of looking up `head.args["row"]._make` for every line.
> - **Why:** each lookup ran four instructions, and the classmethod's `__get__` built a new bound method
>   that the specializing interpreter could not avoid (explanation 060). Record 043 measured the
>   saving at 43.8 ns a row.
> - **Rejected:** wrapping `_make` in C iterators only, `map(make, map(str.split, filter(None, lines),
>   repeat(",")))`, gains 0.8 ms more and is harder to read.
> - **Verified:** 82 tests pass, and both seeded bugs are caught: calling `Row` with a list, and making
>   plain tuples. Speed is checked by the next perf record.

## Boundary to check

Check lazy consumption and field identity alongside tuple equality. A change to class attributes midway through a scan would no longer affect the cached callable. The plan assumes a stable schema.

No test file changes here. The check above describes what to verify independently of a timing result.

There is no new performance record in this commit.

## Where to read the diff

- `dagrun/dag.py` — Execution path · `fuse` (143–156), `run` (149–155). Child lines 151–152 · parent lines 151.
- `PROGRESS.md` — Decision and evidence for entry 166 at line 1655. Child lines 1655–1663.
- `explanations/README.md` — Reading order and the link between the ledger and its explanations. Child lines 180.

## Check the snapshot

I ran this read-only command from the repository root. The numbered lines below are from the committed file.

```sh
git show --no-ext-diff --no-textconv 'ef5fda19a6ed3d4137c93d59a63bc44e5447ac07:dagrun/dag.py' | nl -ba | sed -n '149,155p'
```

~~~~text
 149      def run(records):
 150          if head.op == "read_csv":  # empty lines are skipped, as a map task skips them
 151              make = head.args["row"]._make  # once, not per line: each lookup binds a new method (record 043)
 152              records = (make(line.split(",")) for line in records if line)
 153          for node in narrow:
 154              records = STEP[node.op](node.args["fn"], records)
 155          return records
~~~~

## Hindsight

A row is now cheaper to create inside a partition. Sending many such objects back to the parent poses a different problem. [Chapter 202](202-808454ee4dac.md) packs their common schema once per homogeneous result.

For a line-by-line example, see [walkthrough 061](../../explanations/061-make-once.md) in the original series.

**Next in the history** · [Measure looking _make up once](167-c513afb770c3.md).

## Predict and transfer

1. One partition contains a million nonempty lines of the same schema. How often should Python bind `Row._make`?
2. Why avoid storing that method globally?

### Answer key

1. The new parser looks it up once when the partition starts and reuses the bound method inside the generator. Each row still gets its own namedtuple.
2. A different source can have different column names. Binding per partition retains the proper row class for each input.

<!-- project-explain: ef5fda19a6ed3d4137c93d59a63bc44e5447ac07 -->
