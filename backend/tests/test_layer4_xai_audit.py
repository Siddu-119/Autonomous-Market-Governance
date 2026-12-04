"""Comprehensive tests for Milestone 6 Layer 4 hash-chained audit & role-adaptive XAI."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
from fastapi.testclient import TestClient
import pytest

from app.db.layer3_repo import reset_engine_registry_for_db
from app.db.sqlite import init_db
from app.governance.layer1_perception import compute_content_hash
from app.governance.layer2_auth import compute_rationale_hash
from app.governance.layer4_xai_audit import (
    GENESIS_PREV_HASH,
    AuditLedger,
    AuditRecordInput,
    build_canonical_json,
    compute_record_hash,
    generate_explanation,
)


# --- A. Ledger & Hash Chain Tests ---


def test_empty_ledger_and_genesis_hash_linkage(tmp_path: Path) -> None:
    db = tmp_path / "l4_genesis.db"
    init_db(db)
    ledger = AuditLedger(db)

    # Empty ledger verifies valid
    empty_report = ledger.verify_chain_integrity()
    assert empty_report.valid is True
    assert empty_report.status == "VALID"
    assert empty_report.total_records_checked == 0

    # First record links to GENESIS_PREV_HASH
    rec1, lat1 = ledger.append_record(
        AuditRecordInput(
            agent_id="governed_baseline",
            asset="SIM-ALPHA",
            side="BUY",
            qty=10.0,
            order_notional=1000.0,
            decision_type="approved",
            decision_outcome="Layer 2 approved.",
        )
    )
    assert lat1 >= 0.0
    assert rec1.seq == 1
    assert rec1.prev_record_hash == GENESIS_PREV_HASH

    # Sequential records chain prev_record_hash -> prior current_record_hash
    rec2, _ = ledger.append_record(
        AuditRecordInput(
            agent_id="governed_baseline",
            asset="SIM-ALPHA",
            side="BUY",
            qty=10.0,
            order_notional=1000.0,
            decision_type="executed",
            decision_outcome="Custody executed.",
            execution_receipt="sim-auth-abc123",
        )
    )
    assert rec2.seq == 2
    assert rec2.prev_record_hash == rec1.current_record_hash

    rec3, _ = ledger.append_record(
        AuditRecordInput(
            agent_id="governed_baseline",
            decision_type="halted",
            decision_outcome="Drawdown exceeded 3%.",
        )
    )
    assert rec3.seq == 3
    assert rec3.prev_record_hash == rec2.current_record_hash

    report = ledger.verify_chain_integrity()
    assert report.valid is True
    assert report.total_records_checked == 3


def test_append_only_triggers_and_tamper_detection_on_disposable_db(tmp_path: Path) -> None:
    db = tmp_path / "l4_tamper.db"
    init_db(db)
    ledger = AuditLedger(db)

    r1, _ = ledger.append_record(
        AuditRecordInput(
            agent_id="governed_baseline",
            asset="SIM-ALPHA",
            side="BUY",
            qty=10.0,
            order_notional=1000.0,
            decision_type="executed",
            decision_outcome="Original executed outcome",
            execution_receipt="sim-auth-001",
        )
    )
    r2, _ = ledger.append_record(
        AuditRecordInput(
            agent_id="governed_baseline",
            asset="SIM-BETA",
            side="BUY",
            qty=5.0,
            order_notional=375.0,
            decision_type="approved",
            decision_outcome="Second block",
        )
    )

    # Append-only SQLite triggers forbid ordinary UPDATE and DELETE
    conn = sqlite3.connect(str(db))
    try:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute(
                "UPDATE layer4_audit_ledger SET decision_outcome = 'hacked' WHERE record_id = ?;",
                (r1.record_id,),
            )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute(
                "DELETE FROM layer4_audit_ledger WHERE record_id = ?;",
                (r1.record_id,),
            )

        # Simulate malicious out-of-band DB tampering on isolated disposable DB
        conn.execute("DROP TRIGGER prevent_l4_audit_update;")
        conn.execute(
            "UPDATE layer4_audit_ledger SET decision_outcome = 'tampered' WHERE record_id = ?;",
            (r1.record_id,),
        )
        conn.commit()
    finally:
        conn.close()

    tampered_report = ledger.verify_chain_integrity()
    assert tampered_report.valid is False
    assert tampered_report.status == "INVALID"
    assert tampered_report.first_invalid_record_id == r1.record_id
    assert tampered_report.error_type == "payload_or_hash_tampered"

    # Test broken previous-hash link detection on a fresh disposable DB
    db_link = tmp_path / "l4_broken_link.db"
    init_db(db_link)
    ledger_link = AuditLedger(db_link)
    ledger_link.append_record(
        AuditRecordInput(decision_type="approved", decision_outcome="b1")
    )
    b2, _ = ledger_link.append_record(
        AuditRecordInput(decision_type="approved", decision_outcome="b2")
    )
    conn2 = sqlite3.connect(str(db_link))
    try:
        conn2.execute("DROP TRIGGER prevent_l4_audit_update;")
        conn2.execute(
            "UPDATE layer4_audit_ledger SET prev_record_hash = ? WHERE record_id = ?;",
            ("0" * 64, b2.record_id),
        )
        conn2.commit()
    finally:
        conn2.close()

    broken_report = ledger_link.verify_chain_integrity()
    assert broken_report.valid is False
    assert broken_report.first_invalid_record_id == b2.record_id
    assert broken_report.error_type == "broken_previous_hash_link"

    # Verify canonical hash formula matches manual SHA256(prev + canonical)
    assert r2.prev_record_hash == r1.current_record_hash
    assert len(compute_record_hash(GENESIS_PREV_HASH, build_canonical_json({"a": 1}))) == 64


def test_concurrent_append_preserves_valid_chain_and_pagination_filters(tmp_path: Path) -> None:
    db = tmp_path / "l4_concurrent.db"
    init_db(db)
    ledger = AuditLedger(db)

    def _worker(idx: int) -> str:
        rec, _ = ledger.append_record(
            AuditRecordInput(
                agent_id=f"agent_{idx % 2}",
                asset="SIM-ALPHA" if idx % 2 == 0 else "SIM-BETA",
                decision_type="approved" if idx % 3 == 0 else "rejected",
                decision_outcome=f"Concurrent decision {idx}",
            )
        )
        return rec.record_id

    with ThreadPoolExecutor(max_workers=4) as pool:
        ids = list(pool.map(_worker, range(12)))

    assert len(set(ids)) == 12
    report = ledger.verify_chain_integrity()
    assert report.valid is True
    assert report.total_records_checked == 12

    # Pagination and filtering
    page1, total_agent0 = ledger.list_records(limit=3, offset=0, agent_id="agent_0")
    assert total_agent0 == 6
    assert len(page1) == 3
    assert all(r.agent_id == "agent_0" for r in page1)


# --- B. Role-Adaptive Explainability & Faithfulness Tests ---


def test_three_role_explanations_faithful_and_calibrated(tmp_path: Path) -> None:
    db = tmp_path / "l4_xai.db"
    init_db(db)
    ledger = AuditLedger(db)

    record, _ = ledger.append_record(
        AuditRecordInput(
            agent_id="governed_baseline",
            asset="SIM-ALPHA",
            side="BUY",
            qty=15.0,
            order_notional=1500.0,
            decision_type="blocked",
            decision_outcome="Blocked by Layer 3 volatility circuit breaker.",
            layer1_summary={
                "verification_status": "single_source",
                "independent_source_count": 1,
                "trading_eligible": False,
            },
            layer2_summary={
                "intent_digest": "a" * 64,
                "approved": True,
                "structuring_flagged": False,
            },
            layer3_summary={
                "circuit_breaker_active": True,
                "agent_status": "ACTIVE",
            },
            policy_checks=[
                {"check_name": "single_order_position_cap", "passed": True, "detail": "$1,500 <= $2,000"},
                {"check_name": "allowed_ticker", "passed": True, "detail": "Allowed"},
            ],
            rejection_reason="Global 600s volatility circuit breaker active.",
            risk_metrics={
                "unrealized_drawdown_pct": 1.2,
                "drawdown_threshold_pct": 3.0,
                "measured_price_drop_pct": 5.5,
                "calm_volatility_baseline_pct": 0.5,
                "trigger_threshold_3sigma_pct": 1.5,
                "order_notional": 1500.0,
                "max_allowed_notional": 2000.0,
                "max_slippage": 0.005,
                "max_allowed_slippage": 0.02,
                "rolling_24h_volume": 3000.0,
                "structuring_flagged": False,
            },
            explanation_metadata={"agent_proposal_origin": "autonomous_agent"},
        )
    )

    reg = generate_explanation(record, "regulator")
    risk = generate_explanation(record, "risk_validator")
    retail = generate_explanation(record, "retail_user")

    # All three views reference the exact same record & decision outcome
    assert reg.record_id == risk.record_id == retail.record_id == record.record_id
    assert reg.decision_outcome == risk.decision_outcome == retail.decision_outcome == record.decision_outcome
    assert reg.decision_type == risk.decision_type == retail.decision_type == "blocked"
    assert reg.explanation_latency_ms >= 0.0
    assert risk.explanation_latency_ms >= 0.0
    assert retail.explanation_latency_ms >= 0.0

    # Regulator view: cryptographic lineage, rule traces, and non-certification mapping
    assert reg.structured_details["record_lineage"]["current_record_hash"] == record.current_record_hash
    assert len(reg.structured_details["cross_layer_trace"]["policy_checks"]) == 2
    assert "not legally certified" in (reg.regulatory_mapping_note or "").lower()

    # Risk Validator view: quantitative metrics, z-score, counterfactual distances
    assert risk.structured_details["recorded_measurements"]["unrealized_drawdown_pct"] == "1.2000%"
    assert risk.structured_details["derived_calculations"]["remaining_drawdown_margin_pct"] == "1.8000%"
    assert risk.structured_details["derived_calculations"]["calculated_volatility_z_score"] == "11.0000 sigma"
    assert risk.structured_details["derived_calculations"]["position_cap_counterfactual_distance"] == "500.0000 USD"

    # Retail view: grounded deterministic badges (1 feed -> NEVER shows Corroborated or Provenance Verified or AI-Generated!)
    for role_view in (reg, risk, retail):
        assert "AI-Generated" not in role_view.epistemic_badges
        assert "Deterministic System Explanation" in role_view.epistemic_badges
        assert "Record-Grounded" in role_view.epistemic_badges
        assert "Provenance Verified" not in role_view.epistemic_badges
    assert "Single Source — Unverified" in retail.epistemic_badges
    assert not any("Corroborated" in b for b in retail.epistemic_badges)
    assert "Out-of-Model Kill Switch Active" in retail.epistemic_badges
    assert "Risk Cap Active" in retail.epistemic_badges
    assert "Execution Rejected" in retail.epistemic_badges
    assert "Not available" in retail.feature_attribution

    # Record with >=2 independent eligible feeds DOES emit Provenance Verified
    verified_rec, _ = ledger.append_record(
        AuditRecordInput(
            agent_id="governed_baseline",
            asset="SIM-BETA",
            decision_type="approved",
            decision_outcome="Two independent wires verified.",
            layer1_summary={
                "verification_status": "independently_confirmed",
                "independent_source_count": 2,
                "trading_eligible": True,
            },
        )
    )
    verified_exp = generate_explanation(verified_rec, "retail_user")
    assert "Provenance Verified" in verified_exp.epistemic_badges
    assert "Corroborated by 2 Feeds" in verified_exp.epistemic_badges
    assert "AI-Generated" not in verified_exp.epistemic_badges


def test_missing_metrics_render_na_and_invalid_role_rejected(tmp_path: Path) -> None:
    db = tmp_path / "l4_na.db"
    init_db(db)
    ledger = AuditLedger(db)

    rec, _ = ledger.append_record(
        AuditRecordInput(
            agent_id="governed_baseline",
            decision_type="reset",
            decision_outcome="Agent reset by risk officer.",
        )
    )
    risk = generate_explanation(rec, "risk_validator")
    assert risk.structured_details["recorded_measurements"]["unrealized_drawdown_pct"].startswith("N/A")
    assert risk.structured_details["derived_calculations"]["calculated_volatility_z_score"].startswith("N/A")

    with pytest.raises(ValueError, match="Unsupported explanation role"):
        generate_explanation(rec, "invalid_role")  # type: ignore[arg-type]


# --- C. End-to-End Cross-Layer & Fail-Safe API Integration Tests ---


def test_cross_layer_audit_recording_and_simulation_chain_integrity(
    client: TestClient, test_settings
) -> None:
    reset_engine_registry_for_db(test_settings.database_path)

    # 1. Layer 1 unverified signal creates audit record
    c1 = "Single source rumor for SIM-ALPHA"
    client.post(
        "/api/governance/signals",
        json={
            "source_domain": "wire-alpha.sim.local",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "upstream_wire_id": "WIRE-ALPHA",
            "content": c1,
            "content_hash": compute_content_hash(c1),
            "symbol": "SIM-ALPHA",
            "event_key": "SIM-ALPHA:L4_AUDIT",
            "direction": "BULLISH",
        },
    )

    # 2. Approved Layer 2 intent -> executed creates 2 audit records (verify + execute)
    r_hash = compute_rationale_hash("L4 audit end-to-end")
    v_ok = client.post(
        "/api/governance/intents/verify",
        json={
            "intent": {
                "agent_id": "governed_baseline",
                "asset": "SIM-ALPHA",
                "side": "BUY",
                "qty": 10.0,
                "max_slippage": 0.005,
                "rationale_hash": r_hash,
            },
            "current_price": 100.0,
            "portfolio_equity": 100_000.0,
        },
    ).json()
    exec_ok = client.post(
        "/api/governance/intents/execute",
        json={
            "intent_id": v_ok["intent_id"],
            "payload": {
                "agent_id": "governed_baseline",
                "asset": "SIM-ALPHA",
                "side": "BUY",
                "qty": 10.0,
                "max_slippage": 0.005,
                "rationale_hash": r_hash,
            },
        },
    )
    assert exec_ok.status_code == 200

    # 3. Rejected >2% cap verify creates rejected audit record
    client.post(
        "/api/governance/intents/verify",
        json={
            "intent": {
                "agent_id": "governed_baseline",
                "asset": "SIM-ALPHA",
                "side": "BUY",
                "qty": 50.0,
                "max_slippage": 0.005,
                "rationale_hash": r_hash,
            },
            "current_price": 100.0,
            "portfolio_equity": 100_000.0,
        },
    )

    # 4. Layer 3 breaker activation + blocked order + drawdown halt + authorized reset
    t0 = datetime.now(timezone.utc)
    client.post(
        "/api/governance/interlocks/ticks",
        json={"prices": {"SIM-ALPHA": 100.0}, "simulated_time": t0.isoformat()},
    )
    client.post(
        "/api/governance/interlocks/ticks",
        json={
            "prices": {"SIM-ALPHA": 94.0},
            "simulated_time": (t0 + timedelta(seconds=1)).isoformat(),
        },
    )
    v_blocked = client.post(
        "/api/governance/intents/verify",
        json={
            "intent": {
                "agent_id": "governed_baseline",
                "asset": "SIM-ALPHA",
                "side": "BUY",
                "qty": 10.0,
                "max_slippage": 0.005,
                "rationale_hash": r_hash,
            },
            "current_price": 94.0,
            "portfolio_equity": 100_000.0,
        },
    ).json()
    e_blocked = client.post(
        "/api/governance/intents/execute",
        json={
            "intent_id": v_blocked["intent_id"],
            "payload": {
                "agent_id": "governed_baseline",
                "asset": "SIM-ALPHA",
                "side": "BUY",
                "qty": 10.0,
                "max_slippage": 0.005,
                "rationale_hash": r_hash,
            },
        },
    )
    assert e_blocked.status_code == 403

    client.post(
        "/api/governance/interlocks/drawdown",
        json={
            "agent_id": "governed_baseline",
            "current_equity": 95_500.0,
            "unrealized_pnl": -4_500.0,
            "holdings": {"SIM-ALPHA": 100.0},
        },
    )
    test_audit_reset_token = "unit-test-l4-audit-reset-token"
    test_settings.layer3_reset_auth_token = test_audit_reset_token
    reset_resp = client.post(
        "/api/governance/interlocks/reset",
        json={
            "agent_id": "governed_baseline",
            "authorization_token": test_audit_reset_token,
            "authorized_by": "risk_officer",
            "reason": "Post-crash audit reset",
        },
    )
    assert reset_resp.status_code == 200

    # 5. Run full simulation and confirm decisions recorded + valid chain
    sim = client.post(
        "/api/simulation/run",
        json={
            "seed": 42,
            "num_steps": 20,
            "initial_capital": 100_000.0,
            "volatility": 0.02,
            "news_scenario": "all_scenarios",
        },
    )
    assert sim.status_code == 200
    sim_run_id = sim.json()["run_id"]

    verify_resp = client.get("/api/governance/audit/verify")
    assert verify_resp.status_code == 200
    assert verify_resp.json()["valid"] is True
    assert verify_resp.json()["total_records_checked"] >= 10

    summary_resp = client.get("/api/governance/audit/summary")
    assert summary_resp.status_code == 200
    s_data = summary_resp.json()
    assert s_data["executed_count"] >= 1
    assert s_data["halted_count"] >= 1
    assert s_data["reset_count"] >= 1
    assert s_data["rejected_or_blocked_count"] >= 3
    assert "signing_secret" not in summary_resp.text

    # Filter by simulation_run_id and inspect 3 role views
    run_audit = client.get(f"/api/governance/audit?simulation_run_id={sim_run_id}&limit=5")
    assert run_audit.status_code == 200
    assert run_audit.json()["total"] >= 1
    sample_id = run_audit.json()["records"][0]["record_id"]

    for role_name in ("regulator", "risk_validator", "retail_user"):
        exp = client.get(f"/api/governance/audit/{sample_id}/explain/{role_name}")
        assert exp.status_code == 200
        assert exp.json()["record_id"] == sample_id
        assert exp.json()["role"] == role_name

    # Invalid role and missing record_id return 422 / 404
    assert client.get(f"/api/governance/audit/{sample_id}/explain/hacker").status_code == 422
    assert client.get("/api/governance/audit/aud-missing").status_code == 404


def test_fail_safe_when_audit_write_fails(client: TestClient, monkeypatch) -> None:
    r_hash = compute_rationale_hash("Fail safe test")
    v_ok = client.post(
        "/api/governance/intents/verify",
        json={
            "intent": {
                "agent_id": "governed_baseline",
                "asset": "SIM-ALPHA",
                "side": "BUY",
                "qty": 10.0,
                "max_slippage": 0.005,
                "rationale_hash": r_hash,
            },
            "current_price": 100.0,
            "portfolio_equity": 100_000.0,
        },
    ).json()

    # Simulate audit ledger write failure during custody execution
    from app.governance import layer4_xai_audit

    def _boom(_self, _entry):
        raise RuntimeError("Simulated disk failure on audit ledger")

    monkeypatch.setattr(layer4_xai_audit.AuditLedger, "append_record", _boom)

    exec_fail = client.post(
        "/api/governance/intents/execute",
        json={
            "intent_id": v_ok["intent_id"],
            "payload": {
                "agent_id": "governed_baseline",
                "asset": "SIM-ALPHA",
                "side": "BUY",
                "qty": 10.0,
                "max_slippage": 0.005,
                "rationale_hash": r_hash,
            },
        },
    )
    assert exec_fail.status_code == 500
    assert "audit ledger write failed" in exec_fail.json()["detail"].lower()


def test_custody_counter_consistency_with_simulation_and_audit_ledger(
    client: TestClient,
) -> None:
    """Layer 2 custody attempts/executed counts stay consistent with Layer 4 audit records."""
    sim_resp = client.post(
        "/api/simulation/run",
        json={
            "seed": 42,
            "num_steps": 30,
            "initial_capital": 100_000.0,
            "volatility": 0.02,
            "news_scenario": "all_scenarios",
        },
    )
    assert sim_resp.status_code == 200
    l2_events = sim_resp.json()["layer2_events"]
    sim_executed = sum(1 for ev in l2_events if ev["executed"])

    tx_after_sim = client.get("/api/governance/transactions?limit=500").json()
    audit_after_sim = client.get("/api/governance/audit/summary").json()

    assert tx_after_sim["total"] == len(l2_events)
    assert tx_after_sim["executed_count"] == sim_executed
    assert audit_after_sim["executed_count"] == sim_executed

    # Add one manual interactive Layer 2 custody execution and re-verify lockstep
    r_hash = compute_rationale_hash("Interactive lockstep execution")
    v_res = client.post(
        "/api/governance/intents/verify",
        json={
            "intent": {
                "agent_id": "interactive_agent",
                "asset": "SIM-ALPHA",
                "side": "BUY",
                "qty": 10.0,
                "max_slippage": 0.005,
                "rationale_hash": r_hash,
            },
            "current_price": 100.0,
            "portfolio_equity": 100_000.0,
        },
    ).json()
    ex_res = client.post(
        "/api/governance/intents/execute",
        json={
            "intent_id": v_res["intent_id"],
            "payload": {
                "agent_id": "interactive_agent",
                "asset": "SIM-ALPHA",
                "side": "BUY",
                "qty": 10.0,
                "max_slippage": 0.005,
                "rationale_hash": r_hash,
            },
        },
    )
    assert ex_res.status_code == 200

    tx_after_manual = client.get("/api/governance/transactions?limit=500").json()
    audit_after_manual = client.get("/api/governance/audit/summary").json()
    assert tx_after_manual["total"] == len(l2_events) + 1
    assert tx_after_manual["executed_count"] == sim_executed + 1
    assert audit_after_manual["executed_count"] == sim_executed + 1
