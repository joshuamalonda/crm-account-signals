"""Score every customer account for churn risk and expansion, and put the result in HubSpot.

    python run.py --dry-run                          print everything that WOULD be written; writes nothing
    python run.py --limit 1                          write only the most urgent account (safe first test)
    python run.py                                    full run: every account, and save the demo snapshot
    python run.py --demo                             replay the snapshot into HubSpot (fast, for live demos)
    add --include-sample-data                        also use the made-up usage and renewal data
"""

import argparse
import time
from datetime import date

import requests

from alerts import hubspot, messages, openai_client, publish, signal_store
from alerts.accounts import assess_account, gather_account_facts
from alerts.http_client import ApiError
from alerts.scoring import AT_RISK, WATCH
from alerts.settings import SIGNALS_DATABASE_PATH, load_customers, load_secrets, read_optional_secret
from alerts.snapshot import load_snapshot, save_snapshot
from alerts.usage import get_usage_by_customer


def main():
    arguments = read_arguments()
    today = date.today()
    if arguments.demo:
        run_demo(today)
        return
    secrets = load_all_secrets(arguments.dry_run)
    accounts, skipped_names = assess_all_accounts(
        load_customers(), secrets, arguments.include_sample_data, today)
    access_token = secrets["HUBSPOT_ACCESS_TOKEN"]

    if arguments.dry_run:
        tasks_count = show_dry_run(accounts, access_token, today)
    else:
        # Only a full live run replaces the snapshot, so a test run can never spoil a demo
        if arguments.limit is None:
            save_snapshot(accounts, arguments.include_sample_data)
            print("Saved the demo snapshot.")
        portal_id = hubspot.get_portal_id(access_token)
        tasks_count = write_to_hubspot(
            accounts[:arguments.limit], access_token, today,
            lambda number, total, account, result: print_written(portal_id, account, result))
    print_summary(accounts, skipped_names, tasks_count, arguments.dry_run)


def run_demo(today):
    """Replay the snapshot into HubSpot. No CQC, Companies House or OpenAI calls are made."""
    started = time.monotonic()
    access_token = load_secrets(["HUBSPOT_ACCESS_TOKEN"])["HUBSPOT_ACCESS_TOKEN"]
    print("[1/3] Loading the saved account scores...", flush=True)
    snapshot = load_snapshot()
    accounts = snapshot["accounts"]
    print("[2/3] Checking HubSpot is ready...", flush=True)
    prepare_hubspot(accounts, access_token)
    print(f"[3/3] Writing {len(accounts)} accounts to HubSpot...", flush=True)
    tasks_count = write_to_hubspot(accounts, access_token, today, print_progress, prepare=False)
    print_summary(accounts, [], tasks_count, is_dry_run=False, show_cost=False)
    if snapshot["includes_sample_data"]:
        print("Includes sample usage and renewal data.")
    print(f"Done in {time.monotonic() - started:.0f} seconds.")


def print_progress(number, total, account, result):
    """A short counter, so a shared screen shows movement without account details."""
    if number % 5 == 0 or number == total:
        print(f"      {number} of {total} done", flush=True)


def read_arguments():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="print what would be written and write nothing")
    parser.add_argument("--include-sample-data", action="store_true",
                        help="use the made-up product usage and renewal dates")
    parser.add_argument("--limit", type=positive_number, default=None,
                        help="write only the N most urgent accounts to HubSpot")
    parser.add_argument("--demo", action="store_true",
                        help="replay the saved snapshot into HubSpot")
    arguments = parser.parse_args()
    if arguments.demo and (arguments.dry_run or arguments.limit or arguments.include_sample_data):
        parser.error("--demo uses the snapshot exactly as saved, so it takes no other options")
    return arguments


def positive_number(text):
    number = int(text)
    if number < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return number


def load_all_secrets(is_dry_run):
    secrets = load_secrets()
    secrets["COMPANIES_HOUSE_API_KEY"] = read_optional_secret("COMPANIES_HOUSE_API_KEY")
    if secrets["COMPANIES_HOUSE_API_KEY"]:
        return secrets
    # Writing scores without ownership and accounts data would make some accounts look falsely healthy
    if not is_dry_run:
        raise SystemExit("Missing in .env: COMPANIES_HOUSE_API_KEY. It is needed before writing to HubSpot.")
    print("NOTE: no COMPANIES_HOUSE_API_KEY in .env, so ownership, director and accounts signals are SKIPPED.\n")
    return secrets


