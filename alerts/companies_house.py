"""Fetch facts about a company from the Companies House API.

Companies House responses contain people's names and birth dates. Only dates and
yes/no facts are kept: nothing personal is ever saved or passed on.
"""

import base64
import json
from datetime import date

from alerts import config
from alerts.dates import days_between
from alerts.http_client import ApiError, send_request
from alerts.settings import RAW_DATA_FOLDER

COMPANIES_HOUSE_API_URL = "https://api.company-information.service.gov.uk"
# The limit is 600 calls per 5 minutes, so one call every half second stays under it
PAUSE_BETWEEN_CALLS_SECONDS = 0.5
ITEMS_PER_PAGE = 100


def fetch_company_facts(company_number, api_key):
    """Return the facts for one company, from the cache in data/raw/ if we already have them."""
    cache_path = RAW_DATA_FOLDER / f"companies_house_{company_number}.json"
    if cache_path.exists():
        return json.loads(cache_path.read_text())

    profile = get_company_resource(f"/company/{company_number}", api_key)
    owners = get_all_items(f"/company/{company_number}/persons-with-significant-control", api_key)
    officers = get_all_items(f"/company/{company_number}/officers", api_key)
    insolvency = {}
    if profile.get("has_insolvency_history"):
        insolvency = get_company_resource(f"/company/{company_number}/insolvency", api_key)

    company_facts = extract_company_facts(company_number, profile, owners, officers, insolvency)
    RAW_DATA_FOLDER.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(company_facts, indent=2))
    return company_facts


def get_company_resource(path, api_key, params=None):
    """One API call. A 404 means Companies House has nothing there, so return an empty result."""
    # Companies House uses the key as the username, with an empty password
    credentials = base64.b64encode(f"{api_key}:".encode()).decode()
    try:
        response = send_request(
            "GET", f"{COMPANIES_HOUSE_API_URL}{path}",
            headers={"Authorization": f"Basic {credentials}"},
            params=params,
            pause_seconds=PAUSE_BETWEEN_CALLS_SECONDS,
        )
    except ApiError as error:
        if error.status_code == 404:
            return {}
        raise
    return response.json()


def get_all_items(path, api_key):
    """Follow the pages of a list until every item has been collected."""
    items = []
    while True:
        page = get_company_resource(path, api_key, {"items_per_page": ITEMS_PER_PAGE, "start_index": len(items)})
        new_items = page.get("items") or []
        items += new_items
        if not new_items or len(items) >= page.get("total_results", 0):
            return items


def extract_company_facts(company_number, profile, owners, officers, insolvency):
    """Boil the raw responses down to dates only."""
    incorporated_on = profile.get("date_of_creation")
    new_owner_dates = [
        owner.get("notified_on") for owner in owners
        # An owner who has since left is no longer in control
        if not owner.get("ceased_on") and happened_after_founding(owner.get("notified_on"), incorporated_on)
    ]
    director_change_dates = []
    for officer in officers:
        if "director" not in officer.get("officer_role", ""):
            continue
        if happened_after_founding(officer.get("appointed_on"), incorporated_on):
            director_change_dates.append(officer["appointed_on"])
        if officer.get("resigned_on"):
            director_change_dates.append(officer["resigned_on"])
    return {
        "company_number": company_number,
        "new_owner_dates": sorted(set(new_owner_dates)),
        "director_change_dates": sorted(set(director_change_dates)),
        "accounts_overdue_since": overdue_accounts_date(profile.get("accounts") or {}),
        "insolvency_dates": insolvency_start_dates(insolvency),
    }


def happened_after_founding(event_date, incorporated_on):
    if not event_date:
        return False
    if not incorporated_on:
        return True
    return days_between(incorporated_on, date.fromisoformat(event_date)) > config.FOUNDING_PERIOD_DAYS


def overdue_accounts_date(accounts):
    """The date the overdue accounts were due, or None if the accounts are up to date."""
    if not accounts.get("overdue"):
        return None
    return (accounts.get("next_accounts") or {}).get("due_on") or accounts.get("next_due")


def insolvency_start_dates(insolvency):
    """The first date of each insolvency case."""
    start_dates = []
    for case in insolvency.get("cases") or []:
        case_dates = [entry["date"] for entry in case.get("dates") or [] if entry.get("date")]
        if case_dates:
            start_dates.append(min(case_dates))
    return sorted(set(start_dates))
