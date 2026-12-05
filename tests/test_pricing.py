"""Unit and CLI integration tests for core bond pricing behaviors."""

import csv
import json
import threading
import urllib.error
import urllib.request
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import List

import pytest
from click.testing import CliRunner
from pydantic import RootModel

from src.cli import cli
from src.day_count import year_fraction
from src.models import (
    AmortizationType,
    BondTermSheet,
    BusinessDayRule,
    DayCountConvention,
    ValuationResult,
)
from src.pricing_engine import price_from_yield


@pytest.mark.parametrize("frequency", [1, 2, 4, 12])
def test_par_bond_identity(frequency: int) -> None:
    """Verify clean_price == face_value and zero accrued on issue date at par YTM."""
    coupon = Decimal("0.0650")
    face = Decimal("100000.00")
    bond = BondTermSheet(
        isin=f"PAR{frequency:02d}",
        face_value=face,
        coupon_rate=coupon,
        frequency=frequency,
        day_count=DayCountConvention.THIRTY_360,
        business_day_rule=BusinessDayRule.UNADJUSTED,
        amortization=AmortizationType.BULLET,
        issue_date=date(2026, 1, 15),
        settlement_date=date(2026, 1, 15),
        maturity_date=date(2031, 1, 15),
    )

    res = price_from_yield(bond, ytm=coupon)
    assert res.accrued_days == 0
    assert res.accrued_interest == Decimal("0")
    assert abs(res.clean_price - face) <= Decimal("1e-10")
    assert abs(res.dirty_price - face) <= Decimal("1e-10")


def test_zero_coupon_bond_pricing_and_duration() -> None:
    """Verify zero-coupon parity between dirty/clean price and Macaulay duration."""
    bond = BondTermSheet(
        isin="ZCB_TEST_01",
        face_value=Decimal("100000"),
        coupon_rate=Decimal("0"),
        frequency=0,
        day_count=DayCountConvention.ACT_365F,
        business_day_rule=BusinessDayRule.UNADJUSTED,
        issue_date=date(2026, 1, 1),
        settlement_date=date(2026, 6, 1),
        maturity_date=date(2031, 6, 1),
        market_ytm=Decimal("0.0725"),
    )

    res = price_from_yield(bond)
    expected_t = year_fraction(
        bond.settlement_date, bond.maturity_date, bond.day_count
    )

    assert res.accrued_days == 0
    assert res.accrued_interest == Decimal("0")
    assert res.dirty_price == res.clean_price
    assert res.remaining_cash_flows == 1
    assert abs(res.macaulay_duration - expected_t) <= Decimal("1e-20")


def test_amortizing_vs_bullet_duration_and_principal_sum() -> None:
    """Verify amortizing bond has lower Macaulay duration and zero principal drift."""
    common_kwargs = dict(
        isin="AMORT_CMP",
        face_value=Decimal("100000"),
        coupon_rate=Decimal("0.08"),
        frequency=2,
        day_count=DayCountConvention.ACT_365F,
        business_day_rule=BusinessDayRule.MODIFIED_FOLLOWING,
        issue_date=date(2026, 1, 15),
        settlement_date=date(2026, 3, 10),
        maturity_date=date(2031, 1, 15),
        market_ytm=Decimal("0.075"),
    )
    bullet = BondTermSheet(amortization=AmortizationType.BULLET, **common_kwargs)
    amort = BondTermSheet(amortization=AmortizationType.AMORTIZING, **common_kwargs)

    res_bullet = price_from_yield(bullet)
    res_amort = price_from_yield(amort)

    assert res_amort.macaulay_duration < res_bullet.macaulay_duration
    total_repaid = sum(
        (cf.principal_repayment for cf in res_amort.cash_flow_schedule),
        Decimal("0"),
    )
    assert total_repaid == amort.face_value


