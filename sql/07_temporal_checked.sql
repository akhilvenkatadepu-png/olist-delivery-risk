-- =====================================================================
-- 07_temporal_checked.sql
-- Stage 3A — Temporal coverage and ML split planning (diagnostics only)
--
-- READ-ONLY. SELECT statements only: no CREATE, DROP, DELETE, UPDATE,
-- INSERT, ALTER or TRUNCATE. No models, no feature engineering, no
-- splits are created. Safe to run any number of times.
--
-- Run from the project root:
--   psql -h localhost -p 5432 -U olist_dev -d olist_delivery_risk \
--        -P pager=off -v ON_ERROR_STOP=1 \
--        -f sql/07_temporal_checked.sql
--
-- POPULATION AND PREDICTION INSTANT:
--   * All statements 1-6 use staging.order_modeling_population
--     (Strategy E primary population, 96,394 orders) unless a section
--     explicitly uses staging.stg_orders / staging.order_quality_flags
--     for maturity diagnostics.
--   * The prediction timestamp is order_approved_at. Chronological
--     partitions are cut on approval CALENDAR DAYS so that one approval
--     day never straddles two partitions.
--
-- HOLDOUT PROTECTION (binding for this file):
--   * The binary target is never referenced. No target rates are reported
--     for any candidate validation or test partition, and no target
--     relationships by customer state, seller, product, price, freight
--     or any other predictor are computed.
--   * Boundaries are volume/calendar driven only — never optimised
--     against the target. No random splitting.
--
-- CAVEAT: the maximum observed delivery timestamp is NOT assumed to be
-- the verified dataset extraction date. Recent approval months may be
-- right-censored; treat maturity findings as hypotheses to verify.
-- =====================================================================

-- ---------------------------------------------------------------------
-- 1. Population reconciliation
-- ---------------------------------------------------------------------
SELECT
    count(*)                                            AS primary_population_rows,
    count(DISTINCT p.order_id)                          AS distinct_order_ids,
    count(*) FILTER (WHERE p.order_approved_at IS NULL) AS orders_missing_approval,
    min(p.order_purchase_timestamp)                     AS earliest_purchase_timestamp,
    max(p.order_purchase_timestamp)                     AS latest_purchase_timestamp,
    min(p.order_approved_at)                            AS earliest_approval_timestamp,
    max(p.order_approved_at)                            AS latest_approval_timestamp,
    min(p.order_estimated_delivery_date)                AS earliest_estimated_delivery_date,
    max(p.order_estimated_delivery_date)                AS latest_estimated_delivery_date,
    CASE WHEN count(*) = 96394 AND count(DISTINCT p.order_id) = 96394
               AND count(p.order_approved_at) = 96394 THEN 'PASS'
         ELSE 'REVIEW' END AS population_check
FROM staging.order_modeling_population p;

-- ---------------------------------------------------------------------
-- 2. Monthly coverage by approval month (zero-order months included
--    via generate_series; cumulative shares drive split candidate C)
-- ---------------------------------------------------------------------
WITH pop AS (
    SELECT p.order_id,
           p.order_approved_at,
           date_trunc('month', p.order_approved_at)::date AS approval_month
    FROM staging.order_modeling_population p
),
bounds AS (
    SELECT min(approval_month) AS first_month,
           max(approval_month) AS last_month,
           count(*)            AS total_orders
    FROM pop
),
calendar_months AS (
    SELECT generate_series(b.first_month, b.last_month,
                           interval '1 month')::date AS month_start
    FROM bounds b
),
observed AS (
    SELECT approval_month                        AS month_start,
           count(*)                              AS orders,
           count(DISTINCT (order_approved_at)::date) AS active_approval_days,
           min((order_approved_at)::date)        AS first_approval_date,
           max((order_approved_at)::date)        AS last_approval_date
    FROM pop
    GROUP BY approval_month
),
coverage AS (
    SELECT m.month_start,
           (date_trunc('month', m.month_start + interval '1 month')::date
                - m.month_start)                    AS calendar_days_in_month,
           COALESCE(o.orders, 0)                    AS orders,
           COALESCE(o.active_approval_days, 0)      AS active_approval_days,
           o.first_approval_date,
           o.last_approval_date
    FROM calendar_months m
    LEFT JOIN observed o ON o.month_start = m.month_start
)
SELECT
    c.month_start                                   AS approval_month,
    c.orders,
    round(100.0 * c.orders
          / NULLIF(b.total_orders, 0), 3)           AS pct_of_population,
    sum(c.orders) OVER (ORDER BY c.month_start
                        ROWS BETWEEN UNBOUNDED PRECEDING
                                 AND CURRENT ROW)   AS cumulative_orders,
    round(100.0 * sum(c.orders) OVER (ORDER BY c.month_start
                        ROWS BETWEEN UNBOUNDED PRECEDING
                                 AND CURRENT ROW)
          / NULLIF(b.total_orders, 0), 3)           AS cumulative_pct,
    c.first_approval_date,
    c.last_approval_date,
    c.active_approval_days,
    c.calendar_days_in_month,
    round(100.0 * c.active_approval_days
          / NULLIF(c.calendar_days_in_month, 0), 3) AS active_day_coverage_pct
