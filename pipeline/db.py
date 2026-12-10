"""Database helpers: engine, schema creation, truncate, bulk load."""
from __future__ import annotations

import re

import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from pipeline.config import SCHEMA_FILE, db_url

# load order (parents first); truncate order is irrelevant because FK checks are off
LOAD_ORDER = ["dim_country", "dim_date", "dim_product", "dim_customer",
              "fact_invoice_line", "data_quality_issue"]
ALL_TABLES = ["stg_online_retail"] + LOAD_ORDER


def get_engine() -> Engine:
    return create_engine(db_url(), pool_pre_ping=True)


def init_schema(engine: Engine) -> None:
    sql = SCHEMA_FILE.read_text(encoding="utf-8")
    sql = "\n".join(l for l in sql.splitlines() if not l.strip().startswith("--"))
    statements = [s.strip() for s in sql.split(";") if s.strip()]
    with engine.begin() as conn:
        for stmt in statements:
            conn.execute(text(stmt))


def truncate_all(engine: Engine) -> None:
    """Empty every table so a re-run reloads from scratch (no doubled rows)."""
    with engine.begin() as conn:
        conn.execute(text("SET FOREIGN_KEY_CHECKS = 0"))
        for t in ALL_TABLES:
            conn.execute(text(f"TRUNCATE TABLE {t}"))
        conn.execute(text("SET FOREIGN_KEY_CHECKS = 1"))


def bulk_insert(engine: Engine, table: str, df: pd.DataFrame, chunksize: int = 10_000) -> None:
    if df.empty:
        return
    df.to_sql(table, engine, if_exists="append", index=False, chunksize=chunksize)
    print(f"  loaded {len(df):>9,} rows -> {table}")
