-- =====================================================================
-- 04_timestamp_checks.sql
-- Stage 2.4A — Investigation of order timestamp anomalies
--
-- READ-ONLY diagnostic SQL. SELECT statements only: no INSERT, UPDATE,
-- DELETE, DROP, TRUNCATE; no tables or views are created; no record is
-- changed or excluded. Safe to run any number of times.
--
-- Run with psql -X -v ON_ERROR_STOP=1 --single-transaction
--   -c "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
--   -c "SET LOCAL client_encoding TO 'UTF8'" -f sql/04_timestamp_checks.sql
--   -o reports/stage24a.txt
-- A successful query can still report a mismatch. Inspect the final status.
--
-- ANALYSIS POPULATION (identical to scripts/run_stage23.py):
--   delivered orders whose approval, actual delivery and estimated
--   delivery dates are all present (96,456 comparable approved orders).
--   Every order-level result below keeps exactly one row per order;
--   joins use only unique keys or pre-aggregated sub-CTEs, so no row
--   multiplication can occur.
--
-- THE FIVE TIMING FLAGS (reproduced exactly as in run_stage23.py):
--   1 flag_early_handoff    carrier handoff at/before approval
--   2 flag_early_delivery   customer delivery at/before approval
--   3 flag_reversed         delivery before carrier handoff
--   4 flag_early_promise    estimated delivery day before approval day
--   5 flag_missing_handoff  carrier handoff timestamp missing
--
-- DIAGNOSTIC VS PREDICTIVE (leakage rule):
--   * Purchase and approval times define the prediction instant. Verify that
--     item, payment, customer and promise values were known and unchanged at
--     that instant before using them as features. Payment rows lack event times.
--   * All flags here are diagnostic. The historical presence or absence of
--     handoff and delivery events can reveal future information. Flag 4 would
--     require an independently verified approval-time delivery promise.
--
-- NO CLEANING POLICY IS APPLIED OR RECOMMENDED HERE. Scenario counts in
-- section 9 are what-if arithmetic only; a policy decision must wait
-- until the actual query results have been reviewed.
-- =====================================================================

-- ---------------------------------------------------------------------
-- 1 + 2. Reproduce the five timing flags exactly as run_stage23.py,
--        then report individual flag counts, share of the population
--        and distinct affected orders. `classified` has one row per
--        order, so count(*) IS the distinct order count.
-- ---------------------------------------------------------------------
WITH eligible AS (
    SELECT o.order_id,
           o.customer_id,
           o.order_purchase_timestamp,
           o.order_approved_at                   AS approval,
           o.order_delivered_carrier_date        AS handoff,
           o.order_delivered_customer_date       AS actual,
           o.order_estimated_delivery_date::date AS due,
           (o.order_delivered_customer_date)::date
               > o.order_estimated_delivery_date::date AS is_late
    FROM raw.orders o
    WHERE o.order_status = 'delivered'
      AND o.order_approved_at IS NOT NULL
      AND o.order_delivered_customer_date IS NOT NULL
      AND o.order_estimated_delivery_date IS NOT NULL
),
flagged AS (
    SELECT e.*,
           (e.handoff <= e.approval)       AS flag_early_handoff,   -- 1
           (e.actual  <= e.approval)       AS flag_early_delivery,  -- 2
           (e.actual  <  e.handoff)        AS flag_reversed,        -- 3
           (e.due     <  e.approval::date) AS flag_early_promise,   -- 4
           (e.handoff IS NULL)             AS flag_missing_handoff  -- 5
    FROM eligible e
),
classified AS (
    SELECT f.order_id, f.customer_id, f.order_purchase_timestamp,
           f.approval, f.handoff, f.actual, f.due, f.is_late,
           COALESCE(f.flag_early_handoff, FALSE) AS flag_early_handoff,
           f.flag_early_delivery,
           COALESCE(f.flag_reversed, FALSE)      AS flag_reversed,
           f.flag_early_promise,
           f.flag_missing_handoff,
           COALESCE(f.flag_early_handoff, FALSE)
               OR f.flag_early_delivery
               OR COALESCE(f.flag_reversed, FALSE)
               OR f.flag_early_promise
               OR f.flag_missing_handoff         AS any_flag
    FROM flagged f
)
SELECT 'ANY flag (distinct union)'                    AS flag,
       count(*) FILTER (WHERE any_flag)               AS orders,
       round(100.0 * count(*) FILTER (WHERE any_flag)
             / NULLIF(count(*), 0), 3)                AS pct_of_population
FROM classified
UNION ALL
SELECT 'flag 1: carrier handoff at/before approval',
       count(*) FILTER (WHERE flag_early_handoff),
       round(100.0 * count(*) FILTER (WHERE flag_early_handoff)
             / NULLIF(count(*), 0), 3)
FROM classified
UNION ALL
SELECT 'flag 2: delivery at/before approval',
       count(*) FILTER (WHERE flag_early_delivery),
       round(100.0 * count(*) FILTER (WHERE flag_early_delivery)
             / NULLIF(count(*), 0), 3)
FROM classified
UNION ALL
SELECT 'flag 3: delivery before carrier handoff',
       count(*) FILTER (WHERE flag_reversed),
       round(100.0 * count(*) FILTER (WHERE flag_reversed)
             / NULLIF(count(*), 0), 3)
