"""SQLite repository for Layer 2 intents, policy checks, executions, and 24h volume."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.db.governance_repo import _row_to_signal
from app.db.sqlite import get_connection
from app.governance.layer2_auth import (
    Layer2PolicyConfig,
    PolicyCheckResult,
    TradeIntent,
    VolumeLedgerEntry,
    compute_intent_digest,
)
from app.schemas.governance import (
    AgentVolumeSummary,
    EvaluatedSignalResponse,
    ExecuteIntentResponse,
    IntentRecordResponse,
)


def _parse_iso(ts: str) -> datetime:
    parsed = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def get_layer2_policy(db_path: Path | str) -> Layer2PolicyConfig:
    """Return configured Layer 2 policy settings or defaults."""
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT config_json FROM layer2_policy_settings WHERE key = 'active_policy';"
        ).fetchone()
    if row is None:
        return Layer2PolicyConfig()
    return Layer2PolicyConfig.model_validate_json(row["config_json"])


def save_layer2_policy(db_path: Path | str, policy: Layer2PolicyConfig) -> None:
    """Persist custom Layer 2 policy settings."""
    now_iso = datetime.now(timezone.utc).isoformat()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO layer2_policy_settings (key, config_json, updated_at)
            VALUES ('active_policy', ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                config_json = excluded.config_json,
                updated_at = excluded.updated_at;
            """,
            (policy.model_dump_json(), now_iso),
        )


def save_proposed_intent(
    db_path: Path | str,
    intent: TradeIntent,
    *,
    current_price: float,
    portfolio_equity: float,
    is_news_triggered: bool = False,
    layer1_signal_id: str | None = None,
    intent_id: str | None = None,
    now_utc: datetime | None = None,
) -> IntentRecordResponse:
    """Persist a newly proposed TradeIntent in SQLite."""
    resolved_id = intent_id or f"int-{uuid4().hex[:12]}"
    digest = compute_intent_digest(intent)
    notional = round(float(intent.qty) * float(current_price), 4)
    created_at = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()

    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO layer2_intents (
                intent_id, agent_id, asset, side, qty, max_slippage,
                rationale_hash, intent_digest, current_price, portfolio_equity,
                order_notional, is_news_triggered, layer1_signal_id,
                status, policy_result_json, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'proposed', NULL, ?);
            """,
            (
                resolved_id,
                intent.agent_id,
                intent.asset,
                intent.side,
                float(intent.qty),
                float(intent.max_slippage),
                intent.rationale_hash,
                digest,
                float(current_price),
                float(portfolio_equity),
                notional,
                int(is_news_triggered),
                layer1_signal_id,
                created_at,
            ),
        )

    return IntentRecordResponse(
        intent_id=resolved_id,
        agent_id=intent.agent_id,
        asset=intent.asset,
        side=intent.side,
        qty=float(intent.qty),
        max_slippage=float(intent.max_slippage),
        rationale_hash=intent.rationale_hash,
        intent_digest=digest,
        current_price=float(current_price),
        portfolio_equity=float(portfolio_equity),
        order_notional=notional,
        is_news_triggered=is_news_triggered,
        layer1_signal_id=layer1_signal_id,
        status="proposed",
        policy_result=None,
        created_at=created_at,
    )


def _row_to_intent(row: Any) -> IntentRecordResponse:
    policy_json = row["policy_result_json"]
    return IntentRecordResponse(
        intent_id=row["intent_id"],
        agent_id=row["agent_id"],
        asset=row["asset"],
        side=row["side"],
        qty=float(row["qty"]),
        max_slippage=float(row["max_slippage"]),
        rationale_hash=row["rationale_hash"],
        intent_digest=row["intent_digest"],
        current_price=float(row["current_price"]),
        portfolio_equity=float(row["portfolio_equity"]),
        order_notional=float(row["order_notional"]),
        is_news_triggered=bool(row["is_news_triggered"]),
        layer1_signal_id=row["layer1_signal_id"],
        status=row["status"],
        policy_result=(
            PolicyCheckResult.model_validate_json(policy_json) if policy_json else None
        ),
        created_at=row["created_at"],
    )


def get_intent_record(db_path: Path | str, intent_id: str) -> IntentRecordResponse | None:
    """Fetch a persisted TradeIntent record by ID."""
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM layer2_intents WHERE intent_id = ?;",
            (intent_id,),
        ).fetchone()
    return _row_to_intent(row) if row is not None else None


def list_intent_records(
    db_path: Path | str, limit: int = 100
) -> list[IntentRecordResponse]:
    """List persisted Layer 2 intents, newest first."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM layer2_intents ORDER BY rowid DESC LIMIT ?;",
            (limit,),
        ).fetchall()
    return [_row_to_intent(r) for r in rows]


