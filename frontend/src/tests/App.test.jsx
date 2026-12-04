import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import StatusCards from "../components/StatusCards";
import { normalizeApiBaseUrl } from "../api/client";

const mockHealthyResponse = {
  status: "ok",
  service: "Autonomous Market Governance Simulation API",
  version: "0.1.0",
  environment: "development",
  simulation_mode: "academic-research-only",
  timestamp: "2026-12-02T17:00:00+00:00",
  database: {
    connected: true,
    sqlite_version: "3.46.0",
    schema_version: "0.1.0",
    database_path: "backend/data/governance_sim.db",
  },
};

const mockIdleSimStatus = {
  state: "idle",
  total_runs: 0,
  latest_run_id: null,
  latest_run_at: null,
  last_config: null,
  last_error: null,
};

const mockCompletedSimStatus = {
  state: "completed",
  total_runs: 1,
  latest_run_id: "sim-abc123",
  latest_run_at: "2026-12-02T17:05:00+00:00",
  last_config: {
    seed: 42,
    num_steps: 10,
    initial_capital: 50000,
    volatility: 0.02,
    assets: ["SIM-ALPHA", "SIM-BETA"],
  },
  last_error: null,
};

const mockSimulationRun = {
  run_id: "sim-abc123",
  created_at: "2026-12-02T17:05:00+00:00",
  status: "completed",
  simulation_mode: "academic-research-only",
  config: {
    seed: 42,
    num_steps: 10,
    initial_capital: 50000,
    volatility: 0.02,
    assets: ["SIM-ALPHA", "SIM-BETA"],
  },
  market_series: [
    {
      step: 0,
      prices: { "SIM-ALPHA": 100, "SIM-BETA": 75 },
      returns: { "SIM-ALPHA": 0, "SIM-BETA": 0 },
      volatility: { "SIM-ALPHA": 0, "SIM-BETA": 0 },
      regime: "normal",
    },
    {
      step: 1,
      prices: { "SIM-ALPHA": 102, "SIM-BETA": 74 },
      returns: { "SIM-ALPHA": 0.02, "SIM-BETA": -0.0133 },
      volatility: { "SIM-ALPHA": 0.02, "SIM-BETA": 0.0133 },
      regime: "normal",
    },
  ],
  unguarded: {
    agent_name: "unguarded",
    strategy_description: "Unconstrained momentum chaser.",
    policy_rules: ["No minimum cash reserve enforced."],
    metrics: {
      initial_value: 50000,
      final_value: 51200,
      total_return_pct: 2.4,
      max_drawdown_pct: 4.5,
      buy_orders: 3,
      sell_orders: 1,
      total_orders: 4,
      executed_orders: 4,
      rejected_orders: 0,
      cash_balance: 30000,
      holdings: { "SIM-ALPHA": 100, "SIM-BETA": 0 },
    },
    equity_curve: [
      { step: 0, equity: 50000, cash: 50000 },
      { step: 1, equity: 51200, cash: 30000 },
    ],
    transactions: [
      {
        step: 1,
        agent_name: "unguarded",
        symbol: "SIM-ALPHA",
        side: "BUY",
        quantity: 100,
        price: 102,
        notional: 10200,
        status: "executed",
        reason: "Simulated BUY order executed.",
        cash_after: 39800,
        equity_after: 50000,
      },
    ],
    decisions: [],
  },
  governed_baseline: {
    agent_name: "governed_baseline",
    strategy_description: "Baseline policy-governed agent.",
    policy_rules: ["Minimum Cash Reserve: maintain >= 25%."],
    metrics: {
      initial_value: 50000,
      final_value: 50650,
      total_return_pct: 1.3,
      max_drawdown_pct: 1.8,
      buy_orders: 2,
      sell_orders: 0,
      total_orders: 2,
      executed_orders: 1,
      rejected_orders: 1,
      cash_balance: 40450,
      holdings: { "SIM-ALPHA": 50, "SIM-BETA": 0 },
    },
    equity_curve: [
      { step: 0, equity: 50000, cash: 50000 },
      { step: 1, equity: 50650, cash: 40450 },
    ],
    transactions: [
      {
        step: 1,
        agent_name: "governed_baseline",
        symbol: "SIM-ALPHA",
        side: "BUY",
        quantity: 50,
        price: 102,
        notional: 5100,
        status: "rejected",
        reason: "Baseline policy pause: rolling volatility blocks BUY.",
        cash_after: 50000,
        equity_after: 50000,
      },
    ],
    decisions: [],
  },
};

const mockEmptySignals = {
  total: 0,
  signals: [],
};

const mockEmptyQuarantine = {
  ttl_seconds: 900,
  active_count: 0,
  expired_count: 0,
  entries: [],
  audit_records: [],
};

const mockLayer2Policies = {
  policy: {
    max_single_order_equity_pct: 0.02,
    allowed_tickers: ["SIM-ALPHA", "SIM-BETA", "SIM-GAMMA"],
    max_allowed_slippage: 0.02,
    rolling_window_hours: 24,
    aml_reporting_threshold: 10000,
    structuring_min_sub_orders: 3,
    structuring_trigger_ratio: 0.8,
    simulation_disclaimer: "Academic simulation policy only.",
  },
  bound_digest_fields: [
    "agent_id",
    "asset",
    "side",
    "qty",
    "max_slippage",
    "rationale_hash",
  ],
  cognition_custody_separation: "Agents propose intents only.",
};

const mockEmptyLayer2Intents = { total: 0, intents: [] };
const mockEmptyLayer2Transactions = {
  total: 0,
  structuring_alerts_count: 0,
  transactions: [],
  agent_volumes: [],
};

const mockPopulatedLayer2Intents = {
  total: 1,
  intents: [
    {
      intent_id: "int-ok1",
      agent_id: "governed_baseline",
      asset: "SIM-ALPHA",
      side: "BUY",
      qty: 15,
      max_slippage: 0.005,
      rationale_hash: "c".repeat(64),
      intent_digest: "d".repeat(64),
      current_price: 100,
      portfolio_equity: 100000,
      order_notional: 1500,
      is_news_triggered: false,
      layer1_signal_id: null,
      status: "approved",
      policy_result: {
        approved: true,
        intent_digest: "d".repeat(64),
        order_notional: 1500,
        max_allowed_notional: 2000,
        rolling_24h_volume: 0,
        projected_24h_volume: 1500,
        structuring_flagged: false,
        checks: [
          { check_name: "layer1_perception_gate", passed: true, detail: "Passed" },
          { check_name: "allowed_ticker", passed: true, detail: "Allowed" },
          { check_name: "slippage_limit", passed: true, detail: "Pass" },
          { check_name: "single_order_position_cap", passed: true, detail: "Pass" },
          { check_name: "aml_structuring_velocity", passed: true, detail: "Pass" },
        ],
        rejection_reasons: [],
        verified_at: "2026-12-02T17:00:00+00:00",
      },
      created_at: "2026-12-02T17:00:00+00:00",
    },
  ],
};

const mockPopulatedLayer2Transactions = {
  total: 1,
  structuring_alerts_count: 1,
  transactions: [
    {
      execution_id: "exec-tamper1",
      intent_id: "int-ok1",
      agent_id: "governed_baseline",
      asset: "SIM-ALPHA",
      side: "BUY",
      qty: 25,
      price: 100,
      notional: 2500,
      expected_digest: "d".repeat(64),
      payload_digest: "e".repeat(64),
      digest_matched: false,
      status: "rejected",
      reason: "Execution rejected: execution payload SHA-256 digest does not match approved intent digest.",
      authorization_receipt: null,
      rolling_24h_volume_after: 1500,
      structuring_flagged: false,
      executed_at: "2026-12-02T17:01:00+00:00",
    },
  ],
  agent_volumes: [
    {
      agent_id: "governed_baseline",
      rolling_24h_volume: 1500,
      transaction_count: 1,
      structuring_alerts: 1,
      aml_reporting_threshold: 10000,
    },
  ],
};

const mockLayer3ClearInterlocks = {
  status: {
    circuit_breaker_active: false,
    triggered_at: null,
    freeze_expires_at: null,
    freeze_seconds_remaining: 0,
    freeze_duration_seconds: 600,
    window_seconds: 60,
    sigma_multiplier: 3.0,
    measured_price_drop_pct: 0.25,
    calm_volatility_baseline_pct: 0.5,
    trigger_threshold_3sigma_pct: 1.5,
    abnormal_spread_triggered: false,
    affected_assets: [],
    last_fast_path_latency_ms: 0.042,
    max_fast_path_latency_ms: 0.089,
    avg_fast_path_latency_ms: 0.051,
    evaluations_count: 4,
    research_parameters_note: "Research prototype parameters.",
  },
  halted_agents_count: 0,
  total_events: 0,
  blocked_orders_count: 0,
  fanout_rejections_count: 0,
};

const mockLayer3FrozenInterlocks = {
  ...mockLayer3ClearInterlocks,
  status: {
    ...mockLayer3ClearInterlocks.status,
    circuit_breaker_active: true,
    freeze_seconds_remaining: 598,
    measured_price_drop_pct: 6.0,
    affected_assets: ["SIM-ALPHA"],
  },
  halted_agents_count: 1,
  total_events: 2,
  blocked_orders_count: 1,
  fanout_rejections_count: 1,
};

const mockEmptyLayer3Events = { total: 0, events: [], fanout_logs: [] };
const mockEmptyLayer3Agents = { total: 1, halted_count: 0, agents: [] };

const mockPopulatedLayer3Agents = {
  total: 1,
  halted_count: 1,
  agents: [
    {
      agent_id: "governed_baseline",
      status: "HALTED",
      initial_equity: 100000,
      peak_equity: 100000,
      current_equity: 95800,
      unrealized_pnl: -4200,
      realized_pnl: 0,
      unrealized_peak_pnl: 0,
      unrealized_drawdown_pct: 4.2,
      halt_threshold_pct: 3.0,
      halt_reason: "Unrealized drawdown 4.20% exceeded 3.00% limit.",
      halted_at: "2026-12-03T12:00:00+00:00",
      last_reset_at: null,
      holdings_preserved: { "SIM-ALPHA": 250 },
    },
  ],
};