FROM classified
UNION ALL
SELECT 'flag 4: estimated day before approval day',
       count(*) FILTER (WHERE flag_early_promise),
       round(100.0 * count(*) FILTER (WHERE flag_early_promise)
             / NULLIF(count(*), 0), 3)
FROM classified
UNION ALL
SELECT 'flag 5: missing carrier handoff (approved, delivered)',
       count(*) FILTER (WHERE flag_missing_handoff),
       round(100.0 * count(*) FILTER (WHERE flag_missing_handoff)
             / NULLIF(count(*), 0), 3)
FROM classified
ORDER BY flag;

-- ---------------------------------------------------------------------
-- 2b. Overlapping flag combinations (flagged orders only). One row per
--     combination of the five boolean flags; NULL never appears because
--     classified normalises every flag to TRUE/FALSE.
-- ---------------------------------------------------------------------
WITH eligible AS (
    SELECT o.order_id,
           o.customer_id,
           o.order_purchase_timestamp,
           o.order_approved_at                   AS approval,
           o.order_delivered_carrier_date        AS handoff,
           o.order_delivered_customer_date       AS actual,
           o.order_estimated_delivery_date::date AS due,
           (o.order_delivered_customer_date)::date
               > o.order_estimated_delivery_date::date AS is_late
    FROM raw.orders o
    WHERE o.order_status = 'delivered'
      AND o.order_approved_at IS NOT NULL
      AND o.order_delivered_customer_date IS NOT NULL
      AND o.order_estimated_delivery_date IS NOT NULL
),
flagged AS (
    SELECT e.*,
           (e.handoff <= e.approval)       AS flag_early_handoff,
           (e.actual  <= e.approval)       AS flag_early_delivery,
           (e.actual  <  e.handoff)        AS flag_reversed,
           (e.due     <  e.approval::date) AS flag_early_promise,
           (e.handoff IS NULL)             AS flag_missing_handoff
    FROM eligible e
),
classified AS (
    SELECT f.order_id,
           COALESCE(f.flag_early_handoff, FALSE) AS flag_early_handoff,
           f.flag_early_delivery,
           COALESCE(f.flag_reversed, FALSE)      AS flag_reversed,
           f.flag_early_promise,
           f.flag_missing_handoff,
           COALESCE(f.flag_early_handoff, FALSE)
               OR f.flag_early_delivery
               OR COALESCE(f.flag_reversed, FALSE)
               OR f.flag_early_promise
               OR f.flag_missing_handoff         AS any_flag
    FROM flagged f
)
SELECT flag_early_handoff, flag_early_delivery, flag_reversed,
       flag_early_promise, flag_missing_handoff,
       count(*) AS orders
FROM classified
WHERE any_flag
GROUP BY flag_early_handoff, flag_early_delivery, flag_reversed,
         flag_early_promise, flag_missing_handoff
ORDER BY orders DESC;

-- ---------------------------------------------------------------------
-- 3. Exactly-at-approval vs strictly-before-approval separation.
--    'exactly at' compares full timestamps (to the second) for handoff
--    and delivery, and calendar days for the estimated promise.
-- ---------------------------------------------------------------------
WITH eligible AS (
    SELECT o.order_id,
           o.order_approved_at                   AS approval,
           o.order_delivered_carrier_date        AS handoff,
           o.order_delivered_customer_date       AS actual,
           o.order_estimated_delivery_date::date AS due
    FROM raw.orders o
    WHERE o.order_status = 'delivered'
      AND o.order_approved_at IS NOT NULL
      AND o.order_delivered_customer_date IS NOT NULL
      AND o.order_estimated_delivery_date IS NOT NULL
)
SELECT 'carrier handoff vs approval' AS comparison,
       count(*) FILTER (WHERE handoff = approval) AS exactly_at_approval,
       count(*) FILTER (WHERE handoff < approval) AS strictly_before_approval
FROM eligible
UNION ALL
SELECT 'customer delivery vs approval',
       count(*) FILTER (WHERE actual = approval),
       count(*) FILTER (WHERE actual < approval)
FROM eligible
UNION ALL
SELECT 'estimated delivery day vs approval day',
       count(*) FILTER (WHERE due = approval::date),
       count(*) FILTER (WHERE due < approval::date)
FROM eligible
ORDER BY comparison;

