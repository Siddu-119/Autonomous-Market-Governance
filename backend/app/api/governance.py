"""FastAPI routes for Milestone 3 (Layer 1), Milestone 4 (Layer 2), and Milestone 5 (Layer 3)."""

from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import JSONResponse

from app.config import Settings, get_settings
from app.db.governance_repo import (
    QUARANTINE_TTL_SECONDS,
    cleanup_expired_quarantine,
    list_evaluated_signals,
    list_quarantine_entries,
)
from app.db.layer2_repo import (
    count_execution_records,
    count_intent_records,
    get_intent_record,
    get_layer1_signal_by_id,
    get_layer2_policy,
    get_recent_volume_entries,
    list_execution_records,
    list_intent_records,
    save_execution_record,
    save_proposed_intent,
    sync_existing_simulation_custody_events,
    update_intent_verification,
)
from app.db.layer3_repo import (
    get_interlock_engine,
    list_agent_states,
    list_fanout_logs,
    list_interlock_events,
    save_agent_state,
    save_circuit_breaker_state,
    save_fanout_decision,
    save_interlock_events,
)
from app.db.layer4_repo import get_audit_ledger, get_audit_summary
from app.governance.layer1_perception import ingest_and_evaluate_signal
from app.governance.layer2_auth import (
    AuthorizationVerifier,
    MockCustodyExecutor,
    TradeIntent,
)
from app.governance.layer4_xai_audit import (
    AuditRecord,
    AuditRecordInput,
    ChainIntegrityReport,
    DecisionType,
    ExplanationRole,
    RoleExplanation,
    generate_explanation,
)
from app.schemas.governance import (
    AgentStatusListResponse,
    AuditListResponse,
    AuditSummaryResponse,
    DrawdownCheckRequest,
    EvaluatedSignalResponse,
    ExecuteIntentRequest,
    ExecuteIntentResponse,
    FanOutCheckRequest,
    FanOutCheckResponse,
    IncomingSignalRequest,
    IntentListResponse,
    IntentRecordResponse,
    InterlockEventsResponse,
    InterlocksSnapshotResponse,
    Layer2PoliciesResponse,
    Layer2TransactionsResponse,
    PriceTickRequest,
    ProposeIntentRequest,
    QuarantineCleanupResponse,
    QuarantineListResponse,
    ResetAgentRequest,
    ResetAgentResponse,
    SignalListResponse,
    VerificationStatus,
    VerifyIntentRequest,
)

router = APIRouter(prefix="/governance", tags=["governance"])

# Isolated custody secret (never exposed via API)
_CUSTODY_EXECUTOR = MockCustodyExecutor()


@router.post(
    "/signals",
    response_model=EvaluatedSignalResponse,
    summary="Ingest and evaluate an external market signal through Layer 1",
)
def submit_signal(
    signal: IncomingSignalRequest,
    settings: Settings = Depends(get_settings),
) -> EvaluatedSignalResponse:
    """Validate provenance, SHA-256 hash, independence, and prompt injections."""
    evaluated = ingest_and_evaluate_signal(settings.database_path, signal)
    decision_type: DecisionType = (
        "approved"
        if evaluated.trading_eligible
        else "blocked"
        if evaluated.quarantined
        else "rejected"
    )
    get_audit_ledger(settings.database_path).append_record(
        AuditRecordInput(
            agent_id="layer1_perception",
            asset=evaluated.symbol,
            decision_type=decision_type,
            decision_outcome=(
                f"Layer 1 signal '{evaluated.verification_status}' "
                f"(trading_eligible={evaluated.trading_eligible})."
            ),
            layer1_summary={
                "signal_id": evaluated.signal_id,
                "source_domain": evaluated.source_domain,
                "canonical_upstream_id": evaluated.canonical_upstream_id,
                "verification_status": evaluated.verification_status,
                "independent_source_count": evaluated.independent_source_count,
                "confirming_sources": evaluated.confirming_sources,
                "hash_verified": evaluated.hash_verified,
                "injection_detected": evaluated.injection_detected,
                "trading_eligible": evaluated.trading_eligible,
                "quarantined": evaluated.quarantined,
                "quarantine_id": evaluated.quarantine_id,
            },
            rejection_reason=None if evaluated.trading_eligible else evaluated.provenance_note,
            explanation_metadata={
                "agent_proposal_origin": "external_signal_ingestion",
                "sanitized_content": evaluated.sanitized_content,
            },
        )
    )
    return evaluated


