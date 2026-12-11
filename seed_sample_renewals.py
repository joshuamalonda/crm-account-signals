"""Fill the HubSpot TEST portal with SAMPLE renewal dates, so the renewal rule can be shown.

    python seed_sample_renewals.py --dry-run    show the dates it would set
    python seed_sample_renewals.py              set them

Only companies with no renewal date are filled, and each is marked renewal_date_is_sample = Yes.
"""

import argparse
from datetime import date, timedelta

from alerts import hubspot
from alerts.settings import load_customers, load_secrets

# Made-up spread of renewal dates, in days from today. Repeats if there are more customers
SAMPLE_DAYS_UNTIL_RENEWAL = [45, 200, 75, 310, 150, 30, 240, 120]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="show the dates and write nothing")
    is_dry_run = parser.parse_args().dry_run
    access_token = load_secrets(["HUBSPOT_ACCESS_TOKEN"])["HUBSPOT_ACCESS_TOKEN"]
    if not is_dry_run:
        hubspot.create_missing_company_properties(access_token)

    filled = 0
    for position, customer in enumerate(load_customers()):
        company = hubspot.find_company(access_token, customer["customer_key"], ["renewal_date"])
        if not company:
            print(f"{customer['company_name']}: not in HubSpot yet, skipped")
            continue
        if company["properties"].get("renewal_date"):
            print(f"{customer['company_name']}: already has a renewal date, left alone")
            continue
        days = SAMPLE_DAYS_UNTIL_RENEWAL[position % len(SAMPLE_DAYS_UNTIL_RENEWAL)]
        renewal_date = (date.today() + timedelta(days=days)).isoformat()
        if not is_dry_run:
            hubspot.update_company_properties(
                access_token, company["id"], {"renewal_date": renewal_date, "renewal_date_is_sample": "Yes"})
        print(f"{customer['company_name']}: {renewal_date} (sample data)")
        filled += 1
    print(f"\n{filled} sample renewal dates {'would be ' if is_dry_run else ''}set.")


if __name__ == "__main__":
    main()
