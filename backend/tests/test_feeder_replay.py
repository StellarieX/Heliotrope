from datetime import timedelta
import hashlib
import json

from fastapi.testclient import TestClient
import pytest

from app.domain.coordination import FairnessMode
from app.main import app
from app.services import feeder_readiness, feeder_replay

NESO_DEC1_ACTUALS = (75, 76, 75, 75, 74, 66, 64, 63, 62, 67, 70, 83)


def _write_snapshot(csv_path, values, *, with_meta: bool = False, sha_override: str | None = None):
    header = "timestamp,carbon_intensity_gco2_per_kwh\n"
    samples = [
        f"{(feeder_replay.HISTORICAL_START + i * feeder_replay.SLOT).isoformat()},{value}\n"
        for i, value in enumerate(values)
    ]
    csv_path.write_text(header + "".join(samples), encoding="utf-8")
    if with_meta:
        sha = sha_override if sha_override is not None else hashlib.sha256(csv_path.read_bytes()).hexdigest()
        meta_path = feeder_replay.historical_meta_path(csv_path)
        meta_path.write_text(
            json.dumps(
                {
                    "source": feeder_replay.HISTORICAL_SOURCE,
                    "url": feeder_replay.HISTORICAL_URL,
                    "date": "2026-12-01",
                    "sha256": sha,
                }
            ),
            encoding="utf-8",
        )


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
    guaranteed = comparison["guaranteed"]["metrics"]
    assert data["carbon"]["type"] == "SYNTHETIC"
    assert data["tariff"]["label"] == feeder_replay.MPERC_TARIFF_LABEL
    assert data["tariff"]["currency"] == "INR"
    assert independent["peak_kw"] == 50
    assert independent["capacity_violations"] == 2
    assert coordinated["peak_kw"] == 18
    assert coordinated["capacity_violations"] == 0
    assert guaranteed["peak_kw"] == 18
    assert guaranteed["capacity_violations"] == 0
    assert (
        independent["total_energy_kwh"]
        == coordinated["total_energy_kwh"]
        == guaranteed["total_energy_kwh"]
        == data["required_kwh"]
    )
    assert data["recovery"] is None

    contributions = [
        (kw - data["baseline_kw"]) * slot["gco2_per_kwh"] * data["slot_minutes"] / 60_000
        for kw, slot in zip(comparison["asap"]["profile_kw"], data["slots"], strict=True)
    ]
    assert comparison["asap"]["co2_kg"] == pytest.approx(sum(contributions))
    assert coordinated["total_co2_kg"] < comparison["asap"]["co2_kg"]
    assert guaranteed["total_co2_kg"] < comparison["asap"]["co2_kg"]

    asap_inr = sum(
        (kw - data["baseline_kw"]) * slot["tariff_inr_per_kwh"] * data["slot_minutes"] / 60
        for kw, slot in zip(comparison["asap"]["profile_kw"], data["slots"], strict=True)
    )
    assert comparison["asap"]["cost_inr"] == pytest.approx(asap_inr)
    assert comparison["costs_inr"]["asap"] == pytest.approx(asap_inr)
    assert comparison["costs_inr"]["guaranteed"] < comparison["costs_inr"]["asap"]
    assert comparison["costs_inr"]["coordinated"] < comparison["costs_inr"]["asap"]


def test_minimax_and_missed_start_keep_shared_limit(client):
    average = client.get("/api/v1/coordination/replay?fairness=AVG").json()
    minimax = client.get("/api/v1/coordination/replay?fairness=MAX&disruption=true").json()
    minimax_worst = minimax["comparison"]["coordinated"]["metrics"]["worst_inconvenience"]
    average_worst = average["comparison"]["coordinated"]["metrics"]["worst_inconvenience"]
    # On symmetric bays AVG is permutation-invariant across optimal slots; MAX
    # guarantees the theoretical minimax bound without relying on AVG tie-breaking.
    assert minimax_worst <= average_worst
    assert minimax_worst == 4000.0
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
    assert data["comparison"]["guaranteed"] is None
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
            # An increment of at most 4 kWh in a 30-min slot guarantees <= 8 kW per bay.
            assert all(2 * increment <= 8 for increment in increments)

    asap = plans["asap"]
    assert asap["at_checkpoint_kwh_by_bay"]["bay-5"] == 0
    assert asap["at_checkpoint_kwh_by_bay"]["bay-6"] == 0
    assert asap["stranded_bays_at_checkpoint"] == 2

    coordinated = plans["coordinated"]
    assert all(value == 0 for value in coordinated["at_checkpoint_kwh_by_bay"].values())
    assert coordinated["stranded_bays_at_checkpoint"] == 6

    guarantee = plans["guaranteed"]
    assert guarantee["status"] == "OPTIMAL"
    assert guarantee["min_kwh_at_checkpoint"] == 4
    assert guarantee["stranded_bays_at_checkpoint"] == 0
    trajectories = list(guarantee["charged_kwh_by_bay"].values())
    assert min(trajectory[checkpoint] for trajectory in trajectories) == 4
    for slot, demand in enumerate(guarantee["profile_kw"]):
        charging_kw = 2 * sum(trajectory[slot + 1] - trajectory[slot] for trajectory in trajectories)
        assert demand == replay["baseline_kw"] + charging_kw <= replay["capacity_kw"]
    assert departure["guarantee_extra_co2_kg"] == pytest.approx(
        guarantee["co2_kg"] - departure["pausable_reference_co2_kg"]
    )
    assert departure["carbon_cost_of_readiness_kg"] == pytest.approx(departure["guarantee_extra_co2_kg"])
    assert departure["guarantee_extra_co2_kg"] > 0
    assert departure["co2_saved_vs_asap_kg"] == pytest.approx(asap["co2_kg"] - guarantee["co2_kg"])
    assert departure["co2_saved_vs_asap_kg"] > 0
    assert departure["cost_saved_vs_asap_inr"] == pytest.approx(asap["cost_inr"] - guarantee["cost_inr"])
    assert departure["cost_saved_vs_asap_inr"] > 0


