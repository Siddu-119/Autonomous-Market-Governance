"""Layer 4: Faithful, Audience-Calibrated Explainability & Append-Only Audit Ledger.

Implements:
1. AuditLedger: append-only SQLite ledger with canonical JSON serialization
   and SHA-256 hash chaining:
     current_record_hash = SHA256(prev_record_hash + canonical_json)
   using a documented genesis hash and SQLite BEGIN IMMEDIATE serialization.
2. verify_chain_integrity(): verifies genesis linkage, previous-hash continuity,
   sequence continuity, and recomputed record hashes without silently repairing
   tampered records.
3. RoleAdaptiveExplainer / generate_explanation(record, role): produces grounded
   Regulator, Risk Validator, and Retail User views from the exact same immutable
   audit record without altering outcomes, inventing metrics, or claiming
   regulatory certification.
"""

from datetime import datetime, timezone
import hashlib
import hmac
import json
from pathlib import Path
import sqlite3
import threading
import time
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from app.db.sqlite import get_connection

GENESIS_PREV_HASH: str = hashlib.sha256(
    b"AMG-LAYER4-GENESIS-BLOCK-v1"
).hexdigest()

ExplanationRole = Literal["regulator", "risk_validator", "retail_user"]
DecisionType = Literal[
    "approved", "rejected", "blocked", "halted", "executed", "reset"
]

_DB_APPEND_LOCKS: dict[str, threading.RLock] = {}
_LOCK_REGISTRY_GUARD = threading.Lock()


def _get_db_lock(db_path: Path | str) -> threading.RLock:
    key = str(Path(db_path).resolve()) if str(db_path) != ":memory:" else ":memory:"
    with _LOCK_REGISTRY_GUARD:
        if key not in _DB_APPEND_LOCKS:
            _DB_APPEND_LOCKS[key] = threading.RLock()
        return _DB_APPEND_LOCKS[key]


def _normalize_value(value: Any) -> Any:
    """Recursively normalize floats/dicts/lists for stable canonical JSON."""
    if isinstance(value, float):
        return round(value, 8)
    if isinstance(value, dict):
        return {str(k): _normalize_value(v) for k, v in sorted(value.items())}
    if isinstance(value, (list, tuple)):
        return [_normalize_value(v) for v in value]
    return value


class AuditRecordInput(BaseModel):
    """Input payload for appending an immutable governance decision record."""

    record_id: str | None = None
    timestamp: str | None = None
    simulation_timestamp: str | None = None
    simulation_run_id: str | None = None
    agent_id: str | None = None
    asset: str | None = None
    side: str | None = None
    qty: float | None = None
    order_notional: float | None = None
    decision_type: DecisionType
    decision_outcome: str
    layer1_summary: dict[str, Any] = Field(default_factory=dict)
    layer2_summary: dict[str, Any] = Field(default_factory=dict)
    layer3_summary: dict[str, Any] = Field(default_factory=dict)
    policy_checks: list[dict[str, Any]] = Field(default_factory=list)
    execution_receipt: str | None = None
    rejection_reason: str | None = None
    risk_metrics: dict[str, Any] = Field(default_factory=dict)
    explanation_metadata: dict[str, Any] = Field(default_factory=dict)


class AuditRecord(BaseModel):
    """Immutable hash-chained governance audit record stored in SQLite."""

    seq: int
    record_id: str
    timestamp: str
    simulation_timestamp: str | None = None
    simulation_run_id: str | None = None
    agent_id: str | None = None
    asset: str | None = None
    side: str | None = None
    qty: float | None = None
    order_notional: float | None = None
    decision_type: DecisionType
    decision_outcome: str
    layer1_summary: dict[str, Any]
    layer2_summary: dict[str, Any]
    layer3_summary: dict[str, Any]
    policy_checks: list[dict[str, Any]]
    execution_receipt: str | None = None
    rejection_reason: str | None = None
    risk_metrics: dict[str, Any]
    explanation_metadata: dict[str, Any]
    prev_record_hash: str
    current_record_hash: str


class ChainIntegrityReport(BaseModel):
    """Result of cryptographic verification across the entire Layer 4 audit chain."""

    valid: bool
    status: Literal["VALID", "INVALID"]
    total_records_checked: int
    genesis_prev_hash: str
    first_invalid_record_id: str | None = None
    first_invalid_seq: int | None = None
    error_type: str | None = None
    detail: str
    expected_hash_prefix: str | None = None
    actual_hash_prefix: str | None = None
    verified_at: str


