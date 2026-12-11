"""Keep each customer's HubSpot company up to date and create follow-up tasks.

Uses the HubSpot CRM v3 API with a private app access token.
"""

from datetime import date, datetime, time, timedelta, timezone

from alerts import messages
from alerts.http_client import send_request
from alerts.scoring import AT_RISK, EXPANSION_OPPORTUNITY, HEALTHY, WATCH

HUBSPOT_API_BASE_URL = "https://api.hubapi.com"
# Private apps may make 100 calls per 10 seconds; this pause keeps us far below that
PAUSE_BETWEEN_HUBSPOT_CALLS_SECONDS = 0.2
# HubSpot's built-in association type id for "task belongs to company"
TASK_TO_COMPANY_ASSOCIATION_TYPE_ID = 192
WORKING_DAYS_UNTIL_DUE = 2

# Created by hand in HubSpot; a HubSpot workflow starts an Expansion deal when the date changes
BRANCH_DATE_PROPERTY = "new_branch_date"
LATEST_SIGNAL_PROPERTY = "latest_signal"
EXPECTED_BRANCH_PROPERTY_TYPES = {BRANCH_DATE_PROPERTY: "date", LATEST_SIGNAL_PROPERTY: "string"}
REQUIRED_SCOPES = ["crm.objects.companies.write"]

YES_NO = ["Yes", "No"]


def choice_property(name, label, options):
    """A dropdown property definition."""
    return {
        "name": name, "label": label, "type": "enumeration", "fieldType": "select",
        "options": [{"label": option, "value": option, "displayOrder": position}
                    for position, option in enumerate(options)],
    }


def text_property(name, label):
    return {"name": name, "label": label, "type": "string", "fieldType": "textarea"}


CUSTOM_COMPANY_PROPERTIES = [
    {"name": "customer_key", "label": "Customer key", "type": "string", "fieldType": "text"},
    {"name": "cqc_provider_ids", "label": "CQC provider IDs", "type": "string", "fieldType": "text"},
    {"name": "health_score", "label": "Health score", "type": "number", "fieldType": "number"},
    choice_property("health_band", "Health band", [AT_RISK, EXPANSION_OPPORTUNITY, WATCH, HEALTHY]),
    choice_property("health_needs_attention", "Health: needs attention", YES_NO),
    text_property("health_brief", "Health brief"),
    text_property("top_risk_reason", "Top risk reason"),
    text_property("top_expansion_reason", "Top expansion reason"),
    text_property("suggested_next_step", "Suggested next step"),
    {"name": "health_last_scored", "label": "Health last scored", "type": "date", "fieldType": "date"},
    {"name": "renewal_date", "label": "Renewal date", "type": "date", "fieldType": "date"},
    choice_property("renewal_date_is_sample", "Renewal date is sample data", YES_NO),
]


def call_hubspot(method, path, access_token, json_body=None):
    """Every HubSpot call goes through here so auth and pacing are handled once."""
    response = send_request(
        method,
        f"{HUBSPOT_API_BASE_URL}{path}",
        headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
        json_body=json_body,
        pause_seconds=PAUSE_BETWEEN_HUBSPOT_CALLS_SECONDS,
    )
    return response.json() if response.content else {}


def create_missing_company_properties(access_token):
    """Create any of our custom company properties that HubSpot does not have yet."""
    existing_properties = call_hubspot("GET", "/crm/v3/properties/companies", access_token)["results"]
    existing_names = {hubspot_property["name"] for hubspot_property in existing_properties}
    created_names = []
    for property_definition in CUSTOM_COMPANY_PROPERTIES:
        if property_definition["name"] in existing_names:
            continue
        new_property = {**property_definition, "groupName": "companyinformation"}
        call_hubspot("POST", "/crm/v3/properties/companies", access_token, new_property)
        created_names.append(property_definition["name"])
    return created_names


def get_portal_id(access_token):
    """The HubSpot account number, needed to build links to company records."""
    return call_hubspot("GET", "/account-info/v3/details", access_token)["portalId"]


def company_link(portal_id, company_id):
    return f"https://app.hubspot.com/contacts/{portal_id}/record/0-2/{company_id}"


