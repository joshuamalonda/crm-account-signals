"""Turn raw facts about an account into signals. One short function per signal.

A signal is a dictionary (see build_signal). These functions only say what happened
and when; how much it matters is decided in scoring.py.
"""

from datetime import date

from alerts import config
from alerts.dates import days_between, nice_date
from alerts.ratings import is_good_or_better, latest_rating_change, live_rating_drop, rank_of

CQC_WEBSITE_URL = "https://www.cqc.org.uk"
COMPANIES_HOUSE_WEBSITE_URL = "https://find-and-update.company-information.service.gov.uk"


def build_signal(signal_type, signal_date, reason, source_id, link=None, link_label=None, **extra_details):
    """Shared shape for every signal, so later steps can treat them all the same way.

    source_id is the CQC location ID, company number or account ID the signal is about.
    The account ID is a CQC provider ID, never a customer name, because the database is public.
    """
    return {
        "signal_type": signal_type,
        "signal_date": signal_date,
        "reason": reason,
        "source_id": source_id,
        "link": link,
        "link_label": link_label,
        "is_sample": False,
        **extra_details,
    }


# ---------------------------------------------------------------- CQC locations

def find_location_signals(locations):
    """Every signal from all of one customer's CQC locations, open and closed."""
    own_location_ids = {location["locationId"] for location in locations}
    signals = []
    for location in locations:
        if location.get("registrationStatus") == "Registered":
            found = [
                rating_dropped(location),
                rating_improved(location),
                manager_left(location),
                branch_dormant(location),
                new_branch(location),
                acquisition(location, own_location_ids),
            ]
        else:
            # A closed branch only tells us that it closed
            found = [branch_closed(location)]
        signals += [signal for signal in found if signal]
    return signals


def build_location_signal(location, signal_type, signal_date, reason, page="", link_label="CQC page", **extra_details):
    """A signal about one CQC location, with a link to its page on the CQC website."""
    location_id = location["locationId"]
    return build_signal(
        signal_type, signal_date, reason, location_id,
        link=f"{CQC_WEBSITE_URL}/location/{location_id}{page}",
        link_label=link_label,
        location_id=location_id,
        location_name=location.get("name"),
        town=location.get("postalAddressTownCity"),
        **extra_details,
    )


def town_of(location):
    return location.get("postalAddressTownCity") or location.get("name")


def place_name(location):
    return f"{location.get('name')} ({location.get('postalAddressTownCity')})"


def rating_dropped(location):
    """The rating fell from Good or better and is still Requires Improvement or Inadequate."""
    drop = live_rating_drop(location)
    if not drop:
        return None
    previous, latest, got_worse_on = drop
    reason = (f"{place_name(location)} was rated {latest['rating']} on {nice_date(latest['date'])}, "
              f"down from {previous['rating']}.")
    # Dated by when it got worse, so a repeat inspection with the same result does not look new
    return build_location_signal(location, config.RATING_DROPPED, got_worse_on, reason,
                                 page="/reports", link_label="CQC report",
                                 report_id=latest["report_id"], report_commentary=latest.get("commentary"),
                                 report_date=latest["date"],
                                 summary=f"{town_of(location)} rated {latest['rating'].title()}")


def rating_improved(location):
    """The latest rating is better than the one before, and is Good or Outstanding."""
    change = latest_rating_change(location)
    if not change:
        return None
    previous, latest = change
    if rank_of(latest) <= rank_of(previous) or not is_good_or_better(latest):
        return None
    reason = (f"{place_name(location)} improved to {latest['rating']} on {nice_date(latest['date'])}, "
              f"up from {previous['rating']}.")
    return build_location_signal(location, config.RATING_IMPROVED, latest["date"], reason,
                                 page="/reports", link_label="CQC report",
                                 summary=f"{town_of(location)} improved to {latest['rating'].title()}")


def manager_left(location):
    """There is no registered manager, and the gap started well after the branch opened."""
    absent_since = location.get("registeredManagerAbsentDate")
    registered_on = location.get("registrationDate")
    if not absent_since or not registered_on:
        return None
    days_open_before_gap = days_between(registered_on, date.fromisoformat(absent_since))
    if days_open_before_gap <= config.MANAGER_GRACE_DAYS:
        return None
    reason = f"{place_name(location)} has had no registered manager since {nice_date(absent_since)}."
    return build_location_signal(location, config.MANAGER_LEFT, absent_since, reason,
                                 summary=f"{town_of(location)} registered manager left")


def branch_dormant(location):
    """CQC says the branch stopped providing care and has not restarted."""
    started_on = location.get("dormancyStartDate")
    ended_on = location.get("dormancyEndDate")
    # An end date older than the start date belongs to an earlier dormant spell
    if not started_on or (ended_on and ended_on >= started_on):
        return None
    reason = f"{place_name(location)} has been dormant (not providing care) since {nice_date(started_on)}."
    return build_location_signal(location, config.BRANCH_DORMANT, started_on, reason,
                                 summary=f"{town_of(location)} branch went dormant")


def branch_closed(location):
    """The branch was deregistered and did not simply move or change hands."""
    closed_on = location.get("deregistrationDate")
    if location.get("registrationStatus") != "Deregistered" or not closed_on:
        return None
    if relationships_of_type(location, "HSCA Successor"):
        return None
    reason = f"{place_name(location)} closed (deregistered from CQC) on {nice_date(closed_on)}."
    return build_location_signal(location, config.BRANCH_CLOSED, closed_on, reason,
                                 summary=f"{town_of(location)} branch closed")


