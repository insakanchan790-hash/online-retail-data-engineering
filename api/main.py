"""Part 4 - FastAPI service.   uvicorn api.main:app --reload"""
from __future__ import annotations

from datetime import date
from functools import lru_cache
from typing import Optional

from fastapi import FastAPI, HTTPException, Path, Query
from pydantic import BaseModel
from sqlalchemy import text

from api import queries
from pipeline.db import get_engine

MONTH_PATTERN = r"^\d{4}-(0[1-9]|1[0-2])$"
MAX_LIMIT = 100

app = FastAPI(title="Retail Sales API", version="1.0.0")


@lru_cache(maxsize=1)
def engine():
    return get_engine()


# ----------------------------- response models -----------------------------
class Health(BaseModel):
    status: str
    database: str


class CustomerSummary(BaseModel):
    customer_id: int
    country: str
    region: str
    first_order_date: Optional[date]
    last_order_date: Optional[date]
    invoices: int
    total_spend_gbp: float
    total_spend_usd: float


class TopProduct(BaseModel):
    stock_code: str
    description: Optional[str]
    units_sold: int
    revenue_gbp: float
    revenue_usd: float


class MonthKpi(BaseModel):
    month: str
    invoices: int
    units_sold: int
    revenue_gbp: float
    revenue_usd: float


class RuleCount(BaseModel):
    rule: str
    issues: int
    by_action: dict[str, int]


class DataQualitySummary(BaseModel):
    total_issues: int
    by_rule: list[RuleCount]


# --------------------------------- endpoints --------------------------------
@app.get("/health", response_model=Health)
def health():
    try:
        with engine().connect() as conn:
            conn.execute(text(queries.HEALTH))
        return Health(status="OK", database="connected")
    except Exception:
        return Health(status="OK", database="unreachable")


@app.get("/customers/{customer_id}/summary", response_model=CustomerSummary)
def customer_summary(customer_id: int = Path(..., ge=1)):
    with engine().connect() as conn:
        row = conn.execute(text(queries.CUSTOMER_SUMMARY), {"customer_id": customer_id}).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Customer {customer_id} not found")
    return dict(row)


@app.get("/products/top", response_model=list[TopProduct])
def top_products(
    month: str = Query(..., pattern=MONTH_PATTERN, description="YYYY-MM"),
    limit: int = Query(10, ge=1, le=MAX_LIMIT),
):
    with engine().connect() as conn:
        rows = conn.execute(text(queries.TOP_PRODUCTS), {"month": month, "limit": limit}).mappings().all()
    return [dict(r) for r in rows]


@app.get("/kpis/monthly", response_model=list[MonthKpi])
def monthly_kpis(
    start: str = Query(..., pattern=MONTH_PATTERN, description="YYYY-MM"),
    end: str = Query(..., pattern=MONTH_PATTERN, description="YYYY-MM"),
    region: Optional[str] = Query(None, min_length=1, max_length=60),
):
    if start > end:                       # 'YYYY-MM' strings sort chronologically
        raise HTTPException(status_code=422, detail="start must not be after end")
    with engine().connect() as conn:
        if region is not None:
            known = conn.execute(text(queries.REGION_EXISTS), {"region": region}).scalar()
            if not known:
                raise HTTPException(status_code=404, detail=f"Region '{region}' not found")
        rows = conn.execute(text(queries.KPIS_MONTHLY),
                            {"start": start, "end": end, "region": region}).mappings().all()
    return [dict(r) for r in rows]


@app.get("/data-quality/summary", response_model=DataQualitySummary)
def data_quality_summary():
    with engine().connect() as conn:
        rows = conn.execute(text(queries.DQ_SUMMARY)).mappings().all()
    by_rule: dict[str, RuleCount] = {}
    for r in rows:
        rc = by_rule.setdefault(r["rule"], RuleCount(rule=r["rule"], issues=0, by_action={}))
        rc.issues += int(r["issues"])
        rc.by_action[r["action"]] = int(r["issues"])
    return DataQualitySummary(total_issues=sum(rc.issues for rc in by_rule.values()),
                              by_rule=list(by_rule.values()))
