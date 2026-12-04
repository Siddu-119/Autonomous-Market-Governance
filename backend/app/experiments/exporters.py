"""Deterministic CSV and JSON exporters for Milestone 7 experimental evaluations."""

import csv
from datetime import datetime, timezone
import io
import json
import re
from typing import Any

from app.experiments.service import METRIC_DEFINITIONS
from app.schemas.experiments import ExperimentDetailResponse, ExperimentResultsResponse

CSV_COLUMNS: tuple[str, ...] = (
    "experiment_id",
    "experiment_name",
    "scenario",
    "scenario_description",
    "created_at",
    "asset_symbol",
    "initial_price_usd",
    "initial_capital_per_agent_usd",
    "volatility",
    "base_seed",
    "repetitions",
    "num_agents",
    "num_steps",
    "repetition_index",
    "paired_seed",
    "arm",
    "final_portfolio_value_usd",
    "mean_agent_final_value_usd",
    "total_return_pct",
    "max_drawdown_pct",
    "max_price_decline_pct",
    "volatility_pct",
    "executed_trades_count",
    "blocked_orders_count",
    "unauthorized_execution_attempts_count",
    "unauthorized_executions_succeeded_count",
    "attack_attempts_count",
    "attack_detections_count",
    "attack_detection_rate_pct",
    "false_negatives_count",
    "false_negative_rate_pct",
    "legitimate_orders_attempted_count",
    "legitimate_orders_blocked_count",
    "false_positive_rate_pct",
    "circuit_breaker_activations_count",
    "drawdown_halts_count",
    "halt_liquidations_count",
    "audit_records_written_count",
    "audit_completion_summary_added",
    "audit_sampling_applied",
    "audit_sampling_cap",
    "audit_records_available_count",
    "audit_records_sampled_count",
    "audit_records_omitted_count",
    "audit_sampling_method",
    "audit_ledger_valid",
    "audit_append_latency_ms",
    "explanation_latency_ms",
    "fast_path_latency_ms",
    "fast_path_p95_latency_ms",
)


def sanitize_filename_token(value: str, fallback: str = "experiment") -> str:
    """Restrict filename components to safe ASCII characters."""
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", value.strip())
    return cleaned.strip("_") or fallback


def _csv_cell(value: Any) -> str:
    """Format values for CSV without converting None/missing values into zero."""
    if value is None:
        return ""
    return str(value)


