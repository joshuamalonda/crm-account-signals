"""Run the AI writer on 10 made-up accounts and flag anything it says that was not in the input.

    python -m evals.run_eval
"""

import json
from pathlib import Path

from alerts import openai_client
from alerts.account_writer import write_account_notes
from alerts.settings import load_secrets
from evals.fact_check import find_unsupported_facts

FIXTURES_PATH = Path(__file__).resolve().parent / "fixture_accounts.json"


def main():
    api_key = load_secrets(["OPENAI_API_KEY"])["OPENAI_API_KEY"]
    accounts = json.loads(FIXTURES_PATH.read_text())
    problem_count = 0
    for account in accounts:
        evidence = [{"id": f"S{number}", **item} for number, item in enumerate(account["evidence"], start=1)]
        placeholders = {"[company]": account["company"]}
        for number, branch in enumerate(account["branches"], start=1):
            placeholders[f"[branch {number}]"] = branch
        notes = write_account_notes(evidence, placeholders, account["support_only"], api_key)
        problems = check_notes(notes, account)
        problem_count += bool(problems)
        print(f"{'FLAG' if problems else 'ok  '}  {account['name']}")
        for problem in problems:
            print(f"        {problem}")
    print(f"\n{len(accounts) - problem_count} of {len(accounts)} accounts clean. "
          f"OpenAI cost: ${openai_client.total_cost_in_dollars():.4f}")
    raise SystemExit(1 if problem_count else 0)


def check_notes(notes, account):
    if notes["from_template"]:
        return ["the AI was not used (template fallback), so nothing was tested"]
    output_text = "\n".join([notes["brief"], notes["next_step_reason"], notes["draft_message"]])
    evidence_text = " ".join([account["company"], *(item["text"] for item in account["evidence"])])
    return find_unsupported_facts(output_text, evidence_text)


if __name__ == "__main__":
    main()
