"""One booking per referral, with optional forecasting of B nursing demand."""

from collections import Counter, deque
from dataclasses import dataclass
from math import ceil

from planners import Planner

WEEK = 168
FIRST_SHIFT = 18 + 158  # The hospital starts with every resource on duty.


@dataclass(frozen=True)
class FlowParams:
    notice: int = 24
    evening_intake: int = 2
    saturday_intake: int = 2
    evening_or: int = 2
    quiet_er: int = 5
    max_delay: int = 6

    def __post_init__(self):
        if not 24 <= self.notice < WEEK or not 0 <= self.max_delay <= 24:
            raise ValueError("Notice must be 24–167 hours and discretionary delay 0–24 hours")
        for count, limit in ((self.evening_intake, 4), (self.saturday_intake, 4),
                             (self.evening_or, 5), (self.quiet_er, 9)):
            if not 1 <= count <= limit:
                raise ValueError("Staffing outside resource limits")


class FlowPlanner(Planner):
    """Schedule from the published shifts and the planner's own event history."""

    def __init__(self, params: FlowParams = FlowParams()):
        from nursing import NursingForecast

        self.p = params
        self.forecast = NursingForecast()
        self.arrivals = {}
        self.booked = Counter()
        self.delays = deque()
        self.delay_hours = 0
        self.delayed = 0
        self.total_delay = 0

    def report(self, case_id, element, timestamp, resource, lifecycle_state, data=None):
        event = getattr(lifecycle_state, "name", lifecycle_state)
        if event == "CASE_ARRIVAL":
            self.arrivals[case_id] = timestamp
        elif event == "COMPLETE_CASE":
            self.arrivals.pop(case_id, None)
        self.forecast.report(case_id, element, timestamp, resource, lifecycle_state, data)

    def _intake(self, hour):
        if hour < FIRST_SHIFT:
            return 4
        day, clock = divmod(hour % WEEK, 24)
        if day < 5 and 8 <= clock < 18:
            return 4
        if day == 5 and 8 <= clock < 23:
            return self.p.saturday_intake
        if day < 5 and 18 <= clock < 23:
            return self.p.evening_intake
        return 1

    def schedule(self, simulation_time):
        """Commit the next 08:00–08:00 block with 158 hours of notice."""
        from problems import ResourceType as R

        t = int(simulation_time)
        start = t + 158
        weekday = start % WEEK < 120
        # Both wards stay at the initial maximum.
        changes = [
            (R.OR, start, 5 if weekday else 1),
            (R.OR, start + 10, self.p.evening_or if weekday else 1),
            (R.OR, start + 15, 1),
            (R.ER_PRACTITIONER, start, self.p.quiet_er),
            (R.ER_PRACTITIONER, start + 12, 9),
            (R.ER_PRACTITIONER, start + 22, self.p.quiet_er),
        ]
        for hour in (start, start + 10, start + 15):
            changes.append((R.INTAKE, hour, self._intake(hour)))

        return changes

    def _available(self, hour):
        # One booking above the desk count can fit if every overlapping
        # three-hour window has at least one free desk-hour.
        if self.booked[hour] >= self._intake(hour) + 1:
            return False
        return all(
            sum(self._intake(h) - self.booked[h] for h in range(start, start + 3)) > 0
            for start in range(hour - 2, hour + 1)
        )

    def plan(self, cases_to_plan, cases_to_replan, simulation_time):
        # Existing commitments are never changed. Compute slots on demand,
        # including the first morning before the first schedule callback.
        now = simulation_time
        first = ceil(now + self.p.notice)
        end = first + WEEK
        while self.delays and self.delays[0][0] <= now - WEEK:
            self.delay_hours -= self.delays.popleft()[1]

        decisions = []
        for cid in sorted(cases_to_plan, key=lambda c: self.arrivals.get(c, now)):
            while first < end and not self._available(first):
                first += 1
            if first == end:
                break

            # At most one discretionary hour per referral over the last week.
            budget = max(0, len(self.delays) + 1 - self.delay_hours)
            limit = min(self.p.max_delay, budget, end - first - 1)
            slot = first
            if limit:
                delay = self.forecast.delay_for(cid, first, limit)
                if 0 < delay <= limit:
                    slot = next((h for h in range(first + delay, first + limit + 1)
                                 if self._available(h)), first)

            self.booked[slot] += 1
            self.delays.append((now, slot - first))
            self.delay_hours += slot - first
            self.total_delay += slot - first
            self.delayed += int(slot > first)
            self.forecast.book(cid, slot)
            decisions.append((cid, slot))
        return decisions

    def summary(self):
        return {
            **self.forecast.summary(),
            "delayed": self.delayed,
            "delay_hours": self.total_delay,
        }


if __name__ == "__main__":
    from problems import HealthcareProblem
    from simulator import Simulator

    planner = FlowPlanner()
    problem = HealthcareProblem()
    simulator = Simulator(planner, problem)
    result = simulator.run(365 * 24)
    print(result)
