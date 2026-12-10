"""All SQL used by the API. Grouping and summing is done by the database.

Revenue rows = is_revenue = 1  (real product lines with price > 0; postage/fees
and free samples are excluded). Cancellations (price > 0, negative quantity) are
therefore netted off. "Invoices" counts normal (non-C) invoices only.
"""

HEALTH = "SELECT 1"

CUSTOMER_SUMMARY = """
SELECT c.customer_id,
       co.country_name                                                    AS country,
       co.region                                                          AS region,
       MIN(CASE WHEN f.is_cancellation = 0 THEN d.full_date END)          AS first_order_date,
       MAX(CASE WHEN f.is_cancellation = 0 THEN d.full_date END)          AS last_order_date,
       COUNT(DISTINCT CASE WHEN f.is_cancellation = 0 THEN f.invoice_no END) AS invoices,
       ROUND(COALESCE(SUM(f.gross_gbp), 0), 2)                            AS total_spend_gbp,
       ROUND(COALESCE(SUM(f.gross_usd), 0), 2)                            AS total_spend_usd
FROM dim_customer c
JOIN dim_country co            ON co.country_id = c.country_id
LEFT JOIN fact_invoice_line f  ON f.customer_id = c.customer_id AND f.is_revenue = 1
LEFT JOIN dim_date d           ON d.date_id = f.date_id
WHERE c.customer_id = :customer_id
  AND c.is_placeholder = 0
GROUP BY c.customer_id, co.country_name, co.region
"""

TOP_PRODUCTS = """
SELECT p.stock_code,
       p.description,
       SUM(f.quantity)                 AS units_sold,
       ROUND(SUM(f.gross_gbp), 2)      AS revenue_gbp,
       ROUND(SUM(f.gross_usd), 2)      AS revenue_usd
FROM fact_invoice_line f
JOIN dim_date d    ON d.date_id = f.date_id
JOIN dim_product p ON p.stock_code = f.stock_code
WHERE d.month_key = :month
  AND f.is_revenue = 1
GROUP BY p.stock_code, p.description
ORDER BY SUM(f.gross_usd) DESC, p.stock_code
LIMIT :limit
"""

KPIS_MONTHLY = """
SELECT d.month_key                                                           AS month,
       COUNT(DISTINCT CASE WHEN f.is_cancellation = 0 THEN f.invoice_no END) AS invoices,
       SUM(f.quantity)                                                       AS units_sold,
       ROUND(SUM(f.gross_gbp), 2)                                            AS revenue_gbp,
       ROUND(SUM(f.gross_usd), 2)                                            AS revenue_usd
FROM fact_invoice_line f
JOIN dim_date d     ON d.date_id = f.date_id
JOIN dim_country co ON co.country_id = f.country_id
WHERE f.is_revenue = 1
  AND d.month_key BETWEEN :start AND :end
  AND (:region IS NULL OR co.region = :region)
GROUP BY d.month_key
ORDER BY d.month_key
"""

REGION_EXISTS = "SELECT COUNT(*) FROM dim_country WHERE region = :region"

DQ_SUMMARY = """
SELECT rule, action, COUNT(*) AS issues
FROM data_quality_issue
GROUP BY rule, action
ORDER BY rule, action
"""
