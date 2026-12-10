"""Cleaning rules R1-R8.

Every rule is a small function that takes a DataFrame and an IssueLog and
returns a DataFrame.  Nothing is ever dropped silently: whatever a rule
removes, rejects, flags or corrects is written to the IssueLog, which is later
loaded into the data_quality_issue table.

Order matters and follows the assessment: R1 -> R2 -> ... -> R8.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import pandas as pd

from pipeline.config import PLACEHOLDER_CUSTOMER_ID, REF_DIR

RAW_COLS = [
    "Invoice", "StockCode", "Description", "Quantity",
    "InvoiceDate", "Price", "Customer ID", "Country",
]


# --------------------------------------------------------------------------
# Issue log
# --------------------------------------------------------------------------
class IssueLog:
    """Collects one row per affected line, per rule."""

    COLS = ["rule", "action", "line_id", "invoice_no", "stock_code", "detail"]

    def __init__(self) -> None:
        self._parts: list[pd.DataFrame] = []

    def add(self, rule: str, action: str, rows: pd.DataFrame, detail) -> None:
        """`detail` is either one string or a Series aligned with `rows`."""
        if len(rows) == 0:
            return
        if isinstance(detail, pd.Series):
            detail = detail.astype(str).str.slice(0, 250).to_numpy()
        self._parts.append(pd.DataFrame({
            "rule": rule,
            "action": action,
            "line_id": rows["line_id"].to_numpy(),
            "invoice_no": rows["Invoice"].astype(str).str.strip().to_numpy(),
            "stock_code": rows["StockCode"].astype(str).str.strip().to_numpy(),
            "detail": detail,
        }))

    def frame(self) -> pd.DataFrame:
        if not self._parts:
            return pd.DataFrame(columns=self.COLS)
        return pd.concat(self._parts, ignore_index=True)[self.COLS]


@dataclass
class CleanResult:
    df: pd.DataFrame        # fact-ready lines
    issues: pd.DataFrame    # data_quality_issue rows
    stats: dict             # headline counts for the run summary


# --------------------------------------------------------------------------
# R1 - exact duplicates
# --------------------------------------------------------------------------
def r1_remove_duplicates(df: pd.DataFrame, log: IssueLog) -> pd.DataFrame:
    """Keep the first of every group of rows identical in all 8 raw columns."""
    dup = df.duplicated(subset=RAW_COLS, keep="first")
    log.add("R1", "REMOVED", df[dup],
            "Exact duplicate of an earlier row (all 8 columns identical)")
    return df[~dup].copy()


# --------------------------------------------------------------------------
# R2 - cancellations vs stock write-offs
# --------------------------------------------------------------------------
def r2_flag_cancellations(df: pd.DataFrame, log: IssueLog) -> pd.DataFrame:
    """Cancellation = invoice number starts with C (whatever the quantity).
    Write-off     = negative quantity on an invoice that does NOT start with C.
    The two are flagged separately; no rows are removed."""
    df = df.copy()
    inv = df["Invoice"].astype(str).str.strip().str.upper()
    df["invoice_no"] = inv
    df["is_cancellation"] = inv.str.startswith("C")
    df["is_writeoff"] = (df["Quantity"] < 0) & ~df["is_cancellation"]

    canc = df[df["is_cancellation"]]
    log.add("R2", "FLAGGED", canc,
            "Cancellation (invoice starts with C), quantity " + canc["Quantity"].astype(str))
    wo = df[df["is_writeoff"]]
    log.add("R2", "FLAGGED", wo,
            "Stock write-off (negative quantity, normal invoice), quantity " + wo["Quantity"].astype(str))
    return df


# --------------------------------------------------------------------------
# R3 - blank Customer ID -> single placeholder customer
# --------------------------------------------------------------------------
def r3_placeholder_customer(df: pd.DataFrame, log: IssueLog) -> pd.DataFrame:
    df = df.copy()
    raw = df["Customer ID"].astype("string").str.strip()
    raw = raw.str.replace(r"\.0+$", "", regex=True)      # "13085.0" -> "13085"
    num = pd.to_numeric(raw, errors="coerce")
    blank = num.isna()
    df["customer_id"] = num.fillna(PLACEHOLDER_CUSTOMER_ID).astype("int64")
    df["is_placeholder_customer"] = blank.to_numpy()

    log.add("R3", "FLAGGED", df[blank],
            f"Blank/invalid Customer ID -> placeholder customer {PLACEHOLDER_CUSTOMER_ID}")
    return df


# --------------------------------------------------------------------------
# R4 - non-product lines (postage, fees, adjustments)
# --------------------------------------------------------------------------
def load_non_product_codes(path: Path) -> dict[str, str]:
    npc = pd.read_csv(path, dtype=str)
    codes: dict[str, str] = {}
    for code, reason in zip(npc["stock_code"], npc["reason"]):
        codes.setdefault(code.strip().upper(), reason)   # case-insensitive
    return codes


def r4_flag_non_products(df: pd.DataFrame, log: IssueLog, codes: dict[str, str]) -> pd.DataFrame:
    df = df.copy()
    df["stock_code"] = df["StockCode"].astype(str).str.strip().str.upper()
    df["is_non_product"] = df["stock_code"].isin(codes.keys())
    hit = df[df["is_non_product"]]
    log.add("R4", "FLAGGED", hit,
            "Non-product code " + hit["stock_code"] + " (" + hit["stock_code"].map(codes) + ")")
    return df


# --------------------------------------------------------------------------
# R5 - odd prices
# --------------------------------------------------------------------------
def r5_odd_prices(df: pd.DataFrame, log: IssueLog) -> pd.DataFrame:
    """Negative price -> rejected (removed + logged).
    Zero price     -> kept, flagged as free sample, never counted as revenue."""
    neg = df["Price"] < 0
    log.add("R5", "REJECTED", df[neg], "Negative price " + df.loc[neg, "Price"].astype(str))
    df = df[~neg].copy()

    df["is_free_sample"] = df["Price"] == 0
    log.add("R5", "FLAGGED", df[df["is_free_sample"]], "Zero price - free sample, not revenue")
    return df


# --------------------------------------------------------------------------
# R6 - line total with exact decimals
# --------------------------------------------------------------------------
def _to_decimal(x: float) -> Decimal:
    # repr(float) is the shortest string that round-trips, i.e. the number as
    # typed in the workbook (6.95 -> "6.95"), so no binary-float noise.
    return Decimal(repr(float(x)))


def r6_line_total(df: pd.DataFrame) -> pd.DataFrame:
    """gross_gbp = Quantity x Price as Decimal. Kept UNROUNDED here; rounding to
    2 dp happens only when results are reported (see ASSUMPTIONS.md)."""
    df = df.copy()
    prices = df["Price"].map(_to_decimal)
    df["price"] = prices
    df["gross_gbp"] = [Decimal(int(q)) * p + 0 for q, p in zip(df["Quantity"], prices)]  # '+ 0' turns -0.0 into 0.0
    # revenue = real product line with a positive price
    df["is_revenue"] = (~df["is_non_product"]) & (~df["is_free_sample"])
    return df


# --------------------------------------------------------------------------
# R7 - GBP -> USD using the latest rate on or before the invoice date
# --------------------------------------------------------------------------
def load_fx(path: Path) -> pd.DataFrame:
    fx = pd.read_csv(path, dtype=str)
    fx = fx[(fx["from_currency"].str.upper() == "GBP") & (fx["to_currency"].str.upper() == "USD")].copy()
    fx["rate_date"] = pd.to_datetime(fx["rate_date"]).astype("datetime64[ns]")
    if fx["rate_date"].duplicated().any():
        raise ValueError("fx_rates_gbp_usd.csv has duplicate dates")
    if fx["rate"].isna().any():
        raise ValueError("fx_rates_gbp_usd.csv has blank rates")
    return fx[["rate_date", "rate"]].sort_values("rate_date").reset_index(drop=True)


def r7_convert_to_usd(df: pd.DataFrame, fx: pd.DataFrame, log: IssueLog) -> pd.DataFrame:
    """As-of join, direction='backward': exact date if present, otherwise the most
    recent EARLIER rate (weekends/holidays). Never a later rate.
    A plain merge would silently lose weekend rows, so row count is asserted."""
    n_before = len(df)
    left = pd.DataFrame({
        "line_id": df["line_id"].to_numpy(),
        "inv_date": df["InvoiceDate"].dt.normalize().astype("datetime64[ns]").to_numpy(),
    }).sort_values("inv_date", kind="stable")

    merged = pd.merge_asof(left, fx, left_on="inv_date", right_on="rate_date",
                           direction="backward", allow_exact_matches=True)
    out = df.merge(merged[["line_id", "rate_date", "rate"]], on="line_id",
                   how="left", validate="one_to_one")
    if len(out) != n_before:
        raise AssertionError(f"R7 changed row count: {n_before} -> {len(out)}")

    ok = out["rate_date"].notna()
    inv_day = out["InvoiceDate"].dt.normalize().astype("datetime64[ns]")
    if (out.loc[ok, "rate_date"] > inv_day[ok]).any():
        raise AssertionError("R7 used a rate from a later date")

    out["fx_rate"] = [Decimal(r) if isinstance(r, str) else None for r in out["rate"]]
    out["fx_rate_date"] = [d.date() if pd.notna(d) else None for d in out["rate_date"]]
    out["gross_usd"] = [g * r if r is not None else None
                        for g, r in zip(out["gross_gbp"], out["fx_rate"])]
    out = out.drop(columns=["rate", "rate_date"])

    log.add("R7", "FLAGGED", out[~ok],
            "No FX rate on or before the invoice date; USD amount left NULL")
    return out


# --------------------------------------------------------------------------
# R8 - country / region
# --------------------------------------------------------------------------
def r8_country_region(df: pd.DataFrame, log: IssueLog, mapping_path: Path) -> pd.DataFrame:
    cr = pd.read_csv(mapping_path, dtype=str)
    cr["_key"] = cr["country_raw"].str.strip().str.casefold()
    cr = cr.drop_duplicates("_key")[["_key", "country_name", "region"]]

    n_before = len(df)
    df = df.copy()
    df["_key"] = df["Country"].astype("string").str.strip().str.casefold()
    out = df.merge(cr, on="_key", how="left", validate="many_to_one").drop(columns="_key")
    if len(out) != n_before:
        raise AssertionError("R8 changed row count")

    unmapped = out["country_name"].isna()
    log.add("R8", "CORRECTED", out[unmapped],
            "Country '" + out.loc[unmapped, "Country"].astype(str) + "' not in mapping file -> Unknown")
    out.loc[unmapped, ["country_name", "region"]] = "Unknown"

    unknown = (~unmapped) & (out["country_name"] == "Unknown")
    log.add("R8", "FLAGGED", out[unknown],
            "Country '" + out.loc[unknown, "Country"].astype(str) + "' maps to Unknown (kept, not guessed)")
    return out


# --------------------------------------------------------------------------
# Orchestration
# --------------------------------------------------------------------------
def clean_all(raw: pd.DataFrame, ref_dir: Path = REF_DIR) -> CleanResult:
    """Run R1..R8 on the raw lines (as produced by extract.read_workbook)."""
    log = IssueLog()
    df = raw.copy()
    df["InvoiceDate"] = pd.to_datetime(df["InvoiceDate"])
    df["Quantity"] = pd.to_numeric(df["Quantity"]).astype("int64")
    df["Price"] = pd.to_numeric(df["Price"]).astype("float64")

    stats: dict = {"rows_read": len(df)}

    df = r1_remove_duplicates(df, log)
    stats["r1_duplicates_removed"] = stats["rows_read"] - len(df)

    df = r2_flag_cancellations(df, log)
    df = r3_placeholder_customer(df, log)
    df = r4_flag_non_products(df, log, load_non_product_codes(ref_dir / "non_product_codes.csv"))
    stats["r4_non_product_rows"] = int(df["is_non_product"].sum())

    before_r5 = len(df)
    df = r5_odd_prices(df, log)
    stats["r5_negative_price_rejected"] = before_r5 - len(df)
    stats["r5_zero_price_free_samples"] = int(df["is_free_sample"].sum())

    df = r6_line_total(df)
    df = r7_convert_to_usd(df, load_fx(ref_dir / "fx_rates_gbp_usd.csv"), log)
    df = r8_country_region(df, log, ref_dir / "country_region.csv")

    df["invoice_datetime"] = df["InvoiceDate"]
    df["invoice_date"] = df["InvoiceDate"].dt.date
    df["quantity"] = df["Quantity"]

    stats["r2_cancellation_lines"] = int(df["is_cancellation"].sum())
    stats["r2_writeoff_lines"] = int(df["is_writeoff"].sum())
    stats["r3_placeholder_rows"] = int(df["is_placeholder_customer"].sum())
    stats["fact_rows"] = len(df)
    stats["fx_weekend_or_holiday_fallbacks"] = int(
        (pd.to_datetime(df["fx_rate_date"]) < pd.to_datetime(df["invoice_date"])).sum())
    stats["fx_missing"] = int(df["fx_rate"].isna().sum())

    return CleanResult(df=df.sort_values("line_id").reset_index(drop=True),
                       issues=log.frame(), stats=stats)
