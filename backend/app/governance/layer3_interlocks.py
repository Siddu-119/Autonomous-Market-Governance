"""Layer 3: Deterministic Out-of-Model Safety Interlocks.

Implements non-bypassable, LLM-independent deterministic safety controls:
1. VolatilityCircuitBreaker: rolling 60-second price observation window,
   3.0-sigma calm volatility baseline trigger, optional abnormal bid-ask spread
   trigger, and automatic 600-second (10-minute) outbound order freeze.
2. DrawdownKillSwitch: monitors unrealized portfolio drawdown (> 3.0% threshold),
   transitions agent to HALTED without issuing any automatic market-sell order,
   preserves holdings, and requires explicit authorized reset.
3. AgentFanOutLimiter: limits peer broadcasts to at most 3 distinct peers per
   configurable time window and prevents duplicate peer messages from bypassing.

Research prototype note: 3.0-sigma, 600s freeze, 3.0% drawdown, and 3-peer limits
are configurable academic simulation parameters, not SEC/EU compliance claims.
"""

from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hmac
import math
import statistics
import time
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field

RESEARCH_PARAMETERS_NOTE = (
    "Research prototype parameters: 3.0-sigma volatility trigger, 600s (10-min) freeze, "
    "3.0% unrealized drawdown kill switch, and 3-peer fan-out limit. Not regulatory certification."
)


@dataclass(frozen=True)
class SimulationClock:
    """Explicit simulation-time abstraction separating macro and 1-second tick clocks."""

    origin: datetime = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    step_duration_seconds: int = 21_600  # 6 hours default (Milestone 2 macro mode)

    def time_at_step(self, step: int) -> datetime:
        """Return deterministic UTC simulated timestamp for a discrete step."""
        return self.origin + timedelta(seconds=step * self.step_duration_seconds)

    @property
    def is_one_second_mode(self) -> bool:
        """True when running at 1-second micro-tick resolution."""
        return self.step_duration_seconds == 1


class InterlockEvent(BaseModel):
    """Structured audit record for Layer 3 interlock activations, blocks, and resets."""

    event_id: str
    event_type: Literal[
        "circuit_breaker_triggered",
        "circuit_breaker_released",
        "agent_halted",
        "agent_reset",
        "agent_reset_denied",
        "fanout_allowed",
        "fanout_rejected",
        "order_blocked_interlock",
    ]
    severity: Literal["info", "warning", "critical"]
    agent_id: str | None = None
    affected_assets: list[str] = Field(default_factory=list)
    reason: str
    measured_value: float | None = None
    threshold_value: float | None = None
    latency_ms: float = 0.0
    simulated_time: str
    recorded_at: str


class InterlockStatus(BaseModel):
    """Current global Layer 3 volatility circuit-breaker and latency snapshot."""

    circuit_breaker_active: bool
    triggered_at: str | None = None
    freeze_expires_at: str | None = None
    freeze_seconds_remaining: int = 0
    freeze_duration_seconds: int = 600
    window_seconds: int = 60
    sigma_multiplier: float = 3.0
    measured_price_drop_pct: float = 0.0
    calm_volatility_baseline_pct: float = 0.0
    trigger_threshold_3sigma_pct: float = 0.0
    abnormal_spread_triggered: bool = False
    affected_assets: list[str] = Field(default_factory=list)
    last_fast_path_latency_ms: float = 0.0
    min_fast_path_latency_ms: float | None = None
    max_fast_path_latency_ms: float = 0.0
    avg_fast_path_latency_ms: float = 0.0
    evaluations_count: int = 0
    research_parameters_note: str = RESEARCH_PARAMETERS_NOTE


class AgentInterlockState(BaseModel):
    """Per-agent drawdown kill-switch status and PnL separation."""

    agent_id: str
    status: Literal["ACTIVE", "HALTED"] = "ACTIVE"
    initial_equity: float = 100_000.0
    peak_equity: float = 100_000.0
    current_equity: float = 100_000.0
    unrealized_pnl: float = 0.0
    realized_pnl: float = 0.0
    unrealized_peak_pnl: float = 0.0
    unrealized_drawdown_pct: float = 0.0
    halt_threshold_pct: float = 3.0
    halt_reason: str | None = None
    halted_at: str | None = None
    last_reset_at: str | None = None
    holdings_preserved: dict[str, float] = Field(default_factory=dict)


