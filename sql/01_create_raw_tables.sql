-- =====================================================================
-- 01_create_raw_tables.sql
-- Stage 2.3 — Raw layer table creation (Olist delivery-risk project)
--
-- Intended execution, from the project root, all three files together:
--   psql -h localhost -p 5432 -U olist_dev -d olist_delivery_risk \
--        -v ON_ERROR_STOP=1 --single-transaction \
--        -f sql/01_create_raw_tables.sql \
--        -f sql/02_load_raw_data.sql \
--        -f sql/03_validate_raw_data.sql
--
-- Rules honoured here:
--   * Plain CREATE TABLE: an unexpected pre-existing table raises an
--     error BEFORE any data is loaded. No DROP, no TRUNCATE, no
--     IF NOT EXISTS, no overwrite of existing objects.
--   * The raw layer is a faithful copy of the source CSVs.
--   * Identifiers and ZIP prefixes are TEXT so leading zeros survive.
--   * No primary keys or foreign keys are enforced in raw; candidate
--     keys are documented in table comments for later validation.
--   * Unquoted empty CSV fields load as SQL NULL (native COPY
--     behaviour); no imputation, no cleaning.
--   * All files are UTF-8; Portuguese and Unicode text is preserved.
-- =====================================================================

-- ---------------------------------------------------------------------
-- Source: olist_customers_dataset.csv
-- Grain: one row per customer_id.
-- Candidate key (verified unique in Stage 1): customer_id.
-- customer_unique_id repeats for repeat buyers (NOT a key).
-- ---------------------------------------------------------------------
CREATE TABLE raw.customers (
    customer_id              TEXT,  -- source: customer_id (candidate PK)
    customer_unique_id       TEXT,  -- repeats across orders of same buyer
    customer_zip_code_prefix TEXT,  -- leading zeros preserved (e.g. 01037)
    customer_city            TEXT,
    customer_state           TEXT
);

COMMENT ON TABLE raw.customers IS
    'Olist customers (olist_customers_dataset.csv). One row per customer_id. Candidate key: customer_id (unique). No PK/FK enforced in raw.';

-- ---------------------------------------------------------------------
-- Source: olist_orders_dataset.csv
-- Grain: one row per order_id.
-- Candidate key (verified unique in Stage 1): order_id.
-- ---------------------------------------------------------------------
CREATE TABLE raw.orders (
    order_id                      TEXT,  -- source: order_id (candidate PK)
    customer_id                   TEXT,  -- references raw.customers (not enforced)
    order_status                  TEXT,
    order_purchase_timestamp      TIMESTAMP WITHOUT TIME ZONE,
    order_approved_at             TIMESTAMP WITHOUT TIME ZONE,      -- NULL for some statuses
    order_delivered_carrier_date  TIMESTAMP WITHOUT TIME ZONE,      -- NULL until shipped
    order_delivered_customer_date TIMESTAMP WITHOUT TIME ZONE,      -- NULL until delivered
    order_estimated_delivery_date DATE   -- source is date-only (00:00:00 dropped)
);

COMMENT ON TABLE raw.orders IS
    'Olist orders (olist_orders_dataset.csv). One row per order_id. Candidate key: order_id (unique). Late-delivery inputs: order_delivered_customer_date vs order_estimated_delivery_date.';

-- ---------------------------------------------------------------------
-- Source: olist_order_items_dataset.csv
-- Grain: one row per order line item; order_id repeats.
-- Candidate key (verified unique in Stage 1): (order_id, order_item_id).
-- ---------------------------------------------------------------------
CREATE TABLE raw.order_items (
    order_id           TEXT,     -- repeats: multiple items per order
    order_item_id      INTEGER,  -- line number within the order
    product_id         TEXT,     -- references raw.products (not enforced)
    seller_id          TEXT,     -- references raw.sellers (not enforced)
    shipping_limit_date TIMESTAMP WITHOUT TIME ZONE,
    price              NUMERIC,  -- unconstrained NUMERIC: exact source value
    freight_value      NUMERIC   -- unconstrained NUMERIC: exact source value
);

COMMENT ON TABLE raw.order_items IS
    'Olist order items (olist_order_items_dataset.csv). Candidate key: (order_id, order_item_id) (unique). order_id is NOT unique here.';

-- ---------------------------------------------------------------------
-- Source: olist_order_payments_dataset.csv
-- Grain: one row per payment record; order_id repeats (multiple
-- payments per order).
-- Candidate key (verified unique in Stage 1):
-- (order_id, payment_sequential).
-- ---------------------------------------------------------------------
CREATE TABLE raw.order_payments (
    order_id             TEXT,     -- repeats: multiple payments per order
    payment_sequential   INTEGER,  -- payment number within the order
    payment_type         TEXT,     -- e.g. credit_card, boleto, voucher
    payment_installments INTEGER,
    payment_value        NUMERIC   -- unconstrained NUMERIC: exact source value
);

