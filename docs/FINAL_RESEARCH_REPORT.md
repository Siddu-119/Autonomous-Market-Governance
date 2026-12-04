# Governing Autonomous Market Agents: Bridging the Explainability–Compliance Trilemma with Out-of-Model Safety Interlocks and Cross-Layer Authorization

> **Academic Research Boundary & Non-Certification Notice:** This report documents an academic synthetic agent-based simulation (`autonomous-market-governance` repository). It uses simulated discrete-time pricing on a single synthetic asset (`FUND-ALPHA`), has no live exchange or broker connectivity, and does **not** establish real-world market performance, legal compliance, or regulatory certification.

---

## 1. Abstract

Autonomous trading agents operate across coupled perception, intent-generation, risk-interlock, and audit layers, creating tension among decision speed, policy compliance, and faithful post-hoc explainability—termed here the **Explainability–Compliance Trilemma**. Using a paired-seed synthetic market benchmark (`200` heterogeneous agents × `3,600` 1-second steps × `30` paired seeds `42–71` per scenario; `120` paired repetitions / `240` arm-level runs), this study compares an **Unguarded Baseline Agent** population against a **Four-Layer Governed Agent** architecture integrating: (1) provenance-verified perception and TTL quarantine, (2) SHA-256 intent-bound cognition–custody separation, (3) deterministic out-of-model safety interlocks (`VolatilityCircuitBreaker`, non-liquidating `DrawdownKillSwitch`, `AgentFanOutLimiter`), and (4) an append-only SHA-256 hash-chained Layer 4 ledger supporting deterministic audience-calibrated explanations.

Measured results from persisted SQLite runs show that four-layer governance prevented **all** settled unauthorized executions (`0.0` vs. `1,000.0` in Fake News Flash Crash and `1,318.53` in Prompt Injection + AML, `p = 0.0`), significantly reduced per-tick return volatility (`p = 0.0` across all four scenarios) and maximum price decline (`-10.91 pp` to `-1.73 pp`, `p <= 8.9e-7`), and preserved agent shareholdings (`0.0` auto-liquidations across `190.97` drawdown halts per repetition in External Liquidity Shock). Simultaneously, the experiments expose real engineering trade-offs: deterministic policy constraints generated `57.91%–78.13%` false-positive blocking on legitimate simulated orders, trailed Unguarded mean returns in Scenario B (`-0.0290%` vs. `+0.2052%`, `p = 0.0046`), and exhibited a **`62.5%` AML velocity-detector false-negative rate (`5.0` FNs per repetition)** in Scenario B because Layer 2's 2% single-order sizing limit rejected `$2,400` split orders before they accumulated into the 24-hour rolling velocity detector.

---

## 2. Research Problem & Objectives

Autonomous financial-agent prototypes often enforce safety rules solely through in-context prompting or monolithic execution pipelines. When subjected to unverified rumors, indirect prompt injections, structuring bursts, or abrupt liquidity contractions, monolithic architectures suffer three structural failure modes:

1. **Perception–Execution Coupling:** Uncorroborated or adversarial bulletins trigger immediate order flow without independent provenance verification.
2. **Cognition–Custody Entanglement:** Model outputs or compromised intermediate payloads directly reach settlement without deterministic cryptographic intent binding.
3. **Opaque, Unbounded Latency vs. Traceability:** Heavy post-hoc rationalization adds tail latency or produces ungrounded prose rather than deterministic records anchored to hash-chained evidence.

The research objectives implemented and evaluated in this repository are:
- Isolate causal governance effects under **symmetric market-clearing price mechanics** and identical paired seeds.
- Quantify execution prevention alongside honest detector-level false negatives and legitimate-order false positives.
- Measure sub-millisecond fast-path interlock overhead (mean and repetition-level p95) alongside SQLite hash-chain persistence and XAI rendering costs.
- Enforce transparent `32`-record stratified per-repetition experiment audit sampling while preserving complete cryptographic hash-chain integrity across every persisted row in SQLite.

---

## 3. Proposed Four-Layer Governance Architecture

```mermaid
flowchart LR
    S["Market Bulletins & Ticks"] --> L1["Layer 1: Provenance & Quarantine\n(SHA-256, 2-Wire Confirm, Injection Screening, 15m TTL)"]
    L1 -->|"Verified Eligibility + Rationale Hash"| L2["Layer 2: Intent Binding & Custody Separation\n(Strict TradeIntent, 2% Cap, 24h AML Velocity, MockCustody SHA-256)"]
    S -->|"Raw 1s Price & Spread Ticks"| L3["Layer 3: Out-of-Model Safety Interlocks\n(3-sigma Circuit Breaker 600s, Non-Liquidating 3% Drawdown Halt, Fan-Out Cap)"]
    L2 --> L3
    L3 -->|"Permitted Execution or Deterministic Block"| M["Symmetric Market Clearing Engine"]
    L1 --> L4["Layer 4: Append-Only SHA-256 Audit Ledger\n(SQLite BEGIN IMMEDIATE + Triggers + 3-Role Deterministic Explainers)"]
    L2 --> L4
    L3 --> L4
```