-- ---------------------------------------------------------------------
-- 4 + 5. Time differences in minutes and hours per anomaly group,
--        with min, median, P90, P95, P99 and maximum. A positive value
--        measures how EARLY the anomalous event happened relative to
--        its reference point. Flag 5 has no measurable difference and
--        is therefore not listed here.
-- ---------------------------------------------------------------------
WITH eligible AS (
    SELECT o.order_id,
           o.order_purchase_timestamp,
           o.order_approved_at                   AS approval,
           o.order_delivered_carrier_date        AS handoff,
           o.order_delivered_customer_date       AS actual,
           o.order_estimated_delivery_date::date AS due,
           (o.order_delivered_customer_date)::date
               > o.order_estimated_delivery_date::date AS is_late
    FROM raw.orders o
    WHERE o.order_status = 'delivered'
      AND o.order_approved_at IS NOT NULL
      AND o.order_delivered_customer_date IS NOT NULL
      AND o.order_estimated_delivery_date IS NOT NULL
),
flagged AS (
    SELECT e.*,
           (e.handoff <= e.approval)       AS flag_early_handoff,
           (e.actual  <= e.approval)       AS flag_early_delivery,
           (e.actual  <  e.handoff)        AS flag_reversed,
           (e.due     <  e.approval::date) AS flag_early_promise,
           (e.handoff IS NULL)             AS flag_missing_handoff
    FROM eligible e
),
classified AS (
    SELECT f.order_id, f.order_purchase_timestamp, f.approval, f.handoff,
           f.actual, f.due, f.is_late,
           COALESCE(f.flag_early_handoff, FALSE) AS flag_early_handoff,
           f.flag_early_delivery,
           COALESCE(f.flag_reversed, FALSE)      AS flag_reversed,
           f.flag_early_promise,
           f.flag_missing_handoff,
           COALESCE(f.flag_early_handoff, FALSE)
               OR f.flag_early_delivery
               OR COALESCE(f.flag_reversed, FALSE)
               OR f.flag_early_promise
               OR f.flag_missing_handoff         AS any_flag
    FROM flagged f
),
measured AS (
    SELECT c.*,
           -- How many minutes the carrier handoff happened before approval
           CASE WHEN c.flag_early_handoff
                THEN EXTRACT(EPOCH FROM (c.approval - c.handoff)) / 60.0 END
               AS handoff_before_approval_min,
           -- How many minutes the customer delivery happened before approval
           CASE WHEN c.flag_early_delivery
                THEN EXTRACT(EPOCH FROM (c.approval - c.actual)) / 60.0 END
               AS delivery_before_approval_min,
           -- How many minutes the delivery happened before the handoff
           CASE WHEN c.flag_reversed
                THEN EXTRACT(EPOCH FROM (c.handoff - c.actual)) / 60.0 END
               AS delivery_before_handoff_min,
           -- Whole calendar days expressed in minutes, not observed elapsed time.
           CASE WHEN c.flag_early_promise
                THEN (c.approval::date - c.due) * 1440.0 END
               AS promise_before_approval_min
    FROM classified c
)
SELECT 'flag 1: handoff at/before approval' AS anomaly_group,
       count(handoff_before_approval_min)   AS orders_measured,
       round(min(handoff_before_approval_min), 1)   AS min_minutes,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY handoff_before_approval_min)::numeric, 1) AS median_minutes,
       round(percentile_cont(0.9) WITHIN GROUP (ORDER BY handoff_before_approval_min)::numeric, 1) AS p90_minutes,
       round(percentile_cont(0.95) WITHIN GROUP (ORDER BY handoff_before_approval_min)::numeric, 1) AS p95_minutes,
       round(percentile_cont(0.99) WITHIN GROUP (ORDER BY handoff_before_approval_min)::numeric, 1) AS p99_minutes,
       round(max(handoff_before_approval_min), 1)   AS max_minutes,
       round((min(handoff_before_approval_min) / 60.0)::numeric, 2)   AS min_hours,
       round((percentile_cont(0.5) WITHIN GROUP (ORDER BY handoff_before_approval_min) / 60.0)::numeric, 2) AS median_hours,
       round((percentile_cont(0.9) WITHIN GROUP (ORDER BY handoff_before_approval_min) / 60.0)::numeric, 2) AS p90_hours,
       round((percentile_cont(0.95) WITHIN GROUP (ORDER BY handoff_before_approval_min) / 60.0)::numeric, 2) AS p95_hours,
       round((percentile_cont(0.99) WITHIN GROUP (ORDER BY handoff_before_approval_min) / 60.0)::numeric, 2) AS p99_hours,
       round((max(handoff_before_approval_min) / 60.0)::numeric, 2)   AS max_hours
FROM measured
WHERE flag_early_handoff
UNION ALL
SELECT 'flag 2: delivery at/before approval',
       count(delivery_before_approval_min),
       round(min(delivery_before_approval_min), 1),
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY delivery_before_approval_min)::numeric, 1),
       round(percentile_cont(0.9) WITHIN GROUP (ORDER BY delivery_before_approval_min)::numeric, 1),
       round(percentile_cont(0.95) WITHIN GROUP (ORDER BY delivery_before_approval_min)::numeric, 1),
       round(percentile_cont(0.99) WITHIN GROUP (ORDER BY delivery_before_approval_min)::numeric, 1),
       round(max(delivery_before_approval_min), 1),
       round((min(delivery_before_approval_min) / 60.0)::numeric, 2),
       round((percentile_cont(0.5) WITHIN GROUP (ORDER BY delivery_before_approval_min) / 60.0)::numeric, 2),
       round((percentile_cont(0.9) WITHIN GROUP (ORDER BY delivery_before_approval_min) / 60.0)::numeric, 2),
       round((percentile_cont(0.95) WITHIN GROUP (ORDER BY delivery_before_approval_min) / 60.0)::numeric, 2),
       round((percentile_cont(0.99) WITHIN GROUP (ORDER BY delivery_before_approval_min) / 60.0)::numeric, 2),
       round((max(delivery_before_approval_min) / 60.0)::numeric, 2)
