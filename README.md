# CRM account signals

A CRM workflow that watches public regulator data for a list of customer accounts and turns
changes into HubSpot tasks and Slack alerts. It runs weekly on GitHub Actions.

Customer success teams usually find out a customer is in trouble too late: after a bad
inspection has already hit morale, after a renewal goes quiet, or after the customer has
started looking at other software. For a homecare software company, much of the early
warning is public. The Care Quality Commission (CQC) publishes every inspection rating and
every newly registered branch. This project watches the customer accounts listed in
`customers.json` on the CQC API. It flags two kinds of change: locations whose rating dropped
after a recent inspection ("Account needs attention") and newly registered locations
("Expanding"). Each new signal becomes a HubSpot task on the right company and a one-line
Slack alert. For rating drops, an AI model reads the CQC inspection report and explains why,
with verbatim quotes and a talking point for the account manager. Already-sent signals are
remembered, so the weekly run never creates duplicates.

## How it works

```mermaid
flowchart LR
    Schedule[GitHub Actions<br/>Mondays 07:00 UK] --> Fetch
    CQC[CQC public API] --> Fetch[Fetch providers and locations<br/>cached in data/raw/]
    Fetch --> Detect[Detect signals<br/>rating_dropped, new_location]
    Detect --> Dedupe[(SQLite dedupe<br/>data/signals.db)]
    Dedupe -- rating_dropped --> Analyse[Download CQC report<br/>OpenAI summary, quotes checked<br/>cached in data/ai/]
    Analyse --> HubSpot
    Dedupe --> HubSpot[HubSpot<br/>company properties + task]
    Dedupe --> Slack[Slack incoming webhook]
    Analyse --> Slack
```

| Step | File | What it does |
|---|---|---|
| 1 | `alerts/cqc.py` | Gets every registered location for each provider. Caches raw responses in `data/raw/`. |
| 2 | `alerts/signals.py` | `rating_dropped`: current overall rating worse than the previous one, inspected in the last 12 months. `new_location`: registered in the last 12 months. |
| 3 | `alerts/signal_store.py` | SQLite table keyed on location id + signal type + date. Tracks the HubSpot task and the Slack alert separately, so a failed alert is retried without duplicating the task. |
| 3b | `alerts/report_analysis.py` | For rating drops only: sends the inspection report text to OpenAI (`gpt-6-luna`, strict JSON schema) for up to 3 reasons with verbatim quotes, relevant product features and a talking point. Reasons whose quote is not found in the report are dropped in code. Cached per report in `data/ai/`, so each report is paid for once. |
| 4 | `alerts/hubspot.py` | Creates the custom company properties if missing, upserts each customer (matched on `customer_key`) and creates a task due in 2 working days. |
| 5 | `alerts/slack.py` | Posts one line plus a CQC link ("CQC registration" for new locations, "CQC report" for rating drops) and the HubSpot company link. |
| - | `alerts/http_client.py` | One shared request function with pacing and retries for rate limits (429) and temporary errors (5xx). |
| - | `alerts/messages.py` | Task and Slack wording, shared by dry runs and full runs. |

Customers live in `customers.json`, which is git-ignored because it names real accounts. Copy
`customers.example.json` to `customers.json` and fill in your own. A customer can own several CQC
provider IDs (some brands are several legal entities). On GitHub Actions the file is written from the
`CUSTOMERS_JSON` repository secret before each run.

HubSpot company properties created:

- `customer_key` (matching key, e.g. `example-care-group`)
- `cqc_provider_ids` (semicolon-separated)
- `account_health` (Healthy / Needs attention / Expanding; any rating drop outweighs expansion)
- `last_signal`, `last_signal_date`

## HubSpot automation

1. When the weekly run finds a new branch at an existing customer, it sets two company properties, created by
   hand in HubSpot and checked before a live run: `new_branch_date` (date) and `latest_signal` (text, e.g.
   "New branch: Leeds, registered 2 Dec 2026"). The token needs the `crm.objects.companies.write` scope.
2. A HubSpot workflow triggers on `new_branch_date` and creates an Expansion deal (stage: Signal Detected)
   owned by the account owner, plus a call task due in 3 business days.
3. A dashboard tracks expansion deals created, signal tasks completed and expansion pipeline, so the signal
   is judged on outcomes.

Design choices: each branch is written once (SQLite dedupe; a failed write is logged and retried next run),
oldest first so the company shows its newest branch, and only new signals enrol going forward (branches already
handled are marked done, so there is no backfill flood).

## How to run

1. Python 3.10 or newer.
2. Create `.env` in this folder with four keys:
   `CQC_API_KEY` (from the CQC API portal), `HUBSPOT_ACCESS_TOKEN` (a private app with
   `crm.objects.companies.read/write` and `crm.schemas.companies.read/write` scopes, plus
   task write access), `SLACK_WEBHOOK_URL` and `OPENAI_API_KEY`. `.env` is git-ignored.
3. Install and run:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python run.py --dry-run   # fetch, detect, print what WOULD be sent; writes nothing
.venv/bin/python run.py             # full run: HubSpot + Slack
.venv/bin/python run.py --limit 1   # process only the first signal not yet sent (safe live test)
.venv/bin/python run.py --dry-run --lookback-days 1460   # look back 4 years instead of 1
```

With `--lookback-days` over 365, every task and Slack message states the CQC inspection
date, so an old inspection is never mistaken for news. With `--limit`, only the companies
that own a selected signal are updated.

Running it twice in a row sends nothing the second time. Delete `data/raw/` to force fresh
CQC data. Delete `data/signals.db` to forget what has been sent.

### Weekly run on GitHub Actions

`.github/workflows/weekly-alerts.yml` runs `python run.py` every Monday at 07:00 UK time.
Use the **Run workflow** button on the Actions tab to run it by hand. Add the four keys
above under *Settings > Secrets and variables > Actions*. They are never stored in the repo.

**How the dedupe database survives between runs:** after each run, the workflow commits
`data/signals.db` and `data/ai/` back to the repo. That's the simplest option, with no extra
services, and it never silently expires. GitHub's cache, for example, can drop entries that
go unused for 7 days, which a weekly run would hit. The trade-offs:

- The repo gets one small bot commit per week that found something.
- The database is public in a public repo. It holds only CQC location IDs, dates and HubSpot
  task IDs, which are useless without the HubSpot token, but no secrets.
- **Run full runs in one place only.** If you also do a full run on your laptop, pull first
  and push the updated database afterwards, or the next scheduled run will not know about
  those alerts. Dry runs are always safe.

Each weekly run fetches fresh CQC data, because `data/raw/` is not stored in the repo.

GitHub pauses scheduled workflows after 60 days with no repo activity. Re-enable it from the Actions tab if that happens.

## What I'd build next

- **Join with product usage data**: a rating drop at a branch whose visit logging has also
  fallen is a much stronger signal than either alone.
- **Registered manager changes**: CQC publishes registered managers per location. A manager
  leaving is often the first sign of trouble and the moment a new champion needs onboarding.
- **Job ads naming rival software**: a customer hiring for "experience with [competitor]" is
  a churn warning that no CRM field will show.
- **Renewal dates**: weight every signal by how close the account's renewal is, so CS works
  on the risks that matter this quarter.
- **Test the assumption**: check in the platform's own customer history whether rating drops actually
  correlate with churn or downgrades before treating them as risk. That's why this version
  says "Account needs attention" and not "churn risk".
