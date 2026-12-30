-- 06_validate_checked.sql | Olist Stage 2.4B | run via psql, -X -1 -v ON_ERROR_STOP=1
-- Execute with 05_staging_checked.sql. Only the counts travel to the psql client.
-- One list of checks drives BOTH the report and the rollback decision.
-- Fixed counts below describe the audited Olist snapshot, not future refreshes.
\set ON_ERROR_STOP on
WITH
geo AS MATERIALIZED (
    SELECT geolocation_zip_code_prefix AS zip, count(*) AS n
    FROM staging.stg_geolocation GROUP BY geolocation_zip_code_prefix
),
quality AS MATERIALIZED (
    SELECT order_id, order_status, order_approved_at, order_delivered_customer_date,
           order_estimated_delivery_date, is_comparable_approved,
           flag_early_handoff, flag_early_delivery, flag_reversed,
           flag_early_promise, flag_missing_handoff, any_timing_flag,
           primary_model_eligible, strict_model_eligible, exclusion_reason
    FROM staging.order_quality_flags
),
model AS MATERIALIZED (
    SELECT order_id, late_delivery FROM staging.order_modeling_population
),
strict_set AS MATERIALIZED (
    SELECT m.order_id, m.late_delivery FROM model m
    JOIN quality q USING (order_id) WHERE q.strict_model_eligible
),
-- Independently reconstruct membership and the calendar-day label from raw.
reference AS MATERIALIZED (
    SELECT btrim(order_id) AS order_id,
           (order_delivered_customer_date::date > order_estimated_delivery_date)::int AS target,
           (order_delivered_carrier_date > order_approved_at AND
            order_delivered_customer_date >= order_delivered_carrier_date) IS TRUE AS strict_ok
    FROM raw.orders
    WHERE btrim(order_status) = 'delivered'
      AND order_delivered_customer_date > order_approved_at
      AND order_estimated_delivery_date >= order_approved_at::date
),
checks(label, observed, expected) AS (
    VALUES
    ('01 raw.orders', (SELECT count(*) FROM raw.orders), 99441),
    ('02 staging.stg_orders', (SELECT count(*) FROM staging.stg_orders), 99441),
    ('01 raw.customers', (SELECT count(*) FROM raw.customers), 99441),
    ('02 staging.stg_customers', (SELECT count(*) FROM staging.stg_customers), 99441),
    ('01 raw.order_items', (SELECT count(*) FROM raw.order_items), 112650),
    ('02 staging.stg_order_items', (SELECT count(*) FROM staging.stg_order_items), 112650),
    ('01 raw.order_payments', (SELECT count(*) FROM raw.order_payments), 103886),
    ('02 staging.stg_order_payments', (SELECT count(*) FROM staging.stg_order_payments), 103886),
    ('01 raw.order_reviews', (SELECT count(*) FROM raw.order_reviews), 99224),
    ('02 staging.stg_order_reviews', (SELECT count(*) FROM staging.stg_order_reviews), 99224),
    ('01 raw.products', (SELECT count(*) FROM raw.products), 32951),
    ('02 staging.stg_products', (SELECT count(*) FROM staging.stg_products), 32951),
    ('01 raw.sellers', (SELECT count(*) FROM raw.sellers), 3095),
    ('02 staging.stg_sellers', (SELECT count(*) FROM staging.stg_sellers), 3095),
    ('01 raw.category_translation', (SELECT count(*) FROM raw.category_translation), 71),
    ('02 staging.stg_category_translation', (SELECT count(*) FROM staging.stg_category_translation), 71),
    ('01 raw.geolocation', (SELECT count(*) FROM raw.geolocation), 1000163),
    ('03 orders missing or repeated keys', (SELECT count(*) FROM
        (SELECT 1 FROM staging.stg_orders GROUP BY order_id
         HAVING order_id IS NULL OR count(*) > 1) AS invalid), 0),
    ('03 customers missing or repeated keys', (SELECT count(*) FROM
        (SELECT 1 FROM staging.stg_customers GROUP BY customer_id
         HAVING customer_id IS NULL OR count(*) > 1) AS invalid), 0),
    ('03 products missing or repeated keys', (SELECT count(*) FROM
        (SELECT 1 FROM staging.stg_products GROUP BY product_id
         HAVING product_id IS NULL OR count(*) > 1) AS invalid), 0),
    ('03 sellers missing or repeated keys', (SELECT count(*) FROM
        (SELECT 1 FROM staging.stg_sellers GROUP BY seller_id
         HAVING seller_id IS NULL OR count(*) > 1) AS invalid), 0),
    ('03 category_translation missing or repeated keys', (SELECT count(*) FROM
        (SELECT 1 FROM staging.stg_category_translation GROUP BY product_category_name
         HAVING product_category_name IS NULL OR count(*) > 1) AS invalid), 0),
    ('03 order_items missing or repeated keys', (SELECT count(*) FROM
        (SELECT 1 FROM staging.stg_order_items GROUP BY order_id, order_item_id
         HAVING order_id IS NULL OR order_item_id IS NULL OR count(*) > 1) AS invalid), 0),
    ('03 order_payments missing or repeated keys', (SELECT count(*) FROM
        (SELECT 1 FROM staging.stg_order_payments GROUP BY order_id, payment_sequential
         HAVING order_id IS NULL OR payment_sequential IS NULL OR count(*) > 1) AS invalid), 0),
    ('03 order_reviews missing or repeated keys', (SELECT count(*) FROM
        (SELECT 1 FROM staging.stg_order_reviews GROUP BY review_id, order_id
         HAVING review_id IS NULL OR order_id IS NULL OR count(*) > 1) AS invalid), 0),
    ('04 orders unmatched customer_id', (SELECT count(*) FROM staging.stg_orders c
        WHERE NOT EXISTS (SELECT FROM staging.stg_customers p WHERE p.customer_id=c.customer_id)), 0),
    ('04 order_items unmatched order_id', (SELECT count(*) FROM staging.stg_order_items c
        WHERE NOT EXISTS (SELECT FROM staging.stg_orders p WHERE p.order_id=c.order_id)), 0),
    ('04 order_items unmatched product_id', (SELECT count(*) FROM staging.stg_order_items c
        WHERE NOT EXISTS (SELECT FROM staging.stg_products p WHERE p.product_id=c.product_id)), 0),
    ('04 order_items unmatched seller_id', (SELECT count(*) FROM staging.stg_order_items c
        WHERE NOT EXISTS (SELECT FROM staging.stg_sellers p WHERE p.seller_id=c.seller_id)), 0),
    ('04 order_payments unmatched order_id', (SELECT count(*) FROM staging.stg_order_payments c
        WHERE NOT EXISTS (SELECT FROM staging.stg_orders p WHERE p.order_id=c.order_id)), 0),
    ('04 order_reviews unmatched order_id', (SELECT count(*) FROM staging.stg_order_reviews c
        WHERE NOT EXISTS (SELECT FROM staging.stg_orders p WHERE p.order_id=c.order_id)), 0),
    ('05 missing order attributes', (SELECT count(*) FROM staging.stg_orders
        WHERE order_status IS NULL OR order_purchase_timestamp IS NULL
           OR order_estimated_delivery_date IS NULL OR customer_id IS NULL), 0),
    ('05 missing customer identity or ZIP', (SELECT count(*) FROM staging.stg_customers
        WHERE customer_unique_id IS NULL OR customer_zip_code_prefix IS NULL), 0),
    ('05 missing seller ZIP', (SELECT count(*) FROM staging.stg_sellers WHERE seller_zip_code_prefix IS NULL), 0),
    ('05 missing geolocation ZIP', (SELECT count(*) FROM geo WHERE zip IS NULL), 0),
    ('06 unique original geolocations', (SELECT sum(n) FROM geo), 738332),
    ('06 distinct ZIP prefixes', (SELECT count(*) FROM geo), 19015),
    ('06 duplicate rows removed', (SELECT count(*) FROM raw.geolocation) - (SELECT sum(n) FROM geo), 261831),
    ('06 known customer ZIP gaps', (SELECT count(*) FROM staging.stg_customers c
        WHERE NOT EXISTS (SELECT FROM geo g WHERE g.zip=c.customer_zip_code_prefix)), 278),
    ('06 known seller ZIP gaps', (SELECT count(*) FROM staging.stg_sellers s
        WHERE NOT EXISTS (SELECT FROM geo g WHERE g.zip=s.seller_zip_code_prefix)), 7),
    ('06 products with untranslated categories', (SELECT count(*) FROM staging.stg_products p
        WHERE p.product_category_name IS NOT NULL AND NOT EXISTS
        (SELECT FROM staging.stg_category_translation t WHERE t.product_category_name=p.product_category_name)), 13),
    ('07 original missing weight', (SELECT count(*) FROM staging.stg_products WHERE product_weight_is_missing), 2),
    ('07 zero weight', (SELECT count(*) FROM staging.stg_products WHERE product_weight_g=0), 4),
    ('07 invalid weight', (SELECT count(*) FROM staging.stg_products WHERE product_weight_is_invalid), 4),
    ('07 missing cleaned weight', (SELECT count(*) FROM staging.stg_products WHERE product_weight_g_clean IS NULL), 6),
    ('07 weight transformation errors', (SELECT count(*) FROM staging.stg_products WHERE
         product_weight_g_clean IS DISTINCT FROM (CASE WHEN product_weight_g>0 THEN product_weight_g END)
      OR product_weight_is_missing IS DISTINCT FROM (product_weight_g IS NULL)
      OR product_weight_is_invalid IS DISTINCT FROM ((product_weight_g<=0) IS TRUE)), 0),
    ('08 orders in quality view', (SELECT count(*) FROM quality), 99441),
    ('08 distinct quality order IDs', (SELECT count(DISTINCT order_id) FROM quality), 99441),
    ('08 delivered', (SELECT count(*) FROM quality WHERE order_status='delivered'), 96478),
    ('08 comparable delivered', (SELECT count(*) FROM quality WHERE order_status='delivered'
        AND order_delivered_customer_date IS NOT NULL AND order_estimated_delivery_date IS NOT NULL), 96470),
    ('08 comparable approved', (SELECT count(*) FROM quality WHERE is_comparable_approved), 96456),
    ('08 comparable approved late', (SELECT count(*) FROM quality WHERE is_comparable_approved
        AND order_delivered_customer_date::date > order_estimated_delivery_date), 6534),
    ('08 early handoff', (SELECT count(*) FROM quality WHERE flag_early_handoff), 1350),
    ('08 early delivery', (SELECT count(*) FROM quality WHERE flag_early_delivery), 61),
    ('08 reversed', (SELECT count(*) FROM quality WHERE flag_reversed), 23),
    ('08 early promise', (SELECT count(*) FROM quality WHERE flag_early_promise), 4),
    ('08 missing handoff', (SELECT count(*) FROM quality WHERE flag_missing_handoff), 1),
    ('08 overlap of early delivery and promise', (SELECT count(*) FROM quality
        WHERE flag_early_delivery AND flag_early_promise), 3),
    ('08 timing union', (SELECT count(*) FROM quality WHERE any_timing_flag), 1375),
    ('08 contradictory flags or inclusion rules', (SELECT count(*) FROM quality WHERE
           any_timing_flag IS DISTINCT FROM (flag_early_handoff OR flag_early_delivery OR flag_reversed
                                            OR flag_early_promise OR flag_missing_handoff)
        OR (NOT is_comparable_approved AND any_timing_flag)
        OR primary_model_eligible IS DISTINCT FROM (is_comparable_approved AND NOT (flag_early_delivery OR flag_early_promise))
        OR primary_model_eligible IS DISTINCT FROM (exclusion_reason IS NULL)
        OR strict_model_eligible IS DISTINCT FROM (is_comparable_approved AND NOT any_timing_flag)
        OR (strict_model_eligible AND NOT primary_model_eligible)), 0),
    ('09 not delivered', (SELECT count(*) FROM quality WHERE exclusion_reason='not_delivered'), 2963),
    ('09 missing approval or delivery date', (SELECT count(*) FROM quality WHERE exclusion_reason
        IN ('missing_approval','missing_actual_delivery','missing_estimated_delivery')), 22),
    ('09 already delivered', (SELECT count(*) FROM quality WHERE exclusion_reason='delivered_at_or_before_approval'), 61),
    ('09 expired promise only', (SELECT count(*) FROM quality WHERE exclusion_reason='estimated_before_approval_day'), 1),
    ('10 primary orders', (SELECT count(*) FROM model), 96394),
    ('10 distinct primary orders', (SELECT count(DISTINCT order_id) FROM model), 96394),
    ('10 primary late', (SELECT count(*) FROM model WHERE late_delivery=1), 6532),
    ('10 primary on time', (SELECT count(*) FROM model WHERE late_delivery=0), 89862),
    ('10 missing or nonbinary labels', (SELECT count(*) FROM model WHERE late_delivery IS NULL OR late_delivery NOT IN (0,1)), 0),
    ('10 late rate percent', (SELECT round(100.0*avg(late_delivery),3) FROM model), 6.776),
    ('10 order or label mismatches against raw', (SELECT count(*) FROM reference r FULL JOIN model m USING (order_id)
        WHERE r.order_id IS NULL OR m.order_id IS NULL OR r.target IS DISTINCT FROM m.late_delivery), 0),
    ('11 strict orders', (SELECT count(*) FROM strict_set), 95081),
    ('11 strict late', (SELECT count(*) FROM strict_set WHERE late_delivery=1), 6508),
    ('11 strict rate percent', (SELECT round(100.0*avg(late_delivery),3) FROM strict_set), 6.845),
    ('11 strict membership mismatches', (SELECT count(*) FROM (SELECT order_id FROM reference WHERE strict_ok) r
        FULL JOIN strict_set s USING (order_id) WHERE r.order_id IS NULL OR s.order_id IS NULL), 0),
    ('12 unexpected columns in modeling view', (SELECT count(*) FROM information_schema.columns
        WHERE table_schema='staging' AND table_name='order_modeling_population'
          AND column_name NOT IN ('order_id','customer_id','order_purchase_timestamp','order_approved_at',
                                  'order_estimated_delivery_date','late_delivery')), 0)
)
SELECT jsonb_agg(to_jsonb(c)) AS audit_rows,
       bool_and(observed IS NOT DISTINCT FROM expected) AS audit_passed,
       count(*) AS audit_count
FROM checks c
\gset

-- Display every check, with failures first. No second scan of the geography table.
SELECT label, observed, expected,
       CASE WHEN observed IS NOT DISTINCT FROM expected THEN 'PASS' ELSE 'FAIL' END AS result
FROM jsonb_to_recordset(:'audit_rows'::jsonb) AS r(label text, observed numeric, expected numeric)
ORDER BY result, label;

\if :audit_passed
SELECT coalesce(exclusion_reason, 'eligible') AS reason, count(*) AS orders
FROM staging.order_quality_flags GROUP BY exclusion_reason ORDER BY orders DESC;
SELECT 'Stage 2.4B PASS' AS validation, :audit_count AS checks_passed,
       count(*) AS primary_orders, sum(late_delivery) AS late_orders,
       round(100.0*avg(late_delivery),3) AS late_pct
FROM staging.order_modeling_population;
\else
DO $fail$
BEGIN
    RAISE EXCEPTION 'Stage 2.4B failed. See the FAIL rows at the top of the validation report.';
END
$fail$;
\endif
