"""The wording of the HubSpot task and company fields."""

import html
import re

from alerts import config
from alerts.dates import nice_date, short_date

# Every task the engine creates starts with this, so the demo reset can find them
TASK_TAG = "[Account Health]"
SAMPLE_LABEL = "(sample data)"
REASONS_PER_TASK = 2


def label_if_sample(text, account):
    """Add "(sample data)" to anything built from made-up data, unless it already says so."""
    if account["uses_sample_data"] and text and SAMPLE_LABEL not in text:
        return f"{text} {SAMPLE_LABEL}"
    return text


def reason_text(reason):
    """The reason, plus how many cases there were if more than one."""
    count = reason["case_count"]
    if count == 1:
        return reason["reason"]
    if is_several_new_registrations(reason):
        # CQC does not say why these appeared, so give the facts without calling it growth
        return (f"{count} branches were registered in the last year, none with a predecessor on CQC. "
                f"Latest: {reason['reason']}")
    if reason["signal_type"] in (config.RATING_DROPPED, config.RATING_IMPROVED):
        return f"{reason['reason']} ({count} branches like this.)"
    return f"{reason['reason']} (One of {count} like this in the last year.)"


def is_several_new_registrations(reason):
    return reason["signal_type"] == config.NEW_BRANCH and reason["case_count"] > 1


def weak_area_text(weak_area):
    text = f"The inspection found {weak_area['area_name']} weak: \"{weak_area['quote']}\""
    if weak_area["birdie_feature"]:
        text += f" Birdie feature that helps: {weak_area['birdie_feature']}."
    return text


def renewal_text(account):
    text = f"Renewal in {account['health']['days_to_renewal']} days."
    return f"{text} {SAMPLE_LABEL}" if account["renewal_is_sample"] else text


def next_step_text(account):
    """One line such as "Call: their rating dropped." """
    notes = account["notes"]
    if not notes or not account["health"]["needs_attention"]:
        return "No action needed."
    return label_if_sample(f"{notes['next_step_action'].capitalize()}: {notes['next_step_reason']}", account)


def headline(account):
    """E.g. "New Exampleton branch registered 12 Oct | At risk: Leeds rated Requires Improvement".

    The newest dated signal comes first, then the band and the main reason.
    """
    health = account["health"]
    newest, main = newest_dated_signal(health), main_reason(health)
    band_and_reason = band_label(health)
    # No need to say the same thing twice when the newest signal is also the main reason
    if main != newest:
        band_and_reason += f": {main['summary']}"
    if not newest:
        return band_and_reason
    return f"{newest['summary']} {short_date(newest['signal_date'], account['scored_on'])} | {band_and_reason}"


def newest_dated_signal(health):
    """The most recent event. Ongoing conditions such as "no recent contact" are not events."""
    events = [reason for reason in health["risk_reasons"] + health["expansion_reasons"]
              if reason["signal_type"] not in config.SIGNALS_THAT_ARE_NEVER_NEW]
    return max(events, key=lambda reason: reason["signal_date"], default=None)


def band_label(health):
    """What kind of task this is. A manager vacancy on its own is about support, not churn."""
    if health["vacancy_only"]:
        return "Expansion opportunity, may need support" if health["is_expansion_opportunity"] else "May need support"
    return "At risk" if health["is_at_risk"] else "Expansion opportunity"


def main_reason(health):
    """The strongest reason behind the band."""
    if health["is_at_risk"] or not health["is_expansion_opportunity"]:
        return health["risk_reasons"][0]
    return health["expansion_reasons"][0]


def top_reasons(health):
    """The two reasons to show, strongest first.

    An at-risk account shows its risks, an expansion account its growth, and an account
    that is both shows one of each. A spare slot is filled with the next strongest reason.
    """
    risks, growth = health["risk_reasons"], health["expansion_reasons"]
    has_risk_to_show = health["is_at_risk"] or health["vacancy_only"]
    if has_risk_to_show and health["is_expansion_opportunity"]:
        main, spare = risks[:1] + growth[:1], []
    elif has_risk_to_show:
        main, spare = risks, growth
    else:
        main, spare = growth, risks
    chosen = (by_strength(main) + by_strength(spare))[:REASONS_PER_TASK]
    return chosen


def by_strength(reasons):
    return sorted(reasons, key=lambda reason: reason["points"], reverse=True)


def build_task(account):
    """The subject and body of the one task for this account."""
    subject = f"{TASK_TAG} {headline(account)} | {account['company_name']}"
    return {"subject": label_if_sample(subject, account), "body": task_body(account)}


def task_body(account):
    """HubSpot stores the task body as HTML: escape every piece of text, then join lines with <br>."""
    health, notes = account["health"], account["notes"]
    first_line = label_if_sample(headline(account), account)
    lines = [f"<b>{html.escape(first_line)}</b>", "", "<b>Why</b>"]
    for number, reason in enumerate(top_reasons(health), start=1):
        lines.append(html.escape(f"{number}. {reason_text(reason)}"))
        if reason["link"]:
            lines.append(link_html(reason["link_label"], reason["link"]))
    if account["weak_area"]:
        lines += ["", html.escape(weak_area_text(account["weak_area"]))]
    if health["days_to_renewal"] is not None:
        lines += ["", html.escape(renewal_text(account))]
    lines += ["", "<b>Suggested next step</b>", html.escape(next_step_text(account))]
    message_heading = label_if_sample("Suggested first message (edit before sending; nothing is sent for you)", account)
    lines += ["", f"<b>{message_heading}</b>", html.escape(notes["draft_message"]).replace("\n", "<br>")]
    lines += ["", html.escape(f"Scored on {nice_date(account['scored_on'])}.")]
    return "<br>".join(lines)


def plain_text(task_body_html):
    """Turn the task's HTML into readable text for the terminal."""
    with_line_breaks = task_body_html.replace("<br>", "\n")
    return html.unescape(re.sub(r"<[^>]+>", "", with_line_breaks))


def link_html(label, url):
    escaped_url = html.escape(url)
    return f'{html.escape(label)}: <a href="{escaped_url}">{escaped_url}</a>'


def latest_signal_text(signal):
    """The one-line summary for the company's latest_signal property, e.g. "New branch: Leeds, registered 2 Dec 2026"."""
    place = signal["town"] or signal["location_name"]
    return f"New branch: {place}, registered {nice_date(signal['signal_date'])}"
