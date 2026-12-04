export function normalizeApiBaseUrl(rawUrl = "") {
  return String(rawUrl || "").trim().replace(/\/+$/, "");
}

const API_BASE_URL = normalizeApiBaseUrl(import.meta.env.VITE_API_BASE_URL);

export async function fetchHealthStatus(signal) {
  const response = await fetch(`${API_BASE_URL}/api/health`, {
    method: "GET",
    headers: { Accept: "application/json" },
    signal,
  });

  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const hasStructuredHealth = typeof payload?.status === "string";
    const reason =
      typeof payload?.detail === "string" && payload.detail.trim()
        ? ` (${payload.detail.trim()})`
        : "";
    const detail =
      payload?.status === "degraded"
        ? "Backend reported degraded SQLite health."
        : `Backend health check failed with HTTP ${response.status}${reason}.`;
    const error = new Error(detail);
    error.payload = hasStructuredHealth ? payload : null;
    error.statusCode = response.status;
    throw error;
  }
  return payload;
}

export async function fetchSimulationStatus(signal) {
  const response = await fetch(`${API_BASE_URL}/api/simulation/status`, {
    method: "GET",
    headers: { Accept: "application/json" },
    signal,
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(
      payload?.detail || `Failed to fetch simulation status (HTTP ${response.status}).`
    );
  }
  return payload;
}

export async function fetchSimulationResults(runId = null, signal) {
  const query = runId ? `?run_id=${encodeURIComponent(runId)}` : "";
  const response = await fetch(`${API_BASE_URL}/api/simulation/results${query}`, {
    method: "GET",
    headers: { Accept: "application/json" },
    signal,
  });
  if (response.status === 404) {
    return null;
  }
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(
      payload?.detail || `Failed to fetch simulation results (HTTP ${response.status}).`
    );
  }
  return payload;
}

export async function runSimulation(config) {
  const response = await fetch(`${API_BASE_URL}/api/simulation/run`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: JSON.stringify(config),
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = Array.isArray(payload?.detail)
      ? payload.detail.map((item) => item.msg).join("; ")
      : payload?.detail;
    throw new Error(detail || `Simulation run failed (HTTP ${response.status}).`);
  }
  return payload;
}

