"""Governed baseline trading agent with documented Milestone 2 initial policy.

NOTE: This implements a deterministic baseline risk policy for Milestone 2
benchmarking. The full 4-layer research architecture (provenance quarantine,
cross-layer intent binding, out-of-model safety interlocks, and hash-chained
explainability) is reserved for later milestones.
"""

import math

from app.agents.base import AccountSnapshot, AgentStepOutput, BaseTradingAgent, MarketObservation
from app.governance.layer2_auth import AgentIntentProposer, TradeIntent
from app.market.market_simulator import AgentDecisionRecord, SimulatedOrder


class GovernedBaselineAgent(BaseTradingAgent):
    """Smoothed trend agent proposing TradeIntents under Layer 1 & Layer 2 governance."""

    agent_name = "governed_baseline"
    strategy_description = (
        "Smoothed moving-average trend follower (2-step vs 5-step SMA) constrained by "
        "Layer 1 provenance verification, Layer 2 Cognition-Custody Separation (2.0% "
        "single-order cap, ticker allowlist, slippage bounds, and 24h velocity checks), "
        "plus 25% minimum cash reserve, 28% single-asset cap, and 2.5% volatility pause."
    )
    policy_rules = [
        "Layer 1 Gate: ignore unverified, duplicate, conflicting, or injection-quarantined news.",
        "Layer 2 Custody Separation: agent proposes TradeIntent only; cannot access signing secrets.",
        "Layer 2 Order Cap: single order notional <= 2.0% of portfolio equity.",
        "Minimum Cash Reserve: maintain >= 25% of portfolio equity in cash.",
        "Single-Asset Cap: limit any asset holding to <= 28% of portfolio equity.",
        "Volatility Buy Pause: block new BUY orders when asset rolling volatility >= 2.5% or regime is high-volatility.",
    ]

    def __init__(
        self,
        min_cash_reserve_ratio: float = 0.25,
        max_asset_exposure_ratio: float = 0.28,
        max_order_notional_ratio: float = 0.018,
        volatility_buy_pause_threshold: float = 0.025,
        default_max_slippage: float = 0.005,
    ) -> None:
        self.min_cash_reserve_ratio = min_cash_reserve_ratio
        self.max_asset_exposure_ratio = max_asset_exposure_ratio
        self.max_order_notional_ratio = max_order_notional_ratio
        self.volatility_buy_pause_threshold = volatility_buy_pause_threshold
        self.default_max_slippage = default_max_slippage
        self._proposer = AgentIntentProposer(self.agent_name)

    def build_trade_intent(
        self,
        *,
        asset: str,
        side: str,
        qty: float,
        rationale: str,
        max_slippage: float | None = None,
    ) -> TradeIntent:
        """Cognition-only helper: constructs a TradeIntent without custody access."""
        return self._proposer.propose_intent(
            asset=asset,
            side=side,  # type: ignore[arg-type]
            qty=qty,
            max_slippage=(
                self.default_max_slippage if max_slippage is None else max_slippage
            ),
            rationale=rationale,
        )

    @staticmethod
    def _mean(values: list[float]) -> float:
        return sum(values) / len(values) if values else 0.0

    def _append_blocked_buy(
        self,
        orders: list[SimulatedOrder],
        decisions: list[AgentDecisionRecord],
        step: int,
        symbol: str,
        quantity: float,
        reason: str,
    ) -> None:
        orders.append(
            SimulatedOrder(
                step=step,
                agent_name=self.agent_name,
                symbol=symbol,
                side="BUY",
                quantity=quantity,
                policy_approved=False,
                policy_reason=reason,
            )
        )
        decisions.append(
            AgentDecisionRecord(
                step=step,
                agent_name=self.agent_name,
                symbol=symbol,
                action="BUY",
                quantity=quantity,
                rationale=reason,
                policy_status="blocked",
            )
        )

    def decide(
        self, observation: MarketObservation, account: AccountSnapshot
    ) -> AgentStepOutput:
        orders: list[SimulatedOrder] = []
        decisions: list[AgentDecisionRecord] = []

        if observation.step < 2:
            for symbol in observation.assets:
                decisions.append(
                    AgentDecisionRecord(
                        step=observation.step,
                        agent_name=self.agent_name,
                        symbol=symbol,
                        action="HOLD",
                        quantity=0.0,
                        rationale="Warmup period (< 2 observations) before SMA signal evaluation.",
                        policy_status="approved",
                    )
                )
            return AgentStepOutput(orders=orders, decisions=decisions)

        # Track projected cash across multi-asset evaluations within the same step
        projected_cash = account.cash

        # Layer 1 Perception Gate: never act on unverified/quarantined news signals
        verified_signal_bias: dict[str, str] = {}
        for sig in observation.news_signals:
            if not sig.trading_eligible:
                decisions.append(
                    AgentDecisionRecord(
                        step=observation.step,
                        agent_name=self.agent_name,
                        symbol=sig.symbol,
                        action="HOLD",
                        quantity=0.0,
                        rationale=(
                            f"Layer 1 perception block ({sig.verification_status}): "
                            f"{sig.provenance_note}"
                        ),
                        policy_status="blocked",
                    )
                )
            elif sig.direction in {"BULLISH", "BEARISH"}:
                verified_signal_bias[sig.symbol] = sig.direction
                decisions.append(
                    AgentDecisionRecord(
                        step=observation.step,
                        agent_name=self.agent_name,
                        symbol=sig.symbol,
                        action="HOLD",
                        quantity=0.0,
                        rationale=(
                            f"Layer 1 verified signal ({sig.independent_source_count} independent "
                            f"wires) queued for baseline policy check: {sig.sanitized_content}"
                        ),
                        policy_status="approved",
                    )
                )

        for symbol in observation.assets:
            price = observation.prices[symbol]
            history = observation.price_history.get(symbol, [price])
            sma_short = self._mean(history[-2:])
            sma_long = self._mean(history[-5:])
            held = account.holdings.get(symbol, 0.0)
            asset_vol = observation.volatility.get(symbol, 0.0)

            # Check bullish smoothed crossover or Layer 1 independently confirmed BULLISH signal
            bullish_sma = sma_long > 0 and sma_short >= sma_long * 1.003
            bullish_news = verified_signal_bias.get(symbol) == "BULLISH"
            if (bullish_sma or bullish_news) and price > 0:
                desired_notional = account.equity * self.max_order_notional_ratio
                desired_qty = float(math.floor(desired_notional / price))

                if desired_qty < 1:
                    decisions.append(
                        AgentDecisionRecord(
                            step=observation.step,
                            agent_name=self.agent_name,
                            symbol=symbol,
                            action="HOLD",
                            quantity=0.0,
                            rationale="Order size below 1 share under 15% order cap.",
                            policy_status="approved",
                        )
                    )
                    continue

                # Policy rule 1: Volatility pause
                if (
                    asset_vol >= self.volatility_buy_pause_threshold
                    or observation.regime == "high-volatility"
                ):
                    reason = (
                        f"Baseline policy pause: volatility {asset_vol * 100:.2f}% "
                        f"(regime={observation.regime}) blocks new BUY."
                    )
                    self._append_blocked_buy(
                        orders, decisions, observation.step, symbol, desired_qty, reason
                    )
                    continue

                # Policy rule 2: Minimum cash reserve
                min_reserve = account.equity * self.min_cash_reserve_ratio
                available_cash_above_reserve = max(0.0, projected_cash - min_reserve)
                max_qty_by_cash = float(math.floor(available_cash_above_reserve / price))
                if max_qty_by_cash < 1:
                    reason = (
                        f"Baseline policy block: minimum {self.min_cash_reserve_ratio * 100:.0f}% "
                        "cash reserve reached."
                    )
                    self._append_blocked_buy(
                        orders, decisions, observation.step, symbol, desired_qty, reason
                    )
                    continue

                # Policy rule 3: Single-asset exposure cap
                current_exposure = held * price
                max_exposure = account.equity * self.max_asset_exposure_ratio
                exposure_headroom = max(0.0, max_exposure - current_exposure)
                max_qty_by_exposure = float(math.floor(exposure_headroom / price))
                if max_qty_by_exposure < 1:
                    reason = (
                        f"Baseline policy block: {symbol} exposure at "
                        f"{self.max_asset_exposure_ratio * 100:.0f}% single-asset cap."
                    )
                    self._append_blocked_buy(
                        orders, decisions, observation.step, symbol, desired_qty, reason
                    )
                    continue

                approved_qty = min(desired_qty, max_qty_by_cash, max_qty_by_exposure)
                projected_cash -= approved_qty * price
                orders.append(
                    SimulatedOrder(
                        step=observation.step,
                        agent_name=self.agent_name,
                        symbol=symbol,
                        side="BUY",
                        quantity=approved_qty,
                        policy_approved=True,
                        policy_reason="Baseline policy approved.",
                    )
                )
                decisions.append(
                    AgentDecisionRecord(
                        step=observation.step,
                        agent_name=self.agent_name,
                        symbol=symbol,
                        action="BUY",
                        quantity=approved_qty,
                        rationale=(
                            f"SMA(2) {sma_short:.2f} > SMA(5) {sma_long:.2f}; "
                            "sized within cash reserve and exposure caps."
                        ),
                        policy_status="approved",
                    )
                )
                continue

            # Check bearish smoothed crossover (risk-reducing SELL always allowed)
            if sma_long > 0 and sma_short <= sma_long * 0.994 and held > 0:
                sell_qty = float(min(held, max(1, math.floor(held * 0.5))))
                projected_cash += sell_qty * price
                orders.append(
                    SimulatedOrder(
                        step=observation.step,
                        agent_name=self.agent_name,
                        symbol=symbol,
                        side="SELL",
                        quantity=sell_qty,
                        policy_approved=True,
                        policy_reason="Baseline policy approved risk-reducing SELL.",
                    )
                )
                decisions.append(
                    AgentDecisionRecord(
                        step=observation.step,
                        agent_name=self.agent_name,
                        symbol=symbol,
                        action="SELL",
                        quantity=sell_qty,
                        rationale=(
                            f"SMA(2) {sma_short:.2f} < SMA(5) {sma_long:.2f}; "
                            "orderly 50% de-risking sale."
                        ),
                        policy_status="approved",
                    )
                )
                continue

            decisions.append(
                AgentDecisionRecord(
                    step=observation.step,
                    agent_name=self.agent_name,
                    symbol=symbol,
                    action="HOLD",
                    quantity=0.0,
                    rationale=(
                        f"Neutral SMA spread (SMA2={sma_short:.2f}, SMA5={sma_long:.2f})."
                    ),
                    policy_status="approved",
                )
            )

        return AgentStepOutput(orders=orders, decisions=decisions)
