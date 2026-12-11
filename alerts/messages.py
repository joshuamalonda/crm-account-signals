"""The wording of the HubSpot task and company fields."""

import html
import re

from alerts import config
from alerts.dates import nice_date, short_date

# Every task the engine creates starts with this, so the demo reset can find them
TASK_TAG = "[Account Health]"
SAMPLE_LABEL = "(sample data)"
REASONS_PER_TASK = 2
# Facts only, never instructions: the CSM decides what to do
WHY_IT_MATTERS = {
    config.RATING_DROPPED: "A rating below Good means CQC found parts of the service that need to improve.",
    config.MANAGER_LEFT: "The registered manager is the person legally responsible, with the provider, "
                         "for how the service is run.",
    config.BRANCH_DORMANT: "A dormant branch is registered with CQC but is not providing care.",
    config.BRANCH_CLOSED: "A closed branch means the customer has one fewer site delivering care.",
    config.NEW_OWNER: "A change of owner can lead to existing suppliers and software being reviewed.",
    config.ACCOUNTS_OR_INSOLVENCY: "Overdue accounts or insolvency filings can be a sign of financial pressure.",
    config.DIRECTOR_CHANGE: "A change of director can change who makes decisions about suppliers.",
    config.USAGE_DROPPED: "A fall in logged visits means less care is being recorded in Birdie than before.",
    config.NO_RECENT_CONTACT: "Problems are more likely to go unnoticed when there has been no recent contact.",
    config.NEW_BRANCH: "A new branch is another site that could use Birdie.",
    config.ACQUISITION: "A branch taken over from another provider may still be using a different system.",
    config.RATING_IMPROVED: "An improved rating shows CQC found the service had got better.",
    config.NEAR_PLAN_LIMIT: "There is little room left on the current plan for more care recipients.",
}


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


def why_it_matters(account):
    """One fact about the signal the task title leads with."""
    health = account["health"]
    signal = newest_dated_signal(health) or main_reason(health)
    text = WHY_IT_MATTERS[signal["signal_type"]]
    return f"{text} {SAMPLE_LABEL}" if signal["is_sample"] else text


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
    health = account["health"]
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
    lines += ["", "<b>Why it matters</b>", html.escape(why_it_matters(account))]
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