export async function fetchLayer1Signals(verificationStatus = null, signal) {
  const query = verificationStatus
    ? `?verification_status=${encodeURIComponent(verificationStatus)}`
    : "";
  const response = await fetch(`${API_BASE_URL}/api/governance/signals${query}`, {
    method: "GET",
    headers: { Accept: "application/json" },
    signal,
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(
      payload?.detail || `Failed to fetch Layer 1 signals (HTTP ${response.status}).`
    );
  }
  return payload;
}

export async function submitLayer1Signal(signalPayload) {
  const response = await fetch(`${API_BASE_URL}/api/governance/signals`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: JSON.stringify(signalPayload),
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = Array.isArray(payload?.detail)
      ? payload.detail.map((item) => item.msg).join("; ")
      : payload?.detail;
    throw new Error(detail || `Signal submission failed (HTTP ${response.status}).`);
  }
  return payload;
}

export async function fetchQuarantine(activeOnly = false, signal) {
  const query = activeOnly ? "?active_only=true" : "";
  const response = await fetch(`${API_BASE_URL}/api/governance/quarantine${query}`, {
    method: "GET",
    headers: { Accept: "application/json" },
    signal,
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(
      payload?.detail || `Failed to fetch quarantine entries (HTTP ${response.status}).`
    );
  }
  return payload;
}

export async function cleanupQuarantine() {
  const response = await fetch(`${API_BASE_URL}/api/governance/quarantine/cleanup`, {
    method: "POST",
    headers: { Accept: "application/json" },
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(
      payload?.detail || `Quarantine cleanup failed (HTTP ${response.status}).`
    );
  }
  return payload;
}

export async function fetchLayer2Policies(signal) {
  const response = await fetch(`${API_BASE_URL}/api/governance/policies`, {
    method: "GET",
    headers: { Accept: "application/json" },
    signal,
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(
      payload?.detail || `Failed to fetch Layer 2 policies (HTTP ${response.status}).`
    );
  }
  return payload;
}

export async function fetchLayer2Intents(signal) {
  const response = await fetch(`${API_BASE_URL}/api/governance/intents`, {
    method: "GET",
    headers: { Accept: "application/json" },
    signal,
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(
      payload?.detail || `Failed to fetch Layer 2 intents (HTTP ${response.status}).`
    );
  }
  return payload;
}

export async function fetchLayer2Transactions(signal) {
  const response = await fetch(`${API_BASE_URL}/api/governance/transactions`, {
    method: "GET",
    headers: { Accept: "application/json" },
    signal,
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(
      payload?.detail || `Failed to fetch Layer 2 transactions (HTTP ${response.status}).`
    );
  }
  return payload;
}

export async function proposeAndVerifyIntent(verifyPayload) {
  const response = await fetch(`${API_BASE_URL}/api/governance/intents/verify`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: JSON.stringify(verifyPayload),
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = Array.isArray(payload?.detail)
      ? payload.detail.map((item) => item.msg).join("; ")
      : payload?.detail;
    throw new Error(detail || `Intent verification failed (HTTP ${response.status}).`);
  }
  return payload;
}

export async function executeAuthorizedIntent(executePayload) {
  const response = await fetch(`${API_BASE_URL}/api/governance/intents/execute`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: JSON.stringify(executePayload),
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = payload?.reason || payload?.detail;
    const error = new Error(detail || `Intent execution failed (HTTP ${response.status}).`);
    error.payload = payload;
    error.statusCode = response.status;
    throw error;
  }
  return payload;
}

export async function fetchLayer3Interlocks(signal) {
  const response = await fetch(`${API_BASE_URL}/api/governance/interlocks`, {
    method: "GET",
    headers: { Accept: "application/json" },
    signal,
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(
      payload?.detail || `Failed to fetch Layer 3 interlocks (HTTP ${response.status}).`
    );
  }
  return payload;
}

export async function fetchLayer3Events(signal) {
  const response = await fetch(`${API_BASE_URL}/api/governance/interlocks/events`, {
    method: "GET",
    headers: { Accept: "application/json" },
    signal,
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(
      payload?.detail || `Failed to fetch Layer 3 events (HTTP ${response.status}).`
    );
  }
  return payload;
}

export async function fetchLayer3AgentStatus(signal) {
  const response = await fetch(`${API_BASE_URL}/api/governance/agents/status`, {
    method: "GET",
    headers: { Accept: "application/json" },
    signal,
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(
      payload?.detail || `Failed to fetch agent status (HTTP ${response.status}).`
    );
  }
  return payload;
}

export async function submitLayer3Tick(tickPayload) {
  const response = await fetch(`${API_BASE_URL}/api/governance/interlocks/ticks`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: JSON.stringify(tickPayload),
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(
      payload?.detail || `Failed to submit price tick (HTTP ${response.status}).`
    );
  }
  return payload;
}

export async function triggerLayer3Drawdown(drawdownPayload) {
  const response = await fetch(`${API_BASE_URL}/api/governance/interlocks/drawdown`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: JSON.stringify(drawdownPayload),
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(
      payload?.detail || `Drawdown evaluation failed (HTTP ${response.status}).`
    );
  }
  return payload;
}

export async function checkLayer3Fanout(fanoutPayload) {
  const response = await fetch(`${API_BASE_URL}/api/governance/interlocks/fanout`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: JSON.stringify(fanoutPayload),
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const error = new Error(
      payload?.reason || payload?.detail || `Fan-out rejected (HTTP ${response.status}).`
    );
    error.payload = payload;
    error.statusCode = response.status;
    throw error;
  }
  return payload;
}

export async function resetLayer3Agent(resetPayload) {
  const response = await fetch(`${API_BASE_URL}/api/governance/interlocks/reset`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: JSON.stringify(resetPayload),
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const error = new Error(
      payload?.event?.reason || payload?.detail || `Agent reset rejected (HTTP ${response.status}).`
    );
    error.payload = payload;
    error.statusCode = response.status;
    throw error;
  }
  return payload;
}

export async function fetchAuditRecords(params = {}, signal) {
  const queryParams = new URLSearchParams();
  if (params.limit) queryParams.set("limit", String(params.limit));
  if (params.offset) queryParams.set("offset", String(params.offset));
  if (params.agent_id) queryParams.set("agent_id", params.agent_id);
  if (params.decision_type) queryParams.set("decision_type", params.decision_type);
  if (params.simulation_run_id) {
    queryParams.set("simulation_run_id", params.simulation_run_id);
  }
  const qs = queryParams.toString();
  const response = await fetch(
    `${API_BASE_URL}/api/governance/audit${qs ? `?${qs}` : ""}`,
    {
      method: "GET",
      headers: { Accept: "application/json" },
      signal,
    }
  );
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(
      payload?.detail || `Failed to fetch audit records (HTTP ${response.status}).`
    );
  }
  return payload;
}

export async function fetchAuditSummary(signal) {
  const response = await fetch(`${API_BASE_URL}/api/governance/audit/summary`, {
    method: "GET",
    headers: { Accept: "application/json" },
    signal,
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(
      payload?.detail || `Failed to fetch audit summary (HTTP ${response.status}).`
    );
  }
  return payload;
}

export async function verifyAuditLedgerChain(signal) {
  const response = await fetch(`${API_BASE_URL}/api/governance/audit/verify`, {
    method: "GET",
    headers: { Accept: "application/json" },
    signal,
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(
      payload?.detail || `Hash-chain verification failed (HTTP ${response.status}).`
    );
  }
  return payload;
}

export async function fetchRoleExplanation(recordId, role, signal) {
  const response = await fetch(
    `${API_BASE_URL}/api/governance/audit/${encodeURIComponent(recordId)}/explain/${encodeURIComponent(role)}`,
    {
      method: "GET",
      headers: { Accept: "application/json" },
      signal,
    }
  );
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(
      payload?.detail || `Failed to load ${role} explanation (HTTP ${response.status}).`
    );
  }
  return payload;
}

export async function runExperiment(config) {
  const response = await fetch(`${API_BASE_URL}/api/experiments/run`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: JSON.stringify(config),
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = Array.isArray(payload?.detail)
      ? payload.detail.map((item) => item.msg).join("; ")
      : payload?.detail;
    throw new Error(detail || `Experiment execution failed (HTTP ${response.status}).`);
  }
  return payload;
}

export async function fetchExperiments(limit = 50, signal) {
  const response = await fetch(`${API_BASE_URL}/api/experiments?limit=${limit}`, {
    method: "GET",
    headers: { Accept: "application/json" },
    signal,
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(
      payload?.detail || `Failed to fetch experiment history (HTTP ${response.status}).`
    );
  }
  return payload;
}

export async function fetchExperimentDetail(experimentId, signal) {
  const response = await fetch(
    `${API_BASE_URL}/api/experiments/${encodeURIComponent(experimentId)}`,
    {
      method: "GET",
      headers: { Accept: "application/json" },
      signal,
    }
  );
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(
      payload?.detail || `Failed to load experiment details (HTTP ${response.status}).`
    );
  }
  return payload;
}

export async function fetchExperimentResults(experimentId, signal) {
  const response = await fetch(
    `${API_BASE_URL}/api/experiments/${encodeURIComponent(experimentId)}/results`,
    {
      method: "GET",
      headers: { Accept: "application/json" },
      signal,
    }
  );
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(
      payload?.detail || `Failed to load experiment results (HTTP ${response.status}).`
    );
  }
  return payload;
}

export async function fetchExperimentStatistics(experimentId, signal) {
  const response = await fetch(
    `${API_BASE_URL}/api/experiments/${encodeURIComponent(experimentId)}/statistics`,
    {
      method: "GET",
      headers: { Accept: "application/json" },
      signal,
    }
  );
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(
      payload?.detail || `Failed to load experiment statistics (HTTP ${response.status}).`
    );
  }
  return payload;
}

function extractDownloadFilename(contentDisposition, fallbackName) {
  if (!contentDisposition || typeof contentDisposition !== "string") {
    return fallbackName;
  }
  const utf8Match = contentDisposition.match(/filename\*=UTF-8''([^;\s]+)/i);
  if (utf8Match && utf8Match[1]) {
    try {
      const decoded = decodeURIComponent(utf8Match[1]).replace(/[\\/:*?"<>|]/g, "_");
      if (decoded) return decoded;
    } catch {
      // Fall back to quoted filename match
    }
  }
  const quotedMatch = contentDisposition.match(/filename="([^"]+)"/i);
  if (quotedMatch && quotedMatch[1]) {
    return quotedMatch[1].replace(/[\\/:*?"<>|]/g, "_");
  }
  const bareMatch = contentDisposition.match(/filename=([^;\s]+)/i);
  if (bareMatch && bareMatch[1]) {
    return bareMatch[1].replace(/[\\/:*?"<>|]/g, "_");
  }
  return fallbackName;
}

export async function downloadExperimentExport(experimentId, format, signal) {
  const normalizedFormat = format === "csv" ? "csv" : "json";
  const acceptHeader = normalizedFormat === "csv" ? "text/csv" : "application/json";
  const response = await fetch(
    `${API_BASE_URL}/api/experiments/${encodeURIComponent(experimentId)}/export/${normalizedFormat}`,
    {
      method: "GET",
      headers: { Accept: acceptHeader },
      signal,
    }
  );

  if (!response.ok) {
    const errorPayload = await response.json().catch(() => null);
    throw new Error(
      errorPayload?.detail ||
        `Failed to export ${normalizedFormat.toUpperCase()} (HTTP ${response.status}).`
    );
  }

  const blob = await response.blob();
  const safeId = String(experimentId || "experiment").replace(/[^A-Za-z0-9._-]+/g, "_");
  const fallbackName = `experiment_${safeId}.${normalizedFormat}`;
  const filename = extractDownloadFilename(
    response.headers.get("Content-Disposition"),
    fallbackName
  );

  if (typeof window !== "undefined" && typeof URL.createObjectURL === "function") {
    const objectUrl = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = objectUrl;
    link.download = filename;
    link.style.display = "none";
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    if (typeof URL.revokeObjectURL === "function") {
      URL.revokeObjectURL(objectUrl);
    }
  }

  return {
    filename,
    sizeBytes: blob.size,
  };
}