FROM measured
WHERE flag_early_delivery
UNION ALL
SELECT 'flag 3: delivery before carrier handoff',
       count(delivery_before_handoff_min),
       round(min(delivery_before_handoff_min), 1),
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY delivery_before_handoff_min)::numeric, 1),
       round(percentile_cont(0.9) WITHIN GROUP (ORDER BY delivery_before_handoff_min)::numeric, 1),
       round(percentile_cont(0.95) WITHIN GROUP (ORDER BY delivery_before_handoff_min)::numeric, 1),
       round(percentile_cont(0.99) WITHIN GROUP (ORDER BY delivery_before_handoff_min)::numeric, 1),
       round(max(delivery_before_handoff_min), 1),
       round((min(delivery_before_handoff_min) / 60.0)::numeric, 2),
       round((percentile_cont(0.5) WITHIN GROUP (ORDER BY delivery_before_handoff_min) / 60.0)::numeric, 2),
       round((percentile_cont(0.9) WITHIN GROUP (ORDER BY delivery_before_handoff_min) / 60.0)::numeric, 2),
       round((percentile_cont(0.95) WITHIN GROUP (ORDER BY delivery_before_handoff_min) / 60.0)::numeric, 2),
       round((percentile_cont(0.99) WITHIN GROUP (ORDER BY delivery_before_handoff_min) / 60.0)::numeric, 2),
       round((max(delivery_before_handoff_min) / 60.0)::numeric, 2)
FROM measured
WHERE flag_reversed
UNION ALL
SELECT 'flag 4: estimated day before approval day',
       count(promise_before_approval_min),
       round(min(promise_before_approval_min), 1),
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY promise_before_approval_min)::numeric, 1),
       round(percentile_cont(0.9) WITHIN GROUP (ORDER BY promise_before_approval_min)::numeric, 1),
       round(percentile_cont(0.95) WITHIN GROUP (ORDER BY promise_before_approval_min)::numeric, 1),
       round(percentile_cont(0.99) WITHIN GROUP (ORDER BY promise_before_approval_min)::numeric, 1),
       round(max(promise_before_approval_min), 1),
       round((min(promise_before_approval_min) / 60.0)::numeric, 2),
       round((percentile_cont(0.5) WITHIN GROUP (ORDER BY promise_before_approval_min) / 60.0)::numeric, 2),
       round((percentile_cont(0.9) WITHIN GROUP (ORDER BY promise_before_approval_min) / 60.0)::numeric, 2),
       round((percentile_cont(0.95) WITHIN GROUP (ORDER BY promise_before_approval_min) / 60.0)::numeric, 2),
       round((percentile_cont(0.99) WITHIN GROUP (ORDER BY promise_before_approval_min) / 60.0)::numeric, 2),
       round((max(promise_before_approval_min) / 60.0)::numeric, 2)
FROM measured
WHERE flag_early_promise
ORDER BY anomaly_group;

-- ---------------------------------------------------------------------
-- 6. Concentration of anomalies by purchase month, purchase year and
--    customer state. The customers join uses customer_id, which is
--    unique in raw.customers, so the result stays one row per order.
-- ---------------------------------------------------------------------
WITH eligible AS (
    SELECT o.order_id,
           o.customer_id,
           o.order_purchase_timestamp,
           o.order_approved_at                   AS approval,
           o.order_delivered_carrier_date        AS handoff,
           o.order_delivered_customer_date       AS actual,
           o.order_estimated_delivery_date::date AS due
    FROM raw.orders o
    WHERE o.order_status = 'delivered'
      AND o.order_approved_at IS NOT NULL
      AND o.order_delivered_customer_date IS NOT NULL
      AND o.order_estimated_delivery_date IS NOT NULL
),
classified AS (
    SELECT e.order_id, e.customer_id, e.order_purchase_timestamp,
           COALESCE(e.handoff <= e.approval, FALSE)
               OR COALESCE(e.actual <= e.approval, FALSE)
               OR COALESCE(e.actual < e.handoff, FALSE)
               OR (e.due < e.approval::date)
               OR (e.handoff IS NULL) AS any_flag
    FROM eligible e
)
SELECT to_char(date_trunc('month', order_purchase_timestamp), 'YYYY-MM')
           AS purchase_month,
       count(*) AS orders,
       count(*) FILTER (WHERE any_flag) AS flagged_orders,
       round(100.0 * count(*) FILTER (WHERE any_flag)
             / NULLIF(count(*), 0), 3) AS flag_pct
FROM classified
GROUP BY date_trunc('month', order_purchase_timestamp)
ORDER BY purchase_month;

WITH eligible AS (
    SELECT o.order_id,
           o.customer_id,
           o.order_purchase_timestamp,
           o.order_approved_at                   AS approval,
           o.order_delivered_carrier_date        AS handoff,
           o.order_delivered_customer_date       AS actual,
           o.order_estimated_delivery_date::date AS due
    FROM raw.orders o
    WHERE o.order_status = 'delivered'
      AND o.order_approved_at IS NOT NULL
      AND o.order_delivered_customer_date IS NOT NULL
      AND o.order_estimated_delivery_date IS NOT NULL
),
classified AS (
    SELECT e.order_id, e.customer_id, e.order_purchase_timestamp,
           COALESCE(e.handoff <= e.approval, FALSE)
               OR COALESCE(e.actual <= e.approval, FALSE)
               OR COALESCE(e.actual < e.handoff, FALSE)
               OR (e.due < e.approval::date)
               OR (e.handoff IS NULL) AS any_flag
    FROM eligible e
)
SELECT EXTRACT(YEAR FROM order_purchase_timestamp)::int AS purchase_year,
       count(*) AS orders,
       count(*) FILTER (WHERE any_flag) AS flagged_orders,
       round(100.0 * count(*) FILTER (WHERE any_flag)
             / NULLIF(count(*), 0), 3) AS flag_pct
