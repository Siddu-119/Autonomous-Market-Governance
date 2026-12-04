# Experiment-Level Audit Sampling & Layer 4 Audit Ledger Integrity

> **Academic Research Notice:** This documentation describes an academic market governance simulation (`autonomous-market-governance` repository). Nothing in this system constitutes legal advice, live financial trading infrastructure, or regulatory compliance certification.

---

## 1. Why Experiment-Level Audit Sampling Exists

During a full-system Milestone 7 paired experiment (for example, `200` heterogeneous agents × `3,600` 1-second simulation steps × `30` paired seeds = `21,600,000` agent-steps across an experiment), the Four-Layer Governed population arm can generate hundreds to thousands of candidate governance events per repetition (`executed` custody orders, `rejected` policy/interlock orders, `blocked` Layer 1/Layer 2/Layer 3 security/safety interventions, `approved` multi-wire confirmations, and `halted` drawdown kill-switch transitions).

Writing every candidate event individually via serialized SQLite `BEGIN IMMEDIATE` SHA-256 hash-chained commits across 30 repetitions would dominate experiment runtime and inflate disk storage solely with repetitive routine `executed` trade records. At the same time, completely disabling Layer 4 persistence during experiments would prevent realistic measurement of hash-chain append latency (`audit_append_latency_ms`), role-calibrated explanation latency (`explanation_latency_ms`), and verifiable persisted audit records (`audit_records_written`).

Experiment-level audit sampling resolves this trade-off transparently: it caps persisted Layer 4 records at **32 records per repetition (governed arm)** while recording the exact number of candidate events available, retained, and omitted.

---

## 2. Why the Cap Is 32 Records per Repetition

The constant `AUDIT_SAMPLE_CAP = 32` in [`backend/app/experiments/simulator.py`](../backend/app/experiments/simulator.py) provides:

- **Bounded persistence overhead:** At most `32` serialized `BEGIN IMMEDIATE` SHA-256 writes per repetition (`<= 960` writes across a 30-seed benchmark run), keeping interactive UI experiments responsive.
- **Sufficient cross-category sample budget:** With up to 6 governance `decision_type` categories (`blocked`, `halted`, `rejected`, `approved`, `executed`, `reset`), a budget of `32` allows reserving dedicated slots for rare high-signal security/interlock events (`blocked`, `halted`, `approved`, `rejected`) while retaining evenly spaced routine `executed` trades across the full simulation horizon.
- **Exact cap enforcement:** When `audit_records_available > 32`, `audit_records_sampled == 32` and `audit_records_omitted == audit_records_available - 32`. Previously, `"blocked"` and `"halted"` events bypassed the check while `"executed"`/`"approved"`/`"rejected"` stopped at chronological index 32; Priority 4 corrected this so the `32`-record cap applies strictly across the full repetition without silently dropping late-step `approved` or `rejected` events.

---

## 3. What Is Retained vs. What Is Omitted

### Scope

- **Applied per repetition, governed arm only:** Each `(repetition_index, paired_seed)` maintains its own candidate pool `candidate_audit_entries`.
- **Unguarded baseline arm:** Has no governance stack (`governed=False`), produces zero candidate audit records (`audit_records_available = 0`, `audit_records_sampled = 0`, `audit_records_omitted = 0`, `audit_sampling_method = "not_applicable_unguarded"`).
- **Zero-event persistence fallback (distinct from candidate governance events):** If a synthetic governed run produces `0` in-loop candidate governance events (`audit_records_available = 0`, `audit_records_sampled = 0`, `audit_records_omitted = 0`, `audit_sampling_applied = False`, `audit_sampling_method = "none_no_records"`), [`backend/app/experiments/service.py`](../backend/app/experiments/service.py) persists `1` synthetic repetition-completion summary record (`"Repetition k (seed s) completed under Four-Layer Governance."`) so `layer4_audit_ledger` records run completion (`audit_records_written = 1`, `audit_completion_summary_added = True`). This synthetic summary is tracked via separate completion-summary metadata and is **never counted as a simulated candidate governance event** (`audit_records_available` and `audit_records_sampled` remain `0`).

