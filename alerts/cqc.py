"""Step 1: pull provider and location data from the CQC public API.

Every raw API response is saved in data/raw/ so a rerun reads from disk
instead of calling the API again. Delete data/raw/ to force fresh data.
"""

import json

from alerts.http_client import send_request
from alerts.settings import RAW_DATA_FOLDER

CQC_API_BASE_URL = "https://api.service.cqc.org.uk/public/v1"
CQC_WEBSITE_URL = "https://www.cqc.org.uk"
# CQC does not publish its limit; a third of a second between calls is gentle
PAUSE_BETWEEN_CQC_CALLS_SECONDS = 0.35


def fetch_cached_cqc_text(api_path, cache_file_name, cqc_api_key, accept="application/json"):
    """Return the text of one CQC API response, from the cache in data/raw/ if we already have it."""
    cache_path = RAW_DATA_FOLDER / cache_file_name
    if cache_path.exists():
        return cache_path.read_text()

    response = send_request(
        "GET",
        f"{CQC_API_BASE_URL}/{api_path}",
        headers={"Ocp-Apim-Subscription-Key": cqc_api_key, "Accept": accept},
        pause_seconds=PAUSE_BETWEEN_CQC_CALLS_SECONDS,
    )
    RAW_DATA_FOLDER.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(response.text)
    return response.text


def fetch_cqc_record(record_type, record_id, cqc_api_key):
    """Return one provider or location record as a dictionary."""
    return json.loads(fetch_cached_cqc_text(f"{record_type}s/{record_id}", f"{record_type}_{record_id}.json", cqc_api_key))


def fetch_report_text(report_id, cqc_api_key):
    """Return an inspection report as plain text (CQC sends text instead of a PDF when asked)."""
    return fetch_cached_cqc_text(f"reports/{report_id}", f"report_{report_id}.txt", cqc_api_key, accept="text/plain")


def fetch_active_locations(provider_id, cqc_api_key):
    """Return the raw records of every location still registered under this provider."""
    provider = fetch_cqc_record("provider", provider_id, cqc_api_key)
    locations = [
        fetch_cqc_record("location", location_id, cqc_api_key)
        for location_id in provider.get("locationIds", [])
    ]
    return [location for location in locations if location.get("registrationStatus") == "Registered"]


def summarise_location(location):
    """Pick out just the fields the signal rules need, with plain names."""
    current_overall = (location.get("currentRatings") or {}).get("overall") or {}
    previous_overall = find_previous_overall_rating(location, current_overall.get("reportDate"))
    return {
        "location_id": location["locationId"],
        "location_name": location.get("name"),
        "town": location.get("postalAddressTownCity"),
        "registration_date": location.get("registrationDate"),
        "current_rating": current_overall.get("rating"),
        "current_rating_date": current_overall.get("reportDate"),
        "previous_rating": previous_overall.get("rating"),
        "previous_rating_date": previous_overall.get("reportDate"),
        "last_inspection_date": (location.get("lastInspection") or {}).get("date"),
        "rating_report_id": current_overall.get("reportLinkId"),
        "location_page_link": f"{CQC_WEBSITE_URL}/location/{location['locationId']}",
        "reports_link": f"{CQC_WEBSITE_URL}/location/{location['locationId']}/reports",
    }


def find_previous_overall_rating(location, current_rating_date):
    """Return the most recent overall rating from rating history that came before the current one.

    Each history entry looks like {"reportDate": "...", "overall": {"rating": "..."}}.
    """
    earlier_ratings = []
    for history_entry in location.get("historicRatings") or []:
        report_date = history_entry.get("reportDate")
        rating = (history_entry.get("overall") or {}).get("rating")
        if rating and report_date and (current_rating_date is None or report_date < current_rating_date):
            earlier_ratings.append({"rating": rating, "reportDate": report_date})
    if not earlier_ratings:
        return {}
    return max(earlier_ratings, key=lambda entry: entry["reportDate"])