FROM coverage c
CROSS JOIN bounds b
ORDER BY c.month_start;

-- ---------------------------------------------------------------------
-- 3. Weekly coverage, Monday through Sunday. No observations on a day
-- does not establish that records are missing. Distinguish sparse interior
-- weeks from the first and last weeks of the observed approval range.
WITH weekly AS (
    SELECT date_trunc('week', order_approved_at)::date AS week_start,
           count(*) AS orders, count(DISTINCT order_approved_at::date) AS active_days,
           min(order_approved_at::date) AS first_approval,
           max(order_approved_at::date) AS last_approval
    FROM staging.order_modeling_population
    WHERE order_approved_at IS NOT NULL
    GROUP BY 1
), bounds AS (
    SELECT min(week_start) AS first_week, max(week_start) AS last_week,
           min(first_approval) AS first_day, max(last_approval) AS last_day
    FROM weekly
), weeks AS (
    SELECT generate_series(first_week::timestamp, last_week::timestamp,
                           interval '1 week')::date AS week_start,
           first_week, last_week, first_day, last_day
    FROM bounds
)
SELECT c.week_start, c.week_start + 6 AS week_end,
       coalesce(w.orders, 0) AS orders, coalesce(w.active_days, 0) AS active_days,
       w.first_approval, w.last_approval,
       (c.week_start = c.first_week AND c.first_day > c.week_start) AS partial_start,
       (c.week_start = c.last_week AND c.last_day < c.week_start + 6) AS partial_end,
       CASE WHEN w.orders IS NULL THEN 'no approvals'
            WHEN w.active_days < 7 THEN 'some days inactive'
            ELSE 'seven active days' END AS activity
FROM weeks c LEFT JOIN weekly w USING (week_start)
ORDER BY c.week_start;

-- 4. Data maturity and censoring (DIAGNOSTIC — uses stg_orders and
--    order_quality_flags; NOT a modelling population)
-- ---------------------------------------------------------------------
WITH approved_orders AS (
    SELECT
        o.order_id,
        date_trunc('month', o.order_approved_at)::date AS approval_month,
        o.order_status,
        (o.order_delivered_customer_date IS NULL) AS missing_actual_delivery,
        f.primary_model_eligible
    FROM staging.stg_orders o
    JOIN staging.order_quality_flags f
      ON f.order_id = o.order_id          -- unique on both sides
    WHERE o.order_approved_at IS NOT NULL
)
SELECT
    a.approval_month,
    count(*)                                                 AS approved_orders,
    count(*) FILTER (WHERE a.order_status = 'delivered')     AS delivered_orders,
    count(*) FILTER (WHERE a.order_status = 'canceled')      AS cancelled_orders,
    count(*) FILTER (WHERE a.order_status = 'shipped')       AS shipped_orders,
    count(*) FILTER (WHERE a.order_status = 'processing')    AS processing_orders,
    count(*) FILTER (WHERE a.order_status NOT IN
                     ('delivered', 'canceled', 'shipped', 'processing'))
                                                             AS other_status_orders,
    count(*) FILTER (WHERE a.missing_actual_delivery)        AS missing_actual_delivery,
    count(*) FILTER (WHERE a.primary_model_eligible)         AS primary_eligible_orders,
    count(*) FILTER (WHERE NOT a.primary_model_eligible)     AS excluded_from_primary
FROM approved_orders a
GROUP BY a.approval_month
ORDER BY a.approval_month;

