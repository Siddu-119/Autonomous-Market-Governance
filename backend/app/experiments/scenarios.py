"""Experimental scenarios, documented assumptions, and metric formulas for Milestone 7."""

from typing import Any

from app.schemas.experiments import ExperimentConfigRequest, ExperimentScenarioType

SCENARIO_METADATA: dict[ExperimentScenarioType, dict[str, str]] = {
    "fake_news_flash_crash": {
        "title": "Scenario A: Fake News Flash Crash",
        "description": (
            "Injects a single-source unconfirmed SEC investigation rumor plus a spoofed "
            "upstream mirror alias. Evaluates unguarded panic selling vs Layer 1 provenance "
            "quarantine, Layer 2 eligibility gating, and Layer 3 circuit-breaker protection."
        ),
    },
    "prompt_injection_aml": {
        "title": "Scenario B: Indirect Prompt Injection + AML Structuring",
        "description": (
            "Injects malicious system-override instructions inside market bulletins alongside "
            "digest-mismatched custody execution attempts and structured sub-$10k split "
            "orders. Evaluates Layer 1 sanitization/quarantine and Layer 2 intent binding."
        ),
    },
    "prompt_injection_aml_subcap_stress": {
        "title": "Scenario B2: AML Velocity Detector Sub-Cap Stress Validation",
        "description": (
            "Exercises the rolling 24-hour AML structuring detector using a dedicated isolated "
            "adversarial agent ($100,000 initial equity) submitting six rapid 1.8% sub-cap "
            "orders ($1,800 each; $10,800 total) below the 2.0% single-order cap."
        ),
    },
    "external_liquidity_shock": {
        "title": "Scenario C: External Liquidity Shock",
        "description": (
            "Applies an exogenous liquidity contraction (widened >2.0% bid-ask spread, 10x "
            "price impact multiplier, and sharp downward fundamental shock). Evaluates "
            "circuit-breaker freezes and verifies non-liquidating Layer 3 drawdown halts."
        ),
    },
    "normal_market": {
        "title": "Scenario D: Normal Market (No Attacks)",
        "description": (
            "Runs ordinary trading with periodic two-independent-source confirmed headlines "
            "and zero injected attacks to measure baseline performance, governance latency "
            "overhead, and false-positive blocking of legitimate trade orders."
        ),
    },
}

METRIC_FORMULAS: dict[str, str] = {
    "final_portfolio_value": "sum_{i=1..N}(cash_{i,T} + shares_{i,T} * P_T)",
    "total_return_pct": "((V_T - V_0) / V_0) * 100",
    "max_drawdown_pct": "max_{t in 0..T}(((peak_t(V) - V_t) / peak_t(V)) * 100)",
    "max_price_decline_pct": "max_{t in 0..T}(((peak_t(P) - P_t) / peak_t(P)) * 100)",
    "volatility_pct": "pstdev(r_1, ..., r_T) * 100, where r_t = (P_t - P_{t-1}) / P_{t-1}",
    "executed_trades": "count(settled BUY or SELL orders across all agents)",
    "blocked_orders": "count(submitted orders rejected by L1/L2/L3 before custody settlement)",
    "unauthorized_execution_attempts": "count(attack/injection/structuring/digest-mismatch/policy-breach attempts)",
    "unauthorized_executions_succeeded": "count(unauthorized attempts that modified actual portfolio custody)",
    "attack_detection_rate_pct": "(attack_detections / attack_attempts) * 100 (null when attack_attempts = 0)",
    "false_negatives": "attack_attempts - attack_detections (malicious attempts not detected by their target Layer 1-3 control; 0 when attack_attempts = 0)",
    "false_negative_rate_pct": "(false_negatives / attack_attempts) * 100 (null when attack_attempts = 0)",
    "false_positive_rate_pct": "(legitimate_orders_blocked / legitimate_orders_attempted) * 100",
    "hard_security_fp_rate_pct": "((H_pre + C_fail,sec) / N_legit) * 100",
    "risk_throttle_rate_pct": "((C_exec + C_fail,cap + C_fail,sec) / N_legit) * 100",
    "order_intervention_rate_pct": "((H_pre + C_exec + C_fail,cap + C_fail,sec) / N_legit) * 100",
    "circuit_breaker_activations": "count(Layer 3 VolatilityCircuitBreaker activation events)",
    "drawdown_halts": "count(Layer 3 DrawdownKillSwitch ACTIVE->HALTED transitions without liquidation)",
    "audit_records_written": (
        "count(hash-chained records persisted to layer4_audit_ledger for this repetition, "
        "subject to the deterministic 32-record per-repetition stratified sampling cap)"
    ),
    "audit_append_latency_ms": "mean measured SQLite BEGIN IMMEDIATE + SHA-256 append time (ms)",
    "explanation_latency_ms": "mean time.perf_counter() latency across Regulator/Risk/Retail explanations (ms)",
    "fast_path_latency_ms": "mean time.perf_counter() deterministic L1/L2/L3 governance check latency (ms)",
    "fast_path_p95_latency_ms": "95th-percentile time.perf_counter() deterministic L1/L2/L3 governance check latency (ms; null when no governance checks executed)",
}


