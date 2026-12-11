---
description: Run the Account Health demo and show a short summary
allowed-tools: Bash(.venv/bin/python run.py --demo)
---

Run exactly this command from the project folder, and nothing else:

    .venv/bin/python run.py --demo

This is shown on a shared screen during a live call. When it finishes, reply with only this,
filled in from the command's summary, with no introduction and no commentary:

**Account health check**

| | |
|---|---|
| Accounts checked | |
| At risk | |
| Watch | |
| Expansion opportunities | |
| Tasks created | |

Never list account names. If the command fails, say so in one sentence and show the error line.
Do not try to fix anything or run other commands.
