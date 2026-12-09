"""Step 3: remember which signals already have a HubSpot task, a Slack alert and a company update.

Each signal is keyed on location id + signal type + date. The task, the
alert and the company branch update are tracked separately, so if one of them
fails, the next run retries only that one and never repeats the others.
"""

import sqlite3
from datetime import datetime, timezone

from alerts.signals import NEW_LOCATION

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS sent_signals (
    location_id TEXT NOT NULL,
    signal_type TEXT NOT NULL,
    signal_date TEXT NOT NULL,
    customer_key TEXT NOT NULL,
    hubspot_task_id TEXT,
    slack_alert_sent_at TEXT,
    company_branch_updated_at TEXT,
    PRIMARY KEY (location_id, signal_type, signal_date)
)
"""
# The database is committed to a public repo, so real customer keys are never written to it.
# Nothing reads this column: signals are matched on location id + type + date.
NOT_STORED_CUSTOMER_KEY = "redacted"
# Columns added after the first version of the table; older databases get them on the next write
COLUMNS_ADDED_LATER = ["company_branch_updated_at"]


def load_sent_records(database_path):
    """Return {(location_id, signal_type, signal_date): row} without creating or changing the file.

    Safe to call in dry-run mode: if the database does not exist yet, nothing has been sent.
    """
    if not database_path.exists():
        return {}
    # mode=ro opens the file read-only, so a dry run can never write to it
    connection = sqlite3.connect(f"file:{database_path}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        rows = connection.execute("SELECT * FROM sent_signals").fetchall()
    except sqlite3.OperationalError:
        rows = []  # the file exists but the table was never created
    connection.close()
    return {(row["location_id"], row["signal_type"], row["signal_date"]): dict(row) for row in rows}


def signal_key(signal):
    return (signal["location_id"], signal["signal_type"], signal["signal_date"])


def needs_task(signal, sent_records):
    return not (sent_records.get(signal_key(signal)) or {}).get("hubspot_task_id")


def needs_alert(signal, sent_records):
    return not (sent_records.get(signal_key(signal)) or {}).get("slack_alert_sent_at")


def needs_company_update(signal, sent_records):
    """Only a new location changes the HubSpot company's branch fields, and only once per location."""
    if signal["signal_type"] != NEW_LOCATION:
        return False
    return not (sent_records.get(signal_key(signal)) or {}).get("company_branch_updated_at")


def record_company_updated(database_path, signal):
    save_record(database_path, signal, "company_branch_updated_at", datetime.now(timezone.utc).isoformat())


def record_task_created(database_path, signal, hubspot_task_id):
    save_record(database_path, signal, "hubspot_task_id", hubspot_task_id)


def record_alert_sent(database_path, signal):
    save_record(database_path, signal, "slack_alert_sent_at", datetime.now(timezone.utc).isoformat())


def add_missing_columns(connection):
    """Upgrade a database made by an older version of this script by adding any new columns."""
    existing_columns = {row[1] for row in connection.execute("PRAGMA table_info(sent_signals)")}
    for column_name in COLUMNS_ADDED_LATER:
        if column_name not in existing_columns:
            connection.execute(f"ALTER TABLE sent_signals ADD COLUMN {column_name} TEXT")


def save_record(database_path, signal, column_name, value):
    """Insert the signal's row if it is new, then fill in one column."""
    database_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(database_path) as connection:
        connection.execute(CREATE_TABLE_SQL)
        add_missing_columns(connection)
        connection.execute(
            "INSERT OR IGNORE INTO sent_signals (location_id, signal_type, signal_date, customer_key) "
            "VALUES (?, ?, ?, ?)",
            (*signal_key(signal), NOT_STORED_CUSTOMER_KEY),
        )
        # column_name only ever comes from the record_... functions above, never from user input
        connection.execute(
            f"UPDATE sent_signals SET {column_name} = ? "
            "WHERE location_id = ? AND signal_type = ? AND signal_date = ?",
            (value, *signal_key(signal)),
        )
