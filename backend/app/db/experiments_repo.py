"""SQLite repository helpers for Milestone 7 experimental evaluation runs."""

import json
from pathlib import Path
from typing import Any

from app.db.sqlite import get_connection
from app.experiments.scenarios import SCENARIO_METADATA
from app.schemas.experiments import (
    ArmMetricsSchema,
    ExperimentConfigRequest,
    ExperimentDetailResponse,
    ExperimentListResponse,
    ExperimentResultsResponse,
    ExperimentStatisticsResponse,
    ExperimentSummaryItem,
    RepetitionRunSchema,
    TrajectoryPointSchema,
)


def save_experiment(
    db_path: Path | str,
    *,
    detail: ExperimentDetailResponse,
    runs: list[RepetitionRunSchema],
) -> None:
    """Persist an experiment summary, statistical aggregation, and all raw repetitions."""
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO experiments (
                experiment_id, created_at, status, scenario, num_agents, num_steps,
                repetitions, base_seed, elapsed_ms, config_json, assumptions_json,
                formulas_json, statistics_json, representative_trajectory_json,
                audit_verification_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                detail.experiment_id,
                detail.created_at,
                detail.status,
                detail.config.scenario,
                detail.config.num_agents,
                detail.config.num_steps,
                detail.config.repetitions,
                detail.config.base_seed,
                detail.elapsed_ms,
                detail.config.model_dump_json(),
                json.dumps(detail.market_assumptions, sort_keys=True),
                json.dumps(detail.metric_formulas, sort_keys=True),
                detail.statistics.model_dump_json(),
                json.dumps([pt.model_dump() for pt in detail.representative_trajectory]),
                json.dumps(detail.audit_verification, sort_keys=True),
            ),
        )
        for run in runs:
            conn.execute(
                """
                INSERT INTO experiment_runs (
                    experiment_id, repetition_index, paired_seed,
                    unguarded_metrics_json, governed_metrics_json,
                    scenario_outcomes_json, audit_summary_json, trajectory_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    detail.experiment_id,
                    run.repetition_index,
                    run.paired_seed,
                    run.unguarded.model_dump_json(),
                    run.governed.model_dump_json(),
                    json.dumps(run.scenario_outcomes, sort_keys=True),
                    json.dumps(run.audit_summary, sort_keys=True),
                    json.dumps([pt.model_dump() for pt in run.trajectory]),
                ),
            )


def list_experiments(db_path: Path | str, limit: int = 50) -> ExperimentListResponse:
    """Return recorded experiments ordered from most recent to oldest."""
    with get_connection(db_path) as conn:
        total_row = conn.execute("SELECT COUNT(*) AS cnt FROM experiments;").fetchone()
        rows = conn.execute(
            """
            SELECT experiment_id, created_at, status, scenario, num_agents, num_steps,
                   repetitions, base_seed, elapsed_ms, statistics_json, audit_verification_json
            FROM experiments
            ORDER BY created_at DESC, rowid DESC
            LIMIT ?;
            """,
            (limit,),
        ).fetchall()

    items: list[ExperimentSummaryItem] = []
    for row in rows:
        stats = ExperimentStatisticsResponse.model_validate_json(row["statistics_json"])
        comp_map = {c.metric_name: c for c in stats.comparisons}
        audit_ver = json.loads(row["audit_verification_json"])
        scenario = row["scenario"]
        meta = SCENARIO_METADATA.get(scenario, {"title": scenario})
        items.append(
            ExperimentSummaryItem(
                experiment_id=row["experiment_id"],
                created_at=row["created_at"],
                status=row["status"],
                scenario=scenario,
                scenario_title=meta["title"],
                num_agents=int(row["num_agents"]),
                num_steps=int(row["num_steps"]),
                repetitions=int(row["repetitions"]),
                base_seed=int(row["base_seed"]),
                elapsed_ms=float(row["elapsed_ms"]),
                unguarded_mean_return_pct=(
                    comp_map["total_return_pct"].unguarded.mean
                    if "total_return_pct" in comp_map
                    else None
                ),
                governed_mean_return_pct=(
                    comp_map["total_return_pct"].governed.mean
                    if "total_return_pct" in comp_map
                    else None
                ),
                unguarded_mean_drawdown_pct=(
                    comp_map["max_drawdown_pct"].unguarded.mean
                    if "max_drawdown_pct" in comp_map
                    else None
                ),
                governed_mean_drawdown_pct=(
                    comp_map["max_drawdown_pct"].governed.mean
                    if "max_drawdown_pct" in comp_map
                    else None
                ),
                governed_mean_attack_detection_pct=(
                    comp_map["attack_detection_rate_pct"].governed.mean
                    if "attack_detection_rate_pct" in comp_map
                    else None
                ),
                governed_mean_false_positive_pct=(
                    comp_map["false_positive_rate_pct"].governed.mean
                    if "false_positive_rate_pct" in comp_map
                    else None
                ),
                audit_ledger_valid=bool(audit_ver.get("valid", False)),
            )
        )

    return ExperimentListResponse(
        total=int(total_row["cnt"]) if total_row else 0,
        experiments=items,
    )


def get_experiment_detail(
    db_path: Path | str, experiment_id: str
) -> ExperimentDetailResponse | None:
    """Fetch a saved experiment detail snapshot."""
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM experiments WHERE experiment_id = ?;",
            (experiment_id,),
        ).fetchone()
    if row is None:
        return None
    config = ExperimentConfigRequest.model_validate_json(row["config_json"])
    meta = SCENARIO_METADATA.get(
        config.scenario, {"title": config.scenario, "description": ""}
    )
    traj_raw: list[dict[str, Any]] = json.loads(row["representative_trajectory_json"])
    return ExperimentDetailResponse(
        experiment_id=row["experiment_id"],
        created_at=row["created_at"],
        status=row["status"],
        elapsed_ms=float(row["elapsed_ms"]),
        config=config,
        scenario_title=meta["title"],
        scenario_description=meta["description"],
        market_assumptions=json.loads(row["assumptions_json"]),
        metric_formulas=json.loads(row["formulas_json"]),
        statistics=ExperimentStatisticsResponse.model_validate_json(row["statistics_json"]),
        representative_trajectory=[
            TrajectoryPointSchema.model_validate(pt) for pt in traj_raw
        ],
        audit_verification=json.loads(row["audit_verification_json"]),
    )


def get_experiment_results(
    db_path: Path | str, experiment_id: str
) -> ExperimentResultsResponse | None:
    """Fetch full preserved raw repetition outputs and trajectories for an experiment."""
    detail = get_experiment_detail(db_path, experiment_id)
    if detail is None:
        return None
    with get_connection(db_path) as conn:
        run_rows = conn.execute(
            """
            SELECT * FROM experiment_runs
            WHERE experiment_id = ?
            ORDER BY repetition_index ASC;
            """,
            (experiment_id,),
        ).fetchall()

    runs: list[RepetitionRunSchema] = []
    for r in run_rows:
        traj_raw: list[dict[str, Any]] = json.loads(r["trajectory_json"])
        runs.append(
            RepetitionRunSchema(
                repetition_index=int(r["repetition_index"]),
                paired_seed=int(r["paired_seed"]),
                unguarded=ArmMetricsSchema.model_validate_json(r["unguarded_metrics_json"]),
                governed=ArmMetricsSchema.model_validate_json(r["governed_metrics_json"]),
                scenario_outcomes=json.loads(r["scenario_outcomes_json"]),
                audit_summary=json.loads(r["audit_summary_json"]),
                trajectory=[TrajectoryPointSchema.model_validate(pt) for pt in traj_raw],
            )
        )

    return ExperimentResultsResponse(
        experiment_id=detail.experiment_id,
        scenario=detail.config.scenario,
        config=detail.config,
        repetitions=detail.config.repetitions,
        runs=runs,
        statistics=detail.statistics,
    )
