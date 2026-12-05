"""Self-contained offline HTML5 + inline SVG interactive quantitative tear sheet."""

import html
import json
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from src.models import BondTermSheet, ValuationResult
from src.pricing_engine import price_from_yield

_ZERO = Decimal("0")
_ONE = Decimal("1")
_HUNDRED = Decimal("100")


def _fmt_dec(value: Any, places: int = 4) -> str:
    """Format a Decimal or numeric string cleanly for display."""
    d = value if isinstance(value, Decimal) else Decimal(str(value))
    quant = Decimal("1").scaleb(-places)
    return f"{d.quantize(quant):,}"


def _scale_coord(
    val: Decimal,
    v_min: Decimal,
    v_max: Decimal,
    px_start: Decimal,
    px_end: Decimal,
) -> Decimal:
    """Linearly map val from [v_min, v_max] to [px_start, px_end] using Decimal."""
    if v_max == v_min:
        return (px_start + px_end) / Decimal("2")
    ratio = (val - v_min) / (v_max - v_min)
    return px_start + ratio * (px_end - px_start)


def _render_price_yield_svg(
    sample_bond: BondTermSheet,
    sample_valuation: ValuationResult,
) -> str:
    """Render an inline SVG chart of clean price vs. yield (1% to 15%)."""
    width = Decimal("680")
    height = Decimal("320")
    pad_l = Decimal("78")
    pad_r = Decimal("24")
    pad_t = Decimal("24")
    pad_b = Decimal("46")
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b

    yields: List[Decimal] = [
        Decimal(bps) / Decimal("10000") for bps in range(100, 1550, 50)
    ]
    points: List[Tuple[Decimal, Decimal]] = [
        (y, price_from_yield(sample_bond, ytm=y).clean_price) for y in yields
    ]

    cur_y = sample_valuation.ytm
    cur_p = sample_valuation.clean_price

    y_min = min(yields[0], cur_y)
    y_max = max(yields[-1], cur_y)
    all_prices = [p for _, p in points] + [cur_p]
    p_raw_min = min(all_prices)
    p_raw_max = max(all_prices)
    p_span = p_raw_max - p_raw_min
    p_margin = p_span * Decimal("0.08") if p_span > _ZERO else Decimal("10")
    p_min = p_raw_min - p_margin
    p_max = p_raw_max + p_margin

    poly_coords: List[str] = []
    for y_val, p_val in points:
        px = _scale_coord(y_val, y_min, y_max, pad_l, pad_l + plot_w)
        py = _scale_coord(p_val, p_min, p_max, pad_t + plot_h, pad_t)
        poly_coords.append(f"{px:.2f},{py:.2f}")

    cur_px = _scale_coord(cur_y, y_min, y_max, pad_l, pad_l + plot_w)
    cur_py = _scale_coord(cur_p, p_min, p_max, pad_t + plot_h, pad_t)

    slope_dy = Decimal("0.015")
    slope_dp = (
        -sample_valuation.modified_duration
        * sample_valuation.dirty_price
        * slope_dy
    )
    t1_y = max(y_min, cur_y - slope_dy)
    t2_y = min(y_max, cur_y + slope_dy)
    t1_p = cur_p - slope_dp * ((cur_y - t1_y) / slope_dy)
    t2_p = cur_p + slope_dp * ((t2_y - cur_y) / slope_dy)
    t1_px = _scale_coord(t1_y, y_min, y_max, pad_l, pad_l + plot_w)
    t1_py = _scale_coord(t1_p, p_min, p_max, pad_t + plot_h, pad_t)
    t2_px = _scale_coord(t2_y, y_min, y_max, pad_l, pad_l + plot_w)
    t2_py = _scale_coord(t2_p, p_min, p_max, pad_t + plot_h, pad_t)

    grid_lines: List[str] = []
    for step in range(5):
        frac = Decimal(step) / Decimal("4")
        gv_p = p_min + frac * (p_max - p_min)
        gy = _scale_coord(gv_p, p_min, p_max, pad_t + plot_h, pad_t)
        grid_lines.append(
            f'<line x1="{pad_l:.2f}" y1="{gy:.2f}" x2="{pad_l + plot_w:.2f}" y2="{gy:.2f}" '
            f'stroke="#e2e8f0" stroke-width="1" />'
        )
        grid_lines.append(
            f'<text x="{pad_l - Decimal("8"):.2f}" y="{gy + Decimal("4"):.2f}" '
            f'text-anchor="end" font-size="11" fill="#475569">{_fmt_dec(gv_p, 0)}</text>'
        )

    x_ticks: List[str] = []
    for pct in (1, 3, 5, 7, 9, 11, 13, 15):
        yv = Decimal(pct) / _HUNDRED
        if y_min <= yv <= y_max:
            gx = _scale_coord(yv, y_min, y_max, pad_l, pad_l + plot_w)
            x_ticks.append(
                f'<line x1="{gx:.2f}" y1="{pad_t:.2f}" x2="{gx:.2f}" y2="{pad_t + plot_h:.2f}" '
                f'stroke="#f1f5f9" stroke-width="1" />'
            )
            x_ticks.append(
                f'<text x="{gx:.2f}" y="{pad_t + plot_h + Decimal("18"):.2f}" '
                f'text-anchor="middle" font-size="11" fill="#475569">{pct}%</text>'
            )

    label_x = min(cur_px + Decimal("10"), pad_l + plot_w - Decimal("155"))
    label_y = max(cur_py - Decimal("12"), pad_t + Decimal("16"))

    return (
        f'<svg viewBox="0 0 {width} {height}" width="100%" height="auto" role="img" '
        f'aria-label="Price versus Yield Convexity Curve">\n'
        f'  <rect x="0" y="0" width="{width}" height="{height}" fill="#ffffff" rx="6" />\n'
        f'  {"".join(x_ticks)}\n'
        f'  {"".join(grid_lines)}\n'
        f'  <line x1="{pad_l:.2f}" y1="{pad_t:.2f}" x2="{pad_l:.2f}" y2="{pad_t + plot_h:.2f}" stroke="#94a3b8" stroke-width="1.5" />\n'
        f'  <line x1="{pad_l:.2f}" y1="{pad_t + plot_h:.2f}" x2="{pad_l + plot_w:.2f}" y2="{pad_t + plot_h:.2f}" stroke="#94a3b8" stroke-width="1.5" />\n'
        f'  <line x1="{t1_px:.2f}" y1="{t1_py:.2f}" x2="{t2_px:.2f}" y2="{t2_py:.2f}" '
        f'stroke="#f59e0b" stroke-width="1.5" stroke-dasharray="5,4" />\n'
        f'  <polyline fill="none" stroke="#2563eb" stroke-width="2.5" points="{" ".join(poly_coords)}" />\n'
        f'  <circle cx="{cur_px:.2f}" cy="{cur_py:.2f}" r="5.5" fill="#dc2626" stroke="#ffffff" stroke-width="2" />\n'
        f'  <text x="{label_x:.2f}" y="{label_y:.2f}" font-size="11" font-weight="600" fill="#0f172a">'
        f'YTM {_fmt_dec(cur_y * _HUNDRED, 2)}% | Px {_fmt_dec(cur_p, 2)}</text>\n'
        f'  <text x="{pad_l + plot_w / Decimal("2"):.2f}" y="{height - Decimal("8"):.2f}" '
        f'text-anchor="middle" font-size="12" fill="#334155">Annualized Yield to Maturity (%)</text>\n'
        f'  <text x="16" y="{pad_t + plot_h / Decimal("2"):.2f}" text-anchor="middle" font-size="12" fill="#334155" '
        f'transform="rotate(-90 16 {pad_t + plot_h / Decimal("2"):.2f})">Clean Price</text>\n'
        f'</svg>'
    )


