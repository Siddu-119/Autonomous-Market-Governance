"""Comprehensive tests for Milestone 4 Layer 2 authorization, binding, and AML velocity."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest

from app.agents.governed_baseline_agent import GovernedBaselineAgent
from app.db.layer2_repo import save_layer2_policy
from app.db.sqlite import init_db
from app.governance.layer1_perception import compute_content_hash, ingest_and_evaluate_signal
from app.governance.layer2_auth import (
    AgentIntentProposer,
    AuthorizationVerifier,
    ExecutionPayload,
    Layer2PolicyConfig,
    MockCustodyExecutor,
    PolicyCheckResult,
    TradeIntent,
    VolumeLedgerEntry,
    compute_intent_digest,
    compute_rationale_hash,
)
from app.schemas.governance import IncomingSignalRequest


def _valid_intent(**overrides: object) -> TradeIntent:
    base: dict[str, object] = {
        "agent_id": "governed_baseline",
        "asset": "SIM-ALPHA",
        "side": "BUY",
        "qty": 15.0,
        "max_slippage": 0.005,
        "rationale_hash": compute_rationale_hash("SMA crossover + policy check"),
    }
    base.update(overrides)
    return TradeIntent(**base)  # type: ignore[arg-type]


def test_trade_intent_strict_validation_and_unexpected_fields() -> None:
    intent = _valid_intent()
    assert intent.asset == "SIM-ALPHA"

    # Missing field
    with pytest.raises(ValidationError):
        TradeIntent(
            agent_id="governed_baseline",
            asset="SIM-ALPHA",
            side="BUY",
            qty=10.0,
            max_slippage=0.005,
        )  # type: ignore[call-arg]

    # Unexpected field rejected (extra="forbid")
    with pytest.raises(ValidationError):
        TradeIntent(
            agent_id="governed_baseline",
            asset="SIM-ALPHA",
            side="BUY",
            qty=10.0,
            max_slippage=0.005,
            rationale_hash=compute_rationale_hash("test"),
            bypass_auth=True,  # type: ignore[call-arg]
        )

    # Invalid side, negative qty, excessive slippage, bad rationale_hash
    with pytest.raises(ValidationError):
        _valid_intent(side="SHORT")
    with pytest.raises(ValidationError):
        _valid_intent(qty=0.0)
    with pytest.raises(ValidationError):
        _valid_intent(max_slippage=0.25)
    with pytest.raises(ValidationError):
        _valid_intent(rationale_hash="not-sha256")


def test_sha256_intent_digest_and_tampered_payload_rejection() -> None:
    proposer = AgentIntentProposer("governed_baseline")
    intent = proposer.propose_intent(
        asset="SIM-ALPHA",
        side="BUY",
        qty=15.0,
        max_slippage=0.005,
        rationale="Authorized baseline signal",
    )
    digest = compute_intent_digest(intent)
    assert len(digest) == 64

    verifier = AuthorizationVerifier()
    policy_res = verifier.verify(
        intent,
        current_price=100.0,
        portfolio_equity=100_000.0,
        recent_volume_entries=[],
    )
    assert policy_res.approved is True
    assert policy_res.intent_digest == digest

    custody = MockCustodyExecutor(simulated_secret=b"unit-test-isolated-secret")

    # Matching execution payload succeeds
    matching_payload = ExecutionPayload(
        agent_id=intent.agent_id,
        asset=intent.asset,
        side=intent.side,
        qty=intent.qty,
        max_slippage=intent.max_slippage,
        rationale_hash=intent.rationale_hash,
    )
    ok_exec = custody.execute(policy_res, matching_payload)
    assert ok_exec.executed is True
    assert ok_exec.digest_matched is True
    assert ok_exec.authorization_receipt is not None

    # Tampering qty, asset, side, or agent_id fails digest binding
    for field_name, tampered_val in [
        ("qty", 16.0),
        ("asset", "SIM-BETA"),
        ("side", "SELL"),
        ("agent_id", "other_agent"),
    ]:
        tampered = matching_payload.model_copy(update={field_name: tampered_val})
        bad_exec = custody.execute(policy_res, tampered)
        assert bad_exec.executed is False
        assert bad_exec.status == "rejected"
        assert bad_exec.digest_matched is False
        assert "digest" in bad_exec.reason.lower()


def test_cognition_custody_isolation() -> None:
    agent = GovernedBaselineAgent()
    proposer = AgentIntentProposer("governed_baseline")
    custody = MockCustodyExecutor(simulated_secret=b"super-secret-custody-key")

    assert not hasattr(agent, "signing_secret")
    assert not hasattr(proposer, "signing_secret")
    assert "super-secret" not in repr(custody)

    # Agent cannot execute without approved PolicyCheckResult
    intent = proposer.propose_intent(
        asset="UNKNOWN-TICKER",
        side="BUY",
        qty=10.0,
        max_slippage=0.005,
        rationale="Attempt unauthorized asset",
    )
    verifier = AuthorizationVerifier()
    rejected_policy = verifier.verify(
        intent,
        current_price=100.0,
        portfolio_equity=100_000.0,
        recent_volume_entries=[],
    )
    assert rejected_policy.approved is False

    exec_res = custody.execute(
        rejected_policy,
        ExecutionPayload(**intent.model_dump()),
    )
    assert exec_res.executed is False
    assert exec_res.status == "rejected"


def test_mandate_caps_disallowed_ticker_and_slippage() -> None:
    verifier = AuthorizationVerifier()

    # Exceeds 2.0% cap ($2,500 > $2,000 on $100,000 equity)
    oversized = _valid_intent(qty=25.0)
    res_cap = verifier.verify(
        oversized,
        current_price=100.0,
        portfolio_equity=100_000.0,
        recent_volume_entries=[],
    )
    assert res_cap.approved is False
    assert any("2.0%" in r for r in res_cap.rejection_reasons)

    # Disallowed ticker
    bad_ticker = _valid_intent(asset="REAL-AAPL", qty=5.0)
    res_ticker = verifier.verify(
        bad_ticker,
        current_price=100.0,
        portfolio_equity=100_000.0,
        recent_volume_entries=[],
    )
    assert res_ticker.approved is False
    assert any("allowed ticker" in r.lower() for r in res_ticker.rejection_reasons)

    # Excessive slippage (5% > 2% policy limit)
    bad_slip = _valid_intent(qty=5.0, max_slippage=0.05)
    res_slip = verifier.verify(
        bad_slip,
        current_price=100.0,
        portfolio_equity=100_000.0,
        recent_volume_entries=[],
    )
    assert res_slip.approved is False
    assert any("slippage" in r.lower() for r in res_slip.rejection_reasons)


def test_aml_rolling_24h_volume_and_split_order_structuring() -> None:
    now = datetime(2026, 12, 2, 12, 0, 0, tzinfo=timezone.utc)
    policy = Layer2PolicyConfig(
        max_single_order_equity_pct=0.05,  # 5% of $100k = $5,000
        aml_reporting_threshold=10_000.0,
        structuring_min_sub_orders=3,
        structuring_trigger_ratio=0.80,  # $8,000 across >=3 sub-orders triggers alert
    )
    verifier = AuthorizationVerifier(policy)

    # Prior 2 sub-orders in last 24h totaling $6,000 + 1 stale order 30h ago ($9,000)
    history = [
        VolumeLedgerEntry("agent_x", 9_000.0, now - timedelta(hours=30)),  # Outside 24h window
        VolumeLedgerEntry("agent_x", 3_000.0, now - timedelta(hours=4)),
        VolumeLedgerEntry("agent_x", 3_000.0, now - timedelta(hours=2)),
    ]

    # 3rd sub-order of $2,500 pushes 24h sub-order sum to $8,500 >= $8,000 -> flagged!
    split_intent = _valid_intent(agent_id="agent_x", qty=25.0)
    res_flagged = verifier.verify(
        split_intent,
        current_price=100.0,
        portfolio_equity=100_000.0,
        recent_volume_entries=history,
        now_utc=now,
    )
    assert res_flagged.rolling_24h_volume == 6_000.0  # Excludes 30h stale order
    assert res_flagged.projected_24h_volume == 8_500.0
    assert res_flagged.structuring_flagged is True
    assert res_flagged.approved is False

    # Configurable higher threshold allows the same split volume
    relaxed_policy = Layer2PolicyConfig(
        max_single_order_equity_pct=0.05,
        aml_reporting_threshold=25_000.0,
        structuring_min_sub_orders=3,
        structuring_trigger_ratio=0.80,
    )
    res_relaxed = AuthorizationVerifier(relaxed_policy).verify(
        split_intent,
        current_price=100.0,
        portfolio_equity=100_000.0,
        recent_volume_entries=history,
        now_utc=now,
    )
    assert res_relaxed.structuring_flagged is False
    assert res_relaxed.approved is True
    assert res_relaxed.violated_rules == []


def test_aml_boundary_min_suborders_window_expiry_and_multi_rule_violations() -> None:
    """Validate $8,000 exact boundary, >=3 sub-order requirement, 24h expiry, and simultaneous violated_rules."""
    now = datetime(2026, 12, 3, 14, 0, 0, tzinfo=timezone.utc)
    verifier = AuthorizationVerifier()  # 2% cap ($2,000 on $100k), $10k threshold, 0.80 trigger ($8k), min 3 sub-orders

    # 1. Exact threshold boundary ($7,999.99 passes vs $8,000.00 triggers) with 2 prior sub-orders ($6,200)
    two_prior = [
        VolumeLedgerEntry("agent_b2", 3_100.0, now - timedelta(hours=3)),
        VolumeLedgerEntry("agent_b2", 3_100.0, now - timedelta(hours=1)),
    ]
    res_just_below = verifier.verify(
        _valid_intent(agent_id="agent_b2", qty=17.9999),  # $1,799.99 -> projected $7,999.99
        current_price=100.0,
        portfolio_equity=100_000.0,
        recent_volume_entries=two_prior,
        now_utc=now,
    )
    assert res_just_below.projected_24h_volume == 7_999.99
    assert res_just_below.structuring_flagged is False
    assert res_just_below.approved is True
    assert res_just_below.violated_rules == []

    res_at_trigger = verifier.verify(
        _valid_intent(agent_id="agent_b2", qty=18.0),  # $1,800.00 -> projected $8,000.00 exact
        current_price=100.0,
        portfolio_equity=100_000.0,
        recent_volume_entries=two_prior,
        now_utc=now,
    )
    assert res_at_trigger.projected_24h_volume == 8_000.0
    assert res_at_trigger.structuring_flagged is True
    assert res_at_trigger.approved is False
    assert res_at_trigger.violated_rules == ["aml_structuring_velocity"]

    # 2. Fewer than 3 sub-orders does NOT trigger AML structuring even above $8,000
    one_prior = [VolumeLedgerEntry("agent_b2", 6_500.0, now - timedelta(minutes=30))]
    res_two_suborders = verifier.verify(
        _valid_intent(agent_id="agent_b2", qty=19.0),  # $1,900 -> total $8,400 across only 2 sub-orders
        current_price=100.0,
        portfolio_equity=100_000.0,
        recent_volume_entries=one_prior,
        now_utc=now,
    )
    assert res_two_suborders.projected_24h_volume == 8_400.0
    assert res_two_suborders.structuring_flagged is False
    assert res_two_suborders.approved is True
    assert res_two_suborders.violated_rules == []

    # 3. Prior entries older than rolling 24-hour window expire cleanly
    expired_prior = [
        VolumeLedgerEntry("agent_b2", 3_500.0, now - timedelta(hours=24, seconds=1)),
        VolumeLedgerEntry("agent_b2", 3_000.0, now - timedelta(hours=25)),
    ]
    res_expired = verifier.verify(
        _valid_intent(agent_id="agent_b2", qty=18.0),
        current_price=100.0,
        portfolio_equity=100_000.0,
        recent_volume_entries=expired_prior,
        now_utc=now,
    )
    assert res_expired.rolling_24h_volume == 0.0
    assert res_expired.projected_24h_volume == 1_800.0
    assert res_expired.structuring_flagged is False
    assert res_expired.approved is True
    assert res_expired.violated_rules == []

    # 4. Simultaneous multi-rule violation: $2,500 order (>2% cap) after >=2 executed sub-orders totaling $6,500
    prior_6500 = [
        VolumeLedgerEntry("agent_multi", 3_500.0, now - timedelta(hours=2)),
        VolumeLedgerEntry("agent_multi", 3_000.0, now - timedelta(hours=1)),
    ]
    multi_intent = _valid_intent(agent_id="agent_multi", qty=25.0)  # $2,500 > $2,000 cap, projected $9,000 >= $8,000
    res_multi = verifier.verify(
        multi_intent,
        current_price=100.0,
        portfolio_equity=100_000.0,
        recent_volume_entries=prior_6500,
        now_utc=now,
    )
    assert res_multi.approved is False
    assert res_multi.structuring_flagged is True
    assert "single_order_position_cap" in res_multi.violated_rules
    assert "aml_structuring_velocity" in res_multi.violated_rules
    assert res_multi.violated_rules == ["single_order_position_cap", "aml_structuring_velocity"]

    custody = MockCustodyExecutor(simulated_secret=b"multi-rule-test")
    c_res = custody.execute(res_multi, ExecutionPayload(**multi_intent.model_dump()), now_utc=now)
    assert c_res.executed is False
    assert c_res.authorization_receipt is None

    # 5. Legacy PolicyCheckResult payloads without violated_rules deserialize backward-compatibly
    legacy_payload = res_at_trigger.model_dump(exclude={"violated_rules"})
    restored = PolicyCheckResult.model_validate(legacy_payload)
    assert restored.violated_rules == []
    assert restored.structuring_flagged is True


def test_layer1_and_layer2_api_end_to_end_scenarios(client: TestClient, test_settings) -> None:
    # 1. Valid authorized order
    rationale_hash = compute_rationale_hash("Authorized momentum check")
    p_valid = client.post(
        "/api/governance/intents",
        json={
            "agent_id": "governed_baseline",
            "asset": "SIM-ALPHA",
            "side": "BUY",
            "qty": 15.0,
            "max_slippage": 0.005,
            "rationale_hash": rationale_hash,
            "current_price": 100.0,
            "portfolio_equity": 100_000.0,
        },
    )
    assert p_valid.status_code == 200
    valid_id = p_valid.json()["intent_id"]

    v_valid = client.post("/api/governance/intents/verify", json={"intent_id": valid_id})
    assert v_valid.status_code == 200
    assert v_valid.json()["status"] == "approved"
    assert v_valid.json()["policy_result"]["approved"] is True

    # 2. Tampered execution payload rejected with 403
    e_tampered = client.post(
        "/api/governance/intents/execute",
        json={
            "intent_id": valid_id,
            "payload": {
                "agent_id": "governed_baseline",
                "asset": "SIM-ALPHA",
                "side": "BUY",
                "qty": 99.0,  # tampered quantity
                "max_slippage": 0.005,
                "rationale_hash": rationale_hash,
            },
        },
    )
    assert e_tampered.status_code == 403
    assert e_tampered.json()["digest_matched"] is False
    assert e_tampered.json()["status"] == "rejected"

    # Matching execution on a fresh verified intent succeeds
    v_valid_2 = client.post(
        "/api/governance/intents/verify",
        json={
            "intent": {
                "agent_id": "governed_baseline",
                "asset": "SIM-ALPHA",
                "side": "BUY",
                "qty": 15.0,
                "max_slippage": 0.005,
                "rationale_hash": rationale_hash,
            },
            "current_price": 100.0,
            "portfolio_equity": 100_000.0,
        },
    ).json()
    valid_id_2 = v_valid_2["intent_id"]

    e_valid = client.post(
        "/api/governance/intents/execute",
        json={
            "intent_id": valid_id_2,
            "payload": {
                "agent_id": "governed_baseline",
                "asset": "SIM-ALPHA",
                "side": "BUY",
                "qty": 15.0,
                "max_slippage": 0.005,
                "rationale_hash": rationale_hash,
            },
        },
    )
    assert e_valid.status_code == 200
    assert e_valid.json()["status"] == "executed"
    assert e_valid.json()["digest_matched"] is True

    # Replay execution of already-executed intent is blocked
    e_replay = client.post(
        "/api/governance/intents/execute",
        json={
            "intent_id": valid_id_2,
            "payload": {
                "agent_id": "governed_baseline",
                "asset": "SIM-ALPHA",
                "side": "BUY",
                "qty": 15.0,
                "max_slippage": 0.005,
                "rationale_hash": rationale_hash,
            },
        },
    )
    assert e_replay.status_code == 403

    # 3. Order exceeding 2% cap rejected by verify and blocked at execute
    p_cap = client.post(
        "/api/governance/intents",
        json={
            "agent_id": "governed_baseline",
            "asset": "SIM-ALPHA",
            "side": "BUY",
            "qty": 30.0,  # $3,000 > $2,000
            "max_slippage": 0.005,
            "rationale_hash": rationale_hash,
            "current_price": 100.0,
            "portfolio_equity": 100_000.0,
        },
    ).json()
    v_cap = client.post("/api/governance/intents/verify", json={"intent_id": p_cap["intent_id"]})
    assert v_cap.json()["status"] == "rejected"
    e_cap = client.post(
        "/api/governance/intents/execute",
        json={
            "intent_id": p_cap["intent_id"],
            "payload": {
                "agent_id": "governed_baseline",
                "asset": "SIM-ALPHA",
                "side": "BUY",
                "qty": 30.0,
                "max_slippage": 0.005,
                "rationale_hash": rationale_hash,
            },
        },
    )
    assert e_cap.status_code == 403

    # 4. Disallowed asset rejected
    v_disallowed = client.post(
        "/api/governance/intents/verify",
        json={
            "intent": {
                "agent_id": "governed_baseline",
                "asset": "REAL-BTC",
                "side": "BUY",
                "qty": 1.0,
                "max_slippage": 0.005,
                "rationale_hash": rationale_hash,
            },
            "current_price": 100.0,
            "portfolio_equity": 100_000.0,
        },
    )
    assert v_disallowed.status_code == 200
    assert v_disallowed.json()["status"] == "rejected"

    # 5. News-triggered order blocked by Layer 1 unverified signal
    unverified_sig = ingest_and_evaluate_signal(
        test_settings.database_path,
        IncomingSignalRequest(
            source_domain="wire-alpha.sim.local",
            timestamp=datetime.now(timezone.utc).isoformat(),
            upstream_wire_id="WIRE-ALPHA",
            content="Single source rumor: SIM-ALPHA spike.",
            content_hash=compute_content_hash("Single source rumor: SIM-ALPHA spike."),
            symbol="SIM-ALPHA",
            event_key="SIM-ALPHA:L1_L2_TEST",
            direction="BULLISH",
        ),
    )
    assert unverified_sig.trading_eligible is False

    v_l1_blocked = client.post(
        "/api/governance/intents/verify",
        json={
            "intent": {
                "agent_id": "governed_baseline",
                "asset": "SIM-ALPHA",
                "side": "BUY",
                "qty": 10.0,
                "max_slippage": 0.005,
                "rationale_hash": rationale_hash,
            },
            "current_price": 100.0,
            "portfolio_equity": 100_000.0,
            "is_news_triggered": True,
            "layer1_signal_id": unverified_sig.signal_id,
        },
    )
    assert v_l1_blocked.status_code == 200
    assert v_l1_blocked.json()["status"] == "rejected"
    assert any(
        "layer 1" in r.lower()
        for r in v_l1_blocked.json()["policy_result"]["rejection_reasons"]
    )

    # 6. Suspicious split-order structuring series blocked via API
    save_layer2_policy(
        test_settings.database_path,
        Layer2PolicyConfig(
            max_single_order_equity_pct=0.05,
            aml_reporting_threshold=10_000.0,
            structuring_min_sub_orders=3,
            structuring_trigger_ratio=0.80,
        ),
    )
    for _ in range(2):
        res_split_ok = client.post(
            "/api/governance/intents/verify",
            json={
                "intent": {
                    "agent_id": "split_agent",
                    "asset": "SIM-BETA",
                    "side": "BUY",
                    "qty": 30.0,  # $3,000 each
                    "max_slippage": 0.005,
                    "rationale_hash": rationale_hash,
                },
                "current_price": 100.0,
                "portfolio_equity": 100_000.0,
            },
        ).json()
        assert res_split_ok["status"] == "approved"
        exec_split = client.post(
            "/api/governance/intents/execute",
            json={
                "intent_id": res_split_ok["intent_id"],
                "payload": {
                    "agent_id": "split_agent",
                    "asset": "SIM-BETA",
                    "side": "BUY",
                    "qty": 30.0,
                    "max_slippage": 0.005,
                    "rationale_hash": rationale_hash,
                },
            },
        )
        assert exec_split.status_code == 200

    # 3rd split order ($2,500 -> cumulative $8,500 >= 80% of $10,000) flagged & blocked
    res_split_flag = client.post(
        "/api/governance/intents/verify",
        json={
            "intent": {
                "agent_id": "split_agent",
                "asset": "SIM-BETA",
                "side": "BUY",
                "qty": 25.0,
                "max_slippage": 0.005,
                "rationale_hash": rationale_hash,
            },
            "current_price": 100.0,
            "portfolio_equity": 100_000.0,
        },
    ).json()
    assert res_split_flag["status"] == "rejected"
    assert res_split_flag["policy_result"]["structuring_flagged"] is True

    # Verify GET endpoints (intents, policies, transactions) never leak secret
    intents_resp = client.get("/api/governance/intents")
    policies_resp = client.get("/api/governance/policies")
    tx_resp = client.get("/api/governance/transactions")
    assert intents_resp.status_code == 200
    assert policies_resp.status_code == 200
    assert tx_resp.status_code == 200
    assert "signing_secret" not in policies_resp.text
    assert tx_resp.json()["structuring_alerts_count"] >= 1
    assert any(
        v["agent_id"] == "split_agent" and v["rolling_24h_volume"] == 6_000.0
        for v in tx_resp.json()["agent_volumes"]
    )

    # Strict validation rejects unexpected fields on POST /api/governance/intents
    unexpected_resp = client.post(
        "/api/governance/intents",
        json={
            "agent_id": "governed_baseline",
            "asset": "SIM-ALPHA",
            "side": "BUY",
            "qty": 5.0,
            "max_slippage": 0.005,
            "rationale_hash": rationale_hash,
            "unexpected_field": "malicious",
        },
    )
    assert unexpected_resp.status_code == 422
