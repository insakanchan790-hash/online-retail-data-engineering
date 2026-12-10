-- Star schema for the Online Retail II pipeline (MySQL 8, InnoDB).
-- Safe to run repeatedly (IF NOT EXISTS); the pipeline TRUNCATEs before loading.
-- Money is DECIMAL everywhere. gross_* columns hold full precision; rounding to
-- 2 dp happens only when results are reported.

-- ---------- Part 1: audit trail, rows exactly as read from the workbook ----------
CREATE TABLE IF NOT EXISTS stg_online_retail (
    line_id       BIGINT       NOT NULL,
    source_sheet  VARCHAR(40)  NOT NULL,
    invoice       VARCHAR(40)  NULL,
    stock_code    VARCHAR(40)  NULL,
    description   VARCHAR(500) NULL,
    quantity      INT          NULL,
    invoice_date  DATETIME     NULL,
    price         VARCHAR(40)  NULL,   -- kept as text: exactly what arrived
    customer_id   VARCHAR(40)  NULL,
    country       VARCHAR(100) NULL,
    PRIMARY KEY (line_id)
) ENGINE=InnoDB;

-- ---------- Dimensions ----------
CREATE TABLE IF NOT EXISTS dim_country (
    country_id    SMALLINT     NOT NULL,
    country_name  VARCHAR(100) NOT NULL,
    region        VARCHAR(60)  NOT NULL,
    PRIMARY KEY (country_id),
    UNIQUE KEY uq_dim_country_name (country_name),
    KEY idx_dim_country_region (region)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS dim_customer (
    customer_id     INT          NOT NULL,          -- 0 = R3 placeholder
    customer_label  VARCHAR(60)  NOT NULL,
    is_placeholder  TINYINT(1)   NOT NULL,
    country_id      SMALLINT     NOT NULL,          -- most frequent country of the customer
    PRIMARY KEY (customer_id),
    CONSTRAINT fk_customer_country FOREIGN KEY (country_id) REFERENCES dim_country (country_id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS dim_product (
    stock_code      VARCHAR(40)  NOT NULL,          -- upper-cased, trimmed
    description     VARCHAR(500) NULL,              -- most frequent description
    is_non_product  TINYINT(1)   NOT NULL,
    PRIMARY KEY (stock_code)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS dim_date (
    date_id     INT          NOT NULL,              -- YYYYMMDD
    full_date   DATE         NOT NULL,
    cal_year    SMALLINT     NOT NULL,
    cal_month   TINYINT      NOT NULL,
    cal_day     TINYINT      NOT NULL,
    month_key   CHAR(7)      NOT NULL,              -- 'YYYY-MM'
    day_name    VARCHAR(10)  NOT NULL,
    is_weekend  TINYINT(1)   NOT NULL,
    PRIMARY KEY (date_id),
    UNIQUE KEY uq_dim_date_full_date (full_date),
    KEY idx_dim_date_month_key (month_key)
) ENGINE=InnoDB;

-- ---------- Fact ----------
CREATE TABLE IF NOT EXISTS fact_invoice_line (
    line_id           BIGINT         NOT NULL,      -- position in the combined raw data
    source_sheet      VARCHAR(40)    NOT NULL,
    invoice_no        VARCHAR(40)    NOT NULL,
    customer_id       INT            NOT NULL,
    stock_code        VARCHAR(40)    NOT NULL,
    country_id        SMALLINT       NOT NULL,
    date_id           INT            NOT NULL,
    invoice_datetime  DATETIME       NOT NULL,
    quantity          INT            NOT NULL,
    price             DECIMAL(18,6)  NOT NULL,      -- GBP per unit
    gross_gbp         DECIMAL(24,6)  NOT NULL,      -- quantity x price, unrounded
    fx_rate           DECIMAL(12,6)  NULL,
    fx_rate_date      DATE           NULL,          -- date the rate really came from (<= invoice date)
    gross_usd         DECIMAL(30,12) NULL,
    is_cancellation   TINYINT(1)     NOT NULL,      -- R2: invoice starts with C
    is_writeoff       TINYINT(1)     NOT NULL,      -- R2: negative qty, normal invoice
    is_non_product    TINYINT(1)     NOT NULL,      -- R4
    is_free_sample    TINYINT(1)     NOT NULL,      -- R5: price = 0
    is_revenue        TINYINT(1)     NOT NULL,      -- product line with price > 0
    PRIMARY KEY (line_id),
    KEY idx_fact_date (date_id),
    KEY idx_fact_customer (customer_id),
    KEY idx_fact_product (stock_code),
    KEY idx_fact_country (country_id),
    KEY idx_fact_invoice (invoice_no),
    CONSTRAINT fk_fact_customer FOREIGN KEY (customer_id) REFERENCES dim_customer (customer_id),
    CONSTRAINT fk_fact_product  FOREIGN KEY (stock_code)  REFERENCES dim_product (stock_code),
    CONSTRAINT fk_fact_country  FOREIGN KEY (country_id)  REFERENCES dim_country (country_id),
    CONSTRAINT fk_fact_date     FOREIGN KEY (date_id)     REFERENCES dim_date (date_id)
) ENGINE=InnoDB;

-- ---------- Data quality log ----------
CREATE TABLE IF NOT EXISTS data_quality_issue (
    issue_id    BIGINT       NOT NULL AUTO_INCREMENT,
    rule        VARCHAR(8)   NOT NULL,              -- R1 .. R8
    action      VARCHAR(16)  NOT NULL,              -- REMOVED / REJECTED / FLAGGED / CORRECTED
    line_id     BIGINT       NULL,                  -- points at stg_online_retail.line_id
    invoice_no  VARCHAR(40)  NULL,
    stock_code  VARCHAR(40)  NULL,
    detail      VARCHAR(255) NULL,
    PRIMARY KEY (issue_id),
    KEY idx_dqi_rule (rule, action),
    KEY idx_dqi_line (line_id)
) ENGINE=InnoDB;
