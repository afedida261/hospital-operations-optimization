"""Planner callbacks for the hospital simulator. Times are in hours."""

from abc import ABC, abstractmethod


class Planner(ABC):
    """Base decisions on callback data and the planner's own history."""

    @abstractmethod
    def plan(self, cases_to_plan, cases_to_replan, simulation_time):
        """Return (case_id, admission_hour) pairs with at least 24 hours' notice."""

    @abstractmethod
    def schedule(self, simulation_time):
        """At 18:00, return (resource_type, start_hour, staffing_count) changes."""

    def report(self, case_id, element, timestamp, resource, lifecycle_state, data=None):
        """Observe a case, task or resource event without modifying it."""