### Retained Records (`audit_records_sampled`)

- When `audit_records_available <= 32`: **100% of candidate governance events** are retained (`audit_sampling_applied = False`, `audit_records_omitted = 0`).
- When `audit_records_available > 32`: **Exactly 32 candidate events** are retained across present `decision_type` categories and persisted via `AuditLedger.append_records_batch(...)` into `layer4_audit_ledger`.

### Omitted Records (`audit_records_omitted`)

- When `audit_records_available > 32`, the remaining `audit_records_available - 32` candidate events (predominantly repetitive routine `executed` trades and high-volume routine `rejected` attempts) are **not written to SQLite**.
- Omitted events still contribute normally to all simulation aggregate counters (`executed_trades`, `blocked_orders`, `attack_attempts`, `attack_detections`, `false_negatives`, `false_positive_rate_pct`, `fast_path_latency_ms`, `fast_path_p95_latency_ms`) because metrics are computed from full-population execution state before audit sampling runs.
- Omitted events are **never fabricated** in the ledger or exports.

---

## 4. How Deterministic Selection Works

Selection is implemented in `sample_audit_records(candidates, cap=32)` inside [`backend/app/experiments/simulator.py`](../backend/app/experiments/simulator.py):

1. **No side effects & chronological preservation:** All candidate events are collected first in deterministic simulation step order. Sampling runs post-step without affecting random number streams, agent decisions, or price formation.
2. **Category bucketing:** Candidate indices are grouped by `decision_type` ordered by governance priority: `blocked`, `halted`, `rejected`, `approved`, `executed`, `reset` (plus sorted unknown keys if any).
3. **Guaranteed category coverage + critical-event protection:**
   - Every non-empty category receives a base floor of `min(bucket_len, 1)` (ensuring no active governance outcome category is systematically excluded).
   - High-signal categories (`blocked`, `halted`, `rejected`, `approved`) receive a protected floor up to `min(bucket_len, 4)` when cap budget allows, so sparse adversarial or kill-switch incidents (such as a Scenario A single-source rumor block, a Scenario B digest-mismatch tamper block, or a Scenario D two-wire confirmation) are preserved alongside high-volume order flows.
4. **Proportional largest-remainder allocation:** Any remaining slots in the `32`-record budget are distributed proportionally across remaining category headroom (`bucket_len - quota`) using deterministic largest-remainder tie-breaking.
5. **Uniform within-category chronological stride (`_uniform_indices`):** Inside each category, indices are selected via `((i * (total - 1)) // (count - 1))`, guaranteeing strictly increasing, duplicate-free indices spanning from the earliest occurrence to the latest occurrence across the simulation horizon.
6. **Sorted output:** Selected original indices are sorted and deduplicated, preserving true chronological order.

Repeating an experiment with identical `paired_seed` and `ExperimentConfigRequest` produces bit-for-bit identical retained `AuditRecordInput` selections and sampling counts.

---

## 5. How Sampling Affects Experimental Interpretation

- **Full-run quantitative metrics are unsampled:** Financial performance (`total_return_pct`, `max_drawdown_pct`), adversarial effectiveness (`attack_detection_rate_pct`, `false_negatives`, `false_negative_rate_pct`, `false_positive_rate_pct`), interlock counts, and `fast_path_p95_latency_ms` are measured over **100% of simulated steps and agents**, NOT over the 32 sampled audit records.
- **Audit-level inspection is bounded:** Querying Layer 4 audit records for an experiment run (`simulation_run_id = "<exp_id>:r<k>"`) returns the deterministic 32-record stratified sample when `audit_sampling_applied == True`. Therefore, counts of rows inside `layer4_audit_ledger` filtered by `simulation_run_id` MUST NOT be interpreted as raw trade volume (`executed_trades`); use `audit_records_available`, `audit_records_sampled`, and `audit_records_omitted` (and simulation metrics) instead.
- **Legacy / pre-Priority 4 rows:** Historical experiment snapshots created before Priority 4 lack sampling metadata fields and expose `null` / empty CSV cells rather than fabricating `0`, distinguishing unavailable historical metadata from verified zero-record counts.

