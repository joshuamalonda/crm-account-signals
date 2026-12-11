"""Weights, recency, combinations, renewal and health bands."""

import unittest
from datetime import timedelta

from alerts import config
from alerts.scoring import score_account
from alerts.signals import build_signal
from tests.helpers import TODAY


def signal(signal_type, days_old=10, source_id="1-1"):
    signal_date = (TODAY - timedelta(days=days_old)).isoformat()
    return build_signal(signal_type, signal_date, f"Test {signal_type}", source_id)


def days_from_today(days):
    return (TODAY + timedelta(days=days)).isoformat()


class RecencyTests(unittest.TestCase):
    def risk_of_closure(self, days_old):
        return score_account([signal(config.BRANCH_CLOSED, days_old)], TODAY)["risk_score"]

    def test_full_weight_under_90_days(self):
        self.assertEqual(self.risk_of_closure(89), 20)

    def test_half_weight_from_90_to_365_days(self):
        self.assertEqual(self.risk_of_closure(90), 10)
        self.assertEqual(self.risk_of_closure(365), 10)

    def test_ignored_after_a_year(self):
        self.assertEqual(self.risk_of_closure(366), 0)

    def test_a_current_poor_rating_never_ages(self):
        self.assertEqual(score_account([signal(config.RATING_DROPPED, 2000)], TODAY)["risk_score"], 30)

    def test_rating_improvements_age_like_other_events(self):
        scores = [score_account([signal(config.RATING_IMPROVED, days_old)], TODAY)["expansion_score"]
                  for days_old in [89, 90, 366]]
        self.assertEqual(scores, [10, 5, 0])

    def test_quiet_contact_never_ages_out(self):
        health = score_account([signal(config.NO_RECENT_CONTACT, 500)], TODAY)
        self.assertEqual(health["risk_score"], 10)


class CountingTests(unittest.TestCase):
    def test_same_signal_on_three_branches_counts_once(self):
        new_branches = [signal(config.NEW_BRANCH, source_id=f"1-{number}") for number in range(3)]
        health = score_account(new_branches, TODAY)
        self.assertEqual(health["expansion_score"], 30)
        self.assertEqual(health["expansion_reasons"][0]["case_count"], 3)

    def test_reasons_are_strongest_first(self):
        health = score_account([signal(config.BRANCH_CLOSED), signal(config.NEW_OWNER)], TODAY)
        self.assertEqual([reason["signal_type"] for reason in health["risk_reasons"]],
                         [config.NEW_OWNER, config.BRANCH_CLOSED])

    def test_risk_and_expansion_are_scored_separately(self):
        health = score_account([signal(config.NEW_OWNER), signal(config.NEW_BRANCH)], TODAY)
        self.assertEqual((health["risk_score"], health["expansion_score"]), (40, 30))


class CombinationTests(unittest.TestCase):
    def test_manager_left_with_each_partner_adds_20(self):
        for partner in [config.RATING_DROPPED, config.NEW_OWNER, config.USAGE_DROPPED]:
            health = score_account([signal(config.MANAGER_LEFT), signal(partner)], TODAY)
            self.assertEqual(health["risk_score"], 10 + config.RISK_WEIGHTS[partner] + 20, partner)

    def test_bonus_is_added_only_once(self):
        health = score_account(
            [signal(config.MANAGER_LEFT), signal(config.RATING_DROPPED), signal(config.NEW_OWNER)], TODAY)
        self.assertEqual(health["combination_bonus"], 20)

    def test_no_bonus_with_an_unrelated_signal(self):
        health = score_account([signal(config.MANAGER_LEFT), signal(config.BRANCH_CLOSED)], TODAY)
        self.assertEqual(health["combination_bonus"], 0)

    def test_director_change_alone_counts_nothing(self):
        self.assertEqual(score_account([signal(config.DIRECTOR_CHANGE)], TODAY)["risk_score"], 0)

    def test_director_change_counts_next_to_another_risk(self):
        health = score_account([signal(config.DIRECTOR_CHANGE), signal(config.NEW_OWNER)], TODAY)
        self.assertEqual(health["risk_score"], 45)

    def test_quiet_contact_does_not_unlock_a_director_change(self):
        health = score_account([signal(config.DIRECTOR_CHANGE), signal(config.NO_RECENT_CONTACT)], TODAY)
        self.assertEqual(health["risk_score"], 10)


