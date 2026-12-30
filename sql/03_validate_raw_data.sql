-- =====================================================================
-- 03_validate_raw_data.sql
-- Stage 2.3 — Validation of the freshly loaded raw layer
--
-- Runs inside the same psql --single-transaction session as 01 and 02.
-- Any RAISE EXCEPTION below aborts the transaction, rolling back the
-- entire initial import (tables + data). No BEGIN/COMMIT here; no
-- destructive statements; calculated results are computed by SQL and
-- only compared against previously verified reference statistics.
-- =====================================================================

-- ---------------------------------------------------------------------
-- 0. ASSERTIONS — expected versus actual row counts
--    Mismatch raises an exception and rolls back the whole import.
-- ---------------------------------------------------------------------
DO $$
DECLARE
    rec        record;
    actual     bigint;
    total_rows bigint := 0;
BEGIN
    FOR rec IN
        SELECT schema_name, table_name, expected FROM (VALUES
            ('raw', 'customers',            99441),
            ('raw', 'orders',               99441),
            ('raw', 'order_items',         112650),
            ('raw', 'order_payments',      103886),
            ('raw', 'order_reviews',       99224),
            ('raw', 'products',            32951),
            ('raw', 'sellers',              3095),
            ('raw', 'geolocation',       1000163),
            ('raw', 'category_translation',   71)
        ) AS t(schema_name, table_name, expected)
    LOOP
        EXECUTE format('SELECT count(*) FROM %I.%I',
                       rec.schema_name, rec.table_name) INTO actual;
        total_rows := total_rows + actual;
        IF actual <> rec.expected THEN
            RAISE EXCEPTION 'Row count mismatch for %.%: expected %, found %',
                rec.schema_name, rec.table_name, rec.expected, actual;
        END IF;
    END LOOP;

    IF total_rows <> 1550922 THEN
        RAISE EXCEPTION 'Total raw row count mismatch: expected 1550922, found %',
            total_rows;
    END IF;

    RAISE NOTICE 'Row-count assertions passed: % rows across 9 raw tables.',
        total_rows;
END $$;

-- ---------------------------------------------------------------------
-- 1. Expected versus actual row counts (report form)
-- ---------------------------------------------------------------------
SELECT 'customers' AS table_name, 99441 AS expected,
       (SELECT count(*) FROM raw.customers) AS actual,
       (SELECT count(*) FROM raw.customers) = 99441 AS ok
UNION ALL
SELECT 'orders', 99441,
       (SELECT count(*) FROM raw.orders),
       (SELECT count(*) FROM raw.orders) = 99441
UNION ALL
SELECT 'order_items', 112650,
       (SELECT count(*) FROM raw.order_items),
       (SELECT count(*) FROM raw.order_items) = 112650
UNION ALL
SELECT 'order_payments', 103886,
       (SELECT count(*) FROM raw.order_payments),
       (SELECT count(*) FROM raw.order_payments) = 103886
UNION ALL
SELECT 'order_reviews', 99224,
       (SELECT count(*) FROM raw.order_reviews),
       (SELECT count(*) FROM raw.order_reviews) = 99224
UNION ALL
SELECT 'products', 32951,
       (SELECT count(*) FROM raw.products),
       (SELECT count(*) FROM raw.products) = 32951
UNION ALL
SELECT 'sellers', 3095,
       (SELECT count(*) FROM raw.sellers),
       (SELECT count(*) FROM raw.sellers) = 3095
UNION ALL
SELECT 'geolocation', 1000163,
       (SELECT count(*) FROM raw.geolocation),
       (SELECT count(*) FROM raw.geolocation) = 1000163
UNION ALL
SELECT 'category_translation', 71,
       (SELECT count(*) FROM raw.category_translation),
       (SELECT count(*) FROM raw.category_translation) = 71
