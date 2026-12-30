# Data Quality Report — Olist Delivery Risk

Generated: 2026-12-28T16:37:45

Source: `data/raw` — read-only audit; original CSV files were not modified.

## 1. Dataset overview

| Dataset | Size (MB) | Rows | Cols | Exact duplicate rows | Malformed rows |
|---|---:|---:|---:|---:|---:|
| olist_geolocation_dataset.csv | 58.44 | 1,000,163 | 5 | 261,831 | 0 |
| olist_sellers_dataset.csv | 0.17 | 3,095 | 4 | 0 | 0 |
| product_category_name_translation.csv | 0.0 | 71 | 2 | 0 | 0 |
| olist_products_dataset.csv | 2.27 | 32,951 | 9 | 0 | 0 |
| olist_customers_dataset.csv | 8.62 | 99,441 | 5 | 0 | 0 |
| olist_orders_dataset.csv | 16.84 | 99,441 | 8 | 0 | 0 |
| olist_order_items_dataset.csv | 14.72 | 112,650 | 7 | 0 | 0 |
| olist_order_payments_dataset.csv | 5.51 | 103,886 | 5 | 0 | 0 |
| olist_order_reviews_dataset.csv | 13.78 | 99,224 | 7 | 0 | 0 |

## olist_geolocation_dataset.csv

- Grain: Many rows per ZIP prefix — the prefix is NOT unique (multiple lat/lng entries per prefix)
- Candidate key `geolocation_zip_code_prefix`: NOT unique — 19,015 distinct values across 1,000,163 rows (981,148 duplicate-key rows)
- Missing values: none
- Numeric columns: no unparseable or out-of-range values
- Date columns: all non-empty values parse

## olist_sellers_dataset.csv

- Grain: One row per seller_id (unique)
- Candidate key `seller_id`: unique — 3,095 distinct values equal the row count
- Missing values: none
- Numeric columns: no unparseable or out-of-range values
- Date columns: all non-empty values parse
- Referential check `sellers.zip_prefix -> geolocation.zip_prefix (coverage)`: orphan rows 7 (0.2262%), distinct orphan keys 7

## product_category_name_translation.csv

- Grain: One row per Portuguese category name (unique)
- Candidate key `product_category_name`: unique — 71 distinct values equal the row count
- Missing values: none
- Numeric columns: no unparseable or out-of-range values
- Date columns: all non-empty values parse

## olist_products_dataset.csv

- Grain: One row per product_id (unique)
- Candidate key `product_id`: unique — 32,951 distinct values equal the row count
- Columns with missing values (8 of 9):

| Column | Missing | % of rows |
|---|---:|---:|
| product_category_name | 610 | 1.851 |
| product_name_lenght | 610 | 1.851 |
| product_description_lenght | 610 | 1.851 |
| product_photos_qty | 610 | 1.851 |
| product_weight_g | 2 | 0.006 |
| product_length_cm | 2 | 0.006 |
| product_height_cm | 2 | 0.006 |
| product_width_cm | 2 | 0.006 |
- Numeric issues:

| Column | Unparseable | Out of range |
|---|---:|---:|
| product_weight_g | 0 | 4 |
- Date columns: all non-empty values parse
- Referential check `products.product_category_name -> category translation`: orphan rows 13 (0.0395%), distinct orphan keys 2

## olist_customers_dataset.csv

- Grain: One row per customer_id (unique); customer_unique_id may repeat for repeat buyers
- Candidate key `customer_id`: unique — 99,441 distinct values equal the row count
- Missing values: none
- Numeric columns: no unparseable or out-of-range values
- Date columns: all non-empty values parse
- Referential check `customers.zip_prefix -> geolocation.zip_prefix (coverage)`: orphan rows 278 (0.2796%), distinct orphan keys 157

## olist_orders_dataset.csv

- Grain: One row per order_id (unique)
- Candidate key `order_id`: unique — 99,441 distinct values equal the row count
- Columns with missing values (3 of 8):

| Column | Missing | % of rows |
|---|---:|---:|
| order_delivered_customer_date | 2,965 | 2.982 |
| order_delivered_carrier_date | 1,783 | 1.793 |
| order_approved_at | 160 | 0.161 |
- Numeric columns: no unparseable or out-of-range values
- Date columns: all non-empty values parse
- Referential check `orders.customer_id -> customers.customer_id`: orphan rows 0 (0.0%), distinct orphan keys 0