COMMENT ON TABLE raw.order_payments IS
    'Olist order payments (olist_order_payments_dataset.csv). Candidate key: (order_id, payment_sequential) (unique). order_id is NOT unique here.';

-- ---------------------------------------------------------------------
-- Source: olist_order_reviews_dataset.csv
-- Grain: one row per review; review_id alone is NOT unique
-- (98,410 distinct across 99,224 rows in Stage 1).
-- Verified composite candidate key: (review_id, order_id).
-- ---------------------------------------------------------------------
CREATE TABLE raw.order_reviews (
    review_id              TEXT,     -- NOT unique alone (source fact)
    order_id               TEXT,     -- may repeat with different review_ids
    review_score           INTEGER,  -- 1..5
    review_comment_title   TEXT,     -- mostly NULL in source (~88%)
    review_comment_message TEXT,     -- mostly NULL in source (~59%)
    review_creation_date   TIMESTAMP WITHOUT TIME ZONE,
    review_answer_timestamp TIMESTAMP WITHOUT TIME ZONE
);

COMMENT ON TABLE raw.order_reviews IS
    'Olist order reviews (olist_order_reviews_dataset.csv). review_id is NOT unique alone; (review_id, order_id) is the verified composite candidate key. Comment fields carry embedded newlines.';

-- ---------------------------------------------------------------------
-- Source: olist_products_dataset.csv
-- Grain: one row per product_id.
-- Candidate key (verified unique in Stage 1): product_id.
-- Source column spellings kept, including 'lenght'.
-- ---------------------------------------------------------------------
CREATE TABLE raw.products (
    product_id               TEXT,     -- candidate PK (unique)
    product_category_name    TEXT,     -- NULL for 610 rows; Portuguese names
    product_name_lenght      INTEGER,  -- source spelling kept ('lenght')
    product_description_lenght INTEGER,
    product_photos_qty       INTEGER,
    product_weight_g         INTEGER,  -- four rows have zero weight (source fact)
    product_length_cm        INTEGER,
    product_height_cm        INTEGER,
    product_width_cm         INTEGER
);

COMMENT ON TABLE raw.products IS
    'Olist products (olist_products_dataset.csv). Candidate key: product_id (unique). Source column spellings preserved (product_name_lenght).';

-- ---------------------------------------------------------------------
-- Source: olist_sellers_dataset.csv
-- Grain: one row per seller_id.
-- Candidate key (verified unique in Stage 1): seller_id.
-- ---------------------------------------------------------------------
CREATE TABLE raw.sellers (
    seller_id              TEXT,  -- candidate PK (unique)
    seller_zip_code_prefix TEXT,  -- leading zeros preserved
    seller_city            TEXT,
    seller_state           TEXT
);

COMMENT ON TABLE raw.sellers IS
    'Olist sellers (olist_sellers_dataset.csv). One row per seller_id. Candidate key: seller_id (unique).';

-- ---------------------------------------------------------------------
-- Source: olist_geolocation_dataset.csv
-- Grain: MANY rows per ZIP prefix — the prefix is NOT a key.
-- Multiple coordinates per prefix; exact duplicate rows exist
-- (261,831 in Stage 1) and are intentionally preserved.
-- ---------------------------------------------------------------------
CREATE TABLE raw.geolocation (
    geolocation_zip_code_prefix TEXT,            -- NOT unique (source fact)
    geolocation_lat             DOUBLE PRECISION, -- full source precision
    geolocation_lng             DOUBLE PRECISION, -- full source precision
    geolocation_city            TEXT,
    geolocation_state           TEXT
);

COMMENT ON TABLE raw.geolocation IS
    'Olist geolocation (olist_geolocation_dataset.csv). ZIP prefix is NOT unique; exact duplicate rows are preserved. Coordinates keep source precision (DOUBLE PRECISION).';

-- ---------------------------------------------------------------------
-- Source: product_category_name_translation.csv
-- Grain: one row per Portuguese category name.
-- Candidate key (verified unique in Stage 1): product_category_name.
-- NOTE: source file carries a UTF-8 BOM (see 02_load_raw_data.sql).
-- ---------------------------------------------------------------------
CREATE TABLE raw.category_translation (
    product_category_name         TEXT,  -- Portuguese (candidate PK)
    product_category_name_english TEXT   -- English translation
);

COMMENT ON TABLE raw.category_translation IS
    'Category name translation (product_category_name_translation.csv). Candidate key: product_category_name (unique).';
