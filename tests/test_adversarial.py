"""Adversarial stress tests covering extreme yields, stubs, and long schedules."""

from datetime import date, timedelta
from decimal import Decimal

from src.generator import generate_sample_curve
from src.models import (
    AmortizationType,
    BondTermSheet,
    BusinessDayRule,
    DayCountConvention,
)
from src.pricing_engine import (
    compute_effective_duration,
    compute_key_rate_durations,
    price_from_yield,
    solve_ytm,
)


def test_negative_yield_regime_and_recovery() -> None:
    """Verify negative yield pricing exceeds undiscounted flows and YTM recovers exactly."""
    bond = BondTermSheet(
        isin="NEG_YLD_01",
        face_value=Decimal("100000"),
        coupon_rate=Decimal("0.025"),
        frequency=2,
        day_count=DayCountConvention.ACT_365F,
        business_day_rule=BusinessDayRule.MODIFIED_FOLLOWING,
        amortization=AmortizationType.BULLET,
        issue_date=date(2026, 1, 15),
        settlement_date=date(2026, 1, 15),
        maturity_date=date(2031, 1, 15),
    )
    neg_ytm = Decimal("-0.0050")
    res = price_from_yield(bond, ytm=neg_ytm)

    total_coupons = sum(
        (cf.coupon_amount for cf in res.cash_flow_schedule), Decimal("0")
    )
    assert res.dirty_price > bond.face_value + total_coupons

    recovered = solve_ytm(bond, res.clean_price)
    assert abs(recovered - neg_ytm) <= Decimal("1e-11")


def test_distressed_high_yield_convergence() -> None:
    """Verify solver converges cleanly at distressed 45% yield without overflow."""
    bond = BondTermSheet(
        isin="DISTRESSED_45",
        face_value=Decimal("100000"),
        coupon_rate=Decimal("0.095"),
        frequency=2,
        day_count=DayCountConvention.ACT_365F,
        business_day_rule=BusinessDayRule.MODIFIED_FOLLOWING,
        amortization=AmortizationType.BULLET,
        issue_date=date(2024, 6, 1),
        settlement_date=date(2026, 8, 10),
        maturity_date=date(2034, 6, 1),
    )
    high_ytm = Decimal("0.45")
    res = price_from_yield(bond, ytm=high_ytm)

    assert res.clean_price > Decimal("0")
    assert res.clean_price < bond.face_value
    recovered = solve_ytm(bond, res.clean_price)
    assert abs(recovered - high_ytm) <= Decimal("1e-11")


def test_one_day_to_maturity_stub_bond() -> None:
    """Verify exact 1-day discounting and clean/dirty parity prior to maturity."""
    maturity = date(2027, 3, 17)  # Wednesday
    settlement = maturity - timedelta(days=1)
    bond = BondTermSheet(
        isin="STUB_1D",
        face_value=Decimal("100000"),
        coupon_rate=Decimal("0.073"),
        frequency=2,
        day_count=DayCountConvention.ACT_365F,
        business_day_rule=BusinessDayRule.UNADJUSTED,
        issue_date=date(2022, 3, 17),
        settlement_date=settlement,
        maturity_date=maturity,
    )
    ytm = Decimal("0.068")
    res = price_from_yield(bond, ytm=ytm)

    assert res.remaining_cash_flows == 1
    final_cf = res.cash_flow_schedule[0].total_cash_flow
    t = Decimal("1") / Decimal("365")
    base = Decimal("1") + ytm / Decimal("2")
    expected_dirty = final_cf * (-(Decimal("2") * t) * base.ln()).exp()

    assert abs(res.dirty_price - expected_dirty) <= Decimal("1e-18")
    assert abs((res.dirty_price - res.accrued_interest) - res.clean_price) <= Decimal(
        "1e-18"
    )


def test_thirty_year_monthly_amortizing_360_periods() -> None:
    """Verify 360-period monthly amortizing schedule has zero principal drift."""
    bond = BondTermSheet(
        isin="MORT_30Y_360",
        face_value=Decimal("100000.00"),
        coupon_rate=Decimal("0.0775"),
        frequency=12,
        day_count=DayCountConvention.THIRTY_360,
        business_day_rule=BusinessDayRule.MODIFIED_FOLLOWING,
        amortization=AmortizationType.AMORTIZING,
        issue_date=date(2026, 12, 4),
        settlement_date=date(2026, 12, 4),
        maturity_date=date(2056, 12, 4),
    )
    res = price_from_yield(bond, ytm=Decimal("0.075"))

    assert res.remaining_cash_flows == 360
    assert len(res.cash_flow_schedule) == 360
    total_principal = sum(
        (cf.principal_repayment for cf in res.cash_flow_schedule), Decimal("0")
    )
    assert total_principal == bond.face_value
    assert res.clean_price > Decimal("0")


def test_key_rate_duration_additive_invariant_across_maturities() -> None:
    """Verify Sum(KRDs) == Effective Duration for short, medium, and 15Y bonds."""
    curve = generate_sample_curve(valuation_date=date(2026, 12, 4))
    bonds = [
        BondTermSheet(
            isin="KRD_SHORT_1Y",
            face_value=Decimal("100000"),
            coupon_rate=Decimal("0.068"),
            frequency=2,
            day_count=DayCountConvention.ACT_365F,
            business_day_rule=BusinessDayRule.MODIFIED_FOLLOWING,
            amortization=AmortizationType.BULLET,
            issue_date=date(2026, 12, 4),
            settlement_date=date(2026, 12, 4),
            maturity_date=date(2027, 12, 4),
        ),
        BondTermSheet(
            isin="KRD_MED_5Y",
            face_value=Decimal("100000"),
            coupon_rate=Decimal("0.072"),
            frequency=2,
            day_count=DayCountConvention.ACT_365F,
            business_day_rule=BusinessDayRule.MODIFIED_FOLLOWING,
            amortization=AmortizationType.AMORTIZING,
            issue_date=date(2026, 12, 4),
            settlement_date=date(2026, 12, 4),
            maturity_date=date(2031, 12, 4),
        ),
        BondTermSheet(
            isin="KRD_LONG_15Y",
            face_value=Decimal("100000"),
            coupon_rate=Decimal("0.076"),
            frequency=2,
            day_count=DayCountConvention.ACT_365F,
            business_day_rule=BusinessDayRule.MODIFIED_FOLLOWING,
            amortization=AmortizationType.BULLET,
            issue_date=date(2026, 12, 4),
            settlement_date=date(2026, 12, 4),
            maturity_date=date(2041, 12, 4),
        ),
    ]

    for bond in bonds:
        krds = compute_key_rate_durations(bond, curve)
        eff_dur = compute_effective_duration(bond, curve)
        krd_sum = sum(krds.values(), Decimal("0"))
        assert abs(krd_sum - eff_dur) < Decimal("0.0001")
