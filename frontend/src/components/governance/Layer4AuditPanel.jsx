import React, { useEffect, useMemo, useState } from "react";
import { fetchRoleExplanation } from "../../api/client";

const ROLES = [
  { id: "regulator", label: "Regulator" },
  { id: "risk_validator", label: "Risk Validator" },
  { id: "retail_user", label: "Retail User" },
];

function shortHash(hash) {
  if (!hash) return "—";
  return `${hash.slice(0, 12)}…${hash.slice(-8)}`;
}

export default function Layer4AuditPanel({
  auditSummary,
  auditListData,
  integrityReport,
  filters,
  onChangeFilters,
  onVerifyChain,
  onRefreshAudit,
  verifyingChain,
  auditLoading,
  auditError,
}) {
  const [searchText, setSearchText] = useState("");
  const [selectedRecordId, setSelectedRecordId] = useState(null);
  const [activeRole, setActiveRole] = useState("regulator");
  const [explanation, setExplanation] = useState(null);
  const [explainLoading, setExplainLoading] = useState(false);
  const [explainError, setExplainError] = useState(null);

  const records = auditListData?.records || [];

  const filteredRecords = useMemo(() => {
    const q = searchText.trim().toLowerCase();
    if (!q) return records;
    return records.filter(
      (r) =>
        (r.record_id || "").toLowerCase().includes(q) ||
        (r.agent_id || "").toLowerCase().includes(q) ||
        (r.asset || "").toLowerCase().includes(q) ||
        (r.decision_outcome || "").toLowerCase().includes(q) ||
        (r.simulation_run_id || "").toLowerCase().includes(q)
    );
  }, [records, searchText]);

  const selectedRecord = useMemo(() => {
    if (!filteredRecords.length) return null;
    return (
      filteredRecords.find((r) => r.record_id === selectedRecordId) ||
      filteredRecords[0]
    );
  }, [filteredRecords, selectedRecordId]);

  useEffect(() => {
    if (!selectedRecord) {
      setExplanation(null);
      return;
    }
    const controller = new AbortController();
    setExplainLoading(true);
    setExplainError(null);
    fetchRoleExplanation(selectedRecord.record_id, activeRole, controller.signal)
      .then((data) => {
        setExplanation(data);
      })
      .catch((err) => {
        if (err.name !== "AbortError") {
          setExplainError(err.message || "Failed to generate role explanation.");
          setExplanation(null);
        }
      })
      .finally(() => {
        setExplainLoading(false);
      });
    return () => controller.abort();
  }, [selectedRecord, activeRole]);

  const activeIntegrity = integrityReport || auditSummary?.integrity;
  const integrityValid = activeIntegrity ? activeIntegrity.valid : true;

  return (
    <div className="overview-stack" aria-label="Layer 4 Explainability and Audit">
      {/* A. Audit Overview */}
      <section className="panel">
        <div className="panel-header">
          <div>
            <h3>Layer 4: Faithful, Audience-Calibrated Explainability &amp; Audit</h3>
            <p>
              Append-only SHA-256 hash-chained SQLite audit ledger. Explanations are
              deterministically anchored to immutable records without LLM fabrication.
            </p>
          </div>
          <div className="preset-buttons">
            <button
              type="button"
              className="refresh-btn"
              onClick={onVerifyChain}
              disabled={verifyingChain}
            >
              {verifyingChain ? "Verifying Chain..." : "Verify Hash Chain"}
            </button>
            <button type="button" className="refresh-btn" onClick={onRefreshAudit}>
              Refresh Audit
            </button>
          </div>
        </div>

        <div className="status-grid">
          <article
            className={`status-card ${integrityValid ? "tone-good" : "tone-bad"}`}
          >
            <span className="card-title">Ledger Integrity</span>
            <div className="card-value" data-testid="audit-integrity-status">
              {activeIntegrity?.status || "VALID"}
            </div>
            <p className="card-detail">
              {activeIntegrity
                ? `${activeIntegrity.total_records_checked} records verified`
                : "Awaiting chain verification"}
            </p>
          </article>

          <article className="status-card tone-info">
            <span className="card-title">Total Audit Records</span>
            <div className="card-value" data-testid="audit-total-count">
              {auditSummary?.total_records ?? 0}
            </div>
            <p className="card-detail">
              Approved: {auditSummary?.approved_count ?? 0} · Executed:{" "}
              {auditSummary?.executed_count ?? 0}
            </p>
          </article>

          <article className="status-card tone-info">
            <span className="card-title">Rejected / Blocked / Halted</span>
            <div className="card-value">
              {(auditSummary?.rejected_or_blocked_count ?? 0) +
                (auditSummary?.halted_count ?? 0)}
            </div>
            <p className="card-detail">
              Rejected/Blocked: {auditSummary?.rejected_or_blocked_count ?? 0} · Halted:{" "}
              {auditSummary?.halted_count ?? 0} · Resets: {auditSummary?.reset_count ?? 0}
            </p>
          </article>

          <article className="status-card tone-info">
            <span className="card-title">Last Audit &amp; Append Latency</span>
            <div className="card-value">
              {(auditSummary?.avg_append_latency_ms ?? 0).toFixed(3)} ms
            </div>
            <p className="card-detail">
              {auditSummary?.last_record_timestamp
                ? `Last: ${auditSummary.last_record_timestamp}`
                : "No records appended yet"}
            </p>
          </article>
        </div>

        {auditError && (
          <div className="alert-banner" role="alert" style={{ marginTop: "1rem" }}>
            <strong>Audit Error:</strong> {auditError}
          </div>
        )}

        {/* D. Ledger Integrity Inspector */}
        {activeIntegrity && !activeIntegrity.valid && (
          <div className="alert-banner" role="alert" style={{ marginTop: "1rem" }}>
            <strong>HASH CHAIN TAMPER DETECTED ({activeIntegrity.status}):</strong>{" "}
            {activeIntegrity.detail} First invalid record:{" "}
            <code>{activeIntegrity.first_invalid_record_id || "unknown"}</code> (
            {activeIntegrity.error_type}).
          </div>
        )}
      </section>

      {/* B. Audit Record Explorer */}
      <section className="panel" aria-label="Audit Record Explorer">
        <div className="panel-header">
          <div>
            <h3>Immutable Audit Record Explorer</h3>
            <p>
              Showing {filteredRecords.length} of {auditListData?.total ?? records.length}{" "}
              hash-chained records. Select a record to compare three audience views.
            </p>
          </div>
        </div>

        <div className="layer1-form-grid" style={{ marginBottom: "1rem" }}>
          <label className="config-field">
            <span>Search Records</span>
            <input
              type="text"
              placeholder="ID, asset, outcome..."
              value={searchText}
              onChange={(e) => setSearchText(e.target.value)}
            />
          </label>
          <label className="config-field">
            <span>Decision Type</span>
            <select
              value={filters.decision_type}
              onChange={(e) =>
                onChangeFilters((p) => ({ ...p, decision_type: e.target.value }))
              }
            >
              <option value="">All Decisions</option>
              <option value="approved">approved</option>
              <option value="rejected">rejected</option>
              <option value="blocked">blocked</option>
              <option value="halted">halted</option>
              <option value="executed">executed</option>
              <option value="reset">reset</option>
            </select>
          </label>
          <label className="config-field">
            <span>Agent ID Filter</span>
            <input
              type="text"
              placeholder="e.g. governed_baseline"
              value={filters.agent_id}
              onChange={(e) =>
                onChangeFilters((p) => ({ ...p, agent_id: e.target.value }))
              }
            />
          </label>
          <label className="config-field" style={{ gridColumn: "span 2" }}>
            <span>Simulation Run ID Filter</span>
            <input
              type="text"
              placeholder="e.g. sim-..."
              value={filters.simulation_run_id}
              onChange={(e) =>
                onChangeFilters((p) => ({
                  ...p,
                  simulation_run_id: e.target.value,
                }))
              }
            />
          </label>
        </div>

        {auditLoading ? (
          <p className="empty-table-msg">Loading hash-chained audit records...</p>
        ) : filteredRecords.length === 0 ? (
          <p className="empty-table-msg">
            No audit records match the current filters. Run a simulation or governance
            check to populate the ledger.
          </p>
        ) : (
          <div className="table-scroll">
            <table className="tx-table">
              <thead>
                <tr>
                  <th>Seq</th>
                  <th>Record ID</th>
                  <th>Decision</th>
                  <th>Agent / Asset</th>
                  <th>Prev → Current SHA-256</th>
                  <th>Cross-Layer Summary</th>
                  <th>Timestamp</th>
                </tr>
              </thead>
              <tbody>
                {filteredRecords.map((rec) => {
                  const isSelected = selectedRecord?.record_id === rec.record_id;
                  return (
                    <tr
                      key={rec.record_id}
                      onClick={() => setSelectedRecordId(rec.record_id)}
                      style={{
                        cursor: "pointer",
                        backgroundColor: isSelected
                          ? "rgba(56, 189, 248, 0.12)"
                          : undefined,
                      }}
                    >
                      <td>#{rec.seq}</td>
                      <td>
                        <code>{rec.record_id}</code>
                      </td>
                      <td>
                        <span
                          className={`tx-status ${
                            rec.decision_type === "approved" ||
                            rec.decision_type === "executed" ||
                            rec.decision_type === "reset"
                              ? "status-executed"
                              : "status-rejected"
                          }`}
                        >
                          {rec.decision_type}
                        </span>
                      </td>
                      <td>
                        <code>{rec.agent_id || "global"}</code>{" "}
                        {rec.asset ? `· ${rec.asset}` : ""}
                      </td>
                      <td
                        title={`Prev: ${rec.prev_record_hash}\nCurr: ${rec.current_record_hash}`}
                      >
                        <code>
                          {shortHash(rec.prev_record_hash)} →{" "}
                          {shortHash(rec.current_record_hash)}
                        </code>
                      </td>
                      <td className="reason-cell">{rec.decision_outcome}</td>
                      <td>{rec.timestamp}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* C. Three-Role Explanation Inspector */}
      <section className="panel" aria-label="Three-Role Explanation Inspector">
        <div className="panel-header">
          <div>
            <h3>Three-Role Faithful Explanation Inspector</h3>
            <p>
              {selectedRecord ? (
                <>
                  Viewing record <code>{selectedRecord.record_id}</code> across three
                  audience-calibrated perspectives.
                </>
              ) : (
                "Select an audit record above to inspect Regulator, Risk Validator, and Retail User views."
              )}
            </p>
          </div>

          <div className="preset-buttons" role="tablist" aria-label="Explanation Roles">
            {ROLES.map((r) => (
              <button
                key={r.id}
                type="button"
                role="tab"
                aria-selected={activeRole === r.id}
                className={activeRole === r.id ? "primary-btn" : "refresh-btn"}
                onClick={() => setActiveRole(r.id)}
              >
                {r.label}
              </button>
            ))}
          </div>
        </div>

        {!selectedRecord ? (
          <p className="empty-table-msg">No audit record selected.</p>
        ) : explainLoading ? (
          <p className="empty-table-msg">Rendering {activeRole} explanation...</p>
        ) : explainError ? (
          <div className="alert-banner" role="alert">
            <strong>Explanation Error:</strong> {explainError}
          </div>
        ) : explanation ? (
          <div className="overview-stack">
            <div className="layer-card">
              <div className="layer-top">
                <span className="layer-chip" data-testid="active-role-title">
                  {explanation.role_title}
                </span>
                <span className="layer-status">
                  Record <code>{explanation.record_id}</code> · Render:{" "}
                  {Number(explanation.explanation_latency_ms ?? 0).toFixed(3)} ms
                </span>
              </div>
              <p style={{ marginBottom: "0.75rem", color: "#e2e8f0" }}>
                {explanation.summary_text}
              </p>

              <div className="preset-buttons" style={{ marginBottom: "0.75rem" }}>
                {(explanation.epistemic_badges || []).map((badge) => (
                  <span key={badge} className="badge-outline">
                    {badge}
                  </span>
                ))}
              </div>

              <p className="sim-note" style={{ marginBottom: "0.35rem" }}>
                <strong>Feature Attribution:</strong> {explanation.feature_attribution}
              </p>
              <p className="sim-note" style={{ marginBottom: "0.35rem" }}>
                <strong>Faithfulness:</strong> {explanation.faithfulness_notice}
              </p>
              {explanation.regulatory_mapping_note && (
                <p className="sim-note" style={{ color: "#fbbf24" }}>
                  <strong>Regulatory Disclaimer:</strong>{" "}
                  {explanation.regulatory_mapping_note}
                </p>
              )}
            </div>

            <pre className="json-preview" data-testid="explanation-details-json">
              {JSON.stringify(explanation.structured_details, null, 2)}
            </pre>
          </div>
        ) : null}
      </section>
    </div>
  );
}
