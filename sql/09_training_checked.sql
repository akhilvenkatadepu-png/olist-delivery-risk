-- Olist Stage 3C.1 | one row per retrospective Strategy E training order.
-- Eligibility is historical. IDs are grouping keys, and is_mature is an
-- analysis filter only. Confirm point-in-time availability before modelling.
-- Only labels observed strictly before the May cutoff are exposed.
WITH training AS MATERIALIZED (
    SELECT m.order_id, m.customer_id, m.order_purchase_timestamp AS purchased,
           m.order_approved_at AS approved, m.order_estimated_delivery_date AS due,
           o.order_delivered_customer_date < TIMESTAMP '2018-05-01' AS is_mature,
           CASE WHEN o.order_delivered_customer_date < TIMESTAMP '2018-05-01'
                THEN m.late_delivery END AS late_delivery
    FROM staging.order_modeling_population m
    JOIN staging.stg_orders o USING (order_id)
    WHERE m.order_approved_at >= TIMESTAMP '2016-09-15'
      AND m.order_approved_at <  TIMESTAMP '2018-05-01'
), items AS (
    -- Product and seller lookups have unique keys (Stage 2.4B).
    -- No label is joined to individual lines.
    SELECT i.order_id, count(*) AS item_count,
           count(DISTINCT i.product_id) AS product_count,
           count(DISTINCT i.seller_id) AS seller_count,
           min(i.seller_id) AS seller_id, min(s.seller_state) AS seller_state,
           array_agg(DISTINCT s.seller_state) AS states,
           bool_or(s.seller_state IS NULL) AS unknown_state,
           CASE WHEN count(i.price)=count(*) THEN sum(i.price) END AS merchandise,
           CASE WHEN count(i.freight_value)=count(*) THEN sum(i.freight_value) END AS freight,
           count(p.product_category_name) AS named,
           count(DISTINCT p.product_category_name) AS category_count,
           min(p.product_category_name) AS category,
           CASE WHEN count(p.product_weight_g_clean)=count(*)
                THEN sum(p.product_weight_g_clean) END AS grams,
           CASE WHEN count(*) FILTER (WHERE p.product_length_cm>0
                                         AND p.product_height_cm>0
                                         AND p.product_width_cm>0) = count(*)
                THEN sum(p.product_length_cm::numeric*p.product_height_cm*p.product_width_cm)
           END AS volume
    FROM staging.stg_order_items i
    JOIN training t ON t.order_id=i.order_id
    LEFT JOIN staging.stg_products p ON p.product_id=i.product_id
    LEFT JOIN staging.stg_sellers s ON s.seller_id=i.seller_id
    GROUP BY i.order_id
), classified AS (
    SELECT t.order_id, t.approved, t.purchased, t.due, t.is_mature, t.late_delivery,
           c.customer_unique_id, c.customer_state,
           a.seller_id, a.seller_state, a.seller_count, a.item_count, a.product_count,
           a.merchandise, a.freight, a.category, a.grams, a.volume,
           CASE WHEN a.order_id IS NULL THEN 'no_items'
                WHEN a.unknown_state OR c.customer_state IS NULL THEN 'unknown'
                WHEN NOT (c.customer_state=ANY(a.states)) THEN 'all_interstate'
                WHEN cardinality(a.states)=1 THEN 'same_state'
                ELSE 'mixed' END AS geography,
           CASE WHEN a.order_id IS NULL THEN 'no_items'
                WHEN a.named=0 THEN 'missing_category'
                WHEN a.named<a.item_count THEN 'partial_category_coverage'
                WHEN a.category_count>1 THEN 'multi_category'
                ELSE 'single_category' END AS category_scope
    FROM training t
    LEFT JOIN staging.stg_customers c ON c.customer_id=t.customer_id
    LEFT JOIN items a ON a.order_id=t.order_id
)
SELECT order_id, customer_unique_id,
       CASE WHEN seller_count=1 THEN seller_id END AS seller_id,
       approved AS order_approved_at, is_mature, late_delivery,
       to_char(approved,'YYYY-MM') AS approval_month,
       extract(year FROM approved)::int AS approval_year,
       customer_state,
       CASE WHEN seller_count=1 THEN seller_state END AS single_seller_state,
       coalesce(seller_count,0) AS seller_count, geography AS seller_geography_bucket,
       coalesce(item_count,0) AS item_count, coalesce(product_count,0) AS distinct_product_count,
       merchandise AS total_merchandise_value, freight AS total_freight_value,
       freight/NULLIF(merchandise,0) AS freight_to_merchandise_ratio,
       merchandise/NULLIF(item_count,0) AS average_item_value,
       category_scope,
       CASE WHEN category_scope='single_category' THEN category END AS single_product_category,
       grams AS total_weight_g, volume AS total_volume_cm3,
       grams IS NULL AS incomplete_weight_coverage,
       volume IS NULL AS incomplete_dimension_coverage,
       due-approved::date AS promised_delivery_days,
       extract(epoch FROM (approved-purchased))/3600.0 AS approval_delay_hours,
       extract(isodow FROM approved)::int AS approval_weekday,
       extract(hour FROM approved)::int AS approval_hour
FROM classified
ORDER BY order_id;
