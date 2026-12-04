# MarketPulse

MarketPulse is a Python command-line ETL and analytics project built on PostgreSQL and the Olist Brazilian E-Commerce Public Dataset. It validates nine CSV files, loads them into staging tables, transforms them into a normalized relational model, and generates business metrics and query benchmark reports.

## Database pipeline

```mermaid
flowchart LR
    CSV["Nine Olist CSV files"] --> V["Validate headers, row structure, keys"]
    V --> M["Record row counts and SHA-256 hashes"]
    M --> S["staging schema<br/>source fields as TEXT"]
    S --> T["Transactional typed transformation"]
    T --> C["core schema<br/>normalized tables"]
    C --> A["analytics views and monthly materialized view"]
    C --> Q["EXPLAIN ANALYZE benchmarks"]
    A --> R["KPI and quality reports"]
    Q --> B["Benchmark report"]
    T --> U["audit load history and status events"]
```

The loader uses PostgreSQL `COPY` for staging and performs a transactional **full refresh** of the core tables. It is not an incremental or real-time pipeline. Source files are validated before loading; database constraints and separate quality checks expose selected data issues. Transformations trim fields, convert types, and aggregate geolocation to ZIP-prefix records.

## Relational model

The diagram shows the core entities and foreign-key relationships. `zip_geolocation` is intentionally independent: its ZIP-prefix values are not enforced as foreign keys to customer or seller addresses.

```mermaid
erDiagram
    CUSTOMERS ||--o{ CUSTOMER_ACCOUNTS : maps
    CUSTOMER_ACCOUNTS ||--o{ ORDERS : places
    ORDERS ||--o{ ORDER_ITEMS : contains
    ORDERS ||--o{ ORDER_PAYMENTS : paid_by
    ORDERS ||--o{ ORDER_REVIEWS : receives
    PRODUCTS ||--o{ ORDER_ITEMS : purchased_as
    PRODUCT_CATEGORIES ||--o{ PRODUCTS : classifies
    SELLERS ||--o{ ORDER_ITEMS : fulfills

    CUSTOMERS {
        bigint customer_sk PK
        varchar customer_unique_id UK
    }
    CUSTOMER_ACCOUNTS {
        varchar customer_id PK
        bigint customer_sk FK
        varchar zip_code_prefix
        text city
        char state
    }
    ORDERS {
        varchar order_id PK
        varchar customer_id FK
        varchar order_status
        timestamp purchase_timestamp
        timestamp delivered_customer_at
        timestamp estimated_delivery_at
    }
    ORDER_ITEMS {
        varchar order_id PK,FK
        smallint order_item_id PK
        varchar product_id FK
        varchar seller_id FK
        numeric price_brl
        numeric freight_value_brl
    }
    ORDER_PAYMENTS {
        varchar order_id PK,FK
        smallint payment_sequential PK
        varchar payment_type
        numeric payment_value_brl
    }
    ORDER_REVIEWS {
        bigint review_row_sk PK
        varchar source_review_id
        varchar order_id FK
        smallint review_score
    }
    PRODUCTS {
        varchar product_id PK
        text category_code FK
    }
    PRODUCT_CATEGORIES {
        text category_code PK
        text category_name_english
    }
    SELLERS {
        varchar seller_id PK
    }
    ZIP_GEOLOCATION {
        varchar zip_code_prefix PK
        numeric mean_latitude
        numeric mean_longitude
        bigint source_point_count
    }
```

Key modelling choices:

- Customer repeat-purchase metrics use `customer_unique_id`; `customer_id` identifies a source account/address record.
- Order items use `(order_id, order_item_id)` as a composite primary key. Payments use `(order_id, payment_sequential)`.
- Source review IDs are not assumed unique; each review row receives a warehouse-generated key.
- Item, payment, and review aggregates are computed independently before joining at order grain to avoid join fan-out.
- Money uses `NUMERIC`; source timestamps are stored without inferring a timezone.

## Analytics and measured results

The figures below come from local generated reports for an Olist snapshot containing **1,550,922 rows across nine files**, including **99,441 orders** and **112,650 order-item rows**. The reports record PostgreSQL 17.12; generated JSON reports are not committed.

