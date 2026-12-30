# Olist delivery risk

**Could a logistics team catch more late orders by reviewing the highest-risk 10% each month?**

I tested that decision on 12,516 Olist orders approved in July and August 2018. The frozen model found **40 confirmed delays in 1,252 review slots**. Random review would have found about **58** on average. I rejected the model for operational use and investigated which orders it missed.

[Read the case study](docs/olist_v1_case_study.md) · [Check the holdout results](reports/stage5g_holdout.txt) · [Explore the follow-up study](docs/olist_v2_case_study.md) · [Reproduce the analysis](docs/REPRODUCING.md)

![Dashboard showing the frozen evaluation and its review queue](docs/images/evaluation.png)

## How the ranking performed

| Review policy | Confirmed delays found | Monthly precision at 10%, lower bound | Upper bound |
|---|---:|---:|---:|
| Frozen logistic regression with timing and geography | 40 | 3.193% | 3.443% |
| Timing only | 52 | 4.061% | 4.227% |
| Random review, expected | 58.13 | 4.579% | 4.728% |

Each month gets equal weight. The lower bound counts only confirmed late orders in the queue. The upper bound counts every unresolved order in the queue as late. Even under that favorable assumption, the frozen model fell short of both benchmarks. The bounds describe unresolved deliveries, not sampling uncertainty. Fractional counts reflect proportional allocation of ties.

### What went wrong in August

During training, same-state orders had a lower late rate than interstate orders. In August that pattern reversed. The model assigned all **650** reviews to interstate orders and missed all **298** late same-state orders. One group accounted for 194 of the 385 misses. These were orders shipping within São Paulo state with seven days or fewer remaining until the promised date.

- [Error analysis](reports/stage6a_error_analysis.txt) and [route comparison](reports/stage6b_overlap.txt) examine how the mix of delivery deadlines changed.
- [Monitoring replay](docs/images/monitoring.png) shows why a queue coverage check matters. In a broader August simulation, 2,955 scored same-state orders received zero of 661 slots. The score distribution moved by 0.0606, below the illustrative alert threshold of 0.10. These checks were designed after the failure. The simulation and the final evaluation use different populations.
- [Follow-up research](docs/images/research.png) adds days remaining to the model. Across seven development months it identified 790 confirmed delays versus 639 in the same 4,396 slots. The idea came from examining the holdout. Only 22 of 43,967 development orders had short deadlines. **V2 needs new data and remains research-only.**

## Run the local demo

With Docker Compose and a Linux engine, run from the repository root. The initial build downloads images and Python packages. The demo uses four bundled aggregate reports.

~~~sh
docker compose -f compose.stage11.yaml up -d --build --wait
~~~

Open the [dashboard](http://127.0.0.1:18510/) or the [FastAPI console](http://127.0.0.1:18059/). In **Monitoring replay**, select August, inspect the review allocation, then reveal the delayed outcomes. The API serves historical evidence only. There is no live prediction endpoint.

~~~sh
docker compose -f compose.stage11.yaml down
~~~

For a tested startup with health checks and both test suites, follow the [Windows Docker guide](docs/STAGE11_DOCKER.md). The [original run log](docs/verification/stage11_docker_checks.txt) records the results. For an offline review, open the [training](reports/olist_training_review.html), [holdout](reports/olist_holdout_review.html) or [monitoring](reports/olist_monitoring_replay.html) HTML file in a browser after downloading the repository.

## How the study was built

| Step | Implementation and evidence |
|---|---|
| Data quality | [PostgreSQL scripts](sql/) reconcile 1,550,922 rows from nine files, including 99,441 orders. [Staging checks](reports/stage24b.txt) validate the 96,394 eligible orders and one-row-per-order grain. |
| Time and labels | Risk is assessed at payment approval. A delivery is late if its calendar date is after the recorded estimate. [Training analysis](reports/stage3c_statistics.txt) separates pending outcomes from known labels. |
| Model selection | [Six expanding windows](reports/stage5d_temporal_cv.txt), [tree comparisons](reports/stage5c_trees.txt) and [calibration checks](reports/stage5e_calibration.txt) informed the ranking policy. I refit on 77,754 orders and [froze the coefficients and evaluation rules](models/stage5f_frozen.json) before testing. |
| Reproduction | [MLflow import](scripts/run_stage7a.py) records archived experiments locally. [Python tests](tests/) check scoring, tie handling, outcome bounds, API responses and dashboard interactions. |
| Application | [FastAPI](src/api/) reads aggregate reports. [Streamlit](dashboard/stage10/) requests them over HTTP. [Docker Compose](compose.stage11.yaml) starts both services locally. |

**Scope.** This is a retrospective portfolio study using the [Brazilian E-Commerce Public Dataset by Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce). The evaluation selects eventually delivered orders and simulates a monthly queue. The export cannot establish whether every geography value or promised date was unchanged since approval. The study measures detections. It does not establish prevented delays or savings. Raw data and customer-level exports are excluded.
