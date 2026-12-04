import React, { useEffect, useState } from "react";

function formatSeconds(secValue) {
  const sec = Math.max(0, Number(secValue) || 0);
  const mins = Math.floor(sec / 60);
  const rem = sec % 60;
  return `${String(mins).padStart(2, "0")}:${String(rem).padStart(2, "0")}`;
}

export default function Layer3InterlocksPanel({
  interlocksData,
  eventsData,
  agentsData,
  layer3Error,
  busyAction,
  onInjectPriceDrop,
  onTriggerDrawdown,
  onAttemptFanoutFlood,
  onResetAgent,
  onRefreshLayer3,
}) {
  const [resetForm, setResetForm] = useState({
    agent_id: "governed_baseline",
    authorization_token: "",
    authorized_by: "risk_officer",
    reason: "Manual drawdown review completed",
  });
  const [resetValidationError, setResetValidationError] = useState(null);
  const [elapsedTick, setElapsedTick] = useState(0);

  useEffect(() => {
    setElapsedTick(0);
    const timer = setInterval(() => {
      setElapsedTick((prev) => prev + 1);
    }, 1000);
    return () => clearInterval(timer);
  }, [interlocksData]);

  const status = interlocksData?.status;
  const events = eventsData?.events || [];
  const fanoutLogs = eventsData?.fanout_logs || [];
  const agents = agentsData?.agents || [];

  const liveFreezeRemaining = status?.circuit_breaker_active
    ? Math.max(0, (status.freeze_seconds_remaining || 0) - elapsedTick)
    : 0;
  const breakerActive = Boolean(status?.circuit_breaker_active && liveFreezeRemaining > 0);

  const handleResetSubmit = async (event) => {
    event.preventDefault();
    if (!resetForm.authorization_token.trim()) {
      setResetValidationError(
        "Authorization token is required to reset a HALTED agent (set AMG_LAYER3_RESET_AUTH_TOKEN on the backend)."
      );
      return;
    }
    setResetValidationError(null);
    await onResetAgent(resetForm);
  };

  return (
    <div className="overview-stack" aria-label="Layer 3 Out-of-Model Safety Interlocks">
      <section className="panel">
        <div className="panel-header">
          <div>
            <h3>Layer 3: Deterministic Out-of-Model Safety Interlocks</h3>
            <p>
              Zero-LLM deterministic fast-path interlocks.{" "}
              {status?.research_parameters_note ||
                "Research prototype parameters: 3.0-sigma, 600s freeze, 3.0% drawdown, and 3-peer limits."}
            </p>
          </div>
          <button type="button" className="refresh-btn" onClick={onRefreshLayer3}>
            Refresh Layer 3
          </button>
        </div>

        <div className="status-grid">
          <article
            className={`status-card ${breakerActive ? "tone-bad" : "tone-good"}`}
          >
            <span className="card-title">Global Circuit Breaker</span>
            <div className="card-value" data-testid="circuit-breaker-state">
              {breakerActive ? "FROZEN" : "CLEAR"}
            </div>
            <p className="card-detail">
              {breakerActive
                ? `Freeze countdown: ${formatSeconds(liveFreezeRemaining)} (${status?.affected_assets?.join(", ") || "all"})`
                : "No active 600s volatility freeze"}
            </p>
          </article>

          <article className="status-card tone-info">
            <span className="card-title">60s Drop vs 3σ Threshold</span>
            <div className="card-value">
              {(status?.measured_price_drop_pct ?? 0).toFixed(2)}% /{" "}
              {(status?.trigger_threshold_3sigma_pct ?? 1.5).toFixed(2)}%
            </div>
            <p className="card-detail">
              Calm baseline σ:{" "}
              {(status?.calm_volatility_baseline_pct ?? 0.5).toFixed(2)}%
            </p>
          </article>

          <article
            className={`status-card ${
              (agentsData?.halted_count ?? 0) > 0 ? "tone-bad" : "tone-good"
            }`}
          >
            <span className="card-title">Halted Agents / Blocked Orders</span>
            <div className="card-value">
              {agentsData?.halted_count ?? 0} HALTED ·{" "}
              {interlocksData?.blocked_orders_count ?? 0} Blocked
            </div>
            <p className="card-detail">
              Fan-out rejections: {interlocksData?.fanout_rejections_count ?? 0}
            </p>
          </article>

          <article className="status-card tone-info">
            <span className="card-title">Measured Fast-Path Latency</span>
            {(status?.evaluations_count ?? 0) > 0 ? (
              <>
                <div className="card-value" data-testid="layer3-latency">
                  {(status?.last_fast_path_latency_ms ?? 0).toFixed(3)} ms
                </div>
                <p className="card-detail" data-testid="layer3-latency-detail">
                  Avg: {(status?.avg_fast_path_latency_ms ?? 0).toFixed(3)} ms · Min:{" "}
                  {status?.min_fast_path_latency_ms !== null &&
                  status?.min_fast_path_latency_ms !== undefined
                    ? `${Number(status.min_fast_path_latency_ms).toFixed(3)} ms`
                    : "N/A"}{" "}
                  · Max: {(status?.max_fast_path_latency_ms ?? 0).toFixed(3)} ms (
                  {status.evaluations_count} samples)
                </p>
              </>
            ) : (
              <>
                <div className="card-value" data-testid="layer3-latency">
                  N/A
                </div>
                <p className="card-detail" data-testid="layer3-latency-detail">
                  No measurements yet (submit a market tick or order check)
                </p>
              </>
            )}
          </article>
        </div>

        {layer3Error && (
          <div className="alert-banner" role="alert" style={{ marginTop: "1rem" }}>
            <strong>Layer 3 Interlock Alert:</strong> {layer3Error}
          </div>
        )}

        <div className="sim-actions-row" style={{ marginTop: "1rem", flexWrap: "wrap" }}>
          <div className="preset-buttons">
            <button
              type="button"
              className="refresh-btn"
              disabled={Boolean(busyAction)}
              onClick={onInjectPriceDrop}
            >
              {busyAction === "tick"
                ? "Injecting Drop..."
                : "Inject Sudden Price Drop (>3σ)"}
            </button>
            <button
              type="button"
              className="refresh-btn"
              disabled={Boolean(busyAction)}
              onClick={onTriggerDrawdown}
            >
              {busyAction === "drawdown"
                ? "Halting Agent..."
                : "Trigger Agent Drawdown (>3%)"}
            </button>
            <button
              type="button"
              className="refresh-btn"
              disabled={Boolean(busyAction)}
              onClick={onAttemptFanoutFlood}
            >
              {busyAction === "fanout"
                ? "Testing Fan-Out..."
                : "Attempt >3 Peer Broadcast"}
            </button>
          </div>
        </div>
      </section>

      <section className="panel" aria-label="Agent Kill Switch Status and Reset">
        <div className="panel-header">
          <div>
            <h3>Non-Selling Drawdown Kill Switch &amp; Authorized Reset</h3>
            <p>
              Monitors unrealized drawdown (&gt; 3.0% threshold). Preserves holdings and
              never issues automatic market-sell orders.
            </p>
          </div>
        </div>

        {agents.length === 0 ? (
          <p className="empty-table-msg">No agents registered yet.</p>
        ) : (
          <div className="table-scroll" style={{ marginBottom: "1rem" }}>
            <table className="tx-table">
              <thead>
                <tr>
                  <th>Agent ID</th>
                  <th>Status</th>
                  <th>Unrealized Drawdown</th>
                  <th>Unrealized PnL</th>
                  <th>Realized PnL</th>
                  <th>Preserved Holdings</th>
                  <th>Halt Reason</th>
                </tr>
              </thead>
              <tbody>
                {agents.map((ag) => (
                  <tr key={ag.agent_id}>
                    <td>
                      <code>{ag.agent_id}</code>
                    </td>
                    <td>
                      <span
                        className={`tx-status ${
                          ag.status === "ACTIVE" ? "status-executed" : "status-rejected"
                        }`}
                      >
                        {ag.status}
                      </span>
                    </td>
                    <td>{Number(ag.unrealized_drawdown_pct ?? 0).toFixed(2)}%</td>
                    <td>${Number(ag.unrealized_pnl ?? 0).toLocaleString()}</td>
                    <td>${Number(ag.realized_pnl ?? 0).toLocaleString()}</td>
                    <td>
                      {Object.keys(ag.holdings_preserved || {}).length
                        ? Object.entries(ag.holdings_preserved)
                            .map(([k, v]) => `${k}:${v}`)
                            .join(", ")
                        : "None"}
                    </td>
                    <td className="reason-cell">{ag.halt_reason || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <form className="sim-config-form" onSubmit={handleResetSubmit}>
          <div className="layer1-form-grid">
            <label className="config-field">
              <span>Agent ID to Reset</span>
              <input
                type="text"
                value={resetForm.agent_id}
                onChange={(e) =>
                  setResetForm((p) => ({ ...p, agent_id: e.target.value }))
                }
              />
            </label>
            <label className="config-field">
              <span>Authorization Token</span>
              <input
                type="password"
                required
                placeholder="Enter operator reset token"
                value={resetForm.authorization_token}
                onChange={(e) => {
                  if (resetValidationError) setResetValidationError(null);
                  setResetForm((p) => ({ ...p, authorization_token: e.target.value }));
                }}
              />
            </label>
            <label className="config-field">
              <span>Authorized By</span>
              <input
                type="text"
                value={resetForm.authorized_by}
                onChange={(e) =>
                  setResetForm((p) => ({ ...p, authorized_by: e.target.value }))
                }
              />
            </label>
            <label className="config-field" style={{ gridColumn: "span 2" }}>
              <span>Reset Justification</span>
              <input
                type="text"
                value={resetForm.reason}
                onChange={(e) =>
                  setResetForm((p) => ({ ...p, reason: e.target.value }))
                }
              />
            </label>
          </div>
          {resetValidationError && (
            <div className="alert-banner alert-error" role="alert" style={{ marginTop: "0.75rem" }}>
              <strong>Reset Token Required:</strong> {resetValidationError}
            </div>
          )}
          <div className="sim-actions-row">
            <span className="sim-note">
              Reactivation requires an operator token matching backend AMG_LAYER3_RESET_AUTH_TOKEN.
            </span>
            <button
              type="submit"
              className="primary-btn"
              disabled={busyAction === "reset"}
            >
              {busyAction === "reset" ? "Resetting..." : "Authorize Agent Reset"}
            </button>
          </div>
        </form>
      </section>

      <div className="charts-grid">
        <section className="panel" aria-label="Interlock Activation History">
          <div className="panel-header">
            <div>
              <h3>Interlock Activation &amp; Block History</h3>
              <p>Total recorded events: {eventsData?.total ?? events.length}</p>
            </div>
          </div>

          {events.length === 0 ? (
            <p className="empty-table-msg">No interlock events recorded yet.</p>
          ) : (
            <div className="table-scroll">
              <table className="tx-table">
                <thead>
                  <tr>
                    <th>Type</th>
                    <th>Agent</th>
                    <th>Latency</th>
                    <th>Reason</th>
                  </tr>
                </thead>
                <tbody>
                  {events.map((ev) => (
                    <tr key={ev.event_id}>
                      <td>
                        <span
                          className={`tx-status ${
                            ev.severity === "info" ? "status-executed" : "status-rejected"
                          }`}
                        >
                          {ev.event_type}
                        </span>
                      </td>
                      <td>{ev.agent_id || "global"}</td>
                      <td>{Number(ev.latency_ms ?? 0).toFixed(3)} ms</td>
                      <td className="reason-cell">{ev.reason}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section className="panel" aria-label="Fan-Out Rate Limit Decisions">
          <div className="panel-header">
            <div>
              <h3>Agent Fan-Out Rate Limiter (Max 3 Peers)</h3>
              <p>Tracks distinct peers contacted per window.</p>
            </div>
          </div>

          {fanoutLogs.length === 0 ? (
            <p className="empty-table-msg">No fan-out broadcast checks yet.</p>
          ) : (
            <div className="table-scroll">
              <table className="tx-table">
                <thead>
                  <tr>
                    <th>Sender</th>
                    <th>Recipients</th>
                    <th>Status</th>
                    <th>Reason</th>
                  </tr>
                </thead>
                <tbody>
                  {fanoutLogs.map((log) => (
                    <tr key={log.id}>
                      <td>
                        <code>{log.sender_id}</code>
                      </td>
                      <td>{(log.recipients || []).join(", ")}</td>
                      <td>
                        <span
                          className={`tx-status ${
                            log.allowed ? "status-executed" : "status-rejected"
                          }`}
                        >
                          {log.allowed ? "allowed" : "rejected"}
                        </span>
                      </td>
                      <td className="reason-cell">{log.reason}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
