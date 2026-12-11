"""Task titles lead with the newest dated signal, then the band and main reason."""

import re
import unittest

from alerts import config, messages
from alerts.scoring import score_account
from alerts.signals import build_signal
from tests.helpers import TODAY


def account_with(*signals):
    health = score_account(list(signals), TODAY)
    return {"company_name": "Fake Care", "health": health, "scored_on": TODAY.isoformat(),
            "uses_sample_data": False, "renewal_is_sample": False, "weak_area": None,
            "notes": {"brief": "Test."}}


def signal(signal_type, signal_date, summary):
    return build_signal(signal_type, signal_date, f"{summary}.", "1-1", summary=summary)


OLD_DROP = signal(config.RATING_DROPPED, "2023-03-04", "Leeds rated Requires Improvement")
OLD_VACANCY = signal(config.MANAGER_LEFT, "2026-07-09", "London registered manager left")
NEW_BRANCH = signal(config.NEW_BRANCH, "2026-10-12", "New Exampleton branch registered")


class HeadlineTests(unittest.TestCase):
    def test_newest_signal_then_band_and_main_reason(self):
        task = messages.build_task(account_with(OLD_DROP, OLD_VACANCY, NEW_BRANCH))
        headline = "New Exampleton branch registered 12 Oct | At risk: Leeds rated Requires Improvement"
        self.assertEqual(task["subject"], f"[Account Health] {headline} | Fake Care")
        self.assertTrue(task["body"].startswith(f"<b>{headline}</b>"))

    def test_each_reason_shown_says_why_it_matters(self):
        body = messages.build_task(account_with(OLD_DROP, OLD_VACANCY, NEW_BRANCH))["body"]
        self.assertEqual(body.count("Why it matters:"), 2)
        for signal_type in [config.RATING_DROPPED, config.NEW_BRANCH]:
            self.assertIn(f"Why it matters: {messages.WHY_IT_MATTERS[signal_type]}", body)
        self.assertNotIn("next step", body.lower())

    def test_every_signal_has_a_fact_and_never_an_instruction(self):
        every_signal = set(config.RISK_WEIGHTS) | set(config.EXPANSION_WEIGHTS)
        self.assertEqual(set(messages.WHY_IT_MATTERS), every_signal)
        for text in messages.WHY_IT_MATTERS.values():
            self.assertIsNone(re.search(r"\b(call|email|book|you should)\b", text, re.IGNORECASE), text)

    def test_main_reason_is_not_repeated_when_it_is_the_newest(self):
        owner = signal(config.NEW_OWNER, "2026-10-29", "New owner recorded")
        self.assertEqual(messages.headline(account_with(owner)), "New owner recorded 29 Oct | At risk")

    def test_older_years_are_shown(self):
        vacancy = signal(config.MANAGER_LEFT, "2025-12-31", "York registered manager left")
        self.assertEqual(messages.headline(account_with(vacancy)),
                         "York registered manager left 31 Dec 2025 | May need support")


if __name__ == "__main__":
    unittest.main()
