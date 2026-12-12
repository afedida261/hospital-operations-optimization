"""Compare Flow with the naive baseline on the same simulation horizon and seeds."""

import argparse
import csv
import json
import random
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import mean, stdev

METRICS = {
    "waiting_time_for_admission": "Admission wait (h)",
    "waiting_time_in_hospital": "In-hospital wait (h)",
    "nervousness": "Nervousness",
    "personnel_cost": "Personnel cost",
}
ANNUAL_SEED = 43


def score(flow, naive):
    changes = {}
    for key in METRICS:
        if naive[key] == 0:
            if flow[key] != 0:
                raise ValueError(f"Zero baseline for {key}. Try a longer simulation.")
            changes[key] = 0.0
        else:
            changes[key] = 100 * (flow[key] - naive[key]) / naive[key]
    weighted = (sum(changes.values()) + 2 * changes["personnel_cost"]) / 6
    return changes, weighted


def run_simulation(planner, *, hours, seed):
    import numpy as np
    from problems import HealthcareProblem
    from simulator import Simulator

    random.seed(seed)
    np.random.seed(seed)
    result = Simulator(planner, HealthcareProblem()).run(hours)
    return {k: float(v) for k, v in result.items()}


def simulate(job):
    from admission import FlowPlanner
    from baseline import NaivePlanner
    from diagnostics import ObservedPlanner

    name, days, seed = job
    planner = FlowPlanner() if name == "Flow" else NaivePlanner()
    observer = ObservedPlanner(planner)
    totals = run_simulation(observer, hours=days * 24, seed=seed)
    details = observer.summary(days * 24)
    if name == "Flow":
        details.update(planner.summary())
    return totals, details


def recorded():
    with Path(__file__).with_name("results.csv").open(newline="") as stream:
        return {row["policy"]: {k: float(row[k]) for k in METRICS}
                for row in csv.DictReader(stream)}


def report(runs, days, seed):
    naive, flow = runs["Naive"], runs["Flow"]
    changes, weighted = score(flow, naive)
    print(f"\n{days} days, seed {seed}")
    print(f"{'Metric':24} {'Naive':>14} {'Flow':>14} {'Change':>10}")
    for key, label in METRICS.items():
        print(f"{label:24} {naive[key]:14,.2f} {flow[key]:14,.2f} {changes[key]:+9.2f}%")
    print(f"Weighted change: {weighted:+.2f}%")
    print(f"All four lower: {all(value < 0 for value in changes.values())}")
    return changes, weighted


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recorded", action="store_true", help="Read the annual results from results.csv")
    parser.add_argument("--days", type=int, default=365)
    parser.add_argument("--seeds", type=int, nargs="+", default=[ANNUAL_SEED])
    parser.add_argument("--jobs", type=int, default=1, help="Number of parallel simulations")
    parser.add_argument("--diagnostics", action="store_true", help="Print queue and staffing details")
    args = parser.parse_args()
    if args.recorded:
        if args.days != 365 or args.seeds != [ANNUAL_SEED] or args.diagnostics:
            parser.error("Recorded results contain only annual totals for seed 43")
        report(recorded(), 365, ANNUAL_SEED)
        return
    if args.days <= 0 or args.jobs <= 0 or any(not 0 <= s < 2**32 for s in args.seeds):
        parser.error("Use positive days and jobs, and unsigned 32-bit seeds")

    seeds = list(dict.fromkeys(args.seeds))
    jobs = [(name, args.days, seed) for seed in seeds for name in ("Naive", "Flow")]
    if args.jobs == 1:
        results = list(map(simulate, jobs))
    else:
        with ProcessPoolExecutor(max_workers=min(args.jobs, len(jobs))) as pool:
            results = list(pool.map(simulate, jobs))
    comparisons = []
    for i, seed in enumerate(seeds):
        (naive, base_details), (flow, flow_details) = results[2 * i:2 * i + 2]
        comparisons.append(report({"Naive": naive, "Flow": flow}, args.days, seed))
        if args.diagnostics:
            print(json.dumps({"Naive": base_details, "Flow": flow_details}, indent=2))
    if len(seeds) > 1:
        from scipy.stats import t

        wins = sum(all(v < 0 for v in changes.values()) for changes, _ in comparisons)
        print(f"\nAll four lower on {wins}/{len(seeds)} seeds")
        print("Mean percentage change and 95% confidence interval")
        factor = t.ppf(0.975, len(seeds) - 1) / len(seeds)**0.5
        for key, label in METRICS.items():
            values = [c[key] for c, _ in comparisons]
            avg, radius = mean(values), factor * stdev(values)
            print(f"{label:24} {avg:+9.2f}% [{avg - radius:+.2f}%, {avg + radius:+.2f}%]")
        print(f"Mean weighted change: {mean(w for _, w in comparisons):+.2f}%")


if __name__ == "__main__":
    main()