def test_per_bay_non_overlap_and_eight_kw_guard():
    from app.domain.horizon import SchedulingHorizon

    signal, _ = feeder_replay.replay_signal()
    horizon = SchedulingHorizon.create(signal.start, signal.end, signal.resolution_minutes)
    request = feeder_replay.replay_request(signal, "shared-feeder", FairnessMode.MAX, guarantee=True)
    by_bay: dict[str, dict[str, object]] = {}
    for job in request.jobs:
        stage = job.id.rsplit("-", 1)[-1]
        by_bay.setdefault(job.participant_id or "", {})[stage] = job
    assert len(by_bay) == 6
    for bay_id, stages in by_bay.items():
        assert stages["floor"].deadline_at == signal.start + timedelta(hours=2)
        assert stages["flex"].release_at == signal.start + timedelta(hours=2)
        assert stages["flex"].release_at >= stages["floor"].deadline_at, bay_id

    _, _, merged = feeder_replay.COORDINATOR.coordinate_detailed(request, signal, horizon=horizon)
    with pytest.raises(RuntimeError, match="single-bay limit"):
        feeder_readiness.assert_per_bay_power_limit(
            merged,
            {"bay-1-floor": {2: 8000}, "bay-1-flex": {2: 8000}},
        )


def test_atomic_contiguity_guard_and_guaranteed_missed_start_recovery(client):
    from app.domain.horizon import SchedulingHorizon

    signal, _ = feeder_replay.replay_signal()
    horizon = SchedulingHorizon.create(signal.start, signal.end, signal.resolution_minutes)
    standard_req = feeder_replay.replay_request(signal, "shared-feeder", FairnessMode.MAX, guarantee=False)
    _, _, standard_merged = feeder_replay.COORDINATOR.coordinate_detailed(standard_req, signal, horizon=horizon)
    with pytest.raises(RuntimeError, match="contiguity"):
        feeder_replay._assert_atomic_contiguity(standard_merged, {"bay-1": {1: 8000, 3: 8000}})

    # Synthetic starts at slot 1 under guarantee, so missing slot 1 leaves 4 bay-slots for 5 floors:
    # verify it handles completed jobs cleanly and reports INFEASIBLE without crashing.
    syn_guar = client.get("/api/v1/coordination/replay?guarantee=true&disruption=true")
    assert syn_guar.status_code == 200
    assert syn_guar.json()["recovery"]["status"] == "INFEASIBLE"

    # Historical NESO Dec 1 starts at slot 0, so missed-start recovery succeeds with OPTIMAL.
    _write_snapshot(feeder_replay.HISTORICAL_CSV, NESO_DEC1_ACTUALS, with_meta=True)
    resp = client.get("/api/v1/coordination/replay?guarantee=true&disruption=true")
    assert resp.status_code == 200
    data = resp.json()
    assert data["active_plan"] == "guaranteed"
    recovery = data["recovery"]
    assert recovery["status"] == "OPTIMAL"
    assert recovery["version"] == 2
    assert max(recovery["profile_kw"]) <= data["capacity_kw"]
    charged = sum(kw - data["baseline_kw"] for kw in recovery["profile_kw"]) * data["slot_minutes"] / 60
    assert charged == data["required_kwh"]


def test_configured_snapshot_has_explicit_provenance_and_requires_coverage(client):
    path = feeder_replay.HISTORICAL_CSV
    header = "timestamp,carbon_intensity_gco2_per_kwh\n"
    path.write_text(header + "2026-12-01T00:00Z,300\n", encoding="utf-8")
    assert client.get("/api/v1/coordination/replay").status_code == 503

    # Without sidecar metadata, a local CSV must not be labeled as NESO API data.
    _write_snapshot(path, feeder_replay.SYNTHETIC_INTENSITY, with_meta=False)
    response = client.get("/api/v1/coordination/replay")
    assert response.status_code == 200
    assert response.json()["carbon"] == {"type": "AVERAGE", "label": "Local CSV snapshot", "url": None}

    # With a mismatched sha256 sidecar, provenance falls back to Local CSV snapshot.
    _write_snapshot(path, NESO_DEC1_ACTUALS, with_meta=True, sha_override="0" * 64)
    response = client.get("/api/v1/coordination/replay")
    assert response.status_code == 200
    assert response.json()["carbon"] == {"type": "AVERAGE", "label": "Local CSV snapshot", "url": None}

    # With a matching sha256 sidecar, verified NESO provenance is attached.
    _write_snapshot(path, NESO_DEC1_ACTUALS, with_meta=True)
    response = client.get("/api/v1/coordination/replay")
    assert response.status_code == 200
    assert response.json()["carbon"] == {
        "type": "AVERAGE",
        "label": feeder_replay.HISTORICAL_SOURCE,
        "url": feeder_replay.HISTORICAL_URL,
    }
