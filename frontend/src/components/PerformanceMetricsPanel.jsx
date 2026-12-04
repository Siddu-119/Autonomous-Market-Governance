import React from "react";

function formatMoney(value) {
  return `$${Number(value).toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

function formatHoldings(holdings) {
  const entries = Object.entries(holdings || {});
  if (!entries.length) return "None";
  return entries.map(([sym, qty]) => `${sym}: ${qty}`).join(" · ");
}

function AgentMetricCard({ title, badge, tone, result }) {
  const m = result.metrics;
  const returnClass = m.total_return_pct >= 0 ? "metric-pos" : "metric-neg";

  return (
    <article className={`agent-card agent-tone-${tone}`}>
      <div className="agent-card-header">
        <div>
          <h4>{title}</h4>
          <p className="agent-strategy">{result.strategy_description}</p>
        </div>
        <span className={`agent-badge badge-${tone}`}>{badge}</span>
      </div>

      <div className="metrics-kpi-grid">
        <div className="kpi-item">
          <span>Initial Value</span>
          <strong>{formatMoney(m.initial_value)}</strong>
        </div>
        <div className="kpi-item">
          <span>Final Value</span>
          <strong>{formatMoney(m.final_value)}</strong>
        </div>
        <div className="kpi-item">
          <span>Total Return</span>
          <strong className={returnClass}>
            {m.total_return_pct >= 0 ? "+" : ""}
            {m.total_return_pct.toFixed(2)}%
          </strong>
        </div>
        <div className="kpi-item">
          <span>Max Drawdown</span>
          <strong className="metric-warn">{m.max_drawdown_pct.toFixed(2)}%</strong>
        </div>
        <div className="kpi-item">
          <span>Buy / Sell Orders</span>
          <strong>
            {m.buy_orders} / {m.sell_orders}
          </strong>
        </div>
        <div className="kpi-item">
          <span>Executed / Rejected</span>
          <strong>
            {m.executed_orders} / {m.rejected_orders}
          </strong>
        </div>
        <div className="kpi-item">
          <span>Cash Balance</span>
          <strong>{formatMoney(m.cash_balance)}</strong>
        </div>
        <div className="kpi-item">
          <span>Final Holdings</span>
          <strong className="holdings-text">{formatHoldings(m.holdings)}</strong>
        </div>
      </div>

      <div className="policy-list-box">
        <span className="policy-heading">Documented Policy Rules</span>
        <ul>
          {result.policy_rules.map((rule) => (
            <li key={rule}>{rule}</li>
          ))}
        </ul>
      </div>
    </article>
  );
}

export default function PerformanceMetricsPanel({ simulation }) {
  if (!simulation) {
    return null;
  }

  return (
    <section className="panel" aria-label="Agent Performance Metrics">
      <div className="panel-header">
        <div>
          <h3>Performance &amp; Execution Metrics Comparison</h3>
          <p>
            Observed metrics computed directly from simulated cash, holdings, and
            order logs.
          </p>
        </div>
      </div>

      <div className="agent-comparison-grid">
        <AgentMetricCard
          title="Unguarded Autonomous Agent"
          badge="Unconstrained"
          tone="unguarded"
          result={simulation.unguarded}
        />
        <AgentMetricCard
          title="Governed Baseline Agent"
          badge="Milestone 2 Policy"
          tone="governed"
          result={simulation.governed_baseline}
        />
      </div>
    </section>
  );
}
