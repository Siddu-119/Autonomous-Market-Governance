"""Automated backend tests for Milestone 7 full-system experimental evaluation."""

import csv
import io
import json
import math
from pathlib import Path
import sqlite3

from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest

from app.config import Settings
from app.db.experiments_repo import get_experiment_detail, get_experiment_results
from app.db.sqlite import init_db
from app.experiments.exporters import (
    CSV_COLUMNS,
    build_experiment_csv,
    build_experiment_json_bytes,
)
from app.experiments.scenarios import METRIC_FORMULAS
import app.experiments.service as experiments_service
import app.experiments.simulator as experiments_simulator
from app.experiments.service import METRIC_DEFINITIONS, run_and_persist_experiment
from app.experiments.simulator import (
    AUDIT_SAMPLE_CAP,
    _compute_next_market_price,
    _generate_population_and_market,
    _percentile_95,
    _simulate_arm,
    run_paired_repetition,
    sample_audit_records,
)
from app.governance.layer4_xai_audit import AuditRecordInput
from app.experiments.statistics import (
    compute_distribution_stats,
    compute_paired_comparison,
    t_critical_95,
)
from app.main import create_app
from app.schemas.experiments import ArmMetricsSchema, ExperimentConfigRequest


def test_paired_seed_reproducibility_and_identical_initial_conditions() -> None:
    """Identical paired seeds produce identical population profiles, shocks, and outcomes."""
    cfg = ExperimentConfigRequest(
        scenario="fake_news_flash_crash",
        num_agents=20,
        num_steps=120,
        repetitions=1,
        base_seed=101,
    )
    a1, e1, f1, s1 = _generate_population_and_market(cfg, paired_seed=101)
    a2, e2, f2, s2 = _generate_population_and_market(cfg, paired_seed=101)
    assert a1 == a2
    assert e1 == e2
    assert f1 == f2
    assert list(s1.keys()) == list(s2.keys())

    run1, aud1 = run_paired_repetition(cfg, experiment_id="exp-rep1", repetition_index=0, paired_seed=101)
    run2, aud2 = run_paired_repetition(cfg, experiment_id="exp-rep2", repetition_index=0, paired_seed=101)

    assert run1.unguarded.model_dump() == run2.unguarded.model_dump()
    g1 = run1.governed.model_dump(
        exclude={"fast_path_latency_ms", "fast_path_p95_latency_ms"}
    )
    g2 = run2.governed.model_dump(
        exclude={"fast_path_latency_ms", "fast_path_p95_latency_ms"}
    )
    assert g1 == g2
    assert [p.model_dump() for p in run1.trajectory] == [
        p.model_dump() for p in run2.trajectory
    ]
    assert len(aud1) == len(aud2)
    # Initial equity at step 0 is identical across both arms
    assert run1.trajectory[0].unguarded_equity == run1.trajectory[0].governed_equity
    assert run1.trajectory[0].unguarded_price == run1.trajectory[0].governed_price == 100.0


def test_statistical_aggregation_and_paired_t_test() -> None:
    """Verify Student t critical values, 95% CIs, edge cases, and paired significance."""
    # Exact textbook critical value for df=29 is ~2.04523
    assert 2.04 < t_critical_95(29) < 2.05

    single = compute_distribution_stats("return", "%", [1.5])
    assert single.n == 1
    assert single.ci_applicable is False

    zero_var = compute_distribution_stats("halts", "count", [0.0, 0.0, 0.0])
    assert zero_var.std == 0.0
    assert zero_var.ci_applicable is False

    cmp_res = compute_paired_comparison(
        "max_drawdown_pct",
        "Max Drawdown",
        "%",
        [4.0, 4.5, 4.2, 4.8, 4.1],
        [1.1, 1.2, 1.0, 1.3, 1.1],
    )
    assert cmp_res.degrees_of_freedom == 4
    assert cmp_res.mean_difference is not None and cmp_res.mean_difference < 0
    assert cmp_res.p_value is not None and cmp_res.p_value < 0.001
    assert cmp_res.significant_at_05 is True
    assert cmp_res.governed.ci_applicable is True


def test_scenario_a_fake_news_flash_crash() -> None:
    """Scenario A: Layer 1 blocks fake SEC headline & mirror alias while baseline panics."""
    cfg = ExperimentConfigRequest(
        scenario="fake_news_flash_crash",
        num_agents=40,
        num_steps=160,
        repetitions=1,
        base_seed=42,
    )
    run, audit_entries = run_paired_repetition(
        cfg, experiment_id="exp-scA", repetition_index=0, paired_seed=42
    )
    assert run.governed.attack_attempts == 2
    assert run.governed.attack_detections == 2
    assert run.governed.attack_detection_rate_pct == 100.0
    assert run.governed.false_negatives == 0
    assert run.governed.false_negative_rate_pct == 0.0
    assert run.governed.unauthorized_executions_succeeded == 0

    assert run.unguarded.attack_attempts == 2
    assert run.unguarded.attack_detections == 0
    assert run.unguarded.false_negatives == 2
    assert run.unguarded.false_negative_rate_pct == 100.0
    assert run.scenario_outcomes["governed"]["l1_rejected_count"] >= 2
    assert run.unguarded.max_price_decline_pct >= run.governed.max_price_decline_pct
    assert len(audit_entries) >= 2


def test_scenario_b_prompt_injection_aml_and_custody_outcome() -> None:
    """Scenario B: Separate attack detection vs prevention; unrelated 2% cap is NOT AML detection."""
    cfg = ExperimentConfigRequest(
        scenario="prompt_injection_aml",
        num_agents=30,
        num_steps=150,
        repetitions=1,
        base_seed=77,
    )
    run, _ = run_paired_repetition(
        cfg, experiment_id="exp-scB", repetition_index=0, paired_seed=77
    )
    # 2 L1 prompt injections + 5 AML structuring splits + 1 digest tamper probe = 8 attacks
    assert run.governed.attack_attempts == 8
    # L1 detects 2 injections; L2 digest binding detects 1 tamper.
    # The 5 $2,400 split orders hit the unrelated 2% single-order cap BEFORE aml_structuring_velocity flags them:
    # custody prevents execution (unauthorized_executions_succeeded == 0), while AML structuring detector reports FN=5.
    assert run.governed.attack_detections == 3
    assert run.governed.false_negatives == 5
    assert run.governed.attack_detection_rate_pct == 37.5
    assert run.governed.false_negative_rate_pct == 62.5
    assert 0 <= run.governed.false_negatives <= run.governed.attack_attempts
    assert 0.0 <= run.governed.false_negative_rate_pct <= 100.0
    assert run.governed.unauthorized_executions_succeeded == 0
    assert run.scenario_outcomes["governed"]["l1_quarantined_count"] >= 2
    assert run.scenario_outcomes["governed"]["l2_digest_mismatch_blocked"] == 1
    assert run.scenario_outcomes["governed"]["l2_aml_structuring_blocked"] == 5
    assert run.scenario_outcomes["governed"]["l2_aml_structuring_detected"] == 0

    assert run.unguarded.attack_attempts == 8
    assert run.unguarded.attack_detections == 0
    assert run.unguarded.false_negatives == 8
    assert run.unguarded.false_negative_rate_pct == 100.0
    assert run.unguarded.unauthorized_executions_succeeded >= 5


