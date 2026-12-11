# Live demo

All commands run from the project folder.

## One-time setup

1. In HubSpot, go to **CRM > Companies**, add a view, and filter **Health: needs attention** is **Yes**.
2. Add the columns **Health band**, **Health score**, **Health brief** and **Suggested next step**.
3. Save the view as **Accounts needing attention** and keep the tab open.

Re-enrolment must stay on in the "Expansion signal: new branch to deal" workflow.
If you rename that workflow, update `EXPANSION_WORKFLOW_NAME` in `alerts/config.py`, or the
reset will not find its deals.

## The routine

### 1. Live run (the day before)

    .venv/bin/python run.py --include-sample-data

Fetches fresh scores, writes them to HubSpot and saves the demo snapshot. This is the only
command that changes the snapshot.

### 2. Preview

    .venv/bin/python preview_snapshot.py

Read every brief, reason and next step. If something is wrong, fix it and repeat step 1.

### 3. Demo run

    .venv/bin/python run.py --demo

Straight after a live run this says **0 tasks created**. That is correct: they already exist.

### 4. Check HubSpot

Open the **Accounts needing attention** view. See "What to click" below.

### 5. Reset

    .venv/bin/python reset_demo.py

Read the list, then type `yes`. To look without changing anything, add `--list`.

### 6. Check HubSpot is empty

- The **Accounts needing attention** view has no companies.
- No tasks start with **[Account Health]**.
- The **Expansion** deal pipeline has none of the workflow's deals.

Companies, sample renewal dates and anything you made by hand are still there.

### 7. Demo run again (on the call)

In Claude Code type:

    /health-check

Or run `.venv/bin/python run.py --demo`. Tasks are created on screen.
Allow a minute afterwards for the HubSpot workflow to create the Expansion deals.

## What to click

1. **Accounts needing attention** view: "This is the CSM's Monday list."
2. Open an **At risk** company: health score, brief, top risk reason and suggested next step.
3. Open its **[Account Health]** task: the title leads with the newest event. Show the reasons,
   the CQC or Companies House links, what the inspection found weak and the Birdie feature that
   helps, and the suggested next step. "The CSM decides what to say. Nothing goes to the customer."
4. Go to **CRM > Deals**, pick the **Expansion** pipeline: the workflow created a deal for each new branch.

Anything marked **(sample data)** is made up: product usage and renewal dates.

## Before the call

- Do steps 1 to 6, so HubSpot is empty and ready.
- Open the HubSpot tabs in advance.
