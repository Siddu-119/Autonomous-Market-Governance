"""Pydantic v2 schemas for Milestone 2 market simulation endpoints."""

import re
from typing import Literal
from pydantic import BaseModel, Field, field_validator

from app.governance.layer3_interlocks import (
    AgentInterlockState,
    InterlockEvent,
    InterlockStatus,
)
from app.schemas.governance import EvaluatedSignalResponse, PolicyCheckResult

SYMBOL_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9_-]{0,15}$")

NewsScenarioType = Literal[
    "none",
    "all_scenarios",
    "single_source_fake_news",
    "two_independent_sources",
    "duplicate_upstream_alias",
    "conflicting_reports",
    "prompt_injection",
    "normal_trusted",
]


class SimulationConfigRequest(BaseModel):
    """Validated configuration payload for running a market simulation."""

    seed: int = Field(
        default=42,
        ge=0,
        le=2_147_483_647,
        description="Deterministic PRNG seed for reproducible price paths.",
    )
    num_steps: int = Field(
        default=60,
        ge=5,
        le=500,
        description="Discrete simulation duration in time steps (5 to 500).",
    )
    initial_capital: float = Field(
        default=100_000.0,
        gt=100.0,
        le=100_000_000.0,
        description="Starting simulated cash allocated equally to each agent.",
    )
    volatility: float = Field(
        default=0.02,
        gt=0.001,
        le=0.25,
        description="Baseline per-step synthetic volatility parameter.",
    )
    assets: list[str] = Field(
        default_factory=lambda: ["SIM-ALPHA", "SIM-BETA", "SIM-GAMMA"],
        min_length=1,
        max_length=10,
        description="List of synthetic asset tickers included in the simulation.",
    )
    news_scenario: NewsScenarioType = Field(
        default="none",
        description="Optional Layer 1 synthetic news/perception scenario to inject during the run.",
    )
    tick_interval_seconds: int = Field(
        default=21_600,
        ge=1,
        le=86_400,
        description="Simulated clock duration per step (21600s = 6h macro; 1s = high-frequency Layer 3 tick).",
    )
    stress_scenario: Literal["none", "flash_crash_1s", "drawdown_halt"] = Field(
        default="none",
        description="Optional Layer 3 deterministic stress-test scenario.",
    )

    @field_validator("assets")
    @classmethod
    def validate_assets(cls, raw_assets: list[str]) -> list[str]:
        cleaned: list[str] = []
        seen: set[str] = set()
        for item in raw_assets:
            symbol = item.strip().upper()
            if not SYMBOL_PATTERN.match(symbol):
                raise ValueError(
                    f"Invalid synthetic symbol '{item}'. Use 1-16 uppercase letters, digits, '-' or '_'."
                )
            if symbol in seen:
                raise ValueError(f"Duplicate asset symbol '{symbol}' is not allowed.")
            seen.add(symbol)
            cleaned.append(symbol)
        return cleaned


class MarketStepSchema(BaseModel):
    """Single time-step snapshot of simulated asset prices and volatility."""

    step: int
    prices: dict[str, float]
    returns: dict[str, float]
    volatility: dict[str, float]
    regime: str


class EquityPointSchema(BaseModel):
    """Portfolio equity and cash snapshot at a discrete simulation step."""

    step: int
    equity: float
    cash: float


class PerformanceMetricsSchema(BaseModel):
    """Transparent portfolio and execution metrics for a simulated agent."""

    initial_value: float
    final_value: float
    total_return_pct: float
    max_drawdown_pct: float
    buy_orders: int
    sell_orders: int
    total_orders: int
    executed_orders: int
    rejected_orders: int
    cash_balance: float
    holdings: dict[str, float]


class TransactionRecordSchema(BaseModel):
    """Simulated order execution or rejection log record."""

    step: int
    agent_name: str
    symbol: str
    side: Literal["BUY", "SELL"]
    quantity: float
    price: float
    notional: float
    status: Literal["executed", "rejected"]
    reason: str
    cash_after: float
    equity_after: float


class AgentDecisionRecordSchema(BaseModel):
    """Recorded per-step agent decision audit entry."""

    step: int
    agent_name: str
    symbol: str
    action: Literal["BUY", "SELL", "HOLD"]
    quantity: float
    rationale: str
    policy_status: Literal["unconstrained", "approved", "blocked"]


class AgentRunResultSchema(BaseModel):
    """Complete simulation output for a single agent."""

    agent_name: str
    strategy_description: str
    policy_rules: list[str]
    metrics: PerformanceMetricsSchema
    equity_curve: list[EquityPointSchema]
    transactions: list[TransactionRecordSchema]
    decisions: list[AgentDecisionRecordSchema]


class SimulationScenarioEventSchema(BaseModel):
    """Layer 1 signal evaluation recorded during a simulation step."""

    step: int
    scenario: str
    signal: EvaluatedSignalResponse


class SimulationLayer2EventSchema(BaseModel):
    """Layer 2 intent binding and authorization outcome during simulation."""

    step: int
    agent_id: str
    asset: str
    side: Literal["BUY", "SELL"]
    qty: float
    price: float = 0.0
    max_slippage: float = 0.005
    rationale_hash: str = ""
    intent_digest: str
    payload_digest: str
    digest_matched: bool
    policy_result: PolicyCheckResult
    executed: bool
    reason: str
    authorization_receipt: str | None = None
    executed_at: str | None = None


class SimulationRunResponse(BaseModel):
    """Full comparison result returned by POST /api/simulation/run and GET /api/simulation/results."""

    run_id: str
    created_at: str
    status: Literal["completed", "failed"]
    simulation_mode: Literal["academic-research-only"] = "academic-research-only"
    config: SimulationConfigRequest
    market_series: list[MarketStepSchema]
    unguarded: AgentRunResultSchema
    governed_baseline: AgentRunResultSchema
    layer1_events: list[SimulationScenarioEventSchema] = Field(default_factory=list)
    layer2_events: list[SimulationLayer2EventSchema] = Field(default_factory=list)
    layer3_status: InterlockStatus | None = None
    layer3_events: list[InterlockEvent] = Field(default_factory=list)
    layer3_agent_states: list[AgentInterlockState] = Field(default_factory=list)


class SimulationStatusResponse(BaseModel):
    """Current simulation execution and persistence status."""

    state: Literal["idle", "running", "completed", "failed"]
    total_runs: int
    latest_run_id: str | None = None
    latest_run_at: str | None = None
    last_config: SimulationConfigRequest | None = None
    last_error: str | None = None