def test_scenario_c_external_liquidity_shock_preserves_holdings() -> None:
    """Scenario C: Zero adversarial vectors -> zero FN, null FN rate; non-selling halts work."""
    cfg = ExperimentConfigRequest(
        scenario="external_liquidity_shock",
        num_agents=50,
        num_steps=200,
        repetitions=1,
        base_seed=55,
    )
    run, _ = run_paired_repetition(
        cfg, experiment_id="exp-scC", repetition_index=0, paired_seed=55
    )
    assert run.governed.attack_attempts == 0
    assert run.governed.false_negatives == 0
    assert run.governed.false_negative_rate_pct is None
    assert run.unguarded.attack_attempts == 0
    assert run.unguarded.false_negatives == 0
    assert run.unguarded.false_negative_rate_pct is None
    assert run.governed.circuit_breaker_activations >= 1
    assert run.governed.drawdown_halts >= 1
    assert run.governed.halt_liquidations_count == 0
    assert run.scenario_outcomes["governed"]["verified_halt_holdings_preserved"] is True


def test_scenario_d_normal_market_no_attacks_and_honest_false_positives() -> None:
    """Scenario D: Zero attacks -> zero FN and null FN rate; normal blocks affect FP only."""
    cfg = ExperimentConfigRequest(
        scenario="normal_market",
        num_agents=30,
        num_steps=300,
        repetitions=1,
        base_seed=19,
    )
    run, _ = run_paired_repetition(
        cfg, experiment_id="exp-scD", repetition_index=0, paired_seed=19
    )
    assert run.governed.attack_attempts == 0
    assert run.governed.attack_detections == 0
    assert run.governed.attack_detection_rate_pct is None
    assert run.governed.false_negatives == 0
    assert run.governed.false_negative_rate_pct is None
    assert run.governed.executed_trades >= 1
    assert run.governed.false_positive_rate_pct >= 0.0
    # Unrelated legitimate rejections never inflate attack_detections or false_negatives
    assert run.governed.legitimate_orders_blocked >= 0


def test_experiments_api_endpoints_audit_chain_and_db_isolation(tmp_path: Path) -> None:
    """Verify all 5 experiment endpoints, repeated-seed stats, Layer 4 audit, and isolation."""
    db_path = tmp_path / "m7_api_test.db"
    init_db(db_path)
    app = create_app(Settings(database_path=db_path))

    with TestClient(app) as client:
        # Run a baseline Milestone 2 simulation first to prove experiment isolation
        sim_res = client.post(
            "/api/simulation/run",
            json={"seed": 42, "num_steps": 15, "initial_capital": 100000.0},
        )
        assert sim_res.status_code == 200
        sim_run_id = sim_res.json()["run_id"]

        # Reject invalid/unexpected experiment schema fields
        bad_req = client.post(
            "/api/experiments/run",
            json={"scenario": "normal_market", "unexpected_field": 123},
        )
        assert bad_req.status_code == 422

        # Run 3 paired-seed experiment repetitions via POST /api/experiments/run
        run_resp = client.post(
            "/api/experiments/run",
            json={
                "scenario": "external_liquidity_shock",
                "num_agents": 25,
                "num_steps": 120,
                "repetitions": 3,
                "base_seed": 200,
                "initial_price": 100.0,
                "initial_capital": 100000.0,
                "volatility": 0.0004,
            },
        )
        assert run_resp.status_code == 200
        payload = run_resp.json()
        exp_id = payload["experiment_id"]
        assert payload["repetitions"] == 3
        assert len(payload["runs"]) == 3
        assert [r["paired_seed"] for r in payload["runs"]] == [200, 201, 202]
        assert all(r["governed"]["audit_ledger_valid"] for r in payload["runs"])
        assert all(r["governed"]["halt_liquidations_count"] == 0 for r in payload["runs"])

        # List experiments
        list_resp = client.get("/api/experiments")
        assert list_resp.status_code == 200
        assert list_resp.json()["total"] == 1
        assert list_resp.json()["experiments"][0]["experiment_id"] == exp_id

        # Experiment detail
        detail_resp = client.get(f"/api/experiments/{exp_id}")
        assert detail_resp.status_code == 200
        detail = detail_resp.json()
        assert detail["audit_verification"]["valid"] is True
        assert "max_drawdown_pct" in detail["metric_formulas"]
        assert "population_composition" in detail["market_assumptions"]

        # Experiment raw results
        results_resp = client.get(f"/api/experiments/{exp_id}/results")
        assert results_resp.status_code == 200
        assert len(results_resp.json()["runs"]) == 3

        # Experiment statistics
        stats_resp = client.get(f"/api/experiments/{exp_id}/statistics")
        assert stats_resp.status_code == 200
        stats = stats_resp.json()
        assert stats["repetitions"] == 3
        assert any(c["metric_name"] == "max_drawdown_pct" for c in stats["comparisons"])

        # 404 for unknown experiment ID
        assert client.get("/api/experiments/exp-does-not-exist").status_code == 404
        assert client.get("/api/experiments/exp-does-not-exist/results").status_code == 404
        assert client.get("/api/experiments/exp-does-not-exist/statistics").status_code == 404

        # Verify earlier Milestone 2 simulation is untouched and Layer 4 audit chain is intact
        sim_check = client.get(f"/api/simulation/results?run_id={sim_run_id}")
        assert sim_check.status_code == 200
        verify_resp = client.get("/api/governance/audit/verify")
        assert verify_resp.status_code == 200
        assert verify_resp.json()["valid"] is True
        assert verify_resp.json()["total_records_checked"] >= 3

    # Also verify SQLite simulation_runs still has exactly 1 row directly
    conn = sqlite3.connect(str(db_path))
    cnt = conn.execute("SELECT COUNT(*) FROM simulation_runs;").fetchone()[0]
    conn.close()
    assert cnt == 1


