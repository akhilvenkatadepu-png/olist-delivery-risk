-- 05_staging_checked.sql | Olist Stage 2.4B, PostgreSQL 18
-- Run in one psql transaction with 06_validate_checked.sql and ON_ERROR_STOP=1.
-- Creates or refreshes 11 staging views. No writes to raw tables.
-- All eligibility rules are retrospective. For live scoring, confirm when each
-- candidate field was actually known. Treat identifiers as join keys only.
-- For sensitivity analysis join order_quality_flags on order_id and filter
-- strict_model_eligible. Never include that indicator in the input matrix.

-- 1. Orders (column-preserving cleaned copy)
CREATE OR REPLACE VIEW staging.stg_orders AS
SELECT
    NULLIF(btrim(o.order_id), '')                       AS order_id,
    NULLIF(btrim(o.customer_id), '')                    AS customer_id,
    NULLIF(btrim(o.order_status), '')                   AS order_status,
    o.order_purchase_timestamp,
    o.order_approved_at,
    o.order_delivered_carrier_date,
    o.order_delivered_customer_date,
    o.order_estimated_delivery_date
FROM raw.orders o;

COMMENT ON VIEW staging.stg_orders IS
    'Cleaned orders (raw.orders). One row per order. Text trimmed, blanks to NULL; timestamps and the estimated DATE preserved; no rows removed.';

-- 2. Customers (repeated customer_unique_id kept — repeat buyers are real)
CREATE OR REPLACE VIEW staging.stg_customers AS
SELECT
    NULLIF(btrim(c.customer_id), '')              AS customer_id,
    NULLIF(btrim(c.customer_unique_id), '')       AS customer_unique_id,
    NULLIF(btrim(c.customer_zip_code_prefix), '') AS customer_zip_code_prefix,
    NULLIF(btrim(c.customer_city), '')            AS customer_city,
    NULLIF(btrim(c.customer_state), '')           AS customer_state
FROM raw.customers c;

COMMENT ON VIEW staging.stg_customers IS
    'Cleaned customers (raw.customers). One row per customer_id; customer_unique_id legitimately repeats. ZIP prefixes stay TEXT with leading zeros.';

-- 3. Order items (grain: one row per order line item)
CREATE OR REPLACE VIEW staging.stg_order_items AS
SELECT
    NULLIF(btrim(i.order_id), '')            AS order_id,
    i.order_item_id,
    NULLIF(btrim(i.product_id), '')          AS product_id,
    NULLIF(btrim(i.seller_id), '')           AS seller_id,
    i.shipping_limit_date,
    i.price,
    i.freight_value
FROM raw.order_items i;

COMMENT ON VIEW staging.stg_order_items IS
    'Cleaned order items (raw.order_items). Candidate key (order_id, order_item_id); order_id repeats by design. Monetary NUMERIC values untouched.';

-- 4. Order payments (grain: one row per payment record)
CREATE OR REPLACE VIEW staging.stg_order_payments AS
SELECT
    NULLIF(btrim(p.order_id), '')        AS order_id,
    p.payment_sequential,
    NULLIF(btrim(p.payment_type), '')    AS payment_type,
    p.payment_installments,
    p.payment_value
FROM raw.order_payments p;

COMMENT ON VIEW staging.stg_order_payments IS
    'Cleaned payments (raw.order_payments). Candidate key (order_id, payment_sequential); multiple payments per order kept.';

-- 5. Order reviews (grain preserved; review_id alone is NOT unique)
CREATE OR REPLACE VIEW staging.stg_order_reviews AS
SELECT
    NULLIF(btrim(r.review_id), '')            AS review_id,
    NULLIF(btrim(r.order_id), '')             AS order_id,
    r.review_score,
    NULLIF(btrim(r.review_comment_title), '')   AS review_comment_title,
    NULLIF(btrim(r.review_comment_message), '') AS review_comment_message,
    r.review_creation_date,
    r.review_answer_timestamp
FROM raw.order_reviews r;

COMMENT ON VIEW staging.stg_order_reviews IS
    'Cleaned reviews (raw.order_reviews). Composite candidate key (review_id, order_id); every raw review row preserved. Comment fields only trimmed/blank-to-NULL.';

