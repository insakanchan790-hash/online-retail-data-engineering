# Retail Sales Pipeline - ETL into MySQL, served through FastAPI

Cleans the *Online Retail II* workbook (both sheets) with eight rules (R1-R8), loads it
into a MySQL star schema, and serves it through a small FastAPI service.
Everything is run from the project root.

```
data/reference/   3 reference CSVs (given)         pipeline/   extract, clean (R1-R8), model, load, report, run
data/raw/         put online_retail_II.xlsx here    api/        FastAPI app + all SQL
sql/schema.sql    CREATE TABLE statements           tests/      unit tests (R1-R8)
```
Other docs: [ASSUMPTIONS.md](ASSUMPTIONS.md) (decisions per rule) and [RESULTS.md](RESULTS.md) (numbers).

## 1. Setup 

Requirements: Python 3.11+, MySQL 8.

```bash
python -m venv venv
venv\Scripts\activate            # Windows      (Mac/Linux: source venv/bin/activate)
pip install -r requirements.txt
```

**MySQL** - either use your own server, or `docker compose up -d` (creates database `retail`,
user `retail` / password `retail_pw`). For your own server:

```sql
CREATE DATABASE retail CHARACTER SET utf8mb4;
CREATE USER 'retail'@'%' IDENTIFIED BY 'retail_pw';
GRANT ALL ON retail.* TO 'retail'@'%';
```

Copy `.env.example` to `.env` and edit it if your credentials differ.

**Data** - download *Online Retail II* from Kaggle
(https://www.kaggle.com/datasets/mashlyn/online-retail-ii-uci), and put the Excel workbook at
`data/raw/online_retail_II.xlsx` (or pass `--excel PATH`). The three reference CSVs are already
in `data/reference/`. The workbook is not edited by hand and both sheets are used.

## 2. Run the pipeline (one command)

```bash
python -m pipeline.run
```

Reading the Excel file takes a couple of minutes. Steps: read both sheets -> load raw rows into
`stg_online_retail` -> clean (R1-R8) -> build dimensions + fact -> load MySQL.
It creates the tables if missing and **empties them before loading**, so running it twice gives
identical row counts. At the end it checks that every raw row is accounted for
(`rows read = fact rows + R1 removed + R5 rejected`).

Generate the numbers for RESULTS.md from the database:

```bash
python -m pipeline.report
```

## 3. Start the API

```bash
uvicorn api.main:app --reload
```

Interactive docs: http://127.0.0.1:8000/docs

```bash
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/customers/12347/summary
curl "http://127.0.0.1:8000/products/top?month=2011-03&limit=5"
curl "http://127.0.0.1:8000/kpis/monthly?start=2010-12&end=2011-03&region=Western%20Europe"
curl http://127.0.0.1:8000/data-quality/summary
```

| Endpoint | Notes |
|---|---|
| `GET /health` | `{"status":"OK","database":"connected"}` or `"unreachable"` |
| `GET /customers/{id}/summary` | 404 for unknown customer (and for the placeholder customer) |
| `GET /products/top?month=YYYY-MM&limit=10` | bad month -> 422; `limit` must be 1-100 |
| `GET /kpis/monthly?start=&end=&region=` | `region` optional; unknown region -> 404; start > end -> 422 |
| `GET /data-quality/summary` | issue counts per rule (and per action) |

All grouping and summing happens in SQL (see `api/queries.py`).

## 4. Tests

```bash
python -m pytest -v
```

12 unit tests, no database needed. They cover R1-R8, with extra attention to R2 (cancellation vs
write-off) and R7 (weekend FX fallback uses the earlier rate, never a later one, and no rows
are lost).

## 5. Star schema

`dim_customer`, `dim_product`, `dim_country`, `dim_date` -> `fact_invoice_line`, plus
`data_quality_issue` (every removed / rejected / flagged / corrected row) and
`stg_online_retail` (raw audit copy). Full DDL in `sql/schema.sql`.

## What I did myself
- Set up the environment (Python, MySQL in Docker) and downloaded the Online Retail II workbook.
- Ran the full pipeline on the real data (1,067,371 rows read) and checked that the row counts
  reconcile: rows read = fact rows + R1 duplicates removed + R5 rejected rows.
- Ran the pipeline a second time and confirmed in MySQL that the row counts did not change
  (stg 1,067,371 / fact 1,033,031 / data-quality 304,489), so re-runs do not duplicate data.
- Started the API and tested all five endpoints, and checked that the numbers match RESULTS.md
  (for example December 2010 revenue in USD). I also tested the error cases: unknown customer
  returns 404, a bad month or an oversized limit returns 422.
- Ran the unit tests (12 passing) and read through the rules so that I can explain them,
  especially R2 (cancellation vs write-off) and R7 (weekend FX rate taken from the earlier date).

**Decisions that I made**
- I chose to report revenue net of cancellations as the main figure and to show the
  "sales lines only" figure next to it, because the brief does not say which one it wants.
  Details are in ASSUMPTIONS.md.
## 7. Limitations / what I would do next

- Real-data numbers in RESULTS.md come from `python -m pipeline.report` after a full run.
- The API has no automated tests yet (the SQL was checked against pandas on sample data).
- Full reload on every run; with more time: incremental loads keyed on `line_id`, pagination,
  and an integration test with a MySQL container in CI.
