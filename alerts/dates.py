"""Small date helpers shared by the signal rules, the scoring and the messages."""

from datetime import date


def days_between(earlier_text, later):
    """Whole days from an ISO date like "2026-05-01" to the date `later`."""
    return (later - date.fromisoformat(earlier_text)).days


def short_date(date_text, today_text):
    """"12 Oct" for a date this year, "4 Mar 2023" for any other year."""
    full = nice_date(date_text)
    return full.rsplit(" ", 1)[0] if date_text[:4] == today_text[:4] else full


def nice_date(date_text):
    """Turn "2026-12-02" into "2 Dec 2026"."""
    parsed_date = date.fromisoformat(date_text)
    return f"{parsed_date.day} {parsed_date:%b %Y}"