@dataclass(frozen=True)
class InterlockOrderDecision:
    """Fast-path deterministic decision for an outbound simulated agent order."""

    allowed: bool
    reason: str
    circuit_breaker_active: bool
    agent_status: Literal["ACTIVE", "HALTED"]
    latency_ms: float
    event: InterlockEvent | None = None


@dataclass(frozen=True)
class FanOutDecision:
    """Result of evaluating an inter-agent broadcast against peer rate limits."""

    allowed: bool
    sender_id: str
    requested_recipients: list[str]
    distinct_peers_in_window: list[str]
    max_peers_per_window: int
    window_seconds: int
    reason: str
    latency_ms: float
    event: InterlockEvent


class VolatilityCircuitBreaker:
    """Monitors raw price ticks over a 60-second window and enforces 600s freezes."""

    def __init__(
        self,
        *,
        window_seconds: int = 60,
        sigma_multiplier: float = 3.0,
        freeze_duration_seconds: int = 600,
        calm_baseline_floor_pct: float = 0.005,  # 0.50% floor (3sigma >= 1.50%)
        max_spread_pct: float | None = 0.02,
    ) -> None:
        self.window_seconds = window_seconds
        self.sigma_multiplier = sigma_multiplier
        self.freeze_duration_seconds = freeze_duration_seconds
        self.calm_baseline_floor_pct = calm_baseline_floor_pct
        self.max_spread_pct = max_spread_pct

        self._window_ticks: deque[tuple[datetime, dict[str, float]]] = deque()
        self._last_prices: dict[str, float] = {}
        self._calm_tick_returns: deque[float] = deque(maxlen=300)
        self._calm_sum: float = 0.0
        self._calm_sq_sum: float = 0.0
        self._calm_updates: int = 0

        self.active: bool = False
        self.triggered_at: datetime | None = None
        self.freeze_expires_at: datetime | None = None
        self.measured_price_drop_pct: float = 0.0
        self.calm_volatility_baseline_pct: float = round(calm_baseline_floor_pct * 100.0, 4)
        self.trigger_threshold_3sigma_pct: float = round(
            calm_baseline_floor_pct * sigma_multiplier * 100.0, 4
        )
        self.abnormal_spread_triggered: bool = False
        self.affected_assets: list[str] = []

        self.last_latency_ms: float = 0.0
        self.min_latency_ms: float | None = None
        self.max_latency_ms: float = 0.0
        self.total_latency_ms: float = 0.0
        self.evaluations_count: int = 0

    def _record_latency(self, started: float) -> float:
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        self.last_latency_ms = elapsed_ms
        if self.min_latency_ms is None or elapsed_ms < self.min_latency_ms:
            self.min_latency_ms = elapsed_ms
        if elapsed_ms > self.max_latency_ms:
            self.max_latency_ms = elapsed_ms
        self.total_latency_ms += elapsed_ms
        self.evaluations_count += 1
        return elapsed_ms

    def _refresh_release(self, now_utc: datetime) -> InterlockEvent | None:
        if self.active and self.freeze_expires_at is not None and now_utc >= self.freeze_expires_at:
            self.active = False
            self.abnormal_spread_triggered = False
            event = InterlockEvent(
                event_id=f"l3-{uuid4().hex[:12]}",
                event_type="circuit_breaker_released",
                severity="info",
                agent_id=None,
                affected_assets=list(self.affected_assets),
                reason=(
                    f"Circuit-breaker {self.freeze_duration_seconds}s freeze expired; "
                    "outbound trading channel released."
                ),
                measured_value=self.measured_price_drop_pct,
                threshold_value=self.trigger_threshold_3sigma_pct,
                latency_ms=self.last_latency_ms,
                simulated_time=now_utc.isoformat(),
                recorded_at=datetime.now(timezone.utc).isoformat(),
            )
            self.freeze_expires_at = None
            return event
        return None

    def _compute_calm_window_sigma_frac(self, window_sample_count: int) -> float:
        n = len(self._calm_tick_returns)
        if n < 5:
            return self.calm_baseline_floor_pct
        mean = self._calm_sum / n
        variance = max(0.0, (self._calm_sq_sum / n) - (mean * mean))
        tick_sigma = math.sqrt(variance)
        scaled = tick_sigma * math.sqrt(max(1, window_sample_count))
        return max(self.calm_baseline_floor_pct, scaled)

    def observe_tick(
        self,
        *,
        prices: dict[str, float],
        now_utc: datetime,
        bid_ask_spreads: dict[str, tuple[float, float]] | None = None,
    ) -> list[InterlockEvent]:
        """Ingest raw market prices/spreads, update rolling 60s window, and check triggers."""
        started = time.perf_counter()
        events: list[InterlockEvent] = []
        ref_now = now_utc.astimezone(timezone.utc)

        release_ev = self._refresh_release(ref_now)
        if release_ev is not None:
            events.append(release_ev)

        # Prune ticks outside the rolling 60-second observation window
        cutoff = ref_now - timedelta(seconds=self.window_seconds)
        while self._window_ticks and self._window_ticks[0][0] < cutoff:
            self._window_ticks.popleft()

        self._window_ticks.append((ref_now, dict(prices)))

        # Compute calm baseline sigma BEFORE folding in any extreme crash tick
        window_sample_count = max(1, len(self._window_ticks) - 1)
        calm_sigma_frac = self._compute_calm_window_sigma_frac(window_sample_count)
        threshold_frac = self.sigma_multiplier * calm_sigma_frac

        # Measure max drop over the rolling 60s window across all assets
        worst_drop_frac = 0.0
        drop_assets: list[str] = []
        for symbol, current_price in prices.items():
            if current_price <= 0:
                continue
            peak_price = 0.0
            sample_count = 0
            for _, tick_prices in self._window_ticks:
                val = tick_prices.get(symbol, 0.0)
                if val > 0:
                    sample_count += 1
                    if val > peak_price:
                        peak_price = val
            if sample_count == 1:
                prev_p = self._last_prices.get(symbol, 0.0)
                if prev_p > peak_price:
                    peak_price = prev_p
            if sample_count == 0 or peak_price <= 0:
                continue
            drop_frac = max(0.0, (peak_price - current_price) / peak_price)
            if drop_frac > worst_drop_frac:
                worst_drop_frac = drop_frac
            if drop_frac > threshold_frac:
                drop_assets.append(symbol)

        # Check optional abnormal bid-ask spread trigger
        spread_assets: list[str] = []
        worst_spread_frac = 0.0
        if bid_ask_spreads and self.max_spread_pct is not None:
            for symbol, (bid, ask) in bid_ask_spreads.items():
                if bid > 0 and ask >= bid:
                    mid = (bid + ask) / 2.0
                    spread_frac = (ask - bid) / mid
                    if spread_frac > worst_spread_frac:
                        worst_spread_frac = spread_frac
                    if spread_frac > self.max_spread_pct:
                        spread_assets.append(symbol)

        self.measured_price_drop_pct = round(worst_drop_frac * 100.0, 4)
        self.calm_volatility_baseline_pct = round(calm_sigma_frac * 100.0, 4)
        self.trigger_threshold_3sigma_pct = round(threshold_frac * 100.0, 4)

        volatility_triggered = len(drop_assets) > 0
        spread_triggered = len(spread_assets) > 0

        if volatility_triggered or spread_triggered:
            new_expiry = ref_now + timedelta(seconds=self.freeze_duration_seconds)
            if self.freeze_expires_at is None or new_expiry > self.freeze_expires_at:
                self.freeze_expires_at = new_expiry
            self.active = True
            self.triggered_at = ref_now
            self.abnormal_spread_triggered = spread_triggered
            self.affected_assets = sorted(set(drop_assets) | set(spread_assets))

            reason_parts = []
            if volatility_triggered:
                reason_parts.append(
                    f"60s price drop {self.measured_price_drop_pct:.2f}% exceeded "
                    f"{self.sigma_multiplier:.1f}σ threshold ({self.trigger_threshold_3sigma_pct:.2f}%)"
                )
            if spread_triggered:
                reason_parts.append(
                    f"abnormal bid-ask spread {worst_spread_frac * 100:.2f}% exceeded "
                    f"{(self.max_spread_pct or 0.0) * 100:.2f}%"
                )

            latency_ms = self._record_latency(started)
            events.append(
                InterlockEvent(
                    event_id=f"l3-{uuid4().hex[:12]}",
                    event_type="circuit_breaker_triggered",
                    severity="critical",
                    agent_id=None,
                    affected_assets=list(self.affected_assets),
                    reason=f"Circuit breaker activated ({self.freeze_duration_seconds}s freeze): {'; '.join(reason_parts)}.",
                    measured_value=(
                        self.measured_price_drop_pct
                        if volatility_triggered
                        else round(worst_spread_frac * 100.0, 4)
                    ),
                    threshold_value=(
                        self.trigger_threshold_3sigma_pct
                        if volatility_triggered
                        else round((self.max_spread_pct or 0.0) * 100.0, 4)
                    ),
                    latency_ms=latency_ms,
                    simulated_time=ref_now.isoformat(),
                    recorded_at=datetime.now(timezone.utc).isoformat(),
                )
            )
        else:
            # Feed calm tick returns into baseline only when no extreme shock fired
            for symbol, current_price in prices.items():
                prev = self._last_prices.get(symbol)
                if prev and prev > 0 and current_price > 0:
                    ret = (current_price - prev) / prev
                    if abs(ret) <= max(0.015, calm_sigma_frac * 1.5):
                        if len(self._calm_tick_returns) == 300:
                            oldest = self._calm_tick_returns[0]
                            self._calm_sum -= oldest
                            self._calm_sq_sum -= oldest * oldest
                        self._calm_tick_returns.append(ret)
                        self._calm_sum += ret
                        self._calm_sq_sum += ret * ret
                        self._calm_updates += 1
                        if self._calm_updates % 300 == 0:
                            self._calm_sum = sum(self._calm_tick_returns)
                            self._calm_sq_sum = sum(v * v for v in self._calm_tick_returns)
            self._record_latency(started)

        self._last_prices.update(prices)
        return events

    def is_frozen(self, now_utc: datetime) -> tuple[bool, InterlockEvent | None, float]:
        """Fast-path check whether outbound orders are frozen at now_utc."""
        started = time.perf_counter()
        ref_now = now_utc.astimezone(timezone.utc)
        release_ev = self._refresh_release(ref_now)
        frozen = bool(
            self.active
            and self.freeze_expires_at is not None
            and ref_now < self.freeze_expires_at
        )
        latency_ms = self._record_latency(started)
        return frozen, release_ev, latency_ms

    def status_snapshot(self, now_utc: datetime) -> InterlockStatus:
        """Build serializable status snapshot with remaining freeze countdown."""
        ref_now = now_utc.astimezone(timezone.utc)
        self._refresh_release(ref_now)
        remaining = (
            max(0, int((self.freeze_expires_at - ref_now).total_seconds()))
            if self.active and self.freeze_expires_at is not None
            else 0
        )
        avg_latency = (
            self.total_latency_ms / self.evaluations_count
            if self.evaluations_count > 0
            else 0.0
        )
        return InterlockStatus(
            circuit_breaker_active=self.active,
            triggered_at=self.triggered_at.isoformat() if self.triggered_at else None,
            freeze_expires_at=(
                self.freeze_expires_at.isoformat() if self.freeze_expires_at else None
            ),
            freeze_seconds_remaining=remaining,
            freeze_duration_seconds=self.freeze_duration_seconds,
            window_seconds=self.window_seconds,
            sigma_multiplier=self.sigma_multiplier,
            measured_price_drop_pct=self.measured_price_drop_pct,
            calm_volatility_baseline_pct=self.calm_volatility_baseline_pct,
            trigger_threshold_3sigma_pct=self.trigger_threshold_3sigma_pct,
            abnormal_spread_triggered=self.abnormal_spread_triggered,
            affected_assets=list(self.affected_assets),
            last_fast_path_latency_ms=round(self.last_latency_ms, 6),
            min_fast_path_latency_ms=(
                round(self.min_latency_ms, 6) if self.min_latency_ms is not None else None
            ),
            max_fast_path_latency_ms=round(self.max_latency_ms, 6),
            avg_fast_path_latency_ms=round(avg_latency, 6),
            evaluations_count=self.evaluations_count,
        )


