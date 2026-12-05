"""High-precision bond valuation, yield solver, and risk-sensitivity engine."""

from datetime import date
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

from src.curve import ZeroCurveInterpolator
from src.day_count import actual_days, year_fraction
from src.models import BondTermSheet, CashFlow, ValuationResult, YieldCurve
from src.schedule import generate_future_cash_flows

_ZERO = Decimal("0")
_ONE = Decimal("1")
_TWO = Decimal("2")
_BPS = Decimal("0.0001")
_DEFAULT_GUESS = Decimal("0.05")
_LOW_BRACKET = Decimal("-0.50")
_HIGH_BRACKET = Decimal("5.00")
_FREQ_EPS = Decimal("1e-6")


def calculate_accrued_interest(
    bond: BondTermSheet,
    future_flows: List[CashFlow],
    curr_start: Optional[date],
    curr_end: Optional[date],
) -> Tuple[int, Decimal]:
    """Compute accrued calendar days and accrued interest at settlement."""
    if (
        bond.frequency == 0
        or bond.coupon_rate == _ZERO
        or curr_start is None
        or curr_end is None
        or bond.settlement_date <= curr_start
    ):
        return (0, _ZERO)

    accrued_days = actual_days(curr_start, bond.settlement_date)
    accrued_alpha = year_fraction(curr_start, bond.settlement_date, bond.day_count)
    active_principal = (
        future_flows[0].remaining_principal_before
        if future_flows
        else bond.face_value
    )
    accrued_interest = active_principal * bond.coupon_rate * accrued_alpha
    return (accrued_days, accrued_interest)


def _dirty_price_and_derivatives_from_yield(
    bond: BondTermSheet,
    future_flows: List[CashFlow],
    ytm: Decimal,
) -> Tuple[Decimal, Decimal, Decimal]:
    """Compute (dirty_price, macaulay_duration, convexity) for a flat annualized YTM."""
    freq = Decimal(bond.frequency if bond.frequency > 0 else 1)
    base = _ONE + (ytm / freq)
    if base <= _ZERO:
        raise ValueError("Yield below compounding lower bound")

    ln_base = base.ln()
    inv_freq = _ONE / freq

    dirty_price = _ZERO
    weighted_t = _ZERO
    conv_sum = _ZERO

    for cf in future_flows:
        t = year_fraction(bond.settlement_date, cf.payment_date, bond.day_count)
        df = (-(freq * t) * ln_base).exp()
        pv = cf.total_cash_flow * df
        dirty_price += pv
        weighted_t += t * pv
        conv_sum += pv * t * (t + inv_freq)

    if dirty_price == _ZERO:
        return (_ZERO, _ZERO, _ZERO)

    macaulay_duration = weighted_t / dirty_price
    convexity = conv_sum / (dirty_price * base * base)
    return (dirty_price, macaulay_duration, convexity)


def _solve_ytm_from_flows(
    bond: BondTermSheet,
    future_flows: List[CashFlow],
    accrued_interest: Decimal,
    target_clean_price: Decimal,
    tol: Decimal = Decimal("1e-12"),
    max_iter: int = 100,
) -> Decimal:
    """Solve YTM from precomputed future cash flows and accrued interest."""
    if not future_flows:
        raise ValueError("Cannot solve YTM for a bond with no future cash flows")

    target_dirty = target_clean_price + accrued_interest
    if target_dirty <= _ZERO:
        raise ValueError(
            f"Target dirty price must be positive, got {target_dirty}"
        )

    freq = Decimal(bond.frequency if bond.frequency > 0 else 1)
    low = max(_LOW_BRACKET, -freq + _FREQ_EPS)
    high = _HIGH_BRACKET

    y = bond.coupon_rate if bond.coupon_rate > _ZERO else _DEFAULT_GUESS
    if y <= low or y >= high:
        y = (low + high) / _TWO

    for _ in range(max_iter):
        p, mac_dur, _ = _dirty_price_and_derivatives_from_yield(
            bond, future_flows, y
        )
        diff = p - target_dirty
        if abs(diff) <= tol:
            return y

        if diff > _ZERO:
            low = y
        else:
            high = y

        dp_dy = -p * (mac_dur / (_ONE + y / freq))
        if dp_dy == _ZERO:
            y_next = (low + high) / _TWO
        else:
            y_next = y - (diff / dp_dy)
            if y_next <= low or y_next >= high:
                y_next = (low + high) / _TWO

        y = y_next

    p, _, _ = _dirty_price_and_derivatives_from_yield(bond, future_flows, y)
    if abs(p - target_dirty) <= tol:
        return y
    raise ValueError(
        f"YTM solver did not converge within {max_iter} iterations "
        f"(last residual={p - target_dirty})"
    )


