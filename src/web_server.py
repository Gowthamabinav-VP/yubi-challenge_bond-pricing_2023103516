"""Multi-threaded HTTP server for the interactive bond pricing dashboard."""

import json
import time
import webbrowser
from datetime import date
from decimal import Decimal
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple

from pydantic import ValidationError

from src.cli import _percentile_ms, _select_sample_bond, parse_bonds_text, parse_curve_text
from src.generator import generate_sample_bonds, generate_sample_curve
from src.models import BondTermSheet, ValuationResult, YieldCurve
from src.pricing_engine import price_from_curve, price_from_yield, solve_ytm
from src.report_ui import render_tear_sheet_html

_ZERO = Decimal("0")
_NS_PER_SEC = Decimal("1000000000")
_ROUND_TRIP_TOL = Decimal("1e-9")


def _evaluate_batch(
    bonds: List[BondTermSheet],
    curve: Optional[YieldCurve],
) -> Tuple[Dict[str, Any], List[ValuationResult]]:
    """Price a bond batch, measure latencies, and verify core invariants."""
    if not bonds:
        raise ValueError("Input bond portfolio must contain at least one bond.")

    latencies_ns: List[int] = []
    valuations: List[ValuationResult] = []

    wall_start_ns = time.perf_counter_ns()
    for bond in bonds:
        t0 = time.perf_counter_ns()
        val = (
            price_from_curve(bond, curve, compute_krd=True)
            if curve is not None
            else price_from_yield(bond)
        )
        t1 = time.perf_counter_ns()
        latencies_ns.append(t1 - t0)
        valuations.append(val)
    wall_end_ns = time.perf_counter_ns()

    total_wall_ns = max(1, wall_end_ns - wall_start_ns)
    total_wall_sec = Decimal(total_wall_ns) / _NS_PER_SEC
    throughput = Decimal(len(bonds)) / total_wall_sec

    sorted_ns = sorted(latencies_ns)
    p50_ms = _percentile_ms(sorted_ns, 50)
    p95_ms = _percentile_ms(sorted_ns, 95)
    p99_ms = _percentile_ms(sorted_ns, 99)

    subset_size = min(50, len(bonds))
    max_round_trip_err = _ZERO
    for bond, val in zip(bonds[:subset_size], valuations[:subset_size]):
        solved_ytm = solve_ytm(bond, val.clean_price)
        re_val = price_from_yield(bond, ytm=solved_ytm)
        err = abs(re_val.clean_price - val.clean_price)
        if err > max_round_trip_err:
            max_round_trip_err = err

    krd_ok = True
    if curve is not None:
        sample_val = valuations[0]
        eff_dur = sample_val.effective_duration or _ZERO
        krd_sum = sum((sample_val.key_rate_durations or {}).values(), _ZERO)
        krd_ok = abs(krd_sum - eff_dur) <= Decimal("1e-6")

    round_trip_ok = max_round_trip_err <= _ROUND_TRIP_TOL
    invariant_status = "PASS" if (krd_ok and round_trip_ok) else "FAIL"

    metrics: Dict[str, Any] = {
        "total_bonds": len(bonds),
        "total_wall_time_sec": str(total_wall_sec.quantize(Decimal("0.0001"))),
        "throughput_bonds_per_sec": str(throughput.quantize(Decimal("0.01"))),
        "p50_ms": str(p50_ms.quantize(Decimal("0.0001"))),
        "p95_ms": str(p95_ms.quantize(Decimal("0.0001"))),
        "p99_ms": str(p99_ms.quantize(Decimal("0.0001"))),
        "round_trip_subset_count": subset_size,
        "max_round_trip_error": f"{max_round_trip_err:.6e}",
        "invariant_status": invariant_status,
    }
    return metrics, valuations


