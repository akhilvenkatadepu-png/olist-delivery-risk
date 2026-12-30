-- Olist Stage 3B | PostgreSQL 18 | read-only training EDA
-- Scope: retrospective Strategy E, approved 2016-09-15 through 2018-04-30.
-- Maturity proxy: customer delivery recorded before May 1, assuming no posting lag.
-- This conditions on completed deliveries and may underrepresent slow orders.
-- Associations are descriptive. Verify historical availability of the promise,
-- item, product, seller and customer values before using them for prediction.
-- No target is selected for a pending, validation or test order.

-- 1. Cutoff counts, with labels read only for mature orders.
WITH times AS (
    SELECT m.order_id, o.order_delivered_customer_date < TIMESTAMP '2018-05-01' AS ready
    FROM staging.order_modeling_population m
    JOIN staging.stg_orders o USING (order_id)
    WHERE m.order_approved_at >= TIMESTAMP '2016-09-15'
      AND m.order_approved_at < TIMESTAMP '2018-05-01'
), outcome AS (
    SELECT m.order_id, m.late_delivery AS y
    FROM staging.order_modeling_population m
    JOIN staging.stg_orders o USING (order_id)
    WHERE m.order_approved_at >= TIMESTAMP '2016-09-15'
      AND m.order_approved_at < TIMESTAMP '2018-05-01'
      AND o.order_delivered_customer_date < TIMESTAMP '2018-05-01'
)
SELECT (SELECT count(*) FROM times) AS training,
       count(*) AS mature, (SELECT count(*) FROM times WHERE NOT ready) AS pending,
       count(DISTINCT order_id) AS distinct_mature,
       count(*) FILTER (WHERE y IS NULL) AS missing_target,
       count(*) FILTER (WHERE y=1) AS late, count(*) FILTER (WHERE y=0) AS on_time,
       round(100*avg(y),3) AS baseline_late_pct
FROM outcome;

-- 9. Selection diagnostics first. No labels. Show the pending share in each
-- segment and compare monetary and promised-window summaries by cohort.
WITH train AS MATERIALIZED (
    SELECT m.order_id, m.customer_id, m.order_approved_at AS approved,
           m.order_estimated_delivery_date-m.order_approved_at::date AS days,
           o.order_delivered_customer_date < TIMESTAMP '2018-05-01' AS ready
    FROM staging.order_modeling_population m
    JOIN staging.stg_orders o USING (order_id)
    WHERE m.order_approved_at >= TIMESTAMP '2016-09-15'
      AND m.order_approved_at < TIMESTAMP '2018-05-01'
), costs AS (
    SELECT i.order_id,
           CASE WHEN count(price)=count(*) THEN sum(price) END AS value_brl,
           CASE WHEN count(freight_value)=count(*) THEN sum(freight_value) END AS freight
    FROM staging.stg_order_items i JOIN train t USING (order_id)
    GROUP BY i.order_id
), selection AS (
    SELECT t.*, c.customer_state, a.value_brl, a.freight
    FROM train t LEFT JOIN costs a USING (order_id)
    LEFT JOIN staging.stg_customers c ON c.customer_id=t.customer_id
)
SELECT CASE WHEN ready THEN 'mature' ELSE 'pending' END AS cohort,
       count(*) AS orders, count(days) AS n_days, round(avg(days),2) AS mean_promised_days,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY days)::numeric,1) AS median_days,
       count(value_brl) AS n_value, round(avg(value_brl),2) AS mean_value_brl,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY value_brl)::numeric,2) AS median_value_brl,
       count(freight) AS n_freight, round(avg(freight),2) AS mean_freight_brl,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY freight)::numeric,2) AS median_freight_brl
FROM selection GROUP BY ready ORDER BY ready DESC;

WITH train AS (
    SELECT m.order_id, m.customer_id, m.order_approved_at AS approved,
           o.order_delivered_customer_date < TIMESTAMP '2018-05-01' AS ready
    FROM staging.order_modeling_population m JOIN staging.stg_orders o USING (order_id)
    WHERE m.order_approved_at >= TIMESTAMP '2016-09-15'
      AND m.order_approved_at < TIMESTAMP '2018-05-01'
)
SELECT d.dimension, d.segment, count(*) AS orders,
       count(*) FILTER (WHERE ready) AS mature, count(*) FILTER (WHERE NOT ready) AS pending,
       round(100.0*count(*) FILTER (WHERE NOT ready)/NULLIF(count(*),0),3) AS pending_pct