@router.get(
    "/signals",
    response_model=SignalListResponse,
    summary="List Layer 1 evaluated market signals",
)
def get_signals(
    verification_status: VerificationStatus | None = Query(
        default=None,
        description="Optional filter by Layer 1 verification status.",
    ),
    limit: int = Query(default=100, ge=1, le=500),
    settings: Settings = Depends(get_settings),
) -> SignalListResponse:
    """Retrieve persisted Layer 1 signal evaluations from SQLite."""
    signals = list_evaluated_signals(
        settings.database_path,
        verification_status=verification_status,
        limit=limit,
    )
    return SignalListResponse(total=len(signals), signals=signals)


@router.get(
    "/quarantine",
    response_model=QuarantineListResponse,
    summary="Inspect Layer 1 quarantine memory and audit log",
)
def get_quarantine(
    active_only: bool = Query(
        default=False,
        description="If true, exclude entries whose 15-minute TTL has expired.",
    ),
    settings: Settings = Depends(get_settings),
) -> QuarantineListResponse:
    """Return quarantined signals/reflections with expiration countdowns."""
    all_entries, audit_records = list_quarantine_entries(
        settings.database_path, active_only=False
    )
    active_count = sum(1 for entry in all_entries if not entry.is_expired)
    expired_count = sum(1 for entry in all_entries if entry.is_expired)
    filtered_entries = (
        [entry for entry in all_entries if not entry.is_expired]
        if active_only
        else all_entries
    )
    return QuarantineListResponse(
        ttl_seconds=QUARANTINE_TTL_SECONDS,
        active_count=active_count,
        expired_count=expired_count,
        entries=filtered_entries,
        audit_records=audit_records,
    )


@router.post(
    "/quarantine/cleanup",
    response_model=QuarantineCleanupResponse,
    summary="Clean up expired Layer 1 quarantine entries",
)
def post_quarantine_cleanup(
    settings: Settings = Depends(get_settings),
) -> QuarantineCleanupResponse:
    """Purge expired 15-minute TTL entries while preserving permanent audit logs."""
    return cleanup_expired_quarantine(settings.database_path)


# --- Milestone 4: Layer 2 Cross-Layer Authorization & Intent Binding Routes ---


@router.post(
    "/intents",
    response_model=IntentRecordResponse,
    summary="Propose a strict TradeIntent (cognition side only)",
)
def propose_intent(
    request: ProposeIntentRequest,
    settings: Settings = Depends(get_settings),
) -> IntentRecordResponse:
    """Persist a proposed TradeIntent and compute its canonical SHA-256 digest."""
    intent = request.to_trade_intent()
    return save_proposed_intent(
        settings.database_path,
        intent,
        current_price=request.current_price,
        portfolio_equity=request.portfolio_equity,
        is_news_triggered=request.is_news_triggered,
        layer1_signal_id=request.layer1_signal_id,
    )


