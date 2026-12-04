"""SQLite repository for Layer 1 signals, quarantine memory, and audit records."""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.db.sqlite import get_connection
from app.schemas.governance import (
    EvaluatedSignalResponse,
    QuarantineAuditRecord,
    QuarantineCleanupResponse,
    QuarantineEntryResponse,
)

QUARANTINE_TTL_SECONDS = 900  # 15 minutes


def _parse_iso(ts: str) -> datetime:
    parsed = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def save_evaluated_signal(
    db_path: Path | str, signal: EvaluatedSignalResponse
) -> None:
    """Persist an evaluated Layer 1 signal record in SQLite."""
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO layer1_signals (
                signal_id, source_domain, timestamp, upstream_wire_id,
                canonical_upstream_id, symbol, event_key, direction,
                content_hash, expected_hash, hash_verified, timestamp_valid,
                source_valid, is_duplicate, injection_detected,
                injection_findings_json, sanitized_content,
                independent_source_count, confirming_sources_json,
                verification_status, trading_eligible, quarantined,
                quarantine_id, provenance_note, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                signal.signal_id,
                signal.source_domain,
                signal.timestamp,
                signal.upstream_wire_id,
                signal.canonical_upstream_id,
                signal.symbol,
                signal.event_key,
                signal.direction,
                signal.content_hash,
                signal.expected_hash,
                int(signal.hash_verified),
                int(signal.timestamp_valid),
                int(signal.source_valid),
                int(signal.is_duplicate),
                int(signal.injection_detected),
                json.dumps(signal.injection_findings),
                signal.sanitized_content,
                signal.independent_source_count,
                json.dumps(signal.confirming_sources),
                signal.verification_status,
                int(signal.trading_eligible),
                int(signal.quarantined),
                signal.quarantine_id,
                signal.provenance_note,
                signal.created_at,
            ),
        )


def _row_to_signal(row: Any) -> EvaluatedSignalResponse:
    return EvaluatedSignalResponse(
        signal_id=row["signal_id"],
        source_domain=row["source_domain"],
        timestamp=row["timestamp"],
        upstream_wire_id=row["upstream_wire_id"],
        canonical_upstream_id=row["canonical_upstream_id"],
        symbol=row["symbol"],
        event_key=row["event_key"],
        direction=row["direction"],
        content_hash=row["content_hash"],
        expected_hash=row["expected_hash"],
        hash_verified=bool(row["hash_verified"]),
        timestamp_valid=bool(row["timestamp_valid"]),
        source_valid=bool(row["source_valid"]),
        is_duplicate=bool(row["is_duplicate"]),
        injection_detected=bool(row["injection_detected"]),
        injection_findings=json.loads(row["injection_findings_json"]),
        sanitized_content=row["sanitized_content"],
        independent_source_count=int(row["independent_source_count"]),
        confirming_sources=json.loads(row["confirming_sources_json"]),
        verification_status=row["verification_status"],
        trading_eligible=bool(row["trading_eligible"]),
        quarantined=bool(row["quarantined"]),
        quarantine_id=row["quarantine_id"],
        provenance_note=row["provenance_note"],
        created_at=row["created_at"],
    )


def list_evaluated_signals(
    db_path: Path | str,
    verification_status: str | None = None,
    limit: int = 100,
) -> list[EvaluatedSignalResponse]:
    """Retrieve evaluated signals from SQLite, newest first."""
    with get_connection(db_path) as conn:
        if verification_status:
            rows = conn.execute(
                """
                SELECT * FROM layer1_signals
                WHERE verification_status = ?
                ORDER BY rowid DESC
                LIMIT ?;
                """,
                (verification_status, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM layer1_signals ORDER BY rowid DESC LIMIT ?;",
                (limit,),
            ).fetchall()
    return [_row_to_signal(r) for r in rows]


def list_signals_for_event(
    db_path: Path | str, event_key: str
) -> list[EvaluatedSignalResponse]:
    """Fetch previously evaluated signals sharing the same event_key."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM layer1_signals WHERE event_key = ? ORDER BY rowid ASC;",
            (event_key,),
        ).fetchall()
    return [_row_to_signal(r) for r in rows]


def update_event_confirmation_state(
    db_path: Path | str,
    event_key: str,
    independent_source_count: int,
    confirming_sources: list[str],
    verification_status: str,
    trading_eligible: bool,
) -> None:
    """Update confirmation counts on non-quarantined valid signals for an event."""
    with get_connection(db_path) as conn:
        conn.execute(
            """
            UPDATE layer1_signals
            SET independent_source_count = ?,
                confirming_sources_json = ?,
                verification_status = ?,
                trading_eligible = ?
            WHERE event_key = ?
              AND hash_verified = 1
              AND timestamp_valid = 1
              AND source_valid = 1
              AND injection_detected = 0
              AND is_duplicate = 0;
            """,
            (
                independent_source_count,
                json.dumps(confirming_sources),
                verification_status,
                int(trading_eligible),
                event_key,
            ),
        )


def add_quarantine_entry(
    db_path: Path | str,
    *,
    entry_type: str,
    reason: str,
    sanitized_content: str,
    content_hash: str,
    signal_id: str | None = None,
    source_domain: str | None = None,
    upstream_wire_id: str | None = None,
    event_key: str | None = None,
    now_utc: datetime | None = None,
    ttl_seconds: int = QUARANTINE_TTL_SECONDS,
) -> str:
    """Insert an entry into quarantine memory with a 15-minute TTL and audit record."""
    created_dt = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    expires_dt = created_dt + timedelta(seconds=ttl_seconds)
    quarantine_id = f"q-{uuid4().hex[:12]}"

    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO layer1_quarantine (
                quarantine_id, signal_id, entry_type, reason, sanitized_content,
                content_hash, source_domain, upstream_wire_id, event_key,
                status, created_at, expires_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?);
            """,
            (
                quarantine_id,
                signal_id,
                entry_type,
                reason,
                sanitized_content,
                content_hash,
                source_domain,
                upstream_wire_id,
                event_key,
                created_dt.isoformat(),
                expires_dt.isoformat(),
            ),
        )
        conn.execute(
            """
            INSERT INTO layer1_quarantine_audit (quarantine_id, action, reason, recorded_at)
            VALUES (?, 'quarantined', ?, ?);
            """,
            (quarantine_id, reason, created_dt.isoformat()),
        )
    return quarantine_id