def new_branch(location):
    """A brand new registration: not a move, a takeover or a change of legal entity."""
    registered_on = location.get("registrationDate")
    if not registered_on or relationships_of_type(location, "HSCA Predecessor"):
        return None
    reason = f"New branch {place_name(location)} was registered on {nice_date(registered_on)}."
    return build_location_signal(location, config.NEW_BRANCH, registered_on, reason, link_label="CQC registration",
                                 summary=f"New {town_of(location)} branch registered")


def acquisition(location, own_location_ids):
    """A branch this customer took over from a different provider."""
    registered_on = location.get("registrationDate")
    taken_over_from = [
        relationship for relationship in relationships_of_type(location, "HSCA Predecessor")
        # Moving a branch between two of the customer's own companies is not an acquisition
        if relationship.get("reason") == "New Provider"
        and relationship.get("relatedLocationId") not in own_location_ids
    ]
    if not registered_on or not taken_over_from:
        return None
    reason = f"Took over {place_name(location)} from another provider on {nice_date(registered_on)}."
    return build_location_signal(location, config.ACQUISITION, registered_on, reason, link_label="CQC registration",
                                 summary=f"{town_of(location)} branch taken over")


def relationships_of_type(location, relationship_type):
    return [entry for entry in location.get("relationships") or [] if entry.get("type") == relationship_type]


# ---------------------------------------------------------------- Companies House

def find_company_signals(company_facts):
    """Signals from the facts about one company (see companies_house.fetch_company_facts)."""
    signals = []
    for changed_on in company_facts["new_owner_dates"]:
        signals.append(build_company_signal(
            company_facts, config.NEW_OWNER, changed_on,
            f"A new owner (person with significant control) was recorded on {nice_date(changed_on)}.",
            "/persons-with-significant-control", "New owner recorded"))
    for changed_on in company_facts["director_change_dates"]:
        signals.append(build_company_signal(
            company_facts, config.DIRECTOR_CHANGE, changed_on,
            f"A director joined or left on {nice_date(changed_on)}.", "/officers", "Director joined or left"))
    if company_facts["accounts_overdue_since"]:
        overdue_since = company_facts["accounts_overdue_since"]
        signals.append(build_company_signal(
            company_facts, config.ACCOUNTS_OR_INSOLVENCY, overdue_since,
            f"Annual accounts are overdue at Companies House (they should have been filed by {nice_date(overdue_since)}).",
            "", "Company accounts overdue"))
    for started_on in company_facts["insolvency_dates"]:
        signals.append(build_company_signal(
            company_facts, config.ACCOUNTS_OR_INSOLVENCY, started_on,
            f"An insolvency event is recorded on {nice_date(started_on)}.", "/insolvency",
            "Insolvency event recorded"))
    return signals


def build_company_signal(company_facts, signal_type, signal_date, reason, page, summary):
    company_number = company_facts["company_number"]
    return build_signal(
        signal_type, signal_date, reason, company_number,
        link=f"{COMPANIES_HOUSE_WEBSITE_URL}/company/{company_number}{page}",
        link_label="Companies House",
        summary=summary,
    )


# ---------------------------------------------------------------- Product usage and contact

def find_usage_signals(account_id, usage):
    """Signals from one row of usage data (see usage.get_usage_by_customer)."""
    signals = [usage_dropped(account_id, usage), near_plan_limit(account_id, usage)]
    return [signal for signal in signals if signal]


def usage_dropped(account_id, usage):
    before = usage["visits_previous_4_weeks"]
    now = usage["visits_last_4_weeks"]
    if before <= 0:
        return None
    drop_percent = round((before - now) / before * 100)
    if drop_percent < config.USAGE_DROP_PERCENT:
        return None
    reason = f"Visits logged fell {drop_percent}% in 4 weeks, from {before} to {now}."
    return build_usage_signal(account_id, usage, config.USAGE_DROPPED, reason,
                              f"Visits logged down {drop_percent}%")


def near_plan_limit(account_id, usage):
    limit = usage["plan_limit"]
    if limit <= 0:
        return None
    used_percent = round(usage["care_recipients"] / limit * 100)
    if used_percent < config.NEAR_PLAN_LIMIT_PERCENT:
        return None
    reason = f"Using {used_percent}% of the plan limit ({usage['care_recipients']} of {limit} care recipients)."
    return build_usage_signal(account_id, usage, config.NEAR_PLAN_LIMIT, reason,
                              f"{used_percent}% of plan limit used")


def build_usage_signal(account_id, usage, signal_type, reason, summary):
    """Usage signals say "(sample data)" in their reason whenever the data is made up."""
    if usage["is_sample"]:
        reason = f"{reason} (sample data)"
    return build_signal(signal_type, usage["week_ending"], reason, account_id,
                        is_sample=usage["is_sample"], summary=summary)


def no_recent_contact(account_id, last_contacted_on, today):
    """Nobody has contacted this account for a long time. A blank date means unknown, so no signal."""
    if not last_contacted_on:
        return None
    days_quiet = days_between(last_contacted_on, today)
    if days_quiet < config.NO_CONTACT_DAYS:
        return None
    reason = f"No contact for {days_quiet} days (last on {nice_date(last_contacted_on)})."
    return build_signal(config.NO_RECENT_CONTACT, last_contacted_on, reason, account_id,
                        summary="No recent contact")
