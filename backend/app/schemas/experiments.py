"""Strict Pydantic v2 schemas for Milestone 7 experimental evaluation."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ExperimentScenarioType = Literal[
    "fake_news_flash_crash",
    "prompt_injection_aml",
    "prompt_injection_aml_subcap_stress",
    "external_liquidity_shock",
    "normal_market",
]


class ExperimentConfigRequest(BaseModel):
    """Configuration snapshot for a reproducible paired-seed experiment."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    scenario: ExperimentScenarioType = Field(default="fake_news_flash_crash")
    num_agents: int = Field(default=200, ge=2, le=500)
    num_steps: int = Field(default=3600, ge=30, le=7200)
    repetitions: int = Field(default=30, ge=1, le=50)
    base_seed: int = Field(default=42, ge=0, le=1_000_000)
    initial_price: float = Field(default=100.0, gt=1.0, le=100_000.0)
    initial_capital: float = Field(default=100_000.0, ge=1000.0, le=10_000_000.0)
    volatility: float = Field(default=0.0004, gt=0.0, le=0.25)
    asset_symbol: str = Field(default="FUND-ALPHA", min_length=2, max_length=20)
    enable_order_clipping: bool = Field(default=False)
    clip_buy_orders: bool = Field(default=True)
    clip_sell_orders: bool = Field(default=False)
    clipping_buy_equity_pct: float | None = Field(default=None, gt=0.0, le=1.0)
    clipping_sell_equity_pct: float | None = Field(default=None, gt=0.0, le=1.0)
    min_clipped_qty: float = Field(default=0.01, gt=0.0)


class ArmMetricsSchema(BaseModel):
    """Measured quantitative outcome metrics for one population arm in one repetition."""

    final_portfolio_value: float
    mean_agent_final_value: float
    total_return_pct: float
    max_drawdown_pct: float
    max_price_decline_pct: float
    volatility_pct: float
    executed_trades: int = Field(ge=0)
    blocked_orders: int = Field(ge=0)
    unauthorized_execution_attempts: int = Field(ge=0)
    unauthorized_executions_succeeded: int = Field(ge=0)
    attack_attempts: int = Field(ge=0)
    attack_detections: int = Field(ge=0)
    attack_detection_rate_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    false_negatives: int = Field(default=0, ge=0)
    false_negative_rate_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    aml_velocity_attempts: int | None = Field(default=None, ge=0)
    aml_velocity_true_positives: int | None = Field(default=None, ge=0)
    aml_velocity_false_negatives: int | None = Field(default=None, ge=0)
    single_order_cap_detections: int | None = Field(default=None, ge=0)
    multi_rule_violations: int | None = Field(default=None, ge=0)
    legitimate_orders_attempted: int = Field(ge=0)
    legitimate_orders_blocked: int = Field(ge=0)
    false_positive_rate_pct: float = Field(ge=0.0, le=100.0)
    legit_unmodified_executed: int | None = Field(default=None, ge=0)
    legit_clipped_executed: int | None = Field(default=None, ge=0)
    legit_clipped_failed_cap: int | None = Field(default=None, ge=0)
    legit_clipped_failed_security: int | None = Field(default=None, ge=0)
    legit_hard_blocked_pre_clip: int | None = Field(default=None, ge=0)
    hard_security_fp_rate_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    risk_throttle_rate_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    order_intervention_rate_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    circuit_breaker_activations: int = Field(ge=0)
    drawdown_halts: int = Field(ge=0)
    halt_liquidations_count: int = Field(ge=0)
    audit_records_written: int = Field(ge=0)
    audit_completion_summary_added: bool | None = None
    audit_sampling_applied: bool | None = None
    audit_sampling_cap: int | None = Field(default=None, ge=1)
    audit_records_available: int | None = Field(default=None, ge=0)
    audit_records_sampled: int | None = Field(default=None, ge=0)
    audit_records_omitted: int | None = Field(default=None, ge=0)
    audit_sampling_method: str | None = None
    audit_ledger_valid: bool
    audit_append_latency_ms: float = Field(ge=0.0)
    explanation_latency_ms: float = Field(ge=0.0)
    fast_path_latency_ms: float = Field(ge=0.0)
    fast_path_p95_latency_ms: float | None = Field(default=None, ge=0.0)

    @model_validator(mode="after")
    def validate_detection_bounds(self) -> "ArmMetricsSchema":
        if self.attack_detections > self.attack_attempts:
            raise ValueError("attack_detections cannot exceed attack_attempts.")
        if self.false_negatives > self.attack_attempts:
            raise ValueError("false_negatives cannot exceed attack_attempts.")
        if self.attack_attempts == 0:
            if self.false_negatives != 0 or self.false_negative_rate_pct is not None:
                raise ValueError(
                    "When attack_attempts == 0, false_negatives must be 0 and false_negative_rate_pct must be None."
                )
        if (
            self.audit_records_available is not None
            and self.audit_records_sampled is not None
            and self.audit_records_omitted is not None
        ):
            if self.audit_records_available != self.audit_records_sampled + self.audit_records_omitted:
                raise ValueError(
                    "audit_records_available must equal audit_records_sampled + audit_records_omitted."
                )
            if self.audit_sampling_cap is not None:
                if self.audit_records_sampled > self.audit_sampling_cap:
                    raise ValueError("audit_records_sampled cannot exceed audit_sampling_cap.")
                if self.audit_sampling_applied is not None:
                    expected_applied = self.audit_records_available > self.audit_sampling_cap
                    if self.audit_sampling_applied != expected_applied:
                        raise ValueError(
                            "audit_sampling_applied must match (audit_records_available > audit_sampling_cap)."
                        )
            if self.audit_completion_summary_added is not None:
                expected_written = self.audit_records_sampled + (
                    1 if self.audit_completion_summary_added else 0
                )
                if self.audit_records_written != expected_written:
                    raise ValueError(
                        "audit_records_written must equal audit_records_sampled plus completion summary record if added."
                    )
        if (
            self.aml_velocity_attempts is not None
            and self.aml_velocity_true_positives is not None
            and self.aml_velocity_false_negatives is not None
        ):
            if (
                self.aml_velocity_true_positives + self.aml_velocity_false_negatives
                != self.aml_velocity_attempts
            ):
                raise ValueError(
                    "aml_velocity_true_positives + aml_velocity_false_negatives must equal aml_velocity_attempts."
                )
        partition_fields = (
            self.legit_unmodified_executed,
            self.legit_clipped_executed,
            self.legit_clipped_failed_cap,
            self.legit_clipped_failed_security,
            self.legit_hard_blocked_pre_clip,
        )
        if all(v is not None for v in partition_fields):
            assert self.legit_unmodified_executed is not None
            assert self.legit_clipped_executed is not None
            assert self.legit_clipped_failed_cap is not None
            assert self.legit_clipped_failed_security is not None
            assert self.legit_hard_blocked_pre_clip is not None
            partition_total = (
                self.legit_unmodified_executed
                + self.legit_clipped_executed
                + self.legit_clipped_failed_cap
                + self.legit_clipped_failed_security
                + self.legit_hard_blocked_pre_clip
            )
            if partition_total != self.legitimate_orders_attempted:
                raise ValueError(
                    "Disjoint legitimate outcome partition must sum to legitimate_orders_attempted."
                )
            if (
                self.legit_clipped_failed_cap
                + self.legit_clipped_failed_security
                + self.legit_hard_blocked_pre_clip
                != self.legitimate_orders_blocked
            ):
                raise ValueError(
                    "Blocked legitimate outcomes (C_fail,cap + C_fail,sec + H_pre) must equal legitimate_orders_blocked."
                )
        return self


