"""Spot facts in AI writing that were not in the evidence it was given.

This catches invented numbers, dates, names and events. It cannot catch every possible
invention (for example a wrong opinion made of ordinary words).
"""

import re

MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
# So that "nine" and "9" count as the same fact
NUMBER_WORDS = {"two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8",
                "nine": "9", "ten": "10", "twelve": "12", "twenty": "20"}
# Capitalised words the writer is always allowed to use
ALLOWED_NAMES = {"hi", "i", "birdie", "cqc", "csm", "congratulations"}
# If the output talks about an event, the evidence must mention it too
EVENT_WORDS = {
    "a closure": r"\bclos(ed|ure|ing)\b",
    "an inspection or rating": r"\b(inspection|inspector|rating|rated)\b",
    "ownership": r"\b(owner|ownership|acquir\w*|takeover|took over|merger)\b",
    "a renewal": r"\b(renewal|renew|contract)\b",
    "money trouble": r"\b(overdue|insolven\w*|debt|financial)\b",
    "a manager": r"\bmanager\b",
    "staff": r"\b(staff|hiring|recruit\w*|turnover)\b",
    "complaints": r"\bcomplain\w*\b",
}
# Wording that is fine for a manager vacancy even if the evidence does not use the word
IMPLIED_BY = {"staff": r"registered manager"}


def find_unsupported_facts(output_text, evidence_text):
    """Return a list of problems. An empty list means nothing suspicious was found."""
    output_text = output_text.replace("[first name]", "").replace("[your name]", "")
    return (unsupported_numbers(output_text, evidence_text)
            + unsupported_months(output_text, evidence_text)
            + unsupported_names(output_text, evidence_text)
            + unsupported_events(output_text, evidence_text))


def unsupported_numbers(output_text, evidence_text):
    def numbers_in(text):
        digits = re.findall(r"\d+", text.replace(",", ""))
        words = [NUMBER_WORDS[word] for word in re.findall(r"[a-z]+", text.lower()) if word in NUMBER_WORDS]
        return set(digits + words)
    return [f"number '{number}'" for number in sorted(numbers_in(output_text) - numbers_in(evidence_text))]


def unsupported_months(output_text, evidence_text):
    def months_in(text):
        # Capital letter required, so the ordinary word "may" is not read as the month
        found = re.findall(r"\b([A-Z][a-z]{2,8})\b", text)
        return {word[:3].lower() for word in found if word[:3].lower() in MONTHS and is_month(word)}
    return [f"month '{month}'" for month in sorted(months_in(output_text) - months_in(evidence_text))]


def is_month(word):
    full_names = ["January", "February", "March", "April", "May", "June", "July", "August",
                  "September", "October", "November", "December"]
    return word in full_names or any(word == name[:3] for name in full_names)


def unsupported_names(output_text, evidence_text):
    """Capitalised words in the middle of a sentence are usually names of people, places or products."""
    known_words = {word.lower() for word in re.findall(r"[A-Za-z]+", evidence_text)} | ALLOWED_NAMES
    mid_sentence = re.findall(r"(?<=[a-z0-9,] )([A-Z][A-Za-z]+)", output_text)
    return [f"name '{word}'" for word in sorted(set(mid_sentence)) if word.lower() not in known_words]


def unsupported_events(output_text, evidence_text):
    problems = []
    for event, pattern in EVENT_WORDS.items():
        in_output = re.search(pattern, output_text, re.IGNORECASE)
        in_evidence = re.search(pattern, evidence_text, re.IGNORECASE)
        implied = event in IMPLIED_BY and re.search(IMPLIED_BY[event], evidence_text, re.IGNORECASE)
        if in_output and not in_evidence and not implied:
            problems.append(f"mentions {event} ('{in_output.group(0)}')")
    return problems
