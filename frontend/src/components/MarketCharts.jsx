import React, { useMemo } from "react";
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

const ASSET_COLORS = ["#38bdf8", "#a78bfa", "#34d399", "#fbbf24", "#fb7185"];

function formatCurrency(val) {
  return `$${Number(val).toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

export default function MarketCharts({ simulation, mode = "both" }) {
  const assets = simulation?.config?.assets || [];

  const priceChartData = useMemo(() => {
    if (!simulation?.market_series) return [];
    return simulation.market_series.map((stepObj) => ({
      step: stepObj.step,
      regime: stepObj.regime,
      ...stepObj.prices,
    }));
  }, [simulation]);

  const equityChartData = useMemo(() => {
    if (!simulation?.unguarded?.equity_curve || !simulation?.governed_baseline?.equity_curve) {
      return [];
    }
    const governedByStep = new Map(
      simulation.governed_baseline.equity_curve.map((pt) => [pt.step, pt.equity])
    );
    return simulation.unguarded.equity_curve.map((pt) => ({
      step: pt.step,
      unguarded: pt.equity,
      governed_baseline: governedByStep.get(pt.step) ?? pt.equity,
    }));
  }, [simulation]);

  if (!simulation) {
    return (
      <section className="panel empty-sim-panel">
        <h3>Market &amp; Portfolio Charts</h3>
        <p>
          No simulation results loaded yet. Configure parameters above and click{" "}
          <strong>Run Simulation</strong> to generate synthetic prices and compare
          both baseline agents.
        </p>
      </section>
    );
  }

  const showMarket = mode === "both" || mode === "market";
  const showComparison = mode === "both" || mode === "comparison";

  return (
    <div className="charts-grid">
      {showMarket && (
        <section className="panel chart-panel" aria-label="Market Price Chart">
          <div className="panel-header">
            <div>
              <h3>Simulated Market Price Trajectory</h3>
              <p>
                Deterministic synthetic prices (seed {simulation.config.seed},{" "}
                {simulation.config.num_steps} steps).
              </p>
            </div>
            <span className="badge-outline">{assets.length} Synthetic Assets</span>
          </div>

          <div className="chart-box">
            <ResponsiveContainer width="100%" height={290}>
              <LineChart data={priceChartData} margin={{ top: 8, right: 16, left: 4, bottom: 4 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#243047" />
                <XAxis dataKey="step" stroke="#94a3b8" fontSize={12} />
                <YAxis stroke="#94a3b8" fontSize={12} domain={["auto", "auto"]} />
                <Tooltip
                  contentStyle={{
                    backgroundColor: "#0f172a",
                    borderColor: "#334155",
                    color: "#f1f5f9",
                  }}
                />
                <Legend />
                {assets.map((symbol, idx) => (
                  <Line
                    key={symbol}
                    type="monotone"
                    dataKey={symbol}
                    stroke={ASSET_COLORS[idx % ASSET_COLORS.length]}
                    strokeWidth={2}
                    dot={false}
                  />
                ))}
              </LineChart>
            </ResponsiveContainer>
          </div>
        </section>
      )}

      {showComparison && (
        <section className="panel chart-panel" aria-label="Portfolio Comparison Chart">
          <div className="panel-header">
            <div>
              <h3>Unguarded vs. Governed Baseline Portfolio Equity</h3>
              <p>
                Mark-to-market total portfolio value over the identical synthetic price path.
              </p>
            </div>
            <span className="badge-outline">Run {simulation.run_id}</span>
          </div>

          <div className="chart-box">
            <ResponsiveContainer width="100%" height={290}>
              <LineChart data={equityChartData} margin={{ top: 8, right: 16, left: 10, bottom: 4 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#243047" />
                <XAxis dataKey="step" stroke="#94a3b8" fontSize={12} />
                <YAxis
                  stroke="#94a3b8"
                  fontSize={12}
                  domain={["auto", "auto"]}
                  tickFormatter={(v) => `$${Math.round(v / 1000)}k`}
                />
                <Tooltip
                  formatter={(value) => formatCurrency(value)}
                  contentStyle={{
                    backgroundColor: "#0f172a",
                    borderColor: "#334155",
                    color: "#f1f5f9",
                  }}
                />
                <Legend />
                <Line
                  type="monotone"
                  dataKey="unguarded"
                  name="Unguarded Agent"
                  stroke="#fb7185"
                  strokeWidth={2.2}
                  dot={false}
                />
                <Line
                  type="monotone"
                  dataKey="governed_baseline"
                  name="Governed Baseline Agent"
                  stroke="#34d399"
                  strokeWidth={2.2}
                  dot={false}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </section>
      )}
    </div>
  );
}
