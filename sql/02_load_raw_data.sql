-- =====================================================================
-- 02_load_raw_data.sql
-- Stage 2.3 — Client-side bulk load of the nine Olist CSV files
--
-- psql \copy is CLIENT-SIDE: it reads the files from the machine where
-- psql runs and resolves project-relative paths against psql's current
-- working directory. Run psql from the project root so that
-- 'data/raw/...' resolves correctly. No server-side COPY with local
-- paths is used.
--
-- Notes:
--   * Each \copy occupies exactly one physical line (psql requirement).
--   * FORMAT csv handles quoted fields, embedded commas and multiline
--     review comments; ENCODING 'UTF8' preserves Portuguese text.
--   * HEADER MATCH enforces an exact header-name match against the
--     explicit column list, catching column-order drift before load.
--   * Unquoted empty CSV fields load as NULL. No cleaning, no
--     deduplication, no imputation, no silently skipped errors
--     (ON_ERROR_STOP aborts the whole transactional run).
-- =====================================================================

\copy raw.customers (customer_id, customer_unique_id, customer_zip_code_prefix, customer_city, customer_state) FROM 'data/raw/olist_customers_dataset.csv' WITH (FORMAT csv, HEADER MATCH, ENCODING 'UTF8')

\copy raw.orders (order_id, customer_id, order_status, order_purchase_timestamp, order_approved_at, order_delivered_carrier_date, order_delivered_customer_date, order_estimated_delivery_date) FROM 'data/raw/olist_orders_dataset.csv' WITH (FORMAT csv, HEADER MATCH, ENCODING 'UTF8')

\copy raw.order_items (order_id, order_item_id, product_id, seller_id, shipping_limit_date, price, freight_value) FROM 'data/raw/olist_order_items_dataset.csv' WITH (FORMAT csv, HEADER MATCH, ENCODING 'UTF8')

\copy raw.order_payments (order_id, payment_sequential, payment_type, payment_installments, payment_value) FROM 'data/raw/olist_order_payments_dataset.csv' WITH (FORMAT csv, HEADER MATCH, ENCODING 'UTF8')

\copy raw.order_reviews (review_id, order_id, review_score, review_comment_title, review_comment_message, review_creation_date, review_answer_timestamp) FROM 'data/raw/olist_order_reviews_dataset.csv' WITH (FORMAT csv, HEADER MATCH, ENCODING 'UTF8')

\copy raw.products (product_id, product_category_name, product_name_lenght, product_description_lenght, product_photos_qty, product_weight_g, product_length_cm, product_height_cm, product_width_cm) FROM 'data/raw/olist_products_dataset.csv' WITH (FORMAT csv, HEADER MATCH, ENCODING 'UTF8')

\copy raw.sellers (seller_id, seller_zip_code_prefix, seller_city, seller_state) FROM 'data/raw/olist_sellers_dataset.csv' WITH (FORMAT csv, HEADER MATCH, ENCODING 'UTF8')

\copy raw.geolocation (geolocation_zip_code_prefix, geolocation_lat, geolocation_lng, geolocation_city, geolocation_state) FROM 'data/raw/olist_geolocation_dataset.csv' WITH (FORMAT csv, HEADER MATCH, ENCODING 'UTF8')

-- product_category_name_translation.csv starts with a UTF-8 BOM before
-- 'product_category_name'. PostgreSQL COPY does not strip the BOM, so
-- HEADER MATCH would fail its literal name comparison. HEADER true
-- skips the header line positionally; the explicit column list still
-- pins column mapping and order.
\copy raw.category_translation (product_category_name, product_category_name_english) FROM 'data/raw/product_category_name_translation.csv' WITH (FORMAT csv, HEADER true, ENCODING 'UTF8')
