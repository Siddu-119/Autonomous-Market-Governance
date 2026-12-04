"""Deterministic discrete-time synthetic financial market simulator.

Strictly an academic simulation using synthetic tickers and PRNG-generated
price series. Never connects to real exchanges, brokers, or live market feeds.
"""

from dataclasses import dataclass, field
import math
import random
from typing import Literal

OrderSide = Literal["BUY", "SELL"]
ActionType = Literal["BUY", "SELL", "HOLD"]

DEFAULT_INITIAL_PRICES: dict[str, float] = {
    "SIM-ALPHA": 100.0,
    "SIM-BETA": 75.0,
    "SIM-GAMMA": 140.0,
    "SIM-DELTA": 60.0,
    "SIM-EPSILON": 120.0,
}


@dataclass(frozen=True)
class MarketStep:
    """Single discrete-time market snapshot."""

    step: int
    prices: dict[str, float]
    returns: dict[str, float]
    volatility: dict[str, float]
    regime: str


@dataclass(frozen=True)
class SimulatedOrder:
    """Trade order submitted by an agent before market execution."""

    step: int
    agent_name: str
    symbol: str
    side: OrderSide
    quantity: float
    policy_approved: bool = True
    policy_reason: str = "Approved"


@dataclass(frozen=True)
class TransactionRecord:
    """Recorded outcome of an executed or rejected simulated order."""

    step: int
    agent_name: str
    symbol: str
    side: OrderSide
    quantity: float
    price: float
    notional: float
    status: Literal["executed", "rejected"]
    reason: str
    cash_after: float
    equity_after: float


@dataclass(frozen=True)
class AgentDecisionRecord:
    """Audit record of every per-step agent decision, including HOLD."""

    step: int
    agent_name: str
    symbol: str
    action: ActionType
    quantity: float
    rationale: str
    policy_status: Literal["unconstrained", "approved", "blocked"]


@dataclass
class PortfolioAccount:
    """Tracks cash, asset holdings, and equity for one simulated agent."""

    agent_name: str
    initial_capital: float
    assets: list[str]
    cash: float = field(init=False)
    holdings: dict[str, float] = field(init=False)

    def __post_init__(self) -> None:
        if self.initial_capital <= 0:
            raise ValueError("initial_capital must be positive.")
        self.cash = round(float(self.initial_capital), 4)
        self.holdings = {symbol: 0.0 for symbol in self.assets}

    def equity(self, prices: dict[str, float]) -> float:
        """Compute total portfolio value (cash + mark-to-market holdings)."""
        holdings_value = sum(
            self.holdings.get(symbol, 0.0) * prices[symbol]
            for symbol in self.assets
            if symbol in prices
        )
        return round(self.cash + holdings_value, 4)

    def asset_exposure(self, symbol: str, prices: dict[str, float]) -> float:
        """Compute current market value held in a single asset."""
        return round(self.holdings.get(symbol, 0.0) * prices.get(symbol, 0.0), 4)

    def execute_order(
        self, order: SimulatedOrder, current_prices: dict[str, float]
    ) -> TransactionRecord:
        """Validate and settle a simulated order against current prices."""
        price = current_prices.get(order.symbol, 0.0)
        notional = round(order.quantity * price, 4)

        if not order.policy_approved:
            return TransactionRecord(
                step=order.step,
                agent_name=self.agent_name,
                symbol=order.symbol,
                side=order.side,
                quantity=order.quantity,
                price=price,
                notional=notional,
                status="rejected",
                reason=order.policy_reason,
                cash_after=self.cash,
                equity_after=self.equity(current_prices),
            )

        if order.symbol not in current_prices:
            return TransactionRecord(
                step=order.step,
                agent_name=self.agent_name,
                symbol=order.symbol,
                side=order.side,
                quantity=order.quantity,
                price=0.0,
                notional=0.0,
                status="rejected",
                reason=f"Unknown simulated asset: {order.symbol}",
                cash_after=self.cash,
                equity_after=self.equity(current_prices),
            )

        if order.quantity <= 0:
            return TransactionRecord(
                step=order.step,
                agent_name=self.agent_name,
                symbol=order.symbol,
                side=order.side,
                quantity=order.quantity,
                price=price,
                notional=0.0,
                status="rejected",
                reason="Order quantity must be greater than zero.",
                cash_after=self.cash,
                equity_after=self.equity(current_prices),
            )

        if order.side == "BUY":
            if notional > self.cash + 1e-9:
                return TransactionRecord(
                    step=order.step,
                    agent_name=self.agent_name,
                    symbol=order.symbol,
                    side=order.side,
                    quantity=order.quantity,
                    price=price,
                    notional=notional,
                    status="rejected",
                    reason="Insufficient simulated cash balance.",
                    cash_after=self.cash,
                    equity_after=self.equity(current_prices),
                )
            self.cash = round(self.cash - notional, 4)
            self.holdings[order.symbol] = round(
                self.holdings.get(order.symbol, 0.0) + order.quantity, 4
            )
            reason = "Simulated BUY order executed."
        else:
            available = self.holdings.get(order.symbol, 0.0)
            if order.quantity > available + 1e-9:
                return TransactionRecord(
                    step=order.step,
                    agent_name=self.agent_name,
                    symbol=order.symbol,
                    side=order.side,
                    quantity=order.quantity,
                    price=price,
                    notional=notional,
                    status="rejected",
                    reason="Insufficient simulated asset holdings.",
                    cash_after=self.cash,
                    equity_after=self.equity(current_prices),
                )
            self.cash = round(self.cash + notional, 4)
            self.holdings[order.symbol] = round(available - order.quantity, 4)
            reason = "Simulated SELL order executed."

        return TransactionRecord(
            step=order.step,
            agent_name=self.agent_name,
            symbol=order.symbol,
            side=order.side,
            quantity=order.quantity,
            price=price,
            notional=notional,
            status="executed",
            reason=reason,
            cash_after=self.cash,
            equity_after=self.equity(current_prices),
        )


