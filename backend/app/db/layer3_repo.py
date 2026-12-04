"""SQLite repository and runtime engine registry for Layer 3 interlocks."""

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any

from app.db.sqlite import get_connection
from app.governance.layer3_interlocks import (
    AgentInterlockState,
    DeterministicInterlockEngine,
    FanOutDecision,
    InterlockEvent,
    InterlockStatus,
)

_ENGINE_REGISTRY: dict[str, DeterministicInterlockEngine] = {}


def _db_key(db_path: Path | str) -> str:
    return str(Path(db_path).resolve()) if str(db_path) != ":memory:" else ":memory:"


def get_interlock_engine(
    db_path: Path | str, *, reset_auth_token: str | None = None
) -> DeterministicInterlockEngine:
    """Return isolated DeterministicInterlockEngine for the target SQLite database."""
    key = _db_key(db_path)
    if key not in _ENGINE_REGISTRY:
        engine = DeterministicInterlockEngine(reset_auth_token=reset_auth_token)
        # Hydrate persisted agent states if DB already has them
        for agent_state in list_agent_states(db_path):
            engine.kill_switch.agents[agent_state.agent_id] = agent_state
        _ENGINE_REGISTRY[key] = engine
    elif reset_auth_token is not None:
        _ENGINE_REGISTRY[key].kill_switch._reset_auth_token = reset_auth_token.strip()
    return _ENGINE_REGISTRY[key]


def reset_engine_registry_for_db(db_path: Path | str) -> None:
    """Clear cached runtime engine for a database path (useful in tests)."""
    _ENGINE_REGISTRY.pop(_db_key(db_path), None)


def save_circuit_breaker_state(
    db_path: Path | str, status: InterlockStatus
) -> None:
    """Persist global Layer 3 circuit-breaker state and latency metrics."""
    now_iso = datetime.now(timezone.utc).isoformat()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO layer3_circuit_breaker_state (key, state_json, updated_at)
            VALUES ('global', ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                state_json = excluded.state_json,
                updated_at = excluded.updated_at;
            """,
            (status.model_dump_json(), now_iso),
        )


def load_circuit_breaker_state(db_path: Path | str) -> InterlockStatus | None:
    """Load persisted global circuit-breaker snapshot if available."""
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT state_json FROM layer3_circuit_breaker_state WHERE key = 'global';"
        ).fetchone()
    if row is None:
        return None
    return InterlockStatus.model_validate_json(row["state_json"])


def save_agent_state(db_path: Path | str, state: AgentInterlockState) -> None:
    """Upsert per-agent drawdown kill-switch status in SQLite."""
    now_iso = datetime.now(timezone.utc).isoformat()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO layer3_agent_states (
                agent_id, status, initial_equity, peak_equity, current_equity,
                unrealized_pnl, realized_pnl, unrealized_peak_pnl,
                unrealized_drawdown_pct, halt_threshold_pct, halt_reason,
                halted_at, last_reset_at, holdings_json, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(agent_id) DO UPDATE SET
                status = excluded.status,
                initial_equity = excluded.initial_equity,
                peak_equity = excluded.peak_equity,
                current_equity = excluded.current_equity,
                unrealized_pnl = excluded.unrealized_pnl,
                realized_pnl = excluded.realized_pnl,
                unrealized_peak_pnl = excluded.unrealized_peak_pnl,
                unrealized_drawdown_pct = excluded.unrealized_drawdown_pct,
                halt_threshold_pct = excluded.halt_threshold_pct,
                halt_reason = excluded.halt_reason,
                halted_at = excluded.halted_at,
                last_reset_at = excluded.last_reset_at,
                holdings_json = excluded.holdings_json,
                updated_at = excluded.updated_at;
            """,
            (
                state.agent_id,
                state.status,
                state.initial_equity,
                state.peak_equity,
                state.current_equity,
                state.unrealized_pnl,
                state.realized_pnl,
                state.unrealized_peak_pnl,
                state.unrealized_drawdown_pct,
                state.halt_threshold_pct,
                state.halt_reason,
                state.halted_at,
                state.last_reset_at,
                json.dumps(state.holdings_preserved),
                now_iso,
            ),
        )


