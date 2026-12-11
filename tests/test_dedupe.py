"""One task per account: never twice a week, never twice for the same evidence."""

import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

from alerts import config, publish, signal_store
from alerts.scoring import score_account
from alerts.signals import build_signal
from tests.helpers import TODAY

NEXT_WEEK = TODAY + timedelta(days=7)


def account_with(*signal_types, signal_date="2026-12-01"):
    signals = [build_signal(signal_type, signal_date, f"Test {signal_type}", "1-500",
                            location_id="1-500", town="York", location_name="Fake Care")
               for signal_type in signal_types]
    health = score_account(signals, TODAY)
    task = {"subject": "[Account Health] Fake Care", "body": "Body"} if health["task_is_due"] else None
    return {"account_id": "1-1", "company_name": "Fake Care Secret Name", "health": health, "task": task,
            "company_properties": {}}


class DedupeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.database_path = Path(folder.name) / "signals.db"

    def reasons(self, account, today=TODAY, open_task_ids=()):
        return signal_store.reasons_needing_a_task(
            account, signal_store.load_task_records(self.database_path),
            signal_store.load_sent_records(self.database_path), set(open_task_ids), today)

    def test_first_time_gets_a_task(self):
        self.assertTrue(self.reasons(account_with(config.USAGE_DROPPED)))

    def test_quiet_account_gets_none(self):
        self.assertEqual(self.reasons(account_with(config.BRANCH_CLOSED)), [])

    def test_only_one_task_a_week_even_with_new_evidence(self):
        signal_store.record_health_task(self.database_path, account_with(config.USAGE_DROPPED), "task-1", TODAY)
        self.assertEqual(self.reasons(account_with(config.NEW_BRANCH)), [])

    def test_same_evidence_never_gets_a_second_task(self):
        account = account_with(config.USAGE_DROPPED)
        signal_store.record_health_task(self.database_path, account, "task-1", TODAY)
        self.assertEqual(self.reasons(account, NEXT_WEEK), [])

    def test_open_task_does_not_block_a_different_top_reason(self):
        signal_store.record_health_task(self.database_path, account_with(config.NEW_BRANCH), "task-1", TODAY)
        self.assertTrue(self.reasons(account_with(config.USAGE_DROPPED), NEXT_WEEK, open_task_ids=["task-1"]))

    def test_open_task_with_the_same_top_reason_blocks_a_new_one(self):
        signal_store.record_health_task(self.database_path, account_with(config.USAGE_DROPPED), "task-1", TODAY)
        newer = account_with(config.USAGE_DROPPED, signal_date="2026-12-08")
        self.assertEqual(self.reasons(newer, NEXT_WEEK, open_task_ids=["task-1"]), [])
        # Once that task is completed, new evidence can raise another
        self.assertTrue(self.reasons(newer, NEXT_WEEK))

    def test_database_holds_no_names(self):
        signal_store.record_health_task(self.database_path, account_with(config.USAGE_DROPPED), "task-1", TODAY)
        signal_store.record_branch_updated(self.database_path, account_with(config.NEW_BRANCH)
                                           ["health"]["expansion_reasons"][0])
        self.assertNotIn(b"Fake Care", self.database_path.read_bytes())


class PublishTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.database_path = Path(folder.name) / "signals.db"
        # Stand-in for HubSpot, so no real calls are made
        patcher = mock.patch.object(publish, "hubspot")
        self.hubspot = patcher.start()
        self.addCleanup(patcher.stop)
        self.hubspot.upsert_company.return_value = "company-1"
        self.hubspot.create_task.return_value = "task-1"
        self.hubspot.find_open_task_ids.return_value = set()
        self.hubspot.get_company_owner_id.return_value = "owner-1"

    def test_running_twice_creates_one_task_and_one_branch_update(self):
        account = account_with(config.NEW_BRANCH)
        first = publish.publish_account(account, "token", self.database_path, TODAY)
        second = publish.publish_account(account, "token", self.database_path, TODAY)
        self.assertEqual((first["task_id"], first["branch_updated"]), ("task-1", True))
        self.assertEqual((second["task_id"], second["branch_updated"]), (None, False))
        self.assertEqual(self.hubspot.create_task.call_count, 1)

    def test_task_goes_to_the_company_owner(self):
        publish.publish_account(account_with(config.USAGE_DROPPED), "token", self.database_path, TODAY)
        self.assertEqual(self.hubspot.create_task.call_args.args[-1], "owner-1")

    def test_checking_for_a_task_writes_nothing(self):
        publish.new_task_reasons(account_with(config.USAGE_DROPPED), "token", self.database_path, TODAY)
        self.assertFalse(self.database_path.exists())
        self.hubspot.create_task.assert_not_called()
        self.hubspot.upsert_company.assert_not_called()


if __name__ == "__main__":
    unittest.main()
