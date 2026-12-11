"""The snapshot is saved only by a full live run, and the demo replays it without other services."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import run
from alerts.snapshot import load_snapshot, save_snapshot

ACCOUNT = {"company_name": "Fake Care", "task": None,
           "health": {"band": "At risk", "is_expansion_opportunity": False}}


class SnapshotTests(unittest.TestCase):
    def test_saved_accounts_come_back_unchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "snapshot.json"
            save_snapshot([ACCOUNT], True, path)
            snapshot = load_snapshot(path)
        self.assertEqual((snapshot["accounts"], snapshot["includes_sample_data"]), ([ACCOUNT], True))

    def saves_snapshot_when_run_with(self, *options):
        """Run the program with everything outside it faked, and see whether it saved a snapshot."""
        with mock.patch("sys.argv", ["run.py", *options]), mock.patch("builtins.print"), \
                mock.patch.object(run, "load_all_secrets", return_value={"HUBSPOT_ACCESS_TOKEN": "t"}), \
                mock.patch.object(run, "load_customers", return_value=[]), \
                mock.patch.object(run, "assess_all_accounts", return_value=([], [])), \
                mock.patch.object(run, "hubspot"), mock.patch.object(run, "write_to_hubspot", return_value=0), \
                mock.patch.object(run, "save_snapshot") as save:
            run.main()
        return save.called

    def test_only_a_full_live_run_saves_the_snapshot(self):
        self.assertTrue(self.saves_snapshot_when_run_with())
        self.assertFalse(self.saves_snapshot_when_run_with("--limit", "1"))
        self.assertFalse(self.saves_snapshot_when_run_with("--dry-run"))

    def test_demo_uses_the_snapshot_and_nothing_else(self):
        snapshot = {"accounts": [ACCOUNT], "includes_sample_data": False}
        forbidden = AssertionError("the demo must not call this")
        with mock.patch("sys.argv", ["run.py", "--demo"]), mock.patch("builtins.print"), \
                mock.patch.object(run, "load_secrets", return_value={"HUBSPOT_ACCESS_TOKEN": "t"}), \
                mock.patch.object(run, "load_snapshot", return_value=snapshot), \
                mock.patch.object(run, "prepare_hubspot"), \
                mock.patch.object(run.publish, "publish_account",
                                  return_value={"task_id": "1", "branch_updated": False}) as publish_account, \
                mock.patch.object(run, "gather_account_facts", side_effect=forbidden), \
                mock.patch.object(run, "assess_account", side_effect=forbidden), \
                mock.patch.object(run, "save_snapshot", side_effect=forbidden):
            run.main()
        self.assertEqual(publish_account.call_args.args[0], ACCOUNT)


if __name__ == "__main__":
    unittest.main()
