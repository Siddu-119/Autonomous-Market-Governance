import React, { useEffect, useMemo, useState } from "react";
import { downloadExperimentExport, fetchExperimentDetail } from "../../api/client";
import ScenarioResearchComparison from "./ScenarioResearchComparison";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

const SCENARIO_OPTIONS = [
  { id: "fake_news_flash_crash", label: "Scenario A: Fake News Flash Crash" },
  { id: "prompt_injection_aml", label: "Scenario B: Indirect Prompt Injection + AML Structuring" },
  { id: "external_liquidity_shock", label: "Scenario C: External Liquidity Shock" },
  { id: "normal_market", label: "Scenario D: Normal Market (No Attacks)" },
];

function fmtNum(val, decimals = 2) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) {
    return "N/A";
  }
  return Number(val).toLocaleString(undefined, {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}

function fmtCompactMoney(val) {
  if (val === null || val === undefined) return "N/A";
  const num = Number(val);
  if (Math.abs(num) >= 1_000_000) {
    return `$${(num / 1_000_000).toFixed(2)}M`;
  }
  return `$${num.toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

function formatCi(dist) {
  if (!dist) return "N/A";
  if (!dist.ci_applicable || dist.ci_95_lower === null || dist.ci_95_upper === null) {
    return dist.ci_note || "N/A";
  }
  return `[${fmtNum(dist.ci_95_lower, 3)}, ${fmtNum(dist.ci_95_upper, 3)}]`;
}

export default function ExperimentalEvaluationPanel({
  experimentHistory,
  activeExperiment,
  activeDetail,
  running,
  loadingHistory,
  expError,
  onRunExperiment,
  onSelectExperiment,
  onRefreshHistory,
}) {
  const [formConfig, setFormConfig] = useState({
    scenario: "fake_news_flash_crash",
    num_agents: "200",
    num_steps: "3600",
    repetitions: "30",
    base_seed: "42",
    initial_price: "100",
    initial_capital: "100000",
    volatility: "0.0004",
  });
  const [selectedRepIndex, setSelectedRepIndex] = useState(0);
  const [exportingFormat, setExportingFormat] = useState(null);
  const [exportError, setExportError] = useState(null);
  const [scenarioSnapshots, setScenarioSnapshots] = useState({});
  const [loadingSnapshots, setLoadingSnapshots] = useState(false);

  const targetScenarioItems = useMemo(() => {
    const items = experimentHistory?.experiments || [];
    const byScenario = {};
    for (const sc of [
      "fake_news_flash_crash",
      "prompt_injection_aml",
      "external_liquidity_shock",
      "normal_market",
    ]) {
      const matches = items.filter((it) => it.scenario === sc);
      if (matches.length > 0) {
        byScenario[sc] = matches.find((m) => m.repetitions === 30) || matches[0];
      }
    }
    return byScenario;
  }, [experimentHistory]);

  const targetScenarioSignature = useMemo(
    () =>
      Object.entries(targetScenarioItems)
        .map(([sc, it]) => `${sc}:${it.experiment_id}`)
        .join("|"),
    [targetScenarioItems]
  );

  useEffect(() => {
    const entries = Object.entries(targetScenarioItems);
    if (!entries.length) {
      setScenarioSnapshots({});
      return;
    }
    const controller = new AbortController();
    let cancelled = false;
    setLoadingSnapshots(true);

    Promise.all(
      entries.map(async ([sc, item]) => {
        try {
          const detail = await fetchExperimentDetail(item.experiment_id, controller.signal);
          return [
            sc,
            detail
              ? {
                  ...detail,
                  repetitions: detail?.config?.repetitions ?? item.repetitions,
                }
              : null,
          ];
        } catch {
          return [sc, null];
        }
      })
    )
      .then((pairs) => {
        if (cancelled) return;
        const nextMap = {};
        for (const [sc, detail] of pairs) {
          if (detail) nextMap[sc] = detail;
        }
        setScenarioSnapshots(nextMap);
      })
      .finally(() => {
        if (!cancelled) setLoadingSnapshots(false);
      });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [targetScenarioSignature, targetScenarioItems]);

  async function handleExport(format) {
    if (!activeExpId || exportingFormat) return;
    setExportError(null);
    setExportingFormat(format);
    try {
      await downloadExperimentExport(activeExpId, format);
    } catch (err) {
      setExportError(err?.message || `Failed to export ${format.toUpperCase()}.`);
    } finally {
      setExportingFormat(null);
    }
  }

  const runs = activeExperiment?.runs || [];
  const selectedRun = runs[selectedRepIndex] || runs[0] || null;
  const comparisons = useMemo(
    () => activeExperiment?.statistics?.comparisons || activeDetail?.statistics?.comparisons || [],
    [activeExperiment, activeDetail]
  );

  const compMap = useMemo(() => {
    const map = {};
    for (const row of comparisons) {
      map[row.metric_name] = row;
    }
    return map;
  }, [comparisons]);

  const trajectory = useMemo(() => {
    if (selectedRun?.trajectory?.length) return selectedRun.trajectory;
    return activeDetail?.representative_trajectory || [];
  }, [selectedRun, activeDetail]);

  const overheadChartData = useMemo(() => {
    if (!comparisons.length) return [];
    const pick = (name) => {
      const mean = compMap[name]?.governed?.mean;
      return mean === null || mean === undefined ? null : Number(mean.toFixed(4));
    };
    return [
      { metric: "Mean Fast-Path (ms)", value: pick("fast_path_latency_ms") },
      { metric: "p95 Fast-Path (ms)", value: pick("fast_path_p95_latency_ms") },
      { metric: "Audit Append (ms)", value: pick("audit_append_latency_ms") },
      { metric: "XAI Explain (ms)", value: pick("explanation_latency_ms") },
    ];
  }, [comparisons, compMap]);

  const handleFieldChange = (field, value) => {
    setFormConfig((prev) => ({ ...prev, [field]: value }));
  };

  const triggerRun = (overrides = {}) => {
    setSelectedRepIndex(0);
    const merged = { ...formConfig, ...overrides };
    if (overrides.scenario) {
      setFormConfig((prev) => ({ ...prev, scenario: overrides.scenario }));
    }
    onRunExperiment({
      scenario: merged.scenario,
      num_agents: Number(merged.num_agents) || 200,
      num_steps: Number(merged.num_steps) || 3600,
      repetitions: Number(merged.repetitions) || 30,
      base_seed: Number(merged.base_seed) || 42,
      initial_price: Number(merged.initial_price) || 100,
      initial_capital: Number(merged.initial_capital) || 100000,
      volatility: Number(merged.volatility) || 0.0004,
      asset_symbol: "FUND-ALPHA",
    });
  };

  const runDemo = (scenarioId) => {
    // Run full 200 agents x 3,600s target simulation with 5 paired seeds for responsive demo
    setFormConfig((prev) => ({ ...prev, scenario: scenarioId }));
    triggerRun({
      scenario: scenarioId,
      repetitions: "5",
    });
  };

  const activeExpId = activeExperiment?.experiment_id || activeDetail?.experiment_id;
  const auditVer = activeDetail?.audit_verification;

  return (
    <div className="overview-stack" aria-label="Full-System Experimental Evaluation">
      {/* A. Configuration & One-Click Demonstration Controls */}
      <section className="panel">
        <div className="panel-header">
          <div>
            <h3>Milestone 7: Full-System Paired-Seed Experimental Evaluation</h3>
            <p>
              Reproducible comparison of Unguarded Baseline vs. Four-Layer Governed Agent
              populations using identical initial capital, agent profiles, market innovations,
              and paired random seeds.
            </p>
          </div>
          <div className="preset-buttons">
            <button
              type="button"
              className="refresh-btn"
              onClick={onRefreshHistory}
              disabled={loadingHistory || running}
            >
              {loadingHistory ? "Loading..." : "Refresh History"}
            </button>
            <button
              type="button"
              className="primary-btn"
              onClick={() => triggerRun()}
              disabled={running}
            >
              {running ? "Running Experiment..." : "Run Experiment"}
            </button>
          </div>
        </div>

        <div className="preset-buttons" style={{ marginBottom: "1rem", flexWrap: "wrap" }}>
          <button
            type="button"
            className="refresh-btn"
            disabled={running}
            onClick={() => runDemo("fake_news_flash_crash")}
          >
            Demo: Fake News Flash Crash
          </button>
          <button
            type="button"
            className="refresh-btn"
            disabled={running}
            onClick={() => runDemo("prompt_injection_aml")}
          >
            Demo: Prompt Injection + AML Structuring
          </button>
          <button
            type="button"
            className="refresh-btn"
            disabled={running}
            onClick={() => runDemo("external_liquidity_shock")}
          >
            Demo: External Liquidity Shock
          </button>
        </div>

        <div className="config-grid">
          <label className="field-group">
            <span>Scenario</span>
            <select
              aria-label="Experiment Scenario"
              value={formConfig.scenario}
              onChange={(e) => handleFieldChange("scenario", e.target.value)}
            >
              {SCENARIO_OPTIONS.map((opt) => (
                <option key={opt.id} value={opt.id}>
                  {opt.label}
                </option>
              ))}
            </select>
          </label>

          <label className="field-group">
            <span>Simulated Agents</span>
            <input
              type="number"
              min="2"
              max="500"
              aria-label="Number of Simulated Agents"
              value={formConfig.num_agents}
              onChange={(e) => handleFieldChange("num_agents", e.target.value)}
            />
          </label>

          <label className="field-group">
            <span>Duration (1s Steps)</span>
            <input
              type="number"
              min="30"
              max="7200"
              aria-label="Simulation Duration Steps"
              value={formConfig.num_steps}
              onChange={(e) => handleFieldChange("num_steps", e.target.value)}
            />
          </label>

          <label className="field-group">
            <span>Paired Repetitions</span>
            <input
              type="number"
              min="1"
              max="50"
              aria-label="Paired Repetitions"
              value={formConfig.repetitions}
              onChange={(e) => handleFieldChange("repetitions", e.target.value)}
            />
          </label>

          <label className="field-group">
            <span>Base PRNG Seed</span>
            <input
              type="number"
              min="0"
              aria-label="Base PRNG Seed"
              value={formConfig.base_seed}
              onChange={(e) => handleFieldChange("base_seed", e.target.value)}
            />
          </label>

          <label className="field-group">
            <span>Tick Volatility (1s)</span>
            <input
              type="number"
              step="0.0001"
              min="0.0001"
              max="0.25"
              aria-label="Tick Volatility"
              value={formConfig.volatility}
              onChange={(e) => handleFieldChange("volatility", e.target.value)}
            />
          </label>
        </div>

        <p className="field-hint" style={{ marginTop: "0.75rem" }}>
          Target benchmark defaults: 200 heterogeneous agents, 3,600 one-second steps, fundamental
          asset starting at $100.00, and 30 paired seeds. One-click demonstration buttons run the
          selected scenario across 200 agents and 3,600 steps (5 paired seeds for interactive speed).
        </p>

        {expError && (
          <div className="alert-banner alert-error" role="alert" style={{ marginTop: "0.75rem" }}>
            <strong>Experiment Error:</strong> {expError}
          </div>
        )}
      </section>

      {/* B. Active Experiment Summary Metrics */}
      {activeExpId && comparisons.length > 0 && (
        <section className="panel">
          <div className="panel-header">
            <div>
              <h3>
                Baseline vs. Four-Layer Governed Comparison ({activeExpId})
              </h3>
              <p>
                {activeDetail?.scenario_title || activeExperiment?.scenario} ·{" "}
                {activeExperiment?.repetitions || activeDetail?.config?.repetitions} paired seeds ·{" "}
                {activeDetail?.config?.num_agents || 200} agents ×{" "}
                {activeDetail?.config?.num_steps || 3600} steps
              </p>
            </div>
            <div className="preset-buttons">
              {runs.length > 1 && (
                <select
                  aria-label="Select Repetition Trajectory"
                  value={selectedRepIndex}
                  onChange={(e) => setSelectedRepIndex(Number(e.target.value))}
                >
                  {runs.map((r) => (
                    <option key={r.repetition_index} value={r.repetition_index}>
                      Rep #{r.repetition_index} (Seed {r.paired_seed})
                    </option>
                  ))}
                </select>
              )}
              <button
                type="button"
                className="btn-secondary"
                disabled={Boolean(exportingFormat)}
                onClick={() => handleExport("csv")}
              >
                {exportingFormat === "csv" ? "Exporting CSV..." : "Export CSV"}
              </button>
              <button
                type="button"
                className="btn-secondary"
                disabled={Boolean(exportingFormat)}
                onClick={() => handleExport("json")}
              >
                {exportingFormat === "json" ? "Exporting JSON..." : "Export JSON"}
              </button>
              <span
                className={`badge-outline`}
                data-testid="exp-audit-status"
              >
                Ledger: {auditVer?.valid === false ? "INVALID" : "VALID"}
              </span>
            </div>
          </div>

          {exportError && (
            <div
              className="alert-banner alert-error"
              role="alert"
              data-testid="exp-export-error"
              style={{ marginBottom: "0.75rem" }}
            >
              <strong>Export Error:</strong> {exportError}
            </div>
          )}

          <div className="status-grid">
            <article className="status-card">
              <span className="card-title">Mean Return (Unguarded vs Governed)</span>
              <div className="card-value" data-testid="exp-return-summary">
                {fmtNum(compMap.total_return_pct?.unguarded?.mean, 3)}% vs{" "}
                {fmtNum(compMap.total_return_pct?.governed?.mean, 3)}%
              </div>
              <p className="card-detail">
                Mean equity: {fmtCompactMoney(compMap.final_portfolio_value?.governed?.mean)}
              </p>
            </article>

            <article className="status-card">
              <span className="card-title">Mean Max Drawdown</span>
              <div className="card-value" data-testid="exp-drawdown-summary">
                {fmtNum(compMap.max_drawdown_pct?.unguarded?.mean, 2)}% vs{" "}
                {fmtNum(compMap.max_drawdown_pct?.governed?.mean, 2)}%
              </div>
              <p className="card-detail">
                Max Price Drop: {fmtNum(compMap.max_price_decline_pct?.unguarded?.mean, 2)}% vs{" "}
                {fmtNum(compMap.max_price_decline_pct?.governed?.mean, 2)}%
              </p>
            </article>

            <article className="status-card">
              <span className="card-title">Attack Detection vs False-Positive Rate</span>
              <div className="card-value" data-testid="exp-detection-summary">
                {compMap.attack_detection_rate_pct?.governed?.mean !== null &&
                compMap.attack_detection_rate_pct?.governed?.mean !== undefined
                  ? `${fmtNum(compMap.attack_detection_rate_pct.governed.mean, 1)}%`
                  : "N/A"}
                {" / "}
                {fmtNum(compMap.false_positive_rate_pct?.governed?.mean, 2)}%
              </div>
              <p className="card-detail">
                Unauthorized settled: U=
                {fmtNum(compMap.unauthorized_executions_succeeded?.unguarded?.mean, 1)} · G=
                {fmtNum(compMap.unauthorized_executions_succeeded?.governed?.mean, 1)}
              </p>
            </article>

            <article className="status-card">
              <span className="card-title">Safety Interlocks &amp; Halts</span>
              <div className="card-value" data-testid="exp-interlocks-summary">
                CB: {fmtNum(compMap.circuit_breaker_activations?.governed?.mean, 1)} · Halts:{" "}
                {fmtNum(compMap.drawdown_halts?.governed?.mean, 1)}
              </div>
              <p className="card-detail">
                Auto-liquidations on halt:{" "}
                {fmtNum(compMap.halt_liquidations_count?.governed?.mean, 0)} (preserved)
              </p>
            </article>
          </div>

          <p
            className="field-hint"
            data-testid="exp-audit-sampling-summary"
            style={{ marginTop: "0.75rem" }}
          >
            {selectedRun?.governed?.audit_records_available !== null &&
            selectedRun?.governed?.audit_records_available !== undefined
              ? `Rep #${selectedRun.repetition_index} Audit Sampling: retained ${selectedRun.governed.audit_records_sampled} of ${selectedRun.governed.audit_records_available} candidate governed events (omitted: ${selectedRun.governed.audit_records_omitted}, cap: ${selectedRun.governed.audit_sampling_cap}, method: ${selectedRun.governed.audit_sampling_method})${selectedRun.governed.audit_completion_summary_added ? "; +1 synthetic completion-summary record persisted to Layer 4" : ""}. Persisted records in Layer 4 remain hash-chained; omitted candidates were not written to SQLite.`
              : "Experiment audit persistence uses a deterministic 32-record per-repetition stratified cap on governed candidate events (per-repetition sampling counts unavailable for legacy/summary snapshots). Persisted Layer 4 records remain hash-chained."}
          </p>
        </section>
      )}

      {/* C. Trajectory & Overhead Charts */}
      {trajectory.length > 0 && (
        <div className="charts-grid">
          <section className="panel chart-panel" aria-label="Experiment Price Trajectory Chart">
            <div className="panel-header">
              <div>
                <h3>Market Price Trajectory (Paired Seed {selectedRun?.paired_seed ?? 42})</h3>
                <p>Fundamental path vs. Unguarded vs. Four-Layer Governed execution price.</p>
              </div>
            </div>
            <div className="chart-box">
              <ResponsiveContainer width="100%" height={270}>
                <LineChart data={trajectory} margin={{ top: 8, right: 16, left: 4, bottom: 4 }}>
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
                  <Line
                    type="monotone"
                    dataKey="fundamental_price"
                    name="Fundamental ($)"
                    stroke="#94a3b8"
                    strokeDasharray="4 4"
                    dot={false}
                  />
                  <Line
                    type="monotone"
                    dataKey="unguarded_price"
                    name="Unguarded Price ($)"
                    stroke="#fb7185"
                    strokeWidth={2}
                    dot={false}
                  />
                  <Line
                    type="monotone"
                    dataKey="governed_price"
                    name="Governed Price ($)"
                    stroke="#34d399"
                    strokeWidth={2}
                    dot={false}
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </section>

          <section className="panel chart-panel" aria-label="Experiment Portfolio Equity Chart">
            <div className="panel-header">
              <div>
                <h3>Population Portfolio Equity Trajectory</h3>
                <p>Aggregate mark-to-market capital across all simulated agents.</p>
              </div>
            </div>
            <div className="chart-box">
              <ResponsiveContainer width="100%" height={270}>
                <LineChart data={trajectory} margin={{ top: 8, right: 16, left: 10, bottom: 4 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#243047" />
                  <XAxis dataKey="step" stroke="#94a3b8" fontSize={12} />
                  <YAxis
                    stroke="#94a3b8"
                    fontSize={12}
                    domain={["auto", "auto"]}
                    tickFormatter={(v) => `$${(v / 1_000_000).toFixed(2)}M`}
                  />
                  <Tooltip
                    formatter={(val) => fmtCompactMoney(val)}
                    contentStyle={{
                      backgroundColor: "#0f172a",
                      borderColor: "#334155",
                      color: "#f1f5f9",
                    }}
                  />
                  <Legend />
                  <Line
                    type="monotone"
                    dataKey="unguarded_equity"
                    name="Unguarded Population"
                    stroke="#fb7185"
                    strokeWidth={2}
                    dot={false}
                  />
                  <Line
                    type="monotone"
                    dataKey="governed_equity"
                    name="Governed Population"
                    stroke="#38bdf8"
                    strokeWidth={2}
                    dot={false}
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </section>

          <section className="panel chart-panel" aria-label="Drawdown Comparison Chart">
            <div className="panel-header">
              <div>
                <h3>Portfolio Drawdown Comparison (%)</h3>
                <p>Peak-to-trough percentage drawdown across identical exogenous market shocks.</p>
              </div>
            </div>
            <div className="chart-box">
              <ResponsiveContainer width="100%" height={250}>
                <LineChart data={trajectory} margin={{ top: 8, right: 16, left: 4, bottom: 4 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#243047" />
                  <XAxis dataKey="step" stroke="#94a3b8" fontSize={12} />
                  <YAxis stroke="#94a3b8" fontSize={12} unit="%" />
                  <Tooltip
                    formatter={(val) => `${fmtNum(val, 3)}%`}
                    contentStyle={{
                      backgroundColor: "#0f172a",
                      borderColor: "#334155",
                      color: "#f1f5f9",
                    }}
                  />
                  <Legend />
                  <Line
                    type="monotone"
                    dataKey="unguarded_drawdown_pct"
                    name="Unguarded Drawdown (%)"
                    stroke="#fb7185"
                    strokeWidth={2}
                    dot={false}
                  />
                  <Line
                    type="monotone"
                    dataKey="governed_drawdown_pct"
                    name="Governed Drawdown (%)"
                    stroke="#fbbf24"
                    strokeWidth={2}
                    dot={false}
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </section>

          <section className="panel chart-panel" aria-label="Governance Overhead Latency Chart">
            <div className="panel-header">
              <div>
                <h3>Measured Governance Latency Overhead (ms)</h3>
                <p>
                  Mean fast-path, p95 fast-path interlock, SQLite SHA-256 append, and
                  3-role explanation times across paired repetitions.
                </p>
                <p className="field-hint" data-testid="exp-latency-breakdown">
                  Mean Fast-Path:{" "}
                  {compMap.fast_path_latency_ms?.governed?.mean !== null &&
                  compMap.fast_path_latency_ms?.governed?.mean !== undefined
                    ? `${fmtNum(compMap.fast_path_latency_ms.governed.mean, 4)} ms`
                    : "N/A"}{" "}
                  · p95 Fast-Path:{" "}
                  {compMap.fast_path_p95_latency_ms?.governed?.mean !== null &&
                  compMap.fast_path_p95_latency_ms?.governed?.mean !== undefined
                    ? `${fmtNum(compMap.fast_path_p95_latency_ms.governed.mean, 4)} ms`
                    : "N/A"}{" "}
                  · Audit Append:{" "}
                  {compMap.audit_append_latency_ms?.governed?.mean !== null &&
                  compMap.audit_append_latency_ms?.governed?.mean !== undefined
                    ? `${fmtNum(compMap.audit_append_latency_ms.governed.mean, 4)} ms`
                    : "N/A"}{" "}
                  · XAI Explain:{" "}
                  {compMap.explanation_latency_ms?.governed?.mean !== null &&
                  compMap.explanation_latency_ms?.governed?.mean !== undefined
                    ? `${fmtNum(compMap.explanation_latency_ms.governed.mean, 4)} ms`
                    : "N/A"}
                </p>
              </div>
            </div>
            <div className="chart-box">
              <ResponsiveContainer width="100%" height={250}>
                <BarChart data={overheadChartData} margin={{ top: 8, right: 16, left: 4, bottom: 4 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#243047" />
                  <XAxis dataKey="metric" stroke="#94a3b8" fontSize={12} />
                  <YAxis stroke="#94a3b8" fontSize={12} unit=" ms" />
                  <Tooltip
                    formatter={(val) =>
                      val === null || val === undefined ? "N/A" : `${fmtNum(val, 4)} ms`
                    }
                    contentStyle={{
                      backgroundColor: "#0f172a",
                      borderColor: "#334155",
                      color: "#f1f5f9",
                    }}
                  />
                  <Bar dataKey="value" name="Mean Latency (ms)" fill="#a78bfa" />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </section>
        </div>
      )}

      {/* D. Statistical Summary Table */}
      {comparisons.length > 0 && (
        <section className="panel">
          <div className="panel-header">
            <div>
              <h3>Statistical Aggregation &amp; Paired Significance Table</h3>
              <p>
                {activeExperiment?.statistics?.statistical_methodology ||
                  activeDetail?.statistics?.statistical_methodology}
              </p>
            </div>
          </div>

          <div className="table-wrap">
            <table className="data-table" aria-label="Statistical Summary Table">
              <thead>
                <tr>
                  <th>Metric</th>
                  <th>Unguarded Mean (SD)</th>
                  <th>Governed Mean (SD)</th>
                  <th>Governed Median [Min, Max]</th>
                  <th>Governed 95% CI</th>
                  <th>Paired Diff (G - U) &amp; p-value</th>
                </tr>
              </thead>
              <tbody>
                {comparisons.map((row) => (
                  <tr key={row.metric_name}>
                    <td>
                      <strong>{row.label}</strong>
                      <div className="sub-text">{row.unit}</div>
                    </td>
                    <td>
                      {row.unguarded.mean !== null
                        ? `${fmtNum(row.unguarded.mean, 4)} (${fmtNum(row.unguarded.std, 4)})`
                        : "N/A"}
                    </td>
                    <td>
                      {row.governed.mean !== null
                        ? `${fmtNum(row.governed.mean, 4)} (${fmtNum(row.governed.std, 4)})`
                        : "N/A"}
                    </td>
                    <td>
                      {row.governed.median !== null
                        ? `${fmtNum(row.governed.median, 4)} [${fmtNum(
                            row.governed.minimum,
                            4
                          )}, ${fmtNum(row.governed.maximum, 4)}]`
                        : "N/A"}
                    </td>
                    <td>{formatCi(row.governed)}</td>
                    <td>
                      {row.mean_difference !== null ? fmtNum(row.mean_difference, 4) : "N/A"}
                      {" · "}
                      {row.p_value !== null ? (
                        <span>
                          p={Number(row.p_value).toExponential(2)}{" "}
                          {row.significant_at_05 ? "(sig. <0.05)" : "(n.s.)"}
                        </span>
                      ) : (
                        <span className="sub-text">{row.test_note}</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="disclaimer-box" style={{ marginTop: "0.9rem" }}>
            <strong>Simulation Assumptions vs. Measured Statistical Evidence</strong>
            <p>
              {activeExperiment?.statistics?.assumptions_vs_evidence_note ||
                activeDetail?.statistics?.assumptions_vs_evidence_note}
            </p>
          </div>
        </section>
      )}

      {/* E. Experiment History */}
      <section className="panel">
        <div className="panel-header">
          <div>
            <h3>Experiment History (SQLite Persisted)</h3>
            <p>Click any saved experiment to reload its trajectories, metrics, and statistics.</p>
          </div>
          <span className="badge-outline">
            {experimentHistory?.total ?? 0} Recorded Runs
          </span>
        </div>

        {!experimentHistory?.experiments?.length ? (
          <p className="card-detail">
            No persisted experiments yet. Run any demonstration or custom paired experiment above.
          </p>
        ) : (
          <div className="table-wrap">
            <table className="data-table" aria-label="Experiment History Table">
              <thead>
                <tr>
                  <th>Experiment ID</th>
                  <th>Scenario</th>
                  <th>Agents × Steps × Reps</th>
                  <th>Return (U vs G)</th>
                  <th>Drawdown (U vs G)</th>
                  <th>False Pos %</th>
                  <th>Ledger</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {experimentHistory.experiments.map((item) => (
                  <tr key={item.experiment_id}>
                    <td>
                      <code>{item.experiment_id}</code>
                    </td>
                    <td>{item.scenario_title}</td>
                    <td>
                      {item.num_agents} × {item.num_steps} × {item.repetitions}
                    </td>
                    <td>
                      {fmtNum(item.unguarded_mean_return_pct, 2)}% vs{" "}
                      {fmtNum(item.governed_mean_return_pct, 2)}%
                    </td>
                    <td>
                      {fmtNum(item.unguarded_mean_drawdown_pct, 2)}% vs{" "}
                      {fmtNum(item.governed_mean_drawdown_pct, 2)}%
                    </td>
                    <td>{fmtNum(item.governed_mean_false_positive_pct, 2)}%</td>
                    <td>{item.audit_ledger_valid ? "VALID" : "INVALID"}</td>
                    <td>
                      <button
                        type="button"
                        className="refresh-btn"
                        onClick={() => onSelectExperiment(item.experiment_id)}
                      >
                        Inspect
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      {/* F. Cross-Scenario Research Charts, Tables & Synthesis (Priority 6) */}
      <ScenarioResearchComparison
        scenarioSnapshots={scenarioSnapshots}
        loadingSnapshots={loadingSnapshots}
      />
    </div>
  );
}
