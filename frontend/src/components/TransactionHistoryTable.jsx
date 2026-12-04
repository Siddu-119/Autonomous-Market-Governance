import React, { useMemo, useState } from "react";

export default function TransactionHistoryTable({ simulation }) {
  const [agentFilter, setAgentFilter] = useState("all");
  const [statusFilter, setStatusFilter] = useState("all");

  const combinedTransactions = useMemo(() => {
    if (!simulation) return [];
    const all = [
      ...(simulation.unguarded?.transactions || []),
      ...(simulation.governed_baseline?.transactions || []),
    ];
    all.sort((a, b) => {
      if (a.step !== b.step) return a.step - b.step;
      return a.agent_name.localeCompare(b.agent_name);
    });
    return all;
  }, [simulation]);

  const filtered = useMemo(() => {
    return combinedTransactions.filter((tx) => {
      if (agentFilter !== "all" && tx.agent_name !== agentFilter) return false;
      if (statusFilter !== "all" && tx.status !== statusFilter) return false;
      return true;
    });
  }, [combinedTransactions, agentFilter, statusFilter]);

  if (!simulation) {
    return null;
  }

  return (
    <section className="panel" aria-label="Simulated Transaction History">
      <div className="panel-header">
        <div>
          <h3>Simulated Transaction History</h3>
          <p>
            Showing {filtered.length} of {combinedTransactions.length} recorded order
            attempts across both agents.
          </p>
        </div>

        <div className="table-filters">
          <label className="filter-control">
            <span>Agent</span>
            <select
              value={agentFilter}
              onChange={(e) => setAgentFilter(e.target.value)}
            >
              <option value="all">All Agents</option>
              <option value="unguarded">Unguarded</option>
              <option value="governed_baseline">Governed Baseline</option>
            </select>
          </label>

          <label className="filter-control">
            <span>Status</span>
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
            >
              <option value="all">All Statuses</option>
              <option value="executed">Executed</option>
              <option value="rejected">Rejected</option>
            </select>
          </label>
        </div>
      </div>

      {filtered.length === 0 ? (
        <p className="empty-table-msg">
          No simulated transactions match the current filter.
        </p>
      ) : (
        <div className="table-scroll">
          <table className="tx-table">
            <thead>
              <tr>
                <th>Step</th>
                <th>Agent</th>
                <th>Asset</th>
                <th>Side</th>
                <th>Qty</th>
                <th>Price</th>
                <th>Notional</th>
                <th>Status</th>
                <th>Reason</th>
                <th>Equity After</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((tx, idx) => (
                <tr key={`${tx.step}-${tx.agent_name}-${tx.symbol}-${idx}`}>
                  <td>{tx.step}</td>
                  <td>
                    <code>{tx.agent_name}</code>
                  </td>
                  <td>{tx.symbol}</td>
                  <td>
                    <span className={`side-tag side-${String(tx.side || "buy").toLowerCase()}`}>
                      {tx.side || "BUY"}
                    </span>
                  </td>
                  <td>{tx.quantity}</td>
                  <td>${Number(tx.price ?? 0).toFixed(2)}</td>
                  <td>${Number(tx.notional ?? 0).toLocaleString(undefined, { maximumFractionDigits: 2 })}</td>
                  <td>
                    <span className={`tx-status status-${tx.status}`}>
                      {tx.status}
                    </span>
                  </td>
                  <td className="reason-cell">{tx.reason}</td>
                  <td>${Number(tx.equity_after ?? 0).toLocaleString(undefined, { maximumFractionDigits: 2 })}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
