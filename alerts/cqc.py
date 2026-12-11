"""Step 1: pull provider and location data from the CQC public API.

Every raw API response is saved in data/raw/ so a rerun reads from disk
instead of calling the API again. Delete data/raw/ to force fresh data.
"""

import json

from alerts.http_client import send_request
from alerts.settings import RAW_DATA_FOLDER

CQC_API_BASE_URL = "https://api.service.cqc.org.uk/public/v1"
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


def fetch_locations(provider_id, cqc_api_key):
    """Return the raw records of every location under this provider, including closed ones."""
    provider = fetch_cqc_record("provider", provider_id, cqc_api_key)
    return [
        fetch_cqc_record("location", location_id, cqc_api_key)
        for location_id in provider.get("locationIds", [])
    ]