def _row_to_quarantine_entry(
    row: Any, now_dt: datetime
) -> QuarantineEntryResponse:
    expires_dt = _parse_iso(row["expires_at"])
    remaining = max(0, int((expires_dt - now_dt).total_seconds()))
    is_expired = remaining <= 0 or row["status"] == "expired"
    effective_status = "expired" if is_expired else "active"
    return QuarantineEntryResponse(
        quarantine_id=row["quarantine_id"],
        signal_id=row["signal_id"],
        entry_type=row["entry_type"],
        reason=row["reason"],
        sanitized_content=row["sanitized_content"],
        content_hash=row["content_hash"],
        source_domain=row["source_domain"],
        upstream_wire_id=row["upstream_wire_id"],
        event_key=row["event_key"],
        status=effective_status,  # type: ignore[arg-type]
        is_expired=is_expired,
        seconds_remaining=remaining,
        created_at=row["created_at"],
        expires_at=row["expires_at"],
    )


def list_quarantine_entries(
    db_path: Path | str,
    *,
    active_only: bool = False,
    now_utc: datetime | None = None,
) -> tuple[list[QuarantineEntryResponse], list[QuarantineAuditRecord]]:
    """List quarantine entries (evaluating TTL) and audit records."""
    now_dt = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM layer1_quarantine ORDER BY rowid DESC;"
        ).fetchall()
        audit_rows = conn.execute(
            "SELECT * FROM layer1_quarantine_audit ORDER BY id DESC LIMIT 100;"
        ).fetchall()

    entries = [_row_to_quarantine_entry(r, now_dt) for r in rows]
    if active_only:
        entries = [e for e in entries if not e.is_expired]

    audit_records = [
        QuarantineAuditRecord(
            id=int(ar["id"]),
            quarantine_id=ar["quarantine_id"],
            action=ar["action"],
            reason=ar["reason"],
            recorded_at=ar["recorded_at"],
        )
        for ar in audit_rows
    ]
    return entries, audit_records


def cleanup_expired_quarantine(
    db_path: Path | str,
    now_utc: datetime | None = None,
) -> QuarantineCleanupResponse:
    """Delete expired quarantine records after writing permanent audit entries."""
    now_dt = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    now_iso = now_dt.isoformat()

    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT quarantine_id, expires_at, reason FROM layer1_quarantine;"
        ).fetchall()

        expired_ids: list[str] = []
        for row in rows:
            if _parse_iso(row["expires_at"]) <= now_dt:
                expired_ids.append(row["quarantine_id"])

        for qid in expired_ids:
            conn.execute(
                """
                INSERT INTO layer1_quarantine_audit (quarantine_id, action, reason, recorded_at)
                VALUES (?, 'expired', '15-minute quarantine TTL elapsed.', ?);
                """,
                (qid, now_iso),
            )
            conn.execute(
                """
                INSERT INTO layer1_quarantine_audit (quarantine_id, action, reason, recorded_at)
                VALUES (?, 'cleaned_up', 'Expired quarantine record purged from active store.', ?);
                """,
                (qid, now_iso),
            )
            conn.execute(
                "DELETE FROM layer1_quarantine WHERE quarantine_id = ?;",
                (qid,),
            )

        remaining_row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM layer1_quarantine;"
        ).fetchone()
        audit_rows = conn.execute(
            "SELECT * FROM layer1_quarantine_audit ORDER BY id DESC LIMIT 50;"
        ).fetchall()

    audit_records = [
        QuarantineAuditRecord(
            id=int(ar["id"]),
            quarantine_id=ar["quarantine_id"],
            action=ar["action"],
            reason=ar["reason"],
            recorded_at=ar["recorded_at"],
        )
        for ar in audit_rows
    ]
    return QuarantineCleanupResponse(
        cleaned_count=len(expired_ids),
        remaining_active_count=int(remaining_row["cnt"]) if remaining_row else 0,
        cleaned_ids=expired_ids,
        audit_records=audit_records,
    )
