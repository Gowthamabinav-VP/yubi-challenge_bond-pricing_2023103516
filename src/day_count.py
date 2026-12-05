"""Day-count convention calculations using exact 28-digit Decimal arithmetic."""

from datetime import date
from decimal import Decimal

from src.models import DayCountConvention

_DAYS_360 = Decimal("360")
_DAYS_365 = Decimal("365")
_DAYS_366 = Decimal("366")
_ZERO = Decimal("0")
_ONE = Decimal("1")


def is_leap_year(year: int) -> bool:
    """Return True if the given Gregorian calendar year is a leap year."""
    return (year % 4 == 0 and year % 100 != 0) or (year % 400 == 0)


def actual_days(start: date, end: date) -> int:
    """Return the exact number of calendar days between start and end."""
    if end < start:
        raise ValueError(f"end date ({end}) must not be before start date ({start})")
    return (end - start).days


def _year_basis(year: int) -> Decimal:
    """Return the actual number of days in the specified calendar year."""
    return _DAYS_366 if is_leap_year(year) else _DAYS_365


def year_fraction(
    start: date, end: date, convention: DayCountConvention
) -> Decimal:
    """Compute the accrual year fraction between start and end."""
    if end < start:
        raise ValueError(f"end date ({end}) must not be before start date ({start})")
    if end == start:
        return _ZERO

    if convention == DayCountConvention.ACT_365F:
        return Decimal(actual_days(start, end)) / _DAYS_365

    if convention == DayCountConvention.ACT_360:
        return Decimal(actual_days(start, end)) / _DAYS_360

    if convention == DayCountConvention.THIRTY_360:
        d1 = min(start.day, 30)
        d2 = 30 if (end.day == 31 and d1 == 30) else end.day
        day_count = (
            360 * (end.year - start.year)
            + 30 * (end.month - start.month)
            + (d2 - d1)
        )
        return Decimal(day_count) / _DAYS_360

    if convention == DayCountConvention.ACT_ACT:
        if start.year == end.year:
            return Decimal(actual_days(start, end)) / _year_basis(start.year)

        start_year_end = date(start.year + 1, 1, 1)
        end_year_start = date(end.year, 1, 1)
        days_in_start = (start_year_end - start).days
        days_in_end = (end - end_year_start).days
        full_intermediate_years = Decimal(end.year - start.year - 1)

        return (
            Decimal(days_in_start) / _year_basis(start.year)
            + full_intermediate_years
            + Decimal(days_in_end) / _year_basis(end.year)
        )

    raise ValueError(f"Unsupported day count convention: {convention}")