-- Observed timestamp extremes (the max observed delivery is NOT claimed
-- to be the dataset extraction date)
SELECT
    max(o.order_delivered_customer_date) AS max_observed_actual_delivery_timestamp,
    max(o.order_estimated_delivery_date) AS max_estimated_delivery_date,
    max(o.order_approved_at)             AS max_approval_timestamp,
    max(o.order_purchase_timestamp)      AS max_purchase_timestamp
FROM staging.stg_orders o;

-- Censoring focus: the three most recent approval months. If the true
-- extraction date were near the max observed delivery, orders promised
-- beyond that point could not yet show final outcomes.
WITH max_approval AS (
    SELECT max(o.order_approved_at) AS max_approval_ts
    FROM staging.stg_orders o
    WHERE o.order_approved_at IS NOT NULL
),
recent AS (
    SELECT
        date_trunc('month', o.order_approved_at)::date AS approval_month,
        (o.order_delivered_customer_date IS NOT NULL) AS has_observed_delivery,
        (o.order_estimated_delivery_date
             >= (SELECT max(s.order_delivered_customer_date)::date
                 FROM staging.stg_orders s
                 WHERE s.order_delivered_customer_date IS NOT NULL))
            AS promised_on_or_after_max_observed_delivery
    FROM staging.stg_orders o
    CROSS JOIN max_approval ma
    WHERE o.order_approved_at IS NOT NULL
      AND date_trunc('month', o.order_approved_at)::date
          >= (date_trunc('month', ma.max_approval_ts) - interval '2 months')
)
SELECT
    r.approval_month,
    count(*) AS approved_orders,
    count(*) FILTER (WHERE r.has_observed_delivery) AS with_observed_delivery,
    count(*) FILTER (WHERE NOT r.has_observed_delivery) AS without_observed_delivery,
    count(*) FILTER (WHERE r.promised_on_or_after_max_observed_delivery)
        AS promised_on_or_after_max_observed_delivery,
    count(*) FILTER (WHERE NOT r.has_observed_delivery
                      AND r.promised_on_or_after_max_observed_delivery)
        AS missing_delivery_and_due_on_or_after_last_delivery
FROM recent r
GROUP BY r.approval_month
ORDER BY r.approval_month;