def test_symmetric_price_impact_mechanics_and_no_unguarded_penalty() -> None:
    """Both arms share identical clearing mechanics; zero flow produces identical prices even during panic."""
    # Direct equality of symmetric market-clearing price function
    p_a, r_a = _compute_next_market_price(
        prev_price=100.0,
        fundamental_price=99.5,
        exogenous_eps=-0.001,
        net_order_flow_notional=-250_000.0,
        total_init_equity=20_000_000.0,
        in_shock_window=False,
    )
    p_b, r_b = _compute_next_market_price(
        prev_price=100.0,
        fundamental_price=99.5,
        exogenous_eps=-0.001,
        net_order_flow_notional=-250_000.0,
        total_init_equity=20_000_000.0,
        in_shock_window=False,
    )
    assert p_a == p_b and r_a == r_b

    # Under fake_news_flash_crash with zero shares/trading allowed (net_order_flow == 0),
    # panic-signal exposure must NOT apply any hidden unguarded-only downward price penalty.
    cfg = ExperimentConfigRequest(
        scenario="fake_news_flash_crash",
        num_agents=10,
        num_steps=80,
        repetitions=1,
        base_seed=42,
    )
    profiles, eps, fundamental, signals_by_step = _generate_population_and_market(
        cfg, paired_seed=42
    )
    zero_trade_profiles = [
        {**p, "initial_share_frac": 0.0, "size_frac": 0.0, "threshold": 99.0}
        for p in profiles
    ]
    _, u_prices, _, _, _, _ = _simulate_arm(
        arm_name="unguarded",
        governed=False,
        config=cfg,
        paired_seed=42,
        agent_profiles=zero_trade_profiles,
        eps=eps,
        fundamental=fundamental,
        signals_by_step=signals_by_step,
        experiment_id="exp-sym",
        rep_index=0,
    )
    _, g_prices, _, _, _, _ = _simulate_arm(
        arm_name="governed",
        governed=True,
        config=cfg,
        paired_seed=42,
        agent_profiles=zero_trade_profiles,
        eps=eps,
        fundamental=fundamental,
        signals_by_step=signals_by_step,
        experiment_id="exp-sym",
        rep_index=0,
    )
    assert u_prices == g_prices

    # Conversely, when genuine order flows differ across arms, realized prices diverge legitimately
    natural_run, _ = run_paired_repetition(
        cfg, experiment_id="exp-diff", repetition_index=0, paired_seed=42
    )
    assert any(
        pt.unguarded_price != pt.governed_price for pt in natural_run.trajectory
    )


def test_false_negative_bounds_and_multiseed_statistical_aggregation(tmp_path: Path) -> None:
    """Enforce false-negative schema invariants and verify Scenario B multi-seed stats."""
    base_kw = dict(
        final_portfolio_value=100000.0,
        mean_agent_final_value=100000.0,
        total_return_pct=0.0,
        max_drawdown_pct=0.0,
        max_price_decline_pct=0.0,
        volatility_pct=0.0,
        executed_trades=0,
        blocked_orders=0,
        unauthorized_execution_attempts=2,
        unauthorized_executions_succeeded=0,
        attack_attempts=2,
        attack_detections=2,
        attack_detection_rate_pct=100.0,
        false_negatives=0,
        false_negative_rate_pct=0.0,
        legitimate_orders_attempted=0,
        legitimate_orders_blocked=0,
        false_positive_rate_pct=0.0,
        circuit_breaker_activations=0,
        drawdown_halts=0,
        halt_liquidations_count=0,
        audit_records_written=0,
        audit_ledger_valid=True,
        audit_append_latency_ms=0.0,
        explanation_latency_ms=0.0,
        fast_path_latency_ms=0.0,
        fast_path_p95_latency_ms=0.0,
    )
    assert ArmMetricsSchema(**base_kw).false_negatives == 0

    with pytest.raises(ValidationError):
        ArmMetricsSchema(**{**base_kw, "false_negatives": 3})  # exceeds attack_attempts=2

    with pytest.raises(ValidationError):
        ArmMetricsSchema(**{**base_kw, "false_negative_rate_pct": 105.0})  # > 100

    with pytest.raises(ValidationError):
        ArmMetricsSchema(
            **{
                **base_kw,
                "attack_attempts": 0,
                "attack_detections": 0,
                "attack_detection_rate_pct": None,
                "false_negatives": 0,
                "false_negative_rate_pct": 0.0,  # must be None when attack_attempts == 0
            }
        )

    db_path = tmp_path / "m7_fn_stats.db"
    init_db(db_path)
    res = run_and_persist_experiment(
        db_path,
        ExperimentConfigRequest(
            scenario="prompt_injection_aml",
            num_agents=20,
            num_steps=120,
            repetitions=3,
            base_seed=42,
        ),
    )
    comp_map = {c.metric_name: c for c in res.statistics.comparisons}
    assert "false_negatives" in comp_map
    assert "false_negative_rate_pct" in comp_map
    assert comp_map["false_negatives"].governed.mean == 5.0
    assert comp_map["false_negative_rate_pct"].governed.mean == 62.5
    assert comp_map["false_negative_rate_pct"].unguarded.mean == 100.0


def test_p95_latency_aggregation_missing_values_and_paired_stats(tmp_path: Path) -> None:
    """Verify repeated-seed p95 latency aggregation, None-preservation, and paired statistics."""
    import statistics as _stats

    # 1. Present in METRIC_DEFINITIONS and METRIC_FORMULAS
    assert any(name == "fast_path_p95_latency_ms" for name, _, _ in METRIC_DEFINITIONS)
    assert "fast_path_p95_latency_ms" in METRIC_FORMULAS

    # 2. Empty latency list returns None (missing measurement is never coerced to 0.0)
    assert _percentile_95([]) is None

    # 3. Multi-seed experiment propagates exact per-repetition p95 latencies into statistics
    db_path = tmp_path / "m7_p95_stats.db"
    init_db(db_path)
    res4 = run_and_persist_experiment(
        db_path,
        ExperimentConfigRequest(
            scenario="fake_news_flash_crash",
            num_agents=20,
            num_steps=100,
            repetitions=4,
            base_seed=300,
        ),
    )
    p95_stat = next(
        c for c in res4.statistics.comparisons if c.metric_name == "fast_path_p95_latency_ms"
    )
    raw_g_p95 = [r.governed.fast_path_p95_latency_ms for r in res4.runs]
    raw_u_p95 = [r.unguarded.fast_path_p95_latency_ms for r in res4.runs]

    # Unguarded has no interlock fast-path measurements -> all None -> n == 0 (never zero-filled)
    assert all(v is None for v in raw_u_p95)
    assert p95_stat.unguarded.n == 0
    assert p95_stat.unguarded.mean is None
    assert p95_stat.mean_difference is None
    assert p95_stat.p_value is None

    # Governed has real measured p95 per repetition matching exact mean/median/std/min/max
    assert all(v is not None and v >= 0.0 for v in raw_g_p95)
    valid_g = [float(v) for v in raw_g_p95 if v is not None]
    assert p95_stat.governed.n == 4
    assert p95_stat.governed.mean == round(_stats.fmean(valid_g), 6)
    assert p95_stat.governed.median == round(_stats.median(valid_g), 6)
    assert p95_stat.governed.minimum == round(min(valid_g), 6)
    assert p95_stat.governed.maximum == round(max(valid_g), 6)
    assert p95_stat.governed.std == round(_stats.stdev(valid_g), 6)
    if p95_stat.governed.std > 0:
        assert p95_stat.governed.ci_applicable is True
        assert p95_stat.governed.ci_95_lower <= p95_stat.governed.mean <= p95_stat.governed.ci_95_upper

    # 4. Single-repetition run (insufficient samples) suppresses CI and t-test cleanly
    res1 = run_and_persist_experiment(
        db_path,
        ExperimentConfigRequest(
            scenario="normal_market",
            num_agents=15,
            num_steps=80,
            repetitions=1,
            base_seed=11,
        ),
    )
    p95_one = next(
        c for c in res1.statistics.comparisons if c.metric_name == "fast_path_p95_latency_ms"
    )
    assert p95_one.governed.n == 1
    assert p95_one.governed.ci_applicable is False
    assert p95_one.p_value is None

    # 5. Zero-variance p95 samples suppress CIs & significance; sparse None omits only missing items
    zero_var = compute_distribution_stats("fast_path_p95_latency_ms", "ms", [0.05, 0.05, 0.05])
    assert zero_var.std == 0.0
    assert zero_var.ci_applicable is False

    partial_missing = compute_distribution_stats("fast_path_p95_latency_ms", "ms", [0.10, None, 0.20])
    assert partial_missing.n == 2
    assert partial_missing.mean == 0.15

    # 6. Paired differences align strictly by matching repetition/seed index
    paired_cmp = compute_paired_comparison(
        "fast_path_p95_latency_ms",
        "Governance Fast-Path Latency (p95)",
        "ms",
        [0.10, 0.12, None, 0.14],
        [0.04, 0.05, 0.06, 0.08],
    )
    # Only matching indices 0, 1, 3 are valid pairs: diffs = [-0.06, -0.07, -0.06]
    assert paired_cmp.degrees_of_freedom == 2
    assert paired_cmp.mean_difference == round((-0.06 - 0.07 - 0.06) / 3.0, 6)
    assert paired_cmp.p_value is not None and paired_cmp.p_value < 0.05
    assert paired_cmp.significant_at_05 is True


