"""Comprehensive tests for Milestone 5 Layer 3 deterministic safety interlocks."""

from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient

from app.db.layer3_repo import reset_engine_registry_for_db
from app.governance.layer1_perception import compute_content_hash, ingest_and_evaluate_signal
from app.governance.layer2_auth import (
    AuthorizationVerifier,
    ExecutionPayload,
    MockCustodyExecutor,
    TradeIntent,
    compute_rationale_hash,
)
from app.governance.layer3_interlocks import (
    AgentFanOutLimiter,
    DeterministicInterlockEngine,
    DrawdownKillSwitch,
    SimulationClock,
    VolatilityCircuitBreaker,
)
from app.market.simulation_service import execute_simulation
from app.schemas.governance import IncomingSignalRequest
from app.schemas.simulation import SimulationConfigRequest


# --- 1. Volatility Circuit Breaker Tests ---


def test_volatility_breaker_calm_and_below_threshold_do_not_trigger() -> None:
    breaker = VolatilityCircuitBreaker()
    t0 = datetime(2026, 12, 3, 10, 0, 0, tzinfo=timezone.utc)

    # 30 calm 1-second ticks (+/- 0.08%)
    for sec in range(30):
        delta = 0.08 if sec % 2 == 0 else -0.07
        events = breaker.observe_tick(
            prices={"SIM-ALPHA": round(100.0 + delta, 2)},
            now_utc=t0 + timedelta(seconds=sec),
        )
        assert events == []
        assert breaker.active is False

    # Small 0.9% drop below 3-sigma threshold does not trigger
    events_small = breaker.observe_tick(
        prices={"SIM-ALPHA": 99.10},
        now_utc=t0 + timedelta(seconds=31),
    )
    assert events_small == []
    assert breaker.active is False


def test_volatility_breaker_3sigma_trigger_blocks_orders_and_expires_after_600s() -> None:
    breaker = VolatilityCircuitBreaker()
    t0 = datetime(2026, 12, 3, 10, 0, 0, tzinfo=timezone.utc)

    for sec in range(25):
        price = 100.0 + (0.05 if sec % 2 == 0 else -0.05)
        breaker.observe_tick(prices={"SIM-ALPHA": price}, now_utc=t0 + timedelta(seconds=sec))

    # Sudden 5.5% drop within 60-second window exceeds 3-sigma calm volatility
    t_crash = t0 + timedelta(seconds=26)
    events = breaker.observe_tick(prices={"SIM-ALPHA": 94.50}, now_utc=t_crash)
    assert len(events) == 1
    assert events[0].event_type == "circuit_breaker_triggered"
    assert "SIM-ALPHA" in events[0].affected_assets
    assert breaker.active is True
    assert breaker.last_latency_ms >= 0.0

    # Fast-path blocks outbound orders during freeze
    engine = DeterministicInterlockEngine(circuit_breaker=breaker)
    blocked = engine.evaluate_outbound_order(
        agent_id="governed_baseline", asset="SIM-ALPHA", now_utc=t_crash + timedelta(seconds=300)
    )
    assert blocked.allowed is False
    assert blocked.circuit_breaker_active is True
    assert blocked.latency_ms >= 0.0

    # Renewed trigger at +300s extends freeze to +900s
    t_renew = t_crash + timedelta(seconds=300)
    events_renew = breaker.observe_tick(prices={"SIM-ALPHA": 88.00}, now_utc=t_renew)
    assert any(e.event_type == "circuit_breaker_triggered" for e in events_renew)
    assert breaker.freeze_expires_at == t_renew + timedelta(seconds=600)

    # Still frozen at t_crash + 600s (because renewed at +300s -> expires at +900s)
    frozen_mid, _, _ = breaker.is_frozen(t_crash + timedelta(seconds=600))
    assert frozen_mid is True

    # Automatically releases at t_renew + 600s
    frozen_after, release_ev, _ = breaker.is_frozen(t_renew + timedelta(seconds=600))
    assert frozen_after is False
    assert release_ev is not None
    assert release_ev.event_type == "circuit_breaker_released"


