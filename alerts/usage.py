"""Where product usage data comes from. SAMPLE DATA ONLY for now.

To use real data, rewrite get_usage_by_customer (for example as a Snowflake query)
so it returns the same shape with "is_sample": False. Nothing else needs to change.
"""

import csv

from alerts.settings import PROJECT_FOLDER

SAMPLE_USAGE_PATH = PROJECT_FOLDER / "sample_usage.csv"
# Optional and git-ignored: made-up numbers against your real customer keys, which must not be committed
LOCAL_SAMPLE_USAGE_PATH = PROJECT_FOLDER / "sample_usage.local.csv"
NUMBER_COLUMNS = ["visits_last_4_weeks", "visits_previous_4_weeks", "care_recipients", "plan_limit"]


def get_usage_by_customer(csv_path=None):
    """Return {customer_key: usage} from the sample file."""
    if csv_path is None:
        csv_path = LOCAL_SAMPLE_USAGE_PATH if LOCAL_SAMPLE_USAGE_PATH.exists() else SAMPLE_USAGE_PATH
    usage_by_customer = {}
    with open(csv_path, newline="") as usage_file:
        for row in csv.DictReader(usage_file):
            usage = {column: int(row[column]) for column in NUMBER_COLUMNS}
            usage["week_ending"] = row["week_ending"]
            usage["is_sample"] = True
            usage_by_customer[row["customer_key"]] = usage
    return usage_by_customer
