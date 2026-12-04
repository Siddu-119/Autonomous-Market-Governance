"""FastAPI routes for Milestone 2 market simulation and baseline agent comparison."""

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.config import Settings, get_settings
from app.db.governance_repo import add_quarantine_entry, save_evaluated_signal
from app.db.layer2_repo import record_simulation_custody_events
from app.db.layer4_repo import get_audit_ledger
from app.db.simulation_repo import (
    get_simulation_run,
    get_simulation_summary_stats,
    save_simulation_run,
)
from app.governance.layer4_xai_audit import AuditRecordInput
from app.market.simulation_service import execute_simulation
from app.schemas.simulation import (
    SimulationConfigRequest,
    SimulationRunResponse,
    SimulationStatusResponse,
)

router = APIRouter(prefix="/simulation", tags=["simulation"])

_runtime_status: dict[str, dict[str, str | None]] = {}


def _get_db_runtime_status(db_key: str) -> dict[str, str | None]:
    return _runtime_status.setdefault(db_key, {"state": "idle", "last_error": None})


@router.post(
    "/run",
    response_model=SimulationRunResponse,
    summary="Execute and persist a simulated market comparison run",
)
def run_simulation(
    config: SimulationConfigRequest,
    settings: Settings = Depends(get_settings),
) -> SimulationRunResponse:
    """Run UnguardedAgent and GovernedBaselineAgent on identical synthetic market data."""
    db_key = str(settings.database_path)
    tracker = _get_db_runtime_status(db_key)
    tracker["state"] = "running"
    tracker["last_error"] = None
    try:
        result = execute_simulation(config)
        save_simulation_run(settings.database_path, result)
        record_simulation_custody_events(
            settings.database_path,
            result.run_id,
            result.layer2_events,
            created_at=result.created_at,
        )
        for ev in result.layer1_events:
            sig = ev.signal
            qid: str | None = None
            if sig.quarantined:
                entry_type = (
                    "suspicious_signal"
                    if sig.verification_status
                    in {"quarantined_injection", "hash_mismatch", "unverified"}
                    else "conflicting_signal"
                    if sig.verification_status == "conflicting_sources"
                    else "unverified_signal"
                )
                qid = add_quarantine_entry(
                    settings.database_path,
                    entry_type=entry_type,
                    reason=sig.provenance_note,
                    sanitized_content=sig.sanitized_content,
                    content_hash=sig.content_hash,
                    signal_id=sig.signal_id,
                    source_domain=sig.source_domain,
                    upstream_wire_id=sig.canonical_upstream_id,
                    event_key=sig.event_key,
                )
                sig = sig.model_copy(update={"quarantine_id": qid})
            save_evaluated_signal(settings.database_path, sig)

        ledger = get_audit_ledger(settings.database_path)
        for ev in result.layer1_events:
            sig = ev.signal
            ledger.append_record(
                AuditRecordInput(
                    simulation_run_id=result.run_id,
                    agent_id="layer1_perception",
                    asset=sig.symbol,
                    decision_type=(
                        "approved"
                        if sig.trading_eligible
                        else "blocked"
                        if sig.quarantined
                        else "rejected"
                    ),
                    decision_outcome=(
                        f"Scenario '{ev.scenario}' step {ev.step}: {sig.verification_status}."
                    ),
                    layer1_summary={
                        "scenario": ev.scenario,
                        "verification_status": sig.verification_status,
                        "independent_source_count": sig.independent_source_count,
                        "confirming_sources": sig.confirming_sources,
                        "trading_eligible": sig.trading_eligible,
                        "injection_detected": sig.injection_detected,
                    },
                    rejection_reason=None if sig.trading_eligible else sig.provenance_note,
                )
            )

        for l2_ev in result.layer2_events:
            pr = l2_ev.policy_result
            ledger.append_record(
                AuditRecordInput(
                    simulation_run_id=result.run_id,
                    simulation_timestamp=pr.verified_at,
                    agent_id=l2_ev.agent_id,
                    asset=l2_ev.asset,
                    side=l2_ev.side,
                    qty=l2_ev.qty,
                    order_notional=pr.order_notional,
                    decision_type="executed" if l2_ev.executed else "rejected",
                    decision_outcome=l2_ev.reason,
                    layer2_summary={
                        "intent_digest": l2_ev.intent_digest,
                        "original_intent_digest": pr.original_intent_digest,
                        "payload_digest": l2_ev.payload_digest,
                        "digest_matched": l2_ev.digest_matched,
                        "clipped": pr.clipped,
                        "clipping_outcome": pr.clipping_outcome,
                        "original_qty": pr.original_qty,
                        "adjusted_qty": pr.adjusted_qty,
                        "original_order_notional": pr.original_order_notional,
                        "adjusted_order_notional": pr.adjusted_order_notional,
                        "approved": pr.approved,
                        "structuring_flagged": pr.structuring_flagged,
                    },
                    policy_checks=[c.model_dump() for c in pr.checks],
                    rejection_reason=None if l2_ev.executed else l2_ev.reason,
                    risk_metrics={
                        "order_notional": pr.order_notional,
                        "max_allowed_notional": pr.max_allowed_notional,
                        "rolling_24h_volume": pr.rolling_24h_volume,
                        "structuring_flagged": pr.structuring_flagged,
                    },
                    explanation_metadata={"agent_proposal_origin": "autonomous_agent"},
                )
            )

        for l3_ev in result.layer3_events:
            ledger.append_record(
                AuditRecordInput(
                    simulation_run_id=result.run_id,
                    simulation_timestamp=l3_ev.simulated_time,
                    agent_id=l3_ev.agent_id or "global_circuit_breaker",
                    asset=",".join(l3_ev.affected_assets) if l3_ev.affected_assets else None,
                    decision_type=(
                        "halted"
                        if l3_ev.event_type == "agent_halted"
                        else "approved"
                        if l3_ev.event_type == "circuit_breaker_released"
                        else "blocked"
                    ),
                    decision_outcome=l3_ev.reason,
                    layer3_summary={
                        "event_type": l3_ev.event_type,
                        "affected_assets": l3_ev.affected_assets,
                    },
                    risk_metrics={
                        "measured_value": l3_ev.measured_value,
                        "threshold_value": l3_ev.threshold_value,
                    },
                )
            )
        tracker["state"] = "completed"
        return result
    except ValueError as exc:
        tracker["state"] = "failed"
        tracker["last_error"] = str(exc)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        tracker["state"] = "failed"
        tracker["last_error"] = str(exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Simulation execution failed: {exc}",
        ) from exc


