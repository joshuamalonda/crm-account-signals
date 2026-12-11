"""Ask OpenAI for the words a CSM reads: an account brief, a next step and a draft message.

Guardrails:
- The model only sees the evidence we give it, and every part must say which signals it used.
- Company and branch names are swapped for placeholders before sending, then swapped back,
  so the cache in data/ai/ never names a customer.
- Answers are cached by the evidence, so the same account and signals are never paid for twice.
- If OpenAI fails or the answer breaks a rule, a plain template is used instead.
Nothing here sends anything to a customer.
"""

import hashlib
import json
import re

import requests

from alerts.http_client import ApiError
from alerts.openai_client import ask_for_json
from alerts.settings import AI_RESULTS_FOLDER

ACCOUNT_CACHE_FOLDER = AI_RESULTS_FOLDER / "accounts"
# Change this when the instructions change, so old cached answers are not reused
PROMPT_VERSION = "11"
NEXT_STEP_ACTIONS = ["call", "email", "review meeting"]
MAX_BRIEF_SENTENCES = 3

SIGNAL_ID_LIST = {"type": "array", "items": {"type": "string"}}


def object_schema(**properties):
    """A strict JSON object: every field is required and nothing else is allowed."""
    return {"type": "object", "additionalProperties": False,
            "required": list(properties), "properties": properties}


NOTES_SCHEMA = object_schema(
    brief_sentences={"type": "array", "items": object_schema(sentence={"type": "string"}, signal_ids=SIGNAL_ID_LIST)},
    next_step=object_schema(action={"type": "string", "enum": NEXT_STEP_ACTIONS},
                            reason={"type": "string"}, signal_ids=SIGNAL_ID_LIST),
    draft_message=object_schema(text={"type": "string"}, signal_ids=SIGNAL_ID_LIST),
)

INSTRUCTIONS = """You help a customer success manager (CSM) at Birdie, a software company for homecare providers.
You get a JSON list of evidence about one customer. Each item has an id and a kind. S1 matters most.

Rules:
- Use ONLY facts in the evidence. Never add names, numbers, dates, places, causes or feelings that are not there.
- Write numbers as digits, and never work out new numbers (no sums, differences or totals).
- Every part of your answer must list the ids of the evidence it relies on.
- Keep placeholders like [company] and [place 1] exactly as written. A branch is "the [place 1] branch".
- Some evidence is marked "(sample data)". In the brief and next step, write "(sample data)" right after
  facts from those items, and never after a fact from any other item.
- An item of kind "new registrations" is not proof of growth. Give the number of branches, say none has a
  predecessor on CQC, and never use the words growth, growing or expansion about it.

brief_sentences: 2 or 3 short, plain sentences telling the CSM what is going on. Cover the two or three
most important items, not only S1, with their numbers and places. State facts; give no advice.
The brief is internal, so name sensitive things plainly (a closure, a new owner, overdue accounts).
Never refer to "the evidence", "items" or "cases", and never write an id like S1 or its kind in your text.
Don't pad or repeat: a single fact needs only a single sentence.

next_step: one action (call, email or review meeting) and a one-line reason that says what to do about S1.

draft_message: a short message to the customer for the CSM to edit, under 45 words. Write it the way a
friendly person would actually type it, in British English, with contractions.
Start "Hi [first name]," on its own line and end with "[your name]" on its own line.
It is about ONE topic only: the item marked "draft_topic", or S1 if none is marked.
Call that item the topic. The rules below are about the topic, even when it is not S1.
- Call a branch "your [place 1] branch". Never write [company], brackets around a name, or the brand name.
- Do not quote dates or official wording such as "registered", "deregistered" or "from another provider".
- If the topic is growth, congratulate them and ask how it's going.
- If the topic is new registrations, don't congratulate. Say you saw the new branch and ask how setup is going.
- If the topic is a warning sign, check in kindly and offer help, without sounding like you are monitoring them.
- If the topic is a branch with no registered manager, name that branch and offer help with compliance
  while they recruit a registered manager.
- If the topic is a change of owner or director, or overdue accounts, send a general check-in that
  does not mention it.
- Never mention scores, risk, closures, usage numbers, ownership, directors, overdue accounts or "sample data".
- Never name a product or feature. This is a check-in, not a sales message.
- If the topic is a branch that closed or went dormant, do not name or hint at that branch.
End with one open question.

Tone examples (copy the style, not the facts):
"Hi [first name],\n\nCongratulations on the new [place 1] branch! How's it settling in?\n\n[your name]"
"Hi [first name],\n\nJust checking in to see how things are going. Is there anything we could take off your plate at the moment?\n\n[your name]"
"""