FROM classified
GROUP BY EXTRACT(YEAR FROM order_purchase_timestamp)
ORDER BY purchase_year;

WITH eligible AS (
    SELECT o.order_id,
           o.customer_id,
           o.order_approved_at                   AS approval,
           o.order_delivered_carrier_date        AS handoff,
           o.order_delivered_customer_date       AS actual,
           o.order_estimated_delivery_date::date AS due
    FROM raw.orders o
    WHERE o.order_status = 'delivered'
      AND o.order_approved_at IS NOT NULL
      AND o.order_delivered_customer_date IS NOT NULL
      AND o.order_estimated_delivery_date IS NOT NULL
),
classified AS (
    SELECT e.order_id, e.customer_id,
           COALESCE(e.handoff <= e.approval, FALSE)
               OR COALESCE(e.actual <= e.approval, FALSE)
               OR COALESCE(e.actual < e.handoff, FALSE)
               OR (e.due < e.approval::date)
               OR (e.handoff IS NULL) AS any_flag
    FROM eligible e
)
SELECT cu.customer_state,
       count(*) AS orders,
       count(*) FILTER (WHERE any_flag) AS flagged_orders,
       round(100.0 * count(*) FILTER (WHERE any_flag)
             / NULLIF(count(*), 0), 3) AS flag_pct
FROM classified c
JOIN raw.customers cu ON cu.customer_id = c.customer_id  -- unique key
GROUP BY cu.customer_state
ORDER BY flagged_orders DESC, flag_pct DESC;

-- ---------------------------------------------------------------------
-- 7. Late delivery rates: flagged vs unflagged cohorts. Numerator and
--    denominator are shown explicitly. is_late uses calendar dates:
--    actual delivery date > estimated delivery date.
--    The flags themselves are diagnostic-only (they encode post-approval
--    facts), so this comparison is descriptive, not a feature result.
-- ---------------------------------------------------------------------
WITH eligible AS (
    SELECT o.order_id,
           o.order_approved_at                   AS approval,
           o.order_delivered_carrier_date        AS handoff,
           o.order_delivered_customer_date       AS actual,
           o.order_estimated_delivery_date::date AS due,
           (o.order_delivered_customer_date)::date
               > o.order_estimated_delivery_date::date AS is_late
    FROM raw.orders o
    WHERE o.order_status = 'delivered'
      AND o.order_approved_at IS NOT NULL
      AND o.order_delivered_customer_date IS NOT NULL
      AND o.order_estimated_delivery_date IS NOT NULL
),
classified AS (
    SELECT e.order_id, e.is_late,
           COALESCE(e.handoff <= e.approval, FALSE)
               OR COALESCE(e.actual <= e.approval, FALSE)
               OR COALESCE(e.actual < e.handoff, FALSE)
               OR (e.due < e.approval::date)
               OR (e.handoff IS NULL) AS any_flag
    FROM eligible e
)
SELECT CASE WHEN any_flag THEN 'flagged (>=1 timing anomaly)'
            ELSE 'unflagged' END AS cohort,
       count(*) AS orders,
       count(*) FILTER (WHERE is_late) AS late_orders,
       count(*) FILTER (WHERE NOT is_late) AS on_time_orders,
       round(100.0 * count(*) FILTER (WHERE is_late)
             / NULLIF(count(*), 0), 3) AS late_pct
FROM classified
GROUP BY any_flag
ORDER BY any_flag DESC;