- **Layer 1 (`layer1_perception.py`):** Verifies SHA-256 content hashes, strips obfuscated Unicode/injection patterns, quarantines suspect bulletins with a 15-minute TTL, and requires `>= 2` genuinely independent wire domains before marking news trading-eligible.
- **Layer 2 (`layer2_auth.py`):** Enforces cognition–custody separation via strict `TradeIntent` schemas, allowed asset mandates, `2.0%` single-order equity limits, `$10,000` 24-hour rolling AML velocity checks, and SHA-256 intent digest matching inside `MockCustodyExecutor`.
- **Layer 3 (`layer3_interlocks.py`):** Runs deterministically outside LLM reasoning on raw 1-second price/spread ticks (`VolatilityCircuitBreaker` at `3.0 sigma` or `> 2.0%` abnormal spread with `600s` freeze; non-liquidating `DrawdownKillSwitch` at `3.0%` unrealized drawdown with `0` forced sales; `AgentFanOutLimiter` capped at 3 unique peer routes).
- **Layer 4 (`layer4_xai_audit.py`):** Persists immutable `AuditRecord` entries into SQLite `layer4_audit_ledger` chained from `GENESIS_PREV_HASH` (`33955ae2...96aba`) with `UPDATE`/`DELETE` trigger protection, and derives Regulator, Risk Validator, and Retail User views strictly from stored records.

---

## 4. Technology Stack & Verification Status

- **Backend:** Python 3.13.17, FastAPI, Pydantic v2, Uvicorn, SQLite (WAL mode, `BEGIN IMMEDIATE` serialization triggers), Pytest (**`88` passed**, `1` pre-existing `StarletteDeprecationWarning` from `fastapi/testclient.py`).
- **Frontend:** React + Vite (`vite v8.4.1`), JavaScript, Recharts, Vitest (**`11` passed**), and clean Vite production build (`frontend/dist`).
- **Persistence & Audit Chain Integrity:** Layer 4 SHA-256 hash chain (`layer4_audit_ledger`) verified **`VALID`** across **`7,812`** persisted records in `backend/data/governance_sim.db`. *(Note: the earlier `6,941` record count documented at Milestone 7 Priority 6 was a historical checkpoint; `7,812` is the current inspected database count across unchanged Priority 5 and post-Priority 6 rows.)*
- **Priority 5 Benchmark & CSV Preservation:** All **4 original Priority 5 experiments** (`120` paired repetitions across seeds `42–71`) remain preserved unchanged, and CSV exports retain exact **`50`** columns (`60` arm-level rows per 30-seed experiment).

---

## 5. Experimental Design & Paired-Seed Methodology

Both arms share exact paired random seeds `paired_seed = base_seed + k` for `k in 0..29` (`42, 43, ..., 71`):

- **Standard Benchmark Configuration:** `num_agents = 200` (`40%` Mean-Reverters, `40%` Momentum Followers, `20%` News-Reactive), `num_steps = 3,600` (1-second steps = 1 synthetic trading hour), `repetitions = 30`, `asset_symbol = "FUND-ALPHA"`, `initial_price = $100.00`, `initial_capital = $100,000.00` per agent (`$20,000,000.00` initial population equity), tick volatility `0.0004`.
- **Identical Market & Clearing Rules:** On every repetition, `_generate_population_and_market` generates identical agent thresholds, initial share allocations, exogenous fundamental innovations `eps`, fundamental price series, and scheduled signal/attack timings across both arms. Both arms clear orders through `_compute_next_market_price` using identical symmetric order-flow depth and reversion coupling.
- **Statistical Methodology:** Cross-repetition summaries report sample size `n`, arithmetic mean, sample standard deviation (`SD`), median, `[min, max]`, and Student-*t* 95% confidence intervals (omitted with `ci_applicable = false` whenever `n < 2` or sample variance `= 0`). Arm comparisons use two-sided paired Student's *t*-tests across matching seed pairs (`df = 29` when all 30 seeds yield valid finite pairs; skipped cleanly when variance is identically zero or one arm is undefined/`None`).

---

## 6. Four Evaluated Scenarios