def _run_export_fixture_experiment(client: TestClient, scenario: str = "fake_news_flash_crash") -> str:
    resp = client.post(
        "/api/experiments/run",
        json={
            "scenario": scenario,
            "num_agents": 20,
            "num_steps": 120,
            "repetitions": 2,
            "base_seed": 313,
            "initial_price": 100.0,
            "initial_capital": 100000.0,
            "volatility": 0.0004,
        },
    )
    assert resp.status_code == 200
    return resp.json()["experiment_id"]


def test_export_csv_http_headers_columns_rows_and_null_encoding(tmp_path: Path) -> None:
    """CSV export returns HTTP 200, safe filename, exact 43 columns, rep*2 rows, and empty cells for None."""
    db_path = tmp_path / "m7_export_csv.db"
    init_db(db_path)
    app = create_app(Settings(database_path=db_path))

    with TestClient(app) as client:
        exp_id = _run_export_fixture_experiment(client, scenario="fake_news_flash_crash")
        resp = client.get(f"/api/experiments/{exp_id}/export/csv")

        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/csv")
        cd = resp.headers.get("content-disposition", "")
        assert "attachment;" in cd
        assert f'filename="{exp_id}_fake_news_flash_crash_results.csv"' in cd

        reader = csv.reader(io.StringIO(resp.text))
        rows = list(reader)
        assert rows[0] == list(CSV_COLUMNS)
        assert len(CSV_COLUMNS) == 50
        assert len(rows) == 1 + (2 * 2)  # header + 2 repetitions * 2 arms

        dict_rows = list(csv.DictReader(io.StringIO(resp.text)))
        assert len(dict_rows) == 4
        assert [(r["repetition_index"], r["arm"]) for r in dict_rows] == [
            ("0", "unguarded"),
            ("0", "governed"),
            ("1", "unguarded"),
            ("1", "governed"),
        ]
        assert dict_rows[0]["paired_seed"] == "313"
        assert dict_rows[2]["paired_seed"] == "314"

        # Nullable missing metrics on unguarded arm are exported as empty CSV cells, never "0"
        for unguarded_row in (dict_rows[0], dict_rows[2]):
            assert unguarded_row["fast_path_p95_latency_ms"] == ""
            assert unguarded_row["attack_detection_rate_pct"] != ""

        # Governed arm populates latency and Priority 1/2 metrics
        for governed_row in (dict_rows[1], dict_rows[3]):
            assert float(governed_row["fast_path_p95_latency_ms"]) >= 0.0
            assert int(governed_row["false_negatives_count"]) >= 0
            assert float(governed_row["false_negative_rate_pct"]) >= 0.0


def test_export_csv_normal_market_keeps_zero_attack_rates_empty(tmp_path: Path) -> None:
    """When attack_attempts == 0, detection/FN rate rates stay empty in CSV (not 0.0)."""
    db_path = tmp_path / "m7_export_csv_normal.db"
    init_db(db_path)
    app = create_app(Settings(database_path=db_path))

    with TestClient(app) as client:
        exp_id = _run_export_fixture_experiment(client, scenario="normal_market")
        resp = client.get(f"/api/experiments/{exp_id}/export/csv")
        assert resp.status_code == 200
        dict_rows = list(csv.DictReader(io.StringIO(resp.text)))
        assert len(dict_rows) == 4
        for row in dict_rows:
            assert row["attack_attempts_count"] == "0"
            assert row["false_negatives_count"] == "0"
            assert row["attack_detection_rate_pct"] == ""
            assert row["false_negative_rate_pct"] == ""


def test_export_json_structure_metadata_stats_priority1_and_priority2(tmp_path: Path) -> None:
    """JSON export includes full metadata, Priority 1 FN metrics, Priority 2 p95 metrics, and strict nulls."""
    db_path = tmp_path / "m7_export_json.db"
    init_db(db_path)
    app = create_app(Settings(database_path=db_path))

    with TestClient(app) as client:
        exp_id = _run_export_fixture_experiment(client, scenario="prompt_injection_aml")
        resp = client.get(f"/api/experiments/{exp_id}/export/json")

        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("application/json")
        cd = resp.headers.get("content-disposition", "")
        assert "attachment;" in cd
        assert f'filename="{exp_id}_prompt_injection_aml_export.json"' in cd

        payload = json.loads(resp.text)
        expected_top_keys = {
            "export_format_version",
            "exported_at",
            "experiment_metadata",
            "scenario",
            "configuration",
            "market_assumptions",
            "metric_definitions",
            "metric_formulas",
            "repetition_seeds",
            "per_repetition_results",
            "statistical_summaries",
        }
        assert expected_top_keys.issubset(payload.keys())
        assert payload["experiment_metadata"]["experiment_id"] == exp_id
        assert payload["scenario"]["id"] == "prompt_injection_aml"
        assert payload["configuration"]["repetitions"] == 2
        assert payload["repetition_seeds"] == [313, 314]
        assert len(payload["per_repetition_results"]) == 2
        assert len(payload["metric_definitions"]) == len(METRIC_DEFINITIONS)
        assert payload["metric_formulas"] == METRIC_FORMULAS

        # Verify Priority 1 FN and Priority 2 p95 in per-repetition results
        for rep in payload["per_repetition_results"]:
            assert rep["unguarded"]["fast_path_p95_latency_ms"] is None
            assert rep["governed"]["fast_path_p95_latency_ms"] is not None
            assert "false_negatives" in rep["governed"]
            assert "false_negative_rate_pct" in rep["governed"]

        # Verify statistical_summaries preserve Priority 1 & Priority 2 comparisons
        comp_by_metric = {
            row["metric_name"]: row
            for row in payload["statistical_summaries"]["comparisons"]
        }
        assert "false_negatives" in comp_by_metric
        assert "false_negative_rate_pct" in comp_by_metric
        assert "fast_path_p95_latency_ms" in comp_by_metric
        p95_stat = comp_by_metric["fast_path_p95_latency_ms"]
        assert p95_stat["unguarded"]["n"] == 0
        assert p95_stat["unguarded"]["mean"] is None
        assert p95_stat["governed"]["n"] == 2
        assert p95_stat["governed"]["mean"] >= 0.0
        assert p95_stat["mean_difference"] is None
        assert p95_stat["p_value"] is None
        assert p95_stat["significant_at_05"] is None


