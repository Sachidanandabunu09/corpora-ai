"""Leave rules from the Leave Policy (v2). Pure Python, so they are easy to test and change."""

from dataclasses import dataclass, field
from datetime import date, timedelta

LEAVE_TYPES = ("annual", "sick", "casual")
ADVANCE_NOTICE_DAYS = {"annual": 7}  # annual leave must be requested 7 days ahead
CASUAL_MAX_DAYS = 2
SICK_BACKDATE_DAYS = 7
SICK_CERTIFICATE_AFTER_DAYS = 2

# Placeholder company holidays for the simulated company. Edit this list as needed.
# Days a new account starts with for the current year; the seed data uses the same.
DEFAULT_ENTITLEMENT = {"annual": 20, "sick": 10, "casual": 7}

COMPANY_HOLIDAYS = frozenset(
    {
        date(2026, 12, 25),
        date(2027, 1, 1),
        date(2027, 1, 26),
        date(2027, 8, 15),
        date(2027, 10, 2),
        date(2027, 12, 25),
    }
)


class LeaveRuleError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class LeaveCheck:
    days: int
    warnings: list[str] = field(default_factory=list)


def working_days(start: date, end: date, holidays: frozenset[date] = COMPANY_HOLIDAYS) -> int:
    """Days from start to end inclusive, skipping weekends and company holidays."""
    count, day = 0, start
    while day <= end:
        if day.weekday() < 5 and day not in holidays:
            count += 1
        day += timedelta(days=1)
    return count


def check_dates(
    leave_type: str,
    start: date,
    end: date,
    today: date,
    holidays: frozenset[date] = COMPANY_HOLIDAYS,
) -> LeaveCheck:
    if leave_type not in LEAVE_TYPES:
        raise LeaveRuleError(
            "invalid_leave_type", f"Leave type must be one of {', '.join(LEAVE_TYPES)}."
        )
    if end < start:
        raise LeaveRuleError("invalid_dates", "The end date cannot be before the start date.")
    if start.year != end.year:
        raise LeaveRuleError(
            "cross_year",
            "A request cannot span two calendar years. Submit one request for each year.",
        )
    days = working_days(start, end, holidays)
    if days == 0:
        raise LeaveRuleError(
            "no_working_days",
            "That range has no working days (weekends and holidays are not counted).",
        )

    if leave_type == "sick":
        if start < today - timedelta(days=SICK_BACKDATE_DAYS):
            raise LeaveRuleError(
                "past_date", f"Sick leave can be recorded up to {SICK_BACKDATE_DAYS} days late."
            )
    elif start < today:
        raise LeaveRuleError("past_date", "The start date is in the past.")
    notice = ADVANCE_NOTICE_DAYS.get(leave_type, 0)
    if notice and start < today + timedelta(days=notice):
        raise LeaveRuleError(
            "notice_too_short",
            f"{leave_type.capitalize()} leave must be requested at least {notice} days in advance.",
        )
    if leave_type == "casual" and days > CASUAL_MAX_DAYS:
        raise LeaveRuleError(
            "casual_limit", f"Casual leave is limited to {CASUAL_MAX_DAYS} consecutive days."
        )

    warnings = []
    if leave_type == "sick" and days > SICK_CERTIFICATE_AFTER_DAYS:
        warnings.append(
            "A medical certificate is required for more than 2 consecutive days of sick leave."
        )
    return LeaveCheck(days, warnings)