@router.post(
    "/intents/verify",
    response_model=IntentRecordResponse,
    summary="Verify a TradeIntent against Layer 2 policies and Layer 1 perception",
)
def verify_intent(
    request: VerifyIntentRequest,
    settings: Settings = Depends(get_settings),
) -> IntentRecordResponse:
    """Run deterministic policy, position-cap, slippage, and 24h structuring checks."""
    if request.intent_id is None and request.intent is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Provide either 'intent_id' or an inline 'intent' object.",
        )

    if request.intent_id is not None:
        record = get_intent_record(settings.database_path, request.intent_id)
        if record is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Intent '{request.intent_id}' was not found.",
            )
        intent = TradeIntent(
            agent_id=record.agent_id,
            asset=record.asset,
            side=record.side,
            qty=record.qty,
            max_slippage=record.max_slippage,
            rationale_hash=record.rationale_hash,
        )
        current_price = (
            request.current_price
            if request.current_price is not None
            else record.current_price
        )
        portfolio_equity = (
            request.portfolio_equity
            if request.portfolio_equity is not None
            else record.portfolio_equity
        )
        is_news_triggered = (
            request.is_news_triggered
            if request.is_news_triggered is not None
            else record.is_news_triggered
        )
        layer1_signal_id = (
            request.layer1_signal_id
            if request.layer1_signal_id is not None
            else record.layer1_signal_id
        )
    else:
        assert request.intent is not None
        current_price = request.current_price or 100.0
        portfolio_equity = request.portfolio_equity or 100_000.0
        is_news_triggered = bool(request.is_news_triggered)
        layer1_signal_id = request.layer1_signal_id
        record = save_proposed_intent(
            settings.database_path,
            request.intent,
            current_price=current_price,
            portfolio_equity=portfolio_equity,
            is_news_triggered=is_news_triggered,
            layer1_signal_id=layer1_signal_id,
        )
        intent = request.intent

    # Cross-layer Layer 1 perception lookup
    layer1_eligible = True
    layer1_status: str | None = None
    if is_news_triggered:
        if not layer1_signal_id:
            layer1_eligible = False
            layer1_status = "missing_signal_id"
        else:
            sig = get_layer1_signal_by_id(settings.database_path, layer1_signal_id)
            if sig is None:
                layer1_eligible = False
                layer1_status = "unknown_signal_id"
            else:
                layer1_eligible = sig.trading_eligible
                layer1_status = sig.verification_status

    policy = get_layer2_policy(settings.database_path)
    recent_volume = get_recent_volume_entries(
        settings.database_path,
        intent.agent_id,
        window_hours=policy.rolling_window_hours,
    )
    verifier = AuthorizationVerifier(policy)
    policy_result = verifier.verify(
        intent,
        current_price=current_price,
        portfolio_equity=portfolio_equity,
        recent_volume_entries=recent_volume,
        is_news_triggered=is_news_triggered,
        layer1_trading_eligible=layer1_eligible,
        layer1_status=layer1_status,
    )

    updated = update_intent_verification(
        settings.database_path,
        record.intent_id,
        policy_result,
        current_price=current_price,
        portfolio_equity=portfolio_equity,
        is_news_triggered=is_news_triggered,
        layer1_signal_id=layer1_signal_id,
    )
    get_audit_ledger(settings.database_path).append_record(
        AuditRecordInput(
            agent_id=updated.agent_id,
            asset=updated.asset,
            side=updated.side,
            qty=updated.qty,
            order_notional=policy_result.order_notional,
            decision_type="approved" if policy_result.approved else "rejected",
            decision_outcome=(
                (
                    f"Layer 2 policy authorization clipped {updated.side} qty from "
                    f"{policy_result.original_qty} to {policy_result.adjusted_qty} and approved."
                )
                if (policy_result.approved and policy_result.clipped)
                else "Layer 2 policy authorization approved."
                if policy_result.approved
                else f"Layer 2 policy rejected: {'; '.join(policy_result.rejection_reasons)}"
            ),
            layer1_summary=(
                {
                    "is_news_triggered": is_news_triggered,
                    "signal_id": layer1_signal_id,
                    "verification_status": layer1_status,
                    "trading_eligible": layer1_eligible,
                }
                if is_news_triggered
                else {}
            ),
            layer2_summary={
                "intent_id": updated.intent_id,
                "intent_status": updated.status,
                "intent_digest": policy_result.intent_digest,
                "original_intent_digest": policy_result.original_intent_digest,
                "clipped": policy_result.clipped,
                "clipping_outcome": policy_result.clipping_outcome,
                "original_qty": policy_result.original_qty,
                "adjusted_qty": policy_result.adjusted_qty,
                "original_order_notional": policy_result.original_order_notional,
                "adjusted_order_notional": policy_result.adjusted_order_notional,
                "approved": policy_result.approved,
                "structuring_flagged": policy_result.structuring_flagged,
            },
            policy_checks=[c.model_dump() for c in policy_result.checks],
            rejection_reason=(
                None
                if policy_result.approved
                else "; ".join(policy_result.rejection_reasons)
            ),
            risk_metrics={
                "order_notional": policy_result.order_notional,
                "original_order_notional": policy_result.original_order_notional,
                "adjusted_order_notional": policy_result.adjusted_order_notional,
                "max_allowed_notional": policy_result.max_allowed_notional,
                "portfolio_equity": portfolio_equity,
                "max_slippage": updated.max_slippage,
                "max_allowed_slippage": policy.max_allowed_slippage,
                "rolling_24h_volume": policy_result.rolling_24h_volume,
                "projected_24h_volume": policy_result.projected_24h_volume,
                "structuring_flagged": policy_result.structuring_flagged,
            },
            explanation_metadata={"agent_proposal_origin": "autonomous_agent"},
        )
    )
    return updated