class RenewalTests(unittest.TestCase):
    def test_renewal_within_90_days_doubles_risk(self):
        health = score_account([signal(config.RATING_DROPPED)], TODAY, days_from_today(90))
        self.assertEqual((health["risk_score"], health["days_to_renewal"]), (60, 90))

    def test_later_or_past_renewal_changes_nothing(self):
        for renewal_date in [days_from_today(91), days_from_today(-1), None]:
            health = score_account([signal(config.RATING_DROPPED)], TODAY, renewal_date)
            self.assertEqual(health["risk_score"], 30, renewal_date)

    def test_renewal_alone_creates_no_risk(self):
        health = score_account([], TODAY, days_from_today(10))
        self.assertEqual(health["risk_score"], 0)
        self.assertFalse(health["renewal_doubled_risk"])


class BandTests(unittest.TestCase):
    def band_for(self, *signal_types):
        return score_account([signal(signal_type) for signal_type in signal_types], TODAY)["band"]

    def test_healthy_below_20(self):
        self.assertEqual(self.band_for(config.MANAGER_LEFT), "Healthy")

    def test_watch_from_20_to_39(self):
        self.assertEqual(self.band_for(config.BRANCH_CLOSED), "Watch")
        self.assertEqual(self.band_for(config.RATING_DROPPED), "Watch")

    def test_at_risk_from_40(self):
        self.assertEqual(self.band_for(config.USAGE_DROPPED), "At risk")

    def test_expansion_opportunity_from_30(self):
        self.assertEqual(self.band_for(config.NEW_BRANCH), "Expansion opportunity")
        self.assertEqual(self.band_for(config.RATING_IMPROVED), "Healthy")

    def test_at_risk_wins_over_expansion(self):
        self.assertEqual(self.band_for(config.USAGE_DROPPED, config.NEW_BRANCH), "At risk")


class AttentionTests(unittest.TestCase):
    def test_vacancy_alone_gets_attention_but_stays_healthy(self):
        health = score_account([signal(config.MANAGER_LEFT)], TODAY)
        self.assertTrue(health["vacancy_only"])
        self.assertTrue(health["needs_attention"])
        self.assertEqual(health["band"], "Healthy")

    def test_watch_accounts_get_no_task(self):
        self.assertFalse(score_account([signal(config.BRANCH_CLOSED)], TODAY)["needs_attention"])


class TaskIsDueTests(unittest.TestCase):
    OLD_ISSUES = [config.RATING_DROPPED, config.NEW_OWNER]

    def old_account(self, renewal_date=None, extra_signals=()):
        old_signals = [signal(signal_type, 200) for signal_type in self.OLD_ISSUES]
        return score_account(old_signals + list(extra_signals), TODAY, renewal_date)

    def test_only_old_issues_means_a_score_but_no_task(self):
        health = self.old_account()
        self.assertEqual(health["band"], "At risk")
        self.assertFalse(health["task_is_due"])

    def test_a_signal_under_90_days_old_makes_a_task_due(self):
        self.assertTrue(self.old_account(extra_signals=[signal(config.BRANCH_CLOSED, 89)])["task_is_due"])
        self.assertFalse(self.old_account(extra_signals=[signal(config.BRANCH_CLOSED, 90)])["task_is_due"])

    def test_a_renewal_within_90_days_makes_a_task_due(self):
        self.assertTrue(self.old_account(days_from_today(90))["task_is_due"])
        self.assertFalse(self.old_account(days_from_today(91))["task_is_due"])

    def test_a_recent_new_owner_alone_makes_a_task_due(self):
        health = score_account([signal(config.NEW_OWNER, 43)], TODAY)
        self.assertEqual((health["band"], health["task_is_due"]), ("At risk", True))

    def test_quiet_contact_is_not_news(self):
        health = self.old_account(extra_signals=[signal(config.NO_RECENT_CONTACT, 70)])
        self.assertFalse(health["task_is_due"])

    def test_something_new_on_a_watch_account_is_still_no_task(self):
        self.assertFalse(score_account([signal(config.BRANCH_CLOSED)], TODAY)["task_is_due"])


if __name__ == "__main__":
    unittest.main()
