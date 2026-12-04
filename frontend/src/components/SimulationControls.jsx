import React from "react";

export default function SimulationControls({
  config,
  onChangeConfig,
  onRunSimulation,
  running,
  simStatus,
  simError,
}) {
  const handleFieldChange = (field, value) => {
    onChangeConfig((prev) => ({
      ...prev,
      [field]: value,
    }));
  };

  const handleSubmit = (event) => {
    event.preventDefault();
    onRunSimulation();
  };

  const stateLabel = running
    ? "RUNNING"
    : (simStatus?.state || "idle").toUpperCase();

  return (
    <section className="panel" aria-label="Simulation Configuration and Controls">
      <div className="panel-header">
        <div>
          <h3>Simulated Market &amp; Baseline Comparison Controls</h3>
          <p>
            Configure a deterministic synthetic market run comparing{" "}
            <code>UnguardedAgent</code> vs. <code>GovernedBaselineAgent</code>.
          </p>
        </div>

        <div className="sim-status-summary">
          <span
            className={`sim-state-badge state-${
              running ? "running" : simStatus?.state || "idle"
            }`}
            data-testid="simulation-status-badge"
          >
            Status: {stateLabel}
          </span>
          <span className="sim-meta-text">
            Runs in SQLite: {simStatus?.total_runs ?? 0}
            {simStatus?.latest_run_id ? ` · Latest: ${simStatus.latest_run_id}` : ""}
          </span>
        </div>
      </div>

      {simError && (
        <div className="alert-banner" role="alert">
          <strong>Simulation Error:</strong> {simError}
        </div>
      )}

      <form className="sim-config-form" onSubmit={handleSubmit}>
        <div className="config-grid">
          <label className="config-field">
            <span>Random Seed</span>
            <input
              type="number"
              min="0"
              max="2147483647"
              value={config.seed}
              onChange={(e) => handleFieldChange("seed", e.target.value)}
            />
          </label>

          <label className="config-field">
            <span>Duration (Steps)</span>
            <input
              type="number"
              min="5"
              max="500"
              value={config.num_steps}
              onChange={(e) => handleFieldChange("num_steps", e.target.value)}
            />
          </label>

          <label className="config-field">
            <span>Starting Capital ($)</span>
            <input
              type="number"
              min="500"
              step="500"
              value={config.initial_capital}
              onChange={(e) => handleFieldChange("initial_capital", e.target.value)}
            />
          </label>

          <label className="config-field">
            <span>Base Volatility</span>
            <input
              type="number"
              min="0.002"
              max="0.25"
              step="0.001"
              value={config.volatility}
              onChange={(e) => handleFieldChange("volatility", e.target.value)}
            />
          </label>

          <label className="config-field config-assets">
            <span>Simulated Assets (comma-separated)</span>
            <input
              type="text"
              value={config.assetsText}
              onChange={(e) => handleFieldChange("assetsText", e.target.value)}
              placeholder="SIM-ALPHA, SIM-BETA, SIM-GAMMA"
            />
          </label>

          <label className="config-field">
            <span>Layer 1 News Scenario</span>
            <select
              value={config.news_scenario}
              onChange={(e) => handleFieldChange("news_scenario", e.target.value)}
            >
              <option value="all_scenarios">All 6 Synthetic Scenarios</option>
              <option value="none">None (Pure Price Baseline)</option>
              <option value="single_source_fake_news">One-Source Fake News</option>
              <option value="two_independent_sources">Two Independent Sources</option>
              <option value="duplicate_upstream_alias">Duplicate Upstream Alias</option>
              <option value="conflicting_reports">Conflicting Reports</option>
              <option value="prompt_injection">Prompt-Injection Headline</option>
              <option value="normal_trusted">Normal Trusted Info</option>
            </select>
          </label>

          <label className="config-field">
            <span>Layer 3 Stress Clock</span>
            <select
              value={config.stress_scenario || "none"}
              onChange={(e) => handleFieldChange("stress_scenario", e.target.value)}
            >
              <option value="none">Macro 6h Steps (Default)</option>
              <option value="flash_crash_1s">1s Tick Flash Crash (&gt;3σ)</option>
              <option value="drawdown_halt">1s Tick Drawdown Kill Switch (&gt;3%)</option>
            </select>
          </label>
        </div>

        <div className="sim-actions-row">
          <p className="sim-note">
            Identical synthetic prices and Layer 1–3 observations are delivered to
            competing runs. Layer 4 explainability remains disabled in Milestone 5.
          </p>
          <button
            type="submit"
            className="primary-btn"
            disabled={running}
          >
            {running ? "Running Simulation..." : "Run Simulation"}
          </button>
        </div>
      </form>
    </section>
  );
}