-- ---------------------------------------------------------------------
-- 8. Association with order characteristics. Items and payments are
--    pre-aggregated to one row per order_id before joining, so the
--    order-level grain is preserved. Orders without items or payments
--    survive the LEFT JOINs. Averages ignore missing monetary totals.
--    A missing item group contributes zero items.
--    This comparison cannot establish availability at approval.
-- ---------------------------------------------------------------------
WITH eligible AS (
    SELECT o.order_id,
           o.order_purchase_timestamp,
           o.order_approved_at                   AS approval,
           o.order_delivered_carrier_date        AS handoff,
           o.order_delivered_customer_date       AS actual,
           o.order_estimated_delivery_date::date AS due,
           (o.order_delivered_customer_date)::date
               > o.order_estimated_delivery_date::date AS is_late
    FROM raw.orders o
    WHERE o.order_status = 'delivered'
      AND o.order_approved_at IS NOT NULL
      AND o.order_delivered_customer_date IS NOT NULL
      AND o.order_estimated_delivery_date IS NOT NULL
),
classified AS (
    SELECT f.order_id, f.order_purchase_timestamp, f.approval, f.is_late,
           COALESCE(f.handoff <= f.approval, FALSE)
               OR COALESCE(f.actual <= f.approval, FALSE)
               OR COALESCE(f.actual < f.handoff, FALSE)
               OR (f.due < f.approval::date)
               OR (f.handoff IS NULL) AS any_flag
    FROM eligible f
),
item_stats AS (
    SELECT i.order_id,
           count(*) AS item_count,
           sum(i.price) AS total_price,
           sum(i.freight_value) AS total_freight
    FROM raw.order_items i
    GROUP BY i.order_id
),
payment_stats AS (
    SELECT p.order_id, sum(p.payment_value) AS total_paid
    FROM raw.order_payments p
    GROUP BY p.order_id
),
enriched AS (
    SELECT c.*,
           COALESCE(i.item_count, 0) AS item_count,
           i.total_price,
           i.total_freight,
           pay.total_paid,
           EXTRACT(EPOCH FROM (c.approval - c.order_purchase_timestamp))
               / 3600.0 AS approval_delay_hours
    FROM classified c
    LEFT JOIN item_stats i ON i.order_id = c.order_id
    LEFT JOIN payment_stats pay ON pay.order_id = c.order_id
)
SELECT CASE WHEN any_flag THEN 'flagged (>=1 timing anomaly)'
            ELSE 'unflagged' END AS cohort,
       count(*) AS orders,
       round(avg(item_count), 3) AS avg_item_count,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY item_count)::numeric, 1)
           AS median_item_count,
       round(avg(total_price), 2) AS avg_total_price,
       round(avg(total_freight), 2) AS avg_total_freight,
       round(avg(total_paid), 2) AS avg_total_paid,
       round(avg(approval_delay_hours), 2) AS avg_approval_delay_hours
FROM enriched
GROUP BY any_flag
ORDER BY any_flag DESC;

-- 8b. Late rate per individual flag vs its complement (explicit
--     numerator and denominator on both sides).
WITH eligible AS (
    SELECT o.order_id,
           o.order_approved_at                   AS approval,
           o.order_delivered_carrier_date        AS handoff,
           o.order_delivered_customer_date       AS actual,
           o.order_estimated_delivery_date::date AS due,
           (o.order_delivered_customer_date)::date
               > o.order_estimated_delivery_date::date AS is_late
    FROM raw.orders o
    WHERE o.order_status = 'delivered'
      AND o.order_approved_at IS NOT NULL
      AND o.order_delivered_customer_date IS NOT NULL
      AND o.order_estimated_delivery_date IS NOT NULL
),
flagged AS (
    SELECT e.order_id, e.is_late,
           (e.handoff <= e.approval)       AS flag_early_handoff,
           (e.actual  <= e.approval)       AS flag_early_delivery,
           (e.actual  <  e.handoff)        AS flag_reversed,
           (e.due     <  e.approval::date) AS flag_early_promise,
           (e.handoff IS NULL)             AS flag_missing_handoff
    FROM eligible e
),
classified AS (
    SELECT f.order_id, f.is_late,
           COALESCE(f.flag_early_handoff, FALSE) AS flag_early_handoff,
           f.flag_early_delivery,
           COALESCE(f.flag_reversed, FALSE)      AS flag_reversed,
           f.flag_early_promise,
           f.flag_missing_handoff
    FROM flagged f
)
SELECT 'flag 1: handoff at/before approval' AS flag,
       count(*) FILTER (WHERE flag_early_handoff) AS flagged_orders,
       count(*) FILTER (WHERE flag_early_handoff AND is_late) AS late_among_flagged,
       round(100.0 * count(*) FILTER (WHERE flag_early_handoff AND is_late)
             / NULLIF(count(*) FILTER (WHERE flag_early_handoff), 0), 3)
           AS late_pct_flagged,
       count(*) FILTER (WHERE NOT flag_early_handoff) AS unflagged_orders,
       count(*) FILTER (WHERE NOT flag_early_handoff AND is_late) AS late_among_unflagged,
       round(100.0 * count(*) FILTER (WHERE NOT flag_early_handoff AND is_late)
             / NULLIF(count(*) FILTER (WHERE NOT flag_early_handoff), 0), 3)
           AS late_pct_unflagged
FROM classified
UNION ALL
SELECT 'flag 2: delivery at/before approval',
       count(*) FILTER (WHERE flag_early_delivery),
       count(*) FILTER (WHERE flag_early_delivery AND is_late),
       round(100.0 * count(*) FILTER (WHERE flag_early_delivery AND is_late)
             / NULLIF(count(*) FILTER (WHERE flag_early_delivery), 0), 3),
       count(*) FILTER (WHERE NOT flag_early_delivery),
       count(*) FILTER (WHERE NOT flag_early_delivery AND is_late),
       round(100.0 * count(*) FILTER (WHERE NOT flag_early_delivery AND is_late)
             / NULLIF(count(*) FILTER (WHERE NOT flag_early_delivery), 0), 3)
FROM classified
UNION ALL
SELECT 'flag 3: delivery before carrier handoff',
       count(*) FILTER (WHERE flag_reversed),
       count(*) FILTER (WHERE flag_reversed AND is_late),
       round(100.0 * count(*) FILTER (WHERE flag_reversed AND is_late)
             / NULLIF(count(*) FILTER (WHERE flag_reversed), 0), 3),
       count(*) FILTER (WHERE NOT flag_reversed),
       count(*) FILTER (WHERE NOT flag_reversed AND is_late),
       round(100.0 * count(*) FILTER (WHERE NOT flag_reversed AND is_late)
             / NULLIF(count(*) FILTER (WHERE NOT flag_reversed), 0), 3)