def _render_cash_flow_svg(sample_valuation: ValuationResult) -> str:
    """Render a stacked inline SVG bar chart of coupon vs. principal cash flows."""
    width = Decimal("680")
    height = Decimal("320")
    pad_l = Decimal("78")
    pad_r = Decimal("24")
    pad_t = Decimal("30")
    pad_b = Decimal("48")
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b

    flows = sample_valuation.cash_flow_schedule
    if not flows:
        return (
            f'<svg viewBox="0 0 {width} {height}" width="100%" height="auto">'
            f'<text x="340" y="160" text-anchor="middle" font-size="13" fill="#64748b">'
            f'No future cash flows remaining.</text></svg>'
        )

    max_cf = max(cf.total_cash_flow for cf in flows)
    cf_max = max_cf * Decimal("1.10") if max_cf > _ZERO else Decimal("1")

    n = len(flows)
    slot_w = plot_w / Decimal(n)
    bar_w = min(Decimal("36"), slot_w * Decimal("0.72"))
    label_stride = max(1, (n + 11) // 12)

    grid_svg: List[str] = []
    for step in range(5):
        frac = Decimal(step) / Decimal("4")
        gv = frac * cf_max
        gy = _scale_coord(gv, _ZERO, cf_max, pad_t + plot_h, pad_t)
        grid_svg.append(
            f'<line x1="{pad_l:.2f}" y1="{gy:.2f}" x2="{pad_l + plot_w:.2f}" y2="{gy:.2f}" '
            f'stroke="#e2e8f0" stroke-width="1" />'
        )
        grid_svg.append(
            f'<text x="{pad_l - Decimal("8"):.2f}" y="{gy + Decimal("4"):.2f}" '
            f'text-anchor="end" font-size="11" fill="#475569">{_fmt_dec(gv, 0)}</text>'
        )

    bars_svg: List[str] = []
    baseline_y = pad_t + plot_h
    for idx, cf in enumerate(flows):
        cx = pad_l + (Decimal(idx) + Decimal("0.5")) * slot_w
        bx = cx - bar_w / Decimal("2")

        coupon_h = (cf.coupon_amount / cf_max) * plot_h
        principal_h = (cf.principal_repayment / cf_max) * plot_h

        coupon_y = baseline_y - coupon_h
        principal_y = coupon_y - principal_h

        if cf.coupon_amount > _ZERO:
            bars_svg.append(
                f'<rect x="{bx:.2f}" y="{coupon_y:.2f}" width="{bar_w:.2f}" height="{coupon_h:.2f}" '
                f'fill="#0ea5e9" rx="1" />'
            )
        if cf.principal_repayment > _ZERO:
            bars_svg.append(
                f'<rect x="{bx:.2f}" y="{principal_y:.2f}" width="{bar_w:.2f}" height="{principal_h:.2f}" '
                f'fill="#1e3a8a" rx="1" />'
            )

        if idx % label_stride == 0 or idx == n - 1:
            bars_svg.append(
                f'<text x="{cx:.2f}" y="{baseline_y + Decimal("16"):.2f}" '
                f'text-anchor="middle" font-size="10" fill="#475569">P{cf.period_index}</text>'
            )

    return (
        f'<svg viewBox="0 0 {width} {height}" width="100%" height="auto" role="img" '
        f'aria-label="Future Cash-Flow and Principal Amortization Chart">\n'
        f'  <rect x="0" y="0" width="{width}" height="{height}" fill="#ffffff" rx="6" />\n'
        f'  {"".join(grid_svg)}\n'
        f'  <line x1="{pad_l:.2f}" y1="{pad_t:.2f}" x2="{pad_l:.2f}" y2="{baseline_y:.2f}" stroke="#94a3b8" stroke-width="1.5" />\n'
        f'  <line x1="{pad_l:.2f}" y1="{baseline_y:.2f}" x2="{pad_l + plot_w:.2f}" y2="{baseline_y:.2f}" stroke="#94a3b8" stroke-width="1.5" />\n'
        f'  {"".join(bars_svg)}\n'
        f'  <rect x="{pad_l + Decimal("10"):.2f}" y="8" width="12" height="12" fill="#0ea5e9" rx="2" />\n'
        f'  <text x="{pad_l + Decimal("27"):.2f}" y="18" font-size="11" fill="#334155">Coupon Amount</text>\n'
        f'  <rect x="{pad_l + Decimal("135"):.2f}" y="8" width="12" height="12" fill="#1e3a8a" rx="2" />\n'
        f'  <text x="{pad_l + Decimal("152"):.2f}" y="18" font-size="11" fill="#334155">Principal Repayment</text>\n'
        f'  <text x="{pad_l + plot_w / Decimal("2"):.2f}" y="{height - Decimal("8"):.2f}" '
        f'text-anchor="middle" font-size="12" fill="#334155">Future Cash-Flow Period</text>\n'
        f'  <text x="16" y="{pad_t + plot_h / Decimal("2"):.2f}" text-anchor="middle" font-size="12" fill="#334155" '
        f'transform="rotate(-90 16 {pad_t + plot_h / Decimal("2"):.2f})">Cash Flow Amount</text>\n'
        f'</svg>'
    )


def _render_krd_table(
    sample_valuation: ValuationResult,
    curve_points: List[Tuple[Decimal, Decimal]],
) -> str:
    """Render the Key Rate Duration breakdown table and sum verification footer."""
    krds = sample_valuation.key_rate_durations
    if krds is None:
        return (
            '<p class="panel-meta">Yield curve not supplied for this valuation '
            '(priced directly from flat market quote; KRDs omitted).</p>'
        )

    eff_dur = sample_valuation.effective_duration or _ZERO
    rate_map = {str(tenor): rate for tenor, rate in curve_points}
    sorted_points = sorted(curve_points, key=lambda pt: pt[0])

    rows_html: List[str] = []
    krd_sum = _ZERO

    for tenor, spot_rate in sorted_points:
        key = str(tenor)
        krd_val = krds.get(key, _ZERO)
        krd_sum += krd_val
        pct_share = (
            (krd_val / eff_dur) * _HUNDRED if eff_dur != _ZERO else _ZERO
        )
        rows_html.append(
            "<tr>"
            f"<td>{html.escape(key)}Y</td>"
            f"<td>{_fmt_dec(spot_rate * _HUNDRED, 2)}%</td>"
            f"<td>{_fmt_dec(krd_val, 6)}</td>"
            f"<td>{_fmt_dec(pct_share, 2)}%</td>"
            "</tr>"
        )

    for key, krd_val in krds.items():
        if key not in rate_map:
            krd_sum += krd_val
            pct_share = (
                (krd_val / eff_dur) * _HUNDRED if eff_dur != _ZERO else _ZERO
            )
            rows_html.append(
                "<tr>"
                f"<td>{html.escape(key)}Y</td>"
                "<td>-</td>"
                f"<td>{_fmt_dec(krd_val, 6)}</td>"
                f"<td>{_fmt_dec(pct_share, 2)}%</td>"
                "</tr>"
            )

    diff = abs(krd_sum - eff_dur)
    krd_ok = diff <= Decimal("1e-6")
    badge_cls = "badge-pass" if krd_ok else "badge-fail"
    badge_txt = "MATCH" if krd_ok else "MISMATCH"

    return (
        "<table>\n"
        "  <thead>\n"
        "    <tr><th>Tenor Node</th><th>Spot Rate</th><th>KRD</th><th>Share of Effective Duration</th></tr>\n"
        "  </thead>\n"
        f"  <tbody>{''.join(rows_html)}</tbody>\n"
        "  <tfoot>\n"
        "    <tr>"
        "<th>Sum(KRDs)</th>"
        f"<th>Effective Dur: {_fmt_dec(eff_dur, 6)}</th>"
        f"<th>{_fmt_dec(krd_sum, 6)}</th>"
        f'<th>&Delta; = {diff:.2e} <span class="{badge_cls}">{badge_txt}</span></th>'
        "</tr>\n"
        "  </tfoot>\n"
        "</table>"
    )


def _render_inspector_rows(
    bond: BondTermSheet, val: ValuationResult
) -> Tuple[str, str]:
    """Render initial HTML definition rows for Input Term Sheet and Valuation Output."""
    mkt_ytm = (
        f"{_fmt_dec(bond.market_ytm * _HUNDRED, 4)}%"
        if bond.market_ytm is not None
        else "&mdash;"
    )
    mkt_px = (
        _fmt_dec(bond.market_clean_price, 4)
        if bond.market_clean_price is not None
        else "&mdash;"
    )
    eff_dur_txt = (
        _fmt_dec(val.effective_duration, 6)
        if val.effective_duration is not None
        else "&mdash;"
    )

    freq_map = {0: "0 (Zero-Coupon)", 1: "1 (Annual)", 2: "2 (Semi-Annual)", 4: "4 (Quarterly)", 12: "12 (Monthly)"}
    freq_label = freq_map.get(bond.frequency, str(bond.frequency))

    left_rows = "".join(
        [
            f"<div class='kv'><span>ISIN</span><strong>{html.escape(bond.isin)}</strong></div>",
            f"<div class='kv'><span>Issuer</span><strong>{html.escape(bond.issuer)}</strong></div>",
            f"<div class='kv'><span>Face Value</span><strong>{_fmt_dec(bond.face_value, 2)}</strong></div>",
            f"<div class='kv'><span>Coupon Rate</span><strong>{_fmt_dec(bond.coupon_rate * _HUNDRED, 4)}%</strong></div>",
            f"<div class='kv'><span>Frequency</span><strong>{html.escape(freq_label)}</strong></div>",
            f"<div class='kv'><span>Day Count</span><strong>{html.escape(bond.day_count.value)}</strong></div>",
            f"<div class='kv'><span>Business Day Rule</span><strong>{html.escape(bond.business_day_rule.value)}</strong></div>",
            f"<div class='kv'><span>Amortization</span><strong>{html.escape(bond.amortization.value)}</strong></div>",
            f"<div class='kv'><span>Issue / Settle / Mat</span><strong>{bond.issue_date} / {bond.settlement_date} / {bond.maturity_date}</strong></div>",
            f"<div class='kv'><span>Market Quote (YTM / Px)</span><strong>{mkt_ytm} / {mkt_px}</strong></div>",
        ]
    )

    right_rows = "".join(
        [
            f"<div class='kv'><span>Clean Price</span><strong class='mono-accent'>{_fmt_dec(val.clean_price, 6)}</strong></div>",
            f"<div class='kv'><span>Dirty Price</span><strong>{_fmt_dec(val.dirty_price, 6)}</strong></div>",
            f"<div class='kv'><span>Accrued Interest</span><strong>{_fmt_dec(val.accrued_interest, 6)} ({val.accrued_days}d)</strong></div>",
            f"<div class='kv'><span>Yield to Maturity (YTM)</span><strong class='mono-accent'>{_fmt_dec(val.ytm * _HUNDRED, 6)}%</strong></div>",
            f"<div class='kv'><span>Macaulay Duration</span><strong>{_fmt_dec(val.macaulay_duration, 6)} yrs</strong></div>",
            f"<div class='kv'><span>Modified Duration</span><strong>{_fmt_dec(val.modified_duration, 6)}</strong></div>",
            f"<div class='kv'><span>Effective Duration</span><strong>{eff_dur_txt}</strong></div>",
            f"<div class='kv'><span>Convexity</span><strong>{_fmt_dec(val.convexity, 6)}</strong></div>",
            f"<div class='kv'><span>DV01 (per Face)</span><strong>{_fmt_dec(val.dv01, 6)}</strong></div>",
            f"<div class='kv'><span>Price Elasticity of Demand</span><strong>{_fmt_dec(val.price_elasticity_of_demand, 6)}</strong></div>",
        ]
    )
    return left_rows, right_rows


def render_tear_sheet_html(
    benchmark_metrics: dict,
    sample_bond: BondTermSheet,
    sample_valuation: ValuationResult,
    curve_points: List[Tuple[Decimal, Decimal]],
    bonds: Optional[List[BondTermSheet]] = None,
    valuations: Optional[List[ValuationResult]] = None,
    is_live_server: bool = False,
) -> str:
    """Render a self-contained interactive HTML5 tear sheet as a string."""
    total_bonds = benchmark_metrics.get(
        "total_bonds", benchmark_metrics.get("count", 0)
    )
    throughput = benchmark_metrics.get("throughput_bonds_per_sec", "0")
    p50_ms = benchmark_metrics.get("p50_ms", "0")
    p95_ms = benchmark_metrics.get("p95_ms", "0")
    p99_ms = benchmark_metrics.get("p99_ms", "0")
    max_err = benchmark_metrics.get("max_round_trip_error", "0")
    invariant_status = str(benchmark_metrics.get("invariant_status", "PASS"))
    status_cls = (
        "badge-pass" if invariant_status.upper() == "PASS" else "badge-fail"
    )

    bond_list = bonds if bonds else [sample_bond]
    val_list = valuations if valuations else [sample_valuation]
    selected_idx = 0
    for idx, b in enumerate(bond_list):
        if b.isin == sample_bond.isin:
            selected_idx = idx
            break

    price_yield_svg = _render_price_yield_svg(sample_bond, sample_valuation)
    cash_flow_svg = _render_cash_flow_svg(sample_valuation)
    krd_table_html = _render_krd_table(sample_valuation, curve_points)
    left_rows_html, right_rows_html = _render_inspector_rows(
        sample_bond, sample_valuation
    )

    option_cap = min(len(bond_list), 500)
    options_html = "".join(
        f'<option value="{i}"{" selected" if i == selected_idx else ""}>'
        f'{html.escape(bond_list[i].isin)} &mdash; {html.escape(bond_list[i].issuer)} '
        f'({bond_list[i].amortization.value}, {bond_list[i].frequency}/yr)</option>'
        for i in range(option_cap)
    )

    if is_live_server:
        mode_badge_html = (
            '<span id="backend-status-badge" class="badge-live">'
            '<span class="dot-live"></span>Live 28-Digit Decimal Backend (/api/price)</span>'
        )
        mode_hint_html = (
            '<span id="backend-hint" class="mode-hint">Upload .json or .csv files and click Estimate &amp; Run Engine.</span>'
        )
    else:
        mode_badge_html = (
            '<span id="backend-status-badge" class="badge-static">'
            '<span class="dot-static"></span>Static Benchmark Snapshot</span>'
        )
        mode_hint_html = (
            '<span id="backend-hint" class="mode-hint">For live uploads run: <code>python -m src.cli serve</code></span>'
        )

    initial_state = {
        "metrics": benchmark_metrics,
        "bonds": [b.model_dump(mode="json") for b in bond_list[:option_cap]],
        "valuations": [v.model_dump(mode="json") for v in val_list[:option_cap]],
        "curve_points": [
            [str(t), str(r)]
            for t, r in sorted(curve_points, key=lambda pt: pt[0])
        ],
        "selected_index": selected_idx,
        "is_live_server": is_live_server,
    }
    safe_state_json = json.dumps(initial_state).replace("</", "<\\/")

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>High-Precision Bond Pricing Engine - Quantitative Dashboard</title>
  <style>
    :root {{
      --bg: #f1f5f9;
      --card: #ffffff;
      --ink: #0f172a;
      --muted: #475569;
      --border: #e2e8f0;
      --accent: #1e3a8a;
      --accent-2: #0284c7;
      --pass-bg: #dcfce7;
      --pass-fg: #166534;
      --fail-bg: #fee2e2;
      --fail-fg: #991b1b;
      --warn-bg: #fef3c7;
      --warn-fg: #92400e;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      padding: 24px;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--ink);
      line-height: 1.45;
    }}
    .container {{ max-width: 1320px; margin: 0 auto; }}
    header {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 14px;
      margin-bottom: 18px;
      padding: 18px 20px;
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 10px;
    }}
    h1 {{ margin: 0; font-size: 1.4rem; color: var(--accent); }}
    .subtitle {{ margin: 4px 0 0; font-size: 0.88rem; color: var(--muted); }}
    .header-badges {{ display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }}
    .badge-pass, .badge-fail, .badge-live, .badge-static {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 5px 11px;
      border-radius: 999px;
      font-size: 0.78rem;
      font-weight: 700;
      letter-spacing: 0.02em;
    }}
    .badge-pass, .badge-live {{ background: var(--pass-bg); color: var(--pass-fg); }}
    .badge-fail {{ background: var(--fail-bg); color: var(--fail-fg); }}
    .badge-static {{ background: var(--warn-bg); color: var(--warn-fg); }}
    .dot-live, .dot-static {{
      width: 8px;
      height: 8px;
      border-radius: 50%;
      display: inline-block;
    }}
    .dot-live {{ background: #16a34a; }}
    .dot-static {{ background: #d97706; }}
    .mode-hint {{ font-size: 0.8rem; color: var(--muted); }}
    code {{
      background: #e2e8f0;
      padding: 2px 6px;
      border-radius: 4px;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 0.82em;
    }}
    .upload-panel {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 16px 20px;
      margin-bottom: 18px;
    }}
    .upload-top {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 10px;
      margin-bottom: 12px;
    }}
    .upload-top h2 {{ margin: 0; font-size: 1rem; color: var(--ink); }}
    .upload-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
      gap: 12px;
      align-items: end;
    }}
    .field label {{
      display: block;
      font-size: 0.78rem;
      font-weight: 600;
      color: var(--muted);
      margin-bottom: 5px;
      text-transform: uppercase;
      letter-spacing: 0.03em;
    }}
    .field input[type="file"], select {{
      width: 100%;
      padding: 7px 10px;
      border: 1px solid #cbd5e1;
      border-radius: 6px;
      background: #f8fafc;
      font-size: 0.86rem;
      color: var(--ink);
    }}
    .btn-row {{ display: flex; gap: 10px; flex-wrap: wrap; }}
    button {{
      cursor: pointer;
      border: none;
      border-radius: 7px;
      padding: 9px 15px;
      font-size: 0.86rem;
      font-weight: 600;
      transition: background 0.15s ease;
    }}
    .btn-primary {{ background: var(--accent); color: #ffffff; }}
    .btn-primary:hover {{ background: #1e40af; }}
    .btn-primary:disabled {{ opacity: 0.6; cursor: wait; }}
    .btn-secondary {{ background: #e2e8f0; color: var(--ink); }}
    .btn-secondary:hover {{ background: #cbd5e1; }}
    .btn-outline {{
      background: #ffffff;
      color: var(--accent);
      border: 1px solid #bfdbfe;
    }}
    .btn-outline:hover {{ background: #eff6ff; }}
    .status-msg {{
      margin-top: 10px;
      padding: 8px 12px;
      border-radius: 6px;
      font-size: 0.84rem;
      display: none;
    }}
    .status-msg.error {{ display: block; background: var(--fail-bg); color: var(--fail-fg); }}
    .status-msg.info {{ display: block; background: #eff6ff; color: #1e40af; }}
    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(185px, 1fr));
      gap: 14px;
      margin-bottom: 18px;
    }}
    .kpi {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 14px 16px;
    }}
    .kpi-label {{ font-size: 0.75rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }}
    .kpi-value {{ margin-top: 6px; font-size: 1.22rem; font-weight: 700; font-variant-numeric: tabular-nums; }}
    .panel {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 16px 20px;
      margin-bottom: 18px;
    }}
    .panel h2 {{ margin: 0 0 6px; font-size: 1.04rem; color: var(--ink); }}
    .panel-meta {{ margin: 0 0 12px; font-size: 0.84rem; color: var(--muted); }}
    .inspector-bar {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 12px;
      margin-bottom: 14px;
      padding-bottom: 12px;
      border-bottom: 1px solid var(--border);
    }}
    .inspector-select-wrap {{ flex: 1 1 360px; max-width: 560px; }}
    .inspector-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(340px, 1fr));
      gap: 18px;
    }}
    .subcard {{
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 14px 16px;
      background: #f8fafc;
    }}
    .subcard h3 {{
      margin: 0 0 10px;
      font-size: 0.86rem;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      color: var(--accent);
    }}
    .kv {{
      display: flex;
      justify-content: space-between;
      align-items: baseline;
      gap: 12px;
      padding: 6px 0;
      border-bottom: 1px dashed #e2e8f0;
      font-size: 0.86rem;
    }}
    .kv:last-child {{ border-bottom: none; }}
    .kv span {{ color: var(--muted); }}
    .kv strong {{ font-variant-numeric: tabular-nums; text-align: right; }}
    .mono-accent {{ color: var(--accent); }}
    .charts-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(460px, 1fr));
      gap: 18px;
      margin-bottom: 18px;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 0.9rem;
      font-variant-numeric: tabular-nums;
    }}
    th, td {{
      padding: 9px 12px;
      border-bottom: 1px solid var(--border);
      text-align: right;
    }}
    th:first-child, td:first-child {{ text-align: left; }}
    thead th {{ background: #f1f5f9; color: #334155; font-weight: 600; }}
    tfoot th {{ background: #f8fafc; border-top: 2px solid #cbd5e1; }}
  </style>
</head>
<body>
  <div class="container">
    <header>
      <div>
        <h1>High-Precision Bond Pricing Engine &mdash; Quantitative Dashboard</h1>
        <p class="subtitle">28-Digit Decimal Fixed-Income Valuation | Zero-CDN Self-Contained Tear Sheet</p>
      </div>
      <div class="header-badges">
        {mode_badge_html}
        <span>Invariant Status: <span id="invariant-badge" class="{status_cls}">{html.escape(invariant_status)}</span></span>
      </div>
    </header>

    <section class="upload-panel">
      <div class="upload-top">
        <h2>Interactive Valuation &amp; Batch Runner</h2>
        {mode_hint_html}
      </div>
      <div class="upload-grid">
        <div class="field">
          <label for="bonds-file">Bonds File (.json or .csv)</label>
          <input id="bonds-file" type="file" accept=".json,.csv" />
        </div>
        <div class="field">
          <label for="curve-file">Yield Curve File (.json or .csv, Optional)</label>
          <input id="curve-file" type="file" accept=".json,.csv" />
        </div>
        <div class="btn-row">
          <button id="btn-load-sample" type="button" class="btn-secondary">Load Sample Data</button>
          <button id="btn-run-engine" type="button" class="btn-primary">Estimate &amp; Run Engine</button>
        </div>
      </div>
      <div id="run-status-msg" class="status-msg" role="status"></div>
    </section>

    <section class="kpi-grid">
      <div class="kpi">
        <div class="kpi-label">Total Bonds Priced</div>
        <div id="kpi-total-bonds" class="kpi-value">{int(total_bonds):,}</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Throughput</div>
        <div id="kpi-throughput" class="kpi-value">{_fmt_dec(throughput, 2)} bonds/sec</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">p50 Latency</div>
        <div id="kpi-p50" class="kpi-value">{_fmt_dec(p50_ms, 4)} ms</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">p95 Latency</div>
        <div id="kpi-p95" class="kpi-value">{_fmt_dec(p95_ms, 4)} ms</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">p99 Latency</div>
        <div id="kpi-p99" class="kpi-value">{_fmt_dec(p99_ms, 4)} ms</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">Max Round-Trip Error</div>
        <div id="kpi-max-err" class="kpi-value">{Decimal(str(max_err)):.2e}</div>
      </div>
    </section>

    <section class="panel">
      <div class="inspector-bar">
        <div class="inspector-select-wrap">
          <label for="bond-selector" style="display:block;font-size:0.75rem;font-weight:600;color:#475569;text-transform:uppercase;margin-bottom:4px;">
            Inspect Priced Bond (<span id="bond-count-label">{len(bond_list)}</span> loaded)
          </label>
          <select id="bond-selector">{options_html}</select>
        </div>
        <button id="btn-download-json" type="button" class="btn-outline">Download valuations.json</button>
      </div>
      <div class="inspector-grid">
        <div class="subcard">
          <h3>Input Term Sheet</h3>
          <div id="inspector-input">{left_rows_html}</div>
        </div>
        <div class="subcard">
          <h3>Engine Valuation Output</h3>
          <div id="inspector-output">{right_rows_html}</div>
        </div>
      </div>
    </section>

    <section class="charts-grid">
      <div class="panel" style="margin-bottom:0;">
        <h2 id="title-price-yield">Price vs. Yield Convexity Curve ({html.escape(sample_bond.isin)})</h2>
        <p id="meta-price-yield" class="panel-meta">
          Issuer: {html.escape(sample_bond.issuer)} | Coupon: {_fmt_dec(sample_bond.coupon_rate * _HUNDRED, 2)}% |
          ModDur: {_fmt_dec(sample_valuation.modified_duration, 4)} | Convexity: {_fmt_dec(sample_valuation.convexity, 4)}
        </p>
        <div id="svg-price-yield-wrap">{price_yield_svg}</div>
      </div>
      <div class="panel" style="margin-bottom:0;">
        <h2 id="title-cash-flow">Future Cash-Flow &amp; Principal Amortization Schedule</h2>
        <p id="meta-cash-flow" class="panel-meta">
          Structure: {html.escape(sample_bond.amortization.value)} | Freq: {sample_bond.frequency}/yr |
          Remaining Flows: {sample_valuation.remaining_cash_flows} | Dirty Px: {_fmt_dec(sample_valuation.dirty_price, 2)}
        </p>
        <div id="svg-cash-flow-wrap">{cash_flow_svg}</div>
      </div>
    </section>

    <section class="panel" style="margin-top:18px;">
      <h2 id="title-krd">Key Rate Duration (KRD) Breakdown &mdash; {html.escape(sample_bond.isin)}</h2>
      <p class="panel-meta">
        Verifies additive decomposition of Effective Duration across all interpolated spot-curve tenor nodes.
      </p>
      <div id="krd-table-wrap">{krd_table_html}</div>
    </section>
  </div>

  <script>
    (function () {{
      const INITIAL_STATE = {safe_state_json};
      let STATE = JSON.parse(JSON.stringify(INITIAL_STATE));
      const isFileProto = window.location.protocol === "file:";
      const liveConnected = Boolean(STATE.is_live_server) && !isFileProto;

      const els = {{
        badge: document.getElementById("backend-status-badge"),
        hint: document.getElementById("backend-hint"),
        invBadge: document.getElementById("invariant-badge"),
        bondsFile: document.getElementById("bonds-file"),
        curveFile: document.getElementById("curve-file"),
        btnSample: document.getElementById("btn-load-sample"),
        btnRun: document.getElementById("btn-run-engine"),
        btnDownload: document.getElementById("btn-download-json"),
        statusMsg: document.getElementById("run-status-msg"),
        selector: document.getElementById("bond-selector"),
        bondCountLabel: document.getElementById("bond-count-label"),
        inputBox: document.getElementById("inspector-input"),
        outputBox: document.getElementById("inspector-output"),
        svgPyWrap: document.getElementById("svg-price-yield-wrap"),
        svgCfWrap: document.getElementById("svg-cash-flow-wrap"),
        krdWrap: document.getElementById("krd-table-wrap"),
        titlePy: document.getElementById("title-price-yield"),
        metaPy: document.getElementById("meta-price-yield"),
        metaCf: document.getElementById("meta-cash-flow"),
        titleKrd: document.getElementById("title-krd"),
        kpiTotal: document.getElementById("kpi-total-bonds"),
        kpiThru: document.getElementById("kpi-throughput"),
        kpiP50: document.getElementById("kpi-p50"),
        kpiP95: document.getElementById("kpi-p95"),
        kpiP99: document.getElementById("kpi-p99"),
        kpiErr: document.getElementById("kpi-max-err")
      }};

      if (!liveConnected && els.badge && els.hint) {{
        els.badge.className = "badge-static";
        els.badge.innerHTML = '<span class="dot-static"></span>Static Benchmark Snapshot';
        els.hint.innerHTML = 'For live uploads run: <code>python -m src.cli serve</code>';
      }}

      function esc(v) {{
        return String(v)
          .replace(/&/g, "&amp;")
          .replace(/</g, "&lt;")
          .replace(/>/g, "&gt;")
          .replace(/"/g, "&quot;");
      }}

      function fmtNum(v, places) {{
        const n = Number(v);
        if (!Number.isFinite(n)) return String(v);
        return n.toLocaleString("en-US", {{
          minimumFractionDigits: places,
          maximumFractionDigits: places
        }});
      }}

      function setStatus(text, kind) {{
        els.statusMsg.textContent = text;
        els.statusMsg.className = "status-msg " + kind;
      }}

      function clearStatus() {{
        els.statusMsg.textContent = "";
        els.statusMsg.className = "status-msg";
      }}

      function parseYmd(s) {{
        const p = s.split("-").map(Number);
        return {{ y: p[0], m: p[1], d: p[2], ms: Date.UTC(p[0], p[1] - 1, p[2]) }};
      }}

      function isLeap(y) {{
        return (y % 4 === 0 && y % 100 !== 0) || y % 400 === 0;
      }}

      function yearFrac(startStr, endStr, conv) {{
        if (startStr === endStr) return 0;
        const s = parseYmd(startStr);
        const e = parseYmd(endStr);
        const days = (e.ms - s.ms) / 86400000;
        if (conv === "ACT/365F") return days / 365;
        if (conv === "ACT/360") return days / 360;
        if (conv === "30/360") {{
          const d1 = Math.min(s.d, 30);
          const d2 = (e.d === 31 && d1 === 30) ? 30 : e.d;
          return (360 * (e.y - s.y) + 30 * (e.m - s.m) + (d2 - d1)) / 360;
        }}
        if (s.y === e.y) return days / (isLeap(s.y) ? 366 : 365);
        const dStart = (Date.UTC(s.y + 1, 0, 1) - s.ms) / 86400000;
        const dEnd = (e.ms - Date.UTC(e.y, 0, 1)) / 86400000;
        return dStart / (isLeap(s.y) ? 366 : 365) + (e.y - s.y - 1) + dEnd / (isLeap(e.y) ? 366 : 365);
      }}

      function scaleCoord(v, vMin, vMax, px0, px1) {{
        if (vMax === vMin) return (px0 + px1) / 2;
        return px0 + ((v - vMin) / (vMax - vMin)) * (px1 - px0);
      }}

      function renderPriceYieldSvg(bond, val) {{
        const W = 680, H = 320, padL = 78, padR = 24, padT = 24, padB = 46;
        const plotW = W - padL - padR, plotH = H - padT - padB;
        const freq = bond.frequency > 0 ? bond.frequency : 1;
        const accrued = Number(val.accrued_interest);
        const flows = (val.cash_flow_schedule || []).map(cf => ({{
          t: yearFrac(bond.settlement_date, cf.payment_date, bond.day_count),
          amt: Number(cf.total_cash_flow)
        }}));

        const pts = [];
        for (let bps = 100; bps <= 1500; bps += 50) {{
          const y = bps / 10000;
          const base = 1 + y / freq;
          let dirty = 0;
          for (const f of flows) {{
            dirty += f.amt * Math.pow(base, -freq * f.t);
          }}
          pts.push([y, dirty - accrued]);
        }}

        const curY = Number(val.ytm);
        const curP = Number(val.clean_price);
        const yMin = Math.min(pts[0][0], curY);
        const yMax = Math.max(pts[pts.length - 1][0], curY);
        const prices = pts.map(p => p[1]).concat([curP]);
        const rawMin = Math.min(...prices), rawMax = Math.max(...prices);
        const span = rawMax - rawMin;
        const margin = span > 0 ? span * 0.08 : 10;
        const pMin = rawMin - margin, pMax = rawMax + margin;

        const poly = pts.map(([y, p]) =>
          scaleCoord(y, yMin, yMax, padL, padL + plotW).toFixed(2) + "," +
          scaleCoord(p, pMin, pMax, padT + plotH, padT).toFixed(2)
        ).join(" ");

        const curPx = scaleCoord(curY, yMin, yMax, padL, padL + plotW);
        const curPy = scaleCoord(curP, pMin, pMax, padT + plotH, padT);

        const sDy = 0.015;
        const sDp = -Number(val.modified_duration) * Number(val.dirty_price) * sDy;
        const t1Y = Math.max(yMin, curY - sDy), t2Y = Math.min(yMax, curY + sDy);
        const t1P = curP - sDp * ((curY - t1Y) / sDy);
        const t2P = curP + sDp * ((t2Y - curY) / sDy);

        let grid = "";
        for (let step = 0; step <= 4; step++) {{
          const gv = pMin + (step / 4) * (pMax - pMin);
          const gy = scaleCoord(gv, pMin, pMax, padT + plotH, padT);
          grid += `<line x1="${{padL}}" y1="${{gy.toFixed(2)}}" x2="${{padL + plotW}}" y2="${{gy.toFixed(2)}}" stroke="#e2e8f0" stroke-width="1" />`;
          grid += `<text x="${{padL - 8}}" y="${{(gy + 4).toFixed(2)}}" text-anchor="end" font-size="11" fill="#475569">${{fmtNum(gv, 0)}}</text>`;
        }}
        let xTicks = "";
        for (const pct of [1, 3, 5, 7, 9, 11, 13, 15]) {{
          const yv = pct / 100;
          if (yv >= yMin && yv <= yMax) {{
            const gx = scaleCoord(yv, yMin, yMax, padL, padL + plotW);
            xTicks += `<line x1="${{gx.toFixed(2)}}" y1="${{padT}}" x2="${{gx.toFixed(2)}}" y2="${{padT + plotH}}" stroke="#f1f5f9" stroke-width="1" />`;
            xTicks += `<text x="${{gx.toFixed(2)}}" y="${{padT + plotH + 18}}" text-anchor="middle" font-size="11" fill="#475569">${{pct}}%</text>`;
          }}
        }}
        const lblX = Math.min(curPx + 10, padL + plotW - 155);
        const lblY = Math.max(curPy - 12, padT + 16);

        return `<svg viewBox="0 0 ${{W}} ${{H}}" width="100%" height="auto" role="img" aria-label="Price versus Yield Convexity Curve">
          <rect x="0" y="0" width="${{W}}" height="${{H}}" fill="#ffffff" rx="6" />
          ${{xTicks}}${{grid}}
          <line x1="${{padL}}" y1="${{padT}}" x2="${{padL}}" y2="${{padT + plotH}}" stroke="#94a3b8" stroke-width="1.5" />
          <line x1="${{padL}}" y1="${{padT + plotH}}" x2="${{padL + plotW}}" y2="${{padT + plotH}}" stroke="#94a3b8" stroke-width="1.5" />
          <line x1="${{scaleCoord(t1Y, yMin, yMax, padL, padL + plotW).toFixed(2)}}" y1="${{scaleCoord(t1P, pMin, pMax, padT + plotH, padT).toFixed(2)}}"
                x2="${{scaleCoord(t2Y, yMin, yMax, padL, padL + plotW).toFixed(2)}}" y2="${{scaleCoord(t2P, pMin, pMax, padT + plotH, padT).toFixed(2)}}"
                stroke="#f59e0b" stroke-width="1.5" stroke-dasharray="5,4" />
          <polyline fill="none" stroke="#2563eb" stroke-width="2.5" points="${{poly}}" />
          <circle cx="${{curPx.toFixed(2)}}" cy="${{curPy.toFixed(2)}}" r="5.5" fill="#dc2626" stroke="#ffffff" stroke-width="2" />
          <text x="${{lblX.toFixed(2)}}" y="${{lblY.toFixed(2)}}" font-size="11" font-weight="600" fill="#0f172a">YTM ${{fmtNum(curY * 100, 2)}}% | Px ${{fmtNum(curP, 2)}}</text>
          <text x="${{(padL + plotW / 2).toFixed(2)}}" y="${{H - 8}}" text-anchor="middle" font-size="12" fill="#334155">Annualized Yield to Maturity (%)</text>
          <text x="16" y="${{(padT + plotH / 2).toFixed(2)}}" text-anchor="middle" font-size="12" fill="#334155" transform="rotate(-90 16 ${{(padT + plotH / 2).toFixed(2)}})">Clean Price</text>
        </svg>`;
      }}

      function renderCashFlowSvg(val) {{
        const W = 680, H = 320, padL = 78, padR = 24, padT = 30, padB = 48;
        const plotW = W - padL - padR, plotH = H - padT - padB;
        const flows = val.cash_flow_schedule || [];
        if (!flows.length) {{
          return `<svg viewBox="0 0 ${{W}} ${{H}}" width="100%" height="auto"><text x="340" y="160" text-anchor="middle" font-size="13" fill="#64748b">No future cash flows remaining.</text></svg>`;
        }}
        const maxCf = Math.max(...flows.map(f => Number(f.total_cash_flow)));
        const cfMax = maxCf > 0 ? maxCf * 1.1 : 1;
        const n = flows.length;
        const slotW = plotW / n;
        const barW = Math.min(36, slotW * 0.72);
        const stride = Math.max(1, Math.ceil(n / 12));
        const baseY = padT + plotH;

        let grid = "";
        for (let s = 0; s <= 4; s++) {{
          const gv = (s / 4) * cfMax;
          const gy = scaleCoord(gv, 0, cfMax, baseY, padT);
          grid += `<line x1="${{padL}}" y1="${{gy.toFixed(2)}}" x2="${{padL + plotW}}" y2="${{gy.toFixed(2)}}" stroke="#e2e8f0" stroke-width="1" />`;
          grid += `<text x="${{padL - 8}}" y="${{(gy + 4).toFixed(2)}}" text-anchor="end" font-size="11" fill="#475569">${{fmtNum(gv, 0)}}</text>`;
        }}

        let bars = "";
        flows.forEach((cf, idx) => {{
          const cx = padL + (idx + 0.5) * slotW;
          const bx = cx - barW / 2;
          const cAmt = Number(cf.coupon_amount);
          const pAmt = Number(cf.principal_repayment);
          const cH = (cAmt / cfMax) * plotH;
          const pH = (pAmt / cfMax) * plotH;
          const cY = baseY - cH;
          const pY = cY - pH;
          if (cAmt > 0) bars += `<rect x="${{bx.toFixed(2)}}" y="${{cY.toFixed(2)}}" width="${{barW.toFixed(2)}}" height="${{cH.toFixed(2)}}" fill="#0ea5e9" rx="1" />`;
          if (pAmt > 0) bars += `<rect x="${{bx.toFixed(2)}}" y="${{pY.toFixed(2)}}" width="${{barW.toFixed(2)}}" height="${{pH.toFixed(2)}}" fill="#1e3a8a" rx="1" />`;
          if (idx % stride === 0 || idx === n - 1) {{
            bars += `<text x="${{cx.toFixed(2)}}" y="${{baseY + 16}}" text-anchor="middle" font-size="10" fill="#475569">P${{cf.period_index}}</text>`;
          }}
        }});

        return `<svg viewBox="0 0 ${{W}} ${{H}}" width="100%" height="auto" role="img" aria-label="Future Cash-Flow and Principal Amortization Chart">
          <rect x="0" y="0" width="${{W}}" height="${{H}}" fill="#ffffff" rx="6" />
          ${{grid}}
          <line x1="${{padL}}" y1="${{padT}}" x2="${{padL}}" y2="${{baseY}}" stroke="#94a3b8" stroke-width="1.5" />
          <line x1="${{padL}}" y1="${{baseY}}" x2="${{padL + plotW}}" y2="${{baseY}}" stroke="#94a3b8" stroke-width="1.5" />
          ${{bars}}
          <rect x="${{padL + 10}}" y="8" width="12" height="12" fill="#0ea5e9" rx="2" />
          <text x="${{padL + 27}}" y="18" font-size="11" fill="#334155">Coupon Amount</text>
          <rect x="${{padL + 135}}" y="8" width="12" height="12" fill="#1e3a8a" rx="2" />
          <text x="${{padL + 152}}" y="18" font-size="11" fill="#334155">Principal Repayment</text>
          <text x="${{(padL + plotW / 2).toFixed(2)}}" y="${{H - 8}}" text-anchor="middle" font-size="12" fill="#334155">Future Cash-Flow Period</text>
          <text x="16" y="${{(padT + plotH / 2).toFixed(2)}}" text-anchor="middle" font-size="12" fill="#334155" transform="rotate(-90 16 ${{(padT + plotH / 2).toFixed(2)}})">Cash Flow Amount</text>
        </svg>`;
      }}

      function renderKrdTable(val, curvePts) {{
        const krds = val.key_rate_durations;
        if (!krds) {{
          return '<p class="panel-meta">Yield curve not supplied for this valuation (priced directly from flat market quote; KRDs omitted).</p>';
        }}
        const eff = Number(val.effective_duration || 0);
        let krdSum = 0;
        let rows = "";
        const seen = new Set();
        for (const [tenor, rate] of curvePts) {{
          const key = String(tenor);
          seen.add(key);
          const kv = Number(krds[key] || 0);
          krdSum += kv;
          const share = eff !== 0 ? (kv / eff) * 100 : 0;
          rows += `<tr><td>${{esc(key)}}Y</td><td>${{fmtNum(Number(rate) * 100, 2)}}%</td><td>${{fmtNum(kv, 6)}}</td><td>${{fmtNum(share, 2)}}%</td></tr>`;
        }}
        for (const [key, rawKv] of Object.entries(krds)) {{
          if (!seen.has(key)) {{
            const kv = Number(rawKv);
            krdSum += kv;
            const share = eff !== 0 ? (kv / eff) * 100 : 0;
            rows += `<tr><td>${{esc(key)}}Y</td><td>-</td><td>${{fmtNum(kv, 6)}}</td><td>${{fmtNum(share, 2)}}%</td></tr>`;
          }}
        }}
        const diff = Math.abs(krdSum - eff);
        const ok = diff <= 1e-6;
        return `<table>
          <thead><tr><th>Tenor Node</th><th>Spot Rate</th><th>KRD</th><th>Share of Effective Duration</th></tr></thead>
          <tbody>${{rows}}</tbody>
          <tfoot><tr><th>Sum(KRDs)</th><th>Effective Dur: ${{fmtNum(eff, 6)}}</th><th>${{fmtNum(krdSum, 6)}}</th><th>&Delta; = ${{diff.toExponential(2)}} <span class="${{ok ? "badge-pass" : "badge-fail"}}">${{ok ? "MATCH" : "MISMATCH"}}</span></th></tr></tfoot>
        </table>`;
      }}

      function renderInspector(bond, val) {{
        const freqMap = {{ 0: "0 (Zero-Coupon)", 1: "1 (Annual)", 2: "2 (Semi-Annual)", 4: "4 (Quarterly)", 12: "12 (Monthly)" }};
        const mktYtm = bond.market_ytm != null ? fmtNum(Number(bond.market_ytm) * 100, 4) + "%" : "&mdash;";
        const mktPx = bond.market_clean_price != null ? fmtNum(bond.market_clean_price, 4) : "&mdash;";
        const effTxt = val.effective_duration != null ? fmtNum(val.effective_duration, 6) : "&mdash;";

        els.inputBox.innerHTML = [
          `<div class="kv"><span>ISIN</span><strong>${{esc(bond.isin)}}</strong></div>`,
          `<div class="kv"><span>Issuer</span><strong>${{esc(bond.issuer)}}</strong></div>`,
          `<div class="kv"><span>Face Value</span><strong>${{fmtNum(bond.face_value, 2)}}</strong></div>`,
          `<div class="kv"><span>Coupon Rate</span><strong>${{fmtNum(Number(bond.coupon_rate) * 100, 4)}}%</strong></div>`,
          `<div class="kv"><span>Frequency</span><strong>${{esc(freqMap[bond.frequency] || bond.frequency)}}</strong></div>`,
          `<div class="kv"><span>Day Count</span><strong>${{esc(bond.day_count)}}</strong></div>`,
          `<div class="kv"><span>Business Day Rule</span><strong>${{esc(bond.business_day_rule)}}</strong></div>`,
          `<div class="kv"><span>Amortization</span><strong>${{esc(bond.amortization)}}</strong></div>`,
          `<div class="kv"><span>Issue / Settle / Mat</span><strong>${{esc(bond.issue_date)}} / ${{esc(bond.settlement_date)}} / ${{esc(bond.maturity_date)}}</strong></div>`,
          `<div class="kv"><span>Market Quote (YTM / Px)</span><strong>${{mktYtm}} / ${{mktPx}}</strong></div>`
        ].join("");

        els.outputBox.innerHTML = [
          `<div class="kv"><span>Clean Price</span><strong class="mono-accent">${{fmtNum(val.clean_price, 6)}}</strong></div>`,
          `<div class="kv"><span>Dirty Price</span><strong>${{fmtNum(val.dirty_price, 6)}}</strong></div>`,
          `<div class="kv"><span>Accrued Interest</span><strong>${{fmtNum(val.accrued_interest, 6)}} (${{val.accrued_days}}d)</strong></div>`,
          `<div class="kv"><span>Yield to Maturity (YTM)</span><strong class="mono-accent">${{fmtNum(Number(val.ytm) * 100, 6)}}%</strong></div>`,
          `<div class="kv"><span>Macaulay Duration</span><strong>${{fmtNum(val.macaulay_duration, 6)}} yrs</strong></div>`,
          `<div class="kv"><span>Modified Duration</span><strong>${{fmtNum(val.modified_duration, 6)}}</strong></div>`,
          `<div class="kv"><span>Effective Duration</span><strong>${{effTxt}}</strong></div>`,
          `<div class="kv"><span>Convexity</span><strong>${{fmtNum(val.convexity, 6)}}</strong></div>`,
          `<div class="kv"><span>DV01 (per Face)</span><strong>${{fmtNum(val.dv01, 6)}}</strong></div>`,
          `<div class="kv"><span>Price Elasticity of Demand</span><strong>${{fmtNum(val.price_elasticity_of_demand, 6)}}</strong></div>`
        ].join("");
      }}

      function updateViewForIndex(idx) {{
        const bond = STATE.bonds[idx];
        const val = STATE.valuations[idx];
        if (!bond || !val) return;
        STATE.selected_index = idx;
        renderInspector(bond, val);
        els.titlePy.textContent = `Price vs. Yield Convexity Curve (${{bond.isin}})`;
        els.metaPy.textContent = `Issuer: ${{bond.issuer}} | Coupon: ${{fmtNum(Number(bond.coupon_rate) * 100, 2)}}% | ModDur: ${{fmtNum(val.modified_duration, 4)}} | Convexity: ${{fmtNum(val.convexity, 4)}}`;
        els.metaCf.textContent = `Structure: ${{bond.amortization}} | Freq: ${{bond.frequency}}/yr | Remaining Flows: ${{val.remaining_cash_flows}} | Dirty Px: ${{fmtNum(val.dirty_price, 2)}}`;
        els.titleKrd.innerHTML = `Key Rate Duration (KRD) Breakdown &mdash; ${{esc(bond.isin)}}`;
        els.svgPyWrap.innerHTML = renderPriceYieldSvg(bond, val);
        els.svgCfWrap.innerHTML = renderCashFlowSvg(val);
        els.krdWrap.innerHTML = renderKrdTable(val, STATE.curve_points || []);
      }}

      function applyState(nextState) {{
        STATE = nextState;
        const m = STATE.metrics || {{}};
        const total = m.total_bonds ?? m.count ?? STATE.valuations.length;
        els.kpiTotal.textContent = Number(total).toLocaleString("en-US");
        els.kpiThru.textContent = fmtNum(m.throughput_bonds_per_sec || 0, 2) + " bonds/sec";
        els.kpiP50.textContent = fmtNum(m.p50_ms || 0, 4) + " ms";
        els.kpiP95.textContent = fmtNum(m.p95_ms || 0, 4) + " ms";
        els.kpiP99.textContent = fmtNum(m.p99_ms || 0, 4) + " ms";
        els.kpiErr.textContent = Number(m.max_round_trip_error || 0).toExponential(2);
        const inv = String(m.invariant_status || "PASS");
        els.invBadge.textContent = inv;
        els.invBadge.className = inv.toUpperCase() === "PASS" ? "badge-pass" : "badge-fail";

        els.bondCountLabel.textContent = String(total);
        els.selector.innerHTML = STATE.bonds.slice(0, 500).map((b, i) =>
          `<option value="${{i}}">${{esc(b.isin)}} &mdash; ${{esc(b.issuer)}} (${{esc(b.amortization)}}, ${{b.frequency}}/yr)</option>`
        ).join("");
        const idx = Math.min(STATE.selected_index || 0, Math.max(0, STATE.bonds.length - 1));
        els.selector.value = String(idx);
        updateViewForIndex(idx);
      }}

      els.selector.addEventListener("change", (ev) => {{
        updateViewForIndex(Number(ev.target.value));
      }});

      els.btnDownload.addEventListener("click", () => {{
        const blob = new Blob([JSON.stringify(STATE.valuations, null, 2)], {{ type: "application/json" }});
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = "valuations.json";
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);
      }});

      els.btnSample.addEventListener("click", async () => {{
        els.bondsFile.value = "";
        els.curveFile.value = "";
        clearStatus();
        applyState(JSON.parse(JSON.stringify(INITIAL_STATE)));
        setStatus("Sample portfolio and INR yield curve loaded.", "info");
      }});

      els.btnRun.addEventListener("click", async () => {{
        clearStatus();
        if (!liveConnected) {{
          setStatus("Static snapshot mode: start the live backend with `python -m src.cli serve` to upload and price custom files.", "error");
          return;
        }}
        const bFile = els.bondsFile.files[0];
        const cFile = els.curveFile.files[0];
        let bondsContent, bondsExt, curveContent = null, curveExt = null;

        if (bFile) {{
          bondsContent = await bFile.text();
          bondsExt = bFile.name.toLowerCase().endsWith(".csv") ? ".csv" : ".json";
        }} else {{
          bondsContent = JSON.stringify(INITIAL_STATE.bonds);
          bondsExt = ".json";
        }}

        if (cFile) {{
          curveContent = await cFile.text();
          curveExt = cFile.name.toLowerCase().endsWith(".csv") ? ".csv" : ".json";
        }} else if (!bFile && INITIAL_STATE.curve_points && INITIAL_STATE.curve_points.length) {{
          const spotRates = {{}};
          for (const [t, r] of INITIAL_STATE.curve_points) spotRates[t] = r;
          curveContent = JSON.stringify({{
            valuation_date: INITIAL_STATE.bonds[0].settlement_date,
            day_count: "ACT/365F",
            spot_rates: spotRates
          }});
          curveExt = ".json";
        }}

        els.btnRun.disabled = true;
        try {{
          const resp = await fetch("/api/price", {{
            method: "POST",
            headers: {{ "Content-Type": "application/json" }},
            body: JSON.stringify({{
              bonds_content: bondsContent,
              bonds_ext: bondsExt,
              curve_content: curveContent,
              curve_ext: curveExt
            }})
          }});
          const data = await resp.json();
          if (!resp.ok) {{
            setStatus(data.error || "Pricing engine error.", "error");
            return;
          }}
          applyState({{
            metrics: data.metrics,
            bonds: data.bonds,
            valuations: data.valuations,
            curve_points: data.curve_points || [],
            selected_index: 0,
            is_live_server: true
          }});
          setStatus(`Priced ${{data.valuations.length}} bond(s) via live 28-digit Decimal engine.`, "info");
        }} catch (err) {{
          setStatus("Request failed: " + String(err), "error");
        }} finally {{
          els.btnRun.disabled = false;
        }}
      }});
    }})();
  </script>
</body>
</html>
"""


def generate_tear_sheet_html(
    benchmark_metrics: dict,
    sample_bond: BondTermSheet,
    sample_valuation: ValuationResult,
    curve_points: List[Tuple[Decimal, Decimal]],
    output_path: Path,
) -> None:
    """Write a self-contained offline HTML5 tear-sheet report with inline SVGs."""
    html_doc = render_tear_sheet_html(
        benchmark_metrics=benchmark_metrics,
        sample_bond=sample_bond,
        sample_valuation=sample_valuation,
        curve_points=curve_points,
        bonds=[sample_bond],
        valuations=[sample_valuation],
        is_live_server=False,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(html_doc, encoding="utf-8")
