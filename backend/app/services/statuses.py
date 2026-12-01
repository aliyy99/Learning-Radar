"""Diagnosis status values (PRD 4.3) and their order of evidence strength."""

CONFIRMED = "confirmed_pattern"
LIKELY = "likely_misconception"
FOLLOWUP = "needs_followup"
NO_ISSUE = "no_issue_detected"
UNKNOWN = "unknown"
STATUSES = (CONFIRMED, LIKELY, FOLLOWUP, NO_ISSUE, UNKNOWN)

# From strongest to weakest evidence
STATUS_RANK = {CONFIRMED: 4, LIKELY: 3, FOLLOWUP: 2, UNKNOWN: 1, NO_ISSUE: 0}
