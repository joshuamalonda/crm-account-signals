"""Ask OpenAI which areas a CQC inspection found weak, and match each one to a Birdie feature.

The AI only picks areas and quotes. The area-to-feature mapping is in feature_mapping.json,
so you can edit it without touching code. Every quote must appear word for word in the
report, otherwise that weak area is dropped. Answers are cached in data/ai/.
"""

import json
import re

from alerts.openai_client import ask_for_json
from alerts.settings import AI_RESULTS_FOLDER, PROJECT_FOLDER

FEATURE_MAPPING_PATH = PROJECT_FOLDER / "feature_mapping.json"
MAX_WEAK_AREAS = 3
AREAS = ["medication", "care_planning", "staffing_rostering", "governance", "other"]

# Strict structured output: every field is required and nothing else is allowed
ANALYSIS_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["weak_areas"],
    "properties": {
        "weak_areas": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["area", "quote_from_report"],
                "properties": {
                    "area": {"type": "string", "enum": AREAS},
                    "quote_from_report": {"type": "string"},
                },
            },
        },
    },
}

INSTRUCTIONS = f"""You read CQC inspection reports for UK homecare providers.
List the areas where this service was found to be weak, the most important first, at most {MAX_WEAK_AREAS}.
For each, give the area and a short quote copied word for word from the report
(one sentence or less, no "..." and no changes)."""


def find_weak_areas(cache_name, report_text, openai_api_key):
    """Return the checked weak areas in one report, calling OpenAI only if it is not cached yet."""
    cache_path = AI_RESULTS_FOLDER / f"{cache_name}.areas.json"
    if cache_path.exists():
        answer = json.loads(cache_path.read_text())
    else:
        answer = ask_for_json(INSTRUCTIONS, report_text, ANALYSIS_SCHEMA, "weak_areas", openai_api_key)
        AI_RESULTS_FOLDER.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(answer, indent=2))
    return keep_verified_quotes(answer["weak_areas"], report_text)


def keep_verified_quotes(weak_areas, report_text):
    """Drop any area whose quote is not really in the report, and keep at most MAX_WEAK_AREAS."""
    searchable_report = normalise_for_matching(report_text)
    verified = [
        weak_area for weak_area in weak_areas
        if normalise_for_matching(weak_area["quote_from_report"]) in searchable_report
    ]
    return verified[:MAX_WEAK_AREAS]


def normalise_for_matching(text):
    """Make line breaks and curly quotes match, since the report text wraps lines and the model may not.

    The words themselves must still match exactly.
    """
    straight_quotes = text.replace("‘", "'").replace("’", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", straight_quotes).strip()


def top_weak_area_with_feature(weak_areas):
    """The most important weak area plus the Birdie feature that helps, or None."""
    if not weak_areas:
        return None
    mapping = json.loads(FEATURE_MAPPING_PATH.read_text())
    top = weak_areas[0]
    return {**mapping[top["area"]], "quote": top["quote_from_report"]}
