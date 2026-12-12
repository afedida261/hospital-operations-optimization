# Hospital admission planning and staffing

Flow books elective admissions and schedules staff for a simulated hospital where emergencies have priority. The planner gives patients at least 24 hours' notice and keeps every confirmed appointment. It bases each decision on the published roster, its own bookings and events reported by the simulator.

[One-page report](One-page.pdf) · [Planner](admission.py) · [Annual results](results.csv)

## Results

In a 365-day simulation with seed 43, Flow reduced all four measures relative to the naive baseline. Its **weighted score was 20.17% lower**. The largest improvement came from avoiding changes to confirmed appointments.

| Measure | Naive baseline | Flow | Change |
|---|---:|---:|---:|
| Admission wait (total hours) | 287,417.33 | 249,445.37 | −13.21% |
| In-hospital wait (total hours) | 3,002,627.64 | 2,960,515.98 | −1.40% |
| Nervousness | 2,937,963 | 35,280 | −98.80% |
| Personnel cost | 733,485 | 714,853 | −2.54% |

The [simulator's evaluation](problems.py#L618) penalizes short-notice changes and admissions still pending at year-end through the nervousness measure. Personnel cost includes scheduled hours, late additions and overtime. Each change is the percentage difference from the baseline. The score gives personnel cost three times the weight of each other measure.

```text
change = 100 × (Flow − baseline) / baseline
score  = (admission change + hospital change + nervousness change + 3 × cost change) / 6
```

**How consistent were the results?** The reference year was used during policy selection. Across ten additional years simulated independently with seeds 100–109, Flow reduced admission wait, nervousness and cost in all ten and improved all four measures in five. Mean in-hospital waiting fell by 3.10%, with a 95% confidence interval from −13.61% to +7.42% across paired percentage changes. The evidence for that measure is inconclusive. Identical starting seeds can yield different patient histories because event order affects random draws.

## How the planner works

### Booking admissions

[FlowPlanner](admission.py) considers the longest-waiting referrals first. It scans whole hours starting at least 24 hours ahead. Each hour can take at most one booking above the number of staffed intake desks, and every overlapping three-hour window must stay within its total staffed desk-hours.

For example, two desks working for three hours can accept six bookings. A schedule of three, two and one fits that window. Three, two and two would exceed capacity. The planner checks adjacent windows before accepting a slot.

The [nursing forecast](nursing.py) estimates whether a patient could start nursing at the first bed release in a 72-hour cycle. When observed outcomes support it, Flow can leave an earlier slot available for a short stay by offering a longer-stay patient a later initial appointment. It limits this delay to six hours per patient and budgets one hour per referral over a rolling week. No such delays occurred in the reference year.

### Scheduling resources

At 18:00 each day the planner publishes a 24-hour staffing block starting 158 hours later. All 30 beds in ward A and 40 beds in ward B remain available. The following shift pattern applies after the initial period of full staffing.

| Resource | Schedule |
|---|---|
| Intake desks | Weekdays 08:00–18:00 use four desks, then two until 23:00. Saturdays 08:00–23:00 use two. One desk covers all other hours. |
| Operating rooms | Weekdays 08:00–18:00 use five rooms, then two until 23:00. One room covers all other hours. |
| Emergency practitioners | Five work from 06:00 to 20:00 and nine cover the overnight peak. |

## Run locally

The project uses Python 3.12 and generates synthetic cases locally. The [hospital model](problems.py), [discrete-event simulator](simulator.py) and [naive reference policy](baseline.py) are based on the 2025 Business Process Optimization project.

To inspect the saved annual comparison with just the Python standard library, run `python benchmark.py --recorded`.

For live simulations, create a virtual environment with `python -m venv .venv`. Activate it with `.\.venv\Scripts\Activate.ps1` in PowerShell or `source .venv/bin/activate` on macOS or Linux.

```sh
python -m pip install -r requirements.txt
python -m unittest -v
python benchmark.py --days 14
python benchmark.py --jobs 2
```

The last command runs the full 8,760-hour comparison on seed 43. Allow several minutes. Use `python admission.py` to run Flow alone without fixing a seed. Add `--diagnostics` to a live benchmark for queue lengths, admissions, bed occupancy and waiting-time percentiles collected from [event callbacks](diagnostics.py).

To repeat the ten-year check, run the following command. Adjust `--jobs` to control how many simulations run in parallel.

```sh
python benchmark.py --seeds 100 101 102 103 104 105 106 107 108 109 --jobs 4
```