def solve_ytm(
    bond: BondTermSheet,
    target_clean_price: Decimal,
    tol: Decimal = Decimal("1e-12"),
    max_iter: int = 100,
) -> Decimal:
    """Solve annualized YTM matching target_clean_price via Newton-Raphson + bisection."""
    future_flows, curr_start, curr_end = generate_future_cash_flows(bond)
    _, accrued_interest = calculate_accrued_interest(
        bond, future_flows, curr_start, curr_end
    )
    return _solve_ytm_from_flows(
        bond=bond,
        future_flows=future_flows,
        accrued_interest=accrued_interest,
        target_clean_price=target_clean_price,
        tol=tol,
        max_iter=max_iter,
    )


def _dirty_price_from_interpolator(
    bond: BondTermSheet,
    future_flows: List[CashFlow],
    interpolator: ZeroCurveInterpolator,
) -> Decimal:
    """Discount all future cash flows using a ZeroCurveInterpolator."""
    dirty_price = _ZERO
    for cf in future_flows:
        df = interpolator.discount_factor(bond.settlement_date, cf.payment_date)
        dirty_price += cf.total_cash_flow * df
    return dirty_price


def _build_valuation_result(
    bond: BondTermSheet,
    future_flows: List[CashFlow],
    accrued_days: int,
    accrued_interest: Decimal,
    dirty_price: Decimal,
    ytm: Decimal,
    macaulay_duration: Decimal,
    convexity: Decimal,
    effective_duration: Optional[Decimal] = None,
    key_rate_durations: Optional[Dict[str, Decimal]] = None,
) -> ValuationResult:
    """Assemble ValuationResult and derived risk sensitivities."""
    freq = Decimal(bond.frequency if bond.frequency > 0 else 1)
    clean_price = dirty_price - accrued_interest
    modified_duration = macaulay_duration / (_ONE + ytm / freq)
    dv01 = dirty_price * modified_duration * _BPS
    price_elasticity = -modified_duration * ytm

    return ValuationResult(
        isin=bond.isin,
        settlement_date=bond.settlement_date,
        accrued_days=accrued_days,
        accrued_interest=accrued_interest,
        clean_price=clean_price,
        dirty_price=dirty_price,
        ytm=ytm,
        macaulay_duration=macaulay_duration,
        modified_duration=modified_duration,
        effective_duration=effective_duration,
        convexity=convexity,
        dv01=dv01,
        price_elasticity_of_demand=price_elasticity,
        key_rate_durations=key_rate_durations,
        remaining_cash_flows=len(future_flows),
        cash_flow_schedule=future_flows,
    )


def price_from_yield(
    bond: BondTermSheet, ytm: Optional[Decimal] = None
) -> ValuationResult:
    """Price a bond and compute analytical risk metrics from a flat YTM or quote."""
    future_flows, curr_start, curr_end = generate_future_cash_flows(bond)
    accrued_days, accrued_interest = calculate_accrued_interest(
        bond, future_flows, curr_start, curr_end
    )

    if ytm is not None:
        resolved_ytm = ytm
    elif bond.market_ytm is not None:
        resolved_ytm = bond.market_ytm
    elif bond.market_clean_price is not None:
        resolved_ytm = _solve_ytm_from_flows(
            bond=bond,
            future_flows=future_flows,
            accrued_interest=accrued_interest,
            target_clean_price=bond.market_clean_price,
        )
    else:
        raise ValueError(
            "Must provide ytm, bond.market_ytm, or bond.market_clean_price"
        )

    dirty_price, macaulay_duration, convexity = (
        _dirty_price_and_derivatives_from_yield(bond, future_flows, resolved_ytm)
    )
    return _build_valuation_result(
        bond=bond,
        future_flows=future_flows,
        accrued_days=accrued_days,
        accrued_interest=accrued_interest,
        dirty_price=dirty_price,
        ytm=resolved_ytm,
        macaulay_duration=macaulay_duration,
        convexity=convexity,
    )


