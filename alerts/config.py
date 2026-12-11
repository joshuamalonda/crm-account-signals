"""Every weight and threshold of the Account Health engine, in one place.

Change a number here and nothing else needs editing.
"""

# ---- Signal names (used in code, the database and HubSpot task dedupe) ----
RATING_DROPPED = "rating_dropped"
MANAGER_LEFT = "manager_left"
BRANCH_DORMANT = "branch_dormant"
BRANCH_CLOSED = "branch_closed"
NEW_OWNER = "new_owner"
ACCOUNTS_OR_INSOLVENCY = "accounts_or_insolvency"
DIRECTOR_CHANGE = "director_change"
USAGE_DROPPED = "usage_dropped"
NO_RECENT_CONTACT = "no_recent_contact"
# This one keeps its old name so branches already sent to HubSpot are not sent again
NEW_BRANCH = "new_location"
ACQUISITION = "acquisition"
RATING_IMPROVED = "rating_improved"
NEAR_PLAN_LIMIT = "near_plan_limit"

# ---- How much each signal counts ----
RISK_WEIGHTS = {
    USAGE_DROPPED: 40,
    NEW_OWNER: 40,  # enough on its own to be At risk, so a recent change of owner gets a task
    RATING_DROPPED: 30,
    ACCOUNTS_OR_INSOLVENCY: 30,
    BRANCH_DORMANT: 25,
    BRANCH_CLOSED: 20,
    MANAGER_LEFT: 10,
    NO_RECENT_CONTACT: 10,
    DIRECTOR_CHANGE: 5,
}
EXPANSION_WEIGHTS = {
    NEAR_PLAN_LIMIT: 40,
    NEW_BRANCH: 30,
    ACQUISITION: 30,
    RATING_IMPROVED: 10,
}

# ---- Combinations ----
# A manager leaving is much worse when one of these is happening on the same account
MANAGER_COMBINATION_PARTNERS = {RATING_DROPPED, NEW_OWNER, USAGE_DROPPED}
MANAGER_COMBINATION_BONUS = 20
# These never count by themselves, and cannot unlock each other
SIGNALS_THAT_NEED_ANOTHER_RISK = {DIRECTOR_CHANGE}
SIGNALS_THAT_CANNOT_UNLOCK_OTHERS = {DIRECTOR_CHANGE, NO_RECENT_CONTACT}

# ---- Recency ----
FULL_WEIGHT_UNDER_DAYS = 90   # newer than this: full weight
IGNORE_OVER_DAYS = 365        # older than this: ignored. In between: half weight
# These describe how things are today, so their age never reduces them.
# RATING_DROPPED is here because it means the rating is Requires Improvement or Inadequate right now.
SIGNALS_WITHOUT_RECENCY = {NO_RECENT_CONTACT, RATING_DROPPED}

# ---- When to create a task ----
# A task needs something new (this recent) or a renewal inside the renewal window
NEW_SIGNAL_DAYS = 90
# These are ongoing conditions, never "something new"
SIGNALS_THAT_ARE_NEVER_NEW = {NO_RECENT_CONTACT}

# ---- Renewal ----
RENEWAL_WINDOW_DAYS = 90
RENEWAL_RISK_MULTIPLIER = 2

# ---- Health bands ----
AT_RISK_SCORE = 40
WATCH_SCORE = 20
EXPANSION_SCORE = 30

# ---- Signal thresholds ----
# A vacancy that starts within this many days of registering is a new branch still hiring, not someone leaving
MANAGER_GRACE_DAYS = 90
# An owner or director recorded this soon after the company was set up is a founder, not a change
FOUNDING_PERIOD_DAYS = 30
USAGE_DROP_PERCENT = 30
NEAR_PLAN_LIMIT_PERCENT = 90
NO_CONTACT_DAYS = 60

# ---- OpenAI ----
OPENAI_MODEL = "gpt-6-luna"  # a cheap model
# US dollars per million tokens, from third-party price lists (Dec 2026). Check OpenAI's pricing page
OPENAI_INPUT_PRICE_PER_MILLION = 0.10
OPENAI_OUTPUT_PRICE_PER_MILLION = 0.50

# ---- Demo reset ----
# The HubSpot workflow stamps its name on every deal it creates, so the reset only removes those
EXPANSION_PIPELINE_NAME = "Expansion"
EXPANSION_WORKFLOW_NAME = "Expansion signal: new branch to deal + task"
