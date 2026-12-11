# Account Health engine: plan

## Context
Today the script sends a separate task and alert for every signal. CSMs need one weekly view per account: a churn risk score, an expansion score, and **at most one task**, with reasons and a first message to edit. You'll also demo it live on a call.

## 1. No Slack
Removed completely, including any weekly summary: `alerts/slack.py`, its wording, `SLACK_WEBHOOK_URL` (code and GitHub workflow) and the README sections. Everything surfaces in HubSpot: company properties, one task per account, and the "Accounts needing attention" view. The README will say this was deliberate: **signals live where the CSM works, in one place.**

The view filters on a new field, `health_needs_attention` = Yes. HubSpot's API can't create saved views, so you make it once by hand (steps in `DEMO.md`).

## 2. Order of work
Branch `account-health`, a commit after each step, nothing pushed without asking.

1. Save this plan to `docs/`.
2. Signals **except council contracts and job ads**, plus tests.
3. Scoring + tests.
4. Dry run on real data, OpenAI layer, eval → **STOP so you can check.**
5. HubSpot write (`--limit 1` first, after your OK), sample renewal dates, Slack removal (including the GitHub workflow file).
6. Demo setup, so the full demo works end to end.

Only after the demo works:

7. Council contracts, with the match list for you to check.
8. Job ad feasibility test → **STOP for your decision.**
9. README.

## 3. Job ad feasibility test
- For each customer's company and brand names, search job ads from the last 90 days naming CareLineLive, Access Care Planning, Nourish, Log my Care, CarePlanner, PASS or Birdie.
- Exa search, plus Adzuna's API only if you've added its key. No scraping of sites whose terms forbid it.
- "PASS" and "Nourish" are ordinary words, so they only count when the ad clearly means the software.
- Report: customers with any ads, ads naming a competitor, ads naming Birdie, with links. Then stop.
- If approved: competitor named = risk 20, +15 bonus with a new owner, rating drop or usage drop. Birdie named = not a risk, noted in the brief as evidence of active use. Ad link in the task, results cached. The weekly run would need an `EXA_API_KEY`.

