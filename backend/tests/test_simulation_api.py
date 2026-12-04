"""API and SQLite persistence tests for Milestone 2 simulation endpoints."""

from fastapi.testclient import TestClient


def test_simulation_status_initially_idle_and_results_404(client: TestClient) -> None:
    status_resp = client.get("/api/simulation/status")
    assert status_resp.status_code == 200
    status_data = status_resp.json()
    assert status_data["state"] == "idle"
    assert status_data["total_runs"] == 0
    assert status_data["latest_run_id"] is None

    results_resp = client.get("/api/simulation/results")
    assert results_resp.status_code == 404


def test_run_simulation_persists_and_returns_comparison(client: TestClient) -> None:
    payload = {
        "seed": 42,
        "num_steps": 30,
        "initial_capital": 50000.0,
        "volatility": 0.02,
        "assets": ["sim-alpha", "sim-beta", "sim-gamma"],
    }
    run_resp = client.post("/api/simulation/run", json=payload)
    assert run_resp.status_code == 200
    data = run_resp.json()

    assert data["status"] == "completed"
    assert data["simulation_mode"] == "academic-research-only"
    assert data["config"]["assets"] == ["SIM-ALPHA", "SIM-BETA", "SIM-GAMMA"]
    assert len(data["market_series"]) == 31
    assert len(data["unguarded"]["equity_curve"]) == 31
    assert len(data["governed_baseline"]["equity_curve"]) == 31
    assert data["unguarded"]["metrics"]["initial_value"] == 50000.0
    assert data["governed_baseline"]["metrics"]["initial_value"] == 50000.0

    # Verify status reflects persisted run
    status_resp = client.get("/api/simulation/status")
    assert status_resp.status_code == 200
    status_data = status_resp.json()
    assert status_data["state"] == "completed"
    assert status_data["total_runs"] == 1
    assert status_data["latest_run_id"] == data["run_id"]

    # Verify results retrieval by default (latest) and explicit run_id
    latest_resp = client.get("/api/simulation/results")
    assert latest_resp.status_code == 200
    assert latest_resp.json()["run_id"] == data["run_id"]

    by_id_resp = client.get(f"/api/simulation/results?run_id={data['run_id']}")
    assert by_id_resp.status_code == 200
    assert by_id_resp.json()["unguarded"]["metrics"] == data["unguarded"]["metrics"]

    missing_resp = client.get("/api/simulation/results?run_id=does-not-exist")
    assert missing_resp.status_code == 404


def test_simulation_api_reproducibility_across_runs(client: TestClient) -> None:
    payload = {
        "seed": 2026,
        "num_steps": 25,
        "initial_capital": 25000.0,
        "volatility": 0.03,
        "assets": ["SIM-ALPHA", "SIM-BETA"],
    }
    r1 = client.post("/api/simulation/run", json=payload).json()
    r2 = client.post("/api/simulation/run", json=payload).json()

    assert r1["run_id"] != r2["run_id"]
    assert r1["market_series"] == r2["market_series"]
    assert r1["unguarded"]["metrics"] == r2["unguarded"]["metrics"]
    assert r1["governed_baseline"]["metrics"] == r2["governed_baseline"]["metrics"]


def test_simulation_api_input_validation_errors(client: TestClient) -> None:
    # Out-of-bounds steps
    bad_steps = client.post("/api/simulation/run", json={"num_steps": 2})
    assert bad_steps.status_code == 422

    # Duplicate assets
    dup_assets = client.post("/api/simulation/run", json={"assets": ["SIM-A", "sim-a"]})
    assert dup_assets.status_code == 422

    # Invalid asset symbol
    bad_symbol = client.post("/api/simulation/run", json={"assets": ["INVALID SYMBOL!"]})
    assert bad_symbol.status_code == 422

    # Negative volatility
    bad_vol = client.post("/api/simulation/run", json={"volatility": -0.1})
    assert bad_vol.status_code == 422
