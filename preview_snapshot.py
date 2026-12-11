"""Read the demo snapshot as a report, so every word can be checked before a call.

    python preview_snapshot.py

Reads one local file. Calls nothing and writes nothing.
"""

import sys
from pathlib import Path

from alerts import messages
from alerts.settings import DEMO_SNAPSHOT_PATH
from alerts.snapshot import load_snapshot


def main():
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEMO_SNAPSHOT_PATH
    snapshot = load_snapshot(path)
    sample_note = " Includes sample data." if snapshot["includes_sample_data"] else ""
    print(f"Snapshot saved {snapshot['saved_at']}: {len(snapshot['accounts'])} accounts.{sample_note}")

    quiet_names = []
    for account in snapshot["accounts"]:
        if account["notes"]:
            print_account(account)
        else:
            quiet_names.append(account["company_name"])
    if quiet_names:
        print(f"\nNothing to report ({len(quiet_names)}): {', '.join(quiet_names)}")


def print_account(account):
    health, notes = account["health"], account["notes"]
    print(f"\n{'=' * 70}\n{account['company_name']}")
    print(f"{health['band']}  |  health score {health['health_score']}")
    print("\nReasons:")
    for reason in health["risk_reasons"] + health["expansion_reasons"]:
        print(f"  - {messages.reason_text(reason)}")
    print(f"\nBrief:\n  {account['company_properties']['health_brief']}")
    print("\nSuggested message:")
    for line in notes["draft_message"].splitlines():
        print(f"  {line}")
    if not account["task"]:
        print("\nNo task for this account.")
        return
    print(f"\nTask title:\n  {account['task']['subject']}\n\nTask text:")
    for line in messages.plain_text(account["task"]["body"]).splitlines():
        print(f"  {line}")


if __name__ == "__main__":
    main()
