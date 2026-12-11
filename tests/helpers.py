"""Shared helpers for the tests."""

import json
from datetime import date
from pathlib import Path

FIXTURES_FOLDER = Path(__file__).resolve().parent / "fixtures"
# A fixed "today", so tests give the same result whenever they run
TODAY = date(2026, 12, 11)


def load_fixture(file_name):
    return json.loads((FIXTURES_FOLDER / file_name).read_text())
