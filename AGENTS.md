# Working agreement

- Use Python 3.10+ and its standard library on Linux. Follow the milestone order in DESIGN.md.
- Work on one independently understandable change at a time. Keep each commit to at most 50 lines of
  non-test Python and roughly 70–80 changed lines including tests and progress notes. Commit after
  verifying the change, then go straight on to the next one: stop only for a decision that is the
  user's to make, or when the project is done.
- End every commit message with the trailer `Co-authored-by: Codex <codex@openai.com>`.
- Verify with `python3 -m unittest discover -s tests -v`. A test that creates `/dev/shm` segments,
  spill files or processes must remove them even when it fails.
- Keep generated datasets, spill runs and benchmark output under `work/`, which git ignores.
- After each commit that changes `dagrun/`, benchmark it before stopping and commit the result as
  `perf/NNN-topic.md`. Name the measured commit and give the command, input size, repetitions, timing
  spread and machine state. Derive an ideal time from this host's limits in `perf/000-host-ceilings.md`
  and a practical time from the cheapest CPython code that does the same work. Show each calculation,
  mark estimates as estimates and report how far the measured time is from both.
- Explain every commit in detail. Each commit that changes code in `dagrun/`, `bench/` or `tests/`
  gets a walkthrough, committed before the next code change; a commit that changes only documents
  is explained by its PROGRESS entry. `explanations/README.md` maps every commit to its explanation.
- A walkthrough, whether for a commit or for `explain`, starts with a concrete input and traces the
  code to its output.
  Cover each new line, why it exists, the relevant Python and Linux concepts, and how to verify the result.
  Use earlier walkthroughs to connect the change to the whole project and revisit any requested code.
- Save each walkthrough under `explanations/NNN-topic.md`. Include the commit it explains
  and a short question the user can reason through. Preserve earlier explanations.
- When the entire user message is `perf` (ignoring surrounding whitespace), analyze the current Python code.
  Trace a representative input, show the actual bytecode from Python's `dis` module and connect it
  to the source lines. Record the Python implementation, version and code revision.
  Explain time and space costs, including allocations, system calls and I/O where relevant. Measure a
  representative workload and give the command, input size, repetitions and timing spread. Derive the
  ideal and practical times as a perf record does and report the gaps. Identify estimates explicitly.
  Save each analysis alongside the explanations, with its workload and bytecode listing.
- Log every commit in PROGRESS.md: the change, the decision and the alternatives it rejected, the
  verification and the perf record. Update the milestone table when a milestone's check passes.
- After every commit, perf analysis or change made by the user, check whether the résumé bullets in
  PROGRESS.md should change. Use only numbers that a perf record or benchmark supports.
- When the last milestone is done, write `RETROSPECTIVE.md`: every commit in order, the systems and
  architecture challenges, each decision with its alternatives and why they lost, what the engine
  still lacks, what to watch for and the next steps.
