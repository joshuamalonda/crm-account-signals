"""Score every customer account for churn risk and expansion.

    python run.py --dry-run                          print everything that WOULD be written; writes nothing to HubSpot
    python run.py --dry-run --include-sample-data    also use the made-up usage and renewal data
"""

import argparse
import html
import re
from datetime import date

import requests

from alerts import messages, openai_client
from alerts.accounts import assess_account, gather_account_facts
from alerts.http_client import ApiError
from alerts.scoring import AT_RISK, WATCH
from alerts.settings import load_customers, load_secrets, read_optional_secret
from alerts.usage import get_usage_by_customer


def main():
    arguments = read_arguments()
    if not arguments.dry_run:
        raise SystemExit("Writing to HubSpot is not built yet. Run with --dry-run.")
    secrets = load_secrets()
    secrets["COMPANIES_HOUSE_API_KEY"] = read_optional_secret("COMPANIES_HOUSE_API_KEY")
    if not secrets["COMPANIES_HOUSE_API_KEY"]:
        print("NOTE: no COMPANIES_HOUSE_API_KEY in .env, so ownership, director and accounts signals are SKIPPED.\n")

    customers = load_customers()
    accounts, skipped_names = assess_all_accounts(customers, secrets, arguments.include_sample_data)
    for account in accounts:
        print_account(account)
    print_summary(accounts, skipped_names)


def read_arguments():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="print what would be written and write nothing")
    parser.add_argument("--include-sample-data", action="store_true",
                        help="use the made-up product usage and renewal dates")
    return parser.parse_args()


def assess_all_accounts(customers, secrets, include_sample_data):
    """Score every customer, most urgent first. An account we cannot read is skipped, never called healthy."""
    usage_by_customer = get_usage_by_customer() if include_sample_data else {}
    accounts, skipped_names = [], []
    for number, customer in enumerate(customers, start=1):
        print(f"Checking account {number} of {len(customers)}: {customer['company_name']}")
        try:
            facts = gather_account_facts(customer, secrets, usage_by_customer, include_sample_data)
            accounts.append(assess_account(customer, facts, date.today(), secrets))
        except (ApiError, requests.RequestException) as error:
            print(f"  SKIPPED, could not fetch its data: {error}")
            skipped_names.append(customer["company_name"])
    accounts.sort(key=lambda account: (not account["health"]["needs_attention"],
                                       -account["health"]["risk_score"],
                                       -account["health"]["expansion_score"]))
    return accounts, skipped_names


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
    if not account["task"]:
        return
    print("\n  Company properties:")
    for name, value in account["company_properties"].items():
        print(f"    {name}: {value}")
    print(f"\n  TASK: {account['task']['subject']}")
    for line in plain_text(account["task"]["body"]).splitlines():
        print(f"    {line}")


def plain_text(task_body_html):
    """Turn the task's HTML into readable text for the terminal."""
    with_line_breaks = task_body_html.replace("<br>", "\n")
    return html.unescape(re.sub(r"<[^>]+>", "", with_line_breaks))


def print_summary(accounts, skipped_names):
    bands = [account["health"]["band"] for account in accounts]
    print("\n--- Summary (dry run: nothing written to HubSpot) ---")
    print(f"Accounts checked        : {len(accounts)}")
    print(f"At risk                 : {bands.count(AT_RISK)}")
    print(f"Watch                   : {bands.count(WATCH)}")
    print(f"Expansion opportunities : {sum(account['health']['is_expansion_opportunity'] for account in accounts)}")
    print(f"Tasks that would be made: {sum(1 for account in accounts if account['task'])}")
    if skipped_names:
        print(f"Skipped (fetch failed)  : {', '.join(skipped_names)}")
    print(f"OpenAI cost this run    : ${openai_client.total_cost_in_dollars():.4f}")


if __name__ == "__main__":
    main()
