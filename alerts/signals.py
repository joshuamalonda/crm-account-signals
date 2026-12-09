"""Step 2: turn location data into signals worth acting on."""

from datetime import date, timedelta

# Higher number = better rating, so "current < previous" means the rating dropped
RATING_RANK = {
    "Outstanding": 4,
    "Good": 3,
    "Requires improvement": 2,
    "Inadequate": 1,
}
DEFAULT_LOOKBACK_DAYS = 365

RATING_DROPPED = "rating_dropped"
NEW_LOCATION = "new_location"
SIGNAL_LABELS = {
    RATING_DROPPED: "Account needs attention",
    NEW_LOCATION: "Expanding",
}
# Which CQC page each signal links to: (field in the location summary, link label)
SIGNAL_LINKS = {
    RATING_DROPPED: ("reports_link", "CQC report"),
    NEW_LOCATION: ("location_page_link", "CQC registration"),
}


def detect_signals(customer, location_summary, today, lookback_days=DEFAULT_LOOKBACK_DAYS):
    """Return every signal found for one location (zero, one or two)."""
    signals = []
    if rating_has_dropped(location_summary, today, lookback_days):
        signals.append(build_rating_dropped_signal(customer, location_summary))
    if is_newly_registered(location_summary, today, lookback_days):
        signals.append(build_new_location_signal(customer, location_summary))
    return signals


def rating_has_dropped(location_summary, today, lookback_days):
    """True when the current overall rating is worse than the previous one and the inspection is recent."""
    current_rank = RATING_RANK.get(location_summary["current_rating"])
    previous_rank = RATING_RANK.get(location_summary["previous_rating"])
    if current_rank is None or previous_rank is None:
        return False
    return current_rank < previous_rank and is_within_lookback(inspection_date_of(location_summary), today, lookback_days)


def is_newly_registered(location_summary, today, lookback_days):
    """True when the location was registered with CQC in the lookback window."""
    return is_within_lookback(location_summary["registration_date"], today, lookback_days)


def inspection_date_of(location_summary):
    """The last inspection date, falling back to the rating date if CQC has no separate inspection date."""
    return location_summary["last_inspection_date"] or location_summary["current_rating_date"]


def is_within_lookback(date_text, today, lookback_days):
    """True when an ISO date like "2026-05-01" falls within the last lookback_days days."""
    if not date_text:
        return False
    return date.fromisoformat(date_text) >= today - timedelta(days=lookback_days)


def build_rating_dropped_signal(customer, location_summary):
    rating_date = location_summary["current_rating_date"]
    reason = (
        f"{location_summary['location_name']} ({location_summary['town']}) was rated "
        f"{location_summary['current_rating']} on {rating_date}, down from {location_summary['previous_rating']}."
    )
    return build_signal(
        customer, location_summary, RATING_DROPPED,
        before=location_summary["previous_rating"],
        after=location_summary["current_rating"],
        signal_date=rating_date,
        reason=reason,
    )


def build_new_location_signal(customer, location_summary):
    registration_date = location_summary["registration_date"]
    reason = (
        f"{customer['company_name']} registered a new location, {location_summary['location_name']} "
        f"({location_summary['town']}), on {registration_date}."
    )
    return build_signal(
        customer, location_summary, NEW_LOCATION,
        before="Not registered",
        after="Registered",
        signal_date=registration_date,
        reason=reason,
    )


def build_signal(customer, location_summary, signal_type, before, after, signal_date, reason):
    """Shared shape for every signal, so later steps can treat them all the same way."""
    link_field, link_label = SIGNAL_LINKS[signal_type]
    return {
        "customer_key": customer["customer_key"],
        "customer_name": customer["company_name"],
        "location_id": location_summary["location_id"],
        "location_name": location_summary["location_name"],
        "town": location_summary["town"],
        "signal_type": signal_type,
        "label": SIGNAL_LABELS[signal_type],
        "before": before,
        "after": after,
        "signal_date": signal_date,
        "inspection_date": inspection_date_of(location_summary),
        "rating_report_id": location_summary["rating_report_id"],
        "link": location_summary[link_field],
        "link_label": link_label,
        "reason": reason,
    }


def account_health_for(customer_signals):
    """Pick one health value for a customer: any rating drop outweighs any expansion."""
    signal_types = {signal["signal_type"] for signal in customer_signals}
    if RATING_DROPPED in signal_types:
        return "Needs attention"
    if NEW_LOCATION in signal_types:
        return "Expanding"
    return "Healthy"