| Metric | Result |
|---|---:|
| Delivered orders | 96,478 |
| Eligible delivered orders with actual and estimated timestamps | 96,470 |
| On-time orders | 88,644 (91.89% of eligible delivered orders) |
| Late orders | 7,826 |
| Unique customers | 96,096 |
| Repeat customers | 2,997 (3.12% of unique customers) |
| Average merchandise value per order containing items | BRL 137.75 |
| Total merchandise item value | BRL 13,591,643.70 |

### Delivery and review scores

```mermaid
xychart-beta
    title "Eligible Delivered Orders"
    x-axis ["On time", "Late"]
    y-axis "Orders" 0 --> 90000
    bar [88644, 7826]
```

| Delivery group | Delivered orders | Reviewed orders | Average order-level review score |
|---|---:|---:|---:|
| On time | 88,644 | 88,163 | 4.29 / 5 |
| Late | 7,826 | 7,661 | 2.57 / 5 |

These are descriptive results from historical observational data. The difference in review scores does not establish that late delivery caused lower ratings.

### Top categories by merchandise item value

| Category | Items | Orders | Merchandise value |
|---|---:|---:|---:|
| Health & beauty | 9,670 | 8,836 | BRL 1,258,681.34 |
| Watches & gifts | 5,991 | 5,624 | BRL 1,205,005.68 |
| Bed, bath & table | 11,115 | 9,417 | BRL 1,036,988.68 |
| Sports & leisure | 8,641 | 7,720 | BRL 988,048.97 |
| Computers & accessories | 7,827 | 6,689 | BRL 911,954.32 |

Merchandise item value is not profit or net revenue. Freight and recorded payment values are reported separately.

### Query benchmark

The benchmark runs each workload with one warm-up and seven measured repetitions using `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)`. Values below are medians from the included benchmark report.

| Workload | Median execution time |
|---|---:|
| Recent-purchase window aggregation | 0.094 ms |
| Repeat-customer distribution | 260.465 ms |
| Category value ranking | 499.938 ms |

The timestamp-index experiment compared the same seven-day order-window query with `core.ix_orders_purchase_timestamp` absent and present. It reported:

| Run | Index absent | Index present | Measured reduction |
|---|---:|---:|---:|
| First | 5.750 ms | 0.121 ms | 97.9% |
| Second | 5.814 ms | 0.118 ms | 98.0% |

The experiment temporarily drops and recreates the index; run it only on a development database. Timings are environment-specific.

## Data quality

The database quality checks report the following for the included snapshot:

| Check | Count |
|---|---:|
| Delivered orders missing actual delivery timestamp | 8 |
| Orders with items but no payment record | 1 |
| Orders with multiple review rows | 547 |
| Delivered before purchase timestamp | 0 |
| Estimated delivery before purchase timestamp | 0 |

Multiple review rows are included in the quality checks, but are not automatically treated as duplicate records.

## Run

Requirements: Python 3.10+, PostgreSQL, and the nine original Olist CSV files. Configure a development database connection in `.env` as `DATABASE_URL`; the project can connect to PostgreSQL hosted locally or remotely.

1. Download the [Olist Brazilian E-Commerce dataset](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) and place the nine original CSVs in `data/raw/`. Do not commit the data.
2. Create and activate a virtual environment, then install:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install --upgrade pip
   pip install -e ".[dev]"
   Copy-Item .env.example .env
   ```

3. Set `DATABASE_URL` in `.env`, then run:

   ```powershell
   marketpulse validate --data-dir data/raw --out reports/source_validation.json
   marketpulse init-db
   marketpulse load --data-dir data/raw
   marketpulse report --out reports/marketpulse_kpis.json
   marketpulse quality --out reports/data_quality.json
   marketpulse benchmark --out reports/query_benchmark.json --repeats 7 --warmups 1
   pytest -q
   ```

`pytest -q` skips the PostgreSQL integration test unless `TEST_DATABASE_URL` points to a separate disposable database. That test rebuilds data and database objects; never point it at a database you need to preserve.

## Outputs

The commands create `source_validation.json`, `marketpulse_kpis.json`, `data_quality.json`, and `query_benchmark.json` under `reports/`. 

## Scope and licences

The dataset describes Brazilian marketplace activity from 2016–2018. It does not represent current marketplace conditions or provide evidence about other markets. Metrics are descriptive, not forecasts or causal conclusions.

The MarketPulse source code is MIT-licensed. The Olist dataset is separately licensed under CC BY-NC-SA 4.0; follow its attribution and use conditions. The dataset is not included in this repository.