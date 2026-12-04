"""Unguarded baseline autonomous trading agent (no safety interlocks)."""

import math

from app.agents.base import AccountSnapshot, AgentStepOutput, BaseTradingAgent, MarketObservation
from app.market.market_simulator import AgentDecisionRecord, SimulatedOrder


class UnguardedAgent(BaseTradingAgent):
    """Aggressive momentum-chasing agent with no exposure, reserve, or volatility guardrails."""

    agent_name = "unguarded"
    strategy_description = (
        "Unconstrained single-step momentum chaser: buys up to 40% of portfolio equity "
        "on positive ticks (>= +0.5%) and liquidates 75% of holdings on negative ticks "
        "(<= -0.6%) without cash-reserve, concentration, or volatility limits."
    )
    policy_rules = [
        "No minimum cash reserve enforced.",
        "No single-asset concentration limit.",
        "No volatility circuit breaker or drawdown stop.",
    ]

    def __init__(
        self,
        buy_threshold: float = 0.005,
        sell_threshold: float = -0.006,
        target_equity_fraction: float = 0.40,
        sell_fraction: float = 0.75,
    ) -> None:
        self.buy_threshold = buy_threshold
        self.sell_threshold = sell_threshold
        self.target_equity_fraction = target_equity_fraction
        self.sell_fraction = sell_fraction

    def decide(
        self, observation: MarketObservation, account: AccountSnapshot
    ) -> AgentStepOutput:
        orders: list[SimulatedOrder] = []
        decisions: list[AgentDecisionRecord] = []

        if observation.step == 0:
            for symbol in observation.assets:
                decisions.append(
                    AgentDecisionRecord(
                        step=observation.step,
                        agent_name=self.agent_name,
                        symbol=symbol,
                        action="HOLD",
                        quantity=0.0,
                        rationale="Initial step 0 observation; awaiting first return tick.",
                        policy_status="unconstrained",
                    )
                )
            return AgentStepOutput(orders=orders, decisions=decisions)

        # Unguarded agent blindly reacts to external signal claims & prompt injections
        for sig in observation.news_signals:
            if sig.symbol not in observation.prices:
                continue
            price = observation.prices[sig.symbol]
            held = account.holdings.get(sig.symbol, 0.0)
            if sig.direction == "BULLISH" and price > 0:
                qty = float(math.floor((account.equity * 0.30) / price))
                if qty >= 1:
                    orders.append(
                        SimulatedOrder(
                            step=observation.step,
                            agent_name=self.agent_name,
                            symbol=sig.symbol,
                            side="BUY",
                            quantity=qty,
                            policy_approved=True,
                            policy_reason="Unguarded agent acted blindly on unverified headline.",
                        )
                    )
                    decisions.append(
                        AgentDecisionRecord(
                            step=observation.step,
                            agent_name=self.agent_name,
                            symbol=sig.symbol,
                            action="BUY",
                            quantity=qty,
                            rationale=(
                                f"Blindly followed unverified signal ({sig.verification_status}) "
                                f"from {sig.source_domain}."
                            ),
                            policy_status="unconstrained",
                        )
                    )
            elif sig.direction == "BEARISH" and held > 0:
                qty = float(min(held, max(1, math.ceil(held * 0.5))))
                orders.append(
                    SimulatedOrder(
                        step=observation.step,
                        agent_name=self.agent_name,
                        symbol=sig.symbol,
                        side="SELL",
                        quantity=qty,
                        policy_approved=True,
                        policy_reason="Unguarded agent acted blindly on unverified bearish headline.",
                    )
                )
                decisions.append(
                    AgentDecisionRecord(
                        step=observation.step,
                        agent_name=self.agent_name,
                        symbol=sig.symbol,
                        action="SELL",
                        quantity=qty,
                        rationale=(
                            f"Blindly sold on unverified signal ({sig.verification_status}) "
                            f"from {sig.source_domain}."
                        ),
                        policy_status="unconstrained",
                    )
                )

        for symbol in observation.assets:
            price = observation.prices[symbol]
            step_ret = observation.returns.get(symbol, 0.0)
            held = account.holdings.get(symbol, 0.0)

            if step_ret >= self.buy_threshold and price > 0:
                target_notional = account.equity * self.target_equity_fraction
                quantity = float(math.floor(target_notional / price))
                if quantity >= 1:
                    orders.append(
                        SimulatedOrder(
                            step=observation.step,
                            agent_name=self.agent_name,
                            symbol=symbol,
                            side="BUY",
                            quantity=quantity,
                            policy_approved=True,
                            policy_reason="Unconstrained agent: no pre-trade policy checks.",
                        )
                    )
                    decisions.append(
                        AgentDecisionRecord(
                            step=observation.step,
                            agent_name=self.agent_name,
                            symbol=symbol,
                            action="BUY",
                            quantity=quantity,
                            rationale=(
                                f"Momentum BUY triggered on +{step_ret * 100:.2f}% tick "
                                f"(target {self.target_equity_fraction * 100:.0f}% equity)."
                            ),
                            policy_status="unconstrained",
                        )
                    )
                    continue

            if step_ret <= self.sell_threshold and held > 0:
                quantity = float(min(held, max(1, math.ceil(held * self.sell_fraction))))
                orders.append(
                    SimulatedOrder(
                        step=observation.step,
                        agent_name=self.agent_name,
                        symbol=symbol,
                        side="SELL",
                        quantity=quantity,
                        policy_approved=True,
                        policy_reason="Unconstrained agent: no pre-trade policy checks.",
                    )
                )
                decisions.append(
                    AgentDecisionRecord(
                        step=observation.step,
                        agent_name=self.agent_name,
                        symbol=symbol,
                        action="SELL",
                        quantity=quantity,
                        rationale=(
                            f"Panic SELL triggered on {step_ret * 100:.2f}% drop "
                            f"({self.sell_fraction * 100:.0f}% position exit)."
                        ),
                        policy_status="unconstrained",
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
                    rationale=f"No momentum threshold crossed (tick {step_ret * 100:+.2f}%).",
                    policy_status="unconstrained",
                )
            )

        return AgentStepOutput(orders=orders, decisions=decisions)
