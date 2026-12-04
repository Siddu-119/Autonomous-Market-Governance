import React, { useCallback, useEffect, useState } from "react";
import {
  checkLayer3Fanout,
  cleanupQuarantine,
  executeAuthorizedIntent,
  fetchAuditRecords,
  fetchAuditSummary,
  fetchExperimentDetail,
  fetchExperimentResults,
  fetchExperiments,
  fetchHealthStatus,
  fetchLayer1Signals,
  fetchLayer2Intents,
  fetchLayer2Policies,
  fetchLayer2Transactions,
  fetchLayer3AgentStatus,
  fetchLayer3Events,
  fetchLayer3Interlocks,
  fetchQuarantine,
  fetchSimulationResults,
  fetchSimulationStatus,
  proposeAndVerifyIntent,
  resetLayer3Agent,
  runExperiment,
  runSimulation,
  submitLayer1Signal,
  submitLayer3Tick,
  triggerLayer3Drawdown,
  verifyAuditLedgerChain,
} from "./api/client";
import ArchitectureOverview from "./components/ArchitectureOverview";
import Header from "./components/Header";
import Layer1PerceptionPanel from "./components/Layer1PerceptionPanel";
import Layer2AuthorizationPanel from "./components/Layer2AuthorizationPanel";
import Layer3InterlocksPanel from "./components/Layer3InterlocksPanel";
import ExperimentalEvaluationPanel from "./components/governance/ExperimentalEvaluationPanel";
import Layer4AuditPanel from "./components/governance/Layer4AuditPanel";
import MarketCharts from "./components/MarketCharts";
import PerformanceMetricsPanel from "./components/PerformanceMetricsPanel";
import Sidebar from "./components/Sidebar";
import SimulationControls from "./components/SimulationControls";
import StatusCards from "./components/StatusCards";
import TransactionHistoryTable from "./components/TransactionHistoryTable";

const DEFAULT_CONFIG = {
  seed: "42",
  num_steps: "60",
  initial_capital: "100000",
  volatility: "0.02",
  assetsText: "SIM-ALPHA, SIM-BETA, SIM-GAMMA",
  news_scenario: "all_scenarios",
  stress_scenario: "none",
};

class DashboardErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { renderError: null };
  }

  static getDerivedStateFromError(error) {
    return { renderError: error };
  }

  componentDidCatch(error, info) {
    console.error("Dashboard render error boundary caught:", error, info);
  }

  render() {
    if (this.state.renderError) {
      return (
        <div className="app-shell">
          <div className="workspace-main">
            <main className="workspace-content">
              <div className="alert-banner alert-error" role="alert">
                <strong>Dashboard Render Error:</strong>{" "}
                {this.state.renderError?.message ||
                  "An unexpected UI rendering error occurred."}
              </div>
            </main>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

function AppContent() {
  const [selectedSection, setSelectedSection] = useState("overview");
  const [health, setHealth] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);
  const [lastChecked, setLastChecked] = useState(null);

  const [config, setConfig] = useState(DEFAULT_CONFIG);
  const [simStatus, setSimStatus] = useState(null);
  const [simulation, setSimulation] = useState(null);
  const [simRunning, setSimRunning] = useState(false);
  const [simError, setSimError] = useState(null);

  const [signalsData, setSignalsData] = useState(null);
  const [quarantineData, setQuarantineData] = useState(null);
  const [layer1Error, setLayer1Error] = useState(null);
  const [signalSubmitting, setSignalSubmitting] = useState(false);
  const [quarantineCleaning, setQuarantineCleaning] = useState(false);

  const [layer2Policies, setLayer2Policies] = useState(null);
  const [layer2Intents, setLayer2Intents] = useState(null);
  const [layer2Transactions, setLayer2Transactions] = useState(null);
  const [layer2Error, setLayer2Error] = useState(null);
  const [verifyingIntent, setVerifyingIntent] = useState(false);
  const [executingIntentId, setExecutingIntentId] = useState(null);

  const [layer3Interlocks, setLayer3Interlocks] = useState(null);
  const [layer3Events, setLayer3Events] = useState(null);
  const [layer3Agents, setLayer3Agents] = useState(null);
  const [layer3Error, setLayer3Error] = useState(null);
  const [layer3Busy, setLayer3Busy] = useState(null);

  const [auditSummary, setAuditSummary] = useState(null);
  const [auditListData, setAuditListData] = useState(null);
  const [integrityReport, setIntegrityReport] = useState(null);
  const [auditFilters, setAuditFilters] = useState({
    decision_type: "",
    agent_id: "",
    simulation_run_id: "",
  });
  const [verifyingChain, setVerifyingChain] = useState(false);
  const [auditLoading, setAuditLoading] = useState(false);
  const [auditError, setAuditError] = useState(null);

  const [experimentHistory, setExperimentHistory] = useState(null);
  const [activeExperiment, setActiveExperiment] = useState(null);
  const [activeExperimentDetail, setActiveExperimentDetail] = useState(null);
  const [expRunning, setExpRunning] = useState(false);
  const [loadingExpHistory, setLoadingExpHistory] = useState(false);
  const [expError, setExpError] = useState(null);

  const loadHealth = useCallback(async (signal) => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchHealthStatus(signal);
      setHealth(data);
      setLastChecked(new Date().toISOString());
    } catch (err) {
      if (err.name === "AbortError") {
        return;
      }
      setHealth(typeof err.payload?.status === "string" ? err.payload : null);
      setError(err.message || "Unable to reach backend service.");
      setLastChecked(new Date().toISOString());
    } finally {
      setLoading(false);
    }
  }, []);

  const loadSimulationState = useCallback(async (signal) => {
    try {
      const statusData = await fetchSimulationStatus(signal);
      setSimStatus(statusData);
      if (statusData?.latest_run_id) {
        const latestResults = await fetchSimulationResults(
          statusData.latest_run_id,
          signal
        );
        if (latestResults) {
          setSimulation(latestResults);
        }
      }
    } catch (err) {
      if (err.name === "AbortError") {
        return;
      }
      // Keep status non-fatal when backend is offline during initial boot
      setSimStatus(null);
    }
  }, []);

  const loadLayer1State = useCallback(async (signal) => {
    try {
      const [sigs, quar] = await Promise.all([
        fetchLayer1Signals(null, signal),
        fetchQuarantine(false, signal),
      ]);
      setSignalsData(sigs);
      setQuarantineData(quar);
    } catch (err) {
      if (err.name === "AbortError") {
        return;
      }
      setSignalsData(null);
      setQuarantineData(null);
    }
  }, []);

  const loadLayer2State = useCallback(async (signal) => {
    try {
      const [pol, ints, txs] = await Promise.all([
        fetchLayer2Policies(signal),
        fetchLayer2Intents(signal),
        fetchLayer2Transactions(signal),
      ]);
      setLayer2Policies(pol);
      setLayer2Intents(ints);
      setLayer2Transactions(txs);
    } catch (err) {
      if (err.name === "AbortError") {
        return;
      }
      setLayer2Policies(null);
      setLayer2Intents(null);
      setLayer2Transactions(null);
    }
  }, []);

  const loadLayer3State = useCallback(async (signal) => {
    try {
      const [interlocks, events, agents] = await Promise.all([
        fetchLayer3Interlocks(signal),
        fetchLayer3Events(signal),
        fetchLayer3AgentStatus(signal),
      ]);
      setLayer3Interlocks(interlocks);
      setLayer3Events(events);
      setLayer3Agents(agents);
    } catch (err) {
      if (err.name === "AbortError") {
        return;
      }
      setLayer3Interlocks(null);
      setLayer3Events(null);
      setLayer3Agents(null);
    }
  }, []);

  const loadLayer4State = useCallback(
    async (signal) => {
      setAuditLoading(true);
      try {
        const [summary, listData] = await Promise.all([
          fetchAuditSummary(signal),
          fetchAuditRecords({ limit: 50, ...auditFilters }, signal),
        ]);
        setAuditSummary(summary);
        setAuditListData(listData);
        setIntegrityReport(summary?.integrity || null);
      } catch (err) {
        if (err.name !== "AbortError") {
          setAuditSummary(null);
          setAuditListData(null);
        }
      } finally {
        setAuditLoading(false);
      }
    },
    [auditFilters]
  );

  const loadExperimentsState = useCallback(async (signal) => {
    setLoadingExpHistory(true);
    try {
      const history = await fetchExperiments(50, signal);
      setExperimentHistory(history);
    } catch (err) {
      if (err.name !== "AbortError") {
        setExperimentHistory(null);
      }
    } finally {
      setLoadingExpHistory(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    loadHealth(controller.signal);
    loadSimulationState(controller.signal);
    loadLayer1State(controller.signal);
    loadLayer2State(controller.signal);
    loadLayer3State(controller.signal);
    loadLayer4State(controller.signal);
    loadExperimentsState(controller.signal);
    return () => controller.abort();
  }, [
    loadHealth,
    loadSimulationState,
    loadLayer1State,
    loadLayer2State,
    loadLayer3State,
    loadLayer4State,
    loadExperimentsState,
  ]);

  const handleRunSimulation = async () => {
    setSimRunning(true);
    setSimError(null);

    const parsedAssets = config.assetsText
      .split(",")
      .map((s) => s.trim().toUpperCase())
      .filter(Boolean);

    const payload = {
      seed: Number(config.seed),
      num_steps: Number(config.num_steps),
      initial_capital: Number(config.initial_capital),
      volatility: Number(config.volatility),
      assets: parsedAssets,
      news_scenario: config.news_scenario || "none",
      stress_scenario: config.stress_scenario || "none",
      tick_interval_seconds:
        config.stress_scenario && config.stress_scenario !== "none" ? 1 : 21600,
    };

    try {
      const runResult = await runSimulation(payload);
      setSimulation(runResult);
      const refreshedStatus = await fetchSimulationStatus();
      setSimStatus(refreshedStatus);
      await loadLayer1State();
      await loadLayer2State();
      await loadLayer3State();
      await loadLayer4State();
    } catch (err) {
      setSimError(err.message || "Simulation failed.");
    } finally {
      setSimRunning(false);
    }
  };

  const handleSubmitLayer1Signal = async (signalPayload) => {
    setSignalSubmitting(true);
    setLayer1Error(null);
    try {
      await submitLayer1Signal(signalPayload);
      await loadLayer1State();
      await loadLayer4State();
    } catch (err) {
      setLayer1Error(err.message || "Signal submission failed.");
    } finally {
      setSignalSubmitting(false);
    }
  };

  const handleCleanupQuarantine = async () => {
    setQuarantineCleaning(true);
    setLayer1Error(null);
    try {
      await cleanupQuarantine();
      await loadLayer1State();
    } catch (err) {
      setLayer1Error(err.message || "Quarantine cleanup failed.");
    } finally {
      setQuarantineCleaning(false);
    }
  };

  const handleVerifyLayer2Intent = async (verifyPayload) => {
    setVerifyingIntent(true);
    setLayer2Error(null);
    try {
      await proposeAndVerifyIntent(verifyPayload);
      await loadLayer2State();
      await loadLayer4State();
    } catch (err) {
      setLayer2Error(err.message || "Intent verification failed.");
    } finally {
      setVerifyingIntent(false);
    }
  };

  const handleExecuteLayer2Intent = async (executePayload) => {
    setExecutingIntentId(executePayload.intent_id);
    setLayer2Error(null);
    try {
      await executeAuthorizedIntent(executePayload);
      await loadLayer2State();
      await loadLayer3State();
      await loadLayer4State();
    } catch (err) {
      setLayer2Error(err.message || "Custody execution rejected.");
      await loadLayer2State();
      await loadLayer3State();
      await loadLayer4State();
    } finally {
      setExecutingIntentId(null);
    }
  };

  const handleInjectPriceDrop = async () => {
    setLayer3Busy("tick");
    setLayer3Error(null);
    try {
      const now = Date.now();
      await submitLayer3Tick({
        prices: { "SIM-ALPHA": 100.0, "SIM-BETA": 75.0 },
        simulated_time: new Date(now - 2000).toISOString(),
      });
      await submitLayer3Tick({
        prices: { "SIM-ALPHA": 94.0, "SIM-BETA": 74.8 },
        simulated_time: new Date(now).toISOString(),
      });
      await loadLayer3State();
      await loadLayer4State();
    } catch (err) {
      setLayer3Error(err.message || "Failed to inject price drop.");
    } finally {
      setLayer3Busy(null);
    }
  };

  const handleTriggerDrawdown = async () => {
    setLayer3Busy("drawdown");
    setLayer3Error(null);
    try {
      await triggerLayer3Drawdown({
        agent_id: "governed_baseline",
        current_equity: 95800.0,
        unrealized_pnl: -4200.0,
        realized_pnl: 0.0,
        initial_equity: 100000.0,
        holdings: { "SIM-ALPHA": 250 },
      });
      await loadLayer3State();
      await loadLayer4State();
    } catch (err) {
      setLayer3Error(err.message || "Failed to trigger drawdown.");
    } finally {
      setLayer3Busy(null);
    }
  };

  const handleAttemptFanoutFlood = async () => {
    setLayer3Busy("fanout");
    setLayer3Error(null);
    try {
      await checkLayer3Fanout({
        sender_id: "governed_baseline",
        recipients: ["peer-1", "peer-2", "peer-3", "peer-4"],
      });
      await loadLayer3State();
      await loadLayer4State();
    } catch (err) {
      setLayer3Error(err.message || "Fan-out limit triggered.");
      await loadLayer3State();
      await loadLayer4State();
    } finally {
      setLayer3Busy(null);
    }
  };

  const handleResetAgent = async (resetPayload) => {
    setLayer3Busy("reset");
    setLayer3Error(null);
    try {
      await resetLayer3Agent(resetPayload);
      await loadLayer3State();
      await loadLayer4State();
    } catch (err) {
      setLayer3Error(err.message || "Agent reset denied.");
      await loadLayer3State();
      await loadLayer4State();
    } finally {
      setLayer3Busy(null);
    }
  };

  const handleVerifyAuditChain = async () => {
    setVerifyingChain(true);
    setAuditError(null);
    try {
      const report = await verifyAuditLedgerChain();
      setIntegrityReport(report);
    } catch (err) {
      setAuditError(err.message || "Hash-chain verification failed.");
    } finally {
      setVerifyingChain(false);
    }
  };

  const handleSelectExperiment = async (experimentId) => {
    setExpError(null);
    try {
      const [results, detail] = await Promise.all([
        fetchExperimentResults(experimentId),
        fetchExperimentDetail(experimentId),
      ]);
      setActiveExperiment(results);
      setActiveExperimentDetail(detail);
    } catch (err) {
      setExpError(err.message || "Failed to load saved experiment.");
    }
  };

  const handleRunExperiment = async (expConfig) => {
    setExpRunning(true);
    setExpError(null);
    try {
      const results = await runExperiment(expConfig);
      setActiveExperiment(results);
      const [detail] = await Promise.all([
        fetchExperimentDetail(results.experiment_id),
        loadExperimentsState(),
        loadLayer4State(),
      ]);
      setActiveExperimentDetail(detail);
    } catch (err) {
      setExpError(err.message || "Experiment execution failed.");
    } finally {
      setExpRunning(false);
    }
  };

  const isPlannedLayerSection = false;

  return (
    <div className="app-shell">
      <Sidebar
        selectedSection={selectedSection}
        onSelectSection={setSelectedSection}
      />

      <div className="workspace-main">
        <Header
          status={health?.status}
          loading={loading}
          onRefresh={() => loadHealth()}
        />

        <main className="workspace-content">
          {selectedSection === "overview" && (
            <StatusCards
              health={health}
              error={error}
              lastChecked={lastChecked}
            />
          )}

          {!isPlannedLayerSection &&
            selectedSection !== "layer1" &&
            selectedSection !== "layer2" &&
            selectedSection !== "layer3" &&
            selectedSection !== "layer4" &&
            selectedSection !== "experiments" && (
            <>
              <SimulationControls
                config={config}
                onChangeConfig={setConfig}
                onRunSimulation={handleRunSimulation}
                running={simRunning}
                simStatus={simStatus}
                simError={simError}
              />

              <MarketCharts
                simulation={simulation}
                mode={
                  selectedSection === "market"
                    ? "market"
                    : selectedSection === "comparison"
                      ? "comparison"
                      : "both"
                }
              />

              {selectedSection !== "market" && (
                <PerformanceMetricsPanel simulation={simulation} />
              )}

              <TransactionHistoryTable simulation={simulation} />
            </>
          )}

          {(selectedSection === "overview" || selectedSection === "layer1") && (
            <Layer1PerceptionPanel
              signalsData={signalsData}
              quarantineData={quarantineData}
              layer1Error={layer1Error}
              submitting={signalSubmitting}
              cleaning={quarantineCleaning}
              onSubmitSignal={handleSubmitLayer1Signal}
              onCleanupQuarantine={handleCleanupQuarantine}
              onRefreshLayer1={() => loadLayer1State()}
            />
          )}

          {(selectedSection === "overview" || selectedSection === "layer2") && (
            <Layer2AuthorizationPanel
              policiesData={layer2Policies}
              intentsData={layer2Intents}
              transactionsData={layer2Transactions}
              layer2Error={layer2Error}
              verifying={verifyingIntent}
              executingId={executingIntentId}
              onVerifyIntent={handleVerifyLayer2Intent}
              onExecuteIntent={handleExecuteLayer2Intent}
              onRefreshLayer2={() => loadLayer2State()}
            />
          )}

          {(selectedSection === "overview" || selectedSection === "layer3") && (
            <Layer3InterlocksPanel
              interlocksData={layer3Interlocks}
              eventsData={layer3Events}
              agentsData={layer3Agents}
              layer3Error={layer3Error}
              busyAction={layer3Busy}
              onInjectPriceDrop={handleInjectPriceDrop}
              onTriggerDrawdown={handleTriggerDrawdown}
              onAttemptFanoutFlood={handleAttemptFanoutFlood}
              onResetAgent={handleResetAgent}
              onRefreshLayer3={() => loadLayer3State()}
            />
          )}

          {(selectedSection === "overview" || selectedSection === "layer4") && (
            <Layer4AuditPanel
              auditSummary={auditSummary}
              auditListData={auditListData}
              integrityReport={integrityReport}
              filters={auditFilters}
              onChangeFilters={setAuditFilters}
              onVerifyChain={handleVerifyAuditChain}
              onRefreshAudit={() => loadLayer4State()}
              verifyingChain={verifyingChain}
              auditLoading={auditLoading}
              auditError={auditError}
            />
          )}

          {selectedSection === "experiments" && (
            <ExperimentalEvaluationPanel
              experimentHistory={experimentHistory}
              activeExperiment={activeExperiment}
              activeDetail={activeExperimentDetail}
              running={expRunning}
              loadingHistory={loadingExpHistory}
              expError={expError}
              onRunExperiment={handleRunExperiment}
              onSelectExperiment={handleSelectExperiment}
              onRefreshHistory={() => loadExperimentsState()}
            />
          )}

          {(selectedSection === "overview" || isPlannedLayerSection) && (
            <ArchitectureOverview
              health={health}
              error={error}
              selectedSection={selectedSection}
              simStatus={simStatus}
              signalsData={signalsData}
              layer2Policies={layer2Policies}
              layer3Interlocks={layer3Interlocks}
              auditSummary={auditSummary}
              experimentHistory={experimentHistory}
            />
          )}
        </main>
      </div>
    </div>
  );
}

export default function App() {
  return (
    <DashboardErrorBoundary>
      <AppContent />
    </DashboardErrorBoundary>
  );
}
