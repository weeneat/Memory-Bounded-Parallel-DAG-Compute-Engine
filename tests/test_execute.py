import operator
import os
import tempfile
import unittest

from dagrun.dag import SUM, Dataset, run_local, stages
from dagrun.execute import run_stages, run_task, work
from dagrun.scheduler import TaskFailed
from dagrun.workers import vm_size
from dagrun.splits import split_ranges


class ExecuteTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.where, self.path = tmp.name, os.path.join(tmp.name, "access.csv")
        statuses = (200, 404, 500, 503)
        rows = [f"2026-12-07T10:00:{i % 60:02d}Z,GET,/api/items/{i * 7 % 13},{statuses[i % 4]},{i % 97}"
                for i in range(9000)]
        with open(self.path, "w") as f:
            f.write("\n".join(rows) + "\n\n")  # an empty last line is skipped
        self.rows = Dataset.read_csv(self.path, ("ts", "method", "path", "status", "ms"))

    def test_tasks_over_the_file_s_ranges_give_run_local_s_records_in_its_order(self):
        job = self.rows.filter(lambda r: r.status == "404").map(lambda r: r.ms)
        (stage,) = stages(job.node)  # it ends the plan, so each task returns its records
        ours = [record for task in split_ranges(self.path, 3)
                for record in run_task(stage, task, None, None, 3)]
        self.assertEqual((ours, len(ours)), (run_local(job.node), 2250))

    def test_a_task_spills_by_partition_and_each_partition_s_task_groups_its_runs(self):
        job = self.rows.map(lambda r: (r.path, int(r.ms))).group_by_key().reduce(operator.sub)
        first, second = stages(job.node)
        runs, sample = run_task(first, (0, os.path.getsize(self.path)), f"{self.where}/s0t0", 1 << 14, 3)
        written = sorted({p for p, _, _ in runs})
        self.assertEqual((written, len(runs), sample), ([0, 1, 2], 27, []))  # 9 spills; no sample, no sort
        ours = [record for q in range(3)  # each partition's runs in spill order, so values keep their order
                for record in run_task(second, [path for p, path, _ in runs if p == q], None, None, 3)]
        self.assertEqual(sorted(ours), sorted(run_local(job.node)))  # a - b - c folds in the order they came

    def run_both(self, job):  # in new directories: 3 tasks a stage, 4 partitions and a 16 KiB budget
        pooled = run_stages(job.node, tempfile.mkdtemp(dir=self.where), 1 << 14, 3, 4, workers=2)
        self.spilled = tempfile.mkdtemp(dir=self.where)
        ours = run_stages(job.node, self.spilled, 1 << 14, 3, 4)
        self.assertEqual(pooled, ours)  # 2 workers give the same records, in the same order
        return ours, run_local(job.node)

    def test_a_worker_sends_a_last_stage_s_rows_as_columns_and_tuples_and_they_come_back_as_rows(self):
        job, Row = self.rows.filter(lambda r: r.status == "404"), self.rows.node.args["row"]
        task = (0, (0, os.path.getsize(self.path)), None, None, 3)
        columns, fields = work(stages(job.node), task, pack=True)
        self.assertEqual((columns, type(fields[0]), len(fields)), (Row._fields, tuple, 2250))
        mixed = self.rows.map(lambda r: r if r.status == "200" else tuple(r))  # a Row first, then not all
        self.assertIsInstance(work(stages(mixed.node), task, pack=True), list)
        self.addCleanup(setattr, Row, "__reduce__", Row.__reduce__)
        Row.__reduce__ = lambda row: 1 / 0  # before the pool forks: no worker may pickle a Row by itself
        for plan in (job, mixed.filter(lambda r: type(r) is tuple)):
            pooled = run_stages(plan.node, tempfile.mkdtemp(dir=self.where), 1 << 14, 3, 4, workers=2)
            local = run_local(plan.node)
            self.assertEqual((pooled, list(map(type, pooled))), (local, list(map(type, local))))

    def test_a_stage_s_tasks_run_on_every_forked_worker_and_not_in_this_process(self):
        log, job = [], self.rows.map(lambda r: os.getpid())  # each record is the pid that ran its task
        pids = set(run_stages(job.node, self.where, 1 << 14, 3, 4, workers=2, log=log))
        self.assertEqual((len(pids), os.getpid() in pids), (2, False))  # 2 of 3 tasks go out at once
        self.assertEqual(({row[3] for row in log}, sorted(row[1] for row in log)), (pids, [0, 1, 2]))

    def test_a_task_that_fails_or_passes_its_cap_stops_the_job_and_every_worker_is_reaped(self):
        job = self.rows.map(lambda r: (r.path, 1 // (int(r.ms) - 50))).group_by_key()  # every 97th row fails
        with self.assertRaisesRegex(TaskFailed, "ZeroDivisionError"):
            run_stages(job.node, self.where, 1 << 14, 3, 4, workers=2)
        big = self.rows.map(lambda r: len(bytes(128 << 20)))  # past the 64 MiB a worker may add to its own
        with self.assertRaisesRegex(TaskFailed, "MemoryError"):
            run_stages(big.node, self.where, 1 << 14, 3, 4, workers=2, cap=vm_size() + (64 << 20))
        with self.assertRaises(ChildProcessError):  # no child left to wait for: all were reaped
            os.waitpid(-1, os.WNOHANG)

    def test_a_plan_s_stages_run_in_order_and_give_run_local_s_records(self):
        ours, local = self.run_both(self.rows.filter(lambda r: r.status == "404").map(lambda r: r.ms))
        self.assertEqual((ours, len(ours)), (local, 2250))  # one stage: its tasks' records in file order
        pairs = self.rows.map(lambda r: (r.path, int(r.ms)))
        for job in (pairs.group_by_key(), pairs.group_by_key().reduce(operator.sub)):
            ours, local = self.run_both(job)
            self.assertEqual(sorted(ours), sorted(local))  # by partition, then key, not first appearance
            names = {name[:4] for name in os.listdir(self.spilled)}  # stage 0's runs, by task
            self.assertEqual(sorted(names), ["s0t0", "s0t1", "s0t2"])

    def test_the_reference_job_and_a_sort_with_many_ties_give_run_local_s_order(self):
        job = (self.rows.filter(lambda r: r.status.startswith("5")).map(lambda r: (r.path, 1))
               .group_by_key().reduce(SUM).sort_by(lambda kv: (-kv[1], kv[0])))
        ours, local = self.run_both(job)
        self.assertEqual((ours, sum(count for _, count in ours)), (local, 4500))  # sorted ranges, in order
        ours, local = self.run_both(self.rows.map(lambda r: (r.status, int(r.ms))).sort_by(lambda t: t[0]))
        self.assertEqual((ours, len(ours)), (local, 9000))  # 4 keys: ties keep the file's order
        none = self.rows.filter(lambda r: r.ms == "x").sort_by(lambda r: r.ms)  # an empty sample: one range
        self.assertEqual(self.run_both(none), ([], []))

    def test_a_task_before_a_sort_spills_its_keyed_records_to_one_partition_and_samples_them(self):
        first = stages(self.rows.map(lambda r: (r.status, int(r.ms))).sort_by(lambda t: t[0]).node)[0]
        runs, sample = run_task(first, (0, os.path.getsize(self.path)), f"{self.where}/s0t0", 1 << 14, 3)
        self.assertEqual(({p for p, _, _ in runs}, len(runs), len(sample)), ({0}, 9, 36))  # 4 keys a run

    def test_a_join_reads_each_partition_from_both_parents(self):
        counts = self.rows.map(lambda r: (r.path, 1)).group_by_key().reduce(SUM)
        errors = self.rows.filter(lambda r: r.status == "500").map(lambda r: (r.path, int(r.ms)))
        some = counts.filter(lambda kv: kv[0] < "/api/items/5")  # 8 of the 13 paths: 0 to 4 and 10 to 12
        ours, local = self.run_both(errors.join(some))
        self.assertEqual((sorted(ours), len(ours)), (sorted(local), 1385))

    def test_sum_combines_only_when_all_consumers_accept_partials(self):
        from dagrun.shuffle import read_run
        pairs = self.rows.map(lambda r: (r.path, 1))
        counts = pairs.group_by_key().reduce(SUM)
        first = stages(counts.node)[0]
        runs, _ = run_task(first, (0, os.path.getsize(self.path)), self.where + "/map", 1 << 20, 3)
        self.assertEqual(sum(1 for _, p, _ in runs for _ in read_run(p)), 13)
        joint = pairs.join(counts)
        self.assertFalse(stages(joint.node)[0].combine)
        ours, local = self.run_both(joint)
        self.assertEqual(sorted(ours), sorted(local))

    def test_pooled_tail_uses_shared_memory_then_cleans_up(self):
        def inspect(pair):
            return any(n.startswith(f"dagrun-{os.getppid()}-s0") for n in os.listdir("/dev/shm"))
        job = self.rows.map(lambda r: (r.path, 1)).group_by_key().map(inspect)
        self.assertEqual(job.collect(workers=2), [True] * 13)
        self.assertFalse(any(n.startswith(f"dagrun-{os.getpid()}-") for n in os.listdir("/dev/shm")))

    def test_write_streams_unpicklable_fields_as_csv_and_preserves_old_output_on_error(self):
        class Field:
            def __str__(self):
                return "a,b"
        out = self.where + "/out"
        for n in (0, 2):
            self.rows.map(lambda r: (Field(),)).write(out, workers=n)
            with self.assertRaises(TaskFailed):
                self.rows.map(lambda r: 1 / 0).write(out, workers=2)
            with open(out, "rb") as f:
                self.assertEqual(f.read(), b'"a,b"\n' * 9000)

    def test_log_counts_partial_rows_and_terminal_rows(self):
        job = self.rows.map(lambda r: (r.path, 1)).group_by_key().reduce(SUM)
        log = []
        job.write(self.where + "/counts", workers=2, log=log)
        maps = [r[6] for r in log if r[0] == 0 and r[-1] == "committed"]
        self.assertEqual(sum(m["records"] for m in maps), 26)
        self.assertTrue(all(m["shared"] and not m["runs"] for m in maps))
        self.assertEqual(sum(r[6]["records"] for r in log if r[0] and r[-1] == "committed"), 13)
