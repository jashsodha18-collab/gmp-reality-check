"""The pilot and cohort selection rule, fixed on 2026-12-18 before any GMP was viewed.

Changing anything here is a new, dated revision of docs/REAL_DATA.md.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from .nse import OfficialIssue

RULE_FIXED_ON = date(2026, 12, 18)
COMPLETED_BY = date(2026, 12, 17)
COHORT_START = date(2025, 1, 1)
PILOT_SIZE = 10
# NSE main-board equity trades in EQ, or BE while in the trade-for-trade segment.
MAINBOARD_SERIES = ("EQ", "BE")

_NOT_AN_IPO = re.compile(r"\b(further public|fpo|rights)\b", re.IGNORECASE)


def is_mainboard(issue: OfficialIssue) -> bool:
    """NSE's 'Equity' security type is the main board (SME, Debt, InvITs, REITs are not)."""
    return issue.security_type.strip().upper().startswith("EQ")


def exclusion_reason(issue: OfficialIssue) -> str | None:
    if not is_mainboard(issue):
        return f"security type {issue.security_type or 'blank'!r} is not NSE main board"
    if _NOT_AN_IPO.search(issue.issue_description):
        return "not an initial public offer"
    if issue.listing_date is None:
        return "no listing date"
    if issue.listing_date > COMPLETED_BY:
        return f"listed after {COMPLETED_BY}"
    return None


@dataclass
class Selection:
    pilot: list[OfficialIssue]  # oldest first
    cohort: list[OfficialIssue]  # oldest first
    excluded: list[tuple[OfficialIssue, str]] = field(default_factory=list)
    before_cohort: int = 0  # completed main-board IPOs listed before COHORT_START


def select(issues: list[OfficialIssue]) -> Selection:
    completed: list[OfficialIssue] = []
    excluded: list[tuple[OfficialIssue, str]] = []
    seen: set[str] = set()
    for issue in issues:
        reason = exclusion_reason(issue)
        if reason is None and issue.symbol in seen:
            reason = "duplicate symbol in the official list"
        if reason is not None:
            excluded.append((issue, reason))
            continue
        seen.add(issue.symbol)
        completed.append(issue)

    def oldest_first(i: OfficialIssue) -> tuple:
        return (i.listing_date, i.symbol)

    newest_first = sorted(completed, key=lambda i: (-i.listing_date.toordinal(), i.symbol))
    pilot = sorted(newest_first[:PILOT_SIZE], key=oldest_first)
    cohort = sorted((i for i in completed if i.listing_date >= COHORT_START), key=oldest_first)
    return Selection(
        pilot=pilot,
        cohort=cohort,
        excluded=excluded,
        before_cohort=sum(1 for i in completed if i.listing_date < COHORT_START),
    )