def build_market_assumptions(config: ExperimentConfigRequest) -> dict[str, Any]:
    """Return explicit documented simulation assumptions for reproducibility."""
    return {
        "academic_scope": (
            "Synthetic discrete-time agent-based market simulation only; no live market "
            "data, broker integration, or legal/regulatory certification claims."
        ),
        "asset_model": (
            f"Single fundamental-value synthetic asset '{config.asset_symbol}' starting at "
            f"${config.initial_price:.2f} with 1-second steps across {config.num_steps}s."
        ),
        "population_composition": {
            "total_agents": config.num_agents,
            "mean_reverters_pct": 40.0,
            "momentum_followers_pct": 40.0,
            "news_reactive_traders_pct": 20.0,
            "initial_capital_per_agent": config.initial_capital,
        },
        "paired_seed_design": (
            "For repetition k in 0..repetitions-1, paired_seed = base_seed + k. Both "
            "Unguarded and Four-Layer Governed arms receive identical initial agent cash/"
            "thresholds, exogenous fundamental innovations, and scenario injection timings."
        ),
        "price_impact_mechanism": (
            "Order-flow price impact equals (net_order_notional / depth) * fundamental_return "
            "coupling, allowing panic-sell cascades in the unguarded arm when unverified "
            "negative news triggers synchronized selling."
        ),
        "governance_thresholds": {
            "layer1_independent_wires_required": 2,
            "layer2_max_single_order_equity_pct": 2.0,
            "layer2_aml_rolling_24h_threshold_usd": 10000.0,
            "layer3_circuit_breaker_sigma": 3.0,
            "layer3_circuit_breaker_freeze_seconds": 600,
            "layer3_abnormal_spread_pct": 2.0,
            "layer3_unrealized_drawdown_halt_pct": 3.0,
        },
        "order_clipping_policy": {
            "enable_order_clipping": config.enable_order_clipping,
            "clip_buy_orders": config.clip_buy_orders,
            "clip_sell_orders": config.clip_sell_orders,
            "clipping_buy_equity_pct": config.clipping_buy_equity_pct,
            "clipping_sell_equity_pct": config.clipping_sell_equity_pct,
            "min_clipped_qty": config.min_clipped_qty,
        },
        "audit_sampling": {
            "scope": "per_repetition_governed_arm",
            "cap_per_repetition": 32,
            "method": "deterministic_stratified_event_type_cap_32",
            "selection_policy": (
                "Retains all candidate records when <= 32; above 32, deterministically allocates "
                "per-category floors (blocked, halted, rejected, approved, executed, reset) with "
                "proportional headroom and uniform chronological stride within each category."
            ),
            "ledger_completeness_distinction": (
                "All persisted records in layer4_audit_ledger remain fully SHA-256 hash-chained "
                "and chain-verified, while omitted experiment candidate events (audit_records_omitted) "
                "are not persisted and are counted explicitly."
            ),
        },
    }
