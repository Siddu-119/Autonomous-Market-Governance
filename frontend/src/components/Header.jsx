import React from "react";

export default function Header({ status, loading, onRefresh }) {
  const statusLabel = loading
    ? "Checking Backend..."
    : status === "ok"
      ? "Backend Connected"
      : status === "degraded"
        ? "Backend Degraded"
        : "Backend Unreachable";

  const statusClass = loading
    ? "pill-pending"
    : status === "ok"
      ? "pill-ok"
      : "pill-error";

  return (
    <header className="top-header">
      <div className="header-titles">
        <div className="header-eyebrow">
          <span className="academic-tag">ACADEMIC SIMULATION ONLY</span>
          <span className="milestone-tag">
            Milestone 7 · Full-System Experimental Evaluation
          </span>
        </div>
        <h1>
          Governing Autonomous Market Agents: Out-of-Model Safety Interlocks &amp;
          Cross-Layer Authorization
        </h1>
      </div>

      <div className="header-actions">
        <div className={`connection-pill ${statusClass}`} role="status">
          <span className="dot" aria-hidden="true" />
          <span>{statusLabel}</span>
        </div>
        <button
          type="button"
          className="refresh-btn"
          onClick={onRefresh}
          disabled={loading}
        >
          {loading ? "Checking..." : "Refresh Health"}
        </button>
      </div>
    </header>
  );
}