def _compute_effective_duration_from_flows(
    bond: BondTermSheet,
    future_flows: List[CashFlow],
    interpolator: ZeroCurveInterpolator,
    p0: Decimal,
    bump_bps: Decimal = _ONE,
) -> Decimal:
    """Compute effective duration from precomputed flows and base dirty price."""
    if p0 == _ZERO:
        return _ZERO
    dr = bump_bps * _BPS
    p_up = _dirty_price_from_interpolator(
        bond, future_flows, interpolator.bumped_parallel(dr)
    )
    p_down = _dirty_price_from_interpolator(
        bond, future_flows, interpolator.bumped_parallel(-dr)
    )
    return (p_down - p_up) / (_TWO * p0 * dr)


def compute_effective_duration(
    bond: BondTermSheet, curve: YieldCurve, bump_bps: Decimal = _ONE
) -> Decimal:
    """Compute effective duration via symmetric parallel shifts on the spot curve."""
    future_flows, _, _ = generate_future_cash_flows(bond)
    interpolator = ZeroCurveInterpolator(curve)
    p0 = _dirty_price_from_interpolator(bond, future_flows, interpolator)
    return _compute_effective_duration_from_flows(
        bond, future_flows, interpolator, p0, bump_bps
    )


def _compute_key_rate_durations_from_flows(
    bond: BondTermSheet,
    future_flows: List[CashFlow],
    interpolator: ZeroCurveInterpolator,
    p0: Decimal,
    bump_bps: Decimal = _ONE,
) -> Dict[str, Decimal]:
    """Compute per-tenor key rate durations from precomputed flows and base price."""
    dr = bump_bps * _BPS
    krds: Dict[str, Decimal] = {}
    for tenor in interpolator.tenors:
        if p0 == _ZERO:
            krds[str(tenor)] = _ZERO
            continue
        p_up = _dirty_price_from_interpolator(
            bond, future_flows, interpolator.bumped_tenor(tenor, dr)
        )
        p_down = _dirty_price_from_interpolator(
            bond, future_flows, interpolator.bumped_tenor(tenor, -dr)
        )
        krds[str(tenor)] = (p_down - p_up) / (_TWO * p0 * dr)
    return krds


def compute_key_rate_durations(
    bond: BondTermSheet, curve: YieldCurve, bump_bps: Decimal = _ONE
) -> Dict[str, Decimal]:
    """Compute key rate durations across every sorted tenor node on the spot curve."""
    future_flows, _, _ = generate_future_cash_flows(bond)
    interpolator = ZeroCurveInterpolator(curve)
    p0 = _dirty_price_from_interpolator(bond, future_flows, interpolator)
    return _compute_key_rate_durations_from_flows(
        bond, future_flows, interpolator, p0, bump_bps
    )


def price_from_curve(
    bond: BondTermSheet, curve: YieldCurve, compute_krd: bool = True
) -> ValuationResult:
    """Price a bond against a spot yield curve and compute full risk analytics."""
    future_flows, curr_start, curr_end = generate_future_cash_flows(bond)
    accrued_days, accrued_interest = calculate_accrued_interest(
        bond, future_flows, curr_start, curr_end
    )

    interpolator = ZeroCurveInterpolator(curve)
    dirty_price = _dirty_price_from_interpolator(bond, future_flows, interpolator)
    clean_price = dirty_price - accrued_interest

    ytm = _solve_ytm_from_flows(
        bond=bond,
        future_flows=future_flows,
        accrued_interest=accrued_interest,
        target_clean_price=clean_price,
    )
    _, macaulay_duration, convexity = _dirty_price_and_derivatives_from_yield(
        bond, future_flows, ytm
    )
    effective_duration = _compute_effective_duration_from_flows(
        bond, future_flows, interpolator, dirty_price
    )
    key_rate_durations = (
        _compute_key_rate_durations_from_flows(
            bond, future_flows, interpolator, dirty_price
        )
        if compute_krd
        else None
    )

    return _build_valuation_result(
        bond=bond,
        future_flows=future_flows,
        accrued_days=accrued_days,
        accrued_interest=accrued_interest,
        dirty_price=dirty_price,
        ytm=ytm,
        macaulay_duration=macaulay_duration,
        convexity=convexity,
        effective_duration=effective_duration,
        key_rate_durations=key_rate_durations,
    )