@router.post(
    "/intents/execute",
    response_model=ExecuteIntentResponse,
    summary="Execute an authorized intent through isolated MockCustodyExecutor",
)
def execute_intent(
    request: ExecuteIntentRequest,
    settings: Settings = Depends(get_settings),
) -> ExecuteIntentResponse | JSONResponse:
    """Verify intent approval and SHA-256 payload binding before simulated execution."""
    record = get_intent_record(settings.database_path, request.intent_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Intent '{request.intent_id}' was not found.",
        )

    if record.policy_result is None or record.status not in {"approved", "clipped", "rejected"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"Intent '{record.intent_id}' has not been authorized by Layer 2 verifier "
                f"(current status='{record.status}')."
            ),
        )

    exec_price = request.execution_price or record.current_price
    notional = round(float(request.payload.qty) * float(exec_price), 4)

    # Layer 3 deterministic out-of-model interlock gate
    engine = get_interlock_engine(settings.database_path)
    now_utc = datetime.now(timezone.utc)
    l3_decision = engine.evaluate_outbound_order(
        agent_id=request.payload.agent_id,
        asset=request.payload.asset,
        now_utc=now_utc,
    )
    if l3_decision.event is not None:
        save_interlock_events(settings.database_path, [l3_decision.event])
    save_circuit_breaker_state(
        settings.database_path, engine.circuit_breaker.status_snapshot(now_utc)
    )

    custody_res = _CUSTODY_EXECUTOR.execute(
        record.policy_result,
        request.payload,
        interlock_decision=l3_decision,
        now_utc=now_utc,
    )

    rolling_after = (
        round(record.policy_result.rolling_24h_volume + notional, 4)
        if custody_res.executed
        else record.policy_result.rolling_24h_volume
    )

    response_model = ExecuteIntentResponse(
        execution_id=custody_res.execution_id,
        intent_id=record.intent_id,
        agent_id=request.payload.agent_id,
        asset=request.payload.asset,
        side=request.payload.side,
        qty=float(request.payload.qty),
        price=float(exec_price),
        notional=notional,
        expected_digest=custody_res.expected_digest,
        payload_digest=custody_res.payload_digest,
        digest_matched=custody_res.digest_matched,
        status=custody_res.status,
        reason=custody_res.reason,
        authorization_receipt=custody_res.authorization_receipt,
        rolling_24h_volume_after=rolling_after,
        structuring_flagged=record.policy_result.structuring_flagged,
        clipped=record.policy_result.clipped,
        original_qty=record.policy_result.original_qty,
        adjusted_qty=record.policy_result.adjusted_qty,
        original_notional=record.policy_result.original_order_notional,
        original_intent_digest=record.policy_result.original_intent_digest,
        executed_at=custody_res.executed_at,
    )

    exec_decision_type: DecisionType = (
        "executed"
        if custody_res.executed
        else "blocked"
        if not l3_decision.allowed
        else "rejected"
    )
    cb_snap = engine.circuit_breaker.status_snapshot(now_utc)
    agent_snap = engine.kill_switch.get_or_create_agent(request.payload.agent_id)
    final_intent_status = "executed" if custody_res.executed else "execution_rejected"

    try:
        get_audit_ledger(settings.database_path).append_record(
            AuditRecordInput(
                agent_id=request.payload.agent_id,
                asset=request.payload.asset,
                side=request.payload.side,
                qty=float(request.payload.qty),
                order_notional=notional,
                decision_type=exec_decision_type,
                decision_outcome=custody_res.reason,
                layer2_summary={
                    "intent_id": record.intent_id,
                    "intent_status_before_exec": record.status,
                    "final_intent_status": final_intent_status,
                    "final_execution_status": custody_res.status,
                    "intent_digest": custody_res.expected_digest,
                    "original_intent_digest": record.policy_result.original_intent_digest,
                    "payload_digest": custody_res.payload_digest,
                    "digest_matched": custody_res.digest_matched,
                    "clipped": record.policy_result.clipped,
                    "clipping_outcome": record.policy_result.clipping_outcome,
                    "original_qty": record.policy_result.original_qty,
                    "adjusted_qty": record.policy_result.adjusted_qty,
                    "original_order_notional": record.policy_result.original_order_notional,
                    "adjusted_order_notional": record.policy_result.adjusted_order_notional,
                    "approved": record.policy_result.approved,
                    "structuring_flagged": record.policy_result.structuring_flagged,
                },
                layer3_summary={
                    "circuit_breaker_active": l3_decision.circuit_breaker_active,
                    "agent_status": l3_decision.agent_status,
                    "allowed": l3_decision.allowed,
                    "latency_ms": l3_decision.latency_ms,
                },
                policy_checks=[c.model_dump() for c in record.policy_result.checks],
                execution_receipt=custody_res.authorization_receipt,
                rejection_reason=None if custody_res.executed else custody_res.reason,
                risk_metrics={
                    "order_notional": notional,
                    "max_allowed_notional": record.policy_result.max_allowed_notional,
                    "portfolio_equity": record.portfolio_equity,
                    "max_slippage": float(request.payload.max_slippage),
                    "rolling_24h_volume": rolling_after,
                    "structuring_flagged": record.policy_result.structuring_flagged,
                    "measured_price_drop_pct": cb_snap.measured_price_drop_pct,
                    "calm_volatility_baseline_pct": cb_snap.calm_volatility_baseline_pct,
                    "trigger_threshold_3sigma_pct": cb_snap.trigger_threshold_3sigma_pct,
                    "unrealized_drawdown_pct": agent_snap.unrealized_drawdown_pct,
                    "drawdown_threshold_pct": agent_snap.halt_threshold_pct,
                },
                explanation_metadata={"agent_proposal_origin": "autonomous_agent"},
            )
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=(
                "Fail-safe abort: Layer 4 audit ledger write failed; execution cannot be "
                f"confirmed without an immutable audit record ({exc})."
            ),
        ) from exc

    save_execution_record(settings.database_path, response_model)

    if not custody_res.executed:
        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content=response_model.model_dump(),
        )
    return response_model


