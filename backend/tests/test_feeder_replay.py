from fastapi.testclient import TestClient
import pytest

from app.main import app
from app.services import feeder_replay


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(feeder_replay, "HISTORICAL_CSV", tmp_path / "grid.csv")
    feeder_replay._run_replay.cache_clear()
    yield TestClient(app)
    feeder_replay._run_replay.cache_clear()


def test_comparison_accounts_for_same_charging_energy(client):
    data = client.get("/api/v1/coordination/replay").json()
    comparison = data["comparison"]
    independent = comparison["independent"]["metrics"]
    coordinated = comparison["coordinated"]["metrics"]
    assert data["carbon"]["type"] == "SYNTHETIC"
    assert independent["peak_kw"] == 50
    assert independent["capacity_violations"] == 2
    assert coordinated["peak_kw"] == 18
    assert coordinated["capacity_violations"] == 0
    assert independent["total_energy_kwh"] == coordinated["total_energy_kwh"] == data["required_kwh"]
    assert data["recovery"] is None

    contributions = [
        (kw - data["baseline_kw"]) * slot["gco2_per_kwh"] * data["slot_minutes"] / 60_000
        for kw, slot in zip(comparison["asap"]["profile_kw"], data["slots"], strict=True)
    ]
    assert comparison["asap"]["co2_kg"] == pytest.approx(sum(contributions))
    assert coordinated["total_co2_kg"] < comparison["asap"]["co2_kg"]


def test_minimax_and_missed_start_keep_shared_limit(client):
    average = client.get("/api/v1/coordination/replay?fairness=AVG").json()
    minimax = client.get("/api/v1/coordination/replay?fairness=MAX&disruption=true").json()
    assert (minimax["comparison"]["coordinated"]["metrics"]["worst_inconvenience"]
            < average["comparison"]["coordinated"]["metrics"]["worst_inconvenience"])
    recovery = minimax["recovery"]
    assert recovery["version"] == 2
    assert max(recovery["profile_kw"]) <= minimax["capacity_kw"]
    charged = sum(kw - minimax["baseline_kw"] for kw in recovery["profile_kw"]) * minimax["slot_minutes"] / 60
    assert charged == minimax["required_kwh"]
    moved = {change["job_id"]: change for change in recovery["changes"]}
    assert recovery["job_id"] in moved
    assert moved[recovery["job_id"]]["new_start"] >= recovery["timestamp"]
    assert recovery["committed_jobs"]
    assert set(recovery["committed_jobs"]).isdisjoint(moved)


def test_infeasible_deadline_has_a_verified_retest(client):
    data = client.get("/api/v1/coordination/replay?scenario=short-deadline&disruption=true").json()
    assert data["comparison"]["coordinated"]["status"] == "INFEASIBLE"
    assert not data["comparison"]["coordinated"]["aggregate_profile"]
    assert data["comparison"]["solver"] is None
    assert data["recovery"] is None
    assert data["early_departure"] is None
    assert data["diagnostic"]["available_kwh"] < data["required_kwh"]
    assert data["diagnostic"]["retest_status"] in {"FEASIBLE", "OPTIMAL"}


def test_every_bay_can_leave_at_hour_two_with_four_kwh(client):
    response = client.get("/api/v1/coordination/replay")
    assert response.status_code == 200
    replay = response.json()
    departure = replay["early_departure"]
    checkpoint = departure["checkpoint_minutes"] // replay["slot_minutes"]
    assert checkpoint == 4
    assert departure["minimum_kwh"] == 4
    assert len(departure["bays"]) == 6

    plans = {plan["id"]: plan for plan in departure["plans"]}
    for plan in plans.values():
        assert set(plan["charged_kwh_by_bay"]) == set(departure["bays"])
        for trajectory in plan["charged_kwh_by_bay"].values():
            assert len(trajectory) == len(replay["slots"]) + 1
            assert trajectory[0] == 0
            assert trajectory[-1] == 8
            increments = [right - left for left, right in zip(trajectory, trajectory[1:])]
            assert all(increment in {0, 4} for increment in increments)

    guarantee = plans["guaranteed"]
    assert guarantee["status"] == "OPTIMAL"
    trajectories = list(guarantee["charged_kwh_by_bay"].values())
    assert min(trajectory[checkpoint] for trajectory in trajectories) == 4
    for slot, demand in enumerate(guarantee["profile_kw"]):
        charging_kw = 2 * sum(trajectory[slot + 1] - trajectory[slot] for trajectory in trajectories)
        assert demand == replay["baseline_kw"] + charging_kw <= replay["capacity_kw"]
    assert departure["guarantee_extra_co2_kg"] == pytest.approx(
        guarantee["co2_kg"] - departure["pausable_reference_co2_kg"]
    )
    assert departure["guarantee_extra_co2_kg"] > 0


def test_configured_snapshot_has_explicit_provenance_and_requires_coverage(client):
    path = feeder_replay.HISTORICAL_CSV
    header = "timestamp,carbon_intensity_gco2_per_kwh\n"
    path.write_text(header + "2026-12-01T00:00Z,300\n", encoding="utf-8")
    assert client.get("/api/v1/coordination/replay").status_code == 503

    samples = [f"{(feeder_replay.HISTORICAL_START + i * feeder_replay.SLOT).isoformat()},{value}\n"
               for i, value in enumerate(feeder_replay.SYNTHETIC_INTENSITY)]
    path.write_text(header + "".join(samples), encoding="utf-8")
    response = client.get("/api/v1/coordination/replay")
    assert response.status_code == 200
    assert response.json()["carbon"] == {"type": "AVERAGE", "label": "NESO Carbon Intensity API, Great Britain",
                                         "url": feeder_replay.HISTORICAL_URL}
