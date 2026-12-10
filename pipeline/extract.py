"""Part 1 - read both sheets of the workbook exactly as they arrive."""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from pipeline.clean import RAW_COLS


def read_workbook(path: Path) -> pd.DataFrame:
    """Read every sheet, treat them as one history, add line_id + source_sheet.

    Text-like columns are read as text so codes such as '85123A' or
    'C489449' are never altered. line_id is the position in the combined,
    original order, so it is stable between runs.
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(
            f"{path} not found. Download the Kaggle workbook and place it there "
            "(see README)."
        )
    sheets = pd.read_excel(
        path, sheet_name=None,
        dtype={"Invoice": str, "StockCode": str, "Description": str,
               "Customer ID": str, "Country": str},
    )
    frames = []
    for name, df in sheets.items():
        missing = set(RAW_COLS) - set(df.columns)
        if missing:
            raise ValueError(f"Sheet '{name}' is missing columns: {sorted(missing)}")
        part = df[RAW_COLS].copy()
        part.insert(0, "source_sheet", name)
        frames.append(part)
        print(f"  sheet '{name}': {len(part):,} rows")

    raw = pd.concat(frames, ignore_index=True)
    raw.insert(0, "line_id", range(1, len(raw) + 1))
    return raw
