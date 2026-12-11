"""Build the full picture of one account: gather facts, find signals, score them, write the words.

The result of assess_account is everything that will be written to HubSpot, so a dry run
can print it, a live run can write it and the demo can replay it.
"""

import requests

from alerts import account_writer, config, hubspot, messages, report_analysis, signals
from alerts.companies_house import fetch_company_facts
from alerts.cqc import fetch_cqc_record, fetch_locations, fetch_report_text
from alerts.http_client import ApiError
from alerts.scoring import score_account


def account_id_for(customer):
    """A stable ID that does not name the customer: their lowest CQC provider ID."""
    return min(customer["cqc_provider_ids"])


def gather_account_facts(customer, secrets, usage_by_customer, include_sample_data):
    """Everything we know about one customer, from every source."""
    locations, company_facts = [], []
    for provider_id in customer["cqc_provider_ids"]:
        locations += fetch_locations(provider_id, secrets["CQC_API_KEY"])
        company_number = fetch_cqc_record("provider", provider_id, secrets["CQC_API_KEY"]).get("companiesHouseNumber")
        if company_number and secrets.get("COMPANIES_HOUSE_API_KEY"):
            company_facts.append(fetch_company_facts(company_number, secrets["COMPANIES_HOUSE_API_KEY"]))

    dates = hubspot.read_account_dates(secrets["HUBSPOT_ACCESS_TOKEN"], customer["customer_key"])
    # Made-up renewal dates are only used when sample data is switched on
    if dates["renewal_is_sample"] and not include_sample_data:
        dates["renewal_date"] = None
    return {
        "locations": locations,
        "companies": company_facts,
        "usage": usage_by_customer.get(customer["customer_key"]) if include_sample_data else None,
        **dates,
    }


def find_account_signals(account_id, facts, today):
    found = signals.find_location_signals(facts["locations"])
    for company in facts["companies"]:
        found += signals.find_company_signals(company)
    if facts["usage"]:
        found += signals.find_usage_signals(account_id, facts["usage"])
    quiet = signals.no_recent_contact(account_id, facts["last_contacted_on"], today)
    return found + ([quiet] if quiet else [])


def assess_account(customer, facts, today, secrets):
    """Score one account and prepare everything that would be written to HubSpot."""
    account_id = account_id_for(customer)
    found_signals = find_account_signals(account_id, facts, today)
    health = score_account(found_signals, today, facts["renewal_date"])
    account = {
        "account_id": account_id,
        "customer_key": customer["customer_key"],
        "company_name": customer["company_name"],
        "provider_ids": customer["cqc_provider_ids"],
        "scored_on": today.isoformat(),
        "health": health,
        "renewal_is_sample": bool(facts["renewal_date"] and facts["renewal_is_sample"]),
        "weak_area": find_weak_area(health, secrets),
        "notes": None,
    }
    account["uses_sample_data"] = uses_sample_data(health, account["renewal_is_sample"])

    # An account with nothing going on needs no AI summary
    if health["risk_reasons"] or health["expansion_reasons"]:
        evidence, placeholders = build_evidence(account)
        account["notes"] = account_writer.write_account_notes(
            evidence, placeholders, health["vacancy_only"], secrets["OPENAI_API_KEY"])

    account["company_properties"] = hubspot.build_health_properties(account)
    account["task"] = messages.build_task(account) if health["task_is_due"] else None
    return account


def uses_sample_data(health, renewal_is_sample):
    """True only if made-up data changes the score or appears in the task."""
    if any(reason["is_sample"] for reason in health["risk_reasons"] + health["expansion_reasons"]):
        return True
    # A sample renewal date matters when it doubles the risk, or when the task says "renewal in X days"
    return renewal_is_sample and (health["renewal_doubled_risk"] or health["task_is_due"])


def find_weak_area(health, secrets):
    """For a rating drop, ask what the inspection found weak. Returns None if there is nothing to read."""
    drop = next((reason for reason in health["risk_reasons"]
                 if reason["signal_type"] == config.RATING_DROPPED), None)
    if not drop:
        return None
    try:
        if drop.get("report_id"):
            report_text = fetch_report_text(drop["report_id"], secrets["CQC_API_KEY"])
            cache_name = drop["report_id"]
        else:
            report_text = drop.get("report_commentary") or ""
            cache_name = f"assessment-{drop['location_id']}-{drop['report_date']}"
        if not report_text:
            return None
        weak_areas = report_analysis.find_weak_areas(cache_name, report_text, secrets["OPENAI_API_KEY"])
    except (ApiError, requests.RequestException, ValueError, KeyError) as error:
        print(f"  Could not analyse the inspection report ({type(error).__name__}), carrying on without it")
        return None
    return report_analysis.top_weak_area_with_feature(weak_areas)


def evidence_kind(reason):
    """Tells the AI what sort of fact this is, which changes how it should talk about it."""
    if messages.is_several_new_registrations(reason):
        return "new registrations"
    return "growth" if reason["signal_type"] in config.EXPANSION_WEIGHTS else "warning sign"


def build_evidence(account):
    """The numbered facts the AI is allowed to use, and the names to hide while it reads them."""
    health = account["health"]
    # The reasons shown in the task go first, so S1 is always the most important one
    reasons = messages.top_reasons(health) if health["needs_attention"] else []
    for reason in health["risk_reasons"] + health["expansion_reasons"]:
        if reason not in reasons:
            reasons.append(reason)

    # The draft message has to be about the same event the task title leads with
    title_signal = messages.newest_dated_signal(health) if health["needs_attention"] else None

    placeholders = {"[company]": account["company_name"]}
    items = []
    for reason in reasons:
        text = messages.reason_text(reason)
        if reason.get("location_name"):
            place = reason["town"] or reason["location_name"]
            # "Brand - York (York)" reads badly, so the AI only ever sees "the York branch"
            text = text.replace(f"{reason['location_name']} ({reason['town']})", f"the {place} branch")
            if place not in placeholders.values():
                placeholders[f"[place {len(placeholders)}]"] = place
        if reason["signal_type"] == config.RATING_DROPPED and account["weak_area"]:
            text += " " + messages.weak_area_text(account["weak_area"])
        item = {"kind": evidence_kind(reason), "text": text}
        if reason is title_signal:
            item["draft_topic"] = True
        items.append(item)
    if health["renewal_doubled_risk"]:
        items.append({"kind": "renewal", "text": messages.renewal_text(account)})
    evidence = [{"id": f"S{number}", **item} for number, item in enumerate(items, start=1)]
    return evidence, placeholders
