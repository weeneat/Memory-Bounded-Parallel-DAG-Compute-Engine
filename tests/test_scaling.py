import unittest

from bench.scaling import check


class ScalingTest(unittest.TestCase):
    def test_recovery_requires_observed_kills_and_exact_retry_multiplicity(self):
        def event(pid, status):
            return (0, 2, pid, pid, 0, 1, {"cap": 128 << 20}, status)
        log = [event(1, "killed"), event(2, "killed"), event(3, "committed")]
        self.assertEqual(check(log, [1, 2]), [(0, 2), (0, 2)])
        with self.assertRaisesRegex(ValueError, "deaths"):
            check(log, [1, 4])
        with self.assertRaisesRegex(ValueError, "selective"):
            check(log + [event(4, "committed")], [1, 2])
        with self.assertRaisesRegex(ValueError, "cap"):
            check([(0, 0, 0, 3, 0, 1, {"cap": -1}, "committed")], [])
