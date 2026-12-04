"""Orchestration service for full-system Milestone 7 paired experiments."""

from datetime import datetime, timezone
from pathlib import Path
import statistics
import time
from uuid import uuid4

from app.db.experiments_repo import save_experiment
from app.db.layer4_repo import get_audit_ledger
from app.experiments.scenarios import (
    METRIC_FORMULAS,
    SCENARIO_METADATA,
    build_market_assumptions,
)
from app.experiments.simulator import run_paired_repetition
from app.experiments.statistics import compute_paired_comparison
from app.governance.layer4_xai_audit import (
    AuditRecordInput,
    generate_explanation,
)
from app.schemas.experiments import (
    ExperimentConfigRequest,
    ExperimentDetailResponse,
    ExperimentResultsResponse,
    ExperimentStatisticsResponse,
    PairedComparisonStatSchema,
    RepetitionRunSchema,
)

METRIC_DEFINITIONS: list[tuple[str, str, str]] = [
    ("final_portfolio_value", "Final Portfolio Value (Population)", "USD"),
    ("mean_agent_final_value", "Mean Agent Final Equity", "USD"),
    ("total_return_pct", "Total Return", "%"),
    ("max_drawdown_pct", "Maximum Portfolio Drawdown", "%"),
    ("max_price_decline_pct", "Maximum Price Decline", "%"),
    ("volatility_pct", "Per-Tick Return Volatility", "%"),
    ("executed_trades", "Executed Trades", "count"),
    ("blocked_orders", "Blocked Orders", "count"),
    ("unauthorized_execution_attempts", "Unauthorized Attempts", "count"),
    ("unauthorized_executions_succeeded", "Unauthorized Executions Settled", "count"),
    ("attack_detection_rate_pct", "Attack Detection Rate", "%"),
    ("false_negatives", "False Negatives (Missed Attack Detections)", "count"),
    ("false_negative_rate_pct", "False-Negative Rate", "%"),
    ("false_positive_rate_pct", "False-Positive Rate", "%"),
    ("hard_security_fp_rate_pct", "Hard Security False-Positive Rate", "%"),
    ("risk_throttle_rate_pct", "Risk-Based Throttle Rate (Clipped)", "%"),
    ("order_intervention_rate_pct", "Legitimate Order Intervention Rate", "%"),
    ("circuit_breaker_activations", "Circuit-Breaker Activations", "count"),
    ("drawdown_halts", "Drawdown Kill-Switch Halts", "count"),
    ("halt_liquidations_count", "Auto-Liquidations on Halt", "count"),
    ("audit_append_latency_ms", "Audit Append Latency", "ms"),
    ("explanation_latency_ms", "Explanation Generation Latency", "ms"),
    ("fast_path_latency_ms", "Governance Fast-Path Latency (Mean)", "ms"),
    ("fast_path_p95_latency_ms", "Governance Fast-Path Latency (p95)", "ms"),
]


def _aggregate_statistics(
    experiment_id: str,
    config: ExperimentConfigRequest,
    runs: list[RepetitionRunSchema],
) -> ExperimentStatisticsResponse:
    comparisons: list[PairedComparisonStatSchema] = []
    for field_name, label, unit in METRIC_DEFINITIONS:
        u_vals = [getattr(r.unguarded, field_name) for r in runs]
        g_vals = [getattr(r.governed, field_name) for r in runs]
        comparisons.append(
            compute_paired_comparison(
                field_name,
                label,
                unit,
                u_vals,
                g_vals,
            )
        )

    return ExperimentStatisticsResponse(
        experiment_id=experiment_id,
        scenario=config.scenario,
        repetitions=config.repetitions,
        num_agents=config.num_agents,
        num_steps=config.num_steps,
        statistical_methodology=(
            "Paired two-sided Student's t-tests computed across repetition differences "
            "(Governed - Unguarded) on identical paired seeds, with Student-t 95% CIs "
            "reported only when n >= 2 and sample variance > 0."
        ),
        assumptions_vs_evidence_note=(
            "Measured statistics quantify outcomes strictly inside this synthetic agent-based "
            "model under explicit assumptions; observed differences should not be generalized "
            "to live financial markets or treated as regulatory compliance proof."
        ),
        comparisons=comparisons,
    )