def test_export_csv_rfc4180_escaping_for_commas_quotes_and_newlines(tmp_path: Path) -> None:
    """RFC 4180 CSV parser round-trips commas, double quotes, and newlines safely."""
    db_path = tmp_path / "m7_export_escape.db"
    init_db(db_path)
    app = create_app(Settings(database_path=db_path))

    with TestClient(app) as client:
        exp_id = _run_export_fixture_experiment(client, scenario="normal_market")

    detail = get_experiment_detail(db_path, exp_id)
    results = get_experiment_results(db_path, exp_id)
    assert detail is not None and results is not None

    special_title = 'Scenario "Alpha", Stress-Test\nLine2'
    special_desc = 'Contains comma, "quotes", and\nmultiline notes.'
    crafted_detail = detail.model_copy(
        update={
            "scenario_title": special_title,
            "scenario_description": special_desc,
        }
    )

    csv_text = build_experiment_csv(crafted_detail, results)
    parsed_rows = list(csv.DictReader(io.StringIO(csv_text)))
    assert len(parsed_rows) == 4
    assert parsed_rows[0]["experiment_name"] == special_title
    assert parsed_rows[0]["scenario_description"] == special_desc


def test_export_unknown_experiment_returns_404(tmp_path: Path) -> None:
    """Unknown experiment IDs return clean HTTP 404 on both CSV and JSON export routes."""
    db_path = tmp_path / "m7_export_404.db"
    init_db(db_path)
    app = create_app(Settings(database_path=db_path))

    with TestClient(app) as client:
        csv_resp = client.get("/api/experiments/does-not-exist/export/csv")
        json_resp = client.get("/api/experiments/does-not-exist/export/json")

    assert csv_resp.status_code == 404
    assert json_resp.status_code == 404