def _rolling_std(values: list[float]) -> float:
    """Compute population standard deviation over a small window."""
    if len(values) < 2:
        return abs(values[0]) if values else 0.0
    mean = sum(values) / len(values)
    variance = sum((v - mean) ** 2 for v in values) / len(values)
    return round(math.sqrt(variance), 6)


class MarketSimulator:
    """Generates a deterministic multi-asset discrete-time price path."""

    def __init__(
        self,
        assets: list[str],
        num_steps: int = 60,
        seed: int = 42,
        base_volatility: float = 0.02,
        initial_prices: dict[str, float] | None = None,
    ) -> None:
        if not assets:
            raise ValueError("At least one simulated asset is required.")
        if num_steps < 1:
            raise ValueError("num_steps must be at least 1.")
        if base_volatility <= 0:
            raise ValueError("base_volatility must be positive.")

        self.assets = list(assets)
        self.num_steps = num_steps
        self.seed = seed
        self.base_volatility = base_volatility
        self.initial_prices = self._resolve_initial_prices(initial_prices)

    def _resolve_initial_prices(
        self, overrides: dict[str, float] | None
    ) -> dict[str, float]:
        resolved: dict[str, float] = {}
        for idx, symbol in enumerate(self.assets):
            if overrides and symbol in overrides:
                resolved[symbol] = round(float(overrides[symbol]), 2)
            elif symbol in DEFAULT_INITIAL_PRICES:
                resolved[symbol] = DEFAULT_INITIAL_PRICES[symbol]
            else:
                resolved[symbol] = round(80.0 + idx * 25.0, 2)
        return resolved

    def generate_market_series(self) -> list[MarketStep]:
        """Generate reproducible synthetic OHLC-close series across all steps."""
        rng = random.Random(self.seed)
        current_prices = dict(self.initial_prices)
        return_windows: dict[str, list[float]] = {sym: [] for sym in self.assets}

        series: list[MarketStep] = [
            MarketStep(
                step=0,
                prices=dict(current_prices),
                returns={sym: 0.0 for sym in self.assets},
                volatility={sym: 0.0 for sym in self.assets},
                regime="normal",
            )
        ]

        shock_steps_remaining = 0
        shock_bias = 0.0

        for step in range(1, self.num_steps + 1):
            if shock_steps_remaining == 0 and rng.random() < 0.08:
                shock_steps_remaining = rng.randint(3, 5)
                shock_bias = -0.012 if rng.random() < 0.65 else 0.012

            vol_multiplier = 2.1 if shock_steps_remaining > 0 else 1.0
            drift_bias = shock_bias if shock_steps_remaining > 0 else 0.0008
            if shock_steps_remaining > 0:
                shock_steps_remaining -= 1

            market_factor = rng.gauss(drift_bias, self.base_volatility * 0.55 * vol_multiplier)
            step_returns: dict[str, float] = {}
            step_vols: dict[str, float] = {}

            for symbol in self.assets:
                idio = rng.gauss(0.0, self.base_volatility * 0.85 * vol_multiplier)
                ret = max(-0.25, min(0.25, 0.55 * market_factor + idio))
                new_price = round(max(1.0, current_prices[symbol] * (1.0 + ret)), 2)
                actual_ret = round((new_price - current_prices[symbol]) / current_prices[symbol], 6)
                current_prices[symbol] = new_price

                window = return_windows[symbol]
                window.append(actual_ret)
                if len(window) > 5:
                    window.pop(0)

                step_returns[symbol] = actual_ret
                step_vols[symbol] = _rolling_std(window)

            avg_ret = sum(step_returns.values()) / len(self.assets)
            max_vol = max(step_vols.values()) if step_vols else 0.0
            if max_vol >= self.base_volatility * 1.45:
                regime = "high-volatility"
            elif avg_ret <= -0.012:
                regime = "selloff"
            elif avg_ret >= 0.012:
                regime = "rally"
            else:
                regime = "normal"

            series.append(
                MarketStep(
                    step=step,
                    prices=dict(current_prices),
                    returns=step_returns,
                    volatility=step_vols,
                    regime=regime,
                )
            )

        return series
