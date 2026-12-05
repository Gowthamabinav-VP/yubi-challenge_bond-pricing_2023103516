"""Unit tests for day-count conventions and calendar arithmetic."""

from datetime import date
from decimal import Decimal

import pytest

from src.day_count import actual_days, is_leap_year, year_fraction
from src.models import DayCountConvention


def test_leap_year_rules() -> None:
    """Verify Gregorian leap-year logic including century rules."""
    assert is_leap_year(2024) is True
    assert is_leap_year(2000) is True
    assert is_leap_year(1900) is False
    assert is_leap_year(2023) is False


def test_act_365f_and_act_360_exact_fractions() -> None:
    """Verify exact Decimal fractions for ACT/365F and ACT/360."""
    start = date(2024, 1, 1)
    end = date(2024, 7, 1)
    days = actual_days(start, end)
    assert days == 182

    assert year_fraction(start, start, DayCountConvention.ACT_365F) == Decimal("0")
    assert year_fraction(start, end, DayCountConvention.ACT_365F) == (
        Decimal("182") / Decimal("365")
    )
    assert year_fraction(start, end, DayCountConvention.ACT_360) == (
        Decimal("182") / Decimal("360")
    )


def test_thirty_360_us_month_end_rules() -> None:
    """Verify US 30/360 convention across February and 30/31 month boundaries."""
    assert year_fraction(
        date(2024, 1, 31), date(2024, 2, 29), DayCountConvention.THIRTY_360
    ) == Decimal("29") / Decimal("360")

    assert year_fraction(
        date(2023, 1, 31), date(2023, 2, 28), DayCountConvention.THIRTY_360
    ) == Decimal("28") / Decimal("360")

    assert year_fraction(
        date(2024, 3, 31), date(2024, 4, 30), DayCountConvention.THIRTY_360
    ) == Decimal("30") / Decimal("360")

    assert year_fraction(
        date(2024, 1, 31), date(2024, 3, 31), DayCountConvention.THIRTY_360
    ) == Decimal("60") / Decimal("360")


def test_act_act_isda_leap_and_non_leap_splits() -> None:
    """Verify ISDA ACT/ACT split across non-leap and leap calendar years."""
    expected_cross_year = (Decimal("184") / Decimal("365")) + (
        Decimal("182") / Decimal("366")
    )
    assert (
        year_fraction(
            date(2023, 7, 1), date(2024, 7, 1), DayCountConvention.ACT_ACT
        )
        == expected_cross_year
    )

    assert year_fraction(
        date(2024, 1, 1), date(2024, 7, 1), DayCountConvention.ACT_ACT
    ) == Decimal("182") / Decimal("366")

    assert year_fraction(
        date(2023, 7, 1), date(2025, 7, 1), DayCountConvention.ACT_ACT
    ) == (
        (Decimal("184") / Decimal("365"))
        + Decimal("1")
        + (Decimal("181") / Decimal("365"))
    )


def test_invalid_date_ordering_raises_value_error() -> None:
    """Verify end < start raises ValueError across all conventions."""
    start = date(2025, 6, 15)
    end = date(2025, 6, 14)

    with pytest.raises(ValueError):
        actual_days(start, end)

    for convention in DayCountConvention:
        with pytest.raises(ValueError):
            year_fraction(start, end, convention)