UNION ALL
SELECT 'TOTAL (all raw tables)', 1550922,
       (SELECT count(*) FROM raw.customers)
     + (SELECT count(*) FROM raw.orders)
     + (SELECT count(*) FROM raw.order_items)
     + (SELECT count(*) FROM raw.order_payments)
     + (SELECT count(*) FROM raw.order_reviews)
     + (SELECT count(*) FROM raw.products)
     + (SELECT count(*) FROM raw.sellers)
     + (SELECT count(*) FROM raw.geolocation)
     + (SELECT count(*) FROM raw.category_translation),
       ((SELECT count(*) FROM raw.customers)
     + (SELECT count(*) FROM raw.orders)
     + (SELECT count(*) FROM raw.order_items)
     + (SELECT count(*) FROM raw.order_payments)
     + (SELECT count(*) FROM raw.order_reviews)
     + (SELECT count(*) FROM raw.products)
     + (SELECT count(*) FROM raw.sellers)
     + (SELECT count(*) FROM raw.geolocation)
     + (SELECT count(*) FROM raw.category_translation)) = 1550922;

-- ---------------------------------------------------------------------
-- 2. Missing values in important columns (NULL counts)
-- ---------------------------------------------------------------------
SELECT 'orders.order_approved_at' AS column_name,
       count(*) FILTER (WHERE order_approved_at IS NULL) AS null_rows,
       round(100.0 * count(*) FILTER (WHERE order_approved_at IS NULL)
             / count(*), 3) AS null_pct
FROM raw.orders
UNION ALL
SELECT 'orders.order_delivered_carrier_date',
       count(*) FILTER (WHERE order_delivered_carrier_date IS NULL),
       round(100.0 * count(*) FILTER (WHERE order_delivered_carrier_date IS NULL)
             / count(*), 3)
FROM raw.orders
UNION ALL
SELECT 'orders.order_delivered_customer_date',
       count(*) FILTER (WHERE order_delivered_customer_date IS NULL),
       round(100.0 * count(*) FILTER (WHERE order_delivered_customer_date IS NULL)
             / count(*), 3)
FROM raw.orders
UNION ALL
SELECT 'products.product_category_name',
       count(*) FILTER (WHERE product_category_name IS NULL),
       round(100.0 * count(*) FILTER (WHERE product_category_name IS NULL)
             / count(*), 3)
FROM raw.products
UNION ALL
SELECT 'products.product_weight_g',
       count(*) FILTER (WHERE product_weight_g IS NULL),
       round(100.0 * count(*) FILTER (WHERE product_weight_g IS NULL)
             / count(*), 3)
FROM raw.products
UNION ALL
SELECT 'order_reviews.review_comment_title',
       count(*) FILTER (WHERE review_comment_title IS NULL),
       round(100.0 * count(*) FILTER (WHERE review_comment_title IS NULL)
             / count(*), 3)
FROM raw.order_reviews
UNION ALL
SELECT 'order_reviews.review_comment_message',
       count(*) FILTER (WHERE review_comment_message IS NULL),
       round(100.0 * count(*) FILTER (WHERE review_comment_message IS NULL)
             / count(*), 3)
FROM raw.order_reviews
ORDER BY column_name;

-- ---------------------------------------------------------------------
-- 3. Candidate key uniqueness (single-column)
-- ---------------------------------------------------------------------
SELECT 'customers.customer_id' AS candidate_key,
       count(*) AS total_rows,
       count(DISTINCT customer_id) AS distinct_values,
       count(*) = count(DISTINCT customer_id) AS is_unique
FROM raw.customers
UNION ALL
SELECT 'customers.customer_unique_id (expected NOT unique)',
       count(*), count(DISTINCT customer_unique_id),
       count(*) = count(DISTINCT customer_unique_id)
FROM raw.customers
UNION ALL
SELECT 'orders.order_id',
       count(*), count(DISTINCT order_id),
       count(*) = count(DISTINCT order_id)
FROM raw.orders
UNION ALL
SELECT 'products.product_id',
       count(*), count(DISTINCT product_id),
       count(*) = count(DISTINCT product_id)