def find_company(access_token, customer_key, property_names=()):
    """Return the company record whose customer_key matches, or None if there is none."""
    search_body = {
        "filterGroups": [{"filters": [
            {"propertyName": "customer_key", "operator": "EQ", "value": customer_key},
        ]}],
        "properties": list(property_names),
        "limit": 1,
    }
    results = call_hubspot("POST", "/crm/v3/objects/companies/search", access_token, search_body)["results"]
    return results[0] if results else None


def read_account_dates(access_token, customer_key):
    """The renewal date and last contact date HubSpot holds for a customer (None when unknown)."""
    company = find_company(access_token, customer_key,
                           ["renewal_date", "renewal_date_is_sample", "notes_last_contacted"])
    properties = company["properties"] if company else {}
    # HubSpot sends dates like "2026-10-01T09:30:00Z"; we only need the day
    return {
        "renewal_date": (properties.get("renewal_date") or "")[:10] or None,
        "renewal_is_sample": properties.get("renewal_date_is_sample") == "Yes",
        "last_contacted_on": (properties.get("notes_last_contacted") or "")[:10] or None,
    }


def upsert_company(access_token, company_properties):
    """Update the company with this customer_key, or create it if it does not exist. Returns its id."""
    company = find_company(access_token, company_properties["customer_key"])
    if company:
        update_company_properties(access_token, company["id"], company_properties)
        return company["id"]
    created_company = call_hubspot("POST", "/crm/v3/objects/companies", access_token,
                                   {"properties": company_properties})
    return created_company["id"]


def update_company_properties(access_token, company_id, properties):
    """Change some properties on an existing company record."""
    call_hubspot("PATCH", f"/crm/v3/objects/companies/{company_id}", access_token, {"properties": properties})


def date_property_value(date_text):
    """HubSpot date properties want midnight UTC of the day, as milliseconds since 1970 (in text form)."""
    day = date.fromisoformat(date_text)
    midnight_utc = datetime.combine(day, time(0, 0), tzinfo=timezone.utc)
    return str(int(midnight_utc.timestamp() * 1000))


def build_branch_properties(signal, today):
    """The two properties the HubSpot expansion workflow listens to. Uses today if the registration date is unknown."""
    registered_on = signal["signal_date"] or today.isoformat()
    return {
        BRANCH_DATE_PROPERTY: date_property_value(registered_on),
        LATEST_SIGNAL_PROPERTY: messages.latest_signal_text({**signal, "signal_date": registered_on}),
    }


def check_branch_properties_are_ready(access_token):
    """Stop with a clear message if the token or the HubSpot properties cannot support the branch update."""
    granted_scopes = token_scopes(access_token)
    missing_scopes = [scope for scope in REQUIRED_SCOPES if scope not in granted_scopes]
    if missing_scopes:
        raise SystemExit(f"The HubSpot token is missing the scope: {', '.join(missing_scopes)}. "
                         "Add it to the private app (Settings > Integrations > Private Apps) and try again.")
    property_types = {
        hubspot_property["name"]: hubspot_property["type"]
        for hubspot_property in call_hubspot("GET", "/crm/v3/properties/companies", access_token)["results"]
    }
    for property_name, expected_type in EXPECTED_BRANCH_PROPERTY_TYPES.items():
        if property_name not in property_types:
            raise SystemExit(f"The HubSpot company property '{property_name}' does not exist.")
        if property_types[property_name] != expected_type:
            raise SystemExit(f"The HubSpot company property '{property_name}' is type "
                             f"'{property_types[property_name]}' but must be '{expected_type}'.")


def token_scopes(access_token):
    """The permission scopes granted to this private app token."""
    token_details = call_hubspot("POST", "/oauth/v2/private-apps/get/access-token-info", access_token,
                                 {"tokenKey": access_token})
    return token_details.get("scopes", [])