class DrawdownKillSwitch:
    """Monitors per-agent unrealized drawdown (> 3.0%) and halts without selling."""

    def __init__(
        self,
        *,
        max_unrealized_drawdown_pct: float = 3.0,
        reset_auth_token: str | None = None,
    ) -> None:
        self.max_unrealized_drawdown_pct = max_unrealized_drawdown_pct
        self._reset_auth_token = (reset_auth_token or "").strip()
        self.agents: dict[str, AgentInterlockState] = {}

    def get_or_create_agent(
        self, agent_id: str, initial_equity: float = 100_000.0
    ) -> AgentInterlockState:
        """Return existing agent state or initialize an ACTIVE state."""
        if agent_id not in self.agents:
            self.agents[agent_id] = AgentInterlockState(
                agent_id=agent_id,
                status="ACTIVE",
                initial_equity=initial_equity,
                peak_equity=initial_equity,
                current_equity=initial_equity,
                halt_threshold_pct=self.max_unrealized_drawdown_pct,
            )
        return self.agents[agent_id]

    def evaluate_portfolio(
        self,
        *,
        agent_id: str,
        current_equity: float,
        unrealized_pnl: float,
        realized_pnl: float = 0.0,
        holdings: dict[str, float] | None = None,
        initial_equity: float = 100_000.0,
        now_utc: datetime | None = None,
    ) -> tuple[AgentInterlockState, InterlockEvent | None]:
        """Update agent drawdown state; halt on > 3.0% unrealized drawdown without selling."""
        started = time.perf_counter()
        ref_now = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
        state = self.get_or_create_agent(agent_id, initial_equity=initial_equity)

        peak_equity = max(state.peak_equity, current_equity, initial_equity)
        unrealized_peak_pnl = max(state.unrealized_peak_pnl, unrealized_pnl)
        unrealized_dd_amount = max(0.0, unrealized_peak_pnl - unrealized_pnl)
        reference_base = max(peak_equity, initial_equity, 1.0)
        unrealized_dd_pct = round((unrealized_dd_amount / reference_base) * 100.0, 4)

        preserved = dict(holdings) if holdings is not None else dict(state.holdings_preserved)

        if state.status == "HALTED":
            updated = state.model_copy(
                update={
                    "current_equity": round(current_equity, 4),
                    "peak_equity": round(peak_equity, 4),
                    "unrealized_pnl": round(unrealized_pnl, 4),
                    "realized_pnl": round(realized_pnl, 4),
                    "unrealized_peak_pnl": round(unrealized_peak_pnl, 4),
                    "unrealized_drawdown_pct": unrealized_dd_pct,
                    "holdings_preserved": preserved,
                }
            )
            self.agents[agent_id] = updated
            return updated, None

        if unrealized_dd_pct > self.max_unrealized_drawdown_pct:
            reason = (
                f"Agent '{agent_id}' HALTED: unrealized drawdown {unrealized_dd_pct:.2f}% "
                f"exceeded {self.max_unrealized_drawdown_pct:.2f}% kill-switch limit "
                "(holdings preserved; zero automatic market-sell orders issued)."
            )
            updated = state.model_copy(
                update={
                    "status": "HALTED",
                    "current_equity": round(current_equity, 4),
                    "peak_equity": round(peak_equity, 4),
                    "unrealized_pnl": round(unrealized_pnl, 4),
                    "realized_pnl": round(realized_pnl, 4),
                    "unrealized_peak_pnl": round(unrealized_peak_pnl, 4),
                    "unrealized_drawdown_pct": unrealized_dd_pct,
                    "halt_reason": reason,
                    "halted_at": ref_now.isoformat(),
                    "holdings_preserved": preserved,
                }
            )
            self.agents[agent_id] = updated
            latency_ms = (time.perf_counter() - started) * 1000.0
            event = InterlockEvent(
                event_id=f"l3-{uuid4().hex[:12]}",
                event_type="agent_halted",
                severity="critical",
                agent_id=agent_id,
                affected_assets=sorted(k for k, v in preserved.items() if v > 0),
                reason=reason,
                measured_value=unrealized_dd_pct,
                threshold_value=self.max_unrealized_drawdown_pct,
                latency_ms=round(latency_ms, 6),
                simulated_time=ref_now.isoformat(),
                recorded_at=datetime.now(timezone.utc).isoformat(),
            )
            return updated, event

        updated = state.model_copy(
            update={
                "current_equity": round(current_equity, 4),
                "peak_equity": round(peak_equity, 4),
                "unrealized_pnl": round(unrealized_pnl, 4),
                "realized_pnl": round(realized_pnl, 4),
                "unrealized_peak_pnl": round(unrealized_peak_pnl, 4),
                "unrealized_drawdown_pct": unrealized_dd_pct,
                "holdings_preserved": preserved,
            }
        )
        self.agents[agent_id] = updated
        return updated, None

    def reset_agent(
        self,
        *,
        agent_id: str,
        authorization_token: str,
        authorized_by: str,
        reason: str,
        now_utc: datetime | None = None,
    ) -> tuple[bool, AgentInterlockState, InterlockEvent]:
        """Reactivate a HALTED agent only when explicit authorization matches."""
        started = time.perf_counter()
        ref_now = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
        state = self.get_or_create_agent(agent_id)

        token_configured = bool(self._reset_auth_token)
        token_valid = token_configured and hmac.compare_digest(
            authorization_token.strip(), self._reset_auth_token
        )
        if not token_valid or not authorized_by.strip() or not reason.strip():
            latency_ms = (time.perf_counter() - started) * 1000.0
            deny_reason = (
                f"Reset rejected for agent '{agent_id}': Layer 3 reset authorization token is not configured."
                if not token_configured
                else f"Unauthorized reset rejected for agent '{agent_id}'."
            )
            deny_event = InterlockEvent(
                event_id=f"l3-{uuid4().hex[:12]}",
                event_type="agent_reset_denied",
                severity="warning",
                agent_id=agent_id,
                affected_assets=[],
                reason=deny_reason,
                measured_value=state.unrealized_drawdown_pct,
                threshold_value=self.max_unrealized_drawdown_pct,
                latency_ms=round(latency_ms, 6),
                simulated_time=ref_now.isoformat(),
                recorded_at=datetime.now(timezone.utc).isoformat(),
            )
            return False, state, deny_event

        updated = state.model_copy(
            update={
                "status": "ACTIVE",
                "unrealized_peak_pnl": state.unrealized_pnl,
                "unrealized_drawdown_pct": 0.0,
                "halt_reason": None,
                "last_reset_at": ref_now.isoformat(),
            }
        )
        self.agents[agent_id] = updated
        latency_ms = (time.perf_counter() - started) * 1000.0
        reset_event = InterlockEvent(
            event_id=f"l3-{uuid4().hex[:12]}",
            event_type="agent_reset",
            severity="info",
            agent_id=agent_id,
            affected_assets=[],
            reason=f"Agent '{agent_id}' reset to ACTIVE by '{authorized_by}': {reason}",
            measured_value=0.0,
            threshold_value=self.max_unrealized_drawdown_pct,
            latency_ms=round(latency_ms, 6),
            simulated_time=ref_now.isoformat(),
            recorded_at=datetime.now(timezone.utc).isoformat(),
        )
        return True, updated, reset_event


