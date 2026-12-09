"""The wording of HubSpot tasks and Slack alerts, shared by dry runs and full runs.

show_inspection_date is switched on when the lookback window is longer than a year,
so an old inspection is never mistaken for recent news.
"""

import html
from datetime import date

from alerts.signals import RATING_DROPPED

# Readable names for the AI's area labels (the labels themselves are fixed by the JSON schema)
AREA_NAMES = {
    "medicines": "medicines",
    "care_planning": "care planning",
    "records": "records",
    "staffing_rostering": "staffing and rostering",
    "leadership": "leadership",
    "other": "other",
}


def inspection_note(signal, show_inspection_date):
    """Return text like " [CQC inspection: 2023-01-18]", or "" when it should not be shown."""
    if not show_inspection_date:
        return ""
    return f" [CQC inspection: {signal['inspection_date'] or 'not yet inspected'}]"


def task_subject(signal, show_inspection_date=False):
    """One plain-text line telling the account owner what to do and why."""
    note = inspection_note(signal, show_inspection_date)
    link_text = f"{signal['link_label']}: {signal['link']}"
    if signal["signal_type"] == RATING_DROPPED:
        return (
            f"Check in with {signal['customer_name']}: {signal['location_name']} rated down from "
            f"{signal['before']} to {signal['after']} on {signal['signal_date']}{note}. {link_text}"
        )
    return (
        f"Talk expansion with {signal['customer_name']}: new location {signal['location_name']} "
        f"registered on {signal['signal_date']}{note}. {link_text}"
    )


def nice_date(date_text):
    """Turn "2026-12-02" into "2 Dec 2026"."""
    parsed_date = date.fromisoformat(date_text)
    return f"{parsed_date.day} {parsed_date:%b %Y}"


def latest_signal_text(signal):
    """The one-line summary for the company's latest_signal property, e.g. "New branch: Leeds, registered 2 Dec 2026"."""
    place = signal["town"] or signal["location_name"]
    return f"New branch: {place}, registered {nice_date(signal['signal_date'])}"


def task_body(signal):
    """HubSpot stores the task body as HTML: escape every piece of text, then join lines with <br>."""
    escaped_link = html.escape(signal["link"])
    lines = [
        html.escape(f"{signal['label']}. {signal['reason']}"),
        html.escape(f"Change: {signal['before']} to {signal['after']}"),
        html.escape(f"Last CQC inspection: {signal['inspection_date'] or 'not yet inspected'}"),
        html.escape(f"CQC location ID: {signal['location_id']}"),
        f'{html.escape(signal["link_label"])}: <a href="{escaped_link}">{escaped_link}</a>',
    ]
    if signal.get("analysis"):
        lines += analysis_lines(signal["analysis"])
    return "<br>".join(lines)


def analysis_lines(analysis):
    """The AI summary for the task body, as escaped HTML lines."""
    lines = ["", "<b>Why the rating dropped (AI summary of the CQC report)</b>"]
    for reason in analysis["reasons"]:
        lines.append(html.escape(f"- {reason['finding']} ({reason['area']}): \"{reason['quote_from_report']}\""))
    lines.append(html.escape(f"Relevant product features: {', '.join(analysis['relevant_product_features'])}"))
    lines.append(html.escape(f"Talking point: {analysis['talking_point']}"))
    return lines


def slack_escape(text):
    """Slack treats &, < and > as control characters, so they must be escaped in message text."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def short_analysis(analysis):
    """A short version of the AI summary for Slack, e.g. " Report themes: medicines, records. Product fit: eMAR."."""
    if not analysis:
        return ""
    areas = sorted({AREA_NAMES[reason["area"]] for reason in analysis["reasons"]})
    return f" Report themes: {', '.join(areas) or 'none verified'}. Product fit: {', '.join(analysis['relevant_product_features'])}."


def slack_message(signal, hubspot_company_link, show_inspection_date=False):
    """One plain line plus two links. Slack shows <url|text> as a clickable link."""
    note = inspection_note(signal, show_inspection_date)
    line = slack_escape(f"{signal['label']} - {signal['customer_name']}: {signal['reason']}{note}"
                        f"{short_analysis(signal.get('analysis'))}")
    return (
        f"{line} <{signal['link']}|{slack_escape(signal['link_label'])}> | "
        f"<{hubspot_company_link}|HubSpot company>"
    )