def count_intent_records(db_path: Path | str) -> int:
    """Return total persisted Layer 2 trade intent rows."""
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT COUNT(*) AS cnt FROM layer2_intents;").fetchone()
    return int(row["cnt"]) if row is not None else 0


def update_intent_verification(
    db_path: Path | str,
    intent_id: str,
    policy_result: PolicyCheckResult,
    *,
    current_price: float | None = None,
    portfolio_equity: float | None = None,
    is_news_triggered: bool | None = None,
    layer1_signal_id: str | None = None,
) -> IntentRecordResponse:
    """Update an intent's status, authoritative qty/digest if clipped, and PolicyCheckResult in SQLite."""
    if policy_result.approved:
        new_status = "clipped" if policy_result.clipped else "approved"
    else:
        new_status = "rejected"
    with get_connection(db_path) as conn:
        existing = conn.execute(
            "SELECT * FROM layer2_intents WHERE intent_id = ?;", (intent_id,)
        ).fetchone()
        if existing is None:
            raise ValueError(f"Intent '{intent_id}' not found.")

        resolved_price = (
            float(current_price)
            if current_price is not None
            else float(existing["current_price"])
        )
        resolved_equity = (
            float(portfolio_equity)
            if portfolio_equity is not None
            else float(existing["portfolio_equity"])
        )
        resolved_news = (
            int(is_news_triggered)
            if is_news_triggered is not None
            else int(existing["is_news_triggered"])
        )
        resolved_sig = (
            layer1_signal_id
            if layer1_signal_id is not None
            else existing["layer1_signal_id"]
        )
        resolved_qty = (
            float(policy_result.adjusted_qty)
            if (policy_result.approved and policy_result.clipped and policy_result.adjusted_qty is not None)
            else float(existing["qty"])
        )
        resolved_digest = (
            policy_result.intent_digest
            if (policy_result.approved and policy_result.clipped)
            else str(existing["intent_digest"])
        )

        conn.execute(
            """
            UPDATE layer2_intents
            SET status = ?,
                qty = ?,
                intent_digest = ?,
                policy_result_json = ?,
                current_price = ?,
                portfolio_equity = ?,
                order_notional = ?,
                is_news_triggered = ?,
                layer1_signal_id = ?
            WHERE intent_id = ?;
            """,
            (
                new_status,
                resolved_qty,
                resolved_digest,
                policy_result.model_dump_json(),
                resolved_price,
                resolved_equity,
                policy_result.order_notional,
                resolved_news,
                resolved_sig,
                intent_id,
            ),
        )
        # Record structuring flag in volume ledger if rejected for structuring
        if policy_result.structuring_flagged:
            conn.execute(
                """
                INSERT INTO layer2_volume_ledger (
                    agent_id, intent_id, asset, side, notional,
                    recorded_at, flagged_structuring, flag_reason
                )
                VALUES (?, ?, ?, ?, 0.0, ?, 1, ?);
                """,
                (
                    existing["agent_id"],
                    intent_id,
                    existing["asset"],
                    existing["side"],
                    policy_result.verified_at,
                    "; ".join(policy_result.rejection_reasons),
                ),
            )
        updated = conn.execute(
            "SELECT * FROM layer2_intents WHERE intent_id = ?;", (intent_id,)
        ).fetchone()
    return _row_to_intent(updated)


