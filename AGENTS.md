# Working agreement

- Use Python 3.10+ and its standard library on Linux. Follow the milestone order in DESIGN.md.
- Work on one independently understandable change at a time. Aim for roughly 70–80 changed lines
  including tests and progress notes. Commit after verifying the change and stop at that milestone.
- Verify with `python3 -m unittest discover -s tests -v`. A test that creates `/dev/shm` segments,
  spill files or processes must remove them even when it fails.
- Keep generated datasets, spill runs and benchmark output under `work/`, which git ignores.
- When the user says `explain`, start with a concrete input and trace the code to its output.
  Cover each new line, why it exists, the relevant Python and Linux concepts, and how to verify the result.
  Use earlier walkthroughs to connect the change to the whole project and revisit any requested code.
- Save each walkthrough under `explanations/NNN-topic.md`. Include the commit it explains
  and a short question the user can reason through. Preserve earlier explanations.
- When the entire user message is `perf` (ignoring surrounding whitespace), analyze the current Python code.
  Trace a representative input, show the actual bytecode from Python's `dis` module and connect it
  to the source lines. Record the Python implementation, version and code revision.
  Explain time and space costs, including allocations, system calls and I/O where relevant. Measure a
  representative workload and give the command, input size, repetitions and timing spread. Identify
  estimates explicitly. Save each analysis alongside the explanations, with its workload and bytecode listing.
- Update PROGRESS.md at each milestone with the work, verification and a résumé bullet supported by that evidence.