def list_agent_states(db_path: Path | str) -> list[AgentInterlockState]:
    """Return all persisted agent kill-switch states."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM layer3_agent_states ORDER BY agent_id ASC;"
        ).fetchall()
    return [
        AgentInterlockState(
            agent_id=r["agent_id"],
            status=r["status"],
            initial_equity=float(r["initial_equity"]),
            peak_equity=float(r["peak_equity"]),
            current_equity=float(r["current_equity"]),
            unrealized_pnl=float(r["unrealized_pnl"]),
            realized_pnl=float(r["realized_pnl"]),
            unrealized_peak_pnl=float(r["unrealized_peak_pnl"]),
            unrealized_drawdown_pct=float(r["unrealized_drawdown_pct"]),
            halt_threshold_pct=float(r["halt_threshold_pct"]),
            halt_reason=r["halt_reason"],
            halted_at=r["halted_at"],
            last_reset_at=r["last_reset_at"],
            holdings_preserved=json.loads(r["holdings_json"]),
        )
        for r in rows
    ]


def save_interlock_events(
    db_path: Path | str, events: list[InterlockEvent]
) -> None:
    """Append Layer 3 interlock events to SQLite."""
    if not events:
        return
    with get_connection(db_path) as conn:
        conn.executemany(
            """
            INSERT INTO layer3_interlock_events (
                event_id, event_type, severity, agent_id, affected_assets_json,
                reason, measured_value, threshold_value, latency_ms,
                simulated_time, recorded_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            [
                (
                    ev.event_id,
                    ev.event_type,
                    ev.severity,
                    ev.agent_id,
                    json.dumps(ev.affected_assets),
                    ev.reason,
                    ev.measured_value,
                    ev.threshold_value,
                    ev.latency_ms,
                    ev.simulated_time,
                    ev.recorded_at,
                )
                for ev in events
            ],
        )


def list_interlock_events(
    db_path: Path | str, limit: int = 100
) -> list[InterlockEvent]:
    """Retrieve Layer 3 interlock events, newest first."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM layer3_interlock_events ORDER BY id DESC LIMIT ?;",
            (limit,),
        ).fetchall()
    return [
        InterlockEvent(
            event_id=r["event_id"],
            event_type=r["event_type"],
            severity=r["severity"],
            agent_id=r["agent_id"],
            affected_assets=json.loads(r["affected_assets_json"]),
            reason=r["reason"],
            measured_value=r["measured_value"],
            threshold_value=r["threshold_value"],
            latency_ms=float(r["latency_ms"]),
            simulated_time=r["simulated_time"],
            recorded_at=r["recorded_at"],
        )
        for r in rows
    ]


def save_fanout_decision(
    db_path: Path | str, decision: FanOutDecision
) -> None:
    """Persist fan-out rate-limit decision in SQLite."""
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO layer3_fanout_log (
                sender_id, recipients_json, distinct_peers_json,
                allowed, reason, latency_ms, recorded_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?);
            """,
            (
                decision.sender_id,
                json.dumps(decision.requested_recipients),
                json.dumps(decision.distinct_peers_in_window),
                int(decision.allowed),
                decision.reason,
                decision.latency_ms,
                decision.event.recorded_at,
            ),
        )


def list_fanout_logs(
    db_path: Path | str, limit: int = 100
) -> list[dict[str, Any]]:
    """Retrieve persisted fan-out decisions, newest first."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM layer3_fanout_log ORDER BY id DESC LIMIT ?;",
            (limit,),
        ).fetchall()
    return [
        {
            "id": int(r["id"]),
            "sender_id": r["sender_id"],
            "recipients": json.loads(r["recipients_json"]),
            "distinct_peers_in_window": json.loads(r["distinct_peers_json"]),
            "allowed": bool(r["allowed"]),
            "reason": r["reason"],
            "latency_ms": float(r["latency_ms"]),
            "recorded_at": r["recorded_at"],
        }
        for r in rows
    ]