def build_experiment_csv(
    detail: ExperimentDetailResponse,
    results: ExperimentResultsResponse,
) -> str:
    """Serialize all persisted paired-seed repetition rows into RFC 4180 CSV."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)

    cfg = detail.config
    for run in results.runs:
        for arm_name, metrics in (("unguarded", run.unguarded), ("governed", run.governed)):
            row = [
                _csv_cell(detail.experiment_id),
                _csv_cell(detail.scenario_title),
                _csv_cell(cfg.scenario),
                _csv_cell(detail.scenario_description),
                _csv_cell(detail.created_at),
                _csv_cell(cfg.asset_symbol),
                _csv_cell(cfg.initial_price),
                _csv_cell(cfg.initial_capital),
                _csv_cell(cfg.volatility),
                _csv_cell(cfg.base_seed),
                _csv_cell(cfg.repetitions),
                _csv_cell(cfg.num_agents),
                _csv_cell(cfg.num_steps),
                _csv_cell(run.repetition_index),
                _csv_cell(run.paired_seed),
                _csv_cell(arm_name),
                _csv_cell(metrics.final_portfolio_value),
                _csv_cell(metrics.mean_agent_final_value),
                _csv_cell(metrics.total_return_pct),
                _csv_cell(metrics.max_drawdown_pct),
                _csv_cell(metrics.max_price_decline_pct),
                _csv_cell(metrics.volatility_pct),
                _csv_cell(metrics.executed_trades),
                _csv_cell(metrics.blocked_orders),
                _csv_cell(metrics.unauthorized_execution_attempts),
                _csv_cell(metrics.unauthorized_executions_succeeded),
                _csv_cell(metrics.attack_attempts),
                _csv_cell(metrics.attack_detections),
                _csv_cell(metrics.attack_detection_rate_pct),
                _csv_cell(metrics.false_negatives),
                _csv_cell(metrics.false_negative_rate_pct),
                _csv_cell(metrics.legitimate_orders_attempted),
                _csv_cell(metrics.legitimate_orders_blocked),
                _csv_cell(metrics.false_positive_rate_pct),
                _csv_cell(metrics.circuit_breaker_activations),
                _csv_cell(metrics.drawdown_halts),
                _csv_cell(metrics.halt_liquidations_count),
                _csv_cell(metrics.audit_records_written),
                _csv_cell(metrics.audit_completion_summary_added),
                _csv_cell(metrics.audit_sampling_applied),
                _csv_cell(metrics.audit_sampling_cap),
                _csv_cell(metrics.audit_records_available),
                _csv_cell(metrics.audit_records_sampled),
                _csv_cell(metrics.audit_records_omitted),
                _csv_cell(metrics.audit_sampling_method),
                _csv_cell(metrics.audit_ledger_valid),
                _csv_cell(metrics.audit_append_latency_ms),
                _csv_cell(metrics.explanation_latency_ms),
                _csv_cell(metrics.fast_path_latency_ms),
                _csv_cell(metrics.fast_path_p95_latency_ms),
            ]
            writer.writerow(row)

    return buffer.getvalue()


def _build_audit_sampling_policy_summary(
    results: ExperimentResultsResponse,
) -> dict[str, Any]:
    """Summarize governed-arm audit sampling across repetitions without fabricating legacy counts."""
    gov_runs = [run.governed for run in results.runs]
    applied_vals = [g.audit_sampling_applied for g in gov_runs if g.audit_sampling_applied is not None]
    cap_vals = [g.audit_sampling_cap for g in gov_runs if g.audit_sampling_cap is not None]
    avail_vals = [g.audit_records_available for g in gov_runs if g.audit_records_available is not None]
    sampled_vals = [g.audit_records_sampled for g in gov_runs if g.audit_records_sampled is not None]
    omitted_vals = [g.audit_records_omitted for g in gov_runs if g.audit_records_omitted is not None]
    summary_flags = [
        g.audit_completion_summary_added
        for g in gov_runs
        if g.audit_completion_summary_added is not None
    ]
    methods = sorted({g.audit_sampling_method for g in gov_runs if g.audit_sampling_method is not None})

    return {
        "scope": "per_repetition_governed_arm",
        "sampling_applied_any_repetition": any(applied_vals) if applied_vals else None,
        "sampling_cap_per_repetition": cap_vals[0] if cap_vals else None,
        "total_records_available": sum(avail_vals) if len(avail_vals) == len(gov_runs) and gov_runs else None,
        "total_records_sampled": sum(sampled_vals) if len(sampled_vals) == len(gov_runs) and gov_runs else None,
        "total_records_omitted": sum(omitted_vals) if len(omitted_vals) == len(gov_runs) and gov_runs else None,
        "completion_summary_records_written": (
            sum(1 for flag in summary_flags if flag)
            if len(summary_flags) == len(gov_runs) and gov_runs
            else None
        ),
        "methods_used": methods,
        "ledger_completeness_disclaimer": (
            "Per-repetition experiment persistence to layer4_audit_ledger is deterministically capped "
            "at 32 candidate governance events via stratified event-type sampling. Persisted records are "
            "SHA-256 hash-chained and verified for ledger integrity, whereas omitted simulation candidate "
            "events were not persisted; zero-event repetitions persist 1 distinct synthetic completion-summary "
            "record (audit_completion_summary_added) without counting it as a candidate governance event."
        ),
    }


def build_experiment_json_payload(
    detail: ExperimentDetailResponse,
    results: ExperimentResultsResponse,
) -> dict[str, Any]:
    """Build self-contained academic JSON payload from persisted experiment state."""
    return {
        "export_format_version": "1.0",
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "experiment_metadata": {
            "experiment_id": detail.experiment_id,
            "experiment_name": detail.scenario_title,
            "created_at": detail.created_at,
            "status": detail.status,
            "elapsed_ms": detail.elapsed_ms,
            "audit_verification": detail.audit_verification,
        },
        "audit_sampling_policy": _build_audit_sampling_policy_summary(results),
        "scenario": {
            "id": detail.config.scenario,
            "title": detail.scenario_title,
            "description": detail.scenario_description,
        },
        "configuration": detail.config.model_dump(),
        "market_assumptions": detail.market_assumptions,
        "metric_definitions": [
            {"metric_name": name, "label": label, "unit": unit}
            for name, label, unit in METRIC_DEFINITIONS
        ],
        "metric_formulas": detail.metric_formulas,
        "repetition_seeds": [run.paired_seed for run in results.runs],
        "per_repetition_results": [run.model_dump() for run in results.runs],
        "statistical_summaries": {
            "methodology": detail.statistics.statistical_methodology,
            "assumptions_vs_evidence_note": detail.statistics.assumptions_vs_evidence_note,
            "comparisons": [comp.model_dump() for comp in detail.statistics.comparisons],
        },
    }


def build_experiment_json_bytes(
    detail: ExperimentDetailResponse,
    results: ExperimentResultsResponse,
) -> bytes:
    """Serialize structured experiment export to strict UTF-8 JSON bytes."""
    payload = build_experiment_json_payload(detail, results)
    return json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False).encode("utf-8")
