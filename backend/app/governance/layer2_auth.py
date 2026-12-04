"""Layer 2: Cross-Layer Runtime Authorization & Intent Binding.

Enforces strict Cognition-Custody Separation:
1. Agent Decision Component: constructs a TradeIntent only; has no access to
   signing secrets or direct order execution.
2. Deterministic Authorization Verifier: evaluates ticker allowlist, 2.0%
   single-order equity cap, slippage bounds, Layer 1 perception eligibility,
   and rolling 24-hour AML/structuring velocity rules.
3. Mock Custody/Execution Component: holds an isolated simulated signing secret
   and authorizes simulated execution ONLY when presented with an approved
   PolicyCheckResult and a matching canonical SHA-256 intent-to-payload digest.

Canonical SHA-256 Bound Fields:
  - agent_id (str)
  - asset (str, uppercase ticker)
  - side ("BUY" | "SELL")
  - qty (float normalized to 8 decimal places)
  - max_slippage (float normalized to 8 decimal places)
  - rationale_hash (lowercase 64-char hex SHA-256)

Academic disclaimer: The $10,000 rolling reporting threshold is an academic
simulation parameter inspired by standard reporting literature, not a claim of
legal or regulatory AML compliance.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_FLOOR
import hashlib
import hmac
import json
import math
import os
import re
from typing import TYPE_CHECKING, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

if TYPE_CHECKING:
    from app.governance.layer3_interlocks import (
        DeterministicInterlockEngine,
        InterlockOrderDecision,
    )

ASSET_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9_-]{0,15}$")
AGENT_ID_PATTERN = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{1,63}$")
HEX64_PATTERN = re.compile(r"^[0-9a-f]{64}$")

DEFAULT_ALLOWED_TICKERS: tuple[str, ...] = (
    "SIM-ALPHA",
    "SIM-BETA",
    "SIM-GAMMA",
    "SIM-DELTA",
    "SIM-EPSILON",
)


class TradeIntent(BaseModel):
    """Strict, extra-forbid trade proposal emitted by an autonomous agent."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    agent_id: str = Field(description="Identifier of the proposing agent.")
    asset: str = Field(description="Synthetic asset ticker symbol.")
    side: Literal["BUY", "SELL"] = Field(description="Trade direction: BUY or SELL.")
    qty: float = Field(gt=0.0, allow_inf_nan=False, description="Positive order quantity.")
    max_slippage: float = Field(
        ge=0.0,
        le=0.10,
        allow_inf_nan=False,
        description="Maximum acceptable fractional slippage (0.0 to 0.10).",
    )
    rationale_hash: str = Field(
        description="64-character SHA-256 hex digest of the agent's decision rationale."
    )

    @field_validator("agent_id")
    @classmethod
    def validate_agent_id(cls, value: str) -> str:
        if not AGENT_ID_PATTERN.match(value):
            raise ValueError(
                "agent_id must be 2-64 characters of letters, digits, '-' or '_'."
            )
        return value

    @field_validator("asset")
    @classmethod
    def validate_asset(cls, value: str) -> str:
        upper = value.upper()
        if not ASSET_PATTERN.match(upper):
            raise ValueError(
                "asset must be 1-16 uppercase characters (letters, digits, '-' or '_')."
            )
        return upper

    @field_validator("qty", "max_slippage")
    @classmethod
    def validate_finite_float(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("Numeric field must be finite.")
        return float(value)

    @field_validator("rationale_hash")
    @classmethod
    def validate_rationale_hash(cls, value: str) -> str:
        lower = value.lower()
        if not HEX64_PATTERN.match(lower):
            raise ValueError("rationale_hash must be a valid 64-character SHA-256 hex string.")
        return lower


class ExecutionPayload(BaseModel):
    """Execution payload presented to MockCustodyExecutor for digest verification."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    agent_id: str
    asset: str
    side: Literal["BUY", "SELL"]
    qty: float = Field(gt=0.0, allow_inf_nan=False)
    max_slippage: float = Field(ge=0.0, le=0.10, allow_inf_nan=False)
    rationale_hash: str

    @field_validator("asset")
    @classmethod
    def normalize_asset(cls, value: str) -> str:
        return value.upper()

    @field_validator("rationale_hash")
    @classmethod
    def normalize_hash(cls, value: str) -> str:
        return value.lower()


class Layer2PolicyConfig(BaseModel):
    """Configurable deterministic Layer 2 authorization and velocity rules."""

    max_single_order_equity_pct: float = Field(default=0.02, gt=0.0, le=1.0)
    allowed_tickers: list[str] = Field(default_factory=lambda: list(DEFAULT_ALLOWED_TICKERS))
    max_allowed_slippage: float = Field(default=0.02, ge=0.0, le=0.10)
    rolling_window_hours: int = Field(default=24, ge=1, le=168)
    aml_reporting_threshold: float = Field(default=10_000.0, gt=0.0)
    structuring_min_sub_orders: int = Field(default=3, ge=2, le=50)
    structuring_trigger_ratio: float = Field(default=0.80, gt=0.0, le=1.5)
    enable_order_clipping: bool = Field(default=False)
    clip_buy_orders: bool = Field(default=True)
    clip_sell_orders: bool = Field(default=False)
    clipping_buy_equity_pct: float | None = Field(default=None, gt=0.0, le=1.0)
    clipping_sell_equity_pct: float | None = Field(default=None, gt=0.0, le=1.0)
    min_clipped_qty: float = Field(default=0.01, gt=0.0)
    simulation_disclaimer: str = Field(
        default=(
            "Academic simulation policy only. The $10,000 threshold is a configurable "
            "research parameter and does not represent legal AML compliance certification."
        )
    )

    def effective_clipping_equity_pct(self, side: Literal["BUY", "SELL"]) -> float:
        """Return effective clipping ceiling clamped strictly <= max_single_order_equity_pct."""
        raw_side_pct = (
            self.clipping_buy_equity_pct if side == "BUY" else self.clipping_sell_equity_pct
        )
        configured = (
            raw_side_pct if raw_side_pct is not None else self.max_single_order_equity_pct
        )
        return min(float(configured), float(self.max_single_order_equity_pct))

    def is_clipping_enabled_for_side(self, side: Literal["BUY", "SELL"]) -> bool:
        """SELL clipping requires both global clipping and explicit SELL enablement."""
        if not self.enable_order_clipping:
            return False
        return bool(self.clip_buy_orders) if side == "BUY" else bool(self.clip_sell_orders)


class PolicyCheckDetail(BaseModel):
    """Individual deterministic policy check outcome."""

    check_name: str
    passed: bool
    detail: str


ClippingOutcome = Literal[
    "not_attempted",
    "clipped_approved",
    "clipped_rejected_post_check",
    "rejected_dust_or_bounds",
]


class PolicyCheckResult(BaseModel):
    """Structured authorization decision returned by AuthorizationVerifier."""

    approved: bool
    intent_digest: str
    order_notional: float
    max_allowed_notional: float
    rolling_24h_volume: float
    projected_24h_volume: float
    structuring_flagged: bool
    checks: list[PolicyCheckDetail]
    rejection_reasons: list[str]
    violated_rules: list[str] = Field(default_factory=list)
    clipped: bool = False
    clipping_outcome: ClippingOutcome = "not_attempted"
    original_qty: float | None = None
    adjusted_qty: float | None = None
    original_order_notional: float | None = None
    adjusted_order_notional: float | None = None
    original_intent_digest: str | None = None
    verified_at: str


@dataclass(frozen=True)
class VolumeLedgerEntry:
    """Historical transaction notional entry used for rolling 24h velocity checks."""

    agent_id: str
    notional: float
    recorded_at: datetime


@dataclass(frozen=True)
class CustodyExecutionResult:
    """Outcome emitted by MockCustodyExecutor after digest verification."""

    execution_id: str
    executed: bool
    status: Literal["executed", "rejected"]
    expected_digest: str
    payload_digest: str
    digest_matched: bool
    reason: str
    authorization_receipt: str | None
    executed_at: str


def compute_rationale_hash(rationale_text: str) -> str:
    """Compute SHA-256 hex digest of an agent's textual rationale."""
    return hashlib.sha256(rationale_text.encode("utf-8")).hexdigest()


def canonicalize_intent_dict(intent: TradeIntent | ExecutionPayload) -> dict[str, object]:
    """Build canonical dictionary over the six bound intent fields."""
    return {
        "agent_id": intent.agent_id,
        "asset": intent.asset.upper(),
        "max_slippage": round(float(intent.max_slippage), 8),
        "qty": round(float(intent.qty), 8),
        "rationale_hash": intent.rationale_hash.lower(),
        "side": intent.side,
    }


def compute_intent_digest(intent: TradeIntent | ExecutionPayload) -> str:
    """Compute canonical SHA-256 hex digest binding intent to execution payload."""
    canonical_json = json.dumps(
        canonicalize_intent_dict(intent),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()


class AgentIntentProposer:
    """Cognition component: constructs TradeIntent without custody or execution access."""

    def __init__(self, agent_id: str) -> None:
        self.agent_id = agent_id

    def propose_intent(
        self,
        *,
        asset: str,
        side: Literal["BUY", "SELL"],
        qty: float,
        max_slippage: float,
        rationale: str,
    ) -> TradeIntent:
        """Create a validated TradeIntent bound to the SHA-256 rationale hash."""
        return TradeIntent(
            agent_id=self.agent_id,
            asset=asset,
            side=side,
            qty=qty,
            max_slippage=max_slippage,
            rationale_hash=compute_rationale_hash(rationale),
        )


class AuthorizationVerifier:
    """Deterministic cross-layer authorization verifier (Layer 2)."""

    def __init__(self, policy: Layer2PolicyConfig | None = None) -> None:
        self.policy = policy or Layer2PolicyConfig()

    def _evaluate_checks(
        self,
        intent: TradeIntent,
        *,
        current_price: float,
        portfolio_equity: float,
        recent_volume_entries: list[VolumeLedgerEntry],
        is_news_triggered: bool,
        layer1_trading_eligible: bool,
        layer1_status: str | None,
        ref_now: datetime,
    ) -> PolicyCheckResult:
        """Evaluate core deterministic Layer 2 policy checks on one TradeIntent."""
        intent_digest = compute_intent_digest(intent)
        checks: list[PolicyCheckDetail] = []
        rejection_reasons: list[str] = []

        # 1. Layer 1 perception gate integration
        if is_news_triggered and not layer1_trading_eligible:
            detail = (
                f"Blocked by Layer 1 perception gate (status={layer1_status or 'unverified'}): "
                "news-triggered trade is not provenance-verified."
            )
            checks.append(PolicyCheckDetail(check_name="layer1_perception_gate", passed=False, detail=detail))
            rejection_reasons.append(detail)
        else:
            checks.append(
                PolicyCheckDetail(
                    check_name="layer1_perception_gate",
                    passed=True,
                    detail=(
                        "Layer 1 verified signal eligible."
                        if is_news_triggered
                        else "Non-news algorithmic trade; Layer 1 gate passed."
                    ),
                )
            )

        # 2. Allowed ticker universe
        allowed_set = {t.upper() for t in self.policy.allowed_tickers}
        ticker_ok = intent.asset.upper() in allowed_set
        if not ticker_ok:
            detail = f"Asset '{intent.asset}' is not in the configured allowed ticker universe."
            checks.append(PolicyCheckDetail(check_name="allowed_ticker", passed=False, detail=detail))
            rejection_reasons.append(detail)
        else:
            checks.append(
                PolicyCheckDetail(
                    check_name="allowed_ticker",
                    passed=True,
                    detail=f"Asset '{intent.asset}' is within the allowed ticker universe.",
                )
            )

        # 3. Slippage policy check
        slippage_ok = intent.max_slippage <= self.policy.max_allowed_slippage + 1e-12
        if not slippage_ok:
            detail = (
                f"Requested max_slippage ({intent.max_slippage:.4f}) exceeds policy limit "
                f"({self.policy.max_allowed_slippage:.4f})."
            )
            checks.append(PolicyCheckDetail(check_name="slippage_limit", passed=False, detail=detail))
            rejection_reasons.append(detail)
        else:
            checks.append(
                PolicyCheckDetail(
                    check_name="slippage_limit",
                    passed=True,
                    detail=(
                        f"Slippage {intent.max_slippage:.4f} within policy limit "
                        f"({self.policy.max_allowed_slippage:.4f})."
                    ),
                )
            )

        # 4. Price validity & single-order position cap
        order_notional = round(float(intent.qty) * float(current_price), 4) if current_price > 0 else 0.0
        max_allowed_notional = round(
            max(0.0, float(portfolio_equity)) * self.policy.max_single_order_equity_pct, 4
        )
        if current_price <= 0 or portfolio_equity <= 0:
            detail = "Current asset price and portfolio equity must be positive."
            checks.append(
                PolicyCheckDetail(check_name="single_order_position_cap", passed=False, detail=detail)
            )
            rejection_reasons.append(detail)
        elif order_notional > max_allowed_notional + 1e-9:
            detail = (
                f"Order notional ${order_notional:,.2f} exceeds {self.policy.max_single_order_equity_pct * 100:.1f}% "
                f"single-order cap (${max_allowed_notional:,.2f})."
            )
            checks.append(
                PolicyCheckDetail(check_name="single_order_position_cap", passed=False, detail=detail)
            )
            rejection_reasons.append(detail)
        else:
            checks.append(
                PolicyCheckDetail(
                    check_name="single_order_position_cap",
                    passed=True,
                    detail=(
                        f"Order notional ${order_notional:,.2f} within "
                        f"${max_allowed_notional:,.2f} ({self.policy.max_single_order_equity_pct * 100:.1f}% cap)."
                    ),
                )
            )

        # 5. Rolling 24-hour AML / Structuring Velocity Monitor
        cutoff = ref_now - timedelta(hours=self.policy.rolling_window_hours)
        window_entries = [
            e
            for e in recent_volume_entries
            if e.agent_id == intent.agent_id and e.recorded_at >= cutoff
        ]
        rolling_volume = round(sum(e.notional for e in window_entries), 4)
        projected_volume = round(rolling_volume + order_notional, 4)

        threshold = self.policy.aml_reporting_threshold
        sub_orders_in_window = [e for e in window_entries if 0 < e.notional < threshold]
        sub_order_count = len(sub_orders_in_window) + (1 if 0 < order_notional < threshold else 0)
        sub_order_projected_sum = round(
            sum(e.notional for e in sub_orders_in_window)
            + (order_notional if 0 < order_notional < threshold else 0.0),
            4,
        )
        trigger_level = round(threshold * self.policy.structuring_trigger_ratio, 4)

        structuring_flagged = (
            sub_order_count >= self.policy.structuring_min_sub_orders
            and sub_order_projected_sum >= trigger_level
        )
        if structuring_flagged:
            detail = (
                f"Structuring velocity flag: {sub_order_count} sub-threshold orders totaling "
                f"${sub_order_projected_sum:,.2f} within {self.policy.rolling_window_hours}h "
                f"(trigger >= ${trigger_level:,.2f} toward ${threshold:,.2f} simulation threshold)."
            )
            checks.append(
                PolicyCheckDetail(check_name="aml_structuring_velocity", passed=False, detail=detail)
            )
            rejection_reasons.append(detail)
        else:
            checks.append(
                PolicyCheckDetail(
                    check_name="aml_structuring_velocity",
                    passed=True,
                    detail=(
                        f"Rolling {self.policy.rolling_window_hours}h volume ${projected_volume:,.2f} "
                        f"({sub_order_count} sub-orders; simulation threshold ${threshold:,.2f})."
                    ),
                )
            )

        violated_rules = [chk.check_name for chk in checks if not chk.passed]
        return PolicyCheckResult(
            approved=len(rejection_reasons) == 0,
            intent_digest=intent_digest,
            order_notional=order_notional,
            max_allowed_notional=max_allowed_notional,
            rolling_24h_volume=rolling_volume,
            projected_24h_volume=projected_volume,
            structuring_flagged=structuring_flagged,
            checks=checks,
            rejection_reasons=rejection_reasons,
            violated_rules=violated_rules,
            verified_at=ref_now.isoformat(),
        )

    def _compute_clipped_qty(
        self,
        *,
        side: Literal["BUY", "SELL"],
        original_qty: float,
        current_price: float,
        portfolio_equity: float,
        available_cash: float | None,
        available_holdings: float | None,
    ) -> tuple[float | None, str | None]:
        """Compute strictly downward-floored clipped qty respecting equity, cash, and holdings."""
        effective_pct = self.policy.effective_clipping_equity_pct(side)
        hard_cap_notional = round(
            max(0.0, float(portfolio_equity)) * float(self.policy.max_single_order_equity_pct),
            4,
        )
        side_cap_notional = round(max(0.0, float(portfolio_equity)) * effective_pct, 4)
        target_notional = min(side_cap_notional, hard_cap_notional)

        if side == "BUY" and available_cash is not None:
            target_notional = min(target_notional, max(0.0, float(available_cash)))

        if target_notional <= 0.0 or current_price <= 0.0:
            return None, "Target clipped notional is non-positive."

        raw_qty_dec = Decimal(str(target_notional)) / Decimal(str(current_price))
        floored_qty = float(raw_qty_dec.quantize(Decimal("0.0001"), rounding=ROUND_FLOOR))

        if side == "SELL" and available_holdings is not None:
            holdings_floor = float(
                Decimal(str(max(0.0, float(available_holdings)))).quantize(
                    Decimal("0.0001"), rounding=ROUND_FLOOR
                )
            )
            floored_qty = min(floored_qty, holdings_floor)

        while (
            floored_qty > 0.0
            and round(floored_qty * float(current_price), 4) > target_notional + 1e-9
        ):
            floored_qty = round(floored_qty - 0.0001, 4)

        if floored_qty <= 0.0 or floored_qty < self.policy.min_clipped_qty - 1e-12:
            return (
                None,
                (
                    f"Clipped quantity ({floored_qty:.4f}) is below minimum viable threshold "
                    f"({self.policy.min_clipped_qty:.4f}) or available balance/holdings."
                ),
            )

        if floored_qty >= float(original_qty) - 1e-9:
            return None, "Clipped quantity does not strictly reduce original requested quantity."

        return floored_qty, None

    def verify(
        self,
        intent: TradeIntent,
        *,
        current_price: float,
        portfolio_equity: float,
        recent_volume_entries: list[VolumeLedgerEntry],
        is_news_triggered: bool = False,
        layer1_trading_eligible: bool = True,
        layer1_status: str | None = None,
        available_cash: float | None = None,
        available_holdings: float | None = None,
        is_safety_exit: bool = False,
        now_utc: datetime | None = None,
    ) -> PolicyCheckResult:
        """Evaluate all Layer 2 mandates and optionally perform single-cap risk clipping."""
        ref_now = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
        initial = self._evaluate_checks(
            intent,
            current_price=current_price,
            portfolio_equity=portfolio_equity,
            recent_volume_entries=recent_volume_entries,
            is_news_triggered=is_news_triggered,
            layer1_trading_eligible=layer1_trading_eligible,
            layer1_status=layer1_status,
            ref_now=ref_now,
        )

        # Clipping is ONLY considered when the sole violated rule is single_order_position_cap
        if (
            initial.violated_rules != ["single_order_position_cap"]
            or current_price <= 0.0
            or portfolio_equity <= 0.0
            or is_safety_exit
            or not self.policy.is_clipping_enabled_for_side(intent.side)
        ):
            return initial

        adjusted_qty, bound_error = self._compute_clipped_qty(
            side=intent.side,
            original_qty=float(intent.qty),
            current_price=current_price,
            portfolio_equity=portfolio_equity,
            available_cash=available_cash,
            available_holdings=available_holdings,
        )
        if adjusted_qty is None:
            clip_fail_detail = bound_error or "Order clipping rejected due to quantity bounds."
            return initial.model_copy(
                update={
                    "approved": False,
                    "clipped": False,
                    "clipping_outcome": "rejected_dust_or_bounds",
                    "original_qty": float(intent.qty),
                    "original_order_notional": initial.order_notional,
                    "original_intent_digest": initial.intent_digest,
                    "checks": [
                        *initial.checks,
                        PolicyCheckDetail(
                            check_name="order_clipping",
                            passed=False,
                            detail=clip_fail_detail,
                        ),
                    ],
                    "rejection_reasons": [*initial.rejection_reasons, clip_fail_detail],
                }
            )

        # Construct a separate modified TradeIntent without mutating the original intent
        clipped_intent = TradeIntent(
            agent_id=intent.agent_id,
            asset=intent.asset,
            side=intent.side,
            qty=adjusted_qty,
            max_slippage=intent.max_slippage,
            rationale_hash=intent.rationale_hash,
        )
        recheck = self._evaluate_checks(
            clipped_intent,
            current_price=current_price,
            portfolio_equity=portfolio_equity,
            recent_volume_entries=recent_volume_entries,
            is_news_triggered=is_news_triggered,
            layer1_trading_eligible=layer1_trading_eligible,
            layer1_status=layer1_status,
            ref_now=ref_now,
        )

        if not recheck.approved:
            clip_post_fail = (
                f"Clipped {intent.side} qty from {intent.qty:.4f} to {adjusted_qty:.4f} "
                f"(${recheck.order_notional:,.2f}), but post-clip authorization failed: "
                f"{'; '.join(recheck.rejection_reasons)}"
            )
            return recheck.model_copy(
                update={
                    "approved": False,
                    "clipped": False,
                    "clipping_outcome": "clipped_rejected_post_check",
                    "intent_digest": initial.intent_digest,
                    "original_qty": float(intent.qty),
                    "adjusted_qty": adjusted_qty,
                    "original_order_notional": initial.order_notional,
                    "adjusted_order_notional": recheck.order_notional,
                    "original_intent_digest": initial.intent_digest,
                    "checks": [
                        *recheck.checks,
                        PolicyCheckDetail(
                            check_name="order_clipping",
                            passed=False,
                            detail=clip_post_fail,
                        ),
                    ],
                }
            )

        clip_ok_detail = (
            f"Clipped {intent.side} qty from {intent.qty:.4f} (${initial.order_notional:,.2f}) "
            f"to {adjusted_qty:.4f} (${recheck.order_notional:,.2f}); regenerated SHA-256 intent digest."
        )
        return recheck.model_copy(
            update={
                "approved": True,
                "clipped": True,
                "clipping_outcome": "clipped_approved",
                "original_qty": float(intent.qty),
                "adjusted_qty": adjusted_qty,
                "original_order_notional": initial.order_notional,
                "adjusted_order_notional": recheck.order_notional,
                "original_intent_digest": initial.intent_digest,
                "checks": [
                    *recheck.checks,
                    PolicyCheckDetail(
                        check_name="order_clipping",
                        passed=True,
                        detail=clip_ok_detail,
                    ),
                ],
            }
        )


class MockCustodyExecutor:
    """Isolated simulated custody boundary holding a private simulated signing secret.

    This class never exposes its signing secret in attributes intended for API
    serialization, logs, or agent access. It only signs/executes simulated orders
    when given an approved PolicyCheckResult and a matching ExecutionPayload.
    """

    def __init__(
        self,
        simulated_secret: bytes | None = None,
        interlock_engine: "DeterministicInterlockEngine | None" = None,
    ) -> None:
        # Private closure-like storage: excluded from __repr__ and never returned.
        self.__signing_secret = simulated_secret or os.urandom(32)
        self._interlock_engine = interlock_engine

    def __repr__(self) -> str:
        return "<MockCustodyExecutor [isolated-simulated-custody]>"

    def execute(
        self,
        policy_result: PolicyCheckResult,
        payload: ExecutionPayload,
        *,
        interlock_decision: "InterlockOrderDecision | None" = None,
        now_utc: datetime | None = None,
    ) -> CustodyExecutionResult:
        """Verify Layer 2 authorization, payload digest, and Layer 3 interlocks before execution."""
        ref_now = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
        execution_id = f"exec-{uuid4().hex[:12]}"
        payload_digest = compute_intent_digest(payload)
        digest_matched = hmac.compare_digest(
            payload_digest, policy_result.intent_digest
        )

        if not policy_result.approved:
            return CustodyExecutionResult(
                execution_id=execution_id,
                executed=False,
                status="rejected",
                expected_digest=policy_result.intent_digest,
                payload_digest=payload_digest,
                digest_matched=digest_matched,
                reason=(
                    "Execution rejected: Layer 2 policy verification did not approve intent "
                    f"({'; '.join(policy_result.rejection_reasons)})."
                ),
                authorization_receipt=None,
                executed_at=ref_now.isoformat(),
            )

        if not digest_matched:
            return CustodyExecutionResult(
                execution_id=execution_id,
                executed=False,
                status="rejected",
                expected_digest=policy_result.intent_digest,
                payload_digest=payload_digest,
                digest_matched=False,
                reason="Execution rejected: execution payload SHA-256 digest does not match approved intent digest.",
                authorization_receipt=None,
                executed_at=ref_now.isoformat(),
            )

        if policy_result.clipped and (
            policy_result.adjusted_qty is None
            or abs(float(payload.qty) - float(policy_result.adjusted_qty)) > 1e-8
        ):
            return CustodyExecutionResult(
                execution_id=execution_id,
                executed=False,
                status="rejected",
                expected_digest=policy_result.intent_digest,
                payload_digest=payload_digest,
                digest_matched=False,
                reason="Execution rejected: clipped intent requires exact adjusted_qty matching authorized digest.",
                authorization_receipt=None,
                executed_at=ref_now.isoformat(),
            )

        effective_l3 = interlock_decision
        if effective_l3 is None and self._interlock_engine is not None:
            effective_l3 = self._interlock_engine.evaluate_outbound_order(
                agent_id=payload.agent_id,
                asset=payload.asset,
                now_utc=ref_now,
            )

        if effective_l3 is not None and not effective_l3.allowed:
            return CustodyExecutionResult(
                execution_id=execution_id,
                executed=False,
                status="rejected",
                expected_digest=policy_result.intent_digest,
                payload_digest=payload_digest,
                digest_matched=True,
                reason=f"Execution rejected by Layer 3 interlock: {effective_l3.reason}",
                authorization_receipt=None,
                executed_at=ref_now.isoformat(),
            )

        # Simulated HMAC-SHA256 authorization receipt (secret stays strictly internal)
        receipt_hmac = hmac.new(
            self.__signing_secret,
            payload_digest.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()[:24]

        return CustodyExecutionResult(
            execution_id=execution_id,
            executed=True,
            status="executed",
            expected_digest=policy_result.intent_digest,
            payload_digest=payload_digest,
            digest_matched=True,
            reason=(
                "Simulated execution authorized: Layer 2 clipped policy approved and adjusted payload digest matched."
                if policy_result.clipped
                else "Simulated execution authorized: Layer 2 policy approved and payload digest matched."
            ),
            authorization_receipt=f"sim-auth-{receipt_hmac}",
            executed_at=ref_now.isoformat(),
        )
