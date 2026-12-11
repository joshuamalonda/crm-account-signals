"""Remember what has already been written to HubSpot, so nothing is created twice.

The database is committed to a public repo, so it holds IDs and dates only:
no customer names, no personal names.

Two tables:
  health_tasks   which reasons each account has already had a task about
  sent_signals   new branches already written to HubSpot (also holds the old script's tasks)
"""

import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone

from alerts import messages

CREATE_HEALTH_TASKS_SQL = """
CREATE TABLE IF NOT EXISTS health_tasks (
    account_id      TEXT NOT NULL,
    signal_type     TEXT NOT NULL,
    source_id       TEXT NOT NULL,
    signal_date     TEXT NOT NULL,
    week_start      TEXT NOT NULL,
    hubspot_task_id TEXT NOT NULL,
    is_top_reason   INTEGER NOT NULL,
    PRIMARY KEY (account_id, signal_type, source_id, signal_date)
)
"""
CREATE_SENT_SIGNALS_SQL = """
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
# Customer keys name real accounts, so they are never written to the database
NOT_STORED_CUSTOMER_KEY = "redacted"


def load_rows(database_path, table_name):
    """Every row of a table, opened read-only so a dry run can never change the file."""
    if not database_path.exists():
        return []
    connection = sqlite3.connect(f"file:{database_path}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        # table_name only ever comes from the two functions below, never from user input
        rows = connection.execute(f"SELECT * FROM {table_name}").fetchall()
    except sqlite3.OperationalError:
        rows = []  # the table has not been created yet
    connection.close()
    return [dict(row) for row in rows]


def load_task_records(database_path):
    return load_rows(database_path, "health_tasks")


def load_sent_records(database_path):
    """Return {(location_id, signal_type, signal_date): row}."""
    rows = load_rows(database_path, "sent_signals")
    return {(row["location_id"], row["signal_type"], row["signal_date"]): row for row in rows}


def evidence_key(reason):
    """What makes a piece of evidence unique: the same event is never a reason for two tasks."""
    return (reason["source_id"], reason["signal_type"], reason["signal_date"])


def week_start(today):
    """The Monday of this week."""
    return (today - timedelta(days=today.weekday())).isoformat()


def reasons_needing_a_task(account, task_records, sent_records, open_task_ids, today):
    """The reasons that justify a new task now. An empty list means: do not create one.

    No task if the account is not due one, already had one this week, or its top reason
    is the same as in its last task that is still open. A reason that has had a task
    before never counts again.
    """
    if not account["task"]:
        return []
    own_records = [record for record in task_records if record["account_id"] == account["account_id"]]
    if any(record["week_start"] == week_start(today) for record in own_records):
        return []

    shown_reasons = messages.top_reasons(account["health"])
    if shown_reasons[0]["signal_type"] == top_reason_of_last_open_task(own_records, open_task_ids):
        return []

    already_tasked = {(record["source_id"], record["signal_type"], record["signal_date"]) for record in own_records}
    # Branches the old script made a task about count too
    already_tasked |= {key for key, row in sent_records.items() if row.get("hubspot_task_id")}
    return [reason for reason in shown_reasons if evidence_key(reason) not in already_tasked]


def top_reason_of_last_open_task(own_records, open_task_ids):
    """The signal type that led the account's newest open task, or None if no task is open."""
    open_top_records = [record for record in own_records
                        if record["is_top_reason"] and record["hubspot_task_id"] in open_task_ids]
    if not open_top_records:
        return None
    return max(open_top_records, key=lambda record: record["week_start"])["signal_type"]


def record_health_task(database_path, account, task_id, today):
    """Remember every reason the account had when this task was made."""
    health = account["health"]
    top_key = evidence_key(messages.top_reasons(health)[0])
    rows = [
        (account["account_id"], reason["signal_type"], reason["source_id"], reason["signal_date"],
         week_start(today), task_id, evidence_key(reason) == top_key)
        for reason in health["risk_reasons"] + health["expansion_reasons"]
    ]
    with open_for_writing(database_path) as connection:
        connection.executemany("INSERT OR REPLACE INTO health_tasks VALUES (?, ?, ?, ?, ?, ?, ?)", rows)


def needs_branch_update(branch_signal, sent_records):
    """A new branch is written to HubSpot only once, because it starts an Expansion deal."""
    return not (sent_records.get(evidence_key(branch_signal)) or {}).get("company_branch_updated_at")


def record_branch_updated(database_path, branch_signal):
    key = evidence_key(branch_signal)
    with open_for_writing(database_path) as connection:
        connection.execute(
            "INSERT OR IGNORE INTO sent_signals (location_id, signal_type, signal_date, customer_key) "
            "VALUES (?, ?, ?, ?)",
            (*key, NOT_STORED_CUSTOMER_KEY),
        )
        connection.execute(
            "UPDATE sent_signals SET company_branch_updated_at = ? "
            "WHERE location_id = ? AND signal_type = ? AND signal_date = ?",
            (datetime.now(timezone.utc).isoformat(), *key),
        )


def clear_all_records(database_path):
    """Forget everything written to HubSpot, so the next run creates it again. Used by the demo reset."""
    with open_for_writing(database_path) as connection:
        connection.execute("DELETE FROM health_tasks")
        connection.execute("DELETE FROM sent_signals")


@contextmanager
def open_for_writing(database_path):
    """Open the database, creating the tables if needed. Saves the changes and closes it afterwards."""
    database_path.parent.mkdir(parents=True, exist_ok=True)
    # closing() shuts the file; "with connection" saves the changes only if nothing went wrong
    with closing(sqlite3.connect(database_path)) as connection, connection:
        connection.execute(CREATE_HEALTH_TASKS_SQL)
        connection.execute(CREATE_SENT_SIGNALS_SQL)
        yield connection