def process_price_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Validate and price a JSON/CSV payload for POST /api/price."""
    bonds_content = payload.get("bonds_content")
    if not isinstance(bonds_content, str) or not bonds_content.strip():
        raise ValueError("Missing or empty 'bonds_content' in request payload.")

    bonds_ext = str(payload.get("bonds_ext") or ".json")
    bonds = parse_bonds_text(bonds_content, bonds_ext)
    if not bonds:
        raise ValueError("No bond records found in uploaded input.")

    curve_content = payload.get("curve_content")
    curve: Optional[YieldCurve] = None
    curve_points: List[List[str]] = []
    if isinstance(curve_content, str) and curve_content.strip():
        curve_ext = str(payload.get("curve_ext") or ".json")
        valuation_date: date = bonds[0].settlement_date
        curve = parse_curve_text(curve_content, curve_ext, valuation_date)
        curve_points = [
            [str(tenor), str(rate)]
            for tenor, rate in sorted(curve.spot_rates.items(), key=lambda pt: pt[0])
        ]

    metrics, valuations = _evaluate_batch(bonds, curve)
    return {
        "metrics": metrics,
        "valuations": [v.model_dump(mode="json") for v in valuations],
        "bonds": [b.model_dump(mode="json") for b in bonds],
        "curve_points": curve_points,
    }


def render_initial_dashboard_html(
    initial_metrics: Optional[Dict[str, Any]] = None,
    initial_bonds: Optional[List[BondTermSheet]] = None,
    initial_curve: Optional[YieldCurve] = None,
) -> str:
    """Render the live dashboard pre-loaded with sample or provided bonds, curve, and metrics."""
    bonds = (
        initial_bonds[:25]
        if initial_bonds
        else generate_sample_bonds(count=25)
    )
    curve = (
        initial_curve if initial_curve is not None else generate_sample_curve()
    )
    computed_metrics, valuations = _evaluate_batch(bonds, curve)
    metrics = initial_metrics if initial_metrics is not None else computed_metrics

    sample_bond = _select_sample_bond(bonds)
    sample_idx = bonds.index(sample_bond)
    sample_valuation = valuations[sample_idx]
    curve_points: List[Tuple[Decimal, Decimal]] = sorted(
        curve.spot_rates.items(), key=lambda pt: pt[0]
    )

    return render_tear_sheet_html(
        benchmark_metrics=metrics,
        sample_bond=sample_bond,
        sample_valuation=sample_valuation,
        curve_points=curve_points,
        bonds=bonds,
        valuations=valuations,
        is_live_server=True,
    )


class BondPricingHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer storing pre-rendered initial dashboard HTML."""

    def __init__(
        self,
        server_address: Tuple[str, int],
        request_handler_class: type[BaseHTTPRequestHandler],
        initial_html: str,
    ) -> None:
        self.initial_html = initial_html
        super().__init__(server_address, request_handler_class)


class BondPricingHTTPHandler(BaseHTTPRequestHandler):
    """HTTP request handler serving the dashboard UI and /api/price endpoint."""

    def _send_bytes(
        self, status: HTTPStatus, content_type: str, body: bytes
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: HTTPStatus, payload: Dict[str, Any]) -> None:
        encoded = json.dumps(payload).encode("utf-8")
        self._send_bytes(status, "application/json; charset=utf-8", encoded)

    def do_GET(self) -> None:
        """Serve the interactive quantitative tear-sheet dashboard."""
        if self.path not in ("/", "/index.html"):
            self._send_json(
                HTTPStatus.NOT_FOUND, {"error": f"Unknown route: {self.path}"}
            )
            return

        initial_html = getattr(self.server, "initial_html", None)
        if not isinstance(initial_html, str):
            initial_html = render_initial_dashboard_html()
        html_body = initial_html.encode("utf-8")
        self._send_bytes(HTTPStatus.OK, "text/html; charset=utf-8", html_body)

    def do_POST(self) -> None:
        """Accept JSON/CSV bond and curve payloads on /api/price."""
        if self.path != "/api/price":
            self._send_json(
                HTTPStatus.NOT_FOUND, {"error": f"Unknown route: {self.path}"}
            )
            return

        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_json(
                HTTPStatus.BAD_REQUEST, {"error": "Invalid Content-Length header."}
            )
            return

        if content_length <= 0:
            self._send_json(
                HTTPStatus.BAD_REQUEST, {"error": "Empty request body."}
            )
            return

        raw_body = self.rfile.read(content_length)
        try:
            payload = json.loads(raw_body.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("Request JSON body must be an object.")
            response_data = process_price_payload(payload)
            self._send_json(HTTPStatus.OK, response_data)
        except (ValidationError, ValueError, KeyError, json.JSONDecodeError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})


def create_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    initial_metrics: Optional[Dict[str, Any]] = None,
    initial_bonds: Optional[List[BondTermSheet]] = None,
    initial_curve: Optional[YieldCurve] = None,
) -> ThreadingHTTPServer:
    """Create a configured ThreadingHTTPServer pre-loaded with initial dashboard state."""
    initial_html = render_initial_dashboard_html(
        initial_metrics=initial_metrics,
        initial_bonds=initial_bonds,
        initial_curve=initial_curve,
    )
    return BondPricingHTTPServer(
        (host, port), BondPricingHTTPHandler, initial_html=initial_html
    )


def run_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    initial_metrics: Optional[Dict[str, Any]] = None,
    initial_bonds: Optional[List[BondTermSheet]] = None,
    initial_curve: Optional[YieldCurve] = None,
    open_browser: bool = False,
    fallback_to_ephemeral: bool = False,
) -> None:
    """Start the interactive bond pricing dashboard server until interrupted."""
    try:
        server = create_server(
            host=host,
            port=port,
            initial_metrics=initial_metrics,
            initial_bonds=initial_bonds,
            initial_curve=initial_curve,
        )
    except OSError:
        if not fallback_to_ephemeral or port == 0:
            raise
        server = create_server(
            host=host,
            port=0,
            initial_metrics=initial_metrics,
            initial_bonds=initial_bonds,
            initial_curve=initial_curve,
        )

    bound_host, bound_port = server.server_address
    url = f"http://{bound_host}:{bound_port}/"
    print(
        f"High-Precision Bond Pricing Dashboard listening on "
        f"{url} (Ctrl+C to stop)"
    )
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()
