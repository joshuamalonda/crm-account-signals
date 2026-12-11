"""Anything built on made-up data is labelled, and nothing else is."""

import unittest

from alerts import config
from alerts.accounts import uses_sample_data
from alerts.scoring import score_account
from alerts.signals import build_signal
from tests.helpers import TODAY


def health_for(signal_type, renewal_date, is_sample=False):
    signal = build_signal(signal_type, "2026-12-01", "Test", "1-1", is_sample=is_sample)
    return score_account([signal], TODAY, renewal_date)


class SampleLabelTests(unittest.TestCase):
    def test_sample_usage_is_labelled(self):
        health = health_for(config.USAGE_DROPPED, None, is_sample=True)
        self.assertTrue(uses_sample_data(health, renewal_is_sample=False))

    def test_sample_renewal_that_doubles_risk_is_labelled(self):
        health = health_for(config.BRANCH_CLOSED, "2027-01-10")
        self.assertTrue(uses_sample_data(health, renewal_is_sample=True))

    def test_sample_renewal_that_changes_nothing_is_not_labelled(self):
        health = health_for(config.BRANCH_CLOSED, "2027-08-01")
        self.assertFalse(uses_sample_data(health, renewal_is_sample=True))


if __name__ == "__main__":
    unittest.main()
