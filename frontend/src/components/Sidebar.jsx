import React from "react";

const NAV_ITEMS = [
  { id: "overview", label: "System Overview", stage: "Active", active: true },
  { id: "market", label: "Simulated Market", stage: "Active", active: true },
  { id: "comparison", label: "Agent Comparison", stage: "Active", active: true },
  { id: "layer1", label: "L1: Provenance & Quarantine", stage: "Active", active: true },
  { id: "layer2", label: "L2: Intent & Authorization", stage: "Active", active: true },
  { id: "layer3", label: "L3: Safety Interlocks", stage: "Active", active: true },
  { id: "layer4", label: "L4: Explainability & Audit", stage: "Active", active: true },
  { id: "experiments", label: "Experimental Evaluation", stage: "Active", active: true },
];

export default function Sidebar({ selectedSection, onSelectSection }) {
  return (
    <aside className="sidebar" aria-label="Research Workspace Navigation">
      <div className="sidebar-brand">
        <span className="brand-badge">RESEARCH LAB</span>
        <h2>AMG Framework</h2>
        <p>Explainability–Compliance Trilemma Testbed</p>
      </div>

      <nav className="sidebar-nav">
        {NAV_ITEMS.map((item) => {
          const isSelected = selectedSection === item.id;
          return (
            <button
              key={item.id}
              type="button"
              className={`nav-item ${isSelected ? "is-selected" : ""} ${
                !item.active ? "is-upcoming" : ""
              }`}
              onClick={() => onSelectSection(item.id)}
              aria-current={isSelected ? "page" : undefined}
            >
              <span className="nav-label">{item.label}</span>
              <span className={`nav-stage ${item.active ? "stage-live" : ""}`}>
                {item.stage}
              </span>
            </button>
          );
        })}
      </nav>

      <div className="sidebar-footer">
        <div className="disclaimer-box">
          <strong>Simulation Boundary</strong>
          <p>
            Academic research environment only. No broker links, no real capital,
            and no compliance certification claims.
          </p>
        </div>
      </div>
    </aside>
  );
}