SUPPORT_ONLY_NOTE = """
This customer's only warning sign is that a registered manager has left. Treat it as "may need support",
not as a risk of losing them. For example, offer help with compliance while they recruit."""


def write_account_notes(evidence, placeholders, support_only, openai_api_key):
    """Return {"brief", "next_step_action", "next_step_reason", "draft_message", "from_template"}.

    evidence is a list of {"id", "text"}; placeholders maps e.g. "[company]" to the real name.
    """
    hidden_evidence = [{**item, "text": hide_names(item["text"], placeholders)} for item in evidence]
    try:
        answer = ask_with_cache(hidden_evidence, support_only, openai_api_key)
    except (ApiError, requests.RequestException, ValueError, KeyError) as error:
        print(f"  OpenAI unavailable, using the plain template instead ({type(error).__name__})")
        return template_notes(evidence, placeholders, support_only)
    return {
        "brief": restore_names(" ".join(item["sentence"] for item in answer["brief_sentences"]), placeholders),
        "next_step_action": answer["next_step"]["action"],
        "next_step_reason": restore_names(answer["next_step"]["reason"], placeholders),
        "draft_message": restore_names(answer["draft_message"]["text"], placeholders),
        "from_template": False,
    }


def ask_with_cache(evidence, support_only, openai_api_key):
    """Return a checked answer for this exact evidence, from the cache if we have asked before."""
    instructions = INSTRUCTIONS + (SUPPORT_ONLY_NOTE if support_only else "")
    question = json.dumps({"evidence": evidence}, indent=2)
    fingerprint = hashlib.sha256(f"{PROMPT_VERSION}{instructions}{question}".encode()).hexdigest()[:20]
    cache_path = ACCOUNT_CACHE_FOLDER / f"{fingerprint}.json"
    if cache_path.exists():
        return json.loads(cache_path.read_text())

    answer = ask_for_json(instructions, question, NOTES_SCHEMA, "account_notes", openai_api_key)
    check_answer(answer, {item["id"] for item in evidence})
    ACCOUNT_CACHE_FOLDER.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(answer, indent=2))
    return answer


def check_answer(answer, known_ids):
    """Reject an answer that is the wrong length or has a claim not tied to real evidence."""
    if not 1 <= len(answer["brief_sentences"]) <= MAX_BRIEF_SENTENCES:
        raise ValueError("The brief must be at most 3 sentences")
    for part in answer["brief_sentences"] + [answer["next_step"], answer["draft_message"]]:
        if not part["signal_ids"] or not set(part["signal_ids"]) <= known_ids:
            raise ValueError("A claim does not point to real evidence")
        written = " ".join(value for value in part.values() if isinstance(value, str))
        if re.search(r"\bS\d+\b", written):
            raise ValueError("The text mentions an internal id")


def hide_names(text, placeholders):
    # Longest names first, so a short name inside a longer one does not break it
    for placeholder, real_name in sorted(placeholders.items(), key=lambda pair: len(pair[1]), reverse=True):
        text = text.replace(real_name, placeholder)
    return text


def restore_names(text, placeholders):
    for placeholder, real_name in placeholders.items():
        text = text.replace(placeholder, real_name)
    return text


def template_notes(evidence, placeholders, support_only):
    """Plain wording used when the AI cannot be reached. It only repeats the evidence."""
    if support_only:
        action, reason = "email", "Offer support while they recruit a registered manager."
        question = ("I saw you may be recruiting a registered manager. Would some help keeping on top of "
                    "compliance in the meantime be useful?")
    else:
        action, reason = "call", "Talk through the recent changes listed below."
        question = "How are things going at the moment, and is there anything we can help with?"
    return {
        "brief": " ".join(item["text"] for item in evidence[:2]),
        "next_step_action": action,
        "next_step_reason": reason,
        "draft_message": f"Hi [first name],\n\nJust checking in. {question}\n\n[your name]",
        "from_template": True,
    }
