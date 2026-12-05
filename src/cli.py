"""Click CLI for portfolio generation, batch pricing, and benchmarking."""

import csv
import io
import json
import os
import sys
import time
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import click
from pydantic import RootModel

from src.generator import generate_sample_bonds, generate_sample_curve
from src.models import AmortizationType, BondTermSheet, ValuationResult, YieldCurve
from src.pricing_engine import price_from_curve, price_from_yield, solve_ytm
from src.report_ui import generate_tear_sheet_html

_ZERO = Decimal("0")
_NS_PER_MS = Decimal("1000000")
_NS_PER_SEC = Decimal("1000000000")
_ROUND_TRIP_TOL = Decimal("1e-9")


def _percentile_ms(sorted_ns: List[int], pct: int) -> Decimal:
    """Compute the p-th percentile latency in milliseconds from sorted nanoseconds."""
    if not sorted_ns:
        return _ZERO
    idx = min(len(sorted_ns) - 1, (pct * (len(sorted_ns) - 1)) // 100)
    return Decimal(sorted_ns[idx]) / _NS_PER_MS


def _select_sample_bond(bonds: List[BondTermSheet]) -> BondTermSheet:
    """Pick a representative coupon-bearing bond (preferring amortizing) for tear sheet."""
    for bond in bonds:
        if bond.frequency > 0 and bond.amortization == AmortizationType.AMORTIZING:
            return bond
    for bond in bonds:
        if bond.frequency > 0:
            return bond
    return bonds[0]


def parse_bonds_text(content: str, ext: str) -> List[BondTermSheet]:
    """Parse and validate BondTermSheet records from JSON or CSV text."""
    normalized_ext = ext.lower().lstrip(".")
    if normalized_ext == "csv":
        bonds: List[BondTermSheet] = []
        reader = csv.DictReader(io.StringIO(content))
        for row in reader:
            cleaned: Dict[str, Any] = {
                key.strip(): (None if value == "" or value is None else value)
                for key, value in row.items()
                if key is not None
            }
            if cleaned.get("frequency") is not None:
                cleaned["frequency"] = int(cleaned["frequency"])
            bonds.append(BondTermSheet.model_validate(cleaned))
        return bonds

    stripped = content.lstrip()
    if stripped.startswith("{"):
        return [BondTermSheet.model_validate_json(content)]
    return RootModel[List[BondTermSheet]].model_validate_json(content).root


def parse_curve_text(
    content: str, ext: str, valuation_date: date
) -> YieldCurve:
    """Parse and validate a YieldCurve from JSON or CSV text."""
    normalized_ext = ext.lower().lstrip(".")
    if normalized_ext == "csv":
        spot_rates: Dict[Decimal, Decimal] = {}
        reader = csv.DictReader(io.StringIO(content))
        for row in reader:
            spot_rates[Decimal(row["tenor"].strip())] = Decimal(
                row["spot_rate"].strip()
            )
        return YieldCurve(valuation_date=valuation_date, spot_rates=spot_rates)

    return YieldCurve.model_validate_json(content)


def _load_bonds_file(input_path: Path) -> List[BondTermSheet]:
    """Load and validate BondTermSheet records from a JSON or CSV file."""
    return parse_bonds_text(
        input_path.read_text(encoding="utf-8"), input_path.suffix
    )


def _load_curve_file(curve_path: Path, valuation_date: date) -> YieldCurve:
    """Load and validate a YieldCurve from a JSON or CSV file."""
    return parse_curve_text(
        curve_path.read_text(encoding="utf-8"),
        curve_path.suffix,
        valuation_date,
    )


@click.group()
def cli() -> None:
    """High-Precision 28-Digit Decimal Bond Pricing Engine CLI."""


@cli.command()
@click.option(
    "--count",
    type=int,
    default=1000,
    show_default=True,
    help="Number of synthetic bonds to generate.",
)
@click.option(
    "--out-bonds",
    type=click.Path(dir_okay=False, path_type=Path),
    default=Path("sample_data/bonds.json"),
    show_default=True,
    help="Output JSON path for generated BondTermSheet list.",
)
@click.option(
    "--out-curve",
    type=click.Path(dir_okay=False, path_type=Path),
    default=Path("sample_data/yield_curve.json"),
    show_default=True,
    help="Output JSON path for generated YieldCurve.",
)
def generate(count: int, out_bonds: Path, out_curve: Path) -> None:
    """Generate a deterministic sample yield curve and bond portfolio."""
    if count < 0:
        raise click.BadParameter("must be non-negative", param_hint="--count")

    bonds = generate_sample_bonds(count=count)
    curve = generate_sample_curve()

    out_bonds.parent.mkdir(parents=True, exist_ok=True)
    out_curve.parent.mkdir(parents=True, exist_ok=True)

    bonds_json = RootModel[List[BondTermSheet]](bonds).model_dump_json(indent=2)
    curve_json = curve.model_dump_json(indent=2)

    out_bonds.write_text(bonds_json, encoding="utf-8")
    out_curve.write_text(curve_json, encoding="utf-8")

    click.echo(
        f"Generated {len(bonds)} bonds -> {out_bonds} and yield curve -> {out_curve}"
    )


def _execute_price_file(
    input_path: Path, curve_path: Optional[Path], output_path: Path
) -> List[ValuationResult]:
    """Load bonds (and optional curve), price all bonds, and write output JSON."""
    bonds = _load_bonds_file(input_path)

    if curve_path is not None:
        valuation_date = bonds[0].settlement_date if bonds else date.today()
        curve = _load_curve_file(curve_path, valuation_date)
        results = [
            price_from_curve(bond, curve, compute_krd=True) for bond in bonds
        ]
    else:
        results = [price_from_yield(bond) for bond in bonds]

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_json = RootModel[List[ValuationResult]](results).model_dump_json(
        indent=2
    )
    output_path.write_text(output_json, encoding="utf-8")
    return results


@cli.command(name="price-file")
@click.option(
    "--input",
    "input_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    required=True,
    help="Input JSON or CSV file containing BondTermSheet records.",
)
@click.option(
    "--curve",
    "curve_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    required=False,
    default=None,
    help="Optional YieldCurve JSON or CSV file for curve-based discounting and KRD.",
)
@click.option(
    "--output",
    "output_path",
    type=click.Path(dir_okay=False, path_type=Path),
    required=True,
    help="Output JSON path for ValuationResult list.",
)
def price_file(
    input_path: Path, curve_path: Optional[Path], output_path: Path
) -> None:
    """Price all bonds in an input JSON or CSV file against a yield curve or quotes."""
    results = _execute_price_file(input_path, curve_path, output_path)
    click.echo(f"Priced {len(results)} bonds -> {output_path}")


@cli.command()
@click.option(
    "--count",
    type=int,
    default=10000,
    show_default=True,
    help="Number of bonds to price in the benchmark run.",
)
@click.option(
    "--report",
    "report_path",
    type=click.Path(dir_okay=False, path_type=Path),
    required=True,
    help="Output JSON path for benchmark metrics.",
)
@click.option(
    "--html",
    "html_path",
    type=click.Path(dir_okay=False, path_type=Path),
    required=True,
    help="Output HTML path for the self-contained quantitative tear sheet.",
)
def benchmark(count: int, report_path: Path, html_path: Path) -> None:
    """Run throughput/latency benchmark and generate JSON + HTML tear sheet."""
    if count <= 0:
        raise click.BadParameter("must be positive", param_hint="--count")

    bonds = generate_sample_bonds(count=count)
    curve = generate_sample_curve()

    latencies_ns: List[int] = []
    valuations: List[ValuationResult] = []

    wall_start_ns = time.perf_counter_ns()
    for bond in bonds:
        t0 = time.perf_counter_ns()
        val = price_from_curve(bond, curve, compute_krd=False)
        t1 = time.perf_counter_ns()
        latencies_ns.append(t1 - t0)
        valuations.append(val)
    wall_end_ns = time.perf_counter_ns()

    total_wall_ns = wall_end_ns - wall_start_ns
    total_wall_sec = Decimal(total_wall_ns) / _NS_PER_SEC
    throughput = (
        Decimal(count) / total_wall_sec if total_wall_sec > _ZERO else _ZERO
    )

    sorted_ns = sorted(latencies_ns)
    p50_ms = _percentile_ms(sorted_ns, 50)
    p95_ms = _percentile_ms(sorted_ns, 95)
    p99_ms = _percentile_ms(sorted_ns, 99)

    subset_size = min(100, count)
    max_round_trip_err = _ZERO
    for bond, val in zip(bonds[:subset_size], valuations[:subset_size]):
        solved_ytm = solve_ytm(bond, val.clean_price)
        re_val = price_from_yield(bond, ytm=solved_ytm)
        err = abs(re_val.clean_price - val.clean_price)
        if err > max_round_trip_err:
            max_round_trip_err = err

    sample_bond = _select_sample_bond(bonds)
    sample_valuation = price_from_curve(sample_bond, curve, compute_krd=True)

    eff_dur = sample_valuation.effective_duration or _ZERO
    krd_sum = sum(
        (sample_valuation.key_rate_durations or {}).values(), _ZERO
    )
    krd_ok = abs(krd_sum - eff_dur) <= Decimal("1e-6")
    round_trip_ok = max_round_trip_err <= _ROUND_TRIP_TOL
    invariant_status = "PASS" if (krd_ok and round_trip_ok) else "FAIL"

    benchmark_metrics = {
        "total_bonds": count,
        "total_wall_time_sec": str(total_wall_sec.quantize(Decimal("0.0001"))),
        "throughput_bonds_per_sec": str(throughput.quantize(Decimal("0.01"))),
        "p50_ms": str(p50_ms.quantize(Decimal("0.0001"))),
        "p95_ms": str(p95_ms.quantize(Decimal("0.0001"))),
        "p99_ms": str(p99_ms.quantize(Decimal("0.0001"))),
        "round_trip_subset_count": subset_size,
        "max_round_trip_error": f"{max_round_trip_err:.6e}",
        "invariant_status": invariant_status,
    }

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(benchmark_metrics, indent=2), encoding="utf-8"
    )

    curve_points: List[Tuple[Decimal, Decimal]] = sorted(
        curve.spot_rates.items(), key=lambda pt: pt[0]
    )
    generate_tear_sheet_html(
        benchmark_metrics=benchmark_metrics,
        sample_bond=sample_bond,
        sample_valuation=sample_valuation,
        curve_points=curve_points,
        output_path=html_path,
    )

    click.echo("+----------------------------------+----------------------+")
    click.echo("| Benchmark Metric                 | Value                |")
    click.echo("+----------------------------------+----------------------+")
    click.echo(f"| Total Bonds Priced               | {count:<20} |")
    click.echo(
        f"| Total Wall Time (sec)            | {benchmark_metrics['total_wall_time_sec']:<20} |"
    )
    click.echo(
        f"| Throughput (bonds/sec)           | {benchmark_metrics['throughput_bonds_per_sec']:<20} |"
    )
    click.echo(
        f"| p50 Latency (ms)                 | {benchmark_metrics['p50_ms']:<20} |"
    )
    click.echo(
        f"| p95 Latency (ms)                 | {benchmark_metrics['p95_ms']:<20} |"
    )
    click.echo(
        f"| p99 Latency (ms)                 | {benchmark_metrics['p99_ms']:<20} |"
    )
    click.echo(
        f"| Max Round-Trip Error ({subset_size:>3} bonds) | {benchmark_metrics['max_round_trip_error']:<20} |"
    )
    click.echo(
        f"| Invariant Status                 | {invariant_status:<20} |"
    )
    click.echo("+----------------------------------+----------------------+")
    click.echo(f"Report JSON -> {report_path}")
    click.echo(f"Tear Sheet  -> {html_path}")


