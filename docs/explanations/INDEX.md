# A DAG engine, one commit at a time

All 259 commits reachable from `743446afc47668da975cecbdb89aaa8c9e5bd565`, in reverse topological log order from the root. The history is linear. Each chapter uses the parent and child at that point in the history.

**259 of 259 chapters complete.** No unfinished revision. The working tree had no staged, unstaged or untracked implementation changes at the start. The guide is separate from the pinned history.

Start with [the design](001-9c2ce8dcc7c5.md), then try [the first byte split](003-966160714763.md). For the full execution path and its limits, read [the synthesis](SYNTHESIS.md).

## Short reading paths

| Question | Chapters to read in order |
| --- | --- |
| How does one row reach the right worker? | [003](003-966160714763.md) · [006](006-3802b9009a2d.md) · [008](008-2b9419b15f2d.md) · [013](013-7f4a4c79f73e.md) · [017](017-9ffd0c22ee06.md) · [032](032-c7cb421945b0.md) |
| What costs memory even when a worker is idle? | [038](038-7abdb39eb687.md) · [047](047-0f3739aef985.md) · [053](053-f8256be7aae0.md) · [056](056-310077195a5e.md) · [107](107-1cf9f5969818.md) |
| When do shared blocks beat a queue? | [070](070-b7917bda3e85.md) · [073](073-594c24b31035.md) · [079](079-9ac34142a44e.md) · [085](085-b947bfbc01bc.md) · [241](241-b7acfa2cfe08.md) · [242](242-04b1b83232f5.md) |
| How do we sort more data than a worker can hold? | [089](089-7fc65ac1cd68.md) · [092](092-85c2fdaabbed.md) · [095](095-d0982fbc1c55.md) · [098](098-17ce72acb50d.md) · [104](104-2485125bf723.md) · [111](111-9ad093df018b.md) |
| When is local aggregation safe? | [116](116-e812b464515b.md) · [120](120-f293509ce80f.md) · [128](128-f1c7d2092a14.md) · [135](135-21e0bb58bafa.md) · [225](225-20de6b8dcff6.md) |
| How does a lazy graph become runnable tasks? | [138](138-4ba1003a4ddf.md) · [141](141-6cb42ce21b54.md) · [153](153-67f148382c47.md) · [163](163-14827e2496e0.md) · [187](187-7e9a4c18d3e8.md) · [196](196-4028ff7dfb80.md) · [214](214-fd34186602a4.md) |
| Why can one lost worker force two maps to run again? | [208](208-107d06902476.md) · [219](219-e9cebe36eb08.md) · [221](221-4545d9d19b38.md) · [223](223-3ba65a8f3c8b.md) · [247](247-9a719b507bb6.md) · [251](251-e97fc5c141b3.md) · [256](256-57c04559d6c8.md) |
| Which performance claims survived the full run? | [243](243-4ee01bb7b5be.md) · [254](254-6a87b9faad1f.md) · [255](255-76b9915edcc2.md) · [256](256-57c04559d6c8.md) · [End-to-end synthesis](SYNTHESIS.md) |

## How to use the evidence

Predict the result of the first example before continuing. The final question changes one assumption. Follow the file list for the exact changed lines. Child lines refer to the chapter revision. Parent lines identify replaced or removed lines. Function spans give context around the edit.

I checked the numbered excerpts with read-only Git commands. Indentation and line numbers are preserved, with whitespace between them normalized. Test counts, seeded failures, timings and host observations come from the historical records. These chapters do not rerun past binaries. Measurements describe the stated machine and inputs. Interpretive examples and proposed boundary checks are reasoning exercises.

The [original 95 walkthroughs](../../explanations/README.md) provide additional line-by-line traces. Their numbering follows teaching topics. This series instead uses one chapter for each Git object, including the changes that added those manuals. Links outside this guide open files at the current checkout, which can include later corrections. Use each chapter’s Git command to see the exact snapshot.

## From the brief to a worker pool

