import unittest
from types import SimpleNamespace

from nursing import NursingForecast


class NursingTests(unittest.TestCase):
    def setUp(self):
        self.model = NursingForecast()

    def event(self, cid, t, state, label="nursing", dx=None, kind="B"):
        item = SimpleNamespace(label=label, case_type=kind, data={"diagnosis": dx})
        self.model.report(cid, item, t, None, state)

    def refer(self, cid, t, dx):
        self.event(cid, t, "ACTIVATE_EVENT", "patient_referal", dx)

    def test_no_evidence_or_missing_diagnosis(self):
        self.model.report(None, None, 0, None, "SCHEDULE_RESOURCES", {})
        for cid, dx in enumerate((None, "A2", "B1", "B3")):
            self.refer(cid, 0, dx)
            self.assertEqual(self.model.delay_for(cid, 24, 24), 0)
            self.model.book(cid, 24)
        self.assertEqual(self.model.summary()["forecast_pending"], 0)

    def test_realized_path_queue_occupancy_and_repeat(self):
        self.refer(1, 1, "B4")
        self.model.book(1, 25)
        self.event(1, 26, "START_TASK", "intake")
        self.event(1, 31, "ACTIVATE_TASK")
        self.event(2, 32, "ACTIVATE_TASK", dx="B1", kind="EM")
        self.event(3, 32, "ACTIVATE_TASK", dx="A1", kind="A")
        self.assertEqual(self.model.summary()["forecast_queued"], 1)
        self.assertEqual(self.model.summary()["forecast_emergency_queued"], 1)
        self.event(2, 80, "START_TASK", kind="EM")
        self.event(1, 80, "START_TASK")
        self.assertEqual(self.model.summary()["forecast_occupied"], 2)
        self.assertEqual(self.model.summary()["forecast_emergency_queued"], 0)
        self.event(1, 152, "COMPLETE_TASK")
        self.event(1, 155, "ACTIVATE_TASK")
        self.assertEqual(self.model.summary()["forecast_occupied"], 1)
        self.assertEqual(self.model.summary()["forecast_queued"], 1)
        self.assertEqual(list(self.model.intake_wait), [1])
        self.assertEqual(list(self.model.path[True]), [5])

    def train(self):
        # In each completed cycle 12 of the first 40 can free a bed by hour 18.
        for cycle in range(1, 5):
            t = 72 * cycle
            group = list(range(100 * cycle, 100 * cycle + 52))
            for i, cid in enumerate(group):
                dx = "B1" if i < 12 else "B2" if i < 40 else "B3"
                self.refer(cid, t, dx)
                self.model.book(cid, t + 1)
            for cid in group:
                self.event(cid, t + 1, "START_TASK", "intake")
            for cid in group:
                self.event(cid, t + 2, "ACTIVATE_TASK")
            for cid in list(self.model.occupied):
                self.event(cid, t + 8, "COMPLETE_TASK")
            for cid in group[:40]:
                self.event(cid, t + 8, "START_TASK")
            for cid in group[:12]:
                self.event(cid, t + 18, "COMPLETE_TASK")
            for cid in group[40:]:
                self.event(cid, t + 18, "START_TASK")
        return 5 * 72

    def test_only_long_cases_with_likely_turnover_benefit(self):
        t = self.train()
        summary = self.model.summary()
        self.assertEqual(summary["forecast_scored"], 52)
        self.assertLess(summary["forecast_brier"], summary["forecast_reference_brier"])
        self.refer(1, t, "B1")
        self.refer(2, t, "B2")
        self.assertEqual(self.model.delay_for(1, t + 2, 24), 0)
        self.assertEqual(self.model.delay_for(2, t + 2, 5), 0)
        self.assertEqual(self.model.delay_for(2, t + 2, 6), 6)
        # The calendar rejected the suggested delay. Score the actual booking.
        self.model.book(2, t + 2)
        self.assertGreater(self.model.predictions[2][0], 0.65)
        self.refer(3, t, "B2")
        delay = self.model.delay_for(3, t + 2, 6)
        self.model.book(3, t + 2 + delay)
        self.assertLess(self.model.predictions[3][0], self.model.predictions[2][0] - 0.15)
        self.event(2, t + 3, "ACTIVATE_TASK")
        self.event(2, t + 8, "START_TASK")
        self.event(2, t + 80, "COMPLETE_TASK")
        self.event(2, t + 80, "ACTIVATE_TASK")
        self.event(2, t + 85, "START_TASK")
        self.assertEqual(self.model.summary()["forecast_scored"], 53)

    def test_emergency_priority_and_uncertain_backlog(self):
        t = self.train()
        self.refer(1, t, "B2")
        for cid in range(1000, 1040):
            self.event(cid, t, "ACTIVATE_TASK", dx="B1", kind="EM")
        self.assertEqual(self.model.delay_for(1, t + 2, 6), 0)
        for cid in range(1100, 1400):
            self.event(cid, t, "ACTIVATE_TASK", dx="B2")
        self.assertEqual(self.model.delay_for(1, t + 2, 24), 0)
        self.model.book(1, t + 2)
        probability, reference = self.model.predictions[1]
        self.assertAlmostEqual(probability, reference)
        self.assertAlmostEqual(reference, 40 / 52)

    def test_no_delays_if_recent_forecasts_were_worse_than_reference(self):
        t = self.train()
        self.refer(1, t, "B3")
        self.model.recent.extend([(0.4, 0.1)] * 160)
        self.assertEqual(self.model.delay_for(1, t + 2, 24), 0)

    def test_no_delays_if_short_stays_do_not_release_beds_sooner(self):
        t = self.train()
        self.refer(1, t, "B3")
        self.model.quick_release[False].extend([True] * 128)
        self.assertEqual(self.model.delay_for(1, t + 2, 24), 0)
