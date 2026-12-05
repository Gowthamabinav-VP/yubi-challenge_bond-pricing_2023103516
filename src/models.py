"""Core domain models and validation schemas for the bond pricing engine."""

from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Dict, List, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

_ALLOWED_FREQUENCIES = frozenset({0, 1, 2, 4, 12})


class DayCountConvention(StrEnum):
    """Supported day-count conventions for accrual and discounting."""

    THIRTY_360 = "30/360"
    ACT_365F = "ACT/365F"
    ACT_360 = "ACT/360"
    ACT_ACT = "ACT/ACT"


class BusinessDayRule(StrEnum):
    """Business-day adjustment conventions for scheduled payment dates."""

    UNADJUSTED = "UNADJUSTED"
    FOLLOWING = "FOLLOWING"
    MODIFIED_FOLLOWING = "MODIFIED_FOLLOWING"


class AmortizationType(StrEnum):
    """Principal repayment structure of a bond."""

    BULLET = "BULLET"
    AMORTIZING = "AMORTIZING"


class CashFlow(BaseModel):
    """Single scheduled cash-flow period for a bond."""

    period_index: int
    accrual_start: date
    accrual_end: date
    payment_date: date
    year_fraction: Decimal
    remaining_principal_before: Decimal
    coupon_amount: Decimal
    principal_repayment: Decimal
    total_cash_flow: Decimal


class BondTermSheet(BaseModel):
    """Contractual terms and market quote inputs for a fixed-income instrument."""

    isin: str = Field(..., min_length=1)
    issuer: str = "Generic Issuer"
    face_value: Decimal = Field(..., gt=Decimal("0"))
    coupon_rate: Decimal = Field(..., ge=Decimal("0"))
    frequency: int
    day_count: DayCountConvention = DayCountConvention.ACT_365F
    business_day_rule: BusinessDayRule = BusinessDayRule.MODIFIED_FOLLOWING
    amortization: AmortizationType = AmortizationType.BULLET
    issue_date: date
    maturity_date: date
    settlement_date: date
    market_ytm: Optional[Decimal] = None
    market_clean_price: Optional[Decimal] = Field(default=None, gt=Decimal("0"))

    @field_validator("frequency")
    @classmethod
    def validate_frequency(cls, value: int) -> int:
        """Ensure coupon frequency is one of {0, 1, 2, 4, 12}."""
        if value not in _ALLOWED_FREQUENCIES:
            raise ValueError(
                f"frequency must be one of {sorted(_ALLOWED_FREQUENCIES)}, got {value}"
            )
        return value

    @model_validator(mode="after")
    def validate_dates_and_zero_coupon(self) -> "BondTermSheet":
        """Enforce date ordering and zero coupon rate for zero-coupon bonds."""
        if not (self.issue_date <= self.settlement_date < self.maturity_date):
            raise ValueError(
                "Dates must satisfy issue_date <= settlement_date < maturity_date "
                f"(got issue={self.issue_date}, settlement={self.settlement_date}, "
                f"maturity={self.maturity_date})"
            )
        if self.frequency == 0 and self.coupon_rate != Decimal("0"):
            raise ValueError(
                "coupon_rate must be Decimal('0') when frequency == 0 (Zero-Coupon)"
            )
        return self


class YieldCurve(BaseModel):
    """Spot yield curve keyed by positive year-fraction tenors."""

    valuation_date: date
    day_count: DayCountConvention = DayCountConvention.ACT_365F
    spot_rates: Dict[Decimal, Decimal]

    @field_validator("spot_rates")
    @classmethod
    def validate_spot_rates(
        cls, value: Dict[Decimal, Decimal]
    ) -> Dict[Decimal, Decimal]:
        """Ensure spot_rates is non-empty and every tenor key is strictly positive."""
        if not value:
            raise ValueError("spot_rates must not be empty")
        for tenor in value:
            if tenor <= Decimal("0"):
                raise ValueError(
                    f"All tenor keys in spot_rates must be > 0, got {tenor}"
                )
        return dict(sorted(value.items(), key=lambda item: item[0]))


class ValuationResult(BaseModel):
    """Complete bond pricing, risk sensitivity, and cash-flow output."""

    isin: str
    settlement_date: date
    accrued_days: int
    accrued_interest: Decimal
    clean_price: Decimal
    dirty_price: Decimal
    ytm: Decimal
    macaulay_duration: Decimal
    modified_duration: Decimal
    effective_duration: Optional[Decimal] = None
    convexity: Decimal
    dv01: Decimal
    price_elasticity_of_demand: Decimal
    key_rate_durations: Optional[Dict[str, Decimal]] = None
    remaining_cash_flows: int
    cash_flow_schedule: List[CashFlow] = Field(default_factory=list)
