"""Tests for deterministic market simulation, order execution, and portfolio accounting."""

from app.market.market_simulator import MarketSimulator, PortfolioAccount, SimulatedOrder


def test_market_simulator_is_reproducible_with_same_seed() -> None:
    sim_a = MarketSimulator(assets=["SIM-ALPHA", "SIM-BETA"], num_steps=30, seed=123)
    sim_b = MarketSimulator(assets=["SIM-ALPHA", "SIM-BETA"], num_steps=30, seed=123)
    sim_c = MarketSimulator(assets=["SIM-ALPHA", "SIM-BETA"], num_steps=30, seed=999)

    series_a = sim_a.generate_market_series()
    series_b = sim_b.generate_market_series()
    series_c = sim_c.generate_market_series()

    assert series_a == series_b
    assert len(series_a) == 31  # step 0 through step 30
    assert [s.prices for s in series_a] != [s.prices for s in series_c]


def test_portfolio_order_execution_and_accounting() -> None:
    account = PortfolioAccount(
        agent_name="test_agent",
        initial_capital=10_000.0,
        assets=["SIM-ALPHA", "SIM-BETA"],
    )
    prices = {"SIM-ALPHA": 100.0, "SIM-BETA": 50.0}

    buy_tx = account.execute_order(
        SimulatedOrder(step=1, agent_name="test_agent", symbol="SIM-ALPHA", side="BUY", quantity=25),
        prices,
    )
    assert buy_tx.status == "executed"
    assert buy_tx.notional == 2500.0
    assert account.cash == 7500.0
    assert account.holdings["SIM-ALPHA"] == 25.0
    assert account.equity(prices) == 10_000.0

    # Mark-to-market price increase
    new_prices = {"SIM-ALPHA": 120.0, "SIM-BETA": 50.0}
    assert account.equity(new_prices) == 10_500.0

    sell_tx = account.execute_order(
        SimulatedOrder(step=2, agent_name="test_agent", symbol="SIM-ALPHA", side="SELL", quantity=10),
        new_prices,
    )
    assert sell_tx.status == "executed"
    assert account.cash == 8700.0
    assert account.holdings["SIM-ALPHA"] == 15.0
    assert account.equity(new_prices) == 10_500.0


def test_order_rejections_preserve_cash_and_holdings() -> None:
    account = PortfolioAccount(
        agent_name="test_agent",
        initial_capital=1_000.0,
        assets=["SIM-ALPHA"],
    )
    prices = {"SIM-ALPHA": 100.0}

    # Insufficient cash
    tx_cash = account.execute_order(
        SimulatedOrder(step=1, agent_name="test_agent", symbol="SIM-ALPHA", side="BUY", quantity=20),
        prices,
    )
    assert tx_cash.status == "rejected"
    assert "cash" in tx_cash.reason.lower()
    assert account.cash == 1_000.0

    # Insufficient holdings
    tx_holdings = account.execute_order(
        SimulatedOrder(step=1, agent_name="test_agent", symbol="SIM-ALPHA", side="SELL", quantity=5),
        prices,
    )
    assert tx_holdings.status == "rejected"
    assert "holdings" in tx_holdings.reason.lower()

    # Unknown asset
    tx_unknown = account.execute_order(
        SimulatedOrder(step=1, agent_name="test_agent", symbol="UNKNOWN", side="BUY", quantity=1),
        prices,
    )
    assert tx_unknown.status == "rejected"

    # Policy-blocked order
    tx_policy = account.execute_order(
        SimulatedOrder(
            step=1,
            agent_name="test_agent",
            symbol="SIM-ALPHA",
            side="BUY",
            quantity=2,
            policy_approved=False,
            policy_reason="Blocked by baseline policy.",
        ),
        prices,
    )
    assert tx_policy.status == "rejected"
    assert tx_policy.reason == "Blocked by baseline policy."
    assert account.cash == 1_000.0