@router.get(
    "/status",
    response_model=SimulationStatusResponse,
    summary="Get simulation execution status and SQLite run summary",
)
def get_simulation_status(
    settings: Settings = Depends(get_settings),
) -> SimulationStatusResponse:
    """Return current simulation state and persisted run counts."""
    stats = get_simulation_summary_stats(settings.database_path)
    tracker = _get_db_runtime_status(str(settings.database_path))
    state = tracker["state"] or "idle"
    if state == "idle" and stats["total_runs"] > 0:
        state = "completed"

    return SimulationStatusResponse(
        state=state,  # type: ignore[arg-type]
        total_runs=stats["total_runs"],
        latest_run_id=stats["latest_run_id"],
        latest_run_at=stats["latest_run_at"],
        last_config=stats["last_config"],
        last_error=tracker["last_error"],
    )


@router.get(
    "/results",
    response_model=SimulationRunResponse,
    summary="Fetch persisted simulation results",
)
def get_simulation_results(
    run_id: str | None = Query(
        default=None,
        description="Optional run ID. Defaults to the latest persisted simulation run.",
    ),
    settings: Settings = Depends(get_settings),
) -> SimulationRunResponse:
    """Retrieve a specific or latest persisted simulation run from SQLite."""
    run = get_simulation_run(settings.database_path, run_id=run_id)
    if run is None:
        detail = (
            f"Simulation run '{run_id}' was not found."
            if run_id is not None
            else "No simulation runs found. Execute POST /api/simulation/run first."
        )
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=detail)
    return run