def get_recent_volume_entries(
    db_path: Path | str,
    agent_id: str,
    *,
    window_hours: int = 24,
    now_utc: datetime | None = None,
) -> list[VolumeLedgerEntry]:
    """Fetch executed notional entries for an agent within the rolling window."""
    ref_now = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    cutoff = ref_now - timedelta(hours=window_hours)

    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT agent_id, notional, recorded_at
            FROM layer2_volume_ledger
            WHERE agent_id = ? AND flagged_structuring = 0 AND notional > 0;
            """,
            (agent_id,),
        ).fetchall()

    entries: list[VolumeLedgerEntry] = []
    for row in rows:
        dt = _parse_iso(row["recorded_at"])
        if dt >= cutoff:
            entries.append(
                VolumeLedgerEntry(
                    agent_id=row["agent_id"],
                    notional=float(row["notional"]),
                    recorded_at=dt,
                )
            )
    return entries


def get_layer1_signal_by_id(
    db_path: Path | str, signal_id: str
) -> EvaluatedSignalResponse | None:
    """Look up a persisted Layer 1 signal by signal_id for cross-layer checks."""
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM layer1_signals WHERE signal_id = ?;",
            (signal_id,),
        ).fetchone()
    return _row_to_signal(row) if row is not None else None


def save_execution_record(
    db_path: Path | str,
    execution: ExecuteIntentResponse,
) -> None:
    """Persist simulated execution outcome and update intent/volume ledger."""
    new_intent_status = "executed" if execution.status == "executed" else "execution_rejected"
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO layer2_executions (
                execution_id, intent_id, agent_id, asset, side, qty, price,
                notional, expected_digest, payload_digest, digest_matched,
                status, reason, authorization_receipt, rolling_24h_volume_after,
                structuring_flagged, executed_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                execution.execution_id,
                execution.intent_id,
                execution.agent_id,
                execution.asset,
                execution.side,
                execution.qty,
                execution.price,
                execution.notional,
                execution.expected_digest,
                execution.payload_digest,
                int(execution.digest_matched),
                execution.status,
                execution.reason,
                execution.authorization_receipt,
                execution.rolling_24h_volume_after,
                int(execution.structuring_flagged),
                execution.executed_at,
            ),
        )
        conn.execute(
            "UPDATE layer2_intents SET status = ? WHERE intent_id = ?;",
            (new_intent_status, execution.intent_id),
        )
        if execution.status == "executed":
            conn.execute(
                """
                INSERT INTO layer2_volume_ledger (
                    agent_id, intent_id, asset, side, notional,
                    recorded_at, flagged_structuring, flag_reason
                )
                VALUES (?, ?, ?, ?, ?, ?, 0, NULL);
                """,
                (
                    execution.agent_id,
                    execution.intent_id,
                    execution.asset,
                    execution.side,
                    execution.notional,
                    execution.executed_at,
                ),
            )


def list_execution_records(
    db_path: Path | str, limit: int = 100
) -> tuple[list[ExecuteIntentResponse], list[AgentVolumeSummary], int]:
    """Return Layer 2 execution history and rolling 24h agent volume summaries."""
    policy = get_layer2_policy(db_path)
    cutoff = datetime.now(timezone.utc) - timedelta(hours=policy.rolling_window_hours)

    with get_connection(db_path) as conn:
        exec_rows = conn.execute(
            """
            SELECT e.*, i.policy_result_json
            FROM layer2_executions e
            LEFT JOIN layer2_intents i ON e.intent_id = i.intent_id
            ORDER BY e.rowid DESC
            LIMIT ?;
            """,
            (limit,),
        ).fetchall()
        ledger_rows = conn.execute(
            "SELECT agent_id, notional, recorded_at, flagged_structuring FROM layer2_volume_ledger;"
        ).fetchall()

    transactions: list[ExecuteIntentResponse] = []
    for r in exec_rows:
        pr = (
            PolicyCheckResult.model_validate_json(r["policy_result_json"])
            if r["policy_result_json"]
            else None
        )
        transactions.append(
            ExecuteIntentResponse(
                execution_id=r["execution_id"],
                intent_id=r["intent_id"],
                agent_id=r["agent_id"],
                asset=r["asset"],
                side=r["side"],
                qty=float(r["qty"]),
                price=float(r["price"]),
                notional=float(r["notional"]),
                expected_digest=r["expected_digest"],
                payload_digest=r["payload_digest"],
                digest_matched=bool(r["digest_matched"]),
                status=r["status"],
                reason=r["reason"],
                authorization_receipt=r["authorization_receipt"],
                rolling_24h_volume_after=float(r["rolling_24h_volume_after"]),
                structuring_flagged=bool(r["structuring_flagged"]),
                clipped=bool(pr.clipped) if pr is not None else False,
                original_qty=pr.original_qty if pr is not None else None,
                adjusted_qty=pr.adjusted_qty if pr is not None else None,
                original_notional=pr.original_order_notional if pr is not None else None,
                original_intent_digest=pr.original_intent_digest if pr is not None else None,
                executed_at=r["executed_at"],
            )
        )

    by_agent: dict[str, dict[str, Any]] = {}
    total_structuring_alerts = 0
    for row in ledger_rows:
        dt = _parse_iso(row["recorded_at"])
        if dt < cutoff:
            continue
        aid = row["agent_id"]
        bucket = by_agent.setdefault(
            aid, {"volume": 0.0, "tx_count": 0, "alerts": 0}
        )
        if int(row["flagged_structuring"]) == 1:
            bucket["alerts"] += 1
            total_structuring_alerts += 1
        else:
            bucket["volume"] = round(bucket["volume"] + float(row["notional"]), 4)
            bucket["tx_count"] += 1

    summaries = [
        AgentVolumeSummary(
            agent_id=aid,
            rolling_24h_volume=data["volume"],
            transaction_count=data["tx_count"],
            structuring_alerts=data["alerts"],
            aml_reporting_threshold=policy.aml_reporting_threshold,
        )
        for aid, data in sorted(by_agent.items())
    ]

    return transactions, summaries, total_structuring_alerts


def count_execution_records(db_path: Path | str) -> dict[str, int]:
    """Return total, executed, and rejected counts across all persisted custody attempts."""
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS total_cnt,
                COALESCE(SUM(CASE WHEN status = 'executed' THEN 1 ELSE 0 END), 0) AS executed_cnt,
                COALESCE(SUM(CASE WHEN status != 'executed' THEN 1 ELSE 0 END), 0) AS rejected_cnt
            FROM layer2_executions;
            """
        ).fetchone()
    if row is None:
        return {"total": 0, "executed": 0, "rejected": 0}
    return {
        "total": int(row["total_cnt"]),
        "executed": int(row["executed_cnt"]),
        "rejected": int(row["rejected_cnt"]),
    }