FROM raw.products
UNION ALL
SELECT 'sellers.seller_id',
       count(*), count(DISTINCT seller_id),
       count(*) = count(DISTINCT seller_id)
FROM raw.sellers
UNION ALL
SELECT 'order_reviews.review_id (expected NOT unique)',
       count(*), count(DISTINCT review_id),
       count(*) = count(DISTINCT review_id)
FROM raw.order_reviews
UNION ALL
SELECT 'geolocation.zip_code_prefix (expected NOT unique)',
       count(*), count(DISTINCT geolocation_zip_code_prefix),
       count(*) = count(DISTINCT geolocation_zip_code_prefix)
FROM raw.geolocation
ORDER BY candidate_key;

-- ---------------------------------------------------------------------
-- 4. Composite candidate key uniqueness
-- ---------------------------------------------------------------------
SELECT 'order_items (order_id, order_item_id)' AS candidate_key,
       count(*) AS total_rows,
       count(DISTINCT (order_id, order_item_id)) AS distinct_values,
       count(*) = count(DISTINCT (order_id, order_item_id)) AS is_unique
FROM raw.order_items
UNION ALL
SELECT 'order_payments (order_id, payment_sequential)',
       count(*),
       count(DISTINCT (order_id, payment_sequential)),
       count(*) = count(DISTINCT (order_id, payment_sequential))
FROM raw.order_payments
UNION ALL
SELECT 'order_reviews (review_id, order_id) — verified unique in source',
       count(*),
       count(DISTINCT (review_id, order_id)),
       count(*) = count(DISTINCT (review_id, order_id))
FROM raw.order_reviews;

-- ---------------------------------------------------------------------
-- 5. Referential integrity (NOT EXISTS: safe when parent keys repeat;
--    a LEFT JOIN to a non-unique parent would multiply rows)
-- ---------------------------------------------------------------------
SELECT 'orders.customer_id -> customers.customer_id' AS relationship,
       count(*) AS orphan_rows
FROM raw.orders o
WHERE NOT EXISTS (SELECT 1 FROM raw.customers c
                  WHERE c.customer_id = o.customer_id)
UNION ALL
SELECT 'order_items.order_id -> orders.order_id',
       count(*)
FROM raw.order_items i
WHERE NOT EXISTS (SELECT 1 FROM raw.orders o
                  WHERE o.order_id = i.order_id)
UNION ALL
SELECT 'order_items.product_id -> products.product_id',
       count(*)
FROM raw.order_items i
WHERE NOT EXISTS (SELECT 1 FROM raw.products p
                  WHERE p.product_id = i.product_id)
UNION ALL
SELECT 'order_items.seller_id -> sellers.seller_id',
       count(*)
FROM raw.order_items i
WHERE NOT EXISTS (SELECT 1 FROM raw.sellers s
                  WHERE s.seller_id = i.seller_id)
UNION ALL
SELECT 'order_payments.order_id -> orders.order_id',
       count(*)
FROM raw.order_payments pay
WHERE NOT EXISTS (SELECT 1 FROM raw.orders o
                  WHERE o.order_id = pay.order_id)
UNION ALL
SELECT 'order_reviews.order_id -> orders.order_id',
       count(*)
FROM raw.order_reviews r
WHERE NOT EXISTS (SELECT 1 FROM raw.orders o
                  WHERE o.order_id = r.order_id)
UNION ALL
SELECT 'products.product_category_name -> category_translation (NULL categories excluded)',
       count(*)
FROM raw.products p
WHERE p.product_category_name IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM raw.category_translation t
                  WHERE t.product_category_name = p.product_category_name)
UNION ALL
SELECT 'customers.zip_prefix -> geolocation.zip_prefix (coverage)',
       count(*)
FROM raw.customers cu
WHERE NOT EXISTS (SELECT 1 FROM raw.geolocation g
                  WHERE g.geolocation_zip_code_prefix = cu.customer_zip_code_prefix)
