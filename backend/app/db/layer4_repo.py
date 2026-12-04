"""SQLite repository and summary telemetry for Layer 4 audit ledger."""

from pathlib import Path

from app.db.sqlite import get_connection
from app.governance.layer4_xai_audit import AuditLedger
from app.schemas.governance import AuditSummaryResponse

_LEDGER_CACHE: dict[str, AuditLedger] = {}


def get_audit_ledger(db_path: Path | str) -> AuditLedger:
    """Return a cached AuditLedger bound to the target SQLite database."""
    key = str(Path(db_path).resolve()) if str(db_path) != ":memory:" else ":memory:"
    if key not in _LEDGER_CACHE:
        _LEDGER_CACHE[key] = AuditLedger(db_path)
    return _LEDGER_CACHE[key]


def get_audit_summary(db_path: Path | str) -> AuditSummaryResponse:
    """Compute aggregate audit counts, latest timestamp, and hash-chain integrity."""
    ledger = get_audit_ledger(db_path)
    integrity = ledger.verify_chain_integrity()

    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT decision_type, COUNT(*) AS cnt FROM layer4_audit_ledger GROUP BY decision_type;"
        ).fetchall()
        last_row = conn.execute(
            "SELECT timestamp FROM layer4_audit_ledger ORDER BY seq DESC LIMIT 1;"
        ).fetchone()

    counts = {r["decision_type"]: int(r["cnt"]) for r in rows}
    total = sum(counts.values())
    approved = counts.get("approved", 0)
    rejected_or_blocked = counts.get("rejected", 0) + counts.get("blocked", 0)
    executed = counts.get("executed", 0)
    halted = counts.get("halted", 0)
    reset = counts.get("reset", 0)

    avg_append = (
        round(
            sum(ledger.append_latencies_ms) / len(ledger.append_latencies_ms),
            6,
        )
        if ledger.append_latencies_ms
        else 0.0
    )

    return AuditSummaryResponse(
        total_records=total,
        approved_count=approved,
        rejected_or_blocked_count=rejected_or_blocked,
        executed_count=executed,
        halted_count=halted,
        reset_count=reset,
        last_record_timestamp=last_row["timestamp"] if last_row else None,
        integrity=integrity,
        avg_append_latency_ms=avg_append,
        last_append_latency_ms=ledger.last_append_latency_ms,
    )