def test_cli_generate_and_price_file_end_to_end(tmp_path: Path) -> None:
    """Verify generate and price-file CLI commands end-to-end with and without curve."""
    runner = CliRunner()
    bonds_path = tmp_path / "bonds.json"
    curve_path = tmp_path / "curve.json"
    out_curve_path = tmp_path / "valuations_curve.json"
    out_ytm_path = tmp_path / "valuations_ytm.json"

    gen_res = runner.invoke(
        cli,
        [
            "generate",
            "--count",
            "12",
            "--out-bonds",
            str(bonds_path),
            "--out-curve",
            str(curve_path),
        ],
    )
    assert gen_res.exit_code == 0, gen_res.output
    assert bonds_path.exists() and curve_path.exists()

    curve_run = runner.invoke(
        cli,
        [
            "price-file",
            "--input",
            str(bonds_path),
            "--curve",
            str(curve_path),
            "--output",
            str(out_curve_path),
        ],
    )
    assert curve_run.exit_code == 0, curve_run.output

    ytm_run = runner.invoke(
        cli,
        [
            "price-file",
            "--input",
            str(bonds_path),
            "--output",
            str(out_ytm_path),
        ],
    )
    assert ytm_run.exit_code == 0, ytm_run.output

    curve_vals = RootModel[List[ValuationResult]].model_validate_json(
        out_curve_path.read_text(encoding="utf-8")
    ).root
    ytm_vals = RootModel[List[ValuationResult]].model_validate_json(
        out_ytm_path.read_text(encoding="utf-8")
    ).root

    assert len(curve_vals) == 12
    assert len(ytm_vals) == 12
    assert all(
        v.effective_duration is not None and v.key_rate_durations is not None
        for v in curve_vals
    )


