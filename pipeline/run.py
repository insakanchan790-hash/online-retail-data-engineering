"""Single entry point:   python -m pipeline.run [--excel PATH]

extract -> stage raw rows -> clean (R1-R8) -> build star schema -> load MySQL.
Re-running empties the tables first, so row counts never double.
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path

from pipeline.clean import clean_all
from pipeline.config import DEFAULT_EXCEL, REF_DIR
from pipeline.db import get_engine, init_schema, truncate_all
from pipeline.extract import read_workbook
from pipeline.load import load_model, load_staging
from pipeline.model import build_model


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Retail sales ETL into MySQL")
    ap.add_argument("--excel", default=str(DEFAULT_EXCEL), help="path to online_retail_II.xlsx")
    ap.add_argument("--ref-dir", default=str(REF_DIR), help="folder with the 3 reference CSVs")
    args = ap.parse_args(argv)
    t0 = time.time()

    print("[1/5] Reading workbook ...")
    raw = read_workbook(args.excel)
    print(f"  total rows read: {len(raw):,}")

    print("[2/5] Preparing database ...")
    engine = get_engine()
    init_schema(engine)
    truncate_all(engine)

    print("[3/5] Loading raw rows into stg_online_retail ...")
    load_staging(engine, raw)

    print("[4/5] Cleaning (R1-R8) and building the star schema ...")
    ref = Path(args.ref_dir)
    result = clean_all(raw, ref)
    model = build_model(result.df, ref)

    # Every raw row must be accounted for: kept in the fact, removed by R1, or rejected by R5.
    s = result.stats
    accounted = s["fact_rows"] + s["r1_duplicates_removed"] + s["r5_negative_price_rejected"]
    if accounted != s["rows_read"]:
        raise AssertionError(f"row reconciliation failed: {accounted} != {s['rows_read']}")

    print("[5/5] Loading dimensions, fact and data_quality_issue ...")
    load_model(engine, model, result.issues)

    print("\nRun summary")
    for k, v in s.items():
        print(f"  {k:<34} {v:>12,}")
    print(f"  {'data_quality_issue rows':<34} {len(result.issues):>12,}")
    print(f"\nDone in {time.time() - t0:,.0f}s.  Next: python -m pipeline.report")


if __name__ == "__main__":
    main()
