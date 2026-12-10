"""Part 3 - turn the cleaned lines into dimension tables + the fact table."""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from pipeline.config import (PLACEHOLDER_CUSTOMER_ID, PLACEHOLDER_CUSTOMER_LABEL, REF_DIR)

FACT_COLS = [
    "line_id", "source_sheet", "invoice_no", "customer_id", "stock_code", "country_id",
    "date_id", "invoice_datetime", "quantity", "price", "gross_gbp", "fx_rate",
    "fx_rate_date", "gross_usd", "is_cancellation", "is_writeoff", "is_non_product",
    "is_free_sample", "is_revenue",
]
BOOL_COLS = ["is_cancellation", "is_writeoff", "is_non_product", "is_free_sample", "is_revenue"]


def build_dim_country(mapping_path: Path) -> pd.DataFrame:
    cr = pd.read_csv(mapping_path, dtype=str)
    dim = cr[["country_name", "region"]].drop_duplicates("country_name").reset_index(drop=True)
    if "Unknown" not in set(dim["country_name"]):
        dim.loc[len(dim)] = ["Unknown", "Unknown"]
    dim.insert(0, "country_id", range(1, len(dim) + 1))
    return dim


def build_dim_date(dates: pd.Series) -> pd.DataFrame:
    days = pd.date_range(pd.Timestamp(dates.min()), pd.Timestamp(dates.max()), freq="D")
    return pd.DataFrame({
        "date_id": days.year * 10000 + days.month * 100 + days.day,
        "full_date": days.date,
        "cal_year": days.year,
        "cal_month": days.month,
        "cal_day": days.day,
        "month_key": days.strftime("%Y-%m"),
        "day_name": days.day_name(),
        "is_weekend": (days.dayofweek >= 5).astype(int),
    })


def build_dim_product(df: pd.DataFrame) -> pd.DataFrame:
    """One row per (upper-cased) stock code; description = most frequent one
    (ties -> alphabetical first)."""
    desc = df[["stock_code", "Description"]].copy()
    desc["Description"] = desc["Description"].astype("string").str.strip()
    desc = desc[desc["Description"].notna() & (desc["Description"] != "")]
    counts = (desc.groupby(["stock_code", "Description"]).size().rename("n").reset_index()
                  .sort_values(["stock_code", "n", "Description"], ascending=[True, False, True])
                  .drop_duplicates("stock_code")[["stock_code", "Description"]]
                  .rename(columns={"Description": "description"}))
    flags = df.groupby("stock_code")["is_non_product"].max().reset_index()
    dim = flags.merge(counts, on="stock_code", how="left")
    dim["is_non_product"] = dim["is_non_product"].astype(int)
    return dim[["stock_code", "description", "is_non_product"]]


def build_dim_customer(df: pd.DataFrame, dim_country: pd.DataFrame) -> pd.DataFrame:
    """Country of a customer = the country they bought from most often
    (ties -> the most recent)."""
    g = (df.groupby(["customer_id", "country_name"])
           .agg(n=("line_id", "size"), last=("invoice_datetime", "max")).reset_index()
           .sort_values(["customer_id", "n", "last"], ascending=[True, False, False])
           .drop_duplicates("customer_id"))
    g = g.merge(dim_country[["country_id", "country_name"]], on="country_name", how="left")
    g["is_placeholder"] = (g["customer_id"] == PLACEHOLDER_CUSTOMER_ID).astype(int)
    g["customer_label"] = g["customer_id"].map(
        lambda c: PLACEHOLDER_CUSTOMER_LABEL if c == PLACEHOLDER_CUSTOMER_ID else f"Customer {c}")
    return g[["customer_id", "customer_label", "is_placeholder", "country_id"]]


def build_model(df: pd.DataFrame, ref_dir: Path = REF_DIR) -> dict[str, pd.DataFrame]:
    dim_country = build_dim_country(ref_dir / "country_region.csv")
    dim_date = build_dim_date(df["invoice_date"])
    dim_product = build_dim_product(df)
    dim_customer = build_dim_customer(df, dim_country)

    fact = df.merge(dim_country[["country_id", "country_name"]], on="country_name",
                    how="left", validate="many_to_one")
    fact["date_id"] = (fact["InvoiceDate"].dt.year * 10000
                       + fact["InvoiceDate"].dt.month * 100 + fact["InvoiceDate"].dt.day)
    for c in BOOL_COLS:
        fact[c] = fact[c].astype(int)
    fact = fact[FACT_COLS].sort_values("line_id").reset_index(drop=True)

    if len(fact) != len(df):
        raise AssertionError("fact row count changed while building the model")
    if fact["country_id"].isna().any():
        raise AssertionError("fact rows without a country_id")
    return {"dim_country": dim_country, "dim_date": dim_date, "dim_product": dim_product,
            "dim_customer": dim_customer, "fact_invoice_line": fact}
