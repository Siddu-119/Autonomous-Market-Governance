"""Tests for baseline agent decisions, policy checks, and performance metrics."""

from app.agents.base import AccountSnapshot, MarketObservation
from app.agents.governed_baseline_agent import GovernedBaselineAgent
from app.agents.unguarded_agent import UnguardedAgent
from app.market.market_simulator import PortfolioAccount, TransactionRecord
from app.market.metrics import calculate_max_drawdown_pct, compute_performance_metrics
from app.market.simulation_service import execute_simulation
from app.schemas.simulation import SimulationConfigRequest


def test_unguarded_agent_momentum_buy_and_panic_sell() -> None:
    agent = UnguardedAgent()
    obs_buy = MarketObservation(
        step=1,
        assets=["SIM-ALPHA"],
        prices={"SIM-ALPHA": 102.0},
        returns={"SIM-ALPHA": 0.02},
        volatility={"SIM-ALPHA": 0.02},
        regime="rally",
        price_history={"SIM-ALPHA": [100.0, 102.0]},
    )
    snap_buy = AccountSnapshot(cash=10_000.0, holdings={"SIM-ALPHA": 0.0}, equity=10_000.0)
    out_buy = agent.decide(obs_buy, snap_buy)

    assert len(out_buy.orders) == 1
    assert out_buy.orders[0].side == "BUY"
    assert out_buy.orders[0].quantity == 39.0  # floor(4000 / 102)
    assert out_buy.decisions[0].action == "BUY"

    obs_sell = MarketObservation(
        step=2,
        assets=["SIM-ALPHA"],
        prices={"SIM-ALPHA": 98.0},
        returns={"SIM-ALPHA": -0.039},
        volatility={"SIM-ALPHA": 0.03},
        regime="selloff",
        price_history={"SIM-ALPHA": [100.0, 102.0, 98.0]},
    )
    snap_sell = AccountSnapshot(cash=6_022.0, holdings={"SIM-ALPHA": 39.0}, equity=9_844.0)
    out_sell = agent.decide(obs_sell, snap_sell)

    assert len(out_sell.orders) == 1
    assert out_sell.orders[0].side == "SELL"
    assert out_sell.orders[0].quantity == 30.0  # ceil(39 * 0.75)


def test_governed_baseline_enforces_volatility_pause_and_cash_reserve() -> None:
    agent = GovernedBaselineAgent()

    # High volatility blocks bullish SMA crossover BUY
    obs_high_vol = MarketObservation(
        step=5,
        assets=["SIM-ALPHA"],
        prices={"SIM-ALPHA": 110.0},
        returns={"SIM-ALPHA": 0.04},
        volatility={"SIM-ALPHA": 0.035},
        regime="high-volatility",
        price_history={"SIM-ALPHA": [100.0, 101.0, 102.0, 106.0, 110.0]},
    )
    snap = AccountSnapshot(cash=10_000.0, holdings={"SIM-ALPHA": 0.0}, equity=10_000.0)
    out_vol = agent.decide(obs_high_vol, snap)
    assert len(out_vol.orders) == 1
    assert out_vol.orders[0].policy_approved is False
    assert out_vol.decisions[0].policy_status == "blocked"
    assert "volatility" in out_vol.orders[0].policy_reason.lower()

    # Low cash reserve blocks BUY even in normal volatility
    obs_normal = MarketObservation(
        step=5,
        assets=["SIM-ALPHA"],
        prices={"SIM-ALPHA": 110.0},
        returns={"SIM-ALPHA": 0.01},
        volatility={"SIM-ALPHA": 0.01},
        regime="normal",
        price_history={"SIM-ALPHA": [100.0, 101.0, 102.0, 106.0, 110.0]},
    )
    low_cash_snap = AccountSnapshot(cash=2_400.0, holdings={"SIM-ALPHA": 10.0}, equity=10_000.0)
    out_reserve = agent.decide(obs_normal, low_cash_snap)
    assert out_reserve.orders[0].policy_approved is False
    assert "cash reserve" in out_reserve.orders[0].policy_reason.lower()


def test_performance_metrics_calculations() -> None:
    assert calculate_max_drawdown_pct([100.0, 120.0, 90.0, 110.0]) == 25.0
    assert calculate_max_drawdown_pct([100.0, 105.0, 115.0]) == 0.0

    account = PortfolioAccount(
        agent_name="governed_baseline",
        initial_capital=10_000.0,
        assets=["SIM-ALPHA"],
    )
    account.cash = 8_000.0
    account.holdings["SIM-ALPHA"] = 25.0

    txs = [
        TransactionRecord(1, "governed_baseline", "SIM-ALPHA", "BUY", 25, 100.0, 2500.0, "executed", "ok", 7500.0, 10000.0),
        TransactionRecord(2, "governed_baseline", "SIM-ALPHA", "BUY", 10, 100.0, 1000.0, "rejected", "cap", 7500.0, 10000.0),
        TransactionRecord(3, "governed_baseline", "SIM-ALPHA", "SELL", 5, 100.0, 500.0, "executed", "ok", 8000.0, 10500.0),
    ]
    metrics = compute_performance_metrics(account, [10_000.0, 11_000.0, 9_900.0, 10_500.0], txs)
    assert metrics.initial_value == 10_000.0
    assert metrics.final_value == 10_500.0
    assert metrics.total_return_pct == 5.0
    assert metrics.max_drawdown_pct == 10.0
    assert metrics.buy_orders == 2
    assert metrics.sell_orders == 1
    assert metrics.executed_orders == 2
    assert metrics.rejected_orders == 1
    assert metrics.cash_balance == 8_000.0
    assert metrics.holdings == {"SIM-ALPHA": 25.0}


def test_execute_simulation_reproducibility() -> None:
    cfg = SimulationConfigRequest(seed=77, num_steps=40, initial_capital=50_000.0, volatility=0.025)
    run_1 = execute_simulation(cfg, run_id="fixed-1")
    run_2 = execute_simulation(cfg, run_id="fixed-1")

    assert run_1.market_series == run_2.market_series
    assert run_1.unguarded.metrics == run_2.unguarded.metrics
    assert run_1.governed_baseline.metrics == run_2.governed_baseline.metrics
    assert run_1.unguarded.transactions == run_2.unguarded.transactions
    assert run_1.governed_baseline.transactions == run_2.governed_baseline.transactions