UNION ALL
SELECT 'sellers.zip_prefix -> geolocation.zip_prefix (coverage)',
       count(*)
FROM raw.sellers se
WHERE NOT EXISTS (SELECT 1 FROM raw.geolocation g
                  WHERE g.geolocation_zip_code_prefix = se.seller_zip_code_prefix)
ORDER BY relationship;

-- ---------------------------------------------------------------------
-- 6. Order status distribution
-- ---------------------------------------------------------------------
SELECT order_status,
       count(*) AS orders,
       round(100.0 * count(*) / sum(count(*)) OVER (), 3) AS pct
FROM raw.orders
GROUP BY order_status
ORDER BY count(*) DESC;

-- ---------------------------------------------------------------------
-- 7. Late delivery statistics — calculated independently in SQL.
--    Late = actual delivery calendar date > estimated delivery
--    calendar date, compared ONLY for delivered orders with both
--    dates present. Reference figures come from the Stage 1 audit and
--    are asserted below (7a); the numbers themselves are never
--    hardcoded into the calculation.
-- ---------------------------------------------------------------------

-- 7a. Independent calculation
WITH comparable AS (
    SELECT order_id,
           order_approved_at,
           (order_delivered_customer_date)::date  AS actual_delivery_date,
           (order_estimated_delivery_date)::date  AS estimated_delivery_date
    FROM raw.orders
    WHERE order_status = 'delivered'
      AND order_delivered_customer_date IS NOT NULL
      AND order_estimated_delivery_date IS NOT NULL
)
SELECT
    (SELECT count(*) FROM raw.orders
      WHERE order_status = 'delivered')                         AS delivered_orders,
    count(*)                                                    AS comparable_deliveries,
    count(*) FILTER (WHERE order_approved_at IS NOT NULL)       AS comparable_with_approval,
    count(*) FILTER (WHERE order_approved_at IS NULL)           AS comparable_missing_approval,
    count(*) FILTER (WHERE actual_delivery_date
                           > estimated_delivery_date)           AS late_deliveries,
    count(*) FILTER (WHERE actual_delivery_date
                          <= estimated_delivery_date)           AS on_time_deliveries,
    round(100.0 * count(*) FILTER (WHERE actual_delivery_date
                                        > estimated_delivery_date)
          / count(*), 3)                                        AS late_delivery_pct
FROM comparable;

-- 7b. Cancelled orders that still carry a delivery timestamp (data quirk)
SELECT count(*) AS cancelled_orders_with_delivery_timestamp
FROM raw.orders
WHERE order_status = 'canceled'
  AND order_delivered_customer_date IS NOT NULL;

-- 7c. Assertions against the independently verified Stage 1 statistics.
--     Any mismatch raises an exception and rolls back the whole import.
DO $$
DECLARE
    delivered_orders        bigint;
    comparable_deliveries   bigint;
    comparable_with_approval bigint;
    late_deliveries         bigint;
    missing_approval        bigint;
    cancelled_with_delivery bigint;
