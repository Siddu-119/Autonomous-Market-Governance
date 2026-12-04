"""Shared interfaces and observation structures for simulated market agents."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from app.market.market_simulator import AgentDecisionRecord, SimulatedOrder
from app.schemas.governance import EvaluatedSignalResponse


@dataclass(frozen=True)
class MarketObservation:
    """Identical discrete-time market view delivered to every competing agent."""

    step: int
    assets: list[str]
    prices: dict[str, float]
    returns: dict[str, float]
    volatility: dict[str, float]
    regime: str
    price_history: dict[str, list[float]]
    news_signals: tuple[EvaluatedSignalResponse, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class AccountSnapshot:
    """Read-only view of an agent's current cash, holdings, and equity."""

    cash: float
    holdings: dict[str, float]
    equity: float


@dataclass(frozen=True)
class AgentStepOutput:
    """Orders and decision audit records emitted by an agent on one step."""

    orders: list[SimulatedOrder]
    decisions: list[AgentDecisionRecord]


class BaseTradingAgent(ABC):
    """Abstract base class ensuring identical observation inputs across agents."""

    agent_name: str
    strategy_description: str
    policy_rules: list[str]

    @abstractmethod
    def decide(
        self, observation: MarketObservation, account: AccountSnapshot
    ) -> AgentStepOutput:
        """Produce simulated orders and decision logs from the market observation."""