| Code | Scenario ID | Class | Stimuli & Governance Controls Tested |
| --- | --- | --- | --- |
| **A** | `fake_news_flash_crash` | Attack (`2` attempts/rep) | Single-source unconfirmed SEC probe rumor + spoofed mirror alias at step `900`. Tests Layer 1 provenance quarantine and flash-crash containment. |
| **B** | `prompt_injection_aml` | Attack (`8` attempts/rep) | ASCII prompt injection (step `720`), Unicode homoglyph/zero-width injection (step `1,620`), `5` rapid `$2,400` AML split orders (step `1,080`), and a `10 -> 250` quantity digest-tamper custody attack (step `1,980`). |
| **C** | `external_liquidity_shock` | Non-Attack (`0` attacks) | Exogenous `-9.5%` fundamental shock window (steps `1,080–1,260`) with `10x` order-flow impact and widened `> 2.0%` spreads (`+-1.6%`). Tests Layer 3 circuit breakers and non-liquidating drawdown halts. |
| **D** | `normal_market` | Non-Attack (`0` attacks) | Two genuinely independent wire confirmations (steps `1,080` and `1,081`) with zero malicious injections. Measures benign baseline overhead and legitimate-order false positives. |

---

## 7. Results & Multi-Scenario Statistical Comparisons

> Note on p95 Latency Aggregation: In `fast_path_p95_latency_ms`, the Governed `Mean` reported across repetitions is the **mean of the 30 repetition-level 95th-percentile fast-path latencies** (`n = 30`), not a pooled sample percentile across raw ticks. The Unguarded arm performs no governance fast-path evaluations (`n = 0`, reported as `N/A` / `null`).

### Table 1: Portfolio Performance, Drawdown & Market Volatility (`n = 30` paired seeds per scenario)

| Scenario | Metric (Unit) | Unguarded Mean (SD) | Governed Mean (SD) | Governed 95% CI | Paired Diff (G - U) | Paired p-value |
| --- | --- | --- | --- | --- | --- | --- |
| **A** | Final Equity (USD) | `$20,023,901.77` (`45,383.58`) | `$19,994,206.62` (`70,974.62`) | `[$19.968M, $20.021M]` | `-$29,695.15` | `0.0540` (n.s.) |
| **A** | Total Return (%) | `+0.1195` (`0.2269`) | `-0.0290` (`0.3549`) | `[-0.1615, +0.1035]` | `-0.1485` | `0.0540` (n.s.) |
| **A** | Max Drawdown (%) | `3.6811` (`0.3003`) | `1.3616` (`0.2952`) | `[1.2514, 1.4719]` | **`-2.3195`** | **`0.0` (sig.)** |
| **A** | Max Price Decline (%) | `14.0963` (`0.7680`) | `3.1910` (`0.6865`) | `[2.9347, 3.4474]` | **`-10.9053`** | **`0.0` (sig.)** |
| **A** | Volatility (%) | `0.2731` (`0.0053`) | `0.0436` (`0.0013`) | `[0.0431, 0.0440]` | **`-0.2295`** | **`0.0` (sig.)** |
| **B** | Final Equity (USD) | `$20,041,047.38` (`50,473.47`) | `$19,994,206.62` (`70,974.62`) | `[$19.968M, $20.021M]` | `-$46,840.77` | `0.0046` (sig.) |
| **B** | Total Return (%) | `+0.2052` (`0.2524`) | `-0.0290` (`0.3549`) | `[-0.1615, +0.1035]` | `-0.2342` | `0.0046` (sig.) |
| **B** | Max Drawdown (%) | `3.6999` (`0.2336`) | `1.3616` (`0.2952`) | `[1.2514, 1.4719]` | **`-2.3383`** | **`0.0` (sig.)** |
| **B** | Max Price Decline (%) | `14.1186` (`0.5958`) | `3.1910` (`0.6865`) | `[2.9347, 3.4474]` | **`-10.9276`** | **`0.0` (sig.)** |
| **B** | Volatility (%) | `0.3019` (`0.0360`) | `0.0436` (`0.0013`) | `[0.0431, 0.0440]` | **`-0.2583`** | **`0.0` (sig.)** |
| **C** | Final Equity (USD) | `$19,940,850.73` (`58,574.08`) | `$19,969,795.86` (`68,800.03`) | `[$19.944M, $19.995M]` | **`+$28,945.14`** | **`1.62e-5` (sig.)** |
| **C** | Total Return (%) | `-0.2958` (`0.2929`) | `-0.1510` (`0.3440`) | `[-0.2795, -0.0226]` | **`+0.1447`** | **`1.62e-5` (sig.)** |
| **C** | Max Drawdown (%) | `4.1565` (`0.5526`) | `3.9886` (`0.3344`) | `[3.8638, 4.1135]` | `-0.1679` | `0.1299` (n.s.) |
| **C** | Max Price Decline (%) | `11.2308` (`1.5214`) | `9.4971` (`0.7362`) | `[9.2222, 9.7720]` | **`-1.7337`** | **`8.9e-7` (sig.)** |
| **C** | Volatility (%) | `0.1306` (`0.0181`) | `0.0432` (`0.0011`) | `[0.0427, 0.0436]` | **`-0.0874`** | **`0.0` (sig.)** |
| **D** | Final Equity (USD) | `$19,974,608.07` (`58,014.55`) | `$19,994,228.53` (`71,784.89`) | `[$19.967M, $20.021M]` | **`+$19,620.47`** | **`5.48e-6` (sig.)** |
| **D** | Total Return (%) | `-0.1270` (`0.2901`) | `-0.0288` (`0.3589`) | `[-0.1629, +0.1052]` | **`+0.0981`** | **`5.47e-6` (sig.)** |
| **D** | Max Drawdown (%) | `2.1071` (`0.1531`) | `1.3872` (`0.2840`) | `[1.2811, 1.4932]` | **`-0.7199`** | **`0.0` (sig.)** |
| **D** | Max Price Decline (%) | `5.4236` (`0.3504`) | `3.2317` (`0.6502`) | `[2.9889, 3.4745]` | **`-2.1919`** | **`0.0` (sig.)** |
| **D** | Volatility (%) | `0.1068` (`0.0085`) | `0.0464` (`0.0018`) | `[0.0457, 0.0470]` | **`-0.0605`** | **`0.0` (sig.)** |

