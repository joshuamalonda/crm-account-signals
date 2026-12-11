"""Put HubSpot back to how it was before the engine ran, ready for another demo.

    python reset_demo.py --list     show what would be removed; changes nothing
    python reset_demo.py            show it, ask for "yes", then remove it

Removes ONLY:
  - tasks whose title starts with [Account Health]
  - the engine's values on customer companies (health fields, new branch date)
  - deals in the Expansion pipeline that the engine's HubSpot workflow created
Never deletes companies, contacts, hand-made deals or tasks, or the sample renewal dates.
The demo snapshot is kept.
"""

import argparse

from alerts import config, hubspot, messages, signal_store
from alerts.settings import SIGNALS_DATABASE_PATH, load_customers, load_secrets

# Fields the engine fills in. renewal_date is not here, so the sample dates survive a reset
ENGINE_PROPERTIES = [
    "health_score", "health_band", "health_needs_attention", "health_brief", "health_last_scored",
    "top_risk_reason", "top_expansion_reason", "suggested_next_step",
    hubspot.BRANCH_DATE_PROPERTY, hubspot.LATEST_SIGNAL_PROPERTY,
]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--list", action="store_true", help="show what would be removed and change nothing")
    list_only = parser.parse_args().list
    access_token = load_secrets(["HUBSPOT_ACCESS_TOKEN"])["HUBSPOT_ACCESS_TOKEN"]

    found = find_everything(access_token, load_customers())
    print_found(found)
    if list_only:
        print("\nList only: nothing was changed.")
        return
    if input('\nType "yes" to remove all of the above: ').strip() != "yes":
        print("Cancelled. Nothing was changed.")
        return
    remove_everything(access_token, found, SIGNALS_DATABASE_PATH)


def find_everything(access_token, customers):
    """What the reset would remove. Only reads."""
    companies = [
        hubspot.find_company(access_token, customer["customer_key"], ["name", *ENGINE_PROPERTIES])
        for customer in customers
    ]
    companies = [company for company in companies if company]
    return {
        "tasks": find_health_tasks(access_token),
        "deals": find_workflow_deals(access_token, {company["id"] for company in companies}),
        "companies": [company for company in companies
                      if any(company["properties"].get(name) for name in ENGINE_PROPERTIES)],
    }


def find_health_tasks(access_token):
    tasks = hubspot.list_records(access_token, "tasks", ["hs_task_subject"])
    return [task for task in tasks
            if (task["properties"].get("hs_task_subject") or "").startswith(messages.TASK_TAG)]


def find_workflow_deals(access_token, customer_company_ids):
    """Deals that are in the Expansion pipeline AND made by our workflow AND belong to a customer."""
    pipeline_id = hubspot.find_deal_pipeline_id(access_token, config.EXPANSION_PIPELINE_NAME)
    if not pipeline_id:
        return []
    deals = hubspot.list_records(
        access_token, "deals", ["dealname", "pipeline", "hs_object_source", "hs_object_source_detail_1"],
        with_companies=True)
    return [deal for deal in deals if is_workflow_deal(deal, pipeline_id, customer_company_ids)]


def is_workflow_deal(deal, pipeline_id, customer_company_ids):
    properties = deal["properties"]
    linked_companies = ((deal.get("associations") or {}).get("companies") or {}).get("results") or []
    return (
        properties.get("pipeline") == pipeline_id
        and properties.get("hs_object_source") == "AUTOMATION_PLATFORM"
        and properties.get("hs_object_source_detail_1") == config.EXPANSION_WORKFLOW_NAME
        and any(company["id"] in customer_company_ids for company in linked_companies)
    )


def print_found(found):
    print(f"Health tasks to delete: {len(found['tasks'])}")
    for task in found["tasks"]:
        print(f"  - {task['properties']['hs_task_subject']}")
    print(f"\nExpansion deals made by the workflow to delete: {len(found['deals'])}")
    for deal in found["deals"]:
        print(f"  - {deal['properties'].get('dealname')}")
    print(f"\nCompanies to clear the engine's fields on (the companies stay): {len(found['companies'])}")
    for company in found["companies"]:
        print(f"  - {company['properties'].get('name')}")


def remove_everything(access_token, found, database_path):
    for task in found["tasks"]:
        hubspot.delete_record(access_token, "tasks", task["id"])
    print(f"Deleted {len(found['tasks'])} tasks.")
    for deal in found["deals"]:
        hubspot.delete_record(access_token, "deals", deal["id"])
    print(f"Deleted {len(found['deals'])} deals.")
    blank_values = {name: "" for name in ENGINE_PROPERTIES}
    for company in found["companies"]:
        hubspot.update_company_properties(access_token, company["id"], blank_values)
    print(f"Cleared the engine's fields on {len(found['companies'])} companies.")
    # Only once HubSpot is clean, forget what was sent so the next run creates it again
    signal_store.clear_all_records(database_path)
    print("Cleared the record of what has been sent. The demo snapshot is unchanged.")


if __name__ == "__main__":
    main()
