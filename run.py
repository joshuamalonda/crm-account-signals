"""Watch customer accounts on CQC and turn public signals into HubSpot tasks and Slack alerts.

    python run.py --dry-run             fetch data, detect signals, print what WOULD be sent; writes nothing
    python run.py                       full run: update HubSpot, create tasks, send Slack alerts
    python run.py --limit 1             only process the first signal not yet sent
    python run.py --lookback-days 1460  look back four years instead of one
"""

import argparse
from datetime import date

import requests

from alerts import hubspot, messages, signal_store
from alerts.cqc import fetch_active_locations, fetch_report_text, summarise_location
from alerts.http_client import ApiError
from alerts.report_analysis import analyse_report
from alerts.settings import SIGNALS_DATABASE_PATH, load_customers, load_secrets
from alerts.signals import DEFAULT_LOOKBACK_DAYS, RATING_DROPPED, account_health_for, detect_signals
from alerts.slack import send_slack_alert

DRY_RUN_COMPANY_LINK = "https://app.hubspot.com/(company link added on a full run)"


def main():
    arguments = read_arguments()
    secrets = load_secrets()
    today = date.today()
    customer_reports = check_all_customers(
        load_customers(), secrets["CQC_API_KEY"], today, arguments.lookback_days)
    sent_records = signal_store.load_sent_records(SIGNALS_DATABASE_PATH)
    signals_to_process = select_signals_to_process(customer_reports, sent_records, arguments.limit)
    add_report_analysis(signals_to_process, secrets)
    # Over a year, old inspections are included, so say when each one happened
    show_inspection_date = arguments.lookback_days > DEFAULT_LOOKBACK_DAYS
    work_list = customers_to_update(customer_reports, signals_to_process, arguments.limit)

    if arguments.dry_run:
        counts = show_dry_run(work_list, sent_records, today, show_inspection_date)
    else:
        counts = send_everything(work_list, sent_records, secrets, today, show_inspection_date)
    print_summary(customer_reports, signals_to_process, counts, arguments.dry_run)


def read_arguments():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="print what would be sent and write nothing")
    parser.add_argument("--limit", type=positive_number, default=None,
                        help="process only the first N signals that still need a task or alert")
    parser.add_argument("--lookback-days", type=positive_number, default=DEFAULT_LOOKBACK_DAYS,
                        help=f"how far back to look for signals (default {DEFAULT_LOOKBACK_DAYS})")
    return parser.parse_args()


def positive_number(text):
    number = int(text)
    if number < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return number


def check_all_customers(customers, cqc_api_key, today, lookback_days):
    """Steps 1 and 2: fetch every customer's locations and find their signals, newest first."""
    customer_reports = []
    for customer in customers:
        print(f"Checking {customer['company_name']}...")
        location_summaries = [
            summarise_location(location)
            for provider_id in customer["cqc_provider_ids"]
            for location in fetch_active_locations(provider_id, cqc_api_key)
        ]
        signals = [
            signal
            for location_summary in location_summaries
            for signal in detect_signals(customer, location_summary, today, lookback_days)
        ]
        signals.sort(key=lambda signal: signal["signal_date"], reverse=True)
        customer_reports.append({"customer": customer, "locations": location_summaries, "signals": signals})
    return customer_reports


def select_signals_to_process(customer_reports, sent_records, limit):
    """Signals that still need a task, an alert or a company branch update, cut down to the first `limit` if one is given.

    Already-finished signals are left out before limiting, so `--limit 1` run twice
    moves on to the next signal instead of doing nothing.
    """
    unfinished_signals = [
        signal
        for report in customer_reports
        for signal in report["signals"]
        if signal_store.needs_task(signal, sent_records)
        or signal_store.needs_alert(signal, sent_records)
        or signal_store.needs_company_update(signal, sent_records)
    ]
    return unfinished_signals[:limit] if limit else unfinished_signals


def add_report_analysis(signals_to_process, secrets):
    """Attach an AI summary of the inspection report to each selected rating drop."""
    for signal in signals_to_process:
        if signal["signal_type"] == RATING_DROPPED and signal["rating_report_id"]:
            print(f"Analysing CQC report for {signal['location_name']}...")
            report_text = fetch_report_text(signal["rating_report_id"], secrets["CQC_API_KEY"])
            signal["analysis"] = analyse_report(signal["rating_report_id"], report_text, secrets["OPENAI_API_KEY"])


def customers_to_update(customer_reports, signals_to_process, limit):
    """Pair each customer with its signals to process.

    With --limit, only customers that own a selected signal are touched, keeping test runs small.
    """
    selected_signal_ids = {id(signal) for signal in signals_to_process}
    pairs = []
    for report in customer_reports:
        selected_signals = [signal for signal in report["signals"] if id(signal) in selected_signal_ids]
        if selected_signals or not limit:
            pairs.append((report, selected_signals))
    return pairs


def company_properties_for(report):
    """Health and latest signal come from all of the customer's current signals, not just the selected ones."""
    signals = report["signals"]
    latest_signal = signals[0] if signals else None  # signals are sorted newest first
    return hubspot.build_company_properties(report["customer"], account_health_for(signals), latest_signal)