class TrajectoryPointSchema(BaseModel):
    """Downsampled paired time-series sample for price, equity, and drawdown plots."""

    step: int
    fundamental_price: float
    unguarded_price: float
    governed_price: float
    unguarded_equity: float
    governed_equity: float
    unguarded_drawdown_pct: float
    governed_drawdown_pct: float


class RepetitionRunSchema(BaseModel):
    """Full preserved outputs for one paired-seed repetition."""

    repetition_index: int
    paired_seed: int
    unguarded: ArmMetricsSchema
    governed: ArmMetricsSchema
    scenario_outcomes: dict[str, Any]
    audit_summary: dict[str, Any]
    trajectory: list[TrajectoryPointSchema] = Field(default_factory=list)


class MetricDistributionSchema(BaseModel):
    """Summary distribution across repeated paired-seed runs."""

    metric_name: str
    unit: str
    n: int
    mean: float | None = None
    std: float | None = None
    median: float | None = None
    minimum: float | None = None
    maximum: float | None = None
    ci_95_lower: float | None = None
    ci_95_upper: float | None = None
    ci_applicable: bool
    ci_note: str


class PairedComparisonStatSchema(BaseModel):
    """Paired statistical comparison between Unguarded and Four-Layer Governed arms."""

    metric_name: str
    label: str
    unit: str
    unguarded: MetricDistributionSchema
    governed: MetricDistributionSchema
    mean_difference: float | None = None
    t_statistic: float | None = None
    degrees_of_freedom: int | None = None
    p_value: float | None = None
    significant_at_05: bool | None = None
    test_note: str


class ExperimentStatisticsResponse(BaseModel):
    """Statistical summary, hypothesis test outputs, and formula definitions."""

    experiment_id: str
    scenario: ExperimentScenarioType
    repetitions: int
    num_agents: int
    num_steps: int
    statistical_methodology: str
    assumptions_vs_evidence_note: str
    comparisons: list[PairedComparisonStatSchema]


class ExperimentSummaryItem(BaseModel):
    """Lightweight summary row for experiment history listings."""

    experiment_id: str
    created_at: str
    status: Literal["completed", "failed"]
    scenario: ExperimentScenarioType
    scenario_title: str
    num_agents: int
    num_steps: int
    repetitions: int
    base_seed: int
    elapsed_ms: float
    unguarded_mean_return_pct: float | None = None
    governed_mean_return_pct: float | None = None
    unguarded_mean_drawdown_pct: float | None = None
    governed_mean_drawdown_pct: float | None = None
    governed_mean_attack_detection_pct: float | None = None
    governed_mean_false_positive_pct: float | None = None
    audit_ledger_valid: bool


class ExperimentListResponse(BaseModel):
    """Paginated list of recorded experiments."""

    total: int
    experiments: list[ExperimentSummaryItem]


class ExperimentDetailResponse(BaseModel):
    """Experiment configuration, assumptions, formulas, and statistical overview."""

    experiment_id: str
    created_at: str
    status: Literal["completed", "failed"]
    elapsed_ms: float
    config: ExperimentConfigRequest
    scenario_title: str
    scenario_description: str
    market_assumptions: dict[str, Any]
    metric_formulas: dict[str, str]
    statistics: ExperimentStatisticsResponse
    representative_trajectory: list[TrajectoryPointSchema]
    audit_verification: dict[str, Any]


class ExperimentResultsResponse(BaseModel):
    """Full preserved raw repetition outputs alongside summary statistics."""

    experiment_id: str
    scenario: ExperimentScenarioType
    config: ExperimentConfigRequest
    repetitions: int
    runs: list[RepetitionRunSchema]
    statistics: ExperimentStatisticsResponse