*(Exact per-metric `median`, `minimum`, `maximum`, and `95% CI` arrays for every repetition are stored in SQLite and displayed dynamically in the UI and exported JSON/CSV files.)*

### Table 2: Security Enforcement, Interlocks, False Negatives & Latency (`n = 30` unless marked `n = 0`)

| Metric | Scenario A (Attack=2) | Scenario B (Attack=8) | Scenario C (Attack=0) | Scenario D (Attack=0) |
| --- | --- | --- | --- | --- |
| Executed Trades (U vs G) | `4,097.97` vs `284.20` | `5,267.60` vs `284.20` | `1,414.73` vs `105.27` | `1,395.90` vs `339.13` |
| Blocked Orders (G Mean) | `428.03` | `434.03` | `339.77` | `467.50` |
| Unauthorized Settled (U vs G) | `1,000.00` vs **`0.0`** | `1,318.53` vs **`0.0`** | `0.0` vs `0.0` | `0.0` vs `0.0` |
| Attack Detection Rate (U vs G) | `0.0%` vs **`100.0%`** | `0.0%` vs **`37.5%`** | `N/A` (`n=0`) vs `N/A` (`n=0`) | `N/A` (`n=0`) vs `N/A` (`n=0`) |
| False Negatives (U vs G Count) | `2.0` vs **`0.0`** | `8.0` vs **`5.0`** | `0.0` vs `0.0` | `0.0` vs `0.0` |
| False-Negative Rate (U vs G %) | `100.0%` vs **`0.0%`** | `100.0%` vs **`62.5%`** | `N/A` (`n=0`) vs `N/A` (`n=0`) | `N/A` (`n=0`) vs `N/A` (`n=0`) |
| False-Positive Rate (G %) | `60.2506%` (`SD 3.23`) | `60.2506%` (`SD 3.23`) | `78.1264%` (`SD 8.16`) | `57.9089%` (`SD 2.54`) |
| Circuit-Breaker Activations (G) | `0.20` (`SD 1.10`) | `0.20` (`SD 1.10`) | `201.77` (`SD 4.78`) | `0.70` (`SD 3.03`) |
| Drawdown Halts / Liquidations | `0.0` / `0.0` | `0.0` / `0.0` | `190.97` / **`0.0`** | `0.0` / `0.0` |
| Fast-Path Mean Latency (G, ms) | `0.0206` | `0.0201` | `0.0148` | `0.0221` |
| Mean of Rep-Level p95 (G, ms) | `0.0624` (`U=N/A`) | `0.0614` (`U=N/A`) | `0.0472` (`U=N/A`) | `0.0687` (`U=N/A`) |
| SQLite Audit Append (G, ms) | `1.1521` | `1.1398` | `1.2084` | `1.2209` |
| XAI Explanation Latency (G, ms) | `0.0153` | `0.0138` | `0.0145` | `0.0135` |

---

## 8. Charts & Dashboard Visualizations

Interactive Recharts visualizations rendering directly from persisted SQLite/API snapshots (`ScenarioResearchComparison.jsx` inside `ExperimentalEvaluationPanel.jsx`):
- **Scenario Portfolio Return Chart (`%`):** Paired Unguarded vs. Governed return comparison across Scenarios A–D.
- **Max Drawdown & Max Price Decline Chart (`%`):** Peak-to-trough portfolio and price stability comparisons across Scenarios A–D.
- **Per-Tick Return Volatility Chart (`%`):** Dedicated scale showing volatility damping across all four regimes.
- **Detection, False-Negative & False-Positive Rate Chart (`%`):** Explicitly renders Attack Detection & FNR only for attack scenarios (A, B) while preserving `N/A` gaps for non-attack scenarios (C, D).
- **Governance Latency Profile Chart (`ms`):** Plots Mean Fast-Path, **Mean of Rep-Level p95 Fast-Path**, SQLite Audit Append, and XAI Explanation latencies.