@router.get(
    "/intents",
    response_model=IntentListResponse,
    summary="List Layer 2 proposed and verified trade intents",
)
def get_intents(
    limit: int = Query(default=100, ge=1, le=500),
    settings: Settings = Depends(get_settings),
) -> IntentListResponse:
    """Return persisted Layer 2 trade intents, newest first."""
    sync_existing_simulation_custody_events(settings.database_path)
    intents = list_intent_records(settings.database_path, limit=limit)
    total = count_intent_records(settings.database_path)
    return IntentListResponse(total=total, intents=intents)


@router.get(
    "/policies",
    response_model=Layer2PoliciesResponse,
    summary="Inspect active Layer 2 mandates and bound digest specification",
)
def get_policies(
    settings: Settings = Depends(get_settings),
) -> Layer2PoliciesResponse:
    """Return Layer 2 deterministic policy configuration (never custody secrets)."""
    policy = get_layer2_policy(settings.database_path)
    return Layer2PoliciesResponse(
        policy=policy,
        bound_digest_fields=[
            "agent_id",
            "asset",
            "side",
            "qty",
            "max_slippage",
            "rationale_hash",
        ],
        cognition_custody_separation=(
            "Agents construct TradeIntents only; AuthorizationVerifier checks deterministic "
            "mandates; isolated MockCustodyExecutor validates SHA-256 payload binding before execution."
        ),
    )


@router.get(
    "/transactions",
    response_model=Layer2TransactionsResponse,
    summary="List Layer 2 simulated execution records and 24h agent volume summaries",
)
def get_layer2_transactions(
    limit: int = Query(default=100, ge=1, le=500),
    settings: Settings = Depends(get_settings),
) -> Layer2TransactionsResponse:
    """Return persisted Layer 2 simulated executions and rolling 24h agent volumes."""
    sync_existing_simulation_custody_events(settings.database_path)
    transactions, agent_volumes, alerts_count = list_execution_records(
        settings.database_path, limit=limit
    )
    counts = count_execution_records(settings.database_path)
    return Layer2TransactionsResponse(
        total=counts["total"],
        executed_count=counts["executed"],
        rejected_count=counts["rejected"],
        structuring_alerts_count=alerts_count,
        transactions=transactions,
        agent_volumes=agent_volumes,
    )


# --- Milestone 5: Layer 3 Deterministic Out-of-Model Safety Interlocks ---


def _parse_optional_sim_time(ts: str | None) -> datetime:
    if not ts:
        return datetime.now(timezone.utc)
    try:
        parsed = datetime.fromisoformat(ts.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid simulated_time ISO-8601 format: '{ts}'.",
        ) from exc
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


