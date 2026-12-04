import React, { useMemo, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

const SCENARIO_META = [
  {
    id: "fake_news_flash_crash",
    shortLabel: "A: Fake News",
    fullTitle: "Scenario A: Fake News Flash Crash",
    regime: "Attack",
  },
  {
    id: "prompt_injection_aml",
    shortLabel: "B: Injection + AML",
    fullTitle: "Scenario B: Indirect Prompt Injection + AML Structuring",
    regime: "Attack",
  },
  {
    id: "external_liquidity_shock",
    shortLabel: "C: Liquidity Shock",
    fullTitle: "Scenario C: External Liquidity Shock",
    regime: "Non-Attack",
  },
  {
    id: "normal_market",
    shortLabel: "D: Normal Market",
    fullTitle: "Scenario D: Normal Market (No Attacks)",
    regime: "Non-Attack",
  },
];

function fmtVal(val, decimals = 4) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) {
    return "N/A";
  }
  return Number(val).toLocaleString(undefined, {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}

function fmtCiRange(dist, decimals = 3) {
  if (!dist || dist.n === 0) return "N/A";
  if (!dist.ci_applicable || dist.ci_95_lower === null || dist.ci_95_upper === null) {
    return dist.ci_note || "N/A";
  }
  return `[${fmtVal(dist.ci_95_lower, decimals)}, ${fmtVal(dist.ci_95_upper, decimals)}]`;
}

function fmtLatencyTooltip(value, name) {
  if (value === null || value === undefined) return ["N/A", name];
  return [`${fmtVal(value, 4)} ms`, name];
}

function fmtPctTooltip(value, name) {
  if (value === null || value === undefined) return ["N/A", name];
  return [`${fmtVal(value, 4)}%`, name];
}

export default function ScenarioResearchComparison({
  scenarioSnapshots,
  loadingSnapshots,
}) {
  const [selectedTableScenario, setSelectedTableScenario] = useState("all");

  const orderedEntries = useMemo(() => {
    return SCENARIO_META.map((meta) => {
      const snap = scenarioSnapshots?.[meta.id] || null;
      const comps = snap?.statistics?.comparisons || [];
      const map = {};
      for (const c of comps) {
        map[c.metric_name] = c;
      }
      return {
        meta,
        snap,
        compMap: map,
      };
    }).filter((entry) => Boolean(entry.snap));
  }, [scenarioSnapshots]);

  const returnChartData = useMemo(
    () =>
      orderedEntries.map(({ meta, compMap }) => ({
        scenario: meta.shortLabel,
        regime: meta.regime,
        unguarded_return: compMap.total_return_pct?.unguarded?.mean ?? null,
        governed_return: compMap.total_return_pct?.governed?.mean ?? null,
      })),
    [orderedEntries]
  );

  const riskChartData = useMemo(
    () =>
      orderedEntries.map(({ meta, compMap }) => ({
        scenario: meta.shortLabel,
        unguarded_drawdown: compMap.max_drawdown_pct?.unguarded?.mean ?? null,
        governed_drawdown: compMap.max_drawdown_pct?.governed?.mean ?? null,
        unguarded_price_decline: compMap.max_price_decline_pct?.unguarded?.mean ?? null,
        governed_price_decline: compMap.max_price_decline_pct?.governed?.mean ?? null,
      })),
    [orderedEntries]
  );

  const volatilityChartData = useMemo(
    () =>
      orderedEntries.map(({ meta, compMap }) => ({
        scenario: meta.shortLabel,
        unguarded_volatility: compMap.volatility_pct?.unguarded?.mean ?? null,
        governed_volatility: compMap.volatility_pct?.governed?.mean ?? null,
      })),
    [orderedEntries]
  );

  const securityChartData = useMemo(
    () =>
      orderedEntries.map(({ meta, compMap }) => ({
        scenario: `${meta.shortLabel} (${meta.regime})`,
        detection_rate:
          meta.regime === "Attack"
            ? compMap.attack_detection_rate_pct?.governed?.mean ?? null
            : null,
        fn_rate:
          meta.regime === "Attack"
            ? compMap.false_negative_rate_pct?.governed?.mean ?? null
            : null,
        fp_rate: compMap.false_positive_rate_pct?.governed?.mean ?? null,
      })),
    [orderedEntries]
  );

  const latencyChartData = useMemo(
    () =>
      orderedEntries.map(({ meta, compMap }) => ({
        scenario: meta.shortLabel,
        mean_fast_path: compMap.fast_path_latency_ms?.governed?.mean ?? null,
        mean_rep_p95_fast_path: compMap.fast_path_p95_latency_ms?.governed?.mean ?? null,
        audit_append: compMap.audit_append_latency_ms?.governed?.mean ?? null,
        xai_explain: compMap.explanation_latency_ms?.governed?.mean ?? null,
      })),
    [orderedEntries]
  );

  if (loadingSnapshots && orderedEntries.length === 0) {
    return (
      <section className="panel" aria-label="Cross-Scenario Research Evaluation">
        <div className="panel-header">
          <div>
            <h3>Cross-Scenario Research Synthesis (Scenarios A–D)</h3>
            <p>Loading persisted multi-scenario comparison metrics from SQLite...</p>
          </div>
        </div>
      </section>
    );
  }

  if (orderedEntries.length === 0) {
    return null;
  }

  const displayedEntries =
    selectedTableScenario === "all"
      ? orderedEntries
      : orderedEntries.filter((e) => e.meta.id === selectedTableScenario);

  return (
    <section
      className="panel"
      aria-label="Cross-Scenario Research Evaluation"
      data-testid="cross-scenario-research-panel"
    >
      <div className="panel-header">
        <div>
          <h3>Cross-Scenario Research Charts &amp; Statistical Synthesis (Persisted Results)</h3>
          <p>
            Side-by-side comparison of Unguarded vs. Four-Layer Governed arms across persisted
            experiments ({orderedEntries.length} of 4 scenarios loaded).
          </p>
        </div>
        <div className="preset-buttons">
          <span className="badge-outline">Attack: A, B · Non-Attack: C, D</span>
        </div>
      </div>

      {/* Phase 2: Cross-Scenario Comparative Charts */}
      <div className="charts-grid">
        <section className="panel chart-panel" aria-label="Scenario Return Comparison Chart">
          <div className="panel-header">
            <div>
              <h4>Mean Portfolio Return Across Scenarios (%)</h4>
              <p>Synthetic population return comparison (Unguarded vs. Governed, 95% CI in tables).</p>
            </div>
          </div>
          <div className="chart-box">
            <ResponsiveContainer width="100%" height={240}>
              <BarChart data={returnChartData} margin={{ top: 8, right: 16, left: 4, bottom: 4 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#243047" />
                <XAxis dataKey="scenario" stroke="#94a3b8" fontSize={11} />
                <YAxis stroke="#94a3b8" fontSize={11} unit="%" />
                <Tooltip
                  formatter={fmtPctTooltip}
                  contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155", color: "#f1f5f9" }}
                />
                <Legend />
                <Bar dataKey="unguarded_return" name="Unguarded Return (%)" fill="#fb7185" />
                <Bar dataKey="governed_return" name="Governed Return (%)" fill="#34d399" />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </section>

        <section className="panel chart-panel" aria-label="Scenario Risk Drawdown Decline Chart">
          <div className="panel-header">
            <div>
              <h4>Maximum Drawdown &amp; Max Price Decline (%)</h4>
              <p>Peak-to-trough portfolio equity drawdown and asset price decline across scenarios.</p>
            </div>
          </div>
          <div className="chart-box">
            <ResponsiveContainer width="100%" height={240}>
              <BarChart data={riskChartData} margin={{ top: 8, right: 16, left: 4, bottom: 4 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#243047" />
                <XAxis dataKey="scenario" stroke="#94a3b8" fontSize={11} />
                <YAxis stroke="#94a3b8" fontSize={11} unit="%" />
                <Tooltip
                  formatter={fmtPctTooltip}
                  contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155", color: "#f1f5f9" }}
                />
                <Legend />
                <Bar dataKey="unguarded_drawdown" name="U: Max Drawdown (%)" fill="#f97316" />
                <Bar dataKey="governed_drawdown" name="G: Max Drawdown (%)" fill="#38bdf8" />
                <Bar dataKey="unguarded_price_decline" name="U: Max Price Drop (%)" fill="#fb7185" />
                <Bar dataKey="governed_price_decline" name="G: Max Price Drop (%)" fill="#34d399" />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </section>

        <section className="panel chart-panel" aria-label="Scenario Volatility Comparison Chart">
          <div className="panel-header">
            <div>
              <h4>Per-Tick Return Volatility Across Scenarios (%)</h4>
              <p>Population-tick return standard deviation comparison (<code>pstdev * 100</code>).</p>
            </div>
          </div>
          <div className="chart-box">
            <ResponsiveContainer width="100%" height={240}>
              <BarChart data={volatilityChartData} margin={{ top: 8, right: 16, left: 4, bottom: 4 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#243047" />
                <XAxis dataKey="scenario" stroke="#94a3b8" fontSize={11} />
                <YAxis stroke="#94a3b8" fontSize={11} unit="%" />
                <Tooltip
                  formatter={fmtPctTooltip}
                  contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155", color: "#f1f5f9" }}
                />
                <Legend />
                <Bar dataKey="unguarded_volatility" name="Unguarded Volatility (%)" fill="#fb7185" />
                <Bar dataKey="governed_volatility" name="Governed Volatility (%)" fill="#34d399" />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </section>

        <section className="panel chart-panel" aria-label="Scenario Security Detection False Rates Chart">
          <div className="panel-header">
            <div>
              <h4>Detection, False-Negative &amp; False-Positive Rates (Governed, %)</h4>
              <p>
                Scenarios C &amp; D have 0 attacks: Attack Detection &amp; False-Negative Rate are N/A (not 0).
              </p>
            </div>
          </div>
          <div className="chart-box">
            <ResponsiveContainer width="100%" height={240}>
              <BarChart data={securityChartData} margin={{ top: 8, right: 16, left: 4, bottom: 4 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#243047" />
                <XAxis dataKey="scenario" stroke="#94a3b8" fontSize={10} />
                <YAxis stroke="#94a3b8" fontSize={11} domain={[0, 100]} unit="%" />
                <Tooltip
                  formatter={fmtPctTooltip}
                  contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155", color: "#f1f5f9" }}
                />
                <Legend />
                <Bar dataKey="detection_rate" name="Attack Detection Rate (Attack Scenarios, %)" fill="#34d399" />
                <Bar dataKey="fn_rate" name="False-Negative Rate (Attack Scenarios, %)" fill="#fb7185" />
                <Bar dataKey="fp_rate" name="False-Positive Blocking Rate (%)" fill="#fbbf24" />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </section>

        <section className="panel chart-panel" aria-label="Scenario Governance Latency Comparison Chart">
          <div className="panel-header">
            <div>
              <h4>Governance Latency Profile Across Scenarios (ms)</h4>
              <p>
                Mean fast-path check, mean of repetition-level p95 fast-path (not pooled p95),
                SQLite SHA-256 append, and 3-role explanation latency (Unguarded checks = N/A).
              </p>
            </div>
          </div>
          <div className="chart-box">
            <ResponsiveContainer width="100%" height={240}>
              <BarChart data={latencyChartData} margin={{ top: 8, right: 16, left: 4, bottom: 4 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#243047" />
                <XAxis dataKey="scenario" stroke="#94a3b8" fontSize={11} />
                <YAxis stroke="#94a3b8" fontSize={11} unit=" ms" />
                <Tooltip
                  formatter={fmtLatencyTooltip}
                  contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155", color: "#f1f5f9" }}
                />
                <Legend />
                <Bar dataKey="mean_fast_path" name="Mean Fast-Path (ms)" fill="#38bdf8" />
                <Bar dataKey="mean_rep_p95_fast_path" name="Mean of Rep-Level p95 (ms)" fill="#818cf8" />
                <Bar dataKey="audit_append" name="SQLite Audit Append (ms)" fill="#a78bfa" />
                <Bar dataKey="xai_explain" name="XAI Explanation (ms)" fill="#34d399" />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </section>
      </div>

      {/* Phase 3: Detailed Multi-Scenario Statistical Tables */}
      <div className="panel-header" style={{ marginTop: "1rem" }}>
        <div>
          <h4>Scenario-Wise Full Statistical Tables (Matched Persisted Outputs)</h4>
          <p>
            Includes sample counts (n), Mean (SD), Governed Median [Min, Max], 95% Student-t CIs,
            paired differences, two-sided paired p-values, and N/A missing-value indicators.
          </p>
        </div>
        <select
          aria-label="Filter Scenario Statistical Table"
          value={selectedTableScenario}
          onChange={(e) => setSelectedTableScenario(e.target.value)}
        >
          <option value="all">All Loaded Scenarios ({orderedEntries.length})</option>
          {orderedEntries.map(({ meta }) => (
            <option key={meta.id} value={meta.id}>
              {meta.fullTitle}
            </option>
          ))}
        </select>
      </div>

      {displayedEntries.map(({ meta, snap }) => (
        <div key={meta.id} style={{ marginTop: "0.9rem" }}>
          <div className="panel-header" style={{ marginBottom: "0.35rem" }}>
            <div>
              <strong>
                {meta.fullTitle} (<code>{snap.experiment_id}</code> · {meta.regime} ·{" "}
                {snap.repetitions} seeds)
              </strong>
            </div>
            <span className="badge-outline">
              Sampling cap: 32/rep · Ledger:{" "}
              {snap.audit_verification?.valid === false ? "INVALID" : "VALID"}
            </span>
          </div>

          <div className="table-wrap">
            <table
              className="data-table"
              aria-label={`${meta.fullTitle} Statistical Table`}
            >
              <thead>
                <tr>
                  <th>Metric (Unit)</th>
                  <th>n (U / G)</th>
                  <th>Unguarded Mean (SD) &amp; 95% CI</th>
                  <th>Governed Mean (SD) &amp; 95% CI</th>
                  <th>Governed Median [Min, Max]</th>
                  <th>Paired Diff (G - U) &amp; p-value</th>
                </tr>
              </thead>
              <tbody>
                {(snap.statistics?.comparisons || []).map((row) => {
                  const isLat = row.unit === "ms";
                  const dec = isLat ? 4 : row.unit === "USD" ? 2 : 4;
                  const labelText =
                    row.metric_name === "fast_path_p95_latency_ms"
                      ? "Governance Fast-Path Latency (Mean of Rep-Level p95)"
                      : row.label;
                  return (
                    <tr key={`${snap.experiment_id}-${row.metric_name}`}>
                      <td>
                        <strong>{labelText}</strong>
                        <div className="sub-text">{row.unit}</div>
                      </td>
                      <td>
                        {row.unguarded.n} / {row.governed.n}
                      </td>
                      <td>
                        {row.unguarded.mean !== null
                          ? `${fmtVal(row.unguarded.mean, dec)} (${fmtVal(row.unguarded.std, dec)})`
                          : "N/A"}
                        <div className="sub-text">
                          {row.unguarded.mean !== null ? fmtCiRange(row.unguarded, 3) : row.unguarded.ci_note}
                        </div>
                      </td>
                      <td>
                        {row.governed.mean !== null
                          ? `${fmtVal(row.governed.mean, dec)} (${fmtVal(row.governed.std, dec)})`
                          : "N/A"}
                        <div className="sub-text">
                          {row.governed.mean !== null ? fmtCiRange(row.governed, 3) : row.governed.ci_note}
                        </div>
                      </td>
                      <td>
                        {row.governed.median !== null
                          ? `${fmtVal(row.governed.median, dec)} [${fmtVal(
                              row.governed.minimum,
                              dec
                            )}, ${fmtVal(row.governed.maximum, dec)}]`
                          : "N/A"}
                      </td>
                      <td>
                        {row.mean_difference !== null ? fmtVal(row.mean_difference, dec) : "N/A"}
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
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      ))}

      {/* Phase 4: Balanced Research Interpretation */}
      <div className="disclaimer-box" style={{ marginTop: "1rem" }} data-testid="research-interpretation-box">
        <strong>Empirical Research Findings &amp; Balanced Trade-Offs (Synthetic Benchmark)</strong>
        <ul style={{ margin: "0.45rem 0 0 1.2rem", padding: 0, lineHeight: 1.5 }}>
          <li>
            <strong>Unauthorized execution prevention vs. return trade-offs:</strong> Governance eliminated settled
            unauthorized orders (0.0 across all scenarios), lowered market volatility (p = 0.0), and reduced peak
            price declines (p &le; 8.9e-7). However, Unguarded achieved higher mean returns in Scenario B (p = 0.0046)
            and non-significantly in Scenario A (p = 0.0540), whereas Governed outperformed on returns in Liquidity
            Shock Scenario C (p = 1.62e-5) and Normal Market Scenario D (p = 5.47e-6).
          </li>
          <li>
            <strong>False-positive blocking &amp; AML velocity limitation:</strong> Fixed size/velocity controls rejected
            57.91%–78.13% of legitimate simulated orders across scenarios. In Scenario B, execution prevention succeeded
            (0.0 settled) with 37.5% detector attribution (62.5% false-negative rate, 5.0 FNs per repetition)
            because 2% single-order caps intercepted the $2,400 split orders prior to cumulative 24h velocity detection.
          </li>
          <li>
            <strong>Safety interlocks, latency &amp; academic boundary:</strong> Scenario C triggered mean 201.77 circuit
            breakers and 190.97 non-liquidating drawdown halts (0 auto-liquidations). Fast-path checks stayed under
            0.07 ms (mean of rep-level p95) alongside 1.14–1.22 ms SQLite SHA-256 appends. All findings hold
            strictly within this single-asset discrete-time simulation and carry no live-market or compliance certification claims.
          </li>
        </ul>
      </div>
    </section>
  );
}