## olist_order_items_dataset.csv

- Grain: One row per order line item; unique by (order_id, order_item_id) — order_id repeats
- Candidate key `order_id+order_item_id`: unique — 112,650 distinct values equal the row count
- Missing values: none
- Numeric columns: no unparseable or out-of-range values
- Date columns: all non-empty values parse
- Referential check `order_items.order_id -> orders.order_id`: orphan rows 0 (0.0%), distinct orphan keys 0
- Referential check `order_items.product_id -> products.product_id`: orphan rows 0 (0.0%), distinct orphan keys 0
- Referential check `order_items.seller_id -> sellers.seller_id`: orphan rows 0 (0.0%), distinct orphan keys 0

## olist_order_payments_dataset.csv

- Grain: One row per payment instalment within an order; unique by (order_id, payment_sequential) — order_id repeats
- Candidate key `order_id+payment_sequential`: unique — 103,886 distinct values equal the row count
- Missing values: none
- Numeric columns: no unparseable or out-of-range values
- Date columns: all non-empty values parse
- Referential check `order_payments.order_id -> orders.order_id`: orphan rows 0 (0.0%), distinct orphan keys 0

## olist_order_reviews_dataset.csv

- Grain: One row per review_id (unique); order_id may repeat when an order has multiple review rows
- Candidate key `review_id`: NOT unique — 98,410 distinct values across 99,224 rows (814 duplicate-key rows)
- Columns with missing values (2 of 7):

| Column | Missing | % of rows |
|---|---:|---:|
| review_comment_title | 87,658 | 88.344 |
| review_comment_message | 58,274 | 58.73 |
- Numeric columns: no unparseable or out-of-range values
- Date columns: all non-empty values parse
- Referential check `order_reviews.order_id -> orders.order_id`: orphan rows 0 (0.0%), distinct orphan keys 0

## Orders deep dive

| Order status | Rows |
|---|---:|
| delivered | 96,478 |
| shipped | 1,107 |
| canceled | 625 |
| unavailable | 609 |
| invoiced | 314 |
| processing | 301 |
| created | 5 |
| approved | 2 |

- Purchase window: 2016-09-04T21:15:19 to 2018-10-17T17:30:18
- Missing approval timestamps (order_approved_at): 160
- Missing carrier timestamps (order_delivered_carrier_date): 1,783
- Missing delivery timestamps (order_delivered_customer_date): 2,965
- Delivered orders: 96,478
- Cancelled orders (status=canceled): 625 (plus unavailable: 609)
- Delivered orders with valid actual + estimated dates: 96,470
- Excluded from timeliness calculation: 8
- Late deliveries (actual date > estimated date): 6,534
- On-time deliveries (actual date <= estimated date): 89,936
- **Late delivery percentage: 6.773%**

## Referential integrity

| Check | Orphan rows | Distinct orphan keys | % of child rows |
|---|---:|---:|---:|
| orders.customer_id -> customers.customer_id | 0 | 0 | 0.0 |
| order_items.order_id -> orders.order_id | 0 | 0 | 0.0 |
| order_items.product_id -> products.product_id | 0 | 0 | 0.0 |
| order_items.seller_id -> sellers.seller_id | 0 | 0 | 0.0 |
| order_payments.order_id -> orders.order_id | 0 | 0 | 0.0 |
| order_reviews.order_id -> orders.order_id | 0 | 0 | 0.0 |
| products.product_category_name -> category translation | 13 | 2 | 0.0395 |
| customers.zip_prefix -> geolocation.zip_prefix (coverage) | 278 | 157 | 0.2796 |
| sellers.zip_prefix -> geolocation.zip_prefix (coverage) | 7 | 7 | 0.2262 |

## Notes

- Late delivery definition: Late = delivered customer calendar date > estimated delivery calendar date; percentage computed only among delivered orders with both dates present and parseable; excluded records are reported separately.
- ZIP code prefixes are kept as strings to preserve leading zeros; they are identifiers, not numeric measures.
- This audit is read-only: no cleaning, imputation, deletion or merging was performed on the source data.
- Downstream feature design must use only information available at order approval time; actual delivery dates are never predictive features.