@cli.command("serve")
@click.option(
    "--host",
    type=str,
    default="127.0.0.1",
    show_default=True,
    help="Bind address for the interactive web dashboard server.",
)
@click.option(
    "--port",
    type=int,
    default=8000,
    show_default=True,
    help="TCP port for the interactive web dashboard server.",
)
def serve(host: str, port: int) -> None:
    """Launch the interactive 28-digit Decimal bond pricing web dashboard."""
    from src.web_server import run_server

    run_server(host=host, port=port)


def _is_headless_or_container() -> bool:
    """Return True when executing inside Docker, CI, or a headless Linux shell."""
    if Path("/.dockerenv").exists():
        return True
    if any(os.environ.get(var) for var in ("CI", "GITHUB_ACTIONS", "JENKINS_URL")):
        return True
    if (
        sys.platform.startswith("linux")
        and not os.environ.get("DISPLAY")
        and not os.environ.get("WAYLAND_DISPLAY")
    ):
        return True
    return False


def _print_valuation_preview(results: List[ValuationResult], limit: int = 5) -> None:
    """Print a formatted terminal summary table for the first N priced bonds."""
    border = (
        "+--------------+--------------+--------------+--------------+-----------+----------+------------+"
    )
    click.echo(border)
    click.echo(
        "| ISIN         | Clean Price  | Dirty Price  | Accrued Int  | YTM (%)   | Mod Dur  | Elasticity |"
    )
    click.echo(border)
    for res in results[:limit]:
        clean_s = f"{res.clean_price.quantize(Decimal('0.01')):>12}"
        dirty_s = f"{res.dirty_price.quantize(Decimal('0.01')):>12}"
        accr_s = f"{res.accrued_interest.quantize(Decimal('0.01')):>12}"
        ytm_s = f"{(res.ytm * Decimal('100')).quantize(Decimal('0.0001')):>9}"
        mod_s = f"{res.modified_duration.quantize(Decimal('0.0001')):>8}"
        elas_s = f"{res.price_elasticity_of_demand.quantize(Decimal('0.0001')):>10}"
        click.echo(
            f"| {res.isin:<12} | {clean_s} | {dirty_s} | {accr_s} | {ytm_s} | {mod_s} | {elas_s} |"
        )
    click.echo(border)


