"""Ask OpenAI why a location's rating dropped, using the CQC inspection report itself.

Each answer is cached in data/ai/ by report id, so a report is only ever paid for once.
Every reason must quote the report word for word; reasons whose quote cannot be
found in the report text are dropped.
"""

import json
import re

from alerts.http_client import send_request
from alerts.settings import AI_RESULTS_FOLDER

OPENAI_CHAT_URL = "https://api.openai.com/v1/chat/completions"
OPENAI_MODEL = "gpt-6-luna"
MAX_REASONS = 3

AREAS = ["medicines", "care_planning", "records", "staffing_rostering", "leadership", "other"]
PRODUCT_FEATURES = ["eMAR", "AI care planning", "rostering", "auditing"]

# Strict structured output: every field is required and nothing else is allowed
ANALYSIS_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["reasons", "relevant_product_features", "talking_point"],
    "properties": {
        "reasons": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["finding", "quote_from_report", "area"],
                "properties": {
                    "finding": {"type": "string"},
                    "quote_from_report": {"type": "string"},
                    "area": {"type": "string", "enum": AREAS},
                },
            },
        },
        "relevant_product_features": {"type": "array", "items": {"type": "string", "enum": PRODUCT_FEATURES}},
        "talking_point": {"type": "string"},
    },
}

INSTRUCTIONS = f"""You read CQC inspection reports for UK homecare providers.
Explain why this location's overall rating went down, for an account manager at the homecare
software company that serves this provider.
- reasons: at most {MAX_REASONS}, the most important first. Each has a one-sentence finding,
  a quote copied word for word from the report (one sentence or less, no "..." and no changes), and an area.
- relevant_product_features: only the product features that would help with these findings.
- talking_point: at most 2 short sentences, written plainly like a colleague's note, with no sales
  language and no mention of the product. Name the main issue, then suggest one open question to ask.
  Example: "Their last inspection flagged medicine records and out-of-date care plans.
  Worth asking how they're getting on fixing that." """


def analyse_report(report_id, report_text, openai_api_key):
    """Return the checked analysis of one report, calling OpenAI only if it is not cached yet."""
    cache_path = AI_RESULTS_FOLDER / f"{report_id}.json"
    if cache_path.exists():
        cached_result = json.loads(cache_path.read_text())
    else:
        cached_result = ask_openai(report_text, openai_api_key)
        AI_RESULTS_FOLDER.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(cached_result, indent=2))
    return keep_verified_reasons(cached_result["analysis"], report_text)


def ask_openai(report_text, openai_api_key):
    """Send the report to OpenAI and return its structured answer plus the token usage."""
    request_body = {
        "model": OPENAI_MODEL,
        "messages": [
            {"role": "system", "content": INSTRUCTIONS},
            {"role": "user", "content": report_text},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "cqc_report_analysis", "strict": True, "schema": ANALYSIS_SCHEMA},
        },
    }
    response = send_request(
        "POST", OPENAI_CHAT_URL,
        headers={"Authorization": f"Bearer {openai_api_key}"},
        json_body=request_body,
    ).json()
    return {
        "model": response["model"],
        "usage": response["usage"],
        "analysis": json.loads(response["choices"][0]["message"]["content"]),
    }


def keep_verified_reasons(analysis, report_text):
    """Drop any reason whose quote is not really in the report, and keep at most MAX_REASONS."""
    searchable_report = normalise_for_matching(report_text)
    verified_reasons = [
        reason for reason in analysis["reasons"]
        if normalise_for_matching(reason["quote_from_report"]) in searchable_report
    ]
    return {**analysis, "reasons": verified_reasons[:MAX_REASONS]}


def normalise_for_matching(text):
    """Make line breaks and curly quotes match, since the report text wraps lines and the model may not.

    The words themselves must still match exactly.
    """
    straight_quotes = text.replace("‘", "'").replace("’", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", straight_quotes).strip()
