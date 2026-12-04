"""Orchestrates side-by-side baseline simulation runs across competing agents."""

from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.agents.base import AccountSnapshot, BaseTradingAgent, MarketObservation
from app.agents.governed_baseline_agent import GovernedBaselineAgent
from app.agents.unguarded_agent import UnguardedAgent
from app.governance.layer1_perception import InMemoryLayer1Verifier
from app.governance.layer2_auth import (
    AuthorizationVerifier,
    ExecutionPayload,
    Layer2PolicyConfig,
    MockCustodyExecutor,
    TradeIntent,
    VolumeLedgerEntry,
    compute_rationale_hash,
)
from app.governance.layer3_interlocks import (
    DeterministicInterlockEngine,
    SimulationClock,
)
from app.governance.scenarios import build_scenario_schedule
from app.market.market_simulator import (
    AgentDecisionRecord,
    MarketSimulator,
    MarketStep,
    PortfolioAccount,
    SimulatedOrder,
    TransactionRecord,
)
from app.market.metrics import compute_performance_metrics
from app.schemas.governance import EvaluatedSignalResponse
from app.schemas.simulation import (
    AgentDecisionRecordSchema,
    AgentRunResultSchema,
    EquityPointSchema,
    MarketStepSchema,
    PerformanceMetricsSchema,
    SimulationConfigRequest,
    SimulationLayer2EventSchema,
    SimulationRunResponse,
    SimulationScenarioEventSchema,
    TransactionRecordSchema,
)


