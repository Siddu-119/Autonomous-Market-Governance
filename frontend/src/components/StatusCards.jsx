import React from "react";

export default function StatusCards({ health, error, lastChecked }) {
  const db = health?.database;
  const rawStatus = typeof health?.status === "string" ? health.status.trim() : "";
  const statusLabel = rawStatus
    ? rawStatus.toUpperCase()
    : error
      ? "OFFLINE"
      : "LOADING";
  const serviceDetail = health?.service
    ? `${health.service}${health?.version ? ` (v${health.version})` : ""}`
    : error || "Contacting /api/health...";

  const cards = [
    {
      title: "FastAPI Backend",
      value: statusLabel,
      detail: serviceDetail,
      tone: rawStatus === "ok" ? "good" : error ? "bad" : "neutral",
    },
    {
      title: "SQLite Persistence",
      value: db?.connected ? "CONNECTED" : error ? "UNAVAILABLE" : "CHECKING",
      detail: db
        ? `SQLite ${db.sqlite_version || "unknown"} · Schema ${db.schema_version ?? "uninitialized"}`
        : "Waiting for database probe",
      tone: db?.connected && db?.schema_version ? "good" : error ? "bad" : "neutral",
    },
    {
      title: "Simulation Scope",
      value: health?.simulation_mode === "academic-research-only" ? "ISOLATED" : "ACADEMIC",
      detail: `Environment: ${health?.environment ?? "local"} · No live market access`,
      tone: "info",
    },
    {
      title: "Last Health Probe",
      value: lastChecked ? new Date(lastChecked).toLocaleTimeString() : "—",
      detail: health?.timestamp
        ? `Server UTC: ${health.timestamp}`
        : "Click Refresh Health to re-probe",
      tone: "neutral",
    },
  ];

  return (
    <section className="status-grid" aria-label="System Health Summary">
      {cards.map((card) => (
        <article key={card.title} className={`status-card tone-${card.tone}`}>
          <div className="card-header">
            <span className="card-title">{card.title}</span>
          </div>
          <div className="card-value">{card.value}</div>
          <p className="card-detail">{card.detail}</p>
        </article>
      ))}
    </section>
  );
}