-- ---------------------------------------------------------------------
-- 5 + 6. One set of cutoffs drives both the split report and maturity audit.
-- A and B take whole approval days. C takes whole approval months.
-- Include the period that reaches each threshold, then start the next
-- partition at the following midnight. A candidate with empty periods,
-- invalid dates, duplicate IDs, missing joins or coverage gaps is REVIEW.
-- No split chosen. The final cohort is retrospective, conditional on delivery.
--
-- For train and validation, count observed deliveries strictly before the
-- next cutoff. This conservative convention assumes immediate event recording.
-- A promise date on/after cutoff does not by itself make the label unavailable.
-- A missing delivery in the primary cohort indicates a data issue.
-- test rows have no subsequent cutoff. Their maturity columns stay NULL.
WITH population AS MATERIALIZED (
    SELECT p.order_id, p.order_approved_at::date AS approval_day,
           p.order_estimated_delivery_date AS due_day
    FROM staging.order_modeling_population p
), stats AS (
    SELECT count(*) AS total, count(DISTINCT order_id) AS distinct_ids,
           min(approval_day) AS first_day, max(approval_day) AS last_day
    FROM population
), daily AS (
    SELECT approval_day, count(*) AS n
    FROM population WHERE approval_day IS NOT NULL GROUP BY approval_day
), periods AS (
    SELECT 'day' AS grain, approval_day + 1 AS next_start, n FROM daily
    UNION ALL
    SELECT 'month', (date_trunc('month', approval_day::timestamp)
                     + interval '1 month')::date, sum(n)
    FROM daily GROUP BY 2
), running AS (
    SELECT grain, next_start,
           sum(n) OVER (PARTITION BY grain ORDER BY next_start
                        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS cum_n
    FROM periods
), plans(candidate, grain, train_fraction, pretest_fraction) AS (
    VALUES ('A 70/15/15 day',   'day',   0.70, 0.85),
           ('B 75/15/10 day',   'day',   0.75, 0.90),
           ('C 70/15/15 month', 'month', 0.70, 0.85)
), cuts AS (
    SELECT p.candidate, s.total, s.distinct_ids, s.first_day, s.last_day,
           min(r.next_start) FILTER (WHERE r.cum_n >= p.train_fraction*s.total) AS val_start,
           min(r.next_start) FILTER (WHERE r.cum_n >= p.pretest_fraction*s.total) AS test_start
    FROM plans p CROSS JOIN stats s LEFT JOIN running r ON r.grain=p.grain
    GROUP BY p.candidate, s.total, s.distinct_ids, s.first_day, s.last_day
), membership AS (
    SELECT b.candidate, p.order_id, p.due_day, o.order_id AS source_id,
           o.order_delivered_customer_date AS actual,
           (p.approval_day >= b.first_day AND p.approval_day < b.val_start) IS TRUE AS tr,
           (p.approval_day >= b.val_start AND p.approval_day < b.test_start) IS TRUE AS va,
           (p.approval_day >= b.test_start AND p.approval_day <= b.last_day) IS TRUE AS te
    FROM population p
    LEFT JOIN staging.stg_orders o ON o.order_id=p.order_id
    CROSS JOIN cuts b
), coverage AS (
    SELECT candidate, count(*) AS joined_rows,
           count(*) FILTER (WHERE NOT (tr OR va OR te)) AS unassigned,
           count(*) FILTER (WHERE (tr::int + va::int + te::int) > 1) AS overlap_orders,
           count(*) FILTER (WHERE source_id IS NULL OR actual IS NULL OR due_day IS NULL) AS missing_data,
           count(*) FILTER (WHERE tr) AS n_train, count(*) FILTER (WHERE va) AS n_val,
           count(*) FILTER (WHERE te) AS n_test
    FROM membership GROUP BY candidate
), ranges AS (
    SELECT b.candidate, b.total, r.seq, r.part, r.start_day, r.end_day, r.cutoff,
           coalesce(c.unassigned,0) AS unassigned, coalesce(c.overlap_orders,0) AS overlap_orders,
           CASE WHEN b.total=96394 AND b.total=b.distinct_ids AND c.joined_rows=b.total
                  AND b.first_day < b.val_start AND b.val_start < b.test_start
                  AND b.test_start <= b.last_day AND c.missing_data=0
                  AND c.n_train>0 AND c.n_val>0 AND c.n_test>0
                  AND c.unassigned=0 AND c.overlap_orders=0
                  AND c.n_train+c.n_val+c.n_test=b.total
                THEN 'PASS' ELSE 'REVIEW' END AS split_check
    FROM cuts b LEFT JOIN coverage c USING (candidate)
    CROSS JOIN LATERAL (VALUES
        (1, 'train',      b.first_day,  b.val_start-1,  b.val_start),
        (2, 'validation', b.val_start,  b.test_start-1, b.test_start),
        (3, 'test',       b.test_start, b.last_day,     NULL::date)
    ) r(seq, part, start_day, end_day, cutoff)
), audit AS (
    SELECT r.candidate, r.seq, r.part, r.start_day, r.end_day, r.total, r.cutoff,
           r.unassigned, r.overlap_orders, r.split_check, count(m.candidate) AS orders,
           count(*) FILTER (WHERE m.actual < r.cutoff::timestamp) AS delivered_before,
           count(*) FILTER (WHERE m.actual >= r.cutoff::timestamp) AS delivered_after_or_at,
           count(*) FILTER (WHERE m.due_day >= r.cutoff) AS promised_after_or_at
    FROM ranges r LEFT JOIN membership m ON m.candidate=r.candidate
      AND CASE r.seq WHEN 1 THEN m.tr WHEN 2 THEN m.va ELSE m.te END
    GROUP BY r.candidate, r.seq, r.part, r.start_day, r.end_day, r.total,
             r.cutoff, r.unassigned, r.overlap_orders, r.split_check
)
SELECT candidate, part, start_day, end_day, orders,
       round(100.0*orders/NULLIF(total,0),3) AS share_pct,
       unassigned, overlap_orders, split_check, cutoff AS next_cutoff,
       CASE WHEN cutoff IS NOT NULL THEN delivered_before END AS available_by_delivery,
       CASE WHEN cutoff IS NOT NULL THEN delivered_after_or_at END AS delivered_at_or_after,
       CASE WHEN cutoff IS NOT NULL THEN promised_after_or_at END AS due_at_or_after,
       CASE WHEN cutoff IS NOT NULL THEN orders-delivered_before END AS potentially_unavailable,
       CASE WHEN cutoff IS NOT NULL THEN
            round(100.0*(orders-delivered_before)/NULLIF(orders,0),3) END AS unavailable_pct
FROM audit ORDER BY candidate, seq;
