# Can the promised delivery date improve order prioritization?

**Olist delivery risk · Version 2 · Retrospective development study**

Adding days remaining improved the ranking in all seven development months. I kept Version 2 in research because the data offered little evidence about the short deadlines that prompted the study.

## Why investigate deadlines?

In the July–August 2018 final test, Version 1 missed 194 late August orders shipped within São Paulo state with at most seven days remaining. That finding suggested a new feature. Because the test results informed the idea, I reserved the original test for reporting Version 1 and treated every comparison below as exploratory.

## How I tested the idea

I compared two logistic regressions using identical monthly training windows, preprocessing rules and regularization (C = 0.01). Geo used timing and geography. Geo+days added the natural logarithm of one plus calendar days from approval to the recorded delivery promise. I simulated reviewing the top 10% of eligible orders each month.

| Development period | Review slots | Confirmed late orders found by Geo | Found by Geo+days | Net gain |
|---|---:|---:|---:|---:|
| October 2017–March 2018 | 3,787 | 628 | 768 | +140 |
| June 2018 | 609 | 11 | 22 | +11 |
| **Total** | **4,396** | **639** | **790** | **+151** |

For the first six months, the average monthly share of reviews with confirmed delays rose from 15.925% to 19.459%. Each month had equal weight. The total counts above measure detections. The study did not test whether intervention prevented delays.

## What June revealed

For June, I trained on approvals through April with delivery recorded before June 1. By August 1, 6,068 of 6,094 June orders had known outcomes. Geo+days identified 22 of 51 known delays. Even allowing for the 26 pending outcomes, its precision advantage ranged from 1.314 to 2.627 percentage points. This range covers unresolved outcomes only.

Two limitations drive the decision.

- **Calibration.** Average predicted risk was 6.01% among observed June orders. Only 0.84% arrived late.
- **Short deadlines.** Just 22 of 43,967 development orders had at most seven days remaining, compared with 1,278 of 6,495 in August. Both short-deadline June orders arrived on time. All 11 extra June detections came from longer windows.

## Before operational use

Verify the original promise and geography were available at approval. The export lacks revision history and the study selects eventually delivered orders. Freeze the scoring and review rules, then evaluate on fresh approvals with adequate short-deadline coverage. Report calibration, queue precision and missed delays by deadline and route.