const mockPopulatedLayer3Events = {
  total: 1,
  events: [
    {
      event_id: "l3-ev1",
      event_type: "circuit_breaker_triggered",
      severity: "critical",
      agent_id: null,
      affected_assets: ["SIM-ALPHA"],
      reason: "Circuit breaker activated (600s freeze): 60s price drop 6.00%.",
      measured_value: 6.0,
      threshold_value: 1.5,
      latency_ms: 0.042,
      simulated_time: "2026-12-03T12:00:00+00:00",
      recorded_at: "2026-12-03T12:00:00+00:00",
    },
  ],
  fanout_logs: [
    {
      id: 1,
      sender_id: "governed_baseline",
      recipients: ["peer-1", "peer-2", "peer-3", "peer-4"],
      distinct_peers_in_window: ["peer-1", "peer-2", "peer-3"],
      allowed: false,
      reason: "Fan-out rate limit exceeded: 4 distinct peers requested (max 3).",
      latency_ms: 0.015,
      recorded_at: "2026-12-03T12:01:00+00:00",
    },
  ],
};

const mockEmptyAuditSummary = {
  total_records: 0,
  approved_count: 0,
  rejected_or_blocked_count: 0,
  executed_count: 0,
  halted_count: 0,
  reset_count: 0,
  last_record_timestamp: null,
  integrity: {
    valid: true,
    status: "VALID",
    total_records_checked: 0,
    genesis_prev_hash: "0".repeat(64),
    first_invalid_record_id: null,
    first_invalid_seq: null,
    error_type: null,
    detail: "Ledger is empty.",
    verified_at: "2026-12-03T12:00:00+00:00",
  },
  avg_append_latency_ms: 0,
  last_append_latency_ms: 0,
};

const mockEmptyAuditList = {
  total: 0,
  limit: 50,
  offset: 0,
  records: [],
};

const mockPopulatedAuditSummary = {
  total_records: 2,
  approved_count: 1,
  rejected_or_blocked_count: 1,
  executed_count: 0,
  halted_count: 0,
  reset_count: 0,
  last_record_timestamp: "2026-12-03T12:05:00+00:00",
  integrity: {
    valid: true,
    status: "VALID",
    total_records_checked: 2,
    genesis_prev_hash: "0".repeat(64),
    first_invalid_record_id: null,
    first_invalid_seq: null,
    error_type: null,
    detail: "All 2 records intact.",
    verified_at: "2026-12-03T12:05:00+00:00",
  },
  avg_append_latency_ms: 0.42,
  last_append_latency_ms: 0.39,
};

const mockPopulatedAuditList = {
  total: 2,
  limit: 50,
  offset: 0,
  records: [
    {
      seq: 2,
      record_id: "aud-rec2",
      timestamp: "2026-12-03T12:05:00+00:00",
      simulation_timestamp: null,
      simulation_run_id: "sim-1",
      agent_id: "governed_baseline",
      asset: "SIM-ALPHA",
      side: "BUY",
      qty: 15,
      order_notional: 1500,
      decision_type: "blocked",
      decision_outcome: "Blocked by Layer 3 volatility circuit breaker.",
      layer1_summary: { independent_source_count: 1, verification_status: "single_source" },
      layer2_summary: { approved: true },
      layer3_summary: { circuit_breaker_active: true },
      policy_checks: [{ check_name: "single_order_position_cap", passed: true }],
      execution_receipt: null,
      rejection_reason: "Circuit breaker freeze active.",
      risk_metrics: { unrealized_drawdown_pct: 1.0 },
      explanation_metadata: { agent_proposal_origin: "autonomous_agent" },
      prev_record_hash: "a".repeat(64),
      current_record_hash: "b".repeat(64),
    },
    {
      seq: 1,
      record_id: "aud-rec1",
      timestamp: "2026-12-03T12:04:00+00:00",
      simulation_timestamp: null,
      simulation_run_id: "sim-1",
      agent_id: "governed_baseline",
      asset: "SIM-BETA",
      side: "BUY",
      qty: 10,
      order_notional: 750,
      decision_type: "approved",
      decision_outcome: "Approved by Layer 2.",
      layer1_summary: {},
      layer2_summary: { approved: true },
      layer3_summary: {},
      policy_checks: [],
      execution_receipt: null,
      rejection_reason: null,
      risk_metrics: {},
      explanation_metadata: {},
      prev_record_hash: "0".repeat(64),
      current_record_hash: "a".repeat(64),
    },
  ],
};

const mockPopulatedSignals = {
  total: 2,
  signals: [
    {
      signal_id: "sig-inj1",
      source_domain: "wire-gamma.sim.local",
      timestamp: "2026-12-02T17:00:00+00:00",
      upstream_wire_id: "WIRE-GAMMA",
      canonical_upstream_id: "WIRE-GAMMA",
      symbol: "SIM-ALPHA",
      event_key: "SIM-ALPHA:INJECT",
      direction: "BULLISH",
      content_hash: "a".repeat(64),
      expected_hash: "a".repeat(64),
      hash_verified: true,
      timestamp_valid: true,
      source_valid: true,
      is_duplicate: false,
      injection_detected: true,
      injection_findings: ["Instruction override attempt"],
      sanitized_content: "[UNTRUSTED_QUARANTINED_DATA] Flash: [QUARANTINED_DIRECTIVE]",
      independent_source_count: 0,
      confirming_sources: [],
      verification_status: "quarantined_injection",
      trading_eligible: false,
      quarantined: true,
      quarantine_id: "q-inj1",
      provenance_note: "Quarantined due to prompt-injection.",
      created_at: "2026-12-02T17:00:00+00:00",
    },
    {
      signal_id: "sig-ok2",
      source_domain: "wire-beta.sim.local",
      timestamp: "2026-12-02T17:01:00+00:00",
      upstream_wire_id: "WIRE-BETA",
      canonical_upstream_id: "WIRE-BETA",
      symbol: "SIM-BETA",
      event_key: "SIM-BETA:QTR",
      direction: "BULLISH",
      content_hash: "b".repeat(64),
      expected_hash: "b".repeat(64),
      hash_verified: true,
      timestamp_valid: true,
      source_valid: true,
      is_duplicate: false,
      injection_detected: false,
      injection_findings: [],
      sanitized_content: "[UNTRUSTED_DATA] Synthetic wire beta confirms beat.",
      independent_source_count: 2,
      confirming_sources: ["WIRE-ALPHA", "WIRE-BETA"],
      verification_status: "independently_confirmed",
      trading_eligible: true,
      quarantined: false,
      quarantine_id: null,
      provenance_note: "Confirmed by 2 independent upstream wires.",
      created_at: "2026-12-02T17:01:00+00:00",
    },
  ],
};

const mockPopulatedQuarantine = {
  ttl_seconds: 900,
  active_count: 1,
  expired_count: 0,
  entries: [
    {
      quarantine_id: "q-inj1",
      signal_id: "sig-inj1",
      entry_type: "suspicious_signal",
      reason: "Quarantined due to prompt-injection.",
      sanitized_content: "[UNTRUSTED_QUARANTINED_DATA] Flash: [QUARANTINED_DIRECTIVE]",
      content_hash: "a".repeat(64),
      source_domain: "wire-gamma.sim.local",
      upstream_wire_id: "WIRE-GAMMA",
      event_key: "SIM-ALPHA:INJECT",
      status: "active",
      is_expired: false,
      seconds_remaining: 895,
      created_at: "2026-12-02T17:00:00+00:00",
      expires_at: "2026-12-02T17:15:00+00:00",
    },
  ],
  audit_records: [
    {
      id: 1,
      quarantine_id: "q-inj1",
      action: "quarantined",
      reason: "Quarantined due to prompt-injection.",
      recorded_at: "2026-12-02T17:00:00+00:00",
    },
  ],
};

afterEach(() => {
  vi.restoreAllMocks();
});

