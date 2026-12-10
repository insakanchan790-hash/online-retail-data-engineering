# ASSUMPTIONS

Decisions I made where the brief left a choice, by rule number. Nothing is deleted silently:
every removed, rejected, flagged or corrected row is written to `data_quality_issue`
(columns: rule, action, line_id, invoice_no, stock_code, detail).

## General

- **Both sheets = one history.** Sheets are concatenated in order; `line_id` is the row's position in
  the combined data, so it is stable between runs. `source_sheet` keeps the origin.
- **Sheet overlap.** The two sheets are expected to overlap in early December 2010 (check the R1 count), so identical rows
  appearing in both sheets are caught by R1 (the first occurrence, from the earlier sheet, is kept).
- **Raw copy.** Raw rows go to MySQL table `stg_online_retail` before any rule runs. `price` is stored as
  text there so the audit copy is exactly what arrived.
- **Re-runs.** All tables are `TRUNCATE`d and reloaded, so counts never double.
- **Row reconciliation.** `rows read = fact rows + R1 removed + R5 rejected`. The pipeline stops if this
  does not hold. These are the only two rules that remove rows.
- **Issue counting.** Rules are applied in order on what is left of the data. A row can therefore be logged
  under more than one rule (e.g. a blank-customer row under R3 and later a zero-price row under R5; a row
  flagged by R4 and then rejected by R5 appears under both). Counts per rule are not meant to be added up
  to a number of rows.
- **Text columns** (Invoice, StockCode, Customer ID, ...) are read as text so codes are never altered.

## R1 - exact duplicates
- Duplicate = identical in all 8 raw columns, timestamp included. First occurrence kept, later ones logged
  as `REMOVED`.

## R2 - cancellations vs write-offs
- **Cancellation** = invoice number starts with `C` (case-insensitive), whatever the quantity.
- **Write-off** = `Quantity < 0` on an invoice that does *not* start with `C`.
- The two flags never overlap. Neither kind of row is removed; both are flagged (`is_cancellation`,
  `is_writeoff`) and logged as `FLAGGED`.
- Cancellation lines with a positive price are real money moving back, so they are netted off revenue
  (see "Revenue" below).

## R3 - missing Customer ID
- Blank (or non-numeric) IDs get the single placeholder customer `customer_id = 0`
  ("WALK-IN (cash sales, no Customer ID)"). Rows are kept.
- The placeholder is excluded from every per-customer figure: "distinct customers", and
  `/customers/0/summary` returns 404.
- Excel stores IDs as numbers (`13085.0`); the trailing `.0` is stripped so IDs are integers.

## R4 - non-product lines
- Codes from `non_product_codes.csv` are matched after trimming and upper-casing both sides. This makes
  `M` and `m` in that file the same code.
- Matching rows are kept and flagged `is_non_product`; they are excluded from revenue, top products and KPIs.
- Stock codes are normalised to upper case everywhere (also for real products such as `85123a` vs `85123A`),
  which treats case variants as one product.

## R5 - odd prices
- `Price < 0`: **rejected**, not loaded into the fact table, logged as `REJECTED` with the price.
- `Price = 0`: kept, flagged `is_free_sample`, never counted as revenue.
- Note: many zero-price negative-quantity lines are both a free sample *and* a write-off; both flags apply.

## R6 - line total
- `gross_gbp = Quantity x Price` computed with Python `Decimal` from the text form of the price
  (so 3 x 0.1 = 0.3 exactly) and stored as `DECIMAL`.
- **Rounding at the very end:** stored line values are *not* rounded (price DECIMAL(18,6), gross_gbp
  DECIMAL(24,6), gross_usd DECIMAL(30,12)). Totals are `ROUND(SUM(...), 2)` in SQL. Rounding every line to
  2 dp first and then summing would differ by a few pence/cents.

## R7 - USD conversion
- The rate is looked up with an as-of (backward) join on the invoice's *calendar date* (time of day ignored):
  the rate for that date if it exists, otherwise the most recent earlier one. A later rate is never used
  (the code asserts this). Row count is asserted unchanged by the join.
- `fx_rate` and `fx_rate_date` are stored on every line.
- `gross_usd = unrounded gross_gbp x fx_rate`.
- Weekend/holiday fallbacks are counted in RESULTS.md but not logged line by line (the data is not wrong).
  A line with no available earlier rate would be kept with NULL USD and logged; none are expected because the
  rate file starts before the first invoice.

## R8 - country and region
- Raw country is matched to `country_region.csv` ignoring case and surrounding spaces.
- `European Community` and `Unspecified` map to `Unknown` / `Unknown`, are kept, and are logged as
  `FLAGGED` (not guessed). A country missing from the mapping file would also become `Unknown` and be logged
  as `CORRECTED`.

## Revenue and KPI definitions (not fixed by the brief)
- **Revenue line** (`is_revenue = 1`): not a non-product code (R4) and price > 0 (R5).
- **Revenue is net of cancellations**: cancellation lines with a positive price carry negative amounts and
  reduce revenue. RESULTS.md also shows a "sales lines only (quantity > 0)" figure for reference, because
  the brief does not say which one is meant.
- **Invoices** (customer summary, monthly KPIs) count distinct invoice numbers that are *not* cancellations.
- **Units sold** = net quantity on revenue lines.
- **Customer spend** = revenue lines only (postage is not counted as spend).
- **Customer country** = the country the customer bought from most often (ties: the most recent).
  KPI region filter uses the country of each *line*.
- **Product description** = most frequent non-blank description for the stock code (ties: alphabetical first).
- **Dates**: `dim_date` covers every day between the first and last invoice; `date_id` is `YYYYMMDD`.

## API
- `limit` is capped at 100. `month`, `start`, `end` must match `YYYY-MM` (month 01-12), otherwise 422.
- Money is returned as JSON numbers rounded to 2 dp by SQL.

## Things in the brief I noticed
- The brief says to "never delete a row silently", yet R1 and R5 do remove rows; I treat "removed and logged" as
  compliant and reconcile the counts (see General).
- `non_product_codes.csv` lists both `M` and `m`; after upper-casing they are one code.
- R4 and R5 are specified in a way that lets one row fall under both (e.g. a zero-price postage line).
  I keep both flags and say so in RESULTS.md.
