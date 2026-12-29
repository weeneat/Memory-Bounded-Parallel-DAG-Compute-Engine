# Explanations

Each commit is mapped here to the text that explains it.

- **Commits that change code.** A commit that changes `dagrun/`, `bench/` or `tests/` has a walkthrough
  in this folder. It starts with a concrete input, traces the code to its output, covers every new line
  and how to verify it, and ends with a question to reason through.
- **Perf commits.** A perf commit that added benchmark code is explained alongside the code it measures.
- **Document-only commits.** A commit that changes only documents is explained by the PROGRESS.md entry
  with the same number. Perf records are in [`perf/`](../perf).

Read the walkthroughs in order: each builds on the ones before it, as the engine does.

| # | Commit | Subject | Explained in |
| --- | --- | --- | --- |
| 1 | `9c2ce8d` | Define the DAG engine design and learning workflow | PROGRESS entry 1 and DESIGN.md |
| 2 | `0a7c1e7` | Add a README and align the workflow with the full brief | PROGRESS entry 2 |
| 3 | `9661607` | Split input files into newline-aligned byte ranges | [001](001-input-splits.md) |
| 4 | `560ab66` | Add a benchmark harness with a seeded access log | [002](002-benchmark-harness.md) |
| 5 | `b628ba8` | Record host ceilings and the perf of input splits | `bench/splits.py`: [002](002-benchmark-harness.md); perf 000 and 001 |
| 6 | `3802b90` | Read ranges in blocks and split their lines in C | [003](003-block-reads.md) |
| 7 | `0e89f78` | Record the perf of block reads | PROGRESS entry 7; perf 002 |
| 8 | `2b9419b` | Frame pickled messages over stream sockets | [004](004-ipc-frames.md) |
| 9 | `5ce855e` | Benchmark message round trips between two cores | [005](005-round-trip-benchmarks.md) |
| 10 | `c5fc78b` | Record the perf of framed messages | [005](005-round-trip-benchmarks.md); perf 003 |
| 11 | `6946f85` | Receive frames into a reused buffer | [006](006-reused-receive-buffer.md) |
| 12 | `f2c97b8` | Record the perf of the reused receive buffer | [006](006-reused-receive-buffer.md); perf 004 |
| 13 | `7f4a4c7` | Fork workers that answer tasks over socket pairs | [007](007-forked-workers.md) |
| 14 | `fef1125` | Benchmark a forked worker's life against bare forks | [008](008-worker-benchmarks.md) |
| 15 | `deb057a` | Record the perf of forked workers | [008](008-worker-benchmarks.md); perf 005 |
| 16 | `736bf29` | Keep working after each commit | PROGRESS entry 16 |
| 17 | `9ffd0c2` | Run tasks on a pool of forked workers | [009](009-worker-pool.md) |
| 18 | `6535aaf` | Benchmark the pool on tiny and CPU-bound tasks | [010](010-pool-benchmarks.md) |
| 19 | `501e4d0` | Record the perf of the pool | PROGRESS entry 19; perf 006 |
| 20 | `81f70a9` | Re-measure the host and the earlier records on a quiet host | PROGRESS entry 20; perf 007 |
| 21 | `740f837` | Explain every commit | PROGRESS entry 21 |
| 22 | `6c2eefb` | Explain the input splits | PROGRESS entry 22 |
| 23 | `9b533da` | Explain the benchmark harness | PROGRESS entry 23 |
| 24 | `b6d3a9b` | Explain block reads | PROGRESS entry 24 |
| 25 | `c7e97e1` | Explain framed messages | PROGRESS entry 25 |
| 26 | `05803fd` | Explain the round-trip benchmarks | PROGRESS entry 26 |
| 27 | `992b0e5` | Explain the reused receive buffer | PROGRESS entry 27 |
| 28 | `6c7591d` | Explain forked workers | PROGRESS entry 28 |
| 29 | `b7ac409` | Explain the worker benchmarks | PROGRESS entry 29 |
| 30 | `91e8885` | Explain the pool | PROGRESS entry 30 |
| 31 | `aa143ca` | Explain the pool benchmarks | PROGRESS entry 31 |
| 32 | `c7cb421` | Count words in parallel | [011](011-word-count.md) |
| 33 | `5128e48` | Explain the word count | PROGRESS entry 33 |
| 34 | `27a97df` | Benchmark the word count on seeded Zipf text | [012](012-word-count-benchmark.md) |
| 35 | `8eec3cf` | Explain the word-count benchmark | PROGRESS entry 35 |
| 36 | `0480349` | Record the perf of the word count | `bench/wordcount.c`: [013](013-c-word-count.md); perf 008 |
| 37 | `e73149a` | Explain the C word count | PROGRESS entry 37 |
| 38 | `7abdb39` | Write records into /dev/shm blocks | [014](014-block-writer.md) |
| 39 | `3fdcebb` | Explain the block writer | PROGRESS entry 39 |
| 40 | `f59cbbe` | Benchmark the block writer | [015](015-writer-benchmark.md) |
| 41 | `b15017d` | Explain the writer benchmark | PROGRESS entry 41 |
| 42 | `ffb8b62` | Record the perf of the block writer | `bench/shm_write.c`: [016](016-c-block-writer.md); perf 009 |
| 43 | `4dd55e1` | Explain the C block writer | PROGRESS entry 43 |
| 44 | `a038f44` | Bind the block header's pack once | [017](017-bound-pack.md) |
| 45 | `d44abc5` | Record the perf of the faster write | PROGRESS entry 45; perf 010 |
| 46 | `8a91958` | Explain binding pack once | PROGRESS entry 46 |
| 47 | `0f3739a` | Read one block by mapping only its pages | [018](018-block-reader.md) |
| 48 | `ec46d2d` | Explain the block reader | PROGRESS entry 48 |
| 49 | `929d0ea` | Benchmark the block reader | [019](019-reader-benchmark.md) |
| 50 | `8d4de58` | Explain the reader benchmark | PROGRESS entry 50 |
| 51 | `4bee29e` | Record the perf of the block reader | `bench/shm_read.c`: [020](020-c-block-reader.md); perf 011 |
| 52 | `6ec61ce` | Explain the C block reader | PROGRESS entry 52 |
| 53 | `f8256be` | Cap each worker's address space | [021](021-worker-cap.md) |
| 54 | `3734f97` | Record the perf of the worker cap | PROGRESS entry 54; perf 012 |
| 55 | `aba09b9` | Explain the worker cap | PROGRESS entry 55 |
| 56 | `3100771` | Test that a capped reader leaves a segment it cannot map whole | [022](022-capped-reader.md) |
| 57 | `d6c5a78` | Explain the capped reader test | PROGRESS entry 57 |
| 58 | `45d8f24` | Find and delete each coordinator's segments by name | [023](023-segment-sweep.md) |
| 59 | `89dcdda` | Record the perf of the segment sweep | PROGRESS entry 59; perf 013 |
| 60 | `281fa7d` | Explain the segment sweep | PROGRESS entry 60 |
| 61 | `8411049` | Delete a coordinator's segments however it ends | [024](024-owned-cleanup.md) |
| 62 | `b03ccdc` | Record the perf of the coordinator's cleanup | PROGRESS entry 62; perf 014 |
| 63 | `632dcd6` | Explain the coordinator's cleanup | PROGRESS entry 63 |
| 64 | `724443f` | Time a transfer between two processes | [025](025-transfer-harness.md) |
| 65 | `413fbd8` | Explain the transfer harness | PROGRESS entry 65 |
| 66 | `94b6abb` | Send rows through a multiprocessing.Queue | [026](026-queue-method.md) |
| 67 | `98e942e` | Explain the queue method | PROGRESS entry 67 |
| 68 | `4526ece` | Send rows by descriptor, and run the transfer benchmark | [027](027-descriptor-method.md) |
| 69 | `eddb103` | Explain the descriptor method | PROGRESS entry 69 |
| 70 | `b7917bd` | Record the transfer benchmark | PROGRESS entry 70 |
| 71 | `ebd4160` | Retire the old block format's baselines | [028](028-retired-baselines.md) |
| 72 | `0c8d97b` | Explain the retired baselines | PROGRESS entry 72 |
| 73 | `594c24b` | Pack each block as one marshalled list | [029](029-marshal-blocks.md) |
| 74 | `c984609` | Record the marshalled blocks | PROGRESS entry 74 |
| 75 | `82db61c` | Explain the marshalled blocks | PROGRESS entry 75 |
| 76 | `b3f5872` | Cut a list of records into blocks | [030](030-cuts.md) |
| 77 | `1fa61b4` | Record the cuts | PROGRESS entry 77 |
| 78 | `814fc44` | Explain the cuts | PROGRESS entry 78 |
| 79 | `9ac3414` | Write whole lists of records | [031](031-whole-lists.md) |
| 80 | `9cd33fd` | Record the whole-list writer | PROGRESS entry 80 |
| 81 | `0ab7793` | Explain the whole-list writer | PROGRESS entry 81 |
| 82 | `03fffc3` | Reap the producer when the consumer fails | [032](032-reap-the-producer.md) |
| 83 | `61bbde0` | Explain the producer's reaping | PROGRESS entry 83 |
| 84 | `2d8b6a7` | Cut the queue's lists like the blocks | [033](033-queue-cuts.md) |
| 85 | `b947bfb` | Record milestone 2's transfer comparison | PROGRESS entry 85 |
| 86 | `b05b667` | Explain the queue's cuts | PROGRESS entry 86 |
| 87 | `5a07669` | Test the writer's short-write check | [034](034-short-write-test.md) |
| 88 | `2e4f3eb` | Explain the short-write test | PROGRESS entry 88 |
| 89 | `7fc65ac` | Write and read sorted runs | [035](035-runs.md) |
| 90 | `8e2b1f9` | Record the runs' speed | PROGRESS entry 90 |
| 91 | `327dd71` | Explain the runs | PROGRESS entry 91 |
| 92 | `85c2fda` | End each run with a zero length | [036](036-end-marker.md) |
| 93 | `241bd8d` | Record the end marker's cost | PROGRESS entry 93 |
| 94 | `1a85e28` | Explain the end marker | PROGRESS entry 94 |
| 95 | `d0982fb` | Hold records and spill them sorted | [037](037-spill-buffer.md) |
| 96 | `f820148` | Record the spill buffer's speed | PROGRESS entry 96 |
| 97 | `2ab70b9` | Explain the spill buffer | PROGRESS entry 97 |
| 98 | `17ce72a` | Merge runs and write lines | [038](038-merge.md) |
| 99 | `19b86ee` | Record the merge's speed | PROGRESS entry 99 |
| 100 | `d60887d` | Explain the merge | PROGRESS entry 100 |
| 101 | `ef75910` | Add the external sort's tasks | [039](039-sort-tasks.md) |
| 102 | `8a8c3b5` | Record the sort tasks' speed | PROGRESS entry 102 |
| 103 | `8f5f8f2` | Explain the sort's tasks | PROGRESS entry 103 |
| 104 | `2485125` | Run the external sort as a job | [040](040-sort-job.md) |
| 105 | `9ab2bd5` | Record the job's speed | PROGRESS entry 105 |
| 106 | `270ce08` | Explain the job | PROGRESS entry 106 |
| 107 | `1cf9f59` | Check the sort's budget against the worker cap | [041](041-budget-check.md) |
| 108 | `2a97e18` | Record the budget check's cost | PROGRESS entry 108 |
| 109 | `9ab04cf` | Explain the budget check | PROGRESS entry 109 |
| 110 | `f657291` | Benchmark milestone 3's sort against GNU sort | [042](042-sort-benchmark.md) |
| 111 | `9ad093d` | Record milestone 3's sort check | PROGRESS entry 111 |
| 112 | `7dbedf4` | Explain the sort benchmark | PROGRESS entry 112 |
| 113 | `8efbe2e` | Let runs hold pairs as well as bytes | [043](043-pair-runs.md) |
| 114 | `72ad2ba` | Record the cost of runs of pairs | PROGRESS entry 114 |
| 115 | `5664a8f` | Explain runs of pairs | PROGRESS entry 115 |
| 116 | `e812b46` | Fold partials by key on the map side | [044](044-combine-buffer.md) |
| 117 | `ec26c13` | Explain the combiner's fold | PROGRESS entry 117 |
| 118 | `24a2ede` | Charge each combiner entry against a budget | [045](045-combine-charge.md) |
| 119 | `c9d6d35` | Explain the combiner's charge | PROGRESS entry 119 |
| 120 | `f293509` | Fold the combiner's runs on the reduce side | [046](046-fold-runs.md) |
| 121 | `cc010d5` | Explain the reduce's fold | PROGRESS entry 121 |
| 122 | `c0b7bf9` | Share the sort job's scaffolding as run_job | [047](047-run-job.md) |
| 123 | `694473e` | Explain the job runner | PROGRESS entry 123 |
| 124 | `502819f` | Aggregate a field by key on forked workers | [048](048-aggregate-job.md) |
| 125 | `b3eaef8` | Explain the aggregate job | PROGRESS entry 125 |
| 126 | `4b9ff81` | Hold a map task's pairs without a combiner | [049](049-pair-buffer.md) |
| 127 | `d338eb4` | Explain the pair buffer | PROGRESS entry 127 |
| 128 | `f1c7d20` | Let the aggregate job run without its combiner | [050](050-combine-switch.md) |
| 129 | `66dd462` | Explain the combiner switch | PROGRESS entry 129 |
| 130 | `0d54236` | Measure folding and spilling partials | PROGRESS entry 130 |
| 131 | `dccd537` | Benchmark the aggregate job against awk, sort and uniq | [051](051-aggregate-benchmark.md) |
| 132 | `9dbfe1b` | Explain the aggregate benchmark | PROGRESS entry 132 |
| 133 | `7d9d539` | Measure the combiner's charge | PROGRESS entry 133 |
| 134 | `dcad2af` | Measure folding sorted runs | PROGRESS entry 134 |
| 135 | `21e0bb5` | Record milestone 3's combiner check | PROGRESS entry 135 |
| 136 | `94da6f4` | Measure the sort as a general job | PROGRESS entry 136 |
| 137 | `6bc4d14` | Measure the pair buffer | PROGRESS entry 137 |
| 138 | `4ba1003` | Order a plan's operators and reject cycles | [052](052-plan-order.md) |
| 139 | `afe47d3` | Measure ordering a plan | PROGRESS entry 139 |
| 140 | `5fea12d` | Explain ordering a plan | PROGRESS entry 140 |
| 141 | `6cb42ce` | Build pipelines lazily with Dataset | [053](053-dataset.md) |
| 142 | `59a6c34` | Measure the reference run | PROGRESS entry 142 |
| 143 | `71562c5` | Explain building pipelines lazily | PROGRESS entry 143 |
| 144 | `a9dbff9` | Group and reduce records by key | [054](054-group-reduce.md) |
| 145 | `43eb52b` | Measure grouping and reducing | PROGRESS entry 145 |
| 146 | `fa18585` | Explain grouping and reducing | PROGRESS entry 146 |
| 147 | `dcf37e3` | Join two Datasets by key | [055](055-join.md) |
| 148 | `9f56e14` | Measure the join | PROGRESS entry 148 |
| 149 | `ad88d51` | Explain the join | PROGRESS entry 149 |
| 150 | `6169beb` | Write a Dataset to a CSV file | [056](056-write.md) |
| 151 | `753a21f` | Measure writing | PROGRESS entry 151 |
| 152 | `f1c5d65` | Explain writing | PROGRESS entry 152 |
| 153 | `67f1483` | Cut a plan into stages | [057](057-stages.md) |
| 154 | `4cff895` | Measure cutting into stages | PROGRESS entry 154 |
| 155 | `c7cd790` | Explain cutting into stages | PROGRESS entry 155 |
| 156 | `1b020c9` | Print a plan's stages | [058](058-describe.md) |
| 157 | `ac8c50f` | Mark milestone 4 in progress | PROGRESS entry 157 |
| 158 | `cde4b94` | Measure printing a plan | PROGRESS entry 158 |
| 159 | `4db50dd` | Explain printing a plan | PROGRESS entry 159 |
| 160 | `1b83275` | Walk a narrow chain in linear time | [059](059-linear-walk.md) |
| 161 | `05f2ab3` | Measure the linear walk | PROGRESS entry 161 |
| 162 | `b5c5f81` | Explain the linear walk | PROGRESS entry 162 |
| 163 | `14827e2` | Fuse a stage's narrow operators | [060](060-fuse.md) |
| 164 | `0ff489d` | Measure a fused stage | PROGRESS entry 164 |
| 165 | `42bf02b` | Explain fusing | PROGRESS entry 165 |
| 166 | `ef5fda1` | Look _make up once per partition | [061](061-make-once.md) |
| 167 | `c513afb` | Measure looking _make up once | PROGRESS entry 167 |
| 168 | `2384d05` | Explain looking _make up once | PROGRESS entry 168 |
| 169 | `200ce94` | Place keys in hash partitions the same in every process | [062](062-place.md) |
| 170 | `db270d9` | Measure placing keys | PROGRESS entry 170 |
| 171 | `b8bf11f` | Explain placing keys | PROGRESS entry 171 |
| 172 | `4650f00` | Spill a stage's pairs by hash partition | [063](063-shuffle-buffer.md) |
| 173 | `f57eedd` | Measure the shuffle buffer | PROGRESS entry 173 |
| 174 | `a394a25` | Explain the shuffle buffer | PROGRESS entry 174 |
| 175 | `486940a` | Charge a shuffle buffer's pairs in batches | [064](064-batch-charge.md) |
| 176 | `2386a59` | Measure the batched charge | PROGRESS entry 176 |
| 177 | `339fb08` | Explain the batched charge | PROGRESS entry 177 |
| 178 | `e2814eb` | Sample a range shuffle's keys as runs spill | [065](065-range-sample.md) |
| 179 | `171c772` | Measure the range sample | PROGRESS entry 179 |
| 180 | `2d975b7` | Explain the range sample | PROGRESS entry 180 |
| 181 | `f13c352` | Group and join a hash shuffle's runs | [066](066-group-join.md) |
| 182 | `3a40516` | Measure grouping and joining | PROGRESS entry 182 |
| 183 | `9dd4fef` | Explain grouping and joining | PROGRESS entry 183 |
| 184 | `2930266` | Read a key range of a range shuffle's runs | [067](067-range-reader.md) |
| 185 | `690eb66` | Measure the range reader | PROGRESS entry 185 |
| 186 | `ec70eb7` | Explain the range reader | PROGRESS entry 186 |
| 187 | `7e9a4c1` | Run one task of a stage | [068](068-stage-task.md) |
| 188 | `bf7742e` | Measure the stage task | PROGRESS entry 188 |
| 189 | `3222957` | Explain the stage task | PROGRESS entry 189 |
| 190 | `46c8fd8` | Run a plan's stages in order in this process | [069](069-run-stages.md) |
| 191 | `76c247d` | Measure running the stages | PROGRESS entry 191 |
| 192 | `cc7eb8a` | Explain running the stages | PROGRESS entry 192 |
| 193 | `e8a59c0` | Run join and sort stages | [070](070-join-sort-stages.md) |
| 194 | `00da2a3` | Measure join and sort stages | PROGRESS entry 194 |
| 195 | `66e9caa` | Explain join and sort stages | [070](070-join-sort-stages.md); PROGRESS entry 195 |
| 196 | `4028ff7` | Run each stage's tasks on forked workers | [071](071-stages-on-workers.md) |
| 197 | `cd9986f` | Measure the stages on workers | PROGRESS entry 197 |
| 198 | `dbe8ffb` | Explain the stages on workers | PROGRESS entry 198 |
| 199 | `45b62f0` | Run collect and write on forked workers | [072](072-collect-and-write.md) |
| 200 | `b852f08` | Measure collect and write on workers | PROGRESS entry 200 |
| 201 | `8de5b34` | Explain collect and write on workers | PROGRESS entry 201 |
| 202 | `808454e` | Send a last stage's Rows from workers as tuples | [073](073-row-packing.md) |
| 203 | `11878fb` | Measure sending Rows as tuples | PROGRESS entry 203 |
| 204 | `be3516e` | Explain sending Rows as tuples | PROGRESS entry 204 |
| 205 | `fb65d11` | Keep one selector in the pool and let callers wait for answers | [074](074-pool-selector.md) |
| 206 | `28e1b88` | Measure one selector per pool | PROGRESS entry 206 |
| 207 | `3081bf4` | Explain one selector per pool | PROGRESS entry 207 |
| 208 | `107d069` | Reap and replace a dead worker and report its death | [075](075-worker-death.md) |
| 209 | `52445c7` | Measure what a worker's death costs | PROGRESS entry 209 |
| 210 | `a5ad55a` | Explain reaping and replacing a dead worker | PROGRESS entry 210 |
| 211 | `30035c3` | Schedule a plan's tasks across stages as their parents commit | [076](076-run-scheduler.md) |
| 212 | `2529d8c` | Measure scheduling across stages | PROGRESS entry 212 |
| 213 | `267f2a4` | Explain scheduling across stages | PROGRESS entry 213 |
| 214 | `fd34186` | Run pooled plans through Run and log each attempt | [077](077-stages-through-run.md) |
| 215 | `47072dc` | Measure run_stages through Run | PROGRESS entry 215 |
| 216 | `69eaea8` | Explain run_stages through Run | PROGRESS entry 216 |
| 217 | `5851cc9` | Check the reference DAG against forked Counters | [078](078-reference.md) |
| 218 | `d73a03d` | Measure and explain W5-01 | PROGRESS entry 218 |
| 219 | `e9cebe3` | Track committed inputs and schedule only demanded partitions | [079](079-dependencies.md) |
| 220 | `a7dc734` | Measure and explain W5-02 | PROGRESS entry 220 |
| 221 | `4545d9d` | Replay missing shuffle partitions on worker death | [080](080-recovery.md) |
| 222 | `c482cae` | Measure and explain W5-03 | PROGRESS entry 222 |
| 223 | `3ba65a8` | Race slow attempts against an idle worker | [081](081-backup.md) |
| 224 | `af659c5` | Measure and explain W5-04 | PROGRESS entry 224 |
| 225 | `20de6b8` | Fold associative sums before the hash shuffle | [082](082-partials.md) |
| 226 | `3aba74c` | Measure and explain W5-05 | PROGRESS entry 226 |
| 227 | `7519c6d` | Store a sorted partition in bounded mapped blocks | [083](083-shared-tail.md) |
| 228 | `8430780` | Measure and explain W5-06 | PROGRESS entry 228 |
| 229 | `d5a01e5` | Route pooled shuffle tails through shared memory | [084](084-pooled-shm.md) |
| 230 | `4fc5f75` | Measure and explain W5-07 | PROGRESS entry 230 |
| 231 | `1009e96` | Stream terminal CSV partitions and publish in order | [085](085-parts.md) |
| 232 | `a397dac` | Measure and explain W5-08 | PROGRESS entry 232 |
| 233 | `0e67199` | Interrupt two active workers during the reference job | [086](086-two-kills.md) |
| 234 | `f0b1a61` | Measure and explain W5-09 | PROGRESS entry 234 |
| 235 | `f751523` | Report attempt output and worker memory counters | [087](087-metrics.md) |
| 236 | `df7baff` | Measure and explain W6-01 | PROGRESS entry 236 |
| 237 | `270135e` | Render every attempt on a shared SVG clock | [088](088-timeline.md) |
| 238 | `9be80d4` | Measure and explain W6-02 | PROGRESS entry 238 |
| 239 | `cf99e27` | Verify scaling and fault logs against sorted CSV | [089](089-scaling.md) |
| 240 | `95d1969` | Measure and explain W6-03 | PROGRESS entry 240 |
| 241 | `b7acfa2` | Verify exact transfer sizes and portable sort digests | [090](090-payload.md) |
| 242 | `04b1b83` | Measure and explain W6-04 | PROGRESS entry 242 |
| 243 | `4ee01bb` | Run all acceptance workloads with one command | [091](091-suite.md) |
| 244 | `9c573f4` | Measure and explain W6-05 | PROGRESS entry 244 |
| 245 | `5712f52` | Seek directly to relevant range-shuffle blocks | [092](092-range-seek.md) |
| 246 | `4eb827f` | Measure and explain W6-06 | PROGRESS entry 246 |
| 247 | `9a719b5` | Keep a healthy sibling after a failed speculative attempt | [093](093-peer-failure.md) |
| 248 | `972e17b` | Measure and explain W6-07 | PROGRESS entry 248 |
| 249 | `e103c31` | Test crash limits and verify only winning files survive | [094](094-failure-checks.md) |
| 250 | `314354c` | Measure and explain W6-08 | PROGRESS entry 250 |
| 251 | `e97fc5c` | Audit each worker limit and count every replay | [095](095-replay-audit.md) |
| 252 | `4fa79b0` | Measure and explain W6-09 | PROGRESS entry 252 |
| 253 | `8862b2d` | Document the runnable DAG and its resource boundaries | PROGRESS entry 253 |
| 254 | `6a87b9f` | Connect six invariants to their failure checks | PROGRESS entry 254 |
| 255 | `76b9915` | Verify the completed 2 GiB roadmap | PROGRESS entry 255 |
| 256 | `57c0455` | Publish the measured results and recovery trace | PROGRESS entry 256 |
| 257 | `0e50a47` | Trace the path from word count to stage scheduling | PROGRESS entry 257 |
| 258 | `6456145` | Explain retry semantics and remaining limits | PROGRESS entry 258 |
| 259 | this commit | Index all commits in the retrospective | PROGRESS entry 259 |
