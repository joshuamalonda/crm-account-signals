"""Each signal: one case where it fires, and the cases where it must not."""

import json
import unittest

from alerts import config, signals
from alerts.companies_house import extract_company_facts
from alerts.dates import days_between
from alerts.usage import get_usage_by_customer
from tests.helpers import FIXTURES_FOLDER, TODAY, load_fixture

LOCATIONS = load_fixture("locations.json")


def signal_types_for(*fixture_names):
    """The signal types from the last year when a customer owns exactly these fixture locations.

    Older events (like a branch registered in 2015) are signals too, but scoring ignores them.
    """
    found = signals.find_location_signals([LOCATIONS[name] for name in fixture_names])
    return sorted(signal["signal_type"] for signal in found
                  if days_between(signal["signal_date"], TODAY) <= config.IGNORE_OVER_DAYS)


class LocationSignalTests(unittest.TestCase):
    def test_rating_drop_in_old_format(self):
        self.assertIn(config.RATING_DROPPED, signal_types_for("rating_drop_old_format"))

    def test_rating_drop_in_new_format_with_different_capitals(self):
        signal = signals.rating_dropped(LOCATIONS["rating_drop_new_format"])
        # Dated by the day it was published, not the day of the assessment
        self.assertEqual(signal["signal_date"], "2026-10-20")

    def test_a_second_poor_rating_keeps_the_drop_live(self):
        location = dict(LOCATIONS["rating_drop_old_format"])
        location["assessment"] = [{"assessmentPlanPublishedDateTime": "2026-12-01 09:00:00",
                                   "ratings": {"asgRatings": [{"rating": "Inadequate"}]}}]
        self.assertIn("rated Inadequate", signals.rating_dropped(location)["reason"])

    def test_the_drop_is_dated_when_it_got_worse_not_when_it_was_rechecked(self):
        location = dict(LOCATIONS["rating_drop_old_format"])
        location["assessment"] = [{"assessmentPlanPublishedDateTime": "2026-12-01 09:00:00",
                                   "ratings": {"asgRatings": [{"rating": "Requires Improvement"}]}}]
        self.assertEqual(signals.rating_dropped(location)["signal_date"], "2026-11-01")

    def test_a_newer_good_rating_ends_the_drop(self):
        location = dict(LOCATIONS["rating_drop_old_format"])
        location["assessment"] = [{"assessmentPlanPublishedDateTime": "2026-12-01 09:00:00",
                                   "ratings": {"asgRatings": [{"rating": "Good"}]}}]
        self.assertIsNone(signals.rating_dropped(location))

    def test_outstanding_to_good_is_not_a_drop_worth_flagging(self):
        self.assertIsNone(signals.rating_dropped(LOCATIONS["outstanding_to_good"]))

    def test_rating_improved_ignores_capitals(self):
        self.assertEqual(signal_types_for("rating_improved"), [config.RATING_IMPROVED])

    def test_manager_left(self):
        self.assertEqual(signal_types_for("manager_left"), [config.MANAGER_LEFT])

    def test_vacancy_on_a_new_branch_is_ignored(self):
        # Exactly 90 days after registration is still "hiring"
        self.assertIsNone(signals.manager_left(LOCATIONS["new_branch_still_hiring"]))

    def test_dormant_branch(self):
        self.assertEqual(signal_types_for("dormant"), [config.BRANCH_DORMANT])

    def test_dormancy_that_ended_is_ignored(self):
        self.assertEqual(signal_types_for("dormancy_ended"), [])

    def test_closed_branch(self):
        self.assertEqual(signal_types_for("closed"), [config.BRANCH_CLOSED])

    def test_a_move_is_neither_a_closure_nor_a_new_branch(self):
        self.assertEqual(signal_types_for("moved", "moved_in"), [])

    def test_new_branch(self):
        self.assertEqual(signal_types_for("new_branch"), [config.NEW_BRANCH])

    def test_takeover_is_an_acquisition_not_a_new_branch(self):
        self.assertEqual(signal_types_for("taken_over"), [config.ACQUISITION])

    def test_takeover_from_the_customers_own_company_is_not_an_acquisition(self):
        own_old_location = {"locationId": "1-999", "registrationStatus": "Deregistered"}
        found = signals.find_location_signals([LOCATIONS["taken_over"], own_old_location])
        # Neither an acquisition nor a new branch
        self.assertEqual(found, [])


class CompaniesHouseSignalTests(unittest.TestCase):
    def setUp(self):
        raw = load_fixture("companies_house.json")
        self.facts = extract_company_facts("01234567", raw["profile"], raw["owners"], raw["officers"],
                                           raw["insolvency"])

    def test_only_the_new_current_owner_counts(self):
        self.assertEqual(self.facts["new_owner_dates"], ["2026-10-01"])

    def test_director_changes_include_joiners_and_leavers_only(self):
        self.assertEqual(self.facts["director_change_dates"], ["2026-10-02", "2026-10-03"])

    def test_overdue_accounts_and_insolvency(self):
        found = signals.find_company_signals(self.facts)
        money_dates = [signal["signal_date"] for signal in found
                       if signal["signal_type"] == config.ACCOUNTS_OR_INSOLVENCY]
        self.assertEqual(money_dates, ["2026-09-30", "2026-11-15"])

    def test_up_to_date_company_has_no_signals(self):
        facts = extract_company_facts("01234567", {"accounts": {"overdue": False}}, [], [], {})
        self.assertEqual(signals.find_company_signals(facts), [])

    def test_no_personal_names_are_kept(self):
        everything = json.dumps([self.facts, signals.find_company_signals(self.facts)])
        self.assertNotIn("Fakename", everything)


class UsageSignalTests(unittest.TestCase):
    def setUp(self):
        self.usage = get_usage_by_customer(FIXTURES_FOLDER / "usage.csv")

    def types_for(self, customer_key):
        found = signals.find_usage_signals(customer_key, self.usage[customer_key])
        return [signal["signal_type"] for signal in found]

    def test_thirty_percent_fall_is_a_drop(self):
        self.assertEqual(self.types_for("dropping"), [config.USAGE_DROPPED])

    def test_smaller_fall_and_lower_use_are_ignored(self):
        self.assertEqual(self.types_for("steady"), [])

    def test_near_plan_limit(self):
        self.assertEqual(self.types_for("nearly-full"), [config.NEAR_PLAN_LIMIT])

    def test_sample_data_is_always_labelled(self):
        for customer_key in ["dropping", "nearly-full"]:
            for signal in signals.find_usage_signals(customer_key, self.usage[customer_key]):
                self.assertIn("(sample data)", signal["reason"])
                self.assertTrue(signal["is_sample"])


class ContactSignalTests(unittest.TestCase):
    def test_sixty_days_without_contact(self):
        signal = signals.no_recent_contact("a-customer", "2026-10-12", TODAY)
        self.assertEqual(signal["signal_type"], config.NO_RECENT_CONTACT)

    def test_fifty_nine_days_is_fine(self):
        self.assertIsNone(signals.no_recent_contact("a-customer", "2026-10-13", TODAY))

    def test_unknown_last_contact_is_not_a_signal(self):
        self.assertIsNone(signals.no_recent_contact("a-customer", None, TODAY))


if __name__ == "__main__":
    unittest.main()
