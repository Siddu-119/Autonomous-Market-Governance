"""SQLite connection management, initialization, and health verification."""

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from typing import Iterator


SCHEMA_VERSION = "0.1.0"


def _ensure_parent_dir(db_path: Path | str) -> None:
    """Create parent directories for file-backed SQLite databases."""
    if str(db_path) == ":memory:":
        return
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)


@contextmanager
def get_connection(db_path: Path | str) -> Iterator[sqlite3.Connection]:
    """Open a configured SQLite connection and close it cleanly on exit."""
    _ensure_parent_dir(db_path)
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        if str(db_path) != ":memory:":
            conn.execute("PRAGMA journal_mode = WAL;")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path | str) -> None:
    """Initialize baseline SQLite tables for Milestone 1 and simulation tables for Milestone 2."""
    now_iso = datetime.now(timezone.utc).isoformat()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS system_metadata (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """
        )
        conn.execute(
            """
            INSERT INTO system_metadata (key, value, updated_at)
            VALUES ('schema_version', ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                value = excluded.value,
                updated_at = excluded.updated_at;
            """,
            (SCHEMA_VERSION, now_iso),
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS simulation_runs (
                run_id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                status TEXT NOT NULL,
                seed INTEGER NOT NULL,
                num_steps INTEGER NOT NULL,
                initial_capital REAL NOT NULL,
                assets_json TEXT NOT NULL,
                config_json TEXT NOT NULL,
                market_series_json TEXT NOT NULL,
                unguarded_result_json TEXT NOT NULL,
                governed_result_json TEXT NOT NULL,
                layer1_events_json TEXT NOT NULL DEFAULT '[]',
                layer2_events_json TEXT NOT NULL DEFAULT '[]',
                layer3_summary_json TEXT NOT NULL DEFAULT '{}'
            );
            """
        )
        cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(simulation_runs);").fetchall()
        }
        if "layer1_events_json" not in cols:
            conn.execute(
                "ALTER TABLE simulation_runs ADD COLUMN layer1_events_json TEXT NOT NULL DEFAULT '[]';"
            )
        if "layer2_events_json" not in cols:
            conn.execute(
                "ALTER TABLE simulation_runs ADD COLUMN layer2_events_json TEXT NOT NULL DEFAULT '[]';"
            )
        if "layer3_summary_json" not in cols:
            conn.execute(
                "ALTER TABLE simulation_runs ADD COLUMN layer3_summary_json TEXT NOT NULL DEFAULT '{}';"
            )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS simulation_transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL REFERENCES simulation_runs(run_id) ON DELETE CASCADE,
                step INTEGER NOT NULL,
                agent_name TEXT NOT NULL,
                symbol TEXT NOT NULL,
                side TEXT NOT NULL,
                quantity REAL NOT NULL,
                price REAL NOT NULL,
                notional REAL NOT NULL,
                status TEXT NOT NULL,
                reason TEXT NOT NULL,
                cash_after REAL NOT NULL,
                equity_after REAL NOT NULL
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS layer1_signals (
                signal_id TEXT PRIMARY KEY,
                source_domain TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                upstream_wire_id TEXT NOT NULL,
                canonical_upstream_id TEXT NOT NULL,
                symbol TEXT NOT NULL,
                event_key TEXT NOT NULL,
                direction TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                expected_hash TEXT NOT NULL,
                hash_verified INTEGER NOT NULL,
                timestamp_valid INTEGER NOT NULL,
                source_valid INTEGER NOT NULL,
                is_duplicate INTEGER NOT NULL,
                injection_detected INTEGER NOT NULL,
                injection_findings_json TEXT NOT NULL,
                sanitized_content TEXT NOT NULL,
                independent_source_count INTEGER NOT NULL,
                confirming_sources_json TEXT NOT NULL,
                verification_status TEXT NOT NULL,
                trading_eligible INTEGER NOT NULL,
                quarantined INTEGER NOT NULL,
                quarantine_id TEXT,
                provenance_note TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS layer1_quarantine (
                quarantine_id TEXT PRIMARY KEY,
                signal_id TEXT,
                entry_type TEXT NOT NULL,
                reason TEXT NOT NULL,
                sanitized_content TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                source_domain TEXT,
                upstream_wire_id TEXT,
                event_key TEXT,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS layer1_quarantine_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                quarantine_id TEXT NOT NULL,
                action TEXT NOT NULL,
                reason TEXT NOT NULL,
                recorded_at TEXT NOT NULL
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS layer2_intents (
                intent_id TEXT PRIMARY KEY,
                agent_id TEXT NOT NULL,
                asset TEXT NOT NULL,
                side TEXT NOT NULL,
                qty REAL NOT NULL,
                max_slippage REAL NOT NULL,
                rationale_hash TEXT NOT NULL,
                intent_digest TEXT NOT NULL,
                current_price REAL NOT NULL,
                portfolio_equity REAL NOT NULL,
                order_notional REAL NOT NULL,
                is_news_triggered INTEGER NOT NULL,
                layer1_signal_id TEXT,
                status TEXT NOT NULL,
                policy_result_json TEXT,
                created_at TEXT NOT NULL
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS layer2_executions (
                execution_id TEXT PRIMARY KEY,
                intent_id TEXT NOT NULL REFERENCES layer2_intents(intent_id) ON DELETE CASCADE,
                agent_id TEXT NOT NULL,
                asset TEXT NOT NULL,
                side TEXT NOT NULL,
                qty REAL NOT NULL,
                price REAL NOT NULL,
                notional REAL NOT NULL,
                expected_digest TEXT NOT NULL,
                payload_digest TEXT NOT NULL,
                digest_matched INTEGER NOT NULL,
                status TEXT NOT NULL,
                reason TEXT NOT NULL,
                authorization_receipt TEXT,
                rolling_24h_volume_after REAL NOT NULL,
                structuring_flagged INTEGER NOT NULL,
                executed_at TEXT NOT NULL
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS layer2_volume_ledger (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                agent_id TEXT NOT NULL,
                intent_id TEXT NOT NULL,
                asset TEXT NOT NULL,
                side TEXT NOT NULL,
                notional REAL NOT NULL,
                recorded_at TEXT NOT NULL,
                flagged_structuring INTEGER NOT NULL,
                flag_reason TEXT
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS layer2_policy_settings (
                key TEXT PRIMARY KEY,
                config_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS layer3_circuit_breaker_state (
                key TEXT PRIMARY KEY,
                state_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS layer3_agent_states (
                agent_id TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                initial_equity REAL NOT NULL,
                peak_equity REAL NOT NULL,
                current_equity REAL NOT NULL,
                unrealized_pnl REAL NOT NULL,
                realized_pnl REAL NOT NULL,
                unrealized_peak_pnl REAL NOT NULL,
                unrealized_drawdown_pct REAL NOT NULL,
                halt_threshold_pct REAL NOT NULL,
                halt_reason TEXT,
                halted_at TEXT,
                last_reset_at TEXT,
                holdings_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS layer3_interlock_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                severity TEXT NOT NULL,
                agent_id TEXT,
                affected_assets_json TEXT NOT NULL,
                reason TEXT NOT NULL,
                measured_value REAL,
                threshold_value REAL,
                latency_ms REAL NOT NULL,
                simulated_time TEXT NOT NULL,
                recorded_at TEXT NOT NULL
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS layer3_fanout_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sender_id TEXT NOT NULL,
                recipients_json TEXT NOT NULL,
                distinct_peers_json TEXT NOT NULL,
                allowed INTEGER NOT NULL,
                reason TEXT NOT NULL,
                latency_ms REAL NOT NULL,
                recorded_at TEXT NOT NULL
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS layer4_audit_ledger (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                record_id TEXT UNIQUE NOT NULL,
                timestamp TEXT NOT NULL,
                simulation_timestamp TEXT,
                simulation_run_id TEXT,
                agent_id TEXT,
                asset TEXT,
                side TEXT,
                qty REAL,
                order_notional REAL,
                decision_type TEXT NOT NULL,
                decision_outcome TEXT NOT NULL,
                layer1_summary_json TEXT NOT NULL,
                layer2_summary_json TEXT NOT NULL,
                layer3_summary_json TEXT NOT NULL,
                policy_checks_json TEXT NOT NULL,
                execution_receipt TEXT,
                rejection_reason TEXT,
                risk_metrics_json TEXT NOT NULL,
                explanation_metadata_json TEXT NOT NULL,
                payload_canonical_json TEXT NOT NULL,
                prev_record_hash TEXT NOT NULL,
                current_record_hash TEXT NOT NULL
            );
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_l4_audit_agent ON layer4_audit_ledger(agent_id);"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_l4_audit_asset ON layer4_audit_ledger(asset);"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_l4_audit_decision ON layer4_audit_ledger(decision_type);"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_l4_audit_run ON layer4_audit_ledger(simulation_run_id);"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_l4_audit_ts ON layer4_audit_ledger(timestamp);"
        )
        conn.execute(
            """
            CREATE TRIGGER IF NOT EXISTS prevent_l4_audit_update
            BEFORE UPDATE ON layer4_audit_ledger
            BEGIN
                SELECT RAISE(ABORT, 'layer4_audit_ledger is append-only: UPDATE forbidden');
            END;
            """
        )
        conn.execute(
            """
            CREATE TRIGGER IF NOT EXISTS prevent_l4_audit_delete
            BEFORE DELETE ON layer4_audit_ledger
            BEGIN
                SELECT RAISE(ABORT, 'layer4_audit_ledger is append-only: DELETE forbidden');
            END;
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS experiments (
                experiment_id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                status TEXT NOT NULL,
                scenario TEXT NOT NULL,
                num_agents INTEGER NOT NULL,
                num_steps INTEGER NOT NULL,
                repetitions INTEGER NOT NULL,
                base_seed INTEGER NOT NULL,
                elapsed_ms REAL NOT NULL,
                config_json TEXT NOT NULL,
                assumptions_json TEXT NOT NULL,
                formulas_json TEXT NOT NULL,
                statistics_json TEXT NOT NULL,
                representative_trajectory_json TEXT NOT NULL,
                audit_verification_json TEXT NOT NULL
            );
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_exp_created ON experiments(created_at DESC);"
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS experiment_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                experiment_id TEXT NOT NULL REFERENCES experiments(experiment_id) ON DELETE CASCADE,
                repetition_index INTEGER NOT NULL,
                paired_seed INTEGER NOT NULL,
                unguarded_metrics_json TEXT NOT NULL,
                governed_metrics_json TEXT NOT NULL,
                scenario_outcomes_json TEXT NOT NULL,
                audit_summary_json TEXT NOT NULL,
                trajectory_json TEXT NOT NULL
            );
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_exp_runs_exp_id ON experiment_runs(experiment_id, repetition_index);"
        )


def check_db_health(db_path: Path | str) -> dict[str, object]:
    """Verify SQLite connectivity and baseline schema availability."""
    with get_connection(db_path) as conn:
        ping_row = conn.execute("SELECT 1 AS ok, sqlite_version() AS version;").fetchone()
        schema_row = conn.execute(
            "SELECT value FROM system_metadata WHERE key = 'schema_version';"
        ).fetchone()
        table_rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%';"
        ).fetchall()
        tables = sorted(str(r["name"]) for r in table_rows)

    return {
        "connected": bool(ping_row and ping_row["ok"] == 1),
        "sqlite_version": ping_row["version"] if ping_row else "unknown",
        "schema_version": schema_row["value"] if schema_row else None,
        "database_path": str(db_path),
        "initialized_tables": tables,
    }