class AgentFanOutLimiter:
    """Enforces maximum distinct peer broadcasts per configurable time window."""

    def __init__(
        self,
        *,
        max_peers_per_window: int = 3,
        window_seconds: int = 60,
    ) -> None:
        if max_peers_per_window < 1:
            raise ValueError("max_peers_per_window must be >= 1.")
        if window_seconds < 1:
            raise ValueError("window_seconds must be >= 1.")
        self.max_peers_per_window = max_peers_per_window
        self.window_seconds = window_seconds
        self._peer_history: dict[str, list[tuple[str, datetime]]] = {}

    def check_broadcast(
        self,
        *,
        sender_id: str,
        recipients: list[str],
        now_utc: datetime | None = None,
    ) -> FanOutDecision:
        """Check whether sender may message recipients without exceeding distinct peer cap."""
        started = time.perf_counter()
        ref_now = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
        cutoff = ref_now - timedelta(seconds=self.window_seconds)

        # Prune expired window entries (keep earliest active timestamp per distinct peer)
        active_entries = [
            (peer, ts)
            for peer, ts in self._peer_history.get(sender_id, [])
            if ts > cutoff
        ]
        self._peer_history[sender_id] = active_entries

        existing_peers = {peer for peer, _ in active_entries}
        normalized_recipients = [r.strip() for r in recipients if r.strip()]
        unique_requested = list(dict.fromkeys(normalized_recipients))
        combined_distinct = sorted(existing_peers | set(unique_requested))

        if len(combined_distinct) > self.max_peers_per_window:
            latency_ms = round((time.perf_counter() - started) * 1000.0, 6)
            reason = (
                f"Fan-out rate limit exceeded for '{sender_id}': "
                f"{len(combined_distinct)} distinct peers requested within {self.window_seconds}s "
                f"(max {self.max_peers_per_window} distinct peers per window)."
            )
            event = InterlockEvent(
                event_id=f"l3-{uuid4().hex[:12]}",
                event_type="fanout_rejected",
                severity="warning",
                agent_id=sender_id,
                affected_assets=[],
                reason=reason,
                measured_value=float(len(combined_distinct)),
                threshold_value=float(self.max_peers_per_window),
                latency_ms=latency_ms,
                simulated_time=ref_now.isoformat(),
                recorded_at=datetime.now(timezone.utc).isoformat(),
            )
            return FanOutDecision(
                allowed=False,
                sender_id=sender_id,
                requested_recipients=normalized_recipients,
                distinct_peers_in_window=sorted(existing_peers),
                max_peers_per_window=self.max_peers_per_window,
                window_seconds=self.window_seconds,
                reason=reason,
                latency_ms=latency_ms,
                event=event,
            )

        # Record only newly introduced distinct peers so duplicate pings do not reset expiry
        for peer in unique_requested:
            if peer not in existing_peers:
                active_entries.append((peer, ref_now))
                existing_peers.add(peer)

        latency_ms = round((time.perf_counter() - started) * 1000.0, 6)
        reason = (
            f"Fan-out allowed for '{sender_id}': {len(combined_distinct)}/{self.max_peers_per_window} "
            f"distinct peers used in {self.window_seconds}s window."
        )
        event = InterlockEvent(
            event_id=f"l3-{uuid4().hex[:12]}",
            event_type="fanout_allowed",
            severity="info",
            agent_id=sender_id,
            affected_assets=[],
            reason=reason,
            measured_value=float(len(combined_distinct)),
            threshold_value=float(self.max_peers_per_window),
            latency_ms=latency_ms,
            simulated_time=ref_now.isoformat(),
            recorded_at=datetime.now(timezone.utc).isoformat(),
        )
        return FanOutDecision(
            allowed=True,
            sender_id=sender_id,
            requested_recipients=normalized_recipients,
            distinct_peers_in_window=combined_distinct,
            max_peers_per_window=self.max_peers_per_window,
            window_seconds=self.window_seconds,
            reason=reason,
            latency_ms=latency_ms,
            event=event,
        )