def test_web_server_api_price_json_and_csv() -> None:
    """Verify GET / and POST /api/price handle JSON and CSV payloads end-to-end."""
    from src.generator import generate_sample_bonds, generate_sample_curve
    from src.web_server import create_server

    server = create_server(host="127.0.0.1", port=0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        base_url = f"http://127.0.0.1:{port}"
        with urllib.request.urlopen(f"{base_url}/", timeout=10) as resp:
            assert resp.status == 200
            html_body = resp.read().decode("utf-8")
            assert "Live 28-Digit Decimal Backend (/api/price)" in html_body
            assert "Estimate &amp; Run Engine" in html_body

        # 1. POST /api/price with JSON bonds + JSON curve
        sample_bonds = generate_sample_bonds(count=3)
        sample_curve = generate_sample_curve()
        json_payload = json.dumps(
            {
                "bonds_content": RootModel[List[BondTermSheet]](
                    sample_bonds
                ).model_dump_json(),
                "bonds_ext": ".json",
                "curve_content": sample_curve.model_dump_json(),
                "curve_ext": ".json",
            }
        ).encode("utf-8")
        req_json = urllib.request.Request(
            f"{base_url}/api/price",
            data=json_payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_json, timeout=10) as resp:
            assert resp.status == 200
            data_json = json.loads(resp.read().decode("utf-8"))
            assert data_json["metrics"]["total_bonds"] == 3
            assert data_json["metrics"]["invariant_status"] == "PASS"
            assert len(data_json["valuations"]) == 3
            assert len(data_json["bonds"]) == 3
            assert len(data_json["curve_points"]) == 9
            parsed_vals = RootModel[List[ValuationResult]].model_validate(
                data_json["valuations"]
            ).root
            assert all(v.key_rate_durations is not None for v in parsed_vals)

        # 2. POST /api/price with CSV bonds + CSV curve
        bonds_csv_text = "\n".join(
            [
                "isin,issuer,face_value,coupon_rate,frequency,day_count,business_day_rule,amortization,issue_date,maturity_date,settlement_date,market_ytm,market_clean_price",
                "INE001CSV01,NABARD,100000.00,0.0725,2,ACT/365F,MODIFIED_FOLLOWING,BULLET,2024-01-15,2029-01-15,2026-12-04,0.0710,",
                "INE001CSV02,NHAI,100000.00,0,0,ACT/365F,FOLLOWING,BULLET,2025-12-04,2028-12-04,2026-12-04,,87000.00",
            ]
        )
        curve_csv_text = "\n".join(
            [
                "tenor,spot_rate",
                "0.5,0.0650",
                "2.0,0.0685",
                "5.0,0.0720",
            ]
        )
        csv_payload = json.dumps(
            {
                "bonds_content": bonds_csv_text,
                "bonds_ext": ".csv",
                "curve_content": curve_csv_text,
                "curve_ext": ".csv",
            }
        ).encode("utf-8")
        req_csv = urllib.request.Request(
            f"{base_url}/api/price",
            data=csv_payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_csv, timeout=10) as resp:
            assert resp.status == 200
            data_csv = json.loads(resp.read().decode("utf-8"))
            assert data_csv["metrics"]["total_bonds"] == 2
            assert len(data_csv["valuations"]) == 2
            assert len(data_csv["curve_points"]) == 3

        # 3. POST /api/price with CSV bonds and no curve (market quote pricing)
        csv_no_curve_payload = json.dumps(
            {
                "bonds_content": bonds_csv_text,
                "bonds_ext": ".csv",
                "curve_content": None,
                "curve_ext": None,
            }
        ).encode("utf-8")
        req_no_curve = urllib.request.Request(
            f"{base_url}/api/price",
            data=csv_no_curve_payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_no_curve, timeout=10) as resp:
            assert resp.status == 200
            data_no_curve = json.loads(resp.read().decode("utf-8"))
            assert data_no_curve["curve_points"] == []
            assert abs(
                Decimal(data_no_curve["valuations"][1]["clean_price"])
                - Decimal("87000.00")
            ) <= Decimal("1e-10")

        # 4. Invalid payload returns HTTP 400 with error field
        bad_req = urllib.request.Request(
            f"{base_url}/api/price",
            data=json.dumps({"bonds_content": "", "bonds_ext": ".json"}).encode(
                "utf-8"
            ),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            urllib.request.urlopen(bad_req, timeout=10)
            raise AssertionError("Expected HTTP 400 error")
        except urllib.error.HTTPError as err:
            assert err.code == 400
            err_body = json.loads(err.read().decode("utf-8"))
            assert "error" in err_body
    finally:
        server.shutdown()
        server.server_close()


def test_web_server_initial_metrics_preloaded() -> None:
    """Verify create_server pre-loads custom benchmark metrics, bonds, and curve."""
    from src.generator import generate_sample_bonds, generate_sample_curve
    from src.web_server import create_server

    custom_metrics = {
        "total_bonds": 10000,
        "total_wall_time_sec": "17.5000",
        "throughput_bonds_per_sec": "571.43",
        "p50_ms": "1.2000",
        "p95_ms": "5.5000",
        "p99_ms": "6.8000",
        "max_round_trip_error": "9.410103e-13",
        "invariant_status": "PASS",
    }
    sample_bonds = generate_sample_bonds(count=5)
    sample_curve = generate_sample_curve()
    server = create_server(
        host="127.0.0.1",
        port=0,
        initial_metrics=custom_metrics,
        initial_bonds=sample_bonds,
        initial_curve=sample_curve,
    )
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=10) as resp:
            assert resp.status == 200
            html_body = resp.read().decode("utf-8")
            assert "10,000" in html_body
            assert "571.43 bonds/sec" in html_body
    finally:
        server.shutdown()
        server.server_close()
    assert all(
        v.effective_duration is None and v.key_rate_durations is None
        for v in ytm_vals
    )


def test_cli_price_file_csv_end_to_end(tmp_path: Path) -> None:
    """Verify price-file supports CSV bond and curve input files end-to-end."""
    runner = CliRunner()
    bonds_csv = tmp_path / "bonds.csv"
    curve_csv = tmp_path / "curve.csv"
    out_ytm_json = tmp_path / "valuations_csv_ytm.json"
    out_curve_json = tmp_path / "valuations_csv_curve.json"

    fieldnames = [
        "isin",
        "issuer",
        "face_value",
        "coupon_rate",
        "frequency",
        "day_count",
        "business_day_rule",
        "amortization",
        "issue_date",
        "maturity_date",
        "settlement_date",
        "market_ytm",
        "market_clean_price",
    ]
    rows = [
        {
            "isin": "INE001A07001",
            "issuer": "Government of India",
            "face_value": "100000.00",
            "coupon_rate": "0.0725",
            "frequency": "2",
            "day_count": "ACT/365F",
            "business_day_rule": "MODIFIED_FOLLOWING",
            "amortization": "BULLET",
            "issue_date": "2024-01-15",
            "maturity_date": "2029-01-15",
            "settlement_date": "2026-12-04",
            "market_ytm": "0.0710",
            "market_clean_price": "",
        },
        {
            "isin": "INE001A07002",
            "issuer": "NABARD",
            "face_value": "100000.00",
            "coupon_rate": "0",
            "frequency": "0",
            "day_count": "ACT/365F",
            "business_day_rule": "FOLLOWING",
            "amortization": "BULLET",
            "issue_date": "2025-12-04",
            "maturity_date": "2028-12-04",
            "settlement_date": "2026-12-04",
            "market_ytm": "",
            "market_clean_price": "87000.00",
        },
    ]
    with bonds_csv.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    with curve_csv.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["tenor", "spot_rate"])
        writer.writeheader()
        writer.writerow({"tenor": "0.5", "spot_rate": "0.0650"})
        writer.writerow({"tenor": "2.0", "spot_rate": "0.0685"})
        writer.writerow({"tenor": "5.0", "spot_rate": "0.0720"})

    res_ytm = runner.invoke(
        cli,
        [
            "price-file",
            "--input",
            str(bonds_csv),
            "--output",
            str(out_ytm_json),
        ],
    )
    assert res_ytm.exit_code == 0, res_ytm.output

    ytm_vals = RootModel[List[ValuationResult]].model_validate_json(
        out_ytm_json.read_text(encoding="utf-8")
    ).root
    assert len(ytm_vals) == 2
    assert ytm_vals[0].isin == "INE001A07001"
    assert ytm_vals[0].effective_duration is None
    assert abs(ytm_vals[1].clean_price - Decimal("87000.00")) <= Decimal("1e-10")

    res_curve = runner.invoke(
        cli,
        [
            "price-file",
            "--input",
            str(bonds_csv),
            "--curve",
            str(curve_csv),
            "--output",
            str(out_curve_json),
        ],
    )
    assert res_curve.exit_code == 0, res_curve.output

    curve_vals = RootModel[List[ValuationResult]].model_validate_json(
        out_curve_json.read_text(encoding="utf-8")
    ).root
    assert len(curve_vals) == 2
    assert all(
        v.effective_duration is not None and v.key_rate_durations is not None
        for v in curve_vals
    )


