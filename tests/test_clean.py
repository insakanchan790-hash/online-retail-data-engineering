"""Unit tests for the cleaning rules (no database needed).  Run: python -m pytest -v"""
from datetime import date
from decimal import Decimal

import pandas as pd

from pipeline.clean import (IssueLog, load_non_product_codes, r1_remove_duplicates,
                            r2_flag_cancellations, r3_placeholder_customer,
                            r4_flag_non_products, r5_odd_prices, r6_line_total,
                            r7_convert_to_usd, r8_country_region)
from pipeline.config import REF_DIR

COLS = ["line_id", "Invoice", "StockCode", "Description", "Quantity",
        "InvoiceDate", "Price", "Customer ID", "Country"]


def make(*rows):
    """rows: (invoice, stock_code, qty, 'YYYY-MM-DD HH:MM', price, customer, country)"""
    data = [(i + 1, inv, sc, "x", qty, pd.Timestamp(ts), price, cust, country)
            for i, (inv, sc, qty, ts, price, cust, country) in enumerate(rows)]
    return pd.DataFrame(data, columns=COLS)


# ----------------------------- R1 ------------------------------------------
def test_r1_removes_only_exact_duplicates_and_logs_them():
    df = make(("1", "A", 1, "2010-01-04 10:00", 1.0, "7", "France"),
              ("1", "A", 1, "2010-01-04 10:00", 1.0, "7", "France"),    # exact duplicate
              ("1", "A", 1, "2010-01-04 10:01", 1.0, "7", "France"))    # differs by a minute
    log = IssueLog()
    out = r1_remove_duplicates(df, log)
    assert list(out["line_id"]) == [1, 3]
    assert list(log.frame()["line_id"]) == [2]


# ----------------------------- R2 ------------------------------------------
def test_r2_cancellation_and_writeoff_are_counted_separately():
    df = make(
        ("C100", "A", -3, "2010-01-04 10:00", 2.0, "7", "France"),   # cancellation
        ("C101", "B", -1, "2010-01-04 10:00", 2.0, "7", "France"),   # cancellation
        ("200",  "C", -5, "2010-01-04 10:00", 0.0, None, "France"),  # write-off: negative qty, normal invoice
        ("201",  "D", 4,  "2010-01-04 10:00", 3.0, "7", "France"),   # ordinary sale
    )
    out = r2_flag_cancellations(df, IssueLog())
    assert out["is_cancellation"].sum() == 2
    assert out["is_writeoff"].sum() == 1
    assert not (out["is_cancellation"] & out["is_writeoff"]).any()   # never both
    assert list(out.loc[out["is_writeoff"], "Invoice"]) == ["200"]
    assert len(out) == len(df)                                      # nothing removed


def test_r2_negative_quantity_alone_does_not_make_a_cancellation():
    df = make(("500", "A", -2, "2010-01-04 10:00", 1.0, "7", "France"))
    out = r2_flag_cancellations(df, IssueLog())
    assert not out["is_cancellation"].iloc[0] and out["is_writeoff"].iloc[0]


def test_r2_c_prefix_is_case_insensitive_and_positive_qty_still_cancellation():
    df = make(("c102", "A", 2, "2010-01-04 10:00", 1.0, "7", "France"))
    out = r2_flag_cancellations(df, IssueLog())
    assert out["is_cancellation"].iloc[0] and not out["is_writeoff"].iloc[0]


# ----------------------------- R3 ------------------------------------------
def test_r3_blank_customer_goes_to_placeholder_and_ids_are_clean_ints():
    df = make(("1", "A", 1, "2010-01-04 10:00", 1.0, None, "France"),
              ("2", "A", 1, "2010-01-04 10:00", 1.0, "13085.0", "France"))
    df["Customer ID"] = df["Customer ID"].astype("string")
    out = r3_placeholder_customer(df, IssueLog())
    assert list(out["customer_id"]) == [0, 13085]
    assert list(out["is_placeholder_customer"]) == [True, False]


# ----------------------------- R4 ------------------------------------------
def test_r4_matches_codes_ignoring_case_and_keeps_rows():
    codes = load_non_product_codes(REF_DIR / "non_product_codes.csv")
    df = make(("1", "m", 1, "2010-01-04 10:00", 5.0, "7", "France"),
              ("1", "Post", 1, "2010-01-04 10:00", 5.0, "7", "France"),
              ("1", "85123A", 1, "2010-01-04 10:00", 5.0, "7", "France"))
    out = r4_flag_non_products(df, IssueLog(), codes)
    assert list(out["is_non_product"]) == [True, True, False]
    assert len(out) == 3


