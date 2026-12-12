import unittest
from dataclasses import replace
from unittest.mock import Mock

from admission import FIRST_SHIFT, FlowParams, FlowPlanner
from problems import ResourceType as R


class AdmissionTests(unittest.TestCase):
    def test_day_one_notice_and_no_replans(self):
        planner = FlowPlanner()
        planner.booked[34] = 4
        planner.report(1, None, 9.1, None, "CASE_ARRIVAL")
        planner.report(2, None, 9.2, None, "CASE_ARRIVAL")
        self.assertEqual(planner.plan([2, 1], [3], 9.2), [(1, 34), (2, 35)])
        self.assertEqual(planner.plan([], [1, 2], 10), [])
        self.assertEqual(planner.booked.total(), 6)

    def test_staffed_quota_checks_existing_later_bookings(self):
        planner = FlowPlanner(FlowParams())
        first = FIRST_SHIFT + 16  # Three one-desk hours.
        planner.booked[first + 1] = 2
        planner.booked[first + 2] = 1
        self.assertFalse(planner._available(first))
        # The window from first+1 through first+3 is also full.
        self.assertEqual(planner.plan([1], [], first - 24), [(1, first + 4)])

    def test_fairness_budget_and_expiry(self):
        planner = FlowPlanner(FlowParams(max_delay=6))
        planner.forecast.delay_for = Mock(return_value=3)
        self.assertEqual(planner.plan([1, 2, 3, 4], [], 9), [(1, 33), (2, 33), (3, 36), (4, 33)])
        self.assertEqual(planner.booked.total(), 4)
        self.assertEqual(planner.total_delay, 3)
        self.assertEqual(planner.plan([5], [], 177), [(5, 201)])
        self.assertEqual(planner.delay_hours, 0)

    def test_no_available_delayed_slot_falls_back(self):
        planner = FlowPlanner(FlowParams(max_delay=1))
        planner.forecast.delay_for = Mock(return_value=1)
        planner.booked[35] = 5
        self.assertEqual(planner.plan([1], [], 10), [(1, 34)])
        self.assertEqual(planner.delayed, 0)

    def test_shift_lead_times_and_caps(self):
        caps = {R.INTAKE: 4, R.ER_PRACTITIONER: 9, R.OR: 5}
        planner = FlowPlanner()
        for t in range(18, 18 + 24 * 14, 24):
            changes = planner.schedule(t)
            self.assertEqual(min(h for _, h, _ in changes), t + 158)
            for kind, hour, value in changes:
                self.assertTrue(1 <= value <= caps[kind])
                if kind == R.INTAKE:
                    self.assertEqual(value, planner._intake(hour))
        for kw in (dict(notice=23), dict(quiet_er=10), dict(evening_or=6), dict(saturday_intake=5)):
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                replace(FlowParams(), **kw)
