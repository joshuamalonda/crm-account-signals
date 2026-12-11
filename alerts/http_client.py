"""One shared way to call web APIs, with polite pacing and retries.

CQC, HubSpot and Slack all go through send_request, so rate-limit handling
lives in one place.
"""

import time

import requests

MAX_ATTEMPTS = 5
DEFAULT_WAIT_SECONDS = 10
REQUEST_TIMEOUT_SECONDS = 30
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


class ApiError(Exception):
    """Raised when an API call still fails after all retries."""

    def __init__(self, message, status_code=None):
        super().__init__(message)
        self.status_code = status_code


def send_request(method, url, headers=None, json_body=None, params=None, pause_seconds=0.0):
    """Send one HTTP request and return the response.

    Waits and retries when the server says "too many requests" (429) or has a
    temporary error (5xx). Raises ApiError for anything else that is not a success.
    """
    for attempt_number in range(1, MAX_ATTEMPTS + 1):
        # A short pause before every call keeps us well under each API's rate limit
        time.sleep(pause_seconds)
        response = requests.request(
            method, url, headers=headers, json=json_body, params=params,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        if response.ok:
            return response
        if response.status_code in RETRYABLE_STATUS_CODES and attempt_number < MAX_ATTEMPTS:
            wait_seconds = seconds_to_wait(response, attempt_number)
            print(f"  {response.status_code} from {short_url(url)}, retrying in {wait_seconds}s")
            time.sleep(wait_seconds)
            continue
        # Only the status code and the API's own message are shown, never our headers or keys
        raise ApiError(f"{method} {short_url(url)} failed with {response.status_code}: {response.text[:300]}",
                       response.status_code)
    raise ApiError(f"{method} {short_url(url)} failed after {MAX_ATTEMPTS} attempts")


def seconds_to_wait(response, attempt_number):
    """Use the server's Retry-After header if it sent one, otherwise back off a bit more each time."""
    retry_after = response.headers.get("Retry-After", "")
    if retry_after.isdigit():
        return int(retry_after)
    return DEFAULT_WAIT_SECONDS * attempt_number


def short_url(url):
    """Drop the query string so messages stay readable (and never show a secret webhook path)."""
    if "hooks.slack.com" in url:
        return "Slack webhook"
    return url.split("?")[0]