def test_web_server_api_price_json_and_csv() -> None:
    """Verify GET / and POST /api/price handle JSON and CSV payloads end-to-end."""
    from src.generator import generate_sample_bonds, generate_sample_curve
    from src.web_server import create_server

    server = create_server(host="127.0.0.1", port=0)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        base_url = f"http://127.0.0.1:{port}"
        with urllib.request.urlopen(f"{base_url}/", timeout=10) as resp:
            assert resp.status == 200
            html_body = resp.read().decode("utf-8")
            assert "Live 28-Digit Decimal Backend (/api/price)" in html_body
            assert "Estimate &amp; Run Engine" in html_body

        # 1. POST /api/price with JSON bonds + JSON curve
        sample_bonds = generate_sample_bonds(count=3)
        sample_curve = generate_sample_curve()
        json_payload = json.dumps(
            {
                "bonds_content": RootModel[List[BondTermSheet]](
                    sample_bonds
                ).model_dump_json(),
                "bonds_ext": ".json",
                "curve_content": sample_curve.model_dump_json(),
                "curve_ext": ".json",
            }
        ).encode("utf-8")
        req_json = urllib.request.Request(
            f"{base_url}/api/price",
            data=json_payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_json, timeout=10) as resp:
            assert resp.status == 200
            data_json = json.loads(resp.read().decode("utf-8"))
            assert data_json["metrics"]["total_bonds"] == 3
            assert data_json["metrics"]["invariant_status"] == "PASS"
            assert len(data_json["valuations"]) == 3
            assert len(data_json["bonds"]) == 3
            assert len(data_json["curve_points"]) == 9
            parsed_vals = RootModel[List[ValuationResult]].model_validate(
                data_json["valuations"]
            ).root
            assert all(v.key_rate_durations is not None for v in parsed_vals)

        # 2. POST /api/price with CSV bonds + CSV curve
        bonds_csv_text = "\n".join(
            [
                "isin,issuer,face_value,coupon_rate,frequency,day_count,business_day_rule,amortization,issue_date,maturity_date,settlement_date,market_ytm,market_clean_price",
                "INE001CSV01,NABARD,100000.00,0.0725,2,ACT/365F,MODIFIED_FOLLOWING,BULLET,2024-01-15,2029-01-15,2026-12-04,0.0710,",
                "INE001CSV02,NHAI,100000.00,0,0,ACT/365F,FOLLOWING,BULLET,2025-12-04,2028-12-04,2026-12-04,,87000.00",
            ]
        )
        curve_csv_text = "\n".join(
            [
                "tenor,spot_rate",
                "0.5,0.0650",
                "2.0,0.0685",
                "5.0,0.0720",
            ]
        )
        csv_payload = json.dumps(
            {
                "bonds_content": bonds_csv_text,
                "bonds_ext": ".csv",
                "curve_content": curve_csv_text,
                "curve_ext": ".csv",
            }
        ).encode("utf-8")
        req_csv = urllib.request.Request(
            f"{base_url}/api/price",
            data=csv_payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_csv, timeout=10) as resp:
            assert resp.status == 200
            data_csv = json.loads(resp.read().decode("utf-8"))
            assert data_csv["metrics"]["total_bonds"] == 2
            assert len(data_csv["valuations"]) == 2
            assert len(data_csv["curve_points"]) == 3

        # 3. POST /api/price with CSV bonds and no curve (market quote pricing)
        csv_no_curve_payload = json.dumps(
            {
                "bonds_content": bonds_csv_text,
                "bonds_ext": ".csv",
                "curve_content": None,
                "curve_ext": None,
            }
        ).encode("utf-8")
        req_no_curve = urllib.request.Request(
            f"{base_url}/api/price",
            data=csv_no_curve_payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_no_curve, timeout=10) as resp:
            assert resp.status == 200
            data_no_curve = json.loads(resp.read().decode("utf-8"))
            assert data_no_curve["curve_points"] == []
            assert abs(
                Decimal(data_no_curve["valuations"][1]["clean_price"])
                - Decimal("87000.00")
            ) <= Decimal("1e-10")

        # 4. Invalid payload returns HTTP 400 with error field
        bad_req = urllib.request.Request(
            f"{base_url}/api/price",
            data=json.dumps({"bonds_content": "", "bonds_ext": ".json"}).encode(
                "utf-8"
            ),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            urllib.request.urlopen(bad_req, timeout=10)
            raise AssertionError("Expected HTTP 400 error")
        except urllib.error.HTTPError as err:
            assert err.code == 400
            err_body = json.loads(err.read().decode("utf-8"))
            assert "error" in err_body
    finally:
        server.shutdown()
        server.server_close()


def test_web_server_initial_metrics_preloaded() -> None:
    """Verify create_server pre-loads custom benchmark metrics, bonds, and curve."""
    from src.generator import generate_sample_bonds, generate_sample_curve
    from src.web_server import create_server

    custom_metrics = {
        "total_bonds": 10000,
        "total_wall_time_sec": "17.5000",
        "throughput_bonds_per_sec": "571.43",
        "p50_ms": "1.2000",
        "p95_ms": "5.5000",
        "p99_ms": "6.8000",
        "max_round_trip_error": "9.410103e-13",
        "invariant_status": "PASS",
    }
    sample_bonds = generate_sample_bonds(count=5)
    sample_curve = generate_sample_curve()
    server = create_server(
        host="127.0.0.1",
        port=0,
        initial_metrics=custom_metrics,
        initial_bonds=sample_bonds,
        initial_curve=sample_curve,
    )
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=10) as resp:
            assert resp.status == 200
            html_body = resp.read().decode("utf-8")
            assert "10,000" in html_body
            assert "571.43 bonds/sec" in html_body
    finally:
        server.shutdown()
        server.server_close()