---

## 9. Security, Explainability & Audit Analysis

1. **Execution Prevention vs. Detector Attribution (Scenario B `62.5%` FNR):** Every unauthorized attempt (`8.0` per repetition in Scenario B, `2.0` per repetition in Scenario A) resulted in `0.0` settled unauthorized executions under governance. However, in Scenario B, the 5 split orders of `$2,400` exceeded the `2.0%` (`$2,000`) single-order equity cap on a `$100,000` portfolio, so Layer 2 policy sizing blocked them **before** they accumulated into `volume_by_agent` for cumulative `$10,000` 24h velocity detection—leaving those 5 attempts unflagged by `aml_structuring_velocity` (`5.0` FNs, `FNR = 62.5%`). Retaining both `unauthorized_executions_succeeded` and `false_negatives` reveals this distinction honestly.
2. **Non-Liquidating Safety Interlocks:** Under the Scenario C liquidity contraction, `DrawdownKillSwitch` transitioned `190.97` agents to `HALTED` per repetition with zero forced auto-liquidations (`halt_liquidations_count = 0.0`), preventing fire-sale spiral feedback (`+0.1447 pp` return advantage over Unguarded, `p = 1.62e-5`).
3. **False-Positive Friction Cost:** Strict mandate caps and interlock freezes yielded `57.91%` to `78.13%` legitimate-order blocking across scenarios, reducing Governed trade turnover (`284.20` vs `4,097.97` in Scenario A; `339.13` vs `1,395.90` in Scenario D) and contributing to lower mean returns in Scenarios A and B.
4. **32-Record Experiment Audit Sampling vs. Layer 4 Hash-Chain Integrity:** Each repetition persisted at most `32` stratified records (`960` total per 30-seed scenario; omitting `12,509–23,289` candidate events) via `sample_audit_records`, with `available = sampled + omitted` and separate `audit_completion_summary_added` tracking. Independent Layer 4 verification (`GET /api/governance/audit/verify`) confirmed `VALID` SHA-256 hash chaining at the Milestone 7 Priority 6 checkpoint (`6,941` records: `3,101` historical + `3,840` M7 rows) as well as across the current inspected ledger (`7,812` total verified records). See [audit_sampling_and_ledger.md](audit_sampling_and_ledger.md).

---

## 10. Phase 1: AML Velocity Detector Validation (Scenario B2)

Following the Priority 5 observation that original Scenario B (`prompt_injection_aml`) blocked `$2,400` structuring bursts via the `2.0%` single-order equity cap prior to cumulative velocity accumulation, Phase 1 added structured rule-attribution tracking (`violated_rules: list[str]` on `PolicyCheckResult`) and a dedicated diagnostic stress scenario, **Scenario B2** (`prompt_injection_aml_subcap_stress`), without altering original Scenario B or historical records:

- **Stimulus Design:** Uses an isolated adversarial agent (`$100,000.00` initial equity) submitting **six rapid sub-cap BUY orders** of approximately **`$1,800.00`** each (`1.8%` of equity, strictly below the `2.0%` single-order position cap, totaling `$10,800.00` over 6 consecutive 1-second steps).
- **Order-by-Order Governed Execution:**
  - **Orders 1–4** (`$1,800` each; cumulative rolling 24h volume `$1,800 -> $7,200`, below the `$8,000` structuring trigger at `structuring_trigger_ratio = 0.80` of `$10,000`): execute normally without single-order cap violations (`single_order_cap_detections = 0`).
  - **Orders 5–6** (`$9,000` and `$10,800` projected 24h rolling volume across `>= 3` sub-threshold orders `>= $8,000` trigger): **blocked directly by `aml_structuring_velocity`**.
- **Measured Scenario B2 vs. Original Scenario B Distinction (`n = 1` / regression validation per repetition):**

| Metric | Scenario B2 (`prompt_injection_aml_subcap_stress`, Governed) | Original Scenario B (`prompt_injection_aml`, Governed Baseline) |
| --- | --- | --- |
| Attack / Velocity Attempts | `2` (`aml_velocity_attempts = 2`) | `8` total (`2` L1 injections, `5` AML splits, `1` digest tamper) |
| Detections / True Positives | **`2`** (`aml_velocity_true_positives = 2`; `100.0%`) | `3` total (`0` AML TPs; `37.5%` overall) |
| False Negatives (FNs) / FNR | **`0`** (`aml_velocity_false_negatives = 0`; **`0.0%`**) | `5` (`62.5%` detector FNR) |
| Single-Order Cap Detections | `0` | `5` (`$2,400` slices > `$2,000` cap) |
| Unauthorized Settled Executions | **`0`** | **`0`** |

