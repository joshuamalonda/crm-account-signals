"""The demo snapshot: everything a full live run wrote to HubSpot, saved so it can be replayed.

Only a full live run saves it. Previews and demo runs just read it.
It names customers, so it lives in data/, which is git-ignored.
"""

import json
from datetime import datetime

from alerts.settings import DEMO_SNAPSHOT_PATH


def save_snapshot(accounts, includes_sample_data, path=DEMO_SNAPSHOT_PATH):
    snapshot = {
        "saved_at": datetime.now().isoformat(timespec="minutes"),
        "includes_sample_data": includes_sample_data,
        "accounts": accounts,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(snapshot, indent=2))


def load_snapshot(path=DEMO_SNAPSHOT_PATH):
    if not path.exists():
        raise SystemExit("No demo snapshot yet. Make one with a full live run:  "
                         "python run.py --include-sample-data")
    return json.loads(path.read_text())
