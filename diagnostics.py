"""Callback-only observations for comparing hospital planners."""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from math import inf

import numpy as np

from planners import Planner
from problems import HealthcareElements as Label
from simulator import EventType


@dataclass(slots=True)
class _Task:
    label: Label
    activated: float
    started: float = inf
    completed: float = inf


@dataclass(slots=True)
class _Case:
    arrival: float
    emergency: bool
    diagnosis: str
    appointment: float = inf
    completed: float = inf
    tasks: dict[int, _Task] = field(default_factory=dict)


def _mean(values):
    return float(sum(values) / len(values)) if values else None


def _p95(values):
    return float(np.percentile(values, 95)) if values else None


class ObservedPlanner(Planner):
    """Forward decisions unchanged and retain timestamps for one simulation."""

    def __init__(self, planner):
        self.planner = planner
        self.cases: dict[int, _Case] = {}
        self.bookings = []

    def plan(self, cases_to_plan, cases_to_replan, simulation_time):
        decisions = self.planner.plan(cases_to_plan, cases_to_replan, simulation_time)
        # A replan does not trigger another ACTIVATE_EVENT.
        self.bookings.extend((simulation_time, case, slot) for case, slot in decisions)
        return decisions

    def schedule(self, simulation_time):
        return self.planner.schedule(simulation_time)

    def report(self, case_id, element, timestamp, resource, lifecycle_state, data=None):
        # The simulator can supply NumPy timestamps. Keep JSON-native numbers
        # internally without changing the arguments passed to the planner.
        self._record(case_id, element, float(timestamp), lifecycle_state)
        args = (case_id, element, timestamp, resource, lifecycle_state)
        return self.planner.report(*args) if data is None else self.planner.report(*args, data)

    def _record(self, case_id, element, timestamp, lifecycle_state):
        if lifecycle_state in (EventType.ACTIVATE_EVENT, EventType.COMPLETE_EVENT):
            if element.label in (Label.PATIENT_REFERAL, Label.EMERGENCY_PATIENT):
                if case_id not in self.cases:
                    self.cases[case_id] = _Case(
                        timestamp, element.label == Label.EMERGENCY_PATIENT,
                        element.data.get("diagnosis") or "",
                    )
            elif element.label == Label.TIME_FOR_INTAKE and lifecycle_state == EventType.COMPLETE_EVENT:
                self.cases[case_id].appointment = timestamp
        elif lifecycle_state == EventType.ACTIVATE_TASK:
            # Complications generate a fresh task ID even if the label repeats.
            self.cases[case_id].tasks[element.id] = _Task(element.label, timestamp)
        elif lifecycle_state == EventType.START_TASK:
            self.cases[case_id].tasks[element.id].started = timestamp
        elif lifecycle_state == EventType.COMPLETE_TASK:
            self.cases[case_id].tasks[element.id].completed = timestamp
        elif lifecycle_state == EventType.COMPLETE_CASE:
            self.cases[case_id].completed = timestamp

    def summary(self, hours):
        """Snapshot through the requested hour, excluding any later callbacks.

        Admission components use the same cohort of patients who started intake.
        Pending intake includes unbooked referrals, future appointments and the
        intake queue. Undefined means, percentiles and shares are JSON null.
        """
        booked = Counter(case for time, case, slot in self.bookings if time <= hours)
        counts = Counter()
        referrals = Counter()
        admitted = defaultdict(list)
        appointment, queue, admission, er_wait = [], [], [], []
        b_tasks = []
        for case_id, case in self.cases.items():
            if case.arrival > hours:
                continue
            counts["completed_cases"] += case.completed <= hours
            if case.emergency:
                counts["er_arrivals"] += 1
                counts["er_unfinished"] += case.completed > hours
                counts["er_b_arrivals"] += case.diagnosis.startswith("B")
            else:
                referrals[case.diagnosis] += 1
                counts["unbooked"] += case_id not in booked
                counts["pending_appointment"] += case.appointment > hours

            for task in case.tasks.values():
                if task.activated > hours:
                    continue
                if task.label == Label.NURSING and case.diagnosis.startswith("B"):
                    b_tasks.append((case, task))
                if task.started > hours:
                    continue
                wait = task.started - case.arrival
                if task.label == Label.INTAKE:
                    appointment.append(case.appointment - case.arrival)
                    queue.append(task.started - case.appointment)
                    admission.append(wait)
                    admitted[case.diagnosis].append(wait)
                elif task.label == Label.ER_TREATMENT:
                    er_wait.append(wait)

        pending = referrals.total() - len(admission)
        result = {
            "referrals": referrals.total(),
            "replans": booked.total() - len(booked),
            "unbooked": counts["unbooked"],
            "pending_appointment": counts["pending_appointment"],
            "pending_intake": pending,
            "intake_waiting": pending - counts["pending_appointment"],
            "intake_starts": len(admission),
            "appointment_mean": _mean(appointment),
            "intake_queue_mean": _mean(queue),
            "admission_mean": _mean(admission),
            "admission_p95": _p95(admission),
            "er_arrivals": counts["er_arrivals"],
            "er_b_arrivals": counts["er_b_arrivals"],
            "er_waiting": counts["er_arrivals"] - len(er_wait),
            "er_wait_mean": _mean(er_wait),
            "er_wait_p95": _p95(er_wait),
            "er_unfinished": counts["er_unfinished"],
            "completed_cases": counts["completed_cases"],
        }
        for ward in ("A", "B"):
            diagnoses = [f"{ward}{i}" for i in range(1, 5)]
            result[f"referrals_{ward.lower()}"] = sum(referrals[d] for d in diagnoses)
            result[f"admission_p95_{ward.lower()}"] = _p95(
                [wait for d in diagnoses for wait in admitted[d]]
            )
            for diagnosis in diagnoses:
                result[f"referrals_{diagnosis.lower()}"] = referrals[diagnosis]
                result[f"admission_p95_{diagnosis.lower()}"] = _p95(admitted[diagnosis])
        result.update(_b_metrics(b_tasks, hours))
        return result


def _b_metrics(tasks, hours):
    """Count all B stays, including emergencies and repeat nursing tasks.

    First-window share uses only elective B starts at hour 8 modulo 72.
    Throughput per cycle includes cycles with all three release windows observed.
    """
    starts, completions = Counter(), Counter()
    waiting = er_waiting = occupied = b1_first = elective_first = 0
    queue_hours = 0.0
    for case, task in tasks:
        queue_hours += min(task.started, hours) - task.activated
        if task.started > hours:
            waiting += 1
            er_waiting += case.emergency
            continue
        window = round(task.started, 8) % 72
        starts[window] += 1
        if window == 8 and not case.emergency:
            elective_first += 1
            b1_first += case.diagnosis == "B1"
        if task.completed > hours:
            occupied += 1
        else:
            completions[round(task.completed, 8)] += 1

    cycles = max(0, int((hours - 18) // 72) + 1)
    released = sum(n for t, n in completions.items() if t < cycles * 72)
    result = {
        "b_waiting": waiting,
        "b_er_waiting": er_waiting,
        "b_occupied": occupied,
        "b_queue_hours": float(queue_hours),
        "b_starts": starts.total(),
        "b_completions": completions.total(),
        "b_completions_per_cycle": released / cycles if cycles else None,
        "b1_first_share": b1_first / elective_first if elective_first else None,
    }
    for window in (8, 13, 18):
        result[f"b_starts_{window}"] = starts[window]
        result[f"b_completions_{window}"] = sum(n for t, n in completions.items() if t % 72 == window)
    return result