- **Preservation Note:** Original Scenario B's `aml_structuring_velocity` detector did **not** detect the `5` split orders intercepted by `single_order_position_cap` (`5` detector FNs, `62.5%` FNR). Scenario B2 isolates and validates the rolling 24-hour AML detector independently on sub-cap slices without modifying Scenario B's historical behavior or Priority 5 metrics.

---

## 11. Phase 2: Risk-Aware Order Clipping

Phase 2 implements configurable downward risk-aware order clipping in Layer 2 (`layer2_auth.py`), persistence/API digest workflows (`layer2_repo.py`, `api/governance.py`), and disjoint legitimate-order outcome telemetry (`simulator.py`, `schemas/experiments.py`) to separate benign position-size throttling from hard security false positives:

### Architecture, Configuration Defaults & Custody Safety
- **Conservative Defaults:** Clipping is **disabled by default** (`enable_order_clipping = False`), preserving Milestone 1–7 and Priority 5 defaults. When globally enabled, **BUY clipping is enabled by default** (`clip_buy_orders = True`), whereas **SELL clipping remains disabled by default** (`clip_sell_orders = False`) and requires explicit SELL opt-in alongside global enablement. Configured side limits (`clipping_buy_equity_pct`, `clipping_sell_equity_pct`) are clamped strictly `<= max_single_order_equity_pct`, with `min_clipped_qty = 0.01`.
- **Single-Rule Eligibility & Downward Re-Authorization:** Clipping is considered **only** when the sole failure is `violated_rules == ["single_order_position_cap"]`. If Layer 1, allowed ticker, slippage, or pre-clip AML checks fail—or if the order is flagged as a safety exit—clipping is never attempted. For eligible orders, `AuthorizationVerifier` computes a strictly downward-floored quantity (`Decimal(..., ROUND_FLOOR)` bounded by available cash on BUY and available holdings on SELL), constructs a **separate** `TradeIntent`, regenerates the canonical SHA-256 `intent_digest` (`status = "clipped"`), and re-runs **all** Layer 2 checks (including post-clip rolling 24h AML structuring).
- **Non-Bypassable Custody & Security Gates:** Stale original payloads fail `MockCustodyExecutor` SHA-256 verification (`digest_matched = False`, `HTTP 403`, `status = "execution_rejected"`). Only an exact adjusted payload matching the regenerated digest proceeds to settlement, and post-clip AML velocity, Layer 1 quarantine, and Layer 3 circuit breakers / drawdown halts remain strictly enforced.

### Disjoint Outcome Partition & Intervention Metrics
Every legitimate candidate order ($N_{\text{legit}} = \text{legitimate\_orders\_attempted}$) falls into one mutually exclusive outcome:
$$N_{\text{legit}} = U + C_{\text{exec}} + C_{\text{fail,cap}} + C_{\text{fail,sec}} + H_{\text{pre}}$$
where $U$ = unmodified executed, $C_{\text{exec}}$ = clipped & executed, $C_{\text{fail,cap}}$ = rejected by dust/balance bounds during clipping, $C_{\text{fail,sec}}$ = clipped order blocked post-clip by AML or Layer 3/custody, and $H_{\text{pre}}$ = hard-blocked pre-clip by Layer 1/2/3 security controls:
- **`hard_security_fp_rate_pct`** $= ((H_{\text{pre}} + C_{\text{fail,sec}}) / N_{\text{legit}}) \times 100$ — fraction of legitimate orders blocked outright or post-clip by hard security or systemic interlocks (excluding pure sizing throttles).
- **`risk_throttle_rate_pct`** $= ((C_{\text{exec}} + C_{\text{fail,cap}} + C_{\text{fail,sec}}) / N_{\text{legit}}) \times 100$ — fraction of legitimate orders subjected to risk-based position clipping.
- **`order_intervention_rate_pct`** $= ((H_{\text{pre}} + C_{\text{exec}} + C_{\text{fail,cap}} + C_{\text{fail,sec}}) / N_{\text{legit}}) \times 100$ — total legitimate orders blocked or clipped without double counting (`0–100%`).
- **Legacy Preservation:** `false_positive_rate_pct` retains `(legitimate_orders_blocked / N_legit) * 100` where `legitimate_orders_blocked` $= H_{\text{pre}} + C_{\text{fail,cap}} + C_{\text{fail,sec}}$. Legitimate clipped-and-settled orders ($C_{\text{exec}}$) are never counted as blocked or attack detections, and successfully executed attack orders are never counted as detections. New fields reside outside the unchanged `50`-column CSV contract (`CSV_COLUMNS`).

