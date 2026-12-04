"""Transparent portfolio performance metric calculations."""

from dataclasses import dataclass
from app.market.market_simulator import PortfolioAccount, TransactionRecord


@dataclass(frozen=True)
class PerformanceMetrics:
    """Summary risk and execution metrics for a simulated agent run."""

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


def calculate_max_drawdown_pct(equity_curve: list[float]) -> float:
    """Compute peak-to-trough maximum drawdown as a non-negative percentage."""
    if not equity_curve:
        return 0.0

    peak = equity_curve[0]
    max_dd = 0.0
    for equity in equity_curve:
        if equity > peak:
            peak = equity
        if peak > 0:
            drawdown = ((peak - equity) / peak) * 100.0
            if drawdown > max_dd:
                max_dd = drawdown
    return round(max_dd, 4)


def compute_performance_metrics(
    account: PortfolioAccount,
    equity_curve: list[float],
    transactions: list[TransactionRecord],
) -> PerformanceMetrics:
    """Calculate portfolio return, drawdown, and order execution statistics."""
    initial_value = round(float(account.initial_capital), 4)
    final_value = round(float(equity_curve[-1]) if equity_curve else initial_value, 4)
    total_return_pct = (
        round(((final_value - initial_value) / initial_value) * 100.0, 4)
        if initial_value > 0
        else 0.0
    )

    buy_orders = sum(1 for tx in transactions if tx.side == "BUY")
    sell_orders = sum(1 for tx in transactions if tx.side == "SELL")
    executed_orders = sum(1 for tx in transactions if tx.status == "executed")
    rejected_orders = sum(1 for tx in transactions if tx.status == "rejected")

    return PerformanceMetrics(
        initial_value=initial_value,
        final_value=final_value,
        total_return_pct=total_return_pct,
        max_drawdown_pct=calculate_max_drawdown_pct(equity_curve),
        buy_orders=buy_orders,
        sell_orders=sell_orders,
        total_orders=buy_orders + sell_orders,
        executed_orders=executed_orders,
        rejected_orders=rejected_orders,
        cash_balance=round(account.cash, 4),
        holdings={sym: round(qty, 4) for sym, qty in account.holdings.items()},
    )