## 4. Signals
| Signal | Type | Weight |
|---|---|---|
| Rating drop to Requires Improvement / Inadequate (both CQC formats, any capitalisation) | risk | 30 |
| Manager left (vacancy starting 90+ days after the branch registered) | risk | 10 |
| Branch dormant, no end date | risk | 25 |
| Branch closed, no HSCA Successor | risk | 20 |
| New owner (Companies House PSC, ignoring the founding owner) | risk | 35 |
| Overdue accounts or insolvency | risk | 30 |
| Director change (only with another public or usage risk) | risk | 5 |
| Usage drop of 30%+ (sample data) | risk | 40 |
| **No contact for 60+ days** (HubSpot `notes_last_contacted`; blank = ignored) | risk | 10 |
| **Council contract ending within 6 months** | risk | 15 |
| New branch (no HSCA Predecessor) | expansion | 30 |
| Acquisition ("New Provider", not from the customer's own providers) | expansion | 30 |
| Rating improved to Good / Outstanding | expansion | 10 |
| Usage at 90%+ of plan limit (sample data) | expansion | 40 |
| **Council contract won in the last 6 months** | expansion | 25 |

Rating, manager and dormancy signals apply to open branches only.

## 5. Scoring
- Each signal type counts once per account (strongest case).
- Full weight under 90 days old, half at 90–365, ignored after that.
- +20 once if manager left appears with a rating drop, new owner or usage drop.
- **Renewal within 90 days and any risk signal: risk score doubled**, after weights and bonuses. The task shows "renewal in X days".
- At risk ≥ 40, Watch 20–39, else Healthy. Expansion opportunity ≥ 30. One band per company: At risk > Expansion opportunity > Watch > Healthy.
- `health_score` = 100 − risk, never below 0.
- All weights and thresholds live in `alerts/config.py`.

**Sample data:** `renewal_date` is created if missing, and a one-off script fills only blank ones with sample dates, marked by `renewal_date_is_sample` = Yes. Usage comes from `sample_usage.csv` through one swappable function. Anything using either says "(sample data)" and reaches HubSpot only with `--include-sample-data`.

## 6. Council contracts
Reuses an existing tender harvesting project (`tender_harvest.py`, `council_rows.py`, name matching from `council_match.py`), copied in and tidied as `alerts/tenders.py`.

- **Certain match:** same Companies House number, or identical normalised name with no conflicting number.
- **Uncertain:** only a similar name. Listed and flagged, **not scored**.
- Every match is listed with its notice link in `data/tender_matches.csv` for you to check.
- Finding contracts that end soon means reading older award notices. The first download goes back 3 years and is slow; it's cached after that. Older contracts will be missed.

## 7. Task, dedupe, OpenAI
- A task is created if At risk, Expansion opportunity, or the only public risk is a manager vacancy (worded "may need support").
- Body: top 2 reasons, evidence links, top weak area and Birdie feature, next step, draft message, renewal in X days. Assigned to the company owner (unassigned with a warning if none).
- One per account per week; evidence that already had a task never triggers another. `signals.db` stores IDs only.
- Keep setting `new_branch_date`, so your workflow still creates the deal.
- Report analysis returns weak areas with word-for-word checked quotes; `feature_mapping.json` (editable) maps area → feature.
- One call per account returns JSON: 2–3 sentence brief (`health_brief`), next step (call / email / review meeting + reason), draft message. Every claim cites a signal. Cached, template fallback, cheap model, cost printed. Nothing is sent to a customer.
- `evals/run_eval.py` runs 10 fixture accounts and flags facts not in the input.

## 8. Live demo
**Snapshot.** A full live run (`python run.py --include-sample-data`) saves `data/demo_snapshot.json`: signals, scores, briefs, messages, task text and every HubSpot value. Only a full live run replaces it; demo, dry and `--limit` runs never do. It's git-ignored because it names customers.

**Preview.** `python preview_snapshot.py` prints it per account: band, score, reasons, brief, suggested message.

**`run.py --demo`.** Reads only the snapshot: no CQC, Companies House, tender, job ad or OpenAI calls. Talks only to HubSpot (the writes, plus the lookups needed to place them). Same text every time; only the task due date follows today. A progress line per step, under 60 seconds (I'll time it).

**`reset_demo.py`.** Lists what it will remove, waits for `yes`, then prints what it removed.
- Health tasks (tagged `[Account Health]`).
- `health_*` values, `top_risk_reason`, `top_expansion_reason`, `suggested_next_step`, `new_branch_date`, `latest_signal`.
- Expansion pipeline deals that are linked to an engine company **and** created by the workflow, so a deal you made by hand survives.
- Dedupe records in `signals.db`. Not the snapshot.
- Never companies, sample renewal dates or anything else.

**`/health-check`** (`.claude/commands/health-check.md`): runs `--demo` and shows only accounts checked, at risk, watch, expansion opportunities, tasks created.

**`DEMO.md`:** live run → preview → demo run → check HubSpot → reset → check HubSpot is empty → demo run again, with what to click. The first demo run, straight after the live run, will correctly report 0 new tasks because they already exist; the run after reset is the one that creates them on screen.

## 9. Code layout
- New: `alerts/config.py`, `companies_house.py`, `usage.py`, `tenders.py`, `scoring.py`, `account_writer.py`, `openai_client.py`, `snapshot.py`; `reset_demo.py`, `preview_snapshot.py`, `seed_sample_renewals.py`.
- Changed: `cqc.py` (keep deregistered), `signals.py`, `report_analysis.py`, `messages.py`, `hubspot.py`, `signal_store.py`, `run.py`.
- Reused: `send_request`, `fetch_cqc_record`, `find_previous_overall_rating`, `upsert_company`, `create_task`, `build_branch_properties`, `keep_verified_reasons`.
- Companies House names are dropped before anything is saved.

## 10. Verification
- `python -m unittest`: every signal (including contracts, last contact, renewal doubling) firing and not firing, recency and band edges, bonuses, tender matching certain vs uncertain, dedupe, no names stored, sample labels.
- Reset tests with fake HubSpot responses: hand-made records are never selected; nothing is deleted without `yes`.
- Dry run on your customers leaves `signals.db` unchanged.
- The full demo routine end to end, asking you before the first reset.

## 11. Setup
- I copy `COMPANIES_HOUSE_API_KEY` from one of your other projects' `.env` files into this one without printing it, and tell you if I can't find it.
- Still needed from you: HubSpot token with deal read and write access.
- Workflow re-enrollment: already on.
- Old GitHub workflow: you're disabling it yourself.