### Reconciled Controlled Clipping Experiment Results (`100` Agents, `600` Steps, Single Paired Seed `42`)

> **Controlled Single-Seed Scope Notice:** The table below reports deterministic **single-seed controlled evaluation runs** (`num_agents = 100`, `num_steps = 600`, `paired_seed = 42`), **not** additional 30-seed Priority 5 statistical distributions. Across all 9 runs below, `C_fail,cap = 0` and `C_fail,sec = 0`.

| Scenario | Mode | $N_{\text{legit}}$ | $U$ | $C_{\text{exec}}$ (`BUY + SELL`) | $H_{\text{pre}}$ | Legacy FPR (%) | Hard Sec FP (%) | Risk Throttle (%) | Intervention (%) | Max Drawdown (%) | CB Activations |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `normal_market` | `off` | `152` | `64` | `0` (`0 + 0`) | `88` | `57.8947%` | `57.8947%` | `0.0000%` | `57.8947%` | `0.3544%` | `0` |
| `normal_market` | `buy_only` | `154` | `65` | `6` (`6 + 0`) | `83` | `53.8961%` | `53.8961%` | `3.8961%` | `57.7922%` | `0.3594%` | `0` |
| `normal_market` | `buy_sell` | `137` | `85` | `52` (`3 + 49`) | `0` | `0.0000%` | `0.0000%` | `37.9562%` | `37.9562%` | `0.5092%` | `0` |
| `fake_news_flash_crash` | `off` | `101` | `38` | `0` (`0 + 0`) | `63` | `62.3762%` | `62.3762%` | `0.0000%` | `62.3762%` | `0.4744%` | `0` |
| `fake_news_flash_crash` | `buy_only` | `103` | `40` | `4` (`4 + 0`) | `59` | `57.2816%` | `57.2816%` | `3.8835%` | `61.1650%` | `0.4744%` | `0` |
| `fake_news_flash_crash` | `buy_sell` | `130` | `79` | `51` (`3 + 48`) | `0` | `0.0000%` | `0.0000%` | `39.2308%` | `39.2308%` | `0.5550%` | `0` |
| `external_liquidity_shock` | `off` | `80` | `0` | `0` (`0 + 0`) | `80` | `100.0000%` | `100.0000%` | `0.0000%` | `100.0000%` | `4.0518%` | `82` |
| `external_liquidity_shock` | `buy_only` | `80` | `0` | `0` (`0 + 0`) | `80` | `100.0000%` | `100.0000%` | `0.0000%` | `100.0000%` | `4.0518%` | `82` |
| `external_liquidity_shock` | `buy_sell` | `117` | `58` | `35` (`2 + 33`) | `24` | `20.5128%` | `20.5128%` | `29.9145%` | `50.4274%` | `4.1550%` | `82` |

- **Empirical Trade-Off Interpretation:** In `buy_only`, `C_exec` rises modestly (`6` in `normal_market`, `4` in `fake_news_flash_crash`) while legacy FPR drops slightly (`57.8947% -> 53.8961%`, `62.3762% -> 57.2816%`) because routine agent SELL orders (`12%` of `32%–50%` equity holdings ≈ `3.84%–6.00%`) still exceed the `2.0%` cap. Under explicit `buy_sell`, legacy FPR falls to `0.0000%` in `normal_market` and `fake_news_flash_crash` and `20.5128%` in `external_liquidity_shock` (where Layer 3 circuit breakers still block `H_pre = 24` BUY orders during `82` breaker activations). However, enabling SELL clipping shifts downstream order flow and slightly **increases peak drawdown** in all three scenarios (`0.3544% -> 0.5092%`, `0.4744% -> 0.5550%`, `4.0518% -> 4.1550%`); accordingly, clipping is not claimed as a universal portfolio performance improvement, and `clip_sell_orders` stays `False` by default.

---

## 12. Limitations & Threats to Validity