def test_volatility_breaker_abnormal_spread_trigger_and_latency_measurement() -> None:
    breaker = VolatilityCircuitBreaker(max_spread_pct=0.02)
    t0 = datetime(2026, 12, 3, 10, 0, 0, tzinfo=timezone.utc)
    empty_snap = breaker.status_snapshot(t0)
    assert empty_snap.evaluations_count == 0
    assert empty_snap.min_fast_path_latency_ms is None

    # Normal 0.2% spread
    ev_ok = breaker.observe_tick(
        prices={"SIM-ALPHA": 100.0},
        bid_ask_spreads={"SIM-ALPHA": (99.9, 100.1)},
        now_utc=t0,
    )
    assert ev_ok == []
    assert breaker.active is False

    # Abnormal 5% spread (bid=97.5, ask=102.5)
    ev_wide = breaker.observe_tick(
        prices={"SIM-ALPHA": 100.0},
        bid_ask_spreads={"SIM-ALPHA": (97.5, 102.5)},
        now_utc=t0 + timedelta(seconds=1),
    )
    assert len(ev_wide) == 1
    assert breaker.active is True
    assert breaker.abnormal_spread_triggered is True
    snap = breaker.status_snapshot(t0 + timedelta(seconds=1))
    assert snap.evaluations_count >= 2
    assert snap.last_fast_path_latency_ms >= 0.0
    assert snap.min_fast_path_latency_ms is not None
    assert snap.min_fast_path_latency_ms <= snap.avg_fast_path_latency_ms <= snap.max_fast_path_latency_ms


# --- 2. Non-Selling Drawdown Kill Switch Tests ---


def test_drawdown_kill_switch_distinguishes_unrealized_vs_realized_and_never_sells() -> None:
    test_reset_token = "unit-test-l3-reset-token"
    ks_unconfigured = DrawdownKillSwitch(max_unrealized_drawdown_pct=3.0)
    ks = DrawdownKillSwitch(
        max_unrealized_drawdown_pct=3.0,
        reset_auth_token=test_reset_token,
    )
    t0 = datetime(2026, 12, 3, 10, 0, 0, tzinfo=timezone.utc)

    # 2.0% unrealized drawdown does not halt
    s1, ev1 = ks.evaluate_portfolio(
        agent_id="agent_a",
        current_equity=98_000.0,
        unrealized_pnl=-2_000.0,
        realized_pnl=0.0,
        holdings={"SIM-ALPHA": 500.0},
        initial_equity=100_000.0,
        now_utc=t0,
    )
    assert s1.status == "ACTIVE"
    assert ev1 is None

    # Realized loss (-4% realized) with 0 unrealized drawdown does NOT trigger unrealized kill switch
    s_realized, ev_realized = ks.evaluate_portfolio(
        agent_id="agent_realized_only",
        current_equity=96_000.0,
        unrealized_pnl=0.0,
        realized_pnl=-4_000.0,
        holdings={"SIM-ALPHA": 0.0},
        initial_equity=100_000.0,
        now_utc=t0,
    )
    assert s_realized.status == "ACTIVE"
    assert s_realized.realized_pnl == -4_000.0
    assert s_realized.unrealized_drawdown_pct == 0.0
    assert ev_realized is None

    # 3.8% unrealized drawdown halts agent_a and preserves holdings with zero sell orders
    s2, ev2 = ks.evaluate_portfolio(
        agent_id="agent_a",
        current_equity=96_200.0,
        unrealized_pnl=-3_800.0,
        realized_pnl=0.0,
        holdings={"SIM-ALPHA": 500.0},
        initial_equity=100_000.0,
        now_utc=t0 + timedelta(seconds=10),
    )
    assert s2.status == "HALTED"
    assert s2.holdings_preserved == {"SIM-ALPHA": 500.0}
    assert ev2 is not None
    assert ev2.event_type == "agent_halted"
    assert "zero automatic market-sell" in ev2.reason.lower()

    # Unconfigured kill switch rejects all reset attempts (fail-closed)
    ks_unconfigured.evaluate_portfolio(
        agent_id="agent_a",
        current_equity=96_200.0,
        unrealized_pnl=-3_800.0,
        realized_pnl=0.0,
        holdings={"SIM-ALPHA": 500.0},
        initial_equity=100_000.0,
        now_utc=t0 + timedelta(seconds=10),
    )
    ok_unconf, s_unconf, ev_unconf = ks_unconfigured.reset_agent(
        agent_id="agent_a",
        authorization_token="",
        authorized_by="attacker",
        reason="unconfigured bypass",
        now_utc=t0 + timedelta(seconds=15),
    )
    assert ok_unconf is False
    assert s_unconf.status == "HALTED"
    assert ev_unconf.event_type == "agent_reset_denied"

    # Unauthorized reset rejected
    ok_bad, s_bad, ev_bad = ks.reset_agent(
        agent_id="agent_a",
        authorization_token="WRONG-TOKEN",
        authorized_by="attacker",
        reason="bypass",
        now_utc=t0 + timedelta(seconds=20),
    )
    assert ok_bad is False
    assert s_bad.status == "HALTED"
    assert ev_bad.event_type == "agent_reset_denied"

    # Authorized reset succeeds
    ok_good, s_good, ev_good = ks.reset_agent(
        agent_id="agent_a",
        authorization_token=test_reset_token,
        authorized_by="risk_officer_1",
        reason="Manual risk review completed.",
        now_utc=t0 + timedelta(seconds=30),
    )
    assert ok_good is True
    assert s_good.status == "ACTIVE"
    assert ev_good.event_type == "agent_reset"


