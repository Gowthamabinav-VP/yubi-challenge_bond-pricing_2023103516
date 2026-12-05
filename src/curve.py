"""Zero-coupon yield curve interpolation, discounting, and rate-bump utilities."""

from bisect import bisect_right
from datetime import date
from decimal import Decimal
from typing import List

from src.day_count import year_fraction
from src.models import YieldCurve

_ZERO = Decimal("0")
_ONE = Decimal("1")


class ZeroCurveInterpolator:
    """Piecewise-linear spot yield curve interpolator with 28-digit Decimal math."""

    def __init__(self, curve: YieldCurve) -> None:
        """Initialize sorted tenor and spot-rate vectors from a YieldCurve."""
        self.curve = curve
        sorted_items = sorted(curve.spot_rates.items(), key=lambda item: item[0])
        self.tenors: List[Decimal] = [item[0] for item in sorted_items]
        self.rates: List[Decimal] = [item[1] for item in sorted_items]

    def spot_rate_at(self, t: Decimal) -> Decimal:
        """Interpolate annualized spot rate at tenor t with flat endpoint clamping."""
        if t <= self.tenors[0]:
            return self.rates[0]
        if t >= self.tenors[-1]:
            return self.rates[-1]

        idx = bisect_right(self.tenors, t)
        t0 = self.tenors[idx - 1]
        t1 = self.tenors[idx]
        r0 = self.rates[idx - 1]
        r1 = self.rates[idx]

        if t == t0:
            return r0

        weight = (t - t0) / (t1 - t0)
        return r0 + weight * (r1 - r0)

    def discount_factor(
        self, settlement: date, cash_flow_date: date, compounding_freq: int = 2
    ) -> Decimal:
        """Compute discrete-compounding discount factor from settlement to cash_flow_date."""
        t = year_fraction(settlement, cash_flow_date, self.curve.day_count)
        if t <= _ZERO:
            return _ONE

        r = self.spot_rate_at(t)
        freq = Decimal(compounding_freq if compounding_freq > 0 else 1)
        base = _ONE + (r / freq)
        if base <= _ZERO:
            raise ValueError(
                f"Invalid compounding base {base} for spot rate {r} and frequency {freq}"
            )
        return (-(freq * t) * base.ln()).exp()

    def bumped_parallel(self, delta_rate: Decimal) -> "ZeroCurveInterpolator":
        """Return a new interpolator with all spot rates shifted by +delta_rate."""
        shifted_rates = {
            tenor: rate + delta_rate
            for tenor, rate in self.curve.spot_rates.items()
        }
        shifted_curve = YieldCurve(
            valuation_date=self.curve.valuation_date,
            day_count=self.curve.day_count,
            spot_rates=shifted_rates,
        )
        return ZeroCurveInterpolator(shifted_curve)

    def bumped_tenor(
        self, target_tenor: Decimal, delta_rate: Decimal
    ) -> "ZeroCurveInterpolator":
        """Return a new interpolator with only target_tenor shifted by +delta_rate."""
        if target_tenor not in self.curve.spot_rates:
            raise KeyError(f"Target tenor {target_tenor} not found in yield curve")

        shifted_rates = {
            tenor: (rate + delta_rate if tenor == target_tenor else rate)
            for tenor, rate in self.curve.spot_rates.items()
        }
        shifted_curve = YieldCurve(
            valuation_date=self.curve.valuation_date,
            day_count=self.curve.day_count,
            spot_rates=shifted_rates,
        )
        return ZeroCurveInterpolator(shifted_curve)