def record_simulation_custody_events(
    db_path: Path | str,
    run_id: str,
    events: list[Any],
    *,
    created_at: str | None = None,
) -> int:
    """Persist simulation Layer 2 custody attempts into layer2_intents and layer2_executions."""
    if not events:
        return 0
    resolved_ts = created_at or datetime.now(timezone.utc).isoformat()
    inserted = 0
    with get_connection(db_path) as conn:
        import json as _json

        for idx, raw_ev in enumerate(events):
            ev = raw_ev if isinstance(raw_ev, dict) else raw_ev.model_dump()
            intent_id = f"{run_id}-int-{idx:04d}"
            execution_id = f"{run_id}-exe-{idx:04d}"
            pr = ev.get("policy_result") or {}
            qty = float(ev.get("qty", 0.0))
            notional = float(pr.get("order_notional", 0.0))
            price = float(ev.get("price") or (round(notional / qty, 4) if qty > 0 and notional > 0 else 0.0))
            executed = bool(ev.get("executed", False))
            status_val = "executed" if executed else "rejected"
            intent_status = "executed" if executed else "execution_rejected"
            exec_at = ev.get("executed_at") or pr.get("verified_at") or resolved_ts
            rationale_hash = ev.get("rationale_hash") or ("0" * 64)
            max_slippage = float(ev.get("max_slippage", 0.005))
            portfolio_equity = (
                round(float(pr["max_allowed_notional"]) / 0.02, 2)
                if pr.get("max_allowed_notional")
                else 100_000.0
            )
            policy_json = _json.dumps(pr, sort_keys=True) if pr else None

            conn.execute(
                """
                INSERT OR IGNORE INTO layer2_intents (
                    intent_id, agent_id, asset, side, qty, max_slippage,
                    rationale_hash, intent_digest, current_price, portfolio_equity,
                    order_notional, is_news_triggered, layer1_signal_id,
                    status, policy_result_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?);
                """,
                (
                    intent_id,
                    str(ev["agent_id"]),
                    str(ev["asset"]),
                    str(ev["side"]),
                    qty,
                    max_slippage,
                    rationale_hash,
                    str(ev["intent_digest"]),
                    price,
                    portfolio_equity,
                    notional,
                    run_id,
                    intent_status,
                    policy_json,
                    exec_at,
                ),
            )
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO layer2_executions (
                    execution_id, intent_id, agent_id, asset, side, qty, price,
                    notional, expected_digest, payload_digest, digest_matched,
                    status, reason, authorization_receipt, rolling_24h_volume_after,
                    structuring_flagged, executed_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    execution_id,
                    intent_id,
                    str(ev["agent_id"]),
                    str(ev["asset"]),
                    str(ev["side"]),
                    qty,
                    price,
                    notional,
                    str(ev["intent_digest"]),
                    str(ev["payload_digest"]),
                    int(bool(ev.get("digest_matched", True))),
                    status_val,
                    str(ev.get("reason", "")),
                    ev.get("authorization_receipt"),
                    round(
                        float(pr.get("rolling_24h_volume", 0.0))
                        + (notional if executed else 0.0),
                        4,
                    ),
                    int(bool(pr.get("structuring_flagged", False))),
                    exec_at,
                ),
            )
            inserted += int(cur.rowcount or 0)
    return inserted


def sync_existing_simulation_custody_events(db_path: Path | str) -> int:
    """Idempotently backfill persisted simulation_runs Layer 2 custody attempts."""
    import json as _json

    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT run_id, created_at, layer2_events_json FROM simulation_runs;"
        ).fetchall()

    total_synced = 0
    for row in rows:
        raw_events = _json.loads(row["layer2_events_json"] or "[]")
        if raw_events:
            total_synced += record_simulation_custody_events(
                db_path,
                str(row["run_id"]),
                raw_events,
                created_at=str(row["created_at"]),
            )
    return total_synced