def show_dry_run(work_list, sent_records, today, show_inspection_date):
    """Print exactly what a full run would write, without calling HubSpot or Slack."""
    counts = {"companies": 0, "tasks": 0, "alerts": 0, "branch_updates": 0}
    for report, selected_signals in work_list:
        print(f"\n==={report['customer']['company_name']} ({len(report['locations'])} active locations, "
              f"{len(report['signals'])} signals, {len(selected_signals)} to process)")
        print(f"  HubSpot company would be upserted with: {company_properties_for(report)}")
        counts["companies"] += 1
        for signal in selected_signals:
            print(f"\n  [{signal['label']}] {signal['location_name']}: "
                  f"{signal['before']} -> {signal['after']} on {signal['signal_date']}")
            if signal_store.needs_task(signal, sent_records):
                print(f"    TASK  : {messages.task_subject(signal, show_inspection_date)}")
                print(f"    BODY  : {messages.task_body(signal)}")
                counts["tasks"] += 1
            if signal_store.needs_alert(signal, sent_records):
                print(f"    SLACK : {messages.slack_message(signal, DRY_RUN_COMPANY_LINK, show_inspection_date)}")
                counts["alerts"] += 1
            if signal_store.needs_company_update(signal, sent_records):
                print(f"    BRANCH: would set {hubspot.build_branch_properties(signal, today)}")
                counts["branch_updates"] += 1
    return counts


def send_everything(work_list, sent_records, secrets, today, show_inspection_date):
    """Steps 4 and 5: update HubSpot, create tasks and send Slack alerts for the selected signals."""
    access_token = secrets["HUBSPOT_ACCESS_TOKEN"]
    # Stop before changing anything if the token or the branch properties are not set up right
    if any(signal_store.needs_company_update(signal, sent_records)
           for _, selected_signals in work_list for signal in selected_signals):
        hubspot.check_branch_properties_are_ready(access_token)
    created_properties = hubspot.create_missing_company_properties(access_token)
    if created_properties:
        print(f"Created HubSpot company properties: {', '.join(created_properties)}")
    portal_id = hubspot.get_portal_id(access_token)

    counts = {"companies": 0, "tasks": 0, "alerts": 0, "branch_updates": 0}
    for report, selected_signals in work_list:
        company_id = hubspot.upsert_company(access_token, company_properties_for(report))
        company_link = hubspot.company_link(portal_id, company_id)
        print(f"Upserted HubSpot company {report['customer']['company_name']}: {company_link}")
        counts["companies"] += 1
        for signal in selected_signals:
            if signal_store.needs_task(signal, sent_records):
                task_id = hubspot.create_task(access_token, company_id,
                                              messages.task_subject(signal, show_inspection_date),
                                              messages.task_body(signal), today)
                signal_store.record_task_created(SIGNALS_DATABASE_PATH, signal, task_id)
                print(f"  Created task {task_id} for {signal['location_name']}")
                counts["tasks"] += 1
            if signal_store.needs_alert(signal, sent_records):
                send_slack_alert(secrets["SLACK_WEBHOOK_URL"],
                                 messages.slack_message(signal, company_link, show_inspection_date))
                signal_store.record_alert_sent(SIGNALS_DATABASE_PATH, signal)
                print(f"  Sent Slack alert for {signal['location_name']}")
                counts["alerts"] += 1
        # Oldest first, so the company's fields end up describing the newest branch
        for signal in sorted(selected_signals, key=lambda signal: signal["signal_date"]):
            if signal_store.needs_company_update(signal, sent_records):
                if update_branch_properties(access_token, company_id, signal, today):
                    counts["branch_updates"] += 1
    return counts


def update_branch_properties(access_token, company_id, signal, today):
    """Write the new-branch fields once per branch. A failure is logged and the run carries on."""
    try:
        hubspot.update_company_properties(access_token, company_id, hubspot.build_branch_properties(signal, today))
    except (ApiError, requests.RequestException) as error:
        print(f"  ERROR: could not update branch fields for {signal['location_name']}: {error}")
        return False
    # Saved straight away, so this branch is never written twice (a failure above is retried next run)
    signal_store.record_company_updated(SIGNALS_DATABASE_PATH, signal)
    print(f"  Updated branch fields on the company for {signal['location_name']}")
    return True


def print_summary(customer_reports, signals_to_process, counts, is_dry_run):
    all_signals = [signal for report in customer_reports for signal in report["signals"]]
    would = "would be " if is_dry_run else ""
    print("\n--- Summary" + (" (dry run: nothing written)" if is_dry_run else "") + " ---")
    print(f"Customers checked      : {len(customer_reports)}")
    print(f"Locations checked      : {sum(len(report['locations']) for report in customer_reports)}")
    print(f"Signals found          : {len(all_signals)}")
    print(f"Signals processed      : {len(signals_to_process)}")
    print(f"Companies {would}upserted : {counts['companies']}")
    print(f"Tasks {would}created     : {counts['tasks']}")
    print(f"Alerts {would}sent       : {counts['alerts']}")
    print(f"Branch updates {would}made: {counts['branch_updates']}")


if __name__ == "__main__":
    main()
