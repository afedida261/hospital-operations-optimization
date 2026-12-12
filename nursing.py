"""Estimate the chance of starting B nursing at the first release of a cycle."""

from collections import Counter, deque
from math import sqrt
from statistics import NormalDist, fmean, pstdev


CYCLE = 72
WINDOWS = (8, 13, 18)
NORMAL = NormalDist()


class NursingForecast:
    """Learn only from reports and our own bookings. Score each first start once."""

    def __init__(self):
        self.now = 0
        self.diagnosis = {}
        self.queued, self.emergency, self.occupied = set(), set(), {}
        self.slots, self.intake = {}, {}
        self.intake_wait = deque(maxlen=128)
        # False = direct nursing, True = surgery before nursing.
        self.path = {surgery: deque(maxlen=128) for surgery in (False, True)}
        self.quick_release = {short: deque(maxlen=128) for short in (False, True)}
        self.counts = Counter()
        self.predictions, self.proposals = {}, {}
        self.recent = deque(maxlen=160)
        self.scored = self.correct = self.suggestions = 0
        self.loss = self.reference_loss = 0.0

    def report(self, case_id, element, timestamp, resource, lifecycle_state, data=None):
        self.now = timestamp
        event = getattr(lifecycle_state, "name", lifecycle_state)
        if event == "COMPLETE_CASE":
            self.diagnosis.pop(case_id, None)
            self.slots.pop(case_id, None)
            self.intake.pop(case_id, None)
            self.predictions.pop(case_id, None)
            self.proposals.pop(case_id, None)
            return
        if element is None:
            return
        diagnosis = (getattr(element, "data", None) or {}).get("diagnosis")
        if diagnosis in ("B1", "B2", "B3", "B4"):
            self.diagnosis[case_id] = diagnosis
        dx = self.diagnosis.get(case_id)
        if not dx:
            return
        if element.label == "intake" and event == "START_TASK":
            if case_id in self.slots:
                self.intake[case_id] = timestamp
                self.intake_wait.append(timestamp - self.slots[case_id])
        if element.label != "nursing":
            return

        em = element.case_type == "EM"
        queue = self.emergency if em else self.queued
        cycle, hour = divmod(round(timestamp, 6), CYCLE)
        if event == "ACTIVATE_TASK":
            queue.add(case_id)
            if em:
                self.counts[cycle, "emergency"] += 1
            self.slots.pop(case_id, None)
            if case_id in self.intake:
                self.path[dx in ("B3", "B4")].append(timestamp - self.intake.pop(case_id))
        elif event == "START_TASK":
            queue.discard(case_id)
            self.occupied[case_id] = timestamp
            if hour in WINDOWS:
                self.counts[cycle, hour] += 1
                if not em:
                    self.counts[cycle, hour, "elective"] += 1
            if case_id in self.predictions:
                p, reference = self.predictions.pop(case_id)
                actual = int(hour == WINDOWS[0])
                loss, baseline = (p - actual) ** 2, (reference - actual) ** 2
                self.recent.append((loss, baseline))
                self.loss += loss
                self.reference_loss += baseline
                self.correct += (p >= 0.5) == actual
                self.scored += 1
        elif event == "COMPLETE_TASK":
            start = self.occupied.pop(case_id, None)
            if not em and start is not None and round(start, 6) % CYCLE == WINDOWS[0]:
                self.quick_release[dx == "B1"].append(round(timestamp - start, 6) <= 10)

    def _forecast(self, case_id, slot, delay=0):
        """Return (first-window probability, historical rate, B1 arrivals/hour)."""
        dx = self.diagnosis.get(case_id)
        current = int(self.now // CYCLE)
        # Discard startup and partial cycles. Include windows with zero starts.
        cycles = range(max(1, current - 8), current)
        if not dx or len(cycles) < 3 or min(map(len, self.path.values())) < 5:
            return None

        def average(*keys):
            return fmean(self.counts[c, *keys] for c in cycles)

        loads = [sum(self.counts[c, h, "elective"] for h in WINDOWS) for c in cycles]
        throughput = fmean(loads)
        if not throughput:
            return None
        reference = average(WINDOWS[0], "elective") / throughput
        short_rate = average("B1") / CYCLE
        # A large backlog makes the cycle of service too uncertain to target.
        if len(self.queued) >= 4 * throughput or len(self.occupied) < 40:
            return reference, reference, short_rate

        wait = fmean(self.intake_wait)
        lag = {surgery: fmean(samples) for surgery, samples in self.path.items()}
        ready = slot + wait + lag[dx in ("B3", "B4")]
        ahead = sum(self.intake.get(cid, booked + wait) + lag[self.diagnosis[cid] in ("B3", "B4")]
                    <= ready for cid, booked in self.slots.items())
        # Include future bookings that can overtake this case during a delay.
        rank = len(self.queued) + ahead + 0.5 + delay * average("booked") / CYCLE
        horizon = rank / throughput
        spread = max(3, pstdev(loads)) * sqrt(1 + horizon)
        demand = len(self.emergency)
        emergency_rate = average("emergency") / CYCLE
        capacity = {hour: average(hour) for hour in WINDOWS}
        previous = self.now
        served = cumulative = first = 0.0
        for c in range(current, current + 6):
            for hour in WINDOWS:
                release = c * CYCLE + hour
                if release <= self.now:
                    continue
                demand += (release - previous) * emergency_rate
                previous = release
                served += max(0, capacity[hour] - demand)
                demand = max(0, demand - capacity[hour])
                # Probability that the queue reaches this rank in this window.
                reached = NORMAL.cdf((served - rank) / spread)
                if hour == WINDOWS[0] and ready <= release:
                    first += reached - cumulative
                cumulative = reached
        # Shrink toward the observed mix as queue and emergency uncertainty grow.
        confidence = max(0, 0.9 - horizon / 4)
        return reference + confidence * (first - reference), reference, short_rate

    def delay_for(self, case_id, earliest, max_delay):
        """Suggest the smallest useful delay. Calendar and fairness stay with the caller."""
        if (max_delay <= 0 or self.diagnosis.get(case_id) not in ("B2", "B3", "B4")
                or len(self.recent) < 40 or min(map(len, self.quick_release.values())) < 10):
            return 0
        # Require both an observed turnover benefit and better recent predictions
        # than simply guessing the historical first-window share at booking.
        if fmean(self.quick_release[True]) - fmean(self.quick_release[False]) < 0.3:
            return 0
        if sum(loss for loss, _ in self.recent) >= 0.95 * sum(base for _, base in self.recent):
            return 0
        estimate = self._forecast(case_id, earliest)
        if estimate is None or estimate[0] < 0.65:
            return 0
        initial, _, short_rate = estimate
        for delay in range(1, max_delay + 1):
            if delay * short_rate < 1:
                continue
            later, _, _ = self._forecast(case_id, earliest + delay, delay)
            if initial - later >= 0.15:
                self.proposals[case_id] = earliest
                self.suggestions += 1
                return delay
        return 0

    def book(self, case_id, slot):
        """Save the prediction for the slot actually booked, including fallback."""
        if case_id not in self.diagnosis:
            return
        delay = slot - self.proposals.pop(case_id, slot)
        estimate = self._forecast(case_id, slot, delay)
        if estimate is not None:
            self.predictions[case_id] = estimate[:2]
        self.slots[case_id] = slot
        cycle = int(self.now // CYCLE)
        self.counts[cycle, "booked"] += 1
        if self.diagnosis[case_id] == "B1":
            self.counts[cycle, "B1"] += 1

    def summary(self):
        n = max(1, self.scored)
        return {
            "forecast_scored": self.scored,
            "forecast_pending": len(self.predictions),
            "forecast_accuracy": self.correct / n,
            "forecast_brier": self.loss / n,
            "forecast_reference_brier": self.reference_loss / n,
            "forecast_suggestions": self.suggestions,
            "forecast_queued": len(self.queued),
            "forecast_emergency_queued": len(self.emergency),
            "forecast_occupied": len(self.occupied),
        }