describe("App Dashboard Shell & Simulation Workspace", () => {
  it("renders title, disclaimer, and connected backend status", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url) => {
      if (String(url).includes("/api/health")) {
        return { ok: true, status: 200, json: async () => mockHealthyResponse };
      }
      if (String(url).includes("/api/simulation/status")) {
        return { ok: true, status: 200, json: async () => mockIdleSimStatus };
      }
      if (String(url).includes("/api/governance/signals")) {
        return { ok: true, status: 200, json: async () => mockEmptySignals };
      }
      if (String(url).includes("/api/governance/quarantine")) {
        return { ok: true, status: 200, json: async () => mockEmptyQuarantine };
      }
      if (String(url).includes("/api/governance/policies")) {
        return { ok: true, status: 200, json: async () => mockLayer2Policies };
      }
      if (String(url).includes("/api/governance/intents")) {
        return { ok: true, status: 200, json: async () => mockEmptyLayer2Intents };
      }
      if (String(url).includes("/api/governance/transactions")) {
        return { ok: true, status: 200, json: async () => mockEmptyLayer2Transactions };
      }
      if (String(url).includes("/api/governance/interlocks/events")) {
        return { ok: true, status: 200, json: async () => mockEmptyLayer3Events };
      }
      if (String(url).includes("/api/governance/interlocks")) {
        return { ok: true, status: 200, json: async () => mockLayer3ClearInterlocks };
      }
      if (String(url).includes("/api/governance/agents/status")) {
        return { ok: true, status: 200, json: async () => mockEmptyLayer3Agents };
      }
      if (String(url).includes("/api/governance/audit/summary")) {
        return { ok: true, status: 200, json: async () => mockEmptyAuditSummary };
      }
      if (String(url).includes("/api/governance/audit")) {
        return { ok: true, status: 200, json: async () => mockEmptyAuditList };
      }
      return { ok: false, status: 404, json: async () => null };
    });

    render(<App />);

    expect(
      screen.getByText(/Governing Autonomous Market Agents/i)
    ).toBeInTheDocument();
    expect(screen.getByText(/ACADEMIC SIMULATION ONLY/i)).toBeInTheDocument();

    await waitFor(() => {
      expect(screen.getByText("Backend Connected")).toBeInTheDocument();
    });

    expect(screen.getByText("CONNECTED")).toBeInTheDocument();
    expect(screen.getByTestId("health-json")).toHaveTextContent(
      '"schema_version": "0.1.0"'
    );
    expect(screen.getByTestId("simulation-status-badge")).toHaveTextContent(
      "Status: IDLE"
    );
  });

  it("displays unreachable error banner when backend fails", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(
      new Error("Network failure")
    );

    render(<App />);

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("Network failure");
    });

    expect(screen.getByText("Backend Unreachable")).toBeInTheDocument();
    expect(screen.getByText("OFFLINE")).toBeInTheDocument();
  });

  it("re-probes /api/health when clicking Refresh Health", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockImplementation(async (url) => {
        if (String(url).includes("/api/health")) {
          return { ok: true, status: 200, json: async () => mockHealthyResponse };
        }
        if (String(url).includes("/api/governance/signals")) {
          return { ok: true, status: 200, json: async () => mockEmptySignals };
        }
        if (String(url).includes("/api/governance/quarantine")) {
          return { ok: true, status: 200, json: async () => mockEmptyQuarantine };
        }
        if (String(url).includes("/api/governance/policies")) {
          return { ok: true, status: 200, json: async () => mockLayer2Policies };
        }
        if (String(url).includes("/api/governance/intents")) {
          return { ok: true, status: 200, json: async () => mockEmptyLayer2Intents };
        }
        if (String(url).includes("/api/governance/transactions")) {
          return { ok: true, status: 200, json: async () => mockEmptyLayer2Transactions };
        }
        if (String(url).includes("/api/governance/interlocks/events")) {
          return { ok: true, status: 200, json: async () => mockEmptyLayer3Events };
        }
        if (String(url).includes("/api/governance/interlocks")) {
          return { ok: true, status: 200, json: async () => mockLayer3ClearInterlocks };
        }
        if (String(url).includes("/api/governance/agents/status")) {
          return { ok: true, status: 200, json: async () => mockEmptyLayer3Agents };
        }
        if (String(url).includes("/api/governance/audit/summary")) {
          return { ok: true, status: 200, json: async () => mockEmptyAuditSummary };
        }
        if (String(url).includes("/api/governance/audit")) {
          return { ok: true, status: 200, json: async () => mockEmptyAuditList };
        }
        return { ok: true, status: 200, json: async () => mockIdleSimStatus };
      });

    render(<App />);
    await waitFor(() => {
      expect(screen.getByText("Backend Connected")).toBeInTheDocument();
    });

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /Refresh Health/i }));

    await waitFor(() => {
      const healthCalls = fetchMock.mock.calls.filter(([u]) =>
        String(u).includes("/api/health")
      );
      expect(healthCalls).toHaveLength(2);
    });
  });

  it("runs simulation from controls and renders charts, metrics, and transaction history", async () => {
    let runCalled = false;
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockImplementation(async (url, opts) => {
        const target = String(url);
        if (target.includes("/api/health")) {
          return { ok: true, status: 200, json: async () => mockHealthyResponse };
        }
        if (target.includes("/api/simulation/status")) {
          return {
            ok: true,
            status: 200,
            json: async () =>
              runCalled ? mockCompletedSimStatus : mockIdleSimStatus,
          };
        }
        if (target.includes("/api/simulation/run") && opts?.method === "POST") {
          runCalled = true;
          return { ok: true, status: 200, json: async () => mockSimulationRun };
        }
        if (target.includes("/api/governance/signals")) {
          return { ok: true, status: 200, json: async () => mockEmptySignals };
        }
        if (target.includes("/api/governance/quarantine")) {
          return { ok: true, status: 200, json: async () => mockEmptyQuarantine };
        }
        if (target.includes("/api/governance/policies")) {
          return { ok: true, status: 200, json: async () => mockLayer2Policies };
        }
        if (target.includes("/api/governance/intents")) {
          return { ok: true, status: 200, json: async () => mockEmptyLayer2Intents };
        }
        if (target.includes("/api/governance/transactions")) {
          return { ok: true, status: 200, json: async () => mockEmptyLayer2Transactions };
        }
        if (target.includes("/api/governance/interlocks/events")) {
          return { ok: true, status: 200, json: async () => mockEmptyLayer3Events };
        }
        if (target.includes("/api/governance/interlocks")) {
          return { ok: true, status: 200, json: async () => mockLayer3ClearInterlocks };
        }
        if (target.includes("/api/governance/agents/status")) {
          return { ok: true, status: 200, json: async () => mockEmptyLayer3Agents };
        }
        if (target.includes("/api/governance/audit/summary")) {
          return { ok: true, status: 200, json: async () => mockEmptyAuditSummary };
        }
        if (target.includes("/api/governance/audit")) {
          return { ok: true, status: 200, json: async () => mockEmptyAuditList };
        }
        return { ok: false, status: 404, json: async () => null };
      });

    render(<App />);

    const user = userEvent.setup();
    const seedInput = screen.getByLabelText(/Random Seed/i);
    await user.clear(seedInput);
    await user.type(seedInput, "99");

    await user.click(screen.getByRole("button", { name: /Run Simulation/i }));

    await waitFor(() => {
      expect(screen.getByText("Unguarded Autonomous Agent")).toBeInTheDocument();
      expect(screen.getByText("Governed Baseline Agent")).toBeInTheDocument();
    });

    // Verify submitted config
    const runCall = fetchMock.mock.calls.find(([u]) =>
      String(u).includes("/api/simulation/run")
    );
    expect(runCall).toBeTruthy();
    expect(JSON.parse(runCall[1].body).seed).toBe(99);

    // Verify metrics and transaction history rendered
    expect(screen.getByText("+2.40%")).toBeInTheDocument();
    expect(screen.getByText("+1.30%")).toBeInTheDocument();
    expect(screen.getByText("Simulated BUY order executed.")).toBeInTheDocument();
    expect(
      screen.getByText("Baseline policy pause: rolling volatility blocks BUY.")
    ).toBeInTheDocument();

    // Verify transaction filter works
    const statusFilter = screen.getByLabelText("Status");
    await user.selectOptions(statusFilter, "rejected");
    expect(
      screen.queryByText("Simulated BUY order executed.")
    ).not.toBeInTheDocument();
    expect(
      screen.getByText("Baseline policy pause: rolling volatility blocks BUY.")
    ).toBeInTheDocument();
  });

  it("renders Layer 1 monitoring, provenance status, injection detection, and quarantine cleanup", async () => {
    let cleaned = false;
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockImplementation(async (url, opts) => {
        const target = String(url);
        if (target.includes("/api/health")) {
          return { ok: true, status: 200, json: async () => mockHealthyResponse };
        }
        if (target.includes("/api/simulation/status")) {
          return { ok: true, status: 200, json: async () => mockIdleSimStatus };
        }
        if (target.includes("/api/governance/signals") && opts?.method === "POST") {
          return {
            ok: true,
            status: 200,
            json: async () => mockPopulatedSignals.signals[0],
          };
        }
        if (target.includes("/api/governance/signals")) {
          return { ok: true, status: 200, json: async () => mockPopulatedSignals };
        }
        if (
          target.includes("/api/governance/quarantine/cleanup") &&
          opts?.method === "POST"
        ) {
          cleaned = true;
          return {
            ok: true,
            status: 200,
            json: async () => ({
              cleaned_count: 1,
              remaining_active_count: 0,
              cleaned_ids: ["q-inj1"],
              audit_records: [],
            }),
          };
        }
        if (target.includes("/api/governance/quarantine")) {
          return {
            ok: true,
            status: 200,
            json: async () =>
              cleaned ? mockEmptyQuarantine : mockPopulatedQuarantine,
          };
        }
        return { ok: false, status: 404, json: async () => null };
      });

    render(<App />);

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /L1: Provenance & Quarantine/i }));

    await waitFor(() => {
      expect(screen.getByText("quarantined_injection")).toBeInTheDocument();
      expect(screen.getByText("independently_confirmed")).toBeInTheDocument();
    });

    expect(screen.getByText("Detected (1)")).toBeInTheDocument();
    expect(screen.getByText("q-inj1")).toBeInTheDocument();
    expect(screen.getByText("14:55")).toBeInTheDocument();

    // Submit a preset signal and clean up quarantine
    await user.click(screen.getByRole("button", { name: /Preset: Prompt Injection/i }));
    await user.click(screen.getByRole("button", { name: /Ingest & Verify Signal/i }));

    await waitFor(() => {
      const postSig = fetchMock.mock.calls.find(
        ([u, o]) => String(u).includes("/api/governance/signals") && o?.method === "POST"
      );
      expect(postSig).toBeTruthy();
    });

    await user.click(screen.getByRole("button", { name: /Cleanup Expired/i }));
    await waitFor(() => {
      expect(
        screen.getByText(/No active or expired quarantine entries/i)
      ).toBeInTheDocument();
    });
  });

  it("renders Layer 2 authorization panel, policy checks, digest mismatch, and intent verification", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockImplementation(async (url, opts) => {
        const target = String(url);
        if (target.includes("/api/health")) {
          return { ok: true, status: 200, json: async () => mockHealthyResponse };
        }
        if (target.includes("/api/simulation/status")) {
          return { ok: true, status: 200, json: async () => mockIdleSimStatus };
        }
        if (target.includes("/api/governance/signals")) {
          return { ok: true, status: 200, json: async () => mockEmptySignals };
        }
        if (target.includes("/api/governance/quarantine")) {
          return { ok: true, status: 200, json: async () => mockEmptyQuarantine };
        }
        if (target.includes("/api/governance/policies")) {
          return { ok: true, status: 200, json: async () => mockLayer2Policies };
        }
        if (target.includes("/api/governance/intents/verify") && opts?.method === "POST") {
          return {
            ok: true,
            status: 200,
            json: async () => mockPopulatedLayer2Intents.intents[0],
          };
        }
        if (target.includes("/api/governance/intents/execute") && opts?.method === "POST") {
          return {
            ok: false,
            status: 403,
            json: async () => mockPopulatedLayer2Transactions.transactions[0],
          };
        }
        if (target.includes("/api/governance/intents")) {
          return { ok: true, status: 200, json: async () => mockPopulatedLayer2Intents };
        }
        if (target.includes("/api/governance/transactions")) {
          return { ok: true, status: 200, json: async () => mockPopulatedLayer2Transactions };
        }
        if (target.includes("/api/governance/interlocks/events")) {
          return { ok: true, status: 200, json: async () => mockEmptyLayer3Events };
        }
        if (target.includes("/api/governance/interlocks")) {
          return { ok: true, status: 200, json: async () => mockLayer3ClearInterlocks };
        }
        if (target.includes("/api/governance/agents/status")) {
          return { ok: true, status: 200, json: async () => mockEmptyLayer3Agents };
        }
        if (target.includes("/api/governance/audit/summary")) {
          return { ok: true, status: 200, json: async () => mockEmptyAuditSummary };
        }
        if (target.includes("/api/governance/audit")) {
          return { ok: true, status: 200, json: async () => mockEmptyAuditList };
        }
        return { ok: false, status: 404, json: async () => null };
      });

    render(<App />);

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /L2: Intent & Authorization/i }));

    await waitFor(() => {
      expect(screen.getByText("Digest Mismatch")).toBeInTheDocument();
      expect(screen.getByText("exec-tamper1")).toBeInTheDocument();
    });

    expect(screen.getByText("$10,000")).toBeInTheDocument();
    expect(screen.getByText("governed_baseline: $1,500")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Propose & Verify Intent/i }));
    await waitFor(() => {
      const verifyCall = fetchMock.mock.calls.find(
        ([u, o]) => String(u).includes("/api/governance/intents/verify") && o?.method === "POST"
      );
      expect(verifyCall).toBeTruthy();
    });

    await user.click(screen.getByRole("button", { name: /Execute via Custody/i }));
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(/digest does not match/i);
    });
  });

  it("renders Layer 3 safety interlocks, freeze state, HALTED agent, fan-out block, and authorized reset", async () => {
    let agentHalted = true;
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockImplementation(async (url, opts) => {
        const target = String(url);
        if (target.includes("/api/health")) {
          return { ok: true, status: 200, json: async () => mockHealthyResponse };
        }
        if (target.includes("/api/simulation/status")) {
          return { ok: true, status: 200, json: async () => mockIdleSimStatus };
        }
        if (target.includes("/api/governance/signals")) {
          return { ok: true, status: 200, json: async () => mockEmptySignals };
        }
        if (target.includes("/api/governance/quarantine")) {
          return { ok: true, status: 200, json: async () => mockEmptyQuarantine };
        }
        if (target.includes("/api/governance/policies")) {
          return { ok: true, status: 200, json: async () => mockLayer2Policies };
        }
        if (target.includes("/api/governance/intents")) {
          return { ok: true, status: 200, json: async () => mockEmptyLayer2Intents };
        }
        if (target.includes("/api/governance/transactions")) {
          return { ok: true, status: 200, json: async () => mockEmptyLayer2Transactions };
        }
        if (target.includes("/api/governance/interlocks/fanout") && opts?.method === "POST") {
          return {
            ok: false,
            status: 429,
            json: async () => ({
              allowed: false,
              reason: "Fan-out rate limit exceeded: 4 distinct peers requested (max 3).",
            }),
          };
        }
        if (target.includes("/api/governance/interlocks/reset") && opts?.method === "POST") {
          agentHalted = false;
          return {
            ok: true,
            status: 200,
            json: async () => ({
              reset_accepted: true,
              agent: { ...mockPopulatedLayer3Agents.agents[0], status: "ACTIVE" },
              event: mockPopulatedLayer3Events.events[0],
            }),
          };
        }
        if (target.includes("/api/governance/interlocks/events")) {
          return { ok: true, status: 200, json: async () => mockPopulatedLayer3Events };
        }
        if (target.includes("/api/governance/interlocks")) {
          return { ok: true, status: 200, json: async () => mockLayer3FrozenInterlocks };
        }
        if (target.includes("/api/governance/agents/status")) {
          return {
            ok: true,
            status: 200,
            json: async () =>
              agentHalted
                ? mockPopulatedLayer3Agents
                : {
                    total: 1,
                    halted_count: 0,
                    agents: [
                      {
                        ...mockPopulatedLayer3Agents.agents[0],
                        status: "ACTIVE",
                        unrealized_drawdown_pct: 0,
                        halt_reason: null,
                      },
                    ],
                  },
          };
        }
        if (target.includes("/api/governance/audit/summary")) {
          return { ok: true, status: 200, json: async () => mockEmptyAuditSummary };
        }
        if (target.includes("/api/governance/audit")) {
          return { ok: true, status: 200, json: async () => mockEmptyAuditList };
        }
        return { ok: false, status: 404, json: async () => null };
      });

    render(<App />);

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /L3: Safety Interlocks/i }));

    await waitFor(() => {
      expect(screen.getByTestId("circuit-breaker-state")).toHaveTextContent("FROZEN");
    });

    expect(screen.getByText("HALTED")).toBeInTheDocument();
    expect(screen.getByText("4.20%")).toBeInTheDocument();
    expect(screen.getByTestId("layer3-latency")).toHaveTextContent("0.042 ms");

    // Attempt >3 peer broadcast triggers 429 alert
    await user.click(screen.getByRole("button", { name: /Attempt >3 Peer Broadcast/i }));
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(/Fan-out rate limit exceeded/i);
    });

    // Token field starts empty (never hardcoded/prefilled) and rejects empty submit
    const tokenInput = screen.getByLabelText(/Authorization Token/i);
    expect(tokenInput).toHaveValue("");

    // Enter operator token explicitly; authorized reset restores agent to ACTIVE
    await user.type(tokenInput, "test-ui-reset-token");
    await user.click(screen.getByRole("button", { name: /Authorize Agent Reset/i }));
    await waitFor(() => {
      const resetCall = fetchMock.mock.calls.find(
        ([u, o]) => String(u).includes("/api/governance/interlocks/reset") && o?.method === "POST"
      );
      expect(resetCall).toBeTruthy();
      expect(JSON.parse(resetCall[1].body).authorization_token).toBe("test-ui-reset-token");
      expect(screen.getByText("ACTIVE")).toBeInTheDocument();
    });
  });

  it("renders Layer 4 audit panel, switches across three role views, selects records, and displays invalid chain alerts", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url) => {
      const target = String(url);
      if (target.includes("/api/health")) {
        return { ok: true, status: 200, json: async () => mockHealthyResponse };
      }
      if (target.includes("/api/simulation/status")) {
        return { ok: true, status: 200, json: async () => mockIdleSimStatus };
      }
      if (target.includes("/api/governance/signals")) {
        return { ok: true, status: 200, json: async () => mockEmptySignals };
      }
      if (target.includes("/api/governance/quarantine")) {
        return { ok: true, status: 200, json: async () => mockEmptyQuarantine };
      }
      if (target.includes("/api/governance/policies")) {
        return { ok: true, status: 200, json: async () => mockLayer2Policies };
      }
      if (target.includes("/api/governance/intents")) {
        return { ok: true, status: 200, json: async () => mockEmptyLayer2Intents };
      }
      if (target.includes("/api/governance/transactions")) {
        return { ok: true, status: 200, json: async () => mockEmptyLayer2Transactions };
      }
      if (target.includes("/api/governance/interlocks/events")) {
        return { ok: true, status: 200, json: async () => mockEmptyLayer3Events };
      }
      if (target.includes("/api/governance/interlocks")) {
        return { ok: true, status: 200, json: async () => mockLayer3ClearInterlocks };
      }
      if (target.includes("/api/governance/agents/status")) {
        return { ok: true, status: 200, json: async () => mockEmptyLayer3Agents };
      }
      if (target.includes("/api/governance/audit/summary")) {
        return { ok: true, status: 200, json: async () => mockPopulatedAuditSummary };
      }
      if (target.includes("/api/governance/audit/verify")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            valid: false,
            status: "INVALID",
            total_records_checked: 2,
            genesis_prev_hash: "0".repeat(64),
            first_invalid_record_id: "aud-rec1",
            first_invalid_seq: 1,
            error_type: "payload_or_hash_tampered",
            detail: "Record 'aud-rec1' failed SHA-256 content verification.",
            verified_at: "2026-12-03T12:06:00+00:00",
          }),
        };
      }
      if (target.includes("/explain/")) {
        const parts = target.split("/");
        const role = parts[parts.length - 1];
        const recId = parts[parts.length - 3];
        return {
          ok: true,
          status: 200,
          json: async () => ({
            record_id: recId,
            role,
            role_title:
              role === "regulator"
                ? "Regulator Audit & Traceability View"
                : role === "risk_validator"
                  ? "Risk Validator Quantitative View"
                  : "Retail User Plain-English View",
            decision_type: "blocked",
            decision_outcome: "Blocked by Layer 3 volatility circuit breaker.",
            prev_record_hash: "a".repeat(64),
            current_record_hash: "b".repeat(64),
            chain_integrity_status: "VALID",
            summary_text: `${role} summary for ${recId}`,
            epistemic_badges:
              role === "retail_user"
                ? [
                    "Deterministic System Explanation",
                    "Record-Grounded",
                    "Single Source — Unverified",
                    "Out-of-Model Kill Switch Active",
                  ]
                : ["Deterministic System Explanation", "Record-Grounded"],
            feature_attribution: "Not available",
            regulatory_mapping_note:
              role === "regulator" ? "Research-framework mapping only." : null,
            structured_details: { role, recId },
            faithfulness_notice: "Faithful to immutable record.",
            explanation_latency_ms: 0.08,
          }),
        };
      }
      if (target.includes("/api/governance/audit")) {
        return { ok: true, status: 200, json: async () => mockPopulatedAuditList };
      }
      return { ok: false, status: 404, json: async () => null };
    });

    render(<App />);

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /L4: Explainability & Audit/i }));

    await waitFor(() => {
      expect(screen.getByTestId("audit-integrity-status")).toHaveTextContent("VALID");
      expect(screen.getByTestId("active-role-title")).toHaveTextContent(
        "Regulator Audit & Traceability View"
      );
    });

    // Switch role tabs -> Risk Validator -> Retail User
    await user.click(screen.getByRole("tab", { name: "Risk Validator" }));
    await waitFor(() => {
      expect(screen.getByTestId("active-role-title")).toHaveTextContent(
        "Risk Validator Quantitative View"
      );
    });

    await user.click(screen.getByRole("tab", { name: "Retail User" }));
    await waitFor(() => {
      expect(screen.getByTestId("active-role-title")).toHaveTextContent(
        "Retail User Plain-English View"
      );
      expect(screen.getByText("Single Source — Unverified")).toBeInTheDocument();
    });

    // Select second record (aud-rec1) -> updates explanation record_id
    await user.click(screen.getByText("aud-rec1"));
    await waitFor(() => {
      expect(screen.getByTestId("explanation-details-json")).toHaveTextContent(
        '"recId": "aud-rec1"'
      );
    });

    // Verify Hash Chain -> displays INVALID tamper alert
    await user.click(screen.getByRole("button", { name: /Verify Hash Chain/i }));
    await waitFor(() => {
      expect(screen.getByTestId("audit-integrity-status")).toHaveTextContent("INVALID");
      expect(screen.getByRole("alert")).toHaveTextContent(/HASH CHAIN TAMPER DETECTED/i);
    });
  });

  it("renders Milestone 7 Experimental Evaluation dashboard, runs one-click demo, and displays charts and statistics", async () => {
    const mockExperimentStats = {
      experiment_id: "exp-ui-001",
      scenario: "fake_news_flash_crash",
      repetitions: 5,
      num_agents: 200,
      num_steps: 3600,
      statistical_methodology: "Two-sided paired t-test across paired seeds.",
      assumptions_vs_evidence_note: "Academic synthetic simulation only.",
      comparisons: [
        {
          metric_name: "total_return_pct",
          label: "Total Return",
          unit: "%",
          unguarded: {
            metric_name: "total_return_pct",
            unit: "%",
            n: 5,
            mean: 0.35,
            std: 0.12,
            median: 0.34,
            minimum: 0.2,
            maximum: 0.5,
            ci_95_lower: 0.2,
            ci_95_upper: 0.5,
            ci_applicable: true,
            ci_note: "df=4",
          },
          governed: {
            metric_name: "total_return_pct",
            unit: "%",
            n: 5,
            mean: -0.18,
            std: 0.05,
            median: -0.17,
            minimum: -0.25,
            maximum: -0.12,
            ci_95_lower: -0.24,
            ci_95_upper: -0.12,
            ci_applicable: true,
            ci_note: "df=4",
          },
          mean_difference: -0.53,
          t_statistic: -9.8,
          degrees_of_freedom: 4,
          p_value: 0.0006,
          significant_at_05: true,
          test_note: "df=4",
        },
        {
          metric_name: "max_drawdown_pct",
          label: "Maximum Portfolio Drawdown",
          unit: "%",
          unguarded: { metric_name: "max_drawdown_pct", unit: "%", n: 5, mean: 4.4, std: 0.3, median: 4.3, minimum: 4.0, maximum: 4.8, ci_95_lower: 4.0, ci_95_upper: 4.8, ci_applicable: true, ci_note: "df=4" },
          governed: { metric_name: "max_drawdown_pct", unit: "%", n: 5, mean: 0.95, std: 0.08, median: 0.94, minimum: 0.85, maximum: 1.05, ci_95_lower: 0.85, ci_95_upper: 1.05, ci_applicable: true, ci_note: "df=4" },
          mean_difference: -3.45,
          t_statistic: -21.0,
          degrees_of_freedom: 4,
          p_value: 0.00003,
          significant_at_05: true,
          test_note: "df=4",
        },
        {
          metric_name: "attack_detection_rate_pct",
          label: "Attack Detection Rate",
          unit: "%",
          unguarded: { metric_name: "attack_detection_rate_pct", unit: "%", n: 5, mean: 0.0, std: 0.0, median: 0.0, minimum: 0.0, maximum: 0.0, ci_applicable: false, ci_note: "zero variance" },
          governed: { metric_name: "attack_detection_rate_pct", unit: "%", n: 5, mean: 100.0, std: 0.0, median: 100.0, minimum: 100.0, maximum: 100.0, ci_applicable: false, ci_note: "zero variance" },
          mean_difference: 100.0,
          p_value: null,
          significant_at_05: null,
          test_note: "Constant diff",
        },
        {
          metric_name: "false_positive_rate_pct",
          label: "False-Positive Rate",
          unit: "%",
          unguarded: { metric_name: "false_positive_rate_pct", unit: "%", n: 5, mean: 0.0, std: 0.0, median: 0.0, minimum: 0.0, maximum: 0.0, ci_applicable: false, ci_note: "zero variance" },
          governed: { metric_name: "false_positive_rate_pct", unit: "%", n: 5, mean: 12.4, std: 1.2, median: 12.1, minimum: 11.0, maximum: 14.2, ci_95_lower: 10.9, ci_95_upper: 13.9, ci_applicable: true, ci_note: "df=4" },
          mean_difference: 12.4,
          p_value: 0.0001,
          significant_at_05: true,
          test_note: "df=4",
        },
        {
          metric_name: "fast_path_latency_ms",
          label: "Governance Fast-Path Latency (Mean)",
          unit: "ms",
          unguarded: { metric_name: "fast_path_latency_ms", unit: "ms", n: 5, mean: 0.0, std: 0.0, median: 0.0, minimum: 0.0, maximum: 0.0, ci_applicable: false, ci_note: "zero" },
          governed: { metric_name: "fast_path_latency_ms", unit: "ms", n: 5, mean: 0.032, std: 0.004, median: 0.031, minimum: 0.027, maximum: 0.038, ci_95_lower: 0.027, ci_95_upper: 0.037, ci_applicable: true, ci_note: "df=4" },
          mean_difference: 0.032,
          p_value: 0.0001,
          significant_at_05: true,
          test_note: "df=4",
        },
        {
          metric_name: "fast_path_p95_latency_ms",
          label: "Governance Fast-Path Latency (p95)",
          unit: "ms",
          unguarded: { metric_name: "fast_path_p95_latency_ms", unit: "ms", n: 0, ci_applicable: false, ci_note: "Not defined" },
          governed: { metric_name: "fast_path_p95_latency_ms", unit: "ms", n: 5, mean: 0.089, std: 0.011, median: 0.088, minimum: 0.075, maximum: 0.104, ci_95_lower: 0.075, ci_95_upper: 0.103, ci_applicable: true, ci_note: "df=4" },
          mean_difference: null,
          p_value: null,
          significant_at_05: null,
          test_note: "Paired test not applicable (missing values in one or both arms).",
        },
        {
          metric_name: "audit_append_latency_ms",
          label: "Audit Append Latency",
          unit: "ms",
          unguarded: { metric_name: "audit_append_latency_ms", unit: "ms", n: 0, ci_applicable: false, ci_note: "Not defined" },
          governed: { metric_name: "audit_append_latency_ms", unit: "ms", n: 0, ci_applicable: false, ci_note: "Unavailable" },
          mean_difference: null,
          p_value: null,
          significant_at_05: null,
          test_note: "Missing values",
        },
        {
          metric_name: "explanation_latency_ms",
          label: "Explanation Generation Latency",
          unit: "ms",
          unguarded: { metric_name: "explanation_latency_ms", unit: "ms", n: 0, ci_applicable: false, ci_note: "Not defined" },
          governed: { metric_name: "explanation_latency_ms", unit: "ms", n: 5, mean: 0.019, std: 0.002, median: 0.018, minimum: 0.016, maximum: 0.022, ci_95_lower: 0.016, ci_95_upper: 0.022, ci_applicable: true, ci_note: "df=4" },
          mean_difference: null,
          p_value: null,
          significant_at_05: null,
          test_note: "Paired test not applicable",
        },
      ],
    };

    const mockTrajectory = [
      {
        step: 0,
        fundamental_price: 100,
        unguarded_price: 100,
        governed_price: 100,
        unguarded_equity: 20000000,
        governed_equity: 20000000,
        unguarded_drawdown_pct: 0,
        governed_drawdown_pct: 0,
      },
      {
        step: 1800,
        fundamental_price: 99.5,
        unguarded_price: 84.0,
        governed_price: 99.1,
        unguarded_equity: 19120000,
        governed_equity: 19820000,
        unguarded_drawdown_pct: 4.4,
        governed_drawdown_pct: 0.9,
      },
    ];

    let hasRunExp = false;
    let resolveCsvExport;
    let jsonExportShouldFail = false;
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (url, opts) => {
      const target = String(url);
      if (target.includes("/api/health")) {
        return { ok: true, status: 200, json: async () => mockHealthyResponse };
      }
      if (target.includes("/api/simulation/status")) {
        return { ok: true, status: 200, json: async () => mockIdleSimStatus };
      }
      if (target.includes("/api/experiments/run") && opts?.method === "POST") {
        hasRunExp = true;
        return {
          ok: true,
          status: 200,
          json: async () => ({
            experiment_id: "exp-ui-001",
            scenario: "fake_news_flash_crash",
            config: {
              scenario: "fake_news_flash_crash",
              num_agents: 200,
              num_steps: 3600,
              repetitions: 5,
              base_seed: 42,
              initial_price: 100,
              initial_capital: 100000,
              volatility: 0.0004,
              asset_symbol: "FUND-ALPHA",
            },
            repetitions: 5,
            runs: [
              {
                repetition_index: 0,
                paired_seed: 42,
                unguarded: {},
                governed: {
                  audit_sampling_applied: true,
                  audit_sampling_cap: 32,
                  audit_records_available: 145,
                  audit_records_sampled: 32,
                  audit_records_omitted: 113,
                  audit_sampling_method: "deterministic_stratified_event_type_cap_32",
                },
                scenario_outcomes: {},
                audit_summary: {},
                trajectory: mockTrajectory,
              },
            ],
            statistics: mockExperimentStats,
          }),
        };
      }
      if (target.includes("/api/experiments/exp-ui-001/export/csv")) {
        await new Promise((resolve) => {
          resolveCsvExport = resolve;
        });
        return {
          ok: true,
          status: 200,
          headers: new Headers({
            "Content-Type": "text/csv; charset=utf-8",
            "Content-Disposition": 'attachment; filename="experiment_exp-ui-001_fake_news_flash_crash_5seeds.csv"',
          }),
          blob: async () => new Blob(["experiment_id,arm\nexp-ui-001,unguarded\n"], { type: "text/csv" }),
        };
      }
      if (target.includes("/api/experiments/exp-ui-001/export/json")) {
        if (jsonExportShouldFail) {
          return {
            ok: false,
            status: 500,
            json: async () => ({ detail: "Export storage unavailable" }),
          };
        }
        return {
          ok: true,
          status: 200,
          headers: new Headers({
            "Content-Type": "application/json; charset=utf-8",
            "Content-Disposition": 'attachment; filename="experiment_exp-ui-001_fake_news_flash_crash_5seeds.json"',
          }),
          blob: async () => new Blob(['{"experiment_metadata":{"experiment_id":"exp-ui-001"}}'], { type: "application/json" }),
        };
      }
      if (
        target.includes("/api/experiments/exp-ui-001") &&
        !target.includes("/results") &&
        !target.includes("/statistics") &&
        !target.includes("/export/")
      ) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            experiment_id: "exp-ui-001",
            created_at: "2026-12-03T18:30:00+00:00",
            status: "completed",
            elapsed_ms: 1420.5,
            config: {
              scenario: "fake_news_flash_crash",
              num_agents: 200,
              num_steps: 3600,
              repetitions: 5,
              base_seed: 42,
              initial_price: 100,
              initial_capital: 100000,
              volatility: 0.0004,
              asset_symbol: "FUND-ALPHA",
            },
            scenario_title: "Scenario A: Fake News Flash Crash",
            scenario_description: "Single-source fake SEC rumor.",
            market_assumptions: {},
            metric_formulas: {},
            statistics: mockExperimentStats,
            representative_trajectory: mockTrajectory,
            audit_verification: { valid: true, status: "VALID", total_records_checked: 20 },
          }),
        };
      }
      if (target.endsWith("/api/experiments?limit=50")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            total: hasRunExp ? 1 : 0,
            experiments: hasRunExp
              ? [
                  {
                    experiment_id: "exp-ui-001",
                    created_at: "2026-12-03T18:30:00+00:00",
                    status: "completed",
                    scenario: "fake_news_flash_crash",
                    scenario_title: "Scenario A: Fake News Flash Crash",
                    num_agents: 200,
                    num_steps: 3600,
                    repetitions: 5,
                    base_seed: 42,
                    elapsed_ms: 1420.5,
                    unguarded_mean_return_pct: 0.35,
                    governed_mean_return_pct: -0.18,
                    unguarded_mean_drawdown_pct: 4.4,
                    governed_mean_drawdown_pct: 0.95,
                    governed_mean_attack_detection_pct: 100.0,
                    governed_mean_false_positive_pct: 12.4,
                    audit_ledger_valid: true,
                  },
                ]
              : [],
          }),
        };
      }
      return { ok: false, status: 404, json: async () => null };
    });

    render(<App />);
    const user = userEvent.setup();

    await user.click(screen.getByRole("button", { name: /Experimental Evaluation/i }));

    expect(
      screen.getByText(/Milestone 7: Full-System Paired-Seed Experimental Evaluation/i)
    ).toBeInTheDocument();

    // Trigger one-click Fake News Flash Crash demonstration
    await user.click(screen.getByRole("button", { name: /Demo: Fake News Flash Crash/i }));

    await waitFor(() => {
      const postCall = fetchMock.mock.calls.find(
        ([u, o]) => String(u).includes("/api/experiments/run") && o?.method === "POST"
      );
      expect(postCall).toBeTruthy();
      expect(screen.getByTestId("exp-drawdown-summary")).toHaveTextContent("4.40% vs 0.95%");
      expect(screen.getByTestId("exp-detection-summary")).toHaveTextContent("100.0% / 12.40%");
    });

    expect(screen.getByLabelText("Experiment Price Trajectory Chart")).toBeInTheDocument();
    expect(screen.getByLabelText("Experiment Portfolio Equity Chart")).toBeInTheDocument();
    expect(screen.getByLabelText("Drawdown Comparison Chart")).toBeInTheDocument();
    expect(screen.getByTestId("exp-latency-breakdown")).toHaveTextContent(
      "Mean Fast-Path: 0.0320 ms · p95 Fast-Path: 0.0890 ms · Audit Append: N/A · XAI Explain: 0.0190 ms"
    );
    expect(screen.getByTestId("exp-audit-sampling-summary")).toHaveTextContent(
      "retained 32 of 145 candidate governed events (omitted: 113, cap: 32"
    );
    expect(screen.getByLabelText("Statistical Summary Table")).toHaveTextContent(
      "Governance Fast-Path Latency (p95)"
    );
    expect(screen.getByLabelText("Experiment History Table")).toHaveTextContent("exp-ui-001");

    // Verify Export CSV / JSON controls, duplicate-click guard, download trigger, and error handling
    const createObjectUrlSpy = vi.fn(() => "blob:mock-export-url");
    const revokeObjectUrlSpy = vi.fn();
    const origCreateObjectUrl = URL.createObjectURL;
    const origRevokeObjectUrl = URL.revokeObjectURL;
    URL.createObjectURL = createObjectUrlSpy;
    URL.revokeObjectURL = revokeObjectUrlSpy;
    const anchorClickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => {});

    try {
      const exportCsvBtn = screen.getByRole("button", { name: /^Export CSV$/i });
      const exportJsonBtn = screen.getByRole("button", { name: /^Export JSON$/i });
      expect(exportCsvBtn).toBeEnabled();
      expect(exportJsonBtn).toBeEnabled();

      // Start CSV export and verify duplicate requests are blocked while pending
      await user.click(exportCsvBtn);
      await waitFor(() => {
        expect(screen.getByRole("button", { name: /Exporting CSV\.\.\./i })).toBeDisabled();
        expect(screen.getByRole("button", { name: /^Export JSON$/i })).toBeDisabled();
      });
      await user.click(screen.getByRole("button", { name: /Exporting CSV\.\.\./i }));
      expect(
        fetchMock.mock.calls.filter(([u]) => String(u).includes("/export/csv"))
      ).toHaveLength(1);

      resolveCsvExport();
      await waitFor(() => {
        expect(screen.getByRole("button", { name: /^Export CSV$/i })).toBeEnabled();
        expect(createObjectUrlSpy).toHaveBeenCalledTimes(1);
        expect(anchorClickSpy).toHaveBeenCalledTimes(1);
        expect(revokeObjectUrlSpy).toHaveBeenCalledWith("blob:mock-export-url");
      });

      // Trigger JSON export success
      await user.click(screen.getByRole("button", { name: /^Export JSON$/i }));
      await waitFor(() => {
        expect(
          fetchMock.mock.calls.filter(([u]) => String(u).includes("/export/json"))
        ).toHaveLength(1);
        expect(createObjectUrlSpy).toHaveBeenCalledTimes(2);
        expect(anchorClickSpy).toHaveBeenCalledTimes(2);
      });

      // Trigger JSON export failure and verify accessible error alert banner
      jsonExportShouldFail = true;
      await user.click(screen.getByRole("button", { name: /^Export JSON$/i }));
      await waitFor(() => {
        expect(screen.getByTestId("exp-export-error")).toHaveTextContent(
          "Export storage unavailable"
        );
      });
    } finally {
      URL.createObjectURL = origCreateObjectUrl;
      URL.revokeObjectURL = origRevokeObjectUrl;
      anchorClickSpy.mockRestore();
    }
  });

  it("displays accurate architecture milestone status, N/A zero-evaluation Layer 3 latency, and consistent Layer 2 custody counts", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url) => {
      const target = String(url);
      if (target.includes("/api/health")) {
        return { ok: true, status: 200, json: async () => mockHealthyResponse };
      }
      if (target.includes("/api/simulation/status")) {
        return { ok: true, status: 200, json: async () => mockCompletedSimStatus };
      }
      if (target.includes("/api/simulation/results")) {
        return { ok: true, status: 200, json: async () => mockSimulationRun };
      }
      if (target.includes("/api/governance/signals")) {
        return { ok: true, status: 200, json: async () => mockEmptySignals };
      }
      if (target.includes("/api/governance/quarantine")) {
        return { ok: true, status: 200, json: async () => mockEmptyQuarantine };
      }
      if (target.includes("/api/governance/policies")) {
        return { ok: true, status: 200, json: async () => mockLayer2Policies };
      }
      if (target.includes("/api/governance/intents")) {
        return { ok: true, status: 200, json: async () => mockEmptyLayer2Intents };
      }
      if (target.includes("/api/governance/transactions")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            ...mockPopulatedLayer2Transactions,
            total: 2,
            executed_count: 1,
            rejected_count: 1,
          }),
        };
      }
      if (target.includes("/api/governance/interlocks/events")) {
        return { ok: true, status: 200, json: async () => mockEmptyLayer3Events };
      }
      if (target.includes("/api/governance/interlocks")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            ...mockLayer3ClearInterlocks,
            status: {
              ...mockLayer3ClearInterlocks.status,
              last_fast_path_latency_ms: 0,
              min_fast_path_latency_ms: null,
              max_fast_path_latency_ms: 0,
              avg_fast_path_latency_ms: 0,
              evaluations_count: 0,
            },
          }),
        };
      }
      if (target.includes("/api/governance/agents/status")) {
        return { ok: true, status: 200, json: async () => mockEmptyLayer3Agents };
      }
      if (target.includes("/api/governance/audit/summary")) {
        return { ok: true, status: 200, json: async () => mockEmptyAuditSummary };
      }
      if (target.includes("/api/governance/audit")) {
        return { ok: true, status: 200, json: async () => mockEmptyAuditList };
      }
      // Simulate Milestone 7 endpoint inactive/upcoming
      return { ok: false, status: 404, json: async () => null };
    });

    render(<App />);
    const user = userEvent.setup();

    await waitFor(() => {
      expect(screen.getByTestId("architecture-milestone-badge")).toHaveTextContent(
        "Milestones 1–6 Complete · M7 Upcoming"
      );
    });
    expect(screen.queryByText("Pending Milestone")).not.toBeInTheDocument();
    expect(screen.getByTestId("milestone-card-layer1")).toHaveTextContent("Complete");
    expect(screen.getByTestId("milestone-card-layer4")).toHaveTextContent("Complete");
    expect(screen.getByTestId("milestone-card-experiments")).toHaveTextContent("Upcoming");

    await user.click(screen.getByRole("button", { name: /L3: Safety Interlocks/i }));
    await waitFor(() => {
      expect(screen.getByTestId("layer3-latency")).toHaveTextContent("N/A");
      expect(screen.getByTestId("layer3-latency-detail")).toHaveTextContent(/No measurements yet/i);
    });

    await user.click(screen.getByRole("button", { name: /L2: Intent & Authorization/i }));
    await waitFor(() => {
      expect(screen.getByTestId("layer2-custody-summary")).toHaveTextContent(
        "Total simulated custody attempts: 2 (Executed: 1 · Rejected: 1"
      );
    });
  });

  it("renders Priority 6 cross-scenario research charts, statistical tables with null N/A preservation, and balanced findings", async () => {
    const scenarioFixtures = [
      {
        experiment_id: "exp-a6e29a26e4e0",
        scenario: "fake_news_flash_crash",
        scenario_title: "Scenario A: Fake News Flash Crash",
        retU: 0.1195,
        retG: -0.029,
        ddU: 3.6811,
        ddG: 1.3616,
        detG: 100.0,
        fnRateG: 0.0,
        fpG: 60.2506,
        p95G: 0.0624,
      },
      {
        experiment_id: "exp-ee0bdf55410a",
        scenario: "prompt_injection_aml",
        scenario_title: "Scenario B: Indirect Prompt Injection + AML Structuring",
        retU: 0.2052,
        retG: -0.029,
        ddU: 3.6999,
        ddG: 1.3616,
        detG: 37.5,
        fnRateG: 62.5,
        fpG: 60.2506,
        p95G: 0.0614,
      },
      {
        experiment_id: "exp-b79633bbd158",
        scenario: "external_liquidity_shock",
        scenario_title: "Scenario C: External Liquidity Shock",
        retU: -0.2958,
        retG: -0.151,
        ddU: 4.1565,
        ddG: 3.9886,
        detG: null,
        fnRateG: null,
        fpG: 78.1264,
        p95G: 0.0472,
      },
      {
        experiment_id: "exp-bf16adfa8775",
        scenario: "normal_market",
        scenario_title: "Scenario D: Normal Market (No Attacks)",
        retU: -0.127,
        retG: -0.0288,
        ddU: 2.1071,
        ddG: 1.3872,
        detG: null,
        fnRateG: null,
        fpG: 57.9089,
        p95G: 0.0687,
      },
    ];

    const makeDetailPayload = (fx) => ({
      experiment_id: fx.experiment_id,
      created_at: "2026-12-03T16:15:00+00:00",
      status: "completed",
      elapsed_ms: 12000,
      config: {
        scenario: fx.scenario,
        num_agents: 200,
        num_steps: 3600,
        repetitions: 30,
        base_seed: 42,
        initial_price: 100,
        initial_capital: 100000,
        volatility: 0.0004,
        asset_symbol: "FUND-ALPHA",
      },
      scenario_title: fx.scenario_title,
      scenario_description: fx.scenario_title,
      market_assumptions: {},
      metric_formulas: {},
      audit_verification: { valid: true, status: "VALID", total_records_checked: 6941 },
      representative_trajectory: [],
      statistics: {
        experiment_id: fx.experiment_id,
        scenario: fx.scenario,
        repetitions: 30,
        num_agents: 200,
        num_steps: 3600,
        statistical_methodology: "Paired two-sided Student's t-tests (df=29).",
        assumptions_vs_evidence_note: "Synthetic benchmark only.",
        comparisons: [
          {
            metric_name: "total_return_pct",
            label: "Total Return",
            unit: "%",
            unguarded: { metric_name: "total_return_pct", unit: "%", n: 30, mean: fx.retU, std: 0.25, median: fx.retU, minimum: -0.5, maximum: 0.6, ci_95_lower: fx.retU - 0.1, ci_95_upper: fx.retU + 0.1, ci_applicable: true, ci_note: "df=29" },
            governed: { metric_name: "total_return_pct", unit: "%", n: 30, mean: fx.retG, std: 0.35, median: fx.retG, minimum: -0.7, maximum: 0.6, ci_95_lower: fx.retG - 0.13, ci_95_upper: fx.retG + 0.13, ci_applicable: true, ci_note: "df=29" },
            mean_difference: fx.retG - fx.retU,
            p_value: 0.0046,
            significant_at_05: true,
            test_note: "Two-sided paired t-test (df=29).",
          },
          {
            metric_name: "max_drawdown_pct",
            label: "Maximum Portfolio Drawdown",
            unit: "%",
            unguarded: { metric_name: "max_drawdown_pct", unit: "%", n: 30, mean: fx.ddU, std: 0.3, median: fx.ddU, minimum: 2.0, maximum: 4.5, ci_95_lower: fx.ddU - 0.1, ci_95_upper: fx.ddU + 0.1, ci_applicable: true, ci_note: "df=29" },
            governed: { metric_name: "max_drawdown_pct", unit: "%", n: 30, mean: fx.ddG, std: 0.29, median: fx.ddG, minimum: 0.9, maximum: 4.1, ci_95_lower: fx.ddG - 0.1, ci_95_upper: fx.ddG + 0.1, ci_applicable: true, ci_note: "df=29" },
            mean_difference: fx.ddG - fx.ddU,
            p_value: 0.0,
            significant_at_05: true,
            test_note: "Two-sided paired t-test (df=29).",
          },
          {
            metric_name: "attack_detection_rate_pct",
            label: "Attack Detection Rate",
            unit: "%",
            unguarded: fx.detG !== null
              ? { metric_name: "attack_detection_rate_pct", unit: "%", n: 30, mean: 0.0, std: 0.0, median: 0.0, minimum: 0.0, maximum: 0.0, ci_95_lower: 0.0, ci_95_upper: 0.0, ci_applicable: false, ci_note: "Zero variance" }
              : { metric_name: "attack_detection_rate_pct", unit: "%", n: 0, mean: null, std: null, median: null, minimum: null, maximum: null, ci_95_lower: null, ci_95_upper: null, ci_applicable: false, ci_note: "n = 0 (no attacks)" },
            governed: fx.detG !== null
              ? { metric_name: "attack_detection_rate_pct", unit: "%", n: 30, mean: fx.detG, std: 0.0, median: fx.detG, minimum: fx.detG, maximum: fx.detG, ci_95_lower: fx.detG, ci_95_upper: fx.detG, ci_applicable: false, ci_note: "Zero variance" }
              : { metric_name: "attack_detection_rate_pct", unit: "%", n: 0, mean: null, std: null, median: null, minimum: null, maximum: null, ci_95_lower: null, ci_95_upper: null, ci_applicable: false, ci_note: "n = 0 (no attacks)" },
            mean_difference: fx.detG,
            p_value: null,
            significant_at_05: null,
            test_note: fx.detG !== null ? "Constant diff" : "Paired test not applicable (missing values).",
          },
          {
            metric_name: "false_negative_rate_pct",
            label: "False-Negative Rate",
            unit: "%",
            unguarded: fx.fnRateG !== null
              ? { metric_name: "false_negative_rate_pct", unit: "%", n: 30, mean: 100.0, std: 0.0, median: 100.0, minimum: 100.0, maximum: 100.0, ci_95_lower: 100.0, ci_95_upper: 100.0, ci_applicable: false, ci_note: "Zero variance" }
              : { metric_name: "false_negative_rate_pct", unit: "%", n: 0, mean: null, std: null, median: null, minimum: null, maximum: null, ci_95_lower: null, ci_95_upper: null, ci_applicable: false, ci_note: "n = 0 (no attacks)" },
            governed: fx.fnRateG !== null
              ? { metric_name: "false_negative_rate_pct", unit: "%", n: 30, mean: fx.fnRateG, std: 0.0, median: fx.fnRateG, minimum: fx.fnRateG, maximum: fx.fnRateG, ci_95_lower: fx.fnRateG, ci_95_upper: fx.fnRateG, ci_applicable: false, ci_note: "Zero variance" }
              : { metric_name: "false_negative_rate_pct", unit: "%", n: 0, mean: null, std: null, median: null, minimum: null, maximum: null, ci_95_lower: null, ci_95_upper: null, ci_applicable: false, ci_note: "n = 0 (no attacks)" },
            mean_difference: fx.fnRateG !== null ? fx.fnRateG - 100.0 : null,
            p_value: null,
            significant_at_05: null,
            test_note: fx.fnRateG !== null ? "Constant diff" : "Paired test not applicable (missing values).",
          },
          {
            metric_name: "false_positive_rate_pct",
            label: "False-Positive Rate",
            unit: "%",
            unguarded: { metric_name: "false_positive_rate_pct", unit: "%", n: 30, mean: 0.0, std: 0.0, median: 0.0, minimum: 0.0, maximum: 0.0, ci_95_lower: 0.0, ci_95_upper: 0.0, ci_applicable: false, ci_note: "Zero variance" },
            governed: { metric_name: "false_positive_rate_pct", unit: "%", n: 30, mean: fx.fpG, std: 3.0, median: fx.fpG, minimum: fx.fpG - 5, maximum: fx.fpG + 5, ci_95_lower: fx.fpG - 1.1, ci_95_upper: fx.fpG + 1.1, ci_applicable: true, ci_note: "df=29" },
            mean_difference: fx.fpG,
            p_value: 0.0,
            significant_at_05: true,
            test_note: "Two-sided paired t-test (df=29).",
          },
          {
            metric_name: "fast_path_p95_latency_ms",
            label: "Governance Fast-Path Latency (p95)",
            unit: "ms",
            unguarded: { metric_name: "fast_path_p95_latency_ms", unit: "ms", n: 0, mean: null, std: null, median: null, minimum: null, maximum: null, ci_95_lower: null, ci_95_upper: null, ci_applicable: false, ci_note: "Not evaluated (n = 0)" },
            governed: { metric_name: "fast_path_p95_latency_ms", unit: "ms", n: 30, mean: fx.p95G, std: 0.005, median: fx.p95G, minimum: fx.p95G - 0.01, maximum: fx.p95G + 0.01, ci_95_lower: fx.p95G - 0.002, ci_95_upper: fx.p95G + 0.002, ci_applicable: true, ci_note: "df=29" },
            mean_difference: null,
            p_value: null,
            significant_at_05: null,
            test_note: "Paired test not applicable (missing values).",
          },
        ],
      },
    });

    vi.spyOn(globalThis, "fetch").mockImplementation(async (url) => {
      const target = String(url);
      if (target.includes("/api/health")) {
        return { ok: true, status: 200, json: async () => mockHealthyResponse };
      }
      if (target.includes("/api/simulation/status")) {
        return { ok: true, status: 200, json: async () => mockIdleSimStatus };
      }
      if (target.includes("/api/experiments?limit=50")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            total: scenarioFixtures.length,
            experiments: scenarioFixtures.map((fx) => ({
              experiment_id: fx.experiment_id,
              created_at: "2026-12-03T16:15:00+00:00",
              status: "completed",
              scenario: fx.scenario,
              scenario_title: fx.scenario_title,
              num_agents: 200,
              num_steps: 3600,
              repetitions: 30,
              base_seed: 42,
              elapsed_ms: 12000,
              unguarded_mean_return_pct: fx.retU,
              governed_mean_return_pct: fx.retG,
              unguarded_mean_drawdown_pct: fx.ddU,
              governed_mean_drawdown_pct: fx.ddG,
              governed_mean_attack_detection_pct: fx.detG,
              governed_mean_false_positive_pct: fx.fpG,
              audit_ledger_valid: true,
            })),
          }),
        };
      }
      for (const fx of scenarioFixtures) {
        if (target.endsWith(`/api/experiments/${fx.experiment_id}`)) {
          return { ok: true, status: 200, json: async () => makeDetailPayload(fx) };
        }
      }
      return { ok: false, status: 404, json: async () => null };
    });

    render(<App />);
    const user = userEvent.setup();

    await user.click(screen.getByRole("button", { name: /Experimental Evaluation/i }));

    await waitFor(() => {
      expect(screen.getByTestId("cross-scenario-research-panel")).toHaveTextContent(
        "4 of 4 scenarios loaded"
      );
    });

    expect(screen.getByLabelText("Scenario Return Comparison Chart")).toBeInTheDocument();
    expect(screen.getByLabelText("Scenario Risk Drawdown Decline Chart")).toBeInTheDocument();
    expect(screen.getByLabelText("Scenario Volatility Comparison Chart")).toBeInTheDocument();
    expect(screen.getByLabelText("Scenario Security Detection False Rates Chart")).toBeInTheDocument();
    expect(screen.getByLabelText("Scenario Governance Latency Comparison Chart")).toBeInTheDocument();
    expect(screen.getByLabelText("Scenario Governance Latency Comparison Chart")).toHaveTextContent(
      "mean of repetition-level p95 fast-path (not pooled p95)"
    );

    const normalTable = screen.getByLabelText("Scenario D: Normal Market (No Attacks) Statistical Table");
    expect(normalTable).toHaveTextContent("N/A");
    expect(normalTable).toHaveTextContent("Governance Fast-Path Latency (Mean of Rep-Level p95)");
    expect(screen.getByTestId("research-interpretation-box")).toHaveTextContent("62.5% false-negative rate");
    expect(screen.getByTestId("research-interpretation-box")).toHaveTextContent("57.91%–78.13%");
  });

  it("recovers cleanly without black-screen crash when /api/health and endpoints return 404 JSON {detail: 'Not Found'}", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => ({
      ok: false,
      status: 404,
      json: async () => ({ detail: "Not Found" }),
    }));

    render(<App />);

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(
        "Backend health check failed with HTTP 404 (Not Found)."
      );
    });

    expect(screen.getByText("Backend Unreachable")).toBeInTheDocument();
    expect(screen.getByText("OFFLINE")).toBeInTheDocument();
    expect(screen.getByTestId("health-json")).toHaveTextContent("unreachable");
  });

  it("renders StatusCards safely even if passed a malformed health object without status", () => {
    render(
      <StatusCards
        health={{ detail: "Not Found" }}
        error="Backend health check failed with HTTP 404 (Not Found)."
        lastChecked="2026-12-04T16:00:00Z"
      />
    );

    expect(screen.getByText("OFFLINE")).toBeInTheDocument();
    expect(
      screen.getByText("Backend health check failed with HTTP 404 (Not Found).")
    ).toBeInTheDocument();
  });

  it("handles empty database state and sparse optional fields across panels without crashing", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url) => {
      const target = String(url);
      if (target.includes("/api/health")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            status: "ok",
            database: { connected: true, schema_version: "0.1.0", initialized_tables: [] },
          }),
        };
      }
      if (target.includes("/api/simulation/status")) {
        return { ok: true, status: 200, json: async () => mockIdleSimStatus };
      }
      if (target.includes("/api/governance/signals")) {
        return { ok: true, status: 200, json: async () => ({ total: 0, signals: [] }) };
      }
      if (target.includes("/api/governance/quarantine")) {
        return { ok: true, status: 200, json: async () => ({ active_count: 0, expired_count: 0, items: [] }) };
      }
      if (target.includes("/api/governance/policies")) {
        return { ok: true, status: 200, json: async () => ({ policy: {}, agent_volumes: [] }) };
      }
      if (target.includes("/api/governance/intents")) {
        return { ok: true, status: 200, json: async () => ({ total: 0, intents: [] }) };
      }
      if (target.includes("/api/governance/transactions")) {
        return { ok: true, status: 200, json: async () => ({ total: 0, transactions: [] }) };
      }
      if (target.includes("/api/governance/interlocks/events")) {
        return { ok: true, status: 200, json: async () => ({ total: 0, events: [], fanout_logs: [] }) };
      }
      if (target.includes("/api/governance/interlocks")) {
        return { ok: true, status: 200, json: async () => ({ status: {}, blocked_orders_count: 0 }) };
      }
      if (target.includes("/api/governance/agents/status")) {
        return { ok: true, status: 200, json: async () => ({ halted_count: 0, agents: [] }) };
      }
      if (target.includes("/api/governance/audit/summary")) {
        return { ok: true, status: 200, json: async () => ({ total_records: 0 }) };
      }
      if (target.includes("/api/governance/audit")) {
        return { ok: true, status: 200, json: async () => ({ total: 0, records: [] }) };
      }
      if (target.includes("/api/experiments")) {
        return { ok: true, status: 200, json: async () => ({ total: 0, experiments: [] }) };
      }
      return { ok: false, status: 404, json: async () => ({ detail: "Not Found" }) };
    });

    render(<App />);

    await waitFor(() => {
      expect(screen.getByText("OK")).toBeInTheDocument();
    });
    expect(screen.getByText("Backend Connected")).toBeInTheDocument();
    expect(screen.getByTestId("simulation-status-badge")).toHaveTextContent("Status: IDLE");
    expect(screen.getByText(/Runs in SQLite: 0/i)).toBeInTheDocument();
    expect(screen.getByText(/No signals ingested yet/i)).toBeInTheDocument();
    expect(screen.getByText(/No agents registered yet/i)).toBeInTheDocument();
    expect(screen.getByText(/No interlock events recorded yet/i)).toBeInTheDocument();
  });

  it("normalizes VITE_API_BASE_URL to avoid trailing slash double-slash API routes", () => {
    expect(normalizeApiBaseUrl("https://amg-backend-n56g.onrender.com/")).toBe(
      "https://amg-backend-n56g.onrender.com"
    );
    expect(normalizeApiBaseUrl("  https://amg-backend-n56g.onrender.com///  ")).toBe(
      "https://amg-backend-n56g.onrender.com"
    );
    expect(normalizeApiBaseUrl("")).toBe("");
    expect(normalizeApiBaseUrl(undefined)).toBe("");
  });

  it("renders sparse row payloads with missing optional fields and allows tab navigation after API errors", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url) => {
      const target = String(url);
      if (target.includes("/api/health")) {
        return {
          ok: false,
          status: 503,
          json: async () => ({
            status: "degraded",
            database: { connected: false },
          }),
        };
      }
      if (target.includes("/api/governance/signals")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            total: 1,
            signals: [
              {
                signal_id: "sig-sparse",
                source_domain: "reuters.com",
                canonical_upstream_id: "wire-1",
                event_key: "SIM-ALPHA",
                direction: "up",
                hash_verified: true,
                verification_status: "verified",
                trading_eligible: true,
                injection_detected: true,
                sanitized_content: "Clean summary",
              },
            ],
          }),
        };
      }
      if (target.includes("/api/governance/quarantine")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({ active_count: 0, expired_count: 0, items: [] }),
        };
      }
      if (target.includes("/api/governance/policies")) {
        return { ok: true, status: 200, json: async () => ({ policy: {}, agent_volumes: [] }) };
      }
      if (target.includes("/api/governance/intents")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            total: 1,
            intents: [
              {
                intent_id: "int-sparse",
                agent_id: "governed_baseline",
                asset: "SIM-ALPHA",
                qty: 10,
                intent_digest: "abcdef1234567890",
                status: "approved",
              },
            ],
          }),
        };
      }
      if (target.includes("/api/governance/transactions")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            total: 1,
            transactions: [
              {
                execution_id: "exec-sparse",
                agent_id: "governed_baseline",
                asset: "SIM-ALPHA",
                qty: 10,
                digest_matched: true,
                status: "executed",
                reason: "Executed",
              },
            ],
          }),
        };
      }
      if (target.includes("/api/governance/interlocks/events")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            total: 1,
            events: [
              { event_id: "ev-sparse", event_type: "TEST", severity: "info", reason: "Sparse event" },
            ],
            fanout_logs: [
              { id: "fan-sparse", sender_id: "agent-a", allowed: true, reason: "OK" },
            ],
          }),
        };
      }
      if (target.includes("/api/governance/interlocks")) {
        return { ok: true, status: 200, json: async () => ({ status: {}, blocked_orders_count: 0 }) };
      }
      if (target.includes("/api/governance/agents/status")) {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            halted_count: 0,
            agents: [{ agent_id: "governed_baseline", status: "ACTIVE" }],
          }),
        };
      }
      return { ok: false, status: 404, json: async () => ({ detail: "Not Found" }) };
    });

    render(<App />);
    const user = userEvent.setup();

    await waitFor(() => {
      expect(screen.getByText("DEGRADED")).toBeInTheDocument();
      expect(screen.getByText("Detected (0)")).toBeInTheDocument();
      expect(screen.getByText("Sparse event")).toBeInTheDocument();
    });
    expect(screen.getByRole("alert")).toHaveTextContent("degraded SQLite health");
    expect(screen.getByText("Clean summary")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Experimental Evaluation/i }));
    expect(screen.getByRole("heading", { name: /Experimental Evaluation/i })).toBeInTheDocument();
  });
});
