"""Property-based financial invariant tests using Hypothesis and Decimal."""

from datetime import date, timedelta
from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from src.models import (
    AmortizationType,
    BondTermSheet,
    BusinessDayRule,
    DayCountConvention,
)
from src.pricing_engine import price_from_yield, solve_ytm


@st.composite
def valid_bond_and_yield(draw: st.DrawFn) -> tuple[BondTermSheet, Decimal]:
    """Generate arbitrary valid BondTermSheet instances and positive yields."""
    face_cents = draw(st.integers(min_value=10_000, max_value=100_000_000))
    face_value = Decimal(face_cents) / Decimal("100")

    frequency = draw(st.sampled_from([0, 1, 2, 4]))
    coupon_rate = (
        Decimal("0")
        if frequency == 0
        else Decimal(draw(st.integers(min_value=0, max_value=1800)))
        / Decimal("10000")
    )

    day_count = draw(st.sampled_from(list(DayCountConvention)))
    business_day_rule = draw(st.sampled_from(list(BusinessDayRule)))
    amortization = draw(st.sampled_from(list(AmortizationType)))

    issue_date = draw(
        st.dates(min_value=date(2015, 1, 1), max_value=date(2028, 12, 31))
    )
    settle_offset = draw(st.integers(min_value=0, max_value=1825))
    settlement_date = issue_date + timedelta(days=settle_offset)
    # Keep at least 10 days to maturity so weekend rolling never drops the final cash flow
    maturity_offset = draw(st.integers(min_value=10, max_value=5475))
    maturity_date = settlement_date + timedelta(days=maturity_offset)

    ytm = Decimal(draw(st.integers(min_value=10, max_value=2500))) / Decimal(
        "10000"
    )

    bond = BondTermSheet(
        isin="HYP_INV_BOND",
        face_value=face_value,
        coupon_rate=coupon_rate,
        frequency=frequency,
        day_count=day_count,
        business_day_rule=business_day_rule,
        amortization=amortization,
        issue_date=issue_date,
        settlement_date=settlement_date,
        maturity_date=maturity_date,
    )
    return bond, ytm


@settings(max_examples=200, deadline=None)
@given(data=valid_bond_and_yield())
def test_bond_pricing_core_invariants(
    data: tuple[BondTermSheet, Decimal],
) -> None:
    """Prove clean/dirty parity, round-trip YTM, inverse monotonicity, and convexity."""
    bond, ytm = data
    res = price_from_yield(bond, ytm=ytm)

    # 1. Clean / Dirty Parity
    assert (
        abs((res.dirty_price - res.accrued_interest) - res.clean_price)
        <= Decimal("1e-12")
    )

    # 2. Price <-> YTM Round-Trip
    solved = solve_ytm(bond, res.clean_price)
    assert abs(solved - ytm) <= Decimal("1e-10")

    # 3. Strict Inverse Monotonicity
    res_higher = price_from_yield(bond, ytm=ytm + Decimal("0.0050"))
    assert res_higher.dirty_price < res.dirty_price

    # 4. Positive Convexity & Negative Price Elasticity of Demand (for ytm > 0)
    assert res.convexity > Decimal("0")
    assert res.price_elasticity_of_demand < Decimal("0")