-- 6. Products (original values + cleaned weight + indicators +
--    documented aliases for the source 'lenght' misspellings)
CREATE OR REPLACE VIEW staging.stg_products AS
SELECT
    NULLIF(btrim(p.product_id), '')                 AS product_id,
    NULLIF(btrim(p.product_category_name), '')      AS product_category_name,
    p.product_name_lenght,
    p.product_name_lenght        AS product_name_length,
    p.product_description_lenght,
    p.product_description_lenght AS product_description_length,
    p.product_photos_qty,
    p.product_weight_g,
    CASE
        WHEN p.product_weight_g IS NULL     THEN NULL
        WHEN p.product_weight_g <= 0        THEN NULL
        ELSE p.product_weight_g
    END                                          AS product_weight_g_clean,
    (p.product_weight_g IS NULL)                 AS product_weight_is_missing,
    (p.product_weight_g IS NOT NULL
     AND p.product_weight_g <= 0)                AS product_weight_is_invalid,
    p.product_length_cm,
    p.product_height_cm,
    p.product_width_cm
FROM raw.products p;

COMMENT ON VIEW staging.stg_products IS
    'Cleaned products (raw.products). Original weight preserved; product_weight_g_clean is NULL for missing or nonpositive weights (4 zero-weight, 2 missing rows expected). product_name_length / product_description_length are documented aliases of the misspelled source columns.';

COMMENT ON COLUMN staging.stg_products.product_name_length IS
    'Alias of source column product_name_lenght (source misspelling of "length"). Original column also exposed unchanged.';

COMMENT ON COLUMN staging.stg_products.product_description_length IS
    'Alias of source column product_description_lenght (source misspelling of "length"). Original column also exposed unchanged.';

-- 7. Sellers
CREATE OR REPLACE VIEW staging.stg_sellers AS
SELECT
    NULLIF(btrim(s.seller_id), '')              AS seller_id,
    NULLIF(btrim(s.seller_zip_code_prefix), '') AS seller_zip_code_prefix,
    NULLIF(btrim(s.seller_city), '')            AS seller_city,
    NULLIF(btrim(s.seller_state), '')           AS seller_state
FROM raw.sellers s;

COMMENT ON VIEW staging.stg_sellers IS
    'Cleaned sellers (raw.sellers). One row per seller_id. ZIP prefixes stay TEXT with leading zeros.';

-- 8. Geolocation (exact full-row duplicates removed in the VIEW only)
CREATE OR REPLACE VIEW staging.stg_geolocation AS
-- Deduplicate the original tuple BEFORE trimming. Keep different source rows
-- even when their cleaned city names coincide. ZIP is not a unique join key.
SELECT
    NULLIF(btrim(g.geolocation_zip_code_prefix), '') AS geolocation_zip_code_prefix,
    g.geolocation_lat,
    g.geolocation_lng,
    NULLIF(btrim(g.geolocation_city), '') AS geolocation_city,
    NULLIF(btrim(g.geolocation_state), '') AS geolocation_state
FROM (
    SELECT DISTINCT geolocation_zip_code_prefix, geolocation_lat, geolocation_lng,
                    geolocation_city, geolocation_state
    FROM raw.geolocation
) AS g;

COMMENT ON VIEW staging.stg_geolocation IS
    'Deduplicated geolocation (raw.geolocation). Exact full-row duplicates removed at view level only: expected 738,332 distinct rows over 19,015 ZIP prefixes. ZIP prefixes are NOT unique; coordinates are NOT aggregated per prefix.';

-- 9. Category translation
CREATE OR REPLACE VIEW staging.stg_category_translation AS
SELECT
    NULLIF(btrim(t.product_category_name), '')         AS product_category_name,
    NULLIF(btrim(t.product_category_name_english), '') AS product_category_name_english
FROM raw.category_translation t;

COMMENT ON VIEW staging.stg_category_translation IS
    'Category translation (raw.category_translation). One row per Portuguese category name.';