@cli.command("run")
@click.option(
    "--open-browser/--no-open-browser",
    default=True,
    show_default=True,
    help="Start live UI at http://127.0.0.1:8000 and open it in the browser.",
)
@click.pass_context
def run_pipeline(ctx: click.Context, open_browser: bool) -> None:
    """Execute tests, sample generation, batch pricing, and 10k-bond benchmark."""
    try:
        import pytest
    except ImportError as exc:
        raise click.ClickException(
            "pytest is required for `cli run`. Install dev dependencies with `pip install .[dev]`."
        ) from exc

    click.echo("[1/4] Running pytest suite...")
    exit_code = pytest.main(["-q"])
    if exit_code != 0:
        raise click.ClickException(f"pytest failed with exit code {exit_code}")

    bonds_path = Path("sample_data/bonds.json")
    curve_path = Path("sample_data/yield_curve.json")
    valuations_path = Path("output/valuations.json")
    report_path = Path("output/benchmark_report.json")
    html_path = Path("output/tear_sheet.html")

    click.echo("[2/4] Generating 1,000 sample bonds and INR yield curve...")
    ctx.invoke(
        generate, count=1000, out_bonds=bonds_path, out_curve=curve_path
    )

    click.echo("[3/4] Pricing sample portfolio against INR yield curve...")
    results = _execute_price_file(bonds_path, curve_path, valuations_path)
    click.echo(f"Priced {len(results)} bonds -> {valuations_path}")
    _print_valuation_preview(results, limit=5)

    click.echo("[4/4] Running 10,000-bond benchmark & generating tear sheet...")
    ctx.invoke(
        benchmark, count=10000, report_path=report_path, html_path=html_path
    )

    if open_browser and not _is_headless_or_container():
        from src.web_server import run_server

        loaded_metrics = json.loads(report_path.read_text(encoding="utf-8"))
        loaded_bonds = _load_bonds_file(bonds_path)
        valuation_date = (
            loaded_bonds[0].settlement_date if loaded_bonds else date.today()
        )
        loaded_curve = _load_curve_file(curve_path, valuation_date)
        run_server(
            host="127.0.0.1",
            port=8000,
            initial_metrics=loaded_metrics,
            initial_bonds=loaded_bonds,
            initial_curve=loaded_curve,
            open_browser=True,
            fallback_to_ephemeral=True,
        )


if __name__ == "__main__":
    cli()
