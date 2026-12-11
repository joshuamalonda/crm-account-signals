"""Turn one account's signals into a risk score, an expansion score and a health band.

The order is:
  1. Each signal gets its weight, halved if it is 90-365 days old and dropped if older.
     The exception is a current Requires Improvement or Inadequate rating: it counts in full
     however old it is, because it is still true today.
  2. Each signal type counts once per account (its strongest case).
  3. A director change only counts if there is another real risk.
  4. A bonus is added when a manager leaving comes with another warning sign.
  5. Risk is doubled when the renewal is close.
All the numbers are in config.py.
"""

from alerts import config
from alerts.dates import days_between

AT_RISK = "At risk"
EXPANSION_OPPORTUNITY = "Expansion opportunity"
WATCH = "Watch"
HEALTHY = "Healthy"


def score_account(signals, today, renewal_date=None):
    """Return everything we know about one account's health."""
    risk_reasons = strongest_signal_per_type(signals, config.RISK_WEIGHTS, today)
    risk_reasons = drop_signals_that_cannot_stand_alone(risk_reasons)
    expansion_reasons = strongest_signal_per_type(signals, config.EXPANSION_WEIGHTS, today)

    days_to_renewal = days_until_renewal(renewal_date, today)
    bonus = combination_bonus(risk_reasons)
    risk_score = sum(reason["points"] for reason in risk_reasons) + bonus
    renewal_is_close = days_to_renewal is not None and days_to_renewal <= config.RENEWAL_WINDOW_DAYS
    if renewal_is_close:
        risk_score *= config.RENEWAL_RISK_MULTIPLIER
    risk_score = round_half_up(risk_score)
    expansion_score = round_half_up(sum(reason["points"] for reason in expansion_reasons))

    is_at_risk = risk_score >= config.AT_RISK_SCORE
    is_expansion = expansion_score >= config.EXPANSION_SCORE
    vacancy_only = only_risk_is_manager_vacancy(risk_reasons)
    needs_attention = is_at_risk or is_expansion or vacancy_only
    has_new = has_new_signal(risk_reasons + expansion_reasons, today)
    return {
        "risk_score": risk_score,
        "expansion_score": expansion_score,
        # Higher is healthier, which is what people expect from a "health score"
        "health_score": max(0, 100 - risk_score),
        "band": band_for(risk_score, expansion_score),
        "risk_reasons": risk_reasons,
        "expansion_reasons": expansion_reasons,
        "combination_bonus": bonus,
        "days_to_renewal": days_to_renewal,
        "renewal_doubled_risk": renewal_is_close and risk_score > 0,
        "is_at_risk": is_at_risk,
        "is_expansion_opportunity": is_expansion,
        "vacancy_only": vacancy_only,
        "needs_attention": needs_attention,
        "has_new_signal": has_new,
        # An account with only old issues keeps its score but does not get a task
        "task_is_due": needs_attention and (has_new or renewal_is_close),
    }


def has_new_signal(reasons, today):
    """True if anything happened recently enough to be news."""
    return any(
        reason["signal_type"] not in config.SIGNALS_THAT_ARE_NEVER_NEW
        and days_between(reason["signal_date"], today) < config.NEW_SIGNAL_DAYS
        for reason in reasons
    )


def recency_multiplier(signal, today):
    """1 for recent signals, half for older ones, 0 for ones too old to matter."""
    if signal["signal_type"] in config.SIGNALS_WITHOUT_RECENCY:
        return 1
    age_in_days = days_between(signal["signal_date"], today)
    if age_in_days < config.FULL_WEIGHT_UNDER_DAYS:
        return 1
    if age_in_days <= config.IGNORE_OVER_DAYS:
        return 0.5
    return 0


def strongest_signal_per_type(signals, weights, today):
    """Keep one signal per type (most points, then newest), strongest first.

    Each kept signal gets "points", and "case_count": how many recent cases there were.
    """
    cases_by_type = {}
    for signal in signals:
        signal_type = signal["signal_type"]
        if signal_type not in weights:
            continue
        points = weights[signal_type] * recency_multiplier(signal, today)
        if points:
            cases_by_type.setdefault(signal_type, []).append({**signal, "points": points})

    kept = []
    for cases in cases_by_type.values():
        strongest = max(cases, key=lambda case: (case["points"], case["signal_date"]))
        kept.append({**strongest, "case_count": len(cases)})
    return sorted(kept, key=lambda reason: (reason["points"], reason["signal_date"]), reverse=True)


def drop_signals_that_cannot_stand_alone(risk_reasons):
    """A director change on its own is normal business, so it needs another real risk next to it."""
    has_another_risk = any(
        reason["signal_type"] not in config.SIGNALS_THAT_CANNOT_UNLOCK_OTHERS for reason in risk_reasons
    )
    if has_another_risk:
        return risk_reasons
    return [reason for reason in risk_reasons if reason["signal_type"] not in config.SIGNALS_THAT_NEED_ANOTHER_RISK]


def combination_bonus(risk_reasons):
    """Extra risk when the manager left AND something else is going wrong. Added once at most."""
    signal_types = {reason["signal_type"] for reason in risk_reasons}
    if config.MANAGER_LEFT in signal_types and signal_types & config.MANAGER_COMBINATION_PARTNERS:
        return config.MANAGER_COMBINATION_BONUS
    return 0


def days_until_renewal(renewal_date, today):
    """Days from today to the renewal, or None if unknown or already past."""
    if not renewal_date:
        return None
    days_left = -days_between(renewal_date, today)
    return days_left if days_left >= 0 else None


def only_risk_is_manager_vacancy(risk_reasons):
    """True when the manager vacancy is the only warning sign (quiet contact aside)."""
    signal_types = {reason["signal_type"] for reason in risk_reasons} - {config.NO_RECENT_CONTACT}
    return signal_types == {config.MANAGER_LEFT}


def band_for(risk_score, expansion_score):
    """One band per account. Risk comes first, so it is never hidden by good news."""
    if risk_score >= config.AT_RISK_SCORE:
        return AT_RISK
    if expansion_score >= config.EXPANSION_SCORE:
        return EXPANSION_OPPORTUNITY
    if risk_score >= config.WATCH_SCORE:
        return WATCH
    return HEALTHY


def round_half_up(number):
    """2.5 becomes 3 (Python's own round() would give 2)."""
    return int(number + 0.5)
