"""SQLite repository for persisting and querying simulation runs."""

import json
from pathlib import Path
from typing import Any

from app.db.sqlite import get_connection
from app.governance.layer3_interlocks import (
    AgentInterlockState,
    InterlockEvent,
    InterlockStatus,
)
from app.schemas.simulation import (
    AgentRunResultSchema,
    MarketStepSchema,
    SimulationConfigRequest,
    SimulationLayer2EventSchema,
    SimulationRunResponse,
    SimulationScenarioEventSchema,
)


def save_simulation_run(db_path: Path | str, run: SimulationRunResponse) -> None:
    """Persist a completed simulation run and its transactions in SQLite."""
    config_json = run.config.model_dump_json()
    assets_json = json.dumps(run.config.assets)
    market_series_json = json.dumps([step.model_dump() for step in run.market_series])
    unguarded_json = run.unguarded.model_dump_json()
    governed_json = run.governed_baseline.model_dump_json()
    layer1_events_json = json.dumps([ev.model_dump() for ev in run.layer1_events])
    layer2_events_json = json.dumps([ev.model_dump() for ev in run.layer2_events])
    layer3_summary_json = json.dumps(
        {
            "layer3_status": run.layer3_status.model_dump() if run.layer3_status else None,
            "layer3_events": [ev.model_dump() for ev in run.layer3_events],
            "layer3_agent_states": [st.model_dump() for st in run.layer3_agent_states],
        }
    )

    all_transactions = [*run.unguarded.transactions, *run.governed_baseline.transactions]

    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO simulation_runs (
                run_id,
                created_at,
                status,
                seed,
                num_steps,
                initial_capital,
                assets_json,
                config_json,
                market_series_json,
                unguarded_result_json,
                governed_result_json,
                layer1_events_json,
                layer2_events_json,
                layer3_summary_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                run.run_id,
                run.created_at,
                run.status,
                run.config.seed,
                run.config.num_steps,
                run.config.initial_capital,
                assets_json,
                config_json,
                market_series_json,
                unguarded_json,
                governed_json,
                layer1_events_json,
                layer2_events_json,
                layer3_summary_json,
            ),
        )

        if all_transactions:
            conn.executemany(
                """
                INSERT INTO simulation_transactions (
                    run_id, step, agent_name, symbol, side, quantity,
                    price, notional, status, reason, cash_after, equity_after
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                [
                    (
                        run.run_id,
                        tx.step,
                        tx.agent_name,
                        tx.symbol,
                        tx.side,
                        tx.quantity,
                        tx.price,
                        tx.notional,
                        tx.status,
                        tx.reason,
                        tx.cash_after,
                        tx.equity_after,
                    )
                    for tx in all_transactions
                ],
            )


def _row_to_run_response(row: Any) -> SimulationRunResponse:
    """Rehydrate a SimulationRunResponse from a simulation_runs SQLite row."""
    raw_layer1 = row["layer1_events_json"] if "layer1_events_json" in row.keys() else "[]"
    raw_layer2 = row["layer2_events_json"] if "layer2_events_json" in row.keys() else "[]"
    raw_layer3 = row["layer3_summary_json"] if "layer3_summary_json" in row.keys() else "{}"
    layer3_dict = json.loads(raw_layer3 or "{}")
    return SimulationRunResponse(
        run_id=row["run_id"],
        created_at=row["created_at"],
        status=row["status"],
        config=SimulationConfigRequest.model_validate_json(row["config_json"]),
        market_series=[
            MarketStepSchema.model_validate(item)
            for item in json.loads(row["market_series_json"])
        ],
        unguarded=AgentRunResultSchema.model_validate_json(row["unguarded_result_json"]),
        governed_baseline=AgentRunResultSchema.model_validate_json(
            row["governed_result_json"]
        ),
        layer1_events=[
            SimulationScenarioEventSchema.model_validate(item)
            for item in json.loads(raw_layer1 or "[]")
        ],
        layer2_events=[
            SimulationLayer2EventSchema.model_validate(item)
            for item in json.loads(raw_layer2 or "[]")
        ],
        layer3_status=(
            InterlockStatus.model_validate(layer3_dict["layer3_status"])
            if layer3_dict.get("layer3_status")
            else None
        ),
        layer3_events=[
            InterlockEvent.model_validate(item)
            for item in layer3_dict.get("layer3_events", [])
        ],
        layer3_agent_states=[
            AgentInterlockState.model_validate(item)
            for item in layer3_dict.get("layer3_agent_states", [])
        ],
    )


def get_simulation_run(
    db_path: Path | str, run_id: str | None = None
) -> SimulationRunResponse | None:
    """Fetch a specific simulation run by ID, or the most recent run if omitted."""
    with get_connection(db_path) as conn:
        if run_id is not None:
            row = conn.execute(
                "SELECT * FROM simulation_runs WHERE run_id = ?;",
                (run_id,),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM simulation_runs ORDER BY rowid DESC LIMIT 1;"
            ).fetchone()

    if row is None:
        return None
    return _row_to_run_response(row)


def get_simulation_summary_stats(db_path: Path | str) -> dict[str, Any]:
    """Return aggregate count and latest run metadata from SQLite."""
    with get_connection(db_path) as conn:
        count_row = conn.execute(
            "SELECT COUNT(*) AS total FROM simulation_runs;"
        ).fetchone()
        latest_row = conn.execute(
            "SELECT run_id, created_at, config_json FROM simulation_runs ORDER BY rowid DESC LIMIT 1;"
        ).fetchone()

    total_runs = int(count_row["total"]) if count_row else 0
    if latest_row is None:
        return {
            "total_runs": total_runs,
            "latest_run_id": None,
            "latest_run_at": None,
            "last_config": None,
        }

    return {
        "total_runs": total_runs,
        "latest_run_id": latest_row["run_id"],
        "latest_run_at": latest_row["created_at"],
        "last_config": SimulationConfigRequest.model_validate_json(
            latest_row["config_json"]
        ),
    }
