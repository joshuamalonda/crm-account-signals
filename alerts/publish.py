"""Write one assessed account to HubSpot: company fields, new branch, and at most one task."""

import requests

from alerts import config, hubspot, signal_store
from alerts.http_client import ApiError


def new_task_reasons(account, access_token, database_path, today):
    """Why this account should get a task now (empty if it should not). Only reads, never writes."""
    task_records = signal_store.load_task_records(database_path)
    own_task_ids = {record["hubspot_task_id"] for record in task_records
                    if record["account_id"] == account["account_id"]}
    return signal_store.reasons_needing_a_task(
        account, task_records, signal_store.load_sent_records(database_path),
        hubspot.find_open_task_ids(access_token, own_task_ids), today)


def newest_branch(account):
    """The account's most recent new branch, if it has one."""
    return next((reason for reason in account["health"]["expansion_reasons"]
                 if reason["signal_type"] == config.NEW_BRANCH), None)


def publish_account(account, access_token, database_path, today):
    """Write everything for one account. Returns what was created."""
    company_id = hubspot.upsert_company(access_token, account["company_properties"])
    return {
        "company_id": company_id,
        "branch_updated": publish_new_branch(account, company_id, access_token, database_path, today),
        "task_id": publish_task(account, company_id, access_token, database_path, today),
    }


def publish_new_branch(account, company_id, access_token, database_path, today):
    """Set new_branch_date, which starts the HubSpot Expansion deal workflow. Once per branch."""
    branch = newest_branch(account)
    if not branch or not signal_store.needs_branch_update(branch, signal_store.load_sent_records(database_path)):
        return False
    try:
        hubspot.update_company_properties(access_token, company_id, hubspot.build_branch_properties(branch, today))
    except (ApiError, requests.RequestException) as error:
        print(f"  ERROR: could not update branch fields for {account['company_name']}: {error}")
        return False
    # Saved straight away, so this branch is never written twice (a failure above is retried next run)
    signal_store.record_branch_updated(database_path, branch)
    return True


def publish_task(account, company_id, access_token, database_path, today):
    """Create the account's task if there is something new to say. Returns its id, or None."""
    if not new_task_reasons(account, access_token, database_path, today):
        return None
    owner_id = hubspot.get_company_owner_id(access_token, company_id)
    if not owner_id:
        print(f"  WARNING: {account['company_name']} has no company owner, so the task is unassigned")
    task_id = hubspot.create_task(access_token, company_id, account["task"]["subject"],
                                  account["task"]["body"], today, owner_id)
    signal_store.record_health_task(database_path, account, task_id, today)
    return task_id
