"""Paths and database settings. DB credentials come from environment / .env."""
import os
from pathlib import Path
from urllib.parse import quote_plus

try:  # python-dotenv is optional for the pure-pandas parts (e.g. unit tests)
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:  # pragma: no cover
    pass

ROOT = Path(__file__).resolve().parent.parent
REF_DIR = ROOT / "data" / "reference"
RAW_DIR = ROOT / "data" / "raw"
SCHEMA_FILE = ROOT / "sql" / "schema.sql"
DEFAULT_EXCEL = RAW_DIR / "online_retail_II.xlsx"

# R3: every blank Customer ID is grouped under this single placeholder customer.
PLACEHOLDER_CUSTOMER_ID = 0
PLACEHOLDER_CUSTOMER_LABEL = "WALK-IN (cash sales, no Customer ID)"


def db_url() -> str:
    user = os.getenv("DB_USER", "retail")
    pwd = quote_plus(os.getenv("DB_PASSWORD", "retail_pw"))
    host = os.getenv("DB_HOST", "127.0.0.1")
    port = os.getenv("DB_PORT", "3306")
    name = os.getenv("DB_NAME", "retail")
    return f"mysql+pymysql://{user}:{pwd}@{host}:{port}/{name}?charset=utf8mb4"
