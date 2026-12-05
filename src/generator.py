"""Deterministic synthetic yield curve and bond portfolio generator."""

import random
from datetime import date, timedelta
from decimal import Decimal
from typing import List

from src.models import (
    AmortizationType,
    BondTermSheet,
    BusinessDayRule,
    DayCountConvention,
    YieldCurve,
)
from src.schedule import _add_months

_ISSUERS = (
    "Government of India",
    "NABARD",
    "REC Limited",
    "PFC Limited",
    "HDFC Bank",
    "State Bank of India",
    "NTPC Limited",
    "NHAI",
    "SIDBI",
    "LIC Housing Finance",
)

_FREQUENCIES = (0, 1, 2, 4)
_DAY_COUNTS = (
    DayCountConvention.THIRTY_360,
    DayCountConvention.ACT_365F,
    DayCountConvention.ACT_360,
    DayCountConvention.ACT_ACT,
)
_BIZ_RULES = (
    BusinessDayRule.MODIFIED_FOLLOWING,
    BusinessDayRule.FOLLOWING,
)
_AMORT_TYPES = (
    AmortizationType.BULLET,
    AmortizationType.AMORTIZING,
)

_FACE_VALUE = Decimal("100000.00")
_TEN_THOUSAND = Decimal("10000")
_ZERO = Decimal("0")


def generate_sample_curve(valuation_date: date = date(2026, 12, 4)) -> YieldCurve:
    """Build a 9-node upward-sloping INR sovereign/corporate spot yield curve."""
    spot_rates = {
        Decimal("0.25"): Decimal("0.0645"),
        Decimal("0.5"): Decimal("0.0658"),
        Decimal("1.0"): Decimal("0.0672"),
        Decimal("2.0"): Decimal("0.0686"),
        Decimal("3.0"): Decimal("0.0698"),
        Decimal("5.0"): Decimal("0.0712"),
        Decimal("7.0"): Decimal("0.0725"),
        Decimal("10.0"): Decimal("0.0736"),
        Decimal("15.0"): Decimal("0.0748"),
    }
    return YieldCurve(
        valuation_date=valuation_date,
        day_count=DayCountConvention.ACT_365F,
        spot_rates=spot_rates,
    )


def generate_sample_bonds(
    count: int,
    seed: int = 42,
    settlement_date: date = date(2026, 12, 4),
) -> List[BondTermSheet]:
    """Deterministically generate count diverse, valid BondTermSheet instances."""
    if count < 0:
        raise ValueError(f"count must be non-negative, got {count}")

    rng = random.Random(seed)
    bonds: List[BondTermSheet] = []

    for i in range(count):
        series_block = (i // 1000) + 1
        seq_in_block = i % 1000
        isin = f"INE{series_block:03d}A07{seq_in_block:03d}"

        issuer = rng.choice(_ISSUERS)
        frequency = rng.choice(_FREQUENCIES)
        coupon_rate = (
            _ZERO
            if frequency == 0
            else Decimal(rng.randint(620, 950)) / _TEN_THOUSAND
        )
        day_count = rng.choice(_DAY_COUNTS)
        business_day_rule = rng.choice(_BIZ_RULES)
        amortization = rng.choice(_AMORT_TYPES)

        issue_offset_days = rng.randint(0, 1825)
        issue_date = settlement_date - timedelta(days=issue_offset_days)
        maturity_months = rng.randint(6, 180)
        maturity_date = _add_months(settlement_date, maturity_months)

        market_ytm = Decimal(rng.randint(650, 880)) / _TEN_THOUSAND

        bonds.append(
            BondTermSheet(
                isin=isin,
                issuer=issuer,
                face_value=_FACE_VALUE,
                coupon_rate=coupon_rate,
                frequency=frequency,
                day_count=day_count,
                business_day_rule=business_day_rule,
                amortization=amortization,
                issue_date=issue_date,
                maturity_date=maturity_date,
                settlement_date=settlement_date,
                market_ytm=market_ytm,
            )
        )

    return bonds
