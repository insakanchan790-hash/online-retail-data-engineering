"""Part 1 staging load + Part 3 star-schema load."""
from __future__ import annotations

import pandas as pd
from sqlalchemy.engine import Engine

from pipeline.db import LOAD_ORDER, bulk_insert


def load_staging(engine: Engine, raw: pd.DataFrame) -> None:
    """Rows exactly as read, before any cleaning (audit trail)."""
    stg = pd.DataFrame({
        "line_id": raw["line_id"],
        "source_sheet": raw["source_sheet"],
        "invoice": raw["Invoice"],
        "stock_code": raw["StockCode"],
        "description": raw["Description"],
        "quantity": raw["Quantity"],
        "invoice_date": raw["InvoiceDate"],
        "price": raw["Price"].map(lambda x: None if pd.isna(x) else repr(float(x))),
        "customer_id": raw["Customer ID"],
        "country": raw["Country"],
    })
    bulk_insert(engine, "stg_online_retail", stg)


def _prepare(name: str, df: pd.DataFrame) -> pd.DataFrame:
    """Make sure NaN/NaT become NULL and numpy scalars become plain Python."""
    out = df.astype(object).where(df.notna(), None)
    return out


def load_model(engine: Engine, model: dict[str, pd.DataFrame], issues: pd.DataFrame) -> None:
    tables = dict(model)
    tables["data_quality_issue"] = issues
    for name in LOAD_ORDER:
        bulk_insert(engine, name, _prepare(name, tables[name]))