FROM train t LEFT JOIN staging.stg_customers c ON c.customer_id=t.customer_id
CROSS JOIN LATERAL (VALUES ('month',to_char(approved,'YYYY-MM')),
                           ('state',coalesce(c.customer_state,'unknown'))) d(dimension,segment)
GROUP BY d.dimension,d.segment ORDER BY 1,2;

-- 2-8. Every displayed dimension assigns one bucket to each mature order.
-- Lookup joins use Stage 2.4B verified single-column keys. Item rows carry
-- no target. Collapse them before bringing in outcomes. Check join counts.
WITH train AS MATERIALIZED (
    SELECT m.order_id, o.order_delivered_customer_date < TIMESTAMP '2018-05-01' AS ready
    FROM staging.order_modeling_population m JOIN staging.stg_orders o USING (order_id)
    WHERE m.order_approved_at >= TIMESTAMP '2016-09-15'
      AND m.order_approved_at < TIMESTAMP '2018-05-01'
), mature AS MATERIALIZED (
    SELECT m.order_id, m.customer_id, m.late_delivery AS y,
           m.order_approved_at AS approved,
           m.order_estimated_delivery_date - m.order_approved_at::date AS days,
           extract(epoch FROM m.order_approved_at-m.order_purchase_timestamp)/3600 AS hours
    FROM staging.order_modeling_population m
    JOIN staging.stg_orders o USING (order_id)
    WHERE m.order_approved_at >= TIMESTAMP '2016-09-15'
      AND m.order_approved_at < TIMESTAMP '2018-05-01'
      AND o.order_delivered_customer_date < TIMESTAMP '2018-05-01'
), lines AS MATERIALIZED (
    SELECT i.order_id,i.seller_id,i.product_id,i.price,i.freight_value
    FROM staging.stg_order_items i JOIN mature m USING (order_id)
), items AS (
    SELECT i.order_id, count(*) AS n, count(DISTINCT i.product_id) AS products,
           count(DISTINCT i.seller_id) AS sellers,
           count(*) FILTER (WHERE s.seller_id IS NULL) AS no_seller,
           count(*) FILTER (WHERE p.product_id IS NULL) AS no_product,
           bool_or(s.seller_state IS NULL) AS incomplete_state,
           array_agg(DISTINCT s.seller_state) AS states,
           min(s.seller_state) AS seller_state,
           count(DISTINCT p.product_category_name) AS categories,
           min(p.product_category_name) AS category,
           min(tr.product_category_name_english) AS english,
           count(p.product_category_name) AS named,
           count(tr.product_category_name_english) AS translated,
           CASE WHEN count(i.price)=count(*) THEN sum(i.price) END AS value_brl,
           CASE WHEN count(i.freight_value)=count(*) THEN sum(i.freight_value) END AS freight,
           bool_or(p.product_weight_is_invalid) AS invalid_weight,
           bool_or(p.product_weight_is_missing OR p.product_id IS NULL) AS missing_weight,
           CASE WHEN count(p.product_weight_g_clean)=count(*)
                THEN sum(p.product_weight_g_clean) END AS grams,
           CASE WHEN count(*) FILTER (WHERE p.product_length_cm>0 AND p.product_height_cm>0
                                       AND p.product_width_cm>0)=count(*)
                THEN sum(p.product_length_cm::numeric*p.product_height_cm*p.product_width_cm)
           END AS volume_cm3
    FROM lines i
    LEFT JOIN staging.stg_products p USING (product_id)
    LEFT JOIN staging.stg_sellers s USING (seller_id)
    LEFT JOIN staging.stg_category_translation tr ON tr.product_category_name=p.product_category_name
    GROUP BY i.order_id
), enriched AS MATERIALIZED (
    SELECT m.y, m.approved, m.days, m.hours, m.order_id AS oid, c.customer_id AS matched_customer,
           c.customer_state, a.*,
           a.freight/NULLIF(a.value_brl,0) AS ratio, a.value_brl/NULLIF(a.n,0) AS avg_item,
           CASE WHEN n IS NULL THEN '[no items]'
                WHEN named=0 THEN '[missing category]'
                WHEN named<n THEN '[partial category coverage]'
                WHEN categories>1 THEN '[mixed categories]' ELSE 'single' END AS scope
    FROM mature m
    LEFT JOIN items a ON a.order_id=m.order_id
    LEFT JOIN staging.stg_customers c ON c.customer_id=m.customer_id
), top_categories AS (
    SELECT category FROM enriched WHERE scope='single'
    GROUP BY category ORDER BY count(*) DESC,category LIMIT 15
), base AS (
    SELECT count(*) AS n, count(*) FILTER (WHERE y=1) AS late,
           count(*) FILTER (WHERE y=0) AS on_time, 100.0*avg(y) AS pct FROM mature
), buckets AS (
    SELECT e.oid,e.y,d.dimension,d.segment
    FROM enriched e
    LEFT JOIN top_categories tc ON tc.category=e.category
    CROSS JOIN LATERAL (VALUES
        ('02 approval month',to_char(approved,'YYYY-MM')),
        ('02 weekday',to_char(approved,'ID Dy')),
        ('02 hour',to_char(approved,'HH24:00')),
        ('02 week type',CASE WHEN extract(isodow FROM approved)>5 THEN 'weekend' ELSE 'weekday' END),
        ('03 customer state',coalesce(customer_state,'[unknown]')),
        ('04 seller geography',CASE WHEN e.n IS NULL THEN 'no items'
            WHEN incomplete_state OR customer_state IS NULL THEN 'unknown'
            WHEN NOT (customer_state=ANY(states)) THEN 'all interstate'
            WHEN cardinality(states)=1 THEN 'same state' ELSE 'mixed' END),
        ('04 seller state (single seller)',CASE WHEN e.n IS NULL THEN '[no items]'
            WHEN sellers<>1 THEN '[multiple or unspecified sellers]'
            ELSE coalesce(seller_state,'[unknown]') END),
        ('04 seller type',CASE WHEN e.n IS NULL THEN 'no items' WHEN sellers=0 THEN 'missing ID'
            WHEN sellers=1 THEN 'single' ELSE 'multiple' END),
        ('04 seller count',CASE WHEN sellers>=4 THEN '4+' ELSE coalesce(sellers,0)::text END),
        ('05 item count',CASE WHEN e.n>=4 THEN '4+' ELSE coalesce(e.n,0)::text END),
        ('05 product count',CASE WHEN products>=3 THEN '3+' ELSE coalesce(products,0)::text END),
        ('05 merchandise BRL',CASE WHEN value_brl IS NULL THEN 'missing' WHEN value_brl<100 THEN 'a <100'
            WHEN value_brl<200 THEN 'b [100,200)' WHEN value_brl<500 THEN 'c [200,500)' ELSE 'd 500+' END),
        ('05 freight BRL',CASE WHEN freight IS NULL THEN 'missing' WHEN freight<15 THEN 'a <15'
            WHEN freight<25 THEN 'b [15,25)' WHEN freight<40 THEN 'c [25,40)' ELSE 'd 40+' END),
        ('05 freight / merchandise',CASE WHEN ratio IS NULL THEN 'missing or zero denominator'
            WHEN ratio<0.05 THEN 'a <5%' WHEN ratio<0.10 THEN 'b [5%,10%)'
            WHEN ratio<0.20 THEN 'c [10%,20%)' ELSE 'd 20%+' END),
        ('05 average item BRL',CASE WHEN avg_item IS NULL THEN 'missing' WHEN avg_item<25 THEN 'a <25'
            WHEN avg_item<50 THEN 'b [25,50)' WHEN avg_item<100 THEN 'c [50,100)' ELSE 'd 100+' END),
        ('06 category coverage',scope),
        ('06 category top 15',CASE WHEN scope<>'single' THEN scope WHEN tc.category IS NULL THEN '[remaining single categories]'
            ELSE e.category||' / '||coalesce(english,'[untranslated]') END),
        ('06 translation coverage',CASE WHEN e.n IS NULL THEN 'no items' WHEN named=0 THEN 'no known category'
            WHEN translated<named THEN 'missing translation for a known category'
            WHEN named<e.n THEN 'known translated, some categories missing' ELSE 'complete' END),
        ('07 weight coverage',CASE WHEN e.n IS NULL THEN 'no items' WHEN missing_weight AND invalid_weight THEN 'missing and invalid'
            WHEN missing_weight THEN 'missing' WHEN invalid_weight THEN 'invalid' ELSE 'complete' END),
        ('07 order weight',CASE WHEN e.n IS NULL THEN 'no items' WHEN grams IS NULL THEN 'incomplete'
            WHEN grams<1000 THEN 'a <1 kg' WHEN grams<5000 THEN 'b [1,5) kg'
            WHEN grams<10000 THEN 'c [5,10) kg' ELSE 'd 10+ kg' END),
        ('07 order volume',CASE WHEN e.n IS NULL THEN 'no items' WHEN volume_cm3 IS NULL THEN 'incomplete'
            WHEN volume_cm3<1000 THEN 'a <1 L' WHEN volume_cm3<10000 THEN 'b [1,10) L'
            WHEN volume_cm3<50000 THEN 'c [10,50) L' ELSE 'd 50+ L' END),
        ('08 promise days',CASE WHEN days IS NULL OR days<0 THEN 'unknown/invalid'
            WHEN days<=7 THEN 'a 0-7' WHEN days<=15 THEN 'b 8-15' WHEN days<=30 THEN 'c 16-30' ELSE 'd 31+' END),
        ('08 approval delay',CASE WHEN hours IS NULL OR hours<0 THEN 'unknown/invalid' WHEN hours<1 THEN 'a <1 h'
            WHEN hours<6 THEN 'b [1,6) h' WHEN hours<24 THEN 'c [6,24) h'
            WHEN hours<72 THEN 'd [24,72) h' ELSE 'e 72+ h' END)
    ) d(dimension,segment)
), grouped AS MATERIALIZED (
    SELECT dimension, segment, count(*) AS orders,
           count(*) FILTER (WHERE y=1) AS late, count(*) FILTER (WHERE y=0) AS on_time
    FROM buckets GROUP BY dimension,segment
), totals AS (
    SELECT dimension, sum(orders) AS n, sum(late) AS late, sum(on_time) AS on_time
    FROM grouped GROUP BY dimension
),
-- 10. Compare actual displayed group totals to the independent mature baseline.
checks(label, observed, expected) AS (
    VALUES
    ('training rows',(SELECT count(*) FROM train),70844),
    ('training unique IDs',(SELECT count(DISTINCT order_id) FROM train),70844),
    ('pending outcomes',(SELECT count(*) FROM train WHERE NOT ready),2567),
    ('mature orders',(SELECT n FROM base),68277),
    ('mature unique IDs',(SELECT count(DISTINCT order_id) FROM mature),68277),
    ('mature missing or invalid labels',(SELECT count(*) FROM mature WHERE y IS NULL OR y NOT IN (0,1)),0),
    ('enriched rows',(SELECT count(*) FROM enriched),68277),
    ('enriched unique IDs',(SELECT count(DISTINCT oid) FROM enriched),68277),
    ('item rows after lookups',(SELECT sum(n) FROM enriched),(SELECT count(*) FROM lines)),
    ('orders without items',(SELECT count(*) FROM enriched WHERE n IS NULL),0),
    ('unmatched customers',(SELECT count(*) FROM enriched WHERE matched_customer IS NULL),0),
    ('unmatched product lines',(SELECT sum(no_product) FROM enriched),0),
    ('unmatched seller lines',(SELECT sum(no_seller) FROM enriched),0),
    ('enriched late',(SELECT count(*) FROM enriched WHERE y=1),(SELECT late FROM base)),
    ('enriched on time',(SELECT count(*) FROM enriched WHERE y=0),(SELECT on_time FROM base)),
    ('distinct breakdowns',(SELECT count(*) FROM totals),23),
    ('breakdowns with changed counts',(SELECT count(*) FROM totals t CROSS JOIN base b
       WHERE (t.n,t.late,t.on_time) IS DISTINCT FROM (b.n,b.late,b.on_time)),0)
), report AS (
    SELECT g.dimension, g.segment, g.orders, g.late, g.on_time,
           round(100.0*g.late/NULLIF(g.orders,0),3) AS late_pct,
           round(b.pct,3) AS baseline_pct,
           round(100.0*g.late/NULLIF(g.orders,0)-b.pct,3) AS diff_pp,
           round(100.0*g.late/NULLIF(b.late,0),3) AS share_of_late_pct,
           CASE WHEN g.orders<100 THEN 'low n' ELSE '' END AS note
    FROM grouped g CROSS JOIN base b
    UNION ALL
    SELECT '10 check', label, NULL,NULL,NULL,NULL,NULL,NULL,NULL,
           CASE WHEN observed IS NOT DISTINCT FROM expected THEN 'PASS ' ELSE 'FAIL ' END
           ||coalesce(observed::text,'NULL')||' / '||expected::text
    FROM checks
    UNION ALL
    SELECT '10 result','Stage 3B (checks passed / total)',NULL,NULL,NULL,NULL,NULL,NULL,NULL,
           CASE WHEN bool_and(observed IS NOT DISTINCT FROM expected) THEN 'PASS ' ELSE 'FAIL ' END
           ||count(*) FILTER (WHERE observed IS NOT DISTINCT FROM expected)::text||' / '||count(*)::text
    FROM checks
)
SELECT * FROM report
ORDER BY dimension, CASE WHEN dimension IN ('03 customer state','04 seller state (single seller)','06 category top 15')
                         THEN orders END DESC, segment;