FROM classified
UNION ALL
SELECT 'flag 4: estimated day before approval day',
       count(*) FILTER (WHERE flag_early_promise),
       count(*) FILTER (WHERE flag_early_promise AND is_late),
       round(100.0 * count(*) FILTER (WHERE flag_early_promise AND is_late)
             / NULLIF(count(*) FILTER (WHERE flag_early_promise), 0), 3),
       count(*) FILTER (WHERE NOT flag_early_promise),
       count(*) FILTER (WHERE NOT flag_early_promise AND is_late),
       round(100.0 * count(*) FILTER (WHERE NOT flag_early_promise AND is_late)
             / NULLIF(count(*) FILTER (WHERE NOT flag_early_promise), 0), 3)
FROM classified
UNION ALL
SELECT 'flag 5: missing carrier handoff',
       count(*) FILTER (WHERE flag_missing_handoff),
       count(*) FILTER (WHERE flag_missing_handoff AND is_late),
       round(100.0 * count(*) FILTER (WHERE flag_missing_handoff AND is_late)
             / NULLIF(count(*) FILTER (WHERE flag_missing_handoff), 0), 3),
       count(*) FILTER (WHERE NOT flag_missing_handoff),
       count(*) FILTER (WHERE NOT flag_missing_handoff AND is_late),
       round(100.0 * count(*) FILTER (WHERE NOT flag_missing_handoff AND is_late)
             / NULLIF(count(*) FILTER (WHERE NOT flag_missing_handoff), 0), 3)
FROM classified
ORDER BY flag;

-- ---------------------------------------------------------------------
-- 9. Alternative exclusion scenarios (what-if arithmetic only — nothing
--    is excluded from the database). Population = all comparable
--    approved orders. The distinct union (scenario D) counts every
--    order matching at least one of the five flags exactly once.
-- ---------------------------------------------------------------------
WITH eligible AS (
    SELECT o.order_id,
           o.order_approved_at                   AS approval,
           o.order_delivered_carrier_date        AS handoff,
           o.order_delivered_customer_date       AS actual,
           o.order_estimated_delivery_date::date AS due,
           (o.order_delivered_customer_date)::date
               > o.order_estimated_delivery_date::date AS is_late
    FROM raw.orders o
    WHERE o.order_status = 'delivered'
      AND o.order_approved_at IS NOT NULL
      AND o.order_delivered_customer_date IS NOT NULL
      AND o.order_estimated_delivery_date IS NOT NULL
),
flagged AS (
    SELECT e.order_id, e.is_late,
           (e.handoff <= e.approval)       AS flag_early_handoff,
           (e.actual  <= e.approval)       AS flag_early_delivery,
           (e.actual  <  e.handoff)        AS flag_reversed,
           (e.due     <  e.approval::date) AS flag_early_promise,
           (e.handoff IS NULL)             AS flag_missing_handoff
    FROM eligible e
),
classified AS (
    SELECT f.order_id, f.is_late,
           COALESCE(f.flag_early_handoff, FALSE) AS flag_early_handoff,
           f.flag_early_delivery,
           COALESCE(f.flag_reversed, FALSE)      AS flag_reversed,
           f.flag_early_promise,
           f.flag_missing_handoff,
           COALESCE(f.flag_early_handoff, FALSE)
               OR f.flag_early_delivery
               OR COALESCE(f.flag_reversed, FALSE)
               OR f.flag_early_promise
               OR f.flag_missing_handoff         AS any_flag
    FROM flagged f
),
scenarios AS (
    SELECT 'A: retain all comparable approved orders' AS scenario,
           count(*) AS remaining_orders,
           0 AS excluded_orders,
           count(*) FILTER (WHERE is_late) AS remaining_late_orders
    FROM classified
    UNION ALL
    SELECT 'B: exclude orders already delivered at/before approval',
           count(*) FILTER (WHERE NOT flag_early_delivery),
           count(*) FILTER (WHERE flag_early_delivery),
           count(*) FILTER (WHERE NOT flag_early_delivery AND is_late)
    FROM classified
    UNION ALL
    SELECT 'C: exclude orders handed to carrier at/before approval',
           count(*) FILTER (WHERE NOT flag_early_handoff),
           count(*) FILTER (WHERE flag_early_handoff),
           count(*) FILTER (WHERE NOT flag_early_handoff AND is_late)
    FROM classified
    UNION ALL
    SELECT 'D: exclude distinct union of all five anomaly groups',
           count(*) FILTER (WHERE NOT any_flag),
           count(*) FILTER (WHERE any_flag),
           count(*) FILTER (WHERE NOT any_flag AND is_late)
    FROM classified
)
SELECT scenario,
       remaining_orders,
       excluded_orders,
       remaining_late_orders,
       round(100.0 * remaining_late_orders
             / NULLIF(remaining_orders, 0), 3) AS late_delivery_pct,
       round(100.0 * excluded_orders
             / NULLIF(remaining_orders + excluded_orders, 0), 3)
           AS observations_lost_pct
FROM scenarios
ORDER BY scenario;