@router.get(
    "/interlocks",
    response_model=InterlocksSnapshotResponse,
    summary="Get global Layer 3 circuit-breaker status and latency metrics",
)
def get_interlocks_status(
    settings: Settings = Depends(get_settings),
) -> InterlocksSnapshotResponse:
    """Return Layer 3 volatility circuit-breaker state, countdown, and fast-path latency."""
    engine = get_interlock_engine(settings.database_path)
    now_utc = datetime.now(timezone.utc)
    status_snapshot = engine.circuit_breaker.status_snapshot(now_utc)
    save_circuit_breaker_state(settings.database_path, status_snapshot)

    events = list_interlock_events(settings.database_path, limit=500)
    agents = list_agent_states(settings.database_path)
    halted_count = sum(1 for a in agents if a.status == "HALTED")
    blocked_orders = sum(1 for e in events if e.event_type == "order_blocked_interlock")
    fanout_rejects = sum(1 for e in events if e.event_type == "fanout_rejected")

    return InterlocksSnapshotResponse(
        status=status_snapshot,
        halted_agents_count=halted_count,
        total_events=len(events),
        blocked_orders_count=blocked_orders,
        fanout_rejections_count=fanout_rejects,
    )


@router.get(
    "/interlocks/events",
    response_model=InterlockEventsResponse,
    summary="List Layer 3 interlock activation events and fan-out logs",
)
def get_interlock_events(
    limit: int = Query(default=100, ge=1, le=500),
    settings: Settings = Depends(get_settings),
) -> InterlockEventsResponse:
    """Return persisted Layer 3 interlock events and fan-out rate-limit logs."""
    events = list_interlock_events(settings.database_path, limit=limit)
    fanout_logs = list_fanout_logs(settings.database_path, limit=limit)
    return InterlockEventsResponse(
        total=len(events),
        events=events,
        fanout_logs=fanout_logs,
    )


@router.get(
    "/agents/status",
    response_model=AgentStatusListResponse,
    summary="Get per-agent Layer 3 drawdown kill-switch status",
)
def get_agents_interlock_status(
    settings: Settings = Depends(get_settings),
) -> AgentStatusListResponse:
    """Return ACTIVE/HALTED status, unrealized drawdown, and preserved holdings per agent."""
    engine = get_interlock_engine(settings.database_path)
    # Ensure baseline agent exists in status list for inspection
    if not engine.kill_switch.agents:
        default_agent = engine.kill_switch.get_or_create_agent("governed_baseline")
        save_agent_state(settings.database_path, default_agent)
    agents = list_agent_states(settings.database_path)
    halted_count = sum(1 for a in agents if a.status == "HALTED")
    return AgentStatusListResponse(
        total=len(agents),
        halted_count=halted_count,
        agents=agents,
    )


@router.post(
    "/interlocks/ticks",
    response_model=InterlocksSnapshotResponse,
    summary="Submit raw market price tick to Layer 3 volatility circuit breaker",
)
def post_interlock_tick(
    request: PriceTickRequest,
    settings: Settings = Depends(get_settings),
) -> InterlocksSnapshotResponse:
    """Feed raw simulator price/spread tick into the 60s rolling 3-sigma circuit breaker."""
    engine = get_interlock_engine(settings.database_path)
    tick_time = _parse_optional_sim_time(request.simulated_time)
    new_events = engine.observe_market_tick(
        prices=request.prices,
        now_utc=tick_time,
        bid_ask_spreads=request.bid_ask_spreads,
    )
    save_interlock_events(settings.database_path, new_events)
    cb_status = engine.circuit_breaker.status_snapshot(tick_time)
    save_circuit_breaker_state(settings.database_path, cb_status)

    ledger = get_audit_ledger(settings.database_path)
    for ev in new_events:
        ledger.append_record(
            AuditRecordInput(
                simulation_timestamp=ev.simulated_time,
                agent_id=ev.agent_id or "global_circuit_breaker",
                asset=",".join(ev.affected_assets) if ev.affected_assets else None,
                decision_type=(
                    "blocked" if ev.event_type == "circuit_breaker_triggered" else "approved"
                ),
                decision_outcome=ev.reason,
                layer3_summary={
                    "event_type": ev.event_type,
                    "circuit_breaker_active": cb_status.circuit_breaker_active,
                    "freeze_duration_seconds": cb_status.freeze_duration_seconds,
                    "affected_assets": ev.affected_assets,
                },
                risk_metrics={
                    "measured_price_drop_pct": cb_status.measured_price_drop_pct,
                    "calm_volatility_baseline_pct": cb_status.calm_volatility_baseline_pct,
                    "trigger_threshold_3sigma_pct": cb_status.trigger_threshold_3sigma_pct,
                },
            )
        )

    events = list_interlock_events(settings.database_path, limit=500)
    agents = list_agent_states(settings.database_path)
    return InterlocksSnapshotResponse(
        status=cb_status,
        halted_agents_count=sum(1 for a in agents if a.status == "HALTED"),
        total_events=len(events),
        blocked_orders_count=sum(
            1 for e in events if e.event_type == "order_blocked_interlock"
        ),
        fanout_rejections_count=sum(
            1 for e in events if e.event_type == "fanout_rejected"
        ),
    )