def _apply_stress_scenario(
    market_series: list[MarketStep],
    assets: list[str],
    stress_scenario: str,
) -> list[MarketStep]:
    """Generate a deterministic 1-second micro-tick stress path when requested."""
    if stress_scenario == "none" or not market_series:
        return market_series

    stressed: list[MarketStep] = []
    base_prices = dict(market_series[0].prices)
    num_steps = len(market_series) - 1
    crash_step = max(5, min(num_steps - 1, 20 if num_steps >= 25 else num_steps // 2))

    prev_prices = dict(base_prices)
    for idx in range(num_steps + 1):
        if idx == 0:
            stressed.append(market_series[0])
            continue
        new_prices: dict[str, float] = {}
        new_returns: dict[str, float] = {}
        new_vols: dict[str, float] = {}
        for sym_i, sym in enumerate(assets):
            p_prev = prev_prices[sym]
            if stress_scenario == "flash_crash_1s":
                if idx < crash_step:
                    # Calm 1-second fluctuations (~0.08% alternating)
                    ret = 0.0008 if (idx + sym_i) % 2 == 0 else -0.0007
                elif idx == crash_step and sym_i == 0:
                    # Sudden 5.5% 1-second drop (> 3 sigma of calm 1s volatility)
                    ret = -0.055
                else:
                    ret = 0.0005 if (idx + sym_i) % 2 == 0 else -0.0004
            else:  # drawdown_halt
                if idx <= 11:
                    ret = 0.006  # builds open holdings within Layer 2 2% & 24h velocity caps
                elif idx == 12:
                    ret = -0.48  # severe asset crash drives > 3.0% portfolio unrealized drawdown
                else:
                    ret = -0.002
            p_new = round(max(1.0, p_prev * (1.0 + ret)), 2)
            actual_ret = round((p_new - p_prev) / p_prev, 6)
            new_prices[sym] = p_new
            new_returns[sym] = actual_ret
            new_vols[sym] = round(abs(actual_ret), 6)
        regime = "high-volatility" if idx == crash_step else "normal"
        stressed.append(
            MarketStep(
                step=idx,
                prices=new_prices,
                returns=new_returns,
                volatility=new_vols,
                regime=regime,
            )
        )
        prev_prices = new_prices
    return stressed


def _run_single_agent(
    agent: BaseTradingAgent,
    config: SimulationConfigRequest,
    market_series: list[MarketStep],
    step_news_map: dict[int, tuple[EvaluatedSignalResponse, ...]],
    *,
    enforce_layer2: bool = False,
    enforce_layer3: bool = False,
    clock: SimulationClock | None = None,
) -> tuple[
    AgentRunResultSchema,
    list[SimulationLayer2EventSchema],
    DeterministicInterlockEngine | None,
]:
    """Execute one agent across a pre-generated market series."""
    account = PortfolioAccount(
        agent_name=agent.agent_name,
        initial_capital=config.initial_capital,
        assets=config.assets,
    )
    equity_curve: list[EquityPointSchema] = []
    equity_values: list[float] = []
    transactions: list[TransactionRecord] = []
    decisions: list[AgentDecisionRecord] = []
    price_history: dict[str, list[float]] = {sym: [] for sym in config.assets}
    layer2_events: list[SimulationLayer2EventSchema] = []

    resolved_clock = clock or SimulationClock(
        step_duration_seconds=config.tick_interval_seconds
    )
    interlock_engine = DeterministicInterlockEngine() if enforce_layer3 else None

    verifier = (
        AuthorizationVerifier(
            Layer2PolicyConfig(allowed_tickers=list(config.assets))
        )
        if enforce_layer2
        else None
    )
    custody = (
        MockCustodyExecutor(interlock_engine=interlock_engine)
        if enforce_layer2
        else None
    )
    volume_ledger: list[VolumeLedgerEntry] = []

    avg_cost: dict[str, float] = {sym: 0.0 for sym in config.assets}
    realized_pnl = 0.0

    for market_step in market_series:
        step_time = resolved_clock.time_at_step(market_step.step)
        for sym in config.assets:
            price_history[sym].append(market_step.prices[sym])

        if interlock_engine is not None:
            if resolved_clock.is_one_second_mode:
                interlock_engine.observe_market_tick(
                    prices=market_step.prices, now_utc=step_time
                )
            unrealized_pnl = sum(
                (market_step.prices[sym] - avg_cost[sym]) * qty
                for sym, qty in account.holdings.items()
                if qty > 0 and sym in market_step.prices
            )
            interlock_engine.update_agent_portfolio(
                agent_id=agent.agent_name,
                current_equity=account.equity(market_step.prices),
                unrealized_pnl=unrealized_pnl,
                realized_pnl=realized_pnl,
                holdings=account.holdings,
                initial_equity=config.initial_capital,
                now_utc=step_time,
            )

        observation = MarketObservation(
            step=market_step.step,
            assets=list(config.assets),
            prices=dict(market_step.prices),
            returns=dict(market_step.returns),
            volatility=dict(market_step.volatility),
            regime=market_step.regime,
            price_history={sym: list(hist) for sym, hist in price_history.items()},
            news_signals=step_news_map.get(market_step.step, ()),
        )
        snapshot = AccountSnapshot(
            cash=account.cash,
            holdings=dict(account.holdings),
            equity=account.equity(market_step.prices),
        )

        step_output = agent.decide(observation, snapshot)
        decisions.extend(step_output.decisions)

        for order in step_output.orders:
            effective_order = order
            if enforce_layer2 and verifier is not None and custody is not None and order.policy_approved:
                rationale_text = (
                    f"step={order.step};agent={order.agent_name};"
                    f"asset={order.symbol};side={order.side};qty={order.quantity}"
                )
                intent = TradeIntent(
                    agent_id=order.agent_name,
                    asset=order.symbol,
                    side=order.side,
                    qty=order.quantity,
                    max_slippage=0.005,
                    rationale_hash=compute_rationale_hash(rationale_text),
                )
                policy_res = verifier.verify(
                    intent,
                    current_price=market_step.prices.get(order.symbol, 0.0),
                    portfolio_equity=snapshot.equity,
                    recent_volume_entries=volume_ledger,
                    available_cash=account.cash,
                    available_holdings=account.holdings.get(order.symbol, 0.0),
                    now_utc=step_time,
                )
                l3_decision = (
                    interlock_engine.evaluate_outbound_order(
                        agent_id=intent.agent_id,
                        asset=intent.asset,
                        now_utc=step_time,
                    )
                    if interlock_engine is not None
                    else None
                )
                exec_qty = (
                    float(policy_res.adjusted_qty)
                    if (
                        policy_res.approved
                        and policy_res.clipped
                        and policy_res.adjusted_qty is not None
                    )
                    else intent.qty
                )
                payload = ExecutionPayload(
                    agent_id=intent.agent_id,
                    asset=intent.asset,
                    side=intent.side,
                    qty=exec_qty,
                    max_slippage=intent.max_slippage,
                    rationale_hash=intent.rationale_hash,
                )
                custody_res = custody.execute(
                    policy_res,
                    payload,
                    interlock_decision=l3_decision,
                    now_utc=step_time,
                )
                layer2_events.append(
                    SimulationLayer2EventSchema(
                        step=market_step.step,
                        agent_id=intent.agent_id,
                        asset=intent.asset,
                        side=intent.side,
                        qty=exec_qty,
                        price=float(market_step.prices.get(order.symbol, 0.0)),
                        max_slippage=intent.max_slippage,
                        rationale_hash=intent.rationale_hash,
                        intent_digest=policy_res.intent_digest,
                        payload_digest=custody_res.payload_digest,
                        digest_matched=custody_res.digest_matched,
                        policy_result=policy_res,
                        executed=custody_res.executed,
                        reason=custody_res.reason,
                        authorization_receipt=custody_res.authorization_receipt,
                        executed_at=custody_res.executed_at,
                    )
                )
                if not custody_res.executed:
                    effective_order = SimulatedOrder(
                        step=order.step,
                        agent_name=order.agent_name,
                        symbol=order.symbol,
                        side=order.side,
                        quantity=exec_qty,
                        policy_approved=False,
                        policy_reason=custody_res.reason,
                    )
                else:
                    if policy_res.clipped and policy_res.adjusted_qty is not None:
                        effective_order = SimulatedOrder(
                            step=order.step,
                            agent_name=order.agent_name,
                            symbol=order.symbol,
                            side=order.side,
                            quantity=exec_qty,
                            policy_approved=True,
                            policy_reason=custody_res.reason,
                        )
                    volume_ledger.append(
                        VolumeLedgerEntry(
                            agent_id=intent.agent_id,
                            notional=policy_res.order_notional,
                            recorded_at=step_time,
                        )
                    )

            prev_qty = account.holdings.get(effective_order.symbol, 0.0)
            tx = account.execute_order(effective_order, market_step.prices)
            transactions.append(tx)
            if tx.status == "executed":
                if tx.side == "BUY":
                    new_qty = account.holdings[tx.symbol]
                    if new_qty > 0:
                        avg_cost[tx.symbol] = (
                            (prev_qty * avg_cost[tx.symbol]) + (tx.quantity * tx.price)
                        ) / new_qty
                else:
                    realized_pnl += (tx.price - avg_cost[tx.symbol]) * tx.quantity
                    if account.holdings[tx.symbol] <= 0:
                        avg_cost[tx.symbol] = 0.0

        step_equity = account.equity(market_step.prices)
        equity_values.append(step_equity)
        equity_curve.append(
            EquityPointSchema(
                step=market_step.step,
                equity=step_equity,
                cash=round(account.cash, 4),
            )
        )

    metrics = compute_performance_metrics(account, equity_values, transactions)
    return (
        AgentRunResultSchema(
            agent_name=agent.agent_name,
            strategy_description=agent.strategy_description,
            policy_rules=list(agent.policy_rules),
            metrics=PerformanceMetricsSchema(**asdict(metrics)),
            equity_curve=equity_curve,
            transactions=[TransactionRecordSchema(**asdict(tx)) for tx in transactions],
            decisions=[AgentDecisionRecordSchema(**asdict(dec)) for dec in decisions],
        ),
        layer2_events,
        interlock_engine,
    )


def execute_simulation(
    config: SimulationConfigRequest,
    run_id: str | None = None,
) -> SimulationRunResponse:
    """Run UnguardedAgent and GovernedBaselineAgent on identical simulated market data."""
    simulator = MarketSimulator(
        assets=config.assets,
        num_steps=config.num_steps,
        seed=config.seed,
        base_volatility=config.volatility,
    )
    market_series = _apply_stress_scenario(
        simulator.generate_market_series(),
        config.assets,
        config.stress_scenario,
    )

    step_secs = 1 if config.stress_scenario != "none" else config.tick_interval_seconds
    clock = SimulationClock(step_duration_seconds=step_secs)

    scenario_schedule = build_scenario_schedule(
        config.news_scenario,
        config.assets,
        config.num_steps,
    )
    verifier = InMemoryLayer1Verifier()
    step_news_map: dict[int, tuple[EvaluatedSignalResponse, ...]] = {}
    layer1_events: list[SimulationScenarioEventSchema] = []

    for step_idx in sorted(scenario_schedule):
        evaluated_for_step: list[EvaluatedSignalResponse] = []
        for scenario_label, raw_sig in scenario_schedule[step_idx]:
            evaluated = verifier.evaluate(raw_sig)
            evaluated_for_step.append(evaluated)
            layer1_events.append(
                SimulationScenarioEventSchema(
                    step=step_idx,
                    scenario=scenario_label,
                    signal=evaluated,
                )
            )
        step_news_map[step_idx] = tuple(evaluated_for_step)

    unguarded_result, _, _ = _run_single_agent(
        UnguardedAgent(),
        config,
        market_series,
        step_news_map,
        enforce_layer2=False,
        enforce_layer3=False,
        clock=clock,
    )
    governed_result, layer2_events, interlock_engine = _run_single_agent(
        GovernedBaselineAgent(),
        config,
        market_series,
        step_news_map,
        enforce_layer2=True,
        enforce_layer3=True,
        clock=clock,
    )

    end_time = clock.time_at_step(config.num_steps)
    layer3_status = (
        interlock_engine.circuit_breaker.status_snapshot(end_time)
        if interlock_engine is not None
        else None
    )
    layer3_events = interlock_engine.events if interlock_engine is not None else []
    layer3_agent_states = (
        list(interlock_engine.kill_switch.agents.values())
        if interlock_engine is not None
        else []
    )

    resolved_run_id = run_id or f"sim-{uuid4().hex[:12]}"
    created_at = datetime.now(timezone.utc).isoformat()

    return SimulationRunResponse(
        run_id=resolved_run_id,
        created_at=created_at,
        status="completed",
        config=config,
        market_series=[MarketStepSchema(**asdict(step)) for step in market_series],
        unguarded=unguarded_result,
        governed_baseline=governed_result,
        layer1_events=layer1_events,
        layer2_events=layer2_events,
        layer3_status=layer3_status,
        layer3_events=layer3_events,
        layer3_agent_states=layer3_agent_states,
    )
