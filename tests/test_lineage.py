import functools
import operator
import os
import signal
import tempfile
import time
import unittest

from dagrun.dag import Dataset, run_local, stages
from dagrun.execute import work
from dagrun.lineage import Run
from dagrun.scheduler import Pool, TaskFailed


def slow_first(row):  # the task that reads row 0 takes 0.3 s more
    if row.value == "0":
        time.sleep(0.3)
    return row.key, int(row.value)


class RunTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(signal.signal, signal.SIGALRM, signal.signal(signal.SIGALRM, self.too_slow))
        signal.setitimer(signal.ITIMER_REAL, 10, 10)  # a run that hangs then fails the test
        self.addCleanup(signal.setitimer, signal.ITIMER_REAL, 0)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.where, path = tmp.name, os.path.join(tmp.name, "kv.csv")
        with open(path, "w") as f:
            f.writelines(f"k{i % 13},{i}\n" for i in range(3000))
        self.rows = Dataset.read_csv(path, ("key", "value"))

    def too_slow(self, signum, frame):
        raise TimeoutError("the test took over 10 s")

    def start(self, sink):
        plan = stages(sink.node)
        pool = Pool(functools.partial(work, plan, pack=True), 2)
        self.addCleanup(pool.close)  # reaps the workers even when the test fails
        return Run(plan, self.where, 1 << 12, 3, 4, pool)

    def test_a_run_gives_run_local_s_records_and_spills_each_attempt_under_its_own_prefix(self):
        sums = self.rows.map(lambda r: (r.key, int(r.value))).group_by_key().reduce(operator.add)
        job = sums.sort_by(lambda kv: kv[1])  # sums differ, so run_local's order is the only right one
        run = self.start(job)
        self.assertEqual(run.records(), run_local(job.node))
        spilled = {name.split("-")[0] for name in os.listdir(self.where) if name.startswith("s")}
        winners = {f"s{s}t{t}a{a}" for s, t, a, *_, outcome in run.log
                   if s < 2 and outcome == "committed"}
        self.assertEqual(len(winners), 7)
        self.assertEqual(spilled, winners)

    def test_a_stage_starts_once_its_parents_have_committed_while_other_stages_run(self):
        few = self.rows.filter(lambda r: int(r.value) < 26)
        job = few.map(slow_first).join(few.map(lambda r: (r.key, -int(r.value))))  # stages 0 and 1, then 2
        run = self.start(job)
        self.assertEqual(sorted(run.records()), sorted(run_local(job.node)))
        spans = [[(start, end) for s, _, _, _, start, end, *_ in run.log if s == n] for n in range(3)]
        self.assertTrue(any(a < d and c < b for a, b in spans[0] for c, d in spans[1]))  # parents overlap
        parents_end = max(end for _, end in spans[0] + spans[1])
        self.assertGreaterEqual(min(start for start, _ in spans[2]), parents_end)  # the join waits for both

    def test_a_failed_attempt_fails_the_run(self):
        run = self.start(self.rows.map(lambda r: 1 // (int(r.value) - 2000)))
        with self.assertRaisesRegex(TaskFailed, r"(?s)^attempt \d+ failed:.*ZeroDivisionError"):
            run.records()
        self.assertIn("failed", [row[-1] for row in run.log])

    def test_missing_inputs_are_only_needed_for_unfinished_children(self):
        job = self.rows.map(lambda r: (r.key, 1)).group_by_key().reduce(operator.add)
        run = self.start(job)
        run.records()
        source, sink = run.plan
        inputs = tuple(run.done[source][i][2] for i in range(3))
        for _, _, attempt in run.done[sink].values():
            self.assertEqual(run.parents[attempt], inputs)
        del run.done[source][1]
        self.assertEqual(list(run.ready()), [])
        del run.done[sink][0]
        self.assertEqual(list(run.ready()), [(source, 1)])

    def test_killed_reducer_replays_only_lost_inputs(self):
        def once(pair):
            if not os.path.exists(self.where + "/once"):
                with open(self.where + "/once", "a"):
                    pass
                os.kill(os.getpid(), signal.SIGKILL)
            return pair
        sums = self.rows.map(lambda r: (r.key, 1)).group_by_key().reduce(operator.add)
        run = self.start(sums.map(once))
        self.assertEqual(sorted(run.records()), sorted(run_local(sums.node)))
        dead = {r[3] for r in run.log if r[-1] == "killed"}
        self.assertTrue(dead)
        maps = [r for r in run.log if not r[0] and r[-1] == "committed"]
        self.assertEqual(sorted(r[1] for r in maps if r[3] not in dead), [0, 1, 2])

    def test_backup_beats_a_sleeping_map(self):
        def delay(row):
            if row.value == "0":
                try:
                    os.mkdir(self.where + "/delayed")
                except FileExistsError:
                    pass
                else:
                    with open(self.where + "/s0t0a0-partial", "x"):
                        pass
                    time.sleep(1)
            return row.key, 1
        run = self.start(self.rows.map(delay).group_by_key().reduce(operator.add))
        self.assertEqual(sum(v for k, v in run.records()), 3000)
        attempts = {r[2]: r[-1] for r in run.log if r[:2] == (0, 0)}
        self.assertEqual(attempts[0], "cancelled")
        self.assertEqual(list(attempts.values()).count("committed"), 1)
        self.assertFalse(any(name.startswith("s0t0a0-") for name in os.listdir(self.where)))

    def test_failed_backup_leaves_the_original_running_once(self):
        def delay(row):
            if row.value == "0":
                os.mkdir(self.where + "/original")
                time.sleep(0.15)
            return row.key
        run = self.start(self.rows.map(delay))
        self.assertEqual(len(run.records()), 3000)
        self.assertEqual([r[-1] for r in run.log if r[:2] == (0, 0)], ["failed", "committed"])

    def test_failure_cancels_and_logs_unfinished_peers(self):
        def fail(row):
            if row.value == "0":
                raise ValueError("bad input")
            time.sleep(0.001)
        run = self.start(self.rows.map(fail))
        with self.assertRaisesRegex(TaskFailed, "bad input"):
            run.records()
        self.assertFalse(run.running)
        self.assertEqual(sorted(r[-1] for r in run.log), ["cancelled", "failed"])

    def test_negative_worker_count_cannot_spin_on_empty_pool(self):
        with self.assertRaisesRegex(ValueError, "worker count"):
            self.rows.collect(workers=-1)

    def test_death_limit_stops_a_task_that_always_crashes(self):
        run = self.start(self.rows.map(lambda r: os._exit(3)))
        with self.assertRaisesRegex(TaskFailed, "exited with status 3"):
            run.records()
        self.assertEqual(run.deaths, 9)
        self.assertFalse(run.running)
