import unittest

from admission import FlowPlanner
from benchmark import METRICS, recorded, run_simulation, score


class BenchmarkTests(unittest.TestCase):
    def test_recorded_annual_results(self):
        totals = recorded()
        self.assertEqual(set(totals), {"Naive", "Flow"})
        changes, weighted = score(totals["Flow"], totals["Naive"])
        self.assertTrue(all(v < 0 for v in changes.values()))
        self.assertAlmostEqual(weighted, -20.17, places=2)

    def test_personnel_cost_gets_three_of_six_weights(self):
        reference = dict.fromkeys(METRICS, 100)
        policy = dict(reference, personnel_cost=90)
        self.assertEqual(score(policy, reference)[1], -5)

    def test_zero_baseline_is_only_comparable_if_both_are_zero(self):
        reference = dict.fromkeys(METRICS, 0)
        self.assertEqual(score(reference, reference)[1], 0)
        with self.assertRaises(ValueError):
            score(dict(reference, personnel_cost=1), reference)

    def test_repeatable_simulation(self):
        first = run_simulation(FlowPlanner(), hours=240, seed=43)
        second = run_simulation(FlowPlanner(), hours=240, seed=43)
        self.assertEqual(first, second)
        self.assertGreater(first["waiting_time_for_admission"], 0)
