**Submission Header:** Problem 1 – High-Precision Bond Pricing Engine

**Candidate Name:** Gowtham Abinav V P

**Institution & Roll Identifier:** College of Engineering, Guindy | 2023103516

**GitHub Repository Link:** https://github.com/Gowthamabinav-VP/yubi-challenge_bond-pricing_2023103516.git

**Target Commit Hash:** 4d55b83eb2abd875c14b5f548f581c3765968d7f


---

## 1. Problem Definition

Institutional fixed-income valuation requires exact calendar math, business-day rolling, amortization tracking, and curve-based risk decomposition without IEEE-754 floating-point drift. Standard `float64` accumulates rounding errors across long schedules, accrued-interest fractions, and finite-difference bumps, breaking clean/dirty price parity, principal reconciliation, and Key Rate Duration (KRD) additivity.

## 2. Solution Approach with Usecase

The engine executes a modular institutional valuation pipeline:

1. **Ingestion & Validation**: Parse `.json` or `.csv` term sheets (`BondTermSheet`) and spot curves (`YieldCurve`) via Pydantic v2, enforcing date ordering (`issue_date <= settlement_date < maturity_date`), zero-coupon rules, and positive tenors.
2. **Schedule & Accrual**: Build backward-stepped coupon periods with end-of-month clamping, business-day rolling (`UNADJUSTED`, `FOLLOWING`, `MODIFIED_FOLLOWING`), and exact `BULLET` or `AMORTIZING` principal schedules.
3. **Pricing & Risk**: Discount cash flows via an interpolated INR spot curve or flat yield, solve YTM from clean prices, and compute Duration, Convexity, DV01, Price Elasticity of Demand, and KRDs for hedging.

We prioritized deterministic `Decimal` accuracy and minimal dependencies (`pydantic`, `click`) over `numpy`/`scipy` float speed.

## 3. User Interface Design

- **Click CLI (`src/cli.py`)**: Exposes `run` (end-to-end tests, benchmarks, and live UI launch), `generate` (synthetic INR curve and portfolio), `price-file --input <bonds.json|csv> [--curve <curve.json|csv>] --output <valuations.json>`, `benchmark`, and `serve`.
- **Zero-CDN Tear Sheet & Interactive Upload UI (`src/report_ui.py`, `src/web_server.py`)**: Generates a self-contained HTML5 + inline `<svg>` report (`output/tear_sheet.html`) and serves an interactive local dashboard (`http://127.0.0.1:8000`) allowing evaluators to upload custom `.json`/`.csv` files, inspect side-by-side inputs/outputs, view convexity and cash-flow `<svg>` charts, verify KRD additivity, and export `valuations.json`.

## 4. System Architecture & Technical Approach

`src/__init__.py` sets global 28-digit `Decimal` precision (`ROUND_HALF_EVEN`). `src/day_count.py` implements `ACT/365F`, `ACT/360`, US `30/360`, and ISDA `ACT/ACT` year splits. `src/schedule.py` anchors backward stepping to `maturity_date` to prevent month-end drift, clamps front stubs to `issue_date`, and sets the final `AMORTIZING` principal payment to `remaining_principal` for zero remainder drift.

`src/curve.py` implements piecewise-linear spot interpolation with flat endpoint clamping and discrete discounting `exp(-f * t * ln(1 + r / f))`. `src/pricing_engine.py` uses a hybrid Newton-Raphson + bisection YTM solver (`1e-12` tolerance), computes Price Elasticity (`-D_mod * y`), and evaluates Effective Duration and KRDs via symmetric `+/-1 bps` central differences `(P_down - P_up) / (2 * P_0 * dr)`.

## 5. Invariants, Concurrency & Edge Conditions

`pytest` and `Hypothesis` (200 randomized trials) enforce four core invariants:

- **Clean/Dirty Parity**: `abs((dirty_price - accrued_interest) - clean_price) <= 1e-12`.
- **Price–YTM Round-Trip**: `abs(solve_ytm(bond, clean_price) - ytm) <= 1e-10`.
- **Inverse Monotonicity**: `dirty_price(y + 50 bps) < dirty_price(y)` and `convexity > 0`.
- **KRD Additivity**: `abs(sum(KRDs) - Effective Duration) < 1e-4` across 1Y–15Y maturities.

Adversarial tests cover `-0.50%` negative yields, `45%` distressed yields, 1-day-to-maturity stubs, and 360-period monthly amortizing schedules.

## 6. Empirical Benchmarks & Performance Metrics

Benchmarked on Python 3.11 with 28-digit `Decimal` across 10,000 heterogeneous bonds:

| Metric | Result |
| :--- | :--- |
| Total Bonds Priced | `10,000` |
| Total Wall Time (sec) | `13.8191` |
| Throughput (bonds/sec) | `723.63` |
| p50 / p95 / p99 Latency (ms) | `0.9405 / 4.4602 / 5.4473` |
| Max Round-Trip Error | `9.410103e-13` |
| Invariant Status | `PASS` |

## 7. Trade-Off Analysis & Scalability Limits

Software 28-digit `Decimal` `.ln()` and `.exp()` calls trade ~10x raw speed vs. hardware `float64`, and single-process Python faces GIL contention at 10x scale (100k+ bonds/sec). Scaling horizontally without losing decimal exactness can be achieved via `ProcessPoolExecutor` batch sharding or a Rust PyO3 extension using `rust_decimal`.

## 8. AI Assistance Audit Log 

LLM coding assistants accelerated boilerplate, Pydantic schemas, and test scaffolding. Manual quantitative verification caught and fixed two AI-introduced bugs:

1. **Pydantic v2 JSON Key Serialization**: Typing `ValuationResult.key_rate_durations` as `Dict[Decimal, Decimal]` caused JSON key mismatches; resolved by using stringified tenor keys `Dict[str, Decimal]`.
2. **One-Sided KRD Convexity Drift**: Forward `+1 bps` KRD bumps introduced second-order convexity bias against `Effective Duration` on 30-year bonds; fixed using symmetric `+/-1 bps` central differences.