---

## 6. Distinction: Complete Layer 4 Ledger Integrity vs. Sampled Experiment Evidence

| Aspect | Full Layer 4 Audit Ledger (`layer4_audit_ledger`) | Experiment-Level Sampled Audit Records |
| --- | --- | --- |
| **Storage scope** | SQLite append-only table holding all standalone M1–M6 decisions + all persisted M7 sampled experiment records | Subset of at most `32` records per M7 governed repetition (`available = sampled + omitted`) |
| **Cryptographic chaining** | Full SHA-256 chain from genesis hash (`GENESIS_PREV_HASH`), serialized with `BEGIN IMMEDIATE` and protected by SQLite `UPDATE`/`DELETE` prevention triggers | Each retained sample record participates identically in the global Layer 4 hash chain |
| **Completeness guarantee** | Verified chain integrity (`valid`, `total_records_checked`, `first_invalid_seq`) covers **every record written to SQLite** with zero gaps or silent repair | Explicitly bounded by `audit_sampling_cap = 32`; omitted simulation candidates were not written to SQLite |
| **Primary purpose** | Tamper-evident append verification, XAI role-calibrated explanations, and chain-break detection | Keeping multi-seed benchmark persistence tractable while preserving representative evidence across categories |

---

## 7. Accessing and Verifying the Complete Layer 4 Audit Ledger

Independent of Milestone 7 CSV/JSON exports, the entire persisted Layer 4 SQLite ledger can be inspected and cryptographically verified via:

- **`GET /api/governance/audit`** — Paginated retrieval of raw hash-chained `AuditRecord` entries (supports filtering by `simulation_run_id`, `decision_type`, `agent_id`, etc.).
- **`GET /api/governance/audit/summary`** — Aggregate counts across all persisted `layer4_audit_ledger` rows, latest timestamp, and chain verification summary.
- **`GET /api/governance/audit/verify`** — Executes `AuditLedger.verify_chain_integrity()`, recomputing canonical JSON SHA-256 hashes from genesis (`GENESIS_PREV_HASH`) across every row in `layer4_audit_ledger` and reporting `valid`, `total_records_checked`, and any tamper coordinates.

All Milestone 7 experiment details (`GET /api/experiments/{experiment_id}`), raw runs (`GET /api/experiments/{experiment_id}/results`), CSV exports (`GET /api/experiments/{experiment_id}/export/csv`), and JSON exports (`GET /api/experiments/{experiment_id}/export/json`) include the explicit sampling metadata (`audit_sampling_applied`, `audit_sampling_cap`, `audit_records_available`, `audit_records_sampled`, `audit_records_omitted`, `audit_sampling_method`) plus `audit_verification` from the global ledger check.

---

## 8. Limitations of Sampled Audit Evidence

1. **Non-exhaustive event reconstruction for long runs:** Individual omitted routine order executions beyond the 32-record sample cannot be reconstructed solely from `layer4_audit_ledger` once a repetition exceeds 32 candidate events.
2. **Quota compression under extreme category counts:** When a run produces hundreds of `executed` or `rejected` events alongside rare `blocked` events, stratified sampling over-represents rare security categories relative to raw frequency by design. Exact population frequencies must always be read from `ArmMetricsSchema` counters (`executed_trades`, `blocked_orders`, `l1_rejected_count`, etc.) and `audit_summary.category_counts_available`.
3. **Standalone vs. experiment behavior:** Standalone Layer 1–4 interactive runs and unit tests persist every decision directly (`audit_sampling_applied` does not apply outside Milestone 7 batch experiment repetitions).
4. **No compliance certification claim:** Passing `verify_chain_integrity()` demonstrates cryptographic hash consistency inside this local research SQLite ledger and does not establish legal or regulatory compliance.