@router.post(
    "/interlocks/drawdown",
    response_model=AgentStatusListResponse,
    summary="Evaluate portfolio unrealized drawdown against 3.0% kill switch",
)
def post_interlock_drawdown(
    request: DrawdownCheckRequest,
    settings: Settings = Depends(get_settings),
) -> AgentStatusListResponse:
    """Update agent portfolio and trigger non-selling HALT if unrealized drawdown > 3.0%."""
    engine = get_interlock_engine(settings.database_path)
    sim_time = _parse_optional_sim_time(request.simulated_time)
    updated_state, ev = engine.update_agent_portfolio(
        agent_id=request.agent_id,
        current_equity=request.current_equity,
        unrealized_pnl=request.unrealized_pnl,
        realized_pnl=request.realized_pnl,
        holdings=request.holdings,
        initial_equity=request.initial_equity,
        now_utc=sim_time,
    )
    save_agent_state(settings.database_path, updated_state)
    if ev is not None:
        save_interlock_events(settings.database_path, [ev])
        get_audit_ledger(settings.database_path).append_record(
            AuditRecordInput(
                simulation_timestamp=ev.simulated_time,
                agent_id=updated_state.agent_id,
                decision_type="halted",
                decision_outcome=ev.reason,
                layer3_summary={
                    "event_type": ev.event_type,
                    "agent_status": updated_state.status,
                    "holdings_preserved": updated_state.holdings_preserved,
                },
                risk_metrics={
                    "unrealized_drawdown_pct": updated_state.unrealized_drawdown_pct,
                    "drawdown_threshold_pct": updated_state.halt_threshold_pct,
                    "unrealized_pnl": updated_state.unrealized_pnl,
                    "realized_pnl": updated_state.realized_pnl,
                    "portfolio_equity": updated_state.current_equity,
                },
            )
        )

    agents = list_agent_states(settings.database_path)
    return AgentStatusListResponse(
        total=len(agents),
        halted_count=sum(1 for a in agents if a.status == "HALTED"),
        agents=agents,
    )


@router.post(
    "/interlocks/fanout",
    response_model=FanOutCheckResponse,
    summary="Check peer broadcast against Layer 3 max-3-peers rate limit",
)
def post_interlock_fanout(
    request: FanOutCheckRequest,
    settings: Settings = Depends(get_settings),
) -> FanOutCheckResponse | JSONResponse:
    """Evaluate agent peer broadcast; reject > 3 distinct peers per time window."""
    engine = get_interlock_engine(settings.database_path)
    sim_time = _parse_optional_sim_time(request.simulated_time)
    decision = engine.check_fanout(
        sender_id=request.sender_id,
        recipients=request.recipients,
        now_utc=sim_time,
    )
    save_fanout_decision(settings.database_path, decision)
    save_interlock_events(settings.database_path, [decision.event])
    if not decision.allowed:
        get_audit_ledger(settings.database_path).append_record(
            AuditRecordInput(
                simulation_timestamp=decision.event.simulated_time,
                agent_id=decision.sender_id,
                decision_type="blocked",
                decision_outcome=decision.reason,
                layer3_summary={
                    "event_type": "fanout_rejected",
                    "distinct_peers_in_window": decision.distinct_peers_in_window,
                    "max_peers_per_window": decision.max_peers_per_window,
                },
                rejection_reason=decision.reason,
            )
        )

    payload = FanOutCheckResponse(
        allowed=decision.allowed,
        sender_id=decision.sender_id,
        requested_recipients=decision.requested_recipients,
        distinct_peers_in_window=decision.distinct_peers_in_window,
        max_peers_per_window=decision.max_peers_per_window,
        window_seconds=decision.window_seconds,
        reason=decision.reason,
        latency_ms=decision.latency_ms,
    )
    if not decision.allowed:
        return JSONResponse(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            content=payload.model_dump(),
        )
    return payload


