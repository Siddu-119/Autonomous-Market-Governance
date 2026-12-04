import React from "react";

export default function ArchitectureOverview({
  health,
  error,
  selectedSection,
  simStatus,
  signalsData,
  layer2Policies,
  layer3Interlocks,
  auditSummary,
  experimentHistory,
}) {
  const db = health?.database;
  const tables = new Set(db?.initialized_tables || []);
  const backendHealthy = Boolean(health?.status === "ok" && db?.connected);

  const resolveStatus = (liveReady, tableName, isUpcomingFallback = false) => {
    if (liveReady || (backendHealthy && tables.has(tableName))) {
      return "Complete";
    }
    if (error) {
      return "Unavailable";
    }
    if (!health) {
      return "Checking...";
    }
    return isUpcomingFallback ? "Upcoming" : "Unavailable";
  };

  const milestones = [
    {
      id: "milestone1",
      milestone: "Milestone 1",
      layer: "Foundation",
      title: "Project Foundation & Health Telemetry",
      description:
        "FastAPI service, SQLite schema initialization, health checks, and modular React dashboard shell.",
      status:
        backendHealthy && Boolean(db?.schema_version)
          ? "Complete"
          : error
            ? "Unavailable"
            : health?.status
              ? "Degraded"
              : "Checking...",
      evidence: db?.connected
        ? `SQLite ${db.sqlite_version} · Schema ${db.schema_version ?? "none"}`
        : "Waiting for /api/health",
    },
    {
      id: "milestone2",
      milestone: "Milestone 2",
      layer: "Market Engine",
      title: "Simulated Market & Baseline Agent Comparison",
      description:
        "Reproducible discrete-time synthetic market comparing Unguarded vs. Governed baseline strategies.",
      status: resolveStatus(simStatus !== null, "simulation_runs"),
      evidence: simStatus
        ? `${simStatus.total_runs ?? 0} simulation runs persisted`
        : tables.has("simulation_runs")
          ? "SQLite simulation_runs ready"
          : "Awaiting /api/simulation/status",
    },
    {
      id: "layer1",
      milestone: "Milestone 3",
      layer: "Layer 1",
      title: "Provenance-Verified Perception & Quarantine Memory",
      description:
        "SHA-256 content checks, multi-wire source confirmation, injection screening, and TTL quarantine memory.",
      status: resolveStatus(signalsData !== null, "layer1_signals"),
      evidence: signalsData
        ? `${signalsData.total ?? 0} evaluated signals tracked`
        : tables.has("layer1_signals")
          ? "SQLite layer1_signals ready"
          : "Awaiting /api/governance/signals",
    },
    {
      id: "layer2",
      milestone: "Milestone 4",
      layer: "Layer 2",
      title: "Cross-Layer Intent Binding & Authorization",
      description:
        "Strict TradeIntent schema, Cognition–Custody Separation, SHA-256 payload digest binding, and AML velocity caps.",
      status: resolveStatus(layer2Policies !== null, "layer2_intents"),
      evidence:
        typeof layer2Policies?.policy?.max_single_order_equity_pct === "number"
          ? `Max single order: ${(layer2Policies.policy.max_single_order_equity_pct * 100).toFixed(1)}%`
          : tables.has("layer2_intents")
            ? "SQLite layer2_intents ready"
            : "Awaiting /api/governance/policies",
    },
    {
      id: "layer3",
      milestone: "Milestone 5",
      layer: "Layer 3",
      title: "Deterministic Out-of-Model Safety Interlocks",
      description:
        "Non-bypassable 60s 3-sigma volatility circuit breaker, non-selling 3.0% drawdown kill switch, and 3-peer fan-out limiter.",
      status: resolveStatus(layer3Interlocks !== null, "layer3_interlock_events"),
      evidence: layer3Interlocks?.status
        ? layer3Interlocks.status.circuit_breaker_active
          ? "Circuit breaker FROZEN"
          : "Circuit breaker CLEAR"
        : tables.has("layer3_interlock_events")
          ? "SQLite layer3 tables ready"
          : "Awaiting /api/governance/interlocks",
    },
    {
      id: "layer4",
      milestone: "Milestone 6",
      layer: "Layer 4",
      title: "Faithful, Audience-Calibrated Explainability & Audit",
      description:
        "Append-only SHA-256 hash-chained audit ledger with deterministic Regulator, Risk Validator, and Retail User views.",
      status: resolveStatus(auditSummary !== null, "layer4_audit_ledger"),
      evidence: auditSummary
        ? `${auditSummary.total_records ?? 0} audit records · Chain ${auditSummary.integrity?.status ?? "UNKNOWN"}`
        : tables.has("layer4_audit_ledger")
          ? "SQLite layer4_audit_ledger ready"
          : "Awaiting /api/governance/audit/summary",
    },
    {
      id: "experiments",
      milestone: "Milestone 7",
      layer: "Evaluation",
      title: "Full-System Paired-Seed Experimental Evaluation",
      description:
        "200-agent multi-repetition paired-seed benchmark across Flash Crash, Prompt Injection + AML, Liquidity Shock, and Normal Market.",
      status: resolveStatus(experimentHistory !== null, "experiments", true),
      evidence: experimentHistory
        ? `${experimentHistory.total ?? 0} paired experiment runs persisted`
        : tables.has("experiments")
          ? "SQLite experiments ready"
          : "Not active in current backend probe",
    },
  ];

  const completedCoreCount = milestones
    .slice(0, 6)
    .filter((m) => m.status === "Complete").length;
  const m7Complete = milestones[6].status === "Complete";

  const overallBadge =
    completedCoreCount === 6
      ? m7Complete
        ? "Milestones 1–7 Complete"
        : "Milestones 1–6 Complete · M7 Upcoming"
      : `${completedCoreCount}/6 Core Milestones Active`;

  return (
    <div className="overview-stack">
      {error && (
        <div className="alert-banner" role="alert">
          <strong>Backend Connection Issue:</strong> {error}
        </div>
      )}

      <section className="panel" aria-label="Architecture Milestone Status">
        <div className="panel-header">
          <div>
            <h3>4-Layer Governance Architecture Status</h3>
            <p>
              Live implementation status derived from backend health, initialized SQLite
              tables, and active subsystem probes.
              {selectedSection !== "overview" && (
                <>
                  {" "}
                  Active workspace section: <code>{selectedSection}</code>.
                </>
              )}
            </p>
          </div>
          <span className="badge-outline" data-testid="architecture-milestone-badge">
            {overallBadge}
          </span>
        </div>

        <div className="layer-grid">
          {milestones.map((item) => (
            <div
              key={item.id}
              className="layer-card"
              data-testid={`milestone-card-${item.id}`}
            >
              <div className="layer-top">
                <span className="layer-chip">
                  {item.milestone} · {item.layer}
                </span>
                <span
                  className={`layer-status ${
                    item.status === "Complete"
                      ? "status-executed"
                      : item.status === "Upcoming"
                        ? ""
                        : "status-rejected"
                  }`}
                >
                  {item.status}
                </span>
              </div>
              <h4>{item.title}</h4>
              <p>{item.description}</p>
              <p className="card-detail" style={{ marginTop: "0.45rem" }}>
                {item.evidence}
              </p>
            </div>
          ))}
        </div>
      </section>

      <section className="panel">
        <div className="panel-header">
          <div>
            <h3>Backend Health Telemetry</h3>
            <p>Live diagnostic response from FastAPI GET /api/health and SQLite.</p>
          </div>
        </div>

        <pre className="json-preview" data-testid="health-json">
          {health
            ? JSON.stringify(health, null, 2)
            : error
              ? JSON.stringify({ status: "unreachable", error }, null, 2)
              : "Loading /api/health..."}
        </pre>
      </section>
    </div>
  );
}