# ----------------------------- R5 ------------------------------------------
def test_r5_negative_price_rejected_zero_price_kept_as_free_sample():
    df = make(("1", "A", 1, "2010-01-04 10:00", -5.0, "7", "France"),
              ("2", "B", 1, "2010-01-04 10:00", 0.0, "7", "France"),
              ("3", "C", 1, "2010-01-04 10:00", 1.5, "7", "France"))
    log = IssueLog()
    out = r5_odd_prices(df, log)
    assert list(out["StockCode"]) == ["B", "C"]
    assert list(out["is_free_sample"]) == [True, False]
    actions = log.frame().groupby("action").size().to_dict()
    assert actions == {"REJECTED": 1, "FLAGGED": 1}


# ----------------------------- R6 ------------------------------------------
def test_r6_uses_exact_decimals_not_floats():
    df = make(("1", "A", 3, "2010-01-04 10:00", 0.1, "7", "France"))
    df["is_non_product"] = False
    df["is_free_sample"] = False
    out = r6_line_total(df)
    assert out["gross_gbp"].iloc[0] == Decimal("0.3")        # 3 * 0.1 as float would be 0.30000000000000004
    assert isinstance(out["gross_gbp"].iloc[0], Decimal)


# ----------------------------- R7 ------------------------------------------
def fx_frame():
    # Fri 2010-01-08 and Mon 2010-01-11 have rates; Sat/Sun do not.
    return pd.DataFrame({"rate_date": pd.to_datetime(["2010-01-07", "2010-01-08", "2010-01-11"]).astype("datetime64[ns]"),
                         "rate": ["1.60", "1.61", "1.65"]})


def test_r7_weekend_uses_previous_friday_never_a_later_rate():
    df = make(("1", "A", 10, "2010-01-09 12:00", 2.0, "7", "France"),   # Saturday
              ("2", "A", 10, "2010-01-10 23:59", 2.0, "7", "France"),   # Sunday
              ("3", "A", 10, "2010-01-11 09:00", 2.0, "7", "France"),   # Monday: exact date
              ("4", "A", 10, "2010-01-08 18:00", 2.0, "7", "France"))   # Friday: exact date
    df["gross_gbp"] = [Decimal(20)] * 4
    out = r7_convert_to_usd(df, fx_frame(), IssueLog()).set_index("line_id")
    assert out.loc[1, "fx_rate_date"] == date(2010, 1, 8) and out.loc[1, "fx_rate"] == Decimal("1.61")
    assert out.loc[2, "fx_rate_date"] == date(2010, 1, 8)               # NOT Monday's 1.65
    assert out.loc[3, "fx_rate_date"] == date(2010, 1, 11) and out.loc[3, "fx_rate"] == Decimal("1.65")
    assert out.loc[4, "fx_rate_date"] == date(2010, 1, 8)
    assert out.loc[1, "gross_usd"] == Decimal("32.20")


def test_r7_keeps_every_row_including_weekends():
    df = make(*[("1", "A", 1, f"2010-01-{d:02d} 10:00", 1.0, "7", "France") for d in range(8, 12)])
    df["gross_gbp"] = [Decimal(1)] * len(df)
    out = r7_convert_to_usd(df, fx_frame(), IssueLog())
    assert len(out) == len(df) == 4
    assert out["fx_rate"].notna().all()


def test_r7_date_before_first_rate_is_kept_with_null_and_logged():
    df = make(("1", "A", 1, "2010-01-01 10:00", 1.0, "7", "France"))
    df["gross_gbp"] = [Decimal(1)]
    log = IssueLog()
    out = r7_convert_to_usd(df, fx_frame(), log)
    assert len(out) == 1 and out["gross_usd"].iloc[0] is None
    assert len(log.frame()) == 1


# ----------------------------- R8 ------------------------------------------
def test_r8_unknown_countries_stay_unknown_and_rows_are_kept():
    df = make(("1", "A", 1, "2010-01-04 10:00", 1.0, "7", "EIRE"),
              ("2", "A", 1, "2010-01-04 10:00", 1.0, "7", "Unspecified"),
              ("3", "A", 1, "2010-01-04 10:00", 1.0, "7", "European Community"))
    out = r8_country_region(df, IssueLog(), REF_DIR / "country_region.csv")
    assert list(out["country_name"]) == ["Ireland", "Unknown", "Unknown"]
    assert list(out["region"]) == ["UK & Ireland", "Unknown", "Unknown"]
    assert len(out) == 3
