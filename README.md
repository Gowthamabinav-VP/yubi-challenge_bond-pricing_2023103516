# High-Precision Deterministic Bond Pricing Engine

A deterministic, zero-float fixed-income valuation and risk-analytics engine implemented in Python 3.11+ using global **28-digit `decimal.Decimal`** arithmetic (`ROUND_HALF_EVEN`).

## Overview

Institutional fixed-income systems cannot tolerate IEEE-754 binary floating-point rounding drift across multi-decade coupon schedules, accrued-interest fractions, or finite-difference sensitivity bumps. This engine models end-to-end bond pricing and risk decomposition with exact decimal math:

- **Strict Term-Sheet & Curve Schemas (`src/models.py`)**: Pydantic v2 validation for `BondTermSheet`, `YieldCurve`, `CashFlow`, and `ValuationResult`.
- **Day-Count Conventions (`src/day_count.py`)**: Exact `ACT/365F`, `ACT/360`, US `30/360`, and ISDA `ACT/ACT` (including leap-year calendar splits).
- **Schedule & Amortization Engine (`src/schedule.py`)**: Backward period generation from maturity with front-stub clamping, `UNADJUSTED` / `FOLLOWING` / `MODIFIED_FOLLOWING` weekend rolling, and drift-free `BULLET` and `AMORTIZING` principal schedules.
- **Spot Curve & Valuation Engine (`src/curve.py`, `src/pricing_engine.py`)**: Piecewise-linear spot-rate interpolation with flat endpoint clamping, discrete compounding discount factors `exp(-f * t * ln(1 + r / f))`, hybrid Newton-Raphson + bisection YTM solver (`1e-12` tolerance), Macaulay/Modified/Effective Duration, Convexity, DV01, **Price Elasticity of Demand** (`-D_mod * y`), and symmetric `+/-1 bps` **Key Rate Durations (KRDs)**.
- **Offline Reporting, Interactive UI & CLI (`src/generator.py`, `src/report_ui.py`, `src/web_server.py`, `src/cli.py`)**: Deterministic synthetic INR portfolio/curve generation, batch `.json`/`.csv` pricing, performance benchmarking, a self-contained zero-CDN HTML5 + inline `<svg>` quantitative tear sheet, and a local standard-library HTTP server for live file uploads.

## System Architecture

```text
+-----------------------------------+       +----------------------------+

| bonds (.json/.csv)                | ----> | Pydantic v2 Validation     |
| + curve (.json/.csv) / generator  |       | (src/models.py)            |
+-----------------------------------+       +-------------+--------------+
                                                          |
                                                          v
+-----------------------------------+       +----------------------------+

| Day-Count Engine                  | <---> | Schedule & Cash-Flow Engine|
| (src/day_count.py)                |       | (src/schedule.py)          |
+-----------------------------------+       +-------------+--------------+
                                                          |
                                                          v
+-----------------------------------+       +----------------------------+

| ZeroCurveInterpolator             | <---> | Pricing Engine & YTM Solver|
| (src/curve.py)                    |       | (src/pricing_engine.py)    |
+-----------------------------------+       +-------------+--------------+
                                                          |
            +---------------------------------------------+---------------------------------------------+

            |                                             |                                             |
            v                                             v                                             v
+-----------------------+                   +---------------------------+                 +-------------------------+

| output/valuations.json|                   | output/benchmark_report   |                 | output/tear_sheet.html  |
| (ValuationResult[])   |                   | .json (KPIs & Latencies)  |                 | & Live UI (:8000)       |
+-----------------------+                   +---------------------------+                 +-------------------------+
```

## One-Command Execution

- **Local (Full Pipeline + Live Interactive Upload UI at `http://127.0.0.1:8000`):**

Runs all `pytest` suites, generates 1,000 sample bonds and the INR yield curve, writes `output/valuations.json`, runs the 10,000-bond benchmark into `output/benchmark_report.json` and `output/tear_sheet.html`, and launches the live interactive dashboard at `http://127.0.0.1:8000` in your default browser (supporting live `.json`/`.csv` uploads until `Ctrl+C`):

```bash
python -m src.cli run
```

- **Docker / Linux CI (Headless `--no-open-browser`):**

Executes the exact same test, pricing, and benchmark pipeline headlessly and exits cleanly with status `0` once static artifacts are written (completes in ~15 seconds, well within the 3-minute limit):

```bash
make run
# or via Docker:
docker build -t yubi-bond-engine . && docker run --rm yubi-bond-engine
```

Run only the unit, property-based (`Hypothesis`), and adversarial test suites:

```bash
make test
```

## CLI Reference

All commands are exposed via `python -m src.cli`:

### 1. `generate`
Generate a deterministic 9-tenor INR spot yield curve and synthetic heterogeneous bond portfolio:

```bash
python -m src.cli generate \
  --count 1000 \
  --out-bonds sample_data/bonds.json \
  --out-curve sample_data/yield_curve.json
```

### 2. `price-file`
Price a `.json` or `.csv` file of `BondTermSheet` records against an optional `.json` or `.csv` `YieldCurve` (computes Effective Duration and KRDs when `--curve` is provided; otherwise prices from `market_ytm` or solves from `market_clean_price`):

```bash
python -m src.cli price-file --input <bonds.json|bonds.csv> [--curve <curve.json|curve.csv>] --output <valuations.json>
```

### 3. `benchmark`
Benchmark valuation latency and throughput across `N` heterogeneous bonds, verify Price-YTM-Price round-trip accuracy and KRD additivity, and emit both JSON metrics and an offline HTML5 tear sheet:

```bash
python -m src.cli benchmark \
  --count 10000 \
  --report output/benchmark_report.json \
  --html output/tear_sheet.html
```

### 4. `serve`
Launch the standalone zero-dependency interactive web dashboard for live `.json`/`.csv` file uploads and instant `valuations.json` export:

```bash
python -m src.cli serve --host 127.0.0.1 --port 8000
```