-- ---------------------------------------------------------------------
-- 10. Reconciliation against the verified Stage 2.3 counts. Every row
--     must show ok = true; any false row invalidates the analysis above
--     and must be investigated before any policy decision is made.
--     (Reference numbers are the verified expectations, not computed
--     results; every observed value is calculated live by SQL.)
-- ---------------------------------------------------------------------
WITH eligible AS (
    SELECT o.order_id,
           o.order_approved_at                   AS approval,
           o.order_delivered_carrier_date        AS handoff,
           o.order_delivered_customer_date       AS actual,
           o.order_estimated_delivery_date::date AS due,
           (o.order_delivered_customer_date)::date
               > o.order_estimated_delivery_date::date AS is_late
    FROM raw.orders o
    WHERE o.order_status = 'delivered'
      AND o.order_approved_at IS NOT NULL
      AND o.order_delivered_customer_date IS NOT NULL
      AND o.order_estimated_delivery_date IS NOT NULL
),
flagged AS (
    SELECT e.order_id, e.is_late,
           (e.handoff <= e.approval)       AS flag_early_handoff,
           (e.actual  <= e.approval)       AS flag_early_delivery,
           (e.actual  <  e.handoff)        AS flag_reversed,
           (e.due     <  e.approval::date) AS flag_early_promise,
           (e.handoff IS NULL)             AS flag_missing_handoff
    FROM eligible e
),
classified AS (
    SELECT f.order_id, f.is_late,
           COALESCE(f.flag_early_handoff, FALSE) AS flag_early_handoff,
           f.flag_early_delivery,
           COALESCE(f.flag_reversed, FALSE)      AS flag_reversed,
           f.flag_early_promise,
           f.flag_missing_handoff,
           COALESCE(f.flag_early_handoff, FALSE)
               OR f.flag_early_delivery
               OR COALESCE(f.flag_reversed, FALSE)
               OR f.flag_early_promise
               OR f.flag_missing_handoff         AS any_flag
    FROM flagged f
),
recon AS (
    SELECT 'raw.orders rows' AS label,
           (SELECT count(*) FROM raw.orders) AS observed,
           99441 AS expected
    UNION ALL
    SELECT 'delivered orders',
           (SELECT count(*) FROM raw.orders WHERE order_status = 'delivered'),
           96478
    UNION ALL
    SELECT 'comparable deliveries (dates valid, approval not required)',
           (SELECT count(*) FROM raw.orders
             WHERE order_status = 'delivered'
               AND order_delivered_customer_date IS NOT NULL
               AND order_estimated_delivery_date IS NOT NULL),
           96470
    UNION ALL
    SELECT 'comparable deliveries with approval',
           (SELECT count(*) FROM classified),
           96456
    UNION ALL
    SELECT 'late deliveries among comparable with approval',
           (SELECT count(*) FROM classified WHERE is_late),
           6534
    UNION ALL
    SELECT 'late delivery rate among comparable with approval (pct)',
           (SELECT round(100.0 * count(*) FILTER (WHERE is_late)
                         / NULLIF(count(*), 0), 3) FROM classified),
           6.774
    UNION ALL
    SELECT 'flag 1: handoff at/before approval',
           (SELECT count(*) FROM classified WHERE flag_early_handoff),
           1350
    UNION ALL
    SELECT 'flag 2: delivery at/before approval',
           (SELECT count(*) FROM classified WHERE flag_early_delivery),
           61
    UNION ALL
    SELECT 'flag 3: delivery before carrier handoff',
           (SELECT count(*) FROM classified WHERE flag_reversed),
           23
    UNION ALL
    SELECT 'flag 4: estimated day before approval day',
           (SELECT count(*) FROM classified WHERE flag_early_promise),
           4
    UNION ALL
    SELECT 'flag 5: missing carrier handoff (approved, delivered)',
           (SELECT count(*) FROM classified WHERE flag_missing_handoff),
           1
    UNION ALL
    SELECT 'distinct orders with >=1 timing flag (distinct union)',
           (SELECT count(*) FROM classified WHERE any_flag),
           1375
    UNION ALL
    SELECT 'total raw records across the 9 tables',
           (SELECT count(*) FROM raw.customers)
         + (SELECT count(*) FROM raw.orders)
         + (SELECT count(*) FROM raw.order_items)
         + (SELECT count(*) FROM raw.order_payments)
         + (SELECT count(*) FROM raw.order_reviews)
         + (SELECT count(*) FROM raw.products)
         + (SELECT count(*) FROM raw.sellers)
         + (SELECT count(*) FROM raw.geolocation)
         + (SELECT count(*) FROM raw.category_translation),
           1550922
)
SELECT label, observed, expected, (observed IS NOT DISTINCT FROM expected) AS ok,
       CASE WHEN count(*) OVER () = 13
                 AND bool_and(observed IS NOT DISTINCT FROM expected) OVER ()
            THEN 'PASS' ELSE 'REVIEW' END AS overall_status
FROM recon
ORDER BY ok ASC, label ASC;

-- ---------------------------------------------------------------------
-- END. No exclusion policy is chosen in this file. Review the actual
-- query results first; only then decide (Stage 2.4B or later) how the
-- modelling population should treat these 1,375 flagged orders.
-- ---------------------------------------------------------------------
