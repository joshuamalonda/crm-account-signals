"""The checks around the AI: schema, citations, quotes, hidden names and the invented-fact detector."""

import unittest

from alerts.account_writer import check_answer, hide_names, restore_names, template_notes
from alerts.openai_client import matches_schema
from alerts.report_analysis import ANALYSIS_SCHEMA, keep_verified_quotes
from evals.fact_check import find_unsupported_facts

EVIDENCE = "Fake Care North (Leeds) was rated Requires Improvement on 1 Nov 2026, down from Good."
PLACEHOLDERS = {"[company]": "Fake Care", "[branch 1]": "Fake Care North (Leeds)"}


def answer(signal_ids, action="Call them about the rating."):
    return {"brief_sentences": [{"signal_ids": signal_ids}],
            "next_step": {"signal_ids": signal_ids, "action": action}}


class GuardrailTests(unittest.TestCase):
    def test_claims_must_cite_real_evidence(self):
        check_answer(answer(["S1"]), {"S1"})
        for bad_ids in [[], ["S9"]]:
            with self.assertRaises(ValueError):
                check_answer(answer(bad_ids), {"S1"})

    def test_internal_ids_must_not_appear_in_the_text(self):
        with self.assertRaises(ValueError):
            check_answer(answer(["S1"], "Call them about S1."), {"S1"})

    def test_a_script_is_not_accepted_as_a_next_step(self):
        with self.assertRaises(ValueError):
            check_answer(answer(["S1"], "Hi there, just checking in!"), {"S1"})

    def test_answer_must_match_the_schema(self):
        good = {"weak_areas": [{"area": "medication", "quote_from_report": "x"}]}
        self.assertTrue(matches_schema(good, ANALYSIS_SCHEMA))
        self.assertFalse(matches_schema({"weak_areas": [{"area": "parking", "quote_from_report": "x"}]},
                                        ANALYSIS_SCHEMA))
        self.assertFalse(matches_schema({}, ANALYSIS_SCHEMA))

    def test_invented_quotes_are_dropped(self):
        areas = [{"area": "medication", "quote_from_report": "Records were missing."},
                 {"area": "governance", "quote_from_report": "This was never written."}]
        self.assertEqual(keep_verified_quotes(areas, "Sadly, Records\nwere missing."), areas[:1])

    def test_names_are_hidden_from_the_ai_and_restored_after(self):
        hidden = hide_names(EVIDENCE, PLACEHOLDERS)
        self.assertNotIn("Fake Care", hidden)
        self.assertEqual(restore_names(hidden, PLACEHOLDERS), EVIDENCE)

    def test_template_is_used_words_only_from_the_evidence(self):
        notes = template_notes([{"id": "S1", "text": EVIDENCE}], support_only=False)
        self.assertEqual(notes["brief"], EVIDENCE)
        self.assertTrue(notes["from_template"])


class FactCheckTests(unittest.TestCase):
    def test_faithful_writing_passes(self):
        self.assertEqual(find_unsupported_facts("The rating fell to Requires Improvement in Nov 2026.", EVIDENCE), [])

    def test_a_number_written_as_a_word_is_the_same_fact(self):
        self.assertEqual(find_unsupported_facts("There are nine.", "There are 9."), [])
        self.assertTrue(find_unsupported_facts("There are six.", "There are 9."))

    def test_invented_facts_are_flagged(self):
        for invented in ["They have 40 staff.", "This happened in March.", "Speak to Sarah about it, not Priya.",
                         "The branch closed."]:
            self.assertTrue(find_unsupported_facts(invented, EVIDENCE), invented)


if __name__ == "__main__":
    unittest.main()