-- 10. Order quality flags (one row per original order; NULL-safe)
CREATE OR REPLACE VIEW staging.order_quality_flags AS
WITH base AS (
    SELECT
        o.order_id,
        o.customer_id,
        o.order_status,
        o.order_purchase_timestamp,
        o.order_approved_at,
        o.order_delivered_customer_date,
        o.order_delivered_carrier_date,
        o.order_estimated_delivery_date,
        (o.order_status IS NOT DISTINCT FROM 'delivered') AS is_delivered,
        (o.order_approved_at IS NOT NULL) AS has_approval,
        (o.order_delivered_customer_date IS NOT NULL
         AND o.order_estimated_delivery_date IS NOT NULL) AS has_comparable_dates
    FROM staging.stg_orders o
),
gated AS (
    SELECT
        b.order_id, b.customer_id, b.order_status, b.order_purchase_timestamp,
        b.order_approved_at, b.order_delivered_customer_date,
        b.order_delivered_carrier_date, b.order_estimated_delivery_date,
        b.is_delivered, b.has_approval, b.has_comparable_dates,
        (b.is_delivered AND b.has_approval AND b.has_comparable_dates)
            AS is_comparable_approved
    FROM base b
)
SELECT
    g.order_id,
    g.customer_id,
    g.order_status,
    g.order_purchase_timestamp,
    g.order_approved_at,
    g.order_delivered_customer_date,
    g.order_delivered_carrier_date,
    g.order_estimated_delivery_date,
    g.is_delivered,
    g.has_comparable_dates,
    g.has_approval,
    g.is_comparable_approved,
    (g.is_comparable_approved
     AND COALESCE(g.order_delivered_carrier_date <= g.order_approved_at,
                  FALSE)) AS flag_early_handoff,
    (g.is_comparable_approved
     AND g.order_delivered_customer_date <= g.order_approved_at)
        AS flag_early_delivery,
    (g.is_comparable_approved
     AND COALESCE(g.order_delivered_customer_date
                      < g.order_delivered_carrier_date, FALSE))
        AS flag_reversed,
    (g.is_comparable_approved
     AND g.order_estimated_delivery_date < (g.order_approved_at)::date)
        AS flag_early_promise,
    (g.is_comparable_approved
     AND g.order_delivered_carrier_date IS NULL) AS flag_missing_handoff,
    (g.is_comparable_approved
     AND (COALESCE(g.order_delivered_carrier_date <= g.order_approved_at, FALSE)
          OR g.order_delivered_customer_date <= g.order_approved_at
          OR COALESCE(g.order_delivered_customer_date
                          < g.order_delivered_carrier_date, FALSE)
          OR g.order_estimated_delivery_date < (g.order_approved_at)::date
          OR g.order_delivered_carrier_date IS NULL)) AS any_timing_flag,
    (g.is_comparable_approved
     AND g.order_delivered_customer_date > g.order_approved_at
     AND g.order_estimated_delivery_date >= (g.order_approved_at)::date)
        AS primary_model_eligible,
    (g.is_comparable_approved AND NOT (
        COALESCE(g.order_delivered_carrier_date <= g.order_approved_at, FALSE)
        OR g.order_delivered_customer_date <= g.order_approved_at
        OR COALESCE(g.order_delivered_customer_date
                        < g.order_delivered_carrier_date, FALSE)
        OR g.order_estimated_delivery_date < (g.order_approved_at)::date
        OR g.order_delivered_carrier_date IS NULL)) AS strict_model_eligible,
    CASE
        WHEN NOT g.is_delivered THEN 'not_delivered'
        WHEN g.order_approved_at IS NULL THEN 'missing_approval'
        WHEN g.order_delivered_customer_date IS NULL
            THEN 'missing_actual_delivery'
        WHEN g.order_estimated_delivery_date IS NULL
            THEN 'missing_estimated_delivery'
        WHEN g.order_delivered_customer_date <= g.order_approved_at
            THEN 'delivered_at_or_before_approval'
        WHEN g.order_estimated_delivery_date < (g.order_approved_at)::date
            THEN 'estimated_before_approval_day'
        ELSE NULL
    END AS exclusion_reason
FROM gated g;

COMMENT ON VIEW staging.order_quality_flags IS
    'One row per original order (99,441). The five timing flags match Stage 2.4A exactly and are defined ONLY within the 96,456 comparable approved population (FALSE elsewhere). Flags are DIAGNOSTIC ONLY — they encode post-approval facts and must never be predictive features. exclusion_reason precedence: not_delivered, missing_approval, missing_actual_delivery, missing_estimated_delivery, delivered_at_or_before_approval, estimated_before_approval_day; NULL = primary-eligible.';

-- 11. Modelling population (Strategy E — retrospective training base)
CREATE OR REPLACE VIEW staging.order_modeling_population AS
SELECT
    q.order_id,
    q.customer_id,
    q.order_purchase_timestamp,
    q.order_approved_at,
    q.order_estimated_delivery_date,
    ((q.order_delivered_customer_date)::date
         > q.order_estimated_delivery_date)::int AS late_delivery
FROM staging.order_quality_flags q
WHERE q.primary_model_eligible;

COMMENT ON VIEW staging.order_modeling_population IS
    'Retrospective training cohort. IDs are join keys. late_delivery is the label. Verify the original promised date was available at approval before using it. Use staging.order_quality_flags for diagnostics only.';