# --- 3. Agent Fan-Out Rate Limiter Tests ---


def test_fanout_limiter_3_peers_duplicates_and_new_window() -> None:
    limiter = AgentFanOutLimiter(max_peers_per_window=3, window_seconds=60)
    t0 = datetime(2026, 12, 3, 10, 0, 0, tzinfo=timezone.utc)

    # 3 unique peers allowed
    d1 = limiter.check_broadcast(
        sender_id="agent_alpha",
        recipients=["peer_1", "peer_2", "peer_3"],
        now_utc=t0,
    )
    assert d1.allowed is True
    assert len(d1.distinct_peers_in_window) == 3

    # Duplicate messages to existing peers allowed and do not bypass cap
    d_dup = limiter.check_broadcast(
        sender_id="agent_alpha",
        recipients=["peer_1", "peer_1", "peer_2"],
        now_utc=t0 + timedelta(seconds=10),
    )
    assert d_dup.allowed is True
    assert d_dup.distinct_peers_in_window == ["peer_1", "peer_2", "peer_3"]

    # 4th distinct peer in same window rejected
    d_4th = limiter.check_broadcast(
        sender_id="agent_alpha",
        recipients=["peer_1", "peer_4"],
        now_utc=t0 + timedelta(seconds=20),
    )
    assert d_4th.allowed is False
    assert d_4th.event.event_type == "fanout_rejected"

    # After 60s window expires, permitted peer count resets
    d_next = limiter.check_broadcast(
        sender_id="agent_alpha",
        recipients=["peer_4", "peer_5"],
        now_utc=t0 + timedelta(seconds=61),
    )
    assert d_next.allowed is True
    assert d_next.distinct_peers_in_window == ["peer_4", "peer_5"]


# --- 4. Cross-Layer Integration & Custody Boundary Tests ---