BEGIN
    SELECT count(*) INTO delivered_orders
    FROM raw.orders
    WHERE order_status = 'delivered';

    SELECT count(*),
           count(*) FILTER (WHERE order_approved_at IS NOT NULL),
           count(*) FILTER (WHERE (order_delivered_customer_date)::date
                                 > order_estimated_delivery_date),
           count(*) FILTER (WHERE order_approved_at IS NULL)
    INTO comparable_deliveries, comparable_with_approval,
         late_deliveries, missing_approval
    FROM raw.orders
    WHERE order_status = 'delivered'
      AND order_delivered_customer_date IS NOT NULL
      AND order_estimated_delivery_date IS NOT NULL;

    SELECT count(*) INTO cancelled_with_delivery
    FROM raw.orders
    WHERE order_status = 'canceled'
      AND order_delivered_customer_date IS NOT NULL;

    IF delivered_orders <> 96478 THEN
        RAISE EXCEPTION 'Delivered orders: expected 96478, found %',
            delivered_orders;
    END IF;
    IF comparable_deliveries <> 96470 THEN
        RAISE EXCEPTION 'Comparable deliveries: expected 96470, found %',
            comparable_deliveries;
    END IF;
    IF comparable_with_approval <> 96456 THEN
        RAISE EXCEPTION 'Comparable deliveries with approval: expected 96456, found %',
            comparable_with_approval;
    END IF;
    IF late_deliveries <> 6534 THEN
        RAISE EXCEPTION 'Late deliveries: expected 6534, found %',
            late_deliveries;
    END IF;
    IF missing_approval <> 14 THEN
        RAISE EXCEPTION 'Missing approval among comparable deliveries: expected 14, found %',
            missing_approval;
    END IF;
    IF cancelled_with_delivery <> 6 THEN
        RAISE EXCEPTION 'Cancelled orders with delivery timestamp: expected 6, found %',
            cancelled_with_delivery;
    END IF;

    RAISE NOTICE 'Business-statistic assertions passed (delivered %, comparable %, late %).',
        delivered_orders, comparable_deliveries, late_deliveries;
END $$;

-- ---------------------------------------------------------------------
-- 8. Timestamp inconsistencies (NULL pairs excluded by FILTER semantics)
-- ---------------------------------------------------------------------
SELECT 'order_approved_at < order_purchase_timestamp' AS consistency_check,
       count(*) FILTER (WHERE order_approved_at
                             < order_purchase_timestamp) AS violating_rows
FROM raw.orders
UNION ALL
SELECT 'order_delivered_customer_date < order_approved_at',
       count(*) FILTER (WHERE order_delivered_customer_date
                             < order_approved_at)
FROM raw.orders
UNION ALL
SELECT 'order_delivered_customer_date < order_purchase_timestamp',
       count(*) FILTER (WHERE order_delivered_customer_date
                             < order_purchase_timestamp)
FROM raw.orders
UNION ALL
SELECT 'order_delivered_customer_date < order_delivered_carrier_date',
       count(*) FILTER (WHERE order_delivered_customer_date
                             < order_delivered_carrier_date)
FROM raw.orders
ORDER BY consistency_check;

-- ---------------------------------------------------------------------
-- 9. Duplicate geolocation rows (exact full-row duplicates, preserved
--    by design in the raw layer). Stage 1 verified: 261,831.
-- ---------------------------------------------------------------------
SELECT count(*) AS total_rows,
       count(DISTINCT (geolocation_zip_code_prefix, geolocation_lat,
                       geolocation_lng, geolocation_city,
                       geolocation_state)) AS distinct_full_rows,
       count(*) - count(DISTINCT (geolocation_zip_code_prefix,
                                  geolocation_lat, geolocation_lng,
                                  geolocation_city, geolocation_state))
            AS exact_duplicate_rows
FROM raw.geolocation;

DO $$
DECLARE
    dup_rows bigint;
BEGIN
    SELECT count(*) - count(DISTINCT (geolocation_zip_code_prefix,
                                      geolocation_lat, geolocation_lng,
                                      geolocation_city, geolocation_state))
    INTO dup_rows
    FROM raw.geolocation;

    IF dup_rows <> 261831 THEN
        RAISE EXCEPTION 'Geolocation exact duplicate rows: expected 261831 (Stage 1 verified), found %',
            dup_rows;
    END IF;

    RAISE NOTICE 'Geolocation duplicate-row assertion passed (% duplicates preserved).',
        dup_rows;
END $$;

-- ---------------------------------------------------------------------
-- 10. Distinct customers by customer_unique_id (repeat-buyer analysis)
-- ---------------------------------------------------------------------
SELECT count(*) AS customer_rows,
       count(DISTINCT customer_unique_id) AS distinct_unique_customers,
       count(*) - count(DISTINCT customer_unique_id) AS repeat_buyer_extra_rows
FROM raw.customers;
