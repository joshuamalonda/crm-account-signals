"""The reset must only ever remove what the engine and its workflow created."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import reset_demo
from alerts import config


def deal(deal_id, pipeline="expansion", source="AUTOMATION_PLATFORM",
         workflow=config.EXPANSION_WORKFLOW_NAME, company_id="customer-1"):
    return {"id": deal_id,
            "properties": {"dealname": deal_id, "pipeline": pipeline, "hs_object_source": source,
                           "hs_object_source_detail_1": workflow},
            "associations": {"companies": {"results": [{"id": company_id}]}}}


def task(task_id, subject):
    return {"id": task_id, "properties": {"hs_task_subject": subject}}


class ResetTests(unittest.TestCase):
    def setUp(self):
        # Stand-in for HubSpot, so no real calls are made
        patcher = mock.patch.object(reset_demo, "hubspot")
        self.hubspot = patcher.start()
        self.addCleanup(patcher.stop)
        self.hubspot.find_deal_pipeline_id.return_value = "expansion"

    def test_only_the_workflows_deals_are_chosen(self):
        self.hubspot.list_records.return_value = [
            deal("from-workflow"),
            deal("made-by-hand", source="CRM_UI", workflow=None),
            deal("from-another-workflow", workflow="Something else"),
            deal("other-pipeline", pipeline="default"),
            deal("not-a-customer", company_id="stranger"),
        ]
        found = reset_demo.find_workflow_deals("token", {"customer-1"})
        self.assertEqual([item["id"] for item in found], ["from-workflow"])

    def test_only_tagged_tasks_are_chosen(self):
        self.hubspot.list_records.return_value = [
            task("ours", "[Account Health] New owner recorded"),
            task("hand-made", "Call them about [Account Health]"),
            task("old-script", "Talk expansion with Fake Care"),
        ]
        self.assertEqual([item["id"] for item in reset_demo.find_health_tasks("token")], ["ours"])

    def test_renewal_dates_are_never_cleared(self):
        self.assertFalse([name for name in reset_demo.ENGINE_PROPERTIES if "renewal" in name])

    def test_nothing_is_removed_without_typing_yes(self):
        found = {"tasks": [task("ours", "[Account Health] x")], "deals": [], "companies": []}
        with mock.patch.object(reset_demo, "find_everything", return_value=found), \
                mock.patch.object(reset_demo, "load_secrets", return_value={"HUBSPOT_ACCESS_TOKEN": "t"}), \
                mock.patch.object(reset_demo, "load_customers", return_value=[]), \
                mock.patch.object(reset_demo, "remove_everything") as remove, \
                mock.patch("sys.argv", ["reset_demo.py"]), mock.patch("builtins.print"):
            for answer in ["", "y", "no"]:
                with mock.patch("builtins.input", return_value=answer):
                    reset_demo.main()
        remove.assert_not_called()

    def test_removing_deletes_only_what_was_found(self):
        found = {"tasks": [task("task-1", "[Account Health] x")], "deals": [deal("deal-1")],
                 "companies": [{"id": "customer-1"}]}
        with tempfile.TemporaryDirectory() as folder, mock.patch("builtins.print"):
            reset_demo.remove_everything("token", found, Path(folder) / "signals.db")
        deleted = [call.args[1:] for call in self.hubspot.delete_record.call_args_list]
        self.assertEqual(deleted, [("tasks", "task-1"), ("deals", "deal-1")])
        self.assertEqual(self.hubspot.update_company_properties.call_count, 1)


if __name__ == "__main__":
    unittest.main()