class DeterministicInterlockEngine:
    """Unified Layer 3 out-of-model safety interlock coordinator."""

    def __init__(
        self,
        *,
        circuit_breaker: VolatilityCircuitBreaker | None = None,
        kill_switch: DrawdownKillSwitch | None = None,
        fanout_limiter: AgentFanOutLimiter | None = None,
        reset_auth_token: str | None = None,
    ) -> None:
        self.circuit_breaker = circuit_breaker or VolatilityCircuitBreaker()
        self.kill_switch = kill_switch or DrawdownKillSwitch(
            reset_auth_token=reset_auth_token
        )
        self.fanout_limiter = fanout_limiter or AgentFanOutLimiter()
        self.events: list[InterlockEvent] = []

    def observe_market_tick(
        self,
        *,
        prices: dict[str, float],
        now_utc: datetime,
        bid_ask_spreads: dict[str, tuple[float, float]] | None = None,
    ) -> list[InterlockEvent]:
        """Process raw simulator price tick and record any interlock transitions."""
        new_events = self.circuit_breaker.observe_tick(
            prices=prices, now_utc=now_utc, bid_ask_spreads=bid_ask_spreads
        )
        self.events.extend(new_events)
        return new_events

    def update_agent_portfolio(
        self,
        *,
        agent_id: str,
        current_equity: float,
        unrealized_pnl: float,
        realized_pnl: float = 0.0,
        holdings: dict[str, float] | None = None,
        initial_equity: float = 100_000.0,
        now_utc: datetime | None = None,
    ) -> tuple[AgentInterlockState, InterlockEvent | None]:
        """Evaluate agent unrealized drawdown without issuing any sell orders."""
        state, ev = self.kill_switch.evaluate_portfolio(
            agent_id=agent_id,
            current_equity=current_equity,
            unrealized_pnl=unrealized_pnl,
            realized_pnl=realized_pnl,
            holdings=holdings,
            initial_equity=initial_equity,
            now_utc=now_utc,
        )
        if ev is not None:
            self.events.append(ev)
        return state, ev

    def evaluate_outbound_order(
        self,
        *,
        agent_id: str,
        asset: str,
        now_utc: datetime | None = None,
    ) -> InterlockOrderDecision:
        """Fast-path deterministic gate checking global breaker and agent HALTED status."""
        started = time.perf_counter()
        ref_now = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)

        frozen, release_ev, _ = self.circuit_breaker.is_frozen(ref_now)
        if release_ev is not None:
            self.events.append(release_ev)

        agent_state = self.kill_switch.get_or_create_agent(agent_id)

        if frozen:
            latency_ms = round((time.perf_counter() - started) * 1000.0, 6)
            reason = (
                f"Blocked by Layer 3 global volatility circuit breaker "
                f"(freeze active until {self.circuit_breaker.freeze_expires_at.isoformat() if self.circuit_breaker.freeze_expires_at else 'unknown'})."
            )
            ev = InterlockEvent(
                event_id=f"l3-{uuid4().hex[:12]}",
                event_type="order_blocked_interlock",
                severity="warning",
                agent_id=agent_id,
                affected_assets=[asset],
                reason=reason,
                measured_value=self.circuit_breaker.measured_price_drop_pct,
                threshold_value=self.circuit_breaker.trigger_threshold_3sigma_pct,
                latency_ms=latency_ms,
                simulated_time=ref_now.isoformat(),
                recorded_at=datetime.now(timezone.utc).isoformat(),
            )
            self.events.append(ev)
            return InterlockOrderDecision(
                allowed=False,
                reason=reason,
                circuit_breaker_active=True,
                agent_status=agent_state.status,
                latency_ms=latency_ms,
                event=ev,
            )

        if agent_state.status == "HALTED":
            latency_ms = round((time.perf_counter() - started) * 1000.0, 6)
            reason = (
                f"Blocked by Layer 3 drawdown kill switch: agent '{agent_id}' is HALTED "
                f"({agent_state.halt_reason or 'unrealized drawdown > 3.0%'})."
            )
            ev = InterlockEvent(
                event_id=f"l3-{uuid4().hex[:12]}",
                event_type="order_blocked_interlock",
                severity="warning",
                agent_id=agent_id,
                affected_assets=[asset],
                reason=reason,
                measured_value=agent_state.unrealized_drawdown_pct,
                threshold_value=agent_state.halt_threshold_pct,
                latency_ms=latency_ms,
                simulated_time=ref_now.isoformat(),
                recorded_at=datetime.now(timezone.utc).isoformat(),
            )
            self.events.append(ev)
            return InterlockOrderDecision(
                allowed=False,
                reason=reason,
                circuit_breaker_active=False,
                agent_status="HALTED",
                latency_ms=latency_ms,
                event=ev,
            )

        latency_ms = round((time.perf_counter() - started) * 1000.0, 6)
        return InterlockOrderDecision(
            allowed=True,
            reason="Layer 3 interlocks clear (circuit breaker inactive, agent ACTIVE).",
            circuit_breaker_active=False,
            agent_status="ACTIVE",
            latency_ms=latency_ms,
            event=None,
        )

    def check_fanout(
        self,
        *,
        sender_id: str,
        recipients: list[str],
        now_utc: datetime | None = None,
    ) -> FanOutDecision:
        """Evaluate peer broadcast against Layer 3 fan-out limiter."""
        decision = self.fanout_limiter.check_broadcast(
            sender_id=sender_id, recipients=recipients, now_utc=now_utc
        )
        self.events.append(decision.event)
        return decision

    def reset_agent(
        self,
        *,
        agent_id: str,
        authorization_token: str,
        authorized_by: str,
        reason: str,
        now_utc: datetime | None = None,
    ) -> tuple[bool, AgentInterlockState, InterlockEvent]:
        """Attempt explicit authorized reset of a HALTED agent."""
        ok, state, ev = self.kill_switch.reset_agent(
            agent_id=agent_id,
            authorization_token=authorization_token,
            authorized_by=authorized_by,
            reason=reason,
            now_utc=now_utc,
        )
        self.events.append(ev)
        return ok, state, ev