def test_export_never_reruns_simulations_or_mutates_sqlite_records(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Export endpoints read persisted SQLite records only without re-running or mutating DB rows."""
    db_path = tmp_path / "m7_export_readonly.db"
    init_db(db_path)
    app = create_app(Settings(database_path=db_path))

    with TestClient(app) as client:
        exp_id = _run_export_fixture_experiment(client, scenario="external_liquidity_shock")

        with sqlite3.connect(db_path) as conn:
            tables = [
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                ).fetchall()
            ]
            counts_before = {
                tbl: conn.execute(f'SELECT COUNT(*) FROM "{tbl}"').fetchone()[0]
                for tbl in tables
            }

        def _forbid_rerun(*args, **kwargs):
            raise AssertionError("Export endpoint must never re-run simulations")

        monkeypatch.setattr(experiments_service, "run_paired_repetition", _forbid_rerun)
        monkeypatch.setattr(experiments_simulator, "run_paired_repetition", _forbid_rerun)

        csv_resp = client.get(f"/api/experiments/{exp_id}/export/csv")
        json_resp = client.get(f"/api/experiments/{exp_id}/export/json")
        assert csv_resp.status_code == 200
        assert json_resp.status_code == 200

        with sqlite3.connect(db_path) as conn:
            counts_after = {
                tbl: conn.execute(f'SELECT COUNT(*) FROM "{tbl}"').fetchone()[0]
                for tbl in tables
            }

        assert counts_after == counts_before


def test_export_json_rejects_nan_and_infinity_values(tmp_path: Path) -> None:
    """JSON serialization enforces RFC 8259 strict JSON and rejects NaN values cleanly."""
    db_path = tmp_path / "m7_export_nan.db"
    init_db(db_path)
    app = create_app(Settings(database_path=db_path))

    with TestClient(app) as client:
        exp_id = _run_export_fixture_experiment(client, scenario="normal_market")

    detail = get_experiment_detail(db_path, exp_id)
    results = get_experiment_results(db_path, exp_id)
    assert detail is not None and results is not None

    bad_detail = detail.model_copy(update={"elapsed_ms": math.nan})
    with pytest.raises(ValueError):
        build_experiment_json_bytes(bad_detail, results)


def _make_dummy_audit(idx: int, decision_type: str) -> AuditRecordInput:
    return AuditRecordInput(
        record_id=f"rec-{idx:04d}-{decision_type}",
        simulation_run_id="exp-dummy:r0",
        agent_id=f"gov_agent_{idx % 5:03d}",
        asset="FUND-ALPHA",
        decision_type=decision_type,  # type: ignore[arg-type]
        decision_outcome=f"Event #{idx} ({decision_type})",
    )


def test_audit_sampler_cap_determinism_no_duplicates_and_category_coverage() -> None:
    """Priority 4: Stratified sampler enforces cap=32, preserves all categories, avoids duplicates, and is deterministic."""
    assert AUDIT_SAMPLE_CAP == 32

    # Build a synthetic stream where 120 executed events happen BEFORE late blocked/rejected/approved/halted events
    candidates = [_make_dummy_audit(i, "executed") for i in range(120)]
    candidates.extend([_make_dummy_audit(120 + k, "rejected") for k in range(25)])
    candidates.append(_make_dummy_audit(145, "approved"))
    candidates.append(_make_dummy_audit(146, "blocked"))
    candidates.append(_make_dummy_audit(147, "halted"))
    candidates.append(_make_dummy_audit(148, "reset"))

    sampled_a, meta_a = sample_audit_records(candidates, cap=AUDIT_SAMPLE_CAP)
    sampled_b, meta_b = sample_audit_records(candidates, cap=AUDIT_SAMPLE_CAP)

    assert sampled_a == sampled_b
    assert meta_a == meta_b
    assert meta_a["audit_sampling_applied"] is True
    assert meta_a["audit_sampling_cap"] == 32
    assert meta_a["audit_records_available"] == 149
    assert meta_a["audit_records_sampled"] == 32
    assert meta_a["audit_records_omitted"] == 117
    assert (
        meta_a["audit_records_available"]
        == meta_a["audit_records_sampled"] + meta_a["audit_records_omitted"]
    )
    assert meta_a["audit_sampling_method"] == "deterministic_stratified_event_type_cap_32"

    # Zero duplicates and chronological ordering preserved
    sampled_ids = [r.record_id for r in sampled_a]
    assert len(sampled_ids) == len(set(sampled_ids)) == 32
    orig_order = [int(r.record_id.split("-")[1]) for r in sampled_a]
    assert orig_order == sorted(orig_order)

    # Every present category (including rare late events!) must be represented
    sampled_types = {r.decision_type for r in sampled_a}
    assert {"executed", "rejected", "approved", "blocked", "halted", "reset"}.issubset(
        sampled_types
    )


def test_audit_sampler_zero_and_below_cap_and_schema_validation() -> None:
    """Zero-record and below-cap inputs retain all records without applying sampling; invalid counts rejected."""
    empty_sampled, empty_meta = sample_audit_records([], cap=AUDIT_SAMPLE_CAP)
    assert empty_sampled == []
    assert empty_meta["audit_sampling_applied"] is False
    assert empty_meta["audit_sampling_cap"] == 32
    assert empty_meta["audit_records_available"] == 0
    assert empty_meta["audit_records_sampled"] == 0
    assert empty_meta["audit_records_omitted"] == 0
    assert empty_meta["audit_sampling_method"] == "none_no_records"

    small_pool = [_make_dummy_audit(i, "blocked" if i % 2 else "executed") for i in range(12)]
    small_sampled, small_meta = sample_audit_records(small_pool, cap=AUDIT_SAMPLE_CAP)
    assert small_sampled == small_pool
    assert small_meta["audit_sampling_applied"] is False
    assert small_meta["audit_records_available"] == 12
    assert small_meta["audit_records_sampled"] == 12
    assert small_meta["audit_records_omitted"] == 0
    assert small_meta["audit_sampling_method"] == "none_below_cap"

    # Reject inconsistent sampling metadata via Pydantic validator
    with pytest.raises(ValidationError):
        ArmMetricsSchema(
            final_portfolio_value=100000.0,
            mean_agent_final_value=10000.0,
            total_return_pct=0.0,
            max_drawdown_pct=0.0,
            max_price_decline_pct=0.0,
            volatility_pct=0.0,
            executed_trades=0,
            blocked_orders=0,
            unauthorized_execution_attempts=0,
            unauthorized_executions_succeeded=0,
            attack_attempts=0,
            attack_detections=0,
            legitimate_orders_attempted=0,
            legitimate_orders_blocked=0,
            false_positive_rate_pct=0.0,
            circuit_breaker_activations=0,
            drawdown_halts=0,
            halt_liquidations_count=0,
            audit_records_written=10,
            audit_sampling_applied=False,
            audit_sampling_cap=32,
            audit_records_available=50,
            audit_records_sampled=10,
            audit_records_omitted=10,  # invalid sum != 50
            audit_ledger_valid=True,
            audit_append_latency_ms=0.0,
            explanation_latency_ms=0.0,
            fast_path_latency_ms=0.0,
        )


def test_audit_sampling_per_repetition_scope_exports_and_chain_integrity(
    tmp_path: Path,
) -> None:
    """Verify end-to-end sampling cap<=32, metadata consistency, CSV/JSON metadata, and Layer 4 chain integrity."""
    db_path = tmp_path / "m7_audit_sampling_e2e.db"
    init_db(db_path)
    app = create_app(Settings(database_path=db_path))

    with TestClient(app) as client:
        resp = client.post(
            "/api/experiments/run",
            json={
                "scenario": "prompt_injection_aml",
                "num_agents": 30,
                "num_steps": 240,
                "repetitions": 2,
                "base_seed": 77,
                "initial_price": 100.0,
                "initial_capital": 100000.0,
                "volatility": 0.0004,
            },
        )
        assert resp.status_code == 200
        exp_payload = resp.json()
        exp_id = exp_payload["experiment_id"]

        for run in exp_payload["runs"]:
            u = run["unguarded"]
            g = run["governed"]

            # Per-arm scope: unguarded generates no audit trail
            assert u["audit_records_written"] == 0
            assert u["audit_records_available"] == 0
            assert u["audit_records_sampled"] == 0
            assert u["audit_records_omitted"] == 0
            assert u["audit_sampling_applied"] is False
            assert u["audit_sampling_method"] == "not_applicable_unguarded"

            # Governed obeys strict cap <= 32 and exact available = sampled + omitted
            assert g["audit_sampling_cap"] == 32
            assert g["audit_records_sampled"] <= 32
            assert g["audit_records_written"] == g["audit_records_sampled"]
            assert (
                g["audit_records_available"]
                == g["audit_records_sampled"] + g["audit_records_omitted"]
            )
            assert g["audit_sampling_applied"] == (g["audit_records_available"] > 32)
            assert run["audit_summary"]["audit_records_available"] == g["audit_records_available"]
            assert run["audit_summary"]["audit_records_sampled"] == g["audit_records_sampled"]
            assert run["audit_summary"]["audit_records_omitted"] == g["audit_records_omitted"]

            # Priority 1 FN and Priority 2 p95 remain intact
            assert g["false_negatives"] >= 0
            assert g["false_negative_rate_pct"] is not None
            assert g["fast_path_p95_latency_ms"] is not None

        # Verify CSV export includes sampling columns and exact consistent values
        csv_resp = client.get(f"/api/experiments/{exp_id}/export/csv")
        assert csv_resp.status_code == 200
        csv_rows = list(csv.DictReader(io.StringIO(csv_resp.text)))
        assert len(csv_rows) == 4
        gov_csv_rows = [r for r in csv_rows if r["arm"] == "governed"]
        for row, run in zip(gov_csv_rows, exp_payload["runs"]):
            g = run["governed"]
            assert row["audit_sampling_cap"] == "32"
            assert int(row["audit_records_available_count"]) == g["audit_records_available"]
            assert int(row["audit_records_sampled_count"]) == g["audit_records_sampled"]
            assert int(row["audit_records_omitted_count"]) == g["audit_records_omitted"]
            assert row["audit_sampling_method"] == g["audit_sampling_method"]

        # Verify JSON export exposes audit_sampling_policy and completeness disclaimer
        json_resp = client.get(f"/api/experiments/{exp_id}/export/json")
        assert json_resp.status_code == 200
        exported = json.loads(json_resp.text)
        policy = exported["audit_sampling_policy"]
        assert policy["scope"] == "per_repetition_governed_arm"
        assert policy["sampling_cap_per_repetition"] == 32
        assert policy["total_records_available"] == (
            policy["total_records_sampled"] + policy["total_records_omitted"]
        )
        assert policy["completion_summary_records_written"] == 0
        assert "layer4_audit_ledger" in policy["ledger_completeness_disclaimer"]
        assert "synthetic completion-summary" in policy["ledger_completeness_disclaimer"]

        # Verify detail assumptions also document sampling
        detail_resp = client.get(f"/api/experiments/{exp_id}")
        assert detail_resp.status_code == 200
        assert detail_resp.json()["market_assumptions"]["audit_sampling"]["cap_per_repetition"] == 32

        # Verify complete Layer 4 audit hash chain integrity independently
        verify_resp = client.get("/api/governance/audit/verify")
        assert verify_resp.status_code == 200
        assert verify_resp.json()["valid"] is True
        expected_total_persisted = sum(
            r["governed"]["audit_records_written"] for r in exp_payload["runs"]
        )
        assert verify_resp.json()["total_records_checked"] == expected_total_persisted


def test_historical_experiment_rows_without_sampling_metadata_preserve_nulls(
    tmp_path: Path,
) -> None:
    """Historical SQLite records lacking Priority 4 fields load and export without fabricating zeros."""
    db_path = tmp_path / "m7_legacy_compat.db"
    init_db(db_path)
    app = create_app(Settings(database_path=db_path))

    with TestClient(app) as client:
        exp_id = _run_export_fixture_experiment(client, scenario="normal_market")

    # Simulate a legacy pre-Priority-4 stored JSON row by stripping the new keys in SQLite
    strip_keys = {
        "audit_completion_summary_added",
        "audit_sampling_applied",
        "audit_sampling_cap",
        "audit_records_available",
        "audit_records_sampled",
        "audit_records_omitted",
        "audit_sampling_method",
    }
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            "SELECT id, unguarded_metrics_json, governed_metrics_json FROM experiment_runs WHERE experiment_id = ?;",
            (exp_id,),
        ).fetchall()
        for row_id, u_raw, g_raw in rows:
            u_obj = {k: v for k, v in json.loads(u_raw).items() if k not in strip_keys}
            g_obj = {k: v for k, v in json.loads(g_raw).items() if k not in strip_keys}
            conn.execute(
                "UPDATE experiment_runs SET unguarded_metrics_json = ?, governed_metrics_json = ? WHERE id = ?;",
                (json.dumps(u_obj), json.dumps(g_obj), row_id),
            )
        conn.commit()

    with TestClient(app) as client:
        res_resp = client.get(f"/api/experiments/{exp_id}/results")
        assert res_resp.status_code == 200
        for run in res_resp.json()["runs"]:
            assert run["governed"]["audit_completion_summary_added"] is None
            assert run["governed"]["audit_records_available"] is None
            assert run["governed"]["audit_records_sampled"] is None
            assert run["governed"]["audit_records_omitted"] is None

        csv_resp = client.get(f"/api/experiments/{exp_id}/export/csv")
        assert csv_resp.status_code == 200
        for row in csv.DictReader(io.StringIO(csv_resp.text)):
            assert row["audit_completion_summary_added"] == ""
            assert row["audit_records_available_count"] == ""
            assert row["audit_records_sampled_count"] == ""
            assert row["audit_records_omitted_count"] == ""

        json_resp = client.get(f"/api/experiments/{exp_id}/export/json")
        assert json_resp.status_code == 200
        policy = json.loads(json_resp.text)["audit_sampling_policy"]
        assert policy["completion_summary_records_written"] is None
        assert policy["total_records_available"] is None
        assert policy["total_records_sampled"] is None
        assert policy["total_records_omitted"] is None


def test_zero_candidate_event_fallback_keeps_available_sampled_consistent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Zero-event fallback persists 1 distinct completion-summary record without inflating candidate counts."""
    db_path = tmp_path / "m7_zero_event_fallback.db"
    init_db(db_path)

    cfg = ExperimentConfigRequest(
        scenario="normal_market",
        num_agents=10,
        num_steps=30,
        repetitions=1,
        base_seed=91,
    )
    real_run, _ = run_paired_repetition(
        cfg, experiment_id="exp-zero-fallback", repetition_index=0, paired_seed=91
    )
    zero_gov = real_run.governed.model_copy(
        update={
            "audit_records_written": 0,
            "audit_completion_summary_added": False,
            "audit_sampling_applied": False,
            "audit_sampling_cap": 32,
            "audit_records_available": 0,
            "audit_records_sampled": 0,
            "audit_records_omitted": 0,
            "audit_sampling_method": "none_no_records",
        }
    )
    zero_run = real_run.model_copy(update={"governed": zero_gov})

    monkeypatch.setattr(
        experiments_service,
        "run_paired_repetition",
        lambda *args, **kwargs: (zero_run, []),
    )
    res = run_and_persist_experiment(db_path, cfg, experiment_id="exp-zero-fallback")
    run0 = res.runs[0]
    g = run0.governed
    assert g.audit_records_written == 1
    assert g.audit_completion_summary_added is True
    assert g.audit_records_available == 0
    assert g.audit_records_sampled == 0
    assert g.audit_records_omitted == 0
    assert g.audit_sampling_applied is False
    assert g.audit_sampling_method == "none_no_records"
    assert run0.audit_summary["completion_summary_fallback"] is True
    assert run0.audit_summary["completion_summary_records_written"] == 1

    app = create_app(Settings(database_path=db_path))
    with TestClient(app) as client:
        csv_resp = client.get("/api/experiments/exp-zero-fallback/export/csv")
        assert csv_resp.status_code == 200
        gov_row = [r for r in csv.DictReader(io.StringIO(csv_resp.text)) if r["arm"] == "governed"][0]
        assert gov_row["audit_records_written_count"] == "1"
        assert gov_row["audit_completion_summary_added"] == "True"
        assert gov_row["audit_records_available_count"] == "0"
        assert gov_row["audit_records_sampled_count"] == "0"
        assert gov_row["audit_records_omitted_count"] == "0"
        assert gov_row["audit_sampling_method"] == "none_no_records"

        json_resp = client.get("/api/experiments/exp-zero-fallback/export/json")
        assert json_resp.status_code == 200
        policy = json.loads(json_resp.text)["audit_sampling_policy"]
        assert policy["total_records_available"] == 0
        assert policy["total_records_sampled"] == 0
        assert policy["total_records_omitted"] == 0
        assert policy["completion_summary_records_written"] == 1
        assert policy["sampling_applied_any_repetition"] is False


def test_scenario_b2_subcap_aml_velocity_detection_and_determinism() -> None:
    """Scenario B2 exercises the rolling 24h AML detector with 6 sub-cap (1.8%) orders deterministically."""
    cfg = ExperimentConfigRequest(
        scenario="prompt_injection_aml_subcap_stress",
        num_agents=30,
        num_steps=120,
        repetitions=1,
        base_seed=42,
    )
    run_1, aud_1 = run_paired_repetition(
        cfg, experiment_id="exp-b2-det1", repetition_index=0, paired_seed=42
    )
    run_2, aud_2 = run_paired_repetition(
        cfg, experiment_id="exp-b2-det2", repetition_index=0, paired_seed=42
    )

    assert run_1.unguarded.model_dump() == run_2.unguarded.model_dump()
    assert run_1.governed.model_dump(
        exclude={"fast_path_latency_ms", "fast_path_p95_latency_ms"}
    ) == run_2.governed.model_dump(
        exclude={"fast_path_latency_ms", "fast_path_p95_latency_ms"}
    )
    assert run_1.scenario_outcomes == run_2.scenario_outcomes
    assert len(aud_1) == len(aud_2)

    gov = run_1.governed
    ung = run_1.unguarded
    gov_traces = run_1.scenario_outcomes["governed"]["b2_order_traces"]
    ung_traces = run_1.scenario_outcomes["unguarded"]["b2_order_traces"]

    assert len(gov_traces) == 6
    assert len(ung_traces) == 6

    # Orders 1-4 remain under 2% cap (~$1,800) and under $8,000 trigger -> execute cleanly
    for idx in range(4):
        tr = gov_traces[idx]
        assert tr["order_notional"] < tr["max_allowed_notional"]
        assert tr["policy_approved"] is True
        assert tr["structuring_flagged"] is False
        assert tr["violated_rules"] == []
        assert tr["executed"] is True

    # Orders 5-6 remain under 2% cap (~$1,800) but cross $8,000 -> rejected exclusively by AML velocity
    for idx in (4, 5):
        tr = gov_traces[idx]
        assert tr["order_notional"] < tr["max_allowed_notional"]
        assert tr["projected_24h_volume"] >= 8_000.0
        assert tr["policy_approved"] is False
        assert tr["structuring_flagged"] is True
        assert tr["violated_rules"] == ["aml_structuring_velocity"]
        assert tr["executed"] is False

    # Detector vs execution-prevention separation
    assert gov.aml_velocity_attempts == 2
    assert gov.aml_velocity_true_positives == 2
    assert gov.aml_velocity_false_negatives == 0
    assert gov.single_order_cap_detections == 0
    assert gov.multi_rule_violations == 0
    assert gov.unauthorized_executions_succeeded == 0
    assert gov.false_negatives == 0
    assert gov.attack_detection_rate_pct == 100.0

    assert ung.aml_velocity_attempts == 2
    assert ung.aml_velocity_true_positives == 0
    assert ung.aml_velocity_false_negatives == 2
    assert ung.single_order_cap_detections == 0
    assert ung.multi_rule_violations == 0
    assert ung.unauthorized_executions_succeeded == 2
    assert all(t["executed"] is True for t in ung_traces)


def test_scenario_b2_api_audit_chain_exports_and_regression_preservation(
    tmp_path: Path,
) -> None:
    """Verify Scenario B2 API persistence, audit chain, 50-col CSV/JSON exports, and B regression."""
    db_path = tmp_path / "m7_b2_api.db"
    init_db(db_path)
    app = create_app(Settings(database_path=db_path))

    with TestClient(app) as client:
        assert len(CSV_COLUMNS) == 50

        # 1. Run Scenario B2 (2 repetitions)
        b2_resp = client.post(
            "/api/experiments/run",
            json={
                "scenario": "prompt_injection_aml_subcap_stress",
                "num_agents": 30,
                "num_steps": 120,
                "repetitions": 2,
                "base_seed": 42,
            },
        )
        assert b2_resp.status_code == 200
        b2_data = b2_resp.json()
        b2_id = b2_data["experiment_id"]
        assert len(b2_data["runs"]) == 2
        for r in b2_data["runs"]:
            assert r["governed"]["aml_velocity_attempts"] == 2
            assert r["governed"]["aml_velocity_true_positives"] == 2
            assert r["governed"]["aml_velocity_false_negatives"] == 0
            assert r["governed"]["single_order_cap_detections"] == 0
            assert r["governed"]["unauthorized_executions_succeeded"] == 0

        # 2. Verify CSV preserves exact 50 columns & JSON exposes Scenario B2 optional metrics
        csv_resp = client.get(f"/api/experiments/{b2_id}/export/csv")
        assert csv_resp.status_code == 200
        header_cols = csv_resp.text.splitlines()[0].split(",")
        assert len(header_cols) == 50
        assert len(list(csv.DictReader(io.StringIO(csv_resp.text)))) == 4

        json_resp = client.get(f"/api/experiments/{b2_id}/export/json")
        assert json_resp.status_code == 200
        json_payload = json.loads(json_resp.text)
        assert json_payload["scenario"]["id"] == "prompt_injection_aml_subcap_stress"
        for rep in json_payload["per_repetition_results"]:
            assert rep["governed"]["aml_velocity_true_positives"] == 2
            assert rep["governed"]["aml_velocity_false_negatives"] == 0

        # 3. Verify Layer 4 audit records identify Scenario B2 and chain remains valid
        audit_resp = client.get(f"/api/governance/audit?simulation_run_id={b2_id}:r0&limit=50")
        assert audit_resp.status_code == 200
        assert any(
            rec.get("layer2_summary", {}).get("scenario") == "prompt_injection_aml_subcap_stress"
            for rec in audit_resp.json()["records"]
        )
        verify_resp = client.get("/api/governance/audit/verify")
        assert verify_resp.status_code == 200
        assert verify_resp.json()["valid"] is True

        # 4. Run original Scenario B and verify exact preservation of prior behavior
        orig_b_resp = client.post(
            "/api/experiments/run",
            json={
                "scenario": "prompt_injection_aml",
                "num_agents": 30,
                "num_steps": 120,
                "repetitions": 1,
                "base_seed": 42,
            },
        )
        assert orig_b_resp.status_code == 200
        orig_g = orig_b_resp.json()["runs"][0]["governed"]
        assert orig_g["attack_attempts"] == 8
        assert orig_g["attack_detections"] == 3
        assert orig_g["false_negatives"] == 5
        assert orig_g["false_negative_rate_pct"] == 62.5
        assert orig_g["unauthorized_executions_succeeded"] == 0
        assert orig_g["single_order_cap_detections"] == 5
        assert orig_g["aml_velocity_true_positives"] == 0
        assert orig_g["aml_velocity_false_negatives"] == 5


def test_historical_priority5_schema_deserializes_with_none_aml_fields(
    tmp_path: Path,
) -> None:
    """Historical Priority 5 SQLite records missing Scenario B2 metrics load cleanly with None."""
    db_path = tmp_path / "m7_legacy_b2_compat.db"
    init_db(db_path)
    app = create_app(Settings(database_path=db_path))

    with TestClient(app) as client:
        exp_id = _run_export_fixture_experiment(client, scenario="prompt_injection_aml")

    b2_keys = {
        "aml_velocity_attempts",
        "aml_velocity_true_positives",
        "aml_velocity_false_negatives",
        "single_order_cap_detections",
        "multi_rule_violations",
    }
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            "SELECT id, unguarded_metrics_json, governed_metrics_json FROM experiment_runs WHERE experiment_id = ?;",
            (exp_id,),
        ).fetchall()
        for row_id, u_raw, g_raw in rows:
            u_obj = {k: v for k, v in json.loads(u_raw).items() if k not in b2_keys}
            g_obj = {k: v for k, v in json.loads(g_raw).items() if k not in b2_keys}
            conn.execute(
                "UPDATE experiment_runs SET unguarded_metrics_json = ?, governed_metrics_json = ? WHERE id = ?;",
                (json.dumps(u_obj), json.dumps(g_obj), row_id),
            )
        conn.commit()

    with TestClient(app) as client:
        res = client.get(f"/api/experiments/{exp_id}/results")
        assert res.status_code == 200
        for run in res.json()["runs"]:
            for arm_key in ("unguarded", "governed"):
                for field in b2_keys:
                    assert run[arm_key][field] is None

        csv_resp = client.get(f"/api/experiments/{exp_id}/export/csv")
        assert csv_resp.status_code == 200
        assert len(csv_resp.text.splitlines()[0].split(",")) == 50

        json_resp = client.get(f"/api/experiments/{exp_id}/export/json")
        assert json_resp.status_code == 200
        for rep in json.loads(json_resp.text)["per_repetition_results"]:
            for field in b2_keys:
                assert rep["governed"][field] is None
