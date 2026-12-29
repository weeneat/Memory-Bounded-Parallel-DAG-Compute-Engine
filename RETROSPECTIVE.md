# Building dagrun on one Linux host

## What changed as the engine grew

Numbers below refer to the [commit ledger](PROGRESS.md#commits). The [walkthrough index](explanations/README.md)
links changes to worked examples. Historical timings describe those revisions on the development laptop.

### 1. Getting the same words on four processes (1–37)

If a split lands in the middle of `orders`, two workers might count `ord` and `ers`. Moving each
boundary forward to a line start once gave every task a precise byte interval to read again. Counting
lines first would require a second pass. Reading blocks kept the interpreter out of the inner loop (3–7).
Forked workers inherited handlers, including lambdas that standard pickle cannot send (13).
A readable socket may hold just one byte of a length header. The selector loop saved partial frames
and served other workers. Limiting each worker to one request prevented a deadlock where both ends
filled their send buffers and neither could read (8–19).

The first performance comparisons also measured six CPUs' worth of background work. Repeating the
experiments on a quiet machine changed the measured cost of a C round trip from 10.0 to 3.88 µs.
The speedup from reusing the receive buffer held up ([record 007](perf/007-quiet-host.md)).

### 2. Giving data a lifetime outside a worker (38–88)

A reader capped at 128 MiB can use a 64 KiB window into a 256 MiB file. A whole-file mapping fails.
Hard and soft `RLIMIT_AS` limits cover these mappings too, where a data limit left a hole (47–57).
The writer used exclusive creation. The coordinator traced segments by PID because it might die
between creating a segment and adding it to a cleanup list. A later sweep handles SIGKILL, while
a reused PID can delay reclamation (58–63).

Early descriptor transfers lost to a queue. Marshalling lists in C and predicting the next block's
row count removed per-row Python work. Equal batch sizes made the comparison fair (64–88).
A [socket stream](perf/019-transfer-comparison.md) still won for two live peers. File-backed blocks
can serve multiple readers later. Decoding them still allocates Python objects.

### 3. Sorting and reducing beyond a worker’s memory limit (89–137)

Fixed charges for Python objects made spill points repeatable across attempts. Sampling live RSS
would move them with allocator history. Independent zlib blocks allowed streaming reads on Python
3.10. A zero length terminates a run because EOF alone also describes a file truncated between
blocks (89–97). For the byte sort, sampling with `pread` avoided a full scan before partitioning.
Workers merged ranges into separate files whose final sizes were unknown at dispatch. The coordinator
concatenated them with `sendfile` in range order (98–112).
The aggregate job combined repeated keys before spilling. With 300 paths in the 2 GiB log,
this cut 576 runs to 16 ([record 032](perf/032-milestone-3-aggregate.md)). An unbounded dictionary
would lose the memory guarantee on distinct keys. Merging by key alone preserved the order of partials
for repeatable floating-point sums with the same input splits and budgets (113–137).

### 4. Turning operators into a plan (138–204)

The local interpreter made a small, independent oracle. A topological sort reported cycles before
execution. Grouping, joining and sorting cut the graph into stages. Narrow operators shared a pass,
and appending nodes then reversing once removed the quadratic cost of inserting at the front (138–168).
CRC32 made key placement repeatable between interpreters. Merge joins read groups in key order
without indexing a whole input. Sampling every 256th sorted key avoided a random draw per row.
Equal bounds could give empty partitions, but kept a tie together. The first reader merged from
the start of each run for every range, doing [2.50 times the work](perf/050-range-reader.md) for
four balanced ranges (169–195). Packing homogeneous rows as columns and tuples removed a Python call
per row on each side of the socket while preserving field names on collection (196–204).

### 5. Separating worker lifetime from task lifetime (205–216)

The pool watched one selector across dispatches. EOF showed worker death, but a worker killed with
unread requests could also cause a connection reset. Handling both made a second descriptor per
worker unnecessary. Reaping and replacing the process restored capacity (205–210). Only the scheduler
knew which results still mattered. It derived readiness from committed parents and running tasks
instead of repairing queues after a loss. Numbering attempts separately from partitions gave retries
distinct output names and kept timing and ownership visible to the coordinator (211–216).

### What a retry has to prove (217–234)

A worker dies while reading partition 4. It also produced partition 2. Another worker might still
be reading 2. The coordinator must satisfy two different requirements at once (219–222).

1. Hide 2 from new readers. Rebuild it only when a waiting consumer needs it.
2. Leave 2's files reachable until readers of the old attempt finish. Unlinking immediately works
   for a descriptor that's already open, but a generator can defer the open until the next pull.

A snapshot of parent **attempts** solves the second problem. Walking from the unfinished sink
toward its inputs solves the first. A forward scan over missing slots alone can reprocess an entire
stage after its results have already been consumed. An independent byte parser (217–218) establishes
the expected result without using the DAG's grouping or sorting code.

The scheduler puts a deadline on epoll when an idle worker could race a slow peer. Waiting solely for
the next reply could leave the only straggler running forever. Fresh prefixes keep attempts apart.
Killing the loser interrupts a blocking call and preserves previous acknowledged outputs (223–224).
A failure of the coordinator itself still requires a fresh job.

Only combine before the shuffle if every consumer permits it. A raw join sharing that producer would
drop duplicate rows otherwise. A distinct SUM marker lets callers request strict operator.add ordering
separately (225–226). Fixed shared-memory slots simplify retries and avoid shared mutable counters.
They can strand space after a tiny early attempt. Page-aligned descriptors and a disk fallback bound
the cost of keeping outputs for later readers (227–230). CSV parts avoid materializing the complete
result and a final rename hides incomplete output (231–232). Seeded kills target active tasks and
an owner of a completed map, exercising two forms of loss in one run (233–234).

### What made the evidence trustworthy (235 onward)

- Measure inside the worker. The coordinator cannot infer resident peaks from a configured virtual
  memory limit. A killed worker cannot supply final counters. Show that gap explicitly in the SVG.
  One clock and separate attempt rows make overlap visible (235–238).
- Change affinity while holding splits fixed. Save each run separately, use equal IPC payload sizes
  and compare sorted bytes. Fresh interpreters isolate forked workers from earlier allocations.
  The first full run overlapped test traffic, so keep it as a functional check (239–244).
- Place the range index after the terminator. Older sequential readers still stop there. Last keys
  and left bisection keep equal keys that span multiple blocks. An initial edit also wrote a trailer
  in the plain line writer. Four tests caught that error before commit (245–246).
- A backup exception once aborted a healthy original. Keep that original alive, suppress more
  backups, and cancel every remaining peer on a terminal exception. Tests cover both branches,
  the retry limit and a partial file left by a loser. Checking the multiplicity of repeated tasks
  catches extra work that a set of partition names hides (247–252).

## What to watch next

1. Measure skew using a single dominant key and many tiny runs. Stream reductions where possible
   and bound merge fan-in with intermediate runs. A join can still require a very large cross product.
2. Track tmpfs occupancy and disk free space across coordinators. The current allowance is per job.
   Add cross-job admission control before promising a machine-wide reservation.
3. Inspect the timeline for slow peers and heavy retries. A lone task with no completed peer has no
   median. A watchdog needs explicit cancellation semantics for functions with side effects.
4. Separate process-crash recovery from durable restart. A manifest, input versioning and fsync
   boundaries would be needed before testing power loss. A coordinator SIGKILL can leave disk spills.
5. Keep the trust boundary local. Workers inherit Python code and the engine decodes pickle and
   marshal. It provides a memory limit for cooperative jobs, no isolation from hostile code.

The measured boundary for this release is [079](perf/079-acceptance.md).
Entries 253–256 connect the runnable example and invariants to those results.
The retrospective draws on each numbered decision and its alternatives in
[PROGRESS.md](PROGRESS.md#commits), including cases where tests or new
measurements changed the initial plan.

## Every commit in order

Read left to right, then down. Each number matches a subject and its
walkthrough or decision in the [explanation index](explanations/README.md).
Entries 257–259 assemble this retrospective. The last entry denotes the
commit containing this table. Reproduce with `git log --reverse --oneline`.

| First | Second | Third | Fourth |
| --- | --- | --- | --- |
| 1. `9c2ce8d` | 2. `0a7c1e7` | 3. `9661607` | 4. `560ab66` |
| 5. `b628ba8` | 6. `3802b90` | 7. `0e89f78` | 8. `2b9419b` |
| 9. `5ce855e` | 10. `c5fc78b` | 11. `6946f85` | 12. `f2c97b8` |
| 13. `7f4a4c7` | 14. `fef1125` | 15. `deb057a` | 16. `736bf29` |
| 17. `9ffd0c2` | 18. `6535aaf` | 19. `501e4d0` | 20. `81f70a9` |
| 21. `740f837` | 22. `6c2eefb` | 23. `9b533da` | 24. `b6d3a9b` |
| 25. `c7e97e1` | 26. `05803fd` | 27. `992b0e5` | 28. `6c7591d` |
| 29. `b7ac409` | 30. `91e8885` | 31. `aa143ca` | 32. `c7cb421` |
| 33. `5128e48` | 34. `27a97df` | 35. `8eec3cf` | 36. `0480349` |
| 37. `e73149a` | 38. `7abdb39` | 39. `3fdcebb` | 40. `f59cbbe` |
| 41. `b15017d` | 42. `ffb8b62` | 43. `4dd55e1` | 44. `a038f44` |
| 45. `d44abc5` | 46. `8a91958` | 47. `0f3739a` | 48. `ec46d2d` |
| 49. `929d0ea` | 50. `8d4de58` | 51. `4bee29e` | 52. `6ec61ce` |
| 53. `f8256be` | 54. `3734f97` | 55. `aba09b9` | 56. `3100771` |
| 57. `d6c5a78` | 58. `45d8f24` | 59. `89dcdda` | 60. `281fa7d` |
| 61. `8411049` | 62. `b03ccdc` | 63. `632dcd6` | 64. `724443f` |
| 65. `413fbd8` | 66. `94b6abb` | 67. `98e942e` | 68. `4526ece` |
| 69. `eddb103` | 70. `b7917bd` | 71. `ebd4160` | 72. `0c8d97b` |
| 73. `594c24b` | 74. `c984609` | 75. `82db61c` | 76. `b3f5872` |
| 77. `1fa61b4` | 78. `814fc44` | 79. `9ac3414` | 80. `9cd33fd` |
| 81. `0ab7793` | 82. `03fffc3` | 83. `61bbde0` | 84. `2d8b6a7` |
| 85. `b947bfb` | 86. `b05b667` | 87. `5a07669` | 88. `2e4f3eb` |
| 89. `7fc65ac` | 90. `8e2b1f9` | 91. `327dd71` | 92. `85c2fda` |
| 93. `241bd8d` | 94. `1a85e28` | 95. `d0982fb` | 96. `f820148` |
| 97. `2ab70b9` | 98. `17ce72a` | 99. `19b86ee` | 100. `d60887d` |
| 101. `ef75910` | 102. `8a8c3b5` | 103. `8f5f8f2` | 104. `2485125` |
| 105. `9ab2bd5` | 106. `270ce08` | 107. `1cf9f59` | 108. `2a97e18` |
| 109. `9ab04cf` | 110. `f657291` | 111. `9ad093d` | 112. `7dbedf4` |
| 113. `8efbe2e` | 114. `72ad2ba` | 115. `5664a8f` | 116. `e812b46` |
| 117. `ec26c13` | 118. `24a2ede` | 119. `c9d6d35` | 120. `f293509` |
| 121. `cc010d5` | 122. `c0b7bf9` | 123. `694473e` | 124. `502819f` |
| 125. `b3eaef8` | 126. `4b9ff81` | 127. `d338eb4` | 128. `f1c7d20` |
| 129. `66dd462` | 130. `0d54236` | 131. `dccd537` | 132. `9dbfe1b` |
| 133. `7d9d539` | 134. `dcad2af` | 135. `21e0bb5` | 136. `94da6f4` |
| 137. `6bc4d14` | 138. `4ba1003` | 139. `afe47d3` | 140. `5fea12d` |
| 141. `6cb42ce` | 142. `59a6c34` | 143. `71562c5` | 144. `a9dbff9` |
| 145. `43eb52b` | 146. `fa18585` | 147. `dcf37e3` | 148. `9f56e14` |
| 149. `ad88d51` | 150. `6169beb` | 151. `753a21f` | 152. `f1c5d65` |
| 153. `67f1483` | 154. `4cff895` | 155. `c7cd790` | 156. `1b020c9` |
| 157. `ac8c50f` | 158. `cde4b94` | 159. `4db50dd` | 160. `1b83275` |
| 161. `05f2ab3` | 162. `b5c5f81` | 163. `14827e2` | 164. `0ff489d` |
| 165. `42bf02b` | 166. `ef5fda1` | 167. `c513afb` | 168. `2384d05` |
| 169. `200ce94` | 170. `db270d9` | 171. `b8bf11f` | 172. `4650f00` |
| 173. `f57eedd` | 174. `a394a25` | 175. `486940a` | 176. `2386a59` |
| 177. `339fb08` | 178. `e2814eb` | 179. `171c772` | 180. `2d975b7` |
| 181. `f13c352` | 182. `3a40516` | 183. `9dd4fef` | 184. `2930266` |
| 185. `690eb66` | 186. `ec70eb7` | 187. `7e9a4c1` | 188. `bf7742e` |
| 189. `3222957` | 190. `46c8fd8` | 191. `76c247d` | 192. `cc7eb8a` |
| 193. `e8a59c0` | 194. `00da2a3` | 195. `66e9caa` | 196. `4028ff7` |
| 197. `cd9986f` | 198. `dbe8ffb` | 199. `45b62f0` | 200. `b852f08` |
| 201. `8de5b34` | 202. `808454e` | 203. `11878fb` | 204. `be3516e` |
| 205. `fb65d11` | 206. `28e1b88` | 207. `3081bf4` | 208. `107d069` |
| 209. `52445c7` | 210. `a5ad55a` | 211. `30035c3` | 212. `2529d8c` |
| 213. `267f2a4` | 214. `fd34186` | 215. `47072dc` | 216. `69eaea8` |
| 217. `5851cc9` | 218. `d73a03d` | 219. `e9cebe3` | 220. `a7dc734` |
| 221. `4545d9d` | 222. `c482cae` | 223. `3ba65a8` | 224. `af659c5` |
| 225. `20de6b8` | 226. `3aba74c` | 227. `7519c6d` | 228. `8430780` |
| 229. `d5a01e5` | 230. `4fc5f75` | 231. `1009e96` | 232. `a397dac` |
| 233. `0e67199` | 234. `f0b1a61` | 235. `f751523` | 236. `df7baff` |
| 237. `270135e` | 238. `9be80d4` | 239. `cf99e27` | 240. `95d1969` |
| 241. `b7acfa2` | 242. `04b1b83` | 243. `4ee01bb` | 244. `9c573f4` |
| 245. `5712f52` | 246. `4eb827f` | 247. `9a719b5` | 248. `972e17b` |
| 249. `e103c31` | 250. `314354c` | 251. `e97fc5c` | 252. `4fa79b0` |
| 253. `8862b2d` | 254. `6a87b9f` | 255. `76b9915` | 256. `57c0455` |
| 257. `0e50a47` | 258. `6456145` | 259. This index |  |