def assess_all_accounts(customers, secrets, include_sample_data, today):
    """Score every customer, most urgent first. An account we cannot read is skipped, never called healthy."""
    usage_by_customer = get_usage_by_customer() if include_sample_data else {}
    accounts, skipped_names = [], []
    for number, customer in enumerate(customers, start=1):
        print(f"Checking account {number} of {len(customers)}: {customer['company_name']}")
        try:
            facts = gather_account_facts(customer, secrets, usage_by_customer, include_sample_data)
            accounts.append(assess_account(customer, facts, today, secrets))
        except (ApiError, requests.RequestException) as error:
            print(f"  SKIPPED, could not fetch its data: {error}")
            skipped_names.append(customer["company_name"])
    # Accounts due a task come first, then by how urgent they are
    accounts.sort(key=lambda account: (not account["task"],
                                       not account["health"]["needs_attention"],
                                       -account["health"]["risk_score"],
                                       -account["health"]["expansion_score"]))
    return accounts, skipped_names


def show_dry_run(accounts, access_token, today):
    """Print everything that would be written. Returns how many tasks would be created."""
    tasks_count = 0
    for account in accounts:
        print_account(account)
        if not account["task"]:
            continue
        if publish.new_task_reasons(account, access_token, SIGNALS_DATABASE_PATH, today):
            tasks_count += 1
        else:
            print("  (No new task: these reasons already have one.)")
    return tasks_count


def prepare_hubspot(accounts, access_token):
    """Stop before changing anything if HubSpot is not set up right, and create any missing fields."""
    sent_records = signal_store.load_sent_records(SIGNALS_DATABASE_PATH)
    if any(publish.newest_branch(account) and
           signal_store.needs_branch_update(publish.newest_branch(account), sent_records)
           for account in accounts):
        hubspot.check_branch_properties_are_ready(access_token)
    created_properties = hubspot.create_missing_company_properties(access_token)
    if created_properties:
        print(f"Created HubSpot company properties: {', '.join(created_properties)}")


def write_to_hubspot(accounts, access_token, today, report, prepare=True):
    """Write these accounts to HubSpot, calling report() after each. Returns how many tasks were created."""
    if prepare:
        prepare_hubspot(accounts, access_token)
    tasks_count = 0
    for number, account in enumerate(accounts, start=1):
        try:
            result = publish.publish_account(account, access_token, SIGNALS_DATABASE_PATH, today)
        except (ApiError, requests.RequestException) as error:
            print(f"ERROR: could not write {account['company_name']}: {error}")
            continue
        tasks_count += bool(result["task_id"])
        report(number, len(accounts), account, result)
    return tasks_count


def print_written(portal_id, account, result):
    """What a live run created for one account, with a link to it."""
    done = ["company updated"]
    if result["branch_updated"]:
        done.append("new branch recorded")
    if result["task_id"]:
        done.append(f"task {result['task_id']} created")
    print(f"{account['company_name']}: {', '.join(done)}")
    print(f"  {hubspot.company_link(portal_id, result['company_id'])}")


def print_account(account):
    """Everything that would be written for one account. Quiet accounts get a single line."""
    health = account["health"]
    print(f"\n=== {account['company_name']}: {health['band']} "
          f"(risk {health['risk_score']}, expansion {health['expansion_score']}, "
          f"health score {health['health_score']})")
    for kind, reasons in [("risk  ", health["risk_reasons"]), ("expand", health["expansion_reasons"])]:
        for reason in reasons:
            print(f"  {kind} +{reason['points']:g}  {messages.reason_text(reason)}")
    if health["combination_bonus"]:
        print(f"  risk   +{health['combination_bonus']}  Bonus: manager left alongside another warning sign")
    if health["renewal_doubled_risk"]:
        print(f"  risk doubled: {messages.renewal_text(account)}")
    if not health["needs_attention"]:
        return
    print("\n  Company properties:")
    for name, value in account["company_properties"].items():
        print(f"    {name}: {value}")
    if not account["task"]:
        print("\n  NO TASK: nothing new in the last 90 days and no renewal coming up.")
        return
    print(f"\n  TASK: {account['task']['subject']}")
    for line in messages.plain_text(account["task"]["body"]).splitlines():
        print(f"    {line}")


def print_summary(accounts, skipped_names, tasks_count, is_dry_run, show_cost=True):
    bands = [account["health"]["band"] for account in accounts]
    print("\n--- Summary" + (" (dry run: nothing written to HubSpot)" if is_dry_run else "") + " ---")
    print(f"Accounts checked        : {len(accounts)}")
    print(f"At risk                 : {bands.count(AT_RISK)}")
    print(f"Watch                   : {bands.count(WATCH)}")
    print(f"Expansion opportunities : {sum(account['health']['is_expansion_opportunity'] for account in accounts)}")
    print(f"{'Tasks that would be made' if is_dry_run else 'Tasks created           '}: {tasks_count}")
    if skipped_names:
        print(f"Skipped (fetch failed)  : {', '.join(skipped_names)}")
    if show_cost:
        print(f"OpenAI cost this run    : ${openai_client.total_cost_in_dollars():.4f}")


if __name__ == "__main__":
    main()
