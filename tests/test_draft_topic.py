"""The draft message is about the same signal the task title leads with."""

import unittest

from alerts import config
from alerts.accounts import build_evidence
from alerts.scoring import score_account
from alerts.signals import build_signal
from tests.helpers import TODAY


class DraftTopicTests(unittest.TestCase):
    def test_newest_signal_is_the_topic_even_when_another_is_stronger(self):
        stronger = build_signal(config.NEW_OWNER, "2026-10-01", "New owner.", "1")
        newest = build_signal(config.MANAGER_LEFT, "2026-11-10", "No manager.", "1-1")
        account = {"company_name": "Fake Care", "weak_area": None, "renewal_is_sample": False,
                   "health": score_account([stronger, newest], TODAY)}
        evidence, _ = build_evidence(account)
        topics = [item["text"] for item in evidence if item.get("draft_topic")]
        self.assertEqual(topics, ["No manager."])


if __name__ == "__main__":
    unittest.main()