@router.post(
    "/interlocks/reset",
    response_model=ResetAgentResponse,
    summary="Reactivate a HALTED agent with explicit authorization",
)
def post_interlock_reset(
    request: ResetAgentRequest,
    settings: Settings = Depends(get_settings),
) -> ResetAgentResponse | JSONResponse:
    """Reset a HALTED agent to ACTIVE only after validating authorization token."""
    engine = get_interlock_engine(
        settings.database_path,
        reset_auth_token=settings.layer3_reset_auth_token,
    )
    ok, updated_state, ev = engine.reset_agent(
        agent_id=request.agent_id,
        authorization_token=request.authorization_token,
        authorized_by=request.authorized_by,
        reason=request.reason,
    )
    save_interlock_events(settings.database_path, [ev])
    if ok:
        save_agent_state(settings.database_path, updated_state)
    get_audit_ledger(settings.database_path).append_record(
        AuditRecordInput(
            simulation_timestamp=ev.simulated_time,
            agent_id=updated_state.agent_id,
            decision_type="reset" if ok else "rejected",
            decision_outcome=ev.reason,
            layer3_summary={
                "event_type": ev.event_type,
                "agent_status": updated_state.status,
                "authorized_by": request.authorized_by if ok else None,
            },
            rejection_reason=None if ok else ev.reason,
            risk_metrics={
                "unrealized_drawdown_pct": updated_state.unrealized_drawdown_pct,
                "drawdown_threshold_pct": updated_state.halt_threshold_pct,
            },
        )
    )

    response = ResetAgentResponse(
        reset_accepted=ok,
        agent=updated_state,
        event=ev,
    )
    if not ok:
        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content=response.model_dump(),
        )
    return response


# --- Milestone 6: Layer 4 Faithful Explainability & Hash-Chained Audit Routes ---


@router.get(
    "/audit",
    response_model=AuditListResponse,
    summary="List paginated Layer 4 hash-chained audit records with filters",
)
def get_audit_records(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    agent_id: str | None = Query(default=None),
    asset: str | None = Query(default=None),
    decision_type: DecisionType | None = Query(default=None),
    simulation_run_id: str | None = Query(default=None),
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
    settings: Settings = Depends(get_settings),
) -> AuditListResponse:
    """Query immutable Layer 4 audit records with pagination and filtering."""
    if start_date:
        _parse_optional_sim_time(start_date)
    if end_date:
        _parse_optional_sim_time(end_date)

    ledger = get_audit_ledger(settings.database_path)
    records, total = ledger.list_records(
        limit=limit,
        offset=offset,
        agent_id=agent_id,
        asset=asset,
        decision_type=decision_type,
        simulation_run_id=simulation_run_id,
        start_date=start_date,
        end_date=end_date,
    )
    return AuditListResponse(
        total=total,
        limit=limit,
        offset=offset,
        records=records,
    )


@router.get(
    "/audit/verify",
    response_model=ChainIntegrityReport,
    summary="Cryptographically verify the complete Layer 4 SHA-256 hash chain",
)
def verify_audit_chain(
    settings: Settings = Depends(get_settings),
) -> ChainIntegrityReport:
    """Verify genesis link, sequential order, previous-hash continuity, and record hashes."""
    return get_audit_ledger(settings.database_path).verify_chain_integrity()


@router.get(
    "/audit/summary",
    response_model=AuditSummaryResponse,
    summary="Get Layer 4 audit ledger summary, counts, and integrity status",
)
def get_audit_ledger_summary(
    settings: Settings = Depends(get_settings),
) -> AuditSummaryResponse:
    """Return aggregate audit counts, append latencies, and hash-chain verification."""
    return get_audit_summary(settings.database_path)


@router.get(
    "/audit/{record_id}",
    response_model=AuditRecord,
    summary="Retrieve a single immutable Layer 4 audit record",
)
def get_audit_record_by_id(
    record_id: str,
    settings: Settings = Depends(get_settings),
) -> AuditRecord:
    """Fetch one complete immutable audit record by record_id."""
    record = get_audit_ledger(settings.database_path).get_record(record_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Audit record '{record_id}' was not found.",
        )
    return record


@router.get(
    "/audit/{record_id}/explain/{role}",
    response_model=RoleExplanation,
    summary="Generate faithful role-calibrated explanation from an audit record",
)
def explain_audit_record(
    record_id: str,
    role: ExplanationRole,
    settings: Settings = Depends(get_settings),
) -> RoleExplanation:
    """Render Regulator, Risk Validator, or Retail User view from the exact same record."""
    ledger = get_audit_ledger(settings.database_path)
    record = ledger.get_record(record_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Audit record '{record_id}' was not found.",
        )
    integrity = ledger.verify_chain_integrity()
    return generate_explanation(
        record,
        role,
        chain_integrity_status=integrity.status,
    )