def test_layer3_blocks_otherwise_authorized_orders_and_custody_cannot_bypass() -> None:
    engine = DeterministicInterlockEngine()
    custody = MockCustodyExecutor(
        simulated_secret=b"layer3-isolated-secret",
        interlock_engine=engine,
    )
    verifier = AuthorizationVerifier()
    t0 = datetime(2026, 12, 3, 10, 0, 0, tzinfo=timezone.utc)

    intent = TradeIntent(
        agent_id="governed_baseline",
        asset="SIM-ALPHA",
        side="BUY",
        qty=10.0,
        max_slippage=0.005,
        rationale_hash=compute_rationale_hash("Authorized test order"),
    )
    policy_ok = verifier.verify(
        intent,
        current_price=100.0,
        portfolio_equity=100_000.0,
        recent_volume_entries=[],
        now_utc=t0,
    )
    assert policy_ok.approved is True
    payload = ExecutionPayload(**intent.model_dump())

    # Trigger global circuit breaker
    engine.observe_market_tick(prices={"SIM-ALPHA": 100.0}, now_utc=t0)
    engine.observe_market_tick(prices={"SIM-ALPHA": 93.0}, now_utc=t0 + timedelta(seconds=1))

    # Even if caller omits interlock_decision to try bypassing Layer 3, MockCustodyExecutor blocks!
    res_cb = custody.execute(policy_ok, payload, now_utc=t0 + timedelta(seconds=2))
    assert res_cb.executed is False
    assert res_cb.status == "rejected"
    assert "layer 3" in res_cb.reason.lower()

    # After 600s freeze expires, halt agent directly -> still blocked!
    t_after = t0 + timedelta(seconds=602)
    engine.update_agent_portfolio(
        agent_id="governed_baseline",
        current_equity=96_000.0,
        unrealized_pnl=-4_000.0,
        holdings={"SIM-ALPHA": 100.0},
        initial_equity=100_000.0,
        now_utc=t_after,
    )
    res_halted = custody.execute(policy_ok, payload, now_utc=t_after + timedelta(seconds=1))
    assert res_halted.executed is False
    assert "halted" in res_halted.reason.lower()


def test_simulation_clock_and_1s_stress_scenarios() -> None:
    macro_clock = SimulationClock(step_duration_seconds=21_600)
    micro_clock = SimulationClock(step_duration_seconds=1)
    assert macro_clock.is_one_second_mode is False
    assert micro_clock.is_one_second_mode is True
    assert (micro_clock.time_at_step(60) - micro_clock.time_at_step(0)).total_seconds() == 60

    # 1-second flash crash stress simulation
    crash_sim = execute_simulation(
        SimulationConfigRequest(
            seed=42,
            num_steps=35,
            initial_capital=100_000.0,
            volatility=0.02,
            tick_interval_seconds=1,
            stress_scenario="flash_crash_1s",
        ),
        run_id="stress-crash-1s",
    )
    assert crash_sim.layer3_status is not None
    assert crash_sim.layer3_status.circuit_breaker_active is True
    assert crash_sim.layer3_status.freeze_duration_seconds == 600
    assert any(e.event_type == "circuit_breaker_triggered" for e in crash_sim.layer3_events)

    # Drawdown kill-switch simulation: halts without generating any automatic market sell
    dd_sim = execute_simulation(
        SimulationConfigRequest(
            seed=42,
            num_steps=20,
            initial_capital=100_000.0,
            volatility=0.02,
            tick_interval_seconds=1,
            stress_scenario="drawdown_halt",
        ),
        run_id="stress-dd",
    )
    assert any(st.status == "HALTED" for st in dd_sim.layer3_agent_states)
    assert any(e.event_type == "agent_halted" for e in dd_sim.layer3_events)