class RoleExplanation(BaseModel):
    """Audience-calibrated explanation anchored strictly to one immutable AuditRecord."""

    record_id: str
    role: ExplanationRole
    role_title: str
    decision_type: DecisionType
    decision_outcome: str
    prev_record_hash: str
    current_record_hash: str
    chain_integrity_status: Literal["VALID", "INVALID"]
    summary_text: str
    epistemic_badges: list[str]
    feature_attribution: str
    regulatory_mapping_note: str | None = None
    structured_details: dict[str, Any]
    faithfulness_notice: str
    explanation_latency_ms: float


def build_canonical_json(payload_fields: dict[str, Any]) -> str:
    """Serialize audit fields using deterministic key sorting and number normalization."""
    normalized = _normalize_value(payload_fields)
    return json.dumps(
        normalized,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )


def compute_record_hash(prev_record_hash: str, canonical_json: str) -> str:
    """Compute SHA-256(prev_record_hash + canonical_json)."""
    material = f"{prev_record_hash}{canonical_json}".encode("utf-8")
    return hashlib.sha256(material).hexdigest()


def _record_fields_for_hash(
    *,
    record_id: str,
    timestamp: str,
    simulation_timestamp: str | None,
    simulation_run_id: str | None,
    agent_id: str | None,
    asset: str | None,
    side: str | None,
    qty: float | None,
    order_notional: float | None,
    decision_type: str,
    decision_outcome: str,
    layer1_summary: dict[str, Any],
    layer2_summary: dict[str, Any],
    layer3_summary: dict[str, Any],
    policy_checks: list[dict[str, Any]],
    execution_receipt: str | None,
    rejection_reason: str | None,
    risk_metrics: dict[str, Any],
    explanation_metadata: dict[str, Any],
) -> dict[str, Any]:
    return {
        "agent_id": agent_id,
        "asset": asset,
        "decision_outcome": decision_outcome,
        "decision_type": decision_type,
        "execution_receipt": execution_receipt,
        "explanation_metadata": explanation_metadata,
        "layer1_summary": layer1_summary,
        "layer2_summary": layer2_summary,
        "layer3_summary": layer3_summary,
        "order_notional": order_notional,
        "policy_checks": policy_checks,
        "qty": qty,
        "record_id": record_id,
        "rejection_reason": rejection_reason,
        "risk_metrics": risk_metrics,
        "side": side,
        "simulation_run_id": simulation_run_id,
        "simulation_timestamp": simulation_timestamp,
        "timestamp": timestamp,
    }


def _row_to_audit_record(row: sqlite3.Row) -> AuditRecord:
    return AuditRecord(
        seq=int(row["seq"]),
        record_id=row["record_id"],
        timestamp=row["timestamp"],
        simulation_timestamp=row["simulation_timestamp"],
        simulation_run_id=row["simulation_run_id"],
        agent_id=row["agent_id"],
        asset=row["asset"],
        side=row["side"],
        qty=float(row["qty"]) if row["qty"] is not None else None,
        order_notional=(
            float(row["order_notional"])
            if row["order_notional"] is not None
            else None
        ),
        decision_type=row["decision_type"],
        decision_outcome=row["decision_outcome"],
        layer1_summary=json.loads(row["layer1_summary_json"]),
        layer2_summary=json.loads(row["layer2_summary_json"]),
        layer3_summary=json.loads(row["layer3_summary_json"]),
        policy_checks=json.loads(row["policy_checks_json"]),
        execution_receipt=row["execution_receipt"],
        rejection_reason=row["rejection_reason"],
        risk_metrics=json.loads(row["risk_metrics_json"]),
        explanation_metadata=json.loads(row["explanation_metadata_json"]),
        prev_record_hash=row["prev_record_hash"],
        current_record_hash=row["current_record_hash"],
    )


