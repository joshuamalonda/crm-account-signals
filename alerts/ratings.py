"""Read a location's rating history from both formats CQC uses.

Old format: `currentRatings` and `historicRatings`.
New format: `assessment`, which also capitalises ratings differently ("Requires Improvement").
"""

import html
import re

# Higher number = better rating. Keys are lower case so capitalisation never matters
RATING_RANK = {
    "outstanding": 4,
    "good": 3,
    "requires improvement": 2,
    "inadequate": 1,
}


def rating_history(location):
    """Every published overall rating as {"rating", "date", "report_id"}, oldest first."""
    ratings = old_format_ratings(location) + new_format_ratings(location)
    # Entries like "No published rating" are not in RATING_RANK, so they are left out
    published = [entry for entry in ratings if entry["date"] and entry["rating"].lower() in RATING_RANK]
    return sorted(published, key=lambda entry: entry["date"])


def old_format_ratings(location):
    current = location.get("currentRatings") or {}
    entries = list(location.get("historicRatings") or [])
    if current.get("overall"):
        entries.append({"overall": current["overall"], "reportDate": current["overall"].get("reportDate")
                        or current.get("reportDate")})
    return [
        {
            "rating": (entry.get("overall") or {}).get("rating") or "",
            "date": entry.get("reportDate") or (entry.get("overall") or {}).get("reportDate"),
            "report_id": entry.get("reportLinkId") or (entry.get("overall") or {}).get("reportLinkId"),
        }
        for entry in entries
    ]


def new_format_ratings(location):
    ratings = []
    for assessment in location.get("assessment") or []:
        # "2025-06-24 07:58:42" -> "2025-06-24": the day the rating became public
        published_on = (assessment.get("assessmentPlanPublishedDateTime") or "")[:10]
        for service_rating in (assessment.get("ratings") or {}).get("asgRatings") or []:
            ratings.append({
                "rating": service_rating.get("rating") or "",
                "date": published_on or service_rating.get("assessmentDate"),
                "report_id": None,
                "commentary": commentary_text(service_rating),
            })
    return ratings


def commentary_text(service_rating):
    """The inspector's written findings for one assessment, with the HTML tags removed."""
    sections = [service_rating] + (service_rating.get("keyQuestionRatings") or [])
    combined = "\n".join(section.get("commentary") or "" for section in sections)
    return html.unescape(re.sub(r"<[^>]+>", " ", combined)).strip()


def latest_rating_change(location):
    """Return (previous, latest) rating entries, or None if there are fewer than two."""
    history = rating_history(location)
    if len(history) < 2:
        return None
    return history[-2], history[-1]


def live_rating_drop(location):
    """Return (last good rating, current rating, date it got worse) if the location fell and is still below Good.

    A second poor inspection does not cancel the drop: it stays until the rating is Good again.
    """
    history = rating_history(location)
    if not history or is_good_or_better(history[-1]):
        return None
    for position in range(len(history) - 2, -1, -1):
        if is_good_or_better(history[position]):
            last_good, since_then = history[position], history[position + 1:]
            return last_good, history[-1], date_it_got_worse(last_good, since_then)
    return None


def date_it_got_worse(last_good, poor_ratings):
    """The latest date the rating went DOWN. Being rated the same again is not news."""
    worse_on, previous = None, last_good
    for rating in poor_ratings:
        if rank_of(rating) < rank_of(previous):
            worse_on = rating["date"]
        previous = rating
    return worse_on


def is_good_or_better(rating_entry):
    return rank_of(rating_entry) >= RATING_RANK["good"]


def rank_of(rating_entry):
    return RATING_RANK[rating_entry["rating"].lower()]