def build_health_properties(account):
    """The property values we write for one account. An empty string clears a field."""
    health, notes = account["health"], account["notes"]
    top_risk = health["risk_reasons"][0] if health["risk_reasons"] else None
    top_expansion = health["expansion_reasons"][0] if health["expansion_reasons"] else None
    brief = notes["brief"] if notes else "No warning signs or growth signals found."
    return {
        "name": account["company_name"],
        "customer_key": account["customer_key"],
        "cqc_provider_ids": ";".join(account["provider_ids"]),
        "health_score": str(health["health_score"]),
        "health_band": health["band"],
        "health_needs_attention": "Yes" if health["needs_attention"] else "No",
        "health_brief": messages.label_if_sample(brief, account),
        "top_risk_reason": messages.reason_text(top_risk) if top_risk else "",
        "top_expansion_reason": messages.reason_text(top_expansion) if top_expansion else "",
        "suggested_next_step": messages.next_step_text(account),
        "health_last_scored": account["scored_on"],
    }


def get_company_owner_id(access_token, company_id):
    """The HubSpot user who owns the company, or None."""
    company = call_hubspot("GET", f"/crm/v3/objects/companies/{company_id}?properties=hubspot_owner_id", access_token)
    return company["properties"].get("hubspot_owner_id") or None


def find_open_task_ids(access_token, task_ids):
    """Which of these tasks still exist and are not completed."""
    if not task_ids:
        return set()
    request_body = {"properties": ["hs_task_status"], "inputs": [{"id": task_id} for task_id in sorted(task_ids)]}
    # HubSpot reads at most 100 records per call
    open_ids = set()
    for start in range(0, len(request_body["inputs"]), 100):
        batch = {**request_body, "inputs": request_body["inputs"][start:start + 100]}
        results = call_hubspot("POST", "/crm/v3/objects/tasks/batch/read", access_token, batch)["results"]
        open_ids |= {task["id"] for task in results if task["properties"].get("hs_task_status") != "COMPLETED"}
    return open_ids


def create_task(access_token, company_id, subject, body, today, owner_id=None):
    """Create a task linked to the company, due in two working days. Returns the task id."""
    task = {
        "properties": {
            "hs_task_subject": subject,
            "hs_task_body": body,
            "hs_task_status": "NOT_STARTED",
            "hs_task_priority": "HIGH",
            "hs_task_type": "TODO",
            "hs_timestamp": due_timestamp_milliseconds(today),
        },
        "associations": [{
            "to": {"id": company_id},
            "types": [{
                "associationCategory": "HUBSPOT_DEFINED",
                "associationTypeId": TASK_TO_COMPANY_ASSOCIATION_TYPE_ID,
            }],
        }],
    }
    if owner_id:
        task["properties"]["hubspot_owner_id"] = owner_id
    return call_hubspot("POST", "/crm/v3/objects/tasks", access_token, task)["id"]


def list_records(access_token, object_type, property_names, with_companies=False):
    """Every record of one type (e.g. "tasks" or "deals"), following the pages."""
    query = f"limit=100&properties={','.join(property_names)}"
    if with_companies:
        query += "&associations=companies"
    records, after = [], None
    while True:
        path = f"/crm/v3/objects/{object_type}?{query}" + (f"&after={after}" if after else "")
        page = call_hubspot("GET", path, access_token)
        records += page["results"]
        after = ((page.get("paging") or {}).get("next") or {}).get("after")
        if not after:
            return records


def delete_record(access_token, object_type, record_id):
    """Move one record to HubSpot's recycle bin."""
    call_hubspot("DELETE", f"/crm/v3/objects/{object_type}/{record_id}", access_token)


def find_deal_pipeline_id(access_token, pipeline_name):
    pipelines = call_hubspot("GET", "/crm/v3/pipelines/deals", access_token)["results"]
    return next((pipeline["id"] for pipeline in pipelines if pipeline["label"] == pipeline_name), None)


def add_working_days(start_date, working_days):
    """Count forward, skipping Saturdays and Sundays (bank holidays are not skipped)."""
    current_date = start_date
    days_added = 0
    while days_added < working_days:
        current_date += timedelta(days=1)
        if current_date.weekday() < 5:  # Monday=0 ... Friday=4
            days_added += 1
    return current_date


def due_timestamp_milliseconds(today):
    """HubSpot wants the due date as milliseconds since 1970; we use 9am UTC on the due day."""
    due_date = add_working_days(today, WORKING_DAYS_UNTIL_DUE)
    due_moment = datetime.combine(due_date, time(9, 0), tzinfo=timezone.utc)
    return str(int(due_moment.timestamp() * 1000))
