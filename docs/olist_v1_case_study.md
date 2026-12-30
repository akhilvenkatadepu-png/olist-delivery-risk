# Why I rejected a late-delivery model after its final test

**Portfolio case study · Olist Brazilian e-commerce orders · Version 1**

**Decision.** I kept the model out of operational use. With 1,252 simulated reviews across July and August 2018, the frozen model flagged 40 confirmed late orders. A timing-only benchmark flagged 52. Random review at the same monthly capacity would have flagged about 58 on average.

## Business question

At payment approval, could a logistics team prioritize the orders most likely to miss their promised delivery date? I simulated reviewing the highest-scoring 10% of each month's eligible orders. This retrospective monthly exercise measures which orders the model identified. It cannot say whether an intervention would have prevented a delay.

## Design

- I used the [Brazilian E-Commerce Public Dataset by Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) and reconciled nine tables in PostgreSQL. I aggregated order items before joining them to order-level outcomes.
- I defined a late order as one delivered on a calendar date after the recorded estimate. Eligibility required eventual delivery and usable timestamps, so the study excludes cancellations and does not represent all approvals.
- I compared logistic regression and gradient boosting. Six expanding time windows informed regularization and feature selection. The chosen logistic regression used C = 0.01, five timing variables and three geography variables. Calibration was inconsistent, so I retained the raw score for ranking.
- I refit on 77,754 eligible orders approved through May with delivery observed before July 1. I saved coefficients, preprocessing parameters, benchmarks and the scoring policy before the final test.

## What happened on the holdout

| Measure | July | August |
|---|---:|---:|
| Eligible orders | 6,021 | 6,495 |
| Orders reviewed | 602 | 650 |
| Confirmed late orders in review | 19 | 21 |
| Confirmed late orders outside review | 156 | 385 |
| Unresolved orders in review | 3 | 0 |
| Lift among orders with known outcomes | 1.09× | 0.52× |
| ROC AUC | 0.523 | 0.403 |

The primary metric was the average of the two monthly lower bounds on precision. Each month contributed equally. I divided confirmed late orders in each review queue by its capacity. Geography scored **3.193%**, timing alone **4.061%**, and random review **4.579%**. Even the geography model's upper bound of 3.443% fell short of both benchmarks. These bounds address pending deliveries only.

## Why the ranking failed

In training, interstate orders were late more often than same-state orders, 9.26% versus 4.28%. In August the pattern reversed, 3.02% versus 10.31%. The model allocated all 650 August reviews to interstate orders. It missed every one of the 298 late same-state orders.

One group accounted for **194 of 385 August misses**. These were same-state orders going to São Paulo with at most seven calendar days remaining at approval. Their average score was 4.43% and their observed late rate was 17.17% (194 of 1,130). None entered the review queue.

### Separating route mix from late rates

For each route I grouped orders by days remaining at approval, using 0–7, 8–14, 15–21 and 22+ days. In August, 43.13% of same-state orders had at most seven days, versus 0.89% of interstate orders. Excluding mixed routes, I split the same-state minus interstate gap into two descriptive components.

| August comparison | Percentage points |
|---|---:|
| Differences in how orders were distributed across the four windows | +6.389 |
| Differences in late rates within those windows | +0.908 |
| Total difference | +7.297 |

For each band, the mix term multiplies the difference in route shares by the mean late rate. The within-band term multiplies the mean route share by the difference in late rates. Summing across bands gives the observed gap. The mix term accounts for 87.6% of the August gap under this decomposition. This share applies to the August cross-section only. It does not establish causation or explain 87.6% of individual prediction errors.

## Next experiment and safeguards

I would compare matched models with and without the calendar days remaining to the original promise. This feature is valid for operational use only if the timestamp is available at scoring and its original version can be reproduced. The static export alone cannot verify the history of changes. Seller and destination states need the same availability checks.

The July and August results informed this hypothesis. They remain the final test for Version 1. A revised model needs separate, previously unseen orders with mature outcomes. Monitoring should track the share of short promises, route coverage in the review queue, missed deliveries, and precision relative to random review over time.

## Reproduction

The project reports are `stage5d_temporal_cv.txt`, `stage5e_calibration.txt`, `stage5f_freeze.txt`, `stage5g_holdout.txt`, `stage6a_error_analysis.txt` and `stage6b_overlap.txt`. The model SHA-256 recorded in the freeze and evaluation reports is `34ebd064933c6fd4b4142ebae9c43098f40f7326643446133718afc2202642ee`.