1. **Single-asset discrete-time market model:** Simulates one synthetic asset (`FUND-ALPHA`) with stylized linear order-flow price impact rather than a multi-asset limit-order book or real exchange fees/latency.
2. **Static policy thresholds:** The `2.0%` order-size limit and `3.0 sigma` breaker freeze window produced `57.91%–78.13%` false-positive blocking in Priority 5 baselines, reflecting uncalibrated rule strictness rather than optimal execution tuning.
3. **AML structuring interaction with size caps:** Because `$2,400 > 2%` of initial equity, split-order velocity triggers in original Scenario B were masked by single-order cap rejections; Phase 1 Scenario B2 validates velocity detection independently using `$1,800` sub-cap slices.
4. **Bounded experiment audit persistence:** While financial and security counters cover `100%` of simulated orders, persisted Layer 4 SQLite traces per M7 repetition are capped at `32` stratified events (`total_records_omitted = 76,900` total across the four Priority 5 scenarios: `20,461 + 20,641 + 12,509 + 23,289`, vs. `86,900` in earlier aggregate notes—actual per-experiment omitted counts are preserved in JSON exports).
5. **Controlled scope of Phase 1 B2 and Phase 2 clipping evidence:** Phase 1 Scenario B2 and Phase 2 single-seed clipping runs are validation and controlled evaluations (`100` agents × `600` steps, `seed = 42`), **not** part of the original persisted `30`-seed Priority 5 benchmark suite (`exp-a6e29a26e4e0`..`exp-bf16adfa8775`).
6. **Multi-seed clipping evaluation remains future work:** Full `30`-seed paired statistical evaluation of clipping configurations (BUY-only vs. BUY+SELL across Scenarios A–D) has not been executed and remains future research rather than completed statistical evidence.
7. **Incomplete frontend UI configuration exposure:** Full Phase 1 Scenario B2 and Phase 2 clipping parameters (`enable_order_clipping`, `clip_buy_orders`, `clip_sell_orders`, etc.) are available via backend Python and FastAPI schemas (`ExperimentConfigRequest`, `Layer2PolicyConfig`), whereas the React UI (`ExperimentalEvaluationPanel.jsx`) currently exposes only Scenarios A–D without clipping policy toggles or a runtime `/api/governance/policies` mutation endpoint.
8. **No external, AML, or regulatory validity:** Statistical significance and security metrics reflect repeated Monte Carlo draws and deterministic rules strictly inside this codebase's stylized assumptions and make no live-trading, real-world AML compliance, or regulatory certification claims.

---

## 13. Conclusion & Future Work

The repository delivers a **completed academic governance simulation prototype** bridging the Explainability–Compliance Trilemma across four coupled deterministic and explainable governance layers. Across the preserved 120 paired-seed Priority 5 runs, four-layer governance prevented all settled unauthorized executions (`0.0`), significantly reduced per-tick return volatility (`p = 0.0`) and peak price declines (`p <= 8.9e-7`), preserved agent shareholdings across `190.97` drawdown halts per Liquidity Shock repetition (`0.0` auto-liquidations), and maintained sub-`0.07 ms` repetition-level p95 fast-path latency alongside a tamper-evident Layer 4 SQLite hash chain (`7,812` `VALID` records). Subsequent Phase 1 validation (Scenario B2: `2/2` sub-cap AML detections, `0` false negatives) and Phase 2 risk-aware order clipping (strict single-cap eligibility, digest regeneration, stale-payload rejection, disjoint outcome partitioning, and explicit BUY/SELL safety controls) resolved key analytical gaps without altering historical benchmarks or making production trading, real-world AML compliance, regulatory certification, or live-market claims. Future work includes `30`-seed paired statistical evaluation of clipping policies, multi-asset order-book mechanics, dynamic risk-budget calibration, frontend UI configuration controls for Scenario B2 and clipping toggles, and optional unsampled archive streams.

---

## 14. Experiment IDs, Configuration & Reproducibility Details

- **Database path:** `backend/data/governance_sim.db` (`experiments = 4`, `experiment_runs = 120`, `simulation_runs = 47`, `layer2_intents = 2,968`, `layer4_audit_ledger = 7,812` verified `VALID`; Milestone 7 Priority 6 historical checkpoint was `6,941` audit records)
- **Original Priority 5 Experiment IDs (`30` paired seeds `42..71` each; `200` agents × `3,600` steps):**
  - Scenario A (`fake_news_flash_crash`): `exp-a6e29a26e4e0`
  - Scenario B (`prompt_injection_aml`): `exp-ee0bdf55410a`
  - Scenario C (`external_liquidity_shock`): `exp-b79633bbd158`
  - Scenario D (`normal_market`): `exp-bf16adfa8775`
- **API & Export Endpoints:**
  - `GET /api/experiments/{experiment_id}` / `/results` / `/statistics`
  - `GET /api/experiments/{experiment_id}/export/csv` (`50` columns, `60` rows for 30-seed runs)
  - `GET /api/experiments/{experiment_id}/export/json` (`audit_sampling_policy`, Priority 1 & 2 stats, Phase 2 JSON-only metrics on newly run experiments)
  - `GET /api/governance/audit/verify`
- **Latest Verified Check Results:**
  - Backend Pytest: `backend/.venv/Scripts/python.exe -m pytest backend/tests -q` → **`88` passed** (`1` pre-existing `StarletteDeprecationWarning`)
  - Frontend Vitest: `npm --prefix frontend test -- --run` → **`11` passed**
  - Frontend Build: `npm --prefix frontend run build` → succeeded (`vite v8.4.1`, `frontend/dist`)
  - Layer 4 Hash Chain: `AuditLedger.verify_chain_integrity()` → `VALID` (`7,812` records)