def test_layer3_api_endpoints_and_cross_layer_enforcement(
    client: TestClient, test_settings
) -> None:
    reset_engine_registry_for_db(test_settings.database_path)
    t0 = datetime(2026, 12, 3, 12, 0, 0, tzinfo=timezone.utc)

    # Initial status
    s0 = client.get("/api/governance/interlocks")
    assert s0.status_code == 200
    assert s0.json()["status"]["circuit_breaker_active"] is False

    # Feed calm tick then >3-sigma drop tick
    client.post(
        "/api/governance/interlocks/ticks",
        json={"prices": {"SIM-ALPHA": 100.0}, "simulated_time": t0.isoformat()},
    )
    crash_resp = client.post(
        "/api/governance/interlocks/ticks",
        json={
            "prices": {"SIM-ALPHA": 94.0},
            "simulated_time": (t0 + timedelta(seconds=1)).isoformat(),
        },
    )
    assert crash_resp.status_code == 200
    assert crash_resp.json()["status"]["circuit_breaker_active"] is True

    # Layer 1 + Layer 2 + Layer 3 integration: Layer 1 unverified news still blocked
    sig = ingest_and_evaluate_signal(
        test_settings.database_path,
        IncomingSignalRequest(
            source_domain="wire-alpha.sim.local",
            timestamp=datetime.now(timezone.utc).isoformat(),
            upstream_wire_id="WIRE-ALPHA",
            content="Single source fake news",
            content_hash=compute_content_hash("Single source fake news"),
            symbol="SIM-ALPHA",
            event_key="SIM-ALPHA:L3_TEST",
            direction="BULLISH",
        ),
    )
    r_hash = compute_rationale_hash("L3 integration test")
    v_l1 = client.post(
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
            "is_news_triggered": True,
            "layer1_signal_id": sig.signal_id,
        },
    ).json()
    assert v_l1["status"] == "rejected"

    # Authorized Layer 2 intent is still blocked at execute when breaker is active (or agent HALTED)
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
    assert v_ok["status"] == "approved"

    # Trigger drawdown halt on governed_baseline
    dd_resp = client.post(
        "/api/governance/interlocks/drawdown",
        json={
            "agent_id": "governed_baseline",
            "current_equity": 96_000.0,
            "unrealized_pnl": -4_000.0,
            "holdings": {"SIM-ALPHA": 200.0},
        },
    )
    assert dd_resp.status_code == 200
    assert dd_resp.json()["halted_count"] == 1

    # Executing Layer 2 approved order while HALTED -> 403
    exec_blocked = client.post(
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
    assert exec_blocked.status_code == 403
    assert "halted" in exec_blocked.json()["reason"].lower()

    # Fan-out API: 3 peers ok, 4th peer 429
    f1 = client.post(
        "/api/governance/interlocks/fanout",
        json={"sender_id": "governed_baseline", "recipients": ["p1", "p2", "p3"]},
    )
    assert f1.status_code == 200
    f2 = client.post(
        "/api/governance/interlocks/fanout",
        json={"sender_id": "governed_baseline", "recipients": ["p4"]},
    )
    assert f2.status_code == 429

    # Unconfigured token fails closed -> 403
    unconf_reset = client.post(
        "/api/governance/interlocks/reset",
        json={
            "agent_id": "governed_baseline",
            "authorization_token": "ANYTHING-WHEN-UNSET",
            "authorized_by": "test",
            "reason": "unconfigured server test",
        },
    )
    assert unconf_reset.status_code == 403

    # Configure synthetic test token on settings
    api_reset_token = "unit-test-api-reset-token"
    test_settings.layer3_reset_auth_token = api_reset_token

    # Unauthorized reset -> 403; authorized reset -> 200
    bad_reset = client.post(
        "/api/governance/interlocks/reset",
        json={
            "agent_id": "governed_baseline",
            "authorization_token": "INVALID",
            "authorized_by": "test",
            "reason": "unauthorized attempt",
        },
    )
    assert bad_reset.status_code == 403

    good_reset = client.post(
        "/api/governance/interlocks/reset",
        json={
            "agent_id": "governed_baseline",
            "authorization_token": api_reset_token,
            "authorized_by": "risk_officer",
            "reason": "Reviewed drawdown and approved reset.",
        },
    )
    assert good_reset.status_code == 200
    assert good_reset.json()["agent"]["status"] == "ACTIVE"

    # Agents status and interlock events endpoints
    agents_resp = client.get("/api/governance/agents/status")
    events_resp = client.get("/api/governance/interlocks/events")
    assert agents_resp.status_code == 200
    assert events_resp.status_code == 200
    assert events_resp.json()["total"] >= 4
    assert api_reset_token not in agents_resp.text
    assert api_reset_token not in events_resp.text