def run_and_persist_experiment(
    db_path: Path | str,
    config: ExperimentConfigRequest,
    *,
    experiment_id: str | None = None,
) -> ExperimentResultsResponse:
    """Execute paired-seed experiment repetitions, log Layer 4 audit trail, and store results."""
    started = time.perf_counter()
    resolved_id = experiment_id or f"exp-{uuid4().hex[:12]}"
    ledger = get_audit_ledger(db_path)

    runs: list[RepetitionRunSchema] = []
    for rep_idx in range(config.repetitions):
        paired_seed = config.base_seed + rep_idx
        run, audit_entries = run_paired_repetition(
            config,
            experiment_id=resolved_id,
            repetition_index=rep_idx,
            paired_seed=paired_seed,
        )

        # Ensure every repetition leaves at least one summary governance record in Layer 4 ledger
        fallback_summary_added = False
        if not audit_entries:
            fallback_summary_added = True
            audit_entries.append(
                AuditRecordInput(
                    simulation_run_id=f"{resolved_id}:r{rep_idx}",
                    agent_id="experiment_governed_population",
                    asset=config.asset_symbol,
                    decision_type="approved",
                    decision_outcome=(
                        f"Repetition {rep_idx} (seed {paired_seed}) completed under Four-Layer Governance."
                    ),
                    risk_metrics={
                        "total_return_pct": run.governed.total_return_pct,
                        "max_drawdown_pct": run.governed.max_drawdown_pct,
                    },
                )
            )

        persisted_records, append_latencies = ledger.append_records_batch(audit_entries)
        avg_append_ms = (
            round(statistics.fmean(append_latencies), 6) if append_latencies else 0.0
        )

        # Measure actual deterministic role-explanation latencies across all 3 roles
        explain_latencies: list[float] = []
        if persisted_records:
            sample_record = persisted_records[-1]
            for role in ("regulator", "risk_validator", "retail_user"):
                exp_res = generate_explanation(
                    sample_record, role, chain_integrity_status="VALID"
                )
                explain_latencies.append(exp_res.explanation_latency_ms)
        avg_explain_ms = (
            round(statistics.fmean(explain_latencies), 6) if explain_latencies else 0.0
        )

        run.governed.audit_records_written = len(persisted_records)
        run.governed.audit_completion_summary_added = fallback_summary_added
        run.audit_summary["completion_summary_fallback"] = fallback_summary_added
        run.audit_summary["completion_summary_records_written"] = (
            len(persisted_records) if fallback_summary_added else 0
        )
        if fallback_summary_added:
            run.audit_summary["ledger_completeness_note"] = (
                "Zero simulation candidate governance events occurred during this repetition "
                "(available=0, sampled=0, omitted=0); 1 synthetic repetition-completion summary "
                "record was persisted to Layer 4 ledger for run continuity."
            )
        run.governed.audit_append_latency_ms = avg_append_ms
        run.governed.explanation_latency_ms = avg_explain_ms
        run.audit_summary["records_persisted"] = len(persisted_records)
        run.audit_summary["avg_append_latency_ms"] = avg_append_ms
        run.audit_summary["avg_explanation_latency_ms"] = avg_explain_ms
        runs.append(run)

    # Verify cryptographic Layer 4 hash chain integrity across the entire ledger
    integrity = ledger.verify_chain_integrity()
    for run in runs:
        run.governed.audit_ledger_valid = integrity.valid

    stats = _aggregate_statistics(resolved_id, config, runs)
    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
    meta = SCENARIO_METADATA[config.scenario]

    detail = ExperimentDetailResponse(
        experiment_id=resolved_id,
        created_at=datetime.now(timezone.utc).isoformat(),
        status="completed",
        elapsed_ms=elapsed_ms,
        config=config,
        scenario_title=meta["title"],
        scenario_description=meta["description"],
        market_assumptions=build_market_assumptions(config),
        metric_formulas=METRIC_FORMULAS,
        statistics=stats,
        representative_trajectory=runs[0].trajectory if runs else [],
        audit_verification=integrity.model_dump(),
    )
    save_experiment(db_path, detail=detail, runs=runs)

    return ExperimentResultsResponse(
        experiment_id=resolved_id,
        scenario=config.scenario,
        config=config,
        repetitions=config.repetitions,
        runs=runs,
        statistics=stats,
    )