- [001 · Define the DAG engine design and learning workflow](001-9c2ce8dcc7c5.md) — `9c2ce8dcc7c5ad01973efa070cd95ecffa2c6107`
- [002 · Add a README and align the workflow with the full brief](002-0a7c1e73bf94.md) — `0a7c1e73bf94718d93ebe1f24aaa332273556502`
- [003 · Split input files into newline-aligned byte ranges](003-966160714763.md) — `966160714763ed965814395aaa2e78f8d9d894d6`
- [004 · Add a benchmark harness with a seeded access log](004-560ab66f13e9.md) — `560ab66f13e98484d89cc84c39a9b2c30cce77d6`
- [005 · Record host ceilings and the perf of input splits](005-b628ba89a0d3.md) — `b628ba89a0d3bbf116d2e6ff2d43505612fef818`
- [006 · Read ranges in blocks and split their lines in C](006-3802b9009a2d.md) — `3802b9009a2df365acc4e49db698f20d7f059413`
- [007 · Record the perf of block reads](007-0e89f7828bdc.md) — `0e89f7828bdc738bdf1da23a50f4a31df9b5254c`
- [008 · Frame pickled messages over stream sockets](008-2b9419b15f2d.md) — `2b9419b15f2d3c66bf8ae7e60fd9933648dece27`
- [009 · Benchmark message round trips between two cores](009-5ce855e918c0.md) — `5ce855e918c0dec59dd6d7847e7fab16af49fc83`
- [010 · Record the perf of framed messages](010-c5fc78b721be.md) — `c5fc78b721bee1950cc12ed4fbc5e95bb5e5eaa4`
- [011 · Receive frames into a reused buffer](011-6946f857da37.md) — `6946f857da37b4a35e7fb6afc1c7276dd69cccce`
- [012 · Record the perf of the reused receive buffer](012-f2c97b86106d.md) — `f2c97b86106d955d9139551411c9c850c0cffedd`
- [013 · Fork workers that answer tasks over socket pairs](013-7f4a4c79f73e.md) — `7f4a4c79f73e8d19176cfe53faa35d2dab78490d`
- [014 · Benchmark a forked worker's life against bare forks](014-fef11251c104.md) — `fef11251c1043f38bff3e949e53a4ff2664d9a75`
- [015 · Record the perf of forked workers](015-deb057a3d805.md) — `deb057a3d8054799db41b4c5ea3c57d8be986ef5`
- [016 · Keep working after each commit](016-736bf2942b72.md) — `736bf2942b7217334c17f464c0bb889a0037a438`
- [017 · Run tasks on a pool of forked workers](017-9ffd0c22ee06.md) — `9ffd0c22ee0609edd320ddf278e5bd14c39e5a98`
- [018 · Benchmark the pool on tiny and CPU-bound tasks](018-6535aafb098b.md) — `6535aafb098b5f20dfc3572ff085b831d914bcb9`
- [019 · Record the perf of the pool](019-501e4d097a0c.md) — `501e4d097a0caba94f9412cdd046404a17293776`
- [020 · Re-measure the host and the earlier records on a quiet host](020-81f70a9e2920.md) — `81f70a9e292068c17c8fc8c406b7cdd890a99e2b`
- [021 · Explain every commit](021-740f83772fb9.md) — `740f83772fb973cab41ff52512151a6110c93b3a`

## Reconstructing early decisions and counting words

- [022 · Explain the input splits](022-6c2eefbee7a8.md) — `6c2eefbee7a8d0353fbdeede91933f5793d0e4c7`
- [023 · Explain the benchmark harness](023-9b533da70ab3.md) — `9b533da70ab38279470591c7c72df7f80cd84955`
- [024 · Explain block reads](024-b6d3a9ba7875.md) — `b6d3a9ba7875e87f1a0ad0d30ddc2646907b0678`
- [025 · Explain framed messages](025-c7e97e1764c7.md) — `c7e97e1764c7e1ad5cd81c879b89e961b299755e`
- [026 · Explain the round-trip benchmarks](026-05803fd1ce25.md) — `05803fd1ce257f19acd9ce7da8f35a48312143bd`
- [027 · Explain the reused receive buffer](027-992b0e544975.md) — `992b0e544975f999af550bb1ad43143bd0d13e99`
- [028 · Explain forked workers](028-6c7591d921f8.md) — `6c7591d921f8f9763f52b28c242cdc07c4f439b6`
- [029 · Explain the worker benchmarks](029-b7ac409256a8.md) — `b7ac409256a8ff9b09cae830d1e921623c9ae300`
- [030 · Explain the pool](030-91e88852925a.md) — `91e88852925a08c298acc7b4bf536c66c6988a09`
- [031 · Explain the pool benchmarks](031-aa143caee1da.md) — `aa143caee1da01646b6909723b55f14811939e64`
- [032 · Count words in parallel](032-c7cb421945b0.md) — `c7cb421945b041616c163ef9b0bf29b94106d6df`
- [033 · Explain the word count](033-5128e48161e6.md) — `5128e48161e6b4266c4f404c82c95cae9544a7d6`
- [034 · Benchmark the word count on seeded Zipf text](034-27a97df73689.md) — `27a97df73689876714ba62c853b508a586816ed8`
- [035 · Explain the word-count benchmark](035-8eec3cfe7615.md) — `8eec3cfe761539f10db914848322dbbcda0f3fa6`
- [036 · Record the perf of the word count](036-048034948ce1.md) — `048034948ce1426908602857b897262a4d05080d`
- [037 · Explain the C word count](037-e73149adb8b9.md) — `e73149adb8b90f874cd19d2de636e1c9909415b0`

## Shared memory, process limits and transfer costs

- [038 · Write records into /dev/shm blocks](038-7abdb39eb687.md) — `7abdb39eb6872dacd1da8f3f9d3782879dd7b954`
- [039 · Explain the block writer](039-3fdcebbd8bd2.md) — `3fdcebbd8bd2870bd0aab5a350d770c938c14ab2`
- [040 · Benchmark the block writer](040-f59cbbe09319.md) — `f59cbbe093199b2a9e495283f51334dc1ad89eb9`
- [041 · Explain the writer benchmark](041-b15017d73685.md) — `b15017d736856d37b2e1e3b7554a6e5c8d4fffe8`
- [042 · Record the perf of the block writer](042-ffb8b628a798.md) — `ffb8b628a798c62c7cb503478f89ad5a2784ef62`
- [043 · Explain the C block writer](043-4dd55e1d55b7.md) — `4dd55e1d55b79f2468c617c574063a8656d602e1`
- [044 · Bind the block header's pack once](044-a038f449fcc2.md) — `a038f449fcc2484e4d9b4a97d1f8a715282dfc9e`
- [045 · Record the perf of the faster write](045-d44abc5ed4d5.md) — `d44abc5ed4d54af447a0e5c7fadd95135ec95860`
- [046 · Explain binding pack once](046-8a91958df494.md) — `8a91958df494933cd8561b8a9662d92b1c14945f`
- [047 · Read one block by mapping only its pages](047-0f3739aef985.md) — `0f3739aef985d89996e4f273e1aa729212dcb424`
- [048 · Explain the block reader](048-ec46d2d0c272.md) — `ec46d2d0c2722eec1be00620977c127b12bc12c1`
- [049 · Benchmark the block reader](049-929d0ea31ff9.md) — `929d0ea31ff9168f43c09caaa4992c180ec290af`
- [050 · Explain the reader benchmark](050-8d4de58aac7f.md) — `8d4de58aac7fcd359f871bc3d48fc1c40283ceba`
- [051 · Record the perf of the block reader](051-4bee29e5eb95.md) — `4bee29e5eb95edd304277f0ac5be2b16f21f280d`
- [052 · Explain the C block reader](052-6ec61ceeea06.md) — `6ec61ceeea06eb74c4ae1b1a9fcee042495ebe80`
- [053 · Cap each worker's address space](053-f8256be7aae0.md) — `f8256be7aae07a514895dc69e8dd01a04e4373f9`
- [054 · Record the perf of the worker cap](054-3734f97aaffc.md) — `3734f97aaffc302228afa3953d04b65be719cc2c`
- [055 · Explain the worker cap](055-aba09b98876e.md) — `aba09b98876ec4fc09d96da07cd2970af767821d`
- [056 · Test that a capped reader leaves a segment it cannot map whole](056-310077195a5e.md) — `310077195a5e701b06509ec88e5256e0898d4bf4`
- [057 · Explain the capped reader test](057-d6c5a781f406.md) — `d6c5a781f4069e358999235e28af8d625b576d0e`
- [058 · Find and delete each coordinator's segments by name](058-45d8f2433415.md) — `45d8f24334157050c93cb49c4d6e0d0478272f12`
- [059 · Record the perf of the segment sweep](059-89dcddafe661.md) — `89dcddafe661b60e705911e87e594a1ad75d89c8`
- [060 · Explain the segment sweep](060-281fa7d8c400.md) — `281fa7d8c40055bc4ad2f1731b0c24b872dc1570`
- [061 · Delete a coordinator's segments however it ends](061-8411049c2a5e.md) — `8411049c2a5e218c01fc6e6eaa93bd0aaed1e3ce`
- [062 · Record the perf of the coordinator's cleanup](062-b03ccdc0db7e.md) — `b03ccdc0db7e7679bda63a3ce3a6f0d98612b698`
- [063 · Explain the coordinator's cleanup](063-632dcd62a66b.md) — `632dcd62a66b5996c771a5ab542679e493280d65`
- [064 · Time a transfer between two processes](064-724443ffc310.md) — `724443ffc3107e73b1aaf2361ff65ae2b8404736`
- [065 · Explain the transfer harness](065-413fbd8d1d64.md) — `413fbd8d1d64447386befec05f0aefb36f7ec564`
- [066 · Send rows through a multiprocessing.Queue](066-94b6abbe6036.md) — `94b6abbe6036cfb75d45a9f4a05f944fa4d64f86`
- [067 · Explain the queue method](067-98e942e5f889.md) — `98e942e5f889146b09c9b9a8ec598c2fd57e3916`
- [068 · Send rows by descriptor, and run the transfer benchmark](068-4526ecec3762.md) — `4526ecec37626bffd8e0f8878d9e070bc1bb3ea8`
- [069 · Explain the descriptor method](069-eddb103f2059.md) — `eddb103f2059cc3f9e027b7a973266ad2882f4b5`
- [070 · Record the transfer benchmark](070-b7917bda3e85.md) — `b7917bda3e85c855fbf83e7f82438335876a7d3d`
- [071 · Retire the old block format's baselines](071-ebd416000069.md) — `ebd416000069962d153b6b240a1cf584cbe07909`
- [072 · Explain the retired baselines](072-0c8d97bf0f55.md) — `0c8d97bf0f55f27544aa6290a29e234284c61842`
- [073 · Pack each block as one marshalled list](073-594c24b31035.md) — `594c24b31035027a85661f5e9e007c211de19875`
- [074 · Record the marshalled blocks](074-c984609060f3.md) — `c984609060f31457113f02d446d2beaa9635358e`
- [075 · Explain the marshalled blocks](075-82db61c9fcd4.md) — `82db61c9fcd42abe796c36afff5a758de441d326`
- [076 · Cut a list of records into blocks](076-b3f5872f03e9.md) — `b3f5872f03e99430f774ee92804a7315feedb256`
- [077 · Record the cuts](077-1fa61b4c366b.md) — `1fa61b4c366b721aebf3cfb74b0b2c3b488125af`
- [078 · Explain the cuts](078-814fc44c2533.md) — `814fc44c25339abea449372a06ca88bbf3e4aa00`
- [079 · Write whole lists of records](079-9ac34142a44e.md) — `9ac34142a44e3a6923b9c0996208791fe25e0f5d`
- [080 · Record the whole-list writer](080-9cd33fdff0fa.md) — `9cd33fdff0fa359f7606883dbe1a4ff563918a85`
- [081 · Explain the whole-list writer](081-0ab7793c4da0.md) — `0ab7793c4da070d4d47237efcf675435dd941df0`
- [082 · Reap the producer when the consumer fails](082-03fffc377911.md) — `03fffc377911510af715a58414f410cef1dd08af`
- [083 · Explain the producer's reaping](083-61bbde01d784.md) — `61bbde01d7842686982202a5c919591cf48ed833`
- [084 · Cut the queue's lists like the blocks](084-2d8b6a706aed.md) — `2d8b6a706aed917bbcb3f609bab9c1277440bc4e`
- [085 · Record milestone 2's transfer comparison](085-b947bfbc01bc.md) — `b947bfbc01bc27b0b9744afdc70875b51696e527`
- [086 · Explain the queue's cuts](086-b05b66782495.md) — `b05b66782495df445d68b74876401d243ddd3108`
- [087 · Test the writer's short-write check](087-5a0766978e98.md) — `5a0766978e98e48bd2034672f7bb7cc749525577`
- [088 · Explain the short-write test](088-2e4f3ebf9e37.md) — `2e4f3ebf9e37437335b597d439d7740f8db1b936`

## Spill files, merging and external sort

- [089 · Write and read sorted runs](089-7fc65ac1cd68.md) — `7fc65ac1cd68c0be3e7318a1510739854601c2dd`
- [090 · Record the runs' speed](090-8e2b1f9f71d6.md) — `8e2b1f9f71d6ed0cc018f361251cc293159d63f7`
- [091 · Explain the runs](091-327dd710669f.md) — `327dd710669f2b7fd09e8a50cff2120c81737d9b`
- [092 · End each run with a zero length](092-85c2fdaabbed.md) — `85c2fdaabbeddd91e92ed812d41f6a027f12ac3e`
- [093 · Record the end marker's cost](093-241bd8d1d1d8.md) — `241bd8d1d1d85498c1617bebce2c08d9e07d90a0`
- [094 · Explain the end marker](094-1a85e28ac10a.md) — `1a85e28ac10acc2c28dc5a403dc5bdd0701c0294`
- [095 · Hold records and spill them sorted](095-d0982fbc1c55.md) — `d0982fbc1c558c7dabf266547606cc81df364772`
- [096 · Record the spill buffer's speed](096-f820148ec167.md) — `f820148ec167ff9ae85f09bda8dd60f49f1c6f14`
- [097 · Explain the spill buffer](097-2ab70b98b446.md) — `2ab70b98b446a644d8bca64bca919cad5fb1a0b6`
- [098 · Merge runs and write lines](098-17ce72acb50d.md) — `17ce72acb50d3e42b640b54b9857ad901154a8af`
- [099 · Record the merge's speed](099-19b86ee85ab9.md) — `19b86ee85ab9fc02ebd78e8a2c52a812dda29cc7`
- [100 · Explain the merge](100-d60887d96fb4.md) — `d60887d96fb414aad682078f0f16efa03b39baf0`
- [101 · Add the external sort's tasks](101-ef75910adffa.md) — `ef75910adffa9f822a4b5ec566c429c3697fe6d6`
- [102 · Record the sort tasks' speed](102-8a8c3b5c6d15.md) — `8a8c3b5c6d15fe7557b678b7af21683f1d771f58`
- [103 · Explain the sort's tasks](103-8f5f8f2c324b.md) — `8f5f8f2c324b805f931d45b75d1dcfbe5ba6c7ec`
- [104 · Run the external sort as a job](104-2485125bf723.md) — `2485125bf723dd5067d70c2d396e4346e53a5b54`
- [105 · Record the job's speed](105-9ab2bd520276.md) — `9ab2bd52027630027b13d340664b7d1e130f9b09`
- [106 · Explain the job](106-270ce088c692.md) — `270ce088c692aaad39efa4246e30fd0c419a77d2`
- [107 · Check the sort's budget against the worker cap](107-1cf9f5969818.md) — `1cf9f5969818b8ac5a5db507982e51be80c3672d`
- [108 · Record the budget check's cost](108-2a97e18ac7b2.md) — `2a97e18ac7b23947b71d764c00dab9e11a8b61dc`
- [109 · Explain the budget check](109-9ab04cf1d04d.md) — `9ab04cf1d04d3e14b09774e55229c7e60c42a053`
- [110 · Benchmark milestone 3's sort against GNU sort](110-f6572910191a.md) — `f6572910191ae9c381887ed4dfe372944ecb9940`
- [111 · Record milestone 3's sort check](111-9ad093df018b.md) — `9ad093df018b21fac8fadb6cfe9cb9c3f330e749`
- [112 · Explain the sort benchmark](112-7dbedf455408.md) — `7dbedf455408d6e73340dc52253072a12c0e2400`

## Combining and aggregation

- [113 · Let runs hold pairs as well as bytes](113-8efbe2e931f0.md) — `8efbe2e931f0782b56e383e4716fa9952026122f`
- [114 · Record the cost of runs of pairs](114-72ad2baa8341.md) — `72ad2baa834103428d92bbf5de0896f82395c137`
- [115 · Explain runs of pairs](115-5664a8f95fb0.md) — `5664a8f95fb0d4fee1a5c4ea3240244bbd261ef9`
- [116 · Fold partials by key on the map side](116-e812b464515b.md) — `e812b464515b06d39471749be343adcdb6f88afb`
- [117 · Explain the combiner's fold](117-ec26c13211b7.md) — `ec26c13211b79a47448c2ee6edd174aaa52ed91c`
- [118 · Charge each combiner entry against a budget](118-24a2ede29610.md) — `24a2ede29610bcc30efbb5f05b80b115ca21c327`
- [119 · Explain the combiner's charge](119-c9d6d3564944.md) — `c9d6d356494484c1b3dd187276c83a13b8973bf6`
- [120 · Fold the combiner's runs on the reduce side](120-f293509ce80f.md) — `f293509ce80f1be5e5c10c7bef9bdc9153390c36`
- [121 · Explain the reduce's fold](121-cc010d52f8d2.md) — `cc010d52f8d24f8c72677fbe7689a78c48a9c47d`
- [122 · Share the sort job's scaffolding as run_job](122-c0b7bf9ef87e.md) — `c0b7bf9ef87ed95e6d1fdc46b18cf67ae25928e0`
- [123 · Explain the job runner](123-694473e649ff.md) — `694473e649ff015fde3a06b821a619a2f3526fea`
- [124 · Aggregate a field by key on forked workers](124-502819f23f22.md) — `502819f23f22cee5d2c3b9cd212d7e0e519ca969`
- [125 · Explain the aggregate job](125-b3eaef80f944.md) — `b3eaef80f94447236d24deb13abdf608d7b4d9dc`
- [126 · Hold a map task's pairs without a combiner](126-4b9ff81e94d3.md) — `4b9ff81e94d30f211d8b3975d12269c1c702a0ce`
- [127 · Explain the pair buffer](127-d338eb47418a.md) — `d338eb47418a8d8ed59c4bc56bccadeed6091526`
- [128 · Let the aggregate job run without its combiner](128-f1c7d2092a14.md) — `f1c7d2092a147538ba25f3b46cff264092251a6b`
- [129 · Explain the combiner switch](129-66dd462290b5.md) — `66dd462290b505bd114368b5243c5a21d073ed98`
- [130 · Measure folding and spilling partials](130-0d5423608c5a.md) — `0d5423608c5a469518e000023620bd692d128794`
- [131 · Benchmark the aggregate job against awk, sort and uniq](131-dccd537c5550.md) — `dccd537c555003ab56a58b657824e614b741f7d0`
- [132 · Explain the aggregate benchmark](132-9dbfe1ba3106.md) — `9dbfe1ba3106a57d232aac67a72e70670c6de10d`
- [133 · Measure the combiner's charge](133-7d9d539126c4.md) — `7d9d539126c4d4b2b98045f48c4ddeffce52f247`
- [134 · Measure folding sorted runs](134-dcad2af46d96.md) — `dcad2af46d9671f71cb5e0fdce1a2327f50bdfa9`
- [135 · Record milestone 3's combiner check](135-21e0bb58bafa.md) — `21e0bb58bafa831ebc1a6900abe861c23993b9c1`
- [136 · Measure the sort as a general job](136-94da6f43cdc1.md) — `94da6f43cdc11cbe36885d5bdcc099a4d7863003`
- [137 · Measure the pair buffer](137-6bc4d14d5256.md) — `6bc4d14d52569f61b8c07805095f9a7eaa32c711`

## Planning a lazy execution graph

- [138 · Order a plan's operators and reject cycles](138-4ba1003a4ddf.md) — `4ba1003a4ddff1de77e14b821b2e8a71d595dbf5`
- [139 · Measure ordering a plan](139-afe47d381d0b.md) — `afe47d381d0b0068ec1e0d87e0c8be3dc89a6bff`
- [140 · Explain ordering a plan](140-5fea12d77f0a.md) — `5fea12d77f0a6b92761dab74d586104f0d494343`
- [141 · Build pipelines lazily with Dataset](141-6cb42ce21b54.md) — `6cb42ce21b54c058739e5952983d65a2ea27cbc1`
- [142 · Measure the reference run](142-59a6c34d0160.md) — `59a6c34d01609a91f83912db99dde2f2a240525d`
- [143 · Explain building pipelines lazily](143-71562c50fa1b.md) — `71562c50fa1b133a1e988031231c465d133200c8`
- [144 · Group and reduce records by key](144-a9dbff91738c.md) — `a9dbff91738cc6336611e07d1506d7b3cbf76f86`
- [145 · Measure grouping and reducing](145-43eb52b609cc.md) — `43eb52b609cc27fbb27b6be59ff338c926f367a3`
- [146 · Explain grouping and reducing](146-fa18585027c0.md) — `fa18585027c01402d9f12bad8f9c17d6d4cc1dc5`
- [147 · Join two Datasets by key](147-dcf37e35026f.md) — `dcf37e35026f21cfa00b4b02bfb15a2ef7681bdc`
- [148 · Measure the join](148-9f56e14f800c.md) — `9f56e14f800cecc21659ab0cf8da8fb7ddef69ff`
- [149 · Explain the join](149-ad88d51211d1.md) — `ad88d51211d1f0084f01a55055c31bd1c309b4d2`
- [150 · Write a Dataset to a CSV file](150-6169beb89681.md) — `6169beb89681bf608ab0f8db0ef892948627e47e`
- [151 · Measure writing](151-753a21f9252a.md) — `753a21f9252a65853455f597502ffb6f44d1d98e`
- [152 · Explain writing](152-f1c5d6586c05.md) — `f1c5d6586c0598614e3e93e11dd1b9a2b5d094f4`
- [153 · Cut a plan into stages](153-67f148382c47.md) — `67f148382c47b9afe2f3ef483f399d1a295a61ad`
- [154 · Measure cutting into stages](154-4cff895862d2.md) — `4cff895862d27da0058105090fd0fd7bfcebcb39`
- [155 · Explain cutting into stages](155-c7cd790b31af.md) — `c7cd790b31af182152897a3ea3715d0580a73c2c`
- [156 · Print a plan's stages](156-1b020c91b79c.md) — `1b020c91b79c17c421c7a04b02b8aa3f5f309be7`
- [157 · Mark milestone 4 in progress](157-ac8c50f2be32.md) — `ac8c50f2be32c7e1f8a61c1cddca324e4d9058e5`
- [158 · Measure printing a plan](158-cde4b9476d89.md) — `cde4b9476d89541fbedd4114992df2e118a5b395`
- [159 · Explain printing a plan](159-4db50ddca4a5.md) — `4db50ddca4a5845d2496479868760cbb323bfb1f`
- [160 · Walk a narrow chain in linear time](160-1b83275c7a4e.md) — `1b83275c7a4e892d6b4a4508b0d9b280bef6cd83`
- [161 · Measure the linear walk](161-05f2ab310c4c.md) — `05f2ab310c4cd5ce00b30344633e7c11fb4f36cb`
- [162 · Explain the linear walk](162-b5c5f81fe6a7.md) — `b5c5f81fe6a7f6276b3845bbb1279c7b4ab5b1e4`
- [163 · Fuse a stage's narrow operators](163-14827e2496e0.md) — `14827e2496e0da3ce1081390998804eaa7528cd9`
- [164 · Measure a fused stage](164-0ff489dda8a6.md) — `0ff489dda8a62806d96b9141489765052034e56a`
- [165 · Explain fusing](165-42bf02b403b6.md) — `42bf02b403b635c275f3782732425c449d303880`
- [166 · Look _make up once per partition](166-ef5fda19a6ed.md) — `ef5fda19a6ed3d4137c93d59a63bc44e5447ac07`
- [167 · Measure looking _make up once](167-c513afb770c3.md) — `c513afb770c39432639ede7b94018395c811c198`
- [168 · Explain looking _make up once](168-2384d051fc0f.md) — `2384d051fc0f9e484fefbe0498944c7b71c45d11`

## Partitioning, grouping and staged execution

- [169 · Place keys in hash partitions the same in every process](169-200ce947684f.md) — `200ce947684f187ce3bf6191496a480416a5557e`
- [170 · Measure placing keys](170-db270d9af213.md) — `db270d9af21356e21c72a25bfcd806a6e451c026`
- [171 · Explain placing keys](171-b8bf11fb2cd0.md) — `b8bf11fb2cd09c42fc125796ff68da21a05858b0`
- [172 · Spill a stage's pairs by hash partition](172-4650f00ba443.md) — `4650f00ba4431678393cba5224708c715b4e3ecd`
- [173 · Measure the shuffle buffer](173-f57eeddb1e98.md) — `f57eeddb1e982708d313fe935e7de50c19073644`
- [174 · Explain the shuffle buffer](174-a394a258ddd7.md) — `a394a258ddd780c444b730a4cd5b413ad7cf2e91`
- [175 · Charge a shuffle buffer's pairs in batches](175-486940a012ac.md) — `486940a012ac4ffb5e55cd84f020824c7ddca820`
- [176 · Measure the batched charge](176-2386a59a0bad.md) — `2386a59a0bad8014650d516718f45b2858b504a8`
- [177 · Explain the batched charge](177-339fb08c9ba9.md) — `339fb08c9ba942d03e1c88d44aac7fddadce2022`
- [178 · Sample a range shuffle's keys as runs spill](178-e2814eb12072.md) — `e2814eb1207223ffe96aca39192f61ba3dcec1c0`
- [179 · Measure the range sample](179-171c7726d46c.md) — `171c7726d46cd30f0fb7611d5af533ab995a552c`
- [180 · Explain the range sample](180-2d975b70bd02.md) — `2d975b70bd02a9bf048ad7f0dd14bb25ce712ada`
- [181 · Group and join a hash shuffle's runs](181-f13c352f81b8.md) — `f13c352f81b8fed4bd7d50af54fbd6b34da94428`
- [182 · Measure grouping and joining](182-3a40516ec177.md) — `3a40516ec1772e4a969eea72d1d77942536879c9`
- [183 · Explain grouping and joining](183-9dd4fef3887e.md) — `9dd4fef3887e274b3e5cd5652812e8b502ca911d`
- [184 · Read a key range of a range shuffle's runs](184-293026646039.md) — `2930266460392b5fdf6f6ba113b6857491588f45`
- [185 · Measure the range reader](185-690eb6612319.md) — `690eb661231948289569bbbd4e0f687beeb672f7`
- [186 · Explain the range reader](186-ec70eb79bca7.md) — `ec70eb79bca7e846703a4a3d564d4d7e0c98127a`
- [187 · Run one task of a stage](187-7e9a4c18d3e8.md) — `7e9a4c18d3e82bc079f88f79a172fe316e189ead`
- [188 · Measure the stage task](188-bf7742ed9ae7.md) — `bf7742ed9ae7f7dd1e7684360c5de66e94d60460`
- [189 · Explain the stage task](189-3222957efe02.md) — `3222957efe0252bc4948fcb300a2b88ef8eb20dd`
- [190 · Run a plan's stages in order in this process](190-46c8fd89b2c7.md) — `46c8fd89b2c7d4cbac5b0c61014283c2902ca041`
- [191 · Measure running the stages](191-76c247dd94ea.md) — `76c247dd94eaf5642cd7cf357f8e69ea6c240d78`
- [192 · Explain running the stages](192-cc7eb8ad706f.md) — `cc7eb8ad706f7398627d98b5b306e2303d553b05`
- [193 · Run join and sort stages](193-e8a59c0b900d.md) — `e8a59c0b900da6d1548dffd355334281bd53f001`
- [194 · Measure join and sort stages](194-00da2a3606e7.md) — `00da2a3606e76d8a7406bdd65187d51b973b127c`
- [195 · Explain join and sort stages](195-66e9caa7488b.md) — `66e9caa7488b8c0fde121fde4a9d6d4ca28cbdee`
- [196 · Run each stage's tasks on forked workers](196-4028ff7dfb80.md) — `4028ff7dfb801e735c149c51aef3a22e9576496f`
- [197 · Measure the stages on workers](197-cd9986ff560e.md) — `cd9986ff560ec65d29a08abfce3360454fae50fd`
- [198 · Explain the stages on workers](198-dbe8ffbb084a.md) — `dbe8ffbb084ae216683ceedace49d91166d71e2a`
- [199 · Run collect and write on forked workers](199-45b62f0582e0.md) — `45b62f0582e06a9ad6abffc4b3899769ec7fe9ab`
- [200 · Measure collect and write on workers](200-b852f082e8ef.md) — `b852f082e8effd581a539f4d69f4d8162847fbf9`
- [201 · Explain collect and write on workers](201-8de5b34ddb81.md) — `8de5b34ddb8198595e95a1d0efd649e84b8054f7`
- [202 · Send a last stage's Rows from workers as tuples](202-808454ee4dac.md) — `808454ee4dacc0e34acdc612d828d91fe5fe2486`
- [203 · Measure sending Rows as tuples](203-11878fb6063c.md) — `11878fb6063c462afd0c4f902c5d81d1a9f8a9ed`
- [204 · Explain sending Rows as tuples](204-be3516e3b3fa.md) — `be3516e3b3fa47d9c5c7786b7cb2af0477fa7109`

## Worker replacement and attempt scheduling

- [205 · Keep one selector in the pool and let callers wait for answers](205-fb65d11aade7.md) — `fb65d11aade79a4fc8ce7e155a935dd6300d6fca`
- [206 · Measure one selector per pool](206-28e1b88e19ec.md) — `28e1b88e19ec998998eca211ce445489802ca48b`
- [207 · Explain one selector per pool](207-3081bf4944b2.md) — `3081bf4944b26c9b872192609b3f151df3895843`
- [208 · Reap and replace a dead worker and report its death](208-107d06902476.md) — `107d069024765a5d7767d975d6693d50c6ef6149`
- [209 · Measure what a worker's death costs](209-52445c7fa79d.md) — `52445c7fa79d33e0ea47180fa4663a7b4014b517`
- [210 · Explain reaping and replacing a dead worker](210-a5ad55a1895a.md) — `a5ad55a1895acd75ade9a178e78a880c49c6dd72`
- [211 · Schedule a plan's tasks across stages as their parents commit](211-30035c3f771a.md) — `30035c3f771a59d7b6a0bf29515dc059431389c3`
- [212 · Measure scheduling across stages](212-2529d8c88d60.md) — `2529d8c88d60acacaa0a0e914da73861b327a43e`
- [213 · Explain scheduling across stages](213-267f2a4e33f9.md) — `267f2a4e33f983ec20b7360b3adc88cec505b964`
- [214 · Run pooled plans through Run and log each attempt](214-fd34186602a4.md) — `fd34186602a440a170a27dc00a7cd51624e55207`
- [215 · Measure run_stages through Run](215-47072dc53b11.md) — `47072dc53b112b60647acba840550944d9c01757`
- [216 · Explain run_stages through Run](216-69eaea88780d.md) — `69eaea88780db735c437c804307b096646d9f979`

## Selective replay, speculation and publication

- [217 · bench: compare the reference DAG with direct counts (W5-01)](217-5851cc9b5c76.md) — `5851cc9b5c76bc656c2dfeb2480397c9ed192553`
- [218 · docs: measure and explain W5-01 (W5-01-notes) · bench: compare the reference DAG with direct counts](218-d73a03d7f5f4.md) — `d73a03d7f5f48c24ebeb111a6c0cf81d927f6256`
- [219 · Track committed inputs and schedule only demanded partitions (W5-02)](219-e9cebe36eb08.md) — `e9cebe36eb083e83b9dc0c021a3f5090ab81c832`
- [220 · docs: measure and explain W5-02 (W5-02-notes) · Track committed inputs and schedule only demanded partitions](220-a7dc734a53f2.md) — `a7dc734a53f27288f5a910c4a2fc065772355819`
- [221 · Replay missing shuffle partitions on worker death (W5-03)](221-4545d9d19b38.md) — `4545d9d19b38138322f1f12a365ad90615eb729b`
- [222 · docs: measure and explain W5-03 (W5-03-notes) · Replay missing shuffle partitions on worker death](222-c482cae214ab.md) — `c482cae214ab782f86c8a1a5ae502c7b58f56317`
- [223 · Race slow attempts against an idle worker (W5-04)](223-3ba65a8f3c8b.md) — `3ba65a8f3c8bdcaff02d1a41c6a7e881aa8c517b`
- [224 · docs: measure and explain W5-04 (W5-04-notes) · Race slow attempts against an idle worker](224-af659c540c64.md) — `af659c540c6494a2fd5164fbafeb6bc91f9cea24`
- [225 · Fold associative sums before the hash shuffle (W5-05)](225-20de6b8dcff6.md) — `20de6b8dcff65d545bcc40e2f608acae8ac95b3d`
- [226 · docs: measure and explain W5-05 (W5-05-notes) · Fold associative sums before the hash shuffle](226-3aba74c4e9aa.md) — `3aba74c4e9aa64e550ac01f41d3e7d25f1b8efad`
- [227 · Store a sorted partition in bounded mapped blocks (W5-06)](227-7519c6db5901.md) — `7519c6db5901a7bdafd7c31a7dc259cee2bbe947`
- [228 · docs: measure and explain W5-06 (W5-06-notes) · Store a sorted partition in bounded mapped blocks](228-843078051cf1.md) — `843078051cf16f795447096c10f694101763d792`
- [229 · Route pooled shuffle tails through shared memory (W5-07)](229-d5a01e587611.md) — `d5a01e587611c13da4fe4dc513e293fe5992c358`
- [230 · docs: measure and explain W5-07 (W5-07-notes) · Route pooled shuffle tails through shared memory](230-4fc5f7545075.md) — `4fc5f75450753e503a7a6b98017c4cb9e61c7155`
- [231 · Stream terminal CSV partitions and publish in order (W5-08)](231-1009e96a71fc.md) — `1009e96a71fc476cd8dfc335d4bcd989d07a3461`
- [232 · docs: measure and explain W5-08 (W5-08-notes) · Stream terminal CSV partitions and publish in order](232-a397dacc94f7.md) — `a397dacc94f7fa710bce60ba05497b2647d12314`
- [233 · Interrupt two active workers during the reference job (W5-09)](233-0e67199398c4.md) — `0e67199398c4b4994dc84a24d7244c677ca48035`
- [234 · docs: measure and explain W5-09 (W5-09-notes) · Interrupt two active workers during the reference job](234-f0b1a619664e.md) — `f0b1a619664eb70a1ce6a910ef50d0602f3512ec`

## Observability and acceptance checks

- [235 · Report attempt output and worker memory counters (W6-01)](235-f751523c2c73.md) — `f751523c2c733b74ce9045a5e9f18a2cdf2fcbc4`
- [236 · docs: measure and explain W6-01 (W6-01-notes) · Report attempt output and worker memory counters](236-df7baff48579.md) — `df7baff485797fe333719a194fe4c46e9a3fee67`
- [237 · Render every attempt on a shared SVG clock (W6-02)](237-270135ecab55.md) — `270135ecab55da84a5a01572d475c1d08a556837`
- [238 · docs: measure and explain W6-02 (W6-02-notes) · Render every attempt on a shared SVG clock](238-9be80d47e76f.md) — `9be80d47e76f996569e48f3a8a9897569751747a`
- [239 · Verify scaling and fault logs against sorted CSV (W6-03)](239-cf99e2728aca.md) — `cf99e2728aca6e2a39cb42b1780154efebb4f66d`
- [240 · docs: measure and explain W6-03 (W6-03-notes) · Verify scaling and fault logs against sorted CSV](240-95d1969b2334.md) — `95d1969b23349b5b1b22710812774d19237b195b`
- [241 · Verify exact transfer sizes and portable sort digests (W6-04)](241-b7acfa2cfe08.md) — `b7acfa2cfe0861185cad3be8300d83c1ad4c32b8`
- [242 · docs: measure and explain W6-04 (W6-04-notes) · Verify exact transfer sizes and portable sort digests](242-04b1b83232f5.md) — `04b1b83232f5fc59f4be0b9c3663035df9e27899`
- [243 · Run all acceptance workloads with one command (W6-05)](243-4ee01bb7b5be.md) — `4ee01bb7b5be3f75c396aaae64dd6a3a1e8f4f8a`
- [244 · docs: measure and explain W6-05 (W6-05-notes) · Run all acceptance workloads with one command](244-9c573f42bbe9.md) — `9c573f42bbe914eb365699dc89e264928bf914ff`
- [245 · Seek directly to relevant range-shuffle blocks (W6-06)](245-5712f52512c2.md) — `5712f52512c20f7c26b01fdf5afc4557be332fcb`
- [246 · docs: measure and explain W6-06 (W6-06-notes) · Seek directly to relevant range-shuffle blocks](246-4eb827fc1ef5.md) — `4eb827fc1ef5f722aec16fc6f1648900c610dc31`
- [247 · Keep a healthy sibling after a failed speculative attempt (W6-07)](247-9a719b507bb6.md) — `9a719b507bb6f73ff9ca5a41fbf507d3fcc76e00`
- [248 · docs: measure and explain W6-07 (W6-07-notes) · Keep a healthy sibling after a failed speculative attempt](248-972e17b791da.md) — `972e17b791dab18cc772d31fb487242b1ce6a4ad`
- [249 · Test crash limits and verify only winning files survive (W6-08)](249-e103c3163ff3.md) — `e103c3163ff3c11f0437e32855d5890b2e2c747e`
- [250 · docs: measure and explain W6-08 (W6-08-notes) · Test crash limits and verify only winning files survive](250-314354cb2cc4.md) — `314354cb2cc4f6300af1e7dd327c02b917b97cd7`
- [251 · Audit each worker limit and count every replay (W6-09)](251-e97fc5c141b3.md) — `e97fc5c141b30c98b0772f4a031b582acc8ad856`
- [252 · docs: measure and explain W6-09 (W6-09-notes) · Audit each worker limit and count every replay](252-4fa79b0b7e3b.md) — `4fa79b0b7e3bd4019aaad1b735290b19c6d25a7a`

## The final contract and the retrospective

- [253 · Document the runnable DAG and its resource boundaries (W6-10)](253-8862b2db803d.md) — `8862b2db803d9ae1fcaa808b212aeb186a3e95c7`
- [254 · Connect six invariants to their failure checks (W6-11)](254-6a87b9faad1f.md) — `6a87b9faad1faf271893117af94246d4999f4dfd`
- [255 · Verify the completed 2 GiB roadmap (W6-12)](255-76b9915edcc2.md) — `76b9915edcc2ba85f964bfad7e820fc37039b9b4`
- [256 · Publish the measured results and recovery trace (W6-13)](256-57c04559d6c8.md) — `57c04559d6c8261fef10fdf8eb0d1204a091f1b7`
- [257 · Trace the path from word count to stage scheduling (W6-14)](257-0e50a47fd3dc.md) — `0e50a47fd3dc57668522b919c1e5af9f3cd75b69`
- [258 · Explain retry semantics and remaining limits (W6-15)](258-6456145ee11b.md) — `6456145ee11bca444e32e7309534211434cd3deb`
- [259 · Index all commits in the retrospective (W6-16)](259-743446afc476.md) — `743446afc47668da975cecbdb89aaa8c9e5bd565`
