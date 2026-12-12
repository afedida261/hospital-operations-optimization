"""Naive reference policy from the Business Process Optimization simulator."""

from planners import Planner
from problems import ResourceType


class NaivePlanner(Planner):
    def __init__(self):
        self.replanned_patients = set()

    def plan(self, cases_to_plan, cases_to_replan, simulation_time):
        first = round(simulation_time + 48)
        revised = round(simulation_time + 24 + 0.5)
        decisions = [(cid, first) for cid in cases_to_plan]
        for cid in cases_to_replan:
            if cid not in self.replanned_patients:
                decisions.append((cid, revised))
                self.replanned_patients.add(cid)
        return decisions

    def schedule(self, simulation_time):
        # Friday evening levels continue through the weekend.
        if simulation_time % 168 // 24 >= 5:
            return []
        day, night = simulation_time + 158, simulation_time + 168
        return [
            (ResourceType.OR, day, 5),
            (ResourceType.A_BED, day, 30),
            (ResourceType.B_BED, day, 40),
            (ResourceType.INTAKE, day, 4),
            (ResourceType.ER_PRACTITIONER, day, 9),
            (ResourceType.OR, night, 1),
            (ResourceType.INTAKE, night, 1),
        ]