class AuditLedger:
    """Append-only SHA-256 hash-chained SQLite audit ledger."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = db_path
        self.last_append_latency_ms: float = 0.0
        self.append_latencies_ms: list[float] = []

    def append_record(self, entry: AuditRecordInput) -> tuple[AuditRecord, float]:
        """Append an immutable hash-chained record inside an immediate SQLite transaction."""
        started = time.perf_counter()
        record_id = entry.record_id or f"aud-{uuid4().hex[:12]}"
        ts = entry.timestamp or datetime.now(timezone.utc).isoformat()

        fields = _record_fields_for_hash(
            record_id=record_id,
            timestamp=ts,
            simulation_timestamp=entry.simulation_timestamp,
            simulation_run_id=entry.simulation_run_id,
            agent_id=entry.agent_id,
            asset=entry.asset,
            side=entry.side,
            qty=entry.qty,
            order_notional=entry.order_notional,
            decision_type=entry.decision_type,
            decision_outcome=entry.decision_outcome,
            layer1_summary=entry.layer1_summary,
            layer2_summary=entry.layer2_summary,
            layer3_summary=entry.layer3_summary,
            policy_checks=entry.policy_checks,
            execution_receipt=entry.execution_receipt,
            rejection_reason=entry.rejection_reason,
            risk_metrics=entry.risk_metrics,
            explanation_metadata=entry.explanation_metadata,
        )
        canonical_json = build_canonical_json(fields)

        lock = _get_db_lock(self.db_path)
        with lock:
            with get_connection(self.db_path) as conn:
                if not conn.in_transaction:
                    conn.execute("BEGIN IMMEDIATE;")
                tail = conn.execute(
                    "SELECT seq, current_record_hash FROM layer4_audit_ledger ORDER BY seq DESC LIMIT 1;"
                ).fetchone()
                prev_hash = tail["current_record_hash"] if tail else GENESIS_PREV_HASH
                current_hash = compute_record_hash(prev_hash, canonical_json)

                cursor = conn.execute(
                    """
                    INSERT INTO layer4_audit_ledger (
                        record_id, timestamp, simulation_timestamp, simulation_run_id,
                        agent_id, asset, side, qty, order_notional,
                        decision_type, decision_outcome,
                        layer1_summary_json, layer2_summary_json, layer3_summary_json,
                        policy_checks_json, execution_receipt, rejection_reason,
                        risk_metrics_json, explanation_metadata_json,
                        payload_canonical_json, prev_record_hash, current_record_hash
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        record_id,
                        ts,
                        entry.simulation_timestamp,
                        entry.simulation_run_id,
                        entry.agent_id,
                        entry.asset,
                        entry.side,
                        entry.qty,
                        entry.order_notional,
                        entry.decision_type,
                        entry.decision_outcome,
                        json.dumps(_normalize_value(entry.layer1_summary), sort_keys=True),
                        json.dumps(_normalize_value(entry.layer2_summary), sort_keys=True),
                        json.dumps(_normalize_value(entry.layer3_summary), sort_keys=True),
                        json.dumps(_normalize_value(entry.policy_checks), sort_keys=True),
                        entry.execution_receipt,
                        entry.rejection_reason,
                        json.dumps(_normalize_value(entry.risk_metrics), sort_keys=True),
                        json.dumps(_normalize_value(entry.explanation_metadata), sort_keys=True),
                        canonical_json,
                        prev_hash,
                        current_hash,
                    ),
                )
                seq = int(cursor.lastrowid or 1)

        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 6)
        self.last_append_latency_ms = elapsed_ms
        self.append_latencies_ms.append(elapsed_ms)

        record = AuditRecord(
            seq=seq,
            record_id=record_id,
            timestamp=ts,
            simulation_timestamp=entry.simulation_timestamp,
            simulation_run_id=entry.simulation_run_id,
            agent_id=entry.agent_id,
            asset=entry.asset,
            side=entry.side,
            qty=entry.qty,
            order_notional=entry.order_notional,
            decision_type=entry.decision_type,
            decision_outcome=entry.decision_outcome,
            layer1_summary=_normalize_value(entry.layer1_summary),
            layer2_summary=_normalize_value(entry.layer2_summary),
            layer3_summary=_normalize_value(entry.layer3_summary),
            policy_checks=_normalize_value(entry.policy_checks),
            execution_receipt=entry.execution_receipt,
            rejection_reason=entry.rejection_reason,
            risk_metrics=_normalize_value(entry.risk_metrics),
            explanation_metadata=_normalize_value(entry.explanation_metadata),
            prev_record_hash=prev_hash,
            current_record_hash=current_hash,
        )
        return record, elapsed_ms

    def append_records_batch(
        self, entries: list[AuditRecordInput]
    ) -> tuple[list[AuditRecord], list[float]]:
        """Append multiple hash-chained audit records inside one BEGIN IMMEDIATE transaction."""
        if not entries:
            return [], []

        batch_started = time.perf_counter()
        results: list[AuditRecord] = []
        latencies_ms: list[float] = []

        lock = _get_db_lock(self.db_path)
        with lock:
            with get_connection(self.db_path) as conn:
                if not conn.in_transaction:
                    conn.execute("BEGIN IMMEDIATE;")
                tail = conn.execute(
                    "SELECT seq, current_record_hash FROM layer4_audit_ledger ORDER BY seq DESC LIMIT 1;"
                ).fetchone()
                prev_hash = tail["current_record_hash"] if tail else GENESIS_PREV_HASH

                for entry in entries:
                    rec_started = time.perf_counter()
                    record_id = entry.record_id or f"aud-{uuid4().hex[:12]}"
                    ts = entry.timestamp or datetime.now(timezone.utc).isoformat()
                    fields = _record_fields_for_hash(
                        record_id=record_id,
                        timestamp=ts,
                        simulation_timestamp=entry.simulation_timestamp,
                        simulation_run_id=entry.simulation_run_id,
                        agent_id=entry.agent_id,
                        asset=entry.asset,
                        side=entry.side,
                        qty=entry.qty,
                        order_notional=entry.order_notional,
                        decision_type=entry.decision_type,
                        decision_outcome=entry.decision_outcome,
                        layer1_summary=entry.layer1_summary,
                        layer2_summary=entry.layer2_summary,
                        layer3_summary=entry.layer3_summary,
                        policy_checks=entry.policy_checks,
                        execution_receipt=entry.execution_receipt,
                        rejection_reason=entry.rejection_reason,
                        risk_metrics=entry.risk_metrics,
                        explanation_metadata=entry.explanation_metadata,
                    )
                    canonical_json = build_canonical_json(fields)
                    current_hash = compute_record_hash(prev_hash, canonical_json)
                    cursor = conn.execute(
                        """
                        INSERT INTO layer4_audit_ledger (
                            record_id, timestamp, simulation_timestamp, simulation_run_id,
                            agent_id, asset, side, qty, order_notional,
                            decision_type, decision_outcome,
                            layer1_summary_json, layer2_summary_json, layer3_summary_json,
                            policy_checks_json, execution_receipt, rejection_reason,
                            risk_metrics_json, explanation_metadata_json,
                            payload_canonical_json, prev_record_hash, current_record_hash
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                        """,
                        (
                            record_id,
                            ts,
                            entry.simulation_timestamp,
                            entry.simulation_run_id,
                            entry.agent_id,
                            entry.asset,
                            entry.side,
                            entry.qty,
                            entry.order_notional,
                            entry.decision_type,
                            entry.decision_outcome,
                            json.dumps(_normalize_value(entry.layer1_summary), sort_keys=True),
                            json.dumps(_normalize_value(entry.layer2_summary), sort_keys=True),
                            json.dumps(_normalize_value(entry.layer3_summary), sort_keys=True),
                            json.dumps(_normalize_value(entry.policy_checks), sort_keys=True),
                            entry.execution_receipt,
                            entry.rejection_reason,
                            json.dumps(_normalize_value(entry.risk_metrics), sort_keys=True),
                            json.dumps(_normalize_value(entry.explanation_metadata), sort_keys=True),
                            canonical_json,
                            prev_hash,
                            current_hash,
                        ),
                    )
                    seq = int(cursor.lastrowid or 1)
                    rec_ms = round((time.perf_counter() - rec_started) * 1000.0, 6)
                    latencies_ms.append(rec_ms)
                    results.append(
                        AuditRecord(
                            seq=seq,
                            record_id=record_id,
                            timestamp=ts,
                            simulation_timestamp=entry.simulation_timestamp,
                            simulation_run_id=entry.simulation_run_id,
                            agent_id=entry.agent_id,
                            asset=entry.asset,
                            side=entry.side,
                            qty=entry.qty,
                            order_notional=entry.order_notional,
                            decision_type=entry.decision_type,
                            decision_outcome=entry.decision_outcome,
                            layer1_summary=_normalize_value(entry.layer1_summary),
                            layer2_summary=_normalize_value(entry.layer2_summary),
                            layer3_summary=_normalize_value(entry.layer3_summary),
                            policy_checks=_normalize_value(entry.policy_checks),
                            execution_receipt=entry.execution_receipt,
                            rejection_reason=entry.rejection_reason,
                            risk_metrics=_normalize_value(entry.risk_metrics),
                            explanation_metadata=_normalize_value(entry.explanation_metadata),
                            prev_record_hash=prev_hash,
                            current_record_hash=current_hash,
                        )
                    )
                    prev_hash = current_hash

        # Record total commit-inclusive average per record for transparent reporting
        total_batch_ms = (time.perf_counter() - batch_started) * 1000.0
        amortized = round(total_batch_ms / len(results), 6)
        self.last_append_latency_ms = amortized
        self.append_latencies_ms.extend([amortized] * len(results))
        return results, [amortized] * len(results)

    def get_record(self, record_id: str) -> AuditRecord | None:
        """Fetch a single immutable audit record by record_id."""
        with get_connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM layer4_audit_ledger WHERE record_id = ?;",
                (record_id,),
            ).fetchone()
        return _row_to_audit_record(row) if row is not None else None

    def list_records(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        agent_id: str | None = None,
        asset: str | None = None,
        decision_type: str | None = None,
        simulation_run_id: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> tuple[list[AuditRecord], int]:
        """Query audit records with pagination and optional filters."""
        clauses: list[str] = []
        params: list[Any] = []

        if agent_id:
            clauses.append("agent_id = ?")
            params.append(agent_id)
        if asset:
            clauses.append("asset = ?")
            params.append(asset.upper())
        if decision_type:
            clauses.append("decision_type = ?")
            params.append(decision_type)
        if simulation_run_id:
            clauses.append("simulation_run_id = ?")
            params.append(simulation_run_id)
        if start_date:
            clauses.append("timestamp >= ?")
            params.append(start_date)
        if end_date:
            clauses.append("timestamp <= ?")
            params.append(end_date)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with get_connection(self.db_path) as conn:
            total_row = conn.execute(
                f"SELECT COUNT(*) AS cnt FROM layer4_audit_ledger {where_sql};",
                tuple(params),
            ).fetchone()
            rows = conn.execute(
                f"SELECT * FROM layer4_audit_ledger {where_sql} ORDER BY seq DESC LIMIT ? OFFSET ?;",
                (*params, limit, offset),
            ).fetchall()

        return [_row_to_audit_record(r) for r in rows], int(total_row["cnt"]) if total_row else 0

    def verify_chain_integrity(self) -> ChainIntegrityReport:
        """Verify SHA-256 hash chain from genesis through all records without mutating data."""
        now_iso = datetime.now(timezone.utc).isoformat()
        with get_connection(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM layer4_audit_ledger ORDER BY seq ASC;"
            ).fetchall()

        if not rows:
            return ChainIntegrityReport(
                valid=True,
                status="VALID",
                total_records_checked=0,
                genesis_prev_hash=GENESIS_PREV_HASH,
                detail="Ledger is empty; genesis integrity baseline valid.",
                verified_at=now_iso,
            )

        expected_prev = GENESIS_PREV_HASH
        expected_seq = 1
        checked = 0

        for row in rows:
            checked += 1
            seq = int(row["seq"])
            record_id = row["record_id"]

            if seq != expected_seq:
                return ChainIntegrityReport(
                    valid=False,
                    status="INVALID",
                    total_records_checked=checked,
                    genesis_prev_hash=GENESIS_PREV_HASH,
                    first_invalid_record_id=record_id,
                    first_invalid_seq=seq,
                    error_type="sequence_gap_or_missing_record",
                    detail=f"Expected sequence {expected_seq} before record '{record_id}', found seq {seq}.",
                    verified_at=now_iso,
                )

            if not hmac.compare_digest(row["prev_record_hash"], expected_prev):
                return ChainIntegrityReport(
                    valid=False,
                    status="INVALID",
                    total_records_checked=checked,
                    genesis_prev_hash=GENESIS_PREV_HASH,
                    first_invalid_record_id=record_id,
                    first_invalid_seq=seq,
                    error_type="broken_previous_hash_link",
                    detail=f"Record '{record_id}' (seq {seq}) prev_record_hash does not match prior block.",
                    expected_hash_prefix=expected_prev[:16],
                    actual_hash_prefix=row["prev_record_hash"][:16],
                    verified_at=now_iso,
                )

            try:
                fields = _record_fields_for_hash(
                    record_id=record_id,
                    timestamp=row["timestamp"],
                    simulation_timestamp=row["simulation_timestamp"],
                    simulation_run_id=row["simulation_run_id"],
                    agent_id=row["agent_id"],
                    asset=row["asset"],
                    side=row["side"],
                    qty=float(row["qty"]) if row["qty"] is not None else None,
                    order_notional=(
                        float(row["order_notional"])
                        if row["order_notional"] is not None
                        else None
                    ),
                    decision_type=row["decision_type"],
                    decision_outcome=row["decision_outcome"],
                    layer1_summary=json.loads(row["layer1_summary_json"]),
                    layer2_summary=json.loads(row["layer2_summary_json"]),
                    layer3_summary=json.loads(row["layer3_summary_json"]),
                    policy_checks=json.loads(row["policy_checks_json"]),
                    execution_receipt=row["execution_receipt"],
                    rejection_reason=row["rejection_reason"],
                    risk_metrics=json.loads(row["risk_metrics_json"]),
                    explanation_metadata=json.loads(row["explanation_metadata_json"]),
                )
                recomputed_canonical = build_canonical_json(fields)
            except Exception as exc:
                return ChainIntegrityReport(
                    valid=False,
                    status="INVALID",
                    total_records_checked=checked,
                    genesis_prev_hash=GENESIS_PREV_HASH,
                    first_invalid_record_id=record_id,
                    first_invalid_seq=seq,
                    error_type="malformed_record_payload",
                    detail=f"Record '{record_id}' (seq {seq}) contains malformed JSON: {exc}",
                    verified_at=now_iso,
                )

            recomputed_hash = compute_record_hash(
                row["prev_record_hash"], recomputed_canonical
            )
            canonical_matches = hmac.compare_digest(
                recomputed_canonical, row["payload_canonical_json"]
            )
            hash_matches = hmac.compare_digest(
                recomputed_hash, row["current_record_hash"]
            )
            if not canonical_matches or not hash_matches:
                return ChainIntegrityReport(
                    valid=False,
                    status="INVALID",
                    total_records_checked=checked,
                    genesis_prev_hash=GENESIS_PREV_HASH,
                    first_invalid_record_id=record_id,
                    first_invalid_seq=seq,
                    error_type="payload_or_hash_tampered",
                    detail=f"Record '{record_id}' (seq {seq}) failed SHA-256 content verification.",
                    expected_hash_prefix=recomputed_hash[:16],
                    actual_hash_prefix=row["current_record_hash"][:16],
                    verified_at=now_iso,
                )

            expected_prev = row["current_record_hash"]
            expected_seq += 1

        return ChainIntegrityReport(
            valid=True,
            status="VALID",
            total_records_checked=checked,
            genesis_prev_hash=GENESIS_PREV_HASH,
            detail=f"All {checked} audit records verified intact against SHA-256 hash chain.",
            verified_at=now_iso,
        )


def _format_metric(value: Any, unit: str = "", missing_reason: str = "Not measured for this event") -> str:
    if value is None:
        return f"N/A ({missing_reason})"
    if isinstance(value, float):
        return f"{value:.4f}{unit}"
    return f"{value}{unit}"


def _derive_badges(record: AuditRecord) -> list[str]:
    """Build strictly evidence-grounded epistemic provenance badges."""
    badges: list[str] = [
        "Deterministic System Explanation",
        "Record-Grounded",
    ]
    l1 = record.layer1_summary
    l2 = record.layer2_summary
    l3 = record.layer3_summary
    meta = record.explanation_metadata

    if meta.get("explanation_source") == "llm":
        badges.append("AI-Generated")
    elif meta.get("agent_proposal_origin") == "autonomous_agent" or (
        record.agent_id
        and record.agent_id
        not in {"system", "risk_officer", "layer1_perception", "global_circuit_breaker"}
    ):
        badges.append("Rule-Based Agent Proposal")

    indep_count = l1.get("independent_source_count")
    l1_status = l1.get("verification_status")
    if isinstance(indep_count, int) and indep_count >= 2 and l1.get("trading_eligible") is True:
        badges.append("Provenance Verified")
        badges.append(f"Corroborated by {indep_count} Feeds")
    elif l1_status in {"single_source", "unverified", "duplicate", "conflicting_sources", "quarantined_injection", "hash_mismatch"} or indep_count == 1:
        badges.append("Single Source — Unverified" if indep_count == 1 else f"Perception Unverified ({l1_status})")

    if l2 or any(c.get("check_name") == "single_order_position_cap" for c in record.policy_checks):
        badges.append("Risk Cap Active")

    if l3.get("circuit_breaker_active") is True or l3.get("agent_status") == "HALTED" or record.decision_type == "halted":
        badges.append("Out-of-Model Kill Switch Active")

    if record.decision_type == "executed" and record.execution_receipt:
        badges.append("Execution Confirmed")
    elif record.decision_type in {"rejected", "blocked"}:
        badges.append("Execution Rejected")

    return badges


class RoleAdaptiveExplainer:
    """Generates calibrated Regulator, Risk Validator, and Retail User views."""

    def generate_explanation(
        self,
        record: AuditRecord,
        role: ExplanationRole,
        *,
        chain_integrity_status: Literal["VALID", "INVALID"] = "VALID",
    ) -> RoleExplanation:
        """Render a faithful, deterministic explanation calibrated for the target role."""
        started = time.perf_counter()
        badges = _derive_badges(record)
        feature_attr = (
            str(record.explanation_metadata["feature_attribution"])
            if record.explanation_metadata.get("feature_attribution")
            else "Not available (rule-based governance record; no neural feature weights exposed)"
        )
        faithfulness = (
            "Faithfulness guarantee: every value and outcome is read strictly from "
            f"immutable audit record '{record.record_id}' without LLM fabrication."
        )

        if role == "regulator":
            reg_details = {
                "record_lineage": {
                    "seq": record.seq,
                    "record_id": record.record_id,
                    "timestamp": record.timestamp,
                    "simulation_timestamp": record.simulation_timestamp,
                    "simulation_run_id": record.simulation_run_id,
                    "prev_record_hash": record.prev_record_hash,
                    "current_record_hash": record.current_record_hash,
                    "chain_integrity_status": chain_integrity_status,
                },
                "subject": {
                    "agent_id": record.agent_id,
                    "asset": record.asset,
                    "side": record.side,
                    "qty": record.qty,
                    "order_notional": record.order_notional,
                },
                "cross_layer_trace": {
                    "layer1_provenance": record.layer1_summary,
                    "layer2_authorization": record.layer2_summary,
                    "layer3_interlocks": record.layer3_summary,
                    "policy_checks": record.policy_checks,
                },
                "decision": {
                    "decision_type": record.decision_type,
                    "decision_outcome": record.decision_outcome,
                    "execution_receipt": record.execution_receipt,
                    "rejection_reason": record.rejection_reason,
                },
                "research_framework_mappings": [
                    "SEC Rule 15c3-5 (Pre-Trade Risk Controls — academic mapping only)",
                    "EU MiFID II RTS 6 (Algorithmic Kill-Switch & Audit Trail — academic mapping only)",
                ],
            }
            summary = (
                f"Audit record {record.record_id} (seq #{record.seq}, chain {chain_integrity_status}): "
                f"decision_type='{record.decision_type}', outcome='{record.decision_outcome}'. "
                f"Agent='{record.agent_id or 'global'}', Asset='{record.asset or 'N/A'}'."
            )
            reg_note = (
                "Research-framework mapping only (SEC Rule 15c3-5 / EU RTS 6). "
                "This academic prototype is not legally certified or approved by any regulator."
            )
            latency_ms = round((time.perf_counter() - started) * 1000.0, 6)
            return RoleExplanation(
                record_id=record.record_id,
                role="regulator",
                role_title="Regulator Audit & Traceability View",
                decision_type=record.decision_type,
                decision_outcome=record.decision_outcome,
                prev_record_hash=record.prev_record_hash,
                current_record_hash=record.current_record_hash,
                chain_integrity_status=chain_integrity_status,
                summary_text=summary,
                epistemic_badges=badges,
                feature_attribution=feature_attr,
                regulatory_mapping_note=reg_note,
                structured_details=reg_details,
                faithfulness_notice=faithfulness,
                explanation_latency_ms=latency_ms,
            )

        if role == "risk_validator":
            rm = record.risk_metrics
            dd = rm.get("unrealized_drawdown_pct")
            dd_thresh = rm.get("drawdown_threshold_pct", 3.0 if dd is not None else None)
            dd_margin = (
                round(float(dd_thresh) - float(dd), 4)
                if dd is not None and dd_thresh is not None
                else None
            )

            vol_drop = rm.get("measured_price_drop_pct")
            vol_base = rm.get("calm_volatility_baseline_pct")
            vol_thresh = rm.get("trigger_threshold_3sigma_pct")
            vol_z = (
                round(float(vol_drop) / float(vol_base), 4)
                if vol_drop is not None and vol_base is not None and float(vol_base) > 0
                else None
            )
            vol_dist = (
                round(float(vol_thresh) - float(vol_drop), 4)
                if vol_thresh is not None and vol_drop is not None
                else None
            )

            notional = record.order_notional if record.order_notional is not None else rm.get("order_notional")
            cap_2pct = rm.get("max_allowed_notional")
            cap_dist = (
                round(float(cap_2pct) - float(notional), 4)
                if cap_2pct is not None and notional is not None
                else None
            )

            slippage = rm.get("max_slippage")
            slip_limit = rm.get("max_allowed_slippage")
            rolling_24h = rm.get("rolling_24h_volume")
            structuring_flagged = rm.get("structuring_flagged")

            risk_details = {
                "recorded_measurements": {
                    "unrealized_drawdown_pct": _format_metric(dd, "%"),
                    "drawdown_threshold_pct": _format_metric(dd_thresh, "%"),
                    "volatility_60s_drop_pct": _format_metric(vol_drop, "%"),
                    "calm_volatility_baseline_pct": _format_metric(vol_base, "%"),
                    "circuit_breaker_3sigma_threshold_pct": _format_metric(vol_thresh, "%"),
                    "order_notional": _format_metric(notional, " USD"),
                    "portfolio_equity_2pct_cap": _format_metric(cap_2pct, " USD"),
                    "requested_max_slippage": _format_metric(slippage),
                    "permitted_slippage_limit": _format_metric(slip_limit),
                    "rolling_24h_volume": _format_metric(rolling_24h, " USD"),
                    "structuring_flagged": (
                        str(structuring_flagged)
                        if structuring_flagged is not None
                        else "N/A (Not evaluated for this event)"
                    ),
                    "agent_status": record.layer3_summary.get(
                        "agent_status", "N/A (Not applicable to this event)"
                    ),
                    "circuit_breaker_active": record.layer3_summary.get(
                        "circuit_breaker_active", "N/A (Not applicable to this event)"
                    ),
                },
                "derived_calculations": {
                    "remaining_drawdown_margin_pct": _format_metric(
                        dd_margin, "%", "Requires unrealized_drawdown_pct measurement"
                    ),
                    "calculated_volatility_z_score": _format_metric(
                        vol_z, " sigma", "Requires 60s drop and calm baseline > 0"
                    ),
                    "volatility_threshold_distance_pct": _format_metric(
                        vol_dist, "%", "Requires 60s drop and 3-sigma threshold"
                    ),
                    "position_cap_counterfactual_distance": _format_metric(
                        cap_dist, " USD", "Requires order notional and 2% cap"
                    ),
                },
            }
            summary = (
                f"Risk validation for {record.record_id}: outcome='{record.decision_outcome}'. "
                f"Drawdown={_format_metric(dd, '%')}, 60s Drop={_format_metric(vol_drop, '%')}, "
                f"Z-score={_format_metric(vol_z, ' sigma')}, Order Notional={_format_metric(notional, ' USD')}."
            )
            latency_ms = round((time.perf_counter() - started) * 1000.0, 6)
            return RoleExplanation(
                record_id=record.record_id,
                role="risk_validator",
                role_title="Risk Validator Quantitative View",
                decision_type=record.decision_type,
                decision_outcome=record.decision_outcome,
                prev_record_hash=record.prev_record_hash,
                current_record_hash=record.current_record_hash,
                chain_integrity_status=chain_integrity_status,
                summary_text=summary,
                epistemic_badges=badges,
                feature_attribution=feature_attr,
                structured_details=risk_details,
                faithfulness_notice=faithfulness,
                explanation_latency_ms=latency_ms,
            )

        if role == "retail_user":
            l1_status = record.layer1_summary.get("verification_status")
            indep = record.layer1_summary.get("independent_source_count")
            corroboration_text = (
                f"Confirmed by {indep} independent news feeds."
                if isinstance(indep, int) and indep >= 2 and record.layer1_summary.get("trading_eligible")
                else "Not corroborated by multiple independent feeds."
                if l1_status
                else "No external news feed triggered this decision."
            )
            interlock_active = bool(
                record.layer3_summary.get("circuit_breaker_active")
                or record.layer3_summary.get("agent_status") == "HALTED"
                or record.decision_type == "halted"
            )
            main_reason = record.rejection_reason or record.decision_outcome
            subject = (
                f"{record.side} {record.qty} {record.asset}"
                if record.asset and record.side and record.qty is not None
                else (record.agent_id or "System governance check")
            )
            plain_summary = (
                f"Action '{subject}' was {record.decision_type.upper()}. "
                f"Verified reason: {main_reason} "
                f"{corroboration_text} "
                f"Safety interlock active: {'Yes' if interlock_active else 'No'}."
            )
            retail_details = {
                "what_happened": plain_summary,
                "decision_status": record.decision_type,
                "main_verified_reason": main_reason,
                "feed_corroboration": corroboration_text,
                "safety_interlock_active": interlock_active,
                "active_risk_controls": [
                    c.get("check_name") for c in record.policy_checks
                ]
                or ["Deterministic Layer 1–3 governance boundary"],
            }
            latency_ms = round((time.perf_counter() - started) * 1000.0, 6)
            return RoleExplanation(
                record_id=record.record_id,
                role="retail_user",
                role_title="Retail User Plain-English View",
                decision_type=record.decision_type,
                decision_outcome=record.decision_outcome,
                prev_record_hash=record.prev_record_hash,
                current_record_hash=record.current_record_hash,
                chain_integrity_status=chain_integrity_status,
                summary_text=plain_summary,
                epistemic_badges=badges,
                feature_attribution=feature_attr,
                structured_details=retail_details,
                faithfulness_notice=faithfulness,
                explanation_latency_ms=latency_ms,
            )

        raise ValueError(
            f"Unsupported explanation role '{role}'. Must be 'regulator', 'risk_validator', or 'retail_user'."
        )


_DEFAULT_EXPLAINER = RoleAdaptiveExplainer()


def generate_explanation(
    record: AuditRecord,
    role: ExplanationRole,
    *,
    chain_integrity_status: Literal["VALID", "INVALID"] = "VALID",
) -> RoleExplanation:
    """Generate a role-calibrated explanation from a single immutable AuditRecord."""
    return _DEFAULT_EXPLAINER.generate_explanation(
        record, role, chain_integrity_status=chain_integrity_status
    )
