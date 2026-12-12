import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from diagnostics import ObservedPlanner
from problems import HealthcareElements as Label
from simulator import EventType


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.planner = Mock()
        self.observer = ObservedPlanner(self.planner)

    def event(self, case, label, time, diagnosis=None):
        element = SimpleNamespace(label=label, data={"diagnosis": diagnosis})
        self.observer.report(case, element, time, None, EventType.COMPLETE_EVENT)

    def task(self, case, task_id, label, activated, started=None, completed=None):
        element = SimpleNamespace(id=task_id, label=label)
        for time, state in (
            (activated, EventType.ACTIVATE_TASK),
            (started, EventType.START_TASK),
            (completed, EventType.COMPLETE_TASK),
        ):
            if time is not None:
                self.observer.report(case, element, time, None, state)

    def test_forwards_callbacks_and_uses_actual_appointment_after_replan(self):
        schedule = self.observer.schedule(18)
        self.assertIs(schedule, self.planner.schedule.return_value)
        self.planner.schedule.assert_called_once_with(18)
        args = (None, None, 0, None, EventType.SCHEDULE_RESOURCES, {"available_resources": 4})
        self.assertIs(self.observer.report(*args), self.planner.report.return_value)
        self.planner.report.assert_called_once_with(*args)

        self.event(1, Label.PATIENT_REFERAL, 0, "B1")
        self.event(2, Label.PATIENT_REFERAL, 1, "B1")
        self.event(3, Label.PATIENT_REFERAL, 2, "A2")
        self.event(4, Label.PATIENT_REFERAL, 3, "B4")
        self.event(5, Label.PATIENT_REFERAL, 41, "B2")
        self.planner.plan.return_value = [(1, 48)]
        self.assertIs(self.observer.plan([1], [], 0), self.planner.plan.return_value)
        self.planner.plan.return_value = [(2, 32), (3, 40), (1, 26)]
        self.observer.plan([2, 3], [1], 2)
        self.planner.plan.assert_called_with([2, 3], [1], 2)
        self.event(1, Label.TIME_FOR_INTAKE, 26)
        self.task(1, 10, Label.INTAKE, 26, 28, 29)
        self.event(2, Label.TIME_FOR_INTAKE, 32)
        self.task(2, 11, Label.INTAKE, 32, 35, 36)
        self.event(3, Label.TIME_FOR_INTAKE, 40)
        self.task(3, 12, Label.INTAKE, 40, 42)

        result = self.observer.summary(40)
        self.assertEqual(result["referrals"], 4)
        self.assertEqual(result["referrals_b"], 3)
        self.assertEqual(result["replans"], 1)
        self.assertEqual(result["intake_starts"], 2)
        self.assertEqual(result["pending_intake"], 2)
        self.assertEqual(result["pending_appointment"], 1)
        self.assertEqual(result["unbooked"], 1)
        self.assertEqual(result["intake_waiting"], 1)
        self.assertEqual(result["appointment_mean"], 28.5)
        self.assertEqual(result["intake_queue_mean"], 2.5)
        self.assertEqual(result["admission_mean"], 31)
        self.assertAlmostEqual(result["admission_p95_b1"], 33.7)
        self.assertIsNone(result["admission_p95_a2"])

    def test_repeated_b_stays_and_partial_release_cycle(self):
        self.event(1, Label.PATIENT_REFERAL, 0, "B1")
        self.event(2, Label.PATIENT_REFERAL, 1, "B4")
        self.event(3, Label.EMERGENCY_PATIENT, 2, "B1")
        self.event(4, Label.EMERGENCY_PATIENT, 3, "B2")
        self.task(3, 1, Label.ER_TREATMENT, 2, 4, 5)
        self.task(4, 2, Label.ER_TREATMENT, 3, 7, 8)
        self.task(1, 3, Label.NURSING, 6, 8, 18)
        self.task(1, 4, Label.NURSING, 18, 20, 80)
        self.task(2, 5, Label.NURSING, 7, 8, 85)
        self.task(3, 6, Label.NURSING, 5, 8, 13)
        self.task(4, 7, Label.NURSING, 8)
        self.observer.report(3, None, 13, None, EventType.COMPLETE_CASE)
        result = self.observer.summary(80)
        self.assertEqual(result["b_occupied"], 1)
        self.assertEqual(result["b_waiting"], 1)
        self.assertEqual(result["b_er_waiting"], 1)
        self.assertEqual(result["b_queue_hours"], 80)
        self.assertEqual(result["b_starts_8"], 3)
        self.assertEqual(result["b1_first_share"], 0.5)
        self.assertEqual(result["b_completions"], 3)
        self.assertEqual(result["b_completions_8"], 1)
        self.assertEqual(result["b_completions_13"], 1)
        self.assertEqual(result["b_completions_18"], 1)
        self.assertEqual(result["b_completions_per_cycle"], 2)
        self.assertEqual(result["er_wait_mean"], 3)
        self.assertEqual(result["er_unfinished"], 1)
        self.assertEqual(result["completed_cases"], 1)
        self.assertEqual(self.observer.summary(90)["b_completions"], 4)

    def test_naive_totals_unchanged_and_summary_is_flat_json(self):
        from baseline import NaivePlanner
        from benchmark import run_simulation

        baseline = run_simulation(NaivePlanner(), hours=96, seed=42)
        observed = ObservedPlanner(NaivePlanner())
        self.assertEqual(run_simulation(observed, hours=96, seed=42), baseline)
        result = observed.summary(96)
        json.dumps(result, allow_nan=False)
        self.assertTrue(all(v is None or isinstance(v, (int, float)) for v in result.values()))
        self.assertGreater(result["replans"], 0)
        self.assertGreater(result["intake_starts"], 0)
        self.assertEqual(result["referrals"], result["pending_intake"] + result["intake_starts"])
        self.assertEqual(result["b_starts"], result["b_completions"] + result["b_occupied"])
