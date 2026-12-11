"""Loads secrets from .env and the customer list from customers.json."""

import json
import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_FOLDER = Path(__file__).resolve().parent.parent
DATA_FOLDER = PROJECT_FOLDER / "data"
RAW_DATA_FOLDER = DATA_FOLDER / "raw"
AI_RESULTS_FOLDER = DATA_FOLDER / "ai"
SIGNALS_DATABASE_PATH = DATA_FOLDER / "signals.db"
DEMO_SNAPSHOT_PATH = DATA_FOLDER / "demo_snapshot.json"
CUSTOMERS_FILE_PATH = PROJECT_FOLDER / "customers.json"

REQUIRED_SECRET_NAMES = ["CQC_API_KEY", "HUBSPOT_ACCESS_TOKEN", "OPENAI_API_KEY"]


def load_secrets(secret_names=REQUIRED_SECRET_NAMES):
    """Read the named secrets from .env. Stops with a clear message if any are missing.

    The error message only ever names the missing keys, never any values.
    """
    load_dotenv(PROJECT_FOLDER / ".env")
    secrets = {name: os.getenv(name, "").strip() for name in secret_names}
    missing_names = [name for name, value in secrets.items() if not value]
    if missing_names:
        raise SystemExit(f"Missing in .env: {', '.join(missing_names)}")
    return secrets


def read_optional_secret(name):
    """A secret we can manage without. Returns "" if it is not in .env."""
    load_dotenv(PROJECT_FOLDER / ".env")
    return os.getenv(name, "").strip()


def load_customers():
    """Return the list of customers to watch, as written in customers.json."""
    if not CUSTOMERS_FILE_PATH.exists():
        raise SystemExit("customers.json not found. Copy customers.example.json to customers.json and edit it.")
    with open(CUSTOMERS_FILE_PATH) as customers_file:
        return json.load(customers_file)["customers"]
