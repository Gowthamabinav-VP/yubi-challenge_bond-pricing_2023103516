"""Coupon schedule generation, business-day rolling, and cash-flow projection."""

import calendar
from datetime import date, timedelta
from decimal import Decimal
from typing import List, Optional, Tuple

from src.day_count import year_fraction
from src.models import AmortizationType, BondTermSheet, BusinessDayRule, CashFlow

_ZERO = Decimal("0")


def _add_months(dt: date, months: int) -> date:
    """Add or subtract calendar months with end-of-month clamping."""
    total_months = (dt.year * 12 + (dt.month - 1)) + months
    year, month_zero = divmod(total_months, 12)
    month = month_zero + 1
    max_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(dt.day, max_day))


def roll_business_day(dt: date, rule: BusinessDayRule) -> date:
    """Adjust a scheduled payment date according to the business-day rule."""
    if rule == BusinessDayRule.UNADJUSTED:
        return dt

    weekday = dt.weekday()
    if weekday < 5:
        return dt

    shift_forward = 2 if weekday == 5 else 1
    rolled = dt + timedelta(days=shift_forward)

    if rule == BusinessDayRule.FOLLOWING:
        return rolled

    if rule == BusinessDayRule.MODIFIED_FOLLOWING:
        if rolled.month != dt.month:
            shift_backward = -1 if weekday == 5 else -2
            return dt + timedelta(days=shift_backward)
        return rolled

    raise ValueError(f"Unsupported business day rule: {rule}")


def generate_full_periods(bond: BondTermSheet) -> List[Tuple[date, date, date]]:
    """Generate (accrual_start, accrual_end, payment_date) tuples over the bond's life."""
    if bond.frequency == 0:
        return [
            (
                bond.issue_date,
                bond.maturity_date,
                roll_business_day(bond.maturity_date, bond.business_day_rule),
            )
        ]

    step_months = 12 // bond.frequency
    dates: List[date] = [bond.maturity_date]
    step = 1
    while True:
        prev_dt = _add_months(bond.maturity_date, -step * step_months)
        if prev_dt <= bond.issue_date:
            dates.append(bond.issue_date)
            break
        dates.append(prev_dt)
        step += 1

    dates.reverse()
    return [
        (
            dates[i],
            dates[i + 1],
            roll_business_day(dates[i + 1], bond.business_day_rule),
        )
        for i in range(len(dates) - 1)
    ]


def generate_future_cash_flows(
    bond: BondTermSheet,
) -> Tuple[List[CashFlow], Optional[date], Optional[date]]:
    """Project future cash flows and identify the current accrual period."""
    periods = generate_full_periods(bond)
    total_periods = len(periods)
    remaining_principal = bond.face_value
    equal_amort = (
        bond.face_value / Decimal(total_periods)
        if bond.amortization == AmortizationType.AMORTIZING
        else _ZERO
    )

    future_cash_flows: List[CashFlow] = []
    current_period_start: Optional[date] = None
    current_period_end: Optional[date] = None

    for period_index, (acc_start, acc_end, pay_dt) in enumerate(periods, start=1):
        if acc_start <= bond.settlement_date < acc_end:
            current_period_start = acc_start
            current_period_end = acc_end

        is_final = period_index == total_periods
        if bond.amortization == AmortizationType.AMORTIZING:
            principal_repay = remaining_principal if is_final else equal_amort
        elif bond.amortization == AmortizationType.BULLET:
            principal_repay = remaining_principal if is_final else _ZERO
        else:
            raise ValueError(f"Unsupported amortization type: {bond.amortization}")

        alpha = year_fraction(acc_start, acc_end, bond.day_count)
        coupon = remaining_principal * bond.coupon_rate * alpha
        total_cf = coupon + principal_repay

        if pay_dt > bond.settlement_date:
            future_cash_flows.append(
                CashFlow(
                    period_index=period_index,
                    accrual_start=acc_start,
                    accrual_end=acc_end,
                    payment_date=pay_dt,
                    year_fraction=alpha,
                    remaining_principal_before=remaining_principal,
                    coupon_amount=coupon,
                    principal_repayment=principal_repay,
                    total_cash_flow=total_cf,
                )
            )

        remaining_principal -= principal_repay

    return future_cash_flows, current_period_start, current_period_end
