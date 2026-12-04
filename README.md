# Governing Autonomous Market Agents

Academic research simulation for the project:

> **"Governing Autonomous Market Agents: Bridging the Explainability–Compliance Trilemma with Out-of-Model Safety Interlocks and Cross-Layer Authorization."**

> **Disclaimer:** This software is strictly an academic research simulation prototype. It does not connect to real brokers, execute real financial transactions, certify real-world AML compliance, or provide legal or regulatory certification.

## Tech Stack

- **Backend:** Python 3.11+ (tested on 3.13.17), FastAPI, Pydantic v2, Pydantic Settings, SQLite (WAL mode + triggers), Pytest
- **Frontend:** React.js + Vite (`v8.4.1`), JavaScript, Recharts, Vitest

## Project Structure

```text
├── .env.example              # Safe template for AMG_* runtime settings
├── backend/
│   ├── app/
│   │   ├── api/              # FastAPI endpoints (health, simulation, governance, experiments)
│   │   ├── db/               # SQLite schema, triggers, and repositories
│   │   ├── schemas/          # Strict Pydantic v2 request/response schemas
│   │   ├── market/           # Discrete-time simulated market & metrics engine
│   │   ├── agents/           # Unguarded baseline & governed agent implementations
│   │   ├── governance/       # Four-layer governance engine (L1–L4, clipping, audit)
│   │   └── experiments/      # Paired-seed M7 simulator, statistics & CSV/JSON exporters
│   ├── data/                 # Local SQLite database directory (ignored by Git)
│   ├── pyproject.toml
│   ├── requirements.txt
│   └── tests/                # Pytest suite (Milestones 1–7, Phase 1 B2, Phase 2 clipping)
├── docs/
│   ├── FINAL_RESEARCH_REPORT.md
│   └── audit_sampling_and_ledger.md
└── frontend/
    ├── package.json
    ├── vite.config.js
    └── src/
        ├── api/              # Backend REST API client
        ├── components/       # Dashboard panels (L1–L4, simulations, M7 experiments)
        └── tests/            # Vitest integration suite
```

## Setup & Local Execution

### 1. Environment Configuration (Optional, Required for Layer 3 Agent Reset)

Copy `.env.example` to `.env` if overriding defaults or testing `POST /api/governance/interlocks/reset`:

- `AMG_LAYER3_RESET_AUTH_TOKEN` defaults to unconfigured (`None`), causing agent reset requests to fail closed (`HTTP 403`) until explicitly set locally (minimum 4 characters, e.g., in `.env` or shell environment).
- Never commit `.env` or real tokens; the frontend reset form intentionally starts blank and requires explicit operator entry.

### 2. Backend Setup & Server Start

**Windows (PowerShell):**
```powershell
python -m venv backend\.venv
backend\.venv\Scripts\pip install -r backend\requirements.txt
backend\.venv\Scripts\uvicorn app.main:app --app-dir backend --reload --port 8000
```

**macOS / Linux:**
```bash
python3 -m venv backend/.venv
source backend/.venv/bin/activate
pip install -r backend/requirements.txt
uvicorn app.main:app --app-dir backend --reload --port 8000
```

### 3. Frontend Setup & Dev Server

**Windows / macOS / Linux:**
```bash
cd frontend
npm install
npm run dev
```

## Running Tests & Production Build

**Backend (Pytest — isolated temporary SQLite databases):**
- Windows: `backend\.venv\Scripts\python.exe -m pytest backend\tests`
- macOS / Linux: `backend/.venv/bin/python -m pytest backend/tests`

**Frontend (Vitest & Vite production bundle):**
```bash
npm --prefix frontend test -- --run
npm --prefix frontend run build
```

## Research Documentation

- [Final Multi-Scenario Research Report](docs/FINAL_RESEARCH_REPORT.md) — Academic report covering Milestones 1–7 Priority 5 paired-seed evaluations (`exp-a6e29a26e4e0`, `exp-ee0bdf55410a`, `exp-b79633bbd158`, `exp-bf16adfa8775`; `200` agents × `3,600` steps × `30` paired seeds `42–71`), **Phase 1 AML Velocity Detector Validation (Scenario B2)**, **Phase 2 Risk-Aware Order Clipping** controlled evaluations and intervention metrics, `50`-column CSV / JSON export preservation, and explicit academic limitations.
- [Experiment Audit Sampling & Layer 4 Ledger Integrity](docs/audit_sampling_and_ledger.md) — Explains the deterministic 32-record per-repetition stratified sampling cap, explicit sampling metadata (`available`, `sampled`, `omitted`), synthetic completion-summary distinction, and Layer 4 SHA-256 hash-chain verification.
