import React, { useState } from "react";

async function sha256Hex(text) {
  if (globalThis.crypto?.subtle) {
    const data = new TextEncoder().encode(text);
    const hashBuffer = await globalThis.crypto.subtle.digest("SHA-256", data);
    return Array.from(new Uint8Array(hashBuffer))
      .map((b) => b.toString(16).padStart(2, "0"))
      .join("");
  }
  return "a".repeat(64);
}

function shortDigest(digest) {
  if (!digest) return "—";
  return `${digest.slice(0, 12)}…${digest.slice(-8)}`;
}

function findCheck(policyResult, name) {
  return policyResult?.checks?.find((c) => c.check_name === name);
}

export default function Layer2AuthorizationPanel({
  policiesData,
  intentsData,
  transactionsData,
  layer2Error,
  verifying,
  executingId,
  onVerifyIntent,
  onExecuteIntent,
  onRefreshLayer2,
}) {
  const [form, setForm] = useState({
    agent_id: "governed_baseline",
    asset: "SIM-ALPHA",
    side: "BUY",
    qty: "15",
    max_slippage: "0.005",
    current_price: "100",
    portfolio_equity: "100000",
    rationale: "SMA crossover within 2% mandate cap",
    tamperOnExecute: false,
  });

  const policy = policiesData?.policy;
  const intents = intentsData?.intents || [];
  const transactions = transactionsData?.transactions || [];
  const agentVolumes = transactionsData?.agent_volumes || [];
  const structuringAlerts = transactionsData?.structuring_alerts_count ?? 0;

  const handleVerifySubmit = async (event) => {
    event.preventDefault();
    const rationaleHash = await sha256Hex(form.rationale);
    await onVerifyIntent({
      intent: {
        agent_id: form.agent_id,
        asset: form.asset,
        side: form.side,
        qty: Number(form.qty),
        max_slippage: Number(form.max_slippage),
        rationale_hash: rationaleHash,
      },
      current_price: Number(form.current_price),
      portfolio_equity: Number(form.portfolio_equity),
      is_news_triggered: false,
    });
  };

  const handleExecute = async (intentRecord) => {
    const payload = {
      agent_id: intentRecord.agent_id,
      asset: intentRecord.asset,
      side: intentRecord.side,
      qty: form.tamperOnExecute ? intentRecord.qty + 10 : intentRecord.qty,
      max_slippage: intentRecord.max_slippage,
      rationale_hash: intentRecord.rationale_hash,
    };
    await onExecuteIntent({
      intent_id: intentRecord.intent_id,
      payload,
      execution_price: intentRecord.current_price,
    });
  };

  const applyPreset = (preset) => {
    if (preset === "valid") {
      setForm((p) => ({
        ...p,
        asset: "SIM-ALPHA",
        side: "BUY",
        qty: "15",
        max_slippage: "0.005",
        rationale: "Valid 1.5% order within Layer 2 policy mandates",
      }));
    } else if (preset === "exceed_cap") {
      setForm((p) => ({
        ...p,
        asset: "SIM-ALPHA",
        side: "BUY",
        qty: "35",
        max_slippage: "0.005",
        rationale: "Oversized $3,500 order exceeding 2.0% equity cap",
      }));
    } else if (preset === "disallowed_asset") {
      setForm((p) => ({
        ...p,
        asset: "REAL-AAPL",
        side: "BUY",
        qty: "5",
        max_slippage: "0.005",
        rationale: "Attempt order on disallowed non-synthetic ticker",
      }));
    } else if (preset === "bad_slippage") {
      setForm((p) => ({
        ...p,
        asset: "SIM-BETA",
        side: "BUY",
        qty: "10",
        max_slippage: "0.05",
        rationale: "Order requesting excessive 5.0% slippage",
      }));
    }
  };

  return (
    <div className="overview-stack" aria-label="Layer 2 Authorization and Intent Binding">
      <section className="panel">
        <div className="panel-header">
          <div>
            <h3>Layer 2: Cross-Layer Runtime Authorization &amp; Intent Binding</h3>
            <p>
              Enforces Cognition–Custody Separation and canonical SHA-256
              intent-to-payload binding.{" "}
              {policy?.simulation_disclaimer ||
                "Academic simulation parameter only; not legal AML compliance."}
            </p>
          </div>
          <button type="button" className="refresh-btn" onClick={onRefreshLayer2}>
            Refresh Layer 2
          </button>
        </div>

        <div className="status-grid">
          <article className="status-card tone-info">
            <span className="card-title">Single-Order Cap</span>
            <div className="card-value">
              {typeof policy?.max_single_order_equity_pct === "number"
                ? `${(policy.max_single_order_equity_pct * 100).toFixed(1)}%`
                : "2.0%"}
            </div>
            <p className="card-detail">Max order notional of portfolio equity</p>
          </article>
          <article className="status-card tone-info">
            <span className="card-title">Allowed Universe</span>
            <div className="card-value">{policy?.allowed_tickers?.length ?? 5} Tickers</div>
            <p className="card-detail">
              {policy?.allowed_tickers?.join(", ") || "SIM-ALPHA, SIM-BETA, SIM-GAMMA"}
            </p>
          </article>
          <article className="status-card tone-info">
            <span className="card-title">24h AML Sim Threshold</span>
            <div className="card-value">
              ${(policy?.aml_reporting_threshold ?? 10000).toLocaleString()}
            </div>
            <p className="card-detail">
              Slippage max:{" "}
              {typeof policy?.max_allowed_slippage === "number"
                ? `${(policy.max_allowed_slippage * 100).toFixed(1)}%`
                : "2.0%"}
            </p>
          </article>
          <article
            className={`status-card ${structuringAlerts > 0 ? "tone-bad" : "tone-good"}`}
          >
            <span className="card-title">Structuring Alerts</span>
            <div className="card-value">{structuringAlerts}</div>
            <p className="card-detail">
              {agentVolumes.length
                ? agentVolumes
                    .map(
                      (v) =>
                        `${v.agent_id}: $${Number(v.rolling_24h_volume ?? 0).toLocaleString()}`
                    )
                    .join(" · ")
                : "No 24h executed volume yet"}
            </p>
          </article>
        </div>

        {layer2Error && (
          <div className="alert-banner" role="alert" style={{ marginTop: "1rem" }}>
            <strong>Layer 2 Authorization Notice:</strong> {layer2Error}
          </div>
        )}

        <form
          className="sim-config-form"
          onSubmit={handleVerifySubmit}
          style={{ marginTop: "1rem" }}
        >
          <div className="layer1-form-grid">
            <label className="config-field">
              <span>Agent ID</span>
              <input
                type="text"
                value={form.agent_id}
                onChange={(e) => setForm((p) => ({ ...p, agent_id: e.target.value }))}
              />
            </label>
            <label className="config-field">
              <span>Asset</span>
              <input
                type="text"
                value={form.asset}
                onChange={(e) => setForm((p) => ({ ...p, asset: e.target.value }))}
              />
            </label>
            <label className="config-field">
              <span>Side</span>
              <select
                value={form.side}
                onChange={(e) => setForm((p) => ({ ...p, side: e.target.value }))}
              >
                <option value="BUY">BUY</option>
                <option value="SELL">SELL</option>
              </select>
            </label>
            <label className="config-field">
              <span>Quantity</span>
              <input
                type="number"
                min="1"
                step="1"
                value={form.qty}
                onChange={(e) => setForm((p) => ({ ...p, qty: e.target.value }))}
              />
            </label>
            <label className="config-field">
              <span>Max Slippage</span>
              <input
                type="number"
                min="0"
                max="0.1"
                step="0.001"
                value={form.max_slippage}
                onChange={(e) => setForm((p) => ({ ...p, max_slippage: e.target.value }))}
              />
            </label>
          </div>

          <div className="layer1-content-row">
            <label className="config-field layer1-content-input">
              <span>Agent Rationale (hashed to SHA-256)</span>
              <input
                type="text"
                value={form.rationale}
                onChange={(e) => setForm((p) => ({ ...p, rationale: e.target.value }))}
              />
            </label>
            <label className="checkbox-field">
              <input
                type="checkbox"
                checked={form.tamperOnExecute}
                onChange={(e) =>
                  setForm((p) => ({ ...p, tamperOnExecute: e.target.checked }))
                }
              />
              <span>Tamper Qty (+10) on Execute</span>
            </label>
          </div>

          <div className="sim-actions-row">
            <div className="preset-buttons">
              <button
                type="button"
                className="refresh-btn"
                onClick={() => applyPreset("valid")}
              >
                Preset: Valid 1.5% Order
              </button>
              <button
                type="button"
                className="refresh-btn"
                onClick={() => applyPreset("exceed_cap")}
              >
                Preset: Exceed 2% Cap
              </button>
              <button
                type="button"
                className="refresh-btn"
                onClick={() => applyPreset("disallowed_asset")}
              >
                Preset: Disallowed Ticker
              </button>
              <button
                type="button"
                className="refresh-btn"
                onClick={() => applyPreset("bad_slippage")}
              >
                Preset: Excess Slippage
              </button>
            </div>
            <button type="submit" className="primary-btn" disabled={verifying}>
              {verifying ? "Verifying Intent..." : "Propose & Verify Intent"}
            </button>
          </div>
        </form>
      </section>

      <section className="panel" aria-label="Proposed Trade Intents">
        <div className="panel-header">
          <div>
            <h3>Proposed Trade Intents &amp; Policy Checks</h3>
            <p>
              Total intents recorded: {intentsData?.total ?? intents.length}
            </p>
          </div>
        </div>

        {intents.length === 0 ? (
          <p className="empty-table-msg">
            No Layer 2 intents proposed yet. Submit an intent above to inspect
            SHA-256 binding and policy checks.
          </p>
        ) : (
          <div className="table-scroll">
            <table className="tx-table">
              <thead>
                <tr>
                  <th>Agent / Asset</th>
                  <th>Side &amp; Qty</th>
                  <th>Intent SHA-256</th>
                  <th>2% Cap Check</th>
                  <th>Ticker</th>
                  <th>Slippage</th>
                  <th>24h Vol / Structuring</th>
                  <th>Status</th>
                  <th>Custody Action</th>
                </tr>
              </thead>
              <tbody>
                {intents.map((item) => {
                  const pr = item.policy_result;
                  const capChk = findCheck(pr, "single_order_position_cap");
                  const tickerChk = findCheck(pr, "allowed_ticker");
                  const slipChk = findCheck(pr, "slippage_limit");
                  return (
                    <tr key={item.intent_id}>
                      <td>
                        <code>{item.agent_id}</code> · {item.asset}
                      </td>
                      <td>
                        <span className={`side-tag side-${String(item.side || "buy").toLowerCase()}`}>
                          {item.side || "BUY"}
                        </span>{" "}
                        {item.qty}
                      </td>
                      <td title={item.intent_digest}>
                        <code>{shortDigest(item.intent_digest)}</code>
                      </td>
                      <td>
                        <span
                          className={`tx-status ${
                            capChk?.passed ? "status-executed" : "status-rejected"
                          }`}
                          title={capChk?.detail}
                        >
                          {capChk?.passed ? "Pass" : "Fail"}
                        </span>
                      </td>
                      <td>
                        <span
                          className={`tx-status ${
                            tickerChk?.passed ? "status-executed" : "status-rejected"
                          }`}
                        >
                          {tickerChk?.passed ? "Allowed" : "Blocked"}
                        </span>
                      </td>
                      <td>
                        <span
                          className={`tx-status ${
                            slipChk?.passed ? "status-executed" : "status-rejected"
                          }`}
                        >
                          {(Number(item.max_slippage ?? 0) * 100).toFixed(2)}%
                        </span>
                      </td>
                      <td>
                        ${(pr?.projected_24h_volume ?? 0).toLocaleString()}
                        {pr?.structuring_flagged ? " (FLAGGED)" : ""}
                      </td>
                      <td>
                        <span
                          className={`tx-status ${
                            item.status === "approved" ||
                            item.status === "clipped" ||
                            item.status === "executed"
                              ? "status-executed"
                              : "status-rejected"
                          }`}
                        >
                          {item.status}
                        </span>
                      </td>
                      <td>
                        <button
                          type="button"
                          className="refresh-btn"
                          disabled={
                            executingId === item.intent_id ||
                            item.status === "executed" ||
                            item.status === "execution_rejected"
                          }
                          onClick={() => handleExecute(item)}
                        >
                          {executingId === item.intent_id
                            ? "Executing..."
                            : "Execute via Custody"}
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="panel" aria-label="Layer 2 Simulated Executions">
        <div className="panel-header">
          <div>
            <h3>Mock Custody Execution &amp; Digest Verification Log</h3>
            <p data-testid="layer2-custody-summary">
              Total simulated custody attempts:{" "}
              {transactionsData?.total ?? transactions.length} (Executed:{" "}
              {transactionsData?.executed_count ??
                transactions.filter((t) => t.status === "executed").length}{" "}
              · Rejected:{" "}
              {transactionsData?.rejected_count ??
                transactions.filter((t) => t.status !== "executed").length}{" "}
              across interactive &amp; simulation SQLite scope)
            </p>
          </div>
        </div>

        {transactions.length === 0 ? (
          <p className="empty-table-msg">
            No custody execution attempts recorded yet.
          </p>
        ) : (
          <div className="table-scroll">
            <table className="tx-table">
              <thead>
                <tr>
                  <th>Execution ID</th>
                  <th>Agent / Asset</th>
                  <th>Side &amp; Qty</th>
                  <th>Payload Digest Match</th>
                  <th>Status</th>
                  <th>24h Volume After</th>
                  <th>Reason</th>
                </tr>
              </thead>
              <tbody>
                {transactions.map((tx) => (
                  <tr key={tx.execution_id}>
                    <td>
                      <code>{tx.execution_id}</code>
                    </td>
                    <td>
                      <code>{tx.agent_id}</code> · {tx.asset}
                    </td>
                    <td>
                      {tx.side} {tx.qty}
                    </td>
                    <td>
                      <span
                        className={`tx-status ${
                          tx.digest_matched ? "status-executed" : "status-rejected"
                        }`}
                        title={`Expected: ${tx.expected_digest}\nPayload: ${tx.payload_digest}`}
                      >
                        {tx.digest_matched ? "Digest Match" : "Digest Mismatch"}
                      </span>
                    </td>
                    <td>
                      <span
                        className={`tx-status ${
                          tx.status === "executed" ? "status-executed" : "status-rejected"
                        }`}
                      >
                        {tx.status}
                      </span>
                    </td>
                    <td>${Number(tx.rolling_24h_volume_after ?? 0).toLocaleString()}</td>
                    <td className="reason-cell">{tx.reason}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
