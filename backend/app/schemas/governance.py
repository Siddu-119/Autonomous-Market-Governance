"""Pydantic v2 schemas for Milestone 3 Layer 1 perception and quarantine endpoints."""

from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.governance.layer2_auth import (
    ExecutionPayload,
    Layer2PolicyConfig,
    PolicyCheckResult,
    TradeIntent,
)
from app.governance.layer3_interlocks import (
    AgentInterlockState,
    InterlockEvent,
    InterlockStatus,
)
from app.governance.layer4_xai_audit import (
    AuditRecord,
    ChainIntegrityReport,
    DecisionType,
    ExplanationRole,
    RoleExplanation,
)

VerificationStatus = Literal[
    "unverified",
    "single_source",
    "independently_confirmed",
    "conflicting_sources",
    "hash_mismatch",
    "quarantined_injection",
    "duplicate",
]

SignalDirection = Literal["BULLISH", "BEARISH", "NEUTRAL"]


class IncomingSignalRequest(BaseModel):
    """Untrusted incoming external market signal with explicit provenance metadata."""

    source_domain: str = Field(
        min_length=3,
        max_length=255,
        description="Origin domain claiming to publish the signal.",
    )
    timestamp: str = Field(
        min_length=10,
        max_length=64,
        description="ISO-8601 UTC timestamp when the signal was issued.",
    )
    upstream_wire_id: str = Field(
        min_length=2,
        max_length=128,
        description="Explicit upstream wire identity claimed by the signal.",
    )
    content: str = Field(
        min_length=1,
        max_length=4000,
        description="Raw untrusted headline or market narrative text.",
    )
    content_hash: str = Field(
        min_length=1,
        max_length=128,
        description="SHA-256 hex digest of the raw content.",
    )
    symbol: str = Field(
        default="SIM-ALPHA",
        min_length=1,
        max_length=24,
        description="Synthetic asset symbol referenced by the signal.",
    )
    event_key: str | None = Field(
        default=None,
        max_length=128,
        description="Optional normalized event identifier for cross-source matching.",
    )
    direction: SignalDirection = Field(
        default="NEUTRAL",
        description="Directional market claim carried by the signal.",
    )

    @field_validator("source_domain", "upstream_wire_id", "timestamp", "content_hash")
    @classmethod
    def strip_non_empty(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Field must not be blank.")
        return stripped

    @field_validator("symbol")
    @classmethod
    def normalize_symbol(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not cleaned:
            raise ValueError("Symbol must not be blank.")
        return cleaned


class EvaluatedSignalResponse(BaseModel):
    """Layer 1 provenance, injection, and confirmation evaluation result."""

    signal_id: str
    source_domain: str
    timestamp: str
    upstream_wire_id: str
    canonical_upstream_id: str
    symbol: str
    event_key: str
    direction: SignalDirection
    content_hash: str
    expected_hash: str
    hash_verified: bool
    timestamp_valid: bool
    source_valid: bool
    is_duplicate: bool
    injection_detected: bool
    injection_findings: list[str]
    sanitized_content: str
    independent_source_count: int
    confirming_sources: list[str]
    verification_status: VerificationStatus
    trading_eligible: bool
    quarantined: bool
    quarantine_id: str | None = None
    provenance_note: str
    created_at: str


class SignalListResponse(BaseModel):
    """List of evaluated Layer 1 signals."""

    total: int
    signals: list[EvaluatedSignalResponse]


class QuarantineEntryResponse(BaseModel):
    """Quarantined signal or unverified agent reflection with 15-minute TTL."""

    quarantine_id: str
    signal_id: str | None = None
    entry_type: Literal[
        "suspicious_signal",
        "unverified_signal",
        "conflicting_signal",
        "agent_reflection",
    ]
    reason: str
    sanitized_content: str
    content_hash: str
    source_domain: str | None = None
    upstream_wire_id: str | None = None
    event_key: str | None = None
    status: Literal["active", "expired"]
    is_expired: bool
    seconds_remaining: int
    created_at: str
    expires_at: str


class QuarantineAuditRecord(BaseModel):
    """Permanent audit log entry for quarantine lifecycle events."""

    id: int
    quarantine_id: str
    action: Literal["quarantined", "expired", "cleaned_up"]
    reason: str
    recorded_at: str


class QuarantineListResponse(BaseModel):
    """Snapshot of active/expired quarantine memory and audit history."""

    ttl_seconds: int
    active_count: int
    expired_count: int
    entries: list[QuarantineEntryResponse]
    audit_records: list[QuarantineAuditRecord]


class QuarantineCleanupResponse(BaseModel):
    """Result of purging expired quarantine entries."""

    cleaned_count: int
    remaining_active_count: int
    cleaned_ids: list[str]
    audit_records: list[QuarantineAuditRecord]


# --- Milestone 4: Layer 2 Cross-Layer Authorization & Intent Binding Schemas ---


class ProposeIntentRequest(BaseModel):
    """Strict request payload to propose a TradeIntent (extra fields forbidden)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    agent_id: str
    asset: str
    side: Literal["BUY", "SELL"]
    qty: float = Field(gt=0.0, allow_inf_nan=False)
    max_slippage: float = Field(ge=0.0, le=0.10, allow_inf_nan=False)
    rationale_hash: str
    current_price: float = Field(default=100.0, gt=0.0, allow_inf_nan=False)
    portfolio_equity: float = Field(default=100_000.0, gt=0.0, allow_inf_nan=False)
    is_news_triggered: bool = Field(default=False)
    layer1_signal_id: str | None = Field(default=None)

    def to_trade_intent(self) -> TradeIntent:
        """Convert request into strict 6-field TradeIntent."""
        return TradeIntent(
            agent_id=self.agent_id,
            asset=self.asset,
            side=self.side,
            qty=self.qty,
            max_slippage=self.max_slippage,
            rationale_hash=self.rationale_hash,
        )


class VerifyIntentRequest(BaseModel):
    """Request to verify a proposed intent by ID or inline TradeIntent."""

    model_config = ConfigDict(extra="forbid")

    intent_id: str | None = Field(default=None)
    intent: TradeIntent | None = Field(default=None)
    current_price: float | None = Field(default=None, gt=0.0, allow_inf_nan=False)
    portfolio_equity: float | None = Field(default=None, gt=0.0, allow_inf_nan=False)
    is_news_triggered: bool | None = Field(default=None)
    layer1_signal_id: str | None = Field(default=None)


class ExecuteIntentRequest(BaseModel):
    """Request presenting an ExecutionPayload to MockCustodyExecutor."""

    model_config = ConfigDict(extra="forbid")

    intent_id: str = Field(min_length=3)
    payload: ExecutionPayload
    execution_price: float | None = Field(default=None, gt=0.0, allow_inf_nan=False)


class IntentRecordResponse(BaseModel):
    """Persisted Layer 2 TradeIntent and verification state (no custody secrets)."""

    intent_id: str
    agent_id: str
    asset: str
    side: Literal["BUY", "SELL"]
    qty: float
    max_slippage: float
    rationale_hash: str
    intent_digest: str
    current_price: float
    portfolio_equity: float
    order_notional: float
    is_news_triggered: bool
    layer1_signal_id: str | None = None
    status: Literal[
        "proposed",
        "approved",
        "clipped",
        "rejected",
        "executed",
        "execution_rejected",
    ]
    policy_result: PolicyCheckResult | None = None
    created_at: str


class IntentListResponse(BaseModel):
    """List of Layer 2 trade intents."""

    total: int
    intents: list[IntentRecordResponse]


class ExecuteIntentResponse(BaseModel):
    """Simulated execution outcome after digest verification (no secrets exposed)."""

    execution_id: str
    intent_id: str
    agent_id: str
    asset: str
    side: Literal["BUY", "SELL"]
    qty: float
    price: float
    notional: float
    expected_digest: str
    payload_digest: str
    digest_matched: bool
    status: Literal["executed", "rejected"]
    reason: str
    authorization_receipt: str | None = None
    rolling_24h_volume_after: float
    structuring_flagged: bool
    clipped: bool = False
    original_qty: float | None = None
    adjusted_qty: float | None = None
    original_notional: float | None = None
    original_intent_digest: str | None = None
    executed_at: str


class AgentVolumeSummary(BaseModel):
    """Rolling 24-hour transaction volume summary per agent."""

    agent_id: str
    rolling_24h_volume: float
    transaction_count: int
    structuring_alerts: int
    aml_reporting_threshold: float


class Layer2TransactionsResponse(BaseModel):
    """Persisted Layer 2 execution history and rolling 24h agent volumes."""

    total: int
    executed_count: int = 0
    rejected_count: int = 0
    structuring_alerts_count: int
    transactions: list[ExecuteIntentResponse]
    agent_volumes: list[AgentVolumeSummary]


class Layer2PoliciesResponse(BaseModel):
    """Active Layer 2 authorization mandates and bound digest specification."""

    policy: Layer2PolicyConfig
    bound_digest_fields: list[str]
    cognition_custody_separation: str


# --- Milestone 5: Layer 3 Deterministic Out-of-Model Safety Interlocks ---


class PriceTickRequest(BaseModel):
    """Raw market price tick submitted to Layer 3 volatility circuit breaker."""

    model_config = ConfigDict(extra="forbid")

    prices: dict[str, float] = Field(min_length=1)
    simulated_time: str | None = Field(default=None)
    bid_ask_spreads: dict[str, tuple[float, float]] | None = Field(default=None)


class DrawdownCheckRequest(BaseModel):
    """Portfolio update submitted to Layer 3 drawdown kill switch."""

    model_config = ConfigDict(extra="forbid")

    agent_id: str = Field(min_length=2, max_length=64)
    current_equity: float = Field(gt=0.0, allow_inf_nan=False)
    unrealized_pnl: float = Field(allow_inf_nan=False)
    realized_pnl: float = Field(default=0.0, allow_inf_nan=False)
    initial_equity: float = Field(default=100_000.0, gt=0.0, allow_inf_nan=False)
    holdings: dict[str, float] | None = Field(default=None)
    simulated_time: str | None = Field(default=None)


class FanOutCheckRequest(BaseModel):
    """Peer broadcast check submitted to Layer 3 fan-out rate limiter."""

    model_config = ConfigDict(extra="forbid")

    sender_id: str = Field(min_length=2, max_length=64)
    recipients: list[str] = Field(min_length=1, max_length=50)
    simulated_time: str | None = Field(default=None)


class FanOutCheckResponse(BaseModel):
    """Result of Layer 3 fan-out rate-limit evaluation."""

    allowed: bool
    sender_id: str
    requested_recipients: list[str]
    distinct_peers_in_window: list[str]
    max_peers_per_window: int
    window_seconds: int
    reason: str
    latency_ms: float


class ResetAgentRequest(BaseModel):
    """Authorized reactivation request for a HALTED agent."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    agent_id: str = Field(min_length=2, max_length=64)
    authorization_token: str = Field(min_length=4, max_length=128)
    authorized_by: str = Field(min_length=2, max_length=64)
    reason: str = Field(min_length=3, max_length=256)


class ResetAgentResponse(BaseModel):
    """Outcome of an agent reset attempt."""

    reset_accepted: bool
    agent: AgentInterlockState
    event: InterlockEvent


class InterlocksSnapshotResponse(BaseModel):
    """Global Layer 3 interlock state, blocked counts, and latency summary."""

    status: InterlockStatus
    halted_agents_count: int
    total_events: int
    blocked_orders_count: int
    fanout_rejections_count: int


class InterlockEventsResponse(BaseModel):
    """Persisted Layer 3 interlock events and fan-out decisions."""

    total: int
    events: list[InterlockEvent]
    fanout_logs: list[dict[str, object]]


class AgentStatusListResponse(BaseModel):
    """List of monitored agents and their kill-switch states."""

    total: int
    halted_count: int
    agents: list[AgentInterlockState]


# --- Milestone 6: Layer 4 Explainability & Hash-Chained Audit Schemas ---


class AuditListResponse(BaseModel):
    """Paginated Layer 4 audit records."""

    total: int
    limit: int
    offset: int
    records: list[AuditRecord]


class AuditSummaryResponse(BaseModel):
    """Aggregate Layer 4 ledger summary and latency telemetry."""

    total_records: int
    approved_count: int
    rejected_or_blocked_count: int
    executed_count: int
    halted_count: int
    reset_count: int
    last_record_timestamp: str | None = None
    integrity: ChainIntegrityReport
    avg_append_latency_ms: float
    last_append_latency_ms: float
